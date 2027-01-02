"""The Choices step as one form.

The step shows every group the occupation leaves open, with what is picked and what is not, and one main button,
**Fill in choices**, that opens a Discord form holding the groups: a radio group for "one of" a short list, a tick-box
group for "exactly N of" one, a select menu for a longer list, a one-line text box for a slot that only needs a name.
One submission saves every group in it through the same service call the one-group panels use
(CreationService.set_slot_picks), all inside one transaction.
A change that would return occupation points writes nothing at first: the
step shows what would be returned, with Confirm and Cancel.

What a form cannot hold stays on the one-group panel (choices_views.choices_panel), reached from a button named
for the group: "any N skills", a list longer than a select menu holds, and the naming of a family ticked in a list
(Science, Firearms: the naming screen opens after the form is sent). The panels also stay reachable from "One group
at a time", for a Discord app that does not draw the newer form parts.

Limits (read from discord.py 2.7.1 discord/ui/{modal,radio,checkbox,label,select}.py and Discord's component
reference, developers/components/reference.mdx, and interactions/receiving-and-responding.mdx): a form holds 1 to 5
top-level parts and a title of 45 characters; a label 45 characters and its description 100; a radio group 2 to 10
options; a tick-box group 1 to 10 options with min 0-10 and max 1-10; a select menu 25 options; option labels, values
and descriptions 100; a text box's placeholder 100. Every part can be preselected (default on an option, a text
box's default).
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from engine.storage.one_tx import one_tx
from engine.discord import announcer, replies
import discord

from apps.discord_bot.creation import creation_display
from apps.discord_bot.creation.choices_views import ChoiceExits
from apps.discord_bot.creation.creation_views import base_embed, creation
from apps.discord_bot.creation.skill_picker_views import PickerStep
from apps.discord_bot.posts.panels import PANEL_TIMEOUT
from cocbot import specializations as specs
from engine.errors import CharacterError
from engine.text.i18n import Msg, label, render
from cocbot.db.repo_skill_defs import skill_names
from cocbot.occupations.rules import choice_count, named_slot, slot_picks, weapon_families
from cocbot.occupations.choices import ChoicesChanged, choice_slots, load_picks, load_points
from cocbot.occupations.service import CreationService
from cocbot.ui.creation_text import choices_text, occupation_label, skill_total_labels, slot_text
from cocbot.ui.skill_picker import OTHER_GROUP, group_label, group_of
from engine.discord.screen_tags import tag_form

FORM_PARTS = 5          # top-level parts of one form
RADIO_MIN, RADIO_MAX = 2, 10
BOXES_MAX = 10
SELECT_MAX = 25
LABEL_MAX, DESC_MAX, TITLE_MAX, OPTION_MAX, PLACEHOLDER_MAX = 45, 100, 45, 100, 100

Draft = Tuple[Tuple[int, Tuple[str, ...], Optional[str]], ...]     # (slot, keys ticked, text typed) per part


@dataclass(frozen=True)
class Part:
    """One group of the occupation as one part of a form."""
    group: int                  # index among the choice slots
    slot: int                   # index among the occupation's slots
    kind: str                   # radio | boxes | select | name
    count: int
    options: Tuple[str, ...] = ()
    family: Optional[str] = None
    weapons: bool = False


@dataclass
class Plan:
    occ: object
    slots: List[int]
    parts: List[Part]
    picker: List[int]           # groups that fit no form part (their own panel)
    picks: Dict[Tuple[int, int], str]

    def saved(self, slot: int) -> Tuple[str, ...]:
        return slot_picks(self.picks, slot)

    def open(self, slot: int) -> bool:
        return len(self.saved(slot)) < choice_count(self.occ.slots[slot])

    @property
    def forms(self) -> List[List[Part]]:
        return [self.parts[i:i + FORM_PARTS] for i in range(0, len(self.parts), FORM_PARTS)]


def plan(r) -> Plan:
    """Which part of a form each group takes, or the panel when none fits (module docstring)."""
    occ = r.svc.occupation_of(r.inv)
    slots = choice_slots(occ)
    picks = load_picks(r.svc.conn, r.inv.id)
    p = Plan(occ, slots, [], [], picks)
    for g, slot_i in enumerate(slots):
        slot = occ.slots[slot_i]
        count = choice_count(slot)
        if named_slot(slot):
            family = slot.options[0]
            if family in specs.TYPED_BASE:                 # a new name there also needs its base: the panel asks
                p.picker.append(g)
            else:
                p.parts.append(Part(g, slot_i, "name", 1, family=family))
            continue
        if slot.kind == "any":
            p.picker.append(g)
            continue
        saved = p.saved(slot_i)
        options = r.svc.pick_options(r.inv, slot_i, 0)
        options = tuple(dict.fromkeys([*options, *[k for k in saved if k not in options]]))
        if not options or len(options) > SELECT_MAX:
            p.picker.append(g)
        elif weapon_families(slot):
            p.parts.append(Part(g, slot_i, "select", 1, options, weapons=True))
        elif count == 1 and RADIO_MIN <= len(options) <= RADIO_MAX:
            p.parts.append(Part(g, slot_i, "radio", 1, options))
        elif len(options) <= BOXES_MAX:
            p.parts.append(Part(g, slot_i, "boxes", min(count, len(options)), options))
        else:
            p.parts.append(Part(g, slot_i, "select", min(count, len(options)), options))
    return p


def _saved_text(conn, key: str, lang: str) -> str:
    """What the text box of a name slot shows for the name saved: the stored label of a specialization, else the
    skill's name (a fixed skill the name led to)."""
    row = conn.execute("SELECT spec_label, parent_key FROM skill_defs WHERE key = ?", (key,)).fetchone()
    if row is not None and row[0]:
        return specs.editable_label(conn, row[1], row[0], lang)
    return skill_names(conn, "en" if lang == "both" else lang).get(key, key)


