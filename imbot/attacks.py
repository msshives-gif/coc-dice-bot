"""The attack as arithmetic (core pp. 124–125, 142, 204, 207, 210–215, 317). W numbers identify table rulings.

Nothing here reads the database. A side's reading is imbot/rules.py::Reading; a weapon is the snapshot the attack
test saved (imbot/attack_changes.py::snapshot). The bot does the arithmetic and the bookkeeping; what the book leaves
to the GM is shown, not decided.

The owner's rulings of 23 Dec (the text where it is clear, the licensed reading where it is not) are each one
function here: dodge (W7), effective_armour (W14), field_applies (W19), shield_breaks (W17) and wears (W16).
"""
from __future__ import annotations

import re
from math import ceil
from typing import NamedTuple

from imbot.rules import compare, evaluate, Inputs


# The kinds of answer a target may give (imbot/attack_changes.py offers them as "answer_<kind>"). A shield is part
# of the answer that uses it, so the one used is the one a wearing attack breaks (p. 142, W17).
DODGE, NONE, UNARMED, UNANSWERED, UNAWARE = "dodge", "none", "unarmed", "unanswered", "unaware"
MELEE = "m"        # m<weapon row>, and m<weapon row>s<shield row> with a shield; a combatant card's own is "m0"
CARD_MELEE = MELEE + "0"
SHIELDED = "us"    # us<shield row>: unarmed, with a shield
BRACE = "b"        # b<shield row>: brace that shield against a ranged attack
DODGE_BRACE = "db"  # db<shield row>: dodge with that shield braced
KIND_LIMIT = 13    # an offer key is "answer_" + the kind, 20 characters at most
_KIND = re.compile(r"m(\d+)(?:s(\d+))?|us(\d+)|b(\d+)|db(\d+)")


def parse(kind):
    """(what kind of answer, its weapon row or None, its shield row or None)."""
    found = _KIND.fullmatch(kind or "")
    if not found:
        return kind, None, None
    weapon, with_shield, unarmed, brace, dodge_brace = found.groups()
    if weapon is not None:
        return "melee", int(weapon), int(with_shield) if with_shield else None
    if unarmed is not None:
        return UNARMED, None, int(unarmed)
    return ("brace", None, int(brace)) if brace is not None else ("dodge_brace", None, int(dodge_brace))


def is_melee_answer(kind):
    """An answer made with the Melee skill (p. 211): a weapon or unarmed, with or without a shield."""
    return parse(kind)[0] in ("melee", UNARMED)


def is_dodge(kind):
    return parse(kind)[0] in (DODGE, "dodge_brace")


def shield_row(kind):
    return parse(kind)[2]


def braced(kind):
    return parse(kind)[0] in ("brace", "dodge_brace")


def kinds(group, aware, *, melee_weapons=(), dodge=True, melee=True, shields=(), brace=True):
    """Which answers the target has (pp. 142, 211–212), as (kind, weapon label, shield name): a melee attack is
    opposed with Melee (each melee weapon, or unarmed, each with or without a held shield) or dodged, or not at all;
    a ranged attack may be dodged or not, and a held shield braced against it where that is allowed (``brace``);
    an unaware target has none. Dodge and No defence come first, so they stay on the first page."""
    if not aware:
        return ()
    out = [(DODGE, "", "")] if dodge else []
    if group == "melee":
        out.append((NONE, "", ""))
        if melee:
            for row, label in melee_weapons or ((None, ""),):
                plain = UNARMED if row is None else f"{MELEE}{row}"
                out.append((plain, label, ""))
                for shield, name in shields if row != 0 else ():
                    out.append((f"{SHIELDED}{shield}" if row is None else f"{MELEE}{row}s{shield}", label, name))
        return tuple(kind for kind in out if len(kind[0]) <= KIND_LIMIT)
    if brace:
        if dodge:
            out += [(f"{DODGE_BRACE}{shield}", "", name) for shield, name in shields]
        out += [(f"{BRACE}{shield}", "", name) for shield, name in shields]
    out.append((NONE, "", ""))
    return tuple(kind for kind in out if len(kind[0]) <= KIND_LIMIT)


def critical(reading):
    """A double with positive SL (+0 counts) on an attack test is a Critical (p. 213)."""
    return reading.double and reading.final.passed


