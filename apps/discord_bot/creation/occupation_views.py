"""The Occupation step of creation: find an occupation (suggestions for a Pulp hero's archetype, a search, letter
ranges, a custom one), look at its card, then take it. Nothing is written before "Take". The rules and every write
stay in ``cocbot.occupations.service``; ``creation_views.render_step`` routes the "occupation" step here.

State of the step (render_step's keyword arguments): ``way`` the list shown ("suggested", "search", "browse" or
None), ``query`` the search, ``browse`` a letter range's label, ``page`` of a long list, ``card`` the occupation
looked at (an id or a name, as /character occupation gives it), ``pending`` a custom occupation not made yet as
("homebrew", name, credit range, formula), what its form held (CreationService.create_homebrew).
"""
from __future__ import annotations

from engine.storage.one_tx import one_tx
from engine.discord.screen_tags import tag_form

from typing import Dict, List, Optional, Sequence, Tuple

from engine.discord import announcer, pick_layout, picker, replies, sheets
from engine.table import contracts
from engine.table.contracts import Viewing
from engine.text import limits
import discord

from apps.discord_bot.creation.creation_views import (
    StepContext, StepView, base_embed, creation,
)
from apps.discord_bot.posts.panels import Ctx, PANEL_TIMEOUT
from cocbot.characters.collection import check_current
from engine.errors import CharacterError, InvalidState, NotFound, ValidationError
from cocbot.catalogue import CATALOG
from engine.text.i18n import Msg, label, render
from cocbot.occupations import catalogue
from cocbot.occupations.catalogue import Occupation, SlotDef, occupation_name
from cocbot.occupations.rules import alternative_stats, named_slot, occupation_budget, weapon_families
from cocbot.occupations.choices import load_picks, load_points, creation_bases
from apps.discord_bot.creation.creation_display import EMBED_ROOM, balance, once
from cocbot.ui.creation_text import occupation_detail, occupation_label, slot_extras, slot_text
from cocbot.pulp import data as pulp_data, quick_skills
from cocbot.characters.sheet_values import money_for, skill_values

MENU = limits.OPTIONS
WHOLE_PAGE = MENU * (2 * limits.OPTION_TEXT + 4)      # more than any page's rows: a label and a line each
WORDS = {"en": ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"),
         "zh": ("零", "一", "两", "三", "四", "五", "六", "七", "八", "九", "十")}


def _names(occ: Occupation) -> Dict[str, str]:
    """An occupation's name in each language, for a line said in both (its name not said twice)."""
    return {lang: occupation_name(occ, lang) for lang in ("en", "zh")}


def _count(n: int) -> Dict[str, str]:
    """A small number in words, per language (a render parameter that differs by language)."""
    return {lang: (w[n] if 0 <= n < len(w) else str(n)) for lang, w in WORDS.items()}


# --- the lists --------------------------------------------------------------------------------

def _all(r: StepContext) -> List[Occupation]:
    return catalogue.search(r.svc.conn, r.ctx.owner_id, "", 1000, ruleset=r.inv.ruleset)


# an archetype's suggestion printed under another name than the Pulp entry's (Steadfast and
# Swashbuckler suggest "Private Detective", Pulp Cthulhu p. 22; the entry is Private Investigator, p. 32; ours)
SUGGESTED_AS = {"private detective": "private investigator"}


def suggested(r: StepContext) -> Tuple[Optional[str], List[Occupation], List[str]]:
    """A Pulp hero's archetype name, the catalogue entries its suggested occupations name, and the names that match
    no entry. A name matches the entry of that name, else the entries whose name starts with it followed by "," or
    "/" ("Gangster" names "Gangster, Boss" and "Gangster, Underling"); where the Pulp list and the standard list
    both have the name, the first in the catalogue's order for the hero (the Pulp one) is taken."""
    if not (r.inv.is_pulp and r.inv.archetype_key):
        return None, [], []
    arch = pulp_data.archetype(r.inv.archetype_key)
    if arch is None or not arch.suggested_occupations:
        return (arch.name if arch else None), [], []
    occs = _all(r)
    out: List[Occupation] = []
    seen_names, missing = set(), []
    for wanted in arch.suggested_occupations:
        w = wanted.strip().lower()
        w = SUGGESTED_AS.get(w, w)
        hits = [o for o in occs if o.name_en.lower() == w] or \
            [o for o in occs if o.name_en.lower().startswith((w + ",", w + "/"))]
        if not hits:
            missing.append(wanted)
        for o in hits:
            if o.name_en.lower() not in seen_names:
                seen_names.add(o.name_en.lower())
                out.append(o)
    return arch.name, out, missing


