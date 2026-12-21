"""The investigator as Chaosium's free form-fillable sheet (standard or Pulp), filled in.

The two blank sheets are Chaosium's and are not part of this repository: whoever runs the bot puts them in the
sheets folder (cocbot.config: COC_SHEETS_DIR, default data/sheets/) as standard.pdf and pulp.pdf, with an optional
TrueType font cjk.ttf for text the sheets' own font cannot draw (README "Sheet PDFs"; docs/PULP.md section 7).

``sheet_values`` works out what goes in each field from the database alone (no PDF library needed); ``fill`` writes
them into a blank with pypdf's own appearance streams (NeedAppearances left false, the sheet's scripts kept), word-wraps
and sizes long text with fontTools before handing it over, and draws the ticks as a path. pypdf and fontTools are
imported inside the functions that need them, so the bot starts and runs without them.
"""
from __future__ import annotations

import io
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Sequence, Set, Tuple

from cocbot.characters.models import Investigator
from cocbot.rulesets import PULP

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
    from cocbot.characters.models import STATUS_DRAFT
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
    from cocbot.characters.models import STATUS_DRAFT
    if inv.status != STATUS_DRAFT and inv.san_starting is not None:
        return int(inv.san_starting)
    start = inv.derived().san_start
    return None if start is None else max(0, int(start) - int(inv.experience_san or 0))


def insanity_at(conn: sqlite3.Connection, inv: Investigator) -> Optional[int]:
    """The sheet's Insane box holds the number the bot enforces: in a campaign, the Sanity lost in the game
    day that makes an indefinite insanity (a fifth of the day's starting Sanity, rounded up: cocbot.campaigns.sanity_day);
    elsewhere a fifth of current Sanity, rounded up (what the day would count if it began now). None: no Sanity, or 0."""
    from cocbot.campaigns.sheet_log import playing_campaign_id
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
    from cocbot.i18n import render
    t = experience.taken(conn, inv)
    name = t.label["en"] if t is not None else str(inv.experience_package)
    note = t.package.note.get("en") if t is not None and t.package.note else None
    return render("sw_k_pdf_package_note" if note else "sw_k_pdf_package", "en", package=name, note=note or "")


def slot_group(key: str, category: Optional[str]) -> str:
    """The named-slot group a skill goes to (FAMILY_SLOT, then CATEGORY_SLOT, else "custom")."""
    from cocbot import specializations as specs
    fam = specs.family_of(key) or (key if specs.is_family(key) else None)
    if fam in FAMILY_SLOT:
        return FAMILY_SLOT[fam]
    return CATEGORY_SLOT.get(category or "", "custom")


def line_name(conn: sqlite3.Connection, key: str, category: Optional[str], plain: str) -> str:
    """A skill's name on a custom line, where nothing printed says its family: the specialization's full name
    ("Language (Swedish)"), a fixed member of a family under that family ("Art/Craft (Forgery)"), else ``plain``."""
    from cocbot import specializations as specs
    full = specs.names_for(conn, [key], "en").get(key)
    if full:
        return full
    family = next((f for f, c in specs.FIXED_CATEGORY.items() if c == category), None)
    return f"{specs.family_name(family)} ({plain})" if family else plain


def more_line(overflow: int, weapons: int, armour: bool, lang: str) -> Optional[Tuple[str, str]]:
    """"More on the bot: 4 skills, 2 weapons, armour" in ``lang`` and in English; None when nothing is left off."""
    from cocbot.i18n import render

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
    from cocbot.characters import sheet_rest as sr
    from cocbot.db.repo_skill_defs import skill_display_names
    from cocbot.occupations.service import skill_bases
    from cocbot.campaigns.creation import hp_in_force       # the hit points the sheet shows
    inv = hp_in_force(conn, inv)
    kind = sheet_kind(inv)
    from cocbot.characters.experience import belief_at_finish
    from cocbot.characters.models import STATUS_DRAFT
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
        from cocbot.ui.pulp_text import talent_display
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
    from cocbot.occupations.service import load_picks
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
            _put_skill(v, part, value_of(key), rows[key][1] or en.get(key, key))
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

