"""Pick and save one group of occupation skills, including any specializations."""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

import discord

from engine.discord import replies, step_preview, tick_menu
from engine.table import steps
from apps.discord_bot.creation.places import tag_step
from apps.discord_bot.creation import creation_display
from apps.discord_bot.creation.creation_views import Pending, StepContext, base_embed, creation
from apps.discord_bot.creation.skill_picker_views import PickerStep, add_picker, picker_status
from apps.discord_bot.creation.specialization_views import SpecNameView, Suggestions, merge_pending, spec_lines, spec_options
from apps.discord_bot.posts.panels import Ctx
from cocbot import specializations as specs
from engine.errors import CharacterError, InvalidState
from engine.table import ticks
from engine.text.i18n import Msg, label
from cocbot.db.repo_skill_defs import skill_names
from cocbot.occupations import creation_steps
from cocbot.occupations.rules import choice_count, named_slot, pick_positions, slot_picks, weapon_families
from cocbot.occupations import choices as occupation_choices
from cocbot.occupations.choices import ChoicesChanged, load_picks
from cocbot.characters.skill_bases import skill_bases
from cocbot.ui.creation_text import choices_text, occupation_label, slot_text
from cocbot.ui.skill_picker import PickerPage, build_search_index, picker_page

# --- step: choices ----------------------------------------------------------------------
#
# One panel per choice *group* (an occupation slot such as "any two other skills"). The
# player ticks skills in a multi-select — across categories, search results and pages.
# Ticks that fill the group are saved at once unless saving would return occupation points;
# a partly filled group, or a change that returns points (shown first), waits for
# **Save choices**. Ask before leaving a changed group.

def choices_panel(r: StepContext, group: Optional[int] = None, draft: Optional[Sequence[str]] = None,
                  category: Optional[str] = None, query: str = "", page: int = 0,
                  pos: Optional[int] = None, naming: Optional[str] = None, named_specs: Pending = (),
                  queue: Sequence[str] = (), before: Optional[Sequence[str]] = None, follow: Sequence = (),
                  before_specs: Pending = (), queued: bool = False
                  ) -> Tuple[discord.Embed, discord.ui.View]:
    """``named_specs``: specializations named for the draft and not saved yet; ``queue``: family skills ticked
    together with ``naming``, named next, in order (docs/PULP.md "Specializations"); ``before``: the draft as it
    was before that tick, which Back on a naming screen returns to (the whole tick is abandoned); ``follow``: the
    other groups of one form send whose ticked families are named next, each (group, other keys, families)."""
    occ = r.svc.occupation_of(r.inv)
    slots = occupation_choices.choice_slots(occ)
    picks = load_picks(r.svc.conn, r.inv.id)
    e = base_embed(r, "choices", None if naming and before is not None else "footer_choices")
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
    named_specs = merge_pending(named_specs, (), draft)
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
    lines = [creation_display.balance(r), "",       # lines around names that carry both languages: said once
             creation_display.once("choices_header", r.lang, occ=occupation_label(occ, r.lang), done=done,
                           total=len(positions), left=len(positions) - done), "",
             choices_text(occ, picks, r.names, current=(slot_i, 0) if count == 1 else None, lang=r.lang), "",
             creation_display.once("group_title", r.lang, i=group + 1, n=len(slots), slot=slot_text(slot, r.names, r.lang))]
    chosen = ", ".join(r.names.get(k, k) for k in draft)
    lines.append(r.t("fx18u_selected" if count is None else "group_selected", k=len(draft), n=count, skills=chosen) if draft
                 else r.t("group_selected_none"))
    if draft != saved and naming and not named_slot(slot):
        lines.append(r.t("survival_slot" if naming == "survival" else "cf_needs_naming", skill=naming))
    else:
        lines.append(r.t("group_unsaved") if draft != saved else r.t("group_saved_state") if saved else "")
    for skill, points in refunds:
        lines.append("↩️ " + r.t("group_refund", skill=r.names.get(skill, skill), points=points))
    if naming:                                       # the naming screen (docs/PULP.md "Specializations")
        lines += ["", *spec_lines(r, naming, "spec_intro_choice")]
        e.description = "\n".join(x for x in lines if x is not None)[:4096]
        view = ChoiceSpecView(r.ctx, r.inv.id, naming, spec_options(r, naming), slots, group, draft, saved,
                              count, back=not named_slot(slot), named_specs=named_specs, queue=queue, refunds=refunds,
                              before=before, before_specs=before_specs, follow=follow)
        view.group_card = e
        # The last form of a multi-name tick has no further families in queue.
        view.defer_name = queued or bool(queue)
        if view.save_button.disabled:
            view.save_reason = r.t("survival_slot" if naming == "survival" else "cf_needs_naming", skill=naming)
        return e, view
    status = picker_status(r, pp)
    if status:
        lines += ["", status]
    e.description = "\n".join(x for x in lines if x is not None)[:4096]
    view = ChoicesStepView(r.ctx, r.inv.id, slots, group, pp, draft, saved, r.names,
                           bases, count, named_specs=named_specs, refunds=refunds, follow=follow)
    view.group_card = e
    if options:
        # Search is restricted to this slot. Offer a name in it, in just one language.
        view.search_example = r.nbl.get("zh" if r.lang == "zh" else "en", {}).get(options[0], options[0])[:40]
    if getattr(view, "skill_select", None) is not None:          # "Listen 60 (base 20)"
        creation_display.relabel(view.skill_select, r.names, creation_display.skill_values(r, extra_bases=bases), r.lang)
    return e, view


