"""An attack's result: pending on the post until the player of the record it lands on applies it or declines it.

The result is computed from the two tests as they read now, the attack's saved weapon and situation, the dice the
attack rolled for it (imbot/attack_changes.py::after_reading) and the records as they are now. The post shows it by
running the very writes an Apply makes inside a savepoint that is rolled back, so what is shown is what is applied.
An Apply is bound to the versions of both tests and of the record as shown: anything changed since redraws the post
instead (engine/table/confirmation.py). Two parts may land: the blow on the target, and a Critical Hit the defence
strikes back on the attacker (p. 213); each is applied, or declined, by its own record's player.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from types import SimpleNamespace

from engine.storage.one_tx import one_tx
from engine.table.journal import Line
from engine.table.records import Outcome
from engine.text.i18n import Msg

from imbot import attacks, combatants, gear, gear_sheet, superiority
from imbot.attack_records import Answered, Attack, answer_shield, answer_weapon, closings, defeated
from imbot.content import content
from imbot.gear_content import DICE, parse_trait
from imbot.payments import revise
from imbot.sheet import derived, suit_change, wound_facts

APPLY, APPLY_BACK, DECLINE, DECLINE_BACK, WEAR = "apply", "apply_back", "decline", "decline_back", "apply_w"
WEAR_BACK = "apply_bw"
WHY_CLOSED = ("gm", "blast", "split", "flak", "missing_damage")  # nothing is computed as final: the post is closed once settled by hand


def _named(role):
    return content().combat["attack_traits"][role]


def _rating(traits, role):
    return gear.rating(traits, _named(role)) or 0


def _has(traits, role):
    return gear.has(traits, _named(role))


def _count(field):
    return int(DICE.fullmatch(field["protection"]).group(1)) if field else 0


class Rolled:
    """The dice the attack rolled for its result, drawn by what they are for (after_reading's order): two d10 for a
    fresh location (the target's, then a blow struck back), two for their Severities, then the fields'."""

    def __init__(self, test, fields):
        faces = [face for throw in test.history[0].throws[1:] for face in throw.faces]
        self.locations, self.severities = faces[0:2], faces[2:4]
        first = 4 + _count(fields["target"])
        self.fields = dict(target=faces[4:first], attacker=faces[first:first + _count(fields["attacker"])])

    def location(self, which):
        return self.locations[which]

    def severity(self, which):
        def dice(count, sides):
            if (count, sides) != (1, 10):
                raise ValueError("A Severity is one d10")
            return [self.severities[which]]
        return dice


@dataclass
class Part:
    """One part of the result: the lines it writes or shows, and what an Apply may do with it."""
    lines: list
    rows: list = field(default_factory=list)  # Critical Wound rows the write made
    applies: bool = False                     # something lands: offer Apply
    blocked: str | None = None                # why it cannot be applied by a press: gone, blank, gm, blast
    wear: tuple = ()                          # armour rows wear may take, when more than one could be outermost


def promised(reading, answer):
    """The sides whose Fate was burned to choose the number (p. 220): they win an opposed test by at least 1 SL."""
    sides = (("first", reading), ("second", answer))
    return tuple(name for name, side in sides if side is not None and getattr(side, "chosen", None) is not None)


def verdict(attack: Attack, reading, answer):
    """(the reading the result uses, the outcome) for both the post and the writer (pp. 211–215, 220)."""
    record = attack.record
    group, situation = record["weapon"]["group"], record["situation"]
    answered = None if answer is None or isinstance(answer, Answered) else answer
    used = reading
    if group == "melee" and attack.kind in (attacks.NONE, attacks.UNANSWERED):
        used = attacks.with_advantage(reading)  # p. 211: a target that does not oppose (unaware: counted once)
    outcome = attacks.outcome(group, used, answered, attack.kind or attacks.UNAWARE,
                              unaware=situation["unaware"], promised=promised(reading, answered))
    if record.get("forced_critical") and outcome.hit:
        outcome = outcome._replace(critical_hit=True)  # pp. 213, 215, 357. Upgrade the hit only.
    return used, outcome


def _exists(tx, character):
    return character is not None and tx.execute("SELECT 1 FROM characters WHERE character_id=?",
                                                (character,)).fetchone() is not None


def _field(tx, character):
    if combatants.card(tx, character):
        return None
    return next((piece for piece in gear_sheet.armour(tx, character)
                 if piece["protection"] and piece["powered"] and piece["worn"]), None)


def _shields(tx, character):
    """The shields the record holds: (row, name, rating) (p. 142)."""
    role = gear_sheet.armoury()["trait_roles"]["shield"]
    return [(p["armour_id"], p["name"], gear.rating(p["traits"], role) or 0) for p in gear_sheet.armour(tx, character)
            if p["worn"] and gear.has(p["traits"], role)]


def _worn(tx, character, place, rule):
    types = content().combat["defence"][rule]
    return next((piece["name"] for piece in gear_sheet.armour(tx, character)
                 if piece["worn"] and piece["type"] in types and place in gear.covers(piece, gear_sheet.armoury())), "")


def _settle_load(tx, character):
    from imbot.gear_changes import settle  # the load's conditions, as any gear write keeps them (p. 122)
    return settle(SimpleNamespace(tx=tx, character=character))


def _inflicted(weapon, out_sl, place):
    """Each condition the weapon inflicts, at its step (pp. 124, 130): [(name, step or None, until, manual)]."""
    name = _named("inflicts").casefold()
    rules = {rule["condition"]: rule for rule in content().combat.get("inflict_rules", ())
             if (weapon.get("payload") or weapon.get("entry")) in rule["weapons"]}
    out = []
    for text in weapon["traits"]:
        found, parameter = parse_trait(text)
        if found.casefold() != name or parameter not in content().conditions:
            continue
        rule = rules.get(parameter, {})
        steps = len(content().conditions[parameter]["steps"])
        stronger = (rule.get("major_from_sl") is not None and (out_sl or 0) >= rule["major_from_sl"]) or (
            rule.get("major_at") and rule["major_at"] == place)
        out.append((parameter, steps if stronger else None, content().conditions[parameter]["until"],
                    bool(rule.get("manual"))))
    return out


def _strike(call, character, amount, place, critical, weapon, field_at_attack, faces, *, cover=0, shield=None,
            pulled=False, wear=None, sl=0, hit=True):
    """One blow on ``character`` (pp. 124–125, 139–142, 211–215, W14–W19): a used shield, the field, Armour, the
    Wounds, a Critical Wound and its conditions, the conditions the weapon inflicts and the wear on the armour.
    ``shield``: (row, name, rating, braced) of the shield used against it. Returns (lines, rows, wear choices)."""
    from imbot.wound_changes import _apply_condition, take_hit  # the writes the wound commands make
    tx, data = call.tx, gear_sheet.armoury()
    traits = weapon["traits"] if weapon else ()
    lines, wounds, choices = [Line("strike", None, place, amount)], 0, ()
    rend = gear.rating(traits, data["trait_roles"]["rend"]) or 0
    goes_on, broken = True, False
    if shield is not None:
        held = next((p for p in gear_sheet.armour(tx, character)
                     if p["armour_id"] == shield[0] and p["name"] == shield[1]
                     and gear.has(p["traits"], data["trait_roles"]["shield"])), None)
        destroyed, goes_on = attacks.shield_breaks(True, rend, shield[2])
        if not held:
            lines.append(Line("shield_gone", None, shield[1]))
        if destroyed:
            broken = True
            if held:
                before = derived(tx, character)["maximum"]
                tx.execute("DELETE FROM im_armour WHERE armour_id=? AND character_id=?", (shield[0], character))
                lines += suit_change(tx, character, before, shield[1], "destroyed")
                lines += _settle_load(tx, character)
            lines.append(Line("shield_broken", shield[1], None, int(goes_on), shield[0]))
        if not goes_on:
            amount, critical = 0, False
    live = _field(tx, character)
    if amount and attacks.field_applies("attack"):
        if field_at_attack and faces:
            saved = field_at_attack
            rolled = sum(faces) + int(DICE.fullmatch(saved["protection"]).group(3) or 0)
            stopped = min(rolled, amount)
            amount, collapsed = attacks.field_stops(rolled, amount, saved["overload"])
            lines.append(Line("field", saved["name"], stopped, amount, saved["row"]))
            rule = content().combat["defence"]
            if saved.get("entry") in rule["discharge_fields"] and stopped >= rule["discharge_at"]:
                lines.append(Line("discharge", None, saved["name"]))
            if collapsed:
                changed = tx.execute("UPDATE im_armour SET powered=0, collapsed=1 WHERE character_id=? "
                                     "AND armour_id=? AND name=? AND protection=?",
                                     (character, saved["row"], saved["name"], saved["protection"])).rowcount
                lines.append(Line("field_collapsed" if changed else "field_gone", 1, 0, saved["name"], saved["row"]))
        if live and (not field_at_attack or live["armour_id"] != field_at_attack["row"]):
            lines.append(Line("field_unrolled", None, live["name"], None, live["armour_id"]))
    found = combatants.card(tx, character)
    if found:
        worn, pieces = combatants.armour_at(found)[place], ()
    else:
        counted = gear.by_location(gear_sheet.armour(tx, character), (place,), data)[place]
        worn, pieces = counted.total, counted.pieces
    # A braced shield adds its rating (p. 125) unless the blow broke it: then Damage is taken as normal (p. 142).
    braced = shield[2] if shield is not None and shield[3] and not broken else 0
    pierces, blunted = _rating(traits, "pierces"), _has(traits, "blunted")
    effective = attacks.effective_armour(worn, cover, braced, pierces=pierces, blunted=blunted)
    lines.append(Line("armour", None, effective, f"{worn}+{cover}+{braced}/{pierces}/{int(blunted)}"))
    if amount is not None and goes_on:
        wounds = max(0, amount - effective)
    if critical and wounds == 0 and (power := _worn(tx, character, place, "critical_exception")):
        lines.append(Line("critical_ignored", None, power))  # p. 140: a Critical Hit that does not Wound
        critical = False
    rows = ()
    if wounds or critical or (pulled and amount):
        more, rows = take_hit(call, character, wounds, place, critical, pulled=pulled)
        lines += more
    if hit and goes_on and (wounds or (weapon and weapon.get("damage") is None)):  # p. 124, W24: on a hit
        for name, step, until, manual in _inflicted(weapon or {"traits": ()}, sl, place):
            if manual:
                lines.append(Line("inflict_manual", None, name))
            else:
                lines += _apply_condition(tx, character, name, step, weapon["name"], until)[1]
    if attacks.wears(rend, wounds):  # p. 125, W16: only where the attack Wounded
        if found:
            new = combatants.worn_down(found, place, rend)
            tx.execute("UPDATE im_combatants SET armour=? WHERE character_id=?", (new, character))
            lines.append(Line("card_armour", found["armour"], new, rend))
        else:
            rows_now = gear_sheet.armour(tx, character)
            choices = gear.outer_choices(pieces, rows_now)
            piece = next((p for p in rows_now if p["armour_id"] == (wear if wear in choices else
                                                                     choices[0] if len(choices) == 1 else None)), None)
            if piece is None and choices:
                lines.append(Line("wear_pick", None, rend, place))
                for item in rows_now:
                    if item["armour_id"] in choices:
                        value = gear.quality_armour(item["armour"], item["qualities"], data)
                        value -= gear.rend_losses(item["rend"]).get(place, 0)
                        if value <= rend:
                            lines.append(Line("wear_risk", item["name"], value, rend, item["armour_id"]))
            elif piece:
                worn = _wear(tx, character, piece, place, rend, data)
                if weapon.get("card") and worn[0].key == "rend":
                    worn.append(Line("worn_piece", None, piece["name"], row=piece["armour_id"]))
                lines += worn
    lines += wound_facts(tx, character)[3]
    return lines, list(rows), choices


def _wear(tx, character, piece, place, rend, data):
    """The wearing trait lowers one piece where it struck (p. 125); a piece worn to 0 there is destroyed."""
    losses = gear.rend_losses(piece["rend"])
    losses[place] = losses.get(place, 0) + rend
    left = gear.quality_armour(piece["armour"], piece["qualities"], data) - losses[place]
    if left <= 0:
        before = derived(tx, character)["maximum"]
        tx.execute("DELETE FROM im_armour WHERE armour_id=?", (piece["armour_id"],))
        return [Line("armour_destroyed", piece["name"], None, rend, piece["armour_id"]),
                *suit_change(tx, character, before, piece["name"], "destroyed"), *_settle_load(tx, character)]
    text = "; ".join(f"{p} {n}" for p, n in losses.items())
    tx.execute("UPDATE im_armour SET rend=? WHERE armour_id=?", (text, piece["armour_id"]))
    return [Line("rend", piece["rend"], text, rend, piece["armour_id"])]


def _shield_of(tx, attack, kind):
    saved = answer_shield(tx, attack)
    if saved:
        braced = attacks.braced(kind) and attack.record["weapon"]["group"] != "melee"
        return saved["row"], saved["name"], saved["rating"], braced


def _unready(tx, character, name, lines):
    if not _exists(tx, character):
        return Part([*lines, Line("gone", None, name)], blocked="gone")
    if derived(tx, character)["maximum"] is None:
        return Part([*lines, Line("blank", None, name)], blocked="blank")


def target_part(call, attack: Attack, reading, answer, rolled, *, wear=None):
    """The blow on the target, as the post shows it and its Apply writes it."""
    tx, record = call.tx, attack.record
    weapon, situation = record["weapon"], record["situation"]
    used, out = verdict(attack, reading, answer)
    lines = [Line("attack", None, attack.first, attack.kind, attack.second),
             Line("outcome", None, out.why, out.sl, out.margin)]
    if used is not reading:
        lines.append(Line("read", None, used.number, used.final.score))  # the reading the result uses (p. 211)
    if problem := _unready(tx, attack.target, record["target_name"], lines):
        return problem
    shield = _shield_of(tx, attack, attack.kind or "")
    if shield and out.winner == "second" and gear.rating(weapon["traits"], gear_sheet.armoury()["trait_roles"]["rend"]):
        lines.append(Line("shield_manual", None, shield[1]))
        shield = None  # the table decides if it took a blow (p. 142)
    blast = _has(weapon["traits"], "blast")
    # A later defeat closes only an outstanding hit or GM decision. A miss keeps its original result.
    if (blast or out.winner == "gm" or out.hit or out.critical_hit) and defeated(tx, attack.target):
        return Part([], blocked="defeated")
    flak = weapon.get("explosive") and (blast or _has(weapon["traits"], "spread"))
    if flak:
        lines.append(Line("flak", None, 1))
    if blast:
        return Part([Line("blast", None, 1), *lines], blocked="blast")
    if out.why == "dodge_tie":
        return Part(lines, blocked="gm")
    if out.winner == "gm":  # the GM names the winner (the outcome line says so once); the Criticals stand
        if not out.critical_hit:
            return Part(lines, blocked="gm")
    if out.why == "dodged" and attacks.critical(used):
        lines.append(Line("dodged_critical", None, 1))  # p. 212 against p. 213: the GM decides
    if not (out.hit or out.critical_hit):
        return Part(lines)
    place, units, fresh = attacks.location_for(
        used.number, reading.location or situation["location"], out.critical_hit, lambda: rolled.location(0),
        content().location_for)
    lines.append(Line("struck", units, place, int(fresh)))
    if weapon.get("split"):
        return Part([*lines, Line("split", None, weapon["name"])], blocked="split")
    amount = attacks.damage(weapon["damage"], out.sl, volley=weapon["volley"],
                            overcharge=weapon["overcharge"]) if out.hit else 0
    group = weapon["group"]
    cover = 0
    if group != "melee" and situation["cover"] and not _has(weapon["traits"], "flame"):
        if situation["location"] and situation.get("exposed"):
            lines.append(Line("cover_bypassed", None, situation["cover"]))  # p. 210: an exposed part is aimed at
        else:
            cover = content().combat["cover"].get(situation["cover"], 0)
    lines.append(Line("damage", None, amount, weapon["damage"]))
    spread = _has(weapon["traits"], "spread") or _has(weapon["traits"], "flame")  # p. 124: a Flamer has Spread
    if spread or situation["volley"] == "spread":
        both = spread and situation["volley"] == "spread"
        lines.append(Line("spread", None, amount if both else attacks.half(amount), int(both)))  # W21, W22
    if flak and _worn(tx, attack.target, place, "flak_types"):
        return Part(lines, blocked="flak")
    more, rows, choices = _strike(
        SimpleNamespace(tx=tx, dice=rolled.severity(0), character=attack.target), attack.target, amount, place,
        out.critical_hit and not situation["pull"], weapon, record["fields"]["target"], rolled.fields["target"],
        cover=cover, shield=shield, pulled=situation["pull"], wear=wear, sl=out.sl, hit=out.hit)
    lines += more
    if situation["pull"]:
        lines.append(Line("pulled", None, 1))
    return Part(lines, rows, True, None, _unresolved(choices, wear))


def _unresolved(choices, wear):
    if wear is not None:
        return () if len(choices) > 1 and wear in choices else (wear,)
    return choices if len(choices) > 1 else ()


def back_part(call, attack: Attack, reading, answer, rolled, *, wear=None):
    """A Melee defence's Critical strikes back at the attacker (p. 213, W3), or None."""
    tx = call.tx
    used, out = verdict(attack, reading, answer)
    if not out.retaliation:
        return None
    lines = [Line("attack", None, attack.first, "back", attack.second)]
    theirs = answer_weapon(tx, attack.second, attack.target)
    if problem := _unready(tx, attack.attacker, reading_name(attack), lines):
        return problem
    if not theirs or (theirs["damage"] is None and not _has(theirs["traits"], "inflicts")):
        return Part([*lines, Line("missing_damage", None, 1)], blocked="missing_damage")
    if theirs.get("split"):
        return Part([*lines, Line("split", None, theirs["name"])], blocked="split")
    amount = attacks.damage(theirs["damage"], out.margin) if out.defender_won else 0
    place = answer.location or content().location_for(rolled.location(1) % 10)
    lines.append(Line("retaliation", None, place, amount))
    more, rows, choices = _strike(SimpleNamespace(tx=tx, dice=rolled.severity(1), character=attack.attacker),
                            attack.attacker, amount or 0, place, True, theirs, attack.record["fields"]["attacker"],
                            rolled.fields["attacker"], wear=wear, sl=out.margin, hit=out.defender_won)
    return Part([*lines, *more], rows, True, wear=_unresolved(choices, wear))


def reading_name(attack):
    return attack.attacker_name or ""


def pending(tx, attack: Attack, first_test, reading, answer, *, wear=None):
    """Both parts as they would be applied now, without writing anything: {"target": Part, "back": Part or None}."""
    rolled = Rolled(first_test, attack.record["fields"])
    parts = dict(target=None, back=None)
    done = closings(tx, attack)
    for which, build in (("target", target_part), ("back", back_part)):
        if not done[which]:
            with one_tx(tx, dry=True) as dry:
                parts[which] = build(SimpleNamespace(tx=dry), attack, reading, answer, rolled, wear=wear)
    return parts


def apply(call, attack: Attack, first_test, reading, answer, key):
    """Apply (or decline) one part, on the presser's own record: the target's blow, or the blow struck back."""
    done = closings(call.tx, attack)
    back = key in (APPLY_BACK, DECLINE_BACK, "manual_back") or key.startswith(WEAR_BACK)
    if done["back" if back else "target"]:
        return Outcome("refused", Msg("attack_already_applied"))
    owner = attack.attacker if back else attack.target
    if call.character != owner:
        return Outcome("refused", "unavailable")
    line = Line("attack", None, attack.first, "back" if back else "target", attack.second)
    if key in (DECLINE, DECLINE_BACK):
        call.journal.event("attack_declined", owner, lines=(line,))
        return Outcome("done")
    rolled = Rolled(first_test, attack.record["fields"])
    prefix = WEAR_BACK if back else WEAR
    wear = int(key[len(prefix):]) if key.startswith(prefix) and key[len(prefix):].isdecimal() else None
    build = back_part if back else target_part
    part = build(call, attack, reading, answer, rolled, wear=wear)
    if key in ("manual", "manual_back") and part and part.blocked in WHY_CLOSED:
        # Keep the reason the GM took over, even if the equipment is changed later. The first line identifies
        # this part for closings, including a Zone result whose instructions lead the display.
        saved = (line, *(item for item in part.lines if item.key != "attack"))
        call.journal.event("attack_manual", owner, lines=saved)
        return Outcome("done")
    if part is None or not part.applies or part.blocked or part.wear:
        return Outcome("refused", Msg("attack_nothing_to_apply"))
    superiority.receipt(call.tx, first_test, owner, part.lines)
    if back:  # the event kinds are written out, as the proof's inventory reads them
        event = call.journal.event("attack_back", owner, lines=tuple(part.lines))
    else:
        event = call.journal.event("attack", owner, lines=tuple(part.lines))
    for row in part.rows:
        call.tx.execute("UPDATE im_critical_wounds SET event_id=? WHERE critical_id=?", (event, row))
    revise(call.tx, owner)
    return Outcome("done")
