"""`/keeper sheet` and `/keeper check`, and the Keeper Console's Sheet button.

The sheet is the participant's whole sheet as their own sheet view draws it (the campaign's values), shown only to the
Keeper. The concealed check is cocbot.campaigns.concealed: its result is shown only to the Keeper, with no Luck, Push
or talent buttons, and a "Post it" button that posts it once in the campaign's channel.
"""
from __future__ import annotations

import asyncio
import logging
from weakref import WeakValueDictionary
from typing import Optional

from apps.discord_bot import announcer
import discord

from apps.discord_bot.views import PANEL_TIMEOUT, reply_error
from cocbot.rolls.outcome import outcome
from cocbot.campaigns.concealed import concealed_check, post_concealed
from cocbot.campaigns.service import KEEPER_ROLES, CampaignService
from cocbot.characters.check_target import CheckTargetError
from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import label, localize, render
from cocbot.ui.keeper_text import mention

log = logging.getLogger(__name__)


def keeper_sheet_embed(conn, actor_id: object, campaign_id: int, investigator_id: int, lang: str) -> discord.Embed:
    """The participant's sheet for a Keeper or assistant of the campaign (an active participant only): what the
    player's own sheet view shows (the campaign's values; the campaign note that tells the player how to change them is
    left out, and the panel shows the conditions). Refusals raise as CampaignService.entry's do."""
    from apps.discord_bot.views import creation_notes_field, made_for_field, mark_ticks, with_own_language
    from cocbot.db.repo_skill_defs import skill_display_names
    from cocbot.specializations import names_for
    from apps.discord_bot.sheet_embed import build_sheet_embed
    svc = CampaignService(conn)
    entry = svc.entry(actor_id, campaign_id, investigator_id)
    shown = with_own_language(entry.investigator)
    names = skill_display_names(conn, shown.skills.keys())
    names.update(names_for(conn, list(shown.skills), lang, investigator=shown))
    ticks = mark_ticks(conn, shown.id, names, lang)          # as the player's own sheet shows them
    from cocbot.ui.creation_text import occupation_title           # as on the player's own sheet
    embed = build_sheet_embed(shown, names, active_here=False, lang=lang, occupation=occupation_title(conn, shown, lang))
    from cocbot.campaigns.sanity_day import day_line             # Sanity lost today
    from cocbot.i18n import label as _label
    from cocbot.campaigns.sanity_used import tally_line             # getting used to a horror
    used = tally_line(conn, campaign_id, investigator_id, lang)
    today = (_label("s2_field_today", lang, 256),
             (day_line(conn, campaign_id, investigator_id, lang) + (f"\n{used}" if used else ""))[:1024])
    for field in (ticks, creation_notes_field(conn, shown, lang), made_for_field(conn, shown, lang), today):
        if field is not None:
            embed.add_field(name=field[0], value=field[1], inline=False)
    from cocbot.pulp.states import keys_of, mark_sheet          # the states beside HP
    mark_sheet(embed, keys_of(entry.conditions), lang)
    from apps.discord_bot.sheet_rest_views import add_main_parts      # money, weapons, fellows, portrait
    return add_main_parts(conn, embed, shown, lang)


def _ctx(db_path: str, interaction: discord.Interaction):
    from apps.discord_bot.campaign_cog import _ctx as campaign_ctx
    return campaign_ctx(db_path, interaction)


def _resolve(conn, interaction: discord.Interaction, investigator: str, campaign: Optional[str]):
    from apps.discord_bot.campaign_cog import resolve_campaign
    from cocbot.campaigns.quick_adjust import find_investigator
    svc = CampaignService(conn)
    camp = resolve_campaign(svc, interaction.user.id, getattr(interaction, "channel_id", None), campaign,
                            KEEPER_ROLES)
    return camp, find_investigator(svc, interaction.user.id, camp.id, investigator)


async def sheet_command(db_path: str, interaction: discord.Interaction, investigator: str,
                        campaign: Optional[str]) -> None:
    ctx = _ctx(db_path, interaction)
    try:
        with get_conn(db_path) as conn:
            camp, iid = _resolve(conn, interaction, investigator, campaign)
            embed = keeper_sheet_embed(conn, interaction.user.id, camp.id, iid, ctx.lang)
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    from apps.discord_bot.sheet_rest_views import SheetPagesView, keeper_loader     # the sheet's pages
    view = SheetPagesView(interaction.user.id, ctx.lang, keeper_loader(db_path, interaction.user.id, camp.id, iid,
                                                                      ctx.lang))
    await interaction.response.send_message(render("ks_sheet_private", ctx.lang), embed=embed, view=view,
                                            ephemeral=True)


