"""Keeper Console investigator detail, adjustments, sheet changes and conditions.

Views never decide permissions. Each button, select and modal calls
``CampaignService`` with the *clicking* user's ID, so a Keeper who loses
their role while a panel is open is refused on the next click. ``OwnedView``
additionally keeps other users from pressing someone else's panel.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Callable, Dict, Tuple

import discord

from engine.storage.requests import typed
from apps.discord_bot.play.wounds.adjust_post import post_adjustment
from apps.discord_bot.sheet.keeper_sheet_embed import keeper_sheet_embed
from engine.discord import announcer, replies
from engine.discord.controls import bare
from apps.discord_bot.keeper.console_panels import with_waiting, campaigns, show, panel_text
from apps.discord_bot.posts.panels import PANEL_TIMEOUT, Ctx, OwnedView, ConfirmView, btn
from engine.discord.post_views import announce
from apps.discord_bot.posts.questions import QuestionModal
from cocbot.campaigns import questions as store
from engine.rolling.adjust import parse_adjust
from cocbot.campaigns.hits import loss
from cocbot.campaigns.keeper_sheet import change_snapshot, keeper_change
from cocbot.campaigns.questions import absolute_values
from cocbot.campaigns.waiting import keeper_waiting
from cocbot.campaigns.quick_adjust import refuse_if_changed, keeper_adjust
from cocbot.campaigns.sanity_day import day_line
from cocbot.campaigns.sanity_used import tally_line
from cocbot.campaigns.records import RESOURCES, resource_max, resource_value, MP_CEILING
from cocbot.campaigns.roster import RosterEntry
from cocbot.campaigns.service import CampaignService
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.text import limits
from engine.text.i18n import label, localized_names, render
from engine.storage.one_tx import one_tx
from engine.table import audience
from cocbot.ui.keeper_text import change_lines, detail_screen, resource_name
from cocbot.ui.quick_adjust_text import armour_note


def render_detail(ctx: Ctx, campaign_id: int, investigator_id: int, start: int = 0) -> Tuple[discord.Embed, "DetailView"]:
    from apps.discord_bot.sheet.sheet_embed import creation_notes_field
    with campaigns(ctx) as svc:
        entry = svc.entry(ctx.owner_id, campaign_id, investigator_id)
        recent = svc.history(ctx.owner_id, campaign_id, investigator_id, limit=5, recent=True)
        notes = creation_notes_field(svc.conn, entry.investigator, ctx.lang)   # the Keeper's language
        skills = localized_names(svc.conn)                  # a sheet line's skill in the Keeper's language
        # Sanity lost today.
        day = day_line(svc.conn, campaign_id, investigator_id, ctx.lang)
        # Progress towards getting used to each horror.
        used = tally_line(svc.conn, campaign_id, investigator_id, ctx.lang)
        day = f"{day}\n{used}" if used else day
        waiting = keeper_waiting(svc.conn, campaign_id, investigator_id, keeper=ctx.owner_id)
    screen = detail_screen(entry, recent, ctx.lang, notes, skills, day)
    return with_waiting(screen, DetailView(ctx, campaign_id, entry), waiting, start,
                         lambda offset: render_detail(ctx, campaign_id, investigator_id, offset))


# --- generic confirmation ----------------------------------------------------------------

async def ask_confirmation(interaction: discord.Interaction, ctx: Ctx, prompt: str,
                           action: Callable[[], object], back: Callable[[], Tuple[discord.Embed, discord.ui.View]],
                           *, campaign=None, investigator=None, data=None, resources=None,
                           ) -> None:
    """Return the action's success text to the Keeper. Optional post data holds the adjustment
    result and Sanity news for Adjust, or (campaign, public line, ...) for other actions."""

    async def confirm(it: discord.Interaction) -> None:
        try:
            with view.answering(it, "confirm"):
                done = action()
        except CharacterError as e:
            await replies.reply_error(it, e, ctx.db_path)
            return
        done, post = done if isinstance(done, tuple) else (done, None)
        if post is not None and data and "raw" in data:
            result, news = post
            return await post_adjustment(ctx.db_path, it, result, ctx.lang, True, assessed=news,
                                         request=data["request"], refresh=lambda: show(it, ctx, back, content=done))
        await show(it, ctx, back, content=done)
        if post is not None:
            if data and "event" in data:
                text = post[1]
                if not announcer.Receipt().ids:
                    text = panel_text(ctx, "con1d_revert", event=data["event"]) + text
                await announcer.post(it, text, *post[2:], signed=True)
                from apps.discord_bot.play.combat.combat_views import show_revert
                await show_revert(ctx.db_path, data["event"])
            else:
                await announce(it, ctx.db_path, post[0], post[1], ctx.lang, *post[2:])

    async def cancel(it: discord.Interaction) -> None:
        await show(it, ctx, back, content=panel_text(ctx, "kp_cancelled"))

    embed = discord.Embed(description=limits.fit(prompt, 4000, separators=()), color=discord.Color.orange())
    view = ConfirmView(ctx, confirm, cancel)
    if campaign:
        view.confirm_button.label = label("tr3_keeper_confirm", ctx.lang, 80)
    view.ask(ctx.db_path, "console", "opener_keeper" if campaign else "opener", user=ctx.owner_id,
             campaign=campaign, investigator=investigator, channel=getattr(interaction, "channel_id", ctx.channel_id), data=data,
             prompt=prompt, typed=(data["raw"], resources) if resources else None,
             event=data.get("event") if data else None, condition=data.get("condition") if data else None)
    await interaction.response.edit_message(content=None, embed=embed, view=view)


# --- investigator detail -------------------------------------------------------------------

class DetailView(OwnedView):
    def __init__(self, ctx: Ctx, campaign_id: int, entry: RosterEntry):
        super().__init__(ctx)
        self.campaign_id = campaign_id
        self.investigator_id = entry.investigator.id
        self.name = entry.investigator.name
        adjust = btn(ctx, "kp_btn_adjust", discord.ButtonStyle.primary, "❤️", row=0)
        adjust.callback = self._adjust  # type: ignore[assignment]
        add = btn(ctx, "kp_btn_add_condition", emoji="🏷️", row=0)
        add.callback = self._add_condition  # type: ignore[assignment]
        sheet = btn(ctx, "kp_btn_sheet", emoji="📄", row=0)          # the whole sheet, privately
        sheet.callback = self._sheet  # type: ignore[assignment]
        change = btn(ctx, "sw_k_btn_change", emoji="📝", row=0)     # one skill or characteristic
        change.callback = self._change  # type: ignore[assignment]
        self.add_item(adjust)
        self.add_item(add)
        self.add_item(sheet)
        self.add_item(change)
        if entry.conditions:
            self.remove_select = discord.ui.Select(
                placeholder=label("kp_btn_remove_condition", ctx.lang, 150), row=1,
                options=[discord.SelectOption(label=c.shown(ctx.lang)[:100], value=str(c.id))
                         for c in entry.conditions[:25]])
            self.remove_select.callback = self._remove_condition  # type: ignore[assignment]
            self.add_item(self.remove_select)
        for code, emoji, cb in (("kp_btn_history", "📜", self._history), ("kp_btn_refresh", "🔄", self._refresh),
                                ("kp_btn_back", "⬅️", self._back)):
            b = btn(ctx, code, emoji=emoji, row=2)
            b.callback = cb  # type: ignore[assignment]
            self.add_item(b)

    def _detail(self):
        return render_detail(self.ctx, self.campaign_id, self.investigator_id)

    async def _adjust(self, interaction: discord.Interaction) -> None:
        try:
            with campaigns(self.ctx) as svc:
                entry = svc.entry(interaction.user.id, self.campaign_id, self.investigator_id)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        ctx = replace(self.ctx, channel_id=interaction.channel_id)
        await interaction.response.send_modal(AdjustModal(ctx, self.campaign_id, entry))

    async def _sheet(self, interaction: discord.Interaction) -> None:
        try:
            with campaigns(self.ctx) as svc:
                embed = keeper_sheet_embed(svc.conn, interaction.user.id, self.campaign_id, self.investigator_id,
                                           self.ctx.lang)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        from apps.discord_bot.sheet.sheet_pages import SheetPagesView, keeper_loader
        view = SheetPagesView(interaction.user.id, self.ctx.lang, keeper_loader(
            self.ctx.db_path, interaction.user.id, self.campaign_id, self.investigator_id, self.ctx.lang))
        await interaction.response.send_message(panel_text(self.ctx, "ks_sheet_private"), embed=embed, view=view,
                                                ephemeral=True)

    async def _change(self, interaction: discord.Interaction) -> None:
        try:
            with campaigns(self.ctx) as svc:
                svc.entry(interaction.user.id, self.campaign_id, self.investigator_id)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        ctx = replace(self.ctx, channel_id=interaction.channel_id)
        await interaction.response.send_modal(ChangeModal(ctx, self.campaign_id, self.investigator_id, self.name))

    async def _add_condition(self, interaction: discord.Interaction) -> None:
        ctx = replace(self.ctx, channel_id=interaction.channel_id)
        await interaction.response.send_modal(ConditionModal(ctx, self.campaign_id, self.investigator_id, self.name))

    async def _remove_condition(self, interaction: discord.Interaction) -> None:
        await self._confirm_remove(interaction, int(self.remove_select.values[0]))

    async def _confirm_remove(self, interaction, condition_id):
        labels = {o.value: o.label for o in self.remove_select.options}

        def action():
            with campaigns(self.ctx) as svc:
                svc.remove_condition(interaction.user.id, self.campaign_id, condition_id)
            return panel_text(self.ctx, "kp_applied")
        await ask_confirmation(interaction, self.ctx,
                               panel_text(self.ctx, "kp_confirm_remove_condition", label=labels.get(str(condition_id), "?"),
                                 name=self.name), action, self._detail, campaign=self.campaign_id,
                               investigator=self.investigator_id, data=dict(condition=condition_id, guild=self.ctx.guild_id))

    async def _history(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.keeper.console_history import render_history
        await show(interaction, self.ctx, lambda: render_history(self.ctx, self.campaign_id, self.investigator_id))

    async def _refresh(self, interaction: discord.Interaction) -> None:
        await show(interaction, self.ctx, self._detail)

    async def _back(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.keeper.roster_views import render_roster
        await show(interaction, self.ctx, lambda: render_roster(self.ctx, self.campaign_id))


class KeeperModal(QuestionModal):
    def __init__(self, ctx: Ctx, title: str):
        super().__init__(title=title[:45], timeout=PANEL_TIMEOUT)
        self.ctx = ctx

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await replies.admit(interaction, audience.ACTOR, audience.About(actor=self.ctx.owner_id, private=True),
                                   self.ctx.db_path)      # a form is always a private control

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:  # type: ignore[override]
        await replies.reply_error(interaction, error, self.ctx.db_path)


class AdjustModal(KeeperModal):
    """Absolute (`7`) or relative (`+2`, `-3`) values; decreases and 0 go through a confirmation."""

    def __init__(self, ctx: Ctx, campaign_id: int, entry: RosterEntry):
        super().__init__(ctx, render("kp_adjust_title", ctx.lang, name=entry.investigator.name))
        self.campaign_id = campaign_id
        self.investigator_id = entry.investigator.id
        self.name = entry.investigator.name
        inv = entry.investigator
        self.seen = {f: resource_value(inv, f) for f in RESOURCES}
        self.maxima = {f: resource_max(inv, f) for f in RESOURCES}
        self.inputs: Dict[str, discord.ui.TextInput] = {}
        hint = label("kp_adjust_hint", ctx.lang, 100)
        for f in RESOURCES:
            v, m = self.seen[f], resource_max(inv, f)
            title = f"{resource_name(f, ctx.lang)} ({'—' if v is None else v}" + (f"/{m}" if m is not None else "") + ")"
            ti = self.add_text(title[:45], max_length=4, placeholder=hint,
                               description=label("hint_adjust_resource", ctx.lang, 100))
            self.inputs[f] = ti
        self.reason = self.add_text(label("kp_reason", ctx.lang, 45), max_length=200,
                                    placeholder=label("tr3_adjust_public", ctx.lang, 100))

        self.ask(ctx.db_path, "keeper.adjust", "opener_keeper", user=ctx.owner_id, campaign=campaign_id,
                 investigator=self.investigator_id, channel=ctx.channel_id, data=dict(name=self.name, guild=ctx.guild_id,
                 seen=getattr(self, "seen", None)))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.recovery.question_recovery import recover
        with get_conn(self.ctx.db_path) as conn:
            parent = store.get(conn, self.question_id)
        if parent["status"] != "open":
            view, prompt = recover(self.ctx.db_path, interaction.user.id, getattr(interaction, "channel_id", None),
                                   self.ctx.lang, custom=bare(self.custom_id))
            await replies.private(interaction, prompt or panel_text(self.ctx, "con1c_recovered" if view else "fxcc_new_form"),
                                  view)
            return
        with self.forwarding(interaction, "magic", "typed.zero", "typed.resist", "bout", "console"):
            try:
                await self._submit(interaction)
            except CharacterError as e:
                await replies.reply_error(interaction, e, self.ctx.db_path)

    async def _submit(self, interaction):
        actor = interaction.user.id
        reason = self.reason.value or None
        detail = lambda: render_detail(self.ctx, self.campaign_id, self.investigator_id)  # noqa: E731
        try:
            raw = {f: ti.value for f, ti in self.inputs.items()}
            with campaigns(self.ctx) as svc:
                inv = svc.entry(actor, self.campaign_id, self.investigator_id).investigator
                current = {f: resource_value(inv, f) for f in RESOURCES}
                values = parse_adjust(raw, current)
                refuse_if_changed(svc, actor, self.campaign_id, self.investigator_id, absolute_values(raw, self.seen))
                expected = {f: current[f] for f in values}
                losses = self._relative(raw, values, current)
                changes = svc.preview_adjust(actor, self.campaign_id, self.investigator_id, values)
                if "mp" in losses:
                    from apps.discord_bot.keeper.magic_point_shortfall import ask_magic
                    inv = svc.entry(actor, self.campaign_id, self.investigator_id).investigator
                    if await ask_magic(interaction, self.ctx, self.campaign_id, inv, raw, reason,
                                       keeper=True, console=True):
                        return
                zero = svc.zero_hit(actor, self.campaign_id, self.investigator_id, values, losses)
                if not changes and not zero:
                    with self.answering(interaction, "unchanged"):
                        pass
                    await show(interaction, self.ctx, detail, content=panel_text(self.ctx, "adjust_nothing"))
                    return
                from cocbot.campaigns.sanity_bouts import open_bout
                # A loss during a bout needs confirmation.
                bout = open_bout(svc.conn, self.campaign_id, self.investigator_id) if any(
                    c.field == "san" and c.old is not None and c.new < c.old for c in changes) else None
                if "hp" in values:
                    from apps.discord_bot.keeper.adjust_commands import typed_hit
                    inv = svc.entry(actor, self.campaign_id, self.investigator_id).investigator
                    if await typed_hit(self.ctx, interaction, self.campaign_id, inv, raw, reason,
                                        keeper=True, console=True, bout=bout):
                        return
                if bout is not None:
                    await self._ask_bout(interaction, bout, changes, zero, reason, expected)
                    return
                if not any(c.consequential for c in changes) and not zero:
                    with self.answering(interaction, "adjust") as tx:
                        done, news = self._write(tx, raw, reason, expected)
                    await post_adjustment(self.ctx.db_path, interaction, done, self.ctx.lang, True, assessed=news,
                                          request=getattr(interaction, "id", ""), refresh=lambda: show(
                                              interaction, self.ctx, detail, content=panel_text(self.ctx, "kp_applied")))
                    return
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return

        def action():
            with get_conn(self.ctx.db_path) as db:
                with one_tx(db) as tx:
                    done, news = self._write(tx, raw, reason, expected)
            return panel_text(self.ctx, "kp_applied"), (done, news)
        lines = [panel_text(self.ctx, "kp_confirm_changes", name=self.name), *change_lines(changes, self.ctx.lang)]
        if zero:
            lines.append("• " + self._zero_line(zero, self.ctx.lang))
        if reason:
            lines.append(f"_{reason}_")
        if "hp" in losses or any(c.field == "hp" and c.new < c.old for c in changes):
            with get_conn(self.ctx.db_path) as conn:
                note = armour_note(conn, self.investigator_id, self.name, self.ctx.lang)
            if note:
                lines.append(note)
        await ask_confirmation(interaction, self.ctx, "\n".join(lines), action, detail,
                               campaign=self.campaign_id, investigator=self.investigator_id, resources=expected,
                               data=dict(raw=raw, reason=reason, guild=self.ctx.guild_id, request=getattr(interaction, "id", "")))


    async def _ask_bout(self, interaction: discord.Interaction, bout, changes, zero, reason, expected) -> None:
        """Ask about the bout before writing any part of the form."""
        from apps.discord_bot.play.sanity.bout_gate import TypedLoss, ask_typed_bout
        actor = interaction.user.id
        typed = "; ".join([line[2:] for line in change_lines(changes, self.ctx.lang)]
                          + ([self._zero_line(zero, self.ctx.lang)] if zero else []))

        def write(conn, with_san: bool):
            fields = {f: v for f, v in expected.items() if with_san or f != "san"}
            if not fields:
                return None
            return self._write(conn, {f: self.inputs[f].value for f in fields}, reason, fields)

        async def post(it: discord.Interaction, out, said: str) -> None:
            await self.post_bout(it, out, said, interaction.id)
        with campaigns(self.ctx) as svc:
            player = svc.entry(actor, self.campaign_id, self.investigator_id).participant.user_id
        lines = list(zip(changes, change_lines(changes, self.ctx.lang)))
        san = next((line[2:] for c, line in lines if c.field == "san"), "")
        rest = "; ".join([line[2:] for c, line in lines if c.field != "san"]
                         + ([self._zero_line(zero, self.ctx.lang)] if zero else []))
        await ask_typed_bout(interaction, TypedLoss(self.ctx.db_path, self.ctx.lang, self.name, write, post,
                                                    campaign_id=self.campaign_id, investigator_id=self.investigator_id,
                                                    player_id=player, san=san, expected_bout=bout[0],
                                                    details=dict(console=True, actor=actor, request=interaction.id,
                                                        name=self.name, player=player, san=san, reason=reason,
                                                        raw={f:self.inputs[f].value for f in expected}, seen=expected,
                                                        guild=self.ctx.guild_id, channel=self.ctx.channel_id)),
                             self.campaign_id, bout, typed, rest=rest)

    def _relative(self, raw: Dict[str, str], values: Dict[str, int], current) -> Dict[str, int]:
        """A relative input (`-3`, `+2`) stops at 0 or the maximum, as `/keeper adjust`'s does (values is changed in
        place); returns the drop typed per field (for HP, the hit: all of it, where it stopped at 0)."""
        losses: Dict[str, int] = {}
        for f, text in raw.items():
            typed = (text or "").strip().replace(" ", "")
            if not typed or typed[0] not in "+-" or f not in values:
                continue
            if typed[0] == "-":
                losses[f] = loss(current[f], values[f])
            top = self.maxima.get(f)
            if f == "mp":                       # A Keeper can raise MP above the maximum.
                top = MP_CEILING
            values[f] = max(0, values[f] if top is None else min(top, values[f]))
        return losses

    def _zero_line(self, zero: int, lang: str) -> str:
        return render("un_at_zero", lang, field=resource_name("hp", lang), value=0, max=self.maxima.get("hp"),
                      asked=f"-{zero}")

    def _write(self, tx, raw, reason, expected):
        from apps.discord_bot.keeper.adjust_commands import assess_sanity_loss
        actor = self.ctx.owner_id
        result = keeper_adjust(tx, actor, self.campaign_id, self.investigator_id, raw, reason,
                               expected=absolute_values(raw, expected))
        return assess_sanity_loss(tx, actor, result, self.ctx.lang)

    async def post_bout(self, it, written, said, request):
        if written is None:
            return await announcer.post(it, said, signed=True)
        result, news = written
        await post_adjustment(self.ctx.db_path, it, result, self.ctx.lang, True, actor=self.ctx.owner_id,
                              said=said, assessed=news, request=request)


def change_ruling(conn, res, lang):
    """Exceptions and follow-up instructions that belong alongside a change."""
    lines = []
    if res.con_zero:
        lines.append(render("cs_p_dead_said" if res.dead_set else "cs_p_dead_held_said", lang, name=res.name))
    if res.skill_warning:
        lines.append(render("fx17a2_warning", lang, localized_names(conn), why=res.skill_warning))
    if res.key == "cthulhu_mythos" and any(f == "san" and b < a for f, a, b in res.follows):
        lines.append(render("sw_k_kc_san_lowered", lang))
    if res.permanent:
        lines.append(render("fx13k_kc_permanent", lang, name=res.name))
        if CampaignService(conn).channel_rules(res.campaign_id)[1].ruleset == "pulp":
            lines.append(render("fx18z_blaze", lang))
    if res.hardened:
        lines.append(render("b16n_hardened_set", lang, name=res.name))
    if res.kind in ("char", "skill"):
        lines.append(render("sw_k_kc_not_revertible", lang, old=res.old))
    if res.lines:
        lines.append(render("fx13k_kc_follow_hint", lang, what=", ".join(
            f"{resource_name(f, lang)} #{ev}" for f, ev in res.lines)))
    return "\n".join(lines)


class ChangeModal(KeeperModal):
    """The Console's Change sheet: one skill or characteristic, a value or a change, and a reason; posted
    in the campaign's channel as /keeper change posts it."""

    def __init__(self, ctx: Ctx, campaign_id: int, investigator_id: int, name: str):
        super().__init__(ctx, render("sw_k_kc_modal", ctx.lang, name=name))
        self.campaign_id, self.investigator_id, self.name = campaign_id, investigator_id, name
        self.what = self.add_text(label("fx18z_modal", ctx.lang, 45), required=True, max_length=80,
                                  placeholder=label("fx18z_example", ctx.lang, 100))
        self.value = self.add_text(label("fx18z_field", ctx.lang, 45), required=True, max_length=150,
                                   placeholder=label("keeper_change_value_example", ctx.lang, 100),
                                   description=label("hint_change_sheet_value", ctx.lang, 100))
        self.reason = self.add_text(label("kp_reason", ctx.lang, 45), max_length=200,
                                    placeholder=label("tr3_change_public", ctx.lang, 100))

        with campaigns(ctx) as svc:
            self.seen = change_snapshot(svc.conn, svc.entry(ctx.owner_id, campaign_id, investigator_id).investigator)
        self.ask(ctx.db_path, "keeper.change", "opener_keeper", user=ctx.owner_id, campaign=campaign_id,
                 investigator=self.investigator_id, channel=ctx.channel_id, data=dict(name=self.name, guild=ctx.guild_id,
                 seen=self.seen))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            with self.answering(interaction, "change"), campaigns(self.ctx) as svc:
                res = keeper_change(svc.conn, interaction.user.id, self.campaign_id, self.investigator_id,
                                    self.what.value, self.value.value, self.reason.value or None, seen=self.seen)
                post = change_ruling(svc.conn, res, self.ctx.lang)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        await show(interaction, self.ctx, lambda: render_detail(self.ctx, self.campaign_id, self.investigator_id),
                   content=panel_text(self.ctx, "kp_applied"))
        if post:
            await announcer.post(interaction, post, signed=True)


