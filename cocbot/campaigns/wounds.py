"""Lane S3: healing over time for standard 7e investigators in a campaign (Keeper Rulebook pp. 120-121; docs/CAMPAIGNS.md
"Conditions the bot sets").

* A day's rest (day_rest): the Keeper's button on /keeper day's post. Each active participant below the maximum with
  no Major Wound gains 1 hit point (in a Pulp campaign, the Pulp day's amount: cocbot.pulp.rules.healing "natural", 2,
  or 3 with Quick Healer); a dead, dying or stabilised one gets nothing. Once per game day (a "rest_day" event whose
  ref_id is the game_day event). Each gain is a "resource" event, so the Keeper reverts it like any adjustment.
* A week's recovery (post_recovery, roll_recovery): /keeper recovery lists each participant with a Major Wound (a
  "wound_recovery_post" event); each may make one CON roll per post (a "wound_recovery" event with ref_id the post):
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


@dataclass(frozen=True)
class RestResult:
    day: int
    pulp: bool
    rows: Tuple[RestRow, ...]
    states: Tuple = ()


def day_rest(conn: sqlite3.Connection, actor_id: object, campaign_id: int, day_event: int) -> RestResult:
    """The day's rest for every active participant (Keepers only), once per game day; the day must still be the
    campaign's latest (the button of an older day's post is refused)."""
    from cocbot.pulp import rules as R
    svc = CampaignService(conn)
    _begin(conn)
    try:
        svc.require_keeper(actor_id, campaign_id)
        ev_id, number = current_day(conn, campaign_id)
        if int(ev_id) != int(day_event):
            raise InvalidState(Msg("s3_rest_old_day", day=number))
        if conn.execute("SELECT 1 FROM campaign_events WHERE campaign_id=? AND kind=? AND ref_id=?",
                        (int(campaign_id), REST_DAY, int(ev_id))).fetchone():
            raise InvalidState(Msg("s3_rest_done", day=number))
        pulp = S._pulp(svc, campaign_id)
        reason = render("s3_rest_reason", "en", day=number)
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
                amount = (R.healing("natural", quick_healer="quick_healer" in inv.talents).amount if pulp
                          else REST_STD)
                new = min(top, hp + amount)
                svc._set_value(campaign_id, inv.id, "hp", new)
                ev = svc._log(campaign_id, actor_id, "resource", inv.id, "hp", hp, new, reason)
                states += S.after_hp(svc, campaign_id, inv.id, hp, new, top, actor_id, ev)
                rows.append(RestRow(inv.name, "healed", hp, new, top))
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


def post_recovery(conn: sqlite3.Connection, actor_id: object, campaign_id: int) -> Tuple[int, List[Wounded], bool]:
    """/keeper recovery: (the post's event, each active participant with a Major Wound, the campaign plays Pulp)."""
    svc = CampaignService(conn)
    _begin(conn)
    try:
        svc.require_keeper(actor_id, campaign_id)
        out: List[Wounded] = []
        for p in svc.active_participants(campaign_id):
            if S.MAJOR_WOUND in S.held(conn, campaign_id, p.investigator_id):
                inv = svc._view(p)
                out.append(Wounded(inv.id, inv.name, str(p.user_id), resource_value(inv, "hp"),
                                   resource_max(inv, "hp")))
        ev = svc._log(campaign_id, actor_id, RECOVERY_POST, new=len(out))
        pulp = S._pulp(svc, campaign_id)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return ev, out, pulp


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
    if S.MAJOR_WOUND not in S.held(conn, campaign_id, investigator_id):
        raise InvalidState(Msg("s3_rec_no_major"))


def roll_recovery(conn: sqlite3.Connection, actor_id: object, campaign_id: int, post_event: int,
                  investigator_id: int, bp: int) -> Recovery:
    """One week's CON roll for one investigator with a Major Wound, once per post."""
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
        rules = svc.channel_rules(campaign_id)[1].to_check_rules()
        d = dice.roll_d100_bonus_penalty_candidates(int(bp))
        level = success_level(d.chosen, con, rules)
        gained: Tuple[int, ...] = ()
        if level in (SuccessLevel.EXTREME, SuccessLevel.CRITICAL):
            gained = tuple(dice.roll_dice(2, 3))
        elif level in (SuccessLevel.SUCCESS, SuccessLevel.HARD):
            gained = tuple(dice.roll_dice(1, 3))
        new = min(top, hp + sum(gained))
        states: list = []
        if new != hp:
            ev = svc._log(campaign_id, actor_id, "resource", inv.id, "hp", hp, new,
                          render("s3_rec_reason", "en"))
            svc._set_value(campaign_id, inv.id, "hp", new)
            states += S.after_hp(svc, campaign_id, inv.id, hp, new, top, actor_id, ev)
        if level in (SuccessLevel.EXTREME, SuccessLevel.CRITICAL):
            from cocbot.pulp.states_std import recovery_extreme
            states += recovery_extreme(svc, campaign_id, inv.id, actor_id)
        svc._log(campaign_id, actor_id, RECOVERY_ROLL, inv.id, "con", con, f"{d.chosen} ({level.value})",
                 ref_id=int(post_event))
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return Recovery(inv.name, con, int(bp), d.chosen, tuple(d.candidates) if bp else (), level, gained, hp, new,
                    top, tuple(states))


# --- First Aid and Medicine (the Heal button's 7e case; apps.discord_bot.pulp_next.heal_other) -------------------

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


__all__ = ["RECOVERY_DICE", "RECOVERY_POST", "RECOVERY_ROLL", "REST_DAY", "Recovery", "RestResult", "RestRow",
           "Wounded", "check_recovery", "day_rest", "refuse_heal", "std_healing", "may_roll", "post_recovery", "recovery_done", "roll_recovery"]
