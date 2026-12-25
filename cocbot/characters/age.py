"""Age at creation for a standard 7e investigator (Keeper Rulebook p. 32; docs/ROLLS.md "Age at creation").

One age band applies, not the bands below it. A band takes points off characteristics (a number the player splits
among the ones it names, and APP or EDU as the table gives them), asks for EDU improvement checks (1D100 over the
present EDU adds 1D10; EDU stops at 99), and for 15-19 rolls Luck a second time and keeps the higher. MOV is not
stored: cocbot.mechanics.derived.movement_rate works it out from the age wherever MOV is shown.

What the step did is kept on the investigator (``investigators.age_band``, JSON, migration 120): the band applied
with the points taken and the rolls made, so it is applied once and can be undone exactly; or that the player
skipped it (numbers typed by hand that already include age). Pulp heroes do not use the table (docs/PULP.md 1.4).
A campaign's Keeper can switch it off for drafts made for the campaign (CampaignRules.age_modifiers).

The same JSON keeps the draft's dice in "rolls", independent of the current application. EDU pairs
belong to their check positions, Luck to its second roll. Undo, Skip and manual edits keep them.
Rolling new characteristics or switching rulesets clears the entire field. A record written before the dice were
kept has no "rolls": its own dice (or those of the record a stale one replaced) are the kept ones. An application
that kept dice says so ("reused"), and per check which of its dice were saved before ("kept"), so the screen and the
campaign log can tell kept dice from those rolled now.

A record that goes stale keeps, beside "was", the value the application left on each characteristic it changed
("left"). Applying the band again first puts back what is still as that application left it, to the value from
before it, and keeps every value typed since as it is; then the band is applied once, and the record says what was
put back ("restored"). Undo of that application returns to the numbers after the putting back: the numbers before
age. A stale record written before "left" was kept puts nothing back. A skip of a stale application with values
still to put back keeps it ("prior"); undoing the skip returns to it while it still has values to put back, and
otherwise forgets the skip to the kept dice.

An application that lowered a stored current HP with the maximum keeps it ("hp": [before, after]); Undo gives the
HP back while it is still that value (an HP typed since with the same value counts as still lowered) and the maximum
allows it. Undo runs only on a draft (InvestigatorService._age_draft, change_question), and a draft never plays.

Rules only; the writes are InvestigatorService's (apply_age, skip_age, undo_age, and update_bio's age check).
"""
from __future__ import annotations

import json
import random
from dataclasses import dataclass, replace
from typing import Dict, List, Mapping, Optional, Tuple

from cocbot.characters.models import CHAR_COLUMNS
from engine.text.i18n import Msg, render
from cocbot.mechanics.derived import CHARACTERISTICS
from cocbot.mechanics.arrangement import live_rolls
from cocbot.mechanics.generation import investigator_max

FLOOR = 1           # our reading: a split leaves every characteristic it takes from at 1 or more
EDU_MAX = 99
LANGS = ("en", "zh")
APPLIED, SKIPPED = "applied", "skipped"
STALE = "stale"     # the numbers the step was done for were replaced; "was" holds what it had done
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


def _data(inv) -> dict:
    raw = getattr(inv, "age_band", None)
    try:
        data = json.loads(raw) if raw else None
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def record(inv) -> Optional[dict]:
    """What the Age step did (None: nothing yet, even if dice are kept)."""
    data = _data(inv)
    return data if data.get("state") in (APPLIED, SKIPPED) else None


def _rolls(inv) -> dict:
    """The draft's kept dice. A record written before they were kept holds its own dice: those of the applied
    record, or of the one a stale record replaced (the 1D100 of each check, its 1D10 when it was used, the second
    Luck roll); they are the kept dice."""
    data = _data(inv)
    if "rolls" in data:
        return data["rolls"] if isinstance(data["rolls"], dict) else {}
    rec = data.get("was") if data.get("state") == STALE else data
    if not isinstance(rec, dict) or rec.get("state") != APPLIED:
        return {}
    out: dict = {}
    if rec.get("edu"):
        out["edu"] = [[c[0], c[2]] for c in rec["edu"]]
    if rec.get("luck"):
        out["luck"] = rec["luck"][1]
    return out


def _with_rolls(inv, **fields) -> Optional[str]:
    """Replace the application without losing dice."""
    rolls = _rolls(inv)
    if rolls:
        fields["rolls"] = rolls
    return json.dumps(fields) if fields else None