def _initial(o: Occupation) -> str:
    c = (o.name_en or "#")[:1].upper()
    return c if "A" <= c <= "Z" else "#"


def _prefix(o: Occupation) -> str:
    n = o.name_en or "#"
    return n[:1].upper() + n[1:2].lower()


def _pack(buckets: Sequence[Tuple[str, List[Occupation]]], split) -> List[Tuple[str, List[Occupation]]]:
    """Consecutive buckets merged while they fit one menu; a bucket too big for one is split by ``split``."""
    out: List[Tuple[str, List[Occupation]]] = []
    first = last = None
    cur: List[Occupation] = []

    def flush():
        if cur:
            out.append((first if first == last else f"{first}–{last}", list(cur)))
    for key, items in buckets:
        if len(items) > MENU:
            flush()
            cur, first = [], None
            out.extend(split(key, items))
            continue
        if cur and len(cur) + len(items) > MENU:
            flush()
            cur, first = [], None
        if not cur:
            first = key
        cur.extend(items)
        last = key
    flush()
    return out


def _buckets(items: Sequence[Occupation], key) -> List[Tuple[str, List[Occupation]]]:
    out: Dict[str, List[Occupation]] = {}
    for o in items:
        out.setdefault(key(o), []).append(o)
    return sorted(out.items(), key=lambda kv: (kv[0] == "#", kv[0]))


def letter_ranges(occs: Sequence[Occupation]) -> List[Tuple[str, List[Occupation]]]:
    """The catalogue cut into letter ranges ("A", "B–C", ...) of at most 25 entries each, worked out from the entries
    themselves: whole first letters merged while they fit, a first letter with more than 25 cut by its first two
    letters ("Pa–Pl"), and a two-letter group still too big into pages of 25."""
    ordered = sorted(occs, key=lambda o: (o.name_en.lower(), o.era != "pulp"))

    def chunks(key, items):
        return [(f"{key} {n + 1}", list(page)) for n, page in enumerate(limits.pages(items, MENU))]

    def by_two(key, items):
        return _pack(_buckets(items, _prefix), chunks)
    return _pack(_buckets(ordered, _initial), by_two)


# --- the card ---------------------------------------------------------------------------------

def _homebrew_occupation(pending: tuple) -> Occupation:
    """A custom occupation not made yet, as its card shows it (what create_homebrew would make)."""
    _, name, credit, formula = pending
    lo, hi = (int(p) for p in str(credit).split("-"))
    return Occupation(
        id=0, key="", source="homebrew", owner_user_id=None, name_en=name, name_zh=None, era=None,
        rulebook_variant=False, credit_min=lo, credit_max=hi,
        skill_points=catalogue.parse_formula_choice(formula),
        slots=(SlotDef("any", catalogue.HOMEBREW_SKILL_COUNT, ()),), keeper_note_zh=None, verified=False,
        issues=(), retired=False)


def quick_fire(r: StepContext) -> bool:
    return quick_skills.applies(r.inv, r.svc.conn)


def points_text(r: StepContext, occ: Occupation) -> str:
    if quick_fire(r):                   # no occupation points, the quick-fire values
        m = quick_skills.method(r.inv)
        return r.t("b15c_ou_points", array=m.array, **m.params())
    chars = r.inv.characteristics
    formula = occ.formula_text()
    alts = alternative_stats(occ)
    if not alts:
        b = occupation_budget(occ, chars)
        if b.total is None:
            return r.t("ou_points_missing", formula=formula, stats=", ".join(b.missing))
        return once("ou_points", r.lang, total=b.total, formula=formula)       # figures only: said once
    lines = [r.t("ou_points_choice", formula=formula)]
    for stat in alts:
        b = occupation_budget(occ, chars, stat)
        lines.append(r.t("ou_points_missing_one", stat=stat, stats=", ".join(b.missing)) if b.total is None
                     else r.t("ou_points_one", stat=stat, total=b.total))
    return "\n".join(lines)


def credit_text(r: StepContext, occ: Occupation) -> str:
    lines = []
    for cr in dict.fromkeys((occ.credit_min, occ.credit_max)):
        m = money_for(cr)
        lines.append(r.t("ou_money", cr=cr, spending=m.spending, cash=m.cash,
                         assets=m.assets if m.assets else r.t("ou_no_assets")))
    return "\n".join(lines)


