"""What the table reads about an attack: the attack, the answer and its result, pending or closed.

The attack test's first reading saved the weapon, the target and the situation; the answer's saved how it answered.
A pending result is computed as its Apply would write it (imbot/attack_apply.py::pending); a closed one is read from
the events that closed it. Names are the ones the attack saved, so an old attack reads the same after the sheets have
been renamed.
"""
from __future__ import annotations

import json

from engine.table import shown_ids
from engine.table import results
from engine.table.records import Result, Section
from engine.text.i18n import render
from engine.text.post_text import escape_markdown

from imbot import attack_apply, attack_records, attacks, combatants
from imbot.attack_records import Answered
from imbot.content import content
from imbot.sheet import FACTS, condition_label, fact_text, suit_text
from imbot.wound_text import sheet_name, tell_event as wound_lines

__all__ = ("Answered", "answer_result", "verdict", "summary", "answer_line", "sections", "tell_event", "fumbles_of")


def answer_result(record):
    first = record.history[0].record
    kind = first["answer"]["kind"]
    return Result(record.id, record.version, False, _answer_word(kind), True, (), Answered(kind))


def _answer_word(kind):
    base = attacks.parse(kind)[0]
    return render({attacks.NONE: "answer_none", attacks.UNANSWERED: "answer_unanswered", "brace": "answer_brace",
                   }.get(base, "answer_none"))


def verdict(attack, sides, kind):
    """(winner, by, margin) as the engine's comparison wants it, read as the result reads it (pp. 211–212)."""
    found = attack_records.Attack(0, attack, None, attack["target"], 0, "answered", 0, kind)
    answer = sides[1].detail
    _, out = attack_apply.verdict(found, sides[0].detail, None if isinstance(answer, Answered) else answer)
    if out.winner == "gm":
        return "gm", "tie", None
    margin = out.margin if out.margin is not None else (out.sl or 0)
    return out.winner, "attack_" + out.why, margin


def summary(attack, *, visible=True):
    """The attack's own line: weapon, target and what was ticked."""
    weapon, situation = attack["weapon"], attack["situation"]
    ticked = [render("opt_" + key) for key in ("aim", "charge", "burst", "overcharge", "unaware", "pull")
              if situation[key]]
    if situation["volley"]:
        ticked.append(render("attack_volley_" + situation["volley"]))
    for key in ("distance", "cover", "location"):
        if situation[key]:
            ticked.append(f"{render('opt_' + key)}: {escape_markdown(situation[key])}")
    if situation.get("exposed"):
        ticked.append(render("opt_exposed"))
    if visible:
        damage = render("gear_damage", written=weapon["written"], total="" if weapon["damage"] is None else
                        render("gear_damage_total", total=weapon["damage"]))
        key = "attack_line"
    else:
        damage, key = "", "attack_card_weapon"
    out = [render(key, weapon=escape_markdown(weapon["name"]), damage=damage,
                  target=escape_markdown(attack["target_name"]), id=attack["target"])]
    if attack.get("card"):
        out.append(render("npc_manual"))
        if weapon["traits"]:
            names = ", ".join(t.split(" (")[0] for t in weapon["traits"])
            out.append(render("npc_traits", traits=escape_markdown(names)))
    if weapon.get("payload_name"):
        out.append(render("attack_payload_line", name=escape_markdown(weapon["payload_name"])))
    if ticked:
        out.append(" · ".join(ticked))
    if visible and attack.get("auto_sl"):
        out.append(render("attack_auto_sl", sl=attack["auto_sl"]))
    if visible and weapon["uses"]:
        out.append(render("attack_rounds_used", rounds=weapon["uses"]))
    if visible and weapon.get("thrown"):
        out.append(render("attack_thrown", weapon=escape_markdown(weapon["name"])))
    if situation["charge"]:
        out.append(render("attack_charge_note"))  # p. 207
    if situation["pull"]:
        out.append(render("attack_pull_note"))  # p. 215
    return out


