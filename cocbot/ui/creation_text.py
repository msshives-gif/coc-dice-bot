"""Discord-independent text for the occupation creation steps (unit-testable).

Every function takes ``names`` (skill key -> display name in the player's
language) and ``lang`` ('en', 'zh', 'both'); English output is unchanged from
earlier versions.
"""
from __future__ import annotations

import re
import json
from typing import List, Mapping, Optional, Sequence, Tuple

from engine.text.i18n import localize, render
from engine.text.limits import FIELD_VALUE, MESSAGE, apart, distinct, fit
from cocbot.occupations.catalogue import Occupation, SlotDef, occupation_name
from cocbot.occupations.point_batches import AllocationChange, BatchResult
from cocbot.occupations.rules import Budget, CreationCheck, SkillRow, named_slot
from cocbot.occupations.rules import FAMILY_MEMBERS, slot_picks, weapon_families
from cocbot.characters.sheet_values import SheetRest, money_for

STEP_CODES = {
    "characteristics": "step_characteristics",
    "occupation": "step_occupation",
    "choices": "step_choices",
    "allocation": "step_allocation",
    "review": "step_review",
    "archetype": "pc_step_archetype",      # Pulp heroes (docs/PULP.md 1.1)
    "talents": "pc_step_talents",
}
STEP_TITLES = {k: render(v, "en") for k, v in STEP_CODES.items()}   # English, kept for compatibility
ALLOC_PAGE = 5          # Discord modals hold at most 5 inputs


def _n(names: Mapping[str, str], key: str) -> str:
    return names.get(key, key)


def occupation_label(occ: Occupation, lang: str = "en") -> str:
    tags = []
    if occ.era in ("classic", "modern"):
        tags.append(render(f"tag_{occ.era}", lang))
    if occ.era == "pulp":
        tags.append(render("pc_tag_pulp", lang))
    if occ.is_homebrew:
        tags.append(render("tag_homebrew", lang))
    suffix = f" [{', '.join(tags)}]" if tags else ""
    name = occupation_name(occ, lang)
    return f"{name}{suffix}"


def occupation_title(conn, inv, lang: str = "en", tags: bool = True) -> Optional[str]:
    """The occupation the sheet shows. With a catalogue occupation: its name in the reader's language when
    the Bio text is blank or one of its names; else the Bio text with the occupation whose rules were checked,
    "Sky pirate (rules: Author [Pulp])". Without one: the Bio text (None when blank)."""
    from cocbot.occupations import catalogue
    text = (getattr(inv, "occupation", None) or "").strip()
    occ = catalogue.get(conn, inv.occupation_id) if getattr(inv, "occupation_id", None) else None
    if occ is None:
        return text or None
    if not text or text in occupation_names(occ) or is_catalogue_name(conn, text):
        return occupation_label(occ, lang) if tags else occupation_name(occ, lang)
    rules = {code: occupation_label(occ, code) if tags else occupation_name(occ, code) for code in ("en", "zh")}
    return render("sw_p_occ_title", lang, title=text, rules=rules)       # "both": each line in its language


def occupation_names(occ) -> set:
    """The names a catalogue occupation is known by on a sheet (each language; as set_occupation stores),
    and its aliases."""
    return {n for n in (occ.name_en, occ.name_en[:100], occ.name_zh, *getattr(occ, "aliases", ())) if n}


def is_catalogue_name(conn, text: str) -> bool:
    """Whether the text is a name or alias of a built-in catalogue occupation (any entry, either language):
    such a text was set from the catalogue, never typed as a title (an entry renamed in the data keeps its old name
    as another entry's name or as an alias). Compared without case or surrounding spaces."""
    t = str(text or "").strip().casefold()
    if not t:
        return False
    for en, zh, aliases in conn.execute("SELECT name_en, name_zh, aliases_json FROM occupations "
                                        "WHERE source = 'builtin'"):
        names = [en, (en or "")[:100], zh, *(json.loads(aliases) if aliases else [])]
        if any(n and str(n).strip().casefold() == t for n in names):
            return True
    return False


def slot_text(slot: SlotDef, names: Mapping[str, str], lang: str = "en", note: bool = True) -> str:
    """In both-languages mode the names already carry both languages, so the line around them is said once, in
    English (not the same names twice). note False: without the data's note (said on the slot's first pick)."""
    lang = "en" if lang == "both" else lang
    return _slot_text(slot, names, lang) + _slot_extra(slot, lang, note)


