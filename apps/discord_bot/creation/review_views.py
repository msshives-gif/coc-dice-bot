"""Review: who the investigator is, what stops Finish, what is only worth knowing, and a button to the screen
that fixes each. Every rule is the services': the list is read from CreationService.check_for, the Pulp
talent problems inside it, the talent choices not made yet (HeldTalent notes) and the experience package's
backstory reminder (cocbot.characters.experience). Presentation only.

A fix button goes to its screen; the forms opened straight from here (age, a talent's choice, the package's
backstory form, gear) come back to Review when saved, the step screens come back by the navigation row.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

import discord

from engine.storage import builds
from engine.discord import replies
from engine.text import limits
from apps.discord_bot.creation.creation_views import StepContext, StepView, base_embed, creation, creation_finished_text, finish_copy_line, render_step
from apps.discord_bot.creation.choices_views import choice_slots
from apps.discord_bot.posts.panels import Ctx
from apps.discord_bot.posts.questions import Question
from cocbot import specializations as specs
from cocbot.campaigns import modern
from cocbot.ui import skills_panel
from cocbot.characters.service import zero_stops, UNSPENT_NOTE_CODES
from engine.errors import CharacterError
from cocbot.characters.errors import UnspentPoints
from engine.text.i18n import decode_msgs, label, localize, render, Msg, localized_names
from cocbot.db.repo_skill_defs import skill_names
from cocbot.occupations.rules import choice_count, named_slot
from cocbot.sheet import editor
from cocbot.occupations.choices import ChoicesChanged, all_skill_keys, load_picks
from cocbot.characters.skill_bases import skill_bases
from cocbot.pulp.psychic_points import STOP_CODES as PSYCHIC_STOPS
from apps.discord_bot.creation.creation_display import EMBED_ROOM, PANEL_FIELDS, fit, summary_lines
from cocbot.pulp import data as pulp_data
from cocbot.characters import experience as xp, sheet_values as sr
from cocbot.campaigns.creation import creation_rules, hp_in_force, low_hp_in_force
from cocbot.export import sheet_import as si
from cocbot.export.sheet_import import kind_label, warning_lines
from cocbot.characters.models import STATUS_DRAFT

SKILLS_ROOM = 120            # kept for the skills list at least (its field name and "… N more")
BUTTON_ROWS = (0, 1, 2, 3)   # row 4 is the navigation row


@dataclass
class Fix:
    """One line of the list; go: where its button goes (None: the line only); order: next_step's order."""
    line: str
    button: Optional[str] = None
    go: Optional[tuple] = None
    order: int = 9
    returns: bool = False         # the screen it opens comes back to Review when saved


@dataclass
class Findings:
    stops: List[Fix] = field(default_factory=list)       # what stops Finish
    notes: List[Fix] = field(default_factory=list)       # only worth knowing
    optional: List[Fix] = field(default_factory=list)    # optional and not done
    keeper_notes: int = 0                                # the check's warnings: notes for the Keeper
    finish_ok: bool = False                              # Finish would accept it now (nothing in stops)
    imported: Optional[int] = None                       # an imported draft's warnings (None: not one)


def _step(step: str, **state) -> tuple:
    return ("step", step, state)


ALLOC = _step("allocation")
ARCH_POINTS = _step("allocation", screen="archetype")
PACKAGE = _step("allocation", screen="package")


def _btn(r: StepContext, code: str, **kw) -> str:
    """A button's text: in both languages when it fits, else English (engine.text.i18n.label)."""
    return label(code, r.lang, 80, r.nbl, **kw)


def _both(code: str, **kw) -> dict:
    """A part rendered once per language, for a message that holds it (no doubled parts in both languages)."""
    return {lang: render(code, lang, **kw) for lang in ("en", "zh")}


def _join(names: Sequence[str], most: int = 4) -> str:
    shown = " / ".join(names[:most])
    return shown + (" / …" if len(names) > most else "")


def _pick_fixes(r: StepContext, occ) -> List[Fix]:
    """One line per choice group with picks still to make: what to pick, and the group to open."""
    picks = load_picks(r.svc.conn, r.inv.id)
    out = []
    for g, slot_i in enumerate(choice_slots(occ)):
        slot = occ.slots[slot_i]
        count = choice_count(slot)
        missing = sum(1 for p in range(count) if (slot_i, p) not in picks)
        if not missing:
            continue
        if named_slot(slot):
            code, kw = "u5_fix_name", {"skill": slot.options[0]}
        elif slot.kind == "any":
            code, kw = "u5_fix_pick_any", {"n": missing}
        else:
            code, kw = "u5_fix_pick", {"n": missing, "what": {
                lang: render("u5_slot_of", lang, n=count,
                             options=_join([r.nbl.get(lang, {}).get(k) or r.names.get(k, k) for k in slot.options]))
                for lang in ("en", "zh")}}
        out.append(Fix("❌ " + r.t(code, **kw), _btn(r, code, **kw), _step("choices"), 3))
    return out


