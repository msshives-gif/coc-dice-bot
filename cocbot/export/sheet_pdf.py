"""Map standard and Pulp investigators to PDF fields and fill the two sheet layouts.

The blank forms and optional CJK font live in COC_SHEETS_DIR. pdf_layout measures
and fits text. The PDF and font libraries load only when needed."""
from __future__ import annotations

import io
import re
import sqlite3
import importlib.util
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

from cocbot.characters.models import Investigator, STATUS_DRAFT
from engine.config import private_path, settings
from engine.forms import InstalledBlank
from cocbot.rulesets import PULP
from cocbot.characters.sheet_log import playing_campaign_id
from engine.text.i18n import render
from cocbot import specializations as specs
from cocbot.characters import sheet_values as sr
from cocbot.characters.skill_bases import skill_bases
from cocbot.export.pdf_layout import (
    ELLIPSIS, FIELD_FONT, LINE_FLOOR, _Box, _Metrics, _add_cjk_font, _cjk_fit, _cjk_lines, _cjk_size, _fit,
    _fit_line, _fits, _fold_map, _largest, _layout, _place_on_rules, _split_flow, _vector_ticks,
)

SHEET_FILES = {"standard": "standard.pdf", "pulp": "pulp.pdf"}
OCCUPATION_META = "/CoCOccupation"
BELIEF_META = "/CoCBeliever"
CJK_FONT_FILE = "cjk.ttf"

# --- the two sheets' layouts (field names are the sheets' own identifiers) --------------------------------------

_COMMON_FIXED = ("accounting appraise archaeology charm climb credit_rating cthulhu_mythos disguise dodge drive_auto "
                 "electrical_repair fast_talk fighting_brawl firearms_handgun firearms_rifle_shotgun first_aid history "
                 "intimidate jump language_own law library_use listen locksmith mechanical_repair medicine natural_world "
                 "navigate occult persuade psychoanalysis psychology ride sleight_of_hand spot_hidden stealth swim throw "
                 "track").split()
FIXED = {"standard": tuple(_COMMON_FIXED + ["anthropology"]),
         "pulp": tuple(_COMMON_FIXED + ["computer_use", "demolitions", "diving", "read_lips"])}

# sheet field part -> bot skill key, where the two differ
FIELD_KEY = {"fighting_brawl": "brawl", "firearms_handgun": "handgun", "firearms_rifle_shotgun": "rifle_shotgun"}
NO_CHECK = {"credit_rating", "cthulhu_mythos"}

# named slots: group -> (field part pattern, count on the standard sheet, count on the Pulp sheet)
SLOTS = {"language_other": ("language_other_{n}", 3, 2), "art_craft": ("art_craft_{n}", 2, 2),
         "science": ("science_{n}", 3, 3), "fighting": ("fighting_{n}", 2, 1), "firearms": ("firearms_{n}", 1, 1),
         "pilot": ("pilot", 1, 1), "survival": ("survival", 1, 1), "custom": ("custom_{n}", 4, 3)}

# The slot of a skill: a specialization family the sheet prints a slot for, else the skill category's slot, else the
# custom lines. A family not named here (Lore, and any added later) goes by its category, which its children copy.
FAMILY_SLOT = {"language_foreign": "language_other", "pilot": "pilot", "survival": "survival"}
CATEGORY_SLOT = {"craft": "art_craft", "science": "science", "combat": "fighting", "shooting": "firearms"}
WEAPON_ROWS = 3
FELLOW_ROWS = 6

# bot backstory box -> sheet field
BACKSTORY_FIELDS = {"description": "background_personal_description", "ideology": "background_ideology_beliefs",
                    "people": "background_significant_people", "locations": "background_meaningful_locations",
                    "possessions": "background_possessions", "traits": "background_traits",
                    "injuries": "background_injuries", "phobias": "background_phobias_manias",
                    "tomes": "background_tomes_spells", "encounters": "background_encounters_with_strange_entities"}