def sheets_dir() -> Path:
    from cocbot.config import settings
    return Path(settings.SHEETS_DIR)


def blank_path(kind: str, folder: Optional[Path] = None) -> Path:
    return Path(folder or sheets_dir()) / SHEET_FILES[kind]


def libraries_missing() -> List[str]:
    """The Python packages the filler needs that are not installed."""
    import importlib.util
    return [package for module, package in (("pypdf", "pypdf"), ("fontTools", "fontTools"))
            if importlib.util.find_spec(module) is None]


# --- filling (pypdf, fontTools; docs/PULP.md section 7 for what viewers then do) ---------------------------------

FIELD_FONT = "/LiberationSansNarrow"   # the font the sheets' text fields name
# The smallest size the filler draws text at, in the sheet's points. The sheets are 622.8 x 810 points, so a print on
# A4 or Letter scales them by about 0.96: 7 points here print at about 6.7, the smallest that stays comfortable to read
# (6 and below looked cramped at print size on the rendered sheets). Text that does not fit at this size is cut and
# reported, never drawn smaller.
LINE_FLOOR = 7.0
ELLIPSIS = "…"
# a printed rule is a writing line of a box when it runs across RULE_SPAN of the box's width and leaves RULE_ROOM points
# for letters above it inside the box (the rule under a box's printed heading does not); text sits RULE_GAP points above
# the rule's top edge
RULE_SPAN = 0.6
RULE_ROOM = 8.0
RULE_GAP = 1.2
# the room a single-line value leaves before the box's right edge, where some sheets print a label ("(01%)")
LINE_END = 4.0


class _Box(NamedTuple):
    w: float
    h: float
    size: float                     # from /DA; 0: the sheet leaves the size to the viewer
    multiline: bool
    rules: Tuple[float, ...] = ()   # baselines on the box's printed rules, top first, in box coordinates


@dataclass
class FillResult:
    data: bytes
    unencodable: List[str]          # fields with text the sheet's font cannot draw (no cjk.ttf)
    cut: List[str]                  # fields whose text does not fit even at the smallest size
    shortened: Dict[str, str] = field(default_factory=dict)   # single-line fields cut short -> their full text


class _Metrics:
    """Advance widths and drawable characters of the sheet's embedded field font."""

    def __init__(self, writer=None, tt=None):
        """The sheet's field font (``writer``), or a font already open (``tt``: the CJK font)."""
        from fontTools import ttLib
        if tt is None:
            font = writer._root_object["/AcroForm"]["/DR"]["/Font"][FIELD_FONT].get_object()
            fd = font["/FontDescriptor"].get_object()
            tt = ttLib.TTFont(io.BytesIO(fd["/FontFile2"].get_object().get_data()))
        self.upm = tt["head"].unitsPerEm
        self.hmtx = tt["hmtx"].metrics
        self.cmap = tt.getBestCmap() or {}
        self.mac: Dict[str, str] = {}
        self.glyphs: Set[str] = set()
        for st in tt["cmap"].tables:
            if (st.platformID, st.platEncID) == (1, 0):
                for c, g in st.cmap.items():
                    if g != ".notdef":
                        ch = bytes([c]).decode("mac_roman")
                        self.mac[ch] = g
                        self.glyphs.add(ch)
            elif st.platformID == 3 and st.platEncID == 1:
                self.glyphs |= {chr(c) for c, g in st.cmap.items() if g != ".notdef"}
        head = tt["head"]
        self.leading = (head.yMax - head.yMin) / self.upm     # pypdf's line distance (font bounding box)
        self.ascent = head.yMax / self.upm                    # the highest a letter reaches above its baseline

    def width(self, text: str, size: float) -> float:
        total = 0
        for ch in text:
            g = self.cmap.get(ord(ch)) or self.mac.get(ch)
            total += self.hmtx[g][0] if g in self.hmtx else self.upm
        return total * size / self.upm

    def drawable(self, text: str) -> bool:
        """Every character has a glyph in the font (outside its MacRoman encoding pypdf re-encodes the font itself,
        with fontTools: Polish and the like draw)."""
        return all(ch in self.glyphs or ch in "\r\n" for ch in text)


