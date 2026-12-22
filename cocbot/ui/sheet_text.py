"""Discord-independent text layout for investigator sheets and lists.

Kept free of ``discord`` imports so it can be unit-tested anywhere; the
embed builders in ``sheet_embed`` only wrap these strings.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Mapping, Optional, Sequence, Tuple

from cocbot.characters.models import STATUS_ARCHIVED, STATUS_DRAFT, Investigator
from cocbot.mechanics.derived import CHARACTERISTICS
from cocbot.i18n import render

# "Ready" means the basic sheet is filled in (characteristics + Luck), not that
# full CoC 7e creation (occupation, skill points, age) was checked.
STATUS_BADGE = {STATUS_DRAFT: "📝 Draft", "ready": "✅ Basic sheet complete", STATUS_ARCHIVED: "🗄️ Archived"}


def status_badge(inv: Investigator) -> str:
    if inv.status == "ready" and inv.creation_validated:
        return "✅ Created (occupation rules checked)"
    if inv.status == STATUS_DRAFT and inv.occupation_id:
        return "📝 Draft · creation in progress"
    return STATUS_BADGE.get(inv.status, inv.status)


def _v(x: Optional[object]) -> str:
    return "—" if x is None else str(x)


@dataclass(frozen=True)
class SheetText:
    title: str
    description: str
    fields: List[Tuple[str, str, bool]]  # (name, value, inline)
    footer: str


def characteristic_line(inv: Investigator) -> str:
    """`STR 50 (25/10)` style entries showing full/half/fifth values."""
    parts = []
    for k in CHARACTERISTICS:
        v = inv.characteristics.get(k)
        parts.append(f"**{k}** {_v(v)}" + (f" ({v // 2}/{v // 5})" if v is not None else ""))
    return "\n".join(" · ".join(parts[i:i + 4]) for i in range(0, len(parts), 4))


def hp_rule_text(inv: Investigator, lang: str = "en") -> str:
    """A Pulp hero's hit point rule with its arithmetic (docs/PULP.md 1.7, 1.19); the result is the
    model's own derived maximum, the template only names the rule."""
    d = inv.derived()
    con, siz = inv.characteristics.get("CON"), inv.characteristics.get("SIZ")
    low = bool(inv.low_pulp_hp)
    if con is None or siz is None or d.hp_max is None:
        return render("pc_hp_unknown_low" if low else "pc_hp_unknown_double", lang)
    return render("pc_hp_low" if low else "pc_hp_double", lang, con=con, siz=siz, hp=d.hp_max)


def _talent_lines(inv: Investigator, lang: str) -> List[str]:
    """One line per talent: name and own-words summary; insane talents marked (docs/PULP.md 1.8, 3.3)."""
    from cocbot.pulp import data as pulp_data
    from cocbot.pulp.rules import insane_talents
    insane = insane_talents()
    from cocbot.pulp.rules import talent_parts
    from cocbot.ui.talent_text import tag_mark
    lang = "en" if lang == "both" else lang      # names and summaries are English data: no doubled lines
    lines = []
    for key in inv.talents:
        # which tags the talent's parts carry, the bot's and the player's
        parts = talent_parts(key)
        modes = {p.mode for p in parts}
        marks = "".join(tag_mark(m) for m in ("auto", "manual") if m in modes)
        marks = f" {marks}" if marks else ""
        if key == "rapid_fire":
            marks = " " + render("sfb_rapid", lang)
        elif any(p.declare or p.apply for p in parts):
            marks += " " + render("tr3_declare", lang, talent=key)
        t = pulp_data.talent(key)
        if t is not None:       # with its choice ("Psychic Power: Telekinesis"), or that it is not made yet
            from cocbot.ui.talent_text import choice_missing, talent_display
            lines.append(render("pc_sheet_tal_line", lang, name=talent_display(key),
                                marks=marks + choice_missing(key, lang), summary=t.summary))
        elif key in insane:
            lines.append(render("pc_sheet_insane", lang, name=insane[key].name, marks=marks,
                                summary=insane[key].summary))
        else:
            lines.append(key)
    return lines


