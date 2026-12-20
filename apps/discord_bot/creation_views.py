"""Discord UI for occupation-based creation.

Steps: Age (lane AG, apps/discord_bot/age_views.py) → Occupation → Occupation skill choices → Skill points → Review.
Each step is one ephemeral message that edits itself in place; what is saved
stays saved, so a player can stop and resume later from the sheet editor
("Occupation & skills"). The occupation card and the Skill points boxes show
what would change before anything is written (occupation_views, points_views). All rules and ownership checks live in
``cocbot.occupations.service``; these views only gather input and render.

Text follows the player's display language (``Ctx.lang``: en / zh / both).
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import Dict, Iterator, List, Optional, Sequence, Tuple

from apps.discord_bot import announcer
import discord

from apps.discord_bot.questions import Question

from apps.discord_bot import creation_standing as standing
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
from cocbot.i18n import CATALOG, Msg, label, localized_names, render, skill_names
from cocbot.occupations.rules import MODE_ADD, MODE_SET, CTHULHU_MYTHOS, pick_positions
from cocbot.occupations.rules import choice_count, is_choice, named_slot, slot_picks, weapon_families
from cocbot import specializations as specs
from cocbot.occupations.service import (
    BatchRejected, ChoicesChanged, CreationService, all_skill_keys, load_picks, load_points, skill_bases,
)
from cocbot.ui import skills_panel
from cocbot.ui.creation_text import (
    STEP_TITLES,  # noqa: F401  (re-exported for compatibility)
    batch_result_text,
    parse_points,
    choices_text,
    occupation_label,
    slot_text,
)
from cocbot.ui.skill_picker import PickerPage, build_search_index, group_label, picker_page

OPTIONS_PER_PAGE = 25          # Discord select-menu limit
STEPS = ("occupation", "choices", "allocation", "review")
STEP_NAV = {"occupation": "nav_occupation", "choices": "nav_choices", "allocation": "nav_allocation",
            "review": "nav_review"}
# Raw English template ("{name}" placeholder), kept for callers that .format() it;
# prefer creation_finished_text(name, lang).
CREATION_FINISHED_MESSAGE = CATALOG["ag_creation_finished"][0]     # lane AG: age is the Age step's now


def __getattr__(name: str):
    """The Skill points overview's view lives in apps.discord_bot.points_views (lane U4); kept importable here."""
    if name == "AllocationStepView":
        from apps.discord_bot import points_views
        return points_views.AllocationStepView
    raise AttributeError(name)


def creation_finished_text(name: str, lang: str = "en", pulp: bool = False) -> str:
    """The message after Finish. Pulp heroes take no age adjustments (docs/PULP.md 1.4), so theirs does
    not send them to the Keeper for any."""
    return render("pc_creation_finished" if pulp else "ag_creation_finished", lang, name=name)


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
    "follow",                                           # choices: further groups' ticked families to name (fix Z)
    "named", "confirm_remove",                          # allocation: names carried, a removal awaiting confirmation
    "confirm",                                          # review: finishing with unspent points
    "preview", "reroll", "previous_core",               # archetype: a choice awaiting its button, a write's notes
    "cf_draft", "cf_refunds",                           # choices form (lane U3): answers sent, a return to confirm
    "ag_split", "ag_sent", "ag_undo",                   # Age step (lane AG): a split to save, one refused, an undo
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
        if occ is None and step not in ("occupation", "age"):     # lane AG: the Age step comes before one
            step, state, origin = "occupation", {}, None    # another step's state means nothing here
        r = _with_pending(R(ctx, svc, inv, skill_names(svc.conn, ctx.lang), localized_names(svc.conn)),
                          state.get("named_specs"))
        from apps.discord_bot.age_views import age_step      # lane AG
        builder = {"age": age_step, "occupation": _occupation_step, "choices": _choices_step,
                   "allocation": _allocation_step, "review": _review_step}[step]
        embed, view = builder(r, **state)
        if inv.is_pulp:
            pulp.apply_pulp_nav(view, step)
        else:
            _age_nav(r, view, step)
        return embed, _drawn(view, inv, step, state, origin)