def _each(r, key: str) -> Dict[str, str]:
    return {lang: r.nbl.get(lang, {}).get(key) or r.names.get(key, key) for lang in ("en", "zh")}


def _topics(r, part: Part) -> List[Dict[str, str]]:
    """What a list is about, in each language, best first: the two names of a two-way choice, the skill group all
    its options share ("Social", "Firearms"), its number."""
    out = []
    if len(part.options) == 2:
        a, b = (_each(r, k) for k in part.options)
        out.append({lang: render("cf_topic_two", lang, a=a[lang], b=b[lang]) for lang in ("en", "zh")})
    groups = {group_of(k) for k in part.options}
    if len(groups) == 1 and OTHER_GROUP[0] not in groups:
        g = groups.pop()
        out.append({"en": group_label(g, "en"), "zh": group_label(g, "zh")})
    out.append({lang: render("cf_topic_n", lang, i=part.group + 1) for lang in ("en", "zh")})
    return out


def part_label(r, part: Part) -> str:
    """The part's label: what the group is for and how many to choose, the first topic that fits."""
    if part.kind == "name":
        if part.family == "survival":
            return r.lbl("survival_slot", LABEL_MAX)
        return r.lbl("cf_label_name", LABEL_MAX, skill=part.family)
    code = "fx18u_weapon_label" if part.weapons else "cf_label_one" if part.count == 1 else "cf_label_n"
    for topic in _topics(r, part):
        for lang in ((r.lang, "en") if r.lang == "both" else (r.lang,)):
            text = render(code, lang, r.nbl, topic=topic, n=part.count)
            if len(text) <= LABEL_MAX:
                return text
    return r.lbl(code, LABEL_MAX, topic=_topics(r, part)[-1], n=part.count)


def part_description(r, part: Part) -> str:
    if part.family == "survival":
        return r.lbl("survival_choice_hint", DESC_MAX)
    if part.weapons:
        return r.lbl("fx18u_weapon_hint", DESC_MAX)
    code = {"radio": "cf_desc_one", "boxes": "cf_desc_n", "select": "cf_desc_select", "name": "cf_desc_name"}[part.kind]
    if part.kind in ("boxes", "select") and part.count == 1:
        code = "cf_desc_one"
    return r.lbl(code, DESC_MAX, n=part.count)


def name_hint(r, family: str) -> str:
    """One usable name, including on a bilingual form."""
    for text, _ in specs.name_options(r.svc.conn, family, r.inv.id):
        return specs.editable_label(r.svc.conn, family, text, r.lang)
    example = "spec_example_language" if family == "language_foreign" else f"b2_example_{family}"
    return label(example, "en" if r.lang == "both" else r.lang, PLACEHOLDER_MAX)


