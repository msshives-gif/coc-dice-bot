"""Post corrections when a judged roll is undone."""
from __future__ import annotations

import logging

import discord

from apps.discord_bot.play.wounds.wound_followups import DyingView
from engine.discord import announcer, replies
from apps.discord_bot.posts.panels import Ctx

from cocbot.campaigns.service import CampaignService
from engine.storage.connection import get_conn
from engine.text.i18n import render
from cocbot.pulp import judged as J
from cocbot.pulp.judged import PSYCHIC
from cocbot.pulp.states import DYING, STABILISED, held
from cocbot.rulesets import PULP

log = logging.getLogger(__name__)


def undone_code(kind: str) -> str:
    return "b14l_undone_psychic" if kind == PSYCHIC else f"sw_w_undone_{kind}"


def undone_text(u, lang: str) -> str:
    """The public line for a judged failure undone (cocbot.pulp.judged.Undone)."""
    text = render(undone_code(u.kind), lang, name=u.name, how=render(f"sw_w_how_{u.how}", lang))
    if u.partial:
        text += "\n" + render("sw_w_undo_partial", lang, name=u.name)
    return text


async def post_undone(interaction: discord.Interaction, db_path: str, u, lang: str, private: bool = False) -> None:
    """A judged failure undone, said in public (privately for a private roll), with the buttons the state
    it puts back calls for: Roll CON (dying) for a dying hero, Roll CON (hourly) for a stabilised 7e investigator."""
    if u is None:
        return
    view = undone_view(db_path, u, lang)
    extra = {"view": view} if view is not None and view.children else {}
    if private:
        await replies.private(interaction, undone_text(u, lang), allowed_mentions=discord.AllowedMentions.none(),
                              track=True, **extra)
        return
    await announcer.post(interaction, undone_text(u, lang), extra.get("view"))


def undone_view(db_path, u, lang):
    with get_conn(db_path) as conn:
        h = held(conn, u.campaign_id, u.investigator_id)
        pulp = CampaignService(conn).channel_rules(u.campaign_id)[1].ruleset == PULP
    ctx = Ctx(db_path=db_path, owner_id=int(u.user_id), guild_id=None, lang=lang)
    key, view = f"sw_w:{u.roll_id}", None
    if u.kind == J.DYING and DYING in h:
        if pulp:
            view = DyingView(ctx, u.campaign_id, u.investigator_id, u.name, key, h[DYING].source)
        else:
            from apps.discord_bot.play.wounds.wound_views import StdDyingView
            view = StdDyingView(ctx, u.campaign_id, u.investigator_id, u.name, key)
    elif u.kind == J.HOURLY and STABILISED in h:
        from apps.discord_bot.play.wounds.wound_views import StabilisedView
        view = StabilisedView(ctx, u.campaign_id, u.investigator_id, u.name, key)
    return view if view is not None and view.children else None