def _age_nav(r: R, view: discord.ui.View, step: str) -> None:
    """B10 fix, T4: a way back to the Age step from the other steps of a standard 7e draft, its label saying where it
    stands ("Age: applied"). The nav row holds five already, so it goes on row 3 when that row has room (a screen
    whose row 3 is full has Review's Age line and its button instead)."""
    from cocbot.characters import age as age_rules
    if step == "age" or not isinstance(view, StepView) or len(view.children) >= 25:
        return
    s = age_rules.status(r.svc.conn, r.inv)
    if s in (age_rules.PULP, age_rules.OFF):
        return
    code = {age_rules.APPLIED: "ag_nav_applied", age_rules.SKIPPED: "ag_nav_skipped",
            age_rules.PENDING: "ag_nav_pending"}.get(s, "ag_nav_other")
    b = discord.ui.Button(label=label(code, r.lang, 80), row=3, style=discord.ButtonStyle.secondary)
    b.callback = view._goto("age")  # type: ignore[assignment]
    try:
        view.add_item(b)
    except ValueError:              # row 3 is full on this screen
        return
    view.nav_items.append(b)
    view.age_nav = b  # type: ignore[attr-defined]


def _drawn(view: discord.ui.View, inv: Investigator, step: str, state: dict,
           origin: Optional[int] = None) -> discord.ui.View:
    """Every creation screen is drawn here: it carries the revision it sends with each write it makes (the
    revision its unsaved values came from when it carries some, ``origin``; otherwise the one just read) and
    how to draw its current version again (StepView.redraw)."""
    view.rev = inv.rev if origin is None else origin     # type: ignore[attr-defined]
    if getattr(view, "waiting", None):
        from apps.discord_bot.questions import Decision
        target = view if view.waiting is view else Decision(view.waiting)
        target.ask(view.ctx.db_path, "sheet.step", "opener", user=view.ctx.owner_id, investigator=inv.id,
                   channel=view.ctx.channel_id, data=dict(guild=view.ctx.guild_id, rev=view.rev, step=step, state=state))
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
    from apps.discord_bot.creation_standing import step_heading      # lane U1: which step of how many
    from cocbot.characters import age as age_rules
    age_on = r.inv.is_pulp or age_rules.campaign_allows(r.svc.conn, r.inv)      # B10 fix, T4; fix Z: also once done
    e = discord.Embed(title=f"{r.inv.name} — {step_heading(step, r.lang, r.inv.is_pulp, age_on)}"[:256],
                      color=discord.Color.dark_teal())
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


class SkillSearchModal(announcer.Modal):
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


# --- step: occupation: apps/discord_bot/occupation_views.py ---------------------------------------

def _occupation_step(r: R, **state) -> Tuple[discord.Embed, discord.ui.View]:
    from apps.discord_bot.occupation_views import occupation_step
    return occupation_step(r, **state)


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


# The panel's state; any of them in a step's state draws the panel, none of them the form step (lane U3).
PANEL_STATE = ("group", "draft", "pos", "naming", "category", "query", "page", "queue", "before", "follow")


def _choices_step(r: R, **state) -> Tuple[discord.Embed, discord.ui.View]:
    """The Choices step: every group in one form (apps/discord_bot/choices_form.py); a group's own panel when the
    state names one."""
    if any(k in state for k in PANEL_STATE):
        return _choices_panel(r, **state)
    from apps.discord_bot.choices_form import choices_step
    return choices_step(r, **state)


