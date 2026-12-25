"""The "Rearrange rolls" screen: place the numbers the bot rolled on the characteristics.

Presentation only. What may be rearranged, and the one limit on it, live in
cocbot.mechanics.arrangement; the write is InvestigatorService.arrange_characteristics, which
checks everything again. The arrangement being tried is held by the view and nothing is saved
until Save. Text follows the player's display language (Ctx.lang).
"""
from __future__ import annotations

from typing import Dict, List, Mapping, Optional, Tuple

import discord

from engine.storage import builds
from engine.discord import announcer, confirm, replies
from apps.discord_bot.creation import arrangement_requests as approvals
from apps.discord_bot.posts.panels import Ctx, service, OwnedView
from cocbot.characters import approval
from cocbot.characters.models import STATUS_DRAFT, Investigator
from cocbot.characters.collection import check_current
from engine.errors import CharacterError, InvalidState, StaleScreen
from engine.text.i18n import Msg, decode_msgs, label, localize, render
from cocbot.mechanics import arrangement, generation
from cocbot.mechanics.derived import CHARACTERISTICS
from engine.discord.screen_tags import tag, tag_item


# A preview can outlive the interaction that opened it. Every button updates
# the pressed message, including the two questions. None opens a form.
PREVIEW_TIMEOUT = 30 * 60


def _prompt(preview):
    view = OwnedView(preview.ctx, timeout=preview.timeout)
    view.defer_update = True
    return view


def _core(inv: Investigator) -> Optional[str]:
    return inv.core_characteristic if inv.is_pulp else None


def _numbers(values) -> str:
    return ", ".join(str(v) for v in values)


def named_values(values) -> str:
    return ", ".join(f"{k} {values[k]}" for k in CHARACTERISTICS if k in values)


async def ask_to_leave(interaction, preview, choices, discard):
    """Keep the card and its original revision. Only a deliberate Save can write."""
    lang = preview.ctx.lang
    view = _prompt(preview)
    view.save_button, view.discard_button = confirm.buttons(
        preview.save_button.label, label("creation_discard_values", lang, 80))
    view.save_button.disabled = preview.save_button.disabled
    view.save_button.callback = preview.save_button.callback
    view.discard_button.callback = discard
    view.keep_button = discord.ui.Button(label=label("creation_keep_editing", lang, 80))
    previous = getattr(getattr(interaction, "message", None), "content", None)

    if builds.current.get():
        previous = interaction.extras["delivery"].build.body

    async def keep(it):
        if isinstance(preview, ArrangeView):
            return await show_arrange(it, preview.ctx, preview.inv.id, preview.pending, preview.rev,
                                      first=preview.first)
        await replies.update(it, content=previous, view=preview)

    view.keep_button.callback = keep
    for button in (view.save_button, view.discard_button, view.keep_button):
        view.add_item(button)
    tag(view, "arrange", preview.inv.id, "leave")
    options = {}
    if isinstance(preview, ArrangeView):
        options["embed"], _ = render_arrange(preview.ctx, preview.inv.id, preview.pending, preview.rev,
                                            first=preview.first)
    await replies.update(interaction, content=render("creation_leave_values", lang, values=choices),
                         view=view, **options)


def problem_text(problem: arrangement.Problem, inv: Investigator, rolls: Mapping[str, int],
                 pending: Mapping[str, int], lang: str) -> str:
    core = _core(inv)
    if problem.pool == arrangement.POOL_LOW or not core:
        formula = generation.formulas(inv.ruleset, core)[problem.keys[0]]
        return render("arr_bad_low", lang, keys=", ".join(problem.keys), formula=formula,
                      rolled=_numbers(problem.rolled), now=_numbers(problem.now))
    # Everything below the core dice holds better numbers exactly when the core holds less than it rolled.
    return render("arr_bad_core", lang, core=core, rolled=rolls[core], now=pending[core])


