"""Shared combat for campaign cards. PSG 19, 28, 40 and UCR 2."""
import json
import re

from engine.table.changes import valid_name
from engine.table.outcomes import refuse
from engine.table.records import Display, Footer, Outcome
from engine.text.i18n import render
from engine.text.post_text import escape_typed as escape
from moshbot import attacks, combat_content, gear, rules, wounds
from moshbot.content import content


def weapons(tx, n, contractor=False):
    if not contractor:
        return tx.execute("SELECT * FROM mosh_attacks WHERE character_id=? ORDER BY attack_id", (n,)).fetchall()
    items = []
    for row in tx.execute("SELECT a.*,p.profile FROM mosh_contractor_attacks a LEFT JOIN mosh_contract_weapons p "
                          "USING(attack_id,character_id) WHERE character_id=? ORDER BY attack_id", (n,)):
        item = dict(row)
        if item["profile"]:
            item["profile"] = json.loads(item["profile"])
        else:
            # A 107 profile had no range fields. Recover only an exact legacy match.
            source = (content().combat or {}).get("weapons", {}).get(item["name"])
            if source and item["damage"] == source["damage"] and item["special"] == traits(source):
                item.update(profile(source))
        items.append(item)
    return items


def traits(item):
    parts = [item["wound"], render("gear_aa") if item.get("aa") else "", item.get("special")]
    return " · ".join(filter(None, parts))


def profile(item):
    # Installation notes can describe automation on a character. Display the actual band rules instead.
    note = item.get("special", "").replace("(included)", "").replace(" .", ".").strip()
    source = dict(item, special=note)
    parts = [traits(source), render("contract_range", band=item["range"])]
    for key, sign in (("minus", "[−]"), ("plus", "[+]")):
        if item.get(key):
            parts.append(f'{item[key]} {sign}')
    if item.get("far"):
        parts.append(render("hit_far", band=item["far"], old=item["damage"], new=item["far_damage"]))
    return dict(name=item["name"], damage=item["damage"], special=" · ".join(parts), profile=source)


def special_note(text):
    return " · " + escape(text) if text else ""


def weapon_line(item):
    return f'#{item["attack_id"]} {escape(item["name"])} · {item["damage"]}{special_note(item["special"])}'


def valid_text(value, limit):
    return isinstance(value, str) and len(value) <= limit and (not value or value.isprintable()) and "@" not in value


def arm(call, data, contractor=False):
    tx, n = call.tx, call.character
    name, expr, special = data["name"], data["damage"], data["special"]
    if not data.get("installed") and (not name or not valid_name(name) or not valid_text(name, 40) or not valid_text(special, 100)
            or not expr or not (combat_content.DICE.fullmatch(expr) or re.fullmatch("[0-9]{1,4}", expr))):
        return refuse("horror_invalid")
    key = data["attack_id"]
    if key is None:
        if len(weapons(tx, n, contractor)) >= 4:
            return refuse("horror_limit")
        insert = ("INSERT INTO mosh_contractor_attacks(character_id,name,damage,special) VALUES(?,?,?,?)" if contractor
                  else "INSERT INTO mosh_attacks(character_id,name,damage,special) VALUES(?,?,?,?)")
        key = tx.execute(insert, (n, name, expr, special)).lastrowid
    else:
        update = ("UPDATE mosh_contractor_attacks SET name=?,damage=?,special=? WHERE character_id=? AND attack_id=?"
                  if contractor else "UPDATE mosh_attacks SET name=?,damage=?,special=? WHERE character_id=? AND attack_id=?")
        if not tx.execute(update, (name, expr, special, n, key)).rowcount:
            return refuse("horror_attack_missing")
    if contractor:
        tx.execute("DELETE FROM mosh_contract_weapons WHERE attack_id=?", (key,))
        tx.execute("INSERT INTO mosh_contract_weapons VALUES(?,?,?)", (key, n, json.dumps(data.get("profile"))))
    return render("horror_armed", attack=key, name=escape(name), damage=expr, special=special_note(special))


def hit(row, data, lines):
    suit = dict(dr=row.get("dr", 0), ap=row["ap"], armour=row.get("armour") or row["name"])
    if data["direct"]:
        if data["amount"] is not None or data["aa"] or data["cover"] or data["breaks"]:
            return refuse("hit_direct_only")
        lines.append(render("contract_direct" if "hirer" in row else "hit_direct"))
        amount = 0
    else:
        cover = {}
        if data["cover"]:
            covers = (content().combat or {}).get("cover", {})
            cover = covers.get(gear.find(covers, data["cover"]))
            if not cover:
                return refuse("hit_no_cover", covers=", ".join(covers))
        if data["amount"] is None:
            return refuse("hit_amount")
        amount = wounds.protection(suit, data["amount"], cover, data["aa"], data["breaks"], lines,
                                   block="contract_block" if "hirer" in row else "hit_block")
        if not isinstance(amount, int):
            return amount
    health, maximum = row.get("health"), row.get("max_health")
    gained = int(data["direct"] or amount > 0)
    if health and not data["direct"]:
        gained, health = wounds.pools(health, maximum, amount)
    gained = min(gained, row["max_wounds"] - row["wounds"])
    count = row["wounds"] + gained
    lines.append(render("horror_gained", n=gained))
    after = dict(row, wounds=count, health=health, ap=suit["ap"])
    return after, gained