def _choices_panel(r: R, group: Optional[int] = None, draft: Optional[Sequence[str]] = None,
                  category: Optional[str] = None, query: str = "", page: int = 0,
                  pos: Optional[int] = None, naming: Optional[str] = None, named_specs: Pending = (),
                  queue: Sequence[str] = (), before: Optional[Sequence[str]] = None, follow: Sequence = ()
                  ) -> Tuple[discord.Embed, discord.ui.View]:
    """``named_specs``: specializations named for the draft and not saved yet; ``queue``: family skills ticked
    together with ``naming``, named next, in order (docs/PULP.md "Specializations"); ``before``: the draft as it
    was before that tick, which Back on a naming screen returns to (the whole tick is abandoned); ``follow``: the
    other groups of one form send whose ticked families are named next, each (group, other keys, families) (fix Z)."""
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
    count = None if weapon_families(slot) else choice_count(slot)
    saved = slot_picks(picks, slot_i)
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
    from apps.discord_bot import creation_standing as standing      # lane U1: the balance block first
    lines = [standing.balance(r), "",       # lines around names that carry both languages: said once (lane U1)
             standing.once("choices_header", r.lang, occ=occupation_label(occ, r.lang), done=done,
                           total=len(positions), left=len(positions) - done), "",
             choices_text(occ, picks, r.names, current=(slot_i, 0) if count == 1 else None, lang=r.lang), "",
             standing.once("group_title", r.lang, i=group + 1, n=len(slots), slot=slot_text(slot, r.names, r.lang))]
    chosen = ", ".join(r.names.get(k, k) for k in draft)
    lines.append(r.t("fx18u_selected" if count is None else "group_selected", k=len(draft), n=count, skills=chosen) if draft
                 else r.t("group_selected_none"))
    lines.append(r.t("group_unsaved") if draft != saved else r.t("group_saved_state") if saved else "")
    for skill, points in refunds:
        lines.append("↩️ " + r.t("group_refund", skill=r.names.get(skill, skill), points=points))
    if naming:                                       # the naming screen (docs/PULP.md "Specializations")
        lines += ["", *spec_lines(r, naming, "spec_intro_choice")]
        e.description = "\n".join(x for x in lines if x is not None)[:4096]
        return e, ChoiceSpecView(r.ctx, r.inv.id, naming, spec_options(r, naming), slots, group, draft, saved,
                                 count, back=not named_slot(slot), named_specs=named_specs, queue=queue, refunds=refunds,
                                 before=before, follow=follow)
    status = _picker_status(r, pp)
    if status:
        lines += ["", status]
    e.description = "\n".join(x for x in lines if x is not None)[:4096]
    view = ChoicesStepView(r.ctx, r.inv.id, slots, group, pp, draft, saved, r.names,
                           bases, count, named_specs=named_specs, refunds=refunds, follow=follow)
    if getattr(view, "skill_select", None) is not None:          # lane U1: "Listen 60 (base 20)"
        standing.relabel(view.skill_select, r.names, standing.skill_values(r, extra_bases=bases), r.lang)
    return e, view