def answer_line(record, *, visible=True):
    answer = record.history[0].record.get("answer", {})
    kind = answer.get("kind")
    if kind is None:
        return None
    weapon = answer.get("weapon")
    base = attacks.parse(kind)[0]
    if weapon:
        text = render("answer_with_weapon", weapon=escape_markdown(weapon["name"]))
    else:
        text = render({"melee": "answer_melee_word", attacks.UNARMED: "answer_unarmed", "brace": "answer_brace",
                       "dodge_brace": "answer_dodge"}.get(base, "answer_" + base if base in (
                           attacks.DODGE, attacks.NONE, attacks.UNANSWERED) else "answer_none"))
    shield = answer.get("shield")
    if visible and shield:
        text = render("answer_with_shield", answer=text, shield=escape_markdown(shield["name"]))
        if attacks.braced(kind):
            text += render("answer_braced") + " " + render("attack_brace_limit")
    return render("answer_line", how=text)


def _weapon_visible(tx, attack, back, viewer, place):
    # A defence owns the counterblow's weapon, even after it has been replaced.
    if back:
        weapon = attack_records.answer_weapon(tx, attack.second, attack.target)
        if not attack.record.get("card") and (not weapon or not weapon.get("card")):
            return True
    elif not attack.record.get("card"):
        return True
    return combatants.may_see_numbers(tx, attack.target if back else attack.attacker, viewer, place)


def _project(tx, lines, owner, name, visible, source_visible, viewer=None, place="channel"):
    """A player can see their own wounds without receiving the other side's weapon arithmetic."""
    describe = _details if visible else _visible_effects
    if source_visible:
        return describe(tx, lines, owner, name)
    own = place == "private" and viewer and viewer.user in results.holder(tx, owner)[0]
    withheld = {"damage", "spread", "retaliation", "armour", "field", "wear_pick", "rend", "card_armour",
                "wear_risk", "excess", "severity_roll", "wounds"}
    if not visible:
        withheld.remove("wounds")  # _visible_effects needs the change to distinguish a hit from a stopped blow
    withheld.add("worn_piece")
    out = describe(tx, [item for item in lines if item["key"] not in withheld], owner, name)
    for item in lines:
        if visible and item["key"] == "armour":
            # The target can inspect its own protection, without the attacker's penetration rating.
            worn = item["asked"].partition("/")[0].partition("+")[0]
            out.append(render("cast_value", field=render("card_armour"), value=render("attack_armour_base", value=worn)))
        if visible and item["key"] == "wounds":
            if own:
                out.append(render("npc_balance", name=name, old=item["old"], new=item["new"]))
            elif item["old"] != item["new"]:
                out.append(render("card_hit", name=name))
        if own and item["key"] == "worn_piece":
            out.append(render("npc_worn", piece=escape_markdown(item["new"])))
        if item["key"] == "retaliation":
            out.append(render("npc_back", place=escape_markdown(item["new"])))
        elif item["key"] == "spread":
            out.append(render("npc_spread"))
    return out


def _visible_effects(tx, lines, owner, name):
    """Only observations. New journal details remain private unless explicitly included here."""
    public = ("outcome", "read", "tie", "blast", "gm", "dodged_critical", "pulled", "struck", "damage",
              "spread", "retaliation", "gone", "blank", "inflict_manual", "missing_damage", "split",
              "sup_record_gain", "sup_record_loss")
    out = _details(tx, [line for line in lines if line["key"] in public], owner, name)
    keys = {line["key"] for line in lines}
    if "critical" in keys:
        out.append(render("card_hard", name=name))
    elif any(line["key"] == "wounds" and line["new"] > line["old"] for line in lines):
        out.append(render("card_hit", name=name))
    elif "strike" in keys and "condition" not in keys:
        out.append(render("card_stopped"))
    for line in lines:
        if line["key"] == "condition":
            out += _wound_line(tx, line, lines, owner, name)
    if "defeated" in keys:
        out.append(render("card_defeated", name=name))
    return out