def _part_texts(r, p: Plan, saved: Dict[int, Tuple[str, ...]]) -> Dict[int, dict]:
    """Per slot in a form: its label, description, option labels ("Listen 60 (base 20)"), the text box's hint
    and the name saved, all read while the step is drawn."""
    value = creation_display.skill_values(r)
    out: Dict[int, dict] = {}
    for part in p.parts:
        skills = [k for k in part.options if not specs.is_family(k)]
        shown = dict(zip(skills, skill_total_labels([(r.names.get(k, k), *value(k)) for k in skills], r.lang,
                                                    OPTION_MAX)))      # two different skills never read the same
        for k in part.options:
            if specs.is_family(k):
                code = "survival_slot" if k == "survival" else "cf_opt_family"
                shown[k] = r.lbl(code, OPTION_MAX, skill=k)
        options = [(shown[k], k) for k in part.options]
        mine = saved.get(part.slot, ())
        out[part.slot] = {
            "label": part_label(r, part), "description": part_description(r, part), "options": options,
            "placeholder": name_hint(r, part.family) if part.kind == "name" else None,
            "saved_text": _saved_text(r.svc.conn, mine[0], r.lang) if part.kind == "name" and mine else None}
    return out


# --- the step ----------------------------------------------------------------------------------

def choices_step(r, cf_draft: Draft = (), cf_refunds: Sequence[Tuple[str, int]] = (), named_specs=(), **_):
    """The Choices step (module docstring). cf_draft: answers sent and not saved (a name refused, or a change
    awaiting Confirm), shown in the form again; cf_refunds: what Confirm would return."""
    occ = r.svc.occupation_of(r.inv)
    p = plan(r)
    e = base_embed(r, "choices")
    if not p.slots:
        e.description = "\n".join((creation_display.balance(r), "", r.t("choices_none", occ=occupation_label(occ, r.lang))))
        return e, ChoicesFormView(r, p, (), (), ())
    total = sum(choice_count(occ.slots[i]) for i in p.slots)
    done = sum(min(len(p.saved(i)), choice_count(occ.slots[i])) for i in p.slots)
    lines = [creation_display.balance(r), "",
             creation_display.once("choices_header", r.lang, occ=occupation_label(occ, r.lang), done=done, total=total,
                           left=total - done), "",
             choices_text(occ, p.picks, r.names, lang=r.lang)]
    if cf_refunds:
        lines.append("")
        lines += [r.t("cf_refund", skill=k, points=n) for k, n in cf_refunds]
        lines.append(r.t("cf_confirm_q"))
    e.description = "\n".join(x for x in lines if x is not None)[:4096]
    view = ChoicesFormView(r, p, tuple(cf_draft), tuple(cf_refunds), tuple(named_specs))
    view.group_card = e
    if cf_draft and not cf_refunds:
        view.save_reason = f"{r.t('pc_tal_problems')} {r.t('cf_btn_fill')}"
    return e, view


@contextmanager
def _service(ctx):
    with creation(ctx) as (_, svc):
        yield svc