def fumble(reading):
    """A double with negative SL (−0 counts) is a Fumble (p. 213); so are 99 and 00 (p. 188)."""
    return (reading.double and not reading.final.passed) or reading.fumble


def with_advantage(reading, more=1):
    """The same dice read with one more Advantage source. A target that makes no opposing test in melee gives the
    attacker that (p. 211), and it is known only once the target has chosen. An unaware target is counted once."""
    inputs = Inputs(**{**reading.inputs.__dict__, "advantage": reading.inputs.advantage + more})
    return evaluate(inputs, reading.thrown, chosen=reading.chosen, typed=reading.typed, bought=reading.bought,
                    profile=reading.profile, limits=reading.limits)


def dodge(attack_sl, dodge_sl, attack_skill, dodge_skill):
    """W7 (p. 212): a dodge that succeeds takes its SL off the ranged attack's; an attack left at +0 or below has
    missed. Where both stand at +0 nothing was taken off (unclear, so the licensed reading): the higher skill wins,
    the attack as a hit for its Damage + 0, and equal skill is the GM's to decide. Returns ("hit" with the SL left,
    "miss" or "gm", the SL left or None)."""
    if attack_sl == 0 and dodge_sl == 0:
        if attack_skill == dodge_skill:
            return "gm", None
        return ("hit", 0) if attack_skill > dodge_skill else ("miss", None)
    left = attack_sl - dodge_sl
    return ("miss", None) if left <= 0 else ("hit", left)


class Outcome(NamedTuple):
    hit: bool
    sl: int | None          # the SL Damage adds: the margin in melee, the attack's (reduced) SL at range
    why: str                # how it was settled, a text key's ending
    critical_hit: bool      # a Critical Hit lands on the target
    retaliation: bool       # the defender's Melee Critical deals a Critical Hit back (p. 213)
    defender_won: bool      # in melee, the defender won the contest (W3: their Damage too)
    margin: int | None
    winner: str | None      # "first", "second", "gm" (the GM decides), as the contest reads


def outcome(group, attack, answer, kind, *, unaware=False, promised=()):
    """Read attack and answer together (pp. 211–215, 220, W3–W8). ``attack``: the attack's Reading, already with the
    Advantage a target that did not oppose a melee attack gives; ``answer``: the answering side's Reading, or None
    when no test was made; ``promised``: the sides that burned Fate to choose their number, who win an opposed test
    by at least 1 SL (p. 220)."""
    hit_crit = critical(attack) or (unaware and attack.final.passed)  # p. 214: an unaware target
    if group == "melee" and answer is not None:
        winner, _, margin = compare(attack, answer, promised, attack.profile)
        retaliate = is_melee_answer(kind) and critical(answer)  # p. 213: only a Melee defence deals it back
        if winner == "gm":  # a tie at equal skill: the Criticals stand whoever the GM makes the winner (p. 213)
            return Outcome(False, None, "tie", critical(attack), retaliate, False, None, "gm")
        if winner == "first":  # W8: a tie on SL won on the higher skill is a hit for +0
            return Outcome(True, margin, "won", hit_crit, retaliate, False, margin, "first")
        # W4: a Critical on a lost attack still brings a Critical Wound, with no Damage.
        return Outcome(False, None, "lost", critical(attack), retaliate, True, margin, "second")
    if not attack.final.passed:
        return Outcome(False, None, "missed", False, False, False, None, "second")
    sl = attack.final.score
    if group != "melee" and answer is not None and is_dodge(kind) and answer.final.passed:
        if len(promised) == 2:
            return Outcome(False, None, "dodge_tie", False, False, False, None, "gm")
        if "second" in promised:
            return Outcome(False, None, "dodged", False, False, False, None, "second")
        found, left = dodge(sl, answer.final.score, attack.inputs.value, answer.inputs.value)
        if "first" in promised:
            found, left = "hit", max(1, sl - answer.final.score)
        if found == "miss":
            return Outcome(False, None, "dodged", False, False, False, None, "second")  # W5: a full dodge
        if found == "gm":
            return Outcome(False, None, "dodge_tie", False, False, False, None, "gm")
        why = "dodge_skill" if sl == 0 and answer.final.score == 0 else "dodge_reduced"
        return Outcome(True, left, why, hit_crit, False, False, None, "first")
    return Outcome(True, sl, "passed", hit_crit, False, False, None, "first")