def _page_rules(writer, page) -> List[Tuple[float, float, float]]:
    """The near-horizontal strokes and slivers the page draws, as (x from, x to, y) in page coordinates: its content
    read operator by operator with the transformation matrix followed, into the forms it draws (the sheets draw their
    rules as thin filled shapes, partly as curves, under many transformations)."""
    from pypdf.generic import ContentStream

    def mul(a, b):
        return (a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3], a[2] * b[0] + a[3] * b[2],
                a[2] * b[1] + a[3] * b[3], a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5])

    def at(mx, x, y):
        return mx[0] * x + mx[2] * y + mx[4], mx[1] * x + mx[3] * y + mx[5]

    out: List[Tuple[float, float, float]] = []

    def paint(path):
        """The path's horizontal edges, less those of a shape that lie below its own top edge by less than RULE_ROOM:
        a rule drawn as an outline (a thin shape of any thickness) is one rule, at its top."""
        flat = [(min(a[0], b[0]), max(a[0], b[0]), max(a[1], b[1]), shape) for a, b, shape in path
                if abs(a[1] - b[1]) < 1.2 and abs(a[0] - b[0]) > 15]
        out.extend((x0, x1, y) for x0, x1, y, shape in flat
                   if not any(s == shape and 1.2 <= y2 - y < RULE_ROOM and min(x1, u1) - max(x0, u0) > 0.5 * (x1 - x0)
                              for u0, u1, y2, s in flat))

    def walk(contents, resources, ctm, depth):
        saved, mx, path, cur, first, shape = [], ctm, [], None, None, 0
        for ops, op in ContentStream(contents, writer).operations:
            op = op.decode("latin-1") if isinstance(op, bytes) else str(op)
            try:
                if op == "q":
                    saved.append(mx)
                elif op == "Q":
                    mx = saved.pop() if saved else ctm
                elif op == "cm":
                    mx = mul(tuple(float(x) for x in ops), mx)
                elif op == "m":
                    cur = first = at(mx, float(ops[0]), float(ops[1]))
                    shape += 1
                elif op in ("l", "c", "v", "y") and cur is not None:
                    nxt = at(mx, float(ops[-2]), float(ops[-1]))
                    path.append((cur, nxt, shape))
                    cur = nxt
                elif op == "h" and cur is not None and first is not None:
                    path.append((cur, first, shape))
                    cur = first
                elif op == "re":
                    x, y, w, h = (float(v) for v in ops)
                    a, b = at(mx, x, y), at(mx, x + w, y + h)
                    shape += 1
                    if abs(a[1] - b[1]) < RULE_ROOM:     # a rule however thick (taller: a box, not a writing line)
                        path.append(((a[0], max(a[1], b[1])), (b[0], max(a[1], b[1])), shape))
                elif op in ("S", "s", "f", "F", "f*", "B", "B*", "b", "b*", "n"):
                    if op in ("s", "b", "b*") and cur is not None and first is not None:
                        path.append((cur, first, shape))      # these close the shape before painting it
                    if op != "n":
                        paint(path)
                    path, cur, first = [], None, None
                elif op == "Do" and resources is not None and depth < 6:
                    xo = (resources.get("/XObject") or {}).get(ops[0])
                    xo = xo.get_object() if xo is not None else None
                    if xo is not None and xo.get("/Subtype") == "/Form":
                        own = tuple(float(v) for v in xo.get("/Matrix", (1, 0, 0, 1, 0, 0)))
                        walk(xo, xo.get("/Resources", resources), mul(own, mx), depth + 1)
            except (ValueError, TypeError, IndexError, KeyError):
                path, cur = [], None             # an operator this reading does not follow: skip its path
    contents = page.get_contents()
    if contents is not None:
        walk(contents, page.get("/Resources"), (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), 0)
    return out


