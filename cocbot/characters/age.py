"""Lane AG: age at creation for a standard 7e investigator (Keeper Rulebook p. 32; docs/ROLLS.md "Age at creation").

One age band applies, not the bands below it. A band takes points off characteristics (a number the player splits
among the ones it names, and APP or EDU as the table gives them), asks for EDU improvement checks (1D100 over the
present EDU adds 1D10; EDU stops at 99), and for 15-19 rolls Luck a second time and keeps the higher. MOV is not
stored: cocbot.mechanics.derived.movement_rate works it out from the age wherever MOV is shown.

What the step did is kept on the investigator (``investigators.age_band``, JSON, migration 120): the band applied
with the points taken and the rolls made, so it is applied once and can be undone exactly; or that the player
skipped it (numbers typed by hand that already include age). Pulp heroes do not use the table (docs/PULP.md 1.4).
A campaign's Keeper can switch it off for drafts made for the campaign (CampaignRules.age_modifiers).

Rules only; the writes are InvestigatorService's (apply_age, skip_age, undo_age, and update_bio's age check).
"""
from __future__ import annotations

import json
import random
from dataclasses import dataclass
from typing import Dict, List, Mapping, Optional, Tuple

from cocbot.characters.models import CHAR_COLUMNS
from cocbot.i18n import Msg, render
from cocbot.mechanics.derived import CHARACTERISTICS

FLOOR = 1           # our reading: a split leaves every characteristic it takes from at 1 or more
EDU_MAX = 99
LANGS = ("en", "zh")
APPLIED, SKIPPED = "applied", "skipped"
STALE = "stale"     # B10 fix, T4: the numbers the step was done for were replaced; "was" holds what it had done
# status(): where an investigator stands
PULP, OFF, UNSET, OUTSIDE, PENDING = "pulp", "off", "unset", "outside", "pending"


@dataclass(frozen=True)
class Band:
    lo: int
    hi: int
    split: Tuple[str, ...] = ()     # the characteristics the player splits ``take`` among
    take: int = 0
    app: int = 0
    edu_minus: int = 0
    checks: int = 0                 # EDU improvement checks
    mov: int = 0                    # MOV lower by (shown; derived.movement_rate works it out)
    luck_twice: bool = False

    @property
    def key(self) -> str:
        return f"{self.lo}-{self.hi}"


_PHYSICAL = ("STR", "CON", "DEX")
BANDS: Tuple[Band, ...] = (
    Band(15, 19, ("STR", "SIZ"), 5, edu_minus=5, luck_twice=True),
    Band(20, 39, checks=1),
    Band(40, 49, _PHYSICAL, 5, app=5, checks=2, mov=1),
    Band(50, 59, _PHYSICAL, 10, app=10, checks=3, mov=2),
    Band(60, 69, _PHYSICAL, 20, app=15, checks=4, mov=3),
    Band(70, 79, _PHYSICAL, 40, app=20, checks=4, mov=4),
    Band(80, 89, _PHYSICAL, 80, app=25, checks=4, mov=5),
)


def band_for(age: Optional[object]) -> Optional[Band]:
    """The band of ``age``; None for no age, or one outside 15-89 (the Keeper's call)."""
    if age is None:
        return None
    return next((b for b in BANDS if b.lo <= int(age) <= b.hi), None)    # type: ignore[arg-type]


def band_by_key(key: Optional[str]) -> Optional[Band]:
    return next((b for b in BANDS if b.key == key), None)


def record(inv) -> Optional[dict]:
    """What the Age step did (None: nothing yet)."""
    raw = getattr(inv, "age_band", None)
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    return data if isinstance(data, dict) and data.get("state") in (APPLIED, SKIPPED) else None


def stale_of(inv) -> Optional[dict]:
    """What the Age step had done before the characteristics it was done for were typed again (None: not so)."""
    raw = getattr(inv, "age_band", None)
    try:
        data = json.loads(raw) if raw else None
    except ValueError:
        return None
    if isinstance(data, dict) and data.get("state") == STALE and isinstance(data.get("was"), dict):
        return data["was"]
    return None