def state_text(inv: Investigator, rolls: Mapping[str, int], pending: Mapping[str, int], lang: str) -> str:
    found = arrangement.problems(rolls, pending, _core(inv))
    if found and pending == inv.characteristics:
        for note in decode_msgs(inv.creation_notes):
            if getattr(note, "code", None) in approval.CODES:
                return localize(note, lang)
    if found:
        return "\n".join([render("arr_invalid", lang), *(problem_text(p, inv, rolls, pending, lang) for p in found)])
    if all(pending[k] == inv.characteristics.get(k) for k in CHARACTERISTICS):
        same = all(pending[k] == rolls[k] for k in CHARACTERISTICS)
        return render("arr_state_rolled" if same else "arr_state_sheet", lang)
    return render("arr_state_ok", lang)


def arrange_embed(inv: Investigator, rolls: Mapping[str, int], pending: Mapping[str, int],
                  lang: str, first: Optional[str] = None) -> discord.Embed:
    core = _core(inv)
    formulas = generation.formulas(inv.ruleset, core)
    dice: List[str] = []
    for key in sorted(CHARACTERISTICS, key=lambda k: arrangement.pool(k, core)):
        text = formulas[key] + (f" ({render('pc_core_tag', lang)})" if key == core else "")
        if text not in dice:
            dice.append(text)
    lines = [render("arr_intro", lang, dice=", ".join(dice)), ""]
    for key in CHARACTERISTICS:
        tag = f" ({render('pc_core_tag', lang)})" if key == core else ""
        moved = render("arr_moved", lang, rolled=rolls[key]) if pending[key] != rolls[key] else ""
        lines.append(f"**{key}** {pending[key]} · {formulas[key]}{tag}{moved}")
    lines += ["", render("arr_incomplete", lang, key=first) if first else state_text(inv, rolls, pending, lang)]
    return discord.Embed(title=render("arr_title", lang, name=inv.name)[:256],
                         description="\n".join(lines)[:4096], color=discord.Color.dark_teal())


