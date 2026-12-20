"""Sweep K: self-help in the development phase (Keeper Rulebook p. 169, its pages 95 and 167 point there; Pulp Cthulhu
p. 69; docs/PULP.md "Self-help").

Once per development phase (the `/keeper development` run logged as sanity_used.DEVELOPMENT_PHASE), each participant may
spend time with a backstory entry: a Sanity roll (1D100 against current Sanity, the campaign's check rules), with one
bonus die when the time is spent with the key connection. A success gives 1D6 Sanity in standard 7e and 1D10 in Pulp,
never above the maximum (99 less Cthulhu Mythos); a failure costs 1 Sanity, and the table revises that backstory entry.
With the key connection a success also ends an indefinite insanity, and a failure means the investigator no longer has a
key connection. Fix run FX13K, K-5: where the sheet marks a key connection (sweep P: investigators.key_connection, a
filled backstory box), the offer names it and a failure with it clears the mark; where none is marked the player says
whether the time was spent with one. The backstory text is not changed. A skip is logged too, so the offer is gone for
that phase. K-3: a permanently insane investigator is refused (both rulesets).

Fix run FX13K, K-4: self-help is downtime (Keeper Rulebook p. 169), so its Sanity is written as service.SAN_OUTSIDE_DAY
(logged, revertible from History like a resource line) and counts toward no game day: it brings no insanity, except
that Sanity 0 is Permanently insane (K-2). An ended insanity is a condition removal (revertible too).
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
    key: bool                               # the time was spent with the key connection
    skipped: bool = False
    roll: Optional[int] = None
    candidates: Tuple[int, ...] = ()        # all percentiles before choosing the best
    target: Optional[int] = None            # current Sanity when rolled
    success: bool = False
    die: int = 0                            # 6 (standard 7e) or 10 (Pulp)
    gained: Optional[int] = None            # the die rolled on a success
    san_before: Optional[int] = None
    san_after: Optional[int] = None
    maximum: Optional[int] = None
    san_event: Optional[int] = None         # the resource event, when Sanity changed
    insanity_ended: Optional[str] = None    # the indefinite insanity's condition label, when one ended
    key_box: Optional[str] = None           # FX13K, K-5: the backstory box marked as the key connection, when used
    key_cleared: bool = False               # its mark was removed (a failure with it)
    permanent: bool = False                 # FX13K, K-2: Sanity reached 0 and Permanently insane was set
    halved: bool = False                    # fix FX16N, N-2: Mythos Hardened halved the failure's point (to 0)
    hardened_set: bool = False              # fix FX16N, N-2: the point lost set Mythos Hardened


def phase_event(conn: sqlite3.Connection, campaign_id: int) -> Optional[int]:
    """The campaign's latest development phase (its event id), or None."""
    from cocbot.campaigns.sanity_used import DEVELOPMENT_PHASE
    r = conn.execute("SELECT MAX(event_id) FROM campaign_events WHERE campaign_id=? AND kind=? "
                     "AND reverted_by_event_id IS NULL", (int(campaign_id), DEVELOPMENT_PHASE)).fetchone()
    return None if r is None or r[0] is None else int(r[0])


def marked_key(conn: sqlite3.Connection, investigator_id: int) -> Optional[str]:
    """Fix run FX13K, K-5: the backstory box the sheet marks as the key connection (a filled one), or None."""
    from cocbot.characters.sheet_rest import load
    rest = load(conn, int(investigator_id))
    box = rest.key_connection
    return box if box and rest.backstory.get(box) else None


def key_text(conn: sqlite3.Connection, investigator_id: int) -> Optional[str]:
    """Fix run FXCLS, S-3: the text of the box marked as the key connection (None: none marked)."""
    from cocbot.characters.sheet_rest import load
    rest = load(conn, int(investigator_id))
    box = rest.key_connection
    return rest.backstory.get(box) if box and rest.backstory.get(box) else None


def used(conn: sqlite3.Connection, campaign_id: int, investigator_id: int, phase: Optional[int] = None) -> bool:
    """Whether the participant has used (or skipped) self-help in the latest phase."""
    phase = phase if phase is not None else phase_event(conn, campaign_id)
    if phase is None:
        return False
    marks = ",".join("?" for _ in KINDS)
    return conn.execute(f"SELECT 1 FROM campaign_events WHERE campaign_id=? AND investigator_id=? AND event_id>? "
                        f"AND kind IN ({marks})", (int(campaign_id), int(investigator_id), phase, *KINDS)
                        ).fetchone() is not None


_ANY = object()


def extra_die_for(conn, campaign_id, investigator_id):
    """Pulp p. 72 concerns recovery from this particular indefinite insanity."""
    from cocbot.campaigns.sanity_day import INDEFINITE
    svc = CampaignService(conn)
    if svc.channel_rules(campaign_id)[1].ruleset == PULP:
        return next((c.id for c in svc.conditions(campaign_id, investigator_id) if c.bot_key == INDEFINITE), None)
    return None


