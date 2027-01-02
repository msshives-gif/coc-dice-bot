"""The shared journal's tables (engine/schema), read once for every game that stores its play there.

A game's facts module adds its own tables and links (facts_im.py). The reader classifies every table and every
column, compares each read with the previous one cell by cell, and turns stored numbers into scenario-local
handles, so a tape replays against a database whose numbers start elsewhere (renumber.py).
CoC's reader (facts_coc.py) keeps its own older mapping of these tables: its tape's fact names predate this module.
"""
from collections import Counter
from contextlib import contextmanager
from functools import lru_cache
import json
from pathlib import Path
import re
import sqlite3

COUNTER = (None, "singleton public_number last_test")

# table -> (fact group, columns in order). A None group is metadata: read and held unchanged, never a fact.
BUILD_TABLES = {
    "open_builds": ("build", "character_id run guild channel message screen presser"),
    "build_presses": ("buildPress", "request run character_id presser"),
}

WAITING = {"waiting_hidden": ("dismissal", "hidden_id campaign_id viewer entry digest hidden_at")}


def waiting_entry(ids, value, messages, *, first=False):
    """Translate the stored references in the menu choice, keeping the actual occurrence."""
    if re.fullmatch(r"q[0-9]+", value):
        return ["q", ids.get("decision" if first else "question", value[1:])]
    kind, number, *parts = value.split(":")
    if kind == "party":
        return [kind, messages[number], *parts]
    if kind == "pay":
        return [kind, ids.get("hero", number), ids.get("payment", parts[0])]
    if kind == "claim":
        return [kind, ids.get("decision", number), ids.get("history", parts[0])]
    if kind == "roll" and len(parts) == 2:
        return [kind, ids.get("roll", number), parts[0], ids.get("history", parts[1])]
    if kind == "owed":
        return [kind, ids.get("sheet", number), ids.get("event", parts[0])]
    if kind == "outside":
        return [kind, ids.get("sheet", number), ids.get("request", ":".join(parts))]
    group = "event" if kind in ("quote", "engagement", "death") else "roll"
    return [kind, ids.get(group, number), *parts]


COUNT_TABLES = {
    "campaign_counts": ("counts", "campaign_id revision actor request created_at operation reason previous balances holds"),
}
SCHEMA = {
    "bug_reports": ("report", "report_id created_at reporter_id guild_id channel_id campaign_id character_id "
                              "sheet_rev roll_id text version variant language context_json status closed_by closed_at closing_note"),
    "bug_report_shares": ("reportShare", "report_id body"),
    "active_characters": ("selection", "user_id scope character_id updated_at"),
    "campaign_cast": ("cast", "campaign_id character_id user_id status joined_at updated_at"),
    "campaign_links": ("link", "link_order channel_id campaign_id guild_id added_by added_at"),
    "campaign_people": ("member", "campaign_id user_id role status invited_by pending_character_id updated_at"),
    "campaign_records": ("campaign", "campaign_id name status created_by created_at"),
    "campaign_settings": ("settings", "campaign_id version settings created_by created_at"),
    "characters": ("character", "character_id owner name variant revision"),
    "contests": ("contest", "contest_id version state first_test_id second_test_id starter channel may until "
                            "first_post second_post origin"),
    "control_generation": (None, "singleton lineage generation started_at"),
    "event_causes": ("cause", "event_id kind record_id version"),
    "event_notes": ("note", "event_id key value"),
    "event_reversals": ("reversal", "event_id reversed_by"),
    "events": ("event", "event_id request action kind character_id actor authority reason lines follows reads "
                        "reverts pays paid_test_id paid_version created_at campaign_id quiet ref origin reason_given"),
    "payments": ("payment", "payment_id test_id version actor kind record external_key created_at event_id"),
    "question_records": ("question", "question_id kind campaign_id character_id test_id object_id event_id "
                                     "condition_id episode_id channel_id message_id audience user_id snapshot "
                                     "asked_at status answer answered_by ended_at"),
    "receipts": ("receipt", "request outcome created_at confirmation"),
    "schema_migrations": (None, "version name applied_at"),
    "sheet_outbox": ("outbox", "id interaction_id channel_id actor_id investigator_id name field detail skill_names "
                               "old_value new_value maximum history_id attack reason language delivery late created_at"),
    "test_versions": ("version", "test_id version request kind record source rereads throws chosen price paid_by "
                                 "created_at origin"),
    "tests": ("test", "test_id request roller character_id typed_name subject label channel rules_version replaces "
                      "contest_id post last_roll_or_choice_at created_at origin parent_test_id campaign_id visibility "
                      "was_character local_channel permanent"),
    "user_preferences": ("preference", "user_id language updated_at"),
}
# Columns that hold another row's number, by the handle group they name.
LINKS = {
    "report_id": "report", "roll_id": "roll",
    "character_id": "sheet", "pending_character_id": "sheet", "investigator_id": "sheet",
    "test_id": "roll", "first_test_id": "roll", "second_test_id": "roll", "paid_test_id": "roll",
    "replaces": "roll", "parent_test_id": "roll",
    "contest_id": "contest", "event_id": "event", "action": "event", "follows": "event", "reverts": "event",
    "reversed_by": "event", "history_id": "event", "payment_id": "payment", "question_id": "question",
    "campaign_id": "campaign", "link_order": "link", "object_id": "object", "episode_id": "episode",
}
POSTS = {"post", "first_post", "second_post", "message_id"}               # a recorded message
REQUESTS = {"request", "external_key", "interaction_id", "confirmation"}  # one action's identity, often a uuid
JSON_COLUMNS = {"holds", "balances", "previous", "lines", "reads", "pays", "record", "throws", "price", "outcome", "snapshot", "settings", "answer",
                "paid_by"}