def _details(tx, lines, owner, name):
    """A part of the result, in order: how it was read, where it struck, the Damage, the field, Armour, the Wounds
    and what they brought, a blow dealt back, and the steps the GM takes by hand."""
    out = []
    for line in lines:
        key, new = line["key"], line["new"]
        if key in ("sup_record_gain", "sup_record_loss"):
            out.append(render(key))
        elif key == "outcome":
            out.append(render("attack_" + new, sl=line["asked"] or 0, margin=line["row"] or 0))
        elif key == "read":
            out.append(render("attack_read", number=f"{new % 100:02d}", sl=line["asked"]))
        elif key in ("tie", "blast", "gm", "flak", "dodged_critical", "pulled"):
            out.append(render("attack_" + (key if key != "gm" else new)))
            if key == "blast":
                out.append(render("attack_blast_effect"))
        elif key in ("split", "shield_manual", "shield_gone", "discharge"):
            out.append(render("attack_" + key, name=escape_markdown(new)))
        elif key == "field_gone":
            out.append(render("attack_field_gone", name=escape_markdown(line["asked"])))
        elif key == "missing_damage":
            out.append(render("attack_missing_damage"))
        elif key == "wear_risk":
            out.append(render("attack_wear_risk", name=escape_markdown(line["old"]), value=new))
        elif key == "struck":
            out.append(render("attack_location_rolled" if line["row"] else "attack_location", place=escape_markdown(
                new), units=escape_markdown(line["old"] or new)))
        elif key == "damage":
            out.append(render("attack_damage", amount="—" if new is None else new))
        elif key == "spread":
            out.append(render("attack_spread_full" if line["asked"] else "attack_spread", amount=new))
        elif key == "cover_bypassed":
            out.append(render("attack_cover_bypassed", cover=escape_markdown(new)))
        elif key == "field":
            out.append(render("attack_field", name=escape_markdown(line["old"] or "Field"), rolled=new, left=line["asked"]))
        elif key == "field_unrolled":
            out.append(render("attack_field_unrolled", name=escape_markdown(new)))
        elif key == "field_collapsed":
            out.append(render("attack_field_collapsed", name=escape_markdown(line["asked"])))
        elif key == "armour":
            out.append(render("attack_armour", armour=new, parts=_parts(line["asked"])))
        elif key == "shield_broken":
            out.append(render("attack_shield_broken" if line["asked"] else "attack_shield_stopped",
                              name=escape_markdown(line["old"])))
        elif key == "worn_piece":
            out.append(render("npc_worn", piece=escape_markdown(new)))
        elif key in ("rend", "card_armour"):
            out.append(render("attack_rend", rend=line["asked"], worn=escape_markdown(new)))
        elif key.startswith("suit_"):
            out.append(suit_text(line))
        elif key == "armour_destroyed":
            out.append(render("attack_armour_destroyed", name=escape_markdown(line["old"])))
        elif key == "wear_pick":
            out.append(render("attack_wear_pick", rend=new, place=escape_markdown(line["asked"])))
        elif key == "critical_ignored":
            out.append(render("attack_critical_ignored", armour=escape_markdown(new)))
        elif key == "inflict_manual":
            out.append(render("attack_inflict_manual", condition=escape_markdown(new)))
        elif key == "pulled_pain":
            out.append(render("attack_pulled_pain", name=name))
        elif key == "retaliation":
            out.append(render("attack_retaliation", place=escape_markdown(new), amount=line["asked"] if line["asked"] is not None else "—"))
        elif key in ("gone", "blank"):
            out.append(render("attack_" + key, name=escape_markdown(new)))
        elif key in ("strike", "attack"):
            continue
        else:
            out += _wound_line(tx, line, lines, owner, name)
    return out


def _parts(text):
    armour, _, rest = text.partition("/")
    pierces, _, blunted = rest.partition("/")
    base, cover, shield = (armour.split("+") + ["0", "0"])[:3]
    out = [render("attack_armour_base", value=base)]
    if shield != "0":
        out.append(render("attack_armour_shield", value=shield))
    if pierces not in ("", "0"):
        out.append(render("attack_armour_pierced", value=pierces))
    if blunted == "1":
        out.append(render("attack_armour_doubled"))
    if cover != "0":
        out.append(render("attack_armour_cover", value=cover))
    return ", ".join(out)