def skip_changes(inv) -> dict:
    """A skip of a stale application with values still to put back keeps it ("prior"), so undoing the skip returns
    to it and Apply then puts back first. A skip with nothing to put back keeps nothing."""
    band = band_for(inv.age)
    data, was = _data(inv), stale_of(inv)
    prior = {"was": was, "left": data["left"]} if put_back(inv)[0] else None
    return {"age_band": _with_rolls(inv, state=SKIPPED, age=inv.age, band=band.key if band else None,
                                    **({"prior": prior} if prior else {}))}


def has_rolls(inv, band: Band) -> bool:
    return bool(_rolls(inv).get("luck" if band.luck_twice else "edu"))


def stale_of(inv) -> Optional[dict]:
    """What the Age step had done before the characteristics it was done for were typed again (None: not so)."""
    data = _data(inv)
    if data.get("state") == STALE and isinstance(data.get("was"), dict):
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
    """The age_band value to write when characteristics are written again (typed, cleared or placed
    anew), or None when the record stands as it is. A record whose numbers a write changes goes stale: the step is to
    be done again for the new numbers (the player applies it, or skips it when the new numbers already include age).
    A change only to characteristics an applied band did not touch leaves it standing: it is still true."""
    rec = record(inv)
    if rec is None:
        return None
    changed = {k for k, v in new.items() if k in CHARACTERISTICS and v != inv.characteristics.get(k)}
    if not changed & set(relied_on(rec)):
        return None
    rec.pop("rolls", None)
    rec.pop("prior", None)          # a skip's earlier application: a further edit leaves nothing to put back
    left = {k: inv.characteristics.get(k) for k in touched(rec)} if rec.get("state") == APPLIED else {}
    left = {k: int(v) for k, v in left.items() if v is not None}
    return _with_rolls(inv, state=STALE, was=rec, **({"left": left} if left else {}))


def _moved_by(rec: Mapping[str, object]) -> Dict[str, int]:
    """How far an applied record moved each characteristic it changed (the split and APP down; EDU down by its
    reduction and up by its gains)."""
    out = {k: -int(n) for k, n in dict(rec.get("taken") or {}).items() if n}
    if rec.get("app"):
        out["APP"] = -int(rec["app"])                        # type: ignore[arg-type]
    edu = sum(int(c[3]) for c in rec.get("edu") or ()) - int(rec.get("edu_minus") or 0)     # type: ignore[union-attr]
    if edu:
        out["EDU"] = edu
    return out


def put_back(inv) -> Tuple[Dict[str, Tuple[int, int]], Dict[str, Optional[int]]]:
    """What applying the band again to a stale application first puts back: each value still as that application
    left it -> (now, before it); and each it changed that was typed since -> now (kept as typed). Luck counts as
    left while it is still the value kept. Both empty when there is nothing to put back."""
    data, was = _data(inv), stale_of(inv)
    left = data.get("left")
    if was is None or was.get("state") != APPLIED or not isinstance(left, dict):
        return {}, {}
    moved = _moved_by(was)
    back: Dict[str, Tuple[int, int]] = {}
    typed: Dict[str, Optional[int]] = {}
    for k in CHARACTERISTICS:
        if left.get(k) is None or not moved.get(k):
            continue
        now = inv.characteristics.get(k)
        if now is not None and int(now) == int(left[k]):
            back[k] = (int(now), int(now) - moved[k])
        else:
            typed[k] = now
    luck = was.get("luck")
    if luck and luck[0] is not None and luck[0] != luck[2]:     # type: ignore[index]
        if inv.luck == luck[2]:                                   # type: ignore[index]
            back["Luck"] = (int(inv.luck), int(luck[0]))          # type: ignore[index,arg-type]
        else:
            typed["Luck"] = inv.luck
    return back, typed


def before_age(inv):
    """The investigator as applying the band judges it: ``inv`` with put_back's values put back."""
    back, _ = put_back(inv)
    if not back:
        return inv
    chars = dict(inv.characteristics)
    chars.update({k: v for k, (_, v) in back.items() if k in CHARACTERISTICS})
    return replace(inv, characteristics=chars, luck=back["Luck"][1] if "Luck" in back else inv.luck)


def moves_text(pairs: Mapping[str, object]) -> str:
    """"CON 54 → 55, Luck 75 → 50" for put_back's (now, before) pairs, or a record's "restored"; also "STR 60" for
    put_back's values typed since."""
    return ", ".join(f"{k} {v[0]} → {v[1]}" if isinstance(v, (list, tuple)) else f"{k} {'—' if v is None else v}"
                     for k, v in pairs.items())


