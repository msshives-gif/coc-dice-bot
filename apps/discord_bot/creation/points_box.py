"""Fill and read skill point boxes, evaluate proposed allocations and save a confirmed preview."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from engine.storage.one_tx import one_tx
from apps.discord_bot.creation.creation_display import fit, skill_values
from apps.discord_bot.creation.creation_views import StepContext, creation
from apps.discord_bot.posts.panels import Ctx

from cocbot import specializations as specs
from cocbot.characters import experience as xp
from cocbot.characters.experience import ExperienceService, PackageRejected
from engine.errors import CharacterError, ValidationError
from engine.text.i18n import Msg, render
from cocbot.db.repo_skill_defs import resolve_skill, skill_names
from cocbot.occupations import catalogue
from cocbot.occupations.rules import CTHULHU_MYTHOS
from cocbot.occupations.point_batches import MODE_SET
from cocbot.occupations.allocation import ArchetypeRejected, BatchRejected
from cocbot.occupations.service import QuickRejected
from cocbot.occupations.choices import (
    archetype_skill_keys, creation_bases, gate_refusal, load_archetype_points, load_package_points,
    load_points, skill_offered,
)
from cocbot.pulp import quick_skills

BOTH = "both"                       # /character allocate: occupation and interest points in one batch
POINTS_MAX = 999                    # a longer number is not read (the services refuse far smaller ones)
_SIGN = "+-−＋－"                       # a sign: the number would be a change, which these boxes never take
_LINE = re.compile(r"(?P<name>.*?)\s*[:=：＝]?\s*(?P<sign>[" + re.escape(_SIGN) + r"]?)\s*(?P<num>\d+)")
_BASE = re.compile(r"(?P<name>.*?\S)\s*(?:\bbase|基础)\s*(?P<base>\d+)", re.IGNORECASE)
_TOTAL_WORDS = "|".join(re.escape(render("points_total", lang)) for lang in ("en", "zh"))
_TOTAL_SUFFIX = re.compile(r"\s+[#＃]\s*(?:" + _TOTAL_WORDS + r")\s+([0-9０-９]+)\s*$")
BOX_MAX = 4000                      # Discord's longest text box


# --- pools ----------------------------------------------------------------------------------------------------

def pools_for(inv, check) -> List[str]:
    """The pools this investigator has: occupation and interest always; archetype for a Pulp hero with an
    archetype; package when an experience package with points is taken."""
    out = ["quick" if getattr(check, "quick", None) is not None else "occupation", "interest"]
    if inv.is_pulp and check.archetype_budget is not None:
        out.insert(0, "archetype")
    if check.package_budget is not None:
        out.append("package")
    return out


def pool_code(kind: str, pool: str) -> str:
    """The i18n code of a pool's button, title, label or word (the quick-fire values' own)."""
    return f"b15c_{kind}_quick" if pool == "quick" else f"pts_{kind}_{pool}"


def pool_left(check, pool: str) -> Optional[int]:
    if pool == "quick":
        return len(check.quick.owed)           # values that may stay (skills left out) are not owed
    if pool == "occupation":
        return check.occupation_remaining
    if pool == "interest":
        return check.interest_remaining
    if pool == "archetype":
        return check.archetype_remaining
    return None if check.package_budget is None else check.package_budget - check.package_spent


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
    return [row for row in check.rows if row.is_occupation_skill and not specs.needs_name(row.key)]


def interest_rows(r: StepContext, check) -> list:
    """Skills holding interest points in the overview's order: occupation skills first, the others by name."""
    occ = [row for row in occupation_rows(check) if row.interest_points]
    rest = sorted((row for row in check.rows if row.interest_points and not row.is_occupation_skill),
                  key=lambda row: r.names.get(row.key, row.key))
    return occ + rest


def box_keys(r: StepContext, check, pool: str) -> List[str]:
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