def _wound_line(tx, line, lines, owner, name):
    """A wound, Critical Wound, condition or fact line, as the wound History says it."""
    if line["key"] in FACTS:
        return [fact_text(line["key"], line["new"], line["asked"])]
    if line["key"] == "condition":
        label = escape_markdown(condition_label(line["asked"], line["new"]))
        return [render("condition_gained", name=label)]
    if line["key"] in ("wounds", "severity_roll", "critical", "excess", "settled", "location_roll", "further",
                       "further_if", "cause", "durations"):
        if line["key"] == "wounds":
            if not line["asked"] and line["old"] == line["new"]:
                return []  # a Critical Wound alone: no Wounds to tell
            return wound_lines(tx, "damage", owner, [line, *(i for i in lines if i["key"] == "maximum")], None,
                               "channel", name=name)
        if line["key"] == "critical":
            return wound_lines(tx, "critical", owner, [i for i in lines if i["key"] in ("critical", "location")
                                                       and i["row"] == line["row"]], None, "channel", name=name)
        return wound_lines(tx, "damage", owner, [line], None, "channel", name=name)
    return []


RETIRED = ("attack_archived", "attack_deleted", "attack_manual_archived", "attack_manual_deleted")


def _closing(kind, lines, name):
    if kind in ("attack_declined", "attack_manual", "attack_abandoned", *RETIRED):
        return render(kind, name=name)
    return render("attack_applied", name=name)


def _status(part, name, card, shown):
    if part.blocked in attack_apply.WHY_CLOSED:
        return render("attack_pending_card_manual" if card else "attack_pending_by_hand", name=name)
    if part.blocked == "defeated":
        return render("attack_defeated", name=name)
    if part.blocked == "blank":
        return render("attack_pending_blank_hint", name=name, id=shown)
    if part.blocked == "gone":
        return render("attack_closed_gone")
    if not part.applies:
        return render("attack_nothing_lands")
    if part.wear:
        return render("attack_card_wear" if card else "attack_pending_wear", name=name)
    return render("attack_pending_card" if card else "attack_pending", name=name)


def _lines(raw):
    """A pending part's lines as History reads them. Its Critical Wound has no number yet: the row its preview made
    was rolled back."""
    return [dict(key=l.key, old=l.old, new=l.new, asked=l.asked,
                 row=None if l.key in ("critical", "location") else l.row) for l in raw]


def sections(tx, attack, first_test, reading, answer, match, viewer, *, post=None, place="channel"):
    """The card's sections for an attack: what is awaited, or the result (pending, applied, declined). Drawn in full
    on the newest post; the attack's own post, once answered, points there."""
    numbers = shown_ids.shown_many(tx, (n for n in (attack.first, attack.second) if n))
    title = render("attack_result_title")
    done = attack_records.closings(tx, attack)
    card = combatants.card(tx, attack.target)
    defeated = not done["target"] and attack_records.defeated(tx, attack.target)
    if defeated and not attack.decided:
        return (Section(title, (render("attack_defeated", name=escape_markdown(attack.record["target_name"])),)),)
    if not attack.decided:
        name = escape_markdown(attack.record["target_name"])
        if match and attack.record.get("card"):
            assigned = results.settlement(tx, results.contest(tx, attack.contest, 0))
            if not results.holder(tx, attack.target)[0]:
                return (Section(title, (assigned[1],)),)
            who = "npc_player"
            if card:
                who = "npc_managers" if results.named_campaign(tx, attack.target, contest=attack.contest) else "npc_maker"
            key = "npc_wait_over"
            if match.state == "open":
                key = "npc_wait"
            text = render(key, who=render(who, name=name), until=match.until, id=numbers[attack.first], rule=assigned[1])
        elif match is not None and match.state == "open":
            key = "attack_waiting_card" if card else "attack_waiting"
            if card and results.named_campaign(tx, attack.target, contest=attack.contest):
                key = "cast_waiting_card"
            text = render(key, name=name, until=match.until, id=numbers[attack.first])
        else:
            text = render("attack_unanswered_waiting", id=numbers[attack.first])
        return (Section(title, (text,)),)
    if post == attack.first and attack.second is not None and place == "channel":
        return (Section(title, (render("attack_see_answer", id=numbers[attack.second]),)),)
    parts = attack_apply.pending(tx, attack, first_test, reading, answer) if not all(done.values()) else {}
    names = {"target": escape_markdown(attack.record["target_name"]),
             "back": escape_markdown(attack.attacker_name or render("attack_attacker"))}
    owners = {"target": attack.target, "back": attack.attacker}
    out = []
    warn = not defeated and not any(done.values())
    for which in ("target", "back"):
        closed, part = done[which], parts.get(which)
        if not closed and part is None:
            continue
        owner, name = owners[which], names[which]
        is_card = combatants.card(tx, owner) is not None
        visible = combatants.may_see_numbers(tx, owner, viewer, place)
        source_visible = _weapon_visible(tx, attack, which == "back", viewer, place)
        if closed:
            _, kind, lines = closed
            if is_card and kind == "attack_declined":
                text = []
                if which == "target":
                    _, outcome = attack_apply.verdict(attack, reading, answer)
                    text.append(render("attack_" + outcome.why, sl=outcome.sl or 0, margin=outcome.margin or 0))
                text.append(render("attack_card_declined", name=name))
            else:
                text = [] if kind in ("attack_declined", "attack_abandoned", *RETIRED) else _project(
                    tx, lines, owner, name, visible, source_visible, viewer, place)
                text.append(_closing(kind, lines, name))
            pending_title = False
        else:
            number = attack.second or attack.first
            text = _project(tx, _lines(part.lines), owner, name, visible, source_visible, viewer, place)
            status = _status(part, name, is_card, numbers[number])
            if part.blocked == "gm" and results.named_campaign(tx, owner, attack.first, key="manual"):
                text = [render("cast_tie") if line == render("attack_tie") else line for line in text]
                status = render("cast_tie_card" if is_card else "cast_tie_sheet", name=name)
            elif part.applies and results.named_campaign(tx, owner, attack.first, key="apply"):
                status = render("npc_pending" if is_card else "cast_pending_wear" if part.wear else "cast_pending",
                                name=name)
            elif (is_card and part.blocked in attack_apply.WHY_CLOSED
                  and results.named_campaign(tx, owner, attack.first, key="manual")):
                status = render("npc_manual_close", name=name)
            text.append(status)
            pending_title = part.applies or part.blocked in attack_apply.WHY_CLOSED + ("blank",)
            if pending_title and not visible:
                text.append(render("attack_card_copy", id=numbers[number]))
        heading = title if which == "target" else render("attack_back_title")
        if pending_title and warn:
            _, outcome = attack_apply.verdict(attack, reading, answer)
            if ((reading.chosen is not None and outcome.critical_hit)
                    or (getattr(answer, "chosen", None) is not None and outcome.retaliation)):
                text.append(render("attack_location_choice"))
            text.append(render("attack_fate_end" if attack.second else "attack_fate_single"))
            warn = False
        if pending_title:
            heading = render("attack_pending_title", title=heading)
        out += _split(heading, text)
    return tuple(out)


