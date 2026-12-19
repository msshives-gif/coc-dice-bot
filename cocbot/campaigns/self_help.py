"""Sweep K: self-help in the development phase (Keeper Rulebook p. 169, its pages 95 and 167 point there; Pulp Cthulhu
p. 69; docs/PULP.md "Self-help").

Once per development phase (the `/keeper development` run logged as sanity_used.DEVELOPMENT_PHASE), each participant may
spend time with a backstory entry: a Sanity roll (1D100 against current Sanity, the campaign's check rules), with one
bonus die when the time is spent with the key connection. A success gives 1D6 Sanity in standard 7e and 1D10 in Pulp,
never above the maximum (99 less Cthulhu Mythos); a failure costs 1 Sanity, and the table revises that backstory entry.
With the key connection a success also ends an indefinite insanity, and a failure means the investigator no longer has a
key connection. The bot stores no key connection (the player says whether the time was spent with it) and changes no
backstory: those lines are reminders. A skip is logged too, so the offer is gone for that phase.

The Sanity goes through the campaign's resource events (as /keeper adjust writes them: logged, revertible from History),
a loss counts toward the game day like any other; an ended insanity is a condition removal (revertible too).
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Optional, Tuple

from cocbot.campaigns.service import KEEPER_ROLES, CampaignService, Forbidden
from cocbot.characters.service import InvalidState, NotFound
from cocbot.i18n import Msg
from cocbot.rulesets import PULP

DONE, FAILED, SKIPPED = "sw_k_self_help", "sw_k_self_help_fail", "sw_k_self_help_skip"
KINDS = (DONE, FAILED, SKIPPED)


@dataclass(frozen=True)
class SelfHelp:
    campaign_name: str
    investigator_id: int
    name: str
    ruleset: str
    key: bool                               # the time was spent with the key connection (one bonus die)
    skipped: bool = False
    roll: Optional[int] = None
    candidates: Tuple[int, ...] = ()        # with the bonus die: both results
    target: Optional[int] = None            # current Sanity when rolled
    success: bool = False
    die: int = 0                            # 6 (standard 7e) or 10 (Pulp)
    gained: Optional[int] = None            # the die rolled on a success
    san_before: Optional[int] = None
    san_after: Optional[int] = None
    maximum: Optional[int] = None
    san_event: Optional[int] = None         # the resource event, when Sanity changed
    insanity_ended: Optional[str] = None    # the indefinite insanity's condition label, when one ended


def phase_event(conn: sqlite3.Connection, campaign_id: int) -> Optional[int]:
    """The campaign's latest development phase (its event id), or None."""
    from cocbot.campaigns.sanity_used import DEVELOPMENT_PHASE
    r = conn.execute("SELECT MAX(event_id) FROM campaign_events WHERE campaign_id=? AND kind=? "
                     "AND reverted_by_event_id IS NULL", (int(campaign_id), DEVELOPMENT_PHASE)).fetchone()
    return None if r is None or r[0] is None else int(r[0])


def used(conn: sqlite3.Connection, campaign_id: int, investigator_id: int, phase: Optional[int] = None) -> bool:
    """Whether the participant has used (or skipped) self-help in the latest phase."""
    phase = phase if phase is not None else phase_event(conn, campaign_id)
    if phase is None:
        return False
    marks = ",".join("?" for _ in KINDS)
    return conn.execute(f"SELECT 1 FROM campaign_events WHERE campaign_id=? AND investigator_id=? AND event_id>? "
                        f"AND kind IN ({marks})", (int(campaign_id), int(investigator_id), phase, *KINDS)
                        ).fetchone() is not None


def self_help(conn: sqlite3.Connection, actor_id: object, campaign_id: int, investigator_id: int, key: bool,
              skip: bool = False) -> SelfHelp:
    """The roll (or the skip), written in one transaction that takes the write lock first. For the participant's
    player or a Keeper of the campaign, once per phase."""
    from cocbot.campaigns.sanity_day import INDEFINITE
    from cocbot.db import repo_investigators as repo
    from cocbot.mechanics.checks import SuccessLevel
    from cocbot.mechanics.dice import d100_check_details, roll_dice
    svc = CampaignService(conn)
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        camp = svc._campaign(campaign_id)
        p = svc._participant(campaign_id, investigator_id)
        if camp is None or camp.status != "active" or p is None or p.status != "active":
            raise NotFound(Msg("not_in_campaign"))
        if str(actor_id) != str(p.user_id) and svc.role_of(campaign_id, actor_id) not in KEEPER_ROLES:
            raise Forbidden(Msg("sw_k_sh_not_yours"))
        inv = repo.get(conn, int(investigator_id))
        phase = phase_event(conn, campaign_id)
        if phase is None:
            raise InvalidState(Msg("sw_k_sh_no_phase"))
        if used(conn, campaign_id, investigator_id, phase):
            raise InvalidState(Msg("sw_k_sh_used", name=inv.name))
        rules = svc.channel_rules(campaign_id)[1]
        if skip:
            svc._log(campaign_id, actor_id, SKIPPED, investigator_id)
            conn.commit()
            return SelfHelp(camp.name, inv.id, inv.name, rules.ruleset, key, skipped=True)
        san = int(inv.san or 0)
        maximum = inv.derived().san_max
        die = 10 if rules.ruleset == PULP else 6
        check, candidates = d100_check_details(san, 1 if key else 0, rules.to_check_rules())
        success = check.level not in (SuccessLevel.FAIL, SuccessLevel.FUMBLE)
        gained = roll_dice(1, die)[0] if success else None
        new = min(maximum if maximum is not None else 99, san + gained) if success else max(0, san - 1)
        ev = None
        if new != san:
            svc._set_value(campaign_id, investigator_id, "san", new)
            ev = svc._log(campaign_id, actor_id, "resource", investigator_id, "san", san, new)
        svc._log(campaign_id, actor_id, DONE if success else FAILED, investigator_id, "key" if key else "entry",
                 check.roll, None if gained is None else gained)
        ended = None
        if key and success:                 # the key connection ends an indefinite insanity (both rulesets)
            for c in svc.conditions(campaign_id, investigator_id):
                if c.bot_key == INDEFINITE:
                    conn.execute("UPDATE campaign_conditions SET removed_by=?, "
                                 "removed_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE condition_id=?",
                                 (str(actor_id), c.id))
                    svc._log(campaign_id, actor_id, "condition_remove", investigator_id, "condition", c.label, None,
                             None, ref_id=c.id)
                    ended = c.shown("en")
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return SelfHelp(camp.name, inv.id, inv.name, rules.ruleset, key, False, check.roll, tuple(candidates or ()),
                    san, success, die, gained, san, new, maximum, ev, ended)


__all__ = ["DONE", "FAILED", "KINDS", "SKIPPED", "SelfHelp", "phase_event", "self_help", "used"]
