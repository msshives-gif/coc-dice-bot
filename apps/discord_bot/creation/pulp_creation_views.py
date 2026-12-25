"""Navigation and controls for Pulp creation steps, options and ruleset changes.

Both rolls use make_rng here. The archetype and options controls share the
handoff to the sheet editor. See pulp_steps and pulp_options for the screens
and archetype_points_views for the allocation form."""
from __future__ import annotations

from cocbot.ui.editor import rolled_text

import random
from typing import Dict, List, Optional, Sequence, Tuple

import discord

from apps.discord_bot.creation.creation_display import each, joined, page_buttons
from apps.discord_bot.creation.creation_views import StepView, needs_archetype, render_step
from apps.discord_bot.creation.pulp_options import (
    cleared_text, render_options, render_ruleset, rules_name, show_ruleset,
)
from apps.discord_bot.creation.pulp_steps import (
    _talent_names, archetype_step, creation_talents, talents_number, talents_step,
)
from engine.storage import builds
from engine.discord import replies
from engine.text import limits
from apps.discord_bot.posts.panels import Ctx, OwnedView, service
from apps.discord_bot.posts.questions import Question

from cocbot.campaigns.creation import talents_bound
from cocbot.characters.models import Investigator, STATUS_DRAFT
from cocbot.characters.collection import check_current
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.text.i18n import Msg, label, render
from cocbot.db.repo_skill_defs import skill_names
from cocbot.mechanics import generation
from cocbot.pulp import data as pulp_data, rules as pulp_rules
from cocbot.pulp.service import PulpService
from cocbot.pulp.talents import random_talents
from cocbot.rulesets import PULP
from engine.text.post_text import data_lang

NAV_STEPS = ("archetype", "talents", "occupation", "choices", "allocation", "review")
NAV_CODES = {"archetype": "pc_nav_archetype", "talents": "pc_nav_talents", "occupation": "nav_occupation",
             "choices": "nav_choices", "allocation": "nav_allocation", "review": "nav_review"}


def make_rng() -> random.Random:
    """Dice for "Roll randomly" and "Re-roll the core characteristic" (tests replace this)."""
    return random.Random()


def pulp_next_step(svc, inv: Investigator) -> str:
    """Where a Pulp hero resumes, in the book's order (docs/PULP.md 1.1): archetype, characteristics,
    talents, then the occupation steps as for any investigator."""
    if needs_archetype(inv):
        return "archetype"
    if inv.missing_characteristics:
        return "characteristics"
    arch = pulp_data.archetype(inv.archetype_key)
    errors, _ = pulp_rules.talent_problems(creation_talents(svc.conn, inv.id), arch, talents_number(inv, svc.conn),
                                           talents_bound(svc.conn, inv))
    if errors:
        return "talents"
    return svc.next_step(inv)


# --- step navigation for Pulp heroes -------------------------------------------------------------

def apply_pulp_nav(view: discord.ui.View, step: str) -> None:
    """Replace the row of step buttons (five fit; a Pulp hero has six steps plus the sheet) with one
    select. The talents step uses row 4 for its own buttons."""
    if not isinstance(view, StepView):
        return
    for item in view.nav_items:
        view.remove_item(item)
    view.nav_items = []
    if step == "talents":
        return
    lang = view.ctx.lang
    options = [discord.SelectOption(label=label(NAV_CODES[s], lang, 100), value=s, default=s == step)
               for s in NAV_STEPS]
    options.append(discord.SelectOption(label=label("nav_sheet", lang, 100), value="sheet", emoji="📄"))
    extra = view.extra_nav
    if extra is not None:
        options.append(discord.SelectOption(label=extra.label, value="extra", emoji=extra.emoji))
    sel = discord.ui.Select(placeholder=label("pc_nav_ph", lang, 150), row=4, options=options)

    async def cb(interaction: discord.Interaction) -> None:
        target = sel.values[0]
        if target == "extra" and extra is not None:
            await extra.callback(interaction)
            return
        if target == "sheet":
            await view._to_sheet(interaction)
            return
        await view.show(interaction, target)
    sel.callback = cb  # type: ignore[assignment]
    view.pulp_nav = sel  # type: ignore[attr-defined]
    view.add_item(sel)
    view.nav_items = [sel]


