"""Build the editable lines and hints for a creation points box."""
from __future__ import annotations

from typing import Dict, List

from apps.discord_bot.creation.creation_display import fit, skill_values
from apps.discord_bot.creation.creation_views import R
from cocbot import specializations as specs
from cocbot.characters import experience as xp
from cocbot.i18n import render, skill_names
from cocbot.occupations import catalogue
from cocbot.occupations.rules import CTHULHU_MYTHOS
from cocbot.occupations.service import (
    archetype_skill_keys, gate_refusal, load_archetype_points, load_package_points, load_points,
)
from cocbot.pulp import quick_skills

BOX_MAX = 4000                      # Discord's longest text box


def box_language(lang: str) -> str:
    """The language of text a player edits: one language (English when the player reads both)."""
    return "en" if lang == "both" else lang


def pool_points(conn, inv, pool: str) -> Dict[str, int]:
    """skill key -> the points it has from this pool (only skills holding some)."""
    if pool == "quick":             # the value each skill was given (base + its occupation points)
        occ = catalogue.get(conn, inv.occupation_id) if inv.occupation_id else None
        return quick_skills.values_now(conn, inv, occ) if occ is not None else {}
    if pool in ("occupation", "interest"):
        i = 0 if pool == "occupation" else 1
        return {k: v[i] for k, v in load_points(conn, inv.id).items() if v[i]}
    if pool == "archetype":
        return load_archetype_points(conn, inv.id)
    return load_package_points(conn, inv.id)


def occupation_rows(check) -> list:
    return [row for row in check.rows if row.is_occupation_skill and not specs.is_family(row.key)]


def interest_rows(r: R, check) -> list:
    """Skills holding interest points in the overview's order: occupation skills first, the others by name."""
    occ = [row for row in occupation_rows(check) if row.interest_points]
    rest = sorted((row for row in check.rows if row.interest_points and not row.is_occupation_skill),
                  key=lambda row: r.names.get(row.key, row.key))
    return occ + rest


def box_keys(r: R, check, pool: str) -> List[str]:
    """Skills in overview order, including families that can only be shown as comments."""
    if pool == "quick":                 # Hide modern-only skills, but let a player enter a value above a high base.
        gone = set(check.quick.left_out) - set(check.quick.high_bases) if check.quick else set()
        return [row.key for row in occupation_rows(check) if row.key not in gone]
    if pool == "occupation":
        return [row.key for row in occupation_rows(check)]
    if pool == "interest":
        keys = [row.key for row in interest_rows(r, check)]
        keys.extend(row.key for row in check.rows
                    if not row.interest_points and (row.occupation_points or row.archetype_points or row.package_points)
                    and row.key != CTHULHU_MYTHOS and not (check.quick and row.is_occupation_skill))
        return keys
    if pool == "archetype":
        return archetype_skill_keys(r.svc.conn, r.inv)
    return xp.allowed_keys(r.svc.conn, r.inv)


def box_text(r: R, check, pool: str) -> str:
    """The box as it opens: one skill a line with the points it has from this pool, then comment lines."""
    lg = box_language(r.lang)
    names = skill_names(r.svc.conn, lg)
    have = pool_points(r.svc.conn, r.inv, pool)
    keys = box_keys(r, check, pool)
    value = skill_values(r, check)
    word = render("points_total", lg)
    manual = r.svc.unreconciled(r.inv)
    funded = {row.key for row in check.rows if row.total > row.base}
    lines = []
    for k in sorted(keys, key=lambda key: (key not in have, key not in funded)):
        # Keep existing allocations editable even when a lost talent now prevents a raise.
        if specs.is_family(k) or (k not in have and (k in manual or gate_refusal(r.svc.conn, r.inv, k))):
            continue
        total, _ = value(k)
        suffix = f"  # {word} {total}" if total is not None else ""
        lines.append(f"{names.get(k, k)}: {have.get(k, 0)}{suffix}")
    # Count only skills, and reserve room for the count only when skills really overflow.
    if len("\n".join(lines)) > BOX_MAX:
        blocks, _ = fit(lines, (BOX_MAX,), BOX_MAX, render("points_omitted", lg, n="{n}"))
        return blocks[0]
    lines.extend(_notes(r, check, pool, keys, names, lg))
    blocks, _ = fit(lines, (BOX_MAX,), BOX_MAX)
    return blocks[0] if blocks else ""


def _notes(r: R, check, pool: str, keys: List[str], names: Dict[str, str], lg: str) -> List[str]:
    lines = []
    if pool == "quick":
        lines.append(render("b15c_note_box", lg, array=quick_skills.method(r.inv).array))
        occ = r.svc.occupation_of(r.inv)
        if occ is not None and quick_skills.low_credit(occ.credit_max, quick_skills.method(r.inv).values):
            lines.append(render("b15c_note_low", lg, lo=occ.credit_min, hi=occ.credit_max))
        return lines
    if pool == "interest" and check.quick:
        m = quick_skills.method(r.inv)
        occupied = {row.key for row in check.rows if row.is_occupation_skill}
        examples = ("first_aid", "medicine", "stealth", "handgun", "swim", "climb", "dodge", "throw",
                    "jump", "track", "ride", "navigate", "disguise", "history", "law", "accounting")
        other = [names[k] for k in examples if k in names and k not in occupied][:m.others]
        lines.append(render("tr3_interests", lg, count=m.others, boost=m.boost))
        lines.extend(f"# {name}: {m.boost}" for name in other)
        return lines
    lines.append(render("pts_note_kept", lg))
    if pool == "interest":
        lines.append(render("pts_note_any", lg))
    if pool in ("archetype", "package"):
        represented = {specs.family_of(k) for k in keys}
        missing = [names[k] if lg == "zh" else specs.family_name(k) for k in keys
                   if specs.is_family(k) and k not in specs.FIXED_CATEGORY and k not in represented]
        if missing:
            lines.append(render("pts_note_families", lg, families=("、" if lg == "zh" else ", ").join(missing)))
    if pool != "occupation":
        lines.append(render("pts_note_named", lg))
    return lines
