"""Discord UI for occupation-based creation.

Steps: Age (apps/discord_bot/creation/age_views.py) → Occupation → Occupation skill choices → Skill points → Review.
Each step is one ephemeral message that edits itself in place; what is saved
stays saved, so a player can stop and resume later from the sheet editor
("Occupation & skills"). The occupation card and the Skill points boxes show
what would change before anything is written (occupation_views, points_views). All rules and ownership checks live in
``cocbot.occupations.service``; these views only gather input and render.

Text follows the player's display language (``Ctx.lang``: en / zh / both).
"""
from __future__ import annotations

from cocbot.ui.editor import creation_finished_text, finish_copy_line

from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import Dict, Iterator, NamedTuple, Optional, Tuple

import discord

from engine.discord import menu_reset, open_build, step_layout
from engine.discord import replies
from engine.storage import builds
from apps.discord_bot.posts.panels import PANEL_TIMEOUT, Ctx, OwnedView
from apps.discord_bot.creation.places import tag_step
from apps.discord_bot.creation.campaign_choice_views import join_notice
from cocbot.campaigns.creation import creation_rules
from cocbot import specializations as specs
from cocbot.characters.models import STATUS_DRAFT, Investigator
from cocbot.characters.service import InvestigatorService
from cocbot.characters.collection import check_current
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.text import limits
from engine.text.i18n import Msg, label, localized_names, render
from cocbot.occupations import creation_steps as steps
from cocbot.db.repo_skill_defs import skill_names
from cocbot.occupations.service import CreationService

@contextmanager
def creation(ctx: Ctx) -> Iterator[Tuple[InvestigatorService, CreationService]]:
    with get_conn(ctx.db_path) as conn:
        svc = CreationService(conn)
        yield svc.investigators, svc


@dataclass
class StepContext:
    """Everything a step builder needs to render in the player's language."""
    ctx: Ctx
    svc: CreationService
    inv: Investigator
    names: Dict[str, str]                  # skill key -> name in ctx.lang
    nbl: Dict[str, Dict[str, str]]         # names by language, for localizing Msg

    suggestion_page: int = 0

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
    "follow", "before_specs", "queued",                 # further groups, pre-tick names and queue continuation
    "named", "confirm_remove",                          # allocation: names carried, a removal awaiting confirmation
    "confirm",                                          # review: finishing with unspent points
    "preview", "reroll", "previous_core",               # archetype: a choice awaiting its button, a write's notes
    "cf_draft", "cf_refunds",                           # choices form: answers sent, a return to confirm
    "ticks",
    "ag_split", "ag_sent", "ag_undo",                   # Age step: a split to save, one refused, an undo
})


# State keys that only say which page of a menu is showing: never stored with a question.
DISPLAY_ONLY = {"allocation": ("ipage",)}


def carries_unsaved(state: dict) -> bool:
    """Whether a screen's state holds a value of UNSAVED: a draft (even an empty one: the group cleared), or any
    other of them that is set."""
    return any((v is not None) if k == "draft" else bool(v) for k, v in state.items() if k in UNSAVED)


class Fixing(NamedTuple):
    """A step opened by a Fix on Review (Ctx.fixing, carried by every screen and form drawn from it): the Review
    pages to go back to (Fix buttons, hand-entered values), the key of the finding pressed and the step the Fix
    opened ("" for both when only the page is known: after a restart the address holds neither), and whether the
    press being drawn committed a save on that step (StepView.show's ``saved``, told by the writer, for one draw)."""
    page: int = 0
    key: str = ""
    mpage: int = 0
    step: str = ""
    saved: bool = False
    quoted: Optional[str] = None       # the Finish terms an armed Review had quoted (review_views: terms)

    def review(self) -> dict:
        """The state that draws Review on the pages this fix came from (and the terms it had quoted)."""
        return {k: v for k, v in (("page", self.page), ("mpage", self.mpage), ("quoted", self.quoted)) if v}


# A save's next-step hint that says nothing true once Review is drawn instead of that step (AUTO_RETURN only).
RETURN_DROPS = ("choices_done", "ag_saved")


def for_review(content: Optional[str], lang: str) -> Optional[str]:
    """A save's message as it reads above Review drawn in place of the next screen: without RETURN_DROPS."""
    drops = {render(code, lang) for code in RETURN_DROPS}
    return "\n".join(line for line in (content or "").split("\n") if line not in drops) or None