def _box_rules(segments, rect) -> Tuple[float, ...]:
    """The baselines (box coordinates, top first) on the printed rules that are writing lines of the box at ``rect``
    (RULE_SPAN, RULE_ROOM); the two edges of one drawn rule count once."""
    x0, y0, x1, y1 = rect
    ys = sorted((y for a, b, y in segments
                 if min(b, x1) - max(a, x0) >= RULE_SPAN * (x1 - x0) and y0 - 1 <= y <= y1 - RULE_ROOM), reverse=True)
    tops: List[float] = []
    for y in ys:
        if not tops or tops[-1] - y > 2:
            tops.append(y)
    return tuple(round(y - y0 + RULE_GAP, 2) for y in tops)


def _layout(writer) -> Dict[str, _Box]:
    """field -> its first widget's box: size, height, font size from /DA, multiline, and (multiline) the printed rules
    it is written on."""
    out: Dict[str, _Box] = {}
    da_default = writer._root_object["/AcroForm"].get("/DA", "")
    for page in writer.pages:
        segments = None
        for a in page.get("/Annots", []) or []:
            a = a.get_object()
            parent = a["/Parent"].get_object() if "/Parent" in a else a
            nm = a.get("/T") or parent.get("/T")
            if nm in out or (a.get("/FT") or parent.get("/FT")) != "/Tx":
                continue
            r = [float(x) for x in a["/Rect"]]
            rect = (min(r[0], r[2]), min(r[1], r[3]), max(r[0], r[2]), max(r[1], r[3]))
            da = str(a.get("/DA") or parent.get("/DA") or da_default).split()
            size = float(da[da.index("Tf") - 1]) if "Tf" in da else 0.0
            ff = int(a.get("/Ff", parent.get("/Ff", 0)) or 0)
            rules: Tuple[float, ...] = ()
            if ff & 4096:
                if segments is None:
                    try:
                        segments = _page_rules(writer, page)
                    except Exception:     # noqa: BLE001 - a drawing pypdf cannot read: the page as if it had no rules
                        segments = []
                rules = _box_rules(segments, rect)
            out[str(nm)] = _Box(rect[2] - rect[0], rect[3] - rect[1], size, bool(ff & 4096), rules)
    return out


def _wrap(m: _Metrics, text: str, width: float, size: float) -> List[str]:
    """Word-wrap to ``width`` less the margins; a word longer than a line is broken between characters."""
    room = width - 4
    lines = []
    for para in text.splitlines() or [""]:
        cur = ""
        for word in para.split(" "):
            trial = (cur + " " + word) if cur else word
            if m.width(trial, size) <= room:
                cur = trial
                continue
            if cur:
                lines.append(cur)
            cur = word
            while len(cur) > 1 and m.width(cur, size) > room:
                n = max(1, max(i for i in range(1, len(cur) + 1) if m.width(cur[:i], size) <= room or i == 1))
                lines.append(cur[:n])
                cur = cur[n:]
        lines.append(cur)
    return lines