def fixed_text(r: StepContext, occ: Occupation, credit: bool = True) -> str:
    """Its fixed skills with the value each has now (the name already in both languages: each line said once);
    Credit Rating too unless the balance block above shows it (credit False)."""
    keys = [s.options[0] for s in occ.slots if s.kind == "fixed" and not named_slot(s)]
    keys = list(dict.fromkeys(keys + ["credit_rating"]))
    if not credit:
        keys = [k for k in keys if k != "credit_rating"]
    values = skill_values(r.svc.conn, r.inv, keys)
    return limits.fit("\n".join(once("ou_skill_now", r.lang, skill=r.names.get(k, k), value=values.get(k, 0))
                           for k in keys) or "—", limits.FIELD_VALUE)


def choice_line(r: StepContext, slot: SlotDef) -> str:
    """The slot's line on the occupation card; with what Choices and Review say after it (the
    specialization the occupation names, the Occultist's Mythos option, the data's note for the Keeper)."""
    return r.t("cs_p_card_slot", line=_choice_base(r, slot),
               extra={lang: slot_extras(slot, lang) for lang in ("en", "zh")})


def _choice_base(r: StepContext, slot: SlotDef) -> Dict[str, str]:
    if weapon_families(slot):
        return {lang: slot_text(slot, r.nbl[lang], lang) for lang in ("en", "zh")}
    if named_slot(slot):
        k = slot.options[0]
        return each_lang("survival_slot" if k == "survival" else "ou_choice_named", r, skill={lang: r.nbl.get(lang, {}).get(k) or r.names.get(k, k)
                                                      for lang in ("en", "zh")})
    if slot.kind == "any":
        return each_lang("ou_choice_any_1", r) if slot.count == 1 else each_lang("ou_choice_any", r,
                                                                                    n=_count(slot.count))
    sep = {"en": ", ", "zh": "、"}
    opts = {lang: sep[lang].join(r.nbl.get(lang, {}).get(k, r.names.get(k, k)) for k in slot.options)
            for lang in ("en", "zh")}
    return each_lang("ou_choice_of", r, n=_count(slot.count), options=opts)


def each_lang(code: str, r: StepContext, **params) -> Dict[str, str]:
    """A part in each language (with the step's names), to be put into another line (both: each language its own)."""
    return {lang: render(code, lang, r.nbl, **params) for lang in ("en", "zh")}


def choices_text(r: StepContext, occ: Occupation) -> Optional[str]:
    lines = ["• " + choice_line(r, s) for s in occ.slots if s.kind != "fixed" or named_slot(s)]
    return limits.fit("\n".join(lines), limits.FIELD_VALUE) if lines else None


def returned(r: StepContext, occ: Occupation) -> Tuple[int, int, Optional[str]]:
    """What taking ``occ`` would give back or clear: (occupation points, choices, the card's text), (0, 0, None)
    when nothing (the same occupation, or none held, or nothing chosen, spent or picked in the formula yet): its
    picks and occupation points (the service's CreationService.has_occupation_progress, which asks first), and the
    formula's characteristic, which any other occupation clears too."""
    inv = r.inv
    if not inv.occupation_id or (occ.id and occ.id == inv.occupation_id):
        return 0, 0, None
    picks = load_picks(r.svc.conn, inv.id)
    spent = {k: o for k, (o, _) in load_points(r.svc.conn, inv.id).items() if o}
    if not picks and not spent and not inv.skill_point_stat:     # taking another clears the formula's choice too
        return 0, 0, None

    def named(k: str, lang: str) -> str:            # each language its own names (both: not said twice)
        return r.nbl.get(lang, {}).get(k) or r.names.get(k, k)
    lines = []
    if picks:
        names = {lang: ", ".join(named(k, lang) for _, k in sorted(picks.items())) for lang in ("en", "zh")}
        lines.append(r.t("ou_return_picks", n=len(picks), skills=names))
    if spent and quick_skills.applies(inv, r.svc.conn):         # the quick-fire values go, and it says so
        bases = creation_bases(r.svc.conn, inv)
        given = sorted(((k, int(bases.get(k) or 0) + o) for k, o in spent.items()), key=lambda kv: -kv[1])
        lines.append(r.t("b15c_return_quick",
                         each={lang: ", ".join(f"{named(k, lang)} {v}" for k, v in given) for lang in ("en", "zh")}))
    elif spent:
        order = sorted(spent.items(), key=lambda kv: -kv[1])
        lines.append(r.t("ou_return_points", n=sum(spent.values()),
                         each={lang: ", ".join(f"{named(k, lang)} {v}" for k, v in order) for lang in ("en", "zh")}))
    if inv.skill_point_stat:
        lines.append(r.t("ou_return_stat", stat=inv.skill_point_stat))
    return sum(spent.values()), len(picks), limits.fit("\n".join(lines), limits.FIELD_VALUE)


