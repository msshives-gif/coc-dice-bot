"""Choose or type a specialization before saving a skill or spending points."""
from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

import discord

from apps.discord_bot.creation.creation_views import Pending, StepContext, creation, pending_name
from apps.discord_bot.creation.skill_picker_views import PickerStep, page_labels, position
from engine.discord import announcer, delivery, picker, pick_controls, pick_listing, replies, sheet_fields
from apps.discord_bot.posts.panels import PANEL_TIMEOUT, Ctx
from engine.discord.screen_tags import tag_form
from cocbot import specializations as specs
from engine.errors import CharacterError, InvalidState
from engine.text.i18n import Msg, label
from cocbot.db.repo_skill_defs import skill_names
from cocbot.occupations.point_batches import MODE_SET
from cocbot.ui.creation_text import skill_total_labels

def merge_pending(old: Sequence[Tuple[str, str, str]], new: Sequence[Tuple[str, str, str]],
                   keep: Sequence[str]) -> Pending:
    """The specializations named and not saved yet that are still used by ``keep`` (the draft), newest last, one per key."""
    out = {p[0]: tuple(p) for p in (*old, *new)}
    return tuple(p for k, p in out.items() if k in keep)


# --- naming a specialization (cocbot.specializations; docs/PULP.md "Specializations") -------------
#
# One screen for every place a family's own skill (Language, Pilot, Survival, Lore) has to be named:
# a menu of the specializations already named (the hero's own first) and the book's suggestions, and
# **Type another…** for a new name. What happens to the one chosen depends on where the screen was
# opened: an occupation choice (ChoiceSpecView), personal interest points (InterestSpecView) or archetype
# points (ArchetypeSpecView).

PLAIN = ":"  # cannot occur in a saved label


Suggestions = Tuple[Tuple[Tuple[str, str, str], ...], int, int]


def spec_options(r: StepContext, family: str) -> Suggestions:
    """(value, label, description) and the page position; the label is what the player would
    roll first and the base beside it ("French 41 (base 1)"), or the name when the base is not known."""
    from apps.discord_bot.creation.creation_display import skill_values
    mine = set(specs.held(r.svc.conn, r.inv.id))
    suggested = {specs.key_for(family, s) for s in specs.suggestions(family)}
    value = skill_values(r)
    family_base = value(family)[1]
    named = specs.name_options(r.svc.conn, family, r.inv.id, limit=None)
    values = [value(key) if key else (family_base, family_base) for _, key in named]
    with_base = [n for n, (_, base) in enumerate(values) if base is not None]
    shown = dict(zip(with_base, skill_total_labels([(named[n][0], *values[n]) for n in with_base], r.lang)))
    out = []
    for n, (text, key) in enumerate(named):    # the labels give way together: two names never read the same
        code = ("spec_opt_yours" if key in mine else "spec_opt_suggested" if key is None or key in suggested
                else "spec_opt_named")
        out.append((text, shown.get(n, text), r.lbl(code, 100)))
    if family == "survival":
        # Keep the plain choice on the first page without losing the displaced suggestion.
        out.insert(pick_listing.PAGE - 1, (PLAIN, r.lbl("survival_label", 100), r.lbl("survival_plain", 100)))
    return pick_controls.window(out, r.suggestion_page)


def spec_lines(r: StepContext, family: str, intro: str) -> List[str]:
    if family == "survival":
        return [r.t("survival_menu")]
    lines = [f"**{r.t('spec_title', skill=family)}**", r.t(intro), r.t("spec_intro")]
    if not specs.children(r.svc.conn, family) and not specs.suggestions(family):
        lines.append(r.t("spec_none_yet"))
    return lines