# The automatic return to Review: a save that settles the finding a Fix opened this step for would draw Review in
# place of the step. OFF: every save stays on its step with its ordinary message, and ◀️ Review is the way back.
# Before it is turned on, only a callback that really wrote something may ask for it (StepView.show ``saved``), and
# nothing else may redraw the working message afterwards (a late private talent prompt, for one).
AUTO_RETURN = False


def _fixed(ctx: Ctx, svc: CreationService, inv: Investigator, step: str, state: dict):
    """While fixing: Review itself is drawn on the pages the fix came from and ends it. Any other screen is drawn
    as asked (a jump goes where it says, a save stays on its step). Only with AUTO_RETURN on: right after this
    screen saved on the step the Fix opened and that settled the finding pressed, unless the screen asked for holds
    unsaved values, Review would be drawn instead. (step, state, ctx) to draw."""
    fix = ctx.fixing
    if step != "review":
        if not (AUTO_RETURN and fix.saved) or carries_unsaved(state) or _listed(ctx, svc, inv, fix.key):
            return step, state, replace(ctx, fixing=fix._replace(saved=False))
        state = {}
    return "review", {**fix.review(), **state}, replace(ctx, fixing=None)


def _listed(ctx: Ctx, svc: CreationService, inv: Investigator, key: str) -> bool:
    """Whether Review still lists the finding with this key (cocbot.sheet.review.find), worded as Review words it.
    A draft Review cannot be read for (no occupation now) counts as listed: the screen asked for is drawn."""
    from apps.discord_bot.creation.review_views import _button
    from cocbot.sheet import review
    r = step_context(ctx, svc, inv)
    try:
        found = review.findings(svc, inv, svc.check_for(inv), lambda words: _button(r, words))
    except CharacterError:
        return True
    return review.find(found, key) is not None


def render_step(ctx: Ctx, investigator_id: int, step: Optional[str] = None, **state) -> Tuple[discord.Embed,
                                                                                              discord.ui.View]:
    """Embed + view for a creation step (default: where the player left off): what it shows (draw_step) with its
    question and its controls' addresses attached (attach), on the same read. ``rev`` in the state: the revision
    the screen's unsaved values came from (see UNSAVED); the screen sends it, not the stored one."""
    with creation(ctx) as (inv_svc, svc):
        embed, view = _draw(ctx, inv_svc, svc, investigator_id, step, state)
        return embed, attach(view)


def draw_step(ctx: Ctx, investigator_id: int, step: Optional[str] = None, **state) -> Tuple[discord.Embed,
                                                                                            discord.ui.View]:
    """What a creation step shows, and nothing more: the question it waits on is declared, not asked, and its
    controls carry no address yet. It writes nothing, so it can be drawn inside a read that is rolled back;
    attach, once, makes it a screen a player can press."""
    with creation(ctx) as (inv_svc, svc):
        return _draw(ctx, inv_svc, svc, investigator_id, step, state)


def _draw(ctx: Ctx, inv_svc: InvestigatorService, svc: CreationService, investigator_id: int, step: Optional[str],
          state: dict) -> Tuple[discord.Embed, discord.ui.View]:
    from apps.discord_bot.creation.allocation_views import allocation_step
    origin = state.pop("rev", None)
    if "fix" in state:          # a restored fixing address: the Review page, no key (Fixing)
        ctx = replace(ctx, fixing=Fixing(state.pop("fix")))
    inv = inv_svc.get(ctx.owner_id, investigator_id, include_archived=False)
    switch = steps.switch_notice(inv, step)
    if switch:
        step, state, origin, ctx = None, {}, None, replace(ctx, fixing=None)
    step, kept = steps.step_to_draw(svc, inv, step)
    if not kept:
        state, origin = {}, None
        ctx = replace(ctx, fixing=None)     # another step stands in (no occupation now): drawn as without a Fix
    if ctx.fixing is not None:
        step, state, ctx = _fixed(ctx, svc, inv, step, state)
    r = step_context(ctx, svc, inv, state.get("named_specs"))
    r.suggestion_page = state.pop("suggestion_page", 0)
    from apps.discord_bot.creation.age_views import age_step
    from apps.discord_bot.creation.characteristic_views import characteristics_step
    builder = {"characteristics": characteristics_step, "age": age_step, "occupation": _occupation_step, "choices": _choices_step,
               "allocation": allocation_step, "review": _review_step}
    if inv.is_pulp:
        from apps.discord_bot.creation.pulp_creation_views import PULP_STEPS
        builder.update(PULP_STEPS)
    embed, view = builder[step](r, **state)
    state.pop("recheck", None)  # the previous quote is only for this edit, never for a later redraw
    if switch:
        embed.description = r.t(switch) + "\n" + (embed.description or "")
    show_join_notice(embed, view, svc.conn, inv, ctx, finishing=step == "review" and view.guard is not None)
    if isinstance(view, StepView) and inv.status == STATUS_DRAFT:
        view.navigation(r, step, steps.heading(svc.conn, inv))
    if isinstance(view, StepView):
        step_layout.colours(view.children, view.kinds, inv.status == STATUS_DRAFT and view.unfinished)
    return embed, _drawn(view, inv, step, state, origin)