class ChoicesFormView(ChoiceExits, PickerStep):
    def __init__(self, r, p: Plan, draft: Draft, refunds: Sequence[Tuple[str, int]], named_specs):
        super().__init__(r.ctx, r.inv.id, "choices")
        self.r, self.plan, self.draft, self.refunds, self.named_specs = r, p, draft, tuple(refunds), named_specs
        self.saved_at_draw = {slot: p.saved(slot) for slot in p.slots}
        self.texts = _part_texts(r, p, self.saved_at_draw)      # read now: the form opens after the database closes
        lang = r.lang
        self.form_buttons: List[discord.ui.Button] = []
        self.picker_buttons: List[discord.ui.Button] = []
        self.confirm_button = self.cancel_button = self.panels_button = None
        self.unfinished = bool(draft or refunds or any(p.open(slot) for slot in p.slots))
        if not p.slots:
            return
        if refunds:
            self.confirm_button = discord.ui.Button(label=label("cf_btn_confirm", lang, 80), emoji="✅", row=0,
                                                    style=discord.ButtonStyle.secondary)
            self.kinds[self.confirm_button] = "commit"
            self.confirm_button.callback = self._confirm  # type: ignore[assignment]
            self.cancel_button = discord.ui.Button(label=label("cf_btn_cancel", lang, 80), row=0,
                                                   style=discord.ButtonStyle.secondary)
            self.cancel_button.callback = self._cancel  # type: ignore[assignment]
            self.add_item(self.confirm_button)
            self.add_item(self.cancel_button)
            return
        forms = p.forms
        main = next((i for i, f in enumerate(forms) if any(p.open(part.slot) for part in f)), None)
        for i, _ in enumerate(forms[:5]):
            text = label("cf_btn_fill", lang, 80) if len(forms) == 1 else \
                label("cf_btn_form", lang, 80, i=i + 1, n=len(forms))
            b = discord.ui.Button(label=text, emoji="📝" if i == main else None, row=0,
                                  style=discord.ButtonStyle.secondary)
            self.forward(b, i == main)
            b.callback = self._open_form(i)  # type: ignore[assignment]
            self.add_item(b)
            self.form_buttons.append(b)
        for g in p.picker[:5]:
            slot = p.occ.slots[p.slots[g]]
            shown = {code: slot_text(slot, {**r.names, **r.nbl.get(code, {})}, code) for code in ("en", "zh")}
            b = discord.ui.Button(label=r.lbl("cf_btn_picker", 80, slot=shown), row=1,
                                  style=discord.ButtonStyle.secondary)
            self.forward(b, p.open(p.slots[g]))
            b.callback = self._goto_panel(g, b.label)  # type: ignore[assignment]
            self.add_item(b)
            self.picker_buttons.append(b)
        if forms:                          # every group is on a panel already when no form holds one
            self.panels_button = discord.ui.Button(label=label("cf_btn_panels", lang, 80), row=2,
                                                   style=discord.ButtonStyle.secondary)
            first_open = next((g for g, s in enumerate(p.slots) if p.open(s)), 0)
            self.panels_button.callback = self._goto_panel(first_open, self.panels_button.label)  # type: ignore[assignment]
            self.add_item(self.panels_button)

    def navigation(self, r, step, order):
        super().navigation(r, step, order)
        if not self.unfinished and r.ctx.fixing is None:
            onward = discord.ui.Button(label=r.lbl("chars_next", 80), emoji="▶️", row=3,
                                       style=discord.ButtonStyle.secondary)
            onward.callback = self._goto("allocation")
            self.onward(onward)
            self.add_item(onward)

    # --- buttons ---
    def _open_form(self, i: int):
        async def cb(interaction: discord.Interaction) -> None:
            await interaction.response.send_modal(ChoicesModal(self, i))
        return cb

    def _pending(self):
        return self.draft or self.refunds

    def _goto_panel(self, group: int, caption):
        async def cb(interaction, *, content=None):
            await self.show(interaction, "choices", group=group, content=content)
        return self._leave(cb, caption)

    async def _save_then(self, it, destination):
        if self.refunds:
            await self._confirm(it, then=destination)

    async def _cancel(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "choices", content=self.r.t("cf_cancelled"))

    async def _confirm(self, interaction: discord.Interaction, *, then=None) -> None:
        """Everything the send held: the changed groups saved, then each ticked family's naming screen, as an
        unconfirmed send does."""
        self.compare_first()
        changed: Dict[int, Tuple[str, ...]] = {}
        naming: List[Tuple[Part, Tuple[str, ...], Tuple[str, ...]]] = []
        for slot, keys, _ in self.draft:
            families = tuple(k for k in keys if specs.is_family(k) and k not in self.saved_at_draw.get(slot, ()))
            part = next((p for p in self.plan.parts if p.slot == slot), None)
            if families and part is not None and part.kind != "name":
                naming.append((part, tuple(k for k in keys if k not in families), families))
            elif keys != self.saved_at_draw.get(slot):
                changed[slot] = keys
        await self.write(interaction, changed, self.named_specs, tuple(naming), self.refunds, then=then)

    # --- the form's answers ---
    def answer(self, part: Part) -> Tuple[Tuple[str, ...], Optional[str]]:
        """What the form shows for a part: the answer sent and not saved, else what is saved."""
        for slot, keys, text in self.draft:
            if slot == part.slot:
                return keys, text
        return self.saved_at_draw.get(part.slot, ()), self.texts[part.slot]["saved_text"]

    async def submit(self, interaction: discord.Interaction, parts: Sequence[Part],
                     answers: Sequence[Tuple[Tuple[str, ...], Optional[str]]]) -> None:
        """One form sent: names checked, then every changed group saved together (or nothing). The answers of another
        form held from an earlier send (a name refused there) go with it, so a second form never drops them."""
        mine = {part.slot for part in parts}
        by_slot = {p.slot: p for p in self.plan.parts}
        held_on = [(by_slot[slot], (keys, text)) for slot, keys, text in self.draft
                   if slot not in mine and slot in by_slot]
        parts = list(parts) + [p for p, _ in held_on]
        answers = list(answers) + [a for _, a in held_on]
        draft: Draft = tuple((part.slot, tuple(keys), text) for part, (keys, text) in zip(parts, answers))
        resolved: Dict[int, Tuple[str, ...]] = {}
        pending: List[Tuple] = []
        naming: List[Tuple[Part, Tuple[str, ...], Tuple[str, ...]]] = []
        refused: List[str] = []
        with _service(self.ctx) as svc:
            for part, (keys, text) in zip(parts, answers):
                saved = self.saved_at_draw.get(part.slot, ())
                if part.kind == "name":
                    text = (text or "").strip()
                    if not text:                 # blank: as it is (an app that sends no preset value clears nothing)
                        continue
                    elif saved and text == self.texts[part.slot]["saved_text"]:
                        resolved[part.slot] = saved
                    else:
                        try:
                            key, label_text, _ = specs.prepare_input(svc.conn, part.family, text)
                        except CharacterError as e:
                            typed = discord.utils.escape_mentions(discord.utils.escape_markdown(text, ignore_links=False))
                            refused.append(self.r.t("cf_refused", text=typed, skill=part.family,
                                                  why=replies.error_text(e, self.ctx.lang, self.ctx.db_path)))
                            continue
                        resolved[part.slot] = (key,)
                        if specs.family_of(key):
                            pending.append((key, part.family, label_text))
                    continue
                if not keys:                     # nothing ticked: as it is (a group is cleared on its panel)
                    continue
                families = tuple(k for k in keys if specs.is_family(k) and k not in saved)
                if families:                 # named on the naming screen after the rest is saved
                    naming.append((part, tuple(k for k in keys if k not in families), families))
                    continue
                resolved[part.slot] = tuple(keys)
        if refused:
            if getattr(self, "build_card", None):
                await replies.private(interaction, "\n".join(refused), allowed_mentions=discord.AllowedMentions.none())
                refused = []
            await self.show(interaction, "choices", content="\n".join(refused + [self.r.t("cf_kept")]),
                            cf_draft=draft)
            return
        seen: Dict[str, int] = {}
        for slot, keys in resolved.items():
            for k in keys:
                if k in seen and seen[k] != slot:
                    await self.show(interaction, "choices", content=self.r.t("cf_twice", skill=k), cf_draft=draft)
                    return
                seen[k] = slot
        changed = {slot: keys for slot, keys in resolved.items() if keys != self.saved_at_draw.get(slot)}
        if not changed and not naming:
            await self.show(interaction, "choices", content=self.r.t("cf_unchanged"))
            return
        await self.write(interaction, changed, tuple(pending), tuple(naming), None, draft)

    async def write(self, interaction: discord.Interaction, changed: Dict[int, Tuple[str, ...]], pending,
                    naming, shown: Optional[Sequence[Tuple[str, int]]], draft: Optional[Draft] = None, *, then=None) -> None:
        """Save every changed group in one go. shown: the occupation points the player saw would be returned and
        confirmed; None: not shown yet (any return is shown first, and nothing is written)."""
        await replies.defer_private(interaction)
        draft = self.draft if draft is None else draft
        owner, iid = self.ctx.owner_id, self.investigator_id
        hold, returned = False, []
        try:
            with _service(self.ctx) as plain:
                with one_tx(plain.conn) as held:
                    svc = CreationService(held)
                    before = load_points(held, iid)
                    rev = getattr(self, "rev", None)
                    for slot in sorted(changed):
                        keys = changed[slot]
                        mine = tuple(x for x in pending if x[0] in keys)
                        inv = svc.investigators.get(owner, iid)
                        _, step_refunds = svc.preview_slot_picks(inv, slot, keys, mine)
                        inv = svc.set_slot_picks(owner, iid, slot, list(keys), pending=mine,
                                                 expect=(self.saved_at_draw.get(slot, ()), step_refunds),
                                                 expect_rev=rev)
                        rev = inv.rev
                    after = load_points(held, iid)
                    returned = sorted((k, o - after.get(k, (0, 0))[0]) for k, (o, _) in before.items()
                                      if o > after.get(k, (0, 0))[0])
                    if shown is None and returned:
                        held.discard()
                        hold = True
                    elif shown is not None and returned != sorted(tuple(x) for x in shown):
                        raise ChoicesChanged(Msg("group_stale"))
                picks = load_picks(plain.conn, iid)
                names = skill_names(plain.conn, self.ctx.lang)
        except CharacterError as e:          # ChoicesChanged too: nothing saved, the answers kept for the form
            await self.show(interaction, "choices", content=replies.error_text(e, self.ctx.lang, self.ctx.db_path) + "\n" + self.r.t("cf_kept"),
                            cf_draft=draft)
            return
        if hold:                             # the answers as resolved, for Confirm (and the names typed, the families)
            typed = {slot: text for slot, _, text in draft}
            ticked = {part.slot: kept + families for part, kept, families in naming}
            keep = tuple((slot, changed[slot], typed.get(slot)) for slot in sorted(changed)) + \
                tuple((slot, ticked[slot], None) for slot in sorted(ticked) if slot not in changed)
            await self.show(interaction, "choices", cf_draft=keep, cf_refunds=tuple(returned),
                            named_specs=tuple(pending))
            return
        said = [self.r.t("group_saved_msg", skills=", ".join(names.get(k, k) for slot in sorted(changed)
                                                             for k in changed[slot]) or "—")] if changed else []
        if naming:                           # a family ticked in a list: its naming screen, the rest saved
            part, kept, families = naming[0]
            said += [self.r.t("survival_slot" if f == "survival" else "cf_needs_naming", skill=f) for _, _, fams in naming for f in fams]
            saved = slot_picks(picks, part.slot)
            follow = tuple((p.group, k, f) for p, k, f in naming[1:])     # the other groups' families, named next
            await self.show(interaction, "choices", content="\n".join(said), rev=None, saved=True, group=part.group,
                            draft=kept, naming=families[0], queue=families[1:], before=saved, follow=follow)
            return
        if then:
            return await then(interaction, content="\n".join(said))
        occ = self.plan.occ
        if all((s, n) in picks for s in self.plan.slots for n in range(choice_count(occ.slots[s]))):
            await self.show(interaction, "allocation", content=self.r.t("choices_done"), saved=True)
            return
        await self.show(interaction, "choices", content="\n".join(said), rev=None, saved=True)


