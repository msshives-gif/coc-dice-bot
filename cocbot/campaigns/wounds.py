"""Lane S3: healing over time for standard 7e investigators in a campaign (Keeper Rulebook pp. 120-121; docs/CAMPAIGNS.md
"Conditions the bot sets").

* A day's rest (day_rest): the Keeper's button on /keeper day's post. Each active participant below the maximum with
  no Major Wound gains 1 hit point (in a Pulp campaign, the Pulp day's amount: cocbot.pulp.rules.healing "natural", 2,
  or 3 with Quick Healer); a dead, dying or stabilised one gets nothing. Once per game day (a "rest_day" event whose
  ref_id is the game_day event). Each gain is a "resource" event, so the Keeper reverts it like any adjustment.
* A week's recovery (post_recovery, roll_recovery): /keeper recovery lists each participant with a Major Wound who is
  not dead, dying or stabilised (those are named as left out, with why; a roll pressed for one who has become so since
  is refused) (a "wound_recovery_post" event); each may make one CON roll per post (a "wound_recovery" event with ref_id the post):
  failure nothing; success 1D3; Extreme 2D3 and the Major Wound removed; a fumble gains nothing and calls for a lasting
  injury (the Keeper's). Bonus and penalty dice are chosen by whoever presses (one select).

Every hit-point change here goes through cocbot.pulp.states.after_hp, as every other writer's does.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import List, Optional, Tuple

from cocbot.campaigns.sanity_day import current_day
from cocbot.campaigns.service import KEEPER_ROLES, CampaignService, resource_max, resource_value
from cocbot.characters.service import InvalidState, NotFound
from cocbot.i18n import Msg, render
from cocbot.mechanics import dice
from cocbot.mechanics.checks import SuccessLevel, success_level
from cocbot.pulp import states as S

REST_DAY, RECOVERY_POST, RECOVERY_ROLL = "rest_day", "wound_recovery_post", "wound_recovery"
REST_STD = 1                    # standard 7e: 1 hit point a day without a Major Wound (p. 120)
# the dice of the week's roll: (key, bonus/penalty dice); what earns each is said in the select (p. 121)
RECOVERY_DICE = (("none", 0), ("bonus1", 1), ("bonus2", 2), ("penalty1", -1))


def _begin(conn: sqlite3.Connection) -> None:
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")


# --- a day's rest ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class RestRow:
    name: str
    outcome: str                # healed | full | major | dying | dead | unknown
    old: Optional[int] = None
    new: Optional[int] = None
    maximum: Optional[int] = None
    quick_off: bool = False     # B10 fix, T6: Quick Healer held, not counted (talents suspended by Amnesia)


@dataclass(frozen=True)
class RestResult:
    day: int
    pulp: bool
    rows: Tuple[RestRow, ...]
    states: Tuple = ()


def day_rest(conn: sqlite3.Connection, actor_id: object, campaign_id: int, day_event: Optional[int] = None,
             lang: str = "en") -> RestResult:
    """The day's rest for every active participant (Keepers only), once per game day; the day must still be the
    campaign's latest (the button of an older day's post is refused; day_event None: the latest day, as
    /keeper rest gives it). lang: the history reason's language (the Keeper's)."""
    from cocbot.pulp import rules as R
    svc = CampaignService(conn)
    _begin(conn)
    try:
        svc.require_keeper(actor_id, campaign_id)
        ev_id, number = current_day(conn, campaign_id)
        if day_event is not None and int(ev_id) != int(day_event):
            raise InvalidState(Msg("s3_rest_old_day", day=number))
        if conn.execute("SELECT 1 FROM campaign_events WHERE campaign_id=? AND kind=? AND ref_id=?",
                        (int(campaign_id), REST_DAY, int(ev_id))).fetchone():
            raise InvalidState(Msg("s3_rest_done", day=number))
        pulp = S._pulp(svc, campaign_id)
        reason = render("s3_rest_reason", lang, day=number)[:200]
        rows: List[RestRow] = []
        states: list = []
        for p in svc.active_participants(campaign_id):
            inv = svc._view(p)
            hp, top = resource_value(inv, "hp"), resource_max(inv, "hp")
            h = S.held(conn, campaign_id, inv.id)
            if hp is None or top is None:
                rows.append(RestRow(inv.name, "unknown"))
            elif S.DEAD in h:
                rows.append(RestRow(inv.name, "dead", hp, hp, top))
            elif S.DYING in h or S.STABILISED in h:
                rows.append(RestRow(inv.name, "dying", hp, hp, top))
            elif S.MAJOR_WOUND in h:
                rows.append(RestRow(inv.name, "major", hp, hp, top))
            elif hp >= top:
                rows.append(RestRow(inv.name, "full", hp, hp, top))
            else:
                from cocbot.pulp.amnesia import held as suspension
                quick = "quick_healer" in inv.talents
                off = pulp and quick and suspension(conn, inv.id) is not None
                amount = (R.healing("natural", quick_healer=quick and not off).amount if pulp
                          else REST_STD)
                new = min(top, hp + amount)
                svc._set_value(campaign_id, inv.id, "hp", new)
                ev = svc._log(campaign_id, actor_id, "resource", inv.id, "hp", hp, new, reason)
                states += S.after_hp(svc, campaign_id, inv.id, hp, new, top, actor_id, ev)
                rows.append(RestRow(inv.name, "healed", hp, new, top, quick_off=off))
        svc._log(campaign_id, actor_id, REST_DAY, new=number, ref_id=int(ev_id))
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return RestResult(number, pulp, tuple(rows), tuple(states))


# --- a week's recovery ----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Wounded:
    investigator_id: int
    name: str
    user_id: str
    hp: Optional[int]
    maximum: Optional[int]


def not_due(h) -> Optional[str]:
    """Why a participant with a Major Wound makes no week's roll now (dead | dying | stabilised), else None: First Aid
    and Medicine come first, and the dead heal no more."""
    if S.DEAD in h:
        return "dead"
    if S.DYING in h:
        return "dying"
    if S.STABILISED in h:
        return "stabilised"
    return None


@dataclass(frozen=True)
class RecoveryPost:
    event: int
    rows: Tuple[Wounded, ...]
    pulp: bool
    left_out: Tuple[Tuple[str, str], ...] = ()      # (name, why) of each with a Major Wound who makes no roll now


def post_recovery(conn: sqlite3.Connection, actor_id: object, campaign_id: int) -> RecoveryPost:
    """/keeper recovery: the post's event, each active participant with a Major Wound who is due the roll, whether the
    campaign plays Pulp, and those left out with why (not_due)."""
    svc = CampaignService(conn)
    _begin(conn)
    try:
        svc.require_keeper(actor_id, campaign_id)
        out: List[Wounded] = []
        left: List[Tuple[str, str]] = []
        for p in svc.active_participants(campaign_id):
            h = S.held(conn, campaign_id, p.investigator_id)
            if S.MAJOR_WOUND not in h:
                continue
            inv = svc._view(p)
            why = not_due(h)
            if why is not None:
                left.append((inv.name, why))
                continue
            out.append(Wounded(inv.id, inv.name, str(p.user_id), resource_value(inv, "hp"), resource_max(inv, "hp")))
        ev = svc._log(campaign_id, actor_id, RECOVERY_POST, new=len(out))
        pulp = S._pulp(svc, campaign_id)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return RecoveryPost(ev, tuple(out), pulp, tuple(left))


def last_recovery_post(conn: sqlite3.Connection, campaign_id: int) -> Optional[Tuple[str, str]]:
    """(created_at, user_id) of the campaign's latest /keeper recovery post in the last twelve hours, else None (as
    Luck recovery's PulpService.last_recovery: the bot knows no sessions or weeks)."""
    r = conn.execute("SELECT created_at, actor_user_id FROM campaign_events WHERE campaign_id=? AND kind=? AND "
                     "created_at >= strftime('%Y-%m-%dT%H:%M:%fZ','now','-12 hours') ORDER BY event_id DESC LIMIT 1",
                     (int(campaign_id), RECOVERY_POST)).fetchone()
    return None if r is None else (str(r[0]), str(r[1]))


