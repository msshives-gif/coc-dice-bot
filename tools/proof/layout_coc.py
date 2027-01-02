"""Classify physical tables and historical facts for the CoC proof."""
from dataclasses import fields
from functools import lru_cache
import json
import re

if __package__:
    from . import journal_facts
    from .schema_coc import (ARCHIVE, CAMPAIGNS, CAMPAIGNS_WITH_DETAILS, CAMPAIGN_TABLES, EMPTY,
                             HISTORY_FIELDS, QUESTION_LINKS, with_history, with_questions, with_tests,
                             IDENTITY, JOURNAL, RETIRED_COLUMNS, RETIRED_TABLES,
                             ROLL_COLUMNS, ROLL_DETAILS, SEPARATE_DETAILS, SHEETS, SHEETS_WITH_DETAILS)
else:
    import journal_facts
    from schema_coc import (ARCHIVE, CAMPAIGNS, CAMPAIGNS_WITH_DETAILS, CAMPAIGN_TABLES, EMPTY,
                            HISTORY_FIELDS, QUESTION_LINKS, with_history, with_questions, with_tests,
                            IDENTITY, JOURNAL, RETIRED_COLUMNS, RETIRED_TABLES,
                            ROLL_COLUMNS, ROLL_DETAILS, SEPARATE_DETAILS, SHEETS, SHEETS_WITH_DETAILS)

# Membership and condition times can affect ordering or a later roll.
STAMP = {"imported_at"}  # legacy import audit time only. Other stamps can determine ordering.
CATALOGUE = {"occupation", "definition", "translation", "alias", "category"}
EXTRA = {
    "hero": "hp mp san hpMax mpMax sanMax startingLuck damageBonus build move weapons suspended understanding recentRecovery",
    "decision": "allowed",
    "campaign": "history waiting day phase recentRecovery",
    "participation": "sanLost startSan horrors selfHelp consciousRound toughLeft lastRecovery treatmentDay",
    "run": "active count end",
}
SOURCE = {"hero": "cocbot/characters/models.py:99", "decision": "cocbot/campaigns/questions.py:109",
          "campaign": "cocbot/campaigns/service.py:57", "participation": "cocbot/campaigns/sanity_day.py:159",
          "run": "cocbot/pulp/runs.py:153"}


@lru_cache(maxsize=None)
def field_name(col):
    if col == "occupation_id":
        return "occupationCard"
    parts = col.removesuffix("_json").removesuffix("_id").replace("investigator", "hero").split("_")
    return parts[0] + "".join(x.title() for x in parts[1:])


@lru_cache
def sources(root):
    result = {}
    paths = list((root / "data/sql").glob("[0-9]*.*"))
    paths.extend((root / "engine/schema").glob("[0-9]*.sql"))
    for p in sorted(paths):
        if p.suffix not in (".sql", ".py"):
            continue
        text = re.sub(r"--[^\n]*", "", p.read_text("utf-8-sig"))
        for match in re.finditer(r"(?:CREATE TABLE (?:IF NOT EXISTS )?|ALTER TABLE )(\w+)\b([^;\x22]+)", text, re.I):
            for token in re.finditer(r"\b\w+\b", match[2]):
                line = text.count("\n", 0, match.start(2) + token.start()) + 1
                result.setdefault((match[1], token[0]), f"{p.relative_to(root).as_posix()}:{line}")
    return result


def origin(root, table, col):
    return sources(root)[table, col]