def roll(call, row, options, label, target, kind, **details):
    attack = options["attack_id"]
    if attack is not None:
        items = weapons(call.tx, call.character, kind == "contractor")
        item = next((w for w in items if w["attack_id"] == attack), None)
        if not item:
            return refuse("horror_attack_missing")
    plus, minus = options["advantage"], options["disadvantage"]
    shot, applied = {}, []
    if attack and kind == "contractor":
        if item["profile"]:
            shot = attacks.at_range(item["profile"], options)
            if isinstance(shot, Outcome):
                return shot
            shot["profile"] = item["profile"]
            plus, minus = attacks.difficulty(shot, plus, minus, applied)
        elif options.get("distance") or options.get("cover"):
            return refuse("contract_typed_range")
        details.update(cancelled=plus and minus, applied=applied)
    test = call.journal.reserve(kind, label, visibility="concealed" if options["secret"] else "public")
    if options["secret"] and details.get("subject") == "loyalty":
        call.tx.execute("INSERT INTO mosh_loyalty(test_id,character_id,used) VALUES(?,?,?)",
                        (test, call.character, details["owed"]))
    edge = int(plus) - int(minus)
    faces = [x % 100 for x in call.dice(1 + abs(edge), 100)]
    reading = rules.check(faces, target, edge)
    reading.update(kind=kind, **details, faces=faces, edge=edge, target=target, name=row["name"])
    if attack:
        damage = dict(item, edge=int(options["damage_plus"]) - int(options["damage_minus"]))
        del damage["character_id"]
        if kind == "contractor":
            damage.update(shot, cancel=options["damage_plus"] and options["damage_minus"])
        if reading["passed"]:
            if damage["damage"] == "stat/10":
                damage["basis"] = render("contract_basis", value=row["instinct"])
                if not row["instinct"] % 10:
                    damage["amount"] = row["instinct"] // 10
            else:
                attacks.damage(call, damage, {})
        reading["attack"] = damage
        if kind == "horror":
            mark_targets(call, reading)
    call.journal.reading(test, reading, (), (), source="thrown")
    return Outcome("done")


def display(test, word, private, extra=(), *, size):
    saved = test.history[0].record
    if size == "line":
        return Display(test.label, 0, (f"{test.label} · {word}",), (), "")
    sign = {-1: " [−]", 0: "", 1: " [+]"}
    lines = [render("horror_roll", sign=sign[saved["edge"]], dice=rules.dice_text(saved["faces"]), kept=saved["kept"], result=word)]
    if private:
        lines.append(render("horror_target", name=escape(saved["name"]), target=saved["target"]))
    if attack := saved.get("attack"):
        if attack.get("profile"):
            lines.extend(attacks.range_lines(attack))
            lines.append(escape(traits(attack["profile"])))
        elif private:
            lines.append(weapon_line(attack))
        lines.extend(saved.get("applied", ()))
        if attack.get("cancel"):
            lines.append(render("contract_damage_cancel"))
        if "basis" in attack:
            lines.append(attack["basis"])
        if "amount" in attack:
            lines.append(render("horror_damage", sign=sign[attack["edge"]],
                                dice=attacks.damage_dice(attack) or "—",
                                amount=attack["amount"]))
            lines.append(render("contract_apply" if saved["kind"] == "contractor" else "horror_apply"))
        elif "basis" in attack:
            lines.extend((render("hit_rounding"), render("contract_apply")))
        else:
            lines.append(render("hit_miss"))
    lines.extend(extra)
    lines.append(f"<@{test.roller}>")
    return Display(test.label, 0x753E61, tuple(lines), (), Footer(number=test.shown))


def serving(tx, cid):
    return cid and content().contractors and tx.execute(
        "SELECT 1 FROM mosh_contractors k JOIN campaign_records r USING(campaign_id) WHERE campaign_id=? "
        "AND r.status='active' AND k.status='serving' AND wounds<max_wounds LIMIT 1", (cid,)).fetchone()


def mark_targets(call, reading):
    if reading["passed"] and serving(call.tx, call.campaign):
        reading["contractors"] = True


def targets(tx, test):
    if test.history[0].record.get("contractors") and serving(tx, test.campaign):
        return (render("contract_target"),)
    return ()