def _error_fix(r: StepContext, m) -> Optional[Fix]:
    """The fix for one of the check's errors (None: picks_missing, listed per group instead)."""
    code, p = getattr(m, "code", None), getattr(m, "params", {})
    line = "❌ " + localize(m, r.lang, r.nbl)
    pulp = r.inv.is_pulp
    if code == "picks_missing":
        return None
    if code == "enter_characteristics":
        return Fix(line, _btn(r, "u5_fix_chars"), _step("archetype") if pulp else ("editor",), 0)
    if code == "sw_p_con_zero":
        return Fix(line, _btn(r, "sw_p_fix_con"), _step("archetype") if pulp else ("editor",), 0)
    if code == "sw_p_san_zero":
        if r.inv.experience_package:
            return Fix(line, _btn(r, "sw_p_fix_san"), PACKAGE, 0)
        return Fix(line, _btn(r, "sw_p_fix_san"), _step("archetype") if pulp else ("editor",), 0)
    if code == "archetype_required":
        return Fix(line, _btn(r, "u5_fix_archetype"), _step("archetype"), 1)
    if code == "core_pending":
        return Fix(line, _btn(r, "u5_fix_core", stat=p.get("stat")), _step("archetype"), 1)
    if code in ("talents_too_few", "u1_talents_too_few_1"):
        n = int(p.get("n", 0)) - int(p.get("have", 0))
        return Fix(line, _btn(r, "u5_fix_talent_1" if n == 1 else "u5_fix_talent_n", n=n), _step("talents"), 2)
    if code == "sw_o_talents_over":
        return Fix(line, _btn(r, "pc_btn_talents"), _step("talents"), 2)
    if code == "talent_required_missing":
        return Fix(line, _btn(r, "u5_fix_take_talent", talent=p.get("key")), _step("talents"), 2)
    if code in PSYCHIC_STOPS:
        t = pulp_data.talent("psychic_power")
        if code == "b16h_psy_stop_talent":
            return Fix(line, _btn(r, "u5_fix_take_talent", talent=t.name), _step("talents"), 2)
        return Fix(line, _btn(r, "u5_fix_choice", talent=t.name, what=_both("u5_what_power")),
                   ("choice", "psychic_power"), 2, True)
    if code in ("manual_mythos", "manual_value"):
        return Fix(line + " " + r.t("u5_use_menu"), None, None, 4)
    if code == "occ_overspent":
        return Fix(line, _btn(r, "u5_fix_back_occ", n=p.get("n")), ALLOC, 5)
    if code == "int_overspent":
        return Fix(line, _btn(r, "u5_fix_back_int", n=p.get("n")), ALLOC, 5)
    if code == "credit_range":
        return Fix(line, _btn(r, "u5_fix_credit", min=p.get("min"), max=p.get("max")), ALLOC, 5)
    if code == "arch_overspent":
        return Fix(line, _btn(r, "u5_fix_back_arch", n=p.get("n")), ARCH_POINTS, 6)
    if code == "arch_points_off_list":
        return Fix(line, _btn(r, "u5_fix_arch_points"), ARCH_POINTS, 6)
    if code == "xp_overspent":
        return Fix(line, _btn(r, "u5_fix_back_pkg", n=p.get("n")), PACKAGE, 7)
    if code in ("xp_off_list", "xp_group_full", "xp_points_without"):
        return Fix(line, _btn(r, "u5_fix_pkg_points"), PACKAGE, 7)
    if code == "xp_campaign_refuses":
        return Fix(line, _btn(r, "u5_fix_drop_pkg"), PACKAGE, 7)
    if code in ("xp_age_unset", "xp_age_low"):
        return Fix(line, _btn(r, "u5_fix_age", min=p.get("min"), package=p.get("package")), ("bio",), 8, True)
    if code == "sw_p_own_twin":                     # the points go to Language (Own)
        return Fix(line, _btn(r, "u5_fix_points"), ALLOC, 5)
    if code is not None and code.startswith("b15c_err_"):    # the quick-fire values and +20s
        return Fix(line, _btn(r, "u5_fix_points"), ALLOC, 5)
    if code is not None and (code.startswith("over_max") or code in ("pulp_over_limit", "not_occ_skill_has_points",
                                                                     "mythos_no_raise", "ha_over_cap_review")):
        return Fix(line, _btn(r, "u5_fix_points"), ALLOC, 5)
    return Fix(line, None, None, 9)


