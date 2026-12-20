"""Current belief (Keeper Rulebook p. 179). Only the Keeper identifies a first-hand encounter."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Optional

from cocbot.campaigns import hardened, sanity_day as SD
from cocbot.campaigns.service import CampaignService
from cocbot.campaigns.sanity_bouts import end_bout, open_bout
from cocbot.campaigns.sheet_log import KEEPER_KINDS, SHEET_SKILL, playing_campaign_id
from cocbot.characters.models import STATUS_READY
from cocbot.characters.service import InvalidState, InvestigatorService, ValidationError, touch
from cocbot.db import repo_investigators as repo
from cocbot.i18n import Msg, render
from cocbot.pulp.one_tx import one_tx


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
        if inv.believer == bool(new):
            raise InvalidState(Msg("fx17c3_unchanged"))
        touch(conn, iid)
        repo.update(conn, iid, {"believer": new})
        svc._log(cid, actor, "belief", iid, "believer", int(inv.believer), new, reason)
        return KeeperChange(cid, camp.name, iid, inv.name, "belief", "believer", int(inv.believer), new, None, reason)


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
    mythos = sheet = int(inv.skills.get("cthulhu_mythos", 0))
    if encounter is not None:
        # The first later edit starts at the encounter's score, even if that edit was
        # subsequently corrected or its insanity award withdrawn. A blank skill is zero.
        row = conn.execute(
            "SELECT old_value FROM campaign_events WHERE investigator_id=? AND event_id>? "
            "AND field='cthulhu_mythos' AND kind IN (?,?,?,?) ORDER BY event_id LIMIT 1",
            (iid, encounter.event_id, SHEET_SKILL, KEEPER_KINDS[SHEET_SKILL], SD.MYTHOS, SD.MYTHOS_BACK)
        ).fetchone()
        if row:
            mythos = 0 if row[0] in (None, "—") else int(row[0])
    cost, halved = hardened.halved_loss(conn, cid, iid, mythos)
    return Price(cid, inv.rev, inv.name, mythos, halved, inv.san, max(0, inv.san - cost), sheet)


def convert(db, actor, iid, channel, lang, *, encounter: Optional[SD.News] = None, confirmed: Optional[Price] = None,
            pending: Optional[PendingBout] = None, keeper=None, over=None):
    """One press, including the day's consequences. Never use a roll's original loss after a reduction."""
    with one_tx(db) as conn:
        now = price(conn, actor, iid, channel, encounter=encounter)
        cid = now.campaign
        source = 0
        svc = CampaignService(conn)
        if encounter is None:
            if confirmed != now:
                raise InvalidState(Msg("fx17c3_stale"))
        else:
            source = encounter.event_id
            ev = svc._event(cid, source)
            if (encounter.campaign_id != cid or ev is None or ev.investigator_id != iid or ev.kind != "resource"
                    or ev.field != "san" or SD.loss_left(conn, source) < 1):
                raise InvalidState(Msg("fx17c3_stale"))
            if source <= SD._start_point(conn, cid, iid):
                raise InvalidState(Msg("fx17y_late"))
            if svc.later_belief(iid, source):
                raise InvalidState(Msg("fx17c3_stale"))
        bout = open_bout(conn, cid, iid) if cid is not None and now.new < now.old else None
        if pending is not None:
            if not bout or pending.event != bout[0] or pending.price != now:
                raise InvalidState(Msg("fx17c3_stale"))
            svc.require_keeper(keeper, cid)
            if over:
                end_bout(conn, keeper, cid, iid, pending.event)
            else:
                now = replace(now, new=now.old, halved=False)
        elif bout:
            return PendingBout(now, *bout)
        touch(conn, iid)
        repo.update(conn, iid, {"believer": 1})
        news = None
        marked = False
        if cid is None:
            repo.update(conn, iid, {"san_current": now.new})
        else:
            event = (svc._log(cid, actor, "belief", iid, "believer", 0, 1) if now.old == now.new else
                     svc._log(cid, actor, "resource", iid, "san", now.old, now.new))
            conn.execute("UPDATE campaign_events SET belief_source=? WHERE event_id=?", (source, event))
            if now.old != now.new:
                svc._set_value(cid, iid, "san", now.new, actor, source=event)
                marked = hardened.check(svc, cid, iid, actor)
                news = SD.assess(conn, actor, cid, iid, event, lang)
        return now, news, marked