def _balance(r: StepContext) -> Optional[str]:
    if not r.inv.occupation_id or r.svc.occupation_of(r.inv) is None:
        return None
    return balance(r) or None


def occupation_card(r: StepContext, occ: Occupation, back: dict, pending: Optional[tuple] = None
                    ) -> Tuple[discord.Embed, discord.ui.View]:
    e = base_embed(r, "occupation", "ou_footer")
    name = occupation_label(occ, r.lang) if not pending else pending[1]
    current = bool(occ.id) and occ.id == r.inv.occupation_id
    held = r.svc.occupation_of(r.inv)
    lines = [f"## {name}"[:256], r.t("ou_card_current") if current else r.t("ou_card_intro", inv=r.inv.name)]
    if held and not current:
        lines.append(r.t("occ_current", name=occupation_label(held, r.lang)))
    balance = _balance(r)
    if balance:
        lines.append(balance)
    e.description = limits.fit("\n".join(lines), limits.DESCRIPTION)
    e.add_field(name=r.t("ou_f_points", inv=r.inv.name)[:256], value=limits.fit(points_text(r, occ), limits.FIELD_VALUE), inline=False)
    e.add_field(name=r.t("ou_f_credit", min=occ.credit_min, max=occ.credit_max)[:256],
                value=limits.fit(credit_text(r, occ), limits.FIELD_VALUE), inline=False)
    e.add_field(name=r.t("ou_f_fixed")[:256], value=fixed_text(r, occ, credit=not balance), inline=False)
    choices = choices_text(r, occ)
    if choices:
        e.add_field(name=r.t("ou_f_choices")[:256], value=choices, inline=False)
    detail = occupation_detail(occ, r.names, r.lang)
    aliases = [v for n, v in detail if n == render("sw_o_f_aliases", r.lang)]
    if aliases:                         # the entry's other names, as Choices and Review show
        e.add_field(name=render("sw_o_f_aliases", r.lang)[:256], value=limits.fit(aliases[0], limits.FIELD_VALUE), inline=False)
    notes = [v for n, v in detail if n == render("f_notes", r.lang)]
    if notes:
        e.add_field(name=render("f_notes", r.lang)[:256], value=limits.fit(notes[0], limits.FIELD_VALUE, separators=()), inline=False)
    if occ.source == "builtin" and f"b16p2_krb_{occ.key}" in CATALOG:    # where the books differ
        e.add_field(name=r.t("b16p2_krb_title")[:256], value=limits.fit(r.t(f"b16p2_krb_{occ.key}"), limits.FIELD_VALUE, separators=()), inline=False)
    points, picks, text = returned(r, occ)
    if text:
        e.add_field(name=r.t("ou_f_returned")[:256], value=text, inline=False)
    # each language its own name (both: not said twice)
    short = _names(occ) if not pending else pending[1]
    if current:
        take = label("ou_btn_keep_named", r.lang, 80, name=short)
    elif points and quick_fire(r):
        take = label("b15c_btn_take_clear", r.lang, 80, name=short)
    elif points:
        take = label("ou_btn_take_return", r.lang, 80, name=short, n=points)
    elif picks:
        take = label("ou_btn_take_clear", r.lang, 80, name=short, n=picks)
    elif text:
        take = label("ou_btn_take_clear_stat", r.lang, 80, name=short, stat=r.inv.skill_point_stat)
    else:
        take = label("ou_btn_take", r.lang, 80, name=short)
    view = OccupationCardView(r.ctx, r.inv.id, occ.id or None, pending, take, force=bool(text), back=back,
                              danger=bool(text))
    if not catalogue.offered(occ, r.inv.ruleset):
        view.take_button.disabled = True
        e.description = f"## {name}\n" + r.t("occupation_needs_pulp")
    return e, view


# --- the step ---------------------------------------------------------------------------------

def require_occupation(conn, inv, channel, card):
    occ = catalogue.for_investigator(conn, inv, channel, str(card))
    if occ is None:
        raise NotFound(Msg("no_occupation_match", ref=repr(str(card))))
    return occ


