"""Opposed rolls (docs/ROLLS.md, "Opposed rolls"): two sides roll, each with its own skill, characteristic or value.

The side that starts is a /check with ``opposed:True``: a ``rolls`` row whose ``opposed_of`` is its own id (migration
110). The answer is another ``rolls`` row, rolled by someone else, whose ``opposed_of`` is the starter's id. Neither
side takes after-roll talents or a push; each side gets /check's automatic talent die. Each side's
player may spend Luck on their own roll as on any roll (after_side_luck). "Once" is decided inside the ``BEGIN IMMEDIATE`` transaction that writes the
answer, from the stored rows (and the unique index on the answer refuses a second one).
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Callable, Optional, Tuple

from engine.table.journal import JournalError
from engine.table.records import Offer
from engine.table.test_sets import run_set
from cocbot import combat_attacks
from engine.storage.one_tx import one_tx
from cocbot.specializations import save_planned
from cocbot.rolls.outcome import outcome
from cocbot.campaigns.checks import CheckPlan
from engine.errors import CharacterError, InvalidState, NotFound
from engine.text.i18n import Msg, age_seconds, utc_epoch
from cocbot.mechanics.checks import SuccessLevel
from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
from cocbot.rolls.service import Change, Roll, RollService
from engine.table import audience
from engine.text import refusals

OPPOSED_WINDOW_SECONDS = LUCK_WINDOW_SECONDS        # the window of a roll's other buttons
# critical over extreme over hard over regular over a failure or a fumble (Keeper Rulebook pp. 90-91)
_RANK = {SuccessLevel.FUMBLE: 0, SuccessLevel.FAIL: 0, SuccessLevel.SUCCESS: 1, SuccessLevel.HARD: 2,
         SuccessLevel.EXTREME: 3, SuccessLevel.CRITICAL: 4}


@dataclass(frozen=True)
class Opposed:
    first: Roll                 # the side that started it
    second: Roll                # the side that answered
    winner: Optional[Roll]      # None: an impasse
    by: str                     # "level", "value" or "impasse"; a combat roll: "hit", "dodged", "fought",
                                # "no_hit" (two failures) or "ask" (the Keeper says whether the defender dodged)
    already: bool = False       # the answer was stored before this press
    combat: Optional[str] = None        # "dodge", "fight_back" or "ask" for an attack (cocbot.combat)
    attacker_id: Optional[int] = None   # the attacking side's roll
    assumed: Optional[str] = None       # "started" (the attacker taken as the side that started) or "swapped"
    ticks_back: Tuple[str, ...] = ()    # skills whose tick the tie's Luck took back (from spend_tie_luck)
    hh_back: Tuple[dict, ...] = ()      # Heavy Hitter payments given back (cocbot.combat_attacks.give_back_heavy_hitter)

    @property
    def possible_escape(self) -> bool:
        """A Pulp Dodge opened the contest and lost to Fighting or an NPC value (Pulp pp. 63-64)."""
        return (self.first.rules.ruleset == "pulp" and self.combat == "dodge" and self.by == "hit"
                and self.first.subject_key == "dodge" and self.second.subject_key != "throw")


def rank(roll: Roll) -> int:
    """A malfunction and a failed use both rank as failures."""
    return _RANK[outcome(roll).level]


def compare(first: Roll, second: Roll) -> Tuple[Optional[Roll], str]:
    """The better level wins; the same level, the higher value; the same value too, an impasse."""
    a, b = rank(first), rank(second)
    if a != b:
        return (first if a > b else second), "level"
    if first.target != second.target:
        return (first if first.target > second.target else second), "value"
    return None, "impasse"


def judge_attack(case: str, attacker: Roll, defender: Roll) -> Tuple[Optional[Roll], str]:
    """An attack against a Dodge or against fighting back. Two
    failures: no one is hit. Against a Dodge the attacker hits only with the better level; a tie dodges. Against
    fighting back the attacker hits with the same level or better; the defender's better level hits the attacker."""
    a, d = rank(attacker), rank(defender)
    if a == 0 and d == 0:
        return None, "no_hit"
    if a == d == _RANK[SuccessLevel.EXTREME]:  # Luck down to 01 breaks the tie.
        if outcome(attacker).lowered_to_one and not outcome(defender).lowered_to_one:
            return attacker, "hit"
        if outcome(defender).lowered_to_one and not outcome(attacker).lowered_to_one:
            return defender, ("dodged" if case == "dodge" else "fought")
    if case == "dodge":
        return (attacker, "hit") if a > d else (defender, "dodged")
    return (attacker, "hit") if a >= d else (defender, "fought")


