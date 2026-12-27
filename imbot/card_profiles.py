"""The totals on a combatant profile (p. 316). Keep the printed attack score with its weapon."""
from engine.storage.one_tx import one_tx
from engine.table.journal import Line
from engine.table.records import Outcome, Subject
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown

from imbot import gear, gear_sheet
from imbot.content import content


def scores(tx, character):
    return dict(tx.execute("SELECT subject,score FROM im_card_scores WHERE character_id=? ORDER BY subject",
                           (character,)))


def stats(values):
    return {k[5:]: v for k, v in values.items() if k.startswith("stat:")}


def skill_key(skill, spec=""):
    return f"spec:{skill}:{spec}" if spec else "skill:" + skill


def value(values, skill, spec=""):
    # p. 316: for an absent entry use the characteristic. An attack lists its own total separately.
    return values.get(skill_key(skill, spec), values.get("stat:" + content().skills[skill]["characteristic"]))


def subjects(values):
    for short, name in content().characteristics.items():
        key = "stat:" + short
        if key in values:
            yield Subject("stat", key, name, values[key], dict(characteristic=short, kind="ordinary")), (short,)
    for name, skill in content().skills.items():
        for spec in ("", *(s["name"] for s in skill["specialisations"])):
            score = value(values, name, spec)
            if score is not None:
                yield subject(name, spec, score), ((spec,) if spec else ())


def subject(name, spec, score):
    skill = content().skills[name]
    parts = dict(characteristic=skill["characteristic"], kind=skill["kind"])
    if spec:
        parts.update(parent=name, specialisation=spec, subject="")
    label = f"{name} ({spec})" if spec else name
    return Subject("specialisation" if spec else "skill", skill_key(name, spec), label, score, parts)


def weapon_subject(tx, character, row):
    found = tx.execute("SELECT score FROM im_card_weapons WHERE character_id=? AND weapon_id=?",
                       (character, row["weapon_id"])).fetchone()
    return subject(row["skill"], row["specialisation"], found[0]) if found else None


def profile_text(values):
    lines = []
    for key, score in values.items():
        kind, name, *rest = key.split(":")
        label = f"{name} ({rest[0]})" if rest else name
        lines.append(f"{label} {score}")
    return "\n".join(lines)


def _fill(tx, character, weapon, capacity, previous=None):
    if capacity:
        loaded = min(previous["loaded"], capacity) if previous else capacity
        manual = previous["manual"] if previous else 0
        tx.execute("INSERT INTO im_card_magazines(weapon_id,character_id,capacity,loaded,manual) VALUES (?,?,?,?,?)",
                   (weapon, character, capacity, loaded, manual))


def backfill(conn, armoury):
    """A pre-116 catalogue weapon had its magazine stripped. Recover only missing loads at startup."""
    query = ("SELECT w.* FROM im_weapons w JOIN im_card_weapons USING(weapon_id) "
             "LEFT JOIN im_card_magazines m USING(weapon_id) WHERE w.entry<>'' AND m.weapon_id IS NULL")
    if not conn.execute(query).fetchone():
        return
    with one_tx(conn) as tx:
        for row in tx.execute(query).fetchall():
            capacity = armoury["weapons"][row["entry"]]["magazine"]
            if capacity:
                weapon = gear_sheet._split(row, "traits", "qualities", "modifications", "bonus")
                weapon["magazine"] = capacity
                _fill(tx, row["character_id"], row["weapon_id"], gear.profile(weapon, {}, armoury).magazine)


def magazines(tx, character):
    return {r["weapon_id"]: dict(r) for r in tx.execute(
        "SELECT m.*,w.name,w.entry FROM im_card_magazines m JOIN im_weapons w USING(weapon_id) "
        "WHERE m.character_id=? ORDER BY m.weapon_id", (character,))}


def magazine_text(mag):
    if not mag or mag["manual"]:
        return render("npc_by_hand")
    return render("npc_loaded", left=mag["loaded"], size=mag["capacity"])


def reload_problem(mag):
    # Cards have no stock of spares. The GM checks supplies and action timing.
    return gear.reload(mag["capacity"], mag["loaded"], 0, needs=0)


def _manage(call, data):
    weapon = data["weapon"]
    mag = magazines(call.tx, call.character).get(weapon)
    if not mag:
        return Outcome("refused", Msg("npc_no_load"))
    action = data["manage"]
    if action in ("manual", "count"):
        manual = int(action == "manual")
        if manual == mag["manual"]:
            return Outcome("refused", Msg("card_unchanged"))
        call.tx.execute("UPDATE im_card_magazines SET manual=? WHERE weapon_id=?", (manual, weapon))
        return Line("card_armament", mag["manual"], manual, action, weapon)
    if action != "reload" or mag["manual"]:
        return Outcome("refused", Msg("npc_ammo"))
    if reload_problem(mag):
        return Outcome("refused", Msg("gear_reload_full", name=escape_markdown(mag["name"])))
    call.tx.execute("UPDATE im_card_magazines SET loaded=capacity WHERE weapon_id=?", (weapon,))
    return Line("card_armament", mag["loaded"], mag["capacity"],
                "recharge" if gear_sheet.recharges(mag) else "reload", weapon)


