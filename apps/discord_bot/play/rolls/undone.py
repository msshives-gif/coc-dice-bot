"""Post corrections when a judgement is undone or a Luck spend cannot update the roll."""
from __future__ import annotations

import logging

import discord

from apps.discord_bot.play.wounds.pulp_next import DyingView
from apps.discord_bot.posts import announcer
from apps.discord_bot.posts.panels import Ctx
from apps.discord_bot.posts.post_views import hold

from cocbot.campaigns.service import CampaignService
from cocbot.db.connection import get_conn
from cocbot.i18n import render
from cocbot.pulp import judged as J
from cocbot.pulp.judged import PSYCHIC
from cocbot.pulp.states import DYING, STABILISED, held
from cocbot.rolls.combined import shown_numbers, title
from cocbot.rolls.outcome import outcome
from cocbot.rulesets import PULP

log = logging.getLogger(__name__)


def _undone_code(kind: str) -> str:
    return "b14l_undone_psychic" if kind == PSYCHIC else f"sw_w_undone_{kind}"


def undone_text(u, lang: str) -> str:
    """The public line for a judged failure undone (cocbot.pulp.judged.Undone)."""
    text = render(_undone_code(u.kind), lang, name=u.name, how=render(f"sw_w_how_{u.how}", lang))
    if u.partial:
        text += "\n" + render("sw_w_undo_partial", lang, name=u.name)
    return text


async def post_undone(interaction: discord.Interaction, db_path: str, u, lang: str, private: bool = False) -> None:
    """A judged failure undone, said in public (privately for a private roll), with the buttons the state
    it puts back calls for: Roll CON (dying) for a dying hero, Roll CON (hourly) for a stabilised 7e investigator."""
    if u is None:
        return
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
    extra = {"view": view} if view is not None and view.children else {}
    try:
        if private:
            sent = await interaction.followup.send(undone_text(u, lang)[:2000], ephemeral=True,
                                                   allowed_mentions=discord.AllowedMentions.none(), **extra)
            hold(extra.get("view"), sent)
        else:
            await announcer.post(interaction, undone_text(u, lang), extra.get("view"))
    except discord.HTTPException:
        log.warning("Could not post an undone judgement (roll %s)", u.roll_id)


async def tell_luck_unseen(interaction: discord.Interaction, roll, who: str, lang: str, view=None) -> None:
    """The public roll message could not be edited after Luck changed the roll: a short correction in the channel;
    when that fails too, the player is told the table did not get it."""
    result = outcome(roll)
    code = "luck_extreme_correction" if not result.waiting and result.level.name == "EXTREME" else "nb_luck_correction"
    text = render(code, lang, who=who, id=roll.id,
                  subject=title(roll) if roll.combined else roll.subject_label,
                  natural=shown_numbers(roll, True), effective=shown_numbers(roll),
                  level=render("fx17b2_pending" if result.waiting else f"lvl_{result.level.name}", lang))
    # A text correction has no roll footer. Leave a hint for a later restart
    # on plain buttons, preserving the ids of persisted questions.
    if view:
        for item in view.children:
            if (isinstance(item, discord.ui.Button) and item.custom_id and not item.is_persistent()
                    and not getattr(item, "question", None)):
                item.custom_id = f"roll:{roll.id}:{item.custom_id}"
    try:
        await announcer.post(interaction, text, view)
        return
    except discord.HTTPException:
        log.warning("Could not post the Luck correction for roll %s", roll.id)
    try:
        await interaction.followup.send(f"{render('nb_luck_correction_failed', lang)}", ephemeral=True)
    except discord.HTTPException:
        log.warning("Could not tell the player the Luck correction was not posted")