@dataclass(frozen=True)
class Recovery:
    name: str
    con: int
    bp: int
    roll: int
    candidates: Tuple[int, ...]
    level: SuccessLevel
    dice: Tuple[int, ...]
    old: int
    new: int
    maximum: int
    states: Tuple = ()

    @property
    def extreme(self) -> bool:
        return self.level in (SuccessLevel.EXTREME, SuccessLevel.CRITICAL)

    @property
    def fumble(self) -> bool:
        return self.level == SuccessLevel.FUMBLE

    @property
    def success(self) -> bool:
        return self.level not in (SuccessLevel.FAIL, SuccessLevel.FUMBLE)


def recovery_done(conn: sqlite3.Connection, post_event: int, investigator_id: int) -> bool:
    return conn.execute("SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=? AND investigator_id=?",
                        (RECOVERY_ROLL, int(post_event), int(investigator_id))).fetchone() is not None


def may_roll(svc: CampaignService, actor_id: object, campaign_id: int, investigator_id: int) -> None:
    """The investigator's player or one of the campaign's Keepers; raises the refusal."""
    p = svc._participant(campaign_id, investigator_id)
    if p is None or p.status != "active":
        raise NotFound(Msg("not_in_campaign"))
    if str(p.user_id) != str(actor_id) and svc.role_of(campaign_id, actor_id) not in KEEPER_ROLES:
        raise InvalidState(Msg("s3_rec_not_yours"))