class ChoicesModal(announcer.Modal):
    """One form of the step: the groups of parent.plan.forms[index], each shown as saved (or as last sent)."""
    LABELS = True  # holds selects, which only a Label can carry

    def __init__(self, parent: ChoicesFormView, index: int):
        r = parent.r                         # its connection is closed: only parent.texts are read
        forms = parent.plan.forms
        title = label("cf_title", r.lang, TITLE_MAX) if len(forms) == 1 else \
            label("cf_title_of", r.lang, TITLE_MAX, i=index + 1, n=len(forms))
        super().__init__(title=title, timeout=PANEL_TIMEOUT)
        self.parent, self.index = parent, index
        tag_form(self, parent)
        self.parts: List[Part] = list(forms[index])
        self.inputs: List[discord.ui.Item] = []
        for part in self.parts:
            keys, text = parent.answer(part)
            shown_part = parent.texts[part.slot]
            if part.kind == "name":
                item = self.add_text(shown_part["label"], text or None, required=part.family != "survival",
                                     description=shown_part["description"],
                                     max_length=specs.NAME_INPUT_MAX, placeholder=shown_part["placeholder"])
            else:
                opts = [(shown, k, k in keys) for shown, k in shown_part["options"]]
                if part.kind == "radio":
                    item = discord.ui.RadioGroup(required=True, options=[
                        discord.RadioGroupOption(label=s, value=k, default=d) for s, k, d in opts])
                elif part.kind == "boxes":
                    item = discord.ui.CheckboxGroup(required=True, min_values=part.count, max_values=part.count,
                                                    options=[discord.CheckboxGroupOption(label=s, value=k, default=d)
                                                             for s, k, d in opts])
                else:
                    item = discord.ui.Select(required=True, min_values=part.count,
                                             max_values=len(opts) if part.weapons else part.count,
                                             options=[discord.SelectOption(label=s, value=k, default=d)
                                                      for s, k, d in opts])
                self.add_item(discord.ui.Label(text=shown_part["label"], description=shown_part["description"],
                                               component=item))
            self.inputs.append(item)
        self.inputs[0].custom_id = f"again:choices:{index}"

    def answers(self) -> List[Tuple[Tuple[str, ...], Optional[str]]]:
        out: List[Tuple[Tuple[str, ...], Optional[str]]] = []
        for part, item in zip(self.parts, self.inputs):
            if part.kind == "name":
                out.append(((), item.value))
            elif part.kind == "radio":
                out.append(((item.value,) if item.value else (), None))
            else:
                out.append((tuple(item.values), None))
        return out

    async def on_submit(self, interaction: discord.Interaction) -> None:
        self.parent.compare_first()          # out of date: said before anything typed is judged
        await self.parent.submit(interaction, self.parts, self.answers())

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:  # type: ignore[override]
        await self.parent.on_error(interaction, error, None)