class ChoicesStepView(PickerMixin, StepView):
    def __init__(self, ctx: Ctx, investigator_id: int, slots: List[int], group: int, pp: Optional[PickerPage],
                 draft: Sequence[str], saved: Sequence[str], names: Dict[str, str],
                 bases: Dict[str, Optional[int]], count: Optional[int], named_specs: Pending = (),
                 refunds: Sequence[Tuple[str, int]] = (), follow: Sequence = ()):
        StepView.__init__(self, ctx, investigator_id, "choices")
        self.follow = tuple(follow)
        self.slots, self.group, self.draft, self.saved, self.count = slots, group, tuple(draft), tuple(saved), count
        self.named_specs, self.refunds = tuple(named_specs), tuple(refunds)    # refunds: as shown for this draft
        lang = ctx.lang
        if pp is not None:
            hint = "fx18u_weapon_hint" if count is None else "group_ph"
            self.add_picker(pp, names, bases, label(hint, lang, 120, i=group + 1, n=len(slots), k=count),
                            multi=(self.draft, count or len(pp.keys)))
        if len(slots) > 1:
            for code, target in (("btn_prev_group", group - 1), ("btn_next_group", group + 1)):
                b = discord.ui.Button(label=label(code, lang, 80), row=2, style=discord.ButtonStyle.secondary,
                                      disabled=not 0 <= target < len(slots))
                b.callback = self._goto_group(target)  # type: ignore[assignment]
                self.add_item(b)
        if slots:
            self.save_button = discord.ui.Button(label=label("btn_save_group", lang, 80), emoji="✅", row=3,
                                                 style=discord.ButtonStyle.success,
                                                 disabled=self.draft == self.saved and not self.follow)
            self.save_button.callback = self._save  # type: ignore[assignment]
            self.add_item(self.save_button)
            self.clear_button = discord.ui.Button(label=label("btn_clear_group", lang, 80), row=3,
                                                  style=discord.ButtonStyle.secondary, disabled=not self.draft)
            self.clear_button.callback = self._clear  # type: ignore[assignment]
            self.add_item(self.clear_button)
            self.all_button = discord.ui.Button(label=label("cf_btn_all", lang, 80), row=3,   # lane U3
                                                style=discord.ButtonStyle.secondary)
            self.all_button.callback = self._goto_all  # type: ignore[assignment]
            self.add_item(self.all_button)

    async def _goto_all(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "choices")

    def _state(self, **kw):
        pp = getattr(self, "picker", None)
        state = {"group": self.group, "draft": self.draft, "category": pp.category if pp else None,
                 "query": pp.query if pp else "", "page": pp.page if pp else 0, "named_specs": self.named_specs,
                 "follow": self.follow}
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
        if self.count is not None and len(new) > self.count:
            await reply_error(interaction, InvalidState(Msg("group_too_many", n=self.count)), self.ctx)
            return
        if new and (self.count is None or len(new) == self.count) and tuple(new) != self.saved:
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
                         named_specs: Optional[Sequence[Tuple[str, str, str]]] = None, settle: bool = False) -> None:
        """Save the group. ``shown_refunds``: the refund the player saw (or [] for a save made without
        showing one); the service saves only when the saved state still gives exactly that (F5). ``settle``: a
        family was named with the pick already saved; that settles the group, so the queue moves on (fix FX2)."""
        follow = tuple(getattr(self, "follow", ()))
        if tuple(keys) == self.saved:
            if not (settle or follow):
                await self.show(interaction, "choices", content=self.t("group_unchanged"), **self._state())
                return
            with creation(self.ctx) as (inv_svc, svc):     # nothing to write: on to the next group to name
                occ = svc.occupation_of(inv_svc.get(self.ctx.owner_id, self.investigator_id))
                picks = load_picks(svc.conn, self.investigator_id)
                names = skill_names(svc.conn, self.ctx.lang)
            await self._after_save(interaction, self.t("fx2_group_kept", skills=", ".join(names.get(k, k) for k in keys)
                                                       or "—"), follow, occ, picks)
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
        await self._after_save(interaction, saved, follow, occ, picks)

    async def _after_save(self, interaction: discord.Interaction, saved: str, follow: Sequence, occ, picks) -> None:
        if follow:                                   # another group of the same form send has a family to name
            group, kept, families = follow[0]
            slot_n = self.slots[group]
            before = slot_picks(picks, slot_n)
            await self.show(interaction, "choices", content=saved, rev=None, group=group, draft=tuple(kept),
                            naming=families[0], queue=tuple(families[1:]), before=before, follow=follow[1:])
            return
        open_groups = [g for g, i in enumerate(self.slots)
                       if any((i, p) not in picks for p in range(choice_count(occ.slots[i])))]
        if not open_groups:
            await self.show(interaction, "allocation", content=saved + "\n" + self.t("choices_done"))
            return
        if self.group in open_groups:                # partly filled: stay here
            await self.show(interaction, "choices", content=saved, group=self.group)
            return
        await self.show(interaction, "choices", content=saved)      # lane U3: back to every group

    async def apply_pick(self, interaction: discord.Interaction, skill_key: str) -> None:
        """Add one skill to this group and save it (used by commands and tests)."""
        keys = [k for k in self.draft if k != skill_key] + [skill_key]
        if self.count is not None and len(keys) > self.count:
            keys = keys[-self.count:]
        await self.save_group(interaction, keys)