def lines(tx, character, loads):
    values = scores(tx, character)
    if values:
        yield render("npc_scores", values=escape_markdown(profile_text(values)))
    for row in gear_sheet.weapons(tx, character):
        test = weapon_subject(tx, character, row)
        if test:
            shown = gear.profile(row, stats(values), gear_sheet.armoury())
            yield render("npc_row", id=row["weapon_id"], name=escape_markdown(row["name"]),
                         skill=escape_markdown(test.label), score=test.value,
                         damage=shown.damage if shown.damage is not None else shown.written,
                         band=shown.range or render("answer_melee_word"),
                         traits=escape_markdown(", ".join(shown.traits)) or render("card_blank"),
                         ammo="" if gear.weapon_group(row, gear_sheet.armoury()) == "melee" else
                         " · " + magazine_text(loads.get(row["weapon_id"])))


def _profile(call, text, opened):
    # Keep imports here: gear_forms uses subjects, which reads the profile.
    from imbot.gear_forms import FormError, _skill
    old = scores(call.tx, call.character)
    if old != opened:
        return Outcome("refused", Msg("npc_competing", text=text))
    values = {}
    names = {label.casefold(): "stat:" + k for k, v in content().characteristics.items() for label in (k, v)}
    names[render("sup_resolve").casefold()] = "meta:Resolve"
    for index, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        label, _, number = line.strip().rpartition(" ")
        key = names.get(label.strip().casefold())
        if not key and label.strip():
            try:
                key = skill_key(*_skill(label.strip()))
            except FormError:
                pass
        if (not key or key in values or not number.isascii() or not number.isdecimal()
                or len(number) > 4 or int(number) > 1000):
            return Outcome("refused", Msg("npc_bad_line", line=index))
        values[key] = int(number)
    if len(profile_text(values)) > 4000:
        return Outcome("refused", Msg("npc_long"))
    if old == values:
        return Outcome("refused", Msg("card_unchanged"))
    call.tx.execute("DELETE FROM im_card_scores WHERE character_id=?", (call.character,))
    call.tx.executemany("INSERT INTO im_card_scores(character_id,subject,score) VALUES (?,?,?)",
                        ((call.character, key, score) for key, score in values.items()))
    return Line("card_profile", profile_text(old), profile_text(values))


def _weapon(call, data):
    from imbot import gear_changes  # gear_changes uses sheet
    from imbot.gear_forms import FormError, _name_text, _range, _skill, _traits
    tx, character = call.tx, call.character
    old = data.get("weapon")
    previous = None
    rows = gear_sheet.weapons(tx, character)
    if old is not None:
        prior = next((row for row in rows if row["weapon_id"] == old), None)
        if not prior:
            return Outcome("refused", Msg("gear_missing"))
        previous = magazines(tx, character).get(old)
        tx.execute("DELETE FROM im_weapons WHERE character_id=? AND weapon_id=?", (character, old))
        if data.get("remove"):
            return Line("card_armament", prior["name"], None, row=old)
    elif len(rows) >= gear_sheet.ROW_LIMIT:
        return Outcome("refused", Msg("gear_full", limit=gear_sheet.ROW_LIMIT))
    score, entry = data["score"], data.get("entry")
    if type(score) is not int or not 0 <= score <= 1000:
        return Outcome("refused", Msg("card_bad_number"))
    payload = data.get("payload")
    if payload or entry:
        catalogue = gear_sheet.armoury()
        items = catalogue["weapons"]
        source = items.get(entry, {})
        if payload or source.get("fires"):
            payload = payload or source["ammunition"]
            if payload not in items or not gear.launches(source, items[payload], catalogue):
                return Outcome("refused", Msg("attack_payload"))
    capacity = data.get("capacity")
    if entry:
        if any(data.get(k) is not None for k in ("name", "skill", "damage", "distance", "traits", "capacity")):
            return Outcome("refused", Msg("npc_either"))
        added = gear_changes.insert_item(call, "weapons", entry)
        if isinstance(added, Outcome):
            return added
        row, name = added.row, added.new
        if payload:
            tx.execute("UPDATE im_weapons SET ammunition=? WHERE weapon_id=?", (payload, row))
        capacity, = tx.execute("SELECT loaded FROM im_weapons WHERE weapon_id=?", (row,)).fetchone()
        tx.execute("UPDATE im_weapons SET magazine=NULL,loaded=NULL,spares=0 WHERE weapon_id=?", (row,))
    else:
        try:
            name = _name_text((data.get("name") or "").strip(), "w_name")
            skill, spec = _skill((data.get("skill") or "").strip())
            band = _range(data.get("distance") or "")
            traits = _traits(data.get("traits") or "")
        except FormError as exc:
            return Outcome("refused", Msg(exc.code, **exc.params))
        damage = data.get("damage")
        if capacity is not None and (not band or type(capacity) is not int or not 1 <= capacity <= 1000):
            return Outcome("refused", Msg("npc_capacity_hint"))
        if not name.isprintable() or not skill or type(damage) is not int or not 0 <= damage <= 1000:
            return Outcome("refused", Msg("npc_hand"))
        row = tx.execute("INSERT INTO im_weapons(character_id,name,skill,specialisation,damage,range,traits) "
                         "VALUES (?,?,?,?,?,?,?)", (character, name, skill, spec, damage, band, traits)).lastrowid
    tx.execute("INSERT INTO im_card_weapons(weapon_id,character_id,score) VALUES (?,?,?)", (row, character, score))
    _fill(tx, character, row, capacity, previous)
    return Line("card_armament", prior["name"] if old else None, name, row=row)


def edit(call, data):
    if "manage" in data:
        return _manage(call, data)
    return _profile(call, data["profile"], data["opened"]) if "profile" in data else _weapon(call, data)
