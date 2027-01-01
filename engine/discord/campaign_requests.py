"""GM review of a pending character. A rebuilt panel keeps the original request and revision."""
from __future__ import annotations

from functools import partial
import json
import re
from secrets import token_hex
from inspect import signature

import discord

from engine.table import pings
from engine.discord import announcer, confirm, replies
from engine.discord.campaign_screen import Notes, approved_post, key, press, screen, text
from engine.discord.post_views import announce
from engine.discord.screen_tags import StoredQuestion
from engine.errors import CharacterError, InvalidState, NotFound
from engine.storage import questions
from engine.storage.channel_links import thread_parent
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.storage.requests import current
from engine.table import audience, campaign_actions, contracts
from engine.table.console_text import mention
from engine.table.roster import roster
from engine.text import limits, refusals
from engine.text.i18n import Msg, label, render
from engine.text.post_text import label_name, split_message


def render_request(ctx, campaign_id, user_id):
    with get_conn(ctx.db_path) as conn:
        svc = roster(conn)
        pending = {m.user_id: c for m, c in svc.pending(ctx.owner_id, campaign_id)}
        if user_id not in pending:
            raise NotFound(refusals.message("no_request"))
        character = pending[user_id]
        notes = screen().notes(svc, campaign_id, character, ctx.lang) if character else Notes()
        revision = svc.membership_revision(campaign_id, user_id, request=True)
        context = screen().request_context(svc, campaign_id, character, ctx.lang)
    card = request_card(ctx, user_id, character, notes, context=context)
    data = dict(guild=ctx.guild_id, user=user_id)
    if revision is not None:
        data["request_event"] = revision
    view = RequestView(ctx, campaign_id, user_id, character.id if character else None, data)
    view.save(ctx.channel_id)
    return card, view


def request_card(ctx, user_id, character, notes=Notes(), *, context=""):
    """Draw a new review or an admitted, restored review without asking a second question."""
    body = (text("request_line", ctx.lang, user=mention(user_id), name=character.name) if character
            else text("request_missing", ctx.lang, user=mention(user_id)))
    if character and (detail := screen().request_detail(character, ctx.lang)):
        body += "\n" + detail
    if notes.private:
        body += "\n" + notes.private
    if context:
        body = context + "\n" + body
    return discord.Embed(description=body, color=discord.Color.dark_purple())


def restore_request(ctx, campaign, character, row, data, *, context=""):
    """After channel, subject and GM admission. A Deny confirmation resumes its own row."""
    if "deny" in data:
        return Denial(ctx, campaign, data["deny"], character, data, context=context).bind(row)
    return RequestView(ctx, campaign, data["user"], character, data).bind(row)


class _Review(StoredQuestion, announcer.View):
    def __init__(self, ctx, campaign, user, character, data):
        super().__init__(timeout=900)
        self.ctx, self.campaign_id, self.user_id = ctx, campaign, user
        self.character_id, self.question_data = character, data

    async def interaction_check(self, interaction):
        return await replies.admit(interaction, audience.ACTOR, audience.About(actor=self.ctx.owner_id),
                                   self.ctx.db_path)

    def bind(self, row):
        self.question_db, self.question_id = self.ctx.db_path, row
        return self.tag()

    def save(self, channel, prompt=None, *, review=None, actor=None):
        if channel is None and (request := current.get()) is not None:
            channel = request.channel
        with get_conn(self.ctx.db_path) as conn, one_tx(conn) as tx:
            if review and (check := screen().check_denial):
                check(tx, review, actor, channel)
                svc = roster(tx)
                character = svc._character(self.character_id) if self.character_id else None
                context = screen().request_context(svc, self.campaign_id, character, self.ctx.lang)
                if context:
                    self.prompt = prompt = context + "\n" + prompt
            snapshot = dict(data=self.question_data, prompt=prompt, premises=None, sets=None, amounts=None)
            if parent := thread_parent(channel):
                snapshot["thread"] = {str(channel): parent}
            row = questions.ask(tx, "console" if prompt else "join", json.dumps(snapshot, ensure_ascii=False),
                                screen().gm_audience, user=self.ctx.owner_id, campaign=self.campaign_id,
                                character=self.character_id, channel=channel)
        self.bind(row)

    def pending(self, svc, actor):
        pending = {m.user_id: c for m, c in svc.pending(actor, self.campaign_id)}
        character = pending.get(self.user_id)
        revision = svc.membership_revision(self.campaign_id, self.user_id, request=True)
        if (revision != self.question_data.get("request_event")
                or (character.id if character else None) != self.character_id):
            raise InvalidState(Msg(key("replaced")))
        return character

    async def refresh(self, interaction, content=None):
        try:
            embed, view = screen().roster(self.ctx, self.campaign_id)
        except CharacterError as exc:
            return await replies.reply_error(interaction, exc, self.ctx.db_path)
        await replies.edit_private(interaction, content, view, embed=embed, fallback=True)