def box_text(r: StepContext, check, pool: str, found=(), pending=()) -> str:
    """The box as it opens: one skill a line with the points it has from this pool, then comment lines."""
    lg = box_language(r.lang)
    names = skill_names(r.svc.conn, lg)
    have = pool_points(r.svc.conn, r.inv, pool)
    keys = list(dict.fromkeys([*found, *box_keys(r, check, pool)]))
    for key, family, text, *base in pending:
        if key in names:
            continue
        # A new custom skill must be written in full until its first save.
        name = (f"{specs.family_name(family)} ({text})" if family == specs.CUSTOM
                else specs.spec_name(r.svc.conn, family, text, lg))
        if base:
            name += f" base {base[0]}"
        names[key] = name
    value = skill_values(r, check)
    word = render("points_total", lg)
    manual = r.svc.unreconciled(r.inv)
    funded = {row.key for row in check.rows if row.total > row.base}
    lines = []
    for k in sorted(keys, key=lambda key: (key not in have, key not in found, key not in funded)):
        # Keep existing allocations editable even when a lost talent now prevents a raise.
        if specs.needs_name(k) or (k not in found and k not in have and (k in manual or gate_refusal(r.svc.conn, r.inv, k))):
            continue
        total = value(k)[0] if k not in found else None
        suffix = f"  # {word} {total}" if total is not None else ""
        name = names.get(k, k)
        if name.startswith("＃") and specs.family_of(k) == specs.CUSTOM:
            name = f"{specs.family_name(specs.CUSTOM)} ({name})"
        lines.append(f"{name}: {have.get(k, 0)}{suffix}")
    # Count only skills, and reserve room for the count only when skills really overflow.
    if len("\n".join(lines)) > BOX_MAX:
        blocks, _ = fit(lines, (BOX_MAX,), BOX_MAX, render("points_omitted", lg, n="{n}"))
        return blocks[0]
    lines.extend(_notes(r, check, pool, keys, names, lg))
    blocks, _ = fit(lines, (BOX_MAX,), BOX_MAX)
    return blocks[0] if blocks else ""


def _notes(r: StepContext, check, pool: str, keys: List[str], names: Dict[str, str], lg: str) -> List[str]:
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
    if pool == "interest":
        lines.append(render("pts_note_any", lg))
    if pool in ("archetype", "package"):
        represented = {specs.family_of(k) for k in keys}
        missing = [names[k] if lg == "zh" else specs.family_name(k) for k in keys
                   if specs.needs_name(k) and k not in specs.FIXED_CATEGORY and k not in represented]
        if missing:
            lines.append(render("pts_note_families", lg, families=("、" if lg == "zh" else ", ").join(missing)))
    if pool != "occupation":
        lines.append(render("pts_note_named", lg))
    return lines


# --- reading a box ----------------------------------------------------------------------------------------------

@dataclass
class Reading:
    entries: Dict[str, object] = field(default_factory=dict)       # skill key -> points, in the box's order
    pending: List[tuple] = field(default_factory=list)              # specializations named here, not defined yet
    unread: List[Tuple[int, str, object]] = field(default_factory=list)   # (line number, its text, why)
    totals: Dict[str, Tuple[int, str, int]] = field(default_factory=dict)  # key -> line, text, requested total


def resolve_name(conn, inv, name: str) -> Tuple[Optional[str], Optional[tuple], Optional[object]]:
    """(key, pending definition or None, refusal or None) for a skill name typed in a box: any name or alias
    in either language; a specialization written in full, also one nobody has named yet (defined by the save
    that gives it points: cocbot.specializations), with a base typed after it in a family that takes one
    ("Firearms (Crossbow) base 20")."""
    typed_base = None
    m = _BASE.fullmatch(name)
    if m and resolve_skill(name, conn=conn) is None:
        name, typed_base = m.group("name").strip(), m.group("base")
    sd = resolve_skill(name, conn=conn)
    if sd is not None:
        if not skill_offered(conn, inv.ruleset, sd.key):
            return None, None, Msg("skill_not_in_ruleset", skill=sd.key)
        return sd.key, None, None
    parsed = specs.parse_name(conn, name)
    if parsed is None:
        return None, None, Msg("pts_r_unknown")
    family, text = parsed
    try:
        key, stored, exists = specs.prepare(conn, family, text)
        if not skill_offered(conn, inv.ruleset, family):
            return None, None, Msg("skill_not_in_ruleset", skill=family)
        if exists or specs.family_of(key) is None:
            return key, None, None
        pend: tuple = (key, family, stored)
        if family in specs.TYPED_BASE:
            given = typed_base if typed_base is not None else specs.TYPED_BASE[family]
            if given is None:
                return None, None, Msg("points_base_needed", name=name)
            pend += (specs.clean_base(given),)
        return key, pend, None
    except ValidationError as e:
        return None, None, e.args[0] if e.args else str(e)