def _slot_extra(slot: SlotDef, lang: str, note_too: bool = True) -> str:
    """The specialization the occupation names for the slot, and the Occultist's Mythos option."""
    out = ""
    if slot.spec:
        out += render("sw_o_slot_spec", lang, labels=render("sw_o_or", lang).join(slot.spec))
    if slot.mythos_max:
        out += render("sw_o_slot_mythos", lang, max=slot.mythos_max)
    note = slot_note(slot) if note_too else None
    if note:
        out += render("cs_p_slot_note", lang, note=note)
    return out


def slot_note(slot: SlotDef) -> Optional[str]:
    """The data's note on an elective slot (Student/Intern's fields of study, the Yogi's psychic
    skills): a note for the Keeper, shown with the slot and at Review, never a refusal. Not the Occultist's (its
    Mythos option is said by sw_o_slot_mythos). The note is English data."""
    if slot.kind == "any" and slot.note and not slot.mythos_max:
        return slot.note
    return None


def slot_extras(slot: SlotDef, lang: str) -> str:
    """What a slot's line adds after it (the specialization named, the Mythos option, the data's note), in lang."""
    return _slot_extra(slot, lang)


def _slot_text(slot: SlotDef, names: Mapping[str, str], lang: str) -> str:
    if named_slot(slot):                         # Other Language and the like: the hero names it
        name = _n(names, slot.options[0])
        return render("survival_slot" if slot.options[0] == "survival" else "spec_slot", lang, skill={"en": name, "zh": name})
    if slot.kind == "fixed":
        return _n(names, slot.options[0])
    if slot.kind == "any":
        return render("slot_any_1", lang) if slot.count == 1 else render("slot_any_n", lang, n=slot.count)
    groups = weapon_families(slot)
    if groups:
        options = [render("fx18u_family", lang, family=_n(names, f)) for f in groups]
        options.extend(_n(names, k) for k in slot.options if not any(k in FAMILY_MEMBERS[f] for f in groups))
        return render("sw_o_or", lang).join(options)
    opts = [_n(names, k) for k in slot.options]
    sep = "、" if lang == "zh" else ", "
    shown = sep.join(opts[:6]) + (f" … (+{len(opts) - 6})" if len(opts) > 6 else "")
    return render("slot_choose", lang, n=slot.count, options=shown)


def occupation_detail(occ: Occupation, names: Mapping[str, str], lang: str = "en") -> List[Tuple[str, str]]:
    """(field name, value) pairs for an occupation summary embed."""
    fields = [
        (render("f_credit", lang), f"{occ.credit_min}–{occ.credit_max}"),
        (render("f_points", lang), occ.formula_text()),
        (render("f_skills", lang), fit("\n".join("• " + slot_text(s, names, lang) for s in occ.slots)
                                        + "\n• " + names.get("credit_rating", "Credit Rating"), FIELD_VALUE)),
    ]
    if occ.aliases:                  # the books' other names for it ("Dilettante")
        fields.append((render("sw_o_f_aliases", lang), fit(", ".join(occ.aliases), FIELD_VALUE)))
    notes = []
    if not occ.verified and not occ.is_homebrew:
        notes.append(render("note_unverified", lang))
    if occ.is_homebrew:
        notes.append(render("note_homebrew", lang))
    on_slots = {f"approximation: {n}" for n in (slot_note(s) for s in occ.slots) if n}    # said on its slot
    notes += [f"⚠ {i}" for i in occ.issues[:4] if not i.startswith("homebrew") and i not in on_slots]
    notes += [render(f"b14d_alt_{s.alt}", lang) for s in occ.slots if s.alt]     # the Farmer's wagon
    if occ.keeper_note_zh and lang != "en":        # the note exists in Chinese only
        notes.append(render("note_keeper", lang, text=occ.keeper_note_zh))
    if notes:
        fields.append((render("f_notes", lang), fit("\n".join(notes), FIELD_VALUE)))
    return fields


def choices_text(occ: Occupation, picks: Mapping[Tuple[int, int], str], names: Mapping[str, str],
                 current: Optional[Tuple[int, int]] = None, lang: str = "en") -> str:
    lines = []
    for i, s in enumerate(occ.slots):
        if s.kind == "fixed" and not named_slot(s):
            lines.append(f"✔ {_n(names, s.options[0])}")
            continue
        for p in range(1 if named_slot(s) else s.count):
            k = picks.get((i, p))
            marker = "👉" if (i, p) == current else ("✔" if k else "○")
            label = slot_text(s, names, lang) if s.count == 1 or named_slot(s) else \
                f"{slot_text(s, names, lang, note=p == 0)} ({p + 1}/{s.count})"
            selected = _n(names, k) if k else "—"
            if weapon_families(s):
                selected = ", ".join(_n(names, key) for key in slot_picks(picks, i))
            lines.append(f"{marker} {selected or '—'}  ·  _{label}_")
    lines.append("✔ " + render("credit_rating_always", lang))
    return fit("\n".join(lines), 4000)