class ChoiceExits:
    """Only links out of a changed group or form ask. Save and Discard share the requested exit."""

    save_reason = ""
    suggestion_page = 0

    def _leave(self, destination, caption):
        async def ask(it):
            if not self._pending():
                return await destination(it)

            async def save(it):
                await self._save_then(it, destination)

            # A separate edition keeps late presses and old forms off the question.
            view = PickerStep(self.ctx, self.investigator_id, "choices")
            view.rev, view.drawn = self.rev, self.drawn
            preview = steps.Preview(steps.Control("save", Msg("btn_save_group")),
                                    pending=steps.Pending(self.rev, self.group_card.description),
                                    dirty=True, reason=self.save_reason, discard="creation_discard_values")
            lines = step_preview.strip(view, preview, self.ctx.lang, save=save, discard=destination,
                                       turn=self._keep, leaving=True, embedded=True)
            if getattr(self, "build_card", None):
                lines.insert(0, f"→ **{caption}**")
            tag_step(view, self.investigator_id, *self.drawn)
            await replies.edit_private(it, "\n".join(filter(None, lines)), view, embed=self.group_card, fallback=True)
        return ask

    async def _keep(self, it, *, leaving):
        await self.show(it, "choices", **self.drawn[1], suggestion_page=self.suggestion_page, rev=self.rev)

    def _goto(self, step, caption=None):
        async def move(it, *, content=None):
            await self.show(it, step, content=content)
        code = "ag_nav_other" if step == "age" else creation_steps.TITLES[step]
        return self._leave(move, caption or self.t(code))

    async def _to_sheet(self, interaction, *, content=None):
        sheet = super()._to_sheet

        async def move(it, *, content=content):
            await sheet(it, content=content)
        await self._leave(move, self.t("nav_sheet"))(interaction)


class GroupExits(ChoiceExits):
    def _pending(self):
        # Naming an existing pick again can leave a definition but no change to write.
        return self.draft != self.saved or self.follow

    async def _save_then(self, it, destination):
        await self.save_group(it, self.draft, self.refunds, then=destination)

    def _goto_group(self, target):
        async def move(it, *, content=None):
            await self.show(it, "choices", group=target, content=content)
        return self._leave(move, self.t("btn_prev_group" if target < self.group else "btn_next_group"))


