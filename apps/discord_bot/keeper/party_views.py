"""The Keeper's private /keeper party readout, selection and loss or award forms.

ReadoutView sends the public roll or award prompt through party_prompts.
Roll it hidden uses the Keeper's concealed check in sheet_and_check."""
from __future__ import annotations

import logging
import re
from typing import List, Optional

import discord
from discord.webhook.async_ import async_context

from engine.discord.post_views import hold
from apps.discord_bot.keeper import party_repeat
from apps.discord_bot.keeper.party_prompts import (
    AwardPromptView, PromptView, SELECT_MAX, _dice_code, _names, _still_here,
)
from engine.discord import announcer, delivery, replies
from apps.discord_bot.posts.panels import Ctx, OwnedView, PANEL_TIMEOUT
from engine.discord.screen_tags import tag, tag_form, tag_item
from engine.text import limits

from cocbot.campaigns.party import Readout, Row, parse_award, readout
from cocbot.campaigns.sanity_loss import MAX_LOSS_TEXT, parse_loss
from cocbot.campaigns.sanity_used import MAX_CREATURE_TEXT, creature_shown, known_names, shown_as
from cocbot.campaigns.membership import KEEPER_ROLES
from cocbot.campaigns.service import CampaignService
from cocbot.characters.check_target import CheckTargetError
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.text.i18n import Msg, label, localize, render
from cocbot.mechanics.check_dice import MAX_BONUS_PENALTY_DICE
from engine.table import audience

DIFFICULTIES = ("regular", "hard", "extreme")
log = logging.getLogger(__name__)


class _Attempts:
    """Count HTTP attempts inside discord.py's retry loop for one public message part.

    The webhook adapter is task-local. Never patch the client's shared HTTP session.
    A final Forbidden after a lost response cannot prove that the first attempt failed.
    """

    def __init__(self):
        self.adapter = async_context.get()
        self.count = 0

    def __getattr__(self, name):
        method = getattr(self.adapter, name)
        if name not in ("create_interaction_response", "execute_webhook"):
            return method

        def send(*args, session, **kwargs):
            self.session = session
            return method(*args, session=self, **kwargs)
        return send

    def request(self, *args, **kwargs):
        self.count += 1
        return self.session.request(*args, **kwargs)


def _find_delivery(bot, channel, view):
    """A gateway message can arrive even if the webhook lost its response."""
    for msg in reversed(getattr(bot, "cached_messages", ())):
        if (msg.author == bot.user and msg.channel.id == channel
                and any(getattr(b, "custom_id", None) == view.roll_button.custom_id
                        for row in msg.components for b in getattr(row, "children", ()))):
            hold(view, msg)
            break


async def _post_failure(interaction, confirmed, notice):
    """Correct the warning in place. A lost initial response may already have used the interaction."""
    try:
        if confirmed:
            if await replies.edit_private(interaction, notice) is not None:
                return
        elif not interaction.response.is_done():
            if await replies.private(interaction, notice) is not None:
                return
    except Exception:
        log.warning("Could not correct the party prompt receipt", exc_info=True)
    await interaction.followup.send(notice, ephemeral=True)


def _read(db_path: str, interaction, what: str) -> Readout:
    """The readout for this channel's campaign: a Keeper or assistant of it, in its channel (refusals raise)."""
    from apps.discord_bot.campaigns.campaign_context import resolve_campaign
    channel = getattr(interaction, "channel_id", None)
    with get_conn(db_path) as conn:
        svc = CampaignService(conn)
        camp = resolve_campaign(svc, interaction.user.id, channel, None, KEEPER_ROLES)
        here = svc.campaign_for_channel(channel)
        if here is None or here.id != camp.id:
            raise InvalidState(Msg("b15r_not_here", campaign=camp.name))
        return readout(conn, interaction.user.id, camp.id, what, getattr(interaction, "guild_id", None))