def location_for(number, chosen, critical_hit, roll, locate):
    """A declared location or a separate Fate choice wins. Otherwise use a fresh die on a Critical,
    the units digit on an ordinary hit (pp. 210–211, 215, 220)."""
    units = locate(number % 10)
    if chosen:
        return chosen, units, False
    if critical_hit:
        return locate(roll() % 10), units, True
    return units, units, False


def damage(base, sl, *, volley=0, overcharge=0):
    """Weapon Damage + SL (or the margin), + a volley's rating and an overcharge's rating (pp. 124–125, 211–212).
    A weapon that deals no Damage stays at None."""
    if base is None:
        return None
    return base + max(0, sl or 0) + volley + overcharge


def effective_armour(armour, cover, shield, *, pierces=0, blunted=False):
    """W14 (pp. 124–125, 142, 204; the order is unclear, so the licensed reading): the piercing rating comes off
    the worn Armour and a braced shield, never below 0; a weapon that doubles Armour doubles what is left; Cover is
    added after, untouched by either trait. Flak's own +1 is a step the post names, not counted here."""
    left = max(0, armour + shield - pierces)
    if blunted:
        left *= 2
    return left + cover


def field_applies(source):
    """W19 (p. 142, unclear beyond attacks, so the licensed reading): a force field stops Damage from every source.
    Only the attack rolls one here; /wound damage takes Damage already through Armour and any field."""
    return True


def field_stops(rolled, damage_in, overload):
    """W18 (p. 142): the rolled Protection comes off before Armour; Damage at or above the Overload still loses the
    rolled Protection, and the field collapses. Returns (damage left, collapsed)."""
    return max(0, damage_in - rolled), damage_in >= overload


def half(damage_in):
    """W21 (p. 125): half the attack's Damage before Armour, rounded up, for one near the target who fails to
    dodge it."""
    return ceil(damage_in / 2) if damage_in else 0


def rounds(magazine, *, burst=False, rapid=0, overcharge=False, volley_kind=False):
    """Rounds one attack uses (pp. 123–125): a weapon that can burst or volley uses rounds only when it does (1, or
    the rating); any other weapon with a magazine uses 1; an overcharge doubles it. None: nothing is counted."""
    if magazine is None:
        return None
    if burst:
        used = 1
    elif rapid:
        used = rapid
    else:
        used = 0 if volley_kind else 1
    return used * 2 if overcharge else used


def disadvantages(group, *, beyond=False, immediate=False, close=False, target_location=False, aimed=False,
                  heavy=0, strength_bonus=None):
    """Disadvantage sources the attack's situation gives (pp. 124, 207, 210, 212; W9): beyond the weapon's range;
    a ranged weapon at Immediate Range without the trait that allows it; a targeted location unless aimed; a weapon
    heavier than the wielder's StrB."""
    count = 0
    if group != "melee":
        count += bool(beyond) + bool(immediate and not close)
    count += bool(target_location and not aimed)
    if heavy and (strength_bonus is None or strength_bonus < heavy):
        count += 1
    return count


def beyond(ranges, band, distance, aimed):
    """W9, W10 (pp. 207, 212): beyond the weapon's band, after Aim's one step; the last band reaches any distance."""
    if not band or band not in ranges or distance not in ranges:
        return False
    if aimed:
        band = ranges[min(len(ranges) - 1, ranges.index(band) + 1)]
    if band == ranges[-1]:
        return False
    return ranges.index(distance) > ranges.index(band)


def shield_breaks(used, rend, rating):
    """W17 (p. 142): a shield used against an attack with the wearing trait is lost; the attack then goes on only
    when its rating beats the shield's, and otherwise does nothing more. Returns (destroyed, the attack goes on)."""
    if not used or not rend:
        return False, True
    return True, rend > rating


def wears(rend, wounds):
    """W16 (p. 125): the wearing trait takes from the outermost armour where the blow struck, and only after a blow
    that did at least one Wound."""
    return bool(rend) and wounds >= 1


def defeated(count, allowance):
    """A Troop is defeated by any Critical Wound, an Elite by the second (p. 317, W26): more than the allowance."""
    return allowance is not None and count > allowance