def schema(db):
    names = {t for t, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
             if not t.startswith("sqlite_")}
    declared = JOURNAL if "control_generation" in names else ARCHIVE
    details = bool(names.intersection(ROLL_DETAILS))
    if "coc_sheets" in names:
        if "campaign_records" in names:
            declared = CAMPAIGNS_WITH_DETAILS if details else CAMPAIGNS
        else:
            declared = SHEETS_WITH_DETAILS if details else SHEETS
    elif details:
        declared = SEPARATE_DETAILS
    if "question_records" in names:
        declared = with_questions(declared)
    if "coc_creation_log_off" in names:
        declared = declared | {"coc_creation_log_off": ("creation_log_off", "campaign_id")}
    if "posts" in names:
        declared = declared | {"posts": (None, journal_facts.POST_COLUMNS)}
    if "open_builds" in names:
        declared = declared | journal_facts.BUILD_TABLES
    shown = "roll_counter" in names
    if shown:
        declared = declared | {"roll_counter": journal_facts.COUNTER,
                               "rolls": ("roll", declared["rolls"][1] + " shown_id")}
    if "waiting_hidden" in names:
        declared = declared | journal_facts.WAITING
    logical = declared
    if "event_reversals" in names:
        declared = with_history(logical)
    if "payments" in names:
        declared = with_tests(declared, shown=shown)
    if "archived_characters" in names:
        declared = declared | {"archived_characters": ("archived", "character_id archived_at archived_by")}
    if "campaign_counts" in names:
        declared = declared | journal_facts.COUNT_TABLES
    if names != declared.keys():
        raise ValueError(f"unclassified or missing tables {sorted(names ^ declared.keys())}")
    result = {}
    for table, (group, cols) in declared.items():
        info = list(db.execute(f'PRAGMA main.table_xinfo("{table}")'))
        if [c[1] for c in info] != cols.split():
            raise ValueError(f"unclassified fields in {table}: {[c[1] for c in info]}")
        if len(set(map(field_name, cols.split()))) != len(info):
            raise ValueError(f"ambiguous fact names in {table}")
        result[table] = group, cols.split(), [c[0] for c in sorted(info, key=lambda x: x[5]) if c[5]]
        if group == "roll" and result[table][2] != [0]:
            raise ValueError(f"expected roll_id key in {table}")
    if details and [x[1] for x in db.execute("PRAGMA table_xinfo(coc_roll_details)")] != ROLL_COLUMNS:
        raise ValueError("wrong view columns on coc_roll_details")
    if "coc_sheets" in names:
        views = [("coc_sheets", "investigators", [0]), ("active_characters", "active_investigators", [0, 1])]
        if "campaign_records" in names:
            views.extend((physical, old, key) for old, (physical, key, _) in CAMPAIGN_TABLES.items())
        if "question_records" in names:
            views.append(("question_records", "questions", [0]))
        if "payments" in names:
            if any(result[t][2] != key for t, key in (("tests", [0]), ("test_versions", [0, 1]),
                                                     ("payments", [0]), ("contests", [0]))):
                raise ValueError("wrong test key")
            for t in ("rolls", "roll_events"):
                if [x[1] for x in db.execute(f"PRAGMA table_xinfo({t})")] != logical[t][1].split():
                    raise ValueError(f"wrong view columns on {t}")
                result[t] = logical[t][0], logical[t][1].split(), [0]
        if "event_reversals" in names:
            if any(result[t][2] != key for t, key in (("events", [0]), ("event_reversals", [0]),
                                                     ("event_notes", [0, 1]))):
                raise ValueError("wrong history key")
            # Keep handle allocation in the old order. The two logical rows
            # are decoded together from the three checked physical tables.
            result = {t: result[t] if t in result else (group, cols.split(), [0])
                      for t, (group, cols) in logical.items() if t != "events" and not (
                          "payments" in names and t in ("tests", "test_versions", "contests"))}
            for t in ("campaign_events", "sheet_quiet_events"):
                views.append((t, t, [0]))
        for table, original, key in views:
            if result[table][2] != key:
                raise ValueError(f"wrong key on {table}")
            columns = JOURNAL[original][1].split()
            if [x[1] for x in db.execute(f"PRAGMA table_xinfo({original})")] != columns:
                raise ValueError(f"wrong view columns on {original}")
            result[table] = result[table][0], columns, key
        if result["characters"][2] != [0] or result["receipts"][2] != [0]:
            raise ValueError("wrong journal key")
    return result


RETIRED_GROUPS = {ARCHIVE[t][0] for t in RETIRED_TABLES}
RETIRED_FIELDS = {ARCHIVE[t][0]: {field_name(c) for c in cols} for t, cols in RETIRED_COLUMNS.items()}


