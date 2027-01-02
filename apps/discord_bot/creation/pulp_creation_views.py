"""Navigation and controls for Pulp creation steps, options and ruleset changes.

Both rolls use make_rng here. The archetype and options controls share the
handoff to the sheet editor. See pulp_steps and pulp_options for the screens
and points_views for allocation."""
from __future__ import annotations

from apps.discord_bot.creation.characteristic_views import RollingStep

import random
from typing import List, Optional, Sequence, Tuple

import discord

from apps.discord_bot.creation.creation_display import each, joined, page_buttons
from apps.discord_bot.creation.creation_views import StepView, render_step
from apps.discord_bot.creation.pulp_options import (
    cleared_text, render_options, render_ruleset, rules_name, show_ruleset,
)
from apps.discord_bot.creation.pulp_steps import _talent_names, archetype_step, talents_number, talents_step
from engine.storage import builds
from engine.discord import confirm, replies, step_layout, step_ticks, tick_menu
from engine.discord.step_place import Place
from engine.storage.one_tx import one_tx
from engine.table import contracts, steps, ticks
from engine.text import limits
from apps.discord_bot.posts.panels import ConfirmView, Ctx, OwnedView, service

from cocbot.characters.models import Investigator, STATUS_DRAFT
from cocbot.campaigns.creation import creation_rules, join_warning
from cocbot.characters.collection import check_current
from engine.errors import CharacterError, InvalidState, StaleScreen
from engine.storage.connection import get_conn
from engine.text.i18n import Msg, label, localize, render
from cocbot.db.repo_skill_defs import skill_names
from cocbot.mechanics import generation
from cocbot.pulp import data as pulp_data, rules as pulp_rules
from cocbot.pulp.service import PulpService
from cocbot.pulp.talents import random_talents
from cocbot.rulesets import PULP
from cocbot.sheet.editor import switch_terms
from engine.text.post_text import data_lang

def make_rng() -> random.Random:
    """Dice for "Roll randomly" and "Re-roll the core characteristic" (tests replace this)."""
    return random.Random()