STORY_FIELDS = ("background_my_story_1", "background_my_story_2")

# boxes whose printed heading sits on their first line: on a sheet whose rules the filler finds, the heading's rule
# is not a writing line (_box_rules); without them, the text starts one line down (an empty first line in the drawn
# look; the field's value keeps the text itself)
HEADED_FIELDS = frozenset(BACKSTORY_FIELDS.values())

# single-line fields written on a printed rule: the drawn text is raised by up to RULE_RAISE points (as far as the box
# leaves room above it) so the rule runs under the letters, not through them
RULED_FIELD = re.compile(r"skill_.+_name|weapon_\d+(_name|_damage|_number_of_attacks|_range|_ammo|_malfunction)"
                         r"|associates_character_\d+_name")
RULE_RAISE = 2.5
CAP_HEIGHT = 0.73              # of the field font, per point of size: how high the letters reach above the baseline
GEAR_FIELDS = ("resources_gear_posessions_1", "resources_gear_posessions_2")

# the identity boxes the filler fills from a value the player sets, in the order the reply lists them when
# empty, each with where the player sets it (sheet_pdf_command words both)
BLANK_IDENTITY = ("occupation", "age", "birthplace", "residence", "pronouns", "luck_starting")
BLANK_WHERE = {"occupation": "bio", "age": "bio", "birthplace": "bio", "residence": "bio", "pronouns": "look",
               "luck_starting": "look"}


def blank_identity(inv: Investigator) -> List[str]:
    values = {"occupation": inv.occupation, "age": inv.age, "pronouns": inv.pronouns, "birthplace": inv.birthplace,
              "residence": inv.residence, "luck_starting": inv.starting_luck}
    return [k for k in BLANK_IDENTITY if values[k] in (None, "")
            and not (k == "luck_starting" and inv.status == STATUS_DRAFT)]     # a draft's comes with its Luck


def sheet_kind(inv: Investigator) -> str:
    return "pulp" if inv.ruleset == PULP else "standard"


def slot_parts(kind: str, group: str) -> List[str]:
    pattern, std, pulp = SLOTS[group]
    return [pattern.format(n=n) for n in range(1, (pulp if kind == "pulp" else std) + 1)]


def check_field(part: str) -> Optional[str]:
    if part in NO_CHECK:
        return None
    return "skill_skill_fighting_1_check" if part == "fighting_1" else f"skill_{part}_check"   # the sheet's own name


@dataclass
class SheetValues:
    kind: str                                            # "standard" | "pulp"
    text: Dict[str, str] = field(default_factory=dict)   # field -> value
    checks: Set[str] = field(default_factory=set)        # check boxes to tick
    flows: List[Tuple[str, Tuple[str, ...]]] = field(default_factory=list)   # text run over several boxes
    slots: Dict[str, str] = field(default_factory=dict)  # skill key -> the field part it landed in
    overflow: List[Tuple[str, int]] = field(default_factory=list)   # skills with no line left: (key, value)
    overflow_ticked: Set[str] = field(default_factory=set)          # those of them with an improvement tick
    extra_weapons: List[str] = field(default_factory=list)          # weapon names past the sheet's rows
    portrait: bool = False                               # a portrait link the sheet does not get
    blank: List[str] = field(default_factory=list)       # BLANK_IDENTITY keys with no value on the sheet
    occupation_key: Optional[str] = None
    believer: Optional[bool] = None
    armour: Optional[int] = None                         # neither official sheet has a box for it
    compact_phobias: Optional[str] = None                # keep all names if their meanings would overflow
    # the line closing the gear list that says what is only on the bot: (in the viewer's language, in English for a
    # sheet that cannot draw it); drawn only, never part of the gear's value (the import reads that back)
    more_line: Optional[Tuple[str, str]] = None

    def metadata(self) -> Dict[str, str]:
        out = {OCCUPATION_META: self.occupation_key} if self.occupation_key else {}
        if self.believer is not None:
            out[BELIEF_META] = "1" if self.believer else "0"
        return out