def concealed_notes(db_path: str, roll, lang: str) -> list:
    """What a concealed check is not. A CON check for a participant marked Dying (or Stabilised, 7e) is
    not their dying (or hourly) roll: the open roll is, made with that state's button by the player or a Keeper for
    them. A success earns no improvement tick here: none is offered on a roll the player did not make."""
    from cocbot.pulp.states import DYING, STABILISED, held
    out = []
    name = roll.investigator_name or "?"
    if (roll.subject_kind == "characteristic" and str(roll.subject_key or "").upper() == "CON"
            and roll.campaign_id is not None and roll.investigator_id is not None):
        with get_conn(db_path) as conn:
            h = held(conn, roll.campaign_id, roll.investigator_id)
        if DYING in h:
            out.append(render("sw_w_concealed_not_dying", lang, name=name))
        elif STABILISED in h:
            out.append(render("sw_w_concealed_not_hourly", lang, name=name))
    if roll.subject_kind == "skill" and outcome(roll).passed:
        from cocbot.ui.roll_text import improvement_line
        if roll.bonus_penalty > 0 or roll.luck_spent:
            out.append(improvement_line(roll, lang))
        else:
            out.append(render("sw_w_concealed_no_tick", lang, name=name, what=roll.subject_label))
    return out


def _embed(db_path: str, roll, keeper_name: str, lang: str, code: str, keeper: object,
           asked: str = "regular") -> discord.Embed:
    from apps.discord_bot.roll_views import difficulty_dropped_line, roll_embed
    from types import SimpleNamespace
    line = render(code, lang, name=roll.investigator_name or "?", keeper=mention(keeper))
    dropped = difficulty_dropped_line(SimpleNamespace(difficulty=asked or "regular"), roll, lang)
    return roll_embed(db_path, roll, keeper_name, lang,
                      extra_lines=[line] + dropped + concealed_notes(db_path, roll, lang), buttons=False,
                      show_conditions=code == "ks_concealed_line")


async def check_command(db_path: str, interaction: discord.Interaction, investigator: str, subject: str,
                        difficulty: str, bonus: int, penalty: int, campaign: Optional[str]) -> None:
    from cocbot.skill_names import specialization_title
    ctx = _ctx(db_path, interaction)
    from cocbot.mechanics.dice import MAX_BONUS_PENALTY_DICE
    if max(abs(bonus or 0), abs(penalty or 0)) > MAX_BONUS_PENALTY_DICE:
        await interaction.response.send_message(render("fx18w_dice", ctx.lang), ephemeral=True)
        return
    try:
        with get_conn(db_path) as conn:
            camp, iid = _resolve(conn, interaction, investigator, campaign)
            roll = concealed_check(conn, interaction.user.id, camp.id, iid, subject,
                                   dice_requested=bool(bonus or penalty),
                                   bonus_penalty=int(bonus or 0) - int(penalty or 0), difficulty=difficulty,
                                   guild_id=interaction.guild_id, channel_id=getattr(interaction, "channel_id", None),
                                   title=lambda plan: specialization_title(conn, plan, ctx.lang))
    except CheckTargetError as e:
        await interaction.response.send_message(f"❌ {localize(e.args[0] if e.args else e, ctx.lang)}", ephemeral=True)
        return
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    name = interaction.user.display_name
    embed = _embed(db_path, roll, name, ctx.lang, "ks_concealed_line", interaction.user.id, difficulty)
    view = PostConcealedView(db_path, roll.id, camp.id, name, ctx.lang)
    await interaction.response.send_message(embed=embed, view=view, ephemeral=True)


def recover_post(conn, db_path, user, channel, roll_id, name, lang):
    """Only the roller can recover their private post, in the channel that received it."""
    from cocbot.campaigns.concealed import concealed_campaign, POSTED
    from cocbot.rolls.service import RollService
    cid = concealed_campaign(conn, roll_id)
    if cid is None:
        return None
    roll = RollService(conn)._get(roll_id)
    if (not roll or str(roll.user_id) != str(user) or str(roll.channel_id) != str(channel)
            or conn.execute("SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=?", (POSTED, roll_id)).fetchone()):
        return None
    try:
        CampaignService(conn).require_keeper(user, cid)
    except CharacterError:
        return None
    return PostConcealedView(db_path, roll_id, cid, name, lang, publication_only=True)


# The bot runs in one process. Serialize copies across the Discord send and its receipt.
_posting = WeakValueDictionary()