KINDS = {"test": "roll", "contest": "contest", "sheet": "sheet", "character": "sheet", "event": "event"}  # a row by its kind


RENAMES = {}   # (table, column) -> fact name, where two columns would give one name; a game's facts module adds its own


@lru_cache(maxsize=None)
def field_name(col, table=""):
    if (table, col) in RENAMES:
        return RENAMES[table, col]
    parts = col.removesuffix("_json").removesuffix("_id").split("_")
    return parts[0] + "".join(x.title() for x in parts[1:])


@contextmanager
def readonly(uri, r):
    """The game's database through a read-only connection with an allowlist of read operations."""
    target = str(uri)
    if not target.startswith("file:"):
        target = Path(target).resolve().as_uri()
    if "mode=memory" not in target:
        target += ("&" if "?" in target else "?") + "mode=ro"
    db = sqlite3.connect(target, uri=True)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.set_authorizer(lambda op, *args: sqlite3.SQLITE_OK if op in
                          (sqlite3.SQLITE_READ, sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION,
                           sqlite3.SQLITE_RECURSIVE) or (op == sqlite3.SQLITE_PRAGMA and args[0] in
                                                        ("table_info", "table_xinfo", "schema_version"))
                          else sqlite3.SQLITE_DENY)
        yield db
        if db.total_changes:
            raise ValueError("fact reader wrote to database")
    finally:
        db.close()


POST_COLUMNS = "about_kind about_id side destination part message_id private context"


def addresses(db, *, reveals=None, receipts=None, attempts=None):
    """Editable public posts in the test's channel. Collect explicit public copies separately."""
    found = {}
    for kind, number, side, channel, part, message, private, context in db.execute("SELECT * FROM posts"):
        if kind == "publication_attempt" and attempts is not None:
            if (side or part or private != 1 or message or not channel or context is not None or number in attempts
                    or not db.execute("SELECT 1 FROM tests WHERE test_id=? AND visibility='concealed'",
                                      (number,)).fetchone()):
                raise ValueError(f"invalid private publication attempt for {number}")
            attempts[number] = channel
            continue
        if kind == "event" and receipts is not None:
            purpose = json.loads(context)
            if (side or private or not channel or not message or not isinstance(purpose, str)
                    or (number, channel, purpose) in receipts
                    or not db.execute("SELECT 1 FROM events WHERE event_id=?", (number,)).fetchone()):
                raise ValueError(f"invalid event receipt for {number}")
            receipts[number, channel, purpose] = message, part
            continue
        if kind == "reveal" and reveals is not None:
            if side or part or private or number in reveals or not db.execute(
                    "SELECT 1 FROM tests WHERE test_id=? AND visibility IN ('concealed','sealed')", (number,)).fetchone():
                raise ValueError(f"invalid reveal for {number}")
            reveals[number] = channel, message
            continue
        if kind == "test" and side == 0:
            test = number
        elif kind == "contest" and side in (1, 2):
            row = db.execute("SELECT first_test_id,second_test_id FROM contests "
                             "WHERE contest_id=? AND channel=?", (number, channel)).fetchone()
            test = row[side - 1] if row else None
        else:
            raise ValueError("unknown post target")
        if private or part or test in found or not db.execute(
                "SELECT 1 FROM tests WHERE test_id=? AND contest_id IS ? AND channel=? AND visibility='public'",
                (test, number if side else None, channel)).fetchone():
            raise ValueError(f"invalid post for {kind} {number}, side {side}")
        found[test] = message
    return found


