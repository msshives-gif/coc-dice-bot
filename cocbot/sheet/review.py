"""What Review lists for a draft: what stops Finish, what is only worth knowing and what is optional and not done
yet, each with where its fix is, in the order the fixes would be visited; and where /character creation reopens a
draft. Plain values for the Review screen (apps/discord_bot/creation/review_views.py), which words them. Every
rule is the services': the list is read from CreationService.check_for, the Pulp talent problems inside it, the
talent choices not made yet (HeldTalent notes), the experience package's backstory reminder
(cocbot.characters.experience) and an imported draft's warnings (cocbot.export.sheet_import).

A finding's ``go`` names where its button goes: ("step", step, state), ("editor",), ("bio",), ("form", form),
("gear",), ("page", page), ("weapons",), ("choice", talent) or ("imported_alloc"[, skill]). Its ``key`` is declared where
the finding is made: what the problem is and whom it belongs to (the occupation, the archetype, the package and its
variant, the skill or group), never a count, a total, a range or a formatted amount; a finding with a Fix and no
key is refused when it is made. A Fix pressed on an older Review is checked by it, and a fix finished elsewhere is
seen by it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, List, Mapping, Optional, Tuple

from cocbot.campaigns.creation import creation_rules, hp_in_force, low_hp_in_force
from cocbot.characters import experience as xp, sheet_values as sr
from cocbot.characters.draft_rules import UNSPENT_NOTE_CODES, zero_stops
from cocbot.export import sheet_import as si
from cocbot.occupations import creation_steps
from cocbot.occupations.choices import choice_slots, load_picks
from cocbot.occupations.rules import choice_count, named_slot
from cocbot.pulp import data as pulp_data
from cocbot.pulp.psychic_points import STOP_CODES as PSYCHIC_STOPS
from cocbot.pulp.talents import choice_kind, needs_choice
from engine.text.i18n import Msg, decode_msgs

# A finding's mark: what kind of line it is.
STOP = "stop"            # stops Finish
NOTE = "note"            # only worth knowing, or optional and not done
IMPORTED = "imported"    # an imported draft's warning
STORY = "story"          # what the experience package asks of the backstory
KEY = "key"              # no key connection chosen yet


@dataclass(frozen=True)
class Words:
    """A text key and its parameters, worded by the screen in the reader's language."""
    code: str
    params: Mapping = field(default_factory=dict)


@dataclass(frozen=True)
class Each:
    """A parameter that is a text key said in each language once (no doubled part in both-languages mode)."""
    code: str


@dataclass(frozen=True)
class Slot:
    """A parameter naming what a choice group offers: how many it takes and its skills (keys)."""
    count: int
    options: Tuple[str, ...]


@dataclass(frozen=True)
class Reminder:
    """What the package taken still asks of the backstory, worded by the screen."""
    taken: object            # cocbot.characters.experience.Taken


@dataclass
class Finding:
    """One line of the list: its mark, what it says (parts said one after another: a message of the check, Words
    or a Reminder; none: no line of its own), its button (None: the line only), where the button goes, its place
    in next_step's order, whether the screen it opens comes back to Review when saved, and its key (findings)."""
    mark: str
    says: Tuple = ()
    button: Optional[Words] = None
    go: Optional[tuple] = None
    order: int = 9
    returns: bool = False
    key: str = ""

    def __post_init__(self):
        if self.button is not None and not self.key:
            raise ValueError(f"A finding with a Fix declares its key: {self.button.code}")


@dataclass(frozen=True)
class Owner:
    """Whom a draft's problems belong to, for their keys: its occupation (id), archetype and package (key/variant)."""
    occupation: str = ""
    archetype: str = ""
    package: str = ""


def owner(conn, inv, occ) -> Owner:
    t = xp.taken(conn, inv)
    package = f"{t.package.key}/{t.variant.key if t.variant else ''}" if t is not None else ""
    return Owner(str(getattr(occ, "id", "") or ""), str(inv.archetype_key or ""), package)


