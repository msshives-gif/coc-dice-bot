"""Offline registration, stored facts and balance checks for invented symbol dice."""
import ast
import asyncio
import json
import re
from functools import partial
from pathlib import Path

if __package__:
    from . import games, inventory as scan, journal_adapter as adapter, journal_facts as journal
else:
    import games
    import inventory as scan
    import journal_adapter as adapter
    import journal_facts as journal


NAME, LABEL, CASE_PREFIX = "eote", "Edge of the Empire", "eote_"
ID_START = 100000
PACK = games.GAMES[NAME]
UI = (PACK.discord + ".", "engine.discord.")
PACKAGES = ("engine.", PACK.rules + ".", PACK.discord + ".")
HANDLES = {"weapon": "weapon", "contest": "contest", "helper": "sheet", "campaign": "campaign", "target": "sheet", "sheet": "sheet", "roll": "roll", "number": "roll"}
ACTIONS = True
FOUR_WAYS = True
QUESTIONS = (*(f"sheet/{k}//recovery/False/change:recovery" for k in ("stim", "patch", "day", "night", "week")),
             "sheet/delete//delete/False/delete:", "sheet/finish//review/False/finish:",
             "roll/start_test//pool/False/channel", "roll/start_test//counts/False/channel",
             "roll/start_test//pool/True/invitation channel", "roll/start_test//counts/True/invitation channel",
             "roll/start_test//pool/True/invitation private", "roll/start_test//counts/True/invitation private",
             "sheet/counts//counts/False/change:", "sheet/gm//cast/False/change:")
GREYED_PAIRS = (
    (("engine.discord.sheets.show,key=rows,section=recovery", "Week with check"),
     ("apps.eote_bot.recovery.weekly,section=recovery", "Week with check")),
    (("engine.discord.sheets.show,key=rows,section=weapons", "Remove weapon"),
     ("engine.discord.sheets.change,section=weapons", "Remove weapon")),
    (("engine.discord.sheets.show,key=rows,section=injuries", "Remove healed injury"),
     ("engine.discord.sheets.change,section=injuries", "Remove healed injury")),
    # With no selection removal has only the section navigation address. Selecting a skill enables its writer.
    (("engine.discord.sheets.show,key=rows,section=skills", "Reset and remove"),
     ("engine.discord.sheets.change,section=skills", "Reset and remove")),
)
links, registration, spec, classes = adapter.links, adapter.registration, adapter.spec, adapter.classes
actor, restart, tolerate = adapter.actor, adapter.restart, adapter.tolerate
randomness, Setup = adapter.randomness, adapter.Setup
shift = partial(adapter.shift, sections_with_ids=("eote_skills", "eote_weapons", "eote_injuries"))
header = adapter.header
cases = partial(adapter.cases, CASE_PREFIX)
absent = partial(adapter.absent, adapter.TABLES | {"weapon": ("eote_weapons", "weapon_id"),
                                          "contest": ("contests", "contest_id"), "campaign": ("campaign_records", "campaign_id")})


class Mixin(adapter.Mixin):
    def person(self, item, msg):
        # Public invitations are for the named owner or anyone except the opener.
        from engine.discord import roll_posts
        from engine.table import results
        from engine.discord.controls import bare
        custom = bare(item.custom_id) if getattr(item, "custom_id", None) else ""
        if custom.startswith("ec:"):
            return "third" if custom.endswith((":end", ":withdraw")) else "hero"
        if msg and not msg.flags.ephemeral and custom.startswith("jr:c:"):
            button, _ = roll_posts.decode(custom)
            if button.about.kind == "test" and button.key.startswith("heal_"):
                test = results.recorded_test(self.db, button.about.id)
                n = test.history[0].record["labels"]["recovery"]["target"]
                people, _ = results.holder(self.db, n)
                return next((name for name, ids in self.players.items() if str(ids[0]) in people), "!" + msg.poster)
            if button.about.kind == "test" and button.key.startswith(("hit_", "inj_", "crit_")):
                test = results.recorded_test(self.db, button.about.id)
                target = test.history[0].record["labels"]["attack"]["target"]
                people, _ = results.holder(self.db, test.character if button.key.startswith("crit_") else target)
                return next((name for name, ids in self.players.items() if str(ids[0]) in people), "!" + msg.poster)
            if button.key == "answer":
                match = results.contest(self.db, button.about.id, 0)
                _, users, _ = results.answerer(self.db, match)
                if not users:
                    return "!" + msg.poster
                return next(name for name, ids in self.players.items() if str(ids[0]) in users)
        return super().person(item, msg)