def check_recovery(conn: sqlite3.Connection, actor_id: object, campaign_id: int, post_event: int,
                   investigator_id: int) -> None:
    """Refuse before the dice are asked for: not theirs, rolled already for this post, no Major Wound now."""
    svc = CampaignService(conn)
    may_roll(svc, actor_id, campaign_id, investigator_id)
    if recovery_done(conn, post_event, investigator_id):
        raise InvalidState(Msg("s3_rec_done"))
    h = S.held(conn, campaign_id, investigator_id)
    if S.MAJOR_WOUND not in h:
        raise InvalidState(Msg("s3_rec_no_major"))
    why = S.con_zero_refusal(svc, campaign_id, investigator_id)     # fix run FXCLP, P-1: CON 0 is death
    if why is not None:
        raise InvalidState(why)
    why = not_due(h)
    if why is not None:
        raise InvalidState(Msg(f"s3_rec_refused_{why}"))


def roll_recovery(conn: sqlite3.Connection, actor_id: object, campaign_id: int, post_event: int,
                  investigator_id: int, bp: int, lang: str = "en", roll=None) -> Recovery:
    """One week's CON roll for one investigator with a Major Wound, once per post (lang: the history reason's, the
    presser's). B14 L-2: roll, the stored CON check made for it (the investigator's own roll, Luck offered on it as on
    any CON check): its result is settled here, and luck_resettle follows a Luck spend on it. None: the dice are drawn
    here, with nothing stored to spend Luck on."""
    svc = CampaignService(conn)
    _begin(conn)
    try:
        r = conn.execute("SELECT 1 FROM campaign_events WHERE event_id=? AND campaign_id=? AND kind=?",
                         (int(post_event), int(campaign_id), RECOVERY_POST)).fetchone()
        if r is None:
            raise NotFound(Msg("event_not_found"))
        check_recovery(conn, actor_id, campaign_id, post_event, investigator_id)
        inv = svc._view(svc._participant(campaign_id, investigator_id))      # type: ignore[arg-type]
        con = int(inv.stat("CON") or 0)
        hp, top = resource_value(inv, "hp"), resource_max(inv, "hp")
        if hp is None or top is None:
            raise InvalidState(Msg("resource_unknown_max", field="HP"))
        if roll is None:
            rules = svc.channel_rules(campaign_id)[1].to_check_rules()
            d = dice.roll_d100_bonus_penalty_candidates(int(bp))
            chosen, candidates, level = d.chosen, (tuple(d.candidates) if bp else ()), success_level(d.chosen, con, rules)
        else:
            chosen, level = int(roll.effective), roll.effective_level
            candidates = ()                                         # the roll's own post shows its dice
        gained = _recovery_dice(None, level)
        hp, new, states = _heal(svc, actor_id, campaign_id, inv.id, hp, top, gained, level, lang)
        mark = f" #{int(roll.id)}" if roll is not None else ""      # B14 L-2: the roll Luck may change
        svc._log(campaign_id, actor_id, RECOVERY_ROLL, inv.id, "con", con, f"{chosen} ({level.value}){mark}",
                 ref_id=int(post_event))
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return Recovery(inv.name, con, int(bp), chosen, candidates, level, gained, hp, new, top, tuple(states))


_HEALS = {SuccessLevel.SUCCESS: 1, SuccessLevel.HARD: 1, SuccessLevel.EXTREME: 2, SuccessLevel.CRITICAL: 2}