def relied_on(rec: Mapping[str, object]) -> Tuple[str, ...]:
    """The characteristics an applied band's record depends on: the ones it changed, and EDU when it made EDU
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
    """Judge the saved dice against today's values. Draw each die only when first needed."""
    band = band_for(inv.age)
    assert band is not None
    back, _ = put_back(inv)
    now = {k: int(inv.characteristics[k]) for k in CHARACTERISTICS}
    base = before_age(inv)                                   # a stale application's values put back first
    chars = {k: int(base.characteristics[k]) for k in CHARACTERISTICS}
    new = after_fixed(band, chars, split)
    rolls = _rolls(inv)
    saved = rolls.setdefault("edu", []) if band.checks else []
    reused = bool(saved or (band.luck_twice and "luck" in rolls))
    checks, marks = [], []
    for i in range(band.checks):
        had_d100 = i < len(saved)
        if not had_d100:
            rng = rng or random.Random()
            saved.append([rng.randint(1, 100), None])
        roll, against = saved[i][0], new["EDU"]
        had_d10 = saved[i][1] is not None
        # A lower typed EDU can call for a d10 for the first time. A higher one can
        # leave a saved d10 unused, in which case it stays out of this application.
        if roll > against and not had_d10:
            rng = rng or random.Random()
            saved[i][1] = rng.randint(1, 10)
        d10 = saved[i][1] if roll > against else None
        gain = max(0, min(d10, EDU_MAX - against)) if d10 is not None else 0
        new["EDU"] += gain
        checks.append([roll, against, d10, gain])
        marks.append([had_d100, had_d10 if d10 is not None else None])
    changes: Dict[str, object] = {CHAR_COLUMNS[k]: new[k] for k in CHARACTERISTICS if new[k] != now[k]}
    luck = None
    if band.luck_twice:
        if "luck" not in rolls:
            rng = rng or random.Random()
            rolls["luck"] = sum(rng.randint(1, 6) for _ in range(3)) * 5
        second = rolls["luck"]
        kept = max(int(base.luck or 0), second)
        luck = [base.luck, second, kept]
        if kept != inv.luck:
            changes["luck"] = kept
    elif base.luck != inv.luck:                              # Luck put back, and this band rolls none
        changes["luck"] = base.luck
    rec = {"state": APPLIED, "band": band.key, "age": int(inv.age),
           "taken": {k: int(split.get(k, 0)) for k in band.split},
           "app": min(band.app, chars["APP"]),
           "edu_minus": min(band.edu_minus, chars["EDU"]), "edu": checks, "luck": luck}
    if reused:
        rec["reused"] = True
        if marks:
            rec["kept"] = marks         # per check: [its 1D100 was saved, its 1D10 was (None: none used)]
    if back:
        rec["restored"] = {k: list(v) for k, v in back.items()}     # put back first: [now, before]
    changes["age_band"] = json.dumps({**rec, "rolls": rolls})
    return changes, rec


def _nums(positions: List[int]) -> Dict[str, str]:
    return {"en": ", ".join(map(str, positions)), "zh": "、".join(map(str, positions))}


def _kept_parts(rec: Mapping[str, object]) -> Optional[Tuple[Optional[Msg], Optional[Msg]]]:
    """For an application that kept earlier dice, (the checks kept, the dice rolled now), both None when every die
    it used was kept; None when it kept none."""
    if not rec.get("reused"):
        return None
    marks = list(rec.get("kept") or ())
    whole = [i for i, (d100, d10) in enumerate(marks, 1) if d100 and d10 is not False]
    new_d10 = [i for i, (d100, d10) in enumerate(marks, 1) if d100 and d10 is False]     # only its 1D100 kept
    new = [i for i, (d100, _) in enumerate(marks, 1) if not d100]
    if not (new or new_d10):
        return None, None           # every die kept (the second Luck roll, or every check's)
    if not (whole or new_d10):
        return None
    fresh = [Msg("ag_dice_d10s", n=len(new_d10), nums=_nums(new_d10))] if new_d10 else []
    if new:
        fresh.append(Msg("ag_dice_checks", n=len(new), nums=_nums(new)))
    kept = [(whole[0], Msg("ag_dice_checks", n=len(whole), nums=_nums(whole)))] if whole else []
    if new_d10:
        kept.append((new_d10[0], Msg("ag_dice_d100s", n=len(new_d10), nums=_nums(new_d10))))
    return _and([part for _, part in sorted(kept, key=lambda p: p[0])]), _and(fresh)       # in check order


def _and(parts: List[Msg]) -> Msg:
    return parts[0] if len(parts) == 1 else Msg("ag_dice_and", a=parts[0], b=parts[1])