def readout_text(ro: Readout, lang: str) -> str:
    """The private readout: one line per participant, high to low, with the marks beside the name."""
    lowest = ro.lowest()
    head = render("b15r_head", lang, what=ro.label, campaign=ro.campaign_name)
    lines = []
    for r in ro.rows:
        value = "—" if r.value is None else str(r.value)
        line = f"`{value:>3}` **{r.name}** <@{r.user_id}>"
        if ro.mixed and r.value is not None:        # this participant's own skill for the subject
            line += f" · {r.label}"
        if r.marks:
            line += f" · {r.marks_text(lang)}"
        if ro.sanity:
            line += " · " + render("fx17c3_believer" if r.believer else "fx17c3_nonbeliever", lang)
        if r.value is None:
            line += f" · {render('b15r_tag_cannot', lang)}"
        elif r.down:
            line += f" · ⛔ {render('b15r_tag_left_out', lang)}"
        if lowest is not None and r.investigator_id == lowest.investigator_id:
            line += f" · 🍀 {render('b15r_tag_lowest', lang)}"
        lines.append(line)
    help_lines = [render("party_prompt_help" if ro.no_dice else "b15r_help", lang)]
    if ro.luck:
        help_lines.append(render("fx15p_help_group", lang))
        help_lines.append(render("fx17c3_luck_help", lang))
    if ro.sanity:
        help_lines.append(render("b15r_help_san", lang))
        help_lines.append(render("b16n_help_award", lang))
    if ro.no_dice:
        help_lines.append(render("b15r_help_no_dice", lang))
    if len(ro.rows) > SELECT_MAX:
        help_lines.append(render("b15r_more", lang, shown=SELECT_MAX, n=len(ro.rows) - SELECT_MAX))
    tail = "\n".join(help_lines)
    body, kept = [head], 0
    for line in lines:                       # the list is cut, never the help: what was left out is said
        if len("\n".join(body + [line])) + len(tail) + 80 > limits.MESSAGE:
            break
        body.append(line)
        kept += 1
    if kept < len(lines):
        body.append(render("b15r_cut", lang, n=len(lines) - kept))
    return limits.fit("\n".join(body + [tail]), limits.MESSAGE)


async def party_command(bot, db_path: str, interaction: discord.Interaction, what: str) -> None:
    """`/keeper party what:`: the readout, private to the Keeper, with its controls."""
    lang = replies.language(db_path, interaction)
    ctx = Ctx(db_path, interaction.user.id, getattr(interaction, "guild_id", None), lang,
              getattr(interaction, "channel_id", None))
    try:
        ro = _read(db_path, interaction, what)
    except CheckTargetError as e:
        await replies.private(interaction, f"❌ {localize(e.args[0] if e.args else e, lang)}")
        return
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    view = ReadoutView(bot, ctx, ro, interaction.id)
    await replies.private(interaction, readout_text(ro, lang), view=view,
                          allowed_mentions=discord.AllowedMentions.none())


class LossModal(announcer.Modal):
    """The loss for a Sanity prompt, set once (the notation the Sanity loss form takes: `0/1D6`)."""

    def __init__(self, panel: "ReadoutView"):
        super().__init__(title=label("b15r_loss_title", panel.ctx.lang, 45))
        tag_form(self, panel)
        self.panel = panel
        self.loss = self.add_text(label("rs3_field", panel.ctx.lang, 45), required=True, placeholder="0/1D6",
                                  max_length=MAX_LOSS_TEXT, default=panel.loss or None)
        # the creature, optional, as the Sanity loss form's own box (getting used to a horror, Keeper
        # Rulebook p. 169): each prompted roll's loss then goes through the same allowance
        with get_conn(panel.ctx.db_path) as conn:
            known = known_names(conn, panel.ro.campaign_id)
        lang = panel.ctx.lang
        hint = ", ".join(known) if known else label("in_field_creature_hint", lang, 100)
        self.creature = self.add_text(label("in_field_creature", lang, 45), max_length=MAX_CREATURE_TEXT,
                                      default=panel.creature or None,
                                      placeholder=limits.fit(hint, limits.FORM_HINT))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        lang = self.panel.ctx.lang
        if not await self.panel._gate(interaction):
            return
        try:
            parse_loss(self.loss.value)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.panel.ctx.db_path)
            return
        self.panel.loss = " ".join(str(self.loss.value).split())
        dropped = self.panel.award                      # a loss and an award are two kinds of prompt
        self.panel.award = None
        typed = creature_shown(getattr(self.creature, "value", None))
        with get_conn(self.panel.ctx.db_path) as conn:      # the campaign's own spelling when it names one used
            self.panel.creature = shown_as(conn, self.panel.ro.campaign_id, typed) if typed else None
        text = render("b15r_loss_set", lang, loss=self.panel.loss)
        if self.panel.creature:
            text += "\n" + render("b16p1_loss_creature", lang, creature=self.panel.creature)
        if dropped:
            text += "\n" + render("b16n_award_dropped", lang, award=dropped)
        await replies.private(interaction, text)


