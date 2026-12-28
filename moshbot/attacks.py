"""PSG 2, 12–13, 17–19, 26–31. A weapon augments an ordinary Stat Check."""
from engine.table.contracts import revise
from engine.table.journal import Line
from engine.table.outcomes import refuse
from engine.table.records import Option, option_values
from engine.text.i18n import render
from engine.text.post_text import escape_markdown as escape

from moshbot import combat_content, gear, rules
from moshbot.content import content


def prepare(call, subject, supplied):
    data = content().combat
    if not data or subject.key != data["stat"]:
        return refuse("gear_missing")
    specs = (
        Option("weapon", render("gear_weapons"), "number", None),
        Option("distance", render("field_distance"), "text", None),
        Option("cover", render("hit_cover"), "text", None),
        Option("damage_plus", render("hit_plus"), "toggle", False),
        Option("damage_minus", render("hit_minus"), "toggle", False),
    )
    options = {s.key: s for s in specs}
    values = option_values(options, {k: supplied.pop(k) for k in options if k in supplied})
    if not values or not all(s.accepts(values[s.key]) for s in specs):
        return refuse("gear_invalid")
    wid = values["weapon"]
    item = gear.weapons(call.tx, call.character).get(wid)
    if not item:
        return refuse("gear_choose")
    if item["loaded"] == 0 and not item["hand"]:
        return refuse("gear_empty")
    shot = at_range(item, values)
    if not isinstance(shot, dict):
        return shot
    return dict(shot, weapon_id=wid, profile=item)


def at_range(item, values):
    """Resolve the profile before rolling, for characters and contractors alike (PSG 2, 19, 41)."""
    data = content().combat
    if not data:
        return refuse("gear_missing")
    bands = data["ranges"]
    band = gear.find(bands, values.get("distance"))
    cover = data["cover"].get(gear.find(data["cover"], values.get("cover"))) if values.get("cover") else None
    if not band or values.get("cover") and not cover:
        return refuse("hit_range", bands=", ".join(bands), covers=", ".join(data["cover"]))
    if any(item.get(key) and item[key] not in bands for key in ("far", "minus", "plus")):
        return refuse("gear_missing")
    expr = item["damage"]
    if item.get("far") and bands.index(band) >= bands.index(item["far"]):
        expr = item["far_damage"]
    return dict(band=band, cover=cover, damage=expr, edge=int(values["damage_plus"]) - int(values["damage_minus"]),
                cancel=values["damage_plus"] and values["damage_minus"])


def difficulty(shot, plus, minus, applied):
    item = shot["profile"]
    if item.get("minus") == shot["band"]:
        applied.append(render("effect_minus", name=escape(item["name"])))
        minus = True
    if item.get("plus") == shot["band"]:
        applied.append(render("hit_plus_band", name=escape(item["name"])))
        plus = True
    return plus, minus


def range_lines(shot):
    item = shot["profile"]
    yield render("hit_attack", weapon=escape(item["name"]), rated=item["range"], band=shot["band"],
                 cover=gear.describe(shot["cover"]) if shot["cover"] else "—")
    if item.get("far") and shot["damage"] == item["far_damage"] and shot["damage"] != item["damage"]:
        yield render("hit_far", band=item["far"], old=item["damage"], new=shot["damage"])


def fire(call, attack, success, scores):
    item, wid = attack["profile"], attack["weapon_id"]
    old = item["loaded"]
    if old is not None and not item["hand"]:
        call.tx.execute("UPDATE mosh_weapons SET shots=? WHERE weapon_id=? AND character_id=?",
                        (old - 1, wid, call.character))
        call.journal.event("fire", call.character, lines=(Line("shots", old, old - 1, item["name"], wid),))
        revise(call.tx, call.character)
        attack["left"] = old - 1
    if not success:
        return
    damage(call, attack, scores)


def damage(call, attack, scores):
    expr = attack["damage"]
    if expr == "stat/10":
        code = content().combat["strength"]
        value = scores[code]
        attack["basis"] = render("hit_basis", name=content().stats[code], score=value)
        if value % 10 or value < 0:
            return
        attack["amount"] = value // 10
    elif match := combat_content.DICE.fullmatch(expr):
        count, sides, add = match.groups()
        sets = [call.dice(int(count), int(sides)) for _ in range(1 + abs(attack["edge"]))]
        if sides == "100":
            sets = [[n % 100 for n in faces] for faces in sets]
        attack["sets"] = sets
        totals = [sum(faces) + int(add or 0) for faces in sets]
        attack["amount"] = (min if attack["edge"] < 0 else max)(totals)
    else:
        attack["amount"] = int(expr)


def damage_dice(attack):
    pools = attack.get("sets", ())
    if not pools:
        return ""
    kept = (min if attack["edge"] < 0 else max)(map(sum, pools))
    return rules.dice_text(*pools, kept=kept)


def lines(roll):
    a = roll["attack"]
    item = a["profile"]
    yield from range_lines(a)
    if a.get("left") is not None:
        yield render("gear_loaded", n=a["left"], capacity=item["shots"])
        if not a["left"]:
            yield render("gear_empty")
    elif item["hand"]:
        if item.get("manual"):
            yield render("hit_hand_default")
        yield render("gear_hand", n=item["loaded"], capacity=item["shots"])
    if item.get("special"):
        yield render("hit_special", note=escape(item["special"]))
    yield render("hit_position")
    yield render("hit_agree")
    if not roll["passed"]:
        yield render("hit_miss")
        return
    if "basis" in a:
        yield a["basis"]
    if "amount" not in a:
        yield render("hit_rounding")
    else:
        sign = {1: " [+]", -1: " [−]", 0: ""}[a["edge"]] if a.get("sets") else ""
        if a["cancel"]:
            sign = " [+] [−]"
        dice = damage_dice(a)
        yield render("hit_total", expr=a["damage"] + sign, dice=" · " + dice if dice else "", amount=a["amount"])
        if a.get("sets") and not a["edge"] and not a["cancel"]:
            yield render("hit_damage_sign")
    yield render("hit_apply", kind=escape(item["wound"]), aa=render("gear_aa") + " · " if item.get("aa") else "")
    if "|" in item["wound"]:
        yield render("hit_either")
    if roll["critical"]:
        yield render("hit_critical")