class RequestView(_Review):
    def __init__(self, ctx, campaign, user, character, data):
        super().__init__(ctx, campaign, user, character, data)
        self._request_button("approve", discord.ButtonStyle.success, self._approve)
        self._request_button("deny", discord.ButtonStyle.danger, self._deny)
        self._request_button("back", discord.ButtonStyle.secondary, self._back)

    def _request_button(self, code, style, callback):
        button = discord.ui.Button(label=label(key(code), self.ctx.lang, 80), style=style, row=0)
        if code == "approve" and self.character_id is None and screen().require_request_sheet:
            button.disabled = True
        button.callback = callback
        self.add_item(button)

    async def _approve(self, interaction):
        ctx, cid = self.ctx, self.campaign_id

        def approve(tx):
            svc = roster(tx)
            character = self.pending(svc, interaction.user.id)
            svc.approve(interaction.user.id, cid, self.user_id)
            notes = screen().notes(svc, cid, character, ctx.lang) if character else Notes()
            return character, notes, svc.campaign(cid)

        try:
            character, notes, camp = press(ctx, interaction, cid, "approve", approve,
                                            target=self.user_id, question=self, answer="approve")
        except CharacterError as exc:
            return await replies.reply_error(interaction, exc, ctx.db_path)
        content = text("approved_name", ctx.lang, name=character.name) if character else text("approved", ctx.lang)
        if notes.private:
            content += "\n" + notes.private
        first, *overflow = split_message(content)
        await self.refresh(interaction, first)
        if overflow:
            await replies.private(interaction, "\n".join(overflow))
        post = approved_post(self.user_id, character, camp, notes, ctx.lang)
        await screen().announce_join(interaction, ctx, cid, post, notes.offers, notify=pings.recipients(interaction.user.id, waiting=(self.user_id,)))

    async def _deny(self, interaction):
        data = dict(deny=self.user_id, guild=self.ctx.guild_id)
        if self.question_data.get("request_event"):
            data["request_event"] = self.question_data["request_event"]
        view = Denial(self.ctx, self.campaign_id, self.user_id, self.character_id, data)
        try:
            view.save(getattr(interaction, "channel_id", self.ctx.channel_id), view.prompt,
                      review=self, actor=interaction.user.id)
        except CharacterError as exc:
            return await replies.reply_error(interaction, exc, self.ctx.db_path)
        await view.present(interaction)

    async def _back(self, interaction):
        await self.refresh(interaction)


class Denial(_Review):
    def __init__(self, ctx, campaign, user, character, data, *, context=""):
        super().__init__(ctx, campaign, user, character, data)
        self.prompt = text("deny", ctx.lang) + f" — {mention(user)}?"
        if context:
            self.prompt = context + "\n" + self.prompt
        self.confirm_button, self.cancel_button = confirm.buttons(
            label(key("deny_confirm"), ctx.lang, 80), label(key("cancel"), ctx.lang, 80),
            danger=True, emoji="✔️", row=0)
        self.confirm_button.callback = self._confirm
        self.cancel_button.callback = self._cancel
        self.add_item(self.confirm_button)
        self.add_item(self.cancel_button)

    async def present(self, interaction):
        embed = discord.Embed(description=limits.fit(self.prompt, 4000, separators=()), color=discord.Color.orange())
        await interaction.response.edit_message(content=None, embed=embed, view=self)

    async def _confirm(self, interaction):
        await self._answer(interaction, False)

    async def _cancel(self, interaction):
        await self._answer(interaction, True)

    async def _answer(self, interaction, cancel):
        ctx, cid, actor = self.ctx, self.campaign_id, interaction.user.id
        answering = contracts._function("campaign_answering")
        options = {"withdrawn": cancel}
        try:
            signature(answering).bind_partial(public=False)
        except (TypeError, ValueError):
            pass  # The game's answering contract need not distinguish public and private posts.
        else:
            options["public"] = False
        try:
            with get_conn(ctx.db_path) as conn, answering(
                    conn, self.question_id, actor, getattr(interaction, "channel_id", ctx.channel_id),
                    "cancel" if cancel else "confirm", **options) as tx:
                if not cancel:
                    svc = roster(tx)
                    character = self.pending(svc, actor)
                    svc.deny(actor, cid, self.user_id)
                    camp = svc.campaign(cid)
        except CharacterError as exc:
            return await replies.reply_error(interaction, exc, ctx.db_path)
        await self.refresh(interaction, text("cancelled" if cancel else "denied", ctx.lang))
        if not cancel:
            post = text("post_denied", ctx.lang, user=mention(self.user_id),
                        name=character.name if character else "?", campaign=camp.name)
            await announce(interaction, ctx.db_path, cid, post, ctx.lang, notify=pings.recipients(interaction.user.id, waiting=(self.user_id,)))