@dataclass
class Findings:
    stops: List[Finding] = field(default_factory=list)       # what stops Finish
    notes: List[Finding] = field(default_factory=list)       # only worth knowing
    optional: List[Finding] = field(default_factory=list)    # optional and not done
    keeper_notes: int = 0                                    # the check's warnings: notes for the Keeper
    finish_ok: bool = False                                  # Finish would accept it now (nothing in stops)
    imported: Optional[int] = None                           # an imported draft's warnings (None: not one)

    def buttons(self) -> List[Finding]:
        """The findings with a button, in the order Review offers them: what stops Finish, what is worth knowing,
        then (when nothing stops Finish) what is optional."""
        return [x for x in (*self.stops, *self.notes, *(() if self.stops else self.optional)) if x.button]


def _step(step: str, **state) -> tuple:
    return ("step", step, state)


ALLOC = _step("allocation")
ARCH_POINTS = _step("allocation", screen="archetype")
PACKAGE = _step("allocation", screen="package")


def _stop(m, button: Optional[Words] = None, go: Optional[tuple] = None, order: int = 9,
          returns: bool = False, key: str = "") -> Finding:
    return Finding(STOP, (m,), button, go, order, returns, key)


def _pick_fixes(conn, inv, occ, who: Owner) -> List[Finding]:
    """One line per choice group with picks still to make: what to pick, and the group to open."""
    picks = load_picks(conn, inv.id)
    out = []
    for g, slot_i in enumerate(choice_slots(occ)):
        slot = occ.slots[slot_i]
        count = choice_count(slot)
        missing = sum(1 for p in range(count) if (slot_i, p) not in picks)
        if not missing:
            continue
        if named_slot(slot):
            code, kw = "u5_fix_name", {"skill": slot.options[0]}
        elif slot.kind == "any":
            code, kw = "u5_fix_pick_any", {"n": missing}
        else:
            code, kw = "u5_fix_pick", {"n": missing, "what": Slot(count, tuple(slot.options))}
        out.append(Finding(STOP, (Words(code, kw),), Words(code, kw), _step("choices"), 3,
                           key=f"pick:{who.occupation}:{slot_i}"))      # this occupation's slot
    return out


# The point problems fixed on Skill points (codes and prefixes): one key per problem and occupation, per skill
# where the message names one.
POINT_CODES = ("sw_p_own_twin", "pulp_over_limit", "not_occ_skill_has_points", "mythos_no_raise", "ha_over_cap_review")


def _points_key(code: str, p, who: Owner) -> str:
    return f"points:{code}:{who.occupation}:{p.get('skill') or ''}"