def budget_explanation(b: Budget, lang: str = "en") -> str:
    if b.total is None:
        return render("enter_characteristics", lang, stats=", ".join(b.missing))
    parts = []
    for t in b.terms:
        note = ""
        if t.alternatives:
            alts = "/".join(t.alternatives)
            if lang == "zh":
                note = f"（从 {alts} 中选择）" if t.chosen else f"（建议：{alts} 中较高者）"
            else:
                note = f" (chosen from {alts})" if t.chosen else f" (suggested: higher of {alts})"
        parts.append(f"{t.stat}×{t.mult}{note} = {t.value * t.mult}")
    return " + ".join(parts)


def budget_line(check: CreationCheck, lang: str = "en", pulp: bool = False,
                archetype_name: Optional[str] = None, credit_range: Optional[Tuple[int, int]] = None,
                credit: Optional[int] = None, money: Optional[SheetRest] = None) -> str:
    """The balance block, the same on every creation screen: one line per pool the investigator has
    (occupation, interest, archetype for a Pulp hero (docs/PULP.md 1.13), an experience package's when one with
    points is taken), each "spent of total, left" with ✓ when spent exactly and ⚠ when overspent; then Credit
    Rating, with ⚠ outside credit_range (the occupation's (min, max); without it the value alone) and what it
    buys (money_line); credit: the Credit Rating the sheet has (without it, the check's row); then how the
    budgets are worked out."""
    quick = getattr(check, "quick", None)          # the quick-fire skill step in place of the budgets
    if quick is not None:
        lines = [quick_line(quick, lang),
                 _pool("b15c_budget_other", check.interest_budget.total, check.interest_spent, lang)]
    else:
        lines = [_pool("budget_occ", check.occupation_budget.total, check.occupation_spent, lang),
                 _pool("budget_int", check.interest_budget.total, check.interest_spent, lang)]
    if pulp:
        lines.append(_pool("pc_budget_arch", check.archetype_budget, check.archetype_spent, lang))
    if check.package_budget is not None:
        lines.append(_pool("xp_budget_label", check.package_budget, check.package_spent, lang))
    if credit is None:
        credit = next((row.total for row in check.rows if row.key == "credit_rating"), None)
    if credit is not None:
        if credit_range is None:
            lines.append(render("u1_credit_bare", lang, value=credit))
        else:
            lo, hi = credit_range
            lines.append(render("u1_credit" if lo <= credit <= hi else "u1_credit_out", lang, value=credit, lo=lo,
                                hi=hi))
        lines.append(money_line(credit, lang, money))
    how = f"{budget_explanation(check.occupation_budget, lang)}; {budget_explanation(check.interest_budget, lang)}"
    if quick is not None:
        from cocbot.pulp import quick_skills
        m = quick.method or quick_skills.PULP_METHOD        # the draft's book's numbers
        how = render("b15c_how", lang, array=m.array, **m.params())
    if pulp:       # the archetype's name is English-only data: in both languages, said once
        arch_lang = "en" if lang == "both" else lang
        how += "; " + (render("pc_budget_arch_none", arch_lang) if check.archetype_budget is None else
                       render("pc_budget_arch_expl", arch_lang, points=check.archetype_budget,
                              name=archetype_name or "?"))
    lines.append(f"_{how}_")
    return "\n".join(lines)


def quick_line(quick, lang: str) -> str:
    """The quick-fire values given and still to give (cocbot.pulp.quick_skills.Fit), and what a low
    Credit Rating leaves to share."""
    text = (render("b15c_pool_quick", lang, given=", ".join(map(str, quick.given)) or "—",
                   left=", ".join(map(str, quick.missing))) if getattr(quick, "owed", quick.missing)
            else render("b15c_pool_quick_done", lang))
    if getattr(quick, "left_out", ()) and quick.missing:      # values that may stay ungiven
        text = (text + " · " + render("fx16d_pool_unused", lang, n=len(quick.left_out)) if quick.owed
                else render("fx16d_pool_left", lang, values=", ".join(map(str, quick.missing))))
    if quick.spare:
        from cocbot.pulp.quick_skills import PULP_METHOD
        text += " · " + render("b15c_pool_spare", lang, cr=min((quick.method or PULP_METHOD).values) - quick.spare, extra=quick.extra,
                               spare=quick.spare)
    return text


