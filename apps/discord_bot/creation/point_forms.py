"""Skill point forms, player display settings, and saving a batch of edits."""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

import discord

from apps.discord_bot.creation.creation_views import Pending, StepView, creation, pending_name
from engine.discord import announcer, replies, sheet_fields
from engine.table.contracts import FormField
from apps.discord_bot.posts.panels import PANEL_TIMEOUT, Ctx
from engine.discord.screen_tags import tag_form
from engine.text import limits
from cocbot import specializations as specs
from engine.errors import CharacterError
from engine.text.i18n import Msg, label, localized_names, render
from cocbot.db.repo_skill_defs import skill_names
from cocbot.occupations.point_batches import MODE_ADD, MODE_SET, BatchResult
from cocbot.occupations.allocation import BatchRejected
from cocbot.characters.skill_bases import skill_bases
from cocbot.ui.creation_text import batch_result_text, parse_points, skill_total_label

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


def skill_value(ctx: Ctx, investigator_id: int, key: str, named_specs: Pending = ()) -> Optional[int]:
    """What a skill is at now: base plus every kind of points, or for an untouched skill the value the
    sheet holds. None when its base cannot be worked out. A specialization named on the screen and not saved yet
    (``named_specs``) is at the base typed with its name, which the save keeps."""
    try:
        with creation(ctx) as (inv_svc, svc):
            inv = inv_svc.get(ctx.owner_id, investigator_id, include_archived=False)
            bases = skill_bases(svc.conn, inv)
            base = bases.get(key)
            typed = next((p[3] for p in named_specs if p[0] == key and len(p) > 3 and p[3] is not None), None)
            if base is None and typed is not None:
                base = int(typed)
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


def points_field_label(lang: str, name: str, total: Optional[int], budget: str, current: int,
                       limit: int = 45) -> str:
    """A point form's field label: the skill's present value (None: unknown, shown as ?), then the points
    it has from the budget the form spends ("Archaeology = 51 · interest 0"). The name gives way when the
    label is too long."""
    return points_field_labels(lang, [(name, total, current)], budget, limit)[0]


def points_field_labels(lang: str, rows: Sequence[Tuple[str, Optional[int], int]], budget: str,
                        limit: int = 45) -> List[str]:
    """One form's field labels, one per (name, total, current), as points_field_label words them; the names give
    way together, so that two different skills never read the same (limits.apart)."""
    tag = render({"occupation": "tag_occ", "interest": "tag_int", "archetype": "tag_arch", "package": "xp_tag"}[budget],
                 "en" if lang == "both" else lang)
    return sheet_fields.captions(rows, tag, limit)


def carry_specializations(conn, keys: Sequence[str], named_specs: Sequence[Tuple[str, str, str]] = ()) -> Pending:
    """(key, family, label) of the specializations among ``keys``: defined now, or carried from the screen
    (named, or defined before a save removed them). Read before a save, so that the receipt and the next
    screen still name each one, and a later save on it makes it again."""
    out = {p[0]: tuple(p) for p in named_specs if p[0] in keys}
    for p in specs.carried(conn, keys):
        out.setdefault(p[0], tuple(p))
    return tuple(out.values())


def skill_receipt_names(conn, lang: str, carry: Pending) -> Tuple[Dict[str, str], Dict[str, Dict[str, str]]]:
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
    await replies.defer_private(interaction)
    with creation(view.ctx) as (_, svc):
        carry = carry_specializations(svc.conn, [*proposals, *[p[0] for p in named_specs],
                                  *[k for k in (state.get("selected"), state.get("last")) if k]], named_specs)
        names, nbl = skill_receipt_names(svc.conn, view.ctx.lang, carry)
        read = {}                        # after the service call the next screen is read again (its revision too)
        if parse_errors:
            result = BatchResult([], list(parse_errors), (None, None), (0, 0), (0, 0), {})
        else:
            wrote = False
            try:
                _, result = svc.allocate_batch(view.ctx.owner_id, view.investigator_id, proposals, mode,
                                               pending=tuple(p for p in carry if p[0] in proposals),
                                               expect_rev=view.rev)
                if result.changes and hasattr(view, "edition"):
                    view.edition.saved = True
                wrote = True
            except BatchRejected as e:
                result = e.result
            except CharacterError as e:
                await replies.reply_error(interaction, e, view.ctx.db_path)
                return
            read = {"rev": None, "saved": wrote}
    await view.show(interaction, "allocation", page=page, mode=mode, named_specs=carry,
                    content=batch_result_text(result, names, view.ctx.lang, nbl), **state, **read)


class SkillEditModal(announcer.Modal):
    """One skill, both budgets (occupation points only for occupation skills), saved as one atomic batch."""

    def __init__(self, parent: AllocationStepView, skill_key: str, is_occupation: bool):
        lang = parent.ctx.lang
        name = parent.names.get(skill_key, skill_key)
        base, o, i = parent.values.get(skill_key, (0, 0, 0))
        unknown = skill_key in parent.unknown          # what the player would roll first, the base beside it
        total = None if unknown else (base or 0) + o + i + parent.extra(skill_key)
        super().__init__(title=skill_total_label(name, total, None if unknown else base, lang, 45),
                         timeout=PANEL_TIMEOUT)
        tag_form(self, parent)
        with creation(parent.ctx) as (inv_svc, svc):     # what is left, from the check (any screen may open it)
            check = svc.check_for(inv_svc.get(parent.ctx.owner_id, parent.investigator_id))
            left_o, left_i = check.occupation_remaining, check.interest_remaining
        self.parent, self.key = parent, skill_key
        self.current = (o, i)
        set_mode = parent.mode == MODE_SET
        ph = label("field_ph_set" if set_mode else "field_ph_add", lang, 100)
        def box(key, current, left):
            caption = label("u1_skill_modal_" + key, lang, limits.FORM_LABEL,
                            current=current, left="—" if left is None else left)
            spec = FormField(key, "", style="number" if set_mode else "signed", initial=current,
                             maximum=3 if set_mode else 4, placeholder=ph, caption=caption)
            return sheet_fields.add_field(self, spec, lang)

        self.occ_input = box("occ", o, left_o) if is_occupation else None
        self.int_input = box("int", i, left_i)

    async def interaction_check(self, interaction):
        return await self.parent.interaction_check(interaction)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        self.parent.compare_first()                       # out of date before what was typed is judged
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