def _warning_fix(r: StepContext, m) -> Fix:
    code, p = getattr(m, "code", None), getattr(m, "params", {})
    line = "• " + localize(m, r.lang, r.nbl)
    if code == "warn_occ_unspent":
        return Fix(line, _btn(r, "u5_fix_spend_occ", n=p.get("n")), ALLOC, 5)
    if code == "warn_int_unspent":
        return Fix(line, _btn(r, "u5_fix_spend_int", n=p.get("n")), ALLOC, 5)
    if code in ("b15c_warn_others", "fx17a3_move"):
        return Fix(line, _btn(r, "u5_fix_points"), ALLOC, 5)
    if code == "warn_arch_unspent":
        return Fix(line, _btn(r, "u5_fix_spend_arch", n=p.get("n")), ARCH_POINTS, 6)
    if code == "xp_warn_unspent":
        return Fix(line, _btn(r, "u5_fix_spend_pkg", n=p.get("n")), PACKAGE, 7)
    if code in ("ag_line_pending", "ag_line_unset", "ag_line_stale", "ag_line_applied", "ag_line_skipped"):
        # a note with a button to the Age step (also once done, to look again or undo)
        return Fix(line, _btn(r, "ag_fix_enter_age" if code == "ag_line_unset" else "ag_fix_age"), _step("age"), 0)
    return Fix(line)


def _choice_fixes(r: StepContext) -> List[Fix]:
    """A held talent whose choice is not made yet (Fast Load's firearm, Psychic Power's power)."""
    if not r.inv.is_pulp:
        return []
    from apps.discord_bot.creation.pulp_talent_choice import choice_kind, needs_choice
    out = []
    for k in r.inv.talents:
        if not needs_choice(k):
            continue
        t = pulp_data.talent(str(k))
        kind = choice_kind(k)
        if kind == "skill":
            what = "u5_what_power" if "@psychic" in (t.choice.get("from") or ()) else "u5_what_weapon"
        else:
            what = "u5_what_lore" if kind == "lore" else "u5_what_text"
        text = _btn(r, "u5_fix_choice", talent=t.name, what=_both(what))
        out.append(Fix("• " + r.t("u5_choice_missing", talent=t.name), text, ("choice", str(k)), 2, True))
    return out


def _story_fixes(r: StepContext) -> Tuple[List[Fix], List[Fix]]:
    """(the package's backstory reminder while it still asks for entries, the optional parts of the sheet not
    done)."""
    rest = sr.load(r.svc.conn, r.inv.id)
    t = xp.taken(r.svc.conn, r.inv)
    reminders: List[Fix] = []
    if t is not None and story_owed(t, rest):        # every button stays until what the package asks is there
        from apps.discord_bot.creation.experience_views import reminder_text
        forms = xp.backstory_asks(t)
        for n, form in enumerate(forms):
            text = (_btn(r, "u5_fix_pkg_story") if len(forms) == 1
                    else _btn(r, "u5_fix_pkg_story_form", form=_both(f"b1_btn_form_{form}")))
            reminders.append(Fix("📖 " + reminder_text(r, t) if n == 0 else "", text, ("form", form), 8, True))
    optional: List[Fix] = []
    if t is None and xp.campaign_allows(r.svc.conn, r.inv)[0]:
        optional.append(Fix("• " + r.t("u5_opt_package"), _btn(r, "u5_fix_take_pkg"), PACKAGE, 7))
    if not rest.backstory_filled:
        optional.append(Fix("• " + r.t("u5_opt_backstory"), _btn(r, "u5_fix_backstory"), ("page", "backstory"), 8))
    if rest.key_connection is None:          # a note, once (Keeper Rulebook p. 45)
        reminders.append(Fix("⭐ " + r.t("sw_p_key_unset"), _btn(r, "sw_p_fix_key"), ("page", "backstory"), 8))
    if not rest.weapons:
        optional.append(Fix("• " + r.t("u5_opt_weapons"), _btn(r, "u5_fix_weapons"), ("weapons",), 8))
    if not (rest.gear or "").strip():
        optional.append(Fix("• " + r.t("u5_opt_gear"), _btn(r, "u5_fix_gear"), ("gear",), 8, True))
    return reminders, optional