def _pool(code: str, total: Optional[int], spent: int, lang: str) -> str:
    label = {"en": render(code, "en"), "zh": render(code, "zh")}       # each language its own name, once
    if total is None:
        return render("u1_pool_none", lang, label=label)
    if spent > total:
        return render("u1_pool_over", lang, label=label, spent=spent, total=total, over=spent - total)
    return render("u1_pool", lang, label=label, spent=spent, total=total, left=total - spent) + (
        " ✓" if spent == total else "")


def money_line(credit_rating: int, lang: str = "en", rest: Optional[SheetRest] = None) -> str:
    """What a Credit Rating buys now (cocbot.characters.sheet_values.money_for): spending level, cash and assets,
    one short line."""
    m = money_for(credit_rating)
    cash = rest.cash if rest and rest.cash else m.cash
    held = rest.assets if rest and rest.assets else m.assets
    assets = (render("u1_money_no_assets", lang) if held is None
              else f"{render('u1_money_assets', lang)} {held}")
    parts = [f"{render('u1_money_spending', lang)} {m.spending}", f"{render('u1_money_cash', lang)} {cash}", assets]
    return "💰 " + " · ".join(parts)         # each label in the player's language(s), each figure once


def skill_total_label(name: str, total: Optional[int], base: Optional[int], lang: str = "en",
                      limit: int = 100) -> str:
    """A skill as a player may spend on it: what they would roll first, the base beside it ("Listen 60 (base 20)");
    the name gives way when the text is too long."""
    return skill_total_labels([(name, total, base)], lang, limit)[0]


def skill_total_labels(rows: Sequence[Tuple[str, Optional[int], Optional[int]]], lang: str = "en",
                       limit: int = 100) -> List[str]:
    """skill_total_label for the options of one menu, one per (name, total, base): the names give way together,
    so that two different skills never read the same (engine/text/limits.py::apart)."""
    word = render("u1_base", "en" if lang == "both" else lang)
    tails = [f" {'?' if total is None else total} ({word} {'?' if base is None else base})" for _, total, base in rows]
    names = apart([name for name, _, _ in rows], [max(1, limit - len(tail)) for tail in tails], separators=())
    return [fit(name + tail, limit, separators=()) for name, tail in zip(names, tails)]


def rows_table(rows: Sequence[SkillRow], names: Mapping[str, str], lang: str = "en", pulp: bool = False) -> str:
    """Skill rows with their points. pulp=True adds the archetype-point column (docs/PULP.md 1.13); experience package
    points get theirs when a row holds some."""
    pkg = any(r.package_points for r in rows)
    if lang != "en":
        # CJK text is double-width in code blocks, so use a list instead of columns.
        occ_l, int_l = ("职", "兴") if lang == "zh" else ("Occ", "Int")
        arc_l = "原" if lang == "zh" else "Arc"
        pkg_l = "经历" if lang == "zh" else "Pkg"
        lines = [f"**{_n(names, r.key)}** {r.base} + {occ_l}{r.occupation_points} + {int_l}{r.interest_points}"
                 + (f" + {arc_l}{r.archetype_points}" if pulp else "")
                 + (f" + {pkg_l}{r.package_points}" if r.package_points else "")
                 + f" = **{r.total}**" for r in rows]
        return fit("\n".join(lines) or "—", FIELD_VALUE)
    head = f"{'Skill':<20}{'Base':>5}{'Occ':>5}{'Int':>5}" + (f"{'Arc':>5}" if pulp else "") + (f"{'Pkg':>5}" if pkg else "")
    lines = [head + f"{'=':>5}"]
    column = distinct([_n(names, r.key) for r in rows], 19, separators=())   # different names never read the same
    for r, nm in zip(rows, column):
        lines.append(f"{nm:<20}{r.base:>5}{r.occupation_points or '·':>5}{r.interest_points or '·':>5}"
                     + (f"{r.archetype_points or '·':>5}" if pulp else "") + (f"{r.package_points or '·':>5}" if pkg else "")
                     + f"{r.total:>5}")
    table = "```\n" + "\n".join(lines) + "\n```"
    return fit(table, FIELD_VALUE) if pulp else table


