"""Read Cthulhu Mythos at an encounter and award it once for the encounter's insanities.

The Keeper's award can lower maximum and current Sanity. Record any resulting permanent
insanity and check Mythos Hardened in the same transaction.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Optional

from engine.storage.one_tx import one_tx
from cocbot.campaigns import hardened as H
from cocbot.campaigns.sanity_day import PERMANENT, SHOCK_IDS, _int, _reverted, _set, _source, shock_loss
from cocbot.campaigns.service import CampaignService
from cocbot.campaigns.standing import require
from cocbot.characters.collection import touch
from cocbot.db import repo_investigators as repo
from engine.errors import InvalidState, NotFound
from cocbot.event_kinds import (
    SANITY_INSANITY as INSANITY,
    SANITY_MYTHOS as MYTHOS,
    SANITY_MYTHOS_BACK as MYTHOS_BACK,
    SANITY_MYTHOS_SAN as MYTHOS_SAN,
    SANITY_WITHDRAWN as WITHDRAWN,
)
from engine.text.i18n import Msg, render
from engine.table import audience
from engine.text import refusals

MYTHOS_FIRST, MYTHOS_LATER = 5, 1     # p. 164
CTHULHU_MYTHOS = "cthulhu_mythos"


def mythos_at(conn, investigator_id: int, event_id: int, current: int) -> int:
    """The first later edit starts at the encounter's score. Keep both sides of
    corrections, including awards withdrawn or reverted after the encounter."""
    row = conn.execute(
        "SELECT old_value FROM campaign_score_history WHERE investigator_id=? AND event_id>? "
        "AND field=? ORDER BY event_id LIMIT 1", (investigator_id, event_id, CTHULHU_MYTHOS)).fetchone()
    return (_int(row[0]) or 0) if row else current


@dataclass(frozen=True)
class MythosResult:
    name: str
    gain: int
    first: bool
    cm_old: int
    cm_new: int
    max_old: int
    max_new: int
    san_old: Optional[int]
    san_new: Optional[int]
    permanent: bool = False       # the lowered maximum took Sanity to 0, and Permanently insane was set
    pulp: bool = False


def next_gain(conn: sqlite3.Connection, investigator_id: int) -> int:
    """What the next award gives: more for the hero's first one that was not given back (p. 164)."""
    before = conn.execute("SELECT COUNT(*) FROM campaign_events m WHERE m.kind=? AND m.investigator_id=? AND NOT "
                          "EXISTS (SELECT 1 FROM campaign_events b WHERE b.kind=? AND b.ref_id=m.event_id)",
                          (MYTHOS, int(investigator_id), MYTHOS_BACK)).fetchone()[0]
    return MYTHOS_LATER if before else MYTHOS_FIRST


def mythos(conn: sqlite3.Connection, actor_id: object, campaign_id: int, insanity_event: int) -> MythosResult:
    """"The Mythos caused it", pressed by a Keeper or assistant: once per insanity."""
    svc = CampaignService(conn)
    permanent = False
    with one_tx(conn):
        if not audience.is_gm(svc.conn, campaign_id, actor_id):
            raise InvalidState(refusals.message(audience.GM_ONLY))
        r = conn.execute("SELECT investigator_id FROM campaign_events WHERE event_id=? AND campaign_id=? AND kind=?",
                         (int(insanity_event), int(campaign_id), INSANITY)).fetchone()
        if r is None:
            raise NotFound(Msg("event_not_found"))
        iid = int(r[0])
        # an ended campaign, a hero gone
        require(conn, campaign_id, iid)
        inv = svc.entry(actor_id, campaign_id, iid).investigator      # still an active participant
        if conn.execute("SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=?",
                        (WITHDRAWN, int(insanity_event))).fetchone() is not None:
            raise InvalidState(Msg("s2_mythos_withdrawn", name=inv.name))
        if conn.execute("SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=?",
                        (MYTHOS, int(insanity_event))).fetchone() is not None:
            raise InvalidState(Msg("s2_mythos_done", name=inv.name))
        why = insanity_refusal(conn, int(insanity_event), inv.name)     # its loss and its insanity stand
        if why is not None:
            raise InvalidState(why)
        if same_loss_gain(conn, int(insanity_event)):       # one horror, one Mythos gain
            raise InvalidState(Msg("sw_s_mythos_same_loss", name=inv.name))
        gain = next_gain(conn, iid)
        cm_old = int(inv.skills.get(CTHULHU_MYTHOS, 0) or 0)
        cm_new = min(99, cm_old + gain)
        max_old, san_old = inv.derived().san_max, inv.san
        touch(conn, iid)
        repo.set_skill(conn, iid, CTHULHU_MYTHOS, cm_new)
        gain_event = svc.log_event(campaign_id, actor_id, MYTHOS, iid, CTHULHU_MYTHOS, cm_old, cm_new,
                              ref_id=int(insanity_event))
        fresh = repo.get(conn, iid)
        max_new = fresh.derived().san_max
        if fresh.san_current is not None and max_new is not None and int(fresh.san_current) > max_new:
            svc._set_value(campaign_id, iid, "san", max_new, actor_id, source=gain_event)
            lowered = svc.log_event(campaign_id, actor_id, MYTHOS_SAN, iid, "san", fresh.san_current, max_new,
                               ref_id=int(insanity_event))
            fresh = repo.get(conn, iid)
            if fresh.san is not None and int(fresh.san) <= 0:        # Sanity 0 means permanent here too
                permanent = not _set(svc, actor_id, campaign_id, iid, PERMANENT, render("s2_cond_permanent", "en"),
                                     int(lowered), True).held
        # Cthulhu Mythos now above Sanity
        H.check(svc, campaign_id, iid, actor_id, source=gain_event)
    return MythosResult(inv.name, gain, gain == MYTHOS_FIRST, cm_old, cm_new, int(max_old), int(max_new), san_old, fresh.san,
                        permanent, svc.channel_rules(campaign_id)[1].ruleset == "pulp")


