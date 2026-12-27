"""Sheet profiles. Copy the numbers when taking a weapon, keep the count separate."""
import hashlib
import json

from engine.table import contracts as c
from engine.table.changes import InvalidEdit, text_edit
from engine.table.outcomes import refuse
from engine.text.i18n import render
from engine.text.post_text import escape_markdown as escape

from moshbot import combat_content
from moshbot.content import content


DEFENCE = ("armour", "ap", "dr", "special", "bleeding", "pending")
EFFECTS = ("effect", "effect_plus", "effect_minus")
FORMS = {
    "bleed_as": (("wound", 21),),
    "weapon": (("gear_name", 40), ("distance", 24), ("damage", 40), ("wound", 64), ("magazine", 25)),
    "armour": (("gear_name", 40), ("ap", 4), ("dr", 4), ("special", 160)),
    "counts": (("shots", 4),),
    "bleeding": (("bleeding", 6),),
    "property": (("special", 160),),
}
LIMITS = dict(pair for fields in FORMS.values() for pair in fields)


def forms():
    for key, fields in FORMS.items():
        yield c.Form(key, "section", tuple(
            c.FormField(k, render("hint_" + k), maximum=size, required=k not in ("special", "dr", "magazine"))
            for k, size in fields))


def weapons(tx, n):
    return {key: dict(json.loads(raw), loaded=shots, hand=bool(manual))
            for key, raw, shots, manual in tx.execute(
                "SELECT weapon_id, profile, shots, manual FROM mosh_weapons WHERE character_id=? ORDER BY weapon_id",
                (n,))}


def defence(tx, n):
    row = tx.execute("SELECT * FROM mosh_defence WHERE character_id=?", (n,)).fetchone()
    return dict(row) if row else dict(armour="", ap=0, dr=0, bleeding=0, special="", pending="")


def store(tx, n, suit):
    tx.execute("INSERT INTO mosh_defence VALUES(?,?,?,?,?,?,?) ON CONFLICT(character_id) DO UPDATE SET "
               "armour=excluded.armour, ap=excluded.ap, dr=excluded.dr, special=excluded.special, "
               "bleeding=excluded.bleeding, pending=excluded.pending", (n, *(suit[k] for k in DEFENCE)))


def add(tx, n, profile):
    item = profile.copy()
    shots = item.pop("loaded", item["shots"])
    hand = item.pop("hand", item.get("manual", False))
    return tx.execute("INSERT INTO mosh_weapons(character_id,profile,shots,manual) VALUES(?,?,?,?)",
                      (n, json.dumps(item), shots, int(hand))).lastrowid


def copy(tx, source, target):
    tx.execute("INSERT INTO mosh_defence SELECT ?,armour,ap,dr,special,0,'' FROM mosh_defence "
               "WHERE character_id=?", (target, source))
    return {key: add(tx, target, profile) for key, profile in weapons(tx, source).items()}


def edit_values(tx, n, key, revision):
    if key in ("shots", "special"):
        for wid, item in weapons(tx, n).items():
            raw = item.get("loaded" if key == "shots" else key)
            if raw is not None or key == "special":
                yield c.Value(key, raw, raw, revision, row=wid)
    value = defence(tx, n)["bleeding"] if key == "bleeding" else None
    yield c.Value(key, value, value, revision)


def find(choices, value):
    return next((k for k in choices if k.casefold() == str(value).strip().casefold()), None)


def describe(item, *, plain=False, details=False):
    # Discord select descriptions and autocomplete labels are plain text.
    show = str if plain else escape
    parts = [] if details else [show(item["name"])]
    if "damage" in item:
        parts += [show(item["range"]), item["damage"], show(item["wound"])]
        if item.get("aa"):
            parts.append(render("gear_aa"))
        if item["shots"] is not None:
            hand = item.get("hand", item.get("manual"))
            parts.append(render("gear_hand" if hand else "gear_loaded", n=item.get("loaded", item["shots"]),
                                capacity=item["shots"]))
    else:
        parts.append(render("gear_protection", ap=item["ap"], dr=item["dr"]))
        if not item["ap"] and item["name"]:
            parts.append(render("gear_broken"))
    if item.get("special"):
        parts.append(show(item["special"]))
    return " · ".join(parts)


def protection(suit):
    return describe(dict(suit, name=suit["armour"])) if suit["armour"] else render("gear_none")


def reduction_key(code):
    # Keep the confirmation address within Discord's limit even on a long score code.
    return "reduce_" + pick_key(code)


def payment(move):
    return move in EFFECTS or move.startswith(("keep_", "reduce_"))


def payments(pending):
    if pending.get("items"):
        for item in pending["items"]:
            yield f'keep_{item["face"]}', render("hit_keep", face=item["face"])
    elif pending.get("effects"):
        for move in EFFECTS:
            yield move, render("hit_" + move)
    elif pending.get("excess"):
        for code, name in content().scores.items():
            yield reduction_key(code), f'{name} −{pending["excess"]}'