def show_join_notice(embed, view, conn, inv, ctx, *, finishing=False):
    if inv.status != STATUS_DRAFT or not inv.creation_campaign_id:
        return
    original = embed.copy()

    def refresh(message):
        # A form opens without drawing another step. Preserve the displayed choices
        # and the revision behind them, updating only the live join requirement.
        with creation(ctx) as (svc, _):
            current = svc.get(ctx.owner_id, inv.id, include_archived=False)
            fresh = original.copy()
            apply(fresh, svc.conn, current)
        return {"embed": fresh} if fresh != message.embeds[0] else {}

    def apply(embed, conn, inv):
        camp = creation_rules(conn, inv).campaign
        warning = join_notice(inv, camp, ctx.lang, finishing=finishing, plain=finishing)
        if not warning:
            if headings := getattr(view, "join_heading", None):
                plain, qualified = headings
                embed.description = embed.description.replace(qualified, plain, 1)
            return
        if finishing:
            # The skills fields can fill a phone screen between the description and Finish.
            embed.set_footer(text="\n".join(filter(None, (embed.footer.text, warning))))
            return
        body = embed.description or ""
        if len(body) + len(warning) + 1 > limits.DESCRIPTION:
            # Preserve the whole preview or Finish quote even on a full card.
            embed.set_author(name=join_notice(inv, camp, ctx.lang, plain=True))
        else:
            embed.description = warning + "\n" + body

    view.form_fields = refresh
    apply(embed, conn, inv)


def _drawn(view: discord.ui.View, inv: Investigator, step: str, state: dict,
           origin: Optional[int] = None) -> discord.ui.View:
    """Every creation screen is drawn here: it carries the revision it sends with each write it makes (the
    revision its unsaved values came from when it carries some, ``origin``; otherwise the one just read), the
    question it waits on (declared for attach) and how to draw its current version again (StepView.redraw)."""
    view.rev = inv.rev if origin is None else origin     # type: ignore[attr-defined]
    # Register the host controls first. A confirmation can then append Cancel without moving them.
    if step == "review" and inv.status == STATUS_DRAFT and sum(i.width for i in view.children if i.row == 0) < 5:
        button = discord.ui.Button(label=label("build_open", view.ctx.lang, 80), row=0,
                                   style=discord.ButtonStyle.secondary, disabled=not view.ctx.guild_id)

        async def share(it):
            from apps.discord_bot.sheet.editor import sharing
            await sharing(it, view.ctx, inv.id, view.rev, review=True)

        button.callback = share
        view.build_open_button = button
        view.add_item(button)
    view.asks = view.decision(state) if isinstance(view, StepView) else None
    if getattr(view, "waiting", None):
        declare(view, inv.id, step, state, getattr(view, "waiting_kind", "sheet.step"))
    view.drawn = (step, dict(state))    # type: ignore[attr-defined]
    view.drawn_for = inv.id             # type: ignore[attr-defined]
    return view


def declare(view: discord.ui.View, iid: int, step: str, state: dict, kind: str) -> None:
    """The decision a drawn screen waits on (``view.waiting``: the screen, or the controls that answer it), kept
    for attach. ``kind``: sheet.step for the screens that still ask on every draw, or the screen's own stored kind
    (sheet.age) for a choice that carries unsaved terms."""
    from apps.discord_bot.posts.questions import Decision
    target = view if view.waiting is view else Decision(view.waiting)      # type: ignore[attr-defined]
    # Which page of a menu is showing is not stored: a stored question redraws on the page of its choice.
    kept = {k: v for k, v in state.items() if k not in DISPLAY_ONLY.get(step, ())}
    view.asks = target.declare(view.ctx.db_path, kind, "opener", user=view.ctx.owner_id,  # type: ignore[attr-defined]
                               investigator=iid, channel=view.ctx.channel_id,
                               data=dict(guild=view.ctx.guild_id, rev=view.rev, step=step, state=kept))


