"""Build an imported draft through the sheet writers and save notes about unmatched values."""
from __future__ import annotations

import json
import re
from typing import Dict, List, Mapping, Optional, Tuple

from cocbot.campaigns import carried
from engine.errors import CharacterError, ValidationError, NotFound
from cocbot.characters import sheet_edit, sheet_values as sr
from cocbot.export import sheet_pdf as sp
from engine.text.i18n import Msg, encode_msgs, render
from cocbot.occupations.catalogue import occupation_name
from engine.storage.one_tx import one_tx
from cocbot.rulesets import COC7E, PULP
from cocbot.mechanics import generation
from cocbot.pulp import data as pulp_data, rules as pulp_rules
from cocbot import specializations as specs
from cocbot.export.import_fields import SLOT_FAMILY, VALUE_MAX, WEAPON_PARTS, _short, place
from cocbot.export.sheet_import import (
    GO_ALLOC, GO_ARCH, GO_BIO, GO_OCC, GO_PACKAGE, GO_STORY, GO_TALENTS, GO_WEAPONS, ImportResult, SheetRead,
    _short_to, record_text,
)

NAME_SUFFIX = " (imported)"      # a name the player already uses
SKILL_NAME_KEPT = 100             # a ticked unknown skill's name kept for Finish (longer: not a name)
MARKS_SHOWN = 180                # characters of the story box's marks line quoted back


def _reason(e: Exception) -> object:
    payload = e.args[0] if e.args else str(e)
    return payload if isinstance(payload, Msg) else str(payload)


def _free_name(svc, actor_id: object, wanted: str) -> Tuple[str, Optional[str]]:
    """(the draft's name, the sheet's name when it was taken already): never overwrite, never refuse for a name."""
    from cocbot.characters.collection import NAME_MAX, copy_name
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


def _import(conn, actor_id: object, read: SheetRead) -> ImportResult:
    from cocbot.characters.service import InvestigatorService
    from cocbot.characters.collection import _clean_name
    svc = InvestigatorService(conn)
    notes: List[Tuple[str, Msg]] = []

    def note(go: Optional[str], code: str, **params: object) -> None:
        notes.append((go or "", Msg(code, **params)))

    from cocbot.characters.collection import NAME_MAX
    wanted = read.name[:NAME_MAX].strip()
    try:
        _clean_name(wanted)
    except ValidationError as e:
        if wanted:                          # a name the bot cannot take (only digits): said, not dropped silently
            note(GO_BIO, "b16i_n_refused", where="name", reason=_reason(e))
        wanted = ""
    if not wanted:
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
    # a value the bot keeps shorter than the sheet has it is said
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
    chars: Dict[str, object] = {}
    for c, v in read.chars.items():
        top = generation.characteristic_max(c, True)      # POW and SIZ above 99 read back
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
    from cocbot.characters.import_values import sheet_values
    with sheet_values():                # the sheet's own values pass the new-skill gates; later edits do not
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
    marks_note = carried.import_boxes(conn, iid, read.marks, read.current.get("hp")) if read.marks else None
    for text in read.story_marks:           # the export's own marks line, as the sheet has it (English)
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
    return ImportResult(svc.get(actor_id, iid), [m for _, m in notes], taken, marks_note)


def _save_record(svc, actor_id: object, iid: int, rec: Mapping[str, object], believer: Optional[bool] = None) -> None:
    with svc.writing(actor_id, iid) as inv:
        changes: Dict[str, object] = {"imported_sheet": record_text(rec)}
        if believer is not None:
            changes["believer"] = int(believer)
        svc._write(inv, changes)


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
    from cocbot.pulp.service import PulpService
    known = pulp_data.talents()
    keys: List[str] = []
    choices: List[Tuple[str, str]] = []
    for text in texts:
        head, _, choice = text.partition(":")       # the export writes a made choice as "Talent: choice"
        key = pulp_rules.talent_key_for(text, known) or pulp_rules.talent_key_for(head, known)
        others = [k for k in (pulp_rules.talent_key_for(p, known) for p in re.split(r"[;,]", choice)) if k]
        if key is not None and others:  # "Gadget: Jet Pack, Lucky": kept whole as the choice, and said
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
    ticked skills the bot does not hold."""
    from cocbot.db.repo_skill_defs import resolve_skill
    from cocbot.occupations.choices import creation_bases
    bases = creation_bases(conn, svc.get(actor_id, iid))
    ticks: List[str] = []
    unheld: List[str] = []                  # ticked skills the bot does not hold, by the sheet's name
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
            # a name on a family's line is read whole first ("Psychology" on a Science line is Science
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
            if line.ticked:                 # kept by name, set at Finish if the draft holds it by then
                unheld.append(line.name[:SKILL_NAME_KEPT])
            continue
        if _would_define(conn, text):       # a definition is shared; an import writes only its draft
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
    from cocbot.occupations import catalogue
    from cocbot.occupations.service import CreationService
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
    not fit yet (no maximum yet, as when a characteristic was not imported, or outside it), kept in the record.
    Review lists each (current_lines), and Finish keeps it as typed if the corrected draft fits it."""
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
            from cocbot.characters.draft_rules import starting_sanity
            start = starting_sanity(inv)
            if start is not None and v == min(start, maximum):
                continue                    # what a blank box follows already
        elif v == maximum:
            continue
        values[key] = v
    if values and attempt(None, "current values", svc.set_resources, actor_id, iid, **values) is None:
        pending.update({k: int(v) for k, v in values.items()})
    return pending


def _rest(conn, actor_id, iid, read: SheetRead, note, attempt) -> None:
    rest = sheet_edit.SheetRestService(conn)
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
        note(None, "b16p2_n_spending", text=_short(read.spending), bot=money.spending)
    held = len(sr.load(conn, iid).weapons)
    for w in read.weapons:
        _weapon(conn, rest, actor_id, iid, inv, w, note, attempt)
    if len(sr.load(conn, iid).weapons) > held:      # once, what the sheet has no box for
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
    if listed is not None and listed["skill"] == skill:     # what the sheet has no box for, from the list
        for k in ("ammo_capacity", "impales", "db_share"):
            if listed.get(k) is not None:
                kwargs[k] = listed[k]
    if attempt(GO_WEAPONS, f"{where} ({_short(name)})", rest.add_weapon, actor_id, iid, name=name, skill=skill,
               **kwargs) is None:
        return
    value = w.get("value")
    if value is not None:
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