# --- Luck on a tied Extreme (Pulp Cthulhu p. 62) ------------------------------------------------------------

@dataclass(frozen=True)
class TieLuck:
    roll: Roll                  # the side the spend would help (the one the tie goes against)
    cost: int                   # Luck to lower its roll to 01
    luck: int                   # its Luck now


def tie_luck(svc: RollService, out: Opposed) -> Optional[TieLuck]:
    """(Pulp Cthulhu p. 62): in an attack where both sides hold an Extreme success, a Pulp hero on the side the
    tie goes against (the attacker against a dodge, the defender against fighting back) may spend Luck to lower the
    roll to 01: still an Extreme success, but it beats the other's. None when it is not offered: not that tie, that
    side already spent Luck (the other side's spend does not count) or the winner is already at
    01, a later roll by that hero, damage was rolled from the result, the side is no Pulp hero with the Luck, the campaign's
    Luck rules forbid it, or the roll's Luck window has passed."""
    if out.combat not in ("dodge", "fight_back") or out.attacker_id is None or out.winner is None:
        return None
    first, second = out.first, out.second
    if not (outcome(first).level == outcome(second).level == SuccessLevel.EXTREME):
        return None
    loser = second if out.winner.id == first.id else first
    from cocbot.pulp.insane_failures import luck_refusal
    if luck_refusal(svc.conn, loser):
        return None
    # each side keeps its own once-per-roll spend: the other side's Luck does not take this one away
    if loser.luck_spent or outcome(out.winner).lowered_to_one:
        return None
    if not svc._is_latest(loser):           # the limits ordinary Luck has
        return None
    if loser.investigator_id is None or loser.subject_kind != "skill" or loser.rules.ruleset != "pulp" \
            or loser.luck_scope == "none":
        return None
    from cocbot.combat import damage_rolled
    if damage_rolled(svc.conn, first.id) or damage_rolled(svc.conn, second.id):
        return None
    cost = int(loser.effective) - 1
    luck = svc._current_luck(loser)
    if cost < 1 or luck is None or luck < cost or not svc._spending_allowed_now(loser):
        return None
    if loser.rules.luck_cap and cost > int(loser.rules.luck_cap):
        return None
    if age_seconds(loser.created_at, svc.clock()) > LUCK_WINDOW_SECONDS:
        return None
    from cocbot.characters.collection import playing_campaign
    if loser.luck_scope == "personal" and playing_campaign(svc.conn, loser.investigator_id):
        return None
    return TieLuck(loser, cost, int(luck))


def spend_tie_luck(svc: RollService, first_id: int, user_id: object, *, request_id: Optional[object] = None) -> Opposed:
    """The spend tie_luck offers, by the helped side's roller, once (a replay of the request returns the result
    as it stands); the result judged again."""
    conn = svc.conn
    with run_set(conn) as batch:
        if request_id is not None and conn.execute("SELECT 1 FROM roll_events WHERE request_id=?",
                                                   (str(request_id),)).fetchone():
            return answered(svc, first_id)  # type: ignore[return-value]
        out = answered(svc, first_id)
        if out is None:
            raise NotFound(Msg("po_not_found"))
        offer = tie_luck(svc, out)
        if offer is None:
            raise InvalidState(Msg("sw_d_tie_gone"))
        roll = offer.roll
        if why := audience.refusal(svc.conn, audience.ACTOR, audience.About(actor=roll.user_id), user_id):
            public = roll.visibility == "public"     # the hero named only where the roll is shown to everyone
            raise InvalidState(refusals.message(why, audience.ACTOR, name=roll.investigator_name if public else None,
                                                private=not public))
        why = batch.allow(roll, Change(svc, "tie", (offer,)), single_revision=True)
        if why is not None:
            raise InvalidState(why)
        level = SuccessLevel.EXTREME.name
        svc.adjust(batch, roll, user_id, request_id, offer.cost, offer.luck, 1, level, 1,
                   (outcome(roll).rolled.name, level))
        from cocbot.rolls.improvement import withdraw_unearned      # Luck spent: no tick from this roll
        withdraw_unearned(conn, roll.id)
        back, hh = _other_side(conn, out, roll, user_id, "tie")
    now = answered(svc, first_id)
    if now is None:
        return now  # type: ignore[return-value]
    return replace(now, ticks_back=(back,) if back else (), hh_back=tuple(hh))