def allocation_pages(check: CreationCheck) -> Tuple[List[List[SkillRow]], List[SkillRow]]:
    """Occupation skills in pages of 5 (one modal each), plus interest-only rows."""
    occ_rows = [r for r in check.rows if r.is_occupation_skill]
    other = [r for r in check.rows if not r.is_occupation_skill and (r.interest_points or r.occupation_points)]
    pages = [occ_rows[i:i + ALLOC_PAGE] for i in range(0, len(occ_rows), ALLOC_PAGE)] or [[]]
    return pages, other


def creation_notes_text(notes: Sequence[object], lang: str = "en", names_by_lang=None, *, full=False) -> Tuple[str, str]:
    """Full lines for the sheet fitter, or one field with a count for Console detail."""
    lines = [f"• {localize(n, lang, names_by_lang)}" for n in notes]
    title = render("creation_notes_title", lang)
    if full:
        return title, "\n".join(lines)
    lines = [fit(line, 900, separators=()) for line in lines]
    for shown in range(len(lines), -1, -1):
        parts = lines[:shown]
        if shown < len(lines):
            parts = parts + [render("creation_notes_more", lang, n=len(lines) - shown)]
        value = "\n".join(parts)
        if len(value) <= FIELD_VALUE:
            return title, value
    return title, fit(render("creation_notes_more", lang, n=len(lines)), FIELD_VALUE, separators=())


def archetype_result_text(result, names: Mapping[str, str], lang: str = "en", names_by_lang=None) -> str:
    """Message after an archetype-point batch (docs/PULP.md 1.13; result is an ArchetypeBatchResult):
    the changes and the points left, or why nothing was saved."""
    if not result.ok:
        return fit(render("result_nothing_saved", lang) + "\n"
                     + "\n".join(f"❌ {localize(e, lang, names_by_lang)}" for e in result.errors), MESSAGE)
    left = render("pc_ap_left", lang, left=result.remaining_after)
    if not result.changes:
        return render("result_nothing_changed", lang) + "\n" + left
    lines = [render("pc_ap_change", lang, skill=_n(names, ch.key), old=ch.old, new=ch.new, total=ch.new_total)
             for ch in result.changes]
    return fit(render("result_saved", lang) + "\n" + "\n".join(lines) + "\n" + left, MESSAGE)


# --- batch allocation feedback ----------------------------------------------------------------

def _change_lines(ch: AllocationChange, names: Mapping[str, str], lang: str) -> List[str]:
    out = []
    for idx, code in ((0, "budget_occ"), (1, "budget_int")):
        old, new = ch.old[idx], ch.new[idx]
        if old != new:
            delta = new - old
            out.append(render("change_line", lang, skill=_n(names, ch.key), budget=render(code, lang), old=old,
                              new=new, delta=f"{delta:+d}"))
    return out


def batch_result_text(result: BatchResult, names: Mapping[str, str], lang: str = "en",
                      names_by_lang=None) -> str:
    """Message after a batch: what changed and what is left, or why nothing was saved."""
    if not result.ok:
        return fit(render("result_nothing_saved", lang) + "\n"
                     + "\n".join(f"❌ {localize(e, lang, names_by_lang)}" for e in result.errors), MESSAGE)
    left_o, left_i = result.remaining_after
    remaining = render("remaining_line", lang, occ="—" if left_o is None else left_o,
                       int="—" if left_i is None else left_i)
    if not result.changes:
        return render("result_nothing_changed", lang) + "\n" + remaining
    lines = [line for ch in result.changes for line in _change_lines(ch, names, lang)]
    return fit(render("result_saved", lang) + "\n" + "\n".join(lines) + "\n" + remaining, MESSAGE)


_INT_RE = re.compile(r"^[+-]?\d{1,3}$")


def parse_points(raw: str, mode: str, current: int) -> Optional[int]:
    """Form field text -> batch value, or None for "no change".

    * set mode: the field is the new total (blank = 0);
    * add mode: the field is a signed change such as +10 or -5 (blank = no change).
    Raises ValueError (with the offending text) if it is not a whole number.
    """
    text = (raw or "").strip().replace(" ", "")
    if mode == "set":
        if text == "":
            value = 0
        elif _INT_RE.match(text):
            value = int(text)
        else:
            raise ValueError(text)
        return None if value == current else value
    if text in ("", "+0", "-0", "0"):
        return None
    if not _INT_RE.match(text):
        raise ValueError(text)
    return int(text)
