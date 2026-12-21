"""The Skill points overview and its boxes: one text box per pool of points, filled in with that
pool's skills one a line ("Listen: 40"), read generously, and shown as a preview before anything is saved.

The pools are the investigator's occupation and interest points, a Pulp hero's archetype points and an
experience package's points. A box writes nothing: submitting it shows what would change, the pool's balance
before and after, every line that could not be read and every refusal the service gives; Save these points
then sends the same values, in set mode, with the revision the box was filled from. /character allocate
answers with the same preview.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from apps.discord_bot.posts import announcer, replies
import discord

from apps.discord_bot.creation.creation_views import R, StepView, _base_embed, _with_pending, creation
from apps.discord_bot.creation.point_forms import (
    _carry, _receipt_names, set_show_all_skills, show_all_skills, submit_batch,
)
from apps.discord_bot.posts.panels import PANEL_TIMEOUT, Ctx
from cocbot import specializations as specs
from cocbot.characters.models import STATUS_DRAFT
from cocbot.characters.service import CharacterError, InvalidState, ValidationError
from cocbot.db.repo_skill_defs import resolve_skill
from cocbot.i18n import Msg, label, localize, localized_names, render, skill_names
from cocbot.occupations.rules import MODE_SET, alternative_stats, suggested_stat
from cocbot.occupations.service import (
    ArchetypeRejected, BatchRejected, ChoicesChanged, QuickRejected, all_skill_keys, archetype_skill_keys, load_archetype_points,
    load_package_points, load_points, skill_bases, skill_offered,
)
from apps.discord_bot.creation.creation_standing import EMBED_ROOM, PANEL_FIELDS, balance, fit
from cocbot.occupations import catalogue
from cocbot.pulp.quick_skills import values_now, method
from cocbot.characters import experience as xp
from cocbot.pulp import quick_skills, quick_skills as _qs
from cocbot.characters.experience import ExperienceService, PackageRejected
from cocbot.campaigns import modern      # modern-only skills not offered (switch off)
from apps.discord_bot.posts.screen_tags import tag, tag_form

BOTH = "both"                       # /character allocate: occupation and interest points in one batch
BOX_MAX = 4000                      # Discord's longest text box
MESSAGE = 2000                      # Discord's longest message
PREVIEW_FIELDS = 6                  # fields a preview may run on into after its description
POINTS_MAX = 999                    # a longer number is not read (the services refuse far smaller ones)
_SIGN = "+-−"                       # a sign: the number would be a change, which these boxes never take
_LINE = re.compile(r"(?P<name>.*?)\s*[:=]?\s*(?P<sign>[" + re.escape(_SIGN) + r"]?)\s*(?P<num>\d+)")
_BASE = re.compile(r"(?P<name>.*?\S)\s*(?:\bbase|基础)\s*(?P<base>\d+)", re.IGNORECASE)


def _lg(lang: str) -> str:
    """The language of text a player edits: one language (English when the player reads both)."""
    return "en" if lang == "both" else lang


# --- pools ----------------------------------------------------------------------------------------------------

def pools_for(inv, check) -> List[str]:
    """The pools this investigator has: occupation and interest always; archetype for a Pulp hero with an
    archetype; package when an experience package with points is taken."""
    out = ["quick" if getattr(check, "quick", None) is not None else "occupation", "interest"]
    if inv.is_pulp and check.archetype_budget is not None:
        out.append("archetype")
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


def pool_points(conn, inv, pool: str) -> Dict[str, int]:
    """skill key -> the points it has from this pool (only skills holding some)."""
    if pool == "quick":             # the value each skill was given (base + its occupation points)
        occ = catalogue.get(conn, inv.occupation_id) if inv.occupation_id else None
        return values_now(conn, inv, occ) if occ is not None else {}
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
        return [row.key for row in interest_rows(r, check)]
    if pool == "archetype":
        return archetype_skill_keys(r.svc.conn, r.inv)
    return xp.allowed_keys(r.svc.conn, r.inv)


def box_text(r: R, check, pool: str) -> str:
    """The box as it opens: one skill a line with the points it has from this pool, then comment lines."""
    lg = _lg(r.lang)
    names = skill_names(r.svc.conn, lg)
    have = pool_points(r.svc.conn, r.inv, pool)
    keys = box_keys(r, check, pool)
    lines = [f"{names.get(k, k)}: {have.get(k, 0)}" for k in keys if not specs.is_family(k)]
    # A family with neither catalogue members nor a held specialization would disappear entirely.
    if pool in ("archetype", "package"):
        represented = {specs.family_of(k) for k in keys}
        for k in keys:
            if not specs.is_family(k) or k in specs.FIXED_CATEGORY or k in represented:
                continue
            kind = render(f"pts_example_{k}", lg)
            lines.append(render("pts_note_kind", lg, example=specs.spec_name(r.svc.conn, k, kind, lg)))
    if pool == "quick":
        lines.append(render("b15c_note_box", lg, array=quick_skills.method(r.inv).array))
        occ = r.svc.occupation_of(r.inv)
        if occ is not None and quick_skills.low_credit(occ.credit_max, quick_skills.method(r.inv).values):
            lines.append(render("b15c_note_low", lg, lo=occ.credit_min, hi=occ.credit_max))
        return "\n".join(lines)[:BOX_MAX]
    if pool == "interest" and check.quick:
        m = method(r.inv)
        occupied = {row.key for row in check.rows if row.is_occupation_skill}
        examples = ("first_aid", "medicine", "stealth", "handgun", "swim", "climb", "dodge", "throw",
                    "jump", "track", "ride", "navigate", "disguise", "history", "law", "accounting")
        other = [names[k] for k in examples if k in names and k not in occupied][:m.others]
        lines.append(render("tr3_interests", lg, count=m.others, boost=m.boost))
        lines.extend(f"# {name}: {m.boost}" for name in other)
        return "\n".join(lines)[:BOX_MAX]
    lines.append(render("pts_note_kept", lg))
    if pool == "interest":
        lines.append(render("pts_note_any", lg))
    if pool != "occupation":
        lines.append(render("pts_note_named", lg))
    return "\n".join(lines)[:BOX_MAX]


# --- reading a box ----------------------------------------------------------------------------------------------

@dataclass
class Reading:
    entries: Dict[str, object] = field(default_factory=dict)       # skill key -> points, in the box's order
    pending: List[tuple] = field(default_factory=list)              # specializations named here, not defined yet
    unread: List[Tuple[int, str, object]] = field(default_factory=list)   # (line number, its text, why)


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
                return None, None, Msg("spec_base_needed", skill=family)
            pend += (specs.clean_base(given),)
        return key, pend, None
    except ValidationError as e:
        return None, None, e.args[0] if e.args else str(e)


def read_box(conn, inv, text: str) -> Reading:
    """Every line of a box: a skill and a number ("Listen: 40", "Listen 40", "listen=40", "图书馆使用：40"); a
    blank line or one starting with # is skipped. A line that cannot be read is kept with the reason, never
    guessed at."""
    out = Reading()
    first: Dict[str, int] = {}
    for n, raw in enumerate((text or "").splitlines(), 1):
        line = raw.strip()
        if not line or line[0] in "#＃":
            continue
        s = unicodedata.normalize("NFKC", line)
        m = _LINE.fullmatch(s)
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
    return dict(entries)          # archetype, package and quick (the values): one number;          # archetype and package: one number; BOTH: (occupation, interest) already


def _totals(conn, inv):
    """skill key -> what it is at now (base and every pool), None when its base cannot be worked out."""
    bases = skill_bases(conn, inv)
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


def evaluate(svc, inv, pool: str, proposals: dict, pending: Sequence[tuple] = ()) -> Outcome:
    """What saving the proposals in a pool would do, from the service's own preview; nothing is kept (a
    specialization named here is defined only inside this check, then rolled back)."""
    out = Outcome(pool, dict(proposals), tuple(pending))
    conn = svc.conn
    try:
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
    finally:
        conn.rollback()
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


# --- the preview ----------------------------------------------------------------------------------------------------

def _delta_text(lang: str, deltas: Sequence[Tuple[str, int]]) -> str:
    sep = "，" if lang == "zh" else ", "
    return sep.join(f"{d:+d} {render(pool_code('word', p), lang)}" for p, d in deltas)


def change_lines(lang: str, names: Dict[str, str], changes: Sequence[Change]) -> List[str]:
    """"Listen 20 → 60 (+40 occupation)" for each skill that changes."""
    lang = _lg(lang)
    out = []
    for ch in changes:
        total = "?" if ch.old_total is None else ch.old_total
        if ch.given is not None and not ch.deltas:      # a value held without points
            before, after = ch.given
            out.append("• " + (render("fx16d_change_held", lang, skill=names.get(ch.key, ch.key), total=total, value=after)
                               if after else
                               render("fx16d_change_unheld", lang, skill=names.get(ch.key, ch.key), total=total, value=before)))
            continue
        out.append("• " + render("pts_change", lang, skill=names.get(ch.key, ch.key), old=total,
                                 new="?" if ch.new_total is None else ch.new_total, delta=_delta_text(lang, ch.deltas)))
    return out


def balance_lines(lang: str, outcome: Outcome) -> List[str]:
    lang = _lg(lang)
    return [render("pts_balance", lang, pool=render(pool_code("label", p), lang), total=total, before=before,
                   bleft=total - before, after=after, aleft=total - after)
            for p, total, before, after in outcome.balances]


def preview_text(r: R, outcome: Outcome, unread: Sequence[Tuple[int, str, object]], nbl,
                 source: str = "screen") -> Tuple[str, bool]:
    """(the preview's text, whether it can be saved: something changes, and nothing is refused or unread)."""
    if outcome.pool == BOTH:
        pool_name = r.t("pts_label_occupation") + " · " + r.t("pts_label_interest")
    else:
        pool_name = r.t(pool_code("label", outcome.pool))
    parts = [r.t("pts_preview_head", pool=pool_name)]
    lines = change_lines(r.lang, r.names, outcome.changes)
    parts.append("\n".join(lines) if lines else r.t("pts_no_change"))
    if outcome.notes:                   # said here, where the box's help is, not inside the box
        parts.append("\n".join(f"ℹ️ {localize(n, r.lang, nbl)}" for n in outcome.notes))
    if outcome.balances:
        parts.append("\n".join(balance_lines(r.lang, outcome)))
    if outcome.errors:
        parts.append(r.t("pts_refused_head") + "\n"
                     + "\n".join(f"❌ {localize(e, r.lang, nbl)}" for e in outcome.errors))
    if unread:
        parts.append(r.t("pts_unread_head") + "\n" + "\n".join(
            "⚠️ " + r.t("pts_unread_line", n=n, text=text[:80], reason=localize(why, r.lang, nbl))
            for n, text, why in unread))
    ready = bool(outcome.changes) and not outcome.errors and not unread
    if ready:
        parts.append(r.t("pts_ready"))
    elif outcome.errors or unread:
        parts.append(r.t("pts_blocked_command" if source == "command" else "pts_blocked"))
    return "\n\n".join(parts), ready


def _r(ctx: Ctx, svc, inv, pending: Sequence[tuple] = ()) -> R:
    return _with_pending(R(ctx, svc, inv, skill_names(svc.conn, ctx.lang), localized_names(svc.conn)),
                         tuple(pending))


def preview_screen(ctx: Ctx, investigator_id: int, pool: str, *, text: Optional[str] = None,
                   rev: Optional[int] = None, source: str = "screen", reading: Optional[Reading] = None,
                   outcome: Optional[Outcome] = None) -> Tuple[discord.Embed, "PointsPreviewView"]:
    """The preview of a box's text (or of a reading already made: the typed command). rev: the revision the
    box was filled from, sent with the save (None: the one read now)."""
    with creation(ctx) as (inv_svc, svc):
        inv = inv_svc.get(ctx.owner_id, investigator_id, include_archived=False)
        if inv.status != STATUS_DRAFT:
            raise InvalidState(Msg("not_draft"))
        if reading is None:
            reading = read_box(svc.conn, inv, text or "")
        if outcome is None:
            outcome = evaluate(svc, inv, pool, _proposals(pool, reading.entries), reading.pending)
        carry = _carry(svc.conn, list(outcome.proposals), outcome.pending)
        r = _r(ctx, svc, inv, carry)
        _, nbl = _receipt_names(svc.conn, ctx.lang, carry)
        body, ready = preview_text(r, outcome, reading.unread, nbl, source)
        e = _base_embed(r, "allocation", "pts_footer_preview")
        head = balance(r, svc.check_for(inv))
        if head:
            head += "\n\n"
        more = r.t("sp_continued")[:256]
        limits = (4096 - len(head),) + (1024,) * PREVIEW_FIELDS
        room = EMBED_ROOM - len(e) - len(head) - PREVIEW_FIELDS * len(more)
        blocks, left = fit(body.split("\n"), limits, room)
        if left:        # every change, refusal and unread line Save depends on is shown, or Save is off
            ready = False
            body = r.t("pts_too_long") + "\n\n" + body
            blocks, _ = fit(body.split("\n"), limits, room, render("pts_more", r.lang, n="{n}"))
        e.description = (head + blocks[0])[:4096]
        for extra in blocks[1:]:
            e.add_field(name=more, value=extra, inline=False)
        view = PointsPreviewView(ctx, investigator_id, pool, text, outcome, reading, ready, source)
        view.rev = inv.rev if rev is None else rev           # type: ignore[attr-defined]
        view.drawn = ("allocation", {})                       # type: ignore[attr-defined]
        tag(view, "allocation", investigator_id)
        return e, view


class PointsPreviewView(StepView):
    """What a box would save: Save these points (off while anything is refused or unread), Edit again (the
    box with what was typed, not the saved values), Cancel."""

    def __init__(self, ctx: Ctx, investigator_id: int, pool: str, text: Optional[str], outcome: Outcome,
                 reading: Reading, ready: bool, source: str = "screen"):
        super().__init__(ctx, investigator_id, "allocation")
        for item in self.nav_items:                 # one decision on this screen; Cancel goes back
            self.remove_item(item)
        self.pool, self.text, self.outcome, self.reading, self.source = pool, text, outcome, reading, source
        lang = ctx.lang
        self.save_button = discord.ui.Button(label=label("pts_btn_save", lang, 80), emoji="✅", row=0,
                                             style=discord.ButtonStyle.success, disabled=not ready)
        self.save_button.callback = self._save  # type: ignore[assignment]
        self.add_item(self.save_button)
        self.edit_button = None
        if text is not None:
            self.edit_button = discord.ui.Button(label=label("pts_btn_edit", lang, 80), emoji="✏️", row=0,
                                                 style=discord.ButtonStyle.primary)
            self.edit_button.callback = self._edit  # type: ignore[assignment]
            self.add_item(self.edit_button)
        self.cancel_button = discord.ui.Button(label=label("pts_btn_cancel", lang, 80), row=0,
                                               style=discord.ButtonStyle.secondary)
        self.cancel_button.callback = self._cancel  # type: ignore[assignment]
        self.add_item(self.cancel_button)

    async def _edit(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(PointsBoxModal(self, self.pool, self.text))

    async def open_preview(self, interaction: discord.Interaction, pool: str, text: str) -> None:
        await show_preview(self, interaction, pool, text)

    async def _cancel(self, interaction: discord.Interaction) -> None:
        if self.source == "command":
            await interaction.response.edit_message(content=self.t("pts_cancelled"), embed=None, view=None)
            return
        await self.show(interaction, "allocation", content=self.t("pts_cancelled"))

    async def _save(self, interaction: discord.Interaction) -> None:
        try:
            names = receipt_names(self.ctx, self.investigator_id, self.outcome)    # before: a save may remove one
            saved, fresh = save(self.ctx, self.investigator_id, getattr(self, "rev", None), self.outcome)
        except ChoicesChanged as e:                 # the points shown changed: the same text, judged again
            await show_preview(self, interaction, self.pool, self.text, content=replies.error_text(e, self.ctx.lang, self.ctx.db_path),
                               reading=self.reading, rev=None)
            return
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        if not saved:                               # refused now: the same values, judged again
            await show_preview(self, interaction, self.pool, self.text, reading=self.reading, outcome=fresh,
                               rev=None)
            return
        content = receipt(self.ctx, self.investigator_id, self.outcome, names)
        if self.source == "command":
            await interaction.response.edit_message(content=content, embed=None, view=None)
            return
        await self.show(interaction, "allocation", content=content, rev=None)


def receipt_names(ctx: Ctx, investigator_id: int, outcome: Outcome) -> Dict[str, str]:
    """The names a receipt gives the skills of a save, read before it: the save may remove a specialization's
    definition (its last points), and the receipt still names it as it was."""
    with creation(ctx) as (inv_svc, svc):
        inv = inv_svc.get(ctx.owner_id, investigator_id)
        names, _ = _receipt_names(svc.conn, ctx.lang, _carry(svc.conn, list(outcome.proposals), outcome.pending))
        names.update(specs.own_language_names(svc.conn, inv, ctx.lang))
    return names


def receipt(ctx: Ctx, investigator_id: int, outcome: Outcome, names: Dict[str, str]) -> str:
    """After a save: what changed (whole lines, "… N more" when they do not all fit one message), then the
    balance block as it is now."""
    with creation(ctx) as (inv_svc, svc):
        inv = inv_svc.get(ctx.owner_id, investigator_id)
        block = balance(_r(ctx, svc, inv), svc.check_for(inv))
    head = render("pts_saved", ctx.lang)
    room = MESSAGE - len(head) - len(block) - 2
    shown, _ = fit(change_lines(ctx.lang, names, outcome.changes), (room,), room,
                   render("pts_more", ctx.lang, n="{n}"))
    return "\n".join(x for x in (head, *shown, block) if x)[:MESSAGE]


_KEEP = object()


async def show_preview(view, interaction: discord.Interaction, pool: str, text: Optional[str],
                       content: Optional[str] = None, reading: Optional[Reading] = None,
                       outcome: Optional[Outcome] = None, rev: object = _KEEP) -> None:
    """Draw the preview in the message of the screen or form it came from."""
    try:
        embed, preview = preview_screen(view.ctx, view.investigator_id, pool, text=text,
                                        rev=getattr(view, "rev", None) if rev is _KEEP else rev,   # type: ignore[arg-type]
                                        reading=None if text is not None and outcome is None else reading,
                                        outcome=outcome, source=getattr(view, "source", "screen"))
    except CharacterError as e:
        await replies.reply_error(interaction, e, view.ctx.db_path)
        return
    await interaction.response.edit_message(content=content, embed=embed, view=preview)


class PointsBoxModal(announcer.Modal):
    """One large box: a pool's skills one a line, already filled in (or with what was typed last)."""

    def __init__(self, parent, pool: str, text: Optional[str] = None):
        lang = parent.ctx.lang
        with creation(parent.ctx) as (inv_svc, svc):
            inv = inv_svc.get(parent.ctx.owner_id, parent.investigator_id, include_archived=False)
            check = svc.check_for(inv)
            left = pool_left(check, pool)
            if text is None:
                text = box_text(_r(parent.ctx, svc, inv), check, pool)
        super().__init__(title=label(pool_code("title", pool), lang, 45, left="—" if left is None else left),
                         timeout=PANEL_TIMEOUT)
        self.parent, self.pool = parent, pool
        tag_form(self, parent)
        field = "tr3_values" if pool == "quick" else "pts_box_label"
        example = None if pool == "quick" or (pool == "interest" and check.quick) else label("pts_box_ph", _lg(lang), 100)
        self.box = self.add_text(label(field, lang, 45), text[:BOX_MAX], max_length=BOX_MAX, placeholder=example,
                                 style=discord.TextStyle.paragraph)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        self.parent.compare_first()                       # out of date before what was typed is judged
        await self.parent.open_preview(interaction, self.pool, self.box.value or "")

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:  # type: ignore[override]
        await self.parent.on_error(interaction, error, None)


# --- /character allocate ------------------------------------------------------------------------------------------

async def command_preview(interaction: discord.Interaction, ctx: Ctx, investigator_id: int, skill: str,
                          occupation_points: Optional[int], interest_points: Optional[int]) -> None:
    """/character allocate: the same preview, of one skill's occupation and/or interest points."""
    try:
        with creation(ctx) as (inv_svc, svc):
            inv = inv_svc.get(ctx.owner_id, investigator_id, include_archived=False)
            key, pend, why = resolve_name(svc.conn, inv, unicodedata.normalize("NFKC", str(skill)).strip())
        if key is None:
            unknown = why is None or getattr(why, "code", None) == "pts_r_unknown"
            raise ValidationError(Msg("unknown_skill", text=repr(str(skill))) if unknown else why)
        reading = Reading({key: (occupation_points, interest_points)}, [pend] if pend else [])
        embed, view = preview_screen(ctx, investigator_id, BOTH, reading=reading, source="command")
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    await interaction.response.send_message(embed=embed, view=view, ephemeral=True)


# --- the overview -----------------------------------------------------------------------------------------------------

def _t1(r: R, code: str, **kw) -> str:
    """A line repeated for every skill, in one language (English when the player reads both)."""
    return render(code, _lg(r.lang), r.nbl, **kw)


def _row_line(r: R, row, bases, credit) -> str:
    unknown = row.key in bases and bases[row.key] is None
    parts = "".join(_t1(r, "pts_part", n=n, pool=_t1(r, "pts_word_" + p))
                    for n, p in ((row.occupation_points, "occupation"), (row.interest_points, "interest"),
                                 (row.archetype_points, "archetype"), (row.package_points, "package")) if n)
    text = _t1(r, "pts_line", skill=r.names.get(row.key, row.key), total="?" if unknown else row.total,
               base="?" if unknown else row.base, parts=parts)
    if row.key == "credit_rating" and credit:
        text += _t1(r, "pts_credit", lo=credit[0], hi=credit[1])
    return text


def overview_lines(r: R, check, occ, full: bool) -> List[str]:
    """Occupation skills (total, base and the points from each pool), then the other skills with interest
    points, then any other skill holding points; with Show all on, every other skill at its value."""
    bases = skill_bases(r.svc.conn, r.inv)
    credit = (occ.credit_min, occ.credit_max) if occ is not None else None
    occ_rows = occupation_rows(check)
    int_rows = [row for row in interest_rows(r, check) if not row.is_occupation_skill]
    shown = {row.key for row in occ_rows + int_rows}
    others = sorted((row for row in check.rows if row.key not in shown and not specs.is_family(row.key)
                     and (row.occupation_points or row.archetype_points or row.package_points)),
                    key=lambda row: r.names.get(row.key, row.key))
    lines = [r.t("pts_head_occ")] + [_row_line(r, row, bases, credit) for row in occ_rows]
    if int_rows:
        lines += [r.t("pts_head_int")] + [_row_line(r, row, bases, credit) for row in int_rows]
    if others:
        lines += [r.t("pts_head_other")] + [_row_line(r, row, bases, credit) for row in others]
    if full:
        listed = shown | {row.key for row in others}
        rest = [k for k in dict.fromkeys(modern.offered(r.svc.conn, r.inv, all_skill_keys(r.svc.conn, r.inv.ruleset))
                                         + specs.held(r.svc.conn, r.inv.id))
                if k not in listed]
        rest.sort(key=lambda k: r.names.get(k, k))
        lines.append(r.t("pts_head_rest"))
        for k in rest:
            base = bases.get(k)
            value = r.inv.skills.get(k, base)
            lines.append(_t1(r, "pts_line", skill=r.names.get(k, k), total="?" if value is None else value,
                             base="?" if base is None else base, parts=""))
    return lines


def _pack(lines: Sequence[str], limits: Sequence[int], total: int, more: str) -> List[str]:
    """Lines in order into blocks within limits (one block each) and total together; what does not fit is
    counted at the end ("… N more"), never dropped silently."""
    return fit(lines, limits, total, more)[0] or ["—"]


def overview(r: R, check) -> Tuple[discord.Embed, "AllocationStepView"]:
    """The Skill points overview: the balance block, the skills that matter with where their points came from,
    and one box per pool."""
    e = _base_embed(r, "allocation", "pts_footer_overview")
    pulp = r.inv.is_pulp
    occ = r.svc.occupation_of(r.inv)
    cap = r.svc.creation_cap(r.inv)     # the campaign's cap in force says itself (7e: within 99)
    common = (r.t("ha_alloc_how_common_cap", cap=cap.value, campaign=cap.campaign)
              if cap is not None and (pulp or cap.value < 99)
              else r.t("alloc_how_common_pulp" if pulp else "alloc_how_common"))
    e.add_field(name=r.t("alloc_how_field")[:256], value=(r.t("pts_how") + "\n" + common)[:1024], inline=False)
    if getattr(check, "quick", None) is not None:      # the quick-fire skill step
        m = quick_skills.method(r.inv)      # the draft's book's numbers
        how = [r.t("b15c_how_text", array=m.array, **m.params())]
        if m.archetype:
            how.append(r.t("b16p2_qf_archetype"))
        modern = [k for k in check.quick.left_out if k not in check.quick.high_bases]
        if modern:
            how.append(r.t("fx16d_quick_modern", skills=", ".join(r.names.get(k, k) for k in modern), n=len(modern)))
        how += [r.t("fx17a3_high", skill=r.names.get(row.key, row.key), base=row.base)
                for row in check.rows if row.key in check.quick.high_bases]
        how += [localize(w, r.lang, r.nbl) for w in check.warnings if getattr(w, "code", None) == "fx17a3_move"]
        e.add_field(name=r.t("b15c_how_field")[:256], inline=False, value="\n".join(how)[:1024])
    switch = getattr(check, "quick", None) is None and _qs.array(r.inv)    # points held keep the budgets
    if switch:
        e.add_field(name=r.t("fx15c_switch_field")[:256], inline=False, value=r.t("fx15c_switch_text", **_qs.method(r.inv).params())[:1024])
    alts = alternative_stats(occ) if getattr(check, "quick", None) is None else ()    # no formula to choose
    stat_options = []
    if alts:
        suggested = suggested_stat(occ, r.inv.characteristics)
        chosen = r.inv.skill_point_stat if r.inv.skill_point_stat in alts else None
        mult = next(t["mult"] for t in occ.skill_points if len(t["stats"]) > 1)
        for s in alts:
            v = r.inv.characteristics.get(s)
            text = r.t("stat_option", stat=s, mult=mult, value=v * mult if v is not None else "?")
            if s == suggested:
                text += render("stat_suggested", r.lang if r.lang != "both" else "en")
            stat_options.append((s, text, s == (chosen or suggested)))
        e.add_field(name=r.t("formula_field")[:256], value=(
            r.t("formula_choose", formula=occ.formula_text())
            + (r.t("formula_chosen", stat=chosen) if chosen else r.t("formula_suggested", stat=suggested)))[:1024],
            inline=False)
    budgets = balance(r, check)
    full = show_all_skills(r.ctx)
    more = r.t("sp_continued")[:256]
    blocks = _pack(overview_lines(r, check, occ, full), (4096 - len(budgets) - 2,) + (1024,) * PANEL_FIELDS,
                   EMBED_ROOM - len(e) - len(budgets) - 2 - PANEL_FIELDS * len(more),
                   render("pts_more", r.lang, n="{n}"))
    e.description = (budgets + "\n\n" + blocks[0])[:4096]
    for n, extra in enumerate(blocks[1:]):
        e.insert_field_at(n, name=more, value=extra, inline=False)
    editable = occupation_rows(check) + [row for row in interest_rows(r, check) if not row.is_occupation_skill]
    unknown = {k for k, v in skill_bases(r.svc.conn, r.inv).items() if v is None}
    pools = pools_for(r.inv, check)
    spent = pulp and check.archetype_remaining == 0 and all(pool_left(check, pool) == 0 for pool in pools)
    if check.quick and check.quick.spare and check.quick.extra != check.quick.spare:
        spent = False
    return e, AllocationStepView(
        r.ctx, r.inv.id, r.names, {row.key: (row.base, row.occupation_points, row.interest_points) for row in check.rows},
        pools, stat_options, [(row.key, row.is_occupation_skill) for row in editable][:25],
        pulp=pulp, archetype_points={row.key: row.archetype_points for row in check.rows},
        package_points={row.key: row.package_points for row in check.rows}, show_all=full, unknown=unknown,
        switch=switch, spent=spent)


class AllocationStepView(StepView):
    """The Skill points overview. Row 0: one Type ... points box per pool. Row 1: the interest skills, any other
    skill, Show all, archetype points (Pulp), the experience package. Row 2: the formula's characteristic when
    it offers a choice. Row 3: one skill's form (set mode). Pulp Review fits on row 0 or 1."""

    def __init__(self, ctx: Ctx, investigator_id: int, names: dict, values: dict, pools: Sequence[str],
                 stat_options: Optional[list] = None, editable: Optional[List[Tuple[str, bool]]] = None,
                 pulp: bool = False, archetype_points: Optional[dict] = None,
                 package_points: Optional[dict] = None, show_all: bool = False, unknown=(), switch: bool = False,
                 spent: bool = False):
        super().__init__(ctx, investigator_id, "allocation")
        lang = ctx.lang
        self.names, self.values, self.mode, self.pools = names, values, MODE_SET, tuple(pools)
        self.unknown = set(unknown)             # skills whose base cannot be worked out: value shown as ?
        self.show_all = show_all
        self.archetype_points = dict(archetype_points or {}) if pulp else {}
        self.package_points = dict(package_points or {})
        self.occupation_keys = {k for k, occ in (editable or []) if occ}
        self.box_buttons: Dict[str, discord.ui.Button] = {}
        for pool in self.pools:
            b = discord.ui.Button(label=label(pool_code("btn", pool), lang, 80), emoji="📝", row=0,
                                  style=discord.ButtonStyle.primary if not spent and pool in ("occupation", "quick")
                                  else discord.ButtonStyle.secondary)
            b.callback = self._open(pool)  # type: ignore[assignment]
            self.box_buttons[pool] = b
            self.add_item(b)
        if switch:                          # the quick-fire step, by the player's press only
            sw = discord.ui.Button(label=label("fx15c_btn_switch", lang, 80), emoji="⚡", row=0,
                                   style=discord.ButtonStyle.danger)
            sw.callback = self._switch_quick  # type: ignore[assignment]
            self.switch_button = sw
            self.add_item(sw)
        for code, emoji, cb in (("btn_interest_skills", "🎯", self._interest), ("btn_other_skill", "➕", self._other)):
            b = discord.ui.Button(label=label(code, lang, 80), emoji=emoji, row=1, style=discord.ButtonStyle.secondary)
            b.callback = cb  # type: ignore[assignment]
            self.add_item(b)
        self.all_button = discord.ui.Button(label=label("sp_show_fewer" if show_all else "sp_show_all", lang, 80),
                                            emoji="📋", row=1, style=discord.ButtonStyle.secondary)
        self.all_button.callback = self._toggle_all  # type: ignore[assignment]
        self.add_item(self.all_button)
        if pulp:
            arch = discord.ui.Button(label=label("pc_btn_arch_points", lang, 80), emoji="🦸", row=1,
                                     style=discord.ButtonStyle.secondary)
            arch.callback = self._archetype_points  # type: ignore[assignment]
            self.add_item(arch)
        package = discord.ui.Button(label=label("xp_btn", lang, 80), emoji="🎖️", row=1,
                                    style=discord.ButtonStyle.secondary)
        package.callback = self._package  # type: ignore[assignment]
        # Four boxes and the quick-fire switch fill row 0. Keep every box and the formula
        # select (up to seven choices). The package screen can join the other steps in the menu.
        full = pulp and switch and len(self.pools) == 4
        if full:
            self.extra_nav = package
        else:
            self.add_item(package)
        if pulp:
            review = discord.ui.Button(label=label("nav_review", lang, 80), emoji="▶️", row=1 if full else 0,
                                       style=discord.ButtonStyle.primary if spent else discord.ButtonStyle.secondary)
            review.callback = self._goto("review")  # type: ignore[assignment]
            self.add_item(review)
        if stat_options:
            sel = discord.ui.Select(placeholder=label("stat_placeholder", lang, 150), row=2, options=[
                discord.SelectOption(label=text[:100], value=stat, default=default)
                for stat, text, default in stat_options])
            sel.callback = self._on_stat  # type: ignore[assignment]
            self.stat_select = sel
            self.add_item(sel)
        if editable:
            opts = []
            for key, _ in editable:
                base, o, i = values.get(key, (0, 0, 0))
                a = self.archetype_points.get(key, 0)
                p = self.package_points.get(key, 0)
                total = "?" if key in self.unknown else (base or 0) + o + i + a + p
                code = ("edit_one_desc_pulp" if pulp else "edit_one_desc") + ("_xp" if p else "")
                text = label(code, lang, 100, occ=o, interest=i, arch=a, pkg=p, total=total)
                opts.append(discord.SelectOption(label=names.get(key, key)[:100], value=key, description=text))
            self.edit_select = discord.ui.Select(placeholder=label("edit_one_ph", lang, 150), row=3, options=opts)
            self.edit_select.callback = self._on_edit_one  # type: ignore[assignment]
            self.add_item(self.edit_select)

    def _open(self, pool: str):
        async def cb(interaction: discord.Interaction) -> None:
            await interaction.response.send_modal(PointsBoxModal(self, pool))
        return cb

    async def open_preview(self, interaction: discord.Interaction, pool: str, text: str) -> None:
        await show_preview(self, interaction, pool, text)

    async def _interest(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", mode=MODE_SET, screen="interest")

    async def _other(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", mode=MODE_SET, picking=True)

    async def _archetype_points(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", mode=MODE_SET, screen="archetype")

    async def _package(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "allocation", mode=MODE_SET, screen="package")

    async def _toggle_all(self, interaction: discord.Interaction) -> None:
        set_show_all_skills(self.ctx, not self.show_all)
        await self.show(interaction, "allocation")

    async def _switch_quick(self, interaction: discord.Interaction) -> None:
        try:
            with creation(self.ctx) as (_, svc):
                svc.switch_to_quick(self.ctx.owner_id, self.investigator_id, expect_rev=self.rev)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        await self.show(interaction, "allocation", content=self.t("fx15c_switched"))

    async def _on_stat(self, interaction: discord.Interaction) -> None:
        await self.choose_stat(interaction, self.stat_select.values[0])

    async def choose_stat(self, interaction: discord.Interaction, stat: str) -> None:
        try:
            with creation(self.ctx) as (_, svc):
                svc.set_formula_stat(self.ctx.owner_id, self.investigator_id, stat, expect_rev=self.rev)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        await self.show(interaction, "allocation", content=self.t("stat_set", stat=stat))

    def extra(self, key: str) -> int:
        """Points on a skill besides occupation and interest: archetype (Pulp) and experience package."""
        return self.archetype_points.get(key, 0) + self.package_points.get(key, 0)

    async def _on_edit_one(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.creation.point_forms import SkillEditModal
        key = self.edit_select.values[0]
        await interaction.response.send_modal(SkillEditModal(self, key, key in self.occupation_keys))

    async def submit_batch(self, interaction: discord.Interaction, proposals: dict, parse_errors: list) -> None:
        await submit_batch(self, interaction, proposals, parse_errors, 0, MODE_SET)


__all__ = ["AllocationStepView", "PointsBoxModal", "PointsPreviewView", "box_text", "command_preview", "evaluate",
           "overview", "pools_for", "read_box", "resolve_name"]