def self_help(conn: sqlite3.Connection, actor_id: object, campaign_id: int, investigator_id: int, key: bool,
              skip: bool = False, offered_box: object = _ANY, offered_text: object = _ANY, *,
              offered_phase: Optional[int] = None, extra_for: Optional[int] = None) -> SelfHelp:
    """The roll (or the skip), written in one transaction that takes the write lock first. For the participant's
    player or a Keeper of the campaign, once per phase. offered_box (closing sweep P, P-5): the key connection the
    button offered (a box, or None for none marked then); with the key connection, a different mark now is refused
    in words, nothing rolled. offered_text (fix run FXCLS, S-3): that box's text when the button was offered; text
    replaced in the same box since (and starred again) is another connection, refused the same way."""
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
        if camp is not None and camp.status != "active":            # fix run FX13K, K-1
            raise InvalidState(Msg("fx13k_ended", campaign=camp.name))
        if camp is None or p is None or p.status != "active":
            raise NotFound(Msg("not_in_campaign"))
        if str(actor_id) != str(p.user_id) and svc.role_of(campaign_id, actor_id) not in KEEPER_ROLES:
            raise Forbidden(Msg("sw_k_sh_not_yours"))
        inv = repo.get(conn, int(investigator_id))
        phase = phase_event(conn, campaign_id)
        if phase is None:
            raise InvalidState(Msg("sw_k_sh_no_phase"))
        if offered_phase is not None and phase != offered_phase:
            raise InvalidState(Msg("fx18v_phase"))
        if extra_for is not None:
            svc.require_keeper(actor_id, campaign_id)
            if not key or skip or extra_die_for(conn, campaign_id, investigator_id) != extra_for:
                raise InvalidState(Msg("fx18v_sh_stale"))
        if used(conn, campaign_id, investigator_id, phase):
            raise InvalidState(Msg("sw_k_sh_used", name=inv.name))
        from cocbot.pulp.psychoanalysis import permanently_insane
        if not skip and (permanently_insane(conn, campaign_id, investigator_id) or int(inv.san or 0) <= 0):
            # fix run FX13K, K-3: permanently insane (the mark, or Sanity 0 itself: Keeper Rulebook pp. 156, 164)
            raise InvalidState(Msg("fx13k_sh_permanent", name=inv.name))
        if key and not skip and offered_box is not _ANY and marked_key(conn, investigator_id) != offered_box:
            raise InvalidState(Msg("cs_p_sh_key_changed", name=inv.name))
        if key and not skip and offered_text is not _ANY and key_text(conn, investigator_id) != offered_text:
            raise InvalidState(Msg("cs_p_sh_key_changed", name=inv.name))
        rules = svc.channel_rules(campaign_id)[1]
        if skip:
            svc._log(campaign_id, actor_id, SKIPPED, investigator_id)
            conn.commit()
            return SelfHelp(camp.name, inv.id, inv.name, rules.ruleset, key, skipped=True)
        san = int(inv.san or 0)
        maximum = inv.derived().san_max
        die = 10 if rules.ruleset == PULP else 6
        bonus = 2 if extra_for is not None else int(key)
        check, candidates = d100_check_details(san, bonus, rules.to_check_rules())
        success = check.level not in (SuccessLevel.FAIL, SuccessLevel.FUMBLE)
        gained = roll_dice(1, die)[0] if success else None
        from cocbot.campaigns import hardened as H      # fix FX16N, N-2: the failure's point is a loss the bot takes
        lost, was_halved = (0, False) if success else H.halved_loss(conn, campaign_id, investigator_id, 1)
        new = min(maximum if maximum is not None else 99, san + gained) if success else max(0, san - lost)
        ev = None
        box = marked_key(conn, investigator_id) if key else None
        permanent = cleared = hardened_set = False
        if new != san:
            from cocbot.campaigns.service import SAN_OUTSIDE_DAY
            from cocbot.i18n import render
            ev = svc._log(campaign_id, actor_id, SAN_OUTSIDE_DAY, investigator_id, "san", san, new,
                          render("fx13k_sh_reason", "en"))
            svc._set_value(campaign_id, investigator_id, "san", new, actor_id, source=ev)
            hardened_set = H.check(svc, campaign_id, investigator_id, actor_id)
            if new <= 0:                    # fix run FX13K, K-2: Sanity 0 is permanent, whoever wrote it
                from cocbot.campaigns import sanity_day
                permanent = not sanity_day._set(svc, actor_id, campaign_id, investigator_id, sanity_day.PERMANENT,
                                                render("s2_cond_permanent", "en"), ev, True).held
        if key and not success and box is not None:     # fix run FX13K, K-5: the lost key connection's mark goes
            from cocbot.characters.service import touch
            touch(conn, int(investigator_id))
            repo.update(conn, int(investigator_id), {"key_connection": None})
            cleared = True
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
                    san, success, die, gained, san, new, maximum, ev, ended, box, cleared, permanent, was_halved,
                    hardened_set)


__all__ = ["DONE", "FAILED", "KINDS", "SKIPPED", "SelfHelp", "key_text", "marked_key", "phase_event", "self_help", "used"]