def _other_side(conn, out: Opposed, roll: Roll, user_id: object, why: str):
    """What a side's Luck takes from the other side, in the caller's transaction: the tick it had set and no longer
    earns (as the attacker swap takes it) and its Heavy Hitter payment whose hit no longer stands.
    Returns (the skill key whose tick went or None, the give-backs)."""
    from cocbot.combat_attacks import give_back_heavy_hitter
    from cocbot.rolls.improvement import withdraw_unearned
    other = out.second if roll.id == out.first.id else out.first
    back = withdraw_unearned(conn, other.id)
    return back, give_back_heavy_hitter(conn, [other.id], user_id, why)


def after_side_luck(conn, roll: Roll, user_id: object) -> Optional[dict]:
    """Luck spent on one side of an opposed roll (RollService.spend_luck, in its transaction): the
    comparison is judged again from the stored results, and what the other side loses by it is taken back, as the
    tie's Luck does. None while the roll is unanswered (the answer reads the new result). Returns {"first",
    "ticks_back", "hh_back"}."""
    first = int(roll.opposed_of)
    out = answered(RollService(conn), first)
    if out is None:
        return None
    back, hh = _other_side(conn, out, roll, user_id, "luck")
    return {"first": first, "ticks_back": (back,) if back else (), "hh_back": tuple(hh)}


def _result(svc: RollService, first_id: int, second_id: int, already: bool = False) -> Opposed:
    first, second = svc._get(first_id), svc._get(second_id)
    from cocbot.combat_attacks import attack_case
    case, attacker = attack_case(svc.conn, first, second)
    if outcome(first).waiting or outcome(second).waiting:
        return Opposed(first, second, None, "waiting", already, case, getattr(attacker, "id", None))
    if case is None:
        winner, by = compare(first, second)  # type: ignore[arg-type]
        return Opposed(first, second, winner, by, already)  # type: ignore[arg-type]
    if case == "firearm":           # no winner, no damage from here: the shooter's own /check decides (K p. 113)
        return Opposed(first, second, None, "firearm", already, "firearm", attacker.id)  # type: ignore[arg-type,union-attr]
    from cocbot.combat_attacks import assumed_attacker
    assumed = assumed_attacker(svc.conn, first, second)
    if case == "ask":
        return Opposed(first, second, None, "ask", already, "ask", attacker.id, assumed)  # type: ignore[arg-type,union-attr]
    defender = second if attacker.id == first.id else first  # type: ignore[union-attr]
    winner, by = judge_attack(case, attacker, defender)  # type: ignore[arg-type]
    return Opposed(first, second, winner, by, already, case, attacker.id, assumed)  # type: ignore[arg-type,union-attr]


def _refuse_kind(plan: CheckPlan, bp: int) -> None:
    """Not a Sanity or Luck check: neither is opposed (and a Sanity check keeps the Keeper's loss button)."""
    from cocbot.rolls.service import check_typed_dice
    check_typed_dice(plan.target, bp)
    if plan.target.kind == "characteristic" and plan.target.key in ("SAN", "LUCK"):
        raise InvalidState(Msg("po_not_kind"))


def refuse_shot(conn, plan: CheckPlan) -> None:
    """(Keeper Rulebook p. 113: a firearm roll is not opposed): a firearm or bow roll is never a side
    of an opposed roll, starting or answering. Refused in words pointing to /check, before the weapon question and
    before anything is rolled, so no round is taken."""
    t = plan.target
    if t.kind != "skill":
        return
    from cocbot import combat as C
    if C.family(conn, t.key) in (C.FIREARM, C.BOW):
        raise InvalidState(Msg("fx15w_opposed_shot", skill=t.label))


