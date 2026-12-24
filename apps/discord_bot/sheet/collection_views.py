"""List a player's investigators, open one for editing and confirm permanent deletion."""
from __future__ import annotations

from dataclasses import replace
from typing import Tuple

import discord

from engine.discord import replies
from apps.discord_bot.posts.panels import Ctx, OwnedView, service
from engine.discord.screen_tags import tag
from apps.discord_bot.sheet.editor_views import render_panel
from cocbot.characters.models import Investigator
from cocbot.campaigns.service import CampaignService
from engine.errors import CharacterError, InvalidState
from engine.text.i18n import render
from cocbot.ui.creation_text import occupation_title
from cocbot.ui.sheet_text import ListPage, build_list_page, selection_summary


def build_list_embed(page: ListPage, archived_hidden: int = 0) -> discord.Embed:
    e = discord.Embed(title="Your investigators", description=page.description,
                      color=discord.Color.dark_teal())
    footer = "⭐ = active here · pick one below to open it"
    if page.footer:
        footer = f"{page.footer} · {footer}"
    if archived_hidden:
        footer += f" · {archived_hidden} archived hidden (show_archived:True)"
    e.set_footer(text=footer)
    return e


def render_collection(ctx: Ctx, show_archived: bool = False, page: int = 0) -> Tuple[discord.Embed, "CollectionView"]:
    """`/character list` page: who is active here and why, plus a bounded page of investigators."""
    with service(ctx) as svc:
        all_invs = svc.list(ctx.owner_id, include_archived=True)
        all_invs = [replace(i, occupation=occupation_title(svc.conn, i, ctx.lang))
                    if i.occupation_id and (show_archived or not i.is_archived) else i for i in all_invs]
        playing = CampaignService(svc.conn).context(ctx.owner_id, ctx.channel_id)
        if playing:
            active = playing.investigator
            summary = render("sheet_check_campaign", ctx.lang, name=active.name, campaign=playing.campaign.name)
            sel = svc.selections(ctx.owner_id, ctx.guild_id)
            # Every selection that is set, even one naming the campaign hero: it applies outside campaign channels.
            scopes = selection_summary(sel.get("server"), sel.get("default"), in_guild=ctx.guild_id is not None,
                                       campaign_lang=ctx.lang)
            if scopes:
                summary += "\n" + scopes
        else:
            active = svc.active(ctx.owner_id, ctx.guild_id)
            sel = svc.selections(ctx.owner_id, ctx.guild_id)
            summary = selection_summary(sel.get("server"), sel.get("default"), in_guild=ctx.guild_id is not None,
                                        lang=ctx.lang)
    shown = all_invs if show_archived else [i for i in all_invs if not i.is_archived]
    hidden = 0 if show_archived else sum(1 for i in all_invs if i.is_archived)
    list_page = build_list_page(shown, active.id if active else None, page, summary)
    live = [i for i in all_invs if not i.is_archived]  # at most MAX_LIVE_INVESTIGATORS (25)
    view = CollectionView(ctx, live, show_archived, list_page.page, list_page.pages)
    tag(view, "list", detail="archived" if show_archived else "")
    return build_list_embed(list_page, hidden), view


class CollectionView(OwnedView):
    """`/character list`: page buttons plus a select menu that opens an editor."""

    def __init__(self, ctx: Ctx, live: list, show_archived: bool = False, page: int = 0, pages: int = 1):
        super().__init__(ctx)
        self.show_archived = show_archived
        self.page = page
        options = [
            discord.SelectOption(
                label=inv.name[:100],
                value=str(inv.id),
                description=(f"{inv.occupation or 'No occupation'} · {inv.status}")[:100],
            )
            for inv in live[:25]
        ]
        if options:
            select = discord.ui.Select(placeholder="Open an investigator…", options=options, row=0)
            select.callback = self._on_select  # type: ignore[assignment]
            self.select = select
            self.add_item(select)
        if pages > 1:
            prev_b = discord.ui.Button(label="◀ Previous", style=discord.ButtonStyle.secondary,
                                       disabled=page <= 0, row=1)
            next_b = discord.ui.Button(label="Next ▶", style=discord.ButtonStyle.secondary,
                                       disabled=page >= pages - 1, row=1)
            prev_b.callback = self._prev  # type: ignore[assignment]
            next_b.callback = self._next  # type: ignore[assignment]
            self.add_item(prev_b)
            self.add_item(next_b)

    async def _go(self, interaction: discord.Interaction, page: int) -> None:
        embed, view = render_collection(self.ctx, self.show_archived, page)
        await interaction.response.edit_message(embed=embed, view=view)

    async def _prev(self, interaction: discord.Interaction) -> None:
        await self._go(interaction, self.page - 1)

    async def _next(self, interaction: discord.Interaction) -> None:
        await self._go(interaction, self.page + 1)

    async def _on_select(self, interaction: discord.Interaction) -> None:
        investigator_id = int(self.select.values[0])
        try:
            embed, view = render_panel(self.ctx, investigator_id)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        await interaction.response.edit_message(content=None, embed=embed, view=view)


def delete_warning(name: str, lang: str = "en") -> str:
    """What the permanent deletion's confirmation says: whom it deletes, and that it cannot be undone."""
    return render("delete_confirm", lang, name=name)


def render_delete(ctx: Ctx, investigator_id: int) -> Tuple[discord.Embed, "ConfirmDeleteView"]:
    """The permanent deletion's confirmation as it is now: the investigator's current name and the warning,
    with its buttons (the redraw after an out-of-date press). Refused when it is no longer archived."""
    with service(ctx) as svc:
        inv = svc.get(ctx.owner_id, investigator_id)
    if not inv.is_archived:
        raise InvalidState("Only archived investigators can be deleted. Archive it first.")
    embed = discord.Embed(title=inv.name[:256], description=delete_warning(inv.name, ctx.lang)[:4096],
                          color=discord.Color.dark_red())
    return embed, ConfirmDeleteView(ctx, inv)


class ConfirmDeleteView(OwnedView):
    def __init__(self, ctx: Ctx, inv: Investigator):
        super().__init__(ctx, timeout=120)
        self.inv = inv
        self.rev = inv.rev
        tag(self, "delete", inv.id)

    def redraw(self) -> Tuple[discord.Embed, "ConfirmDeleteView"]:
        return render_delete(self.ctx, self.inv.id)

    @discord.ui.button(label="Delete permanently", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        with service(self.ctx) as svc:
            svc.delete(self.ctx.owner_id, self.inv.id, expect_rev=self.rev)
        await interaction.response.edit_message(content=f"🗑️ **{self.inv.name}** was deleted.", view=None)
        self.stop()

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(content="Cancelled.", view=None)
        self.stop()