FIELD = 1000  # one field of a card holds 1024 characters: a long result goes on in a field of its own


def _split(heading, lines):
    """A part in whole lines, as many fields as it needs, so no consequence is cut off."""
    out, chunk = [], []
    for line in lines:
        if chunk and sum(len(item) + 1 for item in chunk) + len(line) > FIELD:
            out.append(Section(heading if not out else render("attack_continued", title=heading), tuple(chunk)))
            chunk = []
        chunk.append(line)
    out.append(Section(heading if not out else render("attack_continued", title=heading), tuple(chunk)))
    return out


def fumble_lines(tx, owner, lines, shown):
    """A follow-up Fumble roll on an attack's side (pp. 125, 213, 355, W33)."""
    out = []
    for line in lines:
        key = line["key"]
        if key == "fumble_of":
            out.append(render("attack_fumble_of", id=shown[line["new"]], weapon=escape_markdown(line["asked"] or "—")))
        elif key == "reliable":
            out.append(render("attack_reliable_kept" if line["new"] >= 4 else "attack_reliable_failed",
                              roll=line["new"], trait=escape_markdown(content().combat["attack_traits"]["reliable"])))
        elif key == "fumble":
            out += wound_lines(tx, "fumble", owner, [line], None, "channel")
        elif key == "unstable":
            out.append(render("attack_unstable", roll=line["new"], damage="—" if line["asked"] is None else
                              line["asked"], trait=escape_markdown(content().combat["attack_traits"]["unstable"])))
        elif key == "destroyed":
            out.append(render("attack_destroyed_" + line["asked"], weapon=escape_markdown(line["new"])))
        elif key in ("jam", "spent", "weapon_gone"):
            out.append(render("attack_" + key, name=escape_markdown(line["new"])))
            if key == "spent":
                attack = attack_records.of_test(tx, lines[0]["new"])
                if attack and attack.record["weapon"].get("spent_unstable"):
                    out.append(render("attack_launcher_loss"))
        elif key == "lost_one":
            out.append(render("attack_lost_one", name=escape_markdown(line["asked"]), old=line["old"], new=line["new"]))
        elif key == "removed":
            out.append(render("attack_weapon_removed", weapon=escape_markdown(line["old"])))
    from imbot.gear_changes import tell_event as gear_lines
    out += gear_lines(tx, owner, [item for item in lines if item["key"].startswith("load")
                                  or item["key"] == "condition"])
    return out