def answers(view) -> bool:
    """Whether a drawn screen's controls answer a stored decision (attached, live or restored)."""
    return getattr(view, "question_id", None) is not None


def same_channel(view, interaction) -> None:
    """A write that answers no stored decision is made only from the channel its private screen was drawn in, as a
    stored decision's answer is (cocbot/campaigns/questions.py::answering); the open-build dispatcher has checked its
    own card."""
    if builds.current.get():
        return
    here, there = getattr(interaction, "channel_id", None), getattr(view.ctx, "channel_id", None)
    if here is not None and there is not None and str(here) != str(there):
        raise InvalidState(Msg("screen_channel"))


def attach(view: discord.ui.View) -> discord.ui.View:
    """A drawn creation screen (draw_step) made pressable, once: the question it waits on asked (declare: its
    row, none while a restart restores it, and the address of its controls), then the screen's address on the
    others (tag_step). A screen whose question could not be asked stays unusable (Question.attach raises)."""
    if view.asks is not None:          # type: ignore[attr-defined]
        view.asks.attach()             # type: ignore[attr-defined]  (raises again on a failed one)
        view.asks = None               # type: ignore[attr-defined]
    step, state = view.drawn           # type: ignore[attr-defined]
    tag_step(view, view.drawn_for, step, state)     # type: ignore[attr-defined]
    if step == "allocation" and answers(view):
        # A search, name or points form opened here borrows the pending names' address.
        view.recovery_prefix = f"question:{view.question_id}:"
    return view


Pending = Tuple[Tuple, ...]   # (key, family, label[, base]): named on a screen, not saved yet (base: TYPED_BASE)


def pending_name(conn, lang: str, family: str, text: str) -> str:
    """The display name of a specialization in ``lang`` (cocbot.specializations.spec_name)."""
    return specs.spec_name(conn, family, text, lang)


def step_context(ctx, svc, inv, named_specs=None) -> StepContext:
    """Use the same investigator-specific names for the displayed terms and their locked recheck."""
    r = StepContext(ctx, svc, inv, skill_names(svc.conn, ctx.lang), localized_names(svc.conn))
    return with_pending(r, named_specs)


def with_pending(r: StepContext, named_specs: Optional[Pending]) -> StepContext:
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


def base_embed(r: StepContext, step: str, footer_code: Optional[str] = None) -> discord.Embed:
    """Default to navigation alone. Many steps carry unsaved input between screens."""
    order = steps.heading(r.svc.conn, r.inv)
    code = f"u1_step_{step}"
    title = (step_layout.heading(r.inv.name, Msg(code), order.index(step)+1, len(order), r.lang, name_once=True)
             if step in order else f"{r.inv.name} · {r.t(code)}")
    e = discord.Embed(title=title[:256], color=discord.Color.dark_teal())
    if footer_code:
        e.set_footer(text=r.t(footer_code)[:2048])
    return e


