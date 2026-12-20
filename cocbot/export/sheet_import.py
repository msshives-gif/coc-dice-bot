"""Batch 16, lane I: `/character import`, a form-filled sheet read back into a new draft (docs/CAMPAIGNS.md "Importing
a sheet"; docs/PULP.md section 7 for what it cannot read).

Three parts, each usable alone:

* ``fields_from_pdf``: form values and metadata of an attached PDF, read with pypdf (the library the export already
  uses) from memory: values only, nothing rendered, nothing run, nothing kept. Anything that is not one of the two
  sheets the export fills is refused in words (ImportRefused).
* ``read_fields``: a plain mapping of field name to value, read with the export's own field map
  (cocbot.export.sheet_pdf: FIXED, FIELD_KEY, SLOTS, check_field, BACKSTORY_FIELDS, ...), so the two directions cannot
  drift. No database. Which sheet it is (and so the ruleset) is decided by its fields.
* ``import_sheet``: a new draft written through the services' own writers (create, characteristics, bio, skills,
  occupation, archetype and talents, current values, the rest of the sheet), never straight into the tables, so what
  the bot derives is derived by the bot. A name that matches nothing is a note, never dropped and never guessed.
  ``finish_warnings``: what Review lists for an imported draft and Finish asks once before keeping; the warnings kept go
  to the Keeper as the creation notes do.
"""
from __future__ import annotations

import io
import json
import logging
import re
import sqlite3
from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from cocbot.characters.service import CharacterError, InvalidState
from cocbot.export import sheet_pdf as sp
from cocbot.i18n import Msg, decode_msgs, encode_msgs
from cocbot.pulp.psychic_points import STOP_CODES as PSYCHIC_STOPS

log = logging.getLogger(__name__)

MAX_BYTES = 8 * 1024 * 1024      # the bot's own choice: a filled sheet is far smaller
MAX_FIELDS = 1500                # the two sheets have about 350 text fields and 70 check boxes each
VALUE_MAX = 4000                 # characters read from one field
SHOWN_MAX = 60                   # characters of a typed text quoted back in a note
NAME_SUFFIX = " (imported)"      # a name the player already uses
SKILL_NAME_KEPT = 100             # fx15x, X-2: a ticked unknown skill's name kept for Finish (longer: not a name)
RECORD_MAX = 19000               # fix run FX15I, I-2: the stored record, below migration 133's 20000 with room for Finish
MARKS_SHOWN = 180                # characters of the story box's marks line quoted back

CHARS = ("STR", "CON", "SIZ", "DEX", "APP", "INT", "POW", "EDU")
# which sheet it is: fields only that sheet has (the export's FIXED and SLOTS: the Pulp sheet's four extra skills, its
# archetype and talents boxes; the standard sheet's Anthropology, third language line and fourth custom line)
SIGNATURE = {"pulp": ("investigator_archetype", "investigator_talents", "skill_computer_use", "skill_read_lips"),
             "standard": ("skill_anthropology", "skill_language_other_3", "skill_custom_4")}
COMMON = ("investigator_name", "characteristic_str", "characteristic_edu", "attribute_hit_point_max",
          "skill_spot_hidden", "skill_credit_rating")
CURRENT = {"hp": "attribute_hit_point_current", "mp": "attribute_magic_points_current",
           "san": "attribute_sanity_current", "luck": "attribute_luck_current"}
LUCK_STARTING = "attribute_luck_starting"
# values the sheet prints that the bot derives: compared, never imported (key -> field)
PRINTED = {"hp_max": "attribute_hit_point_max", "mp_max": "attribute_magic_points_max",
           "damage_bonus": "attribute_damage_bonus", "build": "attribute_build", "move": "attribute_move",
           "san_max": "attribute_sanity_max", "san_start": "attribute_sanity_starting"}
# the marks boxes (a campaign's to hold): listed for the Keeper, never imported
MARK_FIELDS = (("attribute_major_wound_check", "b16i_mark_major"), ("attribute_unconsious_check", "b16i_mark_uncon"),
               ("attribute_dying_check", "b16i_mark_dying"),
               ("attribute_sanity_temporary_insanity_check", "b16i_mark_temp"),
               ("attribute_sanity_indefinite_insanity_check", "b16i_mark_indef"))
# a named line's family: a name typed there without its family is read as that family's specialization
SLOT_FAMILY = {"language_other": "language_foreign", "art_craft": "art_craft", "science": "science",
               "fighting": "fighting", "firearms": "firearms", "pilot": "pilot", "survival": "survival"}
WEAPON_PARTS = (("damage", "damage"), ("number_of_attacks", "attacks"), ("range", "weapon_range"), ("ammo", "ammo"),
                ("malfunction", "malfunction"))

# where a note's fix is (apps/discord_bot/review_views.py turns these into buttons)
GO_ALLOC, GO_CREDIT, GO_OCC, GO_ARCH, GO_TALENTS = "alloc", "credit", "occupation", "archetype", "talents"
GO_WEAPONS, GO_BIO, GO_STORY, GO_PACKAGE, GO_CHECK = "weapons", "bio", "story", "package", "check"
GO_CHARS = "chars"                  # FX15I, I-6: the characteristics (Review opens the screen that enters them)
# Review's own errors an imported draft replaces with its own lines (read from the values as they stand, not from
# points: an imported sheet's values were not bought with points) or does not ask for (the occupation's choices only
# matter when values are turned into points)
REPLACED = frozenset({"manual_value", "manual_mythos", "credit_range", "over_max", "pulp_over_limit",
                      "ha_over_cap_review", "picks_missing",
                      # FX15I, I-7: the quick-fire step's own checks read occupation points an import does not hold
                      "b15c_err_unfit", "b15c_err_extra", "b15c_err_unassigned", "b15c_err_spare",
                      "b15c_err_other_occ", "b15c_err_other_boost", "int_overspent",
                      # fx15x, X-3: nor are the +20s (the import holds no interest points); also kept from the notes
                      "b15c_warn_others"})
HARD = frozenset({"enter_characteristics", "sw_p_con_zero", "sw_p_san_zero"}) | PSYCHIC_STOPS


def hard_stops(inv):
    """The Mystic requirement also applies to imports. Other archetypes keep their import warnings."""
    return HARD | {"talent_required_missing"} if inv.archetype_key == "mystic" else HARD


class ImportRefused(Exception):
    """The attachment is not a sheet the bot can read; ``msg`` says what is accepted."""

    def __init__(self, code: str, **params: object) -> None:
        self.msg = Msg(code, **params)
        super().__init__(str(self.msg))


class ImportWarnings(InvalidState):
    """Finish of an imported draft asked without confirming its warnings."""


# --- reading the file -------------------------------------------------------------------------------------------

def _plain(value: object, keep: int = VALUE_MAX) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        value = value[0] if value else ""
    return str(value)[:keep]