def read_box(conn, inv, text: str) -> Reading:
    """Read a skill and a number per line ("Listen: 40", "Listen 40", "listen=40", "图书馆使用：40").
    Skip blank and comment lines. Only a complete total suffix is separate from the skill and points."""
    out = Reading()
    first: Dict[str, int] = {}
    for n, raw in enumerate((text or "").splitlines(), 1):
        line = raw.strip()
        if not line or line[0] in "#＃":
            continue
        suffix = _TOTAL_SUFFIX.search(raw)
        entry = raw[:suffix.start()].strip() if suffix else line
        # Parse full-width punctuation and decimal digits without changing a new label.
        m = _LINE.fullmatch(entry)
        name = m.group("name").strip() if m else ""
        if m is None or not name:
            out.unread.append((n, line, Msg("pts_r_no_number")))
            continue
        if m.group("sign"):
            out.unread.append((n, line, Msg("pts_r_signed")))
            continue
        value = int(m.group("num"))
        if value > POINTS_MAX:
            out.unread.append((n, line, Msg("pts_r_too_big")))
            continue
        key, pend, why = resolve_name(conn, inv, name)
        if key is None:
            out.unread.append((n, line, why))
            continue
        if key in first:
            out.unread.append((n, line, Msg("pts_r_twice", first=first[key])))
            continue
        first[key] = n
        out.entries[key] = value
        if suffix:
            out.totals[key] = n, line, int(suffix[1])
        if pend is not None:
            out.pending.append(pend)
    return out


# --- what a batch would do ----------------------------------------------------------------------------------------

@dataclass
class Change:
    key: str
    old_total: Optional[int]
    new_total: Optional[int]
    deltas: List[Tuple[str, int]]        # (pool, points added or removed)
    given: Optional[Tuple[Optional[int], Optional[int]]] = None   # a quick-fire value held without points (before, after)


@dataclass
class Outcome:
    pool: str
    proposals: dict                      # as the service takes them
    pending: Tuple[tuple, ...]
    changes: List[Change] = field(default_factory=list)
    balances: List[Tuple[str, int, int, int]] = field(default_factory=list)    # (pool, budget, before, after)
    errors: List[object] = field(default_factory=list)
    expect: Dict[str, Tuple[Optional[int], Optional[int]]] = field(default_factory=dict)
    notes: List[object] = field(default_factory=list)                 # what the preview explains (not refusals)


def _proposals(pool: str, entries: Dict[str, object]) -> dict:
    if pool == "occupation":
        return {k: (v, None) for k, v in entries.items()}
    if pool == "interest":
        return {k: (None, v) for k, v in entries.items()}
    return dict(entries)  # BOTH already has pairs. The other pools have one value per skill.


def _totals(conn, inv, bases=None):
    """skill key -> what it is at now (base and every pool), None when its base cannot be worked out."""
    if bases is None:
        bases = creation_bases(conn, inv)
    pts = load_points(conn, inv.id)
    extra = load_archetype_points(conn, inv.id) if inv.is_pulp else {}
    pkg = load_package_points(conn, inv.id)

    def total(key: str) -> Optional[int]:
        base = bases.get(key)
        if base is None and specs.family_of(key):
            base = bases.get(specs.family_of(key))
        if base is None:
            return None
        o, i = pts.get(key, (0, 0))
        return base + o + i + extra.get(key, 0) + pkg.get(key, 0)
    return total


def _apply_totals(conn, inv, pool: str, have: Dict[str, int], reading: Reading) -> None:
    """Translate total edits into this pool's entries before dropping unchanged lines."""
    if not reading.totals:
        return
    bases = creation_bases(conn, inv)
    for pending in reading.pending:
        if len(pending) == 4:
            bases[pending[0]] = pending[3]
    total = _totals(conn, inv, bases)
    for key, (n, line, target) in reading.totals.items():
        current = total(key)
        if current is None:
            reading.unread.append((n, line, Msg("base_unknown", skill=key)))
            del reading.entries[key]
            continue
        if current == target:
            continue
        old = have.get(key, 0)
        typed = reading.entries[key]
        # A quick-fire assignment includes the base. Zero clears it and old placements
        # below base contribute no points.
        base = (bases.get(key) or 0) if pool == "quick" else 0
        points = max(0, old - base) + target - current
        wanted = points + base if points > 0 else points
        if typed != old and typed != wanted:
            reading.unread.append((n, line, Msg("pts_r_conflict")))
            del reading.entries[key]
        else:
            reading.entries[key] = wanted
    reading.unread.sort(key=lambda item: item[0])