def cost(effect):
    if "loss" in effect:
        return f'−{effect["dice"]}d10 {content().scores[effect["loss"]]}'
    return f'+1d{effect["stress"]} {render("field_stress")}'


def sections(tx, n, sheet, lines):
    data = content().combat
    suit = defence(tx, n)
    items = weapons(tx, n)
    lines.append(render("gear_one" if len(items) == 1 else "gear_summary", count=len(items),
                        armour=protection(suit), bleeding=suit["bleeding"]))
    rows = []
    for wid, item in items.items():
        actions = []
        grey = []
        if item["shots"] is not None:
            toggle = "resume" if item["hand"] else "manual"
            actions = [("reload", render("gear_reload")), (toggle, render("gear_" + toggle))]
            if item["hand"] or item["loaded"] == item["shots"]:
                grey.append("reload")
        rows.append(c.Row(wid, item["name"], f"#{wid} {describe(item)}", brief=describe(item, plain=True, details=True),
                          actions=tuple(actions), greyed=tuple(grey)))
    edits = (("property", render("gear_special")),)
    # Editing the count belongs only to weapons that take ammunition.
    buttons = [("form:armour", render("form_armour")), ("form:bleeding", render("form_bleeding"))]
    if suit["armour"]:
        buttons.append(("doff", render("gear_doff")))
    pending = json.loads(suit["pending"] or "null")
    notes = [protection(suit), render("hit_rate", n=suit["bleeding"]) if suit["bleeding"] else render("hit_reset")]
    if sheet["health"] == 0:
        notes.append(render("hit_zero"))
    if pending:
        if pending.get("items"):
            notes.extend(choice_text(item) for item in pending["items"])
            notice = render("hit_waiting", kind=escape(pending["kind"]))
        elif pending.get("effects"):
            notice = render("hit_effect_due", cost=cost(pending["effects"][0]))
        else:
            notice = render("hit_excess", amount=pending["excess"])
        for move, label in payments(pending):
            # The shared confirmation also encodes the action in its button address.
            short = "r" + move[7:17] if move.startswith("reduce_") else move
            buttons.append((f'review{sheet["revision"]}_{short}', label))
        lines.append(notice)
        notes.append(notice)
    if suit["bleeding"] and sheet["finished"]:
        from moshbot.combat import hit_count
        prior = hit_count(tx, n)
        if sheet["health"] and sheet["health"] <= suit["bleeding"]:
            lines.append(render("hit_choose_type"))
            notes.extend((render("hit_choose_type"), ", ".join(data["wounds"])))
            buttons.append(("form:bleed_as", render("form_bleed_as")))
            buttons.extend((f"round{prior}_" + pick_key(code), render("hit_as", name=w["name"])) for code, w in data["wounds"].items())
        else:
            buttons.append((f"round{prior}_", render("hit_round")))
    names = ", ".join(f'{code} = {w["name"]}' for code, w in data["wounds"].items())
    return (
        c.Section("weapons", render("gear_weapons"), tuple(rows), form="counts", edits=edits,
                  heading=render("gear_weapons"),
                  editable=tuple(k for k, item in items.items() if item["shots"] is not None),
                  pick="weapons", pick_label=render("gear_pick"), remove=render("sheet_remove"),
                  buttons=(("form:weapon", render("form_weapon")),), empty=render("sheet_empty"),
                  intro=render("gear_intro", bands=", ".join(data["ranges"]), choices=names)),
        c.Section("armour", render("gear_armour"), (), heading=render("gear_armour"), pick="armour", pick_label=render("gear_wear"),
                  buttons=tuple(buttons), greyed=tuple(k for k, _ in buttons if k.startswith(("round", "form:bleed_as"))
                                                         and (pending or not sheet["health"])),
                  intro="\n".join(notes), empty=render("gear_replace")),
    )


def choice_text(item):
    line = f'{item["face"]} · {escape(item["note"])}'
    if item.get("bleeding"):
        line += " · " + render("hit_add_bleed", amount=item["bleeding"])
    if item.get("loss"):
        line += f' · −{item["dice"]}d10 {content().scores[item["loss"]]}'
    if item.get("minimum"):
        line += f' · +{item["minimum"]} ' + render("field_minimum")
    if item.get("stress"):
        line += f' · +1d{item["stress"]} ' + render("field_stress")
    return line


def pick_key(item):
    return hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()[:16]


def picks(key):
    return c.Picks(tuple(c.Entry(pick_key(row), row["name"], describe(row, plain=True, details=True)[:95])
                         for row in content().combat[key].values()),
                   title=render("gear_" + key))


def entry(key, value):
    return next((row for row in content().combat[key].values() if pick_key(row) == value), None)