def schema(db, declared):
    """Every table classified, every column named in order; anything else stops the reader."""
    names = {t for t, in db.execute("SELECT name FROM sqlite_master WHERE type='table'") if not t.startswith("sqlite_")}
    if "posts" in names:
        declared = declared | {"posts": (None, POST_COLUMNS)}
    if "waiting_hidden" in names:
        declared = declared | WAITING
    if "archived_characters" in names:
        declared = declared | {"archived_characters": ("archived", "character_id archived_at archived_by")}
    if "open_builds" in names:
        declared = declared | BUILD_TABLES
    if "campaign_counts" in names:
        declared = declared | COUNT_TABLES
    if "roll_counter" in names:
        group, columns = declared["tests"]
        declared = declared | {"tests": (group, columns + " shown_id"), "roll_counter": COUNTER}
    if names != declared.keys():
        raise ValueError(f"unclassified or missing tables {sorted(names ^ declared.keys())}")
    result = {}
    for table, (group, cols) in declared.items():
        info = list(db.execute(f'PRAGMA main.table_xinfo("{table}")'))
        if [c[1] for c in info] != cols.split():
            raise ValueError(f"unclassified fields in {table}: {[c[1] for c in info]}")
        if len({field_name(c, table) for c in cols.split()}) != len(info):
            raise ValueError(f"ambiguous fact names in {table}")
        pk = [c[0] for c in sorted(info, key=lambda x: x[5]) if c[5]]
        if group is not None and not pk:
            raise ValueError(f"no key on {table}")
        result[table] = group, cols.split(), pk
    return result


# The normal disjoint ranges cover journal games. Keep the refusal contexts
# explicit as well for short IDs and fixtures outside those ranges.
HOUSEKEEPING = (
    ("event", r"injury event #"),
    ("question", r"(?:question|confirmation|attack choice) #"),
    ("contest", r"finish contest #"),
    ("roll", r"(?:Attack|Fate or roll choice on|Fate and roll choices on|Required follow-up on|Sealed roll) #"),
    ("sheet", r"(?:against sheet #|/vitals sheet:|/destiny withdraw sheet:)"),
    ("task", r"Personal task #"),
)
WORK_IDS = [(group, re.compile("(" + pattern + r")(\d+)", re.I)) for group, pattern in HOUSEKEEPING]