class AwardModal(announcer.Modal):
    """A Sanity or Luck award. Everyone uses the same expression and rolls separately."""

    def __init__(self, panel: "ReadoutView"):
        super().__init__(title=label("fx17c3_luck_title" if panel.ro.luck else "b16n_award_title", panel.ctx.lang, 45))
        tag_form(self, panel)
        self.panel = panel
        self.award = self.add_text(label("b16n_award_field", panel.ctx.lang, 45), required=True, placeholder="1D6",
                                   max_length=MAX_LOSS_TEXT, default=panel.award or None)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        lang = self.panel.ctx.lang
        if not await self.panel._gate(interaction):
            return
        try:
            side = parse_award(self.award.value)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.panel.ctx.db_path)
            return
        dropped = self.panel.loss
        self.panel.award, self.panel.loss, self.panel.creature = side.text, None, None
        text = render("fx17c3_luck_set" if self.panel.ro.luck else "b16n_award_set", lang, award=side.text)
        if dropped:
            text += "\n" + render("b16n_loss_dropped", lang, loss=dropped)
        await replies.private(interaction, text)


class ReadoutView(OwnedView):
    """The Keeper's controls under the readout: the names (the first 25), the difficulty and the dice (not for Luck
    or Sanity), and the buttons. Each button reads the readout again first: what it acts on is the present state."""

    def __init__(self, bot, ctx: Ctx, ro: Readout, prompt_id: int):
        super().__init__(ctx, timeout=PANEL_TIMEOUT)
        self.bot, self.ro = bot, ro
        self.prompt_id = prompt_id
        self.picked: List[int] = []
        self.difficulty, self.bp, self.loss = "regular", 0, None
        self.creature: Optional[str] = None             # the creature the loss is to (optional)
        self.award: Optional[str] = None                # an award instead of a check
        lang = ctx.lang
        rows = ro.rows[:SELECT_MAX]
        self.players = {r.investigator_id: r.user_id for r in rows}
        self.pick = discord.ui.Select(placeholder=label("b15r_pick_ph", lang, 150), min_values=1,
                                      max_values=max(1, len(rows)), row=0, options=[
            discord.SelectOption(label=f"{r.name} {'—' if r.value is None else r.value}"[:100],
                                 value=str(r.investigator_id),
                                 description=(r.marks_text(lang)[:100] or None)) for r in rows])
        self.pick.callback = self._picked  # type: ignore[assignment]
        self.add_item(self.pick)
        if not ro.no_dice:
            self.diff_select = discord.ui.Select(placeholder=label("b15r_diff_ph", lang, 150), row=1, options=[
                discord.SelectOption(label=label(f"diff_{d}", lang, 100), value=d) for d in DIFFICULTIES])
            self.diff_select.callback = self._diff  # type: ignore[assignment]
            self.add_item(self.diff_select)
            span = range(-MAX_BONUS_PENALTY_DICE, MAX_BONUS_PENALTY_DICE + 1)
            self.bp_select = discord.ui.Select(placeholder=label("b15r_bp_ph", lang, 150), row=2, options=[
                discord.SelectOption(label=label(_dice_code(n), lang, 100, n=abs(n)), value=str(n)) for n in span])
            self.bp_select.callback = self._bp  # type: ignore[assignment]
            self.add_item(self.bp_select)
        self.picked_button = self._button("b15r_btn_picked", self._prompt_picked, discord.ButtonStyle.primary, "📣")
        self.all_button = self._button("b15r_btn_all", self._prompt_all, discord.ButtonStyle.primary, "📢")
        tag_item(self.picked_button, "party", detail=f"picked.{prompt_id}", ctx=ctx)
        tag_item(self.all_button, "party", detail=f"all.{prompt_id}", ctx=ctx)
        self.hidden_button = self._button("b15r_btn_hidden", self._hidden, discord.ButtonStyle.secondary, "🕵️")
        tag_item(self.hidden_button, "party", detail=f"hidden.{prompt_id}", ctx=ctx)
        self.group_button = self.loss_button = None
        if ro.luck:
            self.group_button = self._button("b15r_btn_group", self._group, discord.ButtonStyle.success, "🍀")
            tag_item(self.group_button, "party", detail=f"group.{prompt_id}", ctx=ctx)
        if ro.sanity:
            self.loss_button = self._button("b15r_btn_loss", self._set_loss, discord.ButtonStyle.secondary, "🧠")
        if ro.sanity or ro.luck:
            self.award_button = self._button("b16n_btn_award", self._set_award, discord.ButtonStyle.success, "🎁")
        tag(self, "party")

    def _button(self, code: str, callback, style, emoji: str) -> discord.ui.Button:
        b = discord.ui.Button(label=label(code, self.ctx.lang, 80), style=style, emoji=emoji, row=3)
        b.callback = callback  # type: ignore[assignment]
        self.add_item(b)
        return b

    async def _gate(self, interaction) -> bool:
        """Every control of the readout acts only for a Keeper or assistant of the campaign as they are now
        (refused in words otherwise)."""
        if not await _still_here(self.ctx.db_path, interaction, self.ro, self.ctx.lang):
            return False
        return await replies.admit(interaction, audience.GM, audience.About(campaign=self.ro.campaign_id),
                                   self.ctx.db_path)

    # --- the settings ---
    async def _picked(self, interaction: discord.Interaction) -> None:
        if not await self._gate(interaction):
            return
        self.picked = [int(v) for v in self.pick.values]
        if self.group_button is not None:           # the group Luck roll is among those picked
            self.group_button.label = label("fx15p_btn_group_picked" if self.picked else "b15r_btn_group",
                                            self.ctx.lang, 80)
            await interaction.response.edit_message(view=self)
            return
        await interaction.response.defer()
        delivery.selection_only(interaction)   # remembered until the roll button

    async def _diff(self, interaction: discord.Interaction) -> None:
        if not await self._gate(interaction):
            return
        value = self.diff_select.values[0] if self.diff_select.values else "regular"
        self.difficulty = value if value in DIFFICULTIES else "regular"
        await interaction.response.defer()
        delivery.selection_only(interaction)   # remembered until the roll button

    async def _bp(self, interaction: discord.Interaction) -> None:
        if not await self._gate(interaction):
            return
        try:
            bp = int(self.bp_select.values[0])
            if abs(bp) > MAX_BONUS_PENALTY_DICE:
                return await replies.private(interaction, render("fx18w_dice", self.ctx.lang))
            self.bp = bp
        except (IndexError, ValueError):
            self.bp = 0
        await interaction.response.defer()
        delivery.selection_only(interaction)   # remembered until the roll button

    async def _set_loss(self, interaction: discord.Interaction) -> None:
        if not await self._gate(interaction):
            return
        await interaction.response.send_modal(LossModal(self))

    async def _set_award(self, interaction: discord.Interaction) -> None:
        if not await self._gate(interaction):
            return
        await interaction.response.send_modal(AwardModal(self))

    # --- the actions ---
    async def _fresh(self, interaction) -> Optional[Readout]:
        """The readout read again (marks, values, the Keeper's role as they are now); None: refused, said."""
        if not await _still_here(self.ctx.db_path, interaction, self.ro, self.ctx.lang):
            return None
        try:
            with get_conn(self.ctx.db_path) as conn:
                self.ro = readout(conn, interaction.user.id, self.ro.campaign_id, self.ro.what,
                                  getattr(interaction, "guild_id", None))
        except CheckTargetError as e:
            text = localize(e.args[0] if e.args else e, self.ctx.lang)
            await replies.private(interaction, f"❌ {text}\n{render('party_subject', self.ctx.lang)}")
            return None
        except CharacterError as e:
            if e.args and getattr(e.args[0], "code", None) == "b15r_nobody":
                await replies.private(interaction, render("party_subject", self.ctx.lang))
            else:
                await replies.reply_error(interaction, e, self.ctx.db_path)
            return None
        return self.ro

    def _chosen(self, ro: Readout) -> List[Row]:
        ids = set(self.picked)
        return [r for r in ro.rows if r.investigator_id in ids]

    async def _prompt_picked(self, interaction: discord.Interaction, *, approval=None) -> None:
        lang = self.ctx.lang
        ro = await self._fresh(interaction)
        if ro is None:
            return
        if not self.picked:
            await replies.private(interaction, f"⚠️ {render('b15r_pick_first', lang)}")
            return
        rows = self._chosen(ro)
        cannot = [r for r in rows if r.value is None]
        rows = [r for r in rows if r.value is not None]
        if not rows:
            if approval:
                return await interaction.response.edit_message(content=render("fx17w_prompt_changed", lang), view=None)
            await replies.private(interaction, f"⚠️ {render('b15r_none_able', lang, people=_names(cannot, lang) or '—')}")
            return
        down = [r for r in rows if r.down]
        if not down or approval or party_repeat.previous(self.ctx, self.prompt_id, "picked"):
            await self._post(interaction, ro, rows, [], cannot, approval=approval)
            return
        from apps.discord_bot.posts.panels import ConfirmView

        def terms():
            return (tuple(self.picked), self.award, self.loss, self.creature, self.difficulty, self.bp)

        asked = terms()
        posting = False

        async def confirm(it: discord.Interaction) -> None:
            nonlocal posting
            if posting:
                return await replies.refuse(it, "used", self.ctx.db_path)
            again = await self._fresh(it)
            if again is None:
                return
            if terms() != asked:
                await it.response.edit_message(content=render("fx17w_prompt_changed", lang), view=None)
                return
            chosen = [r for r in self._chosen(again) if r.investigator_id in {x.investigator_id for x in rows}
                      and r.value is not None]
            if {(r.investigator_id, r.user_id) for r in chosen} != {(r.investigator_id, r.user_id) for r in rows}:
                await it.response.edit_message(content=render("fx17w_prompt_changed", lang), view=None)
                return
            posting = True
            try:
                await self._post(it, again, chosen, [], cannot, confirmed=True)
            finally:
                # If the warning could not be edited, no public send was attempted.
                posting = it.response.is_done()

        async def cancel(it: discord.Interaction) -> None:
            nonlocal posting
            if posting:
                return await replies.refuse(it, "used", self.ctx.db_path)
            posting = True
            await it.response.edit_message(content=render("b15r_cancelled", lang), view=None)

        # one name a line, sent in parts at whole lines with the buttons on the last (nothing cut)
        people = "\n".join(f"• {_names([r], lang, marks=True)}" for r in down)
        await replies.private(interaction, render("b15r_confirm_down", lang, people=people),
                              ConfirmView(self.ctx, confirm, cancel))

    async def _prompt_all(self, interaction: discord.Interaction, *, approval=None) -> None:
        ro = await self._fresh(interaction)
        if ro is None:
            return
        able = [r for r in ro.rows if r.value is not None and not r.down]
        down = [r for r in ro.rows if r.value is not None and r.down]
        cannot = [r for r in ro.rows if r.value is None]
        if not able:
            if approval:
                return await interaction.response.edit_message(content=render("fx17w_prompt_changed", self.ctx.lang), view=None)
            await replies.private(interaction, f"⚠️ {render('b15r_none_able', self.ctx.lang, people=_names(down + cannot, self.ctx.lang, marks=True) or '—')}")
            return
        await self._post(interaction, ro, able, down, cannot, control="all", approval=approval)

    async def _group(self, interaction: discord.Interaction, *, approval=None) -> None:
        """The group Luck roll (Keeper Rulebook p. 90: the lowest Luck among those in the scene). With names
        picked, those are the scene, and the lowest among them who are not left out rolls; with none picked, among
        everyone not left out (the bot's reading: it does not know who is in the scene)."""
        ro = await self._fresh(interaction)
        if ro is None:
            return
        among = self._chosen(ro) if self.picked else list(ro.rows)
        lowest = ro.lowest(among)
        down = [r for r in among if r.down]
        if lowest is None:
            if approval:
                return await interaction.response.edit_message(content=render("fx17w_prompt_changed", self.ctx.lang), view=None)
            await replies.private(interaction, f"⚠️ {render('b15r_none_able', self.ctx.lang, people=_names(down, self.ctx.lang, marks=True) or '—')}")
            return
        await self._post(interaction, ro, [lowest], down, [], control="group", approval=approval,
                         group="picked" if self.picked else True,
                         among=[r.investigator_id for r in among] if self.picked else None)

    async def _hidden(self, interaction: discord.Interaction) -> None:
        """The concealed check (`/keeper check`) for one picked participant, with the prompt's options."""
        from apps.discord_bot.keeper.sheet_and_check import check_command
        if not await self._gate(interaction):
            return
        if len(self.picked) != 1:
            await replies.private(interaction, f"⚠️ {render('b15r_hidden_one', self.ctx.lang)}")
            return
        bp = self.bp
        await check_command(self.ctx.db_path, interaction, str(self.picked[0]), self.ro.what,
                            "regular" if self.ro.no_dice else self.difficulty, max(bp, 0), max(-bp, 0),
                            str(self.ro.campaign_id), party_prompt=self.prompt_id,
                            party_player=self.players.get(self.picked[0]))

    async def _post(self, interaction, ro, rows, down, cannot, *, control="picked", approval=None,
                    group=False, confirmed=False, among=None):
        data = await party_repeat.prepare(self, interaction, control, rows, group, approval)
        if data is None:
            return
        with party_repeat.sending(self, control):
            await self._publish(interaction, ro, rows, down, cannot, group,
                                confirmed or approval is not None, among, data, approval)

    async def _publish(self, interaction, ro, rows, down, cannot, group, confirmed, among, data, approval):
        """The one public post in the campaign's channel, naming and pinging the prompted players. confirmed: the
        press is the private question's Confirm, which closes the question before announcing."""
        difficulty = "regular" if ro.no_dice else self.difficulty
        bp = self.bp
        if bp and (ro.no_dice or abs(bp) > MAX_BONUS_PENALTY_DICE):
            code = ("fx18w_luck_dice" if ro.luck else "fx17d_san_dice") if ro.no_dice else "fx18w_dice"
            return await replies.private(interaction, render(code, self.ctx.lang))
        loss = self.loss if ro.sanity else None
        if (ro.sanity or ro.luck) and self.award and not group:
            view = AwardPromptView(self.bot, self.ctx.db_path, ro, interaction.user.id, rows, self.award, down,
                                   cannot, self.ctx.lang, channel=interaction.channel_id)
        else:
            view = PromptView(self.bot, self.ctx.db_path, ro, interaction.user.id, rows, difficulty, bp, loss, group,
                              down, cannot, self.ctx.lang, creature=self.creature if loss else None, among=among,
                              channel=interaction.channel_id)
        from engine.table import pings
        users = pings.recipients(interaction.user.id, waiting=(r.user_id for r in rows))

        if confirmed:
            await interaction.response.edit_message(content=render("b15r_posted", self.ctx.lang), view=None)

        attempts = _Attempts()
        sending_button = False
        response_id = None

        async def publish(part, **kw):
            nonlocal sending_button, response_id
            view.guard_destination()
            # A failed acknowledgement happens before any public send attempt.
            if getattr(interaction, "message", None) is not None and not interaction.response.is_done():
                await interaction.response.defer()
            sending_button = "view" in kw
            attempts.count = 0
            token = async_context.set(attempts)
            try:
                sent = await announcer.announce(interaction, str(interaction.channel_id), part,
                                                check=view.guard_destination, fallback_on_forbidden=True, **kw)
                if sending_button:
                    # Channel and follow-up sends return the post directly. A callback wraps it.
                    response_id = getattr(sent, "message_id", None)
                    if not response_id:
                        message = getattr(sent, "resource", sent)
                        response_id = getattr(message, "id", None)
                return sent
            finally:
                async_context.reset(token)

        try:
            await replies.send_parts(publish, publish, view.text(), view, notify=users, ping_it=interaction,
                                     allowed_mentions=discord.AllowedMentions.none())
        except Exception as exc:
            log.warning("Party prompt delivery failed", exc_info=True)
            notice = render("reply_refused", self.ctx.lang)
            if sending_button and view.message is None:
                try:
                    _find_delivery(self.bot, interaction.channel_id, view)
                except Exception:
                    log.warning("Could not verify party prompt delivery", exc_info=True)
            if view.message is not None or response_id:
                party_repeat.record(self, data, response_id or view.message.id, approval)
            elif (sending_button and attempts.count <= 1
                    and isinstance(exc, discord.HTTPException) and exc.status in (403, 404)):
                # Only the first sentence applies. The rest names a concealed check's Post it button.
                notice = re.sub(r"(?<=[.。]).*", "", render("ks_not_posted", self.ctx.lang))
            elif sending_button:
                party_repeat.record(self, data, None, approval, uncertain=True)
                notice = render("party_check_channel", self.ctx.lang)
            await _post_failure(interaction, confirmed, notice)
        else:
            party_repeat.record(self, data, response_id or getattr(view.message, "id", None), approval)


__all__ = ["AwardModal", "ReadoutView", "party_command", "readout_text", "LossModal"]
