"""The CoC adapter. Read committed values independently of command and screen code."""
from contextlib import contextmanager
from dataclasses import asdict
import json
from pathlib import Path
import re
import sqlite3

if __package__:
    from . import journal_facts
    from . import roll_records_coc as roll_records
    from .handles_coc import Handles
    from .schema_coc import HERO_QUERY, NOTES, ROLL_COLUMNS, ROLL_DETAILS
    from .layout_coc import (STAMP, CATALOGUE, field_name, check_metadata, describe, origin,
                             project_reference, schema, sources)
else:
    import journal_facts
    import roll_records_coc as roll_records
    from handles_coc import Handles
    from schema_coc import HERO_QUERY, NOTES, ROLL_COLUMNS, ROLL_DETAILS
    from layout_coc import (STAMP, CATALOGUE, field_name, check_metadata, describe, origin,
                             project_reference, schema, sources)

@contextmanager
def readonly(uri, r):
    # mode=ro would select a different database for a named memory URI.
    target = str(uri)
    if not target.startswith("file:"):
        target = Path(target).resolve().as_uri()
    if "mode=memory" not in target:
        target += ("&" if "?" in target else "?") + "mode=ro"
    db = sqlite3.connect(target, uri=True)
    try:
        db.row_factory = sqlite3.Row
        db.create_function("utc_epoch", 1, r.i18n.utc_epoch)
        db.create_function("sheet_event", 4, None)  # no recording hooks on the reader
        # Current game readers compute the Keeper's waiting list and Sanity totals
        # on older files too. These aliases exist only on the reader connection.
        # Inspect main explicitly below so an occupied journal table still fails.
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='investigators'").fetchone():
            db.execute("CREATE TEMP VIEW characters AS SELECT investigator_id AS character_id, "
                       "owner_user_id AS owner, name, ruleset AS variant FROM main.investigators")
        if db.execute("SELECT 1 FROM pragma_table_info('rolls') WHERE name='sanity_loss_json'").fetchone():
            db.execute("CREATE TEMP VIEW coc_roll_details AS SELECT * FROM main.rolls")
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='campaigns'").fetchone():
            # Derived facts call current membership, channel and settings readers.
            # Keep the old rowids used for campaign and channel ordering.
            db.execute("CREATE TEMP VIEW campaign_records AS SELECT * FROM main.campaigns")
            db.execute("CREATE TEMP VIEW campaign_links AS SELECT rowid AS link_order, * FROM main.campaign_channels")
            db.execute("CREATE TEMP VIEW campaign_people AS SELECT rowid AS rowid, campaign_id, user_id, role, "
                       "status, invited_by, pending_investigator_id AS pending_character_id, updated_at "
                       "FROM main.campaign_members")
            db.execute("CREATE TEMP VIEW campaign_settings AS SELECT campaign_id, version, rules_json AS settings, "
                       "created_by, created_at FROM main.campaign_rules")
            db.execute("CREATE TEMP VIEW campaign_cast AS SELECT campaign_id, investigator_id AS character_id, "
                       "user_id, status, joined_at, updated_at FROM main.campaign_investigators")
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='campaign_events'").fetchone():
            # Open questions can follow a belief or damage note on an older file.
            db.execute("CREATE TEMP VIEW event_notes AS " + " UNION ALL ".join(
                f"SELECT event_id, '{key}' AS key, {key} AS value FROM main.campaign_events WHERE {key} IS NOT NULL"
                for key in NOTES))
        db.execute("PRAGMA query_only=ON")
        db.set_authorizer(lambda op, *args: sqlite3.SQLITE_OK if op in
                          (sqlite3.SQLITE_READ, sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION,
                           sqlite3.SQLITE_RECURSIVE) or (op == sqlite3.SQLITE_PRAGMA and args[0] in
                                                        ("table_info", "table_xinfo"))
                          else sqlite3.SQLITE_DENY)
        yield db
        if db.total_changes:
            raise ValueError("fact reader wrote to database")
    finally:
        db.close()