class ConditionModal(KeeperModal):
    def __init__(self, ctx: Ctx, campaign_id: int, investigator_id: int, name: str):
        super().__init__(ctx, render("kp_btn_add_condition", ctx.lang) + f" — {name}")
        self.campaign_id, self.investigator_id, self.name = campaign_id, investigator_id, name
        self.label_input = self.add_text(label("kp_condition_label", ctx.lang, 45), required=True, max_length=40)
        self.reason = self.add_text(label("kp_reason", ctx.lang, 45), max_length=200,
                                    placeholder=label("tr3_condition_public", ctx.lang, 100))

        self.ask(ctx.db_path, "keeper.condition", "opener_keeper", user=ctx.owner_id, campaign=campaign_id,
                 investigator=self.investigator_id, channel=ctx.channel_id, data=dict(name=self.name, guild=ctx.guild_id,
                 seen=getattr(self, "seen", None)))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            with self.answering(interaction, "condition"), campaigns(self.ctx) as svc:
                typed(self.reason.value)
                svc.add_condition(interaction.user.id, self.campaign_id, self.investigator_id,
                                  self.label_input.value, reason=self.reason.value or None)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        await show(interaction, self.ctx, lambda: render_detail(self.ctx, self.campaign_id, self.investigator_id),
                   content=panel_text(self.ctx, "kp_applied"))


__all__ = ["AdjustModal", "ConditionModal", "DetailView", "ask_confirmation", "render_detail", "ChangeModal",
           "change_ruling"]
