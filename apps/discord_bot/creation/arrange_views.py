"""The "Rearrange rolls" screen: place the numbers the bot rolled on the characteristics.

Presentation only. What may be rearranged, and the one limit on it, live in
cocbot.mechanics.arrangement; the write is InvestigatorService.arrange_characteristics, which
checks everything again. The arrangement being tried is held by the view and nothing is saved
until Save. Text follows the player's display language (Ctx.lang).
"""
from __future__ import annotations

from typing import Dict, List, Mapping, Optional, Tuple

import discord

from apps.discord_bot.posts import replies
from apps.discord_bot.posts.panels import Ctx, service, OwnedView
from cocbot.characters.models import STATUS_DRAFT, Investigator
from cocbot.characters.service import CharacterError, InvalidState, check_current
from cocbot.i18n import Msg, label, render
from cocbot.mechanics import arrangement, generation
from cocbot.mechanics.derived import CHARACTERISTICS
from apps.discord_bot.posts.screen_tags import tag


def can_arrange(inv: Investigator) -> bool:
    """Whether the sheet offers the screen: a draft still holding the numbers the bot rolled."""
    return inv.status == STATUS_DRAFT and arrangement.live_rolls(inv) is not None


def _core(inv: Investigator) -> Optional[str]:
    return inv.core_characteristic if inv.is_pulp else None


def _numbers(values) -> str:
    return ", ".join(str(v) for v in values)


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
    if found:
        return "\n".join(problem_text(p, inv, rolls, pending, lang) for p in found)
    if all(pending[k] == inv.characteristics.get(k) for k in CHARACTERISTICS):
        same = all(pending[k] == rolls[k] for k in CHARACTERISTICS)
        return render("arr_state_rolled" if same else "arr_state_sheet", lang)
    return render("arr_state_ok", lang)


def arrange_embed(inv: Investigator, rolls: Mapping[str, int], pending: Mapping[str, int],
                  lang: str) -> discord.Embed:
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
    lines += ["", state_text(inv, rolls, pending, lang)]
    return discord.Embed(title=render("arr_title", lang, name=inv.name)[:256],
                         description="\n".join(lines)[:4096], color=discord.Color.dark_teal())


