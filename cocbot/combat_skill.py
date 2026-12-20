"""Batch 16, lane D: the Firearms skill a weapon is rolled with when its fire mode belongs to another specialisation
(Keeper Rulebook pp. 65, 406; docs/ROLLS.md "Assault rifles and machine guns").

* A rifle or handgun fired on burst or full auto uses Submachine Gun for the roll and full-auto volley size.
* The mirror case: a weapon of the Machine Gun skill fired single shots is rolled with Rifle/Shotgun.

The weapon question is answered first (with the weapon's own skill, as the sheet holds it); the plan is then made again
for the other skill, so the roll, its Luck, its improvement tick and the volley size all follow the skill used. No
campaign switch: the rule applies wherever such a weapon is fired.
"""
from __future__ import annotations

from typing import Optional

AUTO, SINGLE = "auto", "single"
SWITCHES = {("rifle_shotgun", AUTO): "submachine_gun", ("handgun", AUTO): "submachine_gun",
            ("machine_gun", SINGLE): "rifle_shotgun"}


def target_skill(pick, skill_key: Optional[str], mode: str) -> Optional[str]:
    """The skill to roll instead of ``skill_key`` for this weapon and fire mode, else None."""
    if pick is None or not getattr(pick, "skill", None) or pick.skill != skill_key:
        return None
    return SWITCHES.get((skill_key, mode))


def switched(conn, plan, pick, mode: str, user_id, guild_id, channel_id, lang: str, hidden: bool = False):
    """The plan for the skill this weapon's fire mode uses (the same hero, campaign and rules), or ``plan`` itself."""
    if mode == SINGLE and pick is not None:
        from cocbot.combat import auto_modes, max_shots
        if max_shots(pick.attacks, pick.skill)[0] == 0:
            from cocbot.characters.service import InvalidState
            from cocbot.i18n import Msg
            bursts, _ = auto_modes(pick.skill, pick.attacks)
            raise InvalidState(Msg("fx18t_burst_only" if bursts else "fx17b_auto_only", weapon=pick.name))
    if plan.target.kind != "skill" or plan.target.investigator is None:
        return plan
    to = target_skill(pick, plan.target.key, mode)
    if to is None:
        return plan
    row = conn.execute("SELECT i.name FROM skill_def_i18n i JOIN skill_defs d ON d.skill_id=i.skill_id "
                       "WHERE d.key=? AND i.lang='en'", (to,)).fetchone()
    if row is None:
        return plan
    from apps.discord_bot.main import specialization_title
    from cocbot.campaigns.checks import plan_check
    new = plan_check(conn, user_id, guild_id, channel_id, row[0], hidden=hidden)
    if new.target.key != to or new.target.investigator is None or new.target.investigator.id != plan.target.investigator.id:
        return plan
    return specialization_title(conn, new, lang)


def why_line(conn, roll, lang: str) -> Optional[str]:
    """The roll's post: which skill was used and why, when the weapon picked is of another skill (None otherwise)."""
    from cocbot.combat_pick import of_roll
    from cocbot.i18n import render
    if roll is None or roll.subject_kind != "skill":
        return None
    pick = of_roll(conn, roll.id)
    if pick is None or not pick.skill or pick.skill == roll.subject_key:
        return None
    for (src, mode), dst in SWITCHES.items():
        if src == pick.skill and dst == roll.subject_key:
            return render(f"b16d_skill_{mode}", lang, weapon=pick.name, used=_name(conn, dst, lang),
                          own=_name(conn, src, lang))
    return None


def _name(conn, key: str, lang: str) -> str:
    from apps.discord_bot.improvement_views import skill_name
    return skill_name(conn, key, lang)