class StepView(OwnedView):

    def decision(self, state):
        """Declare after the originating revision is known. Only attach asks the question."""
        return None

    def __init__(self, ctx: Ctx, investigator_id: int, step: str):
        super().__init__(ctx, timeout=PANEL_TIMEOUT)
        self.investigator_id = investigator_id
        self.private_recipient = ctx.owner_id
        self.kinds = {}
        self.unfinished = True  # Subscreens have no implied completion.

    def forward(self, button, needed):
        """Only the first outstanding task on this page can lead."""
        if needed and not button.disabled and "step" not in self.kinds.values():
            self.kinds[button] = "step"
            self.unfinished = True

    def onward(self, button):
        if self.ctx.fixing is None:
            self.kinds[button] = "next"

    def navigation(self, r, step, order):
        links = [(key, r.lbl(steps.TITLES[key], 100), self._goto(key), None) for key in order]
        age = steps.age_link(r.svc.conn, r.inv)
        self.step_menu = step_layout.draw_step_menu(
            self, links, r.lang, row=4, current=step, order=order, placeholder=r.lbl("steps_jump", 150),
            descriptions={"age": r.lbl(age, 100)} if age else {},
            exits=[("sheet", r.lbl("nav_sheet", 100), self._to_sheet, "📄")])
        if r.ctx.fixing is not None:
            row = next(i for i in (3, 2, 1, 0) if sum(b.width for b in self.children if b.row == i) < 5)
            self.review_button, = step_layout.jumps(self, step, [
                ("review", r.lbl("nav_review", 80), self._goto("review"), "◀️")], row=row)
            self.kinds[self.review_button] = "next"

    def t(self, code: str, **kw) -> str:
        return render(code, self.ctx.lang, **kw)

    def _goto(self, step: str):
        async def cb(interaction: discord.Interaction) -> None:
            await self.show(interaction, step)
        return cb

    async def show(self, interaction: discord.Interaction, step: Optional[str] = None, content: Optional[str] = None,
                   *, reuse=None, ctx: Optional[Ctx] = None, saved: bool = False, **state):
        """Draw a step in place. A state that carries unsaved values (UNSAVED) keeps this screen's revision with
        them, unless the caller gives ``rev`` (None after a write: the values were read again). ``ctx``: another
        context to draw it with (Review's Fix: fixing). ``saved``: this press committed a write on this screen's
        step, said only by the callback that made it; on the step a Fix opened, that alone could return to Review
        (_fixed, while AUTO_RETURN is off it never does). Nothing is inferred from the revision."""
        if "rev" not in state and carries_unsaved(state):
            state["rev"] = getattr(self, "rev", None)
        ctx = ctx or self.ctx
        if ctx.fixing is not None:
            here = getattr(self, "drawn", (step,))[0]       # a sub-screen without a draw of its own: its step
            ctx = replace(ctx, fixing=ctx.fixing._replace(
                saved=bool(saved and ctx.fixing.key and here == ctx.fixing.step)))
        try:
            embed, view = render_step(ctx, self.investigator_id, step, **state)
        except CharacterError as e:
            try:
                note, embed, view = resume_screen(ctx, self.investigator_id, e)
            except CharacterError as error:
                return await replies.reply_error(interaction, error, self.ctx.db_path)
            text = "\n".join(filter(None, (content, note)))
            return await replies.edit_private(interaction, text, view, embed=embed, fallback=True)
        if ctx.fixing is not None and step != "review" and view.drawn[0] == "review":
            content = for_review(content, self.ctx.lang)
        if lead := getattr(view, "lead", ""):        # Review: terms quoted earlier changed meanwhile
            content = "\n".join(filter(None, (lead, content)))
        if step in ("choices", "review", "allocation") and view.drawn[0] == "occupation" and not content:
            content = self.t("choose_occupation_first")
        if reuse and reuse.matches(view):
            view = reuse
            menu_reset.renew(view)      # its menus as new: the client would keep the pick under the same ID
        sent = await replies.edit_private(interaction, content, view, embed=embed, fallback=True)
        if sent is not None:
            if view is reuse:
                view.renew()
            return view

    def compare_first(self) -> None:
        """Before this screen checks the investigator's state on the way to a save, and before a form opened
        from it judges what was typed: StaleScreen when it is out of date (check_current), so that is what the
        player hears first."""
        with creation(self.ctx) as (_, svc):
            check_current(svc.conn, self.investigator_id, getattr(self, "rev", None))

    async def _to_sheet(self, interaction: discord.Interaction, *, content: Optional[str] = None) -> None:
        from apps.discord_bot.sheet.editor import refresh_panel
        await refresh_panel(interaction, self.ctx, self.investigator_id, content=content)

    def redraw(self) -> Tuple[discord.Embed, discord.ui.View]:
        """The current version of this screen after it was refused as out of date: the same step and place on
        it, every value read again from storage (nothing UNSAVED survives, so the new revision goes with
        values of that revision); where that step cannot be drawn now, the step the player has reached."""
        step, state = getattr(self, "drawn", (None, {}))
        if step == "allocation":
            with creation(self.ctx) as (service, _):
                inv = service.get(self.ctx.owner_id, self.investigator_id, include_archived=False)
            if panel := allocation_fallback(self.ctx, inv, state):
                return panel
        try:
            return render_step(self.ctx, self.investigator_id, step,
                               **{k: v for k, v in state.items() if k not in UNSAVED})
        except CharacterError as error:
            note, embed, view = resume_screen(self.ctx, self.investigator_id, error, fallback=True)
            if note:
                embed.description = "\n".join(filter(None, (note, embed.description)))
            return embed, view