def _roll(svc: RollService, plan: CheckPlan, user_id, guild_id, channel_id, bonus_penalty: int,
          talents: bool = True, pick=None, open_run: Optional[str] = None) -> Roll:
    """One side, rolled as /check rolls it for that investigator: the automatic talent die included unless the
    starter's /check said talents:False. A run talent's die (cocbot.pulp.runs), and
    ``open_run``, the one declared on this side (declared_run)."""
    from cocbot.pulp.roll_talent_service import RollTalentService
    if open_run and open_run != "insane_appearance" and plan.target.kind == "characteristic":
        # Both sides already own a transaction. Nest the usual declaration,
        # including the die limit and the one failure draw, inside it.
        return RollTalentService(svc.conn, clock=svc.clock).check(
            plan, user_id, guild_id=guild_id, channel_id=channel_id, bonus_penalty=bonus_penalty,
            talents_on=talents, declare=open_run).roll
    if pick is not None:
        from cocbot.combat_ammo import refuse_empty
        inv = plan.target.investigator
        refuse_empty(svc.conn, inv.id if inv else None, pick, plan.target.key)
    return RollTalentService(svc.conn, clock=svc.clock).roll_auto(plan, user_id, guild_id=guild_id,
                                                                  channel_id=channel_id, bonus_penalty=bonus_penalty,
                                                                  talents_on=talents, pick=pick, open_run=open_run)


def declared_run(conn, plan: CheckPlan, declare: Optional[str], keeper_picked=False) -> Optional[str]:
    """An opposed Dodge can open a run or augment a roll in a standing run."""
    if not (declare and str(declare).strip()):
        return None
    from cocbot.pulp.roll_talent_service import RollTalentService
    from cocbot.pulp.runs import run_key
    held, effect = RollTalentService(conn).resolve_declare(plan, declare, keeper_picked=keeper_picked)
    if (plan.target.kind == "characteristic" and held.talent.startswith("insane_")
            and effect == "bonus_die" and not held.part.luck):
        return held.talent
    if held.talent == "insane_constitution":
        raise InvalidState(Msg("fx18p_opposed_con"))
    if not run_key(held.talent) and held.talent not in ("insane_skill_augmentation", "insane_appearance"):
        from cocbot.ui.talent_text import talent_display
        raise InvalidState(Msg("fx18p_opposed", talent=talent_display(held.talent)))
    return held.talent


def opposed_check_plan(user_id, guild_id, channel_id, raw: str, lang: str, pending=None):
    """The plan /check makes for this person here (their own investigator, or a typed number)."""
    from cocbot.skill_names import specialization_title
    from cocbot.campaigns.checks import plan_check
    def make(conn):
        return specialization_title(conn, plan_check(conn, user_id, guild_id, channel_id, raw, pending=pending), lang, pending)
    return make


def open_check(conn, user, guild, channel_id, args, lang):
    from cocbot.rolls.check_run import args_pick
    if args.difficulty != "regular" or args.hidden:
        raise InvalidState(Msg("b16t_po_options"))
    pending = []
    plan = opposed_check_plan(user, guild, channel_id, args.target_or_skill, lang, pending)(conn)
    refuse_shot(conn, plan)             # before the weapon question, nothing rolled
    if plan.target.kind == "numeric" and (args.weapon or args.pick):
        raise InvalidState(Msg("b15w_number_opposed"))     # a plain number roll
    pick = args_pick(conn, plan, args, lang)                # PickNeeded asks first
    return start(RollService(conn), plan, user, guild_id=guild,
                 channel_id=channel_id, bonus_penalty=args.bonus_penalty,
                 talents=getattr(args, "talents", True) is not False, pick=pick,   # talents:False
                 declare=args.declare, pending=pending)


def answer_check(conn, first_id, user, guild, channel_id, args, lang):
    from cocbot.characters.check_target import CheckTargetError
    from cocbot.rolls.check_run import PickNeeded
    first = RollService(conn)._get(first_id)
    if not first or first.visibility != "public" or first.opposed_of != first_id or first.channel_id != str(channel_id):
        raise NotFound(Msg("po_not_found"))
    if why := invitation_refusal(conn, first, user):
        raise InvalidState(why)
    bp = args.bonus_penalty
    pending = [] if args.pick is None else None
    plan = opposed_check_plan(user, guild, channel_id, args.target_or_skill, lang, pending)
    pick = args.pick
    if pick is None:
        try:
            from cocbot import combat_pick as CP
            first_plan = plan(conn)
            refuse_shot(conn, first_plan)   # answer() below says it, no question
            if CP.needs(conn, first_plan) and str(user) != first.user_id \
                    and answered(RollService(conn), first.id) is None:
                raise PickNeeded(first_plan)
        except (CharacterError, CheckTargetError):
            pass                        # the answer below refuses it in its own words
    save_planned(conn, pending)
    return answer(RollService(conn), first.id, user, plan,
                 guild_id=guild, channel_id=channel_id, bonus_penalty=bp, pick=pick,
                 declare=args.declare)


