"""Current belief (Keeper Rulebook p. 179). Only the Keeper identifies a first-hand encounter."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from cocbot.campaigns import hardened, sanity_day as SD
from cocbot.campaigns.service import CampaignService
from cocbot.campaigns.sheet_log import playing_campaign_id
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


def price(conn, actor, iid, channel, *, keeper=False) -> Price:
    cid = playing_campaign_id(conn, iid)
    svc = CampaignService(conn)
    if cid is not None:
        here = svc.campaign_for_channel(channel)
        if here is None or here.id != cid:
            raise InvalidState(Msg("fx17c3_channel"))
    if keeper:
        if cid is None:
            raise InvalidState(Msg("not_in_campaign"))
        inv = svc.entry(actor, cid, iid).investigator
    else:
        inv = InvestigatorService(conn).get(actor, iid, include_archived=False)
    if inv.status != STATUS_READY or inv.believer:
        raise InvalidState(Msg("fx17c3_stale"))
    mythos = int(inv.skills.get("cthulhu_mythos", 0))
    cost, halved = hardened.halved_loss(conn, cid, iid, mythos)
    return Price(cid, inv.rev, inv.name, mythos, halved, inv.san, max(0, inv.san - cost))


def convert(db, actor, iid, channel, lang, *, encounter: Optional[SD.News] = None, confirmed: Optional[Price] = None):
    """One press, including the day's consequences. Never use a roll's original loss after a reduction."""
    with one_tx(db) as conn:
        now = price(conn, actor, iid, channel, keeper=encounter is not None)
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
                    or ev.field != "san" or SD.loss_left(conn, source) < 1
                    or source <= SD._start_point(conn, cid, iid)
                    or conn.execute("SELECT 1 FROM campaign_events WHERE investigator_id=? AND event_id>? "
                                    "AND (kind='belief' OR belief_source IS NOT NULL)", (iid, source)).fetchone()):
                raise InvalidState(Msg("fx17c3_stale"))
        touch(conn, iid)
        repo.update(conn, iid, {"believer": 1})
        news = None
        marked = False
        if cid is None:
            repo.update(conn, iid, {"san_current": now.new})
        elif now.old == now.new:
            svc._log(cid, actor, "belief", iid, "believer", 0, 1, ref_id=source or None)
        else:
            event = svc._log(cid, actor, "resource", iid, "san", now.old, now.new)
            conn.execute("UPDATE campaign_events SET belief_source=? WHERE event_id=?", (source, event))
            svc._set_value(cid, iid, "san", now.new, actor, source=event)
            marked = hardened.check(svc, cid, iid, actor)
            news = SD.assess(conn, actor, cid, iid, event, lang)
        return now, news, marked