class ArrangeView(OwnedView):
    def __init__(self, ctx: Ctx, inv: Investigator, rolls: Mapping[str, int], pending: Mapping[str, int],
                 rev: Optional[int] = None):
        super().__init__(ctx)
        self.inv = inv
        self.rev = inv.rev if rev is None else rev     # the revision the arrangement being tried came from
        self.rolls: Dict[str, int] = dict(rolls)
        self.pending: Dict[str, int] = dict(pending)
        lang = ctx.lang
        core = _core(inv)
        formulas = generation.formulas(inv.ruleset, core)
        options = []
        for key in CHARACTERISTICS:
            description = formulas[key]
            if self.pending[key] != self.rolls[key]:
                description = label("arr_opt_moved", lang, 100, formula=formulas[key], rolled=self.rolls[key])
            options.append(discord.SelectOption(label=f"{key} — {self.pending[key]}"[:100], value=key,
                                                description=description[:100]))
        self.pick = discord.ui.Select(placeholder=label("arr_pick_ph", lang, 150), min_values=2, max_values=2,
                                      options=options, row=0)
        self.pick.callback = self._on_pick  # type: ignore[assignment]
        self.add_item(self.pick)

        on_sheet = all(self.pending[k] == inv.characteristics.get(k) for k in CHARACTERISTICS)
        as_rolled = all(self.pending[k] == self.rolls[k] for k in CHARACTERISTICS)
        allowed = not arrangement.problems(self.rolls, self.pending, core)
        self.save_button = discord.ui.Button(label=label("arr_btn_save", lang, 80), emoji="💾", row=1,
                                             style=discord.ButtonStyle.success, disabled=on_sheet or not allowed)
        self.save_button.callback = self._save  # type: ignore[assignment]
        self.reset_button = discord.ui.Button(label=label("arr_btn_reset", lang, 80), emoji="🎲", row=1,
                                              style=discord.ButtonStyle.secondary, disabled=as_rolled)
        self.reset_button.callback = self._reset  # type: ignore[assignment]
        self.back_button = discord.ui.Button(label=label("arr_btn_back", lang, 80), emoji="📄", row=1,
                                             style=discord.ButtonStyle.secondary)
        self.back_button.callback = self._back  # type: ignore[assignment]
        for b in (self.save_button, self.reset_button, self.back_button):
            self.add_item(b)
        values = "".join(f"{self.pending[k]:02d}" for k in CHARACTERISTICS)
        tag(self, "arrange", inv.id, f"{self.rev}.{values}")

    async def _on_pick(self, interaction: discord.Interaction) -> None:
        a, b = self.pick.values[0], self.pick.values[1]
        pending = dict(self.pending)
        pending[a], pending[b] = pending[b], pending[a]
        await show_arrange(interaction, self.ctx, self.inv.id, pending, self.rev)

    async def _reset(self, interaction: discord.Interaction) -> None:
        await show_arrange(interaction, self.ctx, self.inv.id, self.rolls, self.rev)

    async def _back(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.sheet.editor_views import refresh_panel
        await refresh_panel(interaction, self.ctx, self.inv.id)

    async def _save(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.sheet.editor_views import refresh_panel
        try:
            with service(self.ctx) as svc:
                check_current(svc.conn, self.inv.id, self.rev)      # out of date first
                before = svc.get(self.ctx.owner_id, self.inv.id, include_archived=False)
                after = svc.arrange_characteristics(self.ctx.owner_id, self.inv.id, self.pending, expect_rev=self.rev)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        changed = [f"{k} {before.characteristics[k]} → {after.characteristics[k]}" for k in CHARACTERISTICS
                   if before.characteristics[k] != after.characteristics[k]]
        content = render("arr_done", self.ctx.lang, list=", ".join(changed)) if changed else None
        await refresh_panel(interaction, self.ctx, after.id, content=content)

    def redraw(self) -> Tuple[discord.Embed, "ArrangeView"]:
        return render_arrange(self.ctx, self.inv.id)      # the sheet's values as they are now: nothing pending


def render_arrange(ctx: Ctx, investigator_id: int, pending: Optional[Mapping[str, int]] = None,
                   rev: Optional[int] = None) -> Tuple[discord.Embed, "ArrangeView"]:
    """The screen. ``pending`` is the arrangement being tried, and ``rev`` the revision it came from (the screen
    it was tried on): the screen sends that revision, so a save after a change elsewhere is refused. It is
    dropped for the sheet's own values (and the revision just read) when it no longer holds the rolled numbers
    (the sheet changed meanwhile). Raises the refusals."""
    with service(ctx) as svc:
        inv = svc.get(ctx.owner_id, investigator_id, include_archived=False)
    if inv.status != STATUS_DRAFT:
        raise InvalidState(Msg("arr_draft_only"))
    rolls = arrangement.live_rolls(inv)
    if rolls is None:
        raise InvalidState(Msg("arr_no_rolls"))
    current = {k: int(inv.characteristics[k]) for k in CHARACTERISTICS}  # type: ignore[arg-type]
    trying, origin = current, None
    if pending is not None and set(pending) == set(CHARACTERISTICS) and arrangement.same_values(rolls, pending):
        trying, origin = {k: int(pending[k]) for k in CHARACTERISTICS}, rev
    return arrange_embed(inv, rolls, trying, ctx.lang), ArrangeView(ctx, inv, rolls, trying, origin)


async def show_arrange(interaction: discord.Interaction, ctx: Ctx, investigator_id: int,
                       pending: Optional[Mapping[str, int]] = None, rev: Optional[int] = None) -> None:
    """Open or redraw the screen (render_arrange)."""
    try:
        embed, view = render_arrange(ctx, investigator_id, pending, rev)
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    await interaction.response.edit_message(content=None, embed=embed, view=view)


__all__ = ["ArrangeView", "arrange_embed", "can_arrange", "render_arrange", "show_arrange", "state_text"]