def touched(rec: Mapping[str, object]) -> Tuple[str, ...]:
    """The characteristics an applied band changed (a skip vouches for every one)."""
    if rec.get("state") != APPLIED:
        return tuple(CHARACTERISTICS)
    out = [k for k, n in dict(rec.get("taken") or {}).items() if n]
    if rec.get("app"):
        out.append("APP")
    if rec.get("edu_minus") or any(int(c[3]) for c in rec.get("edu") or ()):
        out.append("EDU")
    return tuple(out)


def after_new_numbers(inv, new: Mapping[str, Optional[int]]) -> Optional[str]:
    """B10 fix, T4: the age_band value to write when characteristics are written again (typed, cleared or placed
    anew), or None when the record stands as it is. A record whose numbers a write changes goes stale: the step is to
    be done again for the new numbers (the player applies it, or skips it when the new numbers already include age).
    A change only to characteristics an applied band did not touch leaves it standing: it is still true."""
    rec = record(inv)
    if rec is None:
        return None
    changed = {k for k, v in new.items() if k in CHARACTERISTICS and v != inv.characteristics.get(k)}
    if not changed & set(relied_on(rec)):
        return None
    return json.dumps({"state": STALE, "was": rec})


def relied_on(rec: Mapping[str, object]) -> Tuple[str, ...]:
    """Fix Z: the characteristics an applied band's record depends on: the ones it changed, and EDU when it made EDU
    checks, which were judged against the EDU of the time even when they gained nothing."""
    out = touched(rec)
    if rec.get("state") == APPLIED and rec.get("edu") and "EDU" not in out:
        out = (*out, "EDU")
    return out


def blank_for_undo(inv, rec: Mapping[str, object]) -> List[str]:
    """The characteristics an undo would write into that are blank now (the undo is refused: it never makes up a
    value for a blank one)."""
    if rec.get("state") != APPLIED:
        return []
    return [k for k in touched(rec) if inv.characteristics.get(k) is None]


def campaign_allows(conn, inv) -> bool:
    """False when the campaign the draft is made for has age modifiers switched off."""
    from cocbot.campaigns.creation import creation_rules
    camp = creation_rules(conn, inv).campaign
    return camp is None or bool(getattr(camp, "age_modifiers", True))


def status(conn, inv) -> str:
    """APPLIED or SKIPPED (the record), else PULP, OFF (the campaign), UNSET (no age), OUTSIDE (no band), PENDING."""
    if inv.is_pulp:
        return PULP
    rec = record(inv)
    if rec is not None:
        return rec["state"]
    if not campaign_allows(conn, inv):
        return OFF
    if inv.age is None:
        return UNSET
    return OUTSIDE if band_for(inv.age) is None else PENDING


def hand_typed(inv) -> bool:
    """The characteristics are not the numbers the bot rolled (typed, or typed over a roll)."""
    from cocbot.mechanics.arrangement import live_rolls
    return live_rolls(inv) is None


def room(band: Band, chars: Mapping[str, Optional[int]]) -> int:
    """How many points the split characteristics hold above the floor together."""
    return sum(max(0, int(chars.get(k) or 0) - FLOOR) for k in band.split)