def inputs(change):
    """Translate the shared editor's edits and section controls to the same inputs as signed changes."""
    data = change.data
    if change.kind == "edit":
        form = data["form"]
        values = {f.key: text_edit(f, LIMITS[f.key]) for f in change.fields}
        if form == "bleed_as":
            return dict(move="bleed", kind=values["wound"])
        wid = change.fields[0].row
        if form in ("counts", "property"):
            return dict(move=form, weapon=wid, **values)
        return dict(move=form, **values)
    if change.kind == "take":
        key = data["section"]
        if key == data.get("list") and (row := entry(key, data["entry"])):
            return dict(move="take", group=key, item=row["name"])
        raise InvalidEdit("entry")
    if change.kind.startswith(("round", "review")):
        tag, _, move = change.kind.partition("_")
        if tag.startswith("round"):
            # Keep the confirmation address short even for a long column code.
            code = next((k for k in content().combat["wounds"] if pick_key(k) == move), None)
            if move and not code:
                raise InvalidEdit("wound")
            return dict(move="bleed", kind=code, prior=int(tag[5:]))
        if move.startswith("r"):
            move, = (reduction_key(k) for k in content().scores if pick_key(k)[:10] == move[1:])
        return dict(move=move, cost_revision=int(tag[6:]))
    return dict(move=change.kind, weapon=data.get("row"))


def typed(data):
    name = data["gear_name"]
    if data["move"] == "armour":
        suit = dict(name=name, ap=int(data["ap"]), dr=int(data.get("dr") or 0), special=data.get("special") or "")
        combat_content.label(name, "name")
        if suit["special"]:
            combat_content.label(suit["special"], "special", 160)
        if not 0 <= suit["ap"] <= 9999 or not 0 <= suit["dr"] <= 9999:
            raise ValueError
        return suit
    damage = data["damage"].lower().split()
    magazine = (data.get("magazine") or "").lower().split()
    if damage[1:] not in ([], ["aa"]) or magazine[1:] not in ([], ["hand"]):
        raise ValueError
    item = dict(name=name, range=find(content().combat["ranges"], data["distance"]), damage=damage[0],
                shots=int(magazine[0]) if magazine else None, manual="hand" in magazine, aa="aa" in damage,
                wound=data["wound"].lower())
    if data.get("special"):
        item["special"] = data["special"]
    combat_content.weapon(item, "weapon", content().combat)
    return item


def prepare(tx, n, suit, data):
    """Return the preview and deferred write. Never change a count during confirmation preview."""
    move = data["move"]
    wid = data.get("weapon")
    if move in ("take", "weapon", "armour"):
        if move == "take":
            choices = content().combat[data["group"]]
            item = choices[find(choices, data["item"])]
        else:
            item = typed(data)
        if "damage" in item:
            return render("gear_take", item=describe(item)), lambda: add(tx, n, item)
        old = protection(suit)
        suit.update(armour=item["name"], ap=item["ap"], dr=item["dr"], special=item.get("special", ""))
        return render("gear_swap", before=old, after=protection(suit)), None
    if move == "doff":
        if not suit["armour"]:
            raise InvalidEdit("armour")
        old = protection(suit)
        suit.update(armour="", ap=0, dr=0, special="")
        return render("gear_swap", before=old, after=protection(suit)), None
    if move == "bleeding":
        rate = int(data["bleeding"])
        if not 0 <= rate <= 999999:
            raise ValueError
        old, suit["bleeding"] = suit["bleeding"], rate
        return render("roll_change", field=render("field_bleeding"), old=old, new=rate), None
    if move == "points":
        if not suit["armour"] or not ("ap" in data or "dr" in data):
            raise ValueError
        old = protection(suit)
        for key in ("ap", "dr"):
            if data.get(key) is not None:
                suit[key] = int(data[key])
                if not 0 <= suit[key] <= 9999:
                    raise ValueError
        return render("gear_swap", before=old, after=protection(suit)), None
    item = weapons(tx, n).get(wid)
    if not item:
        raise InvalidEdit("weapon")
    old = describe(item)
    if move == "remove":
        return render("gear_drop", item=old), lambda: tx.execute(
            "DELETE FROM mosh_weapons WHERE character_id=? AND weapon_id=?", (n, wid))
    if move == "property":
        if data.get("special"):
            item["special"] = combat_content.label(data["special"], "special", 160)
        else:
            item.pop("special", None)
    elif item["shots"] is None:
        raise InvalidEdit("magazine")
    elif move == "counts":
        item["loaded"] = int(data["shots"])
        if not 0 <= item["loaded"] <= item["shots"]:
            raise ValueError
    elif move == "reload":
        if item["hand"] or item["loaded"] == item["shots"]:
            return refuse("gear_cannot_reload")
        item["loaded"] = item["shots"]
    elif move in ("manual", "resume") and item["hand"] == (move == "resume"):
        item["hand"] = move == "manual"
    else:
        raise InvalidEdit("weapon")

    def write():
        shots, hand = item.pop("loaded"), item.pop("hand")
        tx.execute("UPDATE mosh_weapons SET profile=?, shots=?, manual=? WHERE character_id=? AND weapon_id=?",
                   (json.dumps(item), shots, int(hand), n, wid))
    return render("gear_swap", before=old, after=describe(item)), write
