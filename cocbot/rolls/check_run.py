from __future__ import annotations

import dataclasses
import logging
from dataclasses import dataclass
from typing import Optional, Tuple

from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import CharacterError, InvalidState
from cocbot.db.connection import get_conn

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class CheckArgs:
    """The options of one /check, kept so the request's roll buttons make the same roll later."""
    target_or_skill: str
    bonus_penalty: int = 0
    difficulty: str = "regular"
    talents: bool = True
    hidden: bool = False
    declare: Optional[str] = None
    range: Optional[str] = None             # normal | long | very_long | point_blank (a ranged check)
    bullets: int = 0                        # automatic fire (apps/discord_bot/combat_views.auto_fire)
    shots: int = 0                          # several shots in a round (combat_views.several_shots)
    weapon: Optional[str] = None            # /check weapon:, the weapon named up front
    pick: Optional[object] = None           # the weapon picked (cocbot.combat_pick.Pick)
    same_target: Optional[bool] = None      # a shotgun's two shots at one target (True) or two
    also: Optional[str] = None              # a combined roll's second subject (cocbot.rolls.combined)
    need: str = "both"                      # both must succeed, or either is enough
    dual: bool = False                      # one hand's attack under dual wielding (cocbot.combat_dual)
    prompted: bool = False                  # a party prompt's roll (never read as a loss's INT roll)
    targets: int = 1
    yards: int = 0
    volley: Optional[int] = None


class PickNeeded(Exception):
    """A weapon-skill roll whose weapon is not picked yet: nothing is rolled; the caller asks
    (apps/discord_bot/weapon_pick_views.py) and comes back with CheckArgs.pick set."""

    def __init__(self, plan):
        super().__init__("pick needed")
        self.plan = plan


def args_pick(conn, plan, args: CheckArgs, lang: str):
    """The weapon for this roll: the one picked, else the one /check weapon: names (refused in words
    when it names none that fits), else None for a roll that is not asked; raises PickNeeded for a weapon-skill roll
    by an investigator with neither. Under the dual-wielding option the roll is checked first and
    the weapon marked (cocbot.combat_dual)."""
    if getattr(args, "dual", False):
        from cocbot import combat_dual as DW
        DW.before_pick(conn, plan)
        return DW.after_pick(conn, plan, _args_pick(conn, plan, args, lang))
    return _args_pick(conn, plan, args, lang)


def _args_pick(conn, plan, args: CheckArgs, lang: str):
    from cocbot import combat_pick as P
    if args.pick is not None:
        P.check_era(plan, args.pick)
        return args.pick
    if args.weapon and str(args.weapon).strip():
        return P.resolve(conn, plan, str(args.weapon), lang)
    if P.needs(conn, plan):
        raise PickNeeded(plan)
    return None