def even_split(band: Band, chars: Mapping[str, Optional[int]]) -> Dict[str, int]:
    """The form's prefill: ``take`` shared as evenly as the floor allows, the odd points to the highest values."""
    space = {k: max(0, int(chars.get(k) or 0) - FLOOR) for k in band.split}
    out = {k: 0 for k in band.split}
    left = band.take
    while left > 0:
        open_ = [k for k in band.split if out[k] < space[k]]
        if not open_:
            break
        share = max(1, left // len(open_))
        for k in sorted(open_, key=lambda k: -(int(chars.get(k) or 0) - out[k])):
            give = min(share, space[k] - out[k], left)
            out[k] += give
            left -= give
            if not left:
                break
    return out


def parse_split(band: Band, chars: Mapping[str, Optional[int]],
                raw: Mapping[str, object]) -> Tuple[Dict[str, int], List[Msg]]:
    """The numbers typed in the form, and what is wrong with them: not a whole number, a total that is not the
    band's, a characteristic left below the floor."""
    split: Dict[str, int] = {}
    errors: List[Msg] = []
    for k in band.split:
        text = str(raw.get(k, "") if raw.get(k) is not None else "").strip()
        try:
            n = int(text)
            if n < 0:
                raise ValueError(text)
        except ValueError:
            errors.append(Msg("ag_err_number", stat=k))
            continue
        split[k] = n
    if errors:
        return split, errors
    total = sum(split.values())
    if total != band.take:
        errors.append(Msg("ag_err_total", got=total, need=band.take))
    for k in band.split:
        after = int(chars.get(k) or 0) - split[k]
        if after < FLOOR:
            errors.append(Msg("ag_err_floor", stat=k, after=after, floor=FLOOR))
    return split, errors


def after_fixed(band: Band, chars: Mapping[str, Optional[int]], split: Mapping[str, int]) -> Dict[str, int]:
    """The characteristics once the split, APP and the 15-19 EDU reduction are taken (before the EDU checks)."""
    new = {k: int(chars.get(k) or 0) for k in CHARACTERISTICS}
    for k, n in split.items():
        new[k] -= int(n)
    new["APP"] -= min(band.app, new["APP"])            # never below 0 (our reading)
    new["EDU"] -= min(band.edu_minus, new["EDU"])
    return new


def apply_changes(inv, split: Mapping[str, int], rng: Optional[random.Random] = None) -> Tuple[Dict[str, object], dict]:
    """The columns the band changes and its record. The EDU checks (and the 15-19 second Luck) are rolled here:
    1D100, then 1D10 when it is over the present EDU, check by check; then 3D6 for Luck."""
    rng = rng or random.Random()
    band = band_for(inv.age)
    assert band is not None
    chars = {k: int(inv.characteristics[k]) for k in CHARACTERISTICS}
    new = after_fixed(band, chars, split)
    checks = []
    for _ in range(band.checks):
        roll, against = rng.randint(1, 100), new["EDU"]
        d10 = rng.randint(1, 10) if roll > against else None
        gain = max(0, min(d10, EDU_MAX - against)) if d10 is not None else 0
        new["EDU"] += gain
        checks.append([roll, against, d10, gain])
    changes: Dict[str, object] = {CHAR_COLUMNS[k]: new[k] for k in CHARACTERISTICS if new[k] != chars[k]}
    luck = None
    if band.luck_twice:
        second = sum(rng.randint(1, 6) for _ in range(3)) * 5
        kept = max(int(inv.luck or 0), second)
        luck = [inv.luck, second, kept]
        if kept != inv.luck:
            changes["luck"] = kept
    rec = {"state": APPLIED, "band": band.key, "age": int(inv.age),
           "taken": {k: int(split.get(k, 0)) for k in band.split},
           "app": min(band.app, chars["APP"]),
           "edu_minus": min(band.edu_minus, chars["EDU"]), "edu": checks, "luck": luck}
    changes["age_band"] = json.dumps(rec)
    return changes, rec


def undo_changes(inv, rec: Mapping[str, object]) -> Dict[str, object]:
    """The columns that put back what ``rec`` did (from the values the sheet has now; 0 to 99), and the record
    cleared. Luck goes back only while it is still the value kept."""
    changes: Dict[str, object] = {"age_band": None}
    if rec.get("state") != APPLIED:
        return changes
    chars = {k: int(inv.characteristics.get(k) or 0) for k in CHARACTERISTICS}
    new = dict(chars)
    for k, n in dict(rec.get("taken") or {}).items():
        new[k] += int(n)
    new["APP"] += int(rec.get("app") or 0)
    new["EDU"] += int(rec.get("edu_minus") or 0) - sum(int(c[3]) for c in rec.get("edu") or ())
    from cocbot.mechanics.generation import investigator_max
    for k in CHARACTERISTICS:           # fix FX16N, N-1: POW and SIZ above 99 are not lowered to it
        new[k] = max(0, min(max(investigator_max(inv, k), chars[k]), new[k]))
        if new[k] != chars[k]:
            changes[CHAR_COLUMNS[k]] = new[k]
    luck = rec.get("luck")
    if luck and inv.luck == luck[2] and luck[0] is not None and luck[0] != luck[2]:
        changes["luck"] = int(luck[0])
    return changes


def undo_lines(inv, rec: Mapping[str, object]) -> str:
    """"STR 46 → 50, APP 55 → 65, EDU 76 → 70" for what undo_changes would write ("" when nothing)."""
    changes = undo_changes(inv, rec)
    parts = [f"{k} {inv.characteristics.get(k)} → {changes[CHAR_COLUMNS[k]]}" for k in CHARACTERISTICS
             if CHAR_COLUMNS[k] in changes]
    if "luck" in changes:
        parts.append(f"Luck {inv.luck} → {changes['luck']}")
    return ", ".join(parts)


def what(band: Band) -> Dict[str, str]:
    """"−10 from STR/CON/DEX, APP −10, 3 EDU checks", in each language."""
    out = {}
    for lang in LANGS:
        parts = []
        if band.take:
            parts.append(render("ag_what_take", lang, n=band.take, keys="/".join(band.split)))
        if band.app:
            parts.append(render("ag_what_app", lang, n=band.app))
        if band.edu_minus:
            parts.append(render("ag_what_edu", lang, n=band.edu_minus))
        if band.checks:
            parts.append(render("ag_what_checks_1" if band.checks == 1 else "ag_what_checks", lang, n=band.checks))
        if band.luck_twice:
            parts.append(render("ag_what_luck", lang))
        out[lang] = render("ag_sep", lang).join(parts)
    return out


def review_note(conn, inv) -> Optional[Msg]:
    """The age line Review shows (a note, never a stop) and Finish keeps with the notes; None for a Pulp hero."""
    s = status(conn, inv)
    if s == PULP:
        return None
    was = stale_of(inv)
    if was is not None and s not in (OFF, APPLIED, SKIPPED):
        return Msg("ag_line_stale", age=inv.age if inv.age is not None else "—", what=stale_what(was))
    if s == APPLIED:
        band = band_by_key(record(inv)["band"])            # type: ignore[index]
        return Msg("ag_line_applied", age=inv.age if inv.age is not None else "?", what=what(band)) if band \
            else Msg("ag_line_skipped", age=inv.age)
    if s == SKIPPED:
        return Msg("ag_line_skipped", age=inv.age if inv.age is not None else "?")
    if s == OFF:
        return Msg("ag_line_off")
    if s == UNSET:
        return Msg("ag_line_unset")
    if s == OUTSIDE:
        return Msg("ag_line_outside", age=inv.age)
    return Msg("ag_line_pending", age=inv.age, what=what(band_for(inv.age)))     # type: ignore[arg-type]


def stale_what(was: Mapping[str, object]) -> Msg:
    """What the step had done, for the line saying it is to be done again."""
    if was.get("state") == APPLIED:
        band = band_by_key(was.get("band"))      # type: ignore[arg-type]
        return Msg("ag_was_applied", age=was.get("age", "?"), what=what(band) if band else "—")
    return Msg("ag_was_skipped", age=was.get("age", "?"))


def change_question(inv, new_age: Optional[int]) -> Optional[Msg]:
    """Why a change of a draft's age to ``new_age`` must ask first: the band applied is not the new age's (None:
    nothing to ask). Says what would be undone and what is then done again."""
    rec = record(inv)
    if inv.status != "draft" or inv.is_pulp or rec is None or rec.get("state") != APPLIED:
        return None
    new_band = band_for(new_age)
    if new_band is not None and new_band.key == rec.get("band"):
        return None
    if new_band is None:
        redo = Msg("ag_redo_none", age="—" if new_age is None else new_age)
    else:
        redo = Msg("ag_redo", band=new_band.key, what=what(new_band))
    return Msg("ag_change_ask", old=inv.age if inv.age is not None else "—", new="—" if new_age is None else new_age,
               band=rec.get("band"), undo=undo_lines(inv, rec) or "—", redo=redo)


__all__ = ["after_new_numbers", "blank_for_undo", "relied_on", "stale_of", "stale_what", "touched", "STALE",
           "APPLIED", "BANDS", "Band", "FLOOR", "SKIPPED", "apply_changes", "band_by_key", "band_for",
           "campaign_allows", "change_question", "even_split", "hand_typed", "parse_split", "record", "review_note",
           "room", "status", "undo_changes", "undo_lines", "what"]