def request_list(pending, lang):
    """Numbered lines naming each applicant (a mention cannot show in a menu) and the menu's options, which carry
    only the number and the character. The first ``OPTIONS`` are listed; the game's ``panel_more`` covers the rest
    (``more`` of them). A game with an ``applicant_missing`` word uses it for a request whose sheet is gone."""
    words = screen().words
    lines, options = [], []
    for index, (member, sheet) in enumerate(pending[:limits.OPTIONS], 1):
        name = sheet.name if sheet else "—"
        line = "applicant" if sheet or "applicant_missing" not in words else "applicant_missing"
        lines.append(text(line, lang, index=index, player=mention(member.user_id), name=name, markdown=True))
        title = render(words["application"], lang, index=index, name=label_name(name))
        options.append(discord.SelectOption(label=title[:limits.OPTION_TEXT], value=member.user_id))
    if len(pending) > limits.OPTIONS:
        lines.append(text("panel_more", lang, more=len(pending) - limits.OPTIONS))
    return lines, options


def request_panel(ctx, cid, name, pending, *, fields=(), items=()):
    """The GM's private list of pending requests: the game's ``fields`` under it, its ``items`` before the menu."""
    lines, options = request_list(pending, ctx.lang)
    card = discord.Embed(title=text("panel", ctx.lang, name=name),
                         description=limits.fit("\n".join(lines) or text("panel_none", ctx.lang), limits.DESCRIPTION),
                         color=discord.Color.dark_purple())
    from engine.discord import transfer
    transfer.panel(ctx, cid, card)
    for field, value in fields:
        card.add_field(name=field, value=value, inline=False)
    from engine import launch
    if not options and not items and not launch.current().campaign_rules:
        return card, None
    view = announcer.View(timeout=900)
    for item in items:
        view.add_item(item)
    if options:
        add_menu(view, ctx, cid, options)
    if launch.current().campaign_rules:
        # Preserve the positions of the controls on older Console copies.
        from engine.discord.campaign_rules import entry
        view.add_item(entry(ctx, cid))
    return card, view


def add_menu(view, ctx, cid, options):
    menu = discord.ui.Select(placeholder=text("select", ctx.lang), options=options,
                             custom_id=f"panel:{cid}:{ctx.owner_id}:{ctx.channel_id}:{token_hex(6)}")
    menu.callback = partial(_pick, ctx=ctx, cid=cid, menu=menu)
    view.add_item(menu)


async def _pick(it, *, ctx, cid, menu):
    about = audience.About(ctx.channel_id, cid, ctx.owner_id, private=True)
    if not await replies.admit(it, audience.ACTOR_IF_GM, about, channel=True):
        return
    try:
        card, view = render_request(ctx, cid, menu.values[0])
    except CharacterError as exc:
        return await replies.reply_error(it, exc, ctx.db_path)
    await replies.edit_private(it, None, view, embed=card, fallback=True)


async def reopen(it, custom):
    """Recheck the reviewing GM, channel and application before rebuilding a private review."""
    ctx = screen().context(it.client.db_path, it)
    panel = re.fullmatch(r"panel:([0-9]{1,19}):([0-9]+):([0-9]+)(?::[0-9a-f]{12})?", custom)  # new on every draw
    if panel and it.data.get("component_type") == 3 and int(panel[1]) < 2**63:
        about = audience.About(panel[3], int(panel[1]), panel[2], private=True)
        if await replies.admit(it, audience.ACTOR_IF_GM, about, channel=True):
            card, view = screen().roster(ctx, int(panel[1]))
            await replies.private(it, "", view, embed=card)
        return
    match = re.fullmatch(r"(question|resume):([0-9]{1,19}):[0-9a-f]+", custom)
    if not match or int(match[2]) >= 2**63 or it.data.get("component_type") != 2:
        return await replies.private(it, render("action_gone", ctx.lang))
    await _open_review(it, number=int(match[2]), resume=match[1] == "resume")


async def _open_review(it, *, number, resume):
    ctx = screen().context(it.client.db_path, it)
    try:
        with get_conn(ctx.db_path) as tx:
            row, data = campaign_actions.review(tx, number, it.user.id, ctx.channel_id)
            if data.get("guild") != ctx.guild_id:
                raise InvalidState(Msg("screen_channel"))
            cid, sheet = row["campaign_id"], row["character_id"]
            svc = roster(tx)
            character = svc._character(sheet) if sheet else None
            context = screen().request_context(svc, cid, character, ctx.lang)
            view = restore_request(ctx, cid, sheet, number, data, context=context)
            if row["kind"] == "join":
                card = request_card(ctx, data["user"], character, context=context)
        if row["kind"] == "join":
            return await replies.private(it, "", view, embed=card)
    except CharacterError as exc:
        return await replies.reply_error(it, exc, ctx.db_path)
    if resume:
        return await view.present(it)
    prompt = announcer.View(timeout=900)
    button = discord.ui.Button(label=text("resume", ctx.lang))
    button.custom_id = f"resume:{number}:{button.custom_id}"
    button.callback = partial(_open_review, number=number, resume=True)
    prompt.add_item(button)
    line = text("resume_prompt", ctx.lang, user=mention(data["deny"]))
    await replies.private(it, context + "\n" + line, prompt)