def occupation_step(r: StepContext, way: Optional[str] = None, query: str = "", browse: Optional[str] = None, page: int = 0,
                    card: Optional[object] = None, pending: Optional[tuple] = None
                    ) -> Tuple[discord.Embed, discord.ui.View]:
    arch_name, sugg, unmatched = suggested(r)
    if way is None and not query and sugg:
        way = "suggested"
    back = {"way": way, "query": query, "browse": browse, "page": page}
    if pending:
        return occupation_card(r, _homebrew_occupation(pending), back, pending)
    if card is not None:
        occ = require_occupation(r.svc.conn, r.inv, r.ctx.channel_id, card)
        return occupation_card(r, occ, back)

    e = base_embed(r, "occupation", "ou_footer")
    held = r.svc.occupation_of(r.inv)
    lines = []
    if held:
        lines.append(r.t("occ_current", name=occupation_label(held, r.lang)))
        lines.append(_balance(r) or "")
        lines.append(r.t("ou_keep_hint"))
    intro = "" if held else r.t("ou_intro_pulp" if sugg else "ou_intro")
    status: List[str] = []              # what the last press found: said first, above everything else
    ranges = letter_ranges(_all(r))
    shown: List[Occupation] = []
    if way == "suggested" and sugg:
        shown = sugg
        status.append(r.t("ou_status_suggested", n=len(sugg), arch=arch_name))
        if unmatched:                   # a suggestion no entry matches is said, not dropped
            status.append(once("cs_p_sugg_unmatched", r.lang, which=", ".join(unmatched)))
    elif way == "search":
        shown = catalogue.for_investigator(r.svc.conn, r.inv, r.ctx.channel_id, query, limit=1000)
        status.append(r.t("ou_status_search", query=query, n=len(shown)) if shown
                      else r.t("ou_status_no_match", query=query))
    elif way == "browse" and ranges:
        hit = [rg for rg in ranges if rg[0] == browse] or ranges[:1]
        browse, shown = hit[0]
        status.append(r.t("ou_status_browse", range=browse, n=len(shown)))
    else:
        way = None
    windows = limits.pages(shown, MENU)
    pages = len(windows)
    page = min(max(0, page), pages - 1)
    on_page = list(windows[page])
    top = [x for x in ([intro] if way in (None, "suggested") else []) + status if x]
    lines = [x for x in lines if x]
    if held:
        for name, value in occupation_detail(held, r.names, r.lang):
            e.add_field(name=name[:256], value=value, inline=False)
    # The list's room: the description, within Discord's 6000 for the whole embed (5900 kept for safety), less this
    # screen's own lines. The shared list keeps its heading and closing line and marks rows it leaves to the menu.
    room = min(limits.DESCRIPTION, EMBED_ROOM - len(e)) - len("\n".join(top + lines)) - 2
    view = OccupationStepView(r.ctx, r.inv.id, way=way, query=query, browse=browse, page=page, pages=pages,
                              shown=on_page, ranges=[rg[0] for rg in ranges],
                              arch_name=arch_name if sugg else None, held=held, room=room)
    # The shared list says the result in the message too: a closed menu alone read as "nothing happened".
    e.description = limits.fit("\n".join(top + view.listed + lines), limits.DESCRIPTION)
    return e, view


def _option_desc(o: Occupation, lang: str) -> str:
    base = render("ou_option_desc", "en" if lang == "both" else lang, min=o.credit_min, max=o.credit_max,
                  formula=o.formula_text())
    if lang == "zh" and o.name_zh and o.name_zh != o.name_en:
        base = f"{o.name_en} · {base}"
    return base[:100]