# --- naming a specialization (cocbot.specializations; docs/PULP.md "Specializations") -------------
#
# One screen for every place a family's own skill (Language, Pilot, Survival, Lore) has to be named:
# a menu of the specializations already named (the hero's own first) and the book's suggestions, and
# **Type another…** for a new name. What happens to the one chosen depends on where the screen was
# opened: an occupation choice (ChoiceSpecView), personal interest points (InterestSpecView) or archetype
# points (ArchetypeSpecView).

def spec_options(r: R, family: str) -> List[Tuple[str, str, str]]:
    """(name, description, label) for the naming menu, at most 25; the label (lane U1) is what the player would
    roll first and the base beside it ("French 41 (base 1)"), or the name when the base is not known."""
    from apps.discord_bot.creation_standing import skill_values
    from cocbot.ui.creation_text import skill_total_label
    mine = set(specs.held(r.svc.conn, r.inv.id))
    suggested = {specs.key_for(family, s) for s in specs.suggestions(family)}
    value = skill_values(r)
    family_base = value(family)[1]
    out = []
    for text, key in specs.name_options(r.svc.conn, family, r.inv.id):
        code = ("spec_opt_yours" if key in mine else "spec_opt_suggested" if key is None or key in suggested
                else "spec_opt_named")
        total, base = value(key) if key else (family_base, family_base)
        shown = text if base is None else skill_total_label(text, total, base, r.lang)
        out.append((text, r.lbl(code, 100), shown))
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
                options=[discord.SelectOption(label=(shown[0] if shown else text)[:100], value=text[:100],
                                              description=desc[:100])
                         for text, desc, *shown in list(options)[:OPTIONS_PER_PAGE]])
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


class SpecNameModal(announcer.Modal):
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
                 slots: List[int], group: int, draft: Sequence[str], saved: Sequence[str], count: Optional[int],
                 back: bool = False, named_specs: Pending = (), queue: Sequence[str] = (),
                 refunds: Sequence[Tuple[str, int]] = (), before: Optional[Sequence[str]] = None,
                 follow: Sequence = ()):
        super().__init__(ctx, investigator_id, "choices", family, options)
        self.follow = tuple(follow)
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
        self.all_button = discord.ui.Button(label=label("cf_btn_all", lang, 80), row=3,     # lane U3
                                            style=discord.ButtonStyle.secondary)
        self.all_button.callback = ChoicesStepView._goto_all.__get__(self)  # type: ignore[assignment]
        self.add_item(self.all_button)

    # the Choices step's own rules for saving a group (the view supplies slots, group, saved, _state)
    compare_first = ChoicesStepView.compare_first
    refunds_for = ChoicesStepView.refunds_for
    save_group = ChoicesStepView.save_group
    _after_save = ChoicesStepView._after_save

    def _state(self, **kw):
        state = {"group": self.group, "draft": self.draft, "named_specs": self.named_specs, "before": self.before,
                 "follow": self.follow}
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
        if self.count is not None and len(new) > self.count:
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
        if (self.count is None or len(new) == self.count) and new == self.saved:
            await self.save_group(interaction, new, [], named_specs, settle=True)
            return
        if (self.count is None or len(new) == self.count) and new != self.saved:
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
            from apps.discord_bot.creation_standing import balance      # lane U1: the balance block
            e = _base_embed(r, "allocation")
            e.description = (balance(r, check) + "\n\n" + "\n".join(spec_lines(r, naming, "spec_intro_arch")))[:4096]
            return e, ArchetypeSpecView(r.ctx, r.inv.id, naming, spec_options(r, naming), apage, page, mode, named,
                                        named_specs)
        return archetype_points_screen(r, check, apage, page, mode, named=named, focus=focus, named_specs=named_specs)
    left = (check.occupation_remaining, check.interest_remaining)
    if picking and naming:                    # a family's own skill picked for interest points: name it
        e = _base_embed(r, "allocation")
        from apps.discord_bot.creation_standing import balance      # lane U1: with the Credit Rating range
        e.description = (balance(r, check) + "\n\n"
                         + "\n".join(spec_lines(r, naming, "spec_intro_interest")))[:4096]
        return e, InterestSpecView(r.ctx, r.inv.id, naming, spec_options(r, naming), page, mode, left,
                                   load_points(r.svc.conn, r.inv.id), r.names, origin, last,
                                   {"category": category, "query": query, "ppage": ppage, "named_specs": named_specs})
    if picking:                               # lane U4: these points are typed as the number they should be
        return _interest_picker_step(r, check, MODE_SET, page, category, query, ppage, origin, last, named_specs)
    if screen == "interest":
        return _interest_screen(r, check, MODE_SET, page, selected, last, confirm_remove, named_specs)
    from apps.discord_bot.points_views import overview      # lane U4: one box per pool, a preview before saving
    return overview(r, check)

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
    from cocbot.campaigns import modern          # batch 16, lane H: modern-only skills not offered (switch off)
    offered = modern.offered(r.svc.conn, r.inv, all_skill_keys(r.svc.conn, r.inv.ruleset)) + specs.held(r.svc.conn, r.inv.id)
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