class ArchetypeStepView(Question, StepView):
    def __init__(self, ctx: Ctx, investigator_id: int, preview: Optional[pulp_data.Archetype],
                 current: Optional[pulp_data.Archetype], core: Optional[str], missing: bool, reroll: bool,
                 core_value: Optional[int], previous_core: Optional[str] = None, page: Optional[int] = None):
        super().__init__(ctx, investigator_id, "archetype")
        lang = ctx.lang
        self.preview = preview
        self.previous_core = previous_core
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
                b = discord.ui.Button(label=text, row=1, style=discord.ButtonStyle.success)
                b.callback = self._take(preview.key, c)  # type: ignore[assignment]
                self.core_buttons.append(b)
                self.add_item(b)
            return
        if reroll and core:
            text = (label("pc_btn_reroll_core_old", lang, 80, core=core, old=previous_core) if previous_core
                    else label("pc_btn_reroll_core", lang, 80, core=core))
            b = discord.ui.Button(label=text, emoji="🎲", row=2, style=discord.ButtonStyle.primary)
            b.callback = self._reroll  # type: ignore[assignment]
            self.reroll_button = b
            self.add_item(b)
            keep = discord.ui.Button(label=label("pc_btn_keep_core", lang, 80, core=core, value=core_value), row=2,
                                     style=discord.ButtonStyle.secondary)
            keep.callback = self._keep  # type: ignore[assignment]
            self.keep_button = keep
            self.add_item(keep)
        elif current is not None and core:
            if missing:
                b = discord.ui.Button(label=label("pc_btn_roll_now", lang, 80), emoji="🎲", row=2,
                                      style=discord.ButtonStyle.primary)
                b.callback = self._roll  # type: ignore[assignment]
                self.roll_button = b
                self.add_item(b)
                self.waiting = b
            else:
                b = discord.ui.Button(label=label("pc_btn_next_talents", lang, 80), emoji="▶️", row=2,
                                      style=discord.ButtonStyle.primary)
                b.callback = self._goto("talents")  # type: ignore[assignment]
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
        await self.show(interaction, "archetype", content=limits.fit(content, limits.MESSAGE), reroll=reroll,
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
        await self.show(interaction, "talents", content="\n".join(lines))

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
        await self.show(interaction, "talents", content=render("pc_core_kept", self.ctx.lang, core=core,
                                                                value=inv.characteristics.get(core)))

    async def _roll(self, interaction: discord.Interaction) -> None:
        await replies.defer_private(interaction)
        from apps.discord_bot.sheet.editor import ask_before_roll
        try:
            if await ask_before_roll(interaction, self.ctx, self.investigator_id, self.rev, self.drawn):
                return
            with self.roll_button.question.answering(interaction, "roll"), service(self.ctx) as svc:
                inv = svc.roll_characteristics(self.ctx.owner_id, self.investigator_id, expect_rev=self.rev)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        await self.show(interaction, "talents", content=rolled_text(inv, self.ctx.lang))


def _dash(value: Optional[int]) -> str:
    return "—" if value is None else str(value)


# --- step: talents (docs/PULP.md 1.8, 1.9) -------------------------------------------------------

def _tables() -> List[Tuple[str, int]]:
    """(table key, its 1D4 roll), in the order of the 1D4."""
    return [(key, d4) for d4, key in sorted(pulp_rules.talent_table_order().items())]


class TalentsStepView(StepView):
    def __init__(self, ctx: Ctx, investigator_id: int, chosen: List[str], n: int, held: Sequence[str] = ()):
        super().__init__(ctx, investigator_id, "talents")
        for item in self.nav_items:          # row 4 holds this step's own buttons
            self.remove_item(item)
        self.nav_items = []
        lang = ctx.lang
        self.chosen, self.n, self.held = list(chosen), n, tuple(held)
        self.open = max(0, n - len(self.chosen))     # talents "Roll randomly" adds
        talents = pulp_data.talents().values()
        self.table_selects: Dict[str, discord.ui.Select] = {}
        for row, (table, _) in enumerate(_tables()):
            entries = sorted((t for t in talents if t.table == table), key=lambda t: t.roll)
            options = [discord.SelectOption(label=t.name[:100], value=t.key, description=limits.fit(t.summary, limits.OPTION_TEXT, separators=()),
                                            default=t.key in self.chosen) for t in entries]
            # a list holding more of the hero's talents than the number in force (its campaign lowered
            # it, even to 0) stays usable, so they can be removed; adding is judged by the service
            held_here = sum(1 for t in entries if t.key in self.chosen)
            sel = discord.ui.Select(
                # Give each language once.
                placeholder=label("pc_tal_ph", lang, 150, table=each(f"pc_table_{table}")), row=row,
                options=options[:25], min_values=0, max_values=max(1, min(len(options), max(n, held_here))),
                disabled=n == 0 and held_here == 0)
            sel.callback = self._on_table(table)  # type: ignore[assignment]
            self.table_selects[table] = sel
            self.add_item(sel)
        rnd = discord.ui.Button(label=label("pc_btn_random_open", lang, 80, n=self.open), emoji="🎲", row=4,
                                style=discord.ButtonStyle.secondary, disabled=self.open == 0)
        rnd.callback = self._random  # type: ignore[assignment]
        self.random_button = rnd
        self.add_item(rnd)
        back = discord.ui.Button(label=label("pc_nav_archetype", lang, 80), emoji="◀️", row=4,
                                 style=discord.ButtonStyle.secondary)
        back.callback = self._goto("archetype")  # type: ignore[assignment]
        self.add_item(back)
        nxt = discord.ui.Button(label=label("pc_btn_next_occupation", lang, 80), emoji="▶️", row=4,
                                style=discord.ButtonStyle.primary)
        nxt.callback = self._goto("occupation")  # type: ignore[assignment]
        self.next_button = nxt
        self.add_item(nxt)
        sheet = discord.ui.Button(label=label("nav_sheet", lang, 80), emoji="📄", row=4,
                                  style=discord.ButtonStyle.secondary)
        sheet.callback = self._to_sheet  # type: ignore[assignment]
        self.add_item(sheet)
        from apps.discord_bot.creation.pulp_talent_choice import choosable
        if choosable(self.held):                    # make or change a talent's choice
            ch = discord.ui.Button(label=label("hc_btn_choices", lang, 80), emoji="📝", row=4,
                                   style=discord.ButtonStyle.secondary)
            ch.callback = self._choices  # type: ignore[assignment]
            self.add_item(ch)

    def _redrawer(self, interaction: discord.Interaction):
        """After a choice this step asked for is answered, this step's message (the one ``interaction`` answered
        by editing it) is drawn again: the choice shown, the current revision held."""
        async def redraw(it=None, text="") -> None:
            from apps.discord_bot.creation.creation_views import render_step
            if it is not None:
                return await self.show(it, "talents", content=text, rev=None)
            try:
                embed, view = render_step(self.ctx, self.investigator_id, "talents")
                await interaction.edit_original_response(embed=embed, view=view)
            except (CharacterError, discord.HTTPException):     # the step moved on, or its message is gone
                return
            self.stop()
        return redraw

    async def _choices(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.creation.pulp_talent_choice import ChooseTalentView
        await interaction.response.defer()          # this step's message stays the one the answer redraws
        send = replies.screen if builds.current.get() else replies.private
        await send(interaction, render("hc_choose_ph", self.ctx.lang),
                              view=ChooseTalentView(self.ctx.db_path, self.ctx.lang, self.ctx.owner_id, self.investigator_id, self.held,
                                  redraw=self._redrawer(interaction)))

    def _on_table(self, table: str):
        async def cb(interaction: discord.Interaction) -> None:
            await self.save_table(interaction, table, list(self.table_selects[table].values))
        return cb

    async def save_table(self, interaction: discord.Interaction, table: str, picked: Sequence[str]) -> None:
        """The talents of one table become picked; the other tables' talents stay as they were."""
        keep = [k for k in self.chosen if pulp_data.talent(k) is None or pulp_data.talent(k).table != table]
        await self.save(interaction, keep + [k for k in picked if k not in keep])

    async def save(self, interaction: discord.Interaction, keys: Sequence[str], content: Optional[str] = None) -> None:
        await replies.defer_private(interaction)
        lang = self.ctx.lang
        try:
            with get_conn(self.ctx.db_path) as conn:     # the hero's own number of talents
                result = PulpService(conn).set_creation_talents(self.ctx.owner_id, self.investigator_id, list(keys),
                                                                expect_rev=self.rev)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        # a line carrying English-only talent names is shown once, in English, in bilingual mode
        saved = (render("pc_tal_saved", data_lang(lang), list=_talent_names(result.talents)) if result.talents
                 else render("pc_tal_cleared", lang))
        await self.show(interaction, "talents", content=limits.fit((content + "\n" if content else "") + saved,
                                                             limits.MESSAGE))
        if builds.current.get():
            return  # Choices on the new card opens one prompt at a time.
        from apps.discord_bot.creation.pulp_talent_choice import ask_choice
        for k in result.talents:
            if k not in self.chosen:
                await ask_choice(interaction, self.ctx.db_path, lang, self.investigator_id, k,
                                 redraw=self._redrawer(interaction))

    async def _random(self, interaction: discord.Interaction) -> None:
        """Roll the talents the hero's setting leaves open, never one the hero already holds; the
        talents already chosen stay."""
        lang = self.ctx.lang
        if self.open == 0:
            from apps.discord_bot.creation.creation_display import counted
            await self.show(interaction, "talents", content=render(counted("pc_random_none", self.n), lang, n=self.n))
            return
        rolled = random_talents(self.open, make_rng(), exclude=self.held)
        by_d4 = {d4: key for key, d4 in _tables()}
        dl = data_lang(lang)          # the rolled talent names once, in English, in bilingual mode
        lines = [render("pc_random_roll", dl, table_roll=x.table_roll,
                        table=render(f"pc_table_{by_d4[x.table_roll]}", dl), entry_roll=x.entry_roll,
                        name=pulp_data.talent(x.key).name) for x in rolled]
        await self.save(interaction, self.chosen + [x.key for x in rolled],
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
                                emoji="❤️", row=0, style=discord.ButtonStyle.primary, disabled=not draft or low_decided)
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


class RulesetView(Question, OwnedView):
    def __init__(self, ctx: Ctx, inv: Investigator, target: str):
        super().__init__(ctx)
        lang = ctx.lang
        self.inv, self.target = inv, target
        self.rev = inv.rev
        ok = discord.ui.Button(label=label("pc_btn_switch_pulp" if target == PULP else "pc_btn_switch_coc7e", lang, 80),
                               row=0, style=discord.ButtonStyle.danger)
        ok.callback = self._confirm  # type: ignore[assignment]
        self.confirm_button = ok
        self.add_item(ok)
        cancel = discord.ui.Button(label=label("btn_cancel", lang, 80), row=0, style=discord.ButtonStyle.secondary)
        cancel.callback = self._cancel  # type: ignore[assignment]
        self.cancel_button = cancel
        self.add_item(cancel)
        self.ask(ctx.db_path, "sheet.ruleset", "opener", user=ctx.owner_id, investigator=inv.id,
                 channel=ctx.channel_id, data=dict(guild=ctx.guild_id, rev=inv.rev, target=target))

    async def _confirm(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.sheet.editor import refresh_panel
        lang = self.ctx.lang
        try:
            with self.answering(interaction, "switch"), service(self.ctx) as svc:
                switch = svc.switch_ruleset(self.ctx.owner_id, self.inv.id, self.target, expect_rev=self.rev)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        inv = switch.investigator
        content = render("pc_ruleset_done", lang, rules=rules_name(inv.ruleset, lang))
        if switch.cleared:          # what the service cleared
            content += "\n" + render("pc_ruleset_cleared", lang, list=cleared_text(switch.cleared, lang))
        await refresh_panel(interaction, self.ctx, inv.id, content=limits.fit(content, limits.MESSAGE))

    async def _cancel(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.sheet.editor import refresh_panel
        await refresh_panel(interaction, self.ctx, self.inv.id, content=render("pc_cancelled", self.ctx.lang))

    def redraw(self) -> Tuple[discord.Embed, "RulesetView"]:
        return render_ruleset(self.ctx, self.inv.id)


__all__ = ["ArchetypeStepView", "PULP_STEPS", "PulpOptionsView",
           "RulesetView", "TalentsStepView", "apply_pulp_nav", "pulp_next_step",
           "rolled_text", "NAV_STEPS"]
