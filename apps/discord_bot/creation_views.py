"""Discord UI for occupation-based creation.

Steps: Occupation → Occupation skill choices → Skill points → Review.
Each step is one ephemeral message that edits itself in place; every action
is saved immediately, so a player can stop and resume later from the sheet
editor ("Occupation & skills"). All rules and ownership checks live in
``cocbot.occupations.service``; these views only gather input and render.

Text follows the player's display language (``Ctx.lang``: en / zh / both).
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import Dict, Iterator, List, Optional, Sequence, Tuple

import discord

from apps.discord_bot.views import (
    PANEL_TIMEOUT,
    Ctx,
    OwnedView,
    _text,
    error_text,
    reply_error,
)
from cocbot.characters.models import STATUS_DRAFT, Investigator
from cocbot.characters.service import CharacterError, InvalidState, InvestigatorService, UnspentPoints, check_current
from cocbot.db.connection import get_conn
from cocbot.i18n import CATALOG, Msg, label, localized_names, occupation_name, render, skill_names
from cocbot.occupations import catalogue
from cocbot.occupations.rules import MODE_ADD, MODE_SET, CTHULHU_MYTHOS, alternative_stats, pick_positions, suggested_stat
from cocbot.occupations.rules import choice_count, is_choice, named_slot
from cocbot import specializations as specs
from cocbot.occupations.service import (
    BatchRejected, ChoicesChanged, CreationService, all_skill_keys, load_picks, load_points, skill_bases,
)
from cocbot.ui import skills_panel
from cocbot.ui.creation_text import (
    STEP_TITLES,  # noqa: F401  (re-exported for compatibility)
    allocation_pages,
    batch_result_text,
    budget_line,
    parse_points,
    choices_text,
    occupation_detail,
    occupation_label,
    slot_text,
    review_text,
    step_title,
)
from cocbot.ui.skill_picker import PickerPage, build_search_index, group_label, picker_page

OPTIONS_PER_PAGE = 25          # Discord select-menu limit
STEPS = ("occupation", "choices", "allocation", "review")
STEP_NAV = {"occupation": "nav_occupation", "choices": "nav_choices", "allocation": "nav_allocation",
            "review": "nav_review"}
# Raw English template ("{name}" placeholder), kept for callers that .format() it;
# prefer creation_finished_text(name, lang).
CREATION_FINISHED_MESSAGE = CATALOG["creation_finished"][0]


def creation_finished_text(name: str, lang: str = "en", pulp: bool = False) -> str:
    """The message after Finish. Pulp heroes take no age adjustments (docs/PULP.md 1.4), so theirs does
    not send them to the Keeper for any."""
    return render("pc_creation_finished" if pulp else "creation_finished", lang, name=name)


@contextmanager
def creation(ctx: Ctx) -> Iterator[Tuple[InvestigatorService, CreationService]]:
    with get_conn(ctx.db_path) as conn:
        svc = CreationService(conn)
        yield svc.investigators, svc


@dataclass
class R:
    """Everything a step builder needs to render in the player's language."""
    ctx: Ctx
    svc: CreationService
    inv: Investigator
    names: Dict[str, str]                  # skill key -> name in ctx.lang
    nbl: Dict[str, Dict[str, str]]         # names by language, for localizing Msg

    @property
    def lang(self) -> str:
        return self.ctx.lang

    def t(self, code: str, **kw) -> str:
        return render(code, self.lang, self.nbl, **kw)

    def lbl(self, code: str, limit: int, **kw) -> str:
        return label(code, self.lang, limit, self.nbl, **kw)


# State keys that hold values the player has not saved (a draft of ticked choices, names given on a naming
# screen, a selection or confirmation awaiting its second press), by the builders' parameter names. A screen drawn
# with any of them keeps the revision those values came from ("rev" in its state; StepView.show adds it), so a
# save from it after a change elsewhere is refused; a redraw after that refusal drops them all (StepView.redraw).
UNSAVED = frozenset({
    "pending",                                          # occupation: a change awaiting confirmation
    "draft", "naming", "named_specs", "queue", "before",  # choices (and naming on the allocation screens)
    "named", "confirm_remove",                          # allocation: names carried, a removal awaiting confirmation
    "confirm",                                          # review: finishing with unspent points
    "preview", "reroll", "previous_core",               # archetype: a choice awaiting its button, a write's notes
})


def carries_unsaved(state: dict) -> bool:
    """Whether a screen's state holds a value of UNSAVED: a draft (even an empty one: the group cleared), or any
    other of them that is set."""
    return any((v is not None) if k == "draft" else bool(v) for k, v in state.items() if k in UNSAVED)


def render_step(ctx: Ctx, investigator_id: int, step: Optional[str] = None, **state) -> Tuple[discord.Embed,
                                                                                              discord.ui.View]:
    """Embed + view for a creation step (default: where the player left off). ``rev`` in the state: the revision
    the screen's unsaved values came from (see UNSAVED); the screen sends it, not the stored one."""
    origin = state.pop("rev", None)
    with creation(ctx) as (inv_svc, svc):
        inv = inv_svc.get(ctx.owner_id, investigator_id, include_archived=False)
        if inv.status != STATUS_DRAFT:
            raise InvalidState(Msg("not_draft"))
        if inv.is_pulp:
            from apps.discord_bot import pulp_creation_views as pulp
            if step is None:
                step = pulp.pulp_next_step(svc, inv)
            if step == "characteristics":
                raise InvalidState(Msg("pc_chars_next"))
            r = _with_pending(R(ctx, svc, inv, skill_names(svc.conn, ctx.lang), localized_names(svc.conn)),
                              state.get("named_specs"))
            if step in pulp.PULP_STEPS:
                embed, view = pulp.PULP_STEPS[step](r, **state)
                pulp.apply_pulp_nav(view, step)
                return embed, _drawn(view, inv, step, state, origin)
        elif step in ("archetype", "talents"):
            raise InvalidState(Msg("pulp_only"))
        if step is None:
            step = svc.next_step(inv)
        if step == "characteristics":
            raise InvalidState(Msg("enter_chars_first"))
        occ = svc.occupation_of(inv)
        if occ is None and step != "occupation":
            step, state, origin = "occupation", {}, None    # another step's state means nothing here
        r = _with_pending(R(ctx, svc, inv, skill_names(svc.conn, ctx.lang), localized_names(svc.conn)),
                          state.get("named_specs"))
        builder = {"occupation": _occupation_step, "choices": _choices_step,
                   "allocation": _allocation_step, "review": _review_step}[step]
        embed, view = builder(r, **state)
        if inv.is_pulp:
            pulp.apply_pulp_nav(view, step)
        return embed, _drawn(view, inv, step, state, origin)


def _drawn(view: discord.ui.View, inv: Investigator, step: str, state: dict,
           origin: Optional[int] = None) -> discord.ui.View:
    """Every creation screen is drawn here: it carries the revision it sends with each write it makes (the
    revision its unsaved values came from when it carries some, ``origin``; otherwise the one just read) and
    how to draw its current version again (StepView.redraw)."""
    view.rev = inv.rev if origin is None else origin     # type: ignore[attr-defined]
    view.drawn = (step, dict(state))    # type: ignore[attr-defined]
    return view


Pending = Tuple[Tuple, ...]   # (key, family, label[, base]): named on a screen, not saved yet (base: TYPED_BASE)


def pending_name(conn, lang: str, family: str, text: str) -> str:
    """The display name of a specialization in ``lang`` (cocbot.specializations.spec_name)."""
    return specs.spec_name(conn, family, text, lang)


def _with_pending(r: R, named_specs: Optional[Pending]) -> R:
    """Add the names of specializations named on a screen and not saved yet (docs/PULP.md "Specializations":
    nothing is written until the pick or the points that use one are saved)."""
    r.names.update(specs.own_language_names(r.svc.conn, r.inv, r.lang))     # Language (Own) with its name
    for lang in ("en", "zh"):
        for key, name in specs.own_language_names(r.svc.conn, r.inv, lang).items():
            r.nbl.setdefault(lang, {})[key] = name
    for key, family, text, *_ in named_specs or ():
        if key not in r.names:
            r.names[key] = pending_name(r.svc.conn, r.lang, family, text)
            for lang, name in specs.display_names(r.svc.conn, family, text).items():
                r.nbl.setdefault(lang, {})[key] = name
    return r


def _merge_pending(old: Sequence[Tuple[str, str, str]], new: Sequence[Tuple[str, str, str]],
                   keep: Sequence[str]) -> Pending:
    """The specializations named and not saved yet that are still used by ``keep`` (the draft), newest last, one per key."""
    out = {p[0]: tuple(p) for p in (*old, *new)}
    return tuple(p for k, p in out.items() if k in keep)


def _base_embed(r: R, step: str, footer_code: str = "footer_saves") -> discord.Embed:
    """A creation step's embed; its footer (``footer_code``: what saving does on this step) always ends with the
    campaign line (lane Ha; Ha2: a step with its own footer text keeps it too)."""
    from apps.discord_bot.campaign_choice_views import header_line
    e = discord.Embed(title=f"{r.inv.name} — {step_title(step, r.lang)}"[:256], color=discord.Color.dark_teal())
    footer = r.t(footer_code)
    made_for = header_line(r.svc.conn, r.inv, r.lang)       # lane Ha: the campaign and its cap, read now
    if made_for:
        footer += "\n" + made_for
    e.set_footer(text=footer[:2048])
    return e