def _put_skill(v: SheetValues, part: str, value: int, name: Optional[str] = None) -> None:
    v.text[f"skill_{part}"] = str(value)
    v.text[f"skill_{part}_half"] = str(value // 2)
    v.text[f"skill_{part}_fifth"] = str(value // 5)
    if name is not None:
        v.text[f"skill_{part}_name"] = name


def _put_char(v: SheetValues, prefix: str, value: Optional[int]) -> None:
    if value is None:
        return
    v.text[prefix] = str(value)
    v.text[f"{prefix}_half"] = str(value // 2)
    v.text[f"{prefix}_fifth"] = str(value // 5)


def starting_san(inv: Investigator) -> Optional[int]:
    """Starting Sanity as the sheet prints it: the value kept at Finish (migration 127), so a later change to
    POW does not move it; a draft's (or one with none kept): POW, less what an experience package took."""
    if inv.status != STATUS_DRAFT and inv.san_starting is not None:
        return int(inv.san_starting)
    start = inv.derived().san_start
    return None if start is None else max(0, int(start) - int(inv.experience_san or 0))


def insanity_at(conn: sqlite3.Connection, inv: Investigator) -> Optional[int]:
    """The sheet's Insane box holds the number the bot enforces: in a campaign, the Sanity lost in the game
    day that makes an indefinite insanity (a fifth of the day's starting Sanity, rounded up: cocbot.campaigns.sanity_day);
    elsewhere a fifth of current Sanity, rounded up (what the day would count if it began now). None: no Sanity, or 0."""
    camp = playing_campaign_id(conn, inv.id)
    if camp is not None:
        from cocbot.campaigns.sanity_day import day_state
        return day_state(conn, camp, inv.id).threshold
    if not inv.san or inv.san <= 0:
        return None
    return (int(inv.san) + 4) // 5


def package_line(conn: sqlite3.Connection, inv: Investigator) -> Optional[str]:
    """The experience package and the Sanity it spares, for the sheet's story box (English, as the sheet's
    other bot-written text); None without one."""
    if not inv.experience_package:
        return None
    from cocbot.characters import experience
    t = experience.taken(conn, inv)
    name = t.label["en"] if t is not None else str(inv.experience_package)
    note = t.package.note.get("en") if t is not None and t.package.note else None
    return render("sw_k_pdf_package_note" if note else "sw_k_pdf_package", "en", package=name, note=note or "")


def slot_group(key: str, category: Optional[str]) -> str:
    """The named-slot group a skill goes to (FAMILY_SLOT, then CATEGORY_SLOT, else "custom")."""
    fam = specs.family_of(key) or (key if specs.is_family(key) else None)
    if fam in FAMILY_SLOT:
        return FAMILY_SLOT[fam]
    return CATEGORY_SLOT.get(category or "", "custom")


def line_name(conn: sqlite3.Connection, key: str, category: Optional[str], plain: str) -> str:
    """A skill's name on a custom line, where nothing printed says its family: the specialization's full name
    ("Language (Swedish)"), a fixed member of a family under that family ("Art/Craft (Forgery)"), else ``plain``."""
    full = specs.names_for(conn, [key], "en").get(key)
    if full:
        return full
    family = next((f for f, c in specs.FIXED_CATEGORY.items() if c == category), None)
    return f"{specs.family_name(family)} ({plain})" if family else plain


def more_line(overflow: int, weapons: int, armour: bool, lang: str) -> Optional[Tuple[str, str]]:
    """"More on the bot: 4 skills, 2 weapons, armour" in ``lang`` and in English; None when nothing is left off."""
    def count(code: str, n: int, one: str) -> str:
        return "" if not n else render(code + ("_one" if n == 1 else ""), one, n=n)

    def say(one: str) -> str:
        parts = [count("pdfx_more_skills", overflow, one), count("pdfx_more_weapons", weapons, one),
                 render("pdfx_more_armour", one) if armour else ""]
        return render("pdfx_more_line", one, items=render("pdfx_more_sep", one).join(p for p in parts if p))
    if not (overflow or weapons or armour):
        return None
    return say(lang if lang in ("en", "zh") else "en"), say("en")


def occupation_ref(occ) -> str:
    """Portable catalogue key, or a local id for homebrew whose key embeds a Discord user id."""
    return f"homebrew:{occ.id}" if occ.is_homebrew else occ.key


def sheet_values(conn: sqlite3.Connection, inv: Investigator, ticked_keys: Sequence[str] = (),
                 lang: str = "en") -> SheetValues:
    """Every field's value for ``inv`` (the values the viewer is shown: a campaign's own where it plays in one);
    ``ticked_keys``: the skills with an improvement tick."""
    from cocbot.db.repo_skill_defs import skill_display_names
    from cocbot.campaigns.creation import hp_in_force       # the hit points the sheet shows
    inv = hp_in_force(conn, inv)
    kind = sheet_kind(inv)
    from cocbot.characters.experience import belief_at_finish
    v = SheetValues(kind, believer=belief_at_finish(conn, inv) if inv.status == STATUS_DRAFT else inv.believer)
    t = v.text

    # identity (the Pulp sheet's Birthplace and Residence fields sit under each other's printed label)
    t["investigator_name"] = inv.name or ""
    v.blank = blank_identity(inv)
    from cocbot.ui.creation_text import occupation_title    # the title with the occupation checked
    shown_occupation = occupation_title(conn, inv, lang if lang in ("en", "zh") else "en", tags=False)
    if shown_occupation:
        t["investigator_occupation"] = shown_occupation
        from cocbot.occupations import catalogue
        occ = catalogue.get(conn, inv.occupation_id) if inv.occupation_id else None
        if occ:
            v.occupation_key = occupation_ref(occ)
    if inv.age is not None:
        t["investigator_age"] = str(inv.age)
    if inv.pronouns:
        t["investigator_gender"] = inv.pronouns
    birth, home = ("investigator_residence", "investigator_birthplace") if kind == "pulp" else \
        ("investigator_birthplace", "investigator_residence")
    if inv.birthplace:
        t[birth] = inv.birthplace
    if inv.residence:
        t[home] = inv.residence
    if kind == "pulp":
        from cocbot.pulp import data as pulp_data
        from cocbot.ui.talent_text import talent_display
        arch = pulp_data.archetype(inv.archetype_key) if inv.archetype_key else None
        if arch is not None:
            t["investigator_archetype"] = arch.name
        if inv.talents:
            t["investigator_talents"] = "\n".join(talent_display(k) for k in inv.talents)

    # characteristics and the values that follow from them
    for key in ("STR", "CON", "DEX", "INT", "SIZ", "POW", "APP", "EDU"):
        _put_char(v, f"characteristic_{key.lower()}", inv.characteristics.get(key))
    d = inv.derived()
    for name, value in (("attribute_hit_point_max", d.hp_max), ("attribute_hit_point_current", inv.hp),
                        ("attribute_magic_points_max", d.mp_max), ("attribute_magic_points_current", inv.mp),
                        ("attribute_luck_current", inv.luck), ("attribute_luck_starting", inv.starting_luck),
                        ("attribute_sanity_starting", starting_san(inv)),
                        ("attribute_sanity_current", inv.san), ("attribute_sanity_max", d.san_max),
                        ("attribute_move", d.mov), ("attribute_build", d.build),
                        ("attribute_damage_bonus", d.damage_bonus)):
        if value is not None:
            t[name] = str(value)
    insane = insanity_at(conn, inv)                      # the bot's own number, rounded up
    if insane is not None:
        t["attribute_sanity_insane"] = str(insane)

    if inv.own_language:                                 # the own language's name on its line (migration 113)
        t["skill_language_own_name"] = inv.own_language
    # skills: every fixed one (its value, else its base; Cthulhu Mythos always, 0 too)
    bases = skill_bases(conn, inv)

    def value_of(key: str) -> int:
        return int(inv.skills[key]) if key in inv.skills else int(bases.get(key) or 0)

    fixed_keys = set()
    for part in FIXED[kind]:
        key = FIELD_KEY.get(part, part)
        fixed_keys.add(key)
        _put_skill(v, part, value_of(key))
        v.slots[key] = part
    rows = {r[0]: (r[1], r[2]) for r in conn.execute("SELECT key, category_key, spec_label FROM skill_defs")}
    ticked_set = set(ticked_keys)
    # Keep named specializations, including catalogue members the player picked at base.
    # Changed values and ticks still have first claim on the limited space.
    from cocbot.occupations.choices import load_picks
    keys = set(inv.skills) | ticked_set | set(load_picks(conn, inv.id).values())
    en = skill_display_names(conn, list(keys), "en")
    changed = {k for k in keys if k in ticked_set or value_of(k) != int(bases.get(k) or 0)}
    named = sorted((k for k in keys - fixed_keys if k in rows
                    and (k in changed or rows[k][1] or rows[k][0] in CATEGORY_SLOT)),
                   key=lambda k: (k not in changed, -value_of(k), en.get(k, k).casefold(), k))
    leftover: List[str] = []
    free = {g: slot_parts(kind, g) for g in SLOTS if g != "custom"}
    for key in named:
        parts = free.get(slot_group(key, rows[key][0]))
        if parts:
            part = parts.pop(0)
            # Only plain Survival leaves the label blank. "Survival" can itself be a saved label.
            label = None if key == "survival" else rows[key][1] or en.get(key, key)
            _put_skill(v, part, value_of(key), label)
            v.slots[key] = part
        else:
            leftover.append(key)
    custom = slot_parts(kind, "custom")
    for key in leftover:
        if custom:
            part = custom.pop(0)
            _put_skill(v, part, value_of(key), line_name(conn, key, rows[key][0], en.get(key, key)))
            v.slots[key] = part
        else:
            v.overflow.append((key, value_of(key)))
    for key in ticked_keys:
        part = v.slots.get(key)
        box = check_field(part) if part else None
        if box:
            v.checks.add(box)
        elif any(k == key for k, _ in v.overflow):
            v.overflow_ticked.add(key)

    # the rest of the sheet
    rest = sr.load(conn, inv.id)
    for i, w in enumerate(rest.weapons[:WEAPON_ROWS], 1):
        p = f"weapon_{i}"
        t[f"{p}_name"] = w.name
        sv = value_of(w.skill_key)
        t[p], t[f"{p}_half"], t[f"{p}_fifth"] = str(sv), str(sv // 2), str(sv // 5)
        for suffix, value in (("damage", w.damage), ("number_of_attacks", w.attacks), ("range", w.range),
                              ("ammo", w.ammo), ("malfunction", w.malfunction)):
            if value not in (None, ""):
                t[f"{p}_{suffix}"] = str(value)
    v.extra_weapons = [w.name for w in rest.weapons[WEAPON_ROWS:]]
    for key, fld in BACKSTORY_FIELDS.items():

        if rest.backstory.get(key):        # the key connection starred, as the book asks it marked (K p. 45)
            t[fld] = ("* " if key == rest.key_connection else "") + rest.backstory[key]
    # the marks in force (the campaign's, else the carried ones): the sheet's own
    # boxes ticked, phobias and manias after what the player wrote in their box, the rest first in the story box
    from cocbot.campaigns.carried import pdf_marks
    boxes, phobias, marks_line = pdf_marks(conn, inv.id)
    v.checks.update(boxes)
    if phobias:
        from cocbot.campaigns.sanity_bouts import explained_condition
        fld = BACKSTORY_FIELDS["phobias"]
        written = t.get(fld, "")
        v.compact_phobias = "\n".join(s for s in (written, *phobias) if s)
        explained = [explained_condition(p, "zh" if lang == "zh" else "en") for p in phobias]
        t[fld] = "\n".join(s for s in (written, *explained) if s)
    story = "\n\n".join(s for s in (marks_line, package_line(conn, inv), rest.my_story) if s)
    if story:
        v.flows.append((story, STORY_FIELDS))
    v.more_line = more_line(len(v.overflow), len(v.extra_weapons), rest.armour is not None, lang)
    if rest.gear or v.more_line:
        v.flows.append((rest.gear or "", GEAR_FIELDS))
    money = sr.money_for(sr.credit_rating(conn, inv))
    t["resources_spending_level"] = money.spending
    t["resources_cash"] = rest.cash or money.cash
    assets = rest.assets or money.assets
    if assets:
        t["resources_assets"] = assets
    names: List[str] = []
    for _, others in sr.fellows(conn, inv.id):
        names += [n for n in others if n not in names]
    for i, n in enumerate(names[:FELLOW_ROWS], 1):
        t[f"associates_character_{i}_name"] = n
    v.portrait = bool(rest.portrait_url)
    v.armour = rest.armour
    v.text = {k: s for k, s in t.items() if s != ""}
    return v


# --- where the blanks live ------------------------------------------------------------------------------------

BLANKS = {kind: InstalledBlank("SHEETS_DIR", name, "sp_no_blank_" + kind,
                               library="sp_no_library", failed="sp_failed")
          for kind, name in SHEET_FILES.items()}


def sheets_dir() -> Path:
    return Path(settings.SHEETS_DIR)


def blank_path(kind: str, folder: Optional[Path] = None) -> Path:
    return BLANKS[kind].path(folder or sheets_dir())


def libraries_missing() -> List[str]:
    """The Python packages the filler needs that are not installed."""
    return [package for module, package in (("pypdf", "pypdf"), ("fontTools", "fontTools"))
            if importlib.util.find_spec(module) is None]


@dataclass
class FillResult:
    data: bytes
    unencodable: List[str]          # fields with text the sheet's font cannot draw (no cjk.ttf)
    cut: List[str]                  # fields whose text does not fit even at the smallest size
    shortened: Dict[str, str] = field(default_factory=dict)   # single-line fields cut short -> their full text


_TD = re.compile(rb"(BT\s*/\S+\s+([\d.]+)\s+Tf[^\n]*\n\s*)([\d.]+) ([\d.]+) Td")


def _raise_ruled(writer, names: Set[str]) -> None:
    """Lift the one line of text pypdf drew in each single-line RULED_FIELD by up to RULE_RAISE points, as far as the
    box leaves room above the letters (the drawn look only)."""
    for page in writer.pages:
        for a in page.get("/Annots", []) or []:
            a = a.get_object()
            parent = a["/Parent"].get_object() if "/Parent" in a else a
            nm = a.get("/T") or parent.get("/T")
            if nm not in names or not RULED_FIELD.fullmatch(str(nm)) or "/AP" not in a:
                continue
            if int(a.get("/Ff", parent.get("/Ff", 0)) or 0) & 4096:
                continue                                          # multiline: left as drawn
            ref = a["/AP"].get("/N")
            stream = ref.get_object() if ref is not None else None
            if stream is None or not hasattr(stream, "get_data"):
                continue
            data = stream.get_data()
            height = float(stream["/BBox"][3]) - float(stream["/BBox"][1])
            found = _TD.search(data)
            if found is None:
                continue
            size, x, y = float(found.group(2)), found.group(3), float(found.group(4))
            lift = min(RULE_RAISE, max(0.0, height - 0.5 - y - CAP_HEIGHT * size))
            if lift <= 0:
                continue
            new = data[:found.start(3)] + x + b" " + f"{y + lift:.3f}".encode() + b" Td" + data[found.end():]
            stream.set_data(new)


def fill(blank: Path, values: SheetValues, cjk_font: Optional[Path] = None) -> FillResult:
    """The blank sheet with ``values`` filled in, as PDF bytes. ``cjk_font``: a TrueType font for text the sheet's
    font cannot draw (None, or no such file: that text is filled anyway and its fields are named in the result)."""
    # pypdf warns on every CJK line given with the font that draws it; fontTools on the font tables it drops
    quiet = [logging.getLogger(n) for n in ("pypdf", "fontTools")]
    levels = [q.level for q in quiet]
    for q in quiet:
        q.setLevel(logging.ERROR)
    try:
        return _fill(private_path(blank), values, private_path(cjk_font) if cjk_font else None)
    finally:
        for q, level in zip(quiet, levels):
            q.setLevel(level)


def _fill(blank: Path, values: SheetValues, cjk_font: Optional[Path]) -> FillResult:
    from pypdf import PdfWriter
    from pypdf.generic import NameObject, TextStringObject
    writer = PdfWriter(clone_from=str(blank))
    writer.add_metadata(values.metadata())
    known = set(writer.get_fields() or {})
    layout = _layout(writer)
    m = _Metrics(writer)
    use_cjk = cjk_font is not None and Path(cjk_font).is_file()

    text = {k: s for k, s in values.text.items() if s and k in known}
    fld = BACKSTORY_FIELDS["phobias"]
    if values.compact_phobias and fld in text and fld in layout and text[fld] != values.compact_phobias:
        box = layout[fld]
        drawn = ("\n" if box.multiline and not box.rules else "") + text[fld]
        fits = (_fits(m, drawn, box, LINE_FLOOR) if m.drawable(drawn)
                else use_cjk and _cjk_fit(drawn, box)[2])
        if not fits:
            text[fld] = values.compact_phobias
    start: Dict[str, float] = {}          # the size a box's fitting starts from, when not its own
    tail_box: Optional[str] = None        # the box that ends with the "more on the bot" line
    drawn_as: Dict[str, str] = {}         # a flow box's share drawn with its lines run together (its value as written)
    # text run over two boxes: the largest size at which the first box's share and the rest both fit
    for whole, boxes in values.flows:
        first, second = (tuple(b for b in boxes if b in layout) + (None, None))[:2]
        if first is None:
            continue
        tail = None                     # the line's likely text, for the room it takes
        if values.more_line and boxes == GEAR_FIELDS:
            tail = values.more_line[0] if m.drawable(values.more_line[0]) else values.more_line[1]
            tail_box = first
        if not whole:
            continue
        if second is None or (not m.drawable(whole) and use_cjk):
            if second is not None:      # CJK text: each box takes what fits at its own size
                head, rest = _split_flow(whole, lambda s, box=layout[first]: _cjk_lines(s, box, _cjk_size(box))[1])
                text[first] = head
                if rest:
                    text[second] = rest
                    tail_box = second if tail else None
            else:
                text[first] = whole
            continue
        # as written, else (more lines than the two boxes have) with its lines run together, as _fit does for one box;
        # the boxes' values keep the text as written, split at the same place
        folded, where = _fold_map(whole)
        for t in [whole] + ([folded] if whole.count("\n") and folded != whole else []):
            size = _largest(m, layout[first], layout[first].size or 10.0)
            while True:
                if _fits(m, t, layout[first], size, tail):
                    head, rest = t, ""
                    break
                head, rest = _split_flow(t, lambda s, size=size: _fits(m, s, layout[first], size))
                if not rest or _fits(m, rest, layout[second], size, tail) or size <= LINE_FLOOR:
                    break
                size = max(LINE_FLOOR, round(size - 0.5, 1))
            if not rest or _fits(m, rest, layout[second], size, tail):
                break
        if tail and second is not None and (rest or not _fits(m, head, layout[first], size, tail)):
            tail_box = second
        if t is folded and t != whole:
            drawn_as[first], drawn_as[second] = head, rest
            at = where[len(head)] if rest else len(whole)
            head, rest = whole[:at].rstrip(), whole[at:].strip()
        if head:
            text[first] = head
            start[first] = size
        if rest:
            text[second] = rest
            start[second] = size

    fields: Dict[str, object] = dict(text)
    unencodable = sorted(k for k, s in text.items() if not m.drawable(s))
    cut: List[str] = []
    shortened: Dict[str, str] = {}
    cjk_name = None
    if unencodable and use_cjk:
        from fontTools import ttLib
        cm = _Metrics(tt=ttLib.TTFont(str(cjk_font), fontNumber=0))     # its widths, for the one-line fit
        mark = ELLIPSIS if cm.drawable(ELLIPSIS) else "..."
        chars = "".join(text[k] for k in unencodable) + (values.more_line[0] if values.more_line else "") + mark
        cjk_name = _add_cjk_font(writer, Path(cjk_font), chars)
    placed: Dict[str, _Box] = {}          # multiline boxes drawn, to be put on their rules
    for k in list(text) + ([tail_box] if tail_box and tail_box not in text else []):
        if k not in layout:
            continue
        s = text.get(k, "")
        box = layout[k]
        ok = True
        tail = None
        if k == tail_box and values.more_line:
            native, english = values.more_line
            tail = native if m.drawable(native) or (k in unencodable and cjk_name) else english
        drawn = "\n" + s if k in HEADED_FIELDS and box.multiline and not box.rules else s   # below the printed heading
        drawn = drawn_as.get(k, drawn)
        if k in unencodable and cjk_name:
            if box.multiline:
                fit_box = box._replace(rules=box.rules[:-1]) if tail and len(box.rules) > 1 else box
                out, size, ok = _cjk_fit(drawn, fit_box, mark)
                fields[k] = ("\n".join(ln for ln in (out, tail) if ln), cjk_name, size)
                placed[k] = box
            else:     # as a one-line value in the sheet's font, measured in the CJK font's widths, from the CJK size
                own = min(_cjk_size(box), round((box.h - 2) / 1.17, 1))        # (pypdf's own reached across the rule)
                out, size, ok = _fit_line(cm, s, box._replace(size=own))
                fields[k] = (out, cjk_name, size or own)
                if not ok:
                    shortened[k] = s
        elif k in unencodable:
            continue                       # drawn as blanks anyway
        elif box.multiline:
            out, size, ok = _fit(m, drawn, box, min(start.get(k, box.size or 10.0), box.size or 10.0), tail)
            if out != s or size != box.size:
                fields[k] = (out, FIELD_FONT, size)
            placed[k] = box
        else:
            out, size, ok = _fit_line(m, s, box)
            if size:
                fields[k] = (out, FIELD_FONT, size)
            if not ok:
                shortened[k] = s
        if not ok:
            cut.append(k)
    on = {k: "/Yes" for k in values.checks if k in known}
    if on:
        _vector_ticks(writer, set(on))
    writer.update_page_form_field_values(None, fields, auto_regenerate=False)
    _raise_ruled(writer, set(fields))
    _place_on_rules(writer, placed)
    if on:
        writer.update_page_form_field_values(None, on, auto_regenerate=None)
    # the drawn look holds the wrapped text; the value keeps the text itself, so a viewer that redraws a field on an
    # edit wraps it its own way
    for page in writer.pages:
        for a in page.get("/Annots", []) or []:
            a = a.get_object()
            parent = a["/Parent"].get_object() if "/Parent" in a else a
            nm = a.get("/T") or parent.get("/T")
            if nm in fields and isinstance(fields[nm], tuple) and fields[nm][0] != text.get(nm, ""):
                parent[NameObject("/V")] = TextStringObject(text.get(nm, ""))
    buf = io.BytesIO()
    writer.write(buf)
    return FillResult(buf.getvalue(), [] if cjk_name else unencodable, sorted(cut), shortened)


__all__ = [
    "CJK_FONT_FILE", "FIXED", "FillResult", "SHEET_FILES", "SheetValues", "blank_path", "fill",
    "libraries_missing", "sheet_kind", "sheet_values", "sheets_dir", "slot_group",
]