class ArrangeView(OwnedView):
    defer_update = True

    def __init__(self, ctx: Ctx, inv: Investigator, rolls: Mapping[str, int], pending: Mapping[str, int],
                 rev: Optional[int] = None, *, first=None, undo=None, request=None):
        super().__init__(ctx, timeout=PREVIEW_TIMEOUT)
        self.inv = inv
        self.rev = inv.rev if rev is None else rev     # the revision the arrangement being tried came from
        self.rolls: Dict[str, int] = dict(rolls)
        self.pending: Dict[str, int] = dict(pending)
        self._saved = None  # None while editing, False after discard, (revision, receipt) after save
        self.first = first
        lang = ctx.lang
        core = _core(inv)
        formulas = generation.formulas(inv.ruleset, core)
        options = []
        for key in CHARACTERISTICS:
            if key == first:
                continue
            description = formulas[key]
            if self.pending[key] != self.rolls[key]:
                description = label("arr_opt_moved", lang, 100, formula=formulas[key], rolled=self.rolls[key])
            options.append(discord.SelectOption(label=f"{key} — {self.pending[key]}"[:100], value=key,
                                                description=description[:100]))
        hint = label("arr_second", lang, 150, key=first) if first else label("arr_pick_ph", lang, 150)
        self.pick = discord.ui.Select(placeholder=hint, min_values=1, max_values=1 if first else 2,
                                      options=options, row=0)
        self.pick.callback = self._on_pick  # type: ignore[assignment]
        self.add_item(self.pick)

        on_sheet = all(self.pending[k] == inv.characteristics.get(k) for k in CHARACTERISTICS)
        self.dirty = bool(first) or not on_sheet
        as_rolled = all(self.pending[k] == self.rolls[k] for k in CHARACTERISTICS)
        allowed = not arrangement.problems(self.rolls, self.pending, core)
        self.save_button = discord.ui.Button(label=label("arr_btn_save", lang, 80), emoji="💾", row=1,
                                             style=discord.ButtonStyle.success,
                                             disabled=bool(first) or on_sheet or not allowed)
        self.save_button.callback = self._save  # type: ignore[assignment]
        self.reset_button = discord.ui.Button(label=label("arr_btn_reset", lang, 80), emoji="🎲", row=1,
                                              style=discord.ButtonStyle.secondary, disabled=as_rolled or bool(first))
        self.reset_button.callback = self._reset  # type: ignore[assignment]
        self.back_button = discord.ui.Button(label=label("arr_btn_back", lang, 80), emoji="📄", row=1,
                                             style=discord.ButtonStyle.secondary)
        self.back_button.callback = self._back  # type: ignore[assignment]
        self.cancel_button = discord.ui.Button(label=label("arr_cancel_pick", lang, 80), row=1, disabled=not first)
        self.cancel_button.callback = self._cancel_pick
        self.undo_button = discord.ui.Button(label=label("arr_undo_reset", lang, 80), row=1, disabled=not undo)
        if undo:
            self.undo_button.callback = undo._cancel_pick
            # The pre-reset preview lives only on the previous view.
            tag_item(self.undo_button, "arrange", inv.id, "undo", ctx=ctx)
        for b in (self.save_button, self.reset_button, self.back_button, self.cancel_button, self.undo_button):
            self.add_item(b)
        self.request = request
        inactive = bool(first) or allowed or on_sheet
        self.revert_button = discord.ui.Button(label=label("arr_revert", lang, 80), row=2, disabled=inactive)
        self.revert_button.callback = self._revert
        action = "arr_ask" if inv.creation_campaign_id else "arr_self"
        waiting = request is not None and request.status == "open"
        self.approval_button = discord.ui.Button(label=label(action, lang, 80), row=2,
                                                 disabled=inactive or waiting, style=discord.ButtonStyle.primary)
        self.approval_button.callback = self._approval
        self.add_item(self.revert_button)
        self.add_item(self.approval_button)
        if waiting:
            self.withdraw_button = discord.ui.Button(label=label("arr_withdraw", lang, 80), row=2)
            tag_item(self.withdraw_button, "arrange", inv.id, f"w{request.key}", ctx=ctx)
            self.withdraw_button.callback = self._withdraw
            self.add_item(self.withdraw_button)
        values = "".join(f"{self.pending[k]:02d}" for k in CHARACTERISTICS)
        self.detail = "" if first else f"{self.rev}.{values}"
        tag(self, "arrange", inv.id, self.detail)

    async def interaction_check(self, interaction):
        if not await super().interaction_check(interaction):
            return False
        return await self.check_build(interaction)

    async def check_build(self, interaction):
        """A refusal ends the pending request without changing the character revision."""
        if replies.on_private_screen(interaction):
            await replies.defer_private(interaction)
        key = self.request.key if self.request and self.request.status == "open" else None
        if notice := await approvals.close_changed(interaction, self.ctx, self.inv.id, key):
            await show_arrange(interaction, self.ctx, self.inv.id, notice=notice)
            return False
        return True

    async def _revert(self, it):
        await show_arrange(it, self.ctx, self.inv.id, notice=render("arr_reverted", self.ctx.lang))

    async def _approval(self, it):
        lang = self.ctx.lang
        if self.inv.creation_campaign_id:
            await replies.defer_private(it)
            problems = arrangement.problems(self.rolls, self.pending, _core(self.inv))
            reason = "\n".join(problem_text(p, self.inv, self.rolls, self.pending, lang) for p in problems)
            try:
                await approvals.request(it, self, reason)
            except (LookupError, announcer.DestinationChanged, discord.DiscordException, OSError):
                return await replies.private(it, render("arr_unposted", lang))
            except CharacterError as exc:
                return await replies.reply_error(it, exc, self.ctx.db_path)
            return await show_arrange(it, self.ctx, self.inv.id, self.pending, self.rev)
        view = _prompt(self)
        view.confirm_button, view.cancel_button = confirm.buttons(
            label("arr_approve", lang, 80), label("arr_cancel", lang, 80))
        view.confirm_button.callback = self._self_approve
        view.cancel_button.callback = self._cancel_pick
        view.add_item(view.confirm_button)
        view.add_item(view.cancel_button)
        tag(view, "arrange", self.inv.id, self.detail)
        await replies.update(it, content=render("arr_confirm", lang), view=view)

    async def _self_approve(self, it):
        await replies.defer_private(it)
        try:
            with service(self.ctx) as svc:
                svc.approve_arrangement(self.ctx.owner_id, self.inv.id, self.pending, revision=self.rev,
                                        record=self.inv.char_rolls, campaign=None,
                                        approver=builds.owner(it.user.id, self.inv.id))
        except StaleScreen:
            return await stale_arrangement(it, self.ctx, self.inv.id, self.pending, self.rolls)
        except CharacterError as exc:
            return await replies.reply_error(it, exc, self.ctx.db_path)
        notice = localize(approval.self_approval(self.inv), self.ctx.lang)
        await show_arrange(it, self.ctx, self.inv.id, notice=notice)

    async def _withdraw(self, it):
        await replies.defer_private(it)
        try:
            notice = await approvals.withdraw(it, self.ctx, self.inv.id, self.request.key)
        except CharacterError as exc:
            return await replies.reply_error(it, exc, self.ctx.db_path)
        await show_arrange(it, self.ctx, self.inv.id, notice=notice)

    async def _on_pick(self, interaction: discord.Interaction) -> None:
        picks = ([self.first] if self.first else []) + self.pick.values
        if len(picks) == 1:
            await show_arrange(interaction, self.ctx, self.inv.id, self.pending, self.rev, first=picks[0])
            return
        a, b = picks
        pending = dict(self.pending)
        pending[a], pending[b] = pending[b], pending[a]
        await show_arrange(interaction, self.ctx, self.inv.id, pending, self.rev)

    async def _cancel_pick(self, interaction: discord.Interaction) -> None:
        await show_arrange(interaction, self.ctx, self.inv.id, self.pending, self.rev)

    async def _reset(self, interaction: discord.Interaction) -> None:
        await show_arrange(interaction, self.ctx, self.inv.id, self.rolls, self.rev, undo=self)

    async def _back(self, interaction: discord.Interaction) -> None:
        if self.dirty:
            choices = named_values({k: v for k, v in self.pending.items() if v != self.inv.characteristics[k]})
            if self.first:
                choices += "\n" + render("arr_incomplete", self.ctx.lang, key=self.first)
            return await ask_to_leave(interaction, self, choices, self._discard)
        await self._discard(interaction)

    async def _discard(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.sheet.editor import refresh_panel
        if notice := await approvals.close_changed(interaction, self.ctx, self.inv.id):
            return await show_arrange(interaction, self.ctx, self.inv.id, notice=notice)
        if self._saved:
            return await replies.private(interaction, self._saved[1])
        self._saved = False
        notice = render("creation_discarded", self.ctx.lang) if self.dirty else None
        await refresh_panel(interaction, self.ctx, self.inv.id, content=notice)

    async def _save(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.sheet.editor import refresh_panel
        if notice := await approvals.close_changed(interaction, self.ctx, self.inv.id):
            return await show_arrange(interaction, self.ctx, self.inv.id, notice=notice)
        if self.first:
            return await replies.private(interaction, render("arr_incomplete", self.ctx.lang, key=self.first))
        await replies.defer_private(interaction)
        if self._saved is False:
            return await replies.private(interaction, render("arr_discarded", self.ctx.lang))
        try:
            with service(self.ctx) as svc:
                before = svc.get(self.ctx.owner_id, self.inv.id, include_archived=False)
                if before.characteristics == self.pending:
                    after = before
                else:
                    check_current(svc.conn, self.inv.id, self.rev)
                    after = svc.arrange_characteristics(self.ctx.owner_id, self.inv.id, self.pending, expect_rev=self.rev)
        except StaleScreen:
            return await stale_arrangement(interaction, self.ctx, self.inv.id, self.pending, self.rolls)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        changed = [f"{k} {before.characteristics[k]} → {after.characteristics[k]}" for k in CHARACTERISTICS
                   if before.characteristics[k] != after.characteristics[k]]
        if changed:
            content = render("arr_done", self.ctx.lang, list=", ".join(changed))
        elif self._saved and self._saved[0] == after.rev:
            # A second press on this very preview, including a lost first reply.
            content = self._saved[1]
        else:
            content = render("arr_already_saved", self.ctx.lang)
        self._saved = after.rev, content
        closed = await approvals.close_changed(interaction, self.ctx, after.id)
        await refresh_panel(interaction, self.ctx, after.id, content=content + ("\n" + closed if closed else ""))


async def stale_arrangement(interaction, ctx, iid, pending, rolls=None):
    """Keep the attempted values alongside the current sheet, even when the dice are gone."""
    from apps.discord_bot.sheet.editor import render_panel
    content = render("screen_stale", ctx.lang) + "\n" + render("creation_unsaved_values", ctx.lang)
    content += "\n" + named_values(pending)
    try:
        embed, view = render_arrange(ctx, iid)
    except CharacterError:
        embed, view = render_panel(ctx, iid)
    else:
        if pending == view.pending:
            content = render("arr_already_saved", ctx.lang)
        elif rolls == view.rolls:
            async def review(it):
                await show_arrange(it, ctx, iid, pending, view.rev,
                                   compare=named_values(view.pending))

            view.review_button = discord.ui.Button(label=label("creation_review_values", ctx.lang, 80), row=2)
            view.review_button.callback = review
            view.add_item(view.review_button)
            tag(view, "arrange", iid)
    await replies.edit_private(interaction, content, view, embed=embed, fallback=True)


def render_arrange(ctx: Ctx, investigator_id: int, pending: Optional[Mapping[str, int]] = None,
                   rev: Optional[int] = None, *, first=None, undo=None) -> Tuple[discord.Embed, "ArrangeView"]:
    """The screen. ``pending`` is the arrangement being tried, and ``rev`` the revision it came from (the screen
    it was tried on): the screen sends that revision, so a save after a change elsewhere is refused. It is
    dropped for the sheet's own values (and the revision just read) when it no longer holds the rolled numbers
    (the sheet changed meanwhile). Raises the refusals."""
    with service(ctx) as svc:
        inv = svc.get(ctx.owner_id, investigator_id, include_archived=False)
        request = approvals.on_card(svc.conn, inv)
    if inv.status != STATUS_DRAFT:
        raise InvalidState(Msg("arr_draft_only"))
    rolls = arrangement.live_rolls(inv)
    if rolls is None:
        raise InvalidState(Msg("arr_no_rolls"))
    current = {k: int(inv.characteristics[k]) for k in CHARACTERISTICS}  # type: ignore[arg-type]
    trying, origin = current, None
    if pending is not None and set(pending) == set(CHARACTERISTICS) and arrangement.same_values(rolls, pending):
        trying, origin = {k: int(pending[k]) for k in CHARACTERISTICS}, rev
    embed = arrange_embed(inv, rolls, trying, ctx.lang, first)
    if request and (request.answer != "approve" or first or trying != current):
        text = approvals.result(request, ctx.lang)
        if request.status == "open" or request.answer == "approve":
            text += "\n" + named_values(request.snapshot["values"])
        embed.description += "\n\n" + text
    return embed, ArrangeView(ctx, inv, rolls, trying, origin, first=first, undo=undo, request=request)


async def show_arrange(interaction: discord.Interaction, ctx: Ctx, investigator_id: int,
                       pending: Optional[Mapping[str, int]] = None, rev: Optional[int] = None, *,
                       first=None, undo=None, compare=None, notice=None) -> None:
    """Open or redraw the screen (render_arrange)."""
    closed = None if notice else await approvals.close_changed(interaction, ctx, investigator_id)
    if closed:
        notice, pending, first, undo = closed, None, None, None
    try:
        embed, view = render_arrange(ctx, investigator_id, pending, rev, first=first, undo=undo)
        if undo and view.inv.rev != rev:
            return await stale_arrangement(interaction, ctx, investigator_id, undo.pending, undo.rolls)
        if pending is not None and (view.pending != pending or compare and view.inv.rev != rev):
            return await stale_arrangement(interaction, ctx, investigator_id, pending)
    except CharacterError as e:
        if notice:
            return await replies.edit_private(interaction, notice, None, clear_embed=True, fallback=True)
        if undo and isinstance(e, InvalidState):
            # A typed edit can remove the dice, so there is no new arrangement to show.
            reason = replies.error_text(e, ctx.lang, ctx.db_path)
            return await replies.private(interaction, "\n".join(
                (reason, render("creation_unsaved_values", ctx.lang), named_values(undo.pending))))
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    content = render("arr_reset", ctx.lang) if undo else None
    if compare:
        content = render("creation_review_warning", ctx.lang, values=compare)
    if notice and notice in embed.description:
        notice = None
    await replies.edit_private(interaction, notice or content, view, embed=embed, fallback=True)


__all__ = ["ArrangeView", "arrange_embed", "render_arrange", "show_arrange", "state_text"]