class RequestGone(Exception):
    """The plan made at a request's roll press is not for the campaign or the investigator the request was
    made for (``code``: the reason told to the roller). Nothing is rolled."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class PickWithdrawn(Exception):
    """The person whose pick stands is no longer a Keeper or assistant of the request's campaign at
    "Roll with it". Nothing is rolled."""


def regular_only(target) -> bool:
    """A Sanity or Luck roll is made against the current value, at Regular only (Keeper Rulebook p. 154;
    Investigator Handbook p. 220): a difficulty asked for it is dropped and the post says so."""
    from cocbot.rolls.rules import NO_DICE_SUBJECTS
    return getattr(target, "kind", None) == "characteristic" and str(getattr(target, "key", "")).upper() in NO_DICE_SUBJECTS


def combined_plan(conn, user_id, guild_id, channel_id, plan, args, lang: str):
    """(the plan to roll, its cocbot.rolls.combined.Combined) for /check also:, refused in words
    (InvalidState) when the two cannot make a combined roll. A psychic power named second is rolled first, so its cost
    is asked as for any roll of it."""
    from cocbot.skill_names import specialization_title
    from cocbot.campaigns.checks import plan_check
    from cocbot.i18n import Msg
    from cocbot.rolls import combined as CR
    other = specialization_title(conn, plan_check(conn, user_id, guild_id, channel_id, str(args.also),
                                                  hidden=args.hidden), lang)
    from cocbot.rolls.service import check_typed_dice
    check_typed_dice(other.target, args.bonus_penalty)
    with_ = CR.not_with(bullets=args.bullets, shots=args.shots > 1, range=args.range, weapon=args.weapon)
    if with_ is not None:
        raise InvalidState(Msg("b16r_not_with", option=with_))
    why = CR.plan_refusal(conn, plan.target, other.target)
    if why is not None:
        raise InvalidState(Msg(why))
    first, second = plan.target, other.target
    if CR.psychic_either(first, second, args.need):     # a psychic power needs both (P p. 85)
        raise InvalidState(Msg("fx16b_psychic_both"))
    if CR.psychic_first(first, second):
        plan, first, second = other, second, first
    label = second.label
    mode = args.need if args.need in CR.MODES else CR.BOTH
    return plan, CR.Combined(second.kind, str(second.key), label, int(second.value), mode, alias=second.alias)


def verify_request(conn, plan, pin, picker):
    campaign_id, investigator_id = pin
    if plan.campaign is None or plan.campaign.id != campaign_id:
        raise RequestGone("tk_gone_campaign")
    inv = plan.target.investigator
    if plan.context is None or inv is None or inv.id != investigator_id:
        raise RequestGone("tk_gone_hero")
    if picker is not None:
        try:
            CampaignService(conn).require_keeper(picker, campaign_id)
        except CharacterError:
            raise PickWithdrawn() from None


def run_check(db_path: str, user_id: object, guild_id: Optional[object], channel_id: Optional[object],
              args: CheckArgs, lang: str, request_id: Optional[object], *, declare: Optional[str] = None,
              keeper_picked: bool = False, pin: Optional[Tuple[int, int]] = None, picker: Optional[object] = None,
              judge_dying: bool = True, tx=None, standard_actor=None, judge_hit=None, question_subject=None):
    """The one path of a /check (the command, and the request's "Roll with it" and "Roll without the talent"): the
    plan made now (the hero and the campaign's rules as they are), then RollTalentService.check. ``declare`` replaces
    the stored option (the request's buttons). Returns (plan, CheckOutcome); refusals raise as the command's do.
    ``pin`` (campaign id, investigator id) is what a request was made for: a plan for another campaign
    or investigator raises RequestGone; ``picker`` (the user whose pick "Roll with it" carries) must still be a Keeper
    or assistant of that campaign, else PickWithdrawn. Both before anything is rolled. A weapon-skill
    roll by an investigator with no weapon picked or named raises PickNeeded, rolling nothing."""
    from contextlib import ExitStack, nullcontext
    from cocbot.skill_names import specialization_title
    from cocbot.campaigns.checks import plan_check
    from cocbot.pulp.roll_talents import RollTalentService
    # A button that judges the roll in the same transaction supplies its one_tx connection.
    with (get_conn(db_path) if tx is None else nullcontext(tx)) as conn, ExitStack() as stack:
        plan = plan_check(conn, user_id, guild_id, channel_id, args.target_or_skill, hidden=args.hidden,
                          question_subject=question_subject)
        if tx is None and (judge_hit or (judge_dying and plan.target.key in ("CON", "INT") and plan.context is not None)):
            from cocbot.pulp.one_tx import one_tx
            conn = stack.enter_context(one_tx(conn))
            plan = plan_check(conn, user_id, guild_id, channel_id, args.target_or_skill, hidden=args.hidden,
                              question_subject=question_subject)
        if pin is not None:
            verify_request(conn, plan, pin, picker)
        plan = specialization_title(conn, plan, lang)
        from cocbot.rolls.service import check_typed_dice
        check_typed_dice(plan.target, args.bonus_penalty)
        also = None
        if args.also and str(args.also).strip():    # the second subject, read and checked before the dice
            plan, also = combined_plan(conn, user_id, guild_id, channel_id, plan, args, lang)
        bonus_penalty, difficulty = args.bonus_penalty, args.difficulty
        from cocbot.pulp.judged import waiting
        if regular_only(plan.target) or (judge_dying and also is None and
                                         waiting(conn, plan, args.target_or_skill, args.prompted)):
            difficulty = "regular"
        if args.range:                      # a range band sets the difficulty or adds a bonus die
            from cocbot.combat import band_dice
            from cocbot import combat
            if plan.target.kind != "skill" or not combat.ranged(conn, plan.target.key):
                from cocbot.i18n import Msg
                raise InvalidState(Msg("cb_range_not_ranged", skill=plan.target.label))
        # asked before anything is rolled (a combined roll takes no weapon)
        pick = args_pick(conn, plan, args, lang) if also is None else None
        from cocbot.combat_skill import SINGLE, switched      # a machine gun's single shot: Rifle
        plan = switched(conn, plan, pick, SINGLE, user_id, guild_id, channel_id, lang, args.hidden)
        if args.range:                      # a shotgun's shot keeps its difficulty (the pick's damage)
            from cocbot.combat import band_dice
            from cocbot import combat
            shot = pick is not None and combat.spreading_shot(pick.skill or plan.target.key, pick.damage)
            bonus_penalty, difficulty = band_dice(args.range, bonus_penalty, difficulty, shot, pick=pick,
                                                  throw=plan.target.key == combat.THROW_SKILL,
                                                  thrown_weapon=combat.thrown_weapon(pick))
        if pick is not None:                        # an empty gun is refused before the dice
            from cocbot.combat_ammo import refuse_empty
            inv = plan.target.investigator
            refuse_empty(conn, inv.id if inv is not None else None, pick, plan.target.key)
        out = RollTalentService(conn).check(
            plan, user_id, guild_id=guild_id, channel_id=channel_id, bonus_penalty=bonus_penalty,
            difficulty=difficulty, talents_on=args.talents, declare=declare if declare is not None else args.declare,
            request_id=request_id, keeper_picked=keeper_picked, pick=pick, also=also)
        if args.range and getattr(out, "roll", None) is not None:
            from cocbot import combat
            combat.record_range(conn, out.roll.id, args.range)
        if judge_hit and getattr(out, "roll", None) is not None:
            from cocbot.campaigns.service import CampaignService
            judge_hit(CampaignService(conn), out.roll)
        elif judge_dying and getattr(out, "roll", None) is not None:
            from cocbot.pulp.states import judge_con_roll, judge_dying_roll
            if judge_dying_roll(conn, out.roll) is None:    # or the CON roll to stay conscious
                if out.roll.subject_key == "CON" and out.roll.rules.ruleset != "pulp":
                    from cocbot.pulp.states_std import judge_standard_check, judge_standard_dying
                    if standard_actor is None:
                        judge_standard_dying(conn, out.roll)
                    else:
                        wound = judge_standard_check(conn, out.roll, standard_actor, lang)
                        out = dataclasses.replace(out, wound=wound)
                else:
                    judge_con_roll(conn, out.roll)
            from cocbot.campaigns.sanity_day import judge_typed_int     # or the loss's INT roll
            if not getattr(args, "prompted", False):
                judge_typed_int(conn, out.roll, lang, typed=args.target_or_skill)
        if getattr(out, "roll", None) is not None:      # an augmented use's Sanity, once
            from cocbot.pulp.augment import settle as settle_augment
            try:
                settle_augment(conn, out.roll, user_id)
            except CharacterError:                      # the roll stands; its post says no Sanity was written
                log.warning("Could not write an augmented use's Sanity (roll %s)", out.roll.id, exc_info=True)
            # what the point sets (the day's insanity, permanent insanity at 0) is written now, before
            # any Discord call, on every path that rolls here; the post's reading later finds it set (assess is once)
            from cocbot.pulp.augment import san_line
            ev = san_line(conn, out.roll)
            if ev is not None:
                from cocbot.campaigns import sanity_day as SD
                try:
                    SD.assess(conn, user_id, out.roll.campaign_id, out.roll.investigator_id, ev, lang)
                except Exception:                       # noqa: BLE001 - the roll and the point stand; logged
                    log.warning("Could not judge an augmented use's Sanity (roll %s)", out.roll.id, exc_info=True)
    return plan, out