class ChoicesStepView(GroupExits, PickerStep):
    def __init__(self, ctx: Ctx, investigator_id: int, slots: List[int], group: int, pp: Optional[PickerPage],
                 draft: Sequence[str], saved: Sequence[str], names: Dict[str, str],
                 bases: Dict[str, Optional[int]], count: Optional[int], named_specs: Pending = (),
                 refunds: Sequence[Tuple[str, int]] = (), follow: Sequence = ()):
        super().__init__(ctx, investigator_id, "choices")
        self.follow = tuple(follow)
        self.slots, self.group, self.draft, self.saved, self.count = slots, group, tuple(draft), tuple(saved), count
        self.named_specs, self.refunds = tuple(named_specs), tuple(refunds)    # refunds: as shown for this draft
        lang = ctx.lang
        if pp is not None:
            hint = "fx18u_weapon_hint" if count is None else "group_ph"
            add_picker(self, pp, names, bases, label(hint, lang, 120, i=group + 1, n=len(slots), k=count),
                            many=ticks.Many(count or len(pp.keys), ticked=self.draft))
        if len(slots) > 1:
            for code, target in (("btn_prev_group", group - 1), ("btn_next_group", group + 1)):
                b = discord.ui.Button(label=label(code, lang, 80), row=2, style=discord.ButtonStyle.secondary,
                                      disabled=not 0 <= target < len(slots))
                b.callback = self._goto_group(target)  # type: ignore[assignment]
                self.add_item(b)
        if slots:
            self.save_button = discord.ui.Button(label=label("btn_save_group", lang, 80), emoji="✅", row=3,
                                                 style=discord.ButtonStyle.secondary,
                                                 disabled=self.draft == self.saved and not self.follow)
            self.kinds[self.save_button] = "commit"
            self.save_button.callback = self._save  # type: ignore[assignment]
            self.add_item(self.save_button)
            self.clear_button = discord.ui.Button(label=label("btn_clear_group", lang, 80), row=3,
                                                  style=discord.ButtonStyle.secondary, disabled=not self.draft)
            self.clear_button.callback = self._clear  # type: ignore[assignment]
            self.add_item(self.clear_button)
            self.all_button = discord.ui.Button(label=label("cf_btn_all", lang, 80), row=3,
                                                style=discord.ButtonStyle.secondary)
            self.all_button.callback = self._goto("choices", self.all_button.label)  # type: ignore[assignment]
            self.add_item(self.all_button)

    def matches(self, view):
        # Back can offer the same live controls again only for the exact original draft and list.
        return (isinstance(view, ChoicesStepView) and not self.is_finished() and self.rev == view.rev
                and self.picker == view.picker and self._state() == view._state()
                and self.saved == view.saved and self.refunds == view.refunds and self.count == view.count)

    def _state(self, **kw):
        pp = getattr(self, "picker", None)
        state = {"group": self.group, "draft": self.draft, "category": pp.category if pp else None,
                 "query": pp.query if pp else "", "page": pp.page if pp else 0, "named_specs": self.named_specs,
                 "follow": self.follow}
        state.update(kw)
        return state

    async def picker_navigate(self, interaction: discord.Interaction, category: Optional[str], query: str,
                              page: int) -> None:
        await self.show(interaction, "choices", **self._state(category=category, query=query, page=page))

    async def picker_selected_many(self, interaction: discord.Interaction, keys: List[str]) -> None:
        """Ticks on this page replace this page's part of the draft; the rest of the draft stays."""
        on_page = set(self.picker.keys)
        new = ticks.replaced(self.draft, self.picker.keys, keys, page_last=True)
        families = [k for k in new if specs.is_family(k) and k in on_page]
        if families and (self.count is None or len(keys) <= self.count):
            kept = tuple(k for k in new if k not in families)
            view = await self.show(interaction, "choices", **self._state(
                draft=kept, naming=families[0], queue=tuple(families[1:]), before=self.draft,
                before_specs=self.named_specs))
            if isinstance(view, ChoiceSpecView) and not getattr(self, "build_card", None):
                view.return_group = self
            return
        if self.count is not None and len(new) > self.count:
            await replies.reply_error(interaction, InvalidState(Msg("group_too_many", n=self.count)), self.ctx.db_path)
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
                         named_specs: Optional[Sequence[Tuple[str, str, str]]] = None, settle: bool = False,
                         *, then=None) -> None:
        """Save the group. ``shown_refunds``: the refund the player saw (or [] for a save made without
        showing one); the service saves only when the saved state still gives exactly that. ``settle``: a
        family was named with the pick already saved; that settles the group, so the queue moves on."""
        await replies.defer_private(interaction)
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
                                                       or "—"), follow, occ, picks, then, names)
            return
        slot_i = self.slots[self.group]
        named_specs = merge_pending(self.named_specs if named_specs is None else named_specs, (), keys)
        expect = None if shown_refunds is None else (self.saved, list(shown_refunds))
        try:
            with creation(self.ctx) as (inv_svc, svc):
                svc.set_slot_picks(self.ctx.owner_id, self.investigator_id, slot_i, list(keys), pending=named_specs,
                                   expect=expect, expect_rev=self.rev)
                self.edition.saved = True
                inv = inv_svc.get(self.ctx.owner_id, self.investigator_id)
                occ = svc.occupation_of(inv)
                picks = load_picks(svc.conn, inv.id)
                names = skill_names(svc.conn, self.ctx.lang)
        except ChoicesChanged as e:         # shown again with the numbers as they are now; nothing saved
            await self.show(interaction, "choices", content=replies.error_text(e, self.ctx.lang, self.ctx.db_path),
                            **self._state(draft=tuple(keys), named_specs=named_specs, naming=None, queue=()))
            return
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        saved = self.t("group_saved_msg", skills=", ".join(names.get(k, k) for k in keys) or "—")
        await self._after_save(interaction, saved, follow, occ, picks, then, names)

    async def _after_save(self, interaction, saved: str, follow: Sequence, occ, picks, then, names) -> None:
        if follow:                                   # another group of the same form send has a family to name
            group, kept, families = follow[0]
            slot_n = self.slots[group]
            before = slot_picks(picks, slot_n)
            if then:
                saved += "\n" + self.t("survival_select" if families[0] == "survival" else "cf_needs_naming",
                                        skill=names.get(families[0], families[0]))
            await self.show(interaction, "choices", content=saved, rev=None, saved=True, group=group, draft=tuple(kept),
                            naming=families[0], queue=tuple(families[1:]), before=before, follow=follow[1:])
            return
        if then:
            return await then(interaction, content=saved)
        open_groups = [g for g, i in enumerate(self.slots)
                       if any((i, p) not in picks for p in range(choice_count(occ.slots[i])))]
        if not open_groups:
            await self.show(interaction, "allocation", content=saved + "\n" + self.t("choices_done"), saved=True)
            return
        if self.group in open_groups:                # partly filled: stay here
            await self.show(interaction, "choices", content=saved, group=self.group, saved=True)
            return
        await self.show(interaction, "choices", content=saved, saved=True)      # back to every group

    async def apply_pick(self, interaction: discord.Interaction, skill_key: str) -> None:
        """Add one skill to this group and save it (used by commands and tests)."""
        keys = [k for k in self.draft if k != skill_key] + [skill_key]
        if self.count is not None and len(keys) > self.count:
            keys = keys[-self.count:]
        await self.save_group(interaction, keys)