class ArchetypeStepView(RollingStep):
    roll_step = "archetype"

    def __init__(self, ctx: Ctx, investigator_id: int, preview: Optional[pulp_data.Archetype],
                 current: Optional[pulp_data.Archetype], core: Optional[str], missing: bool, reroll: bool,
                 core_value: Optional[int], previous_core: Optional[str] = None, page: Optional[int] = None):
        super().__init__(ctx, investigator_id, "archetype")
        lang = ctx.lang
        self.preview = preview
        self.previous_core = previous_core
        self.unfinished = not (current and core) or bool(preview or reroll)
        self.core = core                  # the core the Keep button names
        shown_key = preview.key if preview else (current.key if current else None)
        every = list(pulp_data.archetypes().values())
        windows = limits.pages(every, limits.OPTIONS)
        if page is None:                  # the page of the archetype shown
            page = limits.page_of(windows, next((a for a in every if a.key == shown_key), None))
        self.arch_page = page = min(max(0, page), len(windows) - 1)
        options = [discord.SelectOption(
            label=limits.fit(a.name, limits.OPTION_TEXT, separators=()), value=a.key, default=a.key == shown_key,
            description=label("pc_arch_option_desc", lang, limits.OPTION_TEXT, core=joined("pc_or", a.core)))
            for a in windows[page]]       # each language once
        suffix = render("picker_page_suffix", lang, p=page + 1, pages=len(windows)) if len(windows) > 1 else ""
        self.arch_select = discord.ui.Select(placeholder=label("pc_arch_ph", lang, limits.PLACEHOLDER - len(suffix))
                                             + suffix, row=0, options=options)
        self.arch_select.callback = self._on_pick  # type: ignore[assignment]
        self.add_item(self.arch_select)
        page_buttons(self, lang, page, len(windows), self._to_page)
        self.core_buttons: List[discord.ui.Button] = []
        if preview is not None:
            for c in preview.core:
                text = (label("pc_btn_take_arch", lang, 80, name=preview.name, core=c) if len(preview.core) == 1
                        else label("pc_btn_core", lang, 80, name=preview.name, core=c))
                b = discord.ui.Button(label=text, row=1, style=discord.ButtonStyle.secondary)
                b.callback = self._take(preview.key, c)  # type: ignore[assignment]
                self.kinds[b] = "commit"
                self.core_buttons.append(b)
                self.add_item(b)
            return
        if reroll and core:
            text = (label("pc_btn_reroll_core_old", lang, 80, core=core, old=previous_core) if previous_core
                    else label("pc_btn_reroll_core", lang, 80, core=core))
            self.reroll_button, self.keep_button = confirm.buttons(
                text, label("pc_btn_keep_core", lang, 80, core=core, value=core_value), emoji="🎲", row=2, kind="discard")
            self.kinds[self.reroll_button] = "discard"
            self.kinds[self.keep_button] = "commit"
            self.reroll_button.callback = self._reroll
            self.keep_button.callback = self._keep
            self.add_item(self.reroll_button)
            self.add_item(self.keep_button)
        elif current is not None and core:
            if missing:
                b = discord.ui.Button(label=label("pc_btn_roll_now", lang, 80), emoji="🎲", row=2,
                                      style=discord.ButtonStyle.secondary)
                b.callback = self._roll  # type: ignore[assignment]
                self.forward(b, missing)
                self.roll_button = b
                self.add_item(b)
            else:
                b = discord.ui.Button(label=label("pc_btn_next_talents", lang, 80), emoji="▶️", row=2,
                                      style=discord.ButtonStyle.secondary)
                b.callback = self._goto("talents")  # type: ignore[assignment]
                self.onward(b)
                self.next_button = b
                self.add_item(b)

    async def _on_pick(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "archetype", preview=self.arch_select.values[0])

    def redraw(self):
        # A stale Take can show the same card against today's draft. The player still chooses the core.
        if self.preview:
            return render_step(self.ctx, self.investigator_id, "archetype", preview=self.preview.key)
        return super().redraw()

    def _to_page(self, page: int):
        """Another page of the menu, and nothing else: the choice, the re-roll it offers and its revision stay."""
        async def cb(interaction: discord.Interaction) -> None:
            state = dict(getattr(self, "drawn", ("archetype", {}))[1])
            await self.show(interaction, "archetype", **{**state, "page": page})
        return cb

    def _take(self, key: str, core: str):
        async def cb(interaction: discord.Interaction) -> None:
            await self.take(interaction, key, core)
        return cb

    async def take(self, interaction: discord.Interaction, key: str, core: str) -> None:
        await replies.defer_private(interaction)
        lang = self.ctx.lang
        try:
            with get_conn(self.ctx.db_path) as conn:
                names = skill_names(conn, lang)          # before: the change may remove a definition
                result = PulpService(conn).set_archetype(self.ctx.owner_id, self.investigator_id, key, core,
                                                         expect_rev=self.rev)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        arch = pulp_data.archetype(result.archetype_key)
        content = render("pc_arch_saved", lang, name=arch.name if arch else key, core=result.core)
        if result.dropped:
            content += "\n" + render("pc_arch_dropped", lang,
                                     list=", ".join(f"{names.get(k, k)} {v}" for k, v in result.dropped))
        # the service says whether the core value present is a core roll, and what a re-roll would roll.
        reroll = tuple(result.core_reroll) if (result.core_unrolled or result.core_reroll) else ()
        await self.show(interaction, "archetype", content=limits.fit(content, limits.MESSAGE), saved=True, reroll=reroll,
                        previous_core=result.previous_core, rev=None)    # notes of the write just made

    async def _reroll(self, interaction: discord.Interaction) -> None:
        """Re-roll just the core characteristic on the core dice, and the old core on its standard dice
        when the core moved (InvestigatorService.reroll_core)."""
        await replies.defer_private(interaction)
        lang = self.ctx.lang
        try:
            with service(self.ctx) as svc:
                check_current(svc.conn, self.investigator_id, self.rev)    # out of date first
                before = svc.get(self.ctx.owner_id, self.investigator_id, include_archived=False)
                after = svc.reroll_core(self.ctx.owner_id, self.investigator_id, rng=make_rng(),
                                        previous_core=self.previous_core, expect_rev=self.rev)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        core = after.core_characteristic
        lines = [render("pc_rerolled_core", lang, core=core, formula=generation.CORE_FORMULA,
                        old=_dash(before.characteristics.get(core)), new=after.characteristics.get(core))]
        old = self.previous_core
        if old and old != core and before.characteristics.get(old) != after.characteristics.get(old):
            lines.append(render("pc_rerolled_old", lang, core=old, formula=generation.formulas(after.ruleset)[old],
                                old=_dash(before.characteristics.get(old)), new=after.characteristics.get(old)))
        await self.show(interaction, "characteristics", content="\n".join(lines), saved=True)

    async def _keep(self, interaction: discord.Interaction) -> None:
        """Keep the core characteristic's present value (InvestigatorService.keep_core). The service
        is told which characteristic this button named and refuses if the core has moved since."""
        await replies.defer_private(interaction)
        try:
            with service(self.ctx) as svc:
                inv = svc.keep_core(self.ctx.owner_id, self.investigator_id, core=self.core or "",
                                    expect_rev=self.rev)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        core = inv.core_characteristic
        await self.show(interaction, "characteristics", saved=True, content=render("pc_core_kept", self.ctx.lang, core=core,
                                                                value=inv.characteristics.get(core)))

