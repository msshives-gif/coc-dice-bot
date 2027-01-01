"""Mythos Hardened, a campaign option off by default (Keeper Rulebook p. 169; Pulp Cthulhu's development
phase points there too). docs/CAMPAIGNS.md "Mythos Hardened".

With the option on, a participant whose Cthulhu Mythos is above their current Sanity becomes hardened: a mark the bot
SETS at the moment it sees that true (after any change of Sanity is written, by its one writer: after_change; after a
Cthulhu Mythos change; when the hero joins; when the Keeper switches the option on). Only undoing its cause takes it
back automatically (the page: it is permanent, even when Sanity later rises above Cthulhu
Mythos). It is a campaign condition with its own key, so it is shown where marks are shown and travels with the
investigator like the other carried marks (cocbot.campaigns.carried). A Keeper may remove it on the Console, as any mark.

While the option is on and the mark is held, every Sanity loss the bot works out from dice (the Sanity loss form on a
roll, the party prompt's loss, a table result, a Psychoanalysis fumble, a failed self-help: halved_loss, the one place
a rolled loss is halved) is halved, rounding down as the Pulp halving rounds (cocbot.pulp.rules.halve_sanity_loss; the page gives no rounding: the
bot's reading). A Pulp hero's Luck does not halve it a second time (the books do not say how the two combine: halved
once, the bot's reading); the Resilient talent still takes points off. A loss TYPED as a number (`/adjust`, `/keeper
adjust`, the Console) is written as typed, with a line saying the hero is hardened (the bot's reading: the one typing it
decides the number). The loss that sets the mark is not halved itself: the page halves losses from that point on.
"""
from __future__ import annotations

import sqlite3
from typing import List, Optional, Tuple

from engine.storage.connection import busy
from cocbot.db import history
from cocbot import event_kinds as ek
from cocbot.campaigns.service import CampaignService

HARDENED = "mythos_hardened"        # campaign_conditions.bot_key
LABEL = "Mythos Hardened"           # the stored label (the name shown comes from the key, in the reader's language)


def option_on(conn: sqlite3.Connection, campaign_id: Optional[int]) -> bool:
    if campaign_id is None:
        return False
    try:
        return bool(CampaignService(conn).channel_rules(int(campaign_id))[1].mythos_hardened)
    except Exception as exc:
        if busy(exc):
            raise
        return False


def held(conn: sqlite3.Connection, campaign_id: int, investigator_id: int) -> bool:
    return conn.execute("SELECT 1 FROM campaign_conditions WHERE campaign_id=? AND investigator_id=? AND bot_key=? AND "
                        "removed_at IS NULL", (int(campaign_id), int(investigator_id), HARDENED)).fetchone() is not None


def applies(conn: sqlite3.Connection, campaign_id: Optional[int], investigator_id: int,
            *, before: Optional[int] = None) -> bool:
    """With the option enabled, use the mark at the loss for a delayed encounter ruling."""
    if campaign_id is None or not option_on(conn, campaign_id):
        return False
    if before is not None:
        return held_before(conn, campaign_id, investigator_id, before)
    return held(conn, campaign_id, investigator_id)


def halve(loss: int) -> int:
    """The loss halved, rounding down as the Pulp halving rounds (cocbot.pulp.rules.halve_sanity_loss)."""
    return max(0, int(loss)) // 2


def _condition(svc: CampaignService, campaign_id: int, investigator_id: int,
               at_loss: Optional[int] = None) -> bool:
    """A later gain cannot cancel a crossing that still happened at the corrected loss."""
    p = svc.participant(campaign_id, investigator_id)
    if p is None or p.status != "active":
        return False
    inv = svc._view(p)
    san = inv.san
    cm = int(inv.skills.get("cthulhu_mythos", 0) or 0)
    return (san is not None and cm > int(san)) or (at_loss is not None and cm > at_loss)


def _eligible(svc, campaign_id, investigator_id):
    return not held(svc.conn, campaign_id, investigator_id) and _condition(svc, campaign_id, investigator_id)


def _mark(svc: CampaignService, campaign_id: int, investigator_id: int, actor_id: object,
          source: Optional[int] = None) -> bool:
    if not option_on(svc.conn, campaign_id) or not _eligible(svc, campaign_id, investigator_id):
        return False
    add(svc, campaign_id, investigator_id, actor_id, source)
    return True


def _just_set(svc: CampaignService) -> set:
    s = svc.__dict__.get("_hardened_now")
    if s is None:
        s = svc.__dict__["_hardened_now"] = set()
    return s


def check(svc: CampaignService, campaign_id: int, investigator_id: int, actor_id: object,
          source: Optional[int] = None) -> bool:
    """Inside the caller's transaction: set the mark when the option is on, it is not held and Cthulhu Mythos is above
    current Sanity. True when it was set now (the caller's post says so once): also when this service's Sanity writer
    set it a moment ago (after_change), so the caller that asks first after the write says it."""
    key = (int(campaign_id), int(investigator_id))
    if key in _just_set(svc):
        _just_set(svc).discard(key)
        return True
    return _mark(svc, campaign_id, investigator_id, actor_id, source)