def _error_fix(inv, m, who: Owner) -> Optional[Finding]:
    """The fix for one of the check's errors (None: picks_missing, listed per group instead), with its key."""
    code, p = getattr(m, "code", None), getattr(m, "params", {})
    pulp = inv.is_pulp
    sheet = _step("archetype") if pulp else ("editor",)
    if code == "picks_missing":
        return None
    if code == "enter_characteristics":          # one problem while any characteristic or Luck is missing
        return _stop(m, Words("u5_fix_chars"), sheet, 0, key="chars:missing")
    if code == "sw_p_con_zero":
        return _stop(m, Words("sw_p_fix_con"), sheet, 0, key="chars:con_zero")
    if code == "sw_p_san_zero":
        if inv.experience_package:
            return _stop(m, Words("sw_p_fix_san"), PACKAGE, 0, key=f"package:san_zero:{who.package}")
        return _stop(m, Words("sw_p_fix_san"), sheet, 0, key="chars:san_zero")
    if code == "archetype_required":
        return _stop(m, Words("u5_fix_archetype"), _step("archetype"), 1, key="archetype:missing")
    if code == "core_pending":
        return _stop(m, Words("u5_fix_core", {"stat": p.get("stat")}), _step("archetype"), 1,
                     key=f"archetype:core:{who.archetype}")
    if code in ("talents_too_few", "u1_talents_too_few_1"):
        n = int(p.get("n", 0)) - int(p.get("have", 0))
        return _stop(m, Words("u5_fix_talent_1" if n == 1 else "u5_fix_talent_n", {"n": n}), _step("talents"), 2,
                     key="talents:count")
    if code == "sw_o_talents_over":
        return _stop(m, Words("pc_btn_talents"), _step("talents"), 2, key="talents:over")
    if code == "talent_required_missing":
        return _stop(m, Words("u5_fix_take_talent", {"talent": p.get("key")}), _step("talents"), 2,
                     key=f"talents:required:{p.get('key')}")
    if code in PSYCHIC_STOPS:
        t = pulp_data.talent("psychic_power")
        if code == "b16h_psy_stop_talent":
            return _stop(m, Words("u5_fix_take_talent", {"talent": t.name}), _step("talents"), 2,
                         key="talents:required:psychic_power")
        return _stop(m, Words("u5_fix_choice", {"talent": t.name, "what": Each("u5_what_power")}),
                     ("choice", "psychic_power"), 2, True, key="choice:psychic_power")
    if code in ("manual_mythos", "manual_value"):
        return Finding(STOP, (m, Words("u5_use_menu")), None, None, 4)
    if code == "occ_overspent":
        return _stop(m, Words("u5_fix_back_occ", {"n": p.get("n")}), ALLOC, 5, key=f"points:occ_over:{who.occupation}")
    if code == "int_overspent":
        return _stop(m, Words("u5_fix_back_int", {"n": p.get("n")}), ALLOC, 5, key="points:int_over")
    if code == "credit_range":
        return _stop(m, Words("u5_fix_credit", {"min": p.get("min"), "max": p.get("max")}), ALLOC, 5,
                     key=f"credit:{who.occupation}")
    if code == "arch_overspent":
        return _stop(m, Words("u5_fix_back_arch", {"n": p.get("n")}), ARCH_POINTS, 6,
                     key=f"arch_points:over:{who.archetype}")
    if code == "arch_points_off_list":
        return _stop(m, Words("u5_fix_arch_points"), ARCH_POINTS, 6,
                     key=f"arch_points:off_list:{who.archetype}:{p.get('skill') or ''}")
    if code == "xp_overspent":
        return _stop(m, Words("u5_fix_back_pkg", {"n": p.get("n")}), PACKAGE, 7, key=f"package:over:{who.package}")
    if code == "xp_off_list":
        return _stop(m, Words("u5_fix_pkg_points"), PACKAGE, 7,
                     key=f"package:off_list:{who.package}:{p.get('skill') or ''}")
    if code == "xp_group_full":
        return _stop(m, Words("u5_fix_pkg_points"), PACKAGE, 7, key=f"package:group:{who.package}:{p.get('group')}")
    if code == "xp_points_without":
        return _stop(m, Words("u5_fix_pkg_points"), PACKAGE, 7, key="package:points_without")
    if code == "xp_campaign_refuses":
        return _stop(m, Words("u5_fix_drop_pkg"), PACKAGE, 7, key=f"package:refused:{who.package}")
    if code in ("xp_age_unset", "xp_age_low"):        # one problem, the package's minimum age, age unset or low
        return _stop(m, Words("u5_fix_age", {"min": p.get("min"), "package": p.get("package")}), ("bio",), 8, True,
                     key=f"package:age:{who.package}")
    if code is not None and (code in POINT_CODES or code.startswith(("b15c_err_", "over_max"))):
        return _stop(m, Words("u5_fix_points"), ALLOC, 5, key=_points_key(code, p, who))
    return _stop(m, None, None, 9)


def _warning_fix(m, who: Owner) -> Finding:
    code, p = getattr(m, "code", None), getattr(m, "params", {})

    def note(button: Optional[Words] = None, go: Optional[tuple] = None, order: int = 9, key: str = "") -> Finding:
        return Finding(NOTE, (m,), button, go, order, key=key)
    if code == "warn_occ_unspent":
        return note(Words("u5_fix_spend_occ", {"n": p.get("n")}), ALLOC, 5, f"points:occ_unspent:{who.occupation}")
    if code == "warn_int_unspent":
        return note(Words("u5_fix_spend_int", {"n": p.get("n")}), ALLOC, 5, "points:int_unspent")
    if code in ("b15c_warn_others", "fx17a3_move"):
        return note(Words("u5_fix_points"), ALLOC, 5, _points_key(code, p, who))
    if code == "warn_arch_unspent":
        return note(Words("u5_fix_spend_arch", {"n": p.get("n")}), ARCH_POINTS, 6, f"arch_points:unspent:{who.archetype}")
    if code == "xp_warn_unspent":
        return note(Words("u5_fix_spend_pkg", {"n": p.get("n")}), PACKAGE, 7, f"package:unspent:{who.package}")
    if code in ("ag_line_pending", "ag_line_unset", "ag_line_stale", "ag_line_applied", "ag_line_skipped"):
        # a note with a button to the Age step (also once done, to look again or undo); one key whatever its state,
        # so the Age step's own saves stay on it, with their rolls
        return note(Words("ag_fix_enter_age" if code == "ag_line_unset" else "ag_fix_age"), _step("age"), 0, "note:age")
    return note()