def _pulp_parts(inv: Investigator, lang: str) -> Tuple[str, Tuple[str, str, bool], str]:
    """(description line, talents field, footer) for a Pulp hero."""
    from cocbot.pulp import data as pulp_data
    arch = pulp_data.archetype(inv.archetype_key) if inv.archetype_key else None
    if arch is not None and inv.core_characteristic:
        hero = render("pc_sheet_hero", lang, arch=arch.name, core=inv.core_characteristic)
    else:
        hero = render("pc_sheet_hero_no_arch", lang)
    lines = _talent_lines(inv, lang)
    value = (_lines_within([render("tr3_talent_key", lang), *lines], 1000) if lines
             else render("pc_sheet_talents_none", lang))
    field = (render("pc_sheet_talents", lang, n=len(lines)), value, False)
    return hero, field, render("pc_sheet_footer", lang, id=inv.id)


def _lines_within(lines: Sequence[str], limit: int) -> str:
    out: List[str] = []
    size = 0
    for i, line in enumerate(lines):
        if size + len(line) + 1 > limit:
            out.append(f"… +{len(lines) - i}")
            break
        out.append(line)
        size += len(line) + 1
    return "\n".join(out)


def build_sheet_text(
    inv: Investigator,
    skill_names: Mapping[str, str],
    active_here: bool = False,
    lang: str = "en",
    occupation: Optional[str] = None,
) -> SheetText:
    """Sheet layout. lang is used for the Pulp parts only; a standard 7e sheet is unchanged. occupation: the
    occupation as shown (cocbot.ui.creation_text.occupation_title), else the Bio text."""
    d = inv.derived()
    belief = ""
    if inv.status != STATUS_DRAFT and (not inv.believer or inv.skills.get("cthulhu_mythos")):
        belief = "\n" + render("tr3_believer" if inv.believer else "tr3_nonbeliever", lang)
    bio_bits = [b for b in (
        occupation or inv.occupation,
        f"age {inv.age}" if inv.age is not None else None,
        inv.pronouns,
        f"from {inv.birthplace}" if inv.birthplace else None,
        f"lives in {inv.residence}" if inv.residence else None,
    ) if b]
    desc = [status_badge(inv) + ("  ·  ⭐ Active here" if active_here else "")]
    if bio_bits:
        desc.append(" · ".join(bio_bits))
    pulp = _pulp_parts(inv, lang) if inv.is_pulp else None
    if pulp:
        desc.append(pulp[0])

    fields: List[Tuple[str, str, bool]] = [
        ("Characteristics", characteristic_line(inv), False),
        (
            "Status",
            f"**HP** {_v(inv.hp)}/{_v(d.hp_max)} · **MP** {_v(inv.mp)}/{_v(d.mp_max)} · "
            f"**SAN** {_v(inv.san)}/{d.san_max} · **Luck** {_v(inv.luck)}" + _luck_started(inv, lang)
            + belief + ("\n" + _pulp_hp_line(inv, lang) if pulp else ""),
            False,
        ),
        (
            "Derived",
            f"**DB** {_v(d.damage_bonus)} · **Build** {_v(d.build)} · **MOV** {_v(d.mov)} · "
            f"**Dodge** {_v(inv.skills.get('dodge', d.dodge_base))}",
            False,
        ),
    ]
    if inv.skills:
        items = sorted(inv.skills.items(), key=lambda kv: skill_names.get(kv[0], kv[0]).lower())
        lines = [f"{skill_names.get(k, k)} **{v}**" for k, v in items]
        parts = _chunks(lines, 1000)        # every skill reachable: the rest in continuation fields
        fields.append((f"Trained skills ({len(lines)})", parts[0], False))
        if len(parts) > 1:
            fields.extend((render("sheet_skills_more", lang), more, False) for more in parts[1:])
    else:
        fields.append(("Trained skills", "None yet — skills use base values. Add with `/character skill`.", False))

    if pulp:
        fields.append(pulp[1])
    if inv.missing_characteristics and not inv.is_archived:
        fields.append(("To finish the basic sheet", "Missing: " + ", ".join(inv.missing_characteristics), False))
    if inv.notes:
        fields.append(("Notes", inv.notes[:1000], False))

    return SheetText(
        title=inv.name,
        description="\n".join(desc),
        fields=fields,
        footer=pulp[2] if pulp else f"Investigator #{inv.id} · CoC 7e",
    )


def _luck_started(inv: Investigator, lang: str) -> str:
    """" (started at 60)" after Luck, only when starting Luck is known and differs from it."""
    start = inv.starting_luck
    if start is None or inv.luck is None or start == inv.luck:
        return ""
    return " " + render("lp2_luck_started", lang, n=start)