# --- allocation: personal interest skill picker -------------------------------------------------

def _interest_picker_step(r: R, check, mode: str, page: int, category: Optional[str], query: str,
                          ppage: int, origin: str = "overview", last: Optional[str] = None,
                          named_specs: Pending = ()) -> Tuple[discord.Embed, discord.ui.View]:
    from cocbot.campaigns import modern                            # batch 16, lane H: not the modern-only ones (off)
    offered = set(modern.offered(r.svc.conn, r.inv, all_skill_keys(r.svc.conn, r.inv.ruleset)))   # Pulp-only: Pulp only
    offered.update(specs.held(r.svc.conn, r.inv.id))               # and the hero's own specializations
    keys = [k for k in r.names if k != CTHULHU_MYTHOS and k in offered]
    pp = picker_page(keys, build_search_index(r.svc.conn), category, query, ppage)
    points = load_points(r.svc.conn, r.inv.id)
    e = _base_embed(r, "allocation")
    status = _picker_status(r, pp)
    e.description = (r.t("interest_pick_header") + "\n" + standing.balance(r, check)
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


class InterestPointsModal(announcer.Modal):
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
    e.description = standing.balance(r, check)[:4096]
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


class SkillEditModal(announcer.Modal):
    """One skill, both budgets (occupation points only for occupation skills), saved as one atomic batch."""

    def __init__(self, parent: AllocationStepView, skill_key: str, is_occupation: bool):
        lang = parent.ctx.lang
        from cocbot.ui.creation_text import skill_total_label
        name = parent.names.get(skill_key, skill_key)
        base, o, i = parent.values.get(skill_key, (0, 0, 0))
        unknown = skill_key in parent.unknown          # lane U1: what the player would roll first, the base beside it
        total = None if unknown else (base or 0) + o + i + parent.extra(skill_key)
        super().__init__(title=skill_total_label(name, total, None if unknown else base, lang, 45),
                         timeout=PANEL_TIMEOUT)
        with creation(parent.ctx) as (inv_svc, svc):     # what is left, from the check (any screen may open it)
            check = svc.check_for(inv_svc.get(parent.ctx.owner_id, parent.investigator_id))
            left_o, left_i = check.occupation_remaining, check.interest_remaining
        self.parent, self.key = parent, skill_key
        self.current = (o, i)
        set_mode = parent.mode == MODE_SET
        ph = label("field_ph_set" if set_mode else "field_ph_add", lang, 100)
        self.occ_input = None
        if is_occupation:
            self.occ_input = _text(label("u1_skill_modal_occ", lang, 45, current=o,
                                         left="—" if left_o is None else left_o),
                                   o if set_mode else None,
                                   max_length=3 if set_mode else 4, placeholder=ph)
            self.add_item(self.occ_input)
        self.int_input = _text(label("u1_skill_modal_int", lang, 45, current=i, left="—" if left_i is None else left_i),
                               i if set_mode else None,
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
    """Review (lane U5: apps/discord_bot/review_views.py): the summary, what stops Finish and a button to each fix."""
    from apps.discord_bot.review_views import review_step
    return review_step(r, confirm)


def check_bases(svc: CreationService, inv: Investigator, keys) -> dict:
    all_bases = skill_bases(svc.conn, inv)
    return {k: all_bases.get(k) for k in keys}


class ReviewStepView(Question, StepView):
    def __init__(self, ctx: Ctx, investigator_id: int, ok: bool, unspent: Tuple[int, int] = (0, 0),
                 confirm: bool = False, manual: Optional[list] = None, imported: bool = False):
        super().__init__(ctx, investigator_id, "review")
        self.unspent, self.confirm = unspent, confirm
        self.imported = imported            # batch 16, lane I: unspent holds the imported draft's warnings
        self.manual_names = {k: n for k, n, _ in (manual or [])}
        lang = ctx.lang
        left = sum(unspent)
        if not left:
            text, style = label("btn_finish", lang, 80), discord.ButtonStyle.success
        elif not confirm:
            text, style = label("b16i_btn_finish" if imported else "btn_finish_unspent", lang, 80, n=left), \
                discord.ButtonStyle.secondary
        else:
            text, style = label("b16i_btn_finish_confirm" if imported else "btn_finish_confirm", lang, 80, n=left), \
                discord.ButtonStyle.danger
        b = discord.ui.Button(label=text, emoji="✅", row=0, style=style, disabled=not ok)
        b.callback = self._finish  # type: ignore[assignment]
        self.finish_btn = b
        if ok and (not left or confirm):
            self.waiting = b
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
            content = self.t("unspent_confirm")
            if self.imported:           # FX15I, I-8: the confirmation names the warnings it confirms
                from cocbot.export.sheet_import import warning_lines
                with creation(self.ctx) as (inv_svc, _):
                    lines = warning_lines(inv_svc.conn, inv_svc.get(self.ctx.owner_id, self.investigator_id),
                                          "en" if self.ctx.lang == "both" else self.ctx.lang)
                content = "\n".join([self.t("b16i_finish_confirm", n=sum(self.unspent)), *lines])[:2000]
            await self.show(interaction, "review", confirm=True, content=content)
            return
        try:
            with self.finish_btn.question.answering(interaction, "finish"), creation(self.ctx) as (inv_svc, _):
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
        done = (render("b16i_finished", self.ctx.lang, name=inv.name, n=sum(self.unspent)) if self.imported
                else creation_finished_text(inv.name, self.ctx.lang, inv.is_pulp))   # batch 16, lane I: not "checked"
        await refresh_panel(interaction, self.ctx, inv.id, content=done + finish_copy_line(inv, saved, self.ctx.lang))
        await offer_join(interaction, self.ctx, inv.id)


async def open_creation(interaction: discord.Interaction, ctx: Ctx, investigator_id: int,
                        step: Optional[str] = None, *, edit: bool = True, content: Optional[str] = None) -> None:
    """Show a creation step, editing the current message (from a button) or as a new ephemeral reply."""
    state: dict = {}
    try:
        if step is None:            # lane U5: Review when nothing stops Finish, else the first fix's screen, and why
            from apps.discord_bot.review_views import resume
            step, state, why = resume(ctx, investigator_id)
            if why:
                content = why if not content else f"{why}\n{content}"
        embed, view = render_step(ctx, investigator_id, step, **state)
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    if edit:
        await interaction.response.edit_message(content=content, embed=embed, view=view)
    else:
        await interaction.response.send_message(content=content, embed=embed, view=view, ephemeral=True)