def _low_hp_notes(r: StepContext) -> List[Fix]:
    """The hit points the campaign the draft is made for gives it at Finish (Pulp Cthulhu p. 42)."""
    low = low_hp_in_force(r.svc.conn, r.inv)
    if low is None or (not low and not r.inv.low_pulp_hp):
        return []
    hp = hp_in_force(r.svc.conn, r.inv).derived().hp_max
    if hp is None:
        return []
    camp = creation_rules(r.svc.conn, r.inv).campaign
    return [Fix("• " + r.t("sw_p_low_hp_review" if low else "sw_p_full_hp_review", campaign=camp.name, hp=hp))]


def story_owed(t, rest) -> bool:
    """Whether the package still asks something of the backstory: fewer of its boxes filled than it asks for, or
    (Mythos) how the investigator knows of the Mythos not written yet."""
    filled = sum(1 for b in t.package.backstory_of if (rest.backstory.get(b) or "").strip())
    if t.package.backstory_of and filled < max(1, t.package.backstory_count):
        return True
    return bool(t.package.how_known and not (rest.backstory.get("tomes") or "").strip())


def finish_errors(r: StepContext, check) -> list:
    """Everything Finish would refuse now (InvestigatorService.finalize): a characteristic or Luck not entered
    yet, then the creation check's errors. The one list Review shows and enables Finish by."""
    errors = list(check.errors)
    if not r.inv.is_complete:          # finalize's first refusal, which the creation check does not make
        errors = [e for e in errors if getattr(e, "code", None) != "enter_characteristics"]
        errors.insert(0, Msg("enter_characteristics", stats=", ".join(r.inv.missing_characteristics)))
    # Zero CON or starting Sanity stops Finish.
    return [*zero_stops(r.inv), *errors]


# where an imported draft's warnings are fixed (cocbot.export.sheet_import GO_*): (go, button, returns)
IMPORT_GO = {"alloc": (("imported_alloc",), "b16i_fix_points", False),        # ReviewFixView._imported_alloc
             "credit": (("imported_alloc", "credit_rating"), "b16i_fix_credit", False),
             "occupation": (_step("occupation"), "b16i_fix_occupation", False),
             "archetype": (_step("archetype"), "b16i_fix_archetype", False),
             "talents": (_step("talents"), "b16i_fix_talents", False), "weapons": (("weapons",), "b16i_fix_weapons", False),
             "bio": (("bio",), "b16i_fix_bio", True), "story": (("page", "backstory"), "b16i_fix_story", False),
             "package": (PACKAGE, "b16i_fix_package", False)}


def _import_fixes(r: StepContext, warned) -> List[Fix]:
    """An imported draft's warnings (sheet_import.finish_warnings), each with the screen that fixes
    it, one button per screen; one of Review's own errors keeps its own button, shown as a warning."""
    out: List[Fix] = []
    shown = set()
    for m, go in warned:
        if go == "check":
            fx = _error_fix(r, m) or Fix("❌ " + localize(m, r.lang, r.nbl))
            fx = Fix("⚠️ " + fx.line.removeprefix("❌ "), fx.button, fx.go, fx.order, fx.returns)
        elif go == "chars":           # where the characteristics are entered, as CON 0's own button
            fx = Fix("⚠️ " + localize(m, r.lang, r.nbl), _btn(r, "fx15i_fix_chars"),
                     _step("archetype") if r.inv.is_pulp else ("editor",), 5)
        elif go in IMPORT_GO and not (go in ("archetype", "talents") and not r.inv.is_pulp):
            where, code, returns = IMPORT_GO[go]
            fx = Fix("⚠️ " + localize(m, r.lang, r.nbl), _btn(r, code), where, 5, returns)
        else:
            fx = Fix("⚠️ " + localize(m, r.lang, r.nbl))
        seen = (repr(fx.go), fx.button)
        if fx.button is not None and seen in shown:
            fx = Fix(fx.line, None, None, fx.order)          # the screen has its button already
        elif fx.button is not None:
            shown.add(seen)
        out.append(fx)
    return out


