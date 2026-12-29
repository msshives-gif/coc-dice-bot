"""Read an attached PDF into SheetRead, start the draft transaction and review it at Finish.

import_fields identifies the layout and interprets field values. import_draft
writes through the ordinary services. Review compares the saved notes with the
current draft before Finish keeps warnings and restores pending values."""
from __future__ import annotations

import io
import json
import logging
import re
import sqlite3
import dataclasses
from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional, Tuple

from cocbot.characters import creation_log
from engine.errors import InvalidState
from engine.forms import precheck
from cocbot.export import sheet_pdf as sp
from cocbot.catalogue import CATALOG
from engine.text.i18n import Msg, decode_msgs, encode_msgs, render, label, localize, localized_names
from engine.text.limits import fit
from cocbot.pulp.psychic_points import STOP_CODES as PSYCHIC_STOPS
from engine.storage.one_tx import one_tx
from cocbot.pulp import data as pulp_data
from cocbot.mechanics.derived import CHARACTERISTICS
from cocbot.characters.models import STATUS_READY, STATUS_DRAFT
from cocbot.export.import_fields import (
    CHARS, CURRENT, LUCK_STARTING, MARK_FIELDS, PRINTED, SHOWN_MAX, VALUE_MAX, WEAPON_PARTS, _join_flow, _para,
    _plain, _short, _text, is_on, kind_of, place, talent_texts,
)

log = logging.getLogger(__name__)

MAX_BYTES = 8 * 1024 * 1024      # the bot's own choice: a filled sheet is far smaller
MAX_FIELDS = 1500                # the two sheets have about 350 text fields and 70 check boxes each
RECORD_MAX = 19000               # the stored record, below migration 133's 20000 with room for Finish

# where a note's fix is (cocbot/sheet/review.py::IMPORT_GO turns these into Review's buttons)
GO_ALLOC, GO_CREDIT, GO_OCC, GO_ARCH, GO_TALENTS = "alloc", "credit", "occupation", "archetype", "talents"
GO_WEAPONS, GO_BIO, GO_STORY, GO_PACKAGE, GO_CHECK = "weapons", "bio", "story", "package", "check"
GO_CHARS = "chars"                  # the characteristics (Review opens the screen that enters them)

# Review's own errors an imported draft replaces with its own lines (read from the values as they stand, not from
# points: an imported sheet's values were not bought with points) or does not ask for (the occupation's choices only
# matter when values are turned into points)
REPLACED = frozenset({"manual_value", "manual_mythos", "credit_range", "over_max", "pulp_over_limit",
                      "ha_over_cap_review", "picks_missing",
                      # the quick-fire step's own checks read occupation points an import does not hold
                      "b15c_err_unfit", "b15c_err_extra", "b15c_err_unassigned", "b15c_err_spare",
                      "b15c_err_other_occ", "b15c_err_other_boost", "int_overspent",
                      # nor are the +20s (the import holds no interest points); also kept from the notes
                      "b15c_warn_others"})
HARD = frozenset({"enter_characteristics", "sw_p_con_zero", "sw_p_san_zero", "talent_required_missing"}) | PSYCHIC_STOPS


def finish_stops(conn, inv):
    from cocbot.campaigns.creation import talents_bound
    if talents_bound(conn, inv):
        return HARD | {"sw_o_talents_over", "talents_too_few", "u1_talents_too_few_1"}
    return HARD


class ImportRefused(Exception):
    """The attachment is not a sheet the bot can read; ``msg`` says what is accepted."""

    def __init__(self, code: str, **params: object) -> None:
        self.msg = Msg(code, **params)
        super().__init__(str(self.msg))


class ImportWarnings(InvalidState):
    """Finish of an imported draft asked without confirming its warnings."""