class Handles:
    """Scenario-local names for stored numbers and action identities. A game adds its text contexts (TEXT)."""
    PREFIX = {"sheet": "s", "roll": "r", "contest": "c", "event": "e", "post": "m", "request": "rq", "unknown post": "?m"}
    NUMBER = None      # pattern for references in games with disjoint row ranges
    KNOWN = ()
    TEXT = ()          # (group, pattern of (context)(number)) for numbers inside shown text

    def __init__(self):
        self.numbers = {}
        self.raw = {}
        self.recording = False   # set while a reference is recorded: a stored post the scenario never made stops it

    def get(self, group, value):
        if not group or value is None or isinstance(value, bool):
            return value
        if group in ("request", "unknown post", "shown"):     # opaque: a stored 'm1' is not the post handle m1
            key = str(value)
        elif not str(value).isdecimal() or not int(value):
            return value
        else:
            key = int(value)
        numbers = self.numbers.setdefault(group, {})
        if key not in numbers:
            handle = self.PREFIX.get(group, group + "-") + str(len(numbers) + 1)
            if handle in self.raw:
                raise ValueError(f"ambiguous handle {handle}")
            self.raw[handle] = key
            numbers[key] = handle
        return numbers[key]

    def reference(self, match):
        token = match[2]
        if handle := self.numbers.get("shown", {}).get(token):
            return f"{match[1]}⟨{handle}⟩"
        if token.isdecimal():
            for _, _, group in self.KNOWN:
                if handle := self.numbers.get(group, {}).get(int(token)):
                    return f"{match[1]}⟨{handle}⟩"
        return match[0]

    def work_ids(self, text):
        if "#" in text or "sheet:" in text:
            for group, pattern in WORK_IDS:
                text = pattern.sub(lambda m: m[1] + "⟨" + self.get(group, m[2]) + "⟩", text)
        return text

    def text(self, value):
        if isinstance(value, dict):
            return {k: self.text(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.text(x) for x in value]
        if isinstance(value, str) and self.NUMBER:
            return self.work_ids(self.NUMBER.sub(self.reference, value))
        if isinstance(value, str) and any(c.isdigit() for c in value):
            for group, pattern in self.TEXT:
                value = pattern.sub(lambda m: m[1] + "⟨" + self.get(group, m[2]) + "⟩", value)
        return value

    def report(self, body):
        # Attachments arrive before the fact read that ordinarily allocates a new handle.
        match = re.search(r"Report #(\d+)", body)
        self.get("report", match[1])
        return self.text(body)

    def tag(self, value):
        """A redraw tag such as sheet:3 or row:7 names a stored row."""
        kind, _, number = value.partition(":")
        group = {"sheet": "sheet", "edit": "sheet", "test": "roll", "roll": "roll", "contest": "contest"}.get(kind)
        if group and number.isdecimal():
            return kind + ":" + self.get(group, number)
        return value

    def nested(self, obj, key="", table=""):
        """A JSON cell: numbers under link keys become handles; text goes through the shown-text contexts."""
        if isinstance(obj, dict):
            if key == "listing" and str(obj.get("entry", "")).isdecimal():
                return dict(obj, entry=self.get("sheet", obj["entry"]))
            if table == "question_records" and {"owner", "guild", "until", "revision", "name"} <= obj.keys():
                return dict(self.nested({k: v for k, v in obj.items() if k != "owner"}, key, table), owner=obj["owner"])
            if key == "rows" and table == "receipts":     # made.rows: table -> {old row: new row}
                return {t: {self.row(t, k): self.row(t, v) for k, v in m.items()} for t, m in obj.items()}
            if obj.keys() == {"kind", "id", "version"}:   # a version read or caused: its kind names the row
                return dict(obj, id=self.get(KINDS.get(obj["kind"]), obj["id"]))
            return {k: self.nested(v, k, table) for k, v in obj.items()}
        if key == "roster" and isinstance(obj, list):
            # A second application or membership adds a tagged event beside the cast rows.
            return [[n, self.get("event", rest[0])] if n in ("membership", "request")
                    else [self.get("sheet", n), *rest] for n, *rest in obj]
        if isinstance(obj, list):
            return [self.nested(v, key, table) for v in obj]
        # A Finish offer stores a confirmation bound to raw numbers. Compare the
        # campaign and character in its terms and replay the actual button.
        if table == "question_records" and key == "button" and isinstance(obj, str) and re.fullmatch(r"c:join::\S+", obj):
            return "⟨confirmation⟩"
        if key == "redraw" and isinstance(obj, str):
            return self.tag(obj)
        group = self.JSON_LINKS.get(key)
        if group and not isinstance(obj, bool) and (isinstance(obj, int) or (isinstance(obj, str) and obj.isdecimal())):
            return self.get(group, obj)
        if isinstance(obj, str):
            return self.text(obj)
        return obj

    JSON_LINKS = {"tests": "roll", "contests": "contest", "events": "event", "character": "sheet",
                  "test": "roll", "contest": "contest", "event": "event", "first": "roll", "second": "roll",
                  "replaces": "roll", "roll": "roll", "payer": "sheet", "beneficiary": "sheet", "owner": "sheet",
                  "paid_by": "event", "session_event": "event"}
    ROW_GROUPS = {}    # a game's table -> handle group, for rows made by a copy

    def row(self, table, value):
        group = self.ROW_GROUPS.get(table)
        return self.get(group, value) if group else value

    def field(self, table, column, value, raw, messages, links, interactions=None):
        if value is None:
            return None
        if table == "waiting_hidden":
            if column == "digest":
                return self.get("digest", int(value, 16))
            if column == "hidden_id":
                return self.get("dismissal", value)
            if column == "entry":
                return waiting_entry(self, value, messages)
        if table == "events" and raw["kind"] == "sheet.retired" and column in ("ref", "lines"):
            # An unfinished save belongs to the injury event. A sealed result and
            # other roll decisions refer to the test itself. Check both addresses.
            lines = json.loads(raw["lines"])

            def group(line):
                return "event" if line["key"] == "death" else "roll"

            if column == "ref":
                primary = next((group(line) for line in lines if line["old"] == value), "roll")
                return self.get(primary, value)
            return [dict(line, old=self.get(group(line), line["old"])) for line in lines]
        if table == "events" and raw["kind"] == "sheet.forfeit":
            if column == "ref":
                return self.get("roll", value)
            if column == "lines":
                line, = json.loads(value)
                line["old"] = self.get("task" if line["key"] == "task" else "roll", line["old"])
                return [line]
        if table == "bug_reports" and column == "context_json":
            def linked(value, key=""):
                if isinstance(value, dict):
                    return {k: linked(v, k) for k, v in value.items()}
                if isinstance(value, list):
                    return [linked(v, key) for v in value]
                return self.get(links.get(key), value)
            return linked(json.loads(value))
        if column == "shown_id":
            return self.get("shown", value)
        if column in POSTS:
            # A post the scenario made has its message handle. Any other stored number names no post the tape saw:
            # it gets a handle of its own kind, so a wrong id never compares equal to a real one.
            known = messages.get(str(value))
            if known is None and self.recording:   # a reference never holds one, so no later one can equal it
                raise ValueError(f"{table}.{column} holds {value!r}, a post the scenario never made")
            return known or self.get("unknown post", value)
        if column in REQUESTS:
            # An interaction the step delivered keeps that relationship; other identities are ordinal.
            known = (interactions or {}).get(str(value))
            return known or self.get("request", value)
        group = KINDS.get(raw.get("kind")) if (table, column) == ("event_causes", "record_id") else links.get(column)
        if group:
            return self.get(group, value)
        if isinstance(value, str):
            if column in JSON_COLUMNS and value[:1] in ("{", "["):
                try:
                    return self.nested(json.loads(value), column if column in self.JSON_LINKS else "", table)
                except json.JSONDecodeError:
                    pass
            return self.text(value)
        return value


class Reader:
    """Facts since the previous read: a replaced row is its whole fact, a removed row is null."""
    STAMPS = {"created_at", "updated_at", "applied_at", "added_at", "joined_at", "asked_at", "ended_at",
              "last_roll_or_choice_at"}

    def __init__(self, db, r, game, layout, handles, links, declared=None):
        self.db, self.r, self.game, self.layout = db, r, game, layout
        self.declared = declared
        self.version = db.execute("PRAGMA schema_version").fetchone()[0]
        self.ids, self.links = handles, links
        self.rows, self.output, self.computed = {}, {}, {}
        self.history = {}
        self.covered = {}
        self.hits = set()

    KNOWN = ()

    def project_dice(self, row):
        """Carry the independent fixture input and observed draws only on the release step."""
        for path, fact in row["facts"].items():
            if path.startswith("test/") and fact and fact.get("visibility") == "sealed":
                number = fact["test"]
                if number not in self.covered:
                    self.covered[number] = dict(step=row["step"], feed=row["input"]["feed"], dice=row["dice"])
                    row["input"] = dict(row["input"], feed=[])
                    row["dice"] = []
            if path.startswith("reveal/") and path.split('/')[1] in self.covered:
                row["unsealed"] = self.covered.pop(path.split('/')[1])

    def identify(self):
        """Allocate handles in row order before a line or fixture instruction can refer to them."""
        for table, column, group in self.KNOWN:
            for number, in self.db.execute(f"SELECT {column} FROM {table} ORDER BY {column}"):
                self.ids.get(group, number)

    def read(self):
        self.identify()
        identify_shown(self)
        version = self.db.execute("PRAGMA schema_version").fetchone()[0]
        if version != self.version:
            # The schema changed during play (a table, a column, an index). Classify it again: anything new and
            # unclassified stops the reader at the step that made it, even when no classified row changed.
            fresh = schema(self.db, self.declared)
            if fresh != self.layout:
                raise ValueError("the classified layout changed during play")
            self.version = version
        changes = {}
        dirty = set()
        reveals = {}
        receipts = {}
        posts = addresses(self.db, reveals=reveals, receipts=receipts) if "posts" in self.layout else None
        for (event, channel, purpose), (mid, part) in receipts.items():
            message = self.ids.field("posts", "message_id", mid, {}, self.game.messages, self.links)
            key = self.ids.get("event", event) + "/" + channel + "/" + str(part)
            self.calculated("receipt", key, dict(message=message, purpose=purpose), changes)
        if sum(path.startswith("receipt/") for path in self.computed) != len(receipts):
            raise ValueError("an event receipt disappeared")
        for test, (channel, mid) in reveals.items():
            origin, = self.db.execute("SELECT channel FROM tests WHERE test_id=?", (test,)).fetchone()
            if channel != origin or mid != "":
                raise ValueError(f"invalid channel publication for roll {test} in {channel}")
            self.calculated("reveal", self.ids.get("roll", test), {"channel": channel}, changes)
        if sum(path.startswith("reveal/") for path in self.computed) != len(reveals):
            raise ValueError("a public reveal disappeared")
        sealed = {n for n, in self.db.execute("SELECT test_id FROM tests WHERE visibility='sealed'")
                  if n not in reveals} if "tests" in self.layout else set()
        for table, (group, columns, pk) in self.layout.items():
            if table == "posts":
                continue  # mapped back onto each test and contest below
            order = ", ".join(f'"{columns[j]}"' for j in pk) or "rowid"   # some tables have no rowid
            cursor = self.db.execute(f'SELECT * FROM main."{table}" ORDER BY {order}')
            cursor.row_factory = None
            if len(cursor.description) != len(columns):
                raise ValueError(f"{table} has {len(cursor.description)} columns, classified {len(columns)}")
            data = cursor.fetchall()
            if sealed and table == "test_versions":
                # Mask before diffing. Publication makes the intact version appear on that step.
                data = [tuple(None if c in ("record", "throws", "chosen") else v
                              for c, v in zip(columns, row)) if row[columns.index("test_id")] in sealed else row
                        for row in data]
            if posts is not None and table in ("tests", "contests"):
                # Keep the original fact paths and the message handle checks. No dual writes.
                pairs = (("post", "test_id"),) if table == "tests" else (
                    ("first_post", "first_test_id"), ("second_post", "second_test_id"))
                for i, row in enumerate(data):
                    values = list(row)
                    for name, target in pairs:
                        expected = posts.get(row[columns.index(target)])
                        if table == "tests" and row[columns.index("contest_id")] is not None:
                            expected = None
                        if row[columns.index(name)] != expected:
                            raise ValueError("legacy address disagrees with public delivery")
                    data[i] = tuple(values)
            if group is None:
                if table == "roll_counter":
                    check_counter(data)
                    continue
                previous = self.rows.get(table)
                if previous is not None and previous != data:
                    raise ValueError(f"metadata changed during play in {table}")
                if table == "control_generation" and len(data) != 1:
                    raise ValueError("expected one control generation")
                self.rows[table] = data
                continue
            if self.rows.get(table) == data:
                continue
            dirty.add(group)
            previous = self.rows.get(table, [])
            self.rows[table] = data
            key = lambda row: tuple(row[j] for j in pk)
            before = {key(x): x for x in previous}
            after = {key(x): x for x in data}
            if len(after) != len(data):
                raise ValueError(f"ambiguous {table} key")
            for k in before.keys() - after.keys():
                old_path, old = self.output.pop((group, k))
                changes[old_path] = None
                self.mark(group, old, {})
            for k, values in after.items():
                if before.get(k) == values:
                    continue
                raw = dict(zip(columns, values))
                fact = {field_name(c, table): self.ids.field(table, c, v, raw, self.game.messages, self.links,
                                                                getattr(self.game, "interactions", None))
                        for c, v in raw.items()}
                if table == "tests" and raw.get("shown_id") is None:
                    fact.pop("shown", None)
                path = group + "/" + json.dumps([fact[field_name(columns[j], table)] for j in pk],
                                                 ensure_ascii=False, separators=(",", ":"))
                old_path, old = self.output.get((group, k), (path, {}))
                if old_path != path:
                    changes[old_path] = None
                # A changed source cell must change its own fact, even if a different cell changed too.
                for c, a, b in zip(columns, before.get(k, [object()] * len(values)), values):
                    if a == b or (c == "shown_id" and b is None and k not in before):
                        continue
                    f = field_name(c, table)
                    if old.get(f, object()) == fact[f] and c not in self.STAMPS:
                        raise ValueError(f"unexplained {table}.{c} {k}: {a!r} -> {b!r}")
                self.output[group, k] = path, fact
                changes[path] = fact
                self.mark(group, old, fact)
        self.compute(dirty, changes)
        if self.db.total_changes:
            raise ValueError("reader changed state")
        return changes

    def mark(self, group, old, new):
        for f in old.keys() | new.keys():
            if old.get(f) != new.get(f):
                self.hits.add(("changed", "fact:" + group + "." + f))
        if group == "event" and new:
            self.hits.add(("written", "event:history." + new["kind"]))
        if group == "payment" and new:
            self.hits.add(("written", "event:payment." + new["kind"]))

    def calculated(self, group, key, values, changes):
        path = group + "/" + key + "/computed"
        old = self.computed.get(path, {})
        if old != values:
            changes[path] = self.computed[path] = values
            for f in values:
                if old.get(f) != values[f]:
                    self.hits.add(("changed", "fact:" + group + "." + f))

    def compute(self, dirty, changes):
        """A game adds facts it derives with its own queries (facts_im.Reader)."""


def describe(inv, root, layout, folders):
    """Every stored field as an inventory entry at the line that declares it."""
    found = sources(root, folders)
    if "posts" in layout:
        inv.add("fact", "reveal.channel", found["posts", "destination"])
        inv.add("fact", "receipt.message", found["posts", "message_id"])
        inv.add("fact", "receipt.purpose", found["posts", "context"])
    for table, (group, cols, pk) in layout.items():
        if group is None:
            continue
        for col in cols:
            inv.add("fact", group + "." + field_name(col, table), found.get((table, col), f"{table}.{col}"))


@lru_cache
def sources(root, folders):
    result = {}
    for p in sorted(p for folder in folders for p in (root / folder).glob("[0-9]*.sql")):
        text = re.sub(r"--[^\n]*", "", p.read_text("utf-8-sig"))
        for match in re.finditer(r"(?:CREATE TABLE (?:IF NOT EXISTS )?|ALTER TABLE )(\w+)\b([^;\x22]+)", text, re.I):
            for token in re.finditer(r"\b\w+\b", match[2]):
                line = text.count("\n", 0, match.start(2) + token.start()) + 1
                result.setdefault((match[1], token[0]), f"{p.relative_to(root).as_posix()}:{line}")
    return result


TITLE = re.compile(r"^#⟨(s\d+)⟩ · ", re.M)


class Balances:
    """Compare displayed pages and receipts with the facts recorded for this step."""
    groups = ("sheet/", "character/")

    def __init__(self, seed, report=None):
        self.report = report
        self.state = {}
        self.count = Counter()
        self.receipts = set()
        self.update(seed)

    def update(self, facts):
        for k, v in facts.items():
            if k.startswith(self.groups):
                if v is None:
                    self.state.pop(k, None)
                else:
                    self.state[k] = v

    def match(self, field, shown, expected):
        self.count[field] += 1
        if shown != expected:
            raise ValueError(f"displayed {field} {shown!r}, projected {expected!r}")

    def sheet(self, handle):
        return self.state.get(f'sheet/["{handle}"]'), self.state.get(f"sheet/{handle}/computed")

    def check(self, row):
        before = dict(self.state)
        self.update(row["facts"])
        for msg in row["messages"]:
            text = self.message_text(msg)
            for handle, page in self.pages(text):
                self.page(handle, page)
            self.receipt(row, text, before)

    def message_text(self, msg):
        return msg.get("content") or ""

    def pages(self, text):
        starts = [(m.start(), m[1]) for m in TITLE.finditer(text)]
        for i, (at, handle) in enumerate(starts):
            yield handle, text[at:starts[i + 1][0] if i + 1 < len(starts) else len(text)]

    def receipt(self, row, text, before):
        """A game can also check messages outside the sheet."""


def check_counter(rows):
    if len(rows) != 1 or rows[0][0] != 1 or not 0 <= rows[0][1] <= rows[0][2]:
        raise ValueError("invalid roll counter")


def identify_shown(reader):
    """Index permanent references before projecting any text from the same action."""
    if "roll_counter" in reader.layout:
        for value, in reader.db.execute("SELECT shown_id FROM tests WHERE shown_id IS NOT NULL ORDER BY test_id"):
            reader.ids.get("shown", value)