class StepView(OwnedView):
    def __init__(self, ctx: Ctx, investigator_id: int, step: str):
        super().__init__(ctx, timeout=PANEL_TIMEOUT)
        self.investigator_id = investigator_id
        self.nav_items: List[discord.ui.Item] = []      # row 4; a Pulp hero's steps replace them
        for s in STEPS:
            b = discord.ui.Button(label=label(STEP_NAV[s], ctx.lang, 80), row=4,
                                  style=discord.ButtonStyle.primary if s == step else discord.ButtonStyle.secondary,
                                  disabled=s == step)
            b.callback = self._goto(s)  # type: ignore[assignment]
            self.add_item(b)
            self.nav_items.append(b)
        sheet = discord.ui.Button(label=label("nav_sheet", ctx.lang, 80), emoji="📄", row=4,
                                  style=discord.ButtonStyle.secondary)
        sheet.callback = self._to_sheet  # type: ignore[assignment]
        self.add_item(sheet)
        self.nav_items.append(sheet)

    def t(self, code: str, **kw) -> str:
        return render(code, self.ctx.lang, **kw)

    def _goto(self, step: str):
        async def cb(interaction: discord.Interaction) -> None:
            await self.show(interaction, step)
        return cb

    async def show(self, interaction: discord.Interaction, step: Optional[str] = None, content: Optional[str] = None,
                   **state) -> None:
        """Draw a step in place. A state that carries unsaved values (UNSAVED) keeps this screen's revision with
        them, unless the caller gives ``rev`` (None after a write: the values were read again)."""
        if "rev" not in state and carries_unsaved(state):
            state["rev"] = getattr(self, "rev", None)
        try:
            embed, view = render_step(self.ctx, self.investigator_id, step, **state)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        await interaction.response.edit_message(content=content, embed=embed, view=view)

    def compare_first(self) -> None:
        """Before this screen checks the investigator's state on the way to a save, and before a form opened
        from it judges what was typed: StaleScreen when it is out of date (check_current), so that is what the
        player hears first (X2, Z2)."""
        with creation(self.ctx) as (_, svc):
            check_current(svc.conn, self.investigator_id, getattr(self, "rev", None))

    async def _to_sheet(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.views import refresh_panel
        await refresh_panel(interaction, self.ctx, self.investigator_id)

    def redraw(self) -> Tuple[discord.Embed, discord.ui.View]:
        """The current version of this screen after it was refused as out of date: the same step and place on
        it, every value read again from storage (nothing UNSAVED survives, so the new revision goes with
        values of that revision); where that step cannot be drawn now, the step the player has reached."""
        step, state = getattr(self, "drawn", (None, {}))
        try:
            return render_step(self.ctx, self.investigator_id, step,
                               **{k: v for k, v in state.items() if k not in UNSAVED})
        except CharacterError:
            return render_step(self.ctx, self.investigator_id)


# --- shared skill picker ---------------------------------------------------------------------

class PickerMixin:
    """Adds category select, skill select, search and paging to a StepView.

    Subclasses implement ``picker_navigate(interaction, category, query, page)``
    and ``picker_selected(interaction, skill_key)``.
    """

    ctx: Ctx

    def add_picker(self, pp: PickerPage, names: Dict[str, str], bases: Dict[str, Optional[int]],
                   placeholder: str, current: Optional[str] = None,
                   extra_desc: Optional[Dict[str, str]] = None, nav_row: int = 2,
                   multi: Optional[Tuple[Sequence[str], int]] = None) -> None:
        """``multi=(selected keys, max)`` turns the skill menu into a multi-select (grouped choices)."""
        lang = self.ctx.lang
        self.picker = pp
        self.multi = multi
        if pp.available > OPTIONS_PER_PAGE and pp.categories:
            cat = discord.ui.Select(
                placeholder=label("picker_category_ph", lang, 150, n=pp.available), row=0,
                options=[discord.SelectOption(label=f"{group_label(g, lang)} ({n})"[:100], value=g,
                                              default=g == pp.category) for g, n in pp.categories[:25]])
            cat.callback = self._on_category  # type: ignore[assignment]
            self.category_select = cat
            self.add_item(cat)  # type: ignore[attr-defined]
        if pp.keys:
            ph = placeholder + (render("picker_page_suffix", lang, p=pp.page + 1, pages=pp.pages)
                                if pp.pages > 1 else "")
            opts = []
            for k in pp.keys:
                desc = render("picker_option_desc", lang, base=bases.get(k) if bases.get(k) is not None else "?")
                if extra_desc and extra_desc.get(k):
                    desc += f" · {extra_desc[k]}"
                chosen = (k in multi[0]) if multi else k == current
                opts.append(discord.SelectOption(label=names.get(k, k)[:100], value=k, description=desc[:100],
                                                 default=chosen))
            if multi:
                sel = discord.ui.Select(placeholder=ph[:150], row=1, options=opts, min_values=0,
                                        max_values=max(1, min(len(opts), multi[1])))
            else:
                sel = discord.ui.Select(placeholder=ph[:150], row=1, options=opts)
            sel.callback = self._on_skill  # type: ignore[assignment]
            self.skill_select = sel
            self.add_item(sel)  # type: ignore[attr-defined]
        search = discord.ui.Button(label=label("btn_search", lang, 80), emoji="🔎", row=nav_row,
                                   style=discord.ButtonStyle.secondary)
        search.callback = self._on_search  # type: ignore[assignment]
        self.add_item(search)  # type: ignore[attr-defined]
        if pp.mode in ("category", "search"):
            clear = discord.ui.Button(label=label("btn_all_categories", lang, 80), row=nav_row,
                                      style=discord.ButtonStyle.secondary)
            clear.callback = self._on_clear  # type: ignore[assignment]
            self.add_item(clear)  # type: ignore[attr-defined]
        if pp.pages > 1:
            for code, delta in (("btn_prev_page", -1), ("btn_next_page", 1)):
                b = discord.ui.Button(label=label(code, lang, 80), row=3, style=discord.ButtonStyle.secondary,
                                      disabled=not (0 <= pp.page + delta < pp.pages))
                b.callback = self._on_page(delta)  # type: ignore[assignment]
                self.add_item(b)  # type: ignore[attr-defined]

    async def _on_category(self, interaction: discord.Interaction) -> None:
        await self.picker_navigate(interaction, category=self.category_select.values[0], query="", page=0)

    async def _on_skill(self, interaction: discord.Interaction) -> None:
        if getattr(self, "multi", None):
            await self.picker_selected_many(interaction, list(self.skill_select.values))
            return
        await self.picker_selected(interaction, self.skill_select.values[0])

    async def _on_search(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(SkillSearchModal(self))

    async def _on_clear(self, interaction: discord.Interaction) -> None:
        await self.picker_navigate(interaction, category=None, query="", page=0)

    def _on_page(self, delta: int):
        async def cb(interaction: discord.Interaction) -> None:
            pp = self.picker
            await self.picker_navigate(interaction, category=pp.category, query=pp.query, page=pp.page + delta)
        return cb

    async def picker_navigate(self, interaction: discord.Interaction, category: Optional[str], query: str,
                              page: int) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    async def picker_selected(self, interaction: discord.Interaction, skill_key: str) -> None:  # pragma: no cover
        raise NotImplementedError

    async def picker_selected_many(self, interaction: discord.Interaction,
                                   keys: List[str]) -> None:  # pragma: no cover
        raise NotImplementedError


class SkillSearchModal(discord.ui.Modal):
    def __init__(self, parent: PickerMixin):
        lang = parent.ctx.lang
        super().__init__(title=label("picker_search_title", lang, 45), timeout=PANEL_TIMEOUT)
        self.parent = parent
        self.query_input = _text(label("picker_search_label", lang, 45), getattr(parent.picker, "query", "") or None,
                                 required=True, max_length=40,
                                 placeholder=label("picker_search_example", lang, 100))
        self.add_item(self.query_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.parent.picker_navigate(interaction, category=None, query=self.query_input.value.strip(), page=0)

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:  # type: ignore[override]
        await self.parent.on_error(interaction, error, None)


def _picker_status(r: R, pp: PickerPage) -> str:
    if pp.mode == "search":
        return r.t("picker_results", query=pp.query, n=pp.total) if pp.total else \
            r.t("picker_no_results", query=pp.query)
    if pp.mode == "category":
        return r.t("picker_category_shown", name=group_label(pp.category, r.lang), n=pp.total)
    if pp.mode == "categories":
        return r.t("picker_hint_categories")
    return ""


# --- step: occupation ----------------------------------------------------------------

def _occupation_step(r: R, page: int = 0, query: str = "",
                     pending: Optional[object] = None) -> Tuple[discord.Embed, discord.ui.View]:
    """``pending``: the change awaiting confirmation: an occupation's id, or a homebrew one not made yet as
    ("homebrew", name, credit range, formula), what its form held (CreationService.create_homebrew)."""
    e = _base_embed(r, "occupation")
    occ = r.svc.occupation_of(r.inv)
    total = catalogue.count_visible(r.svc.conn, r.ctx.owner_id, query, ruleset=r.inv.ruleset)
    pages = max(1, -(-total // OPTIONS_PER_PAGE))
    page = min(max(0, page), pages - 1)
    found = catalogue.search(r.svc.conn, r.ctx.owner_id, query, OPTIONS_PER_PAGE, page * OPTIONS_PER_PAGE,
                             ruleset=r.inv.ruleset)
    if occ:
        e.description = r.t("occ_current", name=occupation_label(occ, r.lang))
        for name, value in occupation_detail(occ, r.names, r.lang):
            e.add_field(name=name[:256], value=value, inline=False)
    else:
        e.description = r.t("occ_intro")
    if query:
        e.description += "\n" + r.t("occ_search_result", query=query, n=total)
    if pending:
        if isinstance(pending, tuple):
            name = pending[1]
        else:
            target = catalogue.get(r.svc.conn, pending)
            name = occupation_name(target, r.lang) if target else "?"
        e.add_field(name=r.t("occ_confirm_title"), value=r.t("occ_confirm_body", name=name)[:1024], inline=False)
    return e, OccupationStepView(r.ctx, r.inv.id, found, page, pages, query, pending)


class OccupationStepView(StepView):
    def __init__(self, ctx: Ctx, investigator_id: int, found: List[catalogue.Occupation], page: int, pages: int,
                 query: str, pending: Optional[object]):
        super().__init__(ctx, investigator_id, "occupation")
        self.page, self.pages, self.query, self.pending = page, pages, query, pending
        lang = ctx.lang
        if found:
            sel = discord.ui.Select(
                placeholder=label("occ_placeholder", lang, 150, page=page + 1, pages=pages), row=0,
                options=[discord.SelectOption(
                    label=occupation_label(o, lang)[:100], value=str(o.id),
                    description=render("occ_option_desc", lang if lang != "both" else "en", min=o.credit_min,
                                       max=o.credit_max, formula=o.formula_text())[:100])
                    for o in found])
            sel.callback = self._on_pick  # type: ignore[assignment]
            self.sel = sel
            self.add_item(sel)
        for text, delta in (("◀", -1), ("▶", 1)):
            b = discord.ui.Button(label=text, row=1, style=discord.ButtonStyle.secondary,
                                  disabled=not (0 <= page + delta < pages))
            b.callback = self._page(delta)  # type: ignore[assignment]
            self.add_item(b)
        search = discord.ui.Button(label=label("btn_search", lang, 80), emoji="🔎", row=1,
                                   style=discord.ButtonStyle.secondary)
        search.callback = self._search  # type: ignore[assignment]
        self.add_item(search)
        custom = discord.ui.Button(label=label("btn_custom", lang, 80), emoji="✏️", row=1,
                                   style=discord.ButtonStyle.secondary)
        custom.callback = self._custom  # type: ignore[assignment]
        self.add_item(custom)
        if pending:
            ok = discord.ui.Button(label=label("btn_confirm_change", lang, 80), row=2,
                                   style=discord.ButtonStyle.danger)
            ok.callback = self._confirm  # type: ignore[assignment]
            cancel = discord.ui.Button(label=label("btn_cancel", lang, 80), row=2,
                                       style=discord.ButtonStyle.secondary)
            cancel.callback = self._page(0)  # type: ignore[assignment]
            self.add_item(ok)
            self.add_item(cancel)

    def _page(self, delta: int):
        async def cb(interaction: discord.Interaction) -> None:
            await self.show(interaction, "occupation", page=self.page + delta, query=self.query)
        return cb

    async def _on_pick(self, interaction: discord.Interaction) -> None:
        await self.choose(interaction, int(self.sel.values[0]), force=False)

    async def _confirm(self, interaction: discord.Interaction) -> None:
        if isinstance(self.pending, tuple):              # a homebrew occupation: made and set now, at once (R6)
            await make_homebrew(self, interaction, *self.pending[1:], force=True)
            return
        await self.choose(interaction, int(self.pending), force=True)  # type: ignore[arg-type]

    async def choose(self, interaction: discord.Interaction, occupation_id: int, force: bool) -> None:
        try:
            with creation(self.ctx) as (_, svc):
                inv = svc.set_occupation(self.ctx.owner_id, self.investigator_id, occupation_id, force=force,
                                         expect_rev=self.rev)
                next_step = svc.next_step(inv)
                occ = svc.occupation_of(inv)
        except InvalidState as e:
            if getattr(e.args[0] if e.args else None, "code", None) == "confirm_occupation_change":
                await self.show(interaction, "occupation", page=self.page, query=self.query, pending=occupation_id)
                return
            await reply_error(interaction, e, self.ctx)
            return
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        name = occupation_name(occ, self.ctx.lang) if occ else inv.occupation
        await self.show(interaction, next_step, content=self.t("occ_set", name=name))

    async def _search(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(OccupationSearchModal(self))

    async def _custom(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(HomebrewModal(self))


class OccupationSearchModal(discord.ui.Modal):
    def __init__(self, parent: OccupationStepView):
        lang = parent.ctx.lang
        super().__init__(title=label("occ_search_title", lang, 45), timeout=PANEL_TIMEOUT)
        self.parent = parent
        self.query_input = _text(label("occ_search_label", lang, 45), parent.query, max_length=40,
                                 placeholder=label("occ_search_example", lang, 100))
        self.add_item(self.query_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.parent.show(interaction, "occupation", page=0, query=self.query_input.value.strip())

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:  # type: ignore[override]
        await self.parent.on_error(interaction, error, None)


async def make_homebrew(parent: OccupationStepView, interaction: discord.Interaction, name: str, credit: str,
                        formula: str, force: bool = False) -> None:
    """The homebrew form's save, and its confirmation's: nothing is written until the player confirms when
    picks or occupation points would go (X5); the confirmation carries what the form held and names it."""
    try:
        with creation(parent.ctx) as (_, svc):
            inv = svc.create_homebrew(parent.ctx.owner_id, parent.investigator_id, name, credit, formula,
                                      force=force, expect_rev=parent.rev)
    except InvalidState as e:
        held = getattr(e, "homebrew", None)
        if getattr(e.args[0] if e.args else None, "code", None) == "confirm_occupation_change" and held:
            # picks or occupation points would go: the ordinary confirmation, naming the new occupation (R6)
            await parent.show(interaction, "occupation", page=parent.page, query=parent.query,
                              pending=("homebrew", *held))
            return
        await reply_error(interaction, e, parent.ctx)
        return
    except CharacterError as e:
        await reply_error(interaction, e, parent.ctx)
        return
    await parent.show(interaction, "choices", content=render("hb_created", parent.ctx.lang, name=inv.occupation))


class HomebrewModal(discord.ui.Modal):
    def __init__(self, parent: OccupationStepView):
        lang = parent.ctx.lang
        super().__init__(title=label("hb_title", lang, 45), timeout=PANEL_TIMEOUT)
        self.parent = parent
        self.name_input = _text(label("hb_label_name", lang, 45), required=True, max_length=64)
        self.credit_input = _text(label("hb_label_credit", lang, 45), required=True, max_length=7,
                                  placeholder="10-40")
        self.formula_input = _text(label("hb_label_formula", lang, 45), "EDU*4", required=True, max_length=20,
                                   placeholder="EDU*4 / EDU*2+DEX*2")
        for item in (self.name_input, self.credit_input, self.formula_input):
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        self.parent.compare_first()                       # Z2: out of date before what was typed is judged
        await make_homebrew(self.parent, interaction, self.name_input.value, self.credit_input.value,
                            self.formula_input.value)

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:  # type: ignore[override]
        await self.parent.on_error(interaction, error, None)


# --- step: choices ----------------------------------------------------------------------
#
# One panel per choice *group* (an occupation slot such as "any two other skills"). The
# player ticks skills in a multi-select — across categories, search results and pages.
# Ticks that fill the group are saved at once unless saving would return occupation points;
# a partly filled group, or a change that returns points (shown first), waits for
# **Save choices**. Switching group discards unsaved ticks.

def choice_slots(occ) -> List[int]:
    """Slots holding choices: every choose/any slot, and a fixed slot naming a family's own skill
    (Other Language: the hero names the language)."""
    return [i for i, s in enumerate(occ.slots) if is_choice(s)]


def _choices_step(r: R, group: Optional[int] = None, draft: Optional[Sequence[str]] = None,
                  category: Optional[str] = None, query: str = "", page: int = 0,
                  pos: Optional[int] = None, naming: Optional[str] = None, named_specs: Pending = (),
                  queue: Sequence[str] = (), before: Optional[Sequence[str]] = None
                  ) -> Tuple[discord.Embed, discord.ui.View]:
    """``named_specs``: specializations named for the draft and not saved yet; ``queue``: family skills ticked
    together with ``naming``, named next, in order (docs/PULP.md "Specializations"); ``before``: the draft as it
    was before that tick, which Back on a naming screen returns to (the whole tick is abandoned)."""
    occ = r.svc.occupation_of(r.inv)
    slots = choice_slots(occ)
    picks = load_picks(r.svc.conn, r.inv.id)
    e = _base_embed(r, "choices", "footer_choices")     # ticks are not saved as they are made (see above)
    if not slots:
        e.description = r.t("choices_none", occ=occupation_label(occ, r.lang))
        return e, ChoicesStepView(r.ctx, r.inv.id, [], 0, None, (), (), r.names, {}, 0)
    if group is None and pos is not None:            # old callers: a pick position
        positions = pick_positions(occ)
        group = slots.index(positions[min(max(0, pos), len(positions) - 1)][0])
    if group is None:                                # first group with an empty pick
        group = next((g for g, i in enumerate(slots)
                      if any((i, p) not in picks for p in range(choice_count(occ.slots[i])))), 0)
    group = min(max(0, group), len(slots) - 1)
    slot_i = slots[group]
    slot = occ.slots[slot_i]
    count = choice_count(slot)
    saved = tuple(picks[(slot_i, p)] for p in range(count) if (slot_i, p) in picks)
    draft = tuple(saved if draft is None else draft)
    named_specs = _merge_pending(named_specs, (), draft)
    if named_slot(slot):                             # Other Language and the like: named, never ticked
        naming = slot.options[0]
    # options: everything this slot allows that no other slot (or a fixed skill) uses, and the
    # specializations already picked or ticked here
    options = r.svc.pick_options(r.inv, slot_i, 0)
    options = list(dict.fromkeys([*options, *[k for k in (*saved, *draft) if k not in options]]))
    pp = picker_page(options, build_search_index(r.svc.conn), category, query, page,
                     keep_order=slot.kind == "choose")
    refunds: List[Tuple[str, int]] = []
    if draft != saved:
        try:
            _, refunds = r.svc.preview_slot_picks(r.inv, slot_i, draft, named_specs)
        except CharacterError:
            refunds = []
    bases = skill_bases(r.svc.conn, r.inv)
    for key, family, _, *base in named_specs:            # named, not saved yet: the base given, else the family's
        bases.setdefault(key, base[0] if base else bases.get(family))
    positions = pick_positions(occ)
    done = sum(1 for p in positions if p in picks)
    lines = [r.t("choices_header", occ=occupation_label(occ, r.lang), done=done, total=len(positions),
                 left=len(positions) - done), "",
             choices_text(occ, picks, r.names, current=(slot_i, 0) if count == 1 else None, lang=r.lang), "",
             r.t("group_title", i=group + 1, n=len(slots), slot=slot_text(slot, r.names, r.lang))]
    chosen = ", ".join(r.names.get(k, k) for k in draft)
    lines.append(r.t("group_selected", k=len(draft), n=count, skills=chosen) if draft
                 else r.t("group_selected_none"))
    lines.append(r.t("group_unsaved") if draft != saved else r.t("group_saved_state") if saved else "")
    for skill, points in refunds:
        lines.append("↩️ " + r.t("group_refund", skill=r.names.get(skill, skill), points=points))
    if naming:                                       # the naming screen (docs/PULP.md "Specializations")
        lines += ["", *spec_lines(r, naming, "spec_intro_choice")]
        e.description = "\n".join(x for x in lines if x is not None)[:4096]
        return e, ChoiceSpecView(r.ctx, r.inv.id, naming, spec_options(r, naming), slots, group, draft, saved,
                                 count, back=not named_slot(slot), named_specs=named_specs, queue=queue, refunds=refunds,
                                 before=before)
    status = _picker_status(r, pp)
    if status:
        lines += ["", status]
    e.description = "\n".join(x for x in lines if x is not None)[:4096]
    return e, ChoicesStepView(r.ctx, r.inv.id, slots, group, pp, draft, saved, r.names,
                              bases, count, named_specs=named_specs, refunds=refunds)


class ChoicesStepView(PickerMixin, StepView):
    def __init__(self, ctx: Ctx, investigator_id: int, slots: List[int], group: int, pp: Optional[PickerPage],
                 draft: Sequence[str], saved: Sequence[str], names: Dict[str, str],
                 bases: Dict[str, Optional[int]], count: int, named_specs: Pending = (),
                 refunds: Sequence[Tuple[str, int]] = ()):
        StepView.__init__(self, ctx, investigator_id, "choices")
        self.slots, self.group, self.draft, self.saved, self.count = slots, group, tuple(draft), tuple(saved), count
        self.named_specs, self.refunds = tuple(named_specs), tuple(refunds)    # refunds: as shown for this draft
        lang = ctx.lang
        if pp is not None:
            self.add_picker(pp, names, bases, label("group_ph", lang, 120, i=group + 1, n=len(slots), k=count),
                            multi=(self.draft, count))
        if len(slots) > 1:
            for code, target in (("btn_prev_group", group - 1), ("btn_next_group", group + 1)):
                b = discord.ui.Button(label=label(code, lang, 80), row=2, style=discord.ButtonStyle.secondary,
                                      disabled=not 0 <= target < len(slots))
                b.callback = self._goto_group(target)  # type: ignore[assignment]
                self.add_item(b)
        if slots:
            self.save_button = discord.ui.Button(label=label("btn_save_group", lang, 80), emoji="✅", row=3,
                                                 style=discord.ButtonStyle.success,
                                                 disabled=self.draft == self.saved)
            self.save_button.callback = self._save  # type: ignore[assignment]
            self.add_item(self.save_button)
            self.clear_button = discord.ui.Button(label=label("btn_clear_group", lang, 80), row=3,
                                                  style=discord.ButtonStyle.secondary, disabled=not self.draft)
            self.clear_button.callback = self._clear  # type: ignore[assignment]
            self.add_item(self.clear_button)

    def _state(self, **kw):
        pp = getattr(self, "picker", None)
        state = {"group": self.group, "draft": self.draft, "category": pp.category if pp else None,
                 "query": pp.query if pp else "", "page": pp.page if pp else 0, "named_specs": self.named_specs}
        state.update(kw)
        return state

    def _goto_group(self, target: int):
        async def cb(interaction: discord.Interaction) -> None:
            await self.show(interaction, "choices", group=target)
        return cb

    async def picker_navigate(self, interaction: discord.Interaction, category: Optional[str], query: str,
                              page: int) -> None:
        await self.show(interaction, "choices", **self._state(category=category, query=query, page=page))

    async def picker_selected_many(self, interaction: discord.Interaction, keys: List[str]) -> None:
        """Ticks on this page replace this page's part of the draft; the rest of the draft stays."""
        on_page = set(self.picker.keys)
        new = [k for k in self.draft if k not in on_page] + [k for k in self.picker.keys if k in keys]
        families = [k for k in new if specs.is_family(k)]
        if families:                 # a family's own skill is not a pick: name each one ticked, in order
            kept = tuple(k for k in new if not specs.is_family(k))
            await self.show(interaction, "choices", **self._state(draft=kept, naming=families[0],
                                                                  queue=tuple(families[1:]), before=self.draft))
            return
        if len(new) > self.count:
            await reply_error(interaction, InvalidState(Msg("group_too_many", n=self.count)), self.ctx)
            return
        if len(new) == self.count and tuple(new) != self.saved:     # a full group: a save, unless it returns points
            self.compare_first()
            if self.refunds_for(new) == []:
                await self.save_group(interaction, new, [])
                return
        await self.show(interaction, "choices", **self._state(draft=tuple(new)))

    def refunds_for(self, keys: Sequence[str], named_specs: Optional[Sequence[Tuple[str, str, str]]] = None
                    ) -> Optional[List[Tuple[str, int]]]:
        """Occupation points saving ``keys`` would return; None when the group cannot be saved as it is
        (the draft is shown, and Save choices reports why)."""
        try:
            with creation(self.ctx) as (inv_svc, svc):
                inv = inv_svc.get(self.ctx.owner_id, self.investigator_id)
                return svc.preview_slot_picks(inv, self.slots[self.group], keys,
                                              self.named_specs if named_specs is None else named_specs)[1]
        except CharacterError:
            return None

    async def picker_selected(self, interaction: discord.Interaction, skill_key: str) -> None:
        await self.picker_selected_many(interaction, [skill_key])

    async def _clear(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "choices", **self._state(draft=()))

    async def _save(self, interaction: discord.Interaction) -> None:
        await self.save_group(interaction, self.draft, self.refunds)     # what the screen showed

    async def save_group(self, interaction: discord.Interaction, keys: Sequence[str],
                         shown_refunds: Optional[Sequence[Tuple[str, int]]] = None,
                         named_specs: Optional[Sequence[Tuple[str, str, str]]] = None) -> None:
        """Save the group. ``shown_refunds``: the refund the player saw (or [] for a save made without
        showing one); the service saves only when the saved state still gives exactly that (F5)."""
        if tuple(keys) == self.saved:
            await self.show(interaction, "choices", content=self.t("group_unchanged"), **self._state())
            return
        slot_i = self.slots[self.group]
        named_specs = _merge_pending(self.named_specs if named_specs is None else named_specs, (), keys)
        expect = None if shown_refunds is None else (self.saved, list(shown_refunds))
        try:
            with creation(self.ctx) as (inv_svc, svc):
                svc.set_slot_picks(self.ctx.owner_id, self.investigator_id, slot_i, list(keys), pending=named_specs,
                                   expect=expect, expect_rev=self.rev)
                inv = inv_svc.get(self.ctx.owner_id, self.investigator_id)
                occ = svc.occupation_of(inv)
                picks = load_picks(svc.conn, inv.id)
                names = skill_names(svc.conn, self.ctx.lang)
        except ChoicesChanged as e:         # shown again with the numbers as they are now; nothing saved
            await self.show(interaction, "choices", content=error_text(e, self.ctx),
                            **self._state(draft=tuple(keys), named_specs=named_specs, naming=None, queue=()))
            return
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        saved = self.t("group_saved_msg", skills=", ".join(names.get(k, k) for k in keys) or "—")
        open_groups = [g for g, i in enumerate(self.slots)
                       if any((i, p) not in picks for p in range(choice_count(occ.slots[i])))]
        if not open_groups:
            await self.show(interaction, "allocation", content=saved + "\n" + self.t("choices_done"))
            return
        if self.group in open_groups:                # partly filled: stay here
            await self.show(interaction, "choices", content=saved, group=self.group)
            return
        later = [g for g in open_groups if g > self.group]
        await self.show(interaction, "choices", content=saved, group=(later or open_groups)[0])

    async def apply_pick(self, interaction: discord.Interaction, skill_key: str) -> None:
        """Add one skill to this group and save it (used by commands and tests)."""
        keys = [k for k in self.draft if k != skill_key] + [skill_key]
        if len(keys) > self.count:
            keys = keys[-self.count:]
        await self.save_group(interaction, keys)


# --- naming a specialization (cocbot.specializations; docs/PULP.md "Specializations") -------------
#
# One screen for every place a family's own skill (Language, Pilot, Survival, Lore) has to be named:
# a menu of the specializations already named (the hero's own first) and the book's suggestions, and
# **Type another…** for a new name. What happens to the one chosen depends on where the screen was
# opened: an occupation choice (ChoiceSpecView), personal interest points (InterestSpecView) or archetype
# points (ArchetypeSpecView).

def spec_options(r: R, family: str) -> List[Tuple[str, str]]:
    """(label, description) for the naming menu, at most 25."""
    mine = set(specs.held(r.svc.conn, r.inv.id))
    suggested = {specs.key_for(family, s) for s in specs.suggestions(family)}
    out = []
    for text, key in specs.name_options(r.svc.conn, family, r.inv.id):
        code = ("spec_opt_yours" if key in mine else "spec_opt_suggested" if key is None or key in suggested
                else "spec_opt_named")
        out.append((text, r.lbl(code, 100)))
    return out


def spec_lines(r: R, family: str, intro: str) -> List[str]:
    lines = [f"**{r.t('spec_title', skill=family)}**", r.t(intro), r.t("spec_intro")]
    if not specs.children(r.svc.conn, family) and not specs.suggestions(family):
        lines.append(r.t("spec_none_yet"))
    return lines


class SpecNameView(StepView):
    """The naming menu and the **Type another…** button; subclasses say what choosing one does (``use``)."""

    two_fields = False             # the typed form also asks for interest points

    def __init__(self, ctx: Ctx, investigator_id: int, step: str, family: str, options: Sequence[Tuple[str, str]]):
        super().__init__(ctx, investigator_id, step)
        self.family = family
        lang = ctx.lang
        if options:
            self.spec_select = discord.ui.Select(
                placeholder=label("spec_select_ph", lang, 150), row=0,
                options=[discord.SelectOption(label=text[:100], value=text[:100], description=desc[:100])
                         for text, desc in list(options)[:OPTIONS_PER_PAGE]])
            self.spec_select.callback = self._on_select  # type: ignore[assignment]
            self.add_item(self.spec_select)
        self.type_button = discord.ui.Button(label=label("spec_btn_type", lang, 80), emoji="✏️", row=1,
                                             style=discord.ButtonStyle.primary)
        self.type_button.callback = self._on_type  # type: ignore[assignment]
        self.add_item(self.type_button)

    def add_back(self, callback) -> None:
        self.back_button = discord.ui.Button(label=label("btn_back", self.ctx.lang, 80), emoji="↩️", row=1,
                                             style=discord.ButtonStyle.secondary)
        self.back_button.callback = callback  # type: ignore[assignment]
        self.add_item(self.back_button)

    async def _on_select(self, interaction: discord.Interaction) -> None:
        await self.named(interaction, self.spec_select.values[0])

    async def _on_type(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(SpecNameModal(self))

    async def named(self, interaction: discord.Interaction, text: str, points: Optional[str] = None,
                    base: Optional[str] = None) -> None:
        """Check the name (nothing is written: the definition is made by the service call that saves the
        pick or the points using it) and hand on (key, family, stored label[, base]). A name that leads to a
        fixed skill (Photography in Art/Craft; any skill in Custom skill) hands on that skill, nothing to define.
        ``base``: typed with a new name in a TYPED_BASE family; an existing one keeps its own."""
        try:
            with creation(self.ctx) as (_, svc):
                key, label_text, exists = specs.prepare(svc.conn, self.family, text)
                if specs.family_of(key) is None:
                    self.pending_name = skill_names(svc.conn, self.ctx.lang).get(key, label_text)
                    pend: Pending = ()
                else:
                    self.pending_name = pending_name(svc.conn, self.ctx.lang, self.family, label_text)
                    pend = ((key, self.family, label_text),)
                    if self.family in specs.TYPED_BASE:
                        row = svc.conn.execute("SELECT base FROM skill_defs WHERE key = ?", (key,)).fetchone()
                        given = base if base is not None and base.strip() else specs.TYPED_BASE[self.family]
                        if row is None and given is None:
                            raise InvalidState(Msg("spec_base_needed", skill=self.family))
                        pend = ((key, self.family, label_text, int(row[0]) if row else specs.clean_base(given)),)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        await self.use(interaction, key, points, pend)

    async def use(self, interaction: discord.Interaction, key: str, points: Optional[str],
                  pend: Pending) -> None:  # pragma: no cover - overridden
        raise NotImplementedError


class SpecNameModal(discord.ui.Modal):
    """**Type another…**: the name (the book's suggestions, or an example, as the placeholder); from the
    Interest picker also the interest points, so one submission does both."""

    def __init__(self, parent: SpecNameView):
        lang = parent.ctx.lang
        super().__init__(title=label("spec_modal_title", lang, 45), timeout=PANEL_TIMEOUT)
        self.parent = parent
        sug = specs.suggestions(parent.family)
        example = "spec_example_language" if parent.family == "language_foreign" else f"b2_example_{parent.family}"
        ph = ", ".join(sug) if sug else label(example, "en" if lang == "both" else lang, 100)
        self.name_input = _text(label("spec_modal_label", lang, 45), None, required=True,
                                max_length=specs.LABEL_MAX, placeholder=ph[:100])
        self.add_item(self.name_input)
        self.base_input = None                            # a new Fighting, Firearms or custom skill: its base
        if parent.family in specs.TYPED_BASE:
            default = specs.TYPED_BASE[parent.family]
            self.base_input = _text(label("b2_base_label", lang, 45), None, required=False, max_length=2,
                                    placeholder=label("b2_base_ph" if default is None else "b2_base_ph_default",
                                                      lang, 100, n=default))
            self.add_item(self.base_input)
        self.points_input = None
        if parent.two_fields:
            set_mode = getattr(parent, "mode", MODE_SET) == MODE_SET
            self.points_input = _text(label("spec_modal_points", lang, 45), None, max_length=3 if set_mode else 4,
                                      placeholder=label("field_ph_set" if set_mode else "field_ph_add", lang, 100))
            self.add_item(self.points_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        self.parent.compare_first()                       # Z2: out of date before what was typed is judged
        await self.parent.named(interaction, self.name_input.value,
                                None if self.points_input is None else (self.points_input.value or ""),
                                None if self.base_input is None else (self.base_input.value or ""))

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:  # type: ignore[override]
        await self.parent.on_error(interaction, error, None)


class ChoiceSpecView(SpecNameView):
    """Choices step: the specialization named is this group's pick. It is saved at once unless saving
    would return occupation points (then **Save choices**), the rule of the other groups."""

    def __init__(self, ctx: Ctx, investigator_id: int, family: str, options: Sequence[Tuple[str, str]],
                 slots: List[int], group: int, draft: Sequence[str], saved: Sequence[str], count: int,
                 back: bool = False, named_specs: Pending = (), queue: Sequence[str] = (),
                 refunds: Sequence[Tuple[str, int]] = (), before: Optional[Sequence[str]] = None):
        super().__init__(ctx, investigator_id, "choices", family, options)
        self.slots, self.group, self.draft, self.saved, self.count = slots, group, tuple(draft), tuple(saved), count
        self.named_specs, self.queue, self.refunds = tuple(named_specs), tuple(queue), tuple(refunds)
        self.before = None if before is None else tuple(before)     # the draft before the tick (Back)
        lang = ctx.lang
        if back:                                  # opened by ticking the family in a group: back to its menu
            self.add_back(self._back)
        if len(slots) > 1:
            for code, target in (("btn_prev_group", group - 1), ("btn_next_group", group + 1)):
                b = discord.ui.Button(label=label(code, lang, 80), row=2, style=discord.ButtonStyle.secondary,
                                      disabled=not 0 <= target < len(slots))
                b.callback = self._goto_group(target)  # type: ignore[assignment]
                self.add_item(b)
        # opened by ticking (back): the selection is saved only once every family ticked is named (G4)
        self.save_button = discord.ui.Button(label=label("btn_save_group", lang, 80), emoji="✅", row=3,
                                             style=discord.ButtonStyle.success,
                                             disabled=self.draft == self.saved or back)
        self.save_button.callback = self._save  # type: ignore[assignment]
        self.add_item(self.save_button)

    # the Choices step's own rules for saving a group (the view supplies slots, group, saved, _state)
    compare_first = ChoicesStepView.compare_first
    refunds_for = ChoicesStepView.refunds_for
    save_group = ChoicesStepView.save_group

    def _state(self, **kw):
        state = {"group": self.group, "draft": self.draft, "named_specs": self.named_specs, "before": self.before}
        state.update(kw)
        return state

    def _goto_group(self, target: int):
        async def cb(interaction: discord.Interaction) -> None:
            await self.show(interaction, "choices", group=target)
        return cb

    async def _back(self, interaction: discord.Interaction) -> None:
        """Back abandons the whole tick that opened the naming: every family ticked with it, the names given
        to the ones before it, and the other skills ticked with it; the draft is as it was before the tick."""
        draft = self.draft if self.before is None else self.before
        await self.show(interaction, "choices", **self._state(draft=draft, before=None))

    async def _save(self, interaction: discord.Interaction) -> None:
        await self.save_group(interaction, self.draft, self.refunds)

    async def use(self, interaction: discord.Interaction, key: str, points: Optional[str], pend: Pending) -> None:
        new = tuple(k for k in self.draft if k != key) + (key,)
        if len(new) > self.count:
            if self.count == 1:
                new = (key,)
            else:
                await reply_error(interaction, InvalidState(Msg("group_too_many", n=self.count)), self.ctx)
                return
        named_specs = _merge_pending(self.named_specs, pend, new)
        name = self.pending_name
        content = self.t("spec_named_msg", skill={"en": name, "zh": name})
        if self.queue:               # more family skills were ticked with this one: name the next (F6)
            await self.show(interaction, "choices", content=content,
                            **self._state(draft=new, named_specs=named_specs, naming=self.queue[0], queue=self.queue[1:]))
            return
        if len(new) == self.count and new != self.saved:            # a full group: a save, unless it returns points
            self.compare_first()
            if self.refunds_for(new, named_specs) == []:
                await self.save_group(interaction, new, [], named_specs)
                return
        await self.show(interaction, "choices", content=content, **self._state(draft=new, named_specs=named_specs))


class InterestSpecView(SpecNameView):
    """Interest picker: a listed specialization opens the interest-points form for it; a typed one is
    named and given its points in one form."""

    two_fields = True

    def __init__(self, ctx: Ctx, investigator_id: int, family: str, options: Sequence[Tuple[str, str]],
                 alloc_page: int, mode: str, left: Tuple[Optional[int], Optional[int]],
                 points: Dict[str, Tuple[int, int]], names: Dict[str, str], origin: str = "overview",
                 last: Optional[str] = None, picker_state: Optional[dict] = None):
        super().__init__(ctx, investigator_id, "allocation", family, options)
        self.alloc_page, self.mode, self.left, self.points, self.names = alloc_page, mode, left, points, names
        self.origin, self.last, self.picker_state = origin, last, dict(picker_state or {})
        self.named_specs: Pending = ()
        self.add_back(self._back)

    async def _back(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", page=self.alloc_page, mode=self.mode, picking=True,
                        origin=self.origin, last=self.last, **self.picker_state)

    async def use(self, interaction: discord.Interaction, key: str, points: Optional[str], pend: Pending) -> None:
        with creation(self.ctx) as (_, svc):
            self.names = skill_names(svc.conn, self.ctx.lang)
        self.names.setdefault(key, self.pending_name)
        self.named_specs = tuple(pend)          # defined by the save that gives it points, not before
        if points is None:
            await interaction.response.send_modal(InterestPointsModal(self, key))   # type: ignore[arg-type]
            return
        current = self.points.get(key, (0, 0))[1]
        if signed_in_set(points, self.mode):
            await self.submit_batch(interaction, {}, [Msg("batch_signed_in_set", skill=key, text=points.strip())],
                                    skill_key=key)
            return
        try:
            value = parse_points(points, self.mode, current)
        except ValueError as e:
            await self.submit_batch(interaction, {}, [Msg("batch_bad_number", skill=key, text=str(e))], skill_key=key)
            return
        await self.submit_batch(interaction, {} if value is None else {key: (None, value)}, [], skill_key=key)

    async def submit_batch(self, interaction: discord.Interaction,
                           proposals: Dict[str, Tuple[Optional[int], Optional[int]]],
                           parse_errors: List[Msg], skill_key: Optional[str] = None) -> None:
        await submit_batch(self, interaction, proposals, parse_errors, self.alloc_page, self.mode,
                           screen="interest", selected=skill_key, last=skill_key or self.last,
                           named_specs=self.named_specs)


class ArchetypeSpecView(SpecNameView):
    """Archetype points: the specialization named is listed on the archetype points screen (carried in
    that screen's state) until points are saved on it."""

    def __init__(self, ctx: Ctx, investigator_id: int, family: str, options: Sequence[Tuple[str, str]],
                 apage: int, alloc_page: int, mode: str, named: Sequence[str], named_specs: Pending = ()):
        super().__init__(ctx, investigator_id, "allocation", family, options)
        self.apage, self.alloc_page, self.mode, self.named_keys = apage, alloc_page, mode, tuple(named)
        self.named_specs = tuple(named_specs)
        self.add_back(self._back)

    async def _back(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", screen="archetype", apage=self.apage, page=self.alloc_page,
                        mode=self.mode, named=self.named_keys, named_specs=self.named_specs)

    async def use(self, interaction: discord.Interaction, key: str, points: Optional[str], pend: Pending) -> None:
        named = tuple(dict.fromkeys((*self.named_keys, key)))
        name = self.pending_name
        await self.show(interaction, "allocation", screen="archetype", page=self.alloc_page, mode=self.mode,
                        named=named, named_specs=_merge_pending(self.named_specs, pend, named), focus=key,
                        content=self.t("spec_named_msg", skill={"en": name, "zh": name}))


# --- step: allocation -----------------------------------------------------------------

def _allocation_step(r: R, page: int = 0, mode: Optional[str] = None, picking: bool = False,
                     category: Optional[str] = None, query: str = "", ppage: int = 0,
                     screen: str = "overview", selected: Optional[str] = None, last: Optional[str] = None,
                     confirm_remove: bool = False, origin: str = "overview", apage: int = 0,
                     naming: Optional[str] = None, named: Sequence[str] = (), focus: Optional[str] = None,
                     named_specs: Pending = (),
                     ) -> Tuple[discord.Embed, discord.ui.View]:
    check = r.svc.check_for(r.inv)
    mode = point_mode(r.ctx, mode)            # the player's mode, also after going to another step and back
    if screen == "package":                   # lane X: the experience package and its points
        from apps.discord_bot import experience_views
        if naming:
            return experience_views.naming_screen(r, check, naming, apage, page, mode, named, named_specs)
        return experience_views.package_screen(r, check, apage, page, mode, named=named, focus=focus,
                                               named_specs=named_specs)
    if screen == "archetype":                 # Pulp archetype points (docs/PULP.md 1.13)
        from apps.discord_bot.pulp_creation_views import archetype_points_screen
        if naming:
            e = _base_embed(r, "allocation")
            e.description = "\n".join(spec_lines(r, naming, "spec_intro_arch"))[:4096]
            return e, ArchetypeSpecView(r.ctx, r.inv.id, naming, spec_options(r, naming), apage, page, mode, named,
                                        named_specs)
        return archetype_points_screen(r, check, apage, page, mode, named=named, focus=focus, named_specs=named_specs)
    left = (check.occupation_remaining, check.interest_remaining)
    if picking and naming:                    # a family's own skill picked for interest points: name it
        e = _base_embed(r, "allocation")
        e.description = (budget_line(check, r.lang, r.inv.is_pulp, _archetype_name(r.inv)) + "\n\n"
                         + "\n".join(spec_lines(r, naming, "spec_intro_interest")))[:4096]
        return e, InterestSpecView(r.ctx, r.inv.id, naming, spec_options(r, naming), page, mode, left,
                                   load_points(r.svc.conn, r.inv.id), r.names, origin, last,
                                   {"category": category, "query": query, "ppage": ppage, "named_specs": named_specs})
    if picking:
        return _interest_picker_step(r, check, mode, page, category, query, ppage, origin, last, named_specs)
    if screen == "interest":
        return _interest_screen(r, check, mode, page, selected, last, confirm_remove, named_specs)
    pages, _ = allocation_pages(check)
    page = min(max(0, page), len(pages) - 1)
    e = _base_embed(r, "allocation")
    pulp = r.inv.is_pulp
    occ = r.svc.occupation_of(r.inv)
    # Pulp heroes have no 99 cap at creation (docs/PULP.md 1.15), so their help text does not state one
    cap = r.svc.creation_cap(r.inv)          # lane Ha: the campaign's cap in force says itself (7e: within 99)
    common = (r.t("ha_alloc_how_common_cap", cap=cap.value, campaign=cap.campaign)
              if cap is not None and (pulp or cap.value < 99)
              else r.t("alloc_how_common_pulp" if pulp else "alloc_how_common"))
    how = (r.t("alloc_how_set" if mode == MODE_SET else "alloc_how_add") + " " + r.t("alloc_how_together") + "\n"
           + common)[:1024]
    form_mark, occ_mark, _ = skills_panel.marks(r.lang)
    key = r.t("sp_legend_marks", occ=occ_mark, form=form_mark, p=page + 1, pages=len(pages))
    if r.lang == "en":                        # the letters and the short Credit name belong to the English table
        key += "\n" + r.t("sp_legend_points_pulp" if pulp else "sp_legend_points")
        if occ is not None:
            key += " " + r.t("sp_legend_credit", lo=occ.credit_min, hi=occ.credit_max)
    key = key[:1024]
    budgets = budget_line(check, r.lang, pulp, _archetype_name(r.inv))
    full = show_all_skills(r.ctx)
    e.add_field(name=r.t("sp_key_field")[:256], value=key, inline=False)
    e.add_field(name=r.t("alloc_how_field")[:256], value=how, inline=False)
    alts = alternative_stats(occ)
    stat_options = []
    if alts:
        suggested = suggested_stat(occ, r.inv.characteristics)
        chosen = r.inv.skill_point_stat if r.inv.skill_point_stat in alts else None
        mult = next(t["mult"] for t in occ.skill_points if len(t["stats"]) > 1)
        for s in alts:
            v = r.inv.characteristics.get(s)
            text = r.t("stat_option", stat=s, mult=mult, value=v * mult if v is not None else "?")
            if s == suggested:
                text += render("stat_suggested", r.lang if r.lang != "both" else "en")
            stat_options.append((s, text, s == (chosen or suggested)))
        e.add_field(name=r.t("formula_field")[:256], value=(
            r.t("formula_choose", formula=occ.formula_text())
            + (r.t("formula_chosen", stat=chosen) if chosen else r.t("formula_suggested", stat=suggested)))[:1024],
            inline=False)
    # One list of skills, as on a paper sheet (cocbot.ui.skills_panel): under the budgets, running on into
    # fields placed before the others when it is long. Everything else is in the embed already, so the
    # room left is known (PANEL_FIELDS continuation names are allowed for).
    more = r.t("sp_continued")[:256]
    blocks = _skills_blocks(r, check, occ, full, [row.key for row in pages[page]],
                            limits=(4096 - len(budgets) - 2,) + (1024,) * PANEL_FIELDS,
                            total=EMBED_ROOM - len(e) - len(budgets) - 2 - PANEL_FIELDS * len(more))
    e.description = (budgets + "\n\n" + blocks[0])[:4096]
    for n, extra in enumerate(blocks[1:]):
        e.insert_field_at(n, name=more, value=extra, inline=False)
    editable = sorted((row for row in check.rows if row.is_occupation_skill or row.interest_points),
                      key=lambda row: (not row.is_occupation_skill, r.names.get(row.key, row.key)))
    return e, AllocationStepView(r.ctx, r.inv.id, [row.key for row in pages[page]], page, len(pages), r.names,
                                 {row.key: (row.base, row.occupation_points, row.interest_points)
                                  for row in check.rows},
                                 stat_options, mode, left,
                                 [(row.key, row.is_occupation_skill) for row in editable][:25], pulp=pulp,
                                 archetype_points={row.key: row.archetype_points for row in check.rows},
                                 package_points={row.key: row.package_points for row in check.rows},
                                 show_all=full,
                                 unknown={k for k, v in skill_bases(r.svc.conn, r.inv).items() if v is None})


EMBED_ROOM = 5900                       # Discord allows 6000 characters in one embed
PANEL_FIELDS = 3                        # fields the skills list may run on into
# Two things a player chooses on the Skill points screens, kept until the bot restarts. The key is the
# database and the player, so two bots (or two tests) in one process never share them.
_SHOW_ALL: Dict[Tuple[str, int], bool] = {}     # the whole skill list or not


_MODE: Dict[Tuple[str, int], str] = {}          # what the point forms do: set, or add and remove


def _player(ctx: Ctx) -> Tuple[str, int]:
    return (str(ctx.db_path), int(ctx.owner_id))


def point_mode(ctx: Ctx, mode: Optional[str] = None) -> str:
    """The mode of a player's point forms. Given a mode, remember it; given none (the screen was reached
    from another step, which carries no mode), use the remembered one. Set is the default."""
    if mode in (MODE_SET, MODE_ADD):
        _MODE[_player(ctx)] = mode  # type: ignore[assignment]
        return mode  # type: ignore[return-value]
    return _MODE.get(_player(ctx), MODE_SET)


_SIGNS = ("+", "-", chr(0xFF0B), chr(0xFF0D), chr(0x2212))    # also the full-width signs and the minus sign


def signed_in_set(raw: Optional[str], mode: str) -> bool:
    """A number typed with a sign while the forms set points: almost certainly meant for the other mode,
    where it would be a change. Refused with an explanation (batch_signed_in_set) instead of being read
    as the new number of points."""
    return mode == MODE_SET and (raw or "").strip()[:1] in _SIGNS


def skill_value(ctx: Ctx, investigator_id: int, key: str) -> Optional[int]:
    """What a skill is at now: base plus every kind of points, or for an untouched skill the value the
    sheet holds. None when its base cannot be worked out."""
    try:
        with creation(ctx) as (inv_svc, svc):
            inv = inv_svc.get(ctx.owner_id, investigator_id, include_archived=False)
            bases = skill_bases(svc.conn, inv)
            base = bases.get(key)
            if base is None and specs.family_of(key):        # named, not saved yet: its family's base
                base = bases.get(specs.family_of(key))
            if base is None:
                return None
            for row in svc.check_for(inv).rows:
                if row.key == key:
                    return row.total
            return int(inv.skills.get(key, base))
    except CharacterError:
        return None


def show_all_skills(ctx: Ctx) -> bool:
    return _SHOW_ALL.get(_player(ctx), False)


def set_show_all_skills(ctx: Ctx, value: bool) -> None:
    _SHOW_ALL[_player(ctx)] = bool(value)


def _skills_blocks(r: R, check, occ, full: bool, form_keys: Sequence[str], limits: Sequence[int],
                   total: int) -> List[str]:
    """The skills panel as text blocks (cocbot.ui.skills_panel.pack) for this hero's screen."""
    offered = all_skill_keys(r.svc.conn, r.inv.ruleset) + specs.held(r.svc.conn, r.inv.id)
    rows, unknown = skills_panel.panel_rows(check.rows, skill_bases(r.svc.conn, r.inv), offered, r.names, full,
                                            current=r.inv.skills)
    credit = (occ.credit_min, occ.credit_max) if occ is not None else None
    lines = skills_panel.panel_lines(rows, r.names, r.lang, r.inv.is_pulp, form_keys, credit, unknown)
    return skills_panel.pack(lines, r.lang, limits, total, more=render("sp_more", r.lang, n="{n}"))


def points_field_label(lang: str, name: str, total: Optional[int], budget: str, current: int,
                       limit: int = 45) -> str:
    """A point form's field label: the skill's present value (None: unknown, shown as ?), then the points
    it has from the budget the form spends ("Archaeology = 51 · interest 0"). The name gives way when the
    label is too long."""
    tag = render({"occupation": "tag_occ", "interest": "tag_int", "archetype": "tag_arch", "package": "xp_tag"}[budget],
                 "en" if lang == "both" else lang)
    tail = f" = {'?' if total is None else total} · {tag} {current}"
    room = max(1, limit - len(tail))
    shown = name if len(name) <= room else name[:room - 1] + "…"
    return (shown + tail)[:limit]


class AllocationStepView(StepView):
    def __init__(self, ctx: Ctx, investigator_id: int, keys: List[str], page: int, pages: int, names: dict,
                 values: dict, stat_options: Optional[list] = None, mode: str = MODE_SET,
                 left: Tuple[Optional[int], Optional[int]] = (None, None),
                 editable: Optional[List[Tuple[str, bool]]] = None, pulp: bool = False,
                 archetype_points: Optional[dict] = None, show_all: bool = False, unknown=(),
                 package_points: Optional[dict] = None):
        super().__init__(ctx, investigator_id, "allocation")
        self.unknown = set(unknown)                 # skills whose base cannot be worked out: value shown as ?
        self.keys, self.page, self.names, self.values, self.mode, self.left = keys, page, names, values, mode, left
        self.show_all = show_all
        self.archetype_points = dict(archetype_points or {}) if pulp else {}
        self.package_points = dict(package_points or {})          # lane X: counted in every total shown here
        self.occupation_keys = {k for k, occ in (editable or []) if occ}
        lang = ctx.lang
        if editable:
            opts = []
            for key, _ in editable:
                base, o, i = values.get(key, (0, 0, 0))
                a = (archetype_points or {}).get(key, 0) if pulp else 0
                p = self.package_points.get(key, 0)
                total = "?" if key in self.unknown else (base or 0) + o + i + a + p
                code = ("edit_one_desc_pulp" if pulp else "edit_one_desc") + ("_xp" if p else "")
                text = label(code, lang, 100, occ=o, interest=i, arch=a, pkg=p, total=total)
                opts.append(discord.SelectOption(label=names.get(key, key)[:100], value=key, description=text))
            self.edit_select = discord.ui.Select(placeholder=label("edit_one_ph", lang, 150), row=3, options=opts)
            self.edit_select.callback = self._on_edit_one  # type: ignore[assignment]
            self.add_item(self.edit_select)
        interest = discord.ui.Button(label=label("btn_interest_skills", lang, 80), emoji="🎯", row=0,
                                     style=discord.ButtonStyle.secondary)
        interest.callback = self._interest  # type: ignore[assignment]
        self.add_item(interest)
        if stat_options:
            sel = discord.ui.Select(placeholder=label("stat_placeholder", lang, 150), row=2, options=[
                discord.SelectOption(label=text[:100], value=stat, default=default)
                for stat, text, default in stat_options])
            sel.callback = self._on_stat  # type: ignore[assignment]
            self.stat_select = sel
            self.add_item(sel)
        for code, budget, style in (("btn_occ_points", "occupation", discord.ButtonStyle.primary),
                                    ("btn_int_points", "interest", discord.ButtonStyle.secondary)):
            b = discord.ui.Button(label=label(code, lang, 80), row=0, style=style, disabled=not keys)
            b.callback = self._open(budget)  # type: ignore[assignment]
            self.add_item(b)
        other = discord.ui.Button(label=label("btn_other_skill", lang, 80), emoji="➕", row=0,
                                  style=discord.ButtonStyle.secondary)
        other.callback = self._other  # type: ignore[assignment]
        self.add_item(other)
        if pulp:
            arch = discord.ui.Button(label=label("pc_btn_arch_points", lang, 80), emoji="🦸", row=0,
                                     style=discord.ButtonStyle.primary)
            arch.callback = self._archetype_points  # type: ignore[assignment]
            self.add_item(arch)
        toggle = discord.ui.Button(
            label=label("btn_mode_set" if mode == MODE_SET else "btn_mode_add", lang, 80),
            emoji="✏️" if mode == MODE_SET else "➕", row=1, style=discord.ButtonStyle.success)
        toggle.callback = self._toggle_mode  # type: ignore[assignment]
        self.mode_button = toggle
        self.add_item(toggle)
        for code, delta in (("btn_prev_page", -1), ("btn_next_page", 1)):
            b = discord.ui.Button(label=label(code, lang, 80), row=1, style=discord.ButtonStyle.secondary,
                                  disabled=not (0 <= page + delta < pages))
            b.callback = self._page(delta)  # type: ignore[assignment]
            self.add_item(b)
        self.all_button = discord.ui.Button(label=label("sp_show_fewer" if show_all else "sp_show_all", lang, 80),
                                            emoji="📋", row=1, style=discord.ButtonStyle.secondary)
        self.all_button.callback = self._toggle_all  # type: ignore[assignment]
        self.add_item(self.all_button)
        package = discord.ui.Button(label=label("xp_btn", lang, 80), emoji="🎖️", row=1,      # lane X
                                    style=discord.ButtonStyle.secondary)
        package.callback = self._package  # type: ignore[assignment]
        self.add_item(package)

    async def _package(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", page=self.page, mode=self.mode, screen="package")

    async def _toggle_all(self, interaction: discord.Interaction) -> None:
        set_show_all_skills(self.ctx, not self.show_all)
        await self.show(interaction, "allocation", page=self.page, mode=self.mode)

    def _page(self, delta: int):
        async def cb(interaction: discord.Interaction) -> None:
            await self.show(interaction, "allocation", page=self.page + delta, mode=self.mode)
        return cb

    async def _toggle_mode(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", page=self.page, mode=MODE_ADD if self.mode == MODE_SET else MODE_SET)

    async def _on_stat(self, interaction: discord.Interaction) -> None:
        await self.choose_stat(interaction, self.stat_select.values[0])

    async def choose_stat(self, interaction: discord.Interaction, stat: str) -> None:
        try:
            with creation(self.ctx) as (_, svc):
                svc.set_formula_stat(self.ctx.owner_id, self.investigator_id, stat, expect_rev=self.rev)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        await self.show(interaction, "allocation", content=self.t("stat_set", stat=stat), page=self.page,
                        mode=self.mode)

    def _open(self, budget: str):
        async def cb(interaction: discord.Interaction) -> None:
            await interaction.response.send_modal(PointsModal(self, budget))
        return cb

    async def _other(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", page=self.page, mode=self.mode, picking=True)

    async def _interest(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", page=self.page, mode=self.mode, screen="interest")

    async def _archetype_points(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", page=self.page, mode=self.mode, screen="archetype")

    def extra(self, key: str) -> int:
        """Points on a skill besides occupation and interest: archetype (Pulp) and experience package (lane X)."""
        return self.archetype_points.get(key, 0) + self.package_points.get(key, 0)

    async def _on_edit_one(self, interaction: discord.Interaction) -> None:
        key = self.edit_select.values[0]
        await interaction.response.send_modal(SkillEditModal(self, key, key in self.occupation_keys))

    async def submit_batch(self, interaction: discord.Interaction,
                           proposals: Dict[str, Tuple[Optional[int], Optional[int]]],
                           parse_errors: List[Msg]) -> None:
        await submit_batch(self, interaction, proposals, parse_errors, self.page, self.mode)


def _carry(conn, keys: Sequence[str], named_specs: Sequence[Tuple[str, str, str]] = ()) -> Pending:
    """(key, family, label) of the specializations among ``keys``: defined now, or carried from the screen
    (named, or defined before a save removed them). Read before a save, so that the receipt and the next
    screen still name each one, and a later save on it makes it again (G3, G5)."""
    out = {p[0]: tuple(p) for p in named_specs if p[0] in keys}
    for p in specs.carried(conn, keys):
        out.setdefault(p[0], tuple(p))
    return tuple(out.values())


def _receipt_names(conn, lang: str, carry: Pending) -> Tuple[Dict[str, str], Dict[str, Dict[str, str]]]:
    """(names in ``lang``, names by language) for a receipt, with the carried specializations named by
    cocbot.specializations.spec_name: call it before the save, which may remove a definition."""
    names, nbl = skill_names(conn, lang), localized_names(conn)
    for key, family, text, *_ in carry:
        names.setdefault(key, pending_name(conn, lang, family, text))
        for code, name in specs.display_names(conn, family, text).items():
            nbl.setdefault(code, {}).setdefault(key, name)
    return names, nbl


async def submit_batch(view: StepView, interaction: discord.Interaction,
                       proposals: Dict[str, Tuple[Optional[int], Optional[int]]], parse_errors: List[Msg],
                       page: int, mode: str, named_specs: Pending = (), **state) -> None:
    """Validate and save a whole form at once; show what changed, or why nothing was saved.
    ``named_specs``: specializations named for these points, defined by the same save (nothing otherwise).
    Names are read before the save (it may remove a definition), and the next screen carries them."""
    from cocbot.occupations.rules import BatchResult
    with creation(view.ctx) as (_, svc):
        carry = _carry(svc.conn, [*proposals, *[p[0] for p in named_specs],
                                  *[k for k in (state.get("selected"), state.get("last")) if k]], named_specs)
        names, nbl = _receipt_names(svc.conn, view.ctx.lang, carry)
        read = {}                        # after the service call the next screen is read again (its revision too)
        if parse_errors:
            result = BatchResult([], list(parse_errors), (None, None), (0, 0), (0, 0), {})
        else:
            try:
                _, result = svc.allocate_batch(view.ctx.owner_id, view.investigator_id, proposals, mode,
                                               pending=tuple(p for p in carry if p[0] in proposals),
                                               expect_rev=view.rev)
            except BatchRejected as e:
                result = e.result
            except CharacterError as e:
                await reply_error(interaction, e, view.ctx)
                return
            read = {"rev": None}
    await view.show(interaction, "allocation", page=page, mode=mode, named_specs=carry,
                    content=batch_result_text(result, names, view.ctx.lang, nbl), **state, **read)


class PointsModal(discord.ui.Modal):
    """Up to 5 skills of the current page for one budget, submitted as one atomic batch."""

    def __init__(self, parent: AllocationStepView, budget: str):
        lang = parent.ctx.lang
        left = parent.left[0] if budget == "occupation" else parent.left[1]
        code = f"modal_{'set' if parent.mode == MODE_SET else 'add'}_{'occ' if budget == 'occupation' else 'int'}"
        super().__init__(title=label(code, lang, 45, left="—" if left is None else left), timeout=PANEL_TIMEOUT)
        self.parent, self.budget = parent, budget
        self.inputs = {}
        for key in parent.keys:
            base, o, i = parent.values.get(key, (0, 0, 0))
            current = o if budget == "occupation" else i
            name = parent.names.get(key, key)
            total = None if key in parent.unknown else (base or 0) + o + i + parent.extra(key)
            field = points_field_label(lang, name, total, budget, current)
            if parent.mode == MODE_SET:
                ti = _text(field, current, max_length=3, placeholder=label("field_ph_set", lang, 100))
            else:
                ti = _text(field, None, max_length=4, placeholder=label("field_ph_add", lang, 100))
            self.inputs[key] = (ti, current)
            self.add_item(ti)

    def proposals(self) -> Tuple[Dict[str, Tuple[Optional[int], Optional[int]]], List[Msg]]:
        proposals: Dict[str, Tuple[Optional[int], Optional[int]]] = {}
        errors: List[Msg] = []
        names_en = {}
        for key, (ti, current) in self.inputs.items():
            if signed_in_set(ti.value, self.parent.mode):
                errors.append(Msg("batch_signed_in_set", names_en, skill=key, text=ti.value.strip()))
                continue
            try:
                value = parse_points(ti.value, self.parent.mode, current)
            except ValueError as e:
                errors.append(Msg("batch_bad_number", names_en, skill=key, text=str(e)))
                continue
            if value is None:
                continue
            proposals[key] = (value, None) if self.budget == "occupation" else (None, value)
        return proposals, errors

    async def on_submit(self, interaction: discord.Interaction) -> None:
        self.parent.compare_first()                       # Z2: out of date before what was typed is judged
        proposals, errors = self.proposals()
        await self.parent.submit_batch(interaction, proposals, errors)

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:  # type: ignore[override]
        await self.parent.on_error(interaction, error, None)


# --- allocation: personal interest skill picker -------------------------------------------------

def _interest_picker_step(r: R, check, mode: str, page: int, category: Optional[str], query: str,
                          ppage: int, origin: str = "overview", last: Optional[str] = None,
                          named_specs: Pending = ()) -> Tuple[discord.Embed, discord.ui.View]:
    offered = set(all_skill_keys(r.svc.conn, r.inv.ruleset))      # Pulp-only skills for Pulp heroes only
    offered.update(specs.held(r.svc.conn, r.inv.id))               # and the hero's own specializations
    keys = [k for k in r.names if k != CTHULHU_MYTHOS and k in offered]
    pp = picker_page(keys, build_search_index(r.svc.conn), category, query, ppage)
    points = load_points(r.svc.conn, r.inv.id)
    e = _base_embed(r, "allocation")
    status = _picker_status(r, pp)
    e.description = (r.t("interest_pick_header") + "\n" + budget_line(check, r.lang, r.inv.is_pulp,
                                                                        _archetype_name(r.inv))
                     + (f"\n\n{status}" if status else ""))[:4096]
    extra = {k: f"+{points[k][1]}" for k in pp.keys if points.get(k, (0, 0))[1]}
    return e, InterestPickerView(r.ctx, r.inv.id, pp, r.names, skill_bases(r.svc.conn, r.inv), extra, page, mode,
                                 (check.occupation_remaining, check.interest_remaining), points, origin, last,
                                 named_specs)


class InterestPickerView(PickerMixin, StepView):
    def __init__(self, ctx: Ctx, investigator_id: int, pp: PickerPage, names: Dict[str, str],
                 bases: Dict[str, Optional[int]], extra: Dict[str, str], alloc_page: int, mode: str,
                 left: Tuple[Optional[int], Optional[int]], points: Dict[str, Tuple[int, int]],
                 origin: str = "overview", last: Optional[str] = None, named_specs: Pending = ()):
        StepView.__init__(self, ctx, investigator_id, "allocation")
        self.alloc_page, self.mode, self.left, self.points, self.names = alloc_page, mode, left, points, names
        self.origin, self.last = origin, last
        self.named_specs: Pending = tuple(named_specs)   # carried from the screen it came from (Edit ... again)
        self.bases = bases
        self.add_picker(pp, names, bases, label("picker_skill_ph_any", ctx.lang, 120), extra_desc=extra)
        back = discord.ui.Button(label=label("btn_back", ctx.lang, 80), emoji="↩️", row=2,
                                 style=discord.ButtonStyle.secondary)
        back.callback = self._back  # type: ignore[assignment]
        self.add_item(back)

    async def _back(self, interaction: discord.Interaction) -> None:
        if self.origin == "interest":
            await self.show(interaction, "allocation", page=self.alloc_page, mode=self.mode, screen="interest",
                            last=self.last, named_specs=self.named_specs)
            return
        await self.show(interaction, "allocation", page=self.alloc_page, mode=self.mode)

    async def picker_navigate(self, interaction: discord.Interaction, category: Optional[str], query: str,
                              page: int) -> None:
        await self.show(interaction, "allocation", page=self.alloc_page, mode=self.mode, picking=True,
                        category=category, query=query, ppage=page, origin=self.origin, last=self.last,
                        named_specs=self.named_specs)

    async def picker_selected(self, interaction: discord.Interaction, skill_key: str) -> None:
        if specs.is_family(skill_key):              # name the specialization first (docs/PULP.md)
            pp = self.picker
            await self.show(interaction, "allocation", page=self.alloc_page, mode=self.mode, picking=True,
                            naming=skill_key, category=pp.category, query=pp.query, ppage=pp.page,
                            origin=self.origin, last=self.last, named_specs=self.named_specs)
            return
        await interaction.response.send_modal(InterestPointsModal(self, skill_key))

    async def submit_batch(self, interaction: discord.Interaction,
                           proposals: Dict[str, Tuple[Optional[int], Optional[int]]],
                           parse_errors: List[Msg], skill_key: Optional[str] = None) -> None:
        # after an edit, stay in personal-interest management with that skill selected
        await submit_batch(self, interaction, proposals, parse_errors, self.alloc_page, self.mode,
                           screen="interest", selected=skill_key, last=skill_key or self.last,
                           named_specs=self.named_specs)


class InterestPointsModal(discord.ui.Modal):
    def __init__(self, parent: InterestPickerView, skill_key: str):
        lang = parent.ctx.lang
        name = parent.names.get(skill_key, skill_key)
        current = parent.points.get(skill_key, (0, 0))[1]
        left = parent.left[1]
        value = skill_value(parent.ctx, parent.investigator_id, skill_key)
        tail = f" = {'?' if value is None else value}"       # the skill's value, not only its interest points
        super().__init__(title=name[:45 - len(tail)] + tail, timeout=PANEL_TIMEOUT)
        self.parent, self.key, self.current = parent, skill_key, current
        code = "interest_modal_label_set" if parent.mode == MODE_SET else "interest_modal_label_add"
        field = label(code, lang, 45, current=current, left="—" if left is None else left)
        if parent.mode == MODE_SET:
            self.points_input = _text(field, current, max_length=3, placeholder=label("field_ph_set", lang, 100))
        else:
            self.points_input = _text(field, None, max_length=4, placeholder=label("field_ph_add", lang, 100))
        self.add_item(self.points_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        self.parent.compare_first()                       # Z2: out of date before what was typed is judged
        if signed_in_set(self.points_input.value, self.parent.mode):
            await self.parent.submit_batch(interaction, {}, [Msg("batch_signed_in_set", skill=self.key,
                                                                 text=self.points_input.value.strip())],
                                           skill_key=self.key)
            return
        try:
            value = parse_points(self.points_input.value, self.parent.mode, self.current)
        except ValueError as e:
            await self.parent.submit_batch(interaction, {}, [Msg("batch_bad_number", skill=self.key, text=str(e))],
                                           skill_key=self.key)
            return
        proposals = {} if value is None else {self.key: (None, value)}
        await self.parent.submit_batch(interaction, proposals, [], skill_key=self.key)

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:  # type: ignore[override]
        await self.parent.on_error(interaction, error, None)


# --- allocation: personal interest management --------------------------------------------------

def _interest_screen(r: R, check, mode: str, page: int, selected: Optional[str], last: Optional[str],
                     confirm_remove: bool, named_specs: Pending = ()) -> Tuple[discord.Embed, discord.ui.View]:
    rows = sorted((row for row in check.rows if row.interest_points),
                  key=lambda row: r.names.get(row.key, row.key))
    by_key = {row.key: row for row in rows}
    if selected not in by_key:
        selected = None
        confirm_remove = False
    e = _base_embed(r, "allocation")
    e.description = budget_line(check, r.lang, r.inv.is_pulp, _archetype_name(r.inv))[:4096]
    bases = skill_bases(r.svc.conn, r.inv)

    def value(row) -> object:               # "?" when the base cannot be worked out, as on the skills list
        return "?" if row.key in bases and bases[row.key] is None else row.total
    listing = [("👉 " if row.key == selected else "• ")
               + r.t("interest_row", skill=r.names.get(row.key, row.key), interest=row.interest_points,
                     total=value(row)) for row in rows] or [r.t("interest_none")]
    e.add_field(name=r.t("interest_screen_field")[:256], value="\n".join(listing)[:1024], inline=False)
    if selected:
        row = by_key[selected]
        text = r.t("interest_selected", skill=r.names.get(selected, selected), interest=row.interest_points,
                   total=value(row))
        if confirm_remove:
            text += "\n" + r.t("interest_remove_confirm", skill=r.names.get(selected, selected),
                                points=row.interest_points)
        e.add_field(name="🎯", value=text[:1024], inline=False)
    how = r.t("alloc_how_set" if mode == MODE_SET else "alloc_how_add")
    e.add_field(name=r.t("alloc_how_field")[:256], value=how[:1024], inline=False)
    points = load_points(r.svc.conn, r.inv.id)
    keys = [row.key for row in rows][:25]
    carry = _carry(r.svc.conn, [*keys, *[k for k in (selected, last) if k]], named_specs)   # G3: Edit again
    # Z1: Edit ... again is offered only when pressing it can save: the skill is defined in storage now, or the
    # screen carries its family and label to make it with the save; otherwise the key is not kept either
    if last and last not in {p[0] for p in carry} and r.svc.conn.execute(
            "SELECT 1 FROM skill_defs WHERE key = ?", (last,)).fetchone() is None:
        last = None
    _with_pending(r, carry)                  # every key it may offer has its display name, never the key itself
    return e, InterestScreenView(r.ctx, r.inv.id, keys, selected, last, confirm_remove,
                                 page, mode, r.names, points, (check.occupation_remaining, check.interest_remaining),
                                 named_specs=carry)


class InterestScreenView(StepView):
    """Browse the skills that have interest points; edit, remove or add one, then come back here."""

    def __init__(self, ctx: Ctx, investigator_id: int, keys: List[str], selected: Optional[str],
                 last: Optional[str], confirm_remove: bool, alloc_page: int, mode: str, names: Dict[str, str],
                 points: Dict[str, Tuple[int, int]], left: Tuple[Optional[int], Optional[int]],
                 named_specs: Pending = ()):
        StepView.__init__(self, ctx, investigator_id, "allocation")
        self.keys, self.selected, self.last, self.confirm_remove = keys, selected, last, confirm_remove
        self.named_specs: Pending = tuple(named_specs)   # (key, family, label) of the ones it may save (G3)
        self.alloc_page, self.mode, self.names, self.points, self.left = alloc_page, mode, names, points, left
        lang = ctx.lang
        if keys:
            self.skill_select = discord.ui.Select(
                placeholder=label("interest_pick_ph", lang, 150), row=0,
                options=[discord.SelectOption(label=names.get(k, k)[:100], value=k, default=k == selected,
                                              description=f"+{points.get(k, (0, 0))[1]}") for k in keys])
            self.skill_select.callback = self._on_select  # type: ignore[assignment]
            self.add_item(self.skill_select)
        self.edit_button = discord.ui.Button(label=label("btn_edit_skill", lang, 80), emoji="✏️", row=1,
                                             style=discord.ButtonStyle.primary, disabled=selected is None)
        self.edit_button.callback = self._edit  # type: ignore[assignment]
        self.remove_button = discord.ui.Button(
            label=label("btn_confirm_remove" if confirm_remove else "btn_remove_skill", lang, 80), emoji="🗑️", row=1,
            style=discord.ButtonStyle.danger, disabled=selected is None)
        self.remove_button.callback = self._remove  # type: ignore[assignment]
        self.add_button = discord.ui.Button(label=label("btn_add_skill", lang, 80), emoji="➕", row=1,
                                            style=discord.ButtonStyle.success)
        self.add_button.callback = self._add  # type: ignore[assignment]
        for b in (self.edit_button, self.remove_button, self.add_button):
            self.add_item(b)
        if last and last != selected:
            self.previous_button = discord.ui.Button(
                label=label("btn_edit_previous", lang, 80, skill=names.get(last, last)), emoji="↩️", row=2,
                style=discord.ButtonStyle.secondary)
            self.previous_button.callback = self._edit_previous  # type: ignore[assignment]
            self.add_item(self.previous_button)
        toggle = discord.ui.Button(label=label("btn_mode_set" if mode == MODE_SET else "btn_mode_add", lang, 80),
                                   emoji="✏️" if mode == MODE_SET else "➕", row=2, style=discord.ButtonStyle.success)
        toggle.callback = self._toggle_mode  # type: ignore[assignment]
        self.add_item(toggle)
        self.overview_button = discord.ui.Button(label=label("btn_overview", lang, 80), emoji="📊", row=2,
                                                 style=discord.ButtonStyle.secondary)
        self.overview_button.callback = self._overview  # type: ignore[assignment]
        self.add_item(self.overview_button)

    def _here(self, **kw):
        state = {"page": self.alloc_page, "mode": self.mode, "screen": "interest", "selected": self.selected,
                 "last": self.last, "named_specs": self.named_specs}
        state.update(kw)
        return state

    async def _on_select(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", **self._here(selected=self.skill_select.values[0]))

    async def _edit(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(InterestPointsModal(self, self.selected))

    async def _edit_previous(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(InterestPointsModal(self, self.last))

    async def _remove(self, interaction: discord.Interaction) -> None:
        if not self.confirm_remove:
            await self.show(interaction, "allocation", **self._here(confirm_remove=True))
            return
        shown = self.points.get(self.selected, (0, 0))[1]        # the number the confirmation showed (G2)
        await self.submit_batch(interaction, {self.selected: (None, 0)}, [], skill_key=self.selected,
                                mode=MODE_SET, keep_selection=False, expect={self.selected: (None, shown)})

    async def _add(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", page=self.alloc_page, mode=self.mode, picking=True,
                        origin="interest", last=self.last or self.selected, named_specs=self.named_specs)

    async def _toggle_mode(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", **self._here(mode=MODE_ADD if self.mode == MODE_SET else MODE_SET))

    async def _overview(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", page=self.alloc_page, mode=self.mode)

    async def submit_batch(self, interaction: discord.Interaction,
                           proposals: Dict[str, Tuple[Optional[int], Optional[int]]],
                           parse_errors: List[Msg], skill_key: Optional[str] = None, mode: Optional[str] = None,
                           keep_selection: bool = True,
                           expect: Optional[Dict[str, Tuple[Optional[int], Optional[int]]]] = None) -> None:
        """``expect``: the points a confirmation showed; when they changed, nothing is saved and the
        confirmation is shown again with the numbers as they are now (G2)."""
        mode = mode or self.mode
        from cocbot.occupations.rules import BatchResult
        with creation(self.ctx) as (_, svc):
            carry = _carry(svc.conn, [*proposals, *[k for k in (skill_key, self.selected, self.last) if k]],
                           self.named_specs)
            names, nbl = _receipt_names(svc.conn, self.ctx.lang, carry)     # before the save (G5)
            read = {}                    # after the service call the next screen is read again (its revision too)
            if parse_errors:
                result = BatchResult([], list(parse_errors), (None, None), (0, 0), (0, 0), {})
            else:
                read = {"rev": None}
                try:
                    _, result = svc.allocate_batch(self.ctx.owner_id, self.investigator_id, proposals, mode,
                                                   pending=tuple(p for p in carry if p[0] in proposals),
                                                   expect=expect, expect_rev=self.rev)
                except ChoicesChanged as e:
                    await self.show(interaction, "allocation", content=error_text(e, self.ctx),
                                    **self._here(confirm_remove=True, named_specs=carry))
                    return
                except BatchRejected as e:
                    result = e.result
                except CharacterError as e:
                    await reply_error(interaction, e, self.ctx)
                    return
        await self.show(interaction, "allocation", content=batch_result_text(result, names, self.ctx.lang, nbl),
                        **self._here(selected=skill_key if keep_selection else None, last=skill_key or self.last,
                                     confirm_remove=False, named_specs=carry), **read)


class SkillEditModal(discord.ui.Modal):
    """One skill, both budgets (occupation points only for occupation skills), saved as one atomic batch."""

    def __init__(self, parent: AllocationStepView, skill_key: str, is_occupation: bool):
        lang = parent.ctx.lang
        name = parent.names.get(skill_key, skill_key)
        base, o, i = parent.values.get(skill_key, (0, 0, 0))
        value = " = " + ("?" if skill_key in parent.unknown
                         else str((base or 0) + o + i + parent.extra(skill_key)))
        super().__init__(title=name[:45 - len(value)] + value, timeout=PANEL_TIMEOUT)
        self.parent, self.key = parent, skill_key
        self.current = (o, i)
        set_mode = parent.mode == MODE_SET
        ph = label("field_ph_set" if set_mode else "field_ph_add", lang, 100)
        self.occ_input = None
        if is_occupation:
            self.occ_input = _text(label("skill_modal_occ", lang, 45, current=o), o if set_mode else None,
                                   max_length=3 if set_mode else 4, placeholder=ph)
            self.add_item(self.occ_input)
        self.int_input = _text(label("skill_modal_int", lang, 45, current=i), i if set_mode else None,
                               max_length=3 if set_mode else 4, placeholder=ph)
        self.add_item(self.int_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        self.parent.compare_first()                       # Z2: out of date before what was typed is judged
        values: List[Optional[int]] = []
        for ti, current in ((self.occ_input, self.current[0]), (self.int_input, self.current[1])):
            if ti is None:
                values.append(None)
                continue
            if signed_in_set(ti.value, self.parent.mode):
                await self.parent.submit_batch(interaction, {}, [Msg("batch_signed_in_set", skill=self.key,
                                                                     text=ti.value.strip())])
                return
            try:
                values.append(parse_points(ti.value, self.parent.mode, current))
            except ValueError as e:
                await self.parent.submit_batch(interaction, {}, [Msg("batch_bad_number", skill=self.key,
                                                                     text=str(e))])
                return
        proposals = {} if values == [None, None] else {self.key: (values[0], values[1])}
        await self.parent.submit_batch(interaction, proposals, [])

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:  # type: ignore[override]
        await self.parent.on_error(interaction, error, None)


# --- step: review -------------------------------------------------------------------------

def _review_step(r: R, confirm: bool = False) -> Tuple[discord.Embed, discord.ui.View]:
    occ = r.svc.occupation_of(r.inv)
    check = r.svc.check_for(r.inv)
    manual = r.svc.unreconciled(r.inv)
    bases = skill_bases(r.svc.conn, r.inv)
    e = _base_embed(r, "review")
    pulp = r.inv.is_pulp
    e.description = (f"**{occupation_label(occ, r.lang)}**\n{budget_line(check, r.lang, pulp, _archetype_name(r.inv))}"
                     f"\n\n{review_text(check, r.lang, r.nbl)}")[:4096]
    if pulp:
        from apps.discord_bot.pulp_creation_views import hero_summary_field
        e.add_field(**hero_summary_field(r))
    if manual:
        lines = [r.t("manual_line", skill=r.names.get(k, k), value=v, base=bases.get(k, "?"))
                 for k, v in sorted(manual.items())]
        e.add_field(name=r.t("review_manual_title")[:256],
                    value=(r.t("review_manual_body") + "\n" + "\n".join(lines))[:1024], inline=False)
    from apps.discord_bot import experience_views              # lane X: the package, its reminders
    from cocbot.characters import experience
    e.add_field(**experience_views.summary_field(r))
    # Every occupation skill and every skill with points (cocbot.ui.skills_panel), ahead of the other
    # fields; they are in the embed already, so the room left is known.
    first, more = r.t("review_skills")[:256], r.t("sp_continued")[:256]
    review_fields = PANEL_FIELDS + 2
    blocks = _skills_blocks(r, check, occ, False, (), limits=(1024,) * review_fields,
                            total=EMBED_ROOM - len(e) - len(first) - (review_fields - 1) * len(more))
    for n, block in enumerate(blocks):
        e.insert_field_at(n, name=first if n == 0 else more, value=block, inline=False)
    unspent = check.unspent if check.ok else (0, 0)
    if pulp and check.ok:
        unspent = (*check.unspent, check.archetype_unspent)      # three budgets (docs/PULP.md 1.13)
    if check.ok and check.package_budget is not None:           # lane X: the experience package's points
        unspent = (*unspent, check.package_unspent)
    t = experience.taken(r.svc.conn, r.inv)
    view = ReviewStepView(r.ctx, r.inv.id, check.ok, unspent, confirm,
                          [(k, r.names.get(k, k), v) for k, v in sorted(manual.items())])
    view.add_package_buttons(experience.backstory_asks(t) if t is not None else ())
    return e, view


def _archetype_name(inv: Investigator) -> Optional[str]:
    from cocbot.pulp import data as pulp_data
    arch = pulp_data.archetype(inv.archetype_key) if inv.is_pulp and inv.archetype_key else None
    return arch.name if arch else None


def check_bases(svc: CreationService, inv: Investigator, keys) -> dict:
    all_bases = skill_bases(svc.conn, inv)
    return {k: all_bases.get(k) for k in keys}


class ReviewStepView(StepView):
    def __init__(self, ctx: Ctx, investigator_id: int, ok: bool, unspent: Tuple[int, int] = (0, 0),
                 confirm: bool = False, manual: Optional[list] = None):
        super().__init__(ctx, investigator_id, "review")
        self.unspent, self.confirm = unspent, confirm
        self.manual_names = {k: n for k, n, _ in (manual or [])}
        lang = ctx.lang
        left = sum(unspent)
        if not left:
            text, style = label("btn_finish", lang, 80), discord.ButtonStyle.success
        elif not confirm:
            text, style = label("btn_finish_unspent", lang, 80, n=left), discord.ButtonStyle.secondary
        else:
            text, style = label("btn_finish_confirm", lang, 80, n=left), discord.ButtonStyle.danger
        b = discord.ui.Button(label=text, emoji="✅", row=0, style=style, disabled=not ok)
        b.callback = self._finish  # type: ignore[assignment]
        self.finish_btn = b
        self.add_item(b)
        if manual:
            opts = []
            for key, name, value in manual[:12]:
                for action in ("convert", "discard"):
                    opts.append(discord.SelectOption(
                        label=label(f"reconcile_{action}", lang, 100, skill=name, value=value),
                        value=f"{action}:{key}",
                        description=label(f"reconcile_{action}_desc", lang, 100)))
            sel = discord.ui.Select(placeholder=label("reconcile_ph", lang, 150), row=1, options=opts)
            sel.callback = self._on_reconcile  # type: ignore[assignment]
            self.reconcile_select = sel
            self.add_item(sel)

    def add_package_buttons(self, forms) -> None:
        """lane X: the experience package screen, and the backstory forms its reminder points to (never a block)."""
        lang = self.ctx.lang
        b = discord.ui.Button(label=label("xp_btn", lang, 80), emoji="🎖️", row=2, style=discord.ButtonStyle.secondary)
        b.callback = self._package  # type: ignore[assignment]
        self.package_button = b
        self.add_item(b)
        self.story_buttons = []
        for form in list(forms)[:3]:
            s = discord.ui.Button(label=label(f"b1_btn_form_{form}", lang, 80), emoji="📖", row=2,
                                  style=discord.ButtonStyle.secondary)
            s.callback = self._story(form)  # type: ignore[assignment]
            self.story_buttons.append(s)
            self.add_item(s)

    async def _package(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", screen="package")

    def _story(self, form: int):
        async def cb(interaction: discord.Interaction) -> None:
            from apps.discord_bot.experience_views import BackstoryReminderModal
            with creation(self.ctx) as (inv_svc, _):
                inv = inv_svc.get(self.ctx.owner_id, self.investigator_id)
            await interaction.response.send_modal(BackstoryReminderModal.make(self.ctx, inv, form))
        return cb

    async def _on_reconcile(self, interaction: discord.Interaction) -> None:
        await self.apply_reconcile(interaction, self.reconcile_select.values[0])

    async def apply_reconcile(self, interaction: discord.Interaction, choice: str) -> None:
        action, key = choice.split(":", 1)
        try:
            with creation(self.ctx) as (_, svc):
                name = skill_names(svc.conn, self.ctx.lang).get(key, key)   # before: a discard may remove it (G5)
                svc.reconcile(self.ctx.owner_id, self.investigator_id, key, action, expect_rev=self.rev)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        await self.show(interaction, "review", content=self.t(f"reconciled_{action}", skill=name))

    async def _finish(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.views import refresh_panel
        if sum(self.unspent) and not self.confirm:
            await self.show(interaction, "review", confirm=True, content=self.t("unspent_confirm"))
            return
        try:
            with creation(self.ctx) as (inv_svc, _):
                inv = inv_svc.finalize(self.ctx.owner_id, self.investigator_id, confirm_unspent=self.confirm,
                                       expect_unspent=tuple(self.unspent) if self.confirm else None,
                                       expect_rev=self.rev)
                saved = inv_svc.finish_copy
        except UnspentPoints:
            await self.show(interaction, "review", confirm=True, content=self.t("unspent_confirm"))
            return
        except ChoicesChanged as e:          # the number on the button changed: shown again, nothing saved (G2)
            await self.show(interaction, "review", confirm=True, content=error_text(e, self.ctx))
            return
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        from apps.discord_bot.views import finish_copy_line, offer_join
        await refresh_panel(interaction, self.ctx, inv.id, content=creation_finished_text(inv.name, self.ctx.lang, inv.is_pulp)
                            + finish_copy_line(inv, saved, self.ctx.lang))
        await offer_join(interaction, self.ctx, inv.id)


async def open_creation(interaction: discord.Interaction, ctx: Ctx, investigator_id: int,
                        step: Optional[str] = None, *, edit: bool = True, content: Optional[str] = None) -> None:
    """Show a creation step, editing the current message (from a button) or as a new ephemeral reply."""
    try:
        embed, view = render_step(ctx, investigator_id, step)
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    if edit:
        await interaction.response.edit_message(content=content, embed=embed, view=view)
    else:
        await interaction.response.send_message(content=content, embed=embed, view=view, ephemeral=True)