def _recovery_dice(before: Optional[SuccessLevel], after: SuccessLevel) -> Tuple[int, ...]:
    """The D3s a result earns (p. 121: success 1D3, Extreme 2D3), less those an earlier result of the same roll already
    earned (before; B14 L-2: Luck raises a result, and 2D3 is 1D3 and one more D3, so only the missing dice are rolled)."""
    n = _HEALS.get(after, 0) - (_HEALS.get(before, 0) if before is not None else 0)
    return tuple(dice.roll_dice(n, 3)) if n > 0 else ()


def _heal(svc: CampaignService, actor_id: object, campaign_id: int, investigator_id: int, hp: int, top: int,
          gained: Tuple[int, ...], level: SuccessLevel, lang: str, extreme_now: bool = True):
    """The week's healing written: hit points through after_hp, and on an Extreme success the Major Wound removed."""
    new = min(top, hp + sum(gained))
    states: list = []
    ev = None
    if new != hp:
        ev = svc._log(campaign_id, actor_id, "resource", investigator_id, "hp", hp, new,
                      render("s3_rec_reason", lang)[:200])
        svc._set_value(campaign_id, investigator_id, "hp", new)
        states += S.after_hp(svc, campaign_id, investigator_id, hp, new, top, actor_id, ev)
    if extreme_now and level in (SuccessLevel.EXTREME, SuccessLevel.CRITICAL):
        from cocbot.pulp.states_std import recovery_extreme
        states += recovery_extreme(svc, campaign_id, investigator_id, actor_id, ev)     # fix run X: back with its revert
    return hp, new, states


RECOVERY_LUCK = "wound_recovery_luck"   # B14 L-2: ref_id the recovery's line; old_value: the level before; new_value: after


def _recovery_line(conn: sqlite3.Connection, roll_id: int):
    return conn.execute("SELECT event_id, campaign_id, investigator_id, new_value FROM campaign_events WHERE kind=? AND "
                        "new_value LIKE ? ORDER BY event_id LIMIT 1", (RECOVERY_ROLL, f"% #{int(roll_id)}")).fetchone()


def luck_refusal(conn: sqlite3.Connection, roll) -> Optional[str]:
    """B14 L-2: why Luck can no longer change a week's recovery roll (a message code; None: nothing here stops it): a
    later change to that investigator's hit points or wound marks stands (the judged rolls' rule, cocbot.pulp.judged)."""
    if roll is None or getattr(roll, "subject_key", None) != "CON":
        return None
    line = _recovery_line(conn, roll.id)
    if line is None:
        return None
    from cocbot.pulp.judged import stands_after
    return "b14l_rec_later" if stands_after(conn, int(line[0]), int(line[1]), int(line[2])) else None


@dataclass(frozen=True)
class RecoveryLuck:
    name: str
    before: SuccessLevel
    after: SuccessLevel
    dice: Tuple[int, ...]
    old: int
    new: int
    maximum: int
    states: Tuple = ()


def luck_resettle(conn: sqlite3.Connection, roll, actor_id: object, lang: str = "en") -> Optional[RecoveryLuck]:
    """B14 L-2: Luck spent on a week's recovery roll: what it heals follows the final result. The dice the new result
    earns beyond the old one are rolled and written (and on an Extreme success the Major Wound removed), once. None: not
    a recovery roll, already settled again, or no better result. Its own transaction. Batch 15 J-1: a successful push of
    the recovery roll settles it the same way (roll: the pushed roll; its first roll is the one recorded)."""
    from cocbot.pulp.judged import first_of
    line = _recovery_line(conn, first_of(roll)) if roll is not None else None
    if line is None:
        return None
    _begin(conn)
    try:
        if conn.execute("SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=?",
                        (RECOVERY_LUCK, int(line[0]))).fetchone() is not None:
            conn.rollback()
            return None
        stored = str(line[3])
        before_name = stored.split("(", 1)[1].split(")", 1)[0] if "(" in stored else ""
        before = next((lv for lv in SuccessLevel if lv.value == before_name), SuccessLevel.FAIL)
        after = roll.effective_level
        if _HEALS.get(after, 0) <= _HEALS.get(before, 0):
            conn.rollback()
            return None
        svc = CampaignService(conn)
        cid, iid = int(line[1]), int(line[2])
        p = svc._participant(cid, iid)
        if p is None or p.status != "active":
            conn.rollback()
            return None
        inv = svc._view(p)
        hp, top = resource_value(inv, "hp"), resource_max(inv, "hp")
        if hp is None or top is None:
            conn.rollback()
            return None
        gained = _recovery_dice(before, after)
        extreme = before not in (SuccessLevel.EXTREME, SuccessLevel.CRITICAL)
        old, new, states = _heal(svc, actor_id, cid, iid, int(hp), int(top), gained, after, lang, extreme_now=extreme)
        svc._log(cid, actor_id, RECOVERY_LUCK, iid, "con", before.value, after.value, ref_id=int(line[0]))
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return RecoveryLuck(inv.name, before, after, gained, old, new, int(top), tuple(states))