class Hooks:
    @staticmethod
    def populate(r):
        if not r.host:
            r.folder = r.folder / "eote"
            r.folder.mkdir()
        r.CONTENT = r.folder / "eote-content.json"
        r.fixture = (r.source / "tests/eote_fixture.json").read_text(encoding="utf-8")
        r.CONTENT.write_text(r.fixture, encoding="utf-8")

    @staticmethod
    def load(r):
        if (r.source / "eotebot/sheet_forms.py").exists():
            from eotebot import sheet_forms
            sheet_forms.TIMEOUT = 180
        r.seed = lambda db: {}
        original = r.as_discord

        async def with_edits(*args):
            # Direct presses, like gateway presses, include edits queued by the receipt.
            await original(*args)
            if pending := [job for job in r.recovery._TASKS if not job.done()]:
                await asyncio.gather(*pending)

        r.as_discord = with_edits


def open_tree(root, install):
    return adapter.open_table(NAME, Hooks, install)


def suggestion(ids, option, choice):
    group = HANDLES.get(option)
    value = ids.get(group, choice.value) if group and str(choice.value).isdecimal() else ids.text(choice.value)
    return dict(label=ids.text(choice.name), value=value)


def prepare(g, instructions):
    if instructions and instructions[0][0] == "housekeeping":
        from cases._housekeeping import prepare
        return prepare(g, instructions[0][1])
    # Only the selected offline installation may import the game's loader.
    from engine.config import settings
    from eotebot.content import load_content
    for op, in instructions:
        data = json.loads(g.r.fixture)
        if op in ("form", "missing_blank", "missing_map", "mismatch"):
            from eote_sheet_form import bindings, blank
            from eotebot.content import catalogue, validate
            import logging
            dest = g.r.folder / "character.pdf"
            if op != "missing_map":
                data["sheet_forms"] = bindings()
            if op == "mismatch":
                data["sheet_forms"]["character"][1]["key"] = "score:absent"
            if op == "missing_blank":
                dest.unlink(missing_ok=True)
            else:
                dest.write_bytes(blank())
            catalogue.install(validate(data, source=str(g.r.CONTENT), log=logging.getLogger(__name__)))
        elif op == "broken":
            data["skills"][2]["characteristic"] = "missing"
            g.r.CONTENT.write_text(json.dumps(data), encoding="utf-8")
            try:
                load_content(g.db, settings, None)
            except SystemExit as exc:
                if "skills[2].characteristic" not in str(exc):
                    raise
            else:
                raise AssertionError("Invalid skill was accepted")
            finally:
                g.r.CONTENT.write_text(g.r.fixture, encoding="utf-8")
        elif op in ("without_recovery", "rename", "restore"):
            if op == "without_recovery":
                del data["recovery"]
            if op == "rename":
                die = next(row for row in data["dice"] if row["key"] == "mint")
                die["label"] = "Sprig"
                die["faces"][0] = {"failure": 2}
            g.r.CONTENT.write_text(json.dumps(data) if op != "restore" else g.r.fixture, encoding="utf-8")
            load_content(g.db, settings, None)
        else:
            raise ValueError(op)