def findings(r: StepContext, check) -> Findings:
    occ = r.svc.occupation_of(r.inv)
    f = Findings()
    errors = finish_errors(r, check)
    warned = []
    if r.inv.imported_sheet:          # only what stops every draft stops it; the rest are warnings
        hard = si.finish_stops(r.svc.conn, r.inv)
        warned = [w for w in si.finish_warnings(r.svc.conn, r.inv)     # a stop is listed once, with the stops
                  if getattr(w[0], "code", None) not in hard]
        errors = [e for e in errors if getattr(e, "code", None) in hard]
        f.imported = len(warned)
        # finish_warnings reads these from the imported values.
        check.warnings = [w for w in check.warnings if getattr(w, "code", None) not in UNSPENT_NOTE_CODES | si.REPLACED]
    f.finish_ok = not errors
    stops = _pick_fixes(r, occ) if any(getattr(e, "code", None) == "picks_missing" for e in errors) else []
    stops += [x for x in (_error_fix(r, e) for e in errors) if x is not None]
    if errors and not stops:          # a refusal with no line of its own still says so
        stops = [Fix("❌ " + localize(errors[0], r.lang, r.nbl))]
    f.stops = sorted(stops, key=lambda x: x.order)                  # in the order next_step would visit them
    check.warnings = [*decode_msgs(r.inv.creation_notes), *check.warnings]
    warnings = [_warning_fix(r, w) for w in check.warnings]
    reminders, f.optional = _story_fixes(r)
    choices = _choice_fixes(r)
    # A draft can hold points in several powers. List each problem, but ask for the single choice only once.
    power = [x for x in f.stops if x.go == ("choice", "psychic_power")]
    if power:
        choices = [x for x in choices if x.go != power[0].go]
        for extra in power[1:]:
            extra.button = None
    f.notes = [x for x in warnings if x.go] + choices + reminders + [x for x in warnings if not x.go]
    f.notes += _low_hp_notes(r)
    f.notes = _import_fixes(r, warned) + f.notes
    f.keeper_notes = len(check.warnings) + len(warned)
    return f


# --- the summary ----------------------------------------------------------------------------------------------

def list_text(r: StepContext, f: Findings, room: int = limits.DESCRIPTION) -> str:
    """What stops Finish, then what is worth knowing, then what is optional, in whole lines within room: a list
    cut short ends "… and N more"; the stopping items come first and are given the room first."""
    sections: List[Tuple[str, List[str]]] = []
    if f.stops:
        sections.append((r.t("u5_head_stops_1" if len(f.stops) == 1 else "u5_head_stops", n=len(f.stops)),
                         [x.line for x in f.stops if x.line]))
    else:
        sections.append((r.t("u5_head_ok_notes" if f.keeper_notes else "u5_head_ok"), []))
    if f.notes:
        sections.append((r.t("u5_head_notes"), [x.line for x in f.notes if x.line]))
    if f.optional and not f.stops:
        sections.append((r.t("u5_head_optional"), [x.line for x in f.optional if x.line]))
    more = r.t("u5_more", n="{n}")
    parts: List[str] = []
    for head, lines in sections:
        left = room - sum(len(p) + 2 for p in parts)
        if left < len(head) + len(more) + 8:
            break
        blocks, _ = fit([head, *lines], (left,), left, more)
        parts.append(blocks[0] if blocks else head)
    return "\n\n".join(parts)


def _skills_blocks(r: StepContext, check, occ, full: bool, form_keys: Sequence[str], limits: Sequence[int],
                   total: int) -> List[str]:
    """The skills panel as text blocks (cocbot.ui.skills_panel.pack) for this hero's screen."""
    # Omit modern-only skills when the campaign turns them off.
    offered = modern.offered(r.svc.conn, r.inv, all_skill_keys(r.svc.conn, r.inv.ruleset)) + specs.held(r.svc.conn, r.inv.id)
    rows, unknown = skills_panel.panel_rows(check.rows, skill_bases(r.svc.conn, r.inv), offered, r.names, full,
                                            current=r.inv.skills)
    credit = (occ.credit_min, occ.credit_max) if occ is not None else None
    lines = skills_panel.panel_lines(rows, r.names, r.lang, r.inv.is_pulp, form_keys, credit, unknown)
    return skills_panel.pack(lines, r.lang, limits, total, more=render("sp_more", r.lang, n="{n}"))