# --- First Aid and Medicine in either campaign ruleset ----------------------------------------------------------

def last_injury(conn, campaign_id, target_id):
    """Latest standing hit, or zero. A positive HP ref is the hit before Tough Guy recalculated it.
    Costs, changes of maximum and lost temporary HP do not reopen treatment. Older hourly failures
    identify their HP line in the judgement. Read that list once for the patient."""
    from cocbot.campaigns.service import NON_INJURY_REF
    return conn.execute(
        "SELECT COALESCE(MAX(CASE WHEN e.ref_id>0 THEN e.ref_id ELSE e.event_id END),0) "
        "FROM campaign_events e WHERE e.campaign_id=? AND e.investigator_id=? "
        "AND e.field='hp' AND e.reverted_by_event_id IS NULL AND e.ref_id IS NOT ? AND e.magic_damage IS NULL "
        "AND ((e.kind='hp_hit' AND e.old_value!='ignore') OR "
        "(e.kind='resource' AND CAST(e.new_value AS INTEGER)<CAST(e.old_value AS INTEGER))) "
        "AND NOT EXISTS (SELECT 1 FROM battered_applications WHERE hp_event_id=e.event_id) "
        "AND NOT EXISTS (SELECT 1 FROM fatal_rulings WHERE temporary_hp=e.event_id) "
        "AND e.event_id NOT IN (SELECT item.value FROM campaign_events j, json_each(j.old_value) item "
        "WHERE j.campaign_id=? AND j.investigator_id=? AND j.kind='judged_roll' AND j.field='hourly' "
        "AND item.type='integer')",
        (campaign_id, target_id, NON_INJURY_REF, campaign_id, target_id)).fetchone()[0]


def treatment_day(conn, campaign_id, target_id, kind, *, roll=None, extreme=False):
    """A day boundary is our proxy for late First Aid. Emergency stabilisation is separate (K 65)."""
    day, number = current_day(conn, campaign_id)
    if number <= 1:
        return
    last = last_injury(conn, campaign_id, target_id)
    if not last or last >= day:
        return
    if kind == "medicine":
        if roll is None:
            # A typed heal has no linked roll. Never borrow somebody else's recent Medicine success.
            if not extreme:
                raise InvalidState(Msg("fx18f2_late_med"))
        elif roll.effective_level not in (SuccessLevel.HARD, SuccessLevel.EXTREME, SuccessLevel.CRITICAL):
            raise InvalidState(Msg("fx18w_late_med", hard=roll.target // 2))
    elif kind == "first_aid" and S.DYING not in S.held(conn, campaign_id, target_id):
        raise InvalidState(Msg("fx18w_late_aid"))


def std_healing(kind: str, rng):
    """First Aid 1; Medicine 1D3 (Keeper Rulebook p. 120), as cocbot.pulp.rules.Healing."""
    from cocbot.pulp import rules as R
    if kind == "first_aid":
        return R.Healing(kind, (), 1)
    d = R._die(rng, 3)
    return R.Healing(kind, (d,), d)


def refuse_heal(conn: sqlite3.Connection, campaign_id: int, target, kind: str) -> None:
    """Medicine on a dying investigator: First Aid comes first. First Aid on a stabilised one: Medicine is next (ours)."""
    h = S.held(conn, campaign_id, target.id)
    if kind == "medicine" and S.DYING in h:
        raise InvalidState(Msg("s3_medicine_dying", name=target.name))
    if kind == "first_aid" and S.STABILISED in h:
        raise InvalidState(Msg("s3_first_aid_stabilised", name=target.name))


__all__ = ["RECOVERY_DICE", "RECOVERY_LUCK", "RECOVERY_POST", "RECOVERY_ROLL", "RecoveryLuck", "luck_refusal", "luck_resettle", "REST_DAY", "Recovery", "RecoveryPost", "RestResult",
           "RestRow", "Wounded", "check_recovery", "last_recovery_post", "not_due", "day_rest", "refuse_heal", "std_healing", "may_roll", "post_recovery", "recovery_done", "roll_recovery"]