def project_reference(row, counts):
    """Seeds and replacements are whole facts. Unchanged rows inherit the previous check."""
    facts = row["facts"]
    location = row.get("scenario", row.get("seed")), row.get("step", 0)
    runs = {}
    for path, fact in list(facts.items()):
        group = path.partition("/")[0]
        if group in ("build", "buildPress"):
            # Old unshifted fixtures allocated characters in hero handle order.
            # A deletion still has a key. Only the build key names a character.
            if group == "build":
                number, = json.loads(path.partition("/")[2])
                if fact is not None and fact["character"] != number:
                    raise ValueError(f"{location} build key names a different character")
                if type(number) is int:
                    target = f'build/["h{number}"]'
                    if target in facts:
                        raise ValueError(f"{location} duplicate build {target}")
                    facts[target] = facts.pop(path)
            if fact is not None:
                if type(fact["character"]) is int:
                    fact["character"] = f"h{fact['character']}"
                if runs.setdefault(fact["run"], fact["character"]) != fact["character"]:
                    raise ValueError(f"{location} build claim names a different character")
        if group in RETIRED_GROUPS:
            raise ValueError(f"{location} retired row {path}")
        if group == "decision" and fact and fact.get("kind") == "creation.arrange":
            # Old tapes kept the raw campaign in this tuple. The unshifted fixture
            # allocated campaigns in handle order. Require the decision to agree.
            link = fact["snapshot"]["link"]
            if type(link[0]) is int:
                campaign = f"c{link[0]}"
                if campaign != fact["campaign"]:
                    raise ValueError(f"{location} arrangement link names a different campaign")
                link[0] = campaign
        if group not in RETIRED_FIELDS or fact is None or path.endswith("/computed"):
            continue
        for key in RETIRED_FIELDS[group].intersection(fact):
            value = fact.pop(key)
            if value is not None and not (type(value) is int and value == 0):
                raise ValueError(f"{location} retired field {path}.{key} = {value!r}")
            counts[f"{group}.{key}={value}"] += 1


def check_metadata(table, rows, previous):
    if table == "roll_counter":
        return journal_facts.check_counter(rows)
    if table in EMPTY and rows:
        raise ValueError(f"unexpected row in unused table {table}")
    if table == "control_generation" and (len(rows) != 1 or rows[0][0] != 1):
        raise ValueError("expected one control generation")
    if previous is not None and previous != rows:
        raise ValueError(f"metadata changed during play in {table}")


def describe(db, inv, root, r):
    layout = schema(db)
    for table, (group, cols, pk) in layout.items():
        if group is None:
            continue
        for col in cols:
            if col not in STAMP and not (table in ROLL_DETAILS and col == "roll_id"):
                source, column = table, col
                if table == "coc_sheets" and col in IDENTITY:
                    source, column = "characters", IDENTITY[col]
                if table in ("active_characters", "campaign_cast") and col == "investigator_id":
                    column = "character_id"
                if table == "question_records":
                    column = QUESTION_LINKS.get(col, col)
                if table == "campaign_people" and col == "pending_investigator_id":
                    column = "pending_character_id"
                if table == "campaign_settings" and col == "rules_json":
                    column = "settings"
                if "tests" not in layout and table == "rolls":
                    source, column = {
                        "shown_id": ("tests", "shown_id"),
                        "roll_id": ("tests", "test_id"), "user_id": ("tests", "roller"),
                        "investigator_id": ("tests", "character_id"), "campaign_id": ("tests", "campaign_id"),
                        "channel_id": ("tests", "channel"), "subject_kind": ("tests", "subject"),
                        "subject_label": ("tests", "label"), "rules_version": ("tests", "rules_version"),
                        "visibility": ("tests", "visibility"), "attempt": ("tests", "parent_test_id"),
                        "parent_roll_id": ("tests", "parent_test_id"), "opposed_of": ("contests", "first_test_id"),
                        "state_version": ("test_versions", "version"), "created_at": ("tests", "created_at"),
                        "updated_at": ("test_versions", "created_at"),
                    }.get(col, ("test_versions", "record"))
                if "tests" not in layout and table == "roll_events":
                    source = "payments"
                    column = {"event_id": "payment_id", "roll_id": "test_id", "actor_user_id": "actor",
                              "kind": "kind", "request_id": "external_key", "created_at": "created_at"}.get(col, "record")
                if "events" not in layout:
                    if table == "campaign_events":
                        source, column = HISTORY_FIELDS.get(col, ("events", col))
                    if table == "sheet_quiet_events":
                        source, column = "events", "quiet"
                inv.add("fact", group + "." + field_name(col), origin(root, source, column))
    for group, names in EXTRA.items():
        for key in names.split():
            loc = {"weapons": "cocbot/characters/sheet_values.py:111", "suspended": "cocbot/pulp/service.py:412",
                   "understanding": "cocbot/pulp/understanding.py:16", "recentRecovery": "cocbot/pulp/service.py:431",
                   "treatmentDay": "cocbot/pulp/psychoanalysis.py:155"}.get(key, SOURCE[group])
            inv.add("fact", group + "." + key, loc)
    for f in fields(r.rules.CampaignRules):
        inv.add("fact", "rules." + f.name, "cocbot/campaigns/rules.py:46")