class ReviewStepView(Question, StepView):
    def __init__(self, ctx: Ctx, investigator_id: int, ok: bool, unspent: Tuple[int, int] = (0, 0),
                 confirm: bool = False, manual: Optional[list] = None, imported: bool = False):
        super().__init__(ctx, investigator_id, "review")
        self.unspent, self.confirm = unspent, confirm
        self.imported = imported            # unspent holds the imported draft's warnings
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
        await replies.defer_private(interaction)
        action, key = choice.split(":", 1)
        try:
            with creation(self.ctx) as (_, svc):
                name = skill_names(svc.conn, self.ctx.lang).get(key, key)   # before: a discard may remove it
                svc.reconcile(self.ctx.owner_id, self.investigator_id, key, action, expect_rev=self.rev)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        await self.show(interaction, "review", content=self.t(f"reconciled_{action}", skill=name))

    def current_totals(self):
        return editor.summary(self.totals, self.ctx.lang)

    async def _confirm_finish(self, interaction, content, *, recheck=False):
        # Compute the explanation from the same read as the new button, even if
        # the campaign changed again between the failed write and this redraw.
        try:
            embed, view = render_step(self.ctx, self.investigator_id, "review", confirm=True)
        except CharacterError as error:
            return await replies.reply_error(interaction, error, self.ctx.db_path)
        if isinstance(view, ReviewStepView):
            previous = getattr(self, "totals", None)
            if recheck:
                content += "\n" + view.current_totals()
            elif previous != view.totals:
                reason = self.t("editor_recheck" if previous else "sheets_again")
                content = "\n".join((reason, view.current_totals(), content))
        await replies.edit_private(interaction, limits.fit(content, limits.MESSAGE), view, embed=embed, fallback=True)

    async def _finish(self, interaction: discord.Interaction) -> None:
        await replies.defer_private(interaction)
        from apps.discord_bot.sheet.editor import refresh_panel
        if sum(self.unspent) and not self.confirm:
            content = self.t("unspent_confirm")
            if self.imported:           # the confirmation names the warnings it confirms
                with creation(self.ctx) as (inv_svc, _):
                    lines = warning_lines(inv_svc.conn, inv_svc.get(self.ctx.owner_id, self.investigator_id),
                                          "en" if self.ctx.lang == "both" else self.ctx.lang)
                content = "\n".join([self.t("b16i_finish_confirm", n=sum(self.unspent)), *lines])[:2000]
            await self._confirm_finish(interaction, content)
            return
        try:
            with self.finish_btn.question.answering(interaction, "finish"), creation(self.ctx) as (inv_svc, svc):
                draft = inv_svc.get(self.ctx.owner_id, self.investigator_id)
                if draft.rev == self.rev:
                    now = editor.totals(inv_svc.conn, draft, svc.check_for(draft))
                    if not getattr(self, "totals", None):
                        raise ChoicesChanged(Msg("sheets_again"))
                    if now != self.totals:
                        raise ChoicesChanged(Msg("editor_recheck"))
                inv = inv_svc.finalize(self.ctx.owner_id, self.investigator_id, confirm_unspent=self.confirm,
                                       expect_unspent=tuple(self.unspent) if self.confirm else None,
                                       expect_rev=self.rev)
                saved = inv_svc.finish_copy
        except UnspentPoints:
            await self._confirm_finish(interaction, self.t("unspent_confirm"))
            return
        except ChoicesChanged as e:
            await self._confirm_finish(interaction, replies.error_text(e, self.ctx.lang, self.ctx.db_path),
                                       recheck=True)
            return
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        from apps.discord_bot.campaigns.join_views import offer_join
        done = (render("b16i_finished", self.ctx.lang, name=inv.name, n=sum(self.unspent)) if self.imported
                else creation_finished_text(inv.name, self.ctx.lang, inv.is_pulp))   # not "checked"
        if builds.current.get():
            return await replies.update(interaction, content=done + finish_copy_line(inv, saved, self.ctx.lang))
        await refresh_panel(interaction, self.ctx, inv.id, content=done + finish_copy_line(inv, saved, self.ctx.lang))
        await offer_join(interaction, self.ctx, inv.id)