def _card_saved(tx, owner, lines):
    changed = ", ".join(render("card_" + line["key"][5:]) for line in lines if line["key"].startswith("card_"))
    return render("card_saved", name=sheet_name(tx, owner), fields=changed)


def public_event(tx, kind, owner, lines):
    """History has the same audience as the result, including when the maker triggered a channel post."""
    if kind == "condition" and lines and lines[-1]["key"] == "resolution":
        return wound_lines(tx, kind, owner, lines, None, "channel")
    if kind == "card":
        return [_card_saved(tx, owner, lines)]
    if kind not in attack_records.CLOSING and kind not in ("damage", "critical", "condition"):
        return []
    name = sheet_name(tx, owner)
    if kind == "attack_declined":
        return [render("attack_card_declined", name=name)]
    out = _project(tx, lines, owner, name, False, _source_visible(tx, lines, None, "channel"))
    if kind in attack_records.CLOSING:
        out.append(_closing(kind, lines, name))
    return out


def _source_visible(tx, lines, viewer, place):
    first = next((item for item in lines if item["key"] == "attack"), None)
    if first and (attack := attack_records.of_test(tx, first["new"])):
        return _weapon_visible(tx, attack, first["asked"] == "back", viewer, place)
    return True


def tell_event(tx, kind, owner, lines, refs, viewer=None, place="channel"):
    """History lines for an attack's events and a combatant card's."""
    if kind == "attack_fumble":
        return [render("wound_whose", name=sheet_name(tx, owner), line=line) for line in fumble_lines(tx, owner, lines, refs)]
    if kind == "card":
        out = [_card_saved(tx, owner, lines)]
        for line in lines:
            if line["key"] == "card_wounds":
                out.append(render("card_lowered", old=line["old"], new=line["new"]))
            if line["key"] == "card_allowance" and line["new"] is None:
                out.append(render("card_cleared", old=line["old"]))
        return out
    if kind == "attack_fired":
        return [render("wound_whose", name=sheet_name(tx, owner), line=render(
            "attack_fired_line", rounds=line["asked"], left=line["new"]) if line["key"] == "loaded" else render(
            "attack_thrown_line", weapon=escape_markdown(line["asked"]), left=line["new"]))
            for line in lines if line["key"] in ("loaded", "thrown")]
    first = next((line["new"] for line in lines if line["key"] == "attack"), None)
    row = tx.execute("SELECT record FROM test_versions WHERE test_id=? AND version=1", (first,)).fetchone()
    attack = json.loads(row[0]).get("attack") if row else None
    if attack is None:
        return [render("attack_unreadable")]
    name = sheet_name(tx, owner)
    shown = [render("attack_line_short", target=name, id=refs[first]),
             *_project(tx, lines, owner, name, True, _source_visible(tx, lines, viewer, place), viewer, place)]
    if kind == "attack_declined" and combatants.card(tx, owner):
        shown.append(render("attack_card_declined", name=name))
    elif kind in ("attack_declined", "attack_manual"):
        shown.append(_closing(kind, lines, name))
    return shown


def fumbles_of(tx, test, reading):
    """The Fumble rolled as a follow-up on this side, as its card shows it."""
    rolled = attack_records.fumbles(tx, test.id, test.character)
    weapon = test.history[0].record.get("attack", {}).get("weapon")
    if (weapon and not rolled and attacks.fumble(reading) and attack_apply._has(weapon["traits"], "unstable")
            and not weapon.get("thrown") and not weapon.get("spent_unstable")):
        return [render("attack_fumble_risk", name=escape_markdown(weapon["name"]))]
    return [line for _, lines in rolled
            for line in fumble_lines(tx, test.character, lines, {test.id: test.shown})]