class ChoiceSpecView(GroupExits, SpecNameView):
    """Choices step: the specialization named is this group's pick. It is saved at once unless saving
    would return occupation points (then **Save choices**), the rule of the other groups."""

    def __init__(self, ctx: Ctx, investigator_id: int, family: str, options: Suggestions,
                 slots: List[int], group: int, draft: Sequence[str], saved: Sequence[str], count: Optional[int],
                 back: bool = False, named_specs: Pending = (), queue: Sequence[str] = (),
                 refunds: Sequence[Tuple[str, int]] = (), before: Optional[Sequence[str]] = None,
                 follow: Sequence = (), before_specs: Pending = ()):
        super().__init__(ctx, investigator_id, "choices", family, options)
        self.suggestion_page = options[1]
        self.follow = tuple(follow)
        self.slots, self.group, self.draft, self.saved, self.count = slots, group, tuple(draft), tuple(saved), count
        self.named_specs, self.queue, self.refunds = tuple(named_specs), tuple(queue), tuple(refunds)
        self.before = None if before is None else tuple(before)     # the draft before the tick (Back)
        self.before_specs = tuple(tuple(spec) for spec in before_specs)
        lang = ctx.lang
        if back:                                  # opened by ticking the family in a group: back to its menu
            self.add_back(self._leave(self._back, self.t("btn_back")))
        if len(slots) > 1:
            for code, target in (("btn_prev_group", group - 1), ("btn_next_group", group + 1)):
                b = discord.ui.Button(label=label(code, lang, 80), row=2, style=discord.ButtonStyle.secondary,
                                      disabled=not 0 <= target < len(slots))
                b.callback = self._goto_group(target)  # type: ignore[assignment]
                self.add_item(b)
        # opened by ticking (back): the selection is saved only once every family ticked is named
        self.save_button = discord.ui.Button(label=label("btn_save_group", lang, 80), emoji="✅", row=3,
                                             style=discord.ButtonStyle.secondary,
                                             disabled=self.draft == self.saved or back)
        self.kinds[self.save_button] = "commit"
        self.save_button.callback = self._save  # type: ignore[assignment]
        self.add_item(self.save_button)
        self.all_button = discord.ui.Button(label=label("cf_btn_all", lang, 80), row=3,
                                            style=discord.ButtonStyle.secondary)
        self.all_button.callback = self._goto("choices", self.all_button.label)  # type: ignore[assignment]
        self.add_item(self.all_button)

    # the Choices step's own rules for saving a group (the view supplies slots, group, saved, _state)
    compare_first = ChoicesStepView.compare_first
    refunds_for = ChoicesStepView.refunds_for
    save_group = ChoicesStepView.save_group
    _after_save = ChoicesStepView._after_save

    def _state(self, **kw):
        state = {"group": self.group, "draft": self.draft, "named_specs": self.named_specs, "follow": self.follow}
        state.update(kw)
        return state

    def _pending(self):
        # A single unanswered naming prompt alone has no pick yet. A tick can also
        # have temporarily displaced a previously staged pick or definition.
        return (super()._pending() or self.queue or self.defer_name or self.named_specs or self.before_specs
                or self.before is not None and self.before != self.saved)

    return_group = None   # Live controls only. Never put these in the draft or an address.

    async def show(self, *args, **kwargs):
        view = await super().show(*args, **kwargs)
        if isinstance(view, ChoiceSpecView) and view.group == self.group and view.before is not None:
            view.return_group = self.return_group
        return view

    def _parent(self, **kw):
        # Only a return or a continuation of this naming queue needs the original filter.
        origin = self.drawn[1]
        return self._state(**{k: origin[k] for k in ("category", "query", "page") if k in origin}, **kw)

    async def _back(self, interaction: discord.Interaction) -> None:
        """Back abandons the whole tick that opened the naming: every family ticked with it, the names given
        to the ones before it, and the other skills ticked with it; the draft is as it was before the tick."""
        draft = self.draft if self.before is None else self.before
        await self.show(interaction, "choices", reuse=self.return_group, **self._parent(
            draft=draft, named_specs=self.before_specs if self.before is not None else self.named_specs))

    async def _save(self, interaction: discord.Interaction) -> None:
        await self.save_group(interaction, self.draft, self.refunds)

    async def use(self, interaction: discord.Interaction, key: str, points: Optional[str], pend: Pending, *, from_form=False) -> None:
        new = tick_menu.addition((key,)).apply(self.draft, page_last=True)
        if self.count is not None and len(new) > self.count:
            if self.count == 1:
                new = (key,)
            else:
                await replies.reply_error(interaction, InvalidState(Msg("group_too_many", n=self.count)), self.ctx.db_path)
                return
        named_specs = merge_pending(self.named_specs, pend, new)
        name = self.pending_name
        content = self.t("spec_named_msg", skill={"en": name, "zh": name})
        if self.queue:               # more family skills were ticked with this one: name the next
            await self.show(interaction, "choices", content=content,
                            **self._parent(draft=new, named_specs=named_specs, before=self.before, queued=True,
                                           before_specs=self.before_specs, naming=self.queue[0], queue=self.queue[1:]))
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