SCHEMA = journal.SCHEMA | {
    "eote_cards": ("card", "character_id campaign_id"),
    "eote_weapons": ("weapon", "weapon_id character_id name skill damage adds rating band qualities note"),
    "eote_injuries": ("injury", "injury_id character_id total code severity label effect test_id version"),
    "eote_sheets": ("sheet", "character_id finished species career specialisations wound_threshold wounds "
                    "strain_threshold strain soak_extra ranged melee notes members stims patches"),
    "eote_encounters": ("encounter", "encounter_id campaign_id place channel guild message status"),
    "eote_initiative": ("initiative", "test_id encounter_id character_id name npc successes advantage withdrawn"),
    "eote_recovery": ("recovery", "encounter_id character_id test_id lapsed"),
    "eote_treatments": ("treatment", "test_id character_id encounter_id injury_id place closed"),
    "eote_scores": ("score", "character_id code score"),
    "eote_skills": ("skill", "skill_id character_id code rank career_skill"),
}
LINKS = journal.LINKS | {"skill_id": "skill", "weapon_id": "weapon", "injury_id": "injury", "encounter_id": "encounter"}
KNOWN = (("bug_reports", "report_id", "report"),
         ("campaign_records", "campaign_id", "campaign"), ("characters", "character_id", "sheet"), ("tests", "test_id", "roll"),
         ("question_records", "question_id", "question"), ("contests", "contest_id", "contest"),
         ("eote_skills", "skill_id", "skill"), ("eote_weapons", "weapon_id", "weapon"),
         ("eote_injuries", "injury_id", "injury"), ("eote_encounters", "encounter_id", "encounter"))


class Handles(journal.Handles):
    KNOWN = KNOWN
    NUMBER = re.compile(r"(#|report-|code:|roll:|number:|sheet:|campaign:)([0-9a-f]{6}\b|\d{4,})")
    ROW_GROUPS = {"eote_skills": "skill", "eote_weapons": "weapon", "eote_injuries": "injury"}
    JSON_LINKS = journal.Handles.JSON_LINKS | {"test_id": "roll", "injury_id": "injury", "encounter_id": "encounter",
                                             "treat": "injury", "bonus_injury": "injury", "encounter": "encounter",
                                             "weapon_id": "weapon", "character_id": "sheet", "weapon": "weapon", "target_seat": "event",
                                             "confirm_question": "question", "close_question": "question",
                                             "question": "question", "campaign": "campaign", "characters": "sheet", "sheet": "sheet",
                                             "copy": "roll",
                                             "helper_seat": "event", "opponent_seat": "event", "rival_seat": "event",
                                             "owner_seat": "event",
                                             "cid": "campaign", "request_event": "event", "seat": "event"}

    def text(self, value):
        if isinstance(value, dict) and value.get("label") == "Finished sheet number":
            field = value.get("component", {})
            if str(field.get("value")).isdecimal():
                value = dict(value, component=dict(field, value=self.get("sheet", field["value"])))
        return super().text(value)

    def field(self, table, column, value, raw, messages, links, interactions=None):
        if table == "events" and raw["kind"] == "sheet.forfeit" and column == "lines":
            line, = json.loads(value)
            if line["key"] == "strain":
                return [dict(line, old=self.get("encounter", line["old"]))]
        return super().field(table, column, value, raw, messages, links, interactions)

    def nested(self, obj, key="", table=""):
        if isinstance(obj, dict) and obj.get("key") in ("open", "end", "withdraw") and obj.get("new") in self.numbers.get("encounter", {}):
            obj = dict(obj, new=self.get("encounter", obj["new"]))
        if isinstance(obj, dict) and obj.get("row"):
            if obj.get("key") in ("weapon_name", "weapon_skill", "profile", "qualities", "weapon_note"):
                obj = dict(obj, row=self.get("weapon", obj["row"]))
            if obj.get("key") == "injury":
                obj = dict(obj, row=self.get("injury", obj["row"]))
        if key == "button" and isinstance(obj, str) and obj.startswith("contest:") and ":answer:" in obj:
            _, number, version, action, _ = obj.split(":")
            return f"contest:{self.get('contest', number)}:{version}:{action}:⟨digest⟩"
        if key in ("helper", "rival", "opponent") and isinstance(obj, int) and obj in self.numbers.get("sheet", {}):
            return self.get("sheet", obj)
        if key == "target" and isinstance(obj, int) and obj in self.numbers.get("sheet", {}):
            return self.get("sheet", obj)
        if isinstance(obj, dict) and obj.get("row") and obj.get("key") in ("skill", "rank", "career_skill"):
            obj = dict(obj, row=self.get("skill", obj["row"]))
        if key == "button" and isinstance(obj, str) and re.fullmatch(r"c:(?:delete|finish|start_test|counts|gm|stim|patch|day|night|week)::\S+", obj):
            return "⟨confirmation⟩"
        return super().nested(obj, key, table)