def _choice_fixes(inv) -> List[Finding]:
    """A held talent whose choice is not made yet (Fast Load's firearm, Psychic Power's power)."""
    if not inv.is_pulp:
        return []
    out = []
    for k in inv.talents:
        if not needs_choice(k):
            continue
        t = pulp_data.talent(str(k))
        kind = choice_kind(k)
        if kind == "skill":
            what = "u5_what_power" if "@psychic" in (t.choice.get("from") or ()) else "u5_what_weapon"
        else:
            what = "u5_what_lore" if kind == "lore" else "u5_what_text"
        out.append(Finding(NOTE, (Words("u5_choice_missing", {"talent": t.name}),),
                           Words("u5_fix_choice", {"talent": t.name, "what": Each(what)}), ("choice", str(k)), 2, True,
                           key=f"choice:{k}"))
    return out


def story_owed(t, rest) -> bool:
    """Whether the package still asks something of the backstory: fewer of its boxes filled than it asks for, or
    (Mythos) how the investigator knows of the Mythos not written yet."""
    filled = sum(1 for b in t.package.backstory_of if (rest.backstory.get(b) or "").strip())
    if t.package.backstory_of and filled < max(1, t.package.backstory_count):
        return True
    return bool(t.package.how_known and not (rest.backstory.get("tomes") or "").strip())


def _story_fixes(conn, inv, who: Owner) -> Tuple[List[Finding], List[Finding]]:
    """(the package's backstory reminder while it still asks for entries, the optional parts of the sheet not
    done)."""
    rest = sr.load(conn, inv.id)
    t = xp.taken(conn, inv)
    reminders: List[Finding] = []
    if t is not None and story_owed(t, rest):        # every button stays until what the package asks is there
        forms = xp.backstory_asks(t)
        for n, form in enumerate(forms):
            button = (Words("u5_fix_pkg_story") if len(forms) == 1
                      else Words("u5_fix_pkg_story_form", {"form": Each(f"b1_btn_form_{form}")}))
            reminders.append(Finding(STORY, (Reminder(t),) if n == 0 else (), button, ("form", form), 8, True,
                                     key=f"package:story:{who.package}:{form}"))
    optional: List[Finding] = []
    if t is None and xp.campaign_allows(conn, inv)[0]:
        optional.append(Finding(NOTE, (Words("u5_opt_package"),), Words("u5_fix_take_pkg"), PACKAGE, 7,
                                key="optional:package"))
    if not rest.backstory_filled:
        optional.append(Finding(NOTE, (Words("u5_opt_backstory"),), Words("u5_fix_backstory"), ("page", "backstory"), 8,
                                key="optional:backstory"))
    if rest.key_connection is None:          # a note, once (Keeper Rulebook p. 45)
        reminders.append(Finding(KEY, (Words("sw_p_key_unset"),), Words("sw_p_fix_key"), ("page", "backstory"), 8,
                                 key="story:key_connection"))
    if not rest.weapons:
        optional.append(Finding(NOTE, (Words("u5_opt_weapons"),), Words("u5_fix_weapons"), ("weapons",), 8,
                                key="optional:weapons"))
    if not (rest.gear or "").strip():
        optional.append(Finding(NOTE, (Words("u5_opt_gear"),), Words("u5_fix_gear"), ("gear",), 8, True,
                                key="optional:gear"))
    return reminders, optional