class SpecNameView(PickerStep):
    """The naming menu and the **Type another…** button; subclasses say what choosing one does (``use``)."""

    two_fields = False             # the typed form also asks for interest points
    defer_name = False             # acknowledge a naming queue before rebuilding its screen

    def __init__(self, ctx: Ctx, investigator_id: int, step: str, family: str, options: Suggestions):
        super().__init__(ctx, investigator_id, step)
        self.family = family
        lang = ctx.lang
        shown, page, pages = options
        if shown:
            title = label("survival_select" if family == "survival" else "spec_select_ph", lang, 120)
            self.spec_select = pick_controls.menu(self, shown, title + position(lang, page + 1, pages), self._on_select, row=0)
        self.type_button = discord.ui.Button(label=label("spec_btn_type", lang, 80), emoji="✏️", row=1,
                                             style=discord.ButtonStyle.primary)
        self.type_button.callback = self._on_type  # type: ignore[assignment]
        self.add_item(self.type_button)
        pick_controls.arrows(self, picker.Spot(page=page), pages, self._turn, page_labels(lang), row=1)

    async def _turn(self, interaction, there):
        step, state = self.drawn
        await self.show(interaction, step, **state, suggestion_page=there.page, rev=self.rev)

    def add_back(self, callback) -> None:
        self.back_button = discord.ui.Button(label=label("btn_back", self.ctx.lang, 80), emoji="↩️", row=1,
                                             style=discord.ButtonStyle.secondary)
        self.back_button.callback = callback  # type: ignore[assignment]
        self.add_item(self.back_button)

    async def _on_select(self, interaction: discord.Interaction, value: str) -> None:
        if self.family == "survival" and value == PLAIN:
            self.pending_name = self.t("survival_label")
            await self.use(interaction, self.family, None, ())
            return
        await self.named(interaction, value, selected=True)

    async def _on_type(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(SpecNameModal(self))

    async def named(self, interaction: discord.Interaction, text: str, points: Optional[str] = None,
                    base: Optional[str] = None, *, selected: bool = False, typed: str = "") -> None:
        """Check the name (nothing is written: the definition is made by the service call that saves the
        pick or the points using it) and hand on (key, family, stored label[, base]). A name that leads to a
        fixed skill (Photography in Art/Craft; any skill in Custom skill) hands on that skill, nothing to define.
        ``base``: typed with a new name in a TYPED_BASE family; an existing one keeps its own."""
        try:
            with creation(self.ctx) as (_, svc):
                prepare = specs.prepare if selected else specs.prepare_input
                key, label_text, exists = prepare(svc.conn, self.family, text)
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
            if typed:
                lang = replies.presser_language(self.ctx.db_path, interaction)
                return await replies.private(interaction, replies.error_text(e, lang, self.ctx.db_path) + typed)
            if selected or not (text.strip() or points and points.strip()):
                return await replies.reply_error(interaction, e, self.ctx.db_path)
            lang = replies.presser_language(self.ctx.db_path, interaction)
            reason = replies.error_text(e, lang, self.ctx.db_path)

            def escaped(value):
                return discord.utils.escape_mentions(discord.utils.escape_markdown(value, ignore_links=False))

            typed = escaped(text)
            if points and points.strip():
                typed += f"\n{label('spec_modal_points', lang, 45)} · {escaped(points)}"
            return await replies.private(interaction, f"{reason}\n{label('creation_unsaved_values', lang, 80)}\n{typed}",
                                         allowed_mentions=discord.AllowedMentions.none())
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
        # Group search and naming share a restart destination. Only the latter gets the name hint.
        tag_form(self, parent, marker="f" if hasattr(parent, "group") else "")
        self.parent = parent
        self.defer_update = parent.defer_name
        if self.defer_update:
            self.edition = parent.edition
        sug = specs.suggestions(parent.family)
        example = "spec_example_language" if parent.family == "language_foreign" else f"b2_example_{parent.family}"
        ph = sug[0] if sug else label(example, "en" if lang == "both" else lang, 100)
        self.name_input = self.add_text(label("spec_modal_label", lang, 45), required=True, max_length=specs.NAME_INPUT_MAX,
                                        placeholder=ph[:100])
        self.base_input = None                            # a new Fighting, Firearms or custom skill: its base
        if parent.family in specs.TYPED_BASE:
            default = specs.TYPED_BASE[parent.family]
            self.base_input = self.add_text(
                label("b2_base_label", lang, 45),
                max_length=2,
                placeholder=label("b2_base_ph" if default is None else "b2_base_ph_default", lang, 100, n=default),
            )
        self.points_input = None
        if parent.two_fields:
            set_mode = getattr(parent, "mode", MODE_SET) == MODE_SET
            self.points_input = self.add_text(
                label("spec_modal_points", lang, 45),
                max_length=3 if set_mode else 4,
                placeholder=label("field_ph_set" if set_mode else "field_ph_add", lang, 100),
            )

    async def _scheduled_task(self, interaction, *args, **kwargs):
        # Reserve the issuing list before announcer can wait for the modal acknowledgement.
        # Shared forms already have the card's own dispatcher and overlap guard.
        if not self.defer_update or getattr(self, "build_card", None):
            return await super()._scheduled_task(interaction, *args, **kwargs)
        if not self.edition.claim():
            return await self.edition.old(interaction, self.parent.ctx.db_path)
        try:
            rec = delivery.record(interaction)
            interaction.extras["picker_claim"] = self.edition
            return await super()._scheduled_task(interaction, *args, **kwargs)
        finally:
            if not rec.replaced:
                self.edition.claimed = False

    async def interaction_check(self, interaction):
        # A retry can refresh this modal's TextInputs while the first defer is in flight.
        sheet_fields.capture(self, interaction)
        return await super().interaction_check(interaction)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        self.parent.compare_first()                       # out of date before what was typed is judged

        def value(field):
            return None if field is None else sheet_fields.submitted(interaction, field) or ""

        await self.parent.named(interaction, value(self.name_input), value(self.points_input), value(self.base_input))

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:  # type: ignore[override]
        await self.parent.on_error(interaction, error, None)
