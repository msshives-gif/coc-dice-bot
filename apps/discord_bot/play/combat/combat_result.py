"""Weapon, range and talent lines on ordinary and opposed checks."""
from __future__ import annotations

from typing import List, Optional

from apps.discord_bot.play.combat.damage_text import fire_range, jam_line, per_lang, throw_range_line
from cocbot import combat as C
from cocbot import weapon_list as WL
from cocbot.combat_damage import _heavy_hitter_paid, _investigator, _pick, damage_choices
from cocbot.rolls.outcome import outcome
from engine.text.i18n import render
from cocbot.combat_ammo import lines as ammo_lines
from cocbot.combat_skill import why_line
from cocbot.combat_dual import line as dual_line
from cocbot.pulp.runs import lines as run_lines
from cocbot.rolls.rules import threshold
from cocbot.pulp import data


def range_line(conn, roll, lang: str) -> Optional[str]:
    lines = per_lang(lang, lambda l: [_range_line(conn, roll, l)])
    return "\n".join(x for x in lines if x) or None


def _range_line(conn, roll, lang: str) -> Optional[str]:
    """The range a ranged check was asked at, and the base range of the weapon picked."""
    band = C.range_of(conn, roll.id) if roll.subject_kind == "skill" else None
    if band is None:
        return None
    pick = _pick(conn, roll)
    if roll.subject_key == C.THROW_SKILL:               # a Throw by its own entry
        inv = _investigator(conn, int(roll.investigator_id)) if roll.investigator_id is not None else None
        return throw_range_line(band, (inv.characteristics or {}).get("STR") if inv is not None else None,
                                inv.name if inv is not None else "?", lang, weapon=C.thrown_weapon(pick))
    shot = pick is not None and C.spreading_shot(pick.skill or roll.subject_key, pick.damage)
    return fire_range(band, shot, pick and pick.name, pick and pick.range, bool(pick and pick.long_weapon), lang)


def weapon_line(conn, roll, lang: str) -> Optional[str]:
    """The roll's post names the weapon picked before it (None: none was asked)."""
    pick = _pick(conn, roll)
    if pick is None:
        return None
    if pick.source == "none":
        return render("b15w_post_none", lang)
    if pick.source == "unarmed":
        return render("b15w_post_unarmed", lang)
    line = render("b15w_post_list" if pick.source == "list" else "b15w_post_sheet", lang, weapon=pick.name)
    entry = WL.get(pick.list_id) if pick.list_id else WL.matching(pick.skill, pick.name)
    return "\n".join([line, *WL.conditions(entry, lang)])


def result_lines(conn, roll, lang: str, runs: bool = True) -> List[str]:
    """Lines on the roll's post: the weapon picked, its range, a malfunction or a chainsaw's fumble, Heavy Hitter.
    ``runs``, a talent's die across rolls (an opposed comparison shows it below its outcome)."""
    out: List[str] = []
    for line in (weapon_line(conn, roll, lang), range_line(conn, roll, lang)):
        if line:
            out.append(line)
    # The round spent when the attack was rolled.
    out += ammo_lines(conn, roll, lang)
    choices = damage_choices(conn, roll)
    if choices and C.range_of(conn, roll.id) is None:
        pick = _pick(conn, roll)
        if pick and C.spreading_shot(pick.skill or roll.subject_key, pick.damage):
            out.append(render("tr1_shot_band", lang))
    from apps.discord_bot.play.combat.fumbles import fumble_hint, fumble_state, offer_fumble
    if hint := fumble_hint(conn, roll, lang):
        out.append(hint)
    malf = outcome(roll).malfunction
    saw = chainsaw_line(conn, roll, lang)
    if malf is not None:                                 # a malfunction, said once on the roll
        pick = _pick(conn, roll)
        key = "fx17z_dud" if pick and pick.skill in (C.THROW_SKILL, "demolitions") else "sw_c_malf_roll"
        line = render(key, lang, natural=f"{roll.natural:02d}", weapon=malf[0], number=malf[1])
        if pick and C.family(conn, pick.skill or roll.subject_key) == C.FIREARM:
            # The pick is a snapshot. A later reload must not change this receipt.
            ammo = C.plain_ammo(pick.ammo) if pick.source == "sheet" else None
            if ammo is not None:
                line += " " + render("tr1_malf_ammo_one" if ammo == 1 else "tr1_malf_ammo", lang, ammo=ammo)
            if offer_fumble(conn, roll) and not fumble_state(conn, roll, "", lang).get("disabled"):
                out.append(render("tr1_malf_luck", lang))
        out.insert(0, line)
        clear = jam_line(C.family(conn, pick.skill or roll.subject_key) if pick is not None else None,
                         pick.name if pick is not None else "", lang)
        if clear:                                        # what clearing it takes
            out.append(clear)
    elif saw is not None:
        out.append(saw)
    # Which skill the fire mode uses and why.
    why = why_line(conn, roll, lang)
    if why:
        out.append(why)
    # The dual wielding option's die and fumble range.
    dual = dual_line(conn, roll, lang)
    if dual:
        out.append(dual)
    hh = heavy_hitter_line(conn, roll, lang) if choices else None
    if hh:
        out.append(hh)
    if runs:
        # Read the recorded run to show the talent's die and when it ends.
        out += run_lines(conn, roll, lang)
    return out


def chainsaw_line(conn, roll, lang: str) -> Optional[str]:
    """(Keeper Rulebook p. 406, Pulp Cthulhu p. 262): a roll made with a chainsaw
    (the weapon picked before it) that fumbled in the doubled range: what the fumble does, for the Keeper to apply. None
    otherwise."""
    if roll is None or roll.replaced_by is not None:
        return None
    pick = _pick(conn, roll)
    if pick is None or not C.is_chainsaw(pick.name):
        return None
    rules = roll.rules.to_check_rules()
    basis = threshold(int(roll.target), roll.difficulty)
    if not outcome(roll).fumble:
        return None
    return render("cs_c_saw_fumble", lang, name=roll.investigator_name or "?", weapon=pick.name,
                  low=C.chainsaw_fumble_min(basis, rules))


def heavy_hitter_line(conn, roll, lang: str) -> Optional[str]:
    """(Pulp Cthulhu p. 25): a melee hit by a hero who holds Heavy Hitter, the talent acting on
    the roll: the line saying it is paid before Roll damage (with its command), while it is not paid yet. None else."""
    if roll is None or roll.investigator_id is None or C.family(conn, roll.subject_key) != C.MELEE:
        return None
    inv = _investigator(conn, int(roll.investigator_id))
    if inv is None or C.HH_KEY not in tuple(inv.talents or ()):
        return None
    if C.talent_off(conn, inv, roll.rules.ruleset, C.HH_KEY, roll.created_at) is not None:
        return None
    if _heavy_hitter_paid(conn, roll) is not None:
        return None
    t = data.talent(C.HH_KEY)
    from cocbot.combat_attacks import heavy_hitter_target
    from engine.errors import InvalidState
    try:
        target = heavy_hitter_target(conn, inv, roll.campaign_id, inv.owner_user_id)
    except InvalidState:
        target = None
    if not target or target.id != roll.id:
        return render("cs_c_hh_other", lang, id=roll.shown)
    return render("cs_c_hh_hint", lang, id=roll.shown, name=roll.investigator_name or "?",
                  cost=getattr(t, "luck_cost", 10) or 10)