def _low_hp_notes(conn, inv) -> List[Finding]:
    """The hit points the campaign the draft is made for gives it at Finish (Pulp Cthulhu p. 42)."""
    low = low_hp_in_force(conn, inv)
    if low is None or (not low and not inv.low_pulp_hp):
        return []
    hp = hp_in_force(conn, inv).derived().hp_max
    if hp is None:
        return []
    camp = creation_rules(conn, inv).campaign
    return [Finding(NOTE, (Words("sw_p_low_hp_review" if low else "sw_p_full_hp_review",
                                 {"campaign": camp.name, "hp": hp}),))]


def finish_errors(inv, check) -> list:
    """Everything Finish would refuse now (InvestigatorService.finalize): a characteristic or Luck not entered
    yet, then the creation check's errors. The one list Review shows and enables Finish by."""
    errors = list(check.errors)
    if not inv.is_complete:          # finalize's first refusal, which the creation check does not make
        errors = [e for e in errors if getattr(e, "code", None) != "enter_characteristics"]
        errors.insert(0, Msg("enter_characteristics", stats=", ".join(inv.missing_characteristics)))
    # Zero CON or starting Sanity stops Finish.
    return [*zero_stops(inv), *errors]


# where an imported draft's warnings are fixed (cocbot.export.sheet_import GO_*): (go, button, returns)
IMPORT_GO = {"alloc": (("imported_alloc",), "b16i_fix_points", False),        # ReviewStepView._imported_alloc
             "credit": (("imported_alloc", "credit_rating"), "b16i_fix_credit", False),
             "occupation": (_step("occupation"), "b16i_fix_occupation", False),
             "archetype": (_step("archetype"), "b16i_fix_archetype", False),
             "talents": (_step("talents"), "b16i_fix_talents", False), "weapons": (("weapons",), "b16i_fix_weapons", False),
             "bio": (("bio",), "b16i_fix_bio", True), "story": (("page", "backstory"), "b16i_fix_story", False),
             "package": (PACKAGE, "b16i_fix_package", False)}


# an imported draft's warning screens, each one problem while any of its warnings holds: whose it is
IMPORT_SCOPE = {"alloc": "occupation", "credit": "occupation", "talents": "archetype", "package": "package"}


def _import_fixes(inv, warned, button_text: Callable[[Words], str], who: Owner) -> List[Finding]:
    """An imported draft's warnings (sheet_import.finish_warnings), each with the screen that fixes
    it, one button per screen (the same target and the same button as the player reads it, ``button_text``);
    one of Review's own errors keeps its own button, shown as a warning."""
    out: List[Finding] = []
    shown = set()
    for m, go in warned:
        if go == "check":
            fx = _error_fix(inv, m, who) or _stop(m)
            fx = Finding(IMPORTED, fx.says, fx.button, fx.go, fx.order, fx.returns, fx.key)
        elif go == "chars":           # where the characteristics are entered, as CON 0's own button
            fx = Finding(IMPORTED, (m,), Words("fx15i_fix_chars"), _step("archetype") if inv.is_pulp else ("editor",), 5,
                         key="import:chars")
        elif go in IMPORT_GO and not (go in ("archetype", "talents") and not inv.is_pulp):
            where, code, returns = IMPORT_GO[go]
            scope = getattr(who, IMPORT_SCOPE[go]) if go in IMPORT_SCOPE else ""
            fx = Finding(IMPORTED, (m,), Words(code), where, 5, returns, key=f"import:{go}:{scope}")
        else:
            fx = Finding(IMPORTED, (m,))
        seen = (repr(fx.go), button_text(fx.button) if fx.button is not None else None)
        if fx.button is not None and seen in shown:
            fx = Finding(fx.mark, fx.says, None, None, fx.order)          # the screen has its button already
        elif fx.button is not None:
            shown.add(seen)
        out.append(fx)
    return out