def after_change(svc: CampaignService, campaign_id: int, investigator_id: int, actor_id: object,
                 source: Optional[int] = None) -> None:
    """Run by the one writer of a participant's Sanity (CampaignService._set_value), so every change of
    Sanity, whoever makes it, sets the mark when the condition holds (Cthulhu Mythos changes: keeper_sheet.follow_change,
    keeper_talents, PulpService and sanity_day; a join: CampaignService._after_join)."""
    if _mark(svc, campaign_id, investigator_id, actor_id, source):
        _just_set(svc).add((int(campaign_id), int(investigator_id)))


def add(svc: CampaignService, campaign_id: int, investigator_id: int, actor_id: object,
        source: Optional[int] = None) -> int:
    """The mark written with its history line (a condition the bot set, as the other marks are)."""
    cur = svc.conn.execute("INSERT INTO campaign_conditions "
                           "(campaign_id, investigator_id, label, added_by, bot_key, state_source) "
                           "VALUES (?, ?, ?, ?, ?, ?)", (campaign_id, investigator_id, LABEL, str(actor_id),
                                                         HARDENED, source))
    cond = int(cur.lastrowid)
    svc.log_event(campaign_id, actor_id, ek.CONDITION_ADD, investigator_id, "condition", None, LABEL, None, ref_id=cond)
    return cond


def undo_source(svc: CampaignService, campaign_id: int, investigator_id: int, actor_id: object, source: int,
                *, reduced: bool = False) -> bool:
    """Undo only the mark created by this event, inside the correction's transaction."""
    row = svc.conn.execute(
        "SELECT c.condition_id, e.event_id FROM campaign_conditions c JOIN campaign_events e "
        f"ON e.ref_id=c.condition_id AND e.kind='{ek.CONDITION_ADD}' WHERE c.campaign_id=? AND c.investigator_id=? "
        "AND c.bot_key=? AND c.state_source=? AND c.removed_at IS NULL",
        (campaign_id, investigator_id, HARDENED, source)).fetchone()
    if row is None:
        return False
    if reduced:
        from cocbot.campaigns.sanity_day import loss_left
        before = svc.conn.execute("SELECT old_value FROM campaign_events WHERE event_id=?", (source,)).fetchone()[0]
        if _condition(svc, campaign_id, investigator_id, int(before) - loss_left(svc.conn, source)):
            return False
    cond, added = row
    svc.conn.execute("UPDATE campaign_conditions SET removed_by=?, removed_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                     "WHERE condition_id=?", (str(actor_id), cond))
    back = svc.log_event(campaign_id, actor_id, ek.REVERT, investigator_id, "condition", LABEL, ref_id=cond, reverts=added)
    history.reverse(svc.conn, back, added)
    _just_set(svc).discard((campaign_id, investigator_id))
    return True


def candidates(svc, campaign_id):
    for p in svc.active_participants(campaign_id):
        if _eligible(svc, campaign_id, p.investigator_id):
            yield p.investigator_id, svc._view(p).name


def check_all(svc: CampaignService, campaign_id: int, actor_id: object) -> List[str]:
    if not option_on(svc.conn, campaign_id):
        return []
    out = []
    for iid, name in candidates(svc, campaign_id):
        add(svc, campaign_id, iid, actor_id)
        out.append(name)
    return out


def check_tx(conn: sqlite3.Connection, campaign_id: int, investigator_id: int, actor_id: object) -> bool:
    """check() in its own transaction (for a writer that has committed already, as a Mythos gain from a sheet edit)."""
    svc = CampaignService(conn)
    if not option_on(conn, campaign_id):
        return False
    with svc.transaction():
        return check(svc, campaign_id, investigator_id, actor_id)


def held_before(conn, campaign_id, investigator_id, event_id):
    """The last addition, removal or History reversal before this shock decides.
    A returning hero's carried mark has its own addition after the join."""
    row = conn.execute(
        "SELECT e.new_value FROM campaign_events e JOIN campaign_conditions c ON c.condition_id=e.ref_id "
        "WHERE e.campaign_id=? AND e.investigator_id=? AND e.field='condition' AND c.bot_key=? "
        "AND e.event_id<? AND e.event_id>COALESCE((SELECT MAX(event_id) FROM campaign_events "
        f"WHERE campaign_id=? AND investigator_id=? AND kind='{ek.JOIN}' AND event_id<?),0) "
        "ORDER BY e.event_id DESC LIMIT 1",
        (campaign_id, investigator_id, HARDENED, event_id, campaign_id, investigator_id, event_id)).fetchone()
    return bool(row and row[0])


def halved_loss(conn: sqlite3.Connection, campaign_id: Optional[int], investigator_id: int,
                loss: int, *, before: Optional[int] = None) -> Tuple[int, bool]:
    """(the loss to write, whether Mythos Hardened halved it). The one place a loss the BOT rolled is
    halved: the Sanity loss form and the party prompt (sanity_loss.apply_loss), and through quick_adjust's rolled flag
    a table result, a Psychoanalysis fumble; a failed self-help (self_help)."""
    if loss > 0 and applies(conn, campaign_id, investigator_id, before=before):
        return halve(loss), True
    return loss, False


__all__ = ["HARDENED", "LABEL", "add", "after_change", "applies", "check", "check_all", "check_tx", "halve", "halved_loss", "held",
           "option_on"]