def supersede_rulings(conn, first_id):
    """Retire the comparison's old alternatives together, leaving any answered ruling intact."""
    from engine.storage import questions
    with one_tx(conn):
        questions.close_matching(conn, "stale",
            "SELECT question_id FROM questions WHERE roll_id=:roll AND kind IN ('swap','defence')",
            dict(roll=first_id), answer="replaced")


def judge_terms(out, kind, offer=None):
    """The question snapshot and its pressing audience, independent of who saw the comparison."""
    rid, cid = out.first.id, out.first.campaign_id
    if kind == "tie":
        side = offer.roll
        judges = audience.ACTOR, audience.About(actor=side.user_id, name=side.investigator_name)
        return "opener", judges, dict(roll=rid, campaign=side.campaign_id, investigator=side.investigator_id,
                                       user=side.user_id, amounts={"luck": offer.luck},
                                       data=dict(cost=offer.cost, side=side.id, version=side.state_version))
    users = [str(out.first.user_id), str(out.second.user_id)]
    judges = ((audience.GM, audience.About(campaign=cid)) if cid else
              (audience.SIDES, audience.About(people=users)))
    return ("keeper" if cid else "rollers"), judges, dict(
        roll=rid, campaign=cid, data=dict(users=sorted(users) if kind == "defence" else users))


def defence_offers(out, caption):
    """Only a typed reply whose meaning is still unknown needs a ruling after the second test."""
    if out.by != "ask":
        return ()
    _, (may, _), _ = judge_terms(out, "defence")
    return tuple(Offer((), None, (), key="answer_" + key, label=caption(text), may=may,
                       style="primary", emoji=icon)
                 for key, text, icon in (("dodge", "sw_c_btn_dodged", "🌀"),
                                         ("fight_back", "sw_c_btn_fought", "⚔️")))


def adjudicate(tx, rid, actor, key, request):
    svc = RollService(tx)
    if key == "tie":
        return spend_tie_luck(svc, rid, actor, request_id=f"tie:{request}"), None
    if key == "swap":
        new, stored = swap_attacker(svc, rid, actor)
        return new, None if stored else "fx12b_swap_done"
    before = answered(svc, rid)
    changed = before and before.by == "ask"
    return choose_defence(svc, rid, key, actor), None if changed else "sw_c_ask_done"


def open_numbers(conn, channel, user):
    svc = RollService(conn)
    rows = conn.execute(
        "SELECT roll_id FROM rolls WHERE channel_id=? AND opposed_of=roll_id "
        "AND utc_epoch(created_at) >= utc_epoch(strftime('%Y-%m-%dT%H:%M:%fZ','now','-30 minutes')) ORDER BY roll_id",
        (str(channel),))
    return [r[0] for r in rows if can_answer(svc, svc._get(r[0]), user)]


def start(svc: RollService, plan: CheckPlan, user_id: object, *, guild_id: Optional[object] = None,
          channel_id: Optional[object] = None, bonus_penalty: int = 0, talents: bool = True, pick=None,
          declare: Optional[str] = None, keeper_picked=False, pending=None) -> Roll:
    """Roll and store the first side (regular difficulty, never private), marked as starting an opposed roll.
    ``pick``, the weapon picked before it (cocbot.combat_pick). ``declare`` (declared_run)."""
    if plan.private or plan.concealed:
        raise InvalidState(Msg("b16t_po_options"))      # a run talent may be declared now
    _refuse_kind(plan, bonus_penalty)
    refuse_shot(svc.conn, plan)
    conn = svc.conn
    save_planned(conn, pending)
    with run_set(conn) as batch:
        open_run = declared_run(conn, plan, declare, keeper_picked)
        roll = _roll(svc, plan, user_id, guild_id, channel_id, bonus_penalty, talents, pick, open_run)
        batch.join(roll.id, roll.id, until=int(utc_epoch(roll.created_at)) + OPPOSED_WINDOW_SECONDS)
    return svc._get(roll.id)  # type: ignore[return-value]