def fields_from_pdf(data: bytes) -> Dict[str, str]:
    """The form fields of a PDF held in memory: field name -> its value as text (a check box: its state, "/Yes" or
    "/Off"). Refused (ImportRefused): too big, not a PDF, encrypted, unreadable, or too many fields to be a sheet."""
    if len(data) > MAX_BYTES:
        raise ImportRefused("b16i_too_big", mb=MAX_BYTES // (1024 * 1024))
    if b"%PDF-" not in data[:1024]:
        raise ImportRefused("b16i_not_pdf")
    try:
        from pypdf import PdfReader
    except ImportError:
        raise ImportRefused("b16i_no_library") from None
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise ImportRefused("b16i_encrypted")
        raw = reader.get_fields() or {}
        occupation_key = (reader.metadata or {}).get(sp.OCCUPATION_META)
        belief = (reader.metadata or {}).get(sp.BELIEF_META)
    except ImportRefused:
        raise
    except Exception as e:                  # a damaged or hostile file: a refusal in words, never a traceback
        log.info("an imported PDF could not be read: %s", type(e).__name__)
        raise ImportRefused("b16i_malformed") from None
    if len(raw) > MAX_FIELDS:
        raise ImportRefused("b16i_not_sheet")
    out: Dict[str, str] = {}
    for name, f in raw.items():
        value = f.get("/V") if hasattr(f, "get") else None
        if name not in (sp.OCCUPATION_META, sp.BELIEF_META):
            out[str(name)[:200]] = _plain(value, VALUE_MAX + 1)     # one more, so a cut value is said
    if isinstance(occupation_key, str) and len(occupation_key) <= 200:
        out[sp.OCCUPATION_META] = occupation_key
    if isinstance(belief, str) and belief in ("0", "1"):
        out[sp.BELIEF_META] = belief
    return out


# --- reading the fields (no database) ---------------------------------------------------------------------------

@dataclass
class Line:
    """One skill line of the sheet."""
    part: str                   # the export's field part ("spot_hidden", "science_2", "custom_1")
    group: Optional[str]        # its SLOTS group (a named line); None: a fixed line
    name: str                   # the name typed on a named line ("" on a fixed line)
    value: Optional[int]
    ticked: bool


@dataclass
class SheetRead:
    kind: str                                            # "standard" | "pulp"
    name: str = ""
    bio: Dict[str, str] = field(default_factory=dict)    # occupation, age, pronouns, birthplace, residence (as typed)
    chars: Dict[str, int] = field(default_factory=dict)
    current: Dict[str, int] = field(default_factory=dict)        # hp, mp, san, luck
    luck_starting: Optional[int] = None
    printed: Dict[str, str] = field(default_factory=dict)        # PRINTED key -> what the sheet says
    lines: List[Line] = field(default_factory=list)
    own_language: str = ""
    weapons: List[Dict[str, object]] = field(default_factory=list)
    backstory: Dict[str, str] = field(default_factory=dict)
    key_connection: Optional[str] = None
    story: str = ""
    gear: str = ""
    cash: str = ""
    assets: str = ""
    archetype: str = ""
    talents: List[str] = field(default_factory=list)
    marks: List[str] = field(default_factory=list)       # MARK_FIELDS codes of the boxes ticked
    story_marks: List[str] = field(default_factory=list)  # FX15I, I-4: the marks lines the export wrote in the story
    package: str = ""                                    # the bot's own experience package line found in the story
    unreadable: List[Tuple[str, str]] = field(default_factory=list)     # (where, text) not a number
    # lane B16 P2: what the bot changed or did not read, each said (fields longer than VALUE_MAX, weapon rows filled
    # but unnamed, the fellow investigators' boxes, the spending level as typed)
    cut: List[str] = field(default_factory=list)
    weapons_unnamed: List[Tuple[int, str]] = field(default_factory=list)
    fellows: List[str] = field(default_factory=list)
    spending: str = ""
    arithmetic: List[str] = field(default_factory=list)  # halves and fifths that do not follow their value
    occupation_key: str = ""
    believer: Optional[bool] = None


def place(fld: str) -> str:
    """Where a field is on the sheet, in a few words (English, as the sheet is)."""
    return re.sub(r"^(skill|investigator|attribute|background|resources|characteristic)_", "", fld).replace("_", " ")


def is_on(value: object) -> bool:
    return str(value or "").strip().lstrip("/").casefold() not in ("", "off", "no", "false", "0")


def kind_of(fields: Mapping[str, object]) -> Optional[str]:
    """"pulp" or "standard" by the fields the file has (SIGNATURE, COMMON); None: neither sheet."""
    names = set(fields)
    if not set(COMMON) <= names:
        return None
    if set(SIGNATURE["pulp"]) <= names:
        return "pulp"
    if set(SIGNATURE["standard"]) <= names:
        return "standard"
    return None


def _text(fields: Mapping[str, object], name: str) -> str:
    return " ".join(_plain(fields.get(name)).split()) if name in fields else ""


def _para(fields: Mapping[str, object], name: str) -> str:
    return _plain(fields.get(name)).strip()


def _join_flow(fields: Mapping[str, object], names: Sequence[str]) -> str:
    """Text the export ran over two boxes (sheet_pdf._split_flow cuts at a space, or between characters in text
    without spaces), put back together."""
    parts = [_para(fields, n) for n in names]
    parts = [p for p in parts if p]
    if len(parts) < 2:
        return parts[0] if parts else ""
    # lane B16 P2: the export cuts between characters only in text without spaces (Chinese); text a player typed into
    # each box is joined with a space, never run together
    out = parts[0]
    for p in parts[1:]:
        out += "" if _cjk(out[-1]) and _cjk(p[0]) else " "
        out += p
    return out


def _cjk(ch: str) -> bool:
    n = ord(ch)
    return 0x2E80 <= n <= 0x9FFF or 0xF900 <= n <= 0xFAFF or 0xFF00 <= n <= 0xFFEF


def read_fields(fields: Mapping[str, object]) -> SheetRead:
    """The sheet as the bot reads it from ``fields`` (field name -> value). Refused (ImportRefused) when the
    fields are not those of one of the two sheets."""
    kind = kind_of(fields)
    if kind is None:
        raise ImportRefused("b16i_not_sheet")
    r = SheetRead(kind)
    r.cut = [place(str(k)) for k, v in fields.items() if isinstance(v, str) and len(v) > VALUE_MAX]

    def num(name: str) -> Optional[int]:
        raw = _text(fields, name)
        if not raw:
            return None
        m = re.fullmatch(r"([+-]?\d{1,4})\s*%?", raw)
        if m is None:
            r.unreadable.append((place(name), raw[:SHOWN_MAX]))
            return None
        return int(m.group(1))

    def parts_follow(name: str, value: Optional[int]) -> None:
        if value is None:
            return
        for suffix, div in (("half", 2), ("fifth", 5)):
            shown = _text(fields, f"{name}_{suffix}")
            if shown and re.fullmatch(r"[+-]?\d{1,4}", shown) and int(shown) != value // div:
                r.arithmetic.append(place(f"{name}_{suffix}"))

    r.name = _text(fields, "investigator_name")
    r.occupation_key = _text(fields, sp.OCCUPATION_META)
    r.believer = {"0": False, "1": True}.get(_text(fields, sp.BELIEF_META))
    birth, home = ("investigator_residence", "investigator_birthplace") if kind == "pulp" else \
        ("investigator_birthplace", "investigator_residence")          # the Pulp sheet's two are printed swapped
    for key, fld in (("occupation", "investigator_occupation"), ("age", "investigator_age"),
                     ("pronouns", "investigator_gender"), ("birthplace", birth), ("residence", home)):
        if _text(fields, fld):
            r.bio[key] = _text(fields, fld)
    for c in CHARS:
        fld = f"characteristic_{c.lower()}"
        v = num(fld)
        if v is not None:
            r.chars[c] = v
        parts_follow(fld, v)
    for key, fld in CURRENT.items():
        v = num(fld)
        if v is not None:
            r.current[key] = v
    r.luck_starting = num(LUCK_STARTING)
    for key, fld in PRINTED.items():
        if _text(fields, fld):
            r.printed[key] = _text(fields, fld)

    # skills: the fixed lines, then the named ones, by the export's own map
    for part in sp.FIXED[kind]:
        fld = f"skill_{part}"
        v = num(fld)
        parts_follow(fld, v)
        box = sp.check_field(part)
        r.lines.append(Line(part, None, "", v, bool(box) and is_on(fields.get(box))))
    r.own_language = _text(fields, "skill_language_own_name")
    for group in sp.SLOTS:
        for part in sp.slot_parts(kind, group):
            fld = f"skill_{part}"
            name, v = _text(fields, f"{fld}_name"), num(fld)
            box = sp.check_field(part)
            ticked = bool(box) and is_on(fields.get(box))
            if not name and v is None and not ticked:
                continue
            parts_follow(fld, v)
            r.lines.append(Line(part, group, name, v, ticked))

    for i in range(1, sp.WEAPON_ROWS + 1):
        p = f"weapon_{i}"
        name = _text(fields, f"{p}_name")
        if not name:                        # lane B16 P2: a filled row without a name is said, naming the row
            filled = [_text(fields, f) for f in (p, *(f"{p}_{s}" for s, _ in WEAPON_PARTS))]
            if any(filled):
                r.weapons_unnamed.append((i, _short(" / ".join(x for x in filled if x))))
            continue
        w: Dict[str, object] = {"row": i, "name": name, "value": num(p)}
        for suffix, key in WEAPON_PARTS:
            if _text(fields, f"{p}_{suffix}"):
                w[key] = _text(fields, f"{p}_{suffix}")
        r.weapons.append(w)

    for key, fld in sp.BACKSTORY_FIELDS.items():
        text = _para(fields, fld)
        if text.startswith("* "):           # the export stars the key connection (sweep P)
            text = text[2:].strip()
            if r.key_connection is None and text:
                r.key_connection = key
        if text:
            r.backstory[key] = text
    r.story = _strip_bot_lines(r, _join_flow(fields, sp.STORY_FIELDS))
    r.gear = _join_flow(fields, sp.GEAR_FIELDS)
    r.cash, r.assets = _text(fields, "resources_cash"), _text(fields, "resources_assets")
    if kind == "pulp":
        r.archetype = _text(fields, "investigator_archetype")
        r.talents = talent_texts(_para(fields, "investigator_talents"))
    # lane B16 P2: boxes the import does not read, said when filled
    r.fellows = [n for n in (_text(fields, f"associates_{who}_{i}_name") for who in ("character", "player")
                             for i in range(1, sp.FELLOW_ROWS + 1)) if n]
    r.spending = _text(fields, "resources_spending_level")
    r.marks = [code for fld, code in MARK_FIELDS if is_on(fields.get(fld))]
    return r


def talent_texts(box: str) -> List[str]:
    """Lane B16 P2: the Talents box as one text per talent. The export writes one a line ("Gadget: Jet Pack, Lucky");
    on a line, commas and semicolons separate talents only before a choice's colon: what follows the colon is that
    talent's choice, whole (a choice that may hold another talent's name is warned of: _talents)."""
    out: List[str] = []
    for line in box.splitlines():
        line = " ".join(line.split())
        head, colon, choice = line.partition(":")
        parts = [p.strip() for p in re.split(r"[;,]", head)]
        if colon:
            parts[-1] = f"{parts[-1]}: {choice.strip()}"
        out += [p for p in parts if p]
    return out


def _prefix(code: str) -> str:
    from cocbot.i18n import CATALOG
    return CATALOG[code][0].split("{", 1)[0]


def _strip_bot_lines(r: SheetRead, story: str) -> str:
    """The story box less the paragraphs the export writes there itself (the marks held or carried, the experience
    package): those are the bot's, read again from the campaign or the package, never from the sheet."""
    keep = []
    for para in re.split(r"\n\s*\n", story):
        text = para.strip()
        if not text:
            continue
        if any(text.startswith(_prefix(c)) for c in ("b14m_pdf_marks", "b14m_pdf_carried")):
            r.story_marks.append(text)          # FX15I, I-4: listed for the Keeper as ticked boxes are
            continue
        if text.startswith(_prefix("sw_k_pdf_package")):
            r.package = text[len(_prefix("sw_k_pdf_package")):].split(".", 1)[0].strip()[:SHOWN_MAX]
            continue
        keep.append(text)
    return "\n\n".join(keep)


# --- writing the draft ------------------------------------------------------------------------------------------

@dataclass
class ImportResult:
    investigator: object                     # the new draft (characters.models.Investigator)
    notes: List[Msg]                         # what the reply and Review list
    taken_name: Optional[str] = None         # the sheet's name, when the player already has one so named


def _short(text: object) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= SHOWN_MAX else s[: SHOWN_MAX - 1] + "…"


def _reason(e: Exception) -> object:
    payload = e.args[0] if e.args else str(e)
    return payload if isinstance(payload, Msg) else str(payload)


def record(inv) -> Dict[str, object]:
    """The import's record of an investigator (migration 133); {} for one not imported."""
    raw = getattr(inv, "imported_sheet", None)
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _free_name(svc, actor_id: object, wanted: str) -> Tuple[str, Optional[str]]:
    """(the draft's name, the sheet's name when it was taken already): never overwrite, never refuse for a name."""
    from cocbot.characters.service import NAME_MAX, copy_name
    from cocbot.db import repo_investigators as repo
    base = wanted[:NAME_MAX].strip()
    if not repo.name_taken(svc.conn, str(actor_id), base):
        return base, None
    for n in range(1, 100):
        suffix = NAME_SUFFIX if n == 1 else f" (imported {n})"
        name = copy_name(base, suffix)
        if not repo.name_taken(svc.conn, str(actor_id), name):
            return name, base
    return copy_name(base, f" (imported {svc.conn.execute('SELECT abs(random()) % 100000').fetchone()[0]})"), base


def import_sheet(conn: sqlite3.Connection, actor_id: object, read: SheetRead) -> ImportResult:
    """A new draft from ``read``, written through the services' writers in the order they need (the archetype before
    the characteristics, so the core is not marked as unrolled; talents before skills, so a talent's starting skill is
    its base; skills before the occupation, as hand-entered values are only taken before one). Each refusal becomes a
    note naming what, where and what to do; the rest goes on. The create itself is refused as /character create is
    (too many investigators).

    Fix run FX15I, I-2: the whole import is one transaction (cocbot.pulp.one_tx): each writer's own refusal undoes only
    its own writes and becomes a note; anything else rolls everything back, so either the draft exists complete with
    its notes or nothing was written."""
    from cocbot.pulp.one_tx import one_tx
    with one_tx(conn) as tx:
        return _import(tx, actor_id, read)


def _import(conn, actor_id: object, read: SheetRead) -> ImportResult:
    from cocbot.characters.service import InvestigatorService, ValidationError, _clean_name
    from cocbot.pulp.one_tx import one_tx
    from cocbot.rulesets import COC7E, PULP
    svc = InvestigatorService(conn)
    notes: List[Tuple[str, Msg]] = []

    def note(go: Optional[str], code: str, **params: object) -> None:
        notes.append((go or "", Msg(code, **params)))

    from cocbot.characters.service import NAME_MAX
    wanted = read.name[:NAME_MAX].strip()
    try:
        _clean_name(wanted)
    except ValidationError as e:
        if wanted:                          # a name the bot cannot take (only digits): said, not dropped silently
            note(GO_BIO, "b16i_n_refused", where="name", reason=_reason(e))
        wanted = ""
    if not wanted:
        from cocbot.i18n import render
        wanted = render("b16i_default_name", "en")
        if not read.name.strip():
            note(GO_BIO, "b16i_n_noname", name=wanted)
    name, taken = _free_name(svc, actor_id, wanted)
    inv = svc.create(actor_id, name, ruleset=PULP if read.kind == "pulp" else COC7E)
    iid = inv.id
    rec: Dict[str, object] = {"kind": read.kind, "printed": read.printed, "ticks": [], "notes": [], "go": []}
    _save_record(svc, actor_id, iid, rec)

    def attempt(go: Optional[str], where: str, fn, *args, **kwargs):
        try:
            with one_tx(conn):              # a savepoint: a refusal undoes this writer's writes only
                return fn(*args, **kwargs)
        except CharacterError as e:
            note(go, "b16i_n_refused", where=where, reason=_reason(e))
            return None

    for where, text in read.unreadable:
        note(None, "b16i_n_value", where=where, text=text)
    # lane B16 P2: a value the bot keeps shorter than the sheet has it is said
    if len(" ".join(read.name.split())) > NAME_MAX:
        note(GO_BIO, "b16p2_n_cut", where="name", n=len(" ".join(read.name.split())), max=NAME_MAX,
             text=_short(wanted))
    for where in read.cut:
        if where != "name":
            note(None, "b16p2_n_cut", where=where, n=f"{VALUE_MAX}+", max=VALUE_MAX, text="…")
    for row, text in read.weapons_unnamed:
        note(GO_WEAPONS, "b16p2_n_weapon_unnamed", row=row, text=text)
    if read.fellows:
        note(None, "b16p2_n_fellows", text=_short(", ".join(read.fellows)))

    # the archetype first (Pulp)
    if read.kind == "pulp" and read.archetype:
        _archetype(conn, actor_id, iid, read.archetype, note, attempt)

    believer = read.believer
    if believer is None:
        from cocbot.characters.experience import belief_at_finish
        believer = belief_at_finish(conn, svc.get(actor_id, iid))
        state = Msg("fx17c3_believer" if believer else "fx17c3_nonbeliever")
        notes.insert(0, ("", Msg("fx17y_assumed", state=state)))
    else:
        rec["believer"] = believer

    # characteristics and Luck, each within the bot's range
    from cocbot.mechanics import generation
    chars: Dict[str, object] = {}
    for c, v in read.chars.items():
        top = generation.characteristic_max(c, True)      # batch 16 N-3: POW and SIZ above 99 read back
        if generation.CHARACTERISTIC_MIN <= v <= top:
            chars[c] = v
        else:
            note(None, "b16i_n_range", where=c, value=v, lo=generation.CHARACTERISTIC_MIN, hi=top)
    luck = read.current.get("luck")
    if luck is not None:
        if generation.LUCK_MIN <= luck <= generation.LUCK_MAX:
            chars["LUCK"] = luck
        else:
            note(None, "b16i_n_range", where="Luck", value=luck, lo=generation.LUCK_MIN, hi=generation.LUCK_MAX)
    if chars:
        attempt(None, "characteristics", svc.set_characteristics, actor_id, iid, chars)

    # the personal details (the occupation comes after the skills)
    for key in ("age", "pronouns", "birthplace", "residence"):
        if read.bio.get(key):
            attempt(GO_BIO, key, svc.update_bio, actor_id, iid, **{key: read.bio[key]})
    if read.kind != "pulp":
        _skip_age(svc, actor_id, iid)

    # Talents can set skill bases. Their choices can depend on the skills the draft holds.
    choices = _talents(conn, actor_id, iid, read.talents, note, attempt) if read.kind == "pulp" and read.talents else []

    # skills
    from cocbot.characters.service import sheet_values
    with sheet_values():                # fix FX16N, N-3: the sheet's own values pass the new-skill gates; later edits do not
        ticks, ticks_named = _skills(conn, svc, actor_id, iid, read, note, attempt)
    if choices:
        _talent_choices(conn, actor_id, iid, choices, attempt)

    # the occupation
    if read.bio.get("occupation"):
        _occupation(conn, svc, actor_id, iid, read.bio["occupation"], read.kind, note, attempt, read.occupation_key)

    # current hit points, magic points and Sanity (Luck went with the characteristics)
    pending = _current(svc, actor_id, iid, read, note, attempt)

    # the rest of the sheet
    _rest(conn, actor_id, iid, read, note, attempt)

    if read.arithmetic:
        note(None, "b16i_n_arith", fields=", ".join(read.arithmetic[:8]) + (" …" if len(read.arithmetic) > 8 else ""))
    if read.marks:
        from cocbot.i18n import render
        note(None, "b16i_n_marks", marks={c: ", ".join(render(m, c) for m in read.marks) for c in ("en", "zh")})
    for text in read.story_marks:           # FX15I, I-4: the export's own marks line, as the sheet has it (English)
        note(None, "fx15i_n_story_marks", text=_short_to(text, MARKS_SHOWN))
    if read.package:
        note(GO_PACKAGE, "b16i_n_package", text=read.package)

    rec["ticks"] = ticks
    if ticks_named:
        rec["ticks_named"] = ticks_named
    rec["luck_starting"] = read.luck_starting
    rec["current"] = pending
    rec["notes"] = json.loads(encode_msgs([m for _, m in notes]) or "[]")
    rec["go"] = [g for g, _ in notes]
    _save_record(svc, actor_id, iid, rec, believer)
    return ImportResult(svc.get(actor_id, iid), [m for _, m in notes], taken)


def _save_record(svc, actor_id: object, iid: int, rec: Mapping[str, object], believer: Optional[bool] = None) -> None:
    with svc.writing(actor_id, iid) as inv:
        changes: Dict[str, object] = {"imported_sheet": record_text(rec)}
        if believer is not None:
            changes["believer"] = int(believer)
        svc._write(inv, changes)


def _short_to(text: object, n: int) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def record_text(rec: Mapping[str, object]) -> str:
    """Fix run FX15I, I-2: the record as stored, always within RECORD_MAX (migration 133 allows 20000; the rest is
    Finish's room): a printed value is cut to SHOWN_MAX (it is compared, and no derived value is longer), then the last
    notes give way, counted in "cut" (Review lists the count: stored_notes)."""
    rec = dict(rec)
    rec["printed"] = {str(k)[:40]: _short(v) for k, v in dict(rec.get("printed") or {}).items()}
    text = json.dumps(rec, ensure_ascii=False)
    while len(text) > RECORD_MAX and rec.get("notes"):
        rec["notes"], rec["go"] = list(rec["notes"])[:-1], list(rec.get("go") or [])[:-1]
        rec["cut"] = int(rec.get("cut") or 0) + 1
        text = json.dumps(rec, ensure_ascii=False)
    if len(text) > RECORD_MAX:              # nothing left to drop but the bot's own parts: keep the kind and count
        text = json.dumps({"kind": rec.get("kind"), "believer": rec.get("believer"),
                           "notes": [], "go": [], "cut": int(rec.get("cut") or 0)},
                          ensure_ascii=False)
    return text


def _skip_age(svc, actor_id: object, iid: int) -> None:
    """A standard 7e sheet's characteristics already hold what its age did: the Age step is recorded as skipped (the
    writer the Age step's own Skip uses), so it is not asked again; Review shows it as a note."""
    from cocbot.characters import age as age_rules
    inv = svc.get(actor_id, iid)
    try:
        if inv.is_complete and age_rules.status(svc.conn, inv) == age_rules.PENDING:
            svc.skip_age(actor_id, iid)
    except CharacterError:
        pass


def _archetype(conn, actor_id, iid, text, note, attempt) -> None:
    from cocbot.pulp import data as pulp_data
    from cocbot.pulp.service import PulpService
    want = re.sub(r"[^a-z0-9]+", "", text.casefold())
    found = [a for a in pulp_data.archetypes().values()
             if want in (re.sub(r"[^a-z0-9]+", "", a.name.casefold()), re.sub(r"[^a-z0-9]+", "", a.key))]
    if not found:
        note(GO_ARCH, "b16i_n_archetype", text=_short(text))
        return
    arch = found[0]
    if len(arch.core) != 1:          # the sheet does not say which: the player chooses (never guessed)
        note(GO_ARCH, "b16i_n_core", archetype=arch.name, options=" / ".join(arch.core))
        return
    attempt(GO_ARCH, "archetype", PulpService(conn).set_archetype, actor_id, iid, arch.key)


def _talents(conn, actor_id, iid, texts, note, attempt) -> List[Tuple[str, str]]:
    from cocbot.pulp import data as pulp_data
    from cocbot.pulp import rules as pulp_rules
    from cocbot.pulp.service import PulpService
    known = pulp_data.talents()
    keys: List[str] = []
    choices: List[Tuple[str, str]] = []
    for text in texts:
        head, _, choice = text.partition(":")       # the export writes a made choice as "Talent: choice" (lane Hc)
        key = pulp_rules.talent_key_for(text, known) or pulp_rules.talent_key_for(head, known)
        others = [k for k in (pulp_rules.talent_key_for(p, known) for p in re.split(r"[;,]", choice)) if k]
        if key is not None and others:  # lane B16 P2: "Gadget: Jet Pack, Lucky": kept whole as the choice, and said
            note(GO_TALENTS, "b16p2_n_talent_choice", talent=known[key].name, text=_short(choice.strip()),
                 other=", ".join(known[k].name for k in others))
        if key is None:
            insane = pulp_rules.talent_key_for(text, pulp_rules.insane_talents()) or \
                pulp_rules.talent_key_for(head, pulp_rules.insane_talents())
            note(None if insane else GO_TALENTS, "b16i_n_insane" if insane else "b16i_n_talent", text=_short(text))
            continue
        if key in keys:
            continue
        keys.append(key)
        if choice.strip() and key != pulp_rules.talent_key_for(text, known):
            choices.append((key, choice.strip()))
    if not keys:
        return []
    pulp = PulpService(conn)
    if attempt(GO_TALENTS, "talents", pulp.set_creation_talents, actor_id, iid, keys, len(keys)) is None:
        return []
    return choices


def _talent_choices(conn, actor_id, iid, choices, attempt) -> None:
    from cocbot.db.repo_skill_defs import resolve_skill
    from cocbot.pulp import data as pulp_data
    from cocbot.pulp.service import PulpService
    known = pulp_data.talents()
    pulp = PulpService(conn)
    for key, choice in choices:
        value = choice
        sd = resolve_skill(choice, conn=conn)
        if sd is not None and sd.key in pulp.choice_options(key, iid):
            value = sd.key
        attempt(GO_TALENTS, f"talents: {known[key].name}", pulp.set_talent_choice, actor_id, iid, key, value)


def _skills(conn, svc, actor_id, iid, read: SheetRead, note, attempt) -> Tuple[List[str], List[str]]:
    """Every skill line: a value that is not the skill's base is written as a hand-entered value (``set_skill``), a
    named line through the name matching set_skill already has (either language; a name on a family's line is that
    family's specialization). The improvement ticks are returned (kept for Finish: a draft holds none), with the names of
    ticked skills the bot does not hold (fx15x, X-2)."""
    from cocbot import specializations as specs
    from cocbot.db.repo_skill_defs import resolve_skill
    from cocbot.occupations.service import creation_bases
    bases = creation_bases(conn, svc.get(actor_id, iid))
    ticks: List[str] = []
    unheld: List[str] = []                  # fx15x, X-2: ticked skills the bot does not hold, by the sheet's name
    for line in read.lines:
        where = place(f"skill_{line.part}")
        if line.group is None:
            key = sp.FIELD_KEY.get(line.part, line.part)
            named = _own_name(conn, read.own_language) if key == specs.OWN_LANGUAGE and read.own_language else None
            if named is not None:           # "Language (Own) (English)": names it, with its value when not the base
                value = None if line.value is None or line.value == bases.get(key) else line.value
                attempt(GO_ALLOC, where, svc.set_skill, actor_id, iid, named, value)
            elif line.value is not None and line.value != int(bases.get(key) or 0):
                attempt(GO_ALLOC, where, svc.set_skill, actor_id, iid, key, line.value)
            if line.ticked:
                ticks.append(key)
            continue
        if not line.name:
            note(GO_ALLOC, "b16i_n_unnamed", where=where, value=line.value if line.value is not None else "—")
            continue
        text = line.name
        family = SLOT_FAMILY.get(line.group)
        bare = resolve_skill(line.name, conn=conn)
        whole = f"{specs.family_name(family)} ({line.name})" if family else None
        if whole is not None:
            # lane B16 P2: a name on a family's line is read whole first ("Psychology" on a Science line is Science
            # (Psychology), as the export writes it); the bare name only when the whole one is no skill and the bare
            # one is that line's own (a full "Language (Latin)" typed on the line)
            if resolve_skill(whole, conn=conn) is not None:
                text = whole
            elif bare is None and specs.parse_name(conn, line.name) is None:
                text = whole
            elif bare is not None and _slot_of(conn, bare.key) != line.group and \
                    specs.parse_name(conn, whole) is not None:
                text = whole
        if resolve_skill(text, conn=conn) is None and specs.parse_name(conn, text) is None:
            note(GO_ALLOC, "fx15x_n_skill_ticked" if line.ticked else "b16i_n_skill", text=_short(line.name),
                 where=where, value=line.value if line.value is not None else "—")
            if line.ticked:                 # fx15x, X-2: kept by name, set at Finish if the draft holds it by then
                unheld.append(line.name[:SKILL_NAME_KEPT])
            continue
        if _would_define(conn, text):       # FX15I, I-1: a definition is shared; an import writes only its draft
            note(GO_ALLOC, "fx15x_n_new_skill_ticked" if line.ticked else "fx15i_n_new_skill", text=_short(text),
                 where=where, value=line.value if line.value is not None else "—")
            if line.ticked:
                unheld.append(text[:SKILL_NAME_KEPT])
            continue
        if line.value is not None:
            if attempt(GO_ALLOC, f"{where} ({_short(line.name)})", svc.set_skill, actor_id, iid, text,
                       line.value) is None:
                continue
        sd = resolve_skill(text, conn=conn)
        if sd is None:
            note(GO_ALLOC, "b16i_n_skill", text=_short(line.name), where=where,
                 value=line.value if line.value is not None else "—")
            continue
        if line.ticked:
            ticks.append(sd.key)
    return list(dict.fromkeys(ticks)), list(dict.fromkeys(unheld))


def _slot_of(conn, key: str) -> str:
    row = conn.execute("SELECT category_key FROM skill_defs WHERE key = ?", (key,)).fetchone()
    return sp.slot_group(key, row[0] if row else None)


def _would_define(conn, text: str) -> bool:
    """Whether saving a value under this name would define a new specialization or custom skill (shared with every
    player once defined: cocbot.specializations), read as the writer reads it; a name the writer refuses is left to its
    refusal."""
    from cocbot import specializations as specs
    from cocbot.characters.service import ValidationError
    from cocbot.db.repo_skill_defs import resolve_skill
    if resolve_skill(text, conn=conn) is not None:
        return False
    parsed = specs.parse_name(conn, text)
    if parsed is None:
        return False
    try:
        return not specs.prepare(conn, *parsed)[2]
    except ValidationError:
        return False


def _own_name(conn, label: str) -> Optional[str]:
    """"Language (Own) (English)" in the catalogue's own English name for Language (Own)."""
    row = conn.execute("SELECT i.name FROM skill_def_i18n i JOIN skill_defs sd ON sd.skill_id = i.skill_id "
                       "WHERE sd.key = 'language_own' AND i.lang = 'en'").fetchone()
    return f"{row[0]} ({label})" if row else None


def _occupation(conn, svc, actor_id, iid, text, kind, note, attempt, occupation_key) -> None:
    """The occupation through the catalogue's own name matching (either language, the books' other names); a title
    the export wrote as "Title (rules: Occupation)" keeps the title. No match: the typed title is kept and noted."""
    from cocbot.characters.service import NotFound
    from cocbot.occupations import catalogue
    from cocbot.occupations.service import CreationService
    from cocbot.rulesets import COC7E, PULP
    ruleset = PULP if kind == "pulp" else COC7E
    title, rules = text, text
    m = re.fullmatch(r"(.+?)\s*[(（](?:rules|规则)\s*[:：]\s*(.+)[)）]", text)
    if m:
        title, rules = m.group(1).strip(), m.group(2).strip()
        rules = re.sub(r"\s*\[[^\]]*\]$", "", rules)       # an era or homebrew tag
    # Treat metadata as a hint only among visible entries matching the field as it reads now.
    entries = catalogue.search(conn, actor_id, "", 1000, ruleset=ruleset)
    exact = [o for o in entries if rules.casefold() in (o.name_en.casefold(), (o.name_zh or "").casefold())]
    occ = next((o for o in exact if sp.occupation_ref(o) == occupation_key), None)
    if occ is None and exact:
        occ = exact[0]
        standard = next((o for o in exact if not o.is_homebrew and o.era != catalogue.PULP_ERA), None)
        if occ.era == catalogue.PULP_ERA and standard:
            from cocbot.i18n import occupation_name
            note(GO_OCC, "fx17a3_lists", selected=occ.id,
                 pulp={lang: occupation_name(occ, lang) for lang in ("en", "zh")},
                 standard={lang: occupation_name(standard, lang) for lang in ("en", "zh")})
        group = catalogue.group_keys(rules)
        if group and any(o.key in group and o.id != occ.id for o in entries):
            note(GO_OCC, "fx17a3_group", selected=occ.id, entry=occ.name_en)
    try:
        if occ is None:
            occ = catalogue.find(conn, actor_id, rules, ruleset=ruleset)
    except NotFound as e:
        attempt(GO_BIO, "occupation", svc.update_bio, actor_id, iid, occupation=title)
        note(GO_OCC, "b16i_n_occupation_which", text=_short(text), reason=_reason(e))
        return
    if occ is None:
        attempt(GO_BIO, "occupation", svc.update_bio, actor_id, iid, occupation=title)
        note(GO_OCC, "b16i_n_occupation", text=_short(text))
        return
    if m:
        attempt(GO_BIO, "occupation", svc.update_bio, actor_id, iid, occupation=title)
    attempt(GO_OCC, "occupation", CreationService(conn).set_occupation, actor_id, iid, str(occ.id))


def _current(svc, actor_id, iid, read: SheetRead, note, attempt) -> Dict[str, int]:
    """The sheet's current hit points, magic points and Sanity where they fit the draft now; returned: those that do
    not fit yet (no maximum yet, as when a characteristic was not imported, or outside it), kept in the record. Fix run
    FX15I, I-3: Review lists each (current_lines), and Finish keeps it as typed if the corrected draft fits it."""
    inv = svc.get(actor_id, iid)
    d = inv.derived()
    values: Dict[str, object] = {}
    pending: Dict[str, int] = {}
    for key, maximum, label in (("hp", d.hp_max, "HP"), ("mp", d.mp_max, "MP"), ("san", d.san_max, "SAN")):
        v = read.current.get(key)
        if v is None:
            continue
        if maximum is None or not 0 <= v <= maximum:
            pending[key] = v
            continue
        if key == "san":
            from cocbot.characters.service import starting_sanity
            start = starting_sanity(inv)
            if start is not None and v == min(start, maximum):
                continue                    # what a blank box follows already
        elif v == maximum:
            continue
        values[key] = v
    if values and attempt(None, "current values", svc.set_resources, actor_id, iid, **values) is None:
        pending.update({k: int(v) for k, v in values.items()})
    return pending


# FX15I, I-3: key -> (the stored column, the derived maximum, the label)
CURRENT_COLS = {"hp": ("hp_current", "hp_max", "HP"), "mp": ("mp_current", "mp_max", "MP"),
                "san": ("san_current", "san_max", "SAN")}


def _current_kept(inv) -> Dict[str, int]:
    """The sheet's current values Finish writes as typed: not applied at the import, the draft's own box still blank
    (following its maximum or starting value: the player has not typed another), and inside the maximum now."""
    d = inv.derived()
    out: Dict[str, int] = {}
    for key, v in dict(record(inv).get("current") or {}).items():
        if key not in CURRENT_COLS or not isinstance(v, int):
            continue
        col, mx, _ = CURRENT_COLS[key]
        maximum = getattr(d, mx)
        top = _kept_top(key, maximum)
        if getattr(inv, col) is None and maximum is not None and 0 <= v <= top and getattr(inv, key) != v:
            out[col] = v
    return out


def _kept_top(key: str, maximum: Optional[int]) -> Optional[int]:
    """Fix FX16N, N-4: the highest current value Finish keeps: the maximum, or for magic points the Keeper's ceiling
    (points above the maximum are kept: Keeper Rulebook p. 176; cocbot.campaigns.service.MP_CEILING)."""
    if key == "mp" and maximum is not None:
        from cocbot.campaigns.service import MP_CEILING
        return MP_CEILING
    return maximum


def current_lines(inv) -> List[Tuple[Msg, str]]:
    """FX15I, I-3: each current value the sheet had that the draft does not show: kept as typed at Finish, or (it does
    not fit, or the player typed another) what the sheet had and what the draft has."""
    kept = _current_kept(inv)
    d = inv.derived()
    out: List[Tuple[Msg, str]] = []
    for key, v in dict(record(inv).get("current") or {}).items():
        if key not in CURRENT_COLS or not isinstance(v, int):
            continue
        col, mx, label = CURRENT_COLS[key]
        now = getattr(inv, key)
        if now == v:
            continue
        shown = "—" if now is None else now
        if col in kept and key == "mp" and v > (getattr(d, mx) or 0):     # fix FX16N, N-4 (Keeper Rulebook p. 176)
            out.append((Msg("fx16n_w_mp_above", sheet=v, max=getattr(d, mx), now=shown), ""))
        elif col in kept:
            out.append((Msg("fx15i_w_current_kept", what=label, sheet=v, now=shown), ""))
        else:
            maximum = getattr(d, mx)
            out.append((Msg("fx15i_w_current", what=label, sheet=v, now=shown,
                            max="—" if maximum is None else maximum), ""))
    return out


def _rest(conn, actor_id, iid, read: SheetRead, note, attempt) -> None:
    from cocbot.characters import sheet_rest as sr
    rest = sr.SheetRestService(conn)
    for key, text in read.backstory.items():
        attempt(GO_STORY, place(sp.BACKSTORY_FIELDS[key]), rest.set_backstory, actor_id, iid, {key: text})
    if read.key_connection and read.key_connection in read.backstory:
        attempt(GO_STORY, "key connection", rest.set_key_connection, actor_id, iid, read.key_connection)
    if read.story:
        attempt(GO_STORY, "my story", rest.set_story, actor_id, iid, read.story)
    if read.gear:
        attempt(GO_STORY, "gear and possessions", rest.set_gear, actor_id, iid, read.gear)
    inv = rest.investigators.get(actor_id, iid)
    money = sr.money_for(sr.credit_rating(conn, inv))
    cash = read.cash if read.cash and read.cash != money.cash else None
    assets = read.assets if read.assets and read.assets != money.assets else None
    if cash or assets:                  # what Credit Rating gives is left to follow it
        attempt(GO_STORY, "cash and assets", rest.set_money, actor_id, iid, cash, assets)
    if read.spending and " ".join(read.spending.split()).casefold() != " ".join(str(money.spending).split()).casefold():
        note(None, "b16p2_n_spending", text=_short(read.spending), bot=money.spending)     # lane B16 P2
    held = len(sr.load(conn, iid).weapons)
    for w in read.weapons:
        _weapon(conn, rest, actor_id, iid, inv, w, note, attempt)
    if len(sr.load(conn, iid).weapons) > held:      # lane B16 P2: once, what the sheet has no box for
        note(GO_WEAPONS, "b16p2_n_combat_settings")


def _weapon(conn, rest, actor_id, iid, inv, w, note, attempt) -> None:
    """A weapons row: its skill from the weapons list (an entry of that name, or every entry the name finds using the
    same skill), else the name read as a skill's ("Brawl"); else a note. The row's % is the skill's: compared."""
    from cocbot import weapon_list
    from cocbot.db.repo_skill_defs import resolve_skill
    name = str(w["name"])
    fold = weapon_list._fold(name)
    found = weapon_list.search(name)
    exact = [e for e in found if fold in (weapon_list._fold(e["en"]), weapon_list._fold(e["zh"]),
                                          *(weapon_list._fold(a) for a in e.get("aliases") or ()))]
    pool = exact or found
    skills = {weapon_list.values(e, inv.ruleset)["skill"] for e in pool}
    skill = next(iter(skills)) if len(skills) == 1 else None
    if skill is None:
        sd = resolve_skill(name, conn=conn)
        skill = sd.key if sd is not None else None
    where = f"weapon {w['row']}"
    if skill is None:
        note(GO_WEAPONS, "b16i_n_weapon", text=_short(name), where=where)
        return
    kwargs = {k: w.get(k) for _, k in WEAPON_PARTS}
    listed = _list_entry(exact, inv.ruleset)
    if listed is not None and listed["skill"] == skill:     # FX15I, I-5: what the sheet has no box for, from the list
        for k in ("ammo_capacity", "impales", "db_share"):
            if listed.get(k) is not None:
                kwargs[k] = listed[k]
    if attempt(GO_WEAPONS, f"{where} ({_short(name)})", rest.add_weapon, actor_id, iid, name=name, skill=skill,
               **kwargs) is None:
        return
    value = w.get("value")
    if value is not None:
        from cocbot.characters import sheet_rest as sr
        fresh = rest.investigators.get(actor_id, iid)
        have = sr.skill_values(conn, fresh, [skill]).get(skill)
        if have is not None and int(have) != int(value):
            note(None, "b16i_n_weapon_value", text=_short(name), sheet=value, bot=have, skill=skill)


def _list_entry(exact, ruleset) -> Optional[Dict[str, object]]:
    """The weapons list's own fields (weapon_list.sheet_fields) for a name that is one entry's, or entries agreeing
    on the magazine, the impale and the damage-bonus share; None otherwise."""
    from cocbot import weapon_list
    got = [weapon_list.sheet_fields(e, ruleset, "en") for e in exact]
    keys = ("skill", "ammo_capacity", "impales", "db_share")
    if not got or any(tuple(g[k] for k in keys) != tuple(got[0][k] for k in keys) for g in got):
        return None
    return got[0]


# --- what Review lists and Finish keeps --------------------------------------------------------------------------

def stored_notes(inv) -> List[Tuple[Msg, str]]:
    """Hide resolved notes. An ambiguous occupation stays flagged until the player switches entries."""
    rec = record(inv)
    msgs = decode_msgs(json.dumps(rec.get("notes") or []))
    gos = list(rec.get("go") or [])
    out: List[Tuple[Msg, str]] = []
    for i, m in enumerate(msgs):
        go = gos[i] if i < len(gos) else ""
        if go == GO_OCC and getattr(inv, "occupation_id", None):
            if getattr(m, "params", {}).get("selected") != inv.occupation_id:
                continue
        if go == GO_ARCH and getattr(inv, "archetype_key", None):
            continue
        out.append((m, go))
    if rec.get("cut"):                      # FX15I, I-2: notes the stored record had no room for
        out.append((Msg("fx15i_notes_cut", n=int(rec["cut"])), ""))
    return out


def _derived_lines(conn, inv, printed: Mapping[str, str]) -> List[Tuple[Msg, str]]:
    from cocbot.campaigns.creation import hp_in_force
    from cocbot.characters.service import starting_sanity
    d = hp_in_force(conn, inv).derived()
    bot = {"hp_max": d.hp_max, "mp_max": d.mp_max, "damage_bonus": d.damage_bonus, "build": d.build,
           "move": d.mov, "san_max": d.san_max, "san_start": starting_sanity(inv)}

    def norm(v: object) -> str:
        s = re.sub(r"\s+", "", str(v)).upper()
        if s in ("", "NONE", "+0", "-0"):
            return "0"
        return s[1:] if re.fullmatch(r"\+\d+", s) else s
    out = []
    for key, shown in printed.items():
        mine = bot.get(key)
        if mine is None or norm(shown) == norm(mine):
            continue
        out.append((Msg("b16i_w_derived", what=Msg(f"b16i_d_{key}"), sheet=_short(shown), bot=mine), ""))
    return out


def live_warnings(conn, inv) -> List[Tuple[Msg, str]]:
    """What does not add up on the draft as it stands now, read from its values (not from points): the points above
    the bases against the budgets, a skill over the creation maximum or the campaign's cap, Credit Rating outside the
    occupation's range, Cthulhu Mythos above its starting value, a derived base set below, a derived value the sheet
    printed otherwise."""
    from cocbot.campaigns.creation import creation_rules
    from cocbot.occupations.rules import (CREDIT_RATING, CTHULHU_MYTHOS, SKILL_CREATION_MAX, SkillCap,
                                          interest_budget, occupation_budget, over_cap, over_cap_list)
    from cocbot.occupations.service import CreationService, creation_bases
    out: List[Tuple[Msg, str]] = []
    bases = creation_bases(conn, inv)
    skills = {k: int(v) for k, v in inv.skills.items()}
    occ = CreationService(conn).occupation_of(inv)
    if occ is not None:
        ob = occupation_budget(occ, inv.characteristics, inv.skill_point_stat).total
        ib = interest_budget(inv.characteristics).total
        import dataclasses
        from cocbot.mechanics.derived import CHARACTERISTICS
        from cocbot.pulp import quick_skills as QS
        cores = [inv.core_characteristic] if inv.core_characteristic else list(CHARACTERISTICS)   # not chosen yet: any
        if any(QS.applies(dataclasses.replace(inv, core_characteristic=c), conn) for c in cores):
            out.append((Msg("fx15x_w_quick_unchecked"), ""))    # fx15x, X-3: taken as they are, and it says so once
        elif ob is not None and ib is not None:
            budget, parts = ob + ib, [str(ob), str(ib)]
            if inv.is_pulp:
                from cocbot.pulp import data as pulp_data
                arch = pulp_data.archetype(inv.archetype_key) if inv.archetype_key else None
                if arch is not None:
                    budget += arch.bonus_points
                    parts.append(str(arch.bonus_points))
            spent = sum(max(0, v - int(bases.get(k) or 0)) for k, v in skills.items() if k != CTHULHU_MYTHOS)
            if spent > budget:
                out.append((Msg("b16i_w_over_budget", spent=spent, budget=budget, parts=" + ".join(parts),
                                n=spent - budget), GO_ALLOC))
            elif spent < budget:
                out.append((Msg("b16i_w_under_budget", spent=spent, budget=budget, parts=" + ".join(parts),
                                n=budget - spent), GO_ALLOC))
        cr = skills.get(CREDIT_RATING, int(bases.get(CREDIT_RATING) or 0))
        if not occ.credit_min <= cr <= occ.credit_max:
            out.append((Msg("credit_range", value=cr, min=occ.credit_min, max=occ.credit_max), GO_CREDIT))
    else:
        out.append((Msg("b16i_w_no_occupation"), GO_OCC))
    if not inv.is_pulp:
        for k, v in sorted(skills.items()):
            if k != CTHULHU_MYTHOS and v > SKILL_CREATION_MAX and v > int(bases.get(k) or 0):
                out.append((Msg("over_max", skill=k, total=v, max=SKILL_CREATION_MAX), GO_ALLOC))
    rules = creation_rules(conn, inv)
    if rules.cap is not None and rules.campaign is not None:
        cap = SkillCap(rules.cap, rules.campaign.name)
        over = [(k, v) for k, v in sorted(skills.items()) if over_cap(cap, k, v, v - int(bases.get(k) or 0))]
        if over:
            out.append((Msg("ha_over_cap_review", cap=cap.value, campaign=cap.campaign, skills=over_cap_list(over)),
                        GO_ALLOC))
    from cocbot.mechanics.derived import CHARACTERISTICS
    for c in CHARACTERISTICS:               # FX15I, I-6: CON 0 stops Finish (HARD); any other 0 is said
        if c != "CON" and inv.characteristics.get(c) == 0:
            out.append((Msg("fx15i_w_zero", what=c), GO_CHARS))
    mythos = skills.get(CTHULHU_MYTHOS, 0)
    if mythos > int(bases.get(CTHULHU_MYTHOS) or 0):
        out.append((Msg("b16i_w_mythos", value=mythos, start=int(bases.get(CTHULHU_MYTHOS) or 0)), ""))
    for k in ("dodge", "language_own"):
        if k in skills and bases.get(k) is not None and skills[k] < int(bases[k]):
            out.append((Msg("b16i_w_below_base", skill=k, value=skills[k], base=int(bases[k])), GO_ALLOC))
    out += _derived_lines(conn, inv, record(inv).get("printed") or {})
    from cocbot.pulp.psychic_points import stops        # batch 16, lane H: held, named, and Finish refused (zero_stops)
    out += [(m, GO_TALENTS) for m in stops(inv)]
    from cocbot.campaigns.creation import hp_in_force
    out += current_lines(hp_in_force(conn, inv))
    return out


def finish_warnings(conn, inv) -> List[Tuple[Msg, str]]:
    """Every warning an imported draft carries now, each with where its fix is (GO_*; "" none; GO_CHECK: one of
    Review's own errors, which keeps its own button): the import's notes, what live_warnings finds, and the creation
    check's errors that are a matter of points (an imported draft may finish with them; REPLACED: read from the
    values instead; HARD: not warnings, they stop Finish). The one list Review shows, counts and Finish keeps."""
    out = stored_notes(inv) + live_warnings(conn, inv)
    if getattr(inv, "occupation_id", None):
        from cocbot.occupations.service import CreationService
        check = CreationService(conn).check_for(inv)
        excluded = REPLACED | hard_stops(inv)
        out += [(e, GO_CHECK) for e in check.errors if getattr(e, "code", None) not in excluded]
    return out


def finish_imported(svc, inv, talents: Mapping[str, object], confirm: bool,
                    expect: Optional[Tuple[int, ...]]):
    """InvestigatorService._finalize for an imported draft (the HARD stops are asked before): its warnings stand once
    confirmed (``expect``: the count the confirmation named; another count now is ChoicesChanged), kept as the
    creation notes for the Keeper with the check's own notes; the sheet's starting Luck and improvement ticks set."""
    from cocbot.characters.models import STATUS_READY
    from cocbot.characters.service import UNSPENT_NOTE_CODES
    conn = svc.conn
    warnings = [m for m, _ in finish_warnings(conn, inv)]
    n = len(warnings)
    if n and not confirm:
        raise ImportWarnings(Msg("b16i_finish_ask", n=n))
    if confirm and expect is not None and tuple(expect) != (n,):
        from cocbot.occupations.service import ChoicesChanged
        raise ChoicesChanged(Msg("finish_stale"))
    notes: List[object] = list(warnings)
    if inv.occupation_id:
        from cocbot.occupations.service import CreationService
        notes += [w for w in CreationService(conn).check_for(inv).warnings
                  if getattr(w, "code", None) not in UNSPENT_NOTE_CODES | REPLACED]
    rec = record(inv)
    changes: Dict[str, object] = {**talents, "status": STATUS_READY, "creation_step": None,
                                  "creation_notes": encode_msgs(notes)}
    if isinstance(rec.get("luck_starting"), int) and 0 <= rec["luck_starting"] <= 99:
        changes["luck_starting"] = rec["luck_starting"]
    changes.update(_current_kept(inv))      # FX15I, I-3: the sheet's current values, as typed, where they fit now
    changes["imported_sheet"] = record_text({**rec, "finished_with": n})
    from cocbot.rolls.improvement import _mark, holding_refusal
    from cocbot.db.repo_skill_defs import resolve_skill
    held = {k for k, v in inv.skills.items() if v is not None}
    named = [sd.key for sd in (resolve_skill(str(n), conn=conn) for n in rec.get("ticks_named") or [])
             if sd is not None and sd.key in held]          # fx15x, X-2: a skill added under the sheet's name since
    for key in [*(rec.get("ticks") or []), *named]:
        if isinstance(key, str) and holding_refusal(conn, inv, key) is None and \
                conn.execute("SELECT 1 FROM skill_defs WHERE key=?", (key,)).fetchone():
            _mark(conn, inv, key, True)
    return svc._write(inv, changes)


def sheet_field(conn, inv, lang: str) -> Optional[Tuple[str, str]]:
    """The sheet's "Imported sheet" field for an imported draft: the warnings to look at before Finish; None
    otherwise (a finished one's warnings are its Keeper notes)."""
    from cocbot.characters.models import STATUS_DRAFT
    from cocbot.i18n import label, localize, render
    if not record(inv) or inv.status != STATUS_DRAFT:
        return None
    n = len(finish_warnings(conn, inv))
    head = render("b16i_sheet_value", lang, kind=localize(kind_label(inv), lang) if lang != "both"
                  else {c: localize(kind_label(inv), c) for c in ("en", "zh")}, n=n)
    lines = warning_lines(conn, inv, "en" if lang == "both" else lang, 1020 - len(head)) if n else []
    return label("b16i_sheet_title", lang, 256), "\n".join([head, *lines])[:1024]     # FX15I, I-8: the list itself


def warning_lines(conn, inv, lang: str, room: int = 1500) -> List[str]:
    """FX15I, I-8: the warnings themselves, one line each, in whole lines within the room, the rest counted ("… and N
    more"): what a Finish confirmation and the editor's Imported sheet field name, not only their number."""
    from cocbot.i18n import localize, localized_names, render
    names = localized_names(conn)
    lines = ["⚠️ " + localize(m, lang, names) for m, _ in finish_warnings(conn, inv)]
    out: List[str] = []
    for n, line in enumerate(lines):
        more = render("u5_more", lang, n=len(lines) - n)
        if sum(len(x) + 1 for x in out) + len(line) + (len(more) + 1 if n < len(lines) - 1 else 0) > room:
            out.append(more)
            break
        out.append(line)
    return out


def join_note(inv) -> Optional[Msg]:
    """For the join's notes: an investigator made from an imported sheet, and the warnings it finished with."""
    rec = record(inv)
    if not rec:
        return None
    return Msg("b16i_join_note", name=inv.name, n=int(rec.get("finished_with") or 0))


def kind_label(inv) -> Msg:
    return Msg("b16i_kind_pulp" if record(inv).get("kind") == "pulp" else "b16i_kind_standard")


__all__ = ["ImportRefused", "ImportResult", "ImportWarnings", "SheetRead", "fields_from_pdf", "finish_imported",
           "finish_warnings", "import_sheet", "join_note", "kind_of", "live_warnings", "read_fields", "record",
           "stored_notes"]