def evaluate(svc, inv, pool: str, proposals: dict, pending: Sequence[tuple] = ()) -> Outcome:
    """What saving the proposals in a pool would do, from the service's own preview; nothing is kept (a
    specialization named here is defined only inside this check, then rolled back)."""
    out = Outcome(pool, dict(proposals), tuple(pending))
    conn = svc.conn
    try:
        with one_tx(conn, dry=True):
            specs.ensure_all(conn, pending)
            total = _totals(conn, inv)
            if pool == "quick":           # the quick-fire values
                res = svc.preview_quick(inv, proposals)
                for key, old, new in res.changes:
                    t = total(key)
                    out.changes.append(Change(key, t, None if t is None else t + new - old, [("quick", new - old)]))
                done = {ch.key for ch in out.changes}
                for key, before, after in res.moved:        # a value taken by a skill that keeps its base
                    if key not in done:
                        t = total(key)
                        out.changes.append(Change(key, t, t, [], (before, after)))
                names = skill_names(conn, "en")
                out.notes = [Msg("fx17a3_move", names, skill=k, value=v, base=res.bases[k])
                             for k, v in res.held.items() if v and k not in proposals]
            elif pool in ("occupation", "interest", BOTH):
                res = svc.preview_batch(inv, proposals, MODE_SET)
                for ch in res.changes:
                    deltas = [(p, ch.new[i] - ch.old[i]) for i, p in enumerate(("occupation", "interest"))
                              if ch.new[i] != ch.old[i]]
                    t = total(ch.key)
                    out.changes.append(Change(ch.key, t, None if t is None else t + sum(d for _, d in deltas), deltas))
                    out.expect[ch.key] = tuple(ch.old[i] if ch.new[i] != ch.old[i] else None for i in (0, 1))
                for i, p in enumerate(("occupation", "interest")):
                    if pool in (p, BOTH) and res.budgets[i] is not None:
                        out.balances.append((p, res.budgets[i], res.spent_before[i], res.spent_after[i]))
            else:
                res = (svc.preview_archetype_batch(inv, proposals, MODE_SET) if pool == "archetype"
                       else ExperienceService(conn).preview_batch(inv, proposals, MODE_SET))
                for ch in res.changes:
                    t = total(ch.key)
                    out.changes.append(Change(ch.key, t, None if t is None else t + ch.new - ch.old,
                                              [(pool, ch.new - ch.old)]))
                out.balances.append((pool, res.budget, res.spent_before, res.spent_after))
            out.errors = list(res.errors)
    except CharacterError as e:
        out.errors = [e.args[0] if e.args else str(e)]
    return out


def save(ctx: Ctx, investigator_id: int, rev: Optional[int], shown: Outcome):
    """Save what the preview showed: (True, None) when saved; (False, fresh Outcome) when the service refuses
    it now. ChoicesChanged, StaleScreen and any other refusal are raised."""
    pool = shown.pool
    with creation(ctx) as (_, svc):
        try:
            if pool == "quick":
                svc.set_quick_skills(ctx.owner_id, investigator_id, shown.proposals, pending=shown.pending,
                                     expect_rev=rev)
            elif pool in ("occupation", "interest", BOTH):
                svc.allocate_batch(ctx.owner_id, investigator_id, shown.proposals, MODE_SET, pending=shown.pending,
                                   expect=shown.expect, expect_rev=rev)
            elif pool == "archetype":
                svc.allocate_archetype(ctx.owner_id, investigator_id, shown.proposals, MODE_SET,
                                       pending=shown.pending, expect_rev=rev)
            else:
                ExperienceService(svc.conn).allocate(ctx.owner_id, investigator_id, shown.proposals, MODE_SET,
                                                     pending=shown.pending, expect_rev=rev)
        except (BatchRejected, ArchetypeRejected, PackageRejected, QuickRejected):
            inv = svc.investigators.get(ctx.owner_id, investigator_id)
            return False, evaluate(svc, inv, pool, shown.proposals, shown.pending)
    return True, None