class PostConcealedView(announcer.View):
    """The Keeper's private result: "Post it" posts it in the campaign's channel, once (post_concealed decides)."""

    def __init__(self, db_path: str, roll_id: int, campaign_id: int, keeper_name: str, lang: str,
                 *, publication_only=False):
        super().__init__(timeout=PANEL_TIMEOUT)
        self.db_path, self.roll_id, self.campaign_id = db_path, roll_id, campaign_id
        self.publication_only = publication_only
        self.keeper_name, self.lang = keeper_name, lang
        self.post_button = discord.ui.Button(label=label("ks_btn_post", lang, 80), style=discord.ButtonStyle.primary,
                                             emoji="📢", custom_id=f"concealed:{roll_id}")
        self.post_button.callback = self._post  # type: ignore[assignment]
        self.add_item(self.post_button)
        if publication_only:
            return  # /rolls recovers the stored decisions separately.
        from apps.discord_bot.pulp_run_views import controls
        from cocbot.rolls.service import RollService
        from cocbot.rolls.luck_pow import available
        from apps.discord_bot.improvement_views import pow_button
        with get_conn(db_path) as conn:
            roll = RollService(conn)._get(roll_id)
            if available(conn, roll):
                self.add_item(pow_button(db_path, roll_id, lang, True))
            draw = controls(conn, roll, db_path, lang)
            if draw:
                draw(self)

    async def _post(self, interaction: discord.Interaction) -> None:
        lock = _posting.setdefault((self.db_path, self.roll_id), asyncio.Lock())
        async with lock:
            await self._publish(interaction)

    async def _publish(self, interaction: discord.Interaction) -> None:
        """Send first; the reveal is recorded and the button removed only once the post went out. A post that
        fails records nothing, keeps the button and says so once."""
        from apps.discord_bot.keeper_views import post_channel
        ctx = _ctx(self.db_path, interaction)
        try:
            with get_conn(self.db_path) as conn:
                roll = post_concealed(conn, interaction.user.id, self.roll_id, record=False)
            if self.publication_only and (str(roll.user_id) != str(interaction.user.id)
                                          or str(roll.channel_id) != str(getattr(interaction, "channel_id", None))):
                await interaction.response.send_message(render("roll_not_found", ctx.lang), ephemeral=True)
                return
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        await interaction.response.defer()
        embed = _embed(self.db_path, roll, self.keeper_name, self.lang, "ks_posted_line", interaction.user.id)
        here = getattr(interaction, "channel_id", None)
        target = post_channel(self.db_path, self.campaign_id, here)
        from apps.discord_bot.pulp_run_views import controls
        with get_conn(self.db_path) as conn:
            draw = controls(conn, roll, self.db_path, ctx.lang)
            from cocbot.rolls.luck_pow import available
            pow_check = available(conn, roll)
        buttons = {}
        if draw or pow_check:
            from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
            buttons["view"] = announcer.View(timeout=LUCK_WINDOW_SECONDS)
        if draw:
            draw(buttons["view"])
        if pow_check:
            from apps.discord_bot.improvement_views import pow_button
            buttons["view"].add_item(pow_button(self.db_path, roll.id, ctx.lang, False))
        try:
            if target is None:
                raise LookupError("no linked channel")
            if here is not None and str(here) == target:
                await interaction.followup.send(embed=embed, **buttons)
            else:
                client = interaction.client
                channel = client.get_channel(int(target)) or await client.fetch_channel(int(target))
                await channel.send(embed=embed, **buttons)
        except Exception:                               # noqa: BLE001 - logged; the Keeper is told, and can retry
            log.info("campaign %s: concealed check not posted", self.campaign_id, exc_info=True)
            try:
                await interaction.followup.send(render("ks_not_posted", ctx.lang), ephemeral=True)
            except Exception:                           # noqa: BLE001
                log.warning("campaign %s: could not tell the Keeper either", self.campaign_id)
            return
        try:
            with get_conn(self.db_path) as conn:
                post_concealed(conn, interaction.user.id, self.roll_id)
        except CharacterError:                          # a press racing this one recorded it first
            log.info("campaign %s: concealed check %s already recorded as posted", self.campaign_id, self.roll_id)
        self.stop()
        try:
            await interaction.edit_original_response(content=render("ks_posted_done", ctx.lang), view=None)
        except discord.HTTPException:                   # pragma: no cover - the private message is gone
            log.warning("campaign %s: could not update the Keeper's concealed check", self.campaign_id)

__all__ = ["PostConcealedView", "check_command", "keeper_sheet_embed", "sheet_command"]