class Reader(journal.Reader):
    KNOWN = KNOWN

    def __init__(self, db, r, game, layout):
        super().__init__(db, r, game, layout, Handles(), LINKS, SCHEMA)


class facts:
    readonly = staticmethod(journal.readonly)
    schema = staticmethod(lambda db: journal.schema(db, SCHEMA))
    describe = staticmethod(partial(journal.describe, folders=("eotebot/schema", "engine/schema")))
    Reader = Reader


def check_reference(row, counts):
    """No retired facts."""


class Inventory(scan.Inventory):
    TEXT_STEMS = (*scan.Inventory.TEXT_STEMS, "catalogue_campaigns", "catalogue_fights", "catalogue_recovery")
    FOLDERS = (PACK.app, PACK.rules, "engine")
    UI_PATHS = (PACK.app + "/", "engine/discord/")
    FORM_MODULES = UI
    SQL_WRITERS = scan.JOURNAL_WRITERS
    CALLS = ("event",)

    def game_finish(self):
        self.add("event", "history.sheet.forfeit", "engine/table/housekeeping.py")
        # This writer translates the parser exception into a field-specific refusal.
        _, location = self.classes["engine.table.changes", "InvalidEdit"]
        self.add("refusal", "changes.InvalidEdit", location)
        # GameBot inherits indirectly from Bot. A cold restart calls its ready listener.
        self.add("listener", "engine.discord.bot.on_ready", "engine/discord/bot.py")

    def binding(self, path, module, n, top_level):
        if module == "engine.table.campaign_events" and isinstance(n, ast.Assign):
            for kind in scan.literals(n.value):
                self.add("event", "history." + kind, f"{path}:{n.lineno}")

    def game_call(self, n, fn, target, aliases, path, stem, owner, loc, scopes, ancestry):
        if fn == "event" and target.endswith(".journal.event"):
            for kind in scan.literals(n.args[0]):
                self.add("event", "history." + kind, loc)


def inventory(root, tree, r):
    inv = adapter.build_inventory(root, tree, r, Inventory, facts)
    inv.finish()
    inv.items["greyed_pairs"] = GREYED_PAIRS
    for name in QUESTIONS:
        inv.add("question", name, "tools/proof/game_eote.py")
        inv.items["question"][name]["uses"] = 1
    return inv


class Balances(journal.Balances):
    groups = ("sheet/", "score/")

    def __init__(self, seed, report=None):
        super().__init__(seed, report)
        path = Path(__file__).resolve().parents[2] / "tests/eote_fixture.json"
        stats = json.loads(path.read_text(encoding="utf-8"))["characteristics"]
        self.scores = {s["label"]: s["key"] for s in stats}
        self.base = next(s["key"] for s in stats if s["soak"])

    def page(self, handle, text):
        row = self.state[f'sheet/["{handle}"]']
        for label, code in self.scores.items():
            if match := re.search(rf"^{re.escape(label)} · (\d+)$", text, re.M):
                self.count[code] += 1
                if self.state[f'score/["{handle}","{code}"]']["score"] != int(match[1]):
                    raise ValueError(f"{label} disagrees with sheet")
        for label, key in (("Wounds", "wounds"), ("Strain", "strain"), ("Wound threshold", "wound_threshold"),
                           ("Strain threshold", "strain_threshold"), ("Extra soak", "soak_extra"),
                           ("Ranged defence", "ranged"), ("Melee defence", "melee")):
            if match := re.search(rf"^{label} · (\d+)$", text, re.M):
                self.match(key, int(match[1]), row[journal.field_name(key, "eote_sheets")])
        if match := re.search(r"^Soak · .* = (\d+)$", text, re.M):
            self.count["soak"] += 1
            base = self.state[f'score/["{handle}","{self.base}"]']["score"]
            if int(match[1]) != base + row["soakExtra"]:
                raise ValueError("Soak disagrees with sheet")