def allocation_fallback(ctx, inv, state):
    """An old points post without its prerequisites returns to the sheet editor."""
    if not steps.recoverable(inv, "allocation", state):
        from apps.discord_bot.sheet.editor import render_panel
        return render_panel(ctx, inv.id)
    return None


def resume_screen(ctx, iid, error, *, fallback=False):
    """Recheck the saved draft without stale step parameters or a Review return link."""
    from apps.discord_bot.sheet.editor import render_panel
    ctx = replace(ctx, fixing=None)
    code = getattr(error.args[0], "code", None)
    notes = []
    if code == "pulp_only" or fallback:
        if code == "pulp_only":
            notes.append(render(code, ctx.lang))
        try:
            return "\n".join(notes), *render_step(ctx, iid)
        except CharacterError as exc:
            error = exc
            code = getattr(exc.args[0], "code", None)
    if code not in ("pc_chars_next", "enter_chars_first", "not_draft"):
        raise error
    # The 7e editor already shows enter_chars_first alongside its disabled button.
    if code != "enter_chars_first":
        notes.append(render("draft_finished" if code == "not_draft" else code, ctx.lang))
    return "\n".join(notes), *render_panel(ctx, iid)


# --- step: occupation: apps/discord_bot/creation/occupation_views.py ---------------------------------------

def _occupation_step(r: StepContext, **state) -> Tuple[discord.Embed, discord.ui.View]:
    from apps.discord_bot.creation.occupation_views import occupation_step
    return occupation_step(r, **state)


# The panel's state; any of them in a step's state draws the panel, none of them the form step.
PANEL_STATE = ("group", "draft", "pos", "naming", "category", "query", "page", "queue", "before", "follow")


def _choices_step(r: StepContext, **state) -> Tuple[discord.Embed, discord.ui.View]:
    """The Choices step: every group in one form (apps/discord_bot/creation/choices_form.py); a group's own panel when the
    state names one."""
    from apps.discord_bot.creation.choices_views import choices_panel
    if any(k in state for k in PANEL_STATE):
        return choices_panel(r, **state)
    from apps.discord_bot.creation.choices_form import choices_step
    return choices_step(r, **state)


# --- step: review -------------------------------------------------------------------------

def _review_step(r: StepContext, confirm: bool = False, page: int = 0, mpage: int = 0,
                 quoted: Optional[str] = None, recheck=None) -> Tuple[discord.Embed, discord.ui.View]:
    """Review (apps/discord_bot/creation/review_views.py): the summary, what stops Finish and a button to each fix,
    on its page of fixes and of hand-entered values."""
    from apps.discord_bot.creation.review_views import review_step
    return review_step(r, confirm, page, mpage, quoted, recheck)


async def open_creation(interaction: discord.Interaction, ctx: Ctx, investigator_id: int,
                        step: Optional[str] = None, *, edit: bool = True, content: Optional[str] = None,
                        occupation_skills: bool = False) -> None:
    """Show a creation step, editing the current message (from a button) or as a new ephemeral reply."""
    def draw():
        where, state, text = step, {}, content
        if where is None:  # Review or the first fix
            from apps.discord_bot.creation.review_views import resume  # Review imports StepView
            where, state, why = resume(ctx, investigator_id)
            if occupation_skills and where in (*steps.PULP_ONLY, "characteristics"):
                with creation(ctx) as (inv_svc, _):
                    if inv_svc.get(ctx.owner_id, investigator_id).is_pulp:
                        why = f"{render('pc_tal_problems', ctx.lang)} {render(steps.TITLES[where], ctx.lang)}"
                        where, state = "choices", {}
            if why:
                text = why if not text else f"{why}\n{text}"
        return text, *render_step(ctx, investigator_id, where, **state)
    try:
        if not edit and await open_build.resume(interaction, investigator_id, draw, path=ctx.db_path):
            return
        content, embed, view = draw()
    except CharacterError as e:
        try:
            content, embed, view = resume_screen(ctx, investigator_id, e)
        except CharacterError as error:
            return await replies.reply_error(interaction, error, ctx.db_path)
    if edit:
        await replies.edit_private(interaction, content, view, embed=embed, fallback=True)
    else:
        await interaction.response.send_message(content=content, embed=embed, view=view, ephemeral=True)