def _capacity(m: _Metrics, box: _Box, size: float) -> int:
    """How many lines the box holds: one on each printed rule; a box without rules, as many as its height takes
    at the font's own line distance."""
    if box.rules:
        return len(box.rules)
    return max(1, int((box.h - 2) // (size * m.leading)))


def _largest(m: _Metrics, box: _Box, size: float) -> float:
    """``size``, or less where the letters would reach the rule above (or the box's top) on a ruled box."""
    if not box.rules:
        return size
    tops = [box.h] + list(box.rules[:-1])
    room = min(t - b for t, b in zip(tops, box.rules)) - RULE_GAP - 0.5
    return max(LINE_FLOOR, min(size, int(room / m.ascent * 2) / 2))


def _fold_map(text: str) -> Tuple[str, List[int]]:
    """The text's lines run together (a list becomes "a; b; c"), for a box with fewer lines than the text has; with,
    for each character of the result and one past its end, where it stands in ``text``."""
    out, where, pos = "", [], 0
    for line in text.splitlines(keepends=True):
        para = line.strip()
        if para:
            start = pos + len(line) - len(line.lstrip())
            if out:
                sep = " " if out[-1] in ".,;:!?。，；：！？" else "; "
                out += sep
                where += [start] * len(sep)
            out += para
            where += list(range(start, start + len(para)))
        pos += len(line)
    return out, where + [len(text)]


def _fold(text: str) -> str:
    return _fold_map(text)[0]


def _ellipsize(m: _Metrics, text: str, width: float, size: float) -> str:
    """``text`` cut to fit ``width`` (less the margins) with an ellipsis, at a word's end where that keeps most of it."""
    mark = ELLIPSIS if m.drawable(ELLIPSIS) else "..."
    room = width - 4
    if m.width(text, size) <= room:
        return text
    n = len(text)
    while n > 0 and m.width(text[:n].rstrip() + mark, size) > room:
        n -= 1
    head = text[:n]
    space = head.rstrip().rfind(" ")
    if space >= 0.6 * n:
        head = head[:space]
    return head.rstrip(" ,;:-") + mark


def _fits(m: _Metrics, text: str, box: _Box, size: float, tail: Optional[str] = None) -> bool:
    """The text fits the box at ``size`` (a multiline box: with ``tail``'s lines after it)."""
    if not box.multiline:
        return m.width(text, size) <= box.w - 4
    lines = _wrap(m, text, box.w, size) + (_wrap(m, tail, box.w, size) if tail else [])
    return len(lines) <= _capacity(m, box, size) and all(m.width(ln, size) <= box.w - 4 for ln in lines)


def _fit(m: _Metrics, text: str, box: _Box, size: float, tail: Optional[str] = None) -> Tuple[str, float, bool]:
    """Word-wrap and shrink in 0.5 pt steps, down to LINE_FLOOR, until the text fits the box: as written, then (a box
    with fewer lines than the text has) its lines run together; else cut at the last whole line, ending in an
    ellipsis: (text drawn, size, fitted). ``tail``: text kept last whatever is cut (its lines count in the box's)."""
    size = _largest(m, box, size)
    tries = [text] + ([_fold(text)] if text.count("\n") and _fold(text) != text else [])
    for t in tries:
        s = size
        while True:
            lines = _wrap(m, t, box.w, s) if t else []
            ends = _wrap(m, tail, box.w, s) if tail else []
            if len(lines) + len(ends) <= _capacity(m, box, s):
                return "\n".join(lines + ends), s, True
            if s <= LINE_FLOOR:
                break
            s = max(LINE_FLOOR, round(s - 0.5, 1))
    ends = _wrap(m, tail, box.w, LINE_FLOOR) if tail else []
    keep = max(0, _capacity(m, box, LINE_FLOOR) - len(ends))
    lines = _wrap(m, tries[-1], box.w, LINE_FLOOR)[:keep]
    if lines:
        mark = ELLIPSIS if m.drawable(ELLIPSIS) else "..."
        lines[-1] = _ellipsize(m, lines[-1] + " " + mark, box.w, LINE_FLOOR)
    return "\n".join(lines + ends), LINE_FLOOR, False


def _fit_line(m: _Metrics, text: str, box: _Box) -> Tuple[str, float, bool]:
    """A single-line value: its own size, or (a size the sheet leaves to the viewer) as large as the box's height takes;
    smaller while it is too wide, down to LINE_FLOOR; at that size cut with an ellipsis. (text drawn, size, fitted);
    size 0: left to pypdf as it is (it fits at the size pypdf gives it). A value too wide is drawn in the font
    whose widths ``m`` measures."""
    room = box.w - 2 - LINE_END           # pypdf starts the text 2 points in
    start = box.size or round(box.h / m.leading, 1)
    if m.width(text, start) <= room:
        return text, 0.0, True            # drawn as the sheet asks, in its own font
    unit = m.width(text, 1.0) or 1.0
    size = max(LINE_FLOOR, int(room / unit * 10) / 10)
    if m.width(text, size) <= room:
        return text, size, True
    return _ellipsize(m, text, room + 4, LINE_FLOOR), LINE_FLOOR, False


def _cjk_lines(text: str, box: _Box, size: float) -> Tuple[List[str], bool]:
    w, h = box[0], box[1]
    per_line = max(1, int((w - 4) // size))
    lines: List[str] = []
    for para in text.splitlines() or [""]:
        lines += [para[i:i + per_line] for i in range(0, len(para), per_line)] or [""]
    fits = len(lines) <= len(box.rules) if box.rules else len(lines) * size * 1.17 <= h - 2
    return lines, fits


def _cjk_size(box: _Box) -> float:
    """The size CJK text starts from: the box's own (at most 12), less on a ruled box where a glyph about 1 em high
    would reach the rule above."""
    size = min(12.0, box.size or 12.0)
    if box.rules:
        tops = [box.h] + list(box.rules[:-1])
        size = max(LINE_FLOOR, min(size, int((min(t - b for t, b in zip(tops, box.rules)) - RULE_GAP - 2) * 2) / 2))
    return size


def _cjk_fit(text: str, box: _Box, mark: str = ELLIPSIS) -> Tuple[str, float, bool]:
    """Break text by character (CJK glyphs are about 1 em wide; pypdf breaks only at spaces) and shrink to fit, down
    to LINE_FLOOR; at that size the lines the box holds (one per rule), the last ending in an ellipsis."""
    size = _cjk_size(box)
    while True:
        lines, ok = _cjk_lines(text, box, size)
        if ok or size <= LINE_FLOOR:
            if not ok:
                keep = len(box.rules) if box.rules else max(1, int((box.h - 2) // (size * 1.17)))
                lines = lines[:keep]
                per_line = max(1, int((box.w - 4) // size))
                lines[-1] = lines[-1][:max(0, per_line - len(mark))] + mark
            return "\n".join(lines), size, ok
        size = max(LINE_FLOOR, size - 0.5)


def _split_flow(text: str, first_fits) -> Tuple[str, str]:
    """The longest head of ``text`` (whole words; single characters for text without spaces) for which
    ``first_fits(head)`` holds, and the rest."""
    if first_fits(text):
        return text, ""
    tokens = re.findall(r"\S+|\s+", text) if (" " in text or "\n" in text) else list(text)
    lo, hi = 0, len(tokens)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if first_fits("".join(tokens[:mid]).rstrip()):
            lo = mid
        else:
            hi = mid - 1
    return "".join(tokens[:lo]).rstrip(), "".join(tokens[lo:]).strip()


def _add_cjk_font(writer, font_path: Path, chars: str) -> str:
    """Subset the TrueType font to ``chars`` and add it to the form's resources as /CJK (pypdf's Font helper)."""
    from fontTools import subset, ttLib
    from pypdf.generic import DictionaryObject, NameObject
    from pypdf.generic._font import Font          # private module of pypdf
    opts = subset.Options()
    opts.name_IDs = ["*"]
    opts.notdef_outline = True
    opts.layout_features = []
    tt = ttLib.TTFont(str(font_path), fontNumber=0)
    sub = subset.Subsetter(opts)
    sub.populate(text="".join(sorted(set(chars) | {" "})))
    sub.subset(tt)
    buf = io.BytesIO()
    tt.save(buf)
    buf.seek(0)
    font = Font.from_truetype_font_file(buf)
    dr = writer._root_object["/AcroForm"].setdefault(NameObject("/DR"), DictionaryObject())
    fonts = dr.setdefault(NameObject("/Font"), DictionaryObject()).get_object()
    font._add_to_writer(writer, fonts, NameObject("/CJK"))
    return "/CJK"


def _vector_ticks(writer, names: Set[str]) -> None:
    """Replace the "on" look of the named check boxes with a drawn tick: the sheet's own is a ZapfDingbats glyph,
    which viewers without that font leave blank."""
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
    for page in writer.pages:
        for a in page.get("/Annots", []) or []:
            a = a.get_object()
            if a.get("/T") not in names or "/AP" not in a:
                continue
            normal = a["/AP"]["/N"]
            old = normal["/Yes"].get_object()
            x0, y0, x1, y1 = [float(x) for x in old["/BBox"]]
            w, h = x1 - x0, y1 - y0
            s = DecodedStreamObject()
            s.set_data((f"q 0 g 0 G {w*0.09:.2f} w 1 J 1 j {w*0.2:.2f} {h*0.52:.2f} m {w*0.42:.2f} {h*0.22:.2f} l "
                        f"{w*0.82:.2f} {h*0.82:.2f} l S Q").encode())
            s.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"),
                      NameObject("/BBox"): old["/BBox"], NameObject("/Resources"): DictionaryObject()})
            normal.get_object()[NameObject("/Yes")] = writer._add_object(s)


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


_LINE_TD = re.compile(rb"^(-?[\d.]+) (-?[\d.]+) Td$", re.M)     # pypdf writes each line's move on its own line


def _place_on_rules(writer, boxes: Dict[str, _Box]) -> None:
    """Move the lines pypdf drew in each named multiline box onto the box's printed rules, one line on each (the
    drawn look only): pypdf spaces lines by the font's own height, which drifts across the rules."""
    for page in writer.pages:
        for a in page.get("/Annots", []) or []:
            a = a.get_object()
            parent = a["/Parent"].get_object() if "/Parent" in a else a
            nm = a.get("/T") or parent.get("/T")
            box = boxes.get(str(nm)) if nm is not None else None
            if box is None or not box.rules or "/AP" not in a:
                continue
            ref = a["/AP"].get("/N")
            stream = ref.get_object() if ref is not None else None
            if stream is None or not hasattr(stream, "get_data"):
                continue
            data = stream.get_data()
            pieces, last, prev_y = [], 0, None
            for i, found in enumerate(_LINE_TD.finditer(data)):
                y = box.rules[min(i, len(box.rules) - 1)]
                if i >= len(box.rules):             # never expected (the text was fitted to the rules): keep spacing
                    y = prev_y - (box.rules[-1] - box.rules[-2] if len(box.rules) > 1 else 14)
                move = (found.group(1) + b" " + f"{y:.3f}".encode()) if i == 0 else \
                    (found.group(1) + b" " + f"{y - prev_y:.3f}".encode())
                pieces += [data[last:found.start()], move, b" Td"]
                last, prev_y = found.end(), y
            if pieces:
                stream.set_data(b"".join(pieces) + data[last:])


def fill(blank: Path, values: SheetValues, cjk_font: Optional[Path] = None) -> FillResult:
    """The blank sheet with ``values`` filled in, as PDF bytes. ``cjk_font``: a TrueType font for text the sheet's
    font cannot draw (None, or no such file: that text is filled anyway and its fields are named in the result)."""
    import logging
    # pypdf warns on every CJK line given with the font that draws it; fontTools on the font tables it drops
    quiet = [logging.getLogger(n) for n in ("pypdf", "fontTools")]
    levels = [q.level for q in quiet]
    for q in quiet:
        q.setLevel(logging.ERROR)
    try:
        return _fill(blank, values, cjk_font)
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


__all__ = ["CJK_FONT_FILE", "FIXED", "FillResult", "SHEET_FILES", "SheetValues", "blank_path", "fill",
           "libraries_missing", "sheet_kind", "sheet_values", "sheets_dir", "slot_group"]