class OccupationStepView(StepView):
    """The ways in: a list (suggested, search results, a letter range), the letter ranges, Search, Custom, Keep it."""

    def __init__(self, ctx: Ctx, investigator_id: int, way: Optional[str], query: str, browse: Optional[str],
                 page: int, pages: int, shown: Sequence[Occupation], ranges: Sequence[str],
                 arch_name: Optional[str], held: Optional[Occupation], room: int = limits.DESCRIPTION):
        super().__init__(ctx, investigator_id, "occupation")
        self.way, self.query, self.browse, self.page, self.pages = way, query, browse, page, pages
        lang = ctx.lang
        self.listed: List[str] = []
        if shown:
            ph = {"suggested": ("ou_ph_suggested", {"arch": arch_name}), "search": ("ou_ph_search", {"query": query}),
                  "browse": ("ou_ph_browse", {"range": browse})}[way or "browse"]
            more = label("ou_ph_page", lang, 40, page=page + 1, pages=pages) if pages > 1 else ""
            self.listed, self.sel = self._list(shown, (label(ph[0], lang, 150 - len(more) - 1, **ph[1]) + " " + more).strip(),
                                               room)
        if ranges:
            # More ranges than one menu holds: the menu shows the page of the range being browsed, and options
            # added after its ranges turn to the pages before and after (by browsing that page's first range).
            windows = [tuple(ranges)] if len(ranges) <= MENU else limits.pages(ranges, MENU - 2)
            at = limits.page_of(windows, browse)
            self.range_pages = windows
            turns = [(f"page:{to}", label(code, lang, limits.OPTION_TEXT)) for code, to in
                     (("btn_prev_page", at - 1), ("btn_next_page", at + 1)) if 0 <= to < len(windows) > 1]
            bsel = discord.ui.Select(placeholder=label("ou_ph_letters", lang, 150), row=1,
                                     options=[discord.SelectOption(label=label("ou_range_option", lang, 100, range=rg),
                                                                   value=rg, default=way == "browse" and rg == browse)
                                              for rg in windows[at]]
                                     + [discord.SelectOption(label=text, value=value) for value, text in turns])
            bsel.callback = self._on_range  # type: ignore[assignment]
            self.browse_select = bsel
            self.add_item(bsel)
        if arch_name and way != "suggested":
            b = discord.ui.Button(label=label("ou_btn_suggested", lang, 80, arch=arch_name), emoji="⭐", row=2,
                                  style=discord.ButtonStyle.primary)
            b.callback = self._suggested  # type: ignore[assignment]
            self.suggested_button = b
            self.add_item(b)
        search = discord.ui.Button(label=label("btn_search", lang, 80), emoji="🔎", row=2,
                                   style=discord.ButtonStyle.secondary)
        search.callback = self._search  # type: ignore[assignment]
        self.search_button = search
        self.add_item(search)
        custom = discord.ui.Button(label=label("btn_custom", lang, 80), emoji="✏️", row=2,
                                   style=discord.ButtonStyle.secondary)
        custom.callback = self._custom  # type: ignore[assignment]
        self.custom_button = custom
        self.add_item(custom)
        if held:
            keep = discord.ui.Button(label=label("ou_btn_keep", lang, 80, name=_names(held)), row=2,
                                     style=discord.ButtonStyle.success)
            keep.callback = self._keep  # type: ignore[assignment]
            self.keep_button = keep
            self.add_item(keep)
        if pages > 1:
            for text, delta in (("◀", -1), ("▶", 1)):
                b = discord.ui.Button(label=text, row=3, style=discord.ButtonStyle.secondary,
                                      disabled=not (0 <= page + delta < pages))
                b.callback = self._page(delta)  # type: ignore[assignment]
                self.add_item(b)

    def _list(self, shown: Sequence[Occupation], title: str, room: int) -> Tuple[List[str], discord.ui.Select]:
        """This page of the list on the shared picker's listing: its menu (captioned ``title``) and its lines, laid
        out in ``room`` characters of the embed. The step pages the list itself, 25 to a page, so no page is cut
        again (WHOLE_PAGE). Ranges, Search and the arrows stay this screen's own controls."""
        lang = self.ctx.lang
        picks = contracts.Picks(tuple(contracts.Entry(str(o.id), occupation_label(o, lang)[:100], _option_desc(o, lang))
                                      for o in shown))
        drawn = sheets.Controls(Viewing(str(self.ctx.owner_id), self.investigator_id, lang, channel=self.ctx.channel_id))

        async def stay(interaction: discord.Interaction, there=None) -> None:     # no category, search or page
            await self.show(interaction, "occupation", **self._state())
        with pick_layout.space(room):
            listed, _ = picker.listing(drawn, picks, picker.Spot(room=WHOLE_PAGE), lang, title=title, move=stay,
                                       search=None, pick=lambda interaction, key: self.look(interaction, int(key)))
        menu, = drawn.children          # one page, no category, search or arrows: the menu alone
        drawn.remove_item(menu)
        menu.row = 0
        self.add_item(menu)
        return [line for line in listed if line], menu

    def _state(self, **kw) -> dict:
        return {"way": self.way, "query": self.query, "browse": self.browse, "page": self.page, **kw}

    def _page(self, delta: int):
        async def cb(interaction: discord.Interaction) -> None:
            await self.show(interaction, "occupation", **self._state(page=self.page + delta))
        return cb

    async def look(self, interaction: discord.Interaction, occupation_id: int) -> None:
        """An occupation's card; nothing is written."""
        await self.show(interaction, "occupation", **self._state(card=occupation_id))

    async def _on_range(self, interaction: discord.Interaction) -> None:
        chosen = self.browse_select.values[0]
        if chosen.startswith("page:"):              # another page of ranges: browse its first range
            chosen = self.range_pages[int(chosen[5:])][0]
        await self.show(interaction, "occupation", way="browse", browse=chosen, page=0)

    async def _suggested(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "occupation", way="suggested")

    async def search(self, interaction: discord.Interaction, query: str) -> None:
        """The search form's result: a menu of the matches; one match goes straight to its card."""
        query = (query or "").strip()
        if not query:
            await self.show(interaction, "occupation", way=None)
            return
        with creation(self.ctx) as (inv_svc, svc):
            inv = inv_svc.get(self.ctx.owner_id, self.investigator_id)
            found = catalogue.for_investigator(svc.conn, inv, self.ctx.channel_id, query, limit=2)
        state = {"way": "search", "query": query, "browse": None, "page": 0}
        if len(found) == 1:
            state["card"] = found[0].id
        await self.show(interaction, "occupation", **state)

    async def _keep(self, interaction: discord.Interaction) -> None:
        try:
            with creation(self.ctx) as (inv_svc, svc):
                inv = inv_svc.get(self.ctx.owner_id, self.investigator_id, include_archived=False)
                check_current(svc.conn, inv.id, self.rev)
                step = svc.next_step(inv)
                occ = svc.occupation_of(inv)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        name = _names(occ) if occ else inv.occupation
        await self.show(interaction, step, content=self.t("ou_kept", name=name))

    async def _search(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(OccupationSearchModal(self))

    async def _custom(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(HomebrewModal(self))


class OccupationCardView(StepView):
    """An occupation's card: Take (returning what it says, when it says so) and Back to the list."""

    def __init__(self, ctx: Ctx, investigator_id: int, occupation_id: Optional[int], pending: Optional[tuple],
                 take_label: str, force: bool, back: dict, danger: bool):
        super().__init__(ctx, investigator_id, "occupation")
        self.occupation_id, self.pending, self.force, self.back = occupation_id, pending, force, back
        self.query = back.get("query") or ""
        take = discord.ui.Button(label=take_label, row=0,
                                 style=discord.ButtonStyle.danger if danger else discord.ButtonStyle.success)
        take.callback = self.take  # type: ignore[assignment]
        self.take_button = take
        self.add_item(take)
        back_b = discord.ui.Button(label=label("ou_btn_back", ctx.lang, 80), row=0,
                                   style=discord.ButtonStyle.secondary)
        back_b.callback = self._back  # type: ignore[assignment]
        self.back_button = back_b
        self.add_item(back_b)

    async def _back(self, interaction: discord.Interaction) -> None:
        await self.show(interaction, "occupation", **self.back)

    async def take(self, interaction: discord.Interaction) -> None:
        await replies.defer_private(interaction)
        if self.pending:                      # a custom occupation: made and set now, in one write
            await make_homebrew(self, interaction, *self.pending[1:], force=True)
            return
        try:
            with creation(self.ctx) as (_, svc):
                inv = svc.set_occupation(self.ctx.owner_id, self.investigator_id, self.occupation_id,
                                         force=self.force, expect_rev=self.rev)
                step = svc.next_step(inv)
                occ = svc.occupation_of(inv)
                kept = svc.kept_title
        except InvalidState as e:
            if getattr(e.args[0] if e.args else None, "code", None) == "confirm_occupation_change":
                # something to return that the card did not say: the card again, saying it
                await self.show(interaction, "occupation", **self.back, card=self.occupation_id)
                return
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.ctx.db_path)
            return
        name = _names(occ) if occ else inv.occupation
        content = self.t("occ_set", name=name)
        if kept and occ is not None:        # the typed title stays, and the reply says so
            content += "\n" + self.t("sw_p_title_kept", title=kept, rules=occupation_label(occ, self.ctx.lang))
        await self.show(interaction, step, content=content, saved=True)


class OccupationSearchModal(announcer.Modal):
    def __init__(self, parent):
        lang = parent.ctx.lang
        super().__init__(title=label("occ_search_title", lang, 45), timeout=PANEL_TIMEOUT)
        tag_form(self, parent)
        self.parent = parent
        self.query_input = self.add_text(label("occ_search_label", lang, 45), parent.query, max_length=40,
                                         placeholder=label("occ_search_example", lang, 100))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.parent.search(interaction, self.query_input.value)

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:  # type: ignore[override]
        await self.parent.on_error(interaction, error, None)


def homebrew_values(svc, owner_id: object, name: str, credit: str, formula: str) -> Tuple[str, str, str]:
    """What the custom form holds, as its card shows it and its Take makes it: (name as it would be stored, credit
    range, formula). The catalogue's own checks judge it, in a transaction rolled back: nothing is kept
    (ValidationError when the form is refused, as the service would refuse it)."""
    parts = str(credit or "").replace("–", "-").split("-")
    try:
        lo, hi = (int(p) for p in parts) if len(parts) == 2 else (None, None)
    except ValueError:
        lo = hi = None
    if lo is None:
        raise ValidationError(Msg("credit_range_format"))
    try:
        with one_tx(svc.conn, dry=True):
            occ = catalogue.create_homebrew(svc.conn, owner_id, name, lo, hi, catalogue.parse_formula_choice(formula),
                                            commit=False)
    except catalogue.CatalogueError as e:
        raise ValidationError(e.args[0] if e.args else str(e)) from None
    return occ.name_en, f"{lo}-{hi}", str(formula)


async def show_homebrew_card(parent: StepView, interaction: discord.Interaction, name: str, credit: str,
                             formula: str) -> None:
    """The custom form's submit: its card first, like any occupation's (what it gives, what taking it returns or
    clears); nothing is written before Take."""
    try:
        with creation(parent.ctx) as (_, svc):
            held = homebrew_values(svc, parent.ctx.owner_id, name, credit, formula)
    except CharacterError as e:
        await replies.reply_error(interaction, e, parent.ctx.db_path)
        return
    back = getattr(parent, "back", None) or {"way": getattr(parent, "way", None),
                                            "query": getattr(parent, "query", ""),
                                            "browse": getattr(parent, "browse", None),
                                            "page": getattr(parent, "page", 0)}
    await parent.show(interaction, "occupation", **back, pending=("homebrew", *held))


async def make_homebrew(parent: StepView, interaction: discord.Interaction, name: str, credit: str,
                        formula: str, force: bool = True) -> None:
    """The custom occupation's card's Take: made and set in one write, with the revision the card was drawn from
    (its card said what goes, so the service is not asked to confirm again)."""
    await replies.defer_private(interaction)
    try:
        with creation(parent.ctx) as (_, svc):
            inv = svc.create_homebrew(parent.ctx.owner_id, parent.investigator_id, name, credit, formula,
                                      force=force, expect_rev=parent.rev)
            occ, kept = svc.occupation_of(inv), svc.kept_title
    except CharacterError as e:
        await replies.reply_error(interaction, e, parent.ctx.db_path)
        return
    content = render("hb_created", parent.ctx.lang, name=occ.name_en if occ is not None else inv.occupation)
    if kept and occ is not None:            # the typed title stays, and the reply says so
        content += "\n" + render("sw_p_title_kept", parent.ctx.lang, title=kept, rules=occupation_label(occ, parent.ctx.lang))
    await parent.show(interaction, "choices", content=content, saved=True)


class HomebrewModal(announcer.Modal):
    def __init__(self, parent: StepView):
        lang = parent.ctx.lang
        super().__init__(title=label("hb_title", lang, 45), timeout=PANEL_TIMEOUT)
        tag_form(self, parent)
        self.parent = parent
        self.name_input = self.add_text(label("hb_label_name", lang, 45), required=True, max_length=64)
        self.credit_input = self.add_text(label("hb_label_credit", lang, 45), required=True, max_length=7,
                                          placeholder="10-40")
        self.formula_input = self.add_text(label("hb_label_formula", lang, 45), "EDU*4", required=True, max_length=20,
                                           placeholder="EDU*4 / EDU*2+DEX*2")

    async def on_submit(self, interaction: discord.Interaction) -> None:
        self.parent.compare_first()                       # out of date before what was typed is judged
        await show_homebrew_card(self.parent, interaction, self.name_input.value, self.credit_input.value,
                                 self.formula_input.value)

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:  # type: ignore[override]
        await self.parent.on_error(interaction, error, None)
