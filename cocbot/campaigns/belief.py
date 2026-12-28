"""Current belief (Keeper Rulebook p. 179). Only the Keeper identifies a first-hand encounter."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Optional

from cocbot.db import history
from cocbot import event_kinds as ek
from cocbot.campaigns import hardened, sanity_day as SD, sanity_mythos, sanity_revert
from cocbot.campaigns.service import CampaignService
from cocbot.campaigns.sanity_bouts import bout_rolled, end_bout, open_bout
from cocbot.characters.sheet_log import playing_campaign_id
from cocbot.characters.models import STATUS_READY
from cocbot.characters.service import InvestigatorService
from cocbot.characters.collection import touch
from engine.errors import CharacterError, InvalidState, ValidationError
from cocbot.db import repo_investigators as repo
from engine.text.i18n import Msg, render
from engine.storage.one_tx import one_tx


def status(believer: bool, lang: str) -> str:
    return render("fx17c3_believer" if believer else "fx17c3_nonbeliever", lang)


def correct(db, actor, cid, iid, value, reason):
    """A sheet correction, without a loss, from either Keeper editor."""
    from cocbot.campaigns.keeper_sheet import KeeperChange
    answer = str(value).strip().casefold()
    if answer not in ("yes", "no", "1", "0", "是", "否"):
        raise ValidationError(Msg("fx17c3_answer"))
    new = int(answer in ("yes", "1", "是"))
    with one_tx(db) as conn:
        svc = CampaignService(conn)
        inv = svc.entry(actor, cid, iid).investigator
        camp = svc.require_keeper(actor, cid)
        # An explicit yes after forced belief confirms it independently of the loss.
        last = conn.execute("SELECT belief_source FROM campaign_events WHERE investigator_id=? "
                            f"AND (kind='{ek.BELIEF}' OR belief_source IS NOT NULL) AND reverted_by_event_id IS NULL "
                            "ORDER BY event_id DESC LIMIT 1", (iid,)).fetchone()
        if inv.believer == bool(new) and not (new and last and last[0]):
            raise InvalidState(Msg("fx17c3_unchanged"))
        touch(conn, iid)
        repo.update(conn, iid, {"believer": new})
        svc.log_event(cid, actor, ek.BELIEF, iid, "believer", int(inv.believer), new, reason)
        return KeeperChange(cid, camp.name, iid, inv.name, "belief", "believer", int(inv.believer), new, None, reason)


def linked_changes(svc, cid, ev):
    """One History reversal covers the encounter, its Sanity refund (Luck stays spent)
    and the compulsory deduction. Never overwrite an intervening unrelated change."""
    row = svc.conn.execute(f"SELECT event_id, kind, old_value, new_value {history.BY_BELIEF} "
                           "AND campaign_id=? AND investigator_id=? ORDER BY event_id LIMIT 1",
                           (ev.id, cid, ev.investigator_id)).fetchone()
    expected = ev.new_value
    if not row:
        return None, None, expected
    linked, kind, old, new = row
    refund = None
    reduction = SD._reduction_of(svc.conn, ev.id)
    if reduction:
        gain = svc.conn.execute("SELECT event_id, old_value, new_value FROM campaign_events WHERE campaign_id=? "
                                f"AND investigator_id=? AND kind='{ek.RESOURCE}' AND field='san' AND ref_id=? "
                                "AND reverted_by_event_id IS NULL", (cid, ev.investigator_id, reduction[0])).fetchone()
        if gain:
            refund, before, after = gain
            if before != expected:
                raise InvalidState(Msg("fx18q_intervening"))
            expected = after
    if kind == ek.RESOURCE:
        if old != expected:
            raise InvalidState(Msg("fx18q_intervening"))
        expected = new
    return linked, refund, expected


@dataclass(frozen=True)
class Price:
    campaign: Optional[int]
    revision: int
    name: str
    mythos: int
    halved: bool
    old: int
    new: int
    sheet_mythos: int


@dataclass(frozen=True)
class PendingBout:
    price: Price
    event: int
    what: str


@dataclass(frozen=True)
class PendingLuck:
    price: Price
    source: int


def _can_reduce(conn, source, iid):
    """Check the player's actual reduction options, including cost, expiry and Resilient."""
    from cocbot.campaigns import sanity_loss as SL
    row = conn.execute("SELECT roll_id, guild_id, channel_id FROM coc_roll_details WHERE investigator_id=? "
                       "AND json_extract(sanity_loss_json, '$.event_id')=?", (iid, source)).fetchone()
    if not row:
        return False
    rid, guild, channel = row
    rec = SL.stored(conn, rid)
    if not rec or not SL.offers_reduce(conn, rec):
        return False
    halve = rec.failed and SL._halving_on(conn, rec)
    options = ((True, 0), (False, 1)) if halve else ((False, 1),)
    for use_half, points in options:
        try:
            SL.preview_reduce(conn, rec.player_id, rid, guild, channel, points, halve=use_half)
            return True
        except CharacterError:
            continue
    return False