def rolls_line(rec: Mapping[str, object]) -> Optional[Msg]:
    """The applied screen's line on kept dice: which were kept and which rolled now (None: none was kept)."""
    parts = _kept_parts(rec)
    if parts is None:
        return None
    kept, now = parts
    return Msg("ag_rolls_kept") if now is None else Msg("ag_rolls_some", kept=kept, fresh=now)


def log_heading(rec: Mapping[str, object]) -> Msg:
    """The campaign log's heading for an application, saying the same about kept dice, and what it put back
    first."""
    parts = _kept_parts(rec)
    if parts is None:
        head = Msg("creation_log_age", age=rec.get("age"))
    elif parts[1] is None:
        head = Msg("creation_log_age_kept", age=rec.get("age"))
    else:
        head = Msg("creation_log_age_some", age=rec.get("age"), kept=parts[0], fresh=parts[1])
    restored = rec.get("restored")
    return Msg("creation_log_age_back", head=head, parts=moves_text(restored)) if restored else head   # type: ignore[arg-type]


def undo_changes(inv, rec: Mapping[str, object]) -> Dict[str, object]:
    """The columns that put back what ``rec`` did (from the values the sheet has now; 0 to 99), and the record
    cleared. Luck goes back only while it is still the value kept."""
    changes: Dict[str, object] = {"age_band": _with_rolls(inv)}
    if rec.get("state") != APPLIED:
        prior = rec.get("prior")
        if isinstance(prior, dict):     # the skip replaced a stale application: back to it, while it still has
            stale = _with_rolls(inv, state=STALE, was=prior.get("was"), left=prior.get("left"))   # values to put back
            if put_back(replace(inv, age_band=stale))[0]:
                changes["age_band"] = stale
        return changes
    chars = {k: int(inv.characteristics.get(k) or 0) for k in CHARACTERISTICS}
    new = dict(chars)
    for k, n in dict(rec.get("taken") or {}).items():
        new[k] += int(n)
    new["APP"] += int(rec.get("app") or 0)
    new["EDU"] += int(rec.get("edu_minus") or 0) - sum(int(c[3]) for c in rec.get("edu") or ())
    for k in CHARACTERISTICS:           # POW and SIZ above 99 are not lowered to it
        new[k] = max(0, min(max(investigator_max(inv, k), chars[k]), new[k]))
        if new[k] != chars[k]:
            changes[CHAR_COLUMNS[k]] = new[k]
    luck = rec.get("luck")
    if luck and inv.luck == luck[2] and luck[0] is not None and luck[0] != luck[2]:
        changes["luck"] = int(luck[0])
    hp = rec.get("hp")
    if hp and inv.hp_current == hp[1]:  # a stored HP the application lowered, still as it left it
        undone = {k: changes.get(col, inv.characteristics.get(k)) for k, col in CHAR_COLUMNS.items()}
        top = replace(inv, characteristics=undone).derived().hp_max
        if top is not None and int(hp[0]) <= top:
            changes["hp_current"] = int(hp[0])
    return changes


def with_hp(changes: Mapping[str, object], hp: Optional[int], clamp: Mapping[str, object]) -> Dict[str, object]:
    """An application's columns with the resources it lowers (``clamp``); a stored current HP it lowers with the
    maximum is kept on the record, [before, after], so Undo can give it back."""
    out = {**changes, **clamp}
    if "hp_current" in clamp and hp is not None:
        out["age_band"] = json.dumps({**json.loads(changes["age_band"]), "hp": [int(hp), int(clamp["hp_current"])]})
    return out


def undo_lines(inv, rec: Mapping[str, object]) -> str:
    """"STR 46 → 50, APP 55 → 65, EDU 76 → 70" for what undo_changes would write ("" when nothing)."""
    changes = undo_changes(inv, rec)
    parts = [f"{k} {inv.characteristics.get(k)} → {changes[CHAR_COLUMNS[k]]}" for k in CHARACTERISTICS
             if CHAR_COLUMNS[k] in changes]
    if "luck" in changes:
        parts.append(f"Luck {inv.luck} → {changes['luck']}")
    if "hp_current" in changes:
        parts.append(f"HP {inv.hp_current} → {changes['hp_current']}")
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


__all__ = ["after_new_numbers", "before_age", "blank_for_undo", "moves_text", "put_back", "relied_on", "stale_of",
           "stale_what", "touched", "STALE",
           "APPLIED", "BANDS", "Band", "FLOOR", "SKIPPED", "apply_changes", "band_by_key", "band_for",
           "campaign_allows", "change_question", "even_split", "hand_typed", "has_rolls", "skip_changes",
           "log_heading", "parse_split", "record", "review_note", "rolls_line",
           "room", "status", "undo_changes", "undo_lines", "what", "with_hp"]