def numbers(row, mythos):
    con, size, power, strength, dex = (row["char_" + k] for k in ("con", "siz", "pow", "str", "dex"))
    pulp = row["ruleset"] == "pulp"
    hp = mp = build = bonus = move = None
    if con is not None and size is not None:
        hp = (con + size) // (5 if pulp and not row["low_pulp_hp"] else 10)
    if power is not None:
        mp = power // 5
    san = row["san_current"]
    if san is None and power is not None:
        san = power - (row["experience_san"] or 0)
    if size is not None and strength is not None:
        total = size + strength
        build = sum(total > limit for limit in (64, 84, 124, 164)) - 2 + max(0, (total - 125) // 80)
        bonus = str(build) if build < 1 else "+1D4" if build == 1 else f"+{build-1}D6"
        if dex is not None:
            move = 8 + (min(strength, dex) > size) - (max(strength, dex) < size)
            if not pulp:
                move -= max(0, min(5, (row["age"] or 0) // 10 - 3))
    actual = row["hp_current"]
    return dict(hpMax=hp, mpMax=mp, sanMax=99-mythos,
                hp=hp if actual is None else actual if hp is None else min(hp, actual),
                mp=mp if row["mp_current"] is None else row["mp_current"],
                san=None if san is None else max(0, min(san, 99-mythos)),
                startingLuck=row["luck"] if row["status"] == "draft" else row["luck_starting"],
                damageBonus=bonus, build=build, move=move)


def roll_rows(db, columns, rows):
    """Reassemble from physical cells independently of the game's reading view."""
    by_id = {row[0]: dict(zip(columns, row)) for row in rows}
    if len(by_id) != len(rows):
        raise ValueError("ambiguous rolls key")
    for table, column in ROLL_DETAILS.items():
        for rid, value in db.execute(f'SELECT * FROM "{table}"'):
            if rid not in by_id or value is None or column in by_id[rid]:
                raise ValueError(f"unmapped {table} row for roll {rid}")
            by_id[rid][column] = value
    return [tuple(row.get(col) for col in detail_columns(columns)) for row in by_id.values()]


def detail_columns(columns):
    return ROLL_COLUMNS + (["shown_id"] if "shown_id" in columns else [])


class Reader:
    def __init__(self, db, r, game, layout):
        self.db, self.r, self.game, self.layout = db, r, game, layout
        self.ids = Handles()
        self.rows, self.output, self.computed = {}, {}, {}
        self.old = {}
        self.history = {}
        self.hits = set()

    def check_campaign(self, saved, *, offer=False):
        cid, actor, role, kind, ids, q = (saved.pop(k) for k in
                                         ("campaign", "actor", "role", "action", "characters", "question"))
        if (type(cid) is not int or not isinstance(actor, str) or not actor
                or role not in (None, "keeper", "assistant", "player")
                or not offer and kind not in ("sheet.transfer", "campaign.damage", "damage.armour", "console", "table", "table.hit", "table.mark", "amnesia")
                and kind not in ("campaign." + k for k in ("join", "approve", "invite", "leave", "remove", "end"))
                or not isinstance(ids, list) or len(ids) != len(set(ids))
                or any(type(i) is not int or i <= 0 for i in ids)
                or (q is not None and type(q) is not int)):
            raise ValueError("unexpected campaign receipt")
        if kind == "campaign.damage":
            row = self.db.execute("SELECT kind, answer FROM questions WHERE question_id=? AND campaign_id=? "
                                  "AND audience='keeper' AND damage_id IS NOT NULL", (q, cid)).fetchone()
            if (not row or row[0] not in ("damage.target", "damage.ring", "damage.auto", "damage.hits")
                    or role not in ("keeper", "assistant") or len(ids) != 1
                    or saved["status"] == "done" and not row[1].startswith(f"({ids[0]},")):
                raise ValueError("wrong damage target receipt")
        if kind == "damage.armour":
            if ids or role not in ("keeper", "assistant") or not self.db.execute(
                    "SELECT 1 FROM questions q JOIN combat_damage d USING(damage_id,campaign_id) "
                    "WHERE q.question_id=? AND q.campaign_id=? AND q.kind=? AND q.audience='keeper' "
                    "AND (q.status='stale' OR (q.answer=coalesce(CAST(d.armour AS TEXT),'None') AND d.armour_by=?))",
                    (q, cid, kind, actor)).fetchone():
                raise ValueError("wrong protection receipt")
        if kind == "console":
            row = self.db.execute(
                "SELECT e.character_id FROM questions q JOIN events e ON e.event_id=q.event_id "
                "AND e.campaign_id=q.campaign_id WHERE q.kind='console' AND q.question_id=? "
                "AND q.campaign_id=? AND q.user_id=? AND q.audience='opener_keeper' "
                "AND json_extract(q.snapshot,'$.data.event')=q.event_id", (q, cid, actor)).fetchone()
            if not row or ids != [row[0]] or role not in ("keeper", "assistant"):
                raise ValueError("History receipt without its decision and character")
        if kind in ("table", "table.hit", "table.mark", "amnesia"):
            if not self.db.execute("SELECT 1 FROM questions WHERE question_id=? AND campaign_id=? "
                                   "AND investigator_id=? AND kind=?", (q, cid, *ids, kind)).fetchone():
                raise ValueError("wrong table decision receipt")
        version = saved.pop("rules_version")
        if type(version) is not int or version < 0:
            raise ValueError("invalid campaign rules version")
        if "receipts" in self.rows:
            if version != max((r[1] for r in self.rows["campaign_settings"] if r[0] == cid), default=0):
                raise ValueError("incorrect campaign rules version")
            previous = next((r[2] for r in self.rows["campaign_people"]
                             if r[:2] == (cid, actor) and r[3] == "active"), None)
            if previous != role:
                raise ValueError("incorrect actor role")
            if q is not None:
                state = "answered" if saved["status"] == "done" else "stale"
                if not self.db.execute("SELECT 1 FROM questions WHERE question_id=? AND status=? AND answered_by=?",
                                       (q, state, actor)).fetchone():
                    raise ValueError("campaign receipt without closed question")
        if kind == "sheet.transfer":
            event = self.db.execute(
                "SELECT event_id,character_id FROM events WHERE campaign_id=? AND actor=? AND kind=? "
                "AND json_extract(lines,'$[0].new')=? ORDER BY event_id DESC LIMIT 1", (cid, actor, kind, actor)
            ).fetchone()
            if not event or ids != [event[1]] or saved.pop("events") != [event[0]]:
                raise ValueError("Transfer needs the receiver's event on the offered sheet")
            saved["events"] = []
        if saved.get("status") == "refused":
            if (q is None or not isinstance(saved.get("why"), str)
                    or saved != dict(status="refused", why=saved["why"], close_question=q)):
                raise ValueError("invalid stale receipt")
        elif saved != dict(status="done", tests=[], contests=[], events=[], made=dict(character=None, rows={}), redraw=[]):
            raise ValueError("unexpected campaign outcome")

    def check_offer(self, saved, request, created, confirmation):
        tags = saved.pop("redraw")
        if (not request.isdecimal() or type(created) is not int or confirmation is not None or len(tags) != 2
                or not re.fullmatch(r"test:[1-9]\d*", tags[0]) or not re.fullmatch(
                    "offer:(push|tick|luck_(regular|hard|extreme|aug_fifth|aug_mythos|aug_both))", tags[1])):
            raise ValueError("invalid roll action receipt")
        parent = int(tags[0][5:])
        actor, hero, cid = self.db.execute("SELECT roller,character_id,campaign_id FROM tests WHERE test_id=?",
                                           (parent,)).fetchone()
        tests = [r[0] for r in self.db.execute("SELECT test_id FROM tests WHERE request=? ORDER BY test_id", (request,))]
        if tags[1] == "offer:push":
            if "delivery" in saved:
                pending = saved.pop("delivery")
                if pending != {"steps": {"saved": True}} and (
                        set(pending) - {"progress"} != {"lang", "name", "extra", "steps"} or not pending["steps"]
                        or set(pending["steps"]) - {"copy", "child", "original", "undo", "int", "payment", "recovery"}
                        or pending["lang"] not in ("en", "zh", "both")):
                    raise ValueError("invalid outstanding roll delivery")
            if not tests or not isinstance(saved.pop("throws"), list):
                raise ValueError("missing pushed attempt")
        elif tags[1].startswith("offer:luck_"):
            event = self.db.execute(
                "SELECT event_id FROM payments WHERE test_id=? AND version=2 AND actor=? AND external_key=?",
                (parent, actor, request)).fetchone()
            if not event or saved["events"] != [event[0]] or not isinstance(saved.pop("throws"), list):
                raise ValueError("missing roll payment")
            contests = [row[0] for row in self.db.execute(
                "SELECT contest_id FROM tests WHERE test_id=? AND contest_id IS NOT NULL", (parent,))]
            if saved["contests"] != contests:
                raise ValueError("wrong contest in payment receipt")
            saved["contests"], saved["events"] = [], []
            tests.insert(0, parent)
        elif tests or not self.db.execute("SELECT 1 FROM investigator_ticks WHERE roll_id=? AND investigator_id=?",
                                          (parent, hero)).fetchone():
            raise ValueError("missing skill tick")
        if saved.pop("tests") != tests:
            raise ValueError("wrong tests in receipt")
        saved["tests"], saved["redraw"] = [], []
        if cid is not None:
            if (saved["campaign"] != cid or saved["actor"] != actor or saved["characters"] != [hero]
                    or saved["question"] is not None or saved["action"] not in ("answer", "answer_p")):
                raise ValueError("wrong roll audience")
            self.check_campaign(saved, offer=True)
        elif saved != dict(status="done", tests=[], contests=[], events=[], made=dict(character=None, rows={}), redraw=[]):
            raise ValueError("unexpected personal roll receipt")

    def check_journal(self):
        """Check both halves independently, including identities with no sheet."""
        ids = dict(self.db.execute("SELECT character_id, revision FROM characters"))
        previous = self.rows.get("characters", {})
        if any(type(v) is not int or v < previous.get(i, 0) for i, v in ids.items()):
            raise ValueError("invalid character revision")
        receipts = self.db.execute("SELECT * FROM receipts ORDER BY rowid").fetchall()
        old = self.rows.get("receipts", [])
        if receipts[:len(old)] != old:
            for before, after in zip(old, receipts):
                if before == after:
                    continue
                a, b = json.loads(before[1]), json.loads(after[1])
                prior, now = a.pop("delivery", None), b.pop("delivery", None)
                # Closing a publication leaves one private notice and no public retry data.
                closed = now == {"steps": {"saved": True}} and "offer:push" in a.get("redraw", ())
                if (before[0] != after[0] or before[2:] != after[2:] or a != b or not prior
                        or now and not closed and (dict(now, steps={}, progress={}) != dict(prior, steps={}, progress={})
                                    or not now["steps"].keys() < prior["steps"].keys()
                                    or any(prior["steps"][k] != v for k, v in now["steps"].items()))):
                    raise ValueError("journal receipt changed")
            if len(receipts) < len(old):
                raise ValueError("journal receipt removed")
        # The receipt is validated below but omitted from the fact delta. Start at the answered
        # question too, so losing the entire receipt cannot look like an ordinary removal.
        if self.db.execute("""
                SELECT 1 FROM questions q
                WHERE q.kind='confirm' AND q.status='answered'
                  AND (json_extract(q.snapshot, '$.terms.change.kind')='remove'
                       OR json_extract(q.snapshot, '$.asker')='editor')
                  AND NOT EXISTS (
                      SELECT 1 FROM receipts r WHERE r.request=q.answer
                        AND r.confirmation=json_extract(q.snapshot, '$.button')
                        AND json_extract(r.outcome, '$.confirm_question')=q.question_id
                        AND json_extract(r.outcome, '$.status')='done')
                LIMIT 1""").fetchone():
            raise ValueError("answered removal or editor question without matching receipt")
        for request, outcome, created, confirmation in receipts[len(old):]:
            saved = json.loads(outcome)
            if "tests" not in self.layout and request.startswith("tests:"):
                continue  # roll_records checks every receipt, including retained ones
            if "tests" not in self.layout and any(tag.startswith("offer:") for tag in saved.get("redraw", [])):
                self.check_offer(saved, request, created, confirmation)
                continue
            if "campaign_records" in self.layout and "campaign" in saved:
                if not request or type(created) is not int or confirmation is not None:
                    raise ValueError("invalid campaign request")
                self.check_campaign(saved)
                continue
            if saved.get("events"):
                row = self.db.execute(
                    "SELECT event_id FROM events WHERE request=? AND kind='sheet.transfer' AND campaign_id IS NULL",
                    (request,)).fetchone()
                if (not row or not request.isdecimal() or confirmation is not None or type(created) is not int
                        or saved != dict(status="done", tests=[], contests=[], events=[row[0]],
                                         made=dict(character=None, rows={}), redraw=[])):
                    raise ValueError("Unknown personal journal receipt")
                continue
            press = None
            if "build_presses" in self.layout:
                press = self.db.execute("SELECT presser, character_id FROM build_presses WHERE request=?",
                                        (request,)).fetchone()
                if saved["status"] == "done":
                    by = saved.pop("presser", None)
                    if press and by != press[0]:
                        raise ValueError("wrong build receipt presser")
                    if not press and by is not None:
                        # Finish and Archive retire the claim in their own transaction.
                        # Cross-check their retained attribution against the question and owner.
                        if not confirmation or not by or "confirm_question" not in saved:
                            raise ValueError("lost active build claim")
                        press = (by, None)
            tags = saved.get("redraw")
            if tags and tags[0] == "editor" and (confirmation is None or confirmation.startswith("screen:jform:")):
                form = re.fullmatch(r"screen:jform:[0-9]+:([1-9][0-9]*):[0-9]+\.[0-9]+:[0-9a-f]{1,32}",
                                    confirmation or "")
                if (not request.isdecimal() or type(created) is not int or len(tags) < 2
                        or tags[2:] not in ([], ["unchanged"])
                        or tags[1] not in {f"edit:{iid}" for iid in ids}
                        or confirmation is not None and (not form or tags[1] != f"edit:{form[1]}")
                        or saved != dict(status="done", tests=[], contests=[], events=[],
                                         made=dict(character=None, rows={}), redraw=tags)):
                    raise ValueError("unexpected editor receipt")
                continue
            if confirmation is not None:
                qid = saved["confirm_question"]
                status = saved["status"]
                state, answer = {"done": ("answered", request), "cancelled": ("withdrawn", "cancel"),
                                 "replaced": ("stale", "replaced")}[status]
                row = self.db.execute(
                    "SELECT user_id, snapshot FROM questions WHERE question_id=? AND kind='confirm' "
                    "AND status=? AND answer=? AND answered_by=coalesce(?, user_id)", (qid, state, answer, press[0] if press else None)).fetchone()
                if not row or not request or type(created) is not int:
                    raise ValueError("unmatched sheet confirmation receipt")
                actor, raw = row
                snapshot = json.loads(raw)
                target = snapshot["terms"]["character"]
                terms = snapshot["terms"]
                if press:
                    if press[1] is None and (terms.get("key") not in ("finish", "archive") or
                                             self.db.execute("SELECT 1 FROM open_builds WHERE character_id=?",
                                                             (target,)).fetchone()):
                        raise ValueError("missing build claim outside closure")
                    if press[1] not in (None, target) or self.db.execute(
                            "SELECT owner FROM characters WHERE character_id=?", (target,)).fetchone()[0] != actor:
                        raise ValueError("wrong build confirmation owner")
                    actor = press[0]
                if snapshot["button"] != confirmation or terms["do"] not in ("delete", "change", "editor"):
                    raise ValueError("different confirmation settled")
                if terms["do"] == "change":
                    change = terms["change"]
                    key = change["data"]["section"]
                    if (change["kind"] != "remove" or change["character"] != target
                            or key not in ("gear", "possessions", "weapons", "talents")
                            or key != terms["screen"]["section"] or change["data"]["row"] != terms["screen"]["row"]
                            or terms["token"] != "editor_revision"):
                        raise ValueError("unexpected section question")
                if status == "done" and terms["do"] == "editor":
                    tags = ["editor", f"edit:{target}"]
                    if terms["key"] == "finish":
                        tags.append("link:join")
                    elif terms["key"] == "roll":
                        tags.append("editor_step:characteristics")
                    if target not in ids or terms["key"] not in ("roll", "archive", "finish"):
                        raise ValueError("unexpected editor target")
                    expected = dict(status=status, tests=[], contests=[], events=[], confirm_question=qid,
                                    made=dict(character=None, rows={}), redraw=tags)
                elif status == "done" and terms["do"] == "change":
                    tags = saved["redraw"]
                    if (target not in ids or tags[:2] != [f"section:{key}", "row:0"]
                            or tags[2:] and (key != "possessions" or tags[2:] not in (["lost"], ["cleared"]))):
                        raise ValueError("unexpected removal result")
                    expected = dict(status=status, tests=[], contests=[], events=[], confirm_question=qid,
                                    made=dict(character=None, rows={}), redraw=tags)
                elif status == "done":
                    if target in ids or ("receipts" in self.rows and target not in previous):
                        raise ValueError("deletion receipt without deletion")
                    expected = dict(status=status, tests=[], contests=[], events=[], confirm_question=qid,
                                    made=dict(character=None, rows={}), redraw=[])
                else:
                    expected = dict(status=status, by=actor, confirm_question=qid)
                if saved != expected:
                    raise ValueError("unexpected sheet confirmation receipt")
                continue
            if tags and tags[0].startswith("section:"):
                # Only a positional target carries the committed revision for its redraw.
                positional = tags[0] in ("section:gear", "section:possessions", "section:talent", "section:choice")
                extra = tags[2:]
                if positional and len(tags) >= 2 and tags[1] != "row:0":
                    if not extra or not re.fullmatch(r"revision:(0|[1-9]\d*)", extra[-1]):
                        raise ValueError("unbound section target")
                    extra = extra[:-1]
                if (not request.isdecimal() or type(created) is not int or confirmation is not None
                        or not isinstance(tags, list) or len(tags) < 2
                        or tags[0][8:] not in ("weapons", "armour", "gear", "possessions", "talents", "talent", "choice")
                        or not re.fullmatch(r"row:(0|[1-9]\d*)", tags[1])
                        or extra and (tags[0] != "section:possessions" or extra not in (["lost"], ["cleared"]))
                        or saved != dict(status="done", tests=[], contests=[], events=[],
                                         made=dict(character=None, rows={}), redraw=tags)):
                    raise ValueError("unexpected section receipt")
                continue
            if (not request or type(created) is not int or confirmation is not None
                    or not isinstance(tags, list) or len(tags) != 1 or not re.fullmatch(r"sheet:[1-9]\d*", tags[0])
                    or saved != dict(status="done", tests=[], contests=[], events=[],
                                     made=dict(character=None, rows={}), redraw=tags)):
                raise ValueError("unexpected selection receipt")
            iid = int(tags[0].split(":")[1])
            if "receipts" in self.rows and not self.db.execute(
                    "SELECT 1 FROM active_characters WHERE character_id=?", (iid,)).fetchone():
                raise ValueError("selection receipt without selection")
        self.rows["receipts"] = receipts
        self.rows["characters"] = ids
        return previous

    def history_rows(self, personal, changes):
        marks = dict(self.db.execute("SELECT event_id, reversed_by FROM event_reversals"))
        notes = {}
        for event, key, value in self.db.execute("SELECT * FROM event_notes"):
            if key not in NOTES or type(value) is not int:
                raise ValueError("unexpected event note")
            notes.setdefault(event, {})[key] = value
        ledger, quiet, first, meta = [], [], {}, {}
        previous = self.rows.get("history_metadata")
        for row in self.db.execute("SELECT * FROM events ORDER BY event_id"):
            (number, request, action, kind, hero, actor, authority, reason, lines, follows, reads, reverts,
             pays, test, version, stamp, campaign, silent, ref, origin, given) = row
            if campaign is None and kind == "sheet.retired":
                line, = json.loads(lines)
                if (authority != "owner" or not actor or line["new"] != "deleted"
                        or not ref or ref != line["old"]):
                    raise ValueError("Invalid deleted roll disposition")
                key = "retired/" + self.ids.get("history", number)
                fact = [self.ids.get("hero", hero), actor, line["key"], self.ids.get("roll", ref), line["new"]]
                if self.rows.get(key) != fact:
                    changes[key] = self.rows[key] = fact
                continue
            if campaign is None and kind == "sheet.forfeit":
                line, = json.loads(lines)
                group = "run" if line["key"] == "run" else "roll"
                if (authority != "owner" or line["new"] != "archived" or
                        ref != (None if group == "run" else line["old"])):
                    raise ValueError("Invalid archive disposition")
                key = "forfeit/" + self.ids.get("history", number)
                fact = [self.ids.get("hero", hero), actor, line["key"], self.ids.get(group, line["old"])]
                if self.rows.get(key) != fact:
                    changes[key] = self.rows[key] = fact
                continue
            if campaign is None and kind == "sheet.transfer":
                owner = json.loads(lines)[0]["old"]
                if (not owner or actor == owner or action != number or type(stamp) is not int
                        or (authority, reason, reads, origin, silent, given) != ("owner", "", "[]", "action", 0, 1)
                        or any(v is not None for v in (follows, pays, test, version, ref, reverts))
                        or json.loads(lines) != [dict(key="owner", old=owner, new=actor, asked=None, row=None)]
                        or not self.db.execute(
                            "SELECT 1 FROM question_records q JOIN receipts r ON r.request=? "
                            "WHERE json_extract(r.outcome,'$.events[0]')=? AND q.kind='sheet.give' "
                            "AND q.answer='accepted' AND q.status='answered' AND q.character_id=? AND q.user_id=? "
                            "AND q.answered_by=? AND json_extract(q.snapshot,'$.owner')=?",
                            (request, number, hero, actor, actor, owner)).fetchone()):
                    raise ValueError("Unmatched personal transfer")
                continue
            if campaign is None:
                roll_records.personal_payment(row, personal)
                continue
            if (type(stamp) is not (int if kind == "sheet.transfer" else str) or silent not in (0, 1) or given not in (0, 1)
                    or any(v is not None for v in (follows, pays, test, version))):
                raise ValueError("unexpected History metadata")
            if kind == "sheet.transfer":
                if (origin != "action" or not request or action != number or reads != "[]" or not authority
                        or not self.db.execute("SELECT 1 FROM receipts WHERE request=? AND "
                                               "json_extract(outcome,'$.events[0]')=?", (request, number)).fetchone()):
                    raise ValueError("Transfer event without its journal receipt")
            elif origin == "action":
                if (not request or not request.startswith("history:") or action != first.setdefault(request, number)
                        or not authority or reads != "[]" or reason is None or (not given and reason != "")):
                    raise ValueError("invalid History action")
            elif (origin != "import" or any(v is not None for v in (request, action, authority, reads))
                  or given != (reason is not None) or (previous is not None and number not in previous)):
                raise ValueError("invalid imported History")
            meta[number] = request, action, authority, origin
            if previous is not None and previous.get(number, meta[number]) != meta[number]:
                raise ValueError("changed History metadata")
            line, = json.loads(lines)
            if (set(line) != {"key", "old", "new", "asked", "row"} or line["asked"] is not None
                    or line["row"] is not None or any(v is not None and type(v) is not str for v in line.values())):
                raise ValueError("invalid History line")
            extra = notes.pop(number, {})
            ledger.append((number, campaign, hero, actor, kind, line["key"], line["old"], line["new"],
                           reason if given else None, ref, reverts, marks.pop(number, None), stamp,
                           *(extra.get(k) for k in NOTES)))
            if silent:
                quiet.append((number,))
        if marks or notes or personal:
            raise ValueError("orphan History rows")
        self.rows["history_metadata"] = meta
        return {"campaign_events": ledger, "sheet_quiet_events": quiet}

    def read(self):
        journal_facts.identify_shown(self)
        changes = {}
        history, personal = {}, {}
        if "events" not in self.layout and "campaign_records" in self.layout:
            if "tests" not in self.layout:
                history, personal = roll_records.decode(self.db)
            history.update(self.history_rows(personal, changes))
        split = "coc_sheets" in self.layout
        if split:
            revisions = self.check_journal()
        dirty = set()
        for table, (group, columns, pk) in self.layout.items():
            if table == "posts":
                # CoC had no addresses on the reference. Check them against actual public deliveries.
                reveals, attempts = {}, {}
                for test, mid in journal_facts.addresses(self.db, reveals=reveals, attempts=attempts).items():
                    message = self.game.deliveries.get(str(mid))
                    channel, = self.db.execute("SELECT channel FROM tests WHERE test_id=?", (test,)).fetchone()
                    if not message or message.to != "everyone" or str(message.place) != channel:
                        raise ValueError(f"not a public post for roll {test} in {channel}")
                if attempts.keys() & reveals.keys():
                    raise ValueError("confirmed reveal still has a pending attempt")
                previous = self.rows.get("publication_attempts", {})
                for test in previous.keys() | attempts.keys():
                    if previous.get(test) != attempts.get(test):
                        key = self.ids.get("roll", test)
                        changes[f"publicationAttempt/{key}"] = {"channel": attempts[test]} if test in attempts else None
                self.rows["publication_attempts"] = attempts
                for test, (channel, mid) in reveals.items():
                    message = self.game.deliveries.get(str(mid))
                    receipt = self.db.execute(
                        "SELECT 1 FROM campaign_events e JOIN tests t ON t.test_id=e.ref_id "
                        "WHERE t.campaign_id=e.campaign_id AND e.kind='concealed_post' AND t.test_id=?", (test,))
                    if not receipt.fetchone() or not message or message.to != "everyone" or str(message.place) != channel:
                        raise ValueError(f"unverified public reveal for roll {test} in {channel}")
                continue
            if table in ROLL_DETAILS:
                continue  # consumed with rolls, including the seed and every intermediate read
            if split and table in ("characters", "receipts"):
                continue
            if group is None:
                data = self.db.execute(f'SELECT * FROM main."{table}" ORDER BY rowid').fetchall()
                check_metadata(table, data, self.rows.get(table))
                self.rows[table] = data
                continue
            # Catalogue writes are rare. SQLite's authorizer observes statement
            # preparation on every game connection, including trigger bodies.
            if group in CATALOGUE and table in self.rows and table not in self.r.dirty:
                continue
            if table in history:
                data = history[table]
            else:
                query = HERO_QUERY if table == "coc_sheets" else f'SELECT * FROM "{table}" ORDER BY rowid'
                cursor = self.db.execute(query)
                cursor.row_factory = None
                data = cursor.fetchall()
            if table == "campaign_links":
                # The tape identifies links by channel. The extra column preserves the old rowid order.
                order = {(r[1], r[2]): r[0] for r in data}
                old = self.rows.get("link_order", {})
                kept = order.keys() & old.keys()
                if any(order[k] != old[k] for k in kept):
                    raise ValueError("retained link moved")
                if kept and any(order[k] <= max(old[j] for j in kept) for k in order.keys() - kept):
                    raise ValueError("new link precedes a retained link")
                self.rows["link_order"] = order
                data = [r[1:] for r in data]
            if table == "rolls" and ROLL_DETAILS.keys() <= self.layout.keys():
                data = roll_rows(self.db, columns, data)
                columns = detail_columns(columns)
            if table == "coc_sheets" and {row[0] for row in data} != self.rows["characters"].keys():
                raise ValueError("unpaired character and sheet")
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
                old = self.output.pop((group, k))
                changes[old[0]] = None
                self.mark(group, old[1], {})
            for k, values in after.items():
                if before.get(k) == values:
                    continue
                if table == "coc_sheets" and revisions.get(k[0]) == self.rows["characters"][k[0]]:
                    raise ValueError(f"sheet {k} changed without a revision")
                raw = dict(zip(columns, values))
                fact = {field_name(c): self.ids.field(group, c, v, raw, self.game.messages)
                        for c, v in raw.items() if c not in STAMP}
                if table == "rolls" and raw.get("shown_id") is None:
                    fact.pop("shown", None)
                if group == "rules":
                    fact.update(asdict(self.r.rules.from_json(raw["rules_json"])))
                path = group + "/" + json.dumps([fact[field_name(columns[j])] for j in pk],
                                                 ensure_ascii=False, separators=(",", ":"))
                old_path, old = self.output.get((group, k), (path, {}))
                if old_path != path:
                    changes[old_path] = None
                # Compare original cells separately. A changed source cell must
                # change its own fact, even if a different cell changed too.
                for c, a, b in zip(columns, before.get(k, [object()] * len(values)), values):
                    if c in STAMP or a == b or (c == "shown_id" and b is None and k not in before):
                        continue
                    f = field_name(c)
                    if f not in fact or old.get(f, object()) == fact[f]:
                        raise ValueError(f"unexplained {table}.{c} {k}: {a!r} -> {b!r}")
                self.output[group, k] = path, fact
                changes[path] = fact
                self.mark(group, old, fact)
        # A prepared statement may be reused without a new authorization
        # callback. Once touched, keep scanning that catalogue for the case.
        if dirty or self.rows.get("question_records") or self.rows.get("questions") or self.rows.get("rolls"):
            self.compute(dirty, changes)
        if self.db.total_changes:
            raise ValueError("reader changed state")
        return changes

    def mark(self, group, old, new):
        for f in old.keys() | new.keys():
            if old.get(f) != new.get(f):
                self.hits.add(("changed", "fact:" + group + "." + f))
        if group in ("history", "spend", "payment") and new:
            kind = {"history": "history", "spend": "roll", "payment": "pulp"}[group]
            self.hits.add(("written", "event:" + kind + "." + new["kind"]))
        if group == "decision" and new:
            self.hits.add((new["status"], "question:" + new["kind"]))

    def calculated(self, group, key, values, changes):
        path = group + "/" + key + "/computed"
        old = self.computed.get(path, {})
        if old != values:
            changes[path] = self.computed[path] = values
            for f in values:
                if old.get(f) != values[f]:
                    self.hits.add(("changed", "fact:" + group + "." + f))
        self.old.pop(path, None)

    def compute(self, dirty, changes):
        r, db, h = self.r, self.db, self.ids.get
        self.old = self.computed.copy()
        mythos = dict(db.execute("SELECT investigator_id,value FROM investigator_skills WHERE skill_key='cthulhu_mythos'"))
        # Keep ordered collections separate from keyed facts.
        weapons = {}
        for iid, wid in db.execute("SELECT investigator_id,weapon_id FROM investigator_weapons ORDER BY weapon_id"):
            weapons.setdefault(iid, []).append(h("weapon", wid))
        uses = dict(db.execute("SELECT investigator_id,count(*) FROM investigator_talents "
                               "WHERE talent_key='insane_understanding' GROUP BY investigator_id"))
        pulp = r.PulpService(db)

        def recent(**kwargs):
            info = pulp.recent_recovery_event(**kwargs)
            return None if info is None else [info[0], info[1], h("payment", info[2])]

        for hero in db.execute("SELECT * FROM investigators"):
            iid = hero["investigator_id"]
            points = numbers(hero, mythos.get(iid, 0))
            points.update(weapons=weapons.get(iid, []), suspended=pulp._suspended(iid),
                          understanding=uses.get(iid, 0), recentRecovery=recent(investigator_id=iid))
            self.calculated("hero", h("hero", iid), points, changes)
        actors = {str(user) for user, in db.execute("SELECT user_id FROM campaign_members UNION SELECT owner_user_id FROM investigators")}
        for qid, in db.execute("SELECT question_id FROM questions WHERE status='open'"):
            q = r.questions_store.get(db, qid)
            candidates = actors | {str(q["user_id"])}
            if q["audience"] == "rollers":
                candidates.update(map(str, q["snapshot"]["data"]["users"]))
            allowed = sorted(u for u in candidates if r.questions_store.allowed(db, q, u, q["channel_id"]))
            self.calculated("decision", h("decision", qid), dict(allowed=allowed), changes)
        for cid, keeper in db.execute("SELECT campaign_id,created_by FROM campaigns").fetchall():
            campaign = h("campaign", cid)
            if cid not in self.history or dirty.intersection({"history", "condition", "payment", "influence", "roll"}):
                self.history[cid] = [[h("history", e.id), e.revertible, e.quiet,
                                      self.ids.nested(json.loads(e.roll_detail)) if e.roll_detail else None,
                                      e.cond_keys] for e in r.CampaignService(db).history(keeper, cid, limit=-1)]
            history = self.history[cid]
            waiting = [dict(kind=w.kind, hero=w.name, channel=w.channel_id, guild=w.guild_id,
                            roll=h("roll", w.roll_id), post=self.game.messages.get(str(w.message_id)),
                            subject=self.ids.text(w.subject), reopen=w.can_reopen, playerRoll=w.player_roll)
                       for w in r.waiting_store.keeper_waiting(db, cid, keeper=keeper)]
            self.calculated("campaign", campaign, dict(history=history, waiting=waiting, recentRecovery=recent(campaign_id=cid),
                            day=r.day.current_day(db, cid)[1], phase=h("history", r.help.phase_event(db, cid))), changes)
            if not dirty.intersection({"history", "talentChange", "payment", "soak", "hero", "condition",
                                       "participation", "roll", "skill"}):
                for path in list(self.old):
                    if path.startswith("participation/" + campaign + "/"):
                        del self.old[path]
                continue
            for iid, in db.execute("SELECT investigator_id FROM campaign_investigators WHERE campaign_id=? AND status='active'", (cid,)):
                day = r.day.day_state(db, cid, iid)
                payment = r.tough.payment(db, cid, iid)
                lift = r.conscious.live_lift(db, cid, iid)
                last = db.execute("SELECT max(event_id) FROM campaign_events WHERE kind='pulp_recover_luck' AND "
                                  "campaign_id=? AND investigator_id=? AND reverted_by_event_id IS NULL", (cid, iid)).fetchone()[0]
                counter = dict(sanLost=day.lost, startSan=day.start_san,
                               horrors=[asdict(v) for v in r.horrors.tallies(db, cid, iid)],
                               selfHelp=r.help.used(db, cid, iid), lastRecovery=h("history", last),
                               treatmentDay=r.therapy.last_treated_day(db, cid, iid),
                               toughLeft=payment.left if payment else None,
                               consciousRound=db.execute("SELECT new_value FROM campaign_events WHERE event_id=?",
                                                         (lift[0],)).fetchone()[0] if lift else None)
                self.calculated("participation", campaign + "/" + h("hero", iid), counter, changes)
        for run in db.execute("SELECT * FROM talent_runs").fetchall():
            current = r.runs._walk(db, run)
            self.calculated("run", h("run", current.run_id),
                            dict(active=current.active, count=len(current.rolls), end=current.end), changes)
        for path in self.old:
            del self.computed[path]
            changes[path] = None