def findings(svc, inv, check, button_text: Callable[[Words], str]) -> Findings:
    """Review's list for a draft (svc: its CreationService; button_text: how the screen words a button, which the
    one-button-per-screen rule for an imported draft compares; check: svc.check_for(inv), whose warnings this
    reads and leaves as the list's notes for the Keeper)."""
    conn = svc.conn
    occ = svc.occupation_of(inv)
    who = owner(conn, inv, occ)
    f = Findings()
    errors = finish_errors(inv, check)
    warned = []
    if inv.imported_sheet:          # only what stops every draft stops it; the rest are warnings
        hard = si.finish_stops(conn, inv)
        warned = [w for w in si.finish_warnings(conn, inv)     # a stop is listed once, with the stops
                  if getattr(w[0], "code", None) not in hard]
        errors = [e for e in errors if getattr(e, "code", None) in hard]
        f.imported = len(warned)
        # finish_warnings reads these from the imported values.
        check.warnings = [w for w in check.warnings if getattr(w, "code", None) not in UNSPENT_NOTE_CODES | si.REPLACED]
    f.finish_ok = not errors
    stops = _pick_fixes(conn, inv, occ, who) if any(getattr(e, "code", None) == "picks_missing" for e in errors) else []
    stops += [x for x in (_error_fix(inv, e, who) for e in errors) if x is not None]
    if errors and not stops:          # a refusal with no line of its own still says so
        stops = [_stop(errors[0])]
    f.stops = sorted(stops, key=lambda x: x.order)                  # in the order next_step would visit them
    check.warnings = [*decode_msgs(inv.creation_notes), *check.warnings]
    warnings = [_warning_fix(w, who) for w in check.warnings]
    reminders, f.optional = _story_fixes(conn, inv, who)
    choices = _choice_fixes(inv)
    # A draft can hold points in several powers. List each problem, but ask for the single choice only once.
    power = [x for x in f.stops if x.go == ("choice", "psychic_power")]
    if power:
        choices = [x for x in choices if x.go != power[0].go]
        for extra in power[1:]:
            extra.button = None
    f.notes = [x for x in warnings if x.go] + choices + reminders + [x for x in warnings if not x.go]
    f.notes += _low_hp_notes(conn, inv)
    f.notes = _import_fixes(inv, warned, button_text, who) + f.notes
    if inv.quick_skills and check.quick is None:
        f.notes.append(Finding(NOTE, (Msg("finish_quick_reset"),)))
    f.keeper_notes = len(check.warnings) + len(warned)
    return f


def find(f: Findings, key: str) -> Optional[Finding]:
    """The finding with a button that has this key on a fresh reading (None: that problem is no longer listed)."""
    return next((x for x in f.buttons() if x.key == key), None)


@dataclass(frozen=True)
class Resume:
    """Where /character creation reopens a draft: the step, its state, the text key of the line saying why, and
    the finding that line names (u5_why_next: its button, else its line)."""
    step: str
    state: dict
    why: str
    fix: Optional[Finding] = None


def resume(svc, inv, button_text: Callable[[Words], str]) -> Optional[Resume]:
    """Where the draft's steps send it (creation_steps.resume_at); else Review when nothing stops Finish (optional
    things may remain), otherwise the screen of the first thing that does, in next_step's order. None: the draw
    decides alone (not a draft; characteristics to enter first)."""
    at = creation_steps.resume_at(svc, inv)
    if at is None:
        return None
    first, why = at
    if why:
        return Resume(first, {}, why)
    f = findings(svc, inv, svc.check_for(inv), button_text)
    if not f.stops:
        return Resume("review", {}, "u5_why_review")
    fix = f.stops[0]
    if first == "choices":
        state = dict(fix.go[2]) if fix.go and fix.go[:2] == ("step", "choices") else {}   # else Choices from its start
        return Resume("choices", state, "u5_why_choices")
    if fix.go and fix.go[0] == "step":
        return Resume(fix.go[1], dict(fix.go[2]), "u5_why_next", fix)
    return Resume("review", {}, "u5_why_next", fix)


__all__ = ["ALLOC", "ARCH_POINTS", "Each", "Finding", "Findings", "IMPORT_GO", "IMPORTED", "KEY", "NOTE", "PACKAGE",
           "Owner", "Reminder", "Resume", "STOP", "STORY", "Slot", "Words", "find", "finish_errors", "findings", "resume",
           "story_owed"]