def answered(svc: RollService, first_id: int) -> Optional[Opposed]:
    """The stored result of the opposed roll started by ``first_id``, or None while it is unanswered."""
    r = svc.conn.execute("SELECT roll_id FROM rolls WHERE opposed_of=? AND roll_id<>?",
                         (int(first_id), int(first_id))).fetchone()
    return None if r is None else _result(svc, int(first_id), int(r[0]), already=True)


def invitation_closed(roll):
    return age_seconds(roll.created_at, datetime.now(timezone.utc)) > OPPOSED_WINDOW_SECONDS


def _expired(svc, first):
    return age_seconds(first.created_at, svc.clock()) > OPPOSED_WINDOW_SECONDS


def invitation_refusal(conn, first, user):
    """Check the active table before offering a form and again inside the answer transaction."""
    from engine.storage.channel_links import linked_channel
    from engine.table import recovery
    link = linked_channel(conn, first.channel_id)
    campaign = link[0] if link else None
    if campaign is not None and not audience.may(conn, audience.MEMBER, audience.About(campaign=campaign), user):
        return refusals.message(audience.NOT_YOURS, audience.MEMBER)
    if recovery.forfeited(conn, first.id):
        archived = conn.execute(
            "SELECT e.character_id, c.name FROM events e LEFT JOIN characters c ON c.character_id=e.character_id "
            "WHERE e.kind='sheet.forfeit' AND e.ref=? AND e.campaign_id IS NULL "
            "AND json_extract(e.lines,'$[0].key')='contest' LIMIT 1", (first.id,)).fetchone()
        if archived:
            return Msg("archive_opposed", name=archived[1] or f"#{archived[0]}")
        return Msg("archive_ended")
    if campaign != first.campaign_id:
        return Msg("opposed_moved")


def can_answer(svc: RollService, first: Roll, user_id: object) -> bool:
    """Can this person reopen the public invitation? The form still checks the chosen subject."""
    from cocbot.campaigns.standing import refusal, roll_campaign
    return (first.opposed_of == first.id and not first.opposed_by and first.visibility == "public"
            and not invitation_refusal(svc.conn, first, user_id)
            and first.user_id != str(user_id) and not _expired(svc, first)
            and not refusal(svc.conn, roll_campaign(first), first.investigator_id))


@contextmanager
def _answer_set(conn):
    try:
        with run_set(conn) as batch:
            yield batch
    except JournalError as error:
        raise InvalidState(Msg("roll_rolled_back")) from error