def fields_from_pdf(data: bytes) -> Dict[str, str]:
    """The form fields of a PDF held in memory: field name -> its value as text (a check box: its state, "/Yes" or
    "/Off"). Refused (ImportRefused): too big, not a PDF, encrypted, unreadable, or too many fields to be a sheet."""
    problem = precheck(len(data), MAX_BYTES, data)
    if problem == "size":
        raise ImportRefused("b16i_too_big", mb=MAX_BYTES // (1024 * 1024))
    if problem == "type":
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
    marks: List[str] = field(default_factory=list)       # ticked status field names
    story_marks: List[str] = field(default_factory=list)  # the marks lines the export wrote in the story
    package: str = ""                                    # the bot's own experience package line found in the story
    unreadable: List[Tuple[str, str]] = field(default_factory=list)     # (where, text) not a number
    # what the bot changed or did not read, each said (fields longer than VALUE_MAX, weapon rows filled
    # but unnamed, the fellow investigators' boxes, the spending level as typed)
    cut: List[str] = field(default_factory=list)
    weapons_unnamed: List[Tuple[int, str]] = field(default_factory=list)
    fellows: List[str] = field(default_factory=list)
    spending: str = ""
    arithmetic: List[str] = field(default_factory=list)  # halves and fifths that do not follow their value
    occupation_key: str = ""
    believer: Optional[bool] = None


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
            r.unreadable.append((place(name), fit(raw, SHOWN_MAX, separators=())))   # quoted in a note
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
            # A filled Survival row without a label is the fixed skill itself.
            family = None if group == "survival" and not name else group
            r.lines.append(Line(part, family, name, v, ticked))

    for i in range(1, sp.WEAPON_ROWS + 1):
        p = f"weapon_{i}"
        name = _text(fields, f"{p}_name")
        if not name:                        # a filled row without a name is said, naming the row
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
        if text.startswith("* "):           # the export stars the key connection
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
    # boxes the import does not read, said when filled
    r.fellows = [n for n in (_text(fields, f"associates_{who}_{i}_name") for who in ("character", "player")
                             for i in range(1, sp.FELLOW_ROWS + 1)) if n]
    r.spending = _text(fields, "resources_spending_level")
    r.marks = [fld for fld in MARK_FIELDS if is_on(fields.get(fld))]
    return r


def _prefix(code: str) -> str:
    return CATALOG[code][0].split("{", 1)[0]


def _strip_bot_lines(r: SheetRead, story: str) -> str:
    """The story box less the paragraphs the export writes there itself (the marks held or carried, the experience
    package): those are the bot's, read again from the campaign or the package, never from the sheet."""
    keep = []
    for para in re.split(r"\n\s*\n", story):
        text = para.strip()
        if not text:
            continue
        if any(text.startswith(_prefix(c)) for c in ("b14m_pdf_marks", "b14m_pdf_carried", "fx18k_pdf_carried")):
            r.story_marks.append(text)          # Only check boxes set marks. Keep the prose for the Keeper.
            continue
        if text.startswith(_prefix("sw_k_pdf_package")):
            r.package = fit(text[len(_prefix("sw_k_pdf_package")):].split(".", 1)[0].strip(), SHOWN_MAX, separators=())
            continue
        keep.append(text)
    return "\n\n".join(keep)


# --- writing the draft ------------------------------------------------------------------------------------------

@dataclass
class ImportResult:
    investigator: object                     # the new draft (characters.models.Investigator)
    notes: List[Msg]                         # what the reply and Review list
    taken_name: Optional[str] = None         # the sheet's name, when the player already has one so named
    marks_note: Optional[Msg] = None         # successful import, separate from the capped warning list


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


def import_sheet(conn: sqlite3.Connection, actor_id: object, read: SheetRead) -> ImportResult:
    """A new draft from ``read``, written through the services' writers in the order they need (the archetype before
    the characteristics, so the core is not marked as unrolled; talents before skills, so a talent's starting skill is
    its base; skills before the occupation, as hand-entered values are only taken before one). Each refusal becomes a
    note naming what, where and what to do; the rest goes on. The create itself is refused as /character create is
    (too many investigators).

    the whole import is one transaction (engine.storage.one_tx): each writer's own refusal undoes only
    its own writes and becomes a note; anything else rolls everything back, so either the draft exists complete with
    its notes or nothing was written."""
    from cocbot.export.import_draft import _import  # draft writers use SheetRead and the import record
    with one_tx(conn) as tx:
        return _import(tx, actor_id, read)


def _short_to(text: object, n: int) -> str:
    s = " ".join(str(text or "").split())
    return fit(s, n, separators=())


def record_text(rec: Mapping[str, object]) -> str:
    """The record as stored, always within RECORD_MAX (migration 133 allows 20000; the rest is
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


# key -> (the stored column, the derived maximum, the label)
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
    """The highest current value Finish keeps: the maximum, or for magic points the Keeper's ceiling
    (points above the maximum are kept: Keeper Rulebook p. 176; cocbot.campaigns.records.MP_CEILING)."""
    if key == "mp" and maximum is not None:
        from cocbot.campaigns.records import MP_CEILING
        return MP_CEILING
    return maximum


def current_lines(inv) -> List[Tuple[Msg, str]]:
    """Each current value the sheet had that the draft does not show: kept as typed at Finish, or (it does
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
        if col in kept and key == "mp" and v > (getattr(d, mx) or 0):     # (Keeper Rulebook p. 176)
            out.append((Msg("fx16n_w_mp_above", sheet=v, max=getattr(d, mx), now=shown), ""))
        elif col in kept:
            out.append((Msg("fx15i_w_current_kept", what=label, sheet=v, now=shown), ""))
        else:
            maximum = getattr(d, mx)
            out.append((Msg("fx15i_w_current", what=label, sheet=v, now=shown,
                            max="—" if maximum is None else maximum), ""))
    return out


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
    if rec.get("cut"):                      # notes the stored record had no room for
        out.append((Msg("fx15i_notes_cut", n=int(rec["cut"])), ""))
    return out


def _derived_lines(conn, inv, printed: Mapping[str, str]) -> List[Tuple[Msg, str]]:
    from cocbot.campaigns.creation import hp_in_force
    from cocbot.characters.draft_rules import starting_sanity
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
    from cocbot.occupations.service import CreationService
    from cocbot.occupations.choices import creation_bases
    out: List[Tuple[Msg, str]] = []
    bases = creation_bases(conn, inv)
    skills = {k: int(v) for k, v in inv.skills.items()}
    occ = CreationService(conn).occupation_of(inv)
    if occ is not None:
        ob = occupation_budget(occ, inv.characteristics, inv.skill_point_stat).total
        ib = interest_budget(inv.characteristics).total
        from cocbot.pulp import quick_skills as QS
        cores = [inv.core_characteristic] if inv.core_characteristic else list(CHARACTERISTICS)   # not chosen yet: any
        if any(QS.applies(dataclasses.replace(inv, core_characteristic=c), conn) for c in cores):
            out.append((Msg("fx15x_w_quick_unchecked"), ""))    # taken as they are, and it says so once
        elif ob is not None and ib is not None:
            budget, parts = ob + ib, [str(ob), str(ib)]
            if inv.is_pulp:
                arch = pulp_data.archetype(inv.archetype_key) if inv.archetype_key else None
                if arch is not None:
                    budget += arch.bonus_points
                    parts.append(str(arch.bonus_points))
            spent = sum(max(0, v - int(bases.get(k) or 0)) for k, v in skills.items() if k != CTHULHU_MYTHOS)
            if spent > budget:
                code = "b16i_w_over_budget_1" if spent == 1 else "b16i_w_over_budget"
                out.append((Msg(code, spent=spent, budget=budget, parts=" + ".join(parts),
                                n=spent - budget), GO_ALLOC))
            elif spent < budget:
                code = "b16i_w_under_budget_1" if spent == 1 else "b16i_w_under_budget"
                out.append((Msg(code, spent=spent, budget=budget, parts=" + ".join(parts),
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
    for c in CHARACTERISTICS:               # CON 0 stops Finish (HARD); any other 0 is said
        if c != "CON" and inv.characteristics.get(c) == 0:
            out.append((Msg("fx15i_w_zero", what=c), GO_CHARS))
    mythos = skills.get(CTHULHU_MYTHOS, 0)
    if mythos > int(bases.get(CTHULHU_MYTHOS) or 0):
        out.append((Msg("b16i_w_mythos", value=mythos, start=int(bases.get(CTHULHU_MYTHOS) or 0)), ""))
    for k in ("dodge", "language_own"):
        if k in skills and bases.get(k) is not None and skills[k] < int(bases[k]):
            out.append((Msg("b16i_w_below_base", skill=k, value=skills[k], base=int(bases[k])), GO_ALLOC))
    out += _derived_lines(conn, inv, record(inv).get("printed") or {})
    from cocbot.pulp.psychic_points import stops        # held, named, and Finish refused (zero_stops)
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
        excluded = REPLACED | finish_stops(conn, inv)
        out += [(e, GO_CHECK) for e in check.errors if getattr(e, "code", None) not in excluded]
    return out


def kept_at_finish(inv):
    """Imported resources and starting Luck shared by the quote and the final write."""
    kept = _current_kept(inv)
    luck = record(inv).get("luck_starting")
    if isinstance(luck, int) and 0 <= luck <= 99:
        kept["luck_starting"] = luck
    return kept


def marks_at_finish(conn, inv):
    """Resolve paper ticks against today's held skills, without marking any of them."""
    from cocbot.db.repo_skill_defs import resolve_skill
    from cocbot.rolls.improvement import holding_refusal
    rec = record(inv)
    held = {k for k, v in inv.skills.items() if v is not None}
    keys = list(rec.get("ticks") or ())
    applied, dropped, unknown = [], [], []
    for name in rec.get("ticks_named") or ():
        sd = resolve_skill(str(name), conn=conn)
        if sd is not None and sd.key in keys:
            continue  # the keyed tick already decides this skill, even without an explicit score
        if sd is not None and sd.key in held:
            keys.append(sd.key)
        else:
            unknown.append(str(name))
    for key in keys:
        if isinstance(key, str) and holding_refusal(conn, inv, key) is None and \
                conn.execute("SELECT 1 FROM skill_defs WHERE key=?", (key,)).fetchone():
            applied.append(key)
        else:
            dropped.append(str(key))
    return applied, dropped, unknown


def finish_imported(svc, inv, talents: Mapping[str, object], confirm: bool,
                    expect: Optional[Tuple[int, ...]]):
    """InvestigatorService._finalize for an imported draft (the HARD stops are asked before): its warnings stand once
    confirmed (``expect``: the count the confirmation named; another count now is ChoicesChanged), kept as the
    creation notes for the Keeper with the check's own notes; the sheet's starting Luck and improvement ticks set."""
    from cocbot.characters.draft_rules import UNSPENT_NOTE_CODES
    conn = svc.conn
    warnings = [m for m, _ in finish_warnings(conn, inv)]
    n = len(warnings)
    if n and not confirm:
        raise ImportWarnings(Msg("b16i_finish_ask", n=n))
    if confirm and expect is not None and tuple(expect) != (n,):
        from cocbot.occupations.choices import ChoicesChanged
        raise ChoicesChanged(Msg("finish_stale"))
    creation_log.record(conn, inv, Msg("creation_log_finish"), *warnings)
    notes: List[object] = decode_msgs(inv.creation_notes) + list(warnings)
    if inv.occupation_id:
        from cocbot.occupations.service import CreationService
        check = CreationService(conn).check_for(inv)
        if inv.quick_skills and check.quick is None:
            talents = {**talents, "quick_skills": 0}
        notes += [w for w in check.warnings
                  if getattr(w, "code", None) not in UNSPENT_NOTE_CODES | REPLACED]
    rec = record(inv)
    changes: Dict[str, object] = {**talents, "status": STATUS_READY, "creation_step": None,
                                  "creation_notes": encode_msgs(notes)}
    changes.update(kept_at_finish(inv))
    changes["imported_sheet"] = record_text({**rec, "finished_with": n})
    from cocbot.rolls.improvement import _mark
    applied, _, _ = marks_at_finish(conn, inv)
    for key in applied:
        _mark(conn, inv, key, True)
    return svc._write(inv, changes)


def sheet_field(conn, inv, lang: str) -> Optional[Tuple[str, str]]:
    """The sheet's "Imported sheet" field for an imported draft: the warnings to look at before Finish; None
    otherwise (a finished one's warnings are its Keeper notes)."""
    if not record(inv) or inv.status != STATUS_DRAFT:
        return None
    n = len(finish_warnings(conn, inv))
    head = render("b16i_sheet_value", lang, kind=localize(kind_label(inv), lang) if lang != "both"
                  else {c: localize(kind_label(inv), c) for c in ("en", "zh")}, n=n)
    lines = warning_lines(conn, inv, "en" if lang == "both" else lang) if n else []
    return label("b16i_sheet_title", lang, 256), "\n".join([head, *lines])


def warning_lines(conn, inv, lang: str, *, own=False) -> List[str]:
    """Every warning in full. The confirming screen supplies a file if the message would be too long."""
    names = localized_names(conn)
    if own:
        from cocbot.specializations import own_language_names
        for code in ("en", "zh"):
            names.setdefault(code, {}).update(own_language_names(conn, inv, code))
    return ["⚠️ " + localize(m, lang, names) for m, _ in finish_warnings(conn, inv)]


def join_note(inv) -> Optional[Msg]:
    """For the join's notes: an investigator made from an imported sheet, and the warnings it finished with."""
    rec = record(inv)
    if not rec:
        return None
    return Msg("b16i_join_note", name=inv.name, n=int(rec.get("finished_with") or 0))


def kind_label(inv) -> Msg:
    return Msg("b16i_kind_pulp" if record(inv).get("kind") == "pulp" else "b16i_kind_standard")


__all__ = [
    "ImportRefused", "ImportResult", "ImportWarnings", "SheetRead", "fields_from_pdf", "finish_imported",
    "finish_warnings", "import_sheet", "join_note", "live_warnings", "read_fields", "record", "stored_notes",
]