def _pulp_hp_line(inv: Investigator, lang: str) -> str:
    return render("pc_sheet_hp_rule", lang, rule=hp_rule_text(inv, lang))


def _chunks(lines: Sequence[str], limit: int, most: int = 4) -> List[str]:
    """``lines`` joined into fields of at most ``limit`` characters each, at most ``most`` of them (the last one
    ends with "+N more" only past that)."""
    out: List[str] = []
    rest = list(lines)
    while rest:
        if len(out) == most - 1:
            out.append(_chunk(rest, limit))
            break
        part, size = [], 0
        for line in rest:
            if part and size + len(line) + 3 > limit:
                break
            part.append(line)
            size += len(line) + 3
        out.append(" · ".join(part))
        rest = rest[len(part):]
    return out or [""]


def _chunk(lines: Sequence[str], limit: int) -> str:
    out, size = [], 0
    for i, line in enumerate(lines):
        if size + len(line) + 3 > limit:
            out.append(f"… +{len(lines) - i} more")
            break
        out.append(line)
        size += len(line) + 3
    return " · ".join(out)


# Discord embed limits: description 4096 chars, footer 2048. Pages stay far below.
EMBED_DESCRIPTION_LIMIT = 4096
LIST_PAGE_SIZE = 10
_OCCUPATION_MAX = 40


@dataclass(frozen=True)
class ListPage:
    description: str
    footer: str
    page: int        # 0-based, clamped
    pages: int


def _list_line(inv: Investigator, active_id: Optional[int]) -> str:
    star = "⭐ " if inv.id == active_id else ""
    occ = ""
    if inv.occupation:
        o = inv.occupation
        occ = " — " + (o if len(o) <= _OCCUPATION_MAX else o[: _OCCUPATION_MAX - 1] + "…")
    return f"{star}**{inv.name}**{occ}  `#{inv.id}` · {status_badge(inv)}"


def selection_summary(server: Optional[Investigator], default: Optional[Investigator], in_guild: bool,
                      *, campaign_lang: Optional[str] = None) -> str:
    """Explain which investigator /check uses here and why.

    A server-specific selection overrides the default; the default (set with
    ``everywhere:True``) applies wherever there is no server selection.
    """
    if campaign_lang:  # A campaign hero already has the star. Label the selections by scope.
        lines = []
        if server:
            lines.append(render("sheet_selected_server", campaign_lang, name=server.name))
        if default and (not server or default.id != server.id):
            lines.append(render("sheet_selected_default", campaign_lang, name=default.name))
        return "\n".join(lines)
    if not in_guild:
        return f"**Default (everywhere):** {default.name if default else 'none — use `/character select`'}"
    if server is not None:
        lines = [f"**Active here:** {server.name} — chosen for this server (overrides your default)"]
        if default is not None and default.id != server.id:
            lines.append(f"Default elsewhere: {default.name} · `/character unselect` to use it here")
        return "\n".join(lines)
    if default is not None:
        return f"**Active here:** {default.name} — your default (no server-specific choice)"
    return "**Active here:** none — use `/character select`"


def build_list_page(
    invs: Sequence[Investigator],
    active_id: Optional[int],
    page: int = 0,
    summary: str = "",
    page_size: int = LIST_PAGE_SIZE,
) -> ListPage:
    """One bounded page of the collection, always within Discord's embed limits."""
    pages = max(1, -(-len(invs) // page_size))
    page = min(max(0, page), pages - 1)
    chunk = invs[page * page_size:(page + 1) * page_size]
    body = "\n".join(_list_line(i, active_id) for i in chunk) if invs else \
        "You have no investigators yet. Create one with `/character create`."
    description = f"{summary}\n\n{body}" if summary else body
    if len(description) > EMBED_DESCRIPTION_LIMIT:  # defensive; unreachable with page_size 10
        description = description[: EMBED_DESCRIPTION_LIMIT - 1] + "…"
    footer = f"Page {page + 1}/{pages} · {len(invs)} investigator(s)" if invs else ""
    return ListPage(description=description, footer=footer, page=page, pages=pages)


def build_list_text(invs: Sequence[Investigator], active_id: Optional[int]) -> str:
    """First page only (kept for callers that do not paginate)."""
    return build_list_page(invs, active_id).description