def answer(svc: RollService, first_id: int, user_id: object, plan_for: Callable[[object], CheckPlan], *,
           guild_id: Optional[object] = None, channel_id: Optional[object] = None,
           bonus_penalty: int = 0, pick=None, declare: Optional[str] = None, keeper_picked=False) -> Opposed:
    """Roll the other side for ``user_id`` with the plan ``plan_for(conn)`` makes (the presser's own investigator, or
    a typed number). Decided in one transaction from what is stored: an opposed roll already answered returns that
    result (``already``); the starter cannot answer; after the window nobody can. A number in a campaign's channel
    is a non-player character's value: only a Keeper or assistant there may type one. ``pick``, the
    weapon the answering side picked before it (fighting back)."""
    conn = svc.conn
    with _answer_set(conn) as batch:
        first = svc._get(first_id)
        if (first is None or first.opposed_of != first.id or first.visibility != "public"
                or first.channel_id != (str(channel_id) if channel_id is not None else None)):
            raise NotFound(Msg("po_not_found"))
        if why := invitation_refusal(conn, first, user_id):
            raise InvalidState(why)
        done = answered(svc, first.id)
        if done is not None:
            if done.second.visibility != "public" or done.second.channel_id != first.channel_id:
                raise NotFound(Msg("po_not_found"))
            return done
        if why := audience.refusal(conn, audience.OTHERS, audience.About(actor=first.user_id), user_id):
            raise InvalidState(refusals.message(why, audience.OTHERS))
        if _expired(svc, first):
            raise InvalidState(Msg("po_expired"))
        from cocbot.campaigns.standing import require_roll
        require_roll(conn, first)
        why = batch.invitation(first.id, user_id, channel_id, first.campaign_id)
        if why == "expired":
            raise InvalidState(Msg("po_expired"))
        if why == "sheet":
            raise InvalidState(refusals.message(audience.NOT_YOURS, audience.MEMBER))
        if why:
            raise InvalidState(Msg(refusals.runner_key(why, roll=True)))
        plan = plan_for(conn)
        _refuse_kind(plan, bonus_penalty)
        refuse_shot(conn, plan)
        if plan.target.kind != "numeric" and plan.target.investigator is None:
            raise InvalidState(Msg("po_needs_investigator"))      # a name is the presser's own investigator's value
        if plan.concealed or plan.private or (plan.campaign.id if plan.campaign else None) != first.campaign_id:
            raise JournalError("Invalid response plan")
        if plan.target.kind == "numeric" and plan.campaign is not None and \
                not audience.is_gm(svc.campaigns.conn, plan.campaign.id, user_id):
            raise InvalidState(Msg("po_number_keeper"))
        if plan.target.kind == "numeric":
            batch.respondent_for(None, plan.target.typed_number or str(int(plan.target.value)))
        else:
            from cocbot.campaigns.checks import roller_investigator
            own = roller_investigator(conn, user_id, guild_id, channel_id)
            if not own or own.id != plan.target.investigator.id:
                raise JournalError("Wrong answering sheet")
            batch.respondent_for(own.id)
        open_run = declared_run(conn, plan, declare, keeper_picked)      # Insanely hard to hit on the Dodge
        second = _roll(svc, plan, user_id, guild_id, channel_id, bonus_penalty, pick=pick, open_run=open_run)
        batch.join(first.id, second.id)
    return _result(svc, first.id, second.id)


def choose_defence(svc: RollService, first_id: int, defence: str, user_id: object) -> Opposed:
    """The Keeper's answer to a typed defence against Fighting or Throw, stored once, and the judged result."""
    from cocbot.combat_attacks import set_defence
    if defence not in ("dodge", "fight_back"):
        raise InvalidState(Msg("sw_c_ask_bad"))
    out = answered(svc, first_id)
    if out is None:
        raise NotFound(Msg("po_not_found"))
    if out.by != "ask":
        return out
    set_defence(svc.conn, first_id, defence, user_id)
    return answered(svc, first_id)  # type: ignore[return-value]


def swap_attacker(svc: RollService, first_id: int, user_id: object) -> Tuple[Opposed, bool]:
    """A Keeper's "the other side attacked" for an attack whose attacker was taken as the side that started
    (Opposed.assumed "started"): stored once, refused once damage was rolled from it; the re-judged result, and
    whether it was stored now. A tick the old judgement had let a side set and the new one does not is taken back."""
    from cocbot import combat as C
    from cocbot.rolls.improvement import withdraw_unearned
    conn = svc.conn
    out = answered(svc, first_id)
    if out is None:
        raise NotFound(Msg("po_not_found"))
    if out.assumed == "swapped":
        return out, False
    if out.assumed != "started":
        raise InvalidState(Msg("fx12b_swap_not_here"))
    if C.damage_rolled(conn, out.first.id) or C.damage_rolled(conn, out.second.id):
        raise InvalidState(Msg("fx12b_swap_damage_done"))
    with one_tx(conn):
        new = combat_attacks.swap_attacker(conn, first_id, user_id)
        for rid in (out.first.id, out.second.id):
            withdraw_unearned(conn, rid)
        hh = combat_attacks.give_back_heavy_hitter(conn, (out.first.id, out.second.id), user_id, "swap") if new else []
    now = answered(svc, first_id)
    return (replace(now, hh_back=tuple(hh)) if now is not None and hh else now), new  # type: ignore[return-value]


__all__ = ["after_side_luck", "answer", "answered", "choose_defence", "compare", "judge_attack", "Opposed", "OPPOSED_WINDOW_SECONDS", "rank",
           "spend_tie_luck", "start", "swap_attacker", "tie_luck", "TieLuck"]