def _dash(value: Optional[int]) -> str:
    return "—" if value is None else str(value)


# --- step: talents (docs/PULP.md 1.8, 1.9) -------------------------------------------------------

def _tables() -> List[Tuple[str, int]]:
    """(table key, its 1D4 roll), in the order of the 1D4."""
    return [(key, d4) for d4, key in sorted(pulp_rules.talent_table_order().items())]


def talent_panel(chosen, n, lang):
    categories = tuple((key, label("pc_tal_ph", lang, 150, table=each(f"pc_table_{key}"))) for key, _ in _tables())
    talents = sorted(pulp_data.talents().values(), key=lambda t: t.roll)
    entries = tuple(contracts.Entry(t.key, t.name, limits.fit(t.summary, limits.OPTION_TEXT, separators=()), t.table)
                    for t in talents)
    return steps.Panel((steps.Control("talents", Msg("pc_nav_talents"), choices=entries, categories=categories,
                                      many=ticks.Many(n, ticked=tuple(chosen), exact=True)),))


class TalentsStepView(step_layout.StepItems, StepView):
    def __init__(self, ctx: Ctx, investigator_id: int, chosen: List[str], n: int, held: Sequence[str] = (),
                 window=0, revision=0, ticks=()):
        self._pending = []
        super().__init__(ctx, investigator_id, "talents")
        lang = ctx.lang
        self.chosen, self.n, self.held = list(chosen), n, tuple(held)
        self.window = window
        panel = talent_panel(chosen, n, lang)
        group, = panel.controls
        at = Place(investigator_id, revision, "talents", window=window)
        self.place = at
        self.selection = step_ticks.Selection(None, at, panel, lang, group.label, *ticks,
                                              judge=steps.count_only, show_names=False, pending_removal="pc_tal_pending")
        menus = self.selection.menus(self, group, str(group.label), self.retick)
        self.table_selects = dict(zip((k for k, _ in group.categories), menus, strict=True))
        self.take_button = self.selection.button(self, panel, lang, self.take, row=3)
        self.open = max(0, n - len(self.selection.values["talents"]))
        rnd = discord.ui.Button(label=label("pc_btn_random_open", lang, 80, n=self.open), emoji="🎲", row=3,
                                style=discord.ButtonStyle.secondary, disabled=self.open == 0)
        rnd.callback = self._random
        self.random_button = rnd
        self.selection.handled.add(rnd)
        self.add_item(rnd)
        if ctx.fixing is None:
            self.next_button, = step_layout.jumps(self, "talents", [
                ("occupation", label("pc_btn_next_occupation", lang, 80), self._goto("occupation"), "▶️")
            ], row=3)
            self.onward(self.next_button)
        from apps.discord_bot.creation.pulp_talent_choice import choosable
        self.choices_button = None
        if choosable(self.held):
            ch = discord.ui.Button(label=label("hc_btn_choices", lang, 80), emoji="📝", row=3,
                                   style=discord.ButtonStyle.secondary, disabled=self.selection.dirty)
            ch.callback = self._choices
            self.choices_button = ch
            self.add_item(ch)

    def navigation(self, r, step, order):
        super().navigation(r, step, order)

        def turn(title, at, key, disabled, row):
            async def move(it):
                await self.show(it, step, window=at.window, ticks=(self.selection.drafts,))
            button = discord.ui.Button(label=title, disabled=disabled, row=row, style=discord.ButtonStyle.secondary)
            button.callback = move
            setattr(self, key + "_button", button)
            self.selection.handled.add(button)
            self.add_item(button)

        def prepare(visible, window):
            # A separate private choices menu leaves this post usable until an answer changes it.
            self.selection.handled.update((self.step_menu, getattr(self, "next_button", None),
                                           getattr(self, "review_button", None)))
            self.selection.bind(item for item in visible if item is not self.choices_button)

        _, _, self.window = self.place_items(
            Place(r.inv.id, window=self.window), turn, r.lang, compact=True,
            prepare=prepare,
            turn_names=(r.lbl("tal_back", 80), r.lbl("tal_more", 80)))

    def _goto(self, step):
        async def go(it):
            ticks, notice = self.selection.route(self.place, Place(self.investigator_id, step=step), "")
            await self.show(it, step, content=notice or None, **({"ticks": ticks} if ticks else {}))
        return go

    async def _to_sheet(self, interaction, *, content=None):
        await super()._to_sheet(interaction, content=self.selection.loss or content)

    async def retick(self, it, change, *, previous, key):
        await self.show(it, "talents", window=self.window, ticks=(previous.drafts, key, change), rev=None)

    async def _choices(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.creation.pulp_talent_choice import ChooseTalentView, Redraw
        await interaction.response.defer()          # this step's message stays the one the answer redraws
        send = replies.screen if builds.current.get() else replies.private
        view = ChooseTalentView(self.ctx.db_path, self.ctx.lang, self.ctx.owner_id, self.investigator_id, self.held,
                                redraw=Redraw(self, interaction, self.selection, "talents", window=self.window))
        await send(interaction, view.with_notice(render("hc_choose_ph", self.ctx.lang)), view=view)

    async def take(self, interaction, *, previous):
        await self.propose(interaction, previous.values["talents"])

    def checked(self, tx, keys):
        from cocbot.pulp.hero_creation import creation_talents
        svc = PulpService(tx)
        svc.investigators.check_current(self.ctx.owner_id, self.investigator_id, self.rev)
        inv = svc.investigators.get(self.ctx.owner_id, self.investigator_id, include_archived=False)
        if not inv.is_pulp or inv.status != STATUS_DRAFT:
            raise InvalidState(Msg("not_draft"))
        panel = talent_panel(creation_talents(tx, inv.id), talents_number(inv, tx), self.ctx.lang)
        change = contracts.Change("step", inv.id, (), "", dict(step="talents", control="take", ticks={"talents": keys}))
        values, error = steps.checked_ticks(tx, panel, change, "action_changed", judge=steps.count_only)
        if error:
            raise InvalidState(error.why)
        return svc, inv, values["talents"]

    async def propose(self, it, keys, content=""):
        from cocbot.pulp.talents import choice_kind
        await replies.defer_private(it)
        waiting = tuple(k for k in keys if k not in self.chosen and choice_kind(k))
        proposal = step_ticks.Followups(tuple(keys), waiting)
        await self.advance(it, proposal, content)

    async def show_stale(self, it):
        from apps.discord_bot.sheet.editor import show_stale
        return await show_stale(it, self.ctx, self.investigator_id, self.redraw)

    def removal(self, keys, *, saved=False):
        removed = [k for k in self.chosen if k not in keys]
        if not removed:
            return ""
        return self.t("pc_tal_removed" if saved else "pc_tal_remove", list=_talent_names(removed))

    async def refused(self, it, proposal, receipt, error):
        # The count on the rebuilt step already gives the exact overage.
        why = error.args[0]
        text = self.t("pc_tal_retry") if getattr(why, "code", "") == "ticks_over" else localize(why, self.ctx.lang)
        draft = tick_menu.Draft(self.rev, proposal.keys)
        await self.show(it, "talents", window=self.window, rev=None,
                        content=self.notice(proposal, receipt, text), ticks=({"talents": draft},))

    async def advance(self, it, proposal, receipt, *, validation=""):
        from apps.discord_bot.creation.pulp_talent_choice import CreationChoice, prompt_text
        lang = self.ctx.lang
        try:
            if proposal.waiting:
                with get_conn(self.ctx.db_path) as conn:
                    _, inv, _ = self.checked(conn, proposal.keys)
                    warning = join_warning(inv, creation_rules(conn, inv).campaign)
                prompt = CreationChoice(self, proposal, receipt)
                key = proposal.waiting[0]
                keep = [k for k in proposal.keys if k != key]
                skip = self.t("pc_tal_if_skip", list=_talent_names(keep)) if keep else self.t("pc_tal_skip_empty")
                pending = self.t("pc_tal_batch", list=_talent_names(proposal.keys))
                text = self.notice(proposal, pending, self.removal(proposal.keys), skip, self.t("pc_tal_cancel"),
                                   prompt_text(key, lang), validation, receipt)
                heading = f"**{self.step_title}**\n"
                if warning:
                    heading = localize(warning, lang) + "\n" + heading
                body = heading + limits.fit(text, limits.MESSAGE - len(heading))
                return await replies.edit_private(it, body, prompt, embed=None, fallback=True)
            if set(proposal.keys) == set(self.chosen):
                return await self.show(it, "talents", window=self.window, content=self.notice(proposal, receipt))
            with get_conn(self.ctx.db_path) as conn, one_tx(conn) as tx:
                svc, inv, keys = self.checked(tx, proposal.keys)
                result = svc.set_creation_talents(self.ctx.owner_id, inv.id, keys, expect_rev=self.rev)
                for key, value in proposal.answers:
                    svc.set_talent_choice(self.ctx.owner_id, inv.id, key, value)
        except StaleScreen:
            return await self.show_stale(it)
        except CharacterError as error:
            return await self.refused(it, proposal, receipt, error)
        saved = (render("pc_tal_saved", data_lang(lang), list=_talent_names(result.talents)) if result.talents
                 else render("pc_tal_cleared", lang))
        text = self.notice(proposal, self.removal(proposal.keys, saved=True), receipt, saved)
        await self.show(it, "talents", window=self.window, content=text, saved=True)

    def notice(self, proposal, *lines):
        skipped = self.t("pc_tal_skipped", list=_talent_names(proposal.skipped)) if proposal.skipped else ""
        return limits.fit("\n".join(filter(None, (skipped, *lines))), limits.MESSAGE)

    async def _random(self, interaction: discord.Interaction) -> None:
        """Roll the talents the hero's setting leaves open, never one the hero already holds; the
        pending ticks are saved along with the roll."""
        lang = self.ctx.lang
        if self.open == 0:
            from apps.discord_bot.creation.creation_display import counted
            await self.show(interaction, "talents", window=self.window, content=render(counted("pc_random_none", self.n), lang, n=self.n))
            return
        picked = self.selection.values["talents"]
        rolled = random_talents(self.open, make_rng(), exclude=(*self.held, *picked))
        by_d4 = {d4: key for key, d4 in _tables()}
        dl = data_lang(lang)          # the rolled talent names once, in English, in bilingual mode
        lines = [render("pc_random_roll", dl, table_roll=x.table_roll,
                        table=render(f"pc_table_{by_d4[x.table_roll]}", dl), entry_roll=x.entry_roll,
                        name=pulp_data.talent(x.key).name) for x in rolled]
        await self.propose(interaction, picked + [x.key for x in rolled],
                        content=render("pc_random_done", dl, rolls="; ".join(lines)))


PULP_STEPS = {"archetype": archetype_step, "talents": talents_step}


class PulpOptionsView(OwnedView):
    def __init__(self, ctx: Ctx, inv: Investigator, in_campaign: bool = False,
                 campaign_talents: Optional[int] = None, campaign_button: bool = False, low_decided: bool = False):
        super().__init__(ctx)
        lang = ctx.lang
        self.inv, self.in_campaign = inv, in_campaign
        self.rev = inv.rev
        draft = inv.status == STATUS_DRAFT
        low = discord.ui.Button(label=label("pc_btn_low_off" if inv.low_pulp_hp else "pc_btn_low_on", lang, 80),
                                emoji="❤️", row=0, style=discord.ButtonStyle.secondary, disabled=not draft or low_decided)
        low.callback = self._toggle_low  # type: ignore[assignment]
        self.low_button = low
        self.add_item(low)
        self.switch_button = None
        self.talents_select = None
        if draft:          # talents at creation, 0-4 (docs/PULP.md 1.8, 1.20)
            # while a campaign decides the number, it is shown and the select is disabled
            shown = inv.creation_talents if campaign_talents is None else campaign_talents
            ph = (label("pc_talents_allowed_ph", lang, 150, n=shown) if campaign_talents is None
                  else label("ha_talents_ph_campaign", lang, 150, n=shown))
            sel = discord.ui.Select(
                placeholder=ph, row=1, disabled=campaign_talents is not None,
                options=[discord.SelectOption(label=label("pc_talents_allowed_opt_1" if n == 1 else "pc_talents_allowed_opt", lang, 100, n=n), value=str(n),
                                              default=n == shown) for n in range(0, 5)])
            sel.callback = self._on_talents  # type: ignore[assignment]
            self.talents_select = sel
            self.add_item(sel)
        if draft:
            sw = discord.ui.Button(label=label("pc_btn_switch_coc7e", lang, 80), row=0,
                                   style=discord.ButtonStyle.secondary)
            sw.callback = self._switch  # type: ignore[assignment]
            self.switch_button = sw
            self.add_item(sw)
        back = discord.ui.Button(label=label("nav_sheet", lang, 80), emoji="📄", row=2,
                                 style=discord.ButtonStyle.secondary)
        back.callback = self._back  # type: ignore[assignment]
        self.add_item(back)
        self.campaign_button = None
        if draft and campaign_button:          # the campaign this hero is made for (when there is one)
            cb = discord.ui.Button(label=label("ha_btn_campaign", lang, 80), emoji="🎯", row=2,
                                   style=discord.ButtonStyle.secondary)
            cb.callback = self._campaign  # type: ignore[assignment]
            self.campaign_button = cb
            self.add_item(cb)

    async def _campaign(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.creation.campaign_choice_views import show_campaign_choice
        await show_campaign_choice(interaction, self.ctx, self.inv.id, "options")

    async def _on_talents(self, interaction: discord.Interaction) -> None:
        await self.set_talents(interaction, self.talents_select.values[0])

    async def set_talents(self, interaction: discord.Interaction, value: str) -> None:
        try:
            with service(self.ctx) as svc:
                check_current(svc.conn, self.inv.id, self.rev)             # out of date first
                before = svc.get(self.ctx.owner_id, self.inv.id, include_archived=False)
                after = svc.set_talents_allowed(self.ctx.owner_id, self.inv.id, value, expect_rev=self.rev)
            embed, view = render_options(self.ctx, self.inv.id)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        content = render("pc_talents_allowed_done", self.ctx.lang, old=before.creation_talents,
                         new=after.creation_talents)
        await replies.update(interaction, content=content, embed=embed, view=view)

    async def _toggle_low(self, interaction: discord.Interaction) -> None:
        try:
            with service(self.ctx) as svc:
                check_current(svc.conn, self.inv.id, self.rev)             # out of date first
                before = svc.get(self.ctx.owner_id, self.inv.id, include_archived=False)
                if not before.is_pulp:
                    raise InvalidState(Msg("pulp_only"))
                after = svc.set_low_pulp_hp(self.ctx.owner_id, self.inv.id, not before.low_pulp_hp, expect_rev=self.rev)
            embed, view = render_options(self.ctx, self.inv.id)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        old, new = before.derived().hp_max, after.derived().hp_max
        content = render("pc_low_done", self.ctx.lang, old="—" if old is None else old, new="—" if new is None else new)
        await replies.update(interaction, content=content, embed=embed, view=view)

    async def _switch(self, interaction: discord.Interaction) -> None:
        await show_ruleset(interaction, self.ctx, self.inv.id)

    async def _back(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.sheet.editor import refresh_panel
        await refresh_panel(interaction, self.ctx, self.inv.id)

    def redraw(self) -> Tuple[discord.Embed, "PulpOptionsView"]:
        return render_options(self.ctx, self.inv.id)


class _TermsChanged(Exception):
    """Abort the attempted answer before showing the revised campaign terms."""


class RulesetSwitch(ConfirmView):
    def __init__(self, ctx: Ctx, inv: Investigator, target: str, terms):
        super().__init__(ctx, self.switch, self.back,
                         confirm_key="pc_btn_switch_pulp" if target == PULP else "pc_btn_switch_coc7e")
        self.iid, self.rev, self.target, self.terms = inv.id, inv.rev, target, terms
        self.title = render("pc_btn_rules", ctx.lang, rules=Msg("pc_rules_pulp" if target == PULP else "pc_rules_coc7e"))

    async def switch(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.sheet.editor import refresh_panel
        lang = self.ctx.lang
        try:
            try:
                with self.answering(interaction, "switch"), service(self.ctx) as svc:
                    check_current(svc.conn, self.iid, self.rev)
                    inv = svc.get(self.ctx.owner_id, self.iid, include_archived=False)
                    if switch_terms(svc, inv, self.target) != self.terms:
                        raise _TermsChanged
                    switch = svc.switch_ruleset(self.ctx.owner_id, self.iid, self.target, expect_rev=self.rev)
            except _TermsChanged:
                embed, view = render_ruleset(self.ctx, self.iid, refresh=self)
                await replies.edit_private(interaction, render("pc_ruleset_terms_changed", lang), view,
                                           embed=embed, fallback=True)
                return
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        inv = switch.investigator
        content = render("pc_ruleset_done", lang, rules=rules_name(inv.ruleset, lang))
        if switch.cleared:          # what the service cleared
            content += "\n" + render("pc_ruleset_cleared", lang, list=cleared_text(switch.cleared, lang))
        await refresh_panel(interaction, self.ctx, inv.id, content=limits.fit(content, limits.MESSAGE))

    async def back(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.sheet.editor import refresh_panel
        content = render("action_cancelled", self.ctx.lang) + " " + render("pc_cancelled", self.ctx.lang)
        if press := builds.current.get():
            press.receipt = content
        await refresh_panel(interaction, self.ctx, self.iid, content=content)

    def redraw(self):
        return render_ruleset(self.ctx, self.iid)


__all__ = ["ArchetypeStepView", "PULP_STEPS", "PulpOptionsView",
           "RulesetSwitch", "TalentsStepView"]