def same_loss_gain(conn: sqlite3.Connection, insanity_event: int) -> bool:
    """A Mythos gain (not given back) was made already for another insanity the same loss brought (the
    indefinite insanity and the INT roll's temporary one of one loss): one horror is one episode (Keeper Rulebook
    p. 164), so pressing either button settles both."""
    r = conn.execute("SELECT ref_id FROM campaign_events WHERE event_id=? AND kind=?",
                     (int(insanity_event), INSANITY)).fetchone()
    if r is None or r[0] is None:
        return False
    return conn.execute(
        "SELECT 1 FROM campaign_events m JOIN campaign_events i ON i.event_id=m.ref_id "
        f"WHERE m.kind=:gain AND i.kind=:ins AND i.ref_id IN ({SHOCK_IDS}) AND i.event_id<>:event "
        "AND NOT EXISTS (SELECT 1 FROM campaign_events b WHERE b.kind=:back AND b.ref_id=m.event_id)",
        dict(gain=MYTHOS, ins=INSANITY, first=_source(conn, r[0]), event=insanity_event,
             back=MYTHOS_BACK)).fetchone() is not None


def insanity_refusal(conn: sqlite3.Connection, insanity_event: int, name: str) -> Optional[Msg]:
    """Why a button kept for one insanity (The Mythos caused it, the bout after an INT roll's success) no longer acts:
    the loss that brought it was reverted, or the hero no longer holds it (removed by hand or withdrawn). None: it
    stands."""
    r = conn.execute("SELECT ref_id, old_value FROM campaign_events WHERE event_id=? AND kind=?",
                     (int(insanity_event), INSANITY)).fetchone()
    if r is None:
        return Msg("event_not_found")
    if r[0] is not None and _reverted(conn, int(r[0])) and shock_loss(conn, int(r[0])) == 0:
        return Msg("fx_y_mythos_reverted", name=name)
    gone = conn.execute("SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=?", (WITHDRAWN, int(insanity_event)))
    if gone.fetchone() is not None:
        return Msg("fx_y_mythos_gone", name=name)
    cond = _int(r[1])
    if cond is not None and conn.execute("SELECT 1 FROM campaign_conditions WHERE condition_id=? AND removed_at IS NULL",
                                         (cond,)).fetchone() is None:
        return Msg("fx_y_mythos_gone", name=name)
    return None


def mythos_zero(conn: sqlite3.Connection, investigator_id: int, line: int = 0) -> bool:
    """Whether a Mythos gain from History line "line" on (or that line's own Permanently insane) lowered Maximum Sanity so that Sanity reached 0 and the
    Permanently insane it set is still held (no revert undoes that gain: the way out is by hand)."""
    return conn.execute(
        "SELECT 1 FROM campaign_events p JOIN campaign_events s ON s.event_id = p.ref_id AND s.kind=? "
        "JOIN campaign_conditions c ON CAST(c.condition_id AS TEXT) = p.old_value AND c.removed_at IS NULL "
        "WHERE p.kind=? AND p.investigator_id=? AND p.field=? AND (s.event_id>=? OR p.event_id=?)",
        (MYTHOS_SAN, INSANITY, int(investigator_id), PERMANENT, int(line), int(line))).fetchone() is not None