def review_step(r: StepContext, confirm: bool = False) -> Tuple[discord.Embed, "ReviewFixView"]:
    """The Review step (drawn for creation_views.render_step)."""
    from apps.discord_bot.creation import experience_views
    occ = r.svc.occupation_of(r.inv)
    check = r.svc.check_for(r.inv)
    manual = r.svc.unreconciled(r.inv)
    f = findings(r, check)
    e = base_embed(r, "review")
    fields = []
    if manual:
        bases = skill_bases(r.svc.conn, r.inv)
        lines = [r.t("manual_line", skill=r.names.get(k, k), value=v, base=bases.get(k, "?"))
                 for k, v in sorted(manual.items())]
        blocks, _ = fit([r.t("review_manual_body"), *lines], (1024,), 1024, r.t("u5_more", n="{n}"))
        fields.append({"name": r.t("review_manual_title")[:256], "value": blocks[0], "inline": False})
    if xp.taken(r.svc.conn, r.inv) is not None:        # the package's roll and note (its name: the summary)
        fields.append(experience_views.summary_field(r))
    first, more = r.t("review_skills")[:256], r.t("sp_continued")[:256]
    if r.lang == "en":
        first += " · " + r.t("tr3_skill_key_pulp" if r.inv.is_pulp else "tr3_skill_key")
    # the room: what Discord takes in one embed, less the title, footer, these fields and the skills' least
    room = min(limits.DESCRIPTION, EMBED_ROOM - len(e) - sum(len(x["name"]) + len(x["value"]) for x in fields)
               - len(first) - SKILLS_ROOM)
    summary = "\n".join(summary_lines(r, check))
    if f.imported is not None:          # Review says the draft was imported
        kind = {c: localize(kind_label(r.inv), c) for c in ("en", "zh")}
        summary = (r.t("b16i_review_line", kind=kind, n=f.imported) if f.imported
                   else r.t("b16i_review_clean", kind=kind)) + "\n" + summary
    if len(summary) + 2 > room // 2:          # the summary never takes the stopping items' room
        summary = fit(summary.split("\n"), (room // 2,), room // 2)[0][0]
    e.description = summary + "\n\n" + list_text(r, f, room - len(summary) - 2)
    for x in fields:
        e.add_field(**x)
    review_fields = PANEL_FIELDS + 2
    blocks = _skills_blocks(r, check, occ, False, (), limits=(1024,) * review_fields,
                            total=EMBED_ROOM - len(e) - len(first) - (review_fields - 1) * len(more))
    for n, block in enumerate(blocks):
        e.insert_field_at(n, name=first if n == 0 else more, value=block, inline=False)
    unspent = check.unspent if f.finish_ok else (0, 0)
    if r.inv.is_pulp and f.finish_ok:
        unspent = (*check.unspent, check.archetype_unspent)      # three budgets (docs/PULP.md 1.13)
    if f.finish_ok and check.package_budget is not None:           # the experience package's points
        unspent = (*unspent, check.package_unspent)
    if f.imported is not None:          # Finish confirms the warnings once, by their number
        unspent = (f.imported,) if f.finish_ok else (0,)
    view = ReviewFixView(r.ctx, r.inv.id, f.finish_ok, unspent, confirm,
                         [(k, r.names.get(k, k), v) for k, v in sorted(manual.items())],
                         imported=f.imported is not None)
    view.totals = editor.totals(r.svc.conn, r.inv, check)
    view.add_fixes([x for x in (*f.stops, *f.notes, *(() if f.stops else f.optional)) if x.button])
    return e, view


class ReviewFixView(ReviewStepView):
    """Finish and the hand-entered-values menu (ReviewStepView), then one button per fix, as many as fit."""

    def add_fixes(self, fixes: Sequence[Fix]) -> None:
        room = []
        for row in BUTTON_ROWS:
            used = [i for i in self.children if i.row == row]
            if any(isinstance(i, discord.ui.Select) for i in used):
                continue
            room += [row] * (5 - len(used))
        self.fixes = list(fixes)[:len(room)]
        self.fix_buttons: List[discord.ui.Button] = []
        for fix, row in zip(self.fixes, room):
            b = discord.ui.Button(label=limits.fit(fix.button, limits.BUTTON_LABEL, separators=()), row=row,
                                  style=discord.ButtonStyle.primary if fix.line.startswith("❌")
                                  else discord.ButtonStyle.secondary)
            b.callback = self._fix(fix)  # type: ignore[assignment]
            self.fix_buttons.append(b)
            self.add_item(b)

    def _fix(self, fix: Fix):
        async def cb(interaction: discord.Interaction) -> None:
            await self.go(interaction, fix.go)
        return cb

    def _fresh(self):
        with creation(self.ctx) as (inv_svc, _):
            return inv_svc.get(self.ctx.owner_id, self.investigator_id)

    async def go(self, interaction: discord.Interaction, where: tuple) -> None:
        from apps.discord_bot.sheet.editor import modal
        kind = where[0]
        if kind == "step":
            await self.show(interaction, where[1], **where[2])
        elif kind == "editor":
            await self._to_sheet(interaction)
        elif kind == "imported_alloc":
            await self._imported_alloc(interaction, where[1] if len(where) > 1 else None)
        elif kind == "bio":
            await interaction.response.send_modal(modal(self.ctx, self._fresh(), "bio", review=True))
        elif kind == "form":
            from apps.discord_bot.creation.experience_views import BackstoryReminderModal
            await interaction.response.send_modal(BackstoryReminderModal.make(self.ctx, self._fresh(), where[1]))
        elif kind == "gear":
            await interaction.response.send_modal(review_gear_modal(self.ctx, self._fresh()))
        elif kind == "page":
            from apps.discord_bot.sheet.editor import open_story
            await open_story(interaction, self.ctx, self.investigator_id, where[1])
        elif kind == "weapons":
            from engine.discord import sheets
            if not await sheets._allowed(interaction, self.ctx.owner_id, self.ctx.channel_id):
                return
            from apps.discord_bot.sheet.weapon_list_views import REVIEW
            await sheets.show(interaction, self.investigator_id, key="rows", place=REVIEW)
        elif kind == "choice":
            from apps.discord_bot.creation.pulp_talent_choice import TalentChoiceView, prompt_text
            await interaction.response.defer()            # this message stays the one the answer redraws
            send = replies.screen if builds.current.get() else replies.private
            await send(interaction, prompt_text(where[1], self.ctx.lang),
                                  view=TalentChoiceView(self.ctx.db_path, self.ctx.lang, self.ctx.owner_id, self.investigator_id,
                                      where[1], redraw=self._redrawer(interaction)))

    async def _imported_alloc(self, interaction: discord.Interaction, convert: Optional[str]) -> None:
        """An imported draft's points warning opens Skill points, which shows points; the values typed on
        the sheet are hand-entered values it does not show, so it opens with them listed. The Credit Rating button
        first holds Credit Rating's typed value as points (Review's own Convert), so Skill points shows it and its
        form changes it; a refusal says why, and nothing changes."""
        await replies.defer_private(interaction)
        content: List[str] = []
        try:
            with creation(self.ctx) as (inv_svc, svc):
                inv = inv_svc.get(self.ctx.owner_id, self.investigator_id)
                manual = dict(svc.unreconciled(inv))
                names = skill_names(svc.conn, self.ctx.lang)
                if convert is not None and convert in manual:
                    svc.reconcile(self.ctx.owner_id, self.investigator_id, convert, "convert", expect_rev=self.rev)
                    content.append(self.t("fx15i_converted", skill=names.get(convert, convert), value=manual.pop(convert)))
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        if manual:
            listed = ", ".join(f"{names.get(k, k)} {v}" for k, v in sorted(manual.items(), key=lambda kv: names.get(kv[0], kv[0])))
            content.append(limits.fit(self.t("fx15i_alloc_manual", values=listed), 1500))
        await self.show(interaction, "allocation", content="\n".join(content) or None)

    def _redrawer(self, interaction: discord.Interaction):
        """After the talent's choice is saved, this Review is drawn again (with the revision it now has)."""
        async def redraw(it=None, text="") -> None:
            if it is not None:
                return await self.show(it, "review", content=text, rev=None)
            try:
                embed, view = render_step(self.ctx, self.investigator_id, "review")
                await interaction.edit_original_response(embed=embed, view=view)
            except (CharacterError, discord.HTTPException):
                return
            self.stop()
        return redraw


def review_gear_modal(ctx: Ctx, inv):
    """The shared gear form returns to Review."""
    from apps.discord_bot.sheet.editor import modal
    return modal(ctx, inv, "gear", review=True)


# --- where /character creation and the editor's creation button open --------------------------------------------

STEP_WHY = {"archetype": "u5_why_archetype", "talents": "u5_why_talents", "occupation": "u5_why_occupation",
            "age": "ag_why_age"}


def resume(ctx: Ctx, investigator_id: int) -> Tuple[Optional[str], dict, Optional[str]]:
    """(step, state, why): Review when nothing stops Finish (optional things may remain); otherwise the screen of
    the first thing that does, in next_step's order, and the line saying why the player is there. (None, {}, None):
    render_step decides alone (not a draft; characteristics to enter first)."""
    with creation(ctx) as (inv_svc, svc):
        inv = inv_svc.get(ctx.owner_id, investigator_id, include_archived=False)
        if inv.status != STATUS_DRAFT:
            return None, {}, None
        if inv.is_pulp:
            from apps.discord_bot.creation.pulp_creation_views import pulp_next_step
            first = pulp_next_step(svc, inv)
        else:
            first = svc.next_step(inv)
        if first == "characteristics":
            return None, {}, None
        if first in STEP_WHY:
            return first, {}, render(STEP_WHY[first], ctx.lang)
        r = StepContext(ctx, svc, inv, skill_names(svc.conn, ctx.lang), localized_names(svc.conn))
        f = findings(r, svc.check_for(inv))
    if not f.stops:
        return "review", {}, render("u5_why_review", ctx.lang)
    fix = f.stops[0]
    if first == "choices":
        state = dict(fix.go[2]) if fix.go and fix.go[1] == "choices" else {}
        return "choices", state, render("u5_why_choices", ctx.lang)
    why = render("u5_why_next", ctx.lang, what=fix.button or fix.line.removeprefix("❌ "))
    if fix.go and fix.go[0] == "step":
        return fix.go[1], dict(fix.go[2]), why
    return "review", {}, why


__all__ = ["Findings", "Fix", "ReviewFixView", "ReviewStepView", "findings", "resume", "review_step",
           "summary_lines"]