def _cost(conn, cid, inv, event=None):
    """(Cthulhu Mythos, the Sanity belief costs, whether Mythos Hardened halved it), at the encounter when given."""
    mythos = int(inv.skills.get("cthulhu_mythos", 0))
    if event is not None:
        mythos = sanity_mythos.mythos_at(conn, inv.id, event, mythos)
    return (mythos, *hardened.halved_loss(conn, cid, inv.id, mythos, before=event))


def encounter_cost(conn, cid, inv, event):
    """The Sanity this encounter's belief would take from the hero now."""
    return min(inv.san or 0, _cost(conn, cid, inv, event)[1])


def price(conn, actor, iid, channel, *, encounter: Optional[SD.News] = None) -> Price:
    cid = playing_campaign_id(conn, iid)
    svc = CampaignService(conn)
    if cid is not None:
        here = svc.campaign_for_channel(channel)
        if here is None or here.id != cid:
            raise InvalidState(Msg("fx17c3_channel"))
    if encounter is not None:
        if cid is None:
            raise InvalidState(Msg("not_in_campaign"))
        inv = svc.entry(actor, cid, iid).investigator
    else:
        inv = InvestigatorService(conn).get(actor, iid, include_archived=False)
    if inv.status != STATUS_READY or inv.believer:
        raise InvalidState(Msg("fx17c3_stale"))
    mythos, cost, halved = _cost(conn, cid, inv, encounter.event_id if encounter else None)
    sheet = int(inv.skills.get("cthulhu_mythos", 0))
    return Price(cid, inv.rev, inv.name, mythos, halved, inv.san, max(0, inv.san - cost), sheet)


def convert(db, actor, iid, channel, lang, *, encounter: Optional[SD.News] = None, confirmed: Optional[Price] = None,
            pending: Optional[PendingBout] = None, keeper=None, over=None, luck: Optional[PendingLuck] = None):
    """One press, including the day's consequences. Never use a roll's original loss after a reduction."""
    with one_tx(db) as conn:
        now = price(conn, actor, iid, channel, encounter=encounter)
        cid = now.campaign
        source = 0
        svc = CampaignService(conn)
        if encounter is None:
            if confirmed is None or confirmed.campaign != cid:
                raise InvalidState(Msg("fx17c3_stale"))
        else:
            source = encounter.event_id
            ev = svc._event(cid, source)
            if (encounter.campaign_id != cid or ev is None or ev.investigator_id != iid or ev.kind != ek.RESOURCE
                    or ev.field != "san" or SD.loss_left(conn, source) < 1):
                raise InvalidState(Msg("fx17c3_stale"))
            if source <= SD._start_point(conn, cid, iid):
                raise InvalidState(Msg("fx17y_late"))
            if svc.later_belief(iid, source):
                raise InvalidState(Msg("fx17c3_stale"))
            if luck is not None:
                if luck.source != source or luck.price.campaign != cid:
                    raise InvalidState(Msg("fx17c3_stale"))
            elif _can_reduce(conn, source, iid):
                return PendingLuck(now, source)
        # The deduction belongs at the encounter, before a bout rolled from either
        # of its lines. A later bout cannot protect against an earlier shock.
        bout = open_bout(conn, cid, iid) if cid is not None else None
        if source and bout and bout[0] >= source:
            bout = None
        if pending is not None:
            if not bout or pending.event != bout[0] or pending.price.campaign != cid:
                raise InvalidState(Msg("fx17c3_stale"))
            svc.require_keeper(keeper, cid)
            if not over:
                return None
            end_bout(conn, keeper, cid, iid, pending.event)
        elif bout:
            return PendingBout(now, *bout)
        touch(conn, iid)
        repo.update(conn, iid, {"believer": 1})
        news = None
        marked = False
        if cid is None:
            repo.update(conn, iid, {"san_current": now.new})
        else:
            event = (svc.log_event(cid, actor, ek.BELIEF, iid, "believer", 0, 1) if now.old == now.new else
                     svc.log_event(cid, actor, ek.RESOURCE, iid, "san", now.old, now.new))
            history.annotate(conn, event, belief_source=source)
            if now.old != now.new:
                svc._set_value(cid, iid, "san", now.new, actor, source=event)
                marked = hardened.check(svc, cid, iid, actor)
                news = SD.assess(conn, actor, cid, iid, event, lang)
                if source and bout_rolled(conn, source):
                    news = replace(news, bout_rolled=True)
                if source and news.int_rolled and news.int_roll and news.san > 0:
                    restored = sanity_revert.restore_temporary(svc, actor, news)
                    if restored:
                        news = replace(news, set_now=(*news.set_now, restored), restored=restored)
        return now, news, marked
