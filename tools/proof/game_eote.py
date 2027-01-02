"""Offline registration, stored facts and balance checks for invented symbol dice."""
import ast
import asyncio
import json
import re
from contextlib import contextmanager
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
PART_SIZE = 110  # Bound the campaign and encounter cases on a busy machine.
ID_START = 100000
PACK = games.GAMES[NAME]
UI = (PACK.discord + ".", "engine.discord.")
PACKAGES = ("engine.", PACK.rules + ".", PACK.discord + ".")
HANDLES = {"weapon": "weapon", "contest": "contest", "helper": "sheet", "campaign": "campaign", "target": "sheet", "sheet": "sheet", "roll": "roll", "number": "roll"}
# Old pick and undo buttons shared the full-length address of a clean step.
LEGACY = {f"{group}_{kind}": (lambda custom, view: custom)
          for group in ("basic", "bonus", "species", "outside") for kind in ("pick", "undo")}
LEGACY_LABELS = {"first": "Characteristics 1–3", "second": "Characteristics 4–6"}
LEGACY.update(dict.fromkeys(LEGACY_LABELS, adapter.old_form))
ACTIONS = True
FOUR_WAYS = True
QUESTIONS = (
    "rules/campaign_rules//consequences/False/",
    "sheet/step//discard/False/change:",
    "sheet/step//exception/False/change:",
    "sheet/edit//exception/False/change:",
    "sheet/start//exception/False/start:",
    "sheet/step//apply/False/change:", "sheet/step//typed/False/change:",
             "sheet/step//finish/False/change:", "sheet/step//undo/False/change:",
             "encounter/encounter//end/False/", "sheet/award//award/False/change:", "symbols/spend//symbols/False/",
             "sheet/train//advance/False/change:skills",
             "sheet/remove//advance/False/change:skills",
             "sheet/box//advance/False/change:trees", "sheet/box//advance/False/change:advancement",
             "sheet/talent//advance/False/change:trees", "sheet/mark//advance/False/change:advancement",
             "sheet/remove//gear/False/change:gear",
             *(f"sheet/{kind}//gear/False/change:gear" for kind in ("wear", "take_off", "wear_add", "wear_best")),
             "sheet/remove//discard/False/change:weapons",
             "sheet/remove//advance/False/change:talents", "sheet/place//advance/False/change:talents",
             *(f"sheet/{kind}//gear/False/change:weapons" for kind in ("pay", "take")),
             *(f"sheet/{kind}//gear/False/change:gear" for kind in ("pay", "take")),
             *(f"sheet/{kind}//advance/False/change:advancement" for kind in ("talent", "specialise", "raise_stat")),
             *(f"sheet/{k}//recovery/False/change:recovery" for k in ("stim", "patch", "day", "night", "week")),
             "sheet/archive//archive/False/archive:", "sheet/delete//delete/False/delete:", "sheet/finish//review/False/finish:",
             "roll/start_test//pool/False/channel", "roll/start_test//counts/False/channel",
             "roll/start_test//pool/True/invitation channel", "roll/start_test//counts/True/invitation channel",
             "roll/start_test//pool/True/invitation private", "roll/start_test//counts/True/invitation private",
             "sheet/counts//counts/False/change:", "sheet/gm//cast/False/change:")
GREYED_PAIRS = (
    (("engine.discord.sheets.show,key=rows,section=trees", "Buy talent here"),
     ("apps.eote_bot.advancement.tree_buy,section=trees", "Buy talent here")),
    (("engine.discord.sheets.show,key=rows,section=talents", "Place on tree"),
     ("apps.eote_bot.advancement.placement,section=talents", "Place on tree")),
    (("engine.discord.sheets.change,section=advancement", "Raise characteristic"),
     ("apps.eote_bot.advancement.raise_stat,section=advancement", "Raise characteristic")),
    (("engine.discord.announcer._entry.<locals>.wrapped", "Recover strain here"),
     ("apps.eote_bot.spending.menu.<locals>.choose", "Choose an option and its payment")),
    *((("engine.discord.sheets.show,key=rows,section=" + section, label),
       ("engine.discord.sheets.change,section=" + section, label))
      for section, label in (("gear", "Remove item"), ("talents", "Remove talent"), ("skills", "Remove skill"))),
    (("engine.discord.sheets.show,key=rows,section=recovery", "Week with check"),
     ("apps.eote_bot.recovery.weekly,section=recovery", "Week with check")),
    (("engine.discord.sheets.show,key=rows,section=weapons", "Remove weapon"),
     ("engine.discord.sheets.change,section=weapons", "Remove weapon")),
    (("engine.discord.sheets.show,key=rows,section=injuries", "Remove healed injury"),
     ("engine.discord.sheets.change,section=injuries", "Remove healed injury")),
)
links, registration, spec, classes = adapter.links, adapter.registration, adapter.spec, adapter.classes
actor, restart, tolerate = adapter.actor, adapter.restart, adapter.tolerate
randomness, Setup = adapter.randomness, adapter.Setup
shift = partial(adapter.shift, sections_with_ids=("eote_skills", "eote_weapons", "eote_injuries", "eote_talents", "eote_gear"))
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
        if custom.startswith("sp:") and custom.endswith(":bad"):
            return "third"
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
    r = adapter.open_table(NAME, Hooks, install)
    prepared = r.prepared_db

    @contextmanager
    def scenario(*args, **kwargs):
        with prepared(*args, **kwargs) as pair:
            try:
                yield pair
            finally:
                # Restarts within this scenario must still see its installed tables.
                if getattr(r, "typed_fixture", False):
                    r.CONTENT.write_text(r.fixture, encoding="utf8")
                    r.typed_fixture = False

    r.prepared_db = scenario
    return r


def suggestion(ids, option, choice):
    group = HANDLES.get(option)
    value = ids.get(group, choice.value) if group and str(choice.value).isdecimal() else ids.text(choice.value)
    return dict(label=ids.text(choice.name), value=value)


def older_attack_writer():
    from types import SimpleNamespace
    from eotebot import rolls
    current = rolls.attacks

    def earlier_attack(record, attack):
        rolls.attacks = current
        current.resolve(record, attack)
        record["labels"].pop("combat_check")
        attack.pop("activation", None)

    rolls.attacks = SimpleNamespace(prepare=current.prepare, resolve=earlier_attack, automatic=current.automatic)


def prepare(g, instructions):
    if instructions and instructions[0][0] == "housekeeping":
        from cases._housekeeping import prepare
        return prepare(g, instructions[0][1])
    if instructions and instructions[0][0] == "move_progress":
        from engine.storage.one_tx import one_tx
        from engine.table import transfer
        from unittest.mock import patch
        from uuid import UUID
        n, = g.db.execute("SELECT min(character_id) FROM characters").fetchone()
        with one_tx(getattr(g.db, "db", g.db)) as tx, patch.object(transfer, "uuid4", return_value=UUID(int=81)):
            problems, _ = transfer.host_move(g.bot.db_path, tx, n, str(g.uid("peer")), close=True)
            assert not problems, problems
        return
    if instructions and instructions[0][0] == "legacy_payment":
        # Save the next purchase with the old writer's fields. Versions remain immutable.
        from eotebot import hits
        write = hits.injury

        def earlier(call, shot, action, count):
            hits.injury = write
            write(call, shot, action, count)
            for key in ("ordinary", "special"):
                action.pop(key)

        hits.injury = earlier
        return
    # Only the selected offline installation may import the game's loader.
    from engine.config import settings
    from eotebot.content import load_content
    for op, in instructions:
        if op == "new_version":
            g.db.execute("UPDATE eote_creation SET version='earlier'")
            g.db.commit()
            continue
        if op == "guided_edit":
            from types import SimpleNamespace
            from engine.table import contracts as c
            from engine.table.outcomes import refuse
            from eotebot.changes import make_change
            n, = g.db.execute("SELECT character_id FROM eote_creation").fetchone()
            edit = c.Change("edit", n, (c.Edit("name", "set", "Lost"),), "", {"form": "details"})
            call = SimpleNamespace(tx=g.db, character=n, authority="owner")
            assert make_change(call, edit) == refuse("build_blocked")
            continue
        if op == "bad_menu":
            # A stale menu advertises an unconnected box. Keep the real writer and graph.
            from eotebot.trees import Sheet
            original = Sheet.options

            def forged(self, key):
                Sheet.options = original
                yield from original(self, key)
                yield "5", self.box_label(key, 5), "Unconnected"
                if 1 in self.drawings[key].held:
                    yield "1", self.box_label(key, 1), "Already held"

            Sheet.options = forged
            continue
        if op == "earlier_attack":
            older_attack_writer()
            continue
        data = json.loads(g.r.fixture)
        if op in ("form", "restart_form", "missing_blank", "missing_map", "mismatch"):
            from eote_sheet_form import bindings, blank
            from eotebot.content import catalogue, validate
            import logging
            dest = g.r.folder / "character.pdf"
            if op != "missing_map":
                data["sheet_forms"] = bindings()
            if op == "restart_form":
                adapter.persist_fixture(g.r, data)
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
        elif op in ("single_dose", "without_items", "without_prices", "without_recovery", "rename", "restore",
                    "no_menus", "reprice", "unusual", "without_trees", "correct_box", "tree_price",
                    "without_creation", "new_budget", "overlapping_skills", "replace_tree", "reorder_scores", "new_suit", "no_roles"):
            if op == "new_suit":
                data["gear"]["items"][1].update(soak=8, defence=3)
            if op == "no_roles":
                for q in data["combat"]["qualities"]:
                    if q["role"] in ("accurate", "inaccurate", "cumbersome", "inferior", "superior"):
                        q["role"] = "none"
                    q.pop("notice", None)
            if op == "replace_tree":
                data["trees"]["specialisations"][0].update(key="wheel", label="Wheel")
            if op == "reorder_scores":
                data["characteristics"].reverse()
            if op == "overlapping_skills":
                data["trees"]["specialisations"][0]["skills"][1] = "river_tuning"
            if op in ("without_prices", "without_trees", "without_creation"):
                del data["creation"]
            if op == "new_budget":
                data["creation"]["credits"]["start"] += 1
            if op in ("without_prices", "without_trees"):
                del data["trees"]
            if op == "correct_box":
                data["trees"]["specialisations"][0]["rows"][0][0] = "fern"
            if op == "tree_price":
                data["advancement"]["talents"]["1"] = 3
            if op == "no_menus":
                del data["spending"], data["gear"]
            if op in ("reprice", "unusual"):
                quality = next(q for q in data["combat"]["qualities"] if q["active"])
                if op == "reprice":
                    quality["cost"] = 1
                else:
                    quality["activation"] = "miss_only"
            if op == "single_dose":
                data["recovery"]["first"] = 5
            if op == "without_items":
                del data["gear"]["items"]
                data["combat"].pop("weapons", None)
            if op == "without_prices":
                del data["advancement"]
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
    "eote_weapons": ("weapon", "weapon_id character_id name skill damage adds rating band qualities note encumbrance notices"),
    "eote_injuries": ("injury", "injury_id character_id total code severity label effect test_id version"),
    "eote_sheets": ("sheet", "character_id finished species career specialisations wound_threshold wounds "
                    "strain_threshold strain soak_extra ranged melee notes members stims patches earned experience credits armour_add"),
    "eote_creation": ("creation", "character_id revision version answers stage"),
    "eote_talents": ("talent", "talent_id character_id name tree tier paid code spec box granted"),
    "eote_gear": ("gear", "gear_id character_id code name encumbrance quantity worn increase paid"),
    "eote_spends": ("spend", "test_id sequence side code label quantity ordinary special"),
    "eote_encounters": ("encounter", "encounter_id campaign_id place channel guild message status"),
    "eote_initiative": ("initiative", "test_id encounter_id character_id name npc successes advantage withdrawn"),
    "eote_recovery": ("recovery", "encounter_id character_id test_id lapsed"),
    "eote_treatments": ("treatment", "test_id character_id encounter_id injury_id place closed"),
    "eote_scores": ("score", "character_id code score"),
    "eote_skills": ("skill", "skill_id character_id code rank career_skill"),
}
LINKS = journal.LINKS | {"gear_id": "gear", "talent_id": "talent", "skill_id": "skill", "weapon_id": "weapon", "injury_id": "injury", "encounter_id": "encounter"}
KNOWN = (("bug_reports", "report_id", "report"),
         ("campaign_records", "campaign_id", "campaign"), ("characters", "character_id", "sheet"), ("tests", "test_id", "roll"),
         ("question_records", "question_id", "question"), ("contests", "contest_id", "contest"),
         ("eote_gear", "gear_id", "gear"), ("eote_talents", "talent_id", "talent"),
         ("eote_skills", "skill_id", "skill"), ("eote_weapons", "weapon_id", "weapon"),
         ("eote_injuries", "injury_id", "injury"), ("eote_encounters", "encounter_id", "encounter"))


class Handles(journal.Handles):
    KNOWN = KNOWN
    NUMBER = re.compile(r"(#|report-|code:|roll:|number:|sheet:|campaign:)([0-9a-f]{6}\b|\d{4,})")
    ROW_GROUPS = {"eote_gear": "gear", "eote_talents": "talent", "eote_skills": "skill", "eote_weapons": "weapon", "eote_injuries": "injury"}
    JSON_LINKS = journal.Handles.JSON_LINKS | {"test_id": "roll", "injury_id": "injury", "encounter_id": "encounter", "combat_encounter": "encounter",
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
        if isinstance(obj, dict) and obj.get("row") and obj.get("section") == "skills":
            obj = dict(obj, row=self.get("skill", obj["row"]))
        if isinstance(obj, dict) and obj.get("row"):
            if obj.get("section") == "weapons" or obj.get("key") in (
                    "weapon_name", "weapon_skill", "profile", "qualities", "weapon_note"):
                obj = dict(obj, row=self.get("weapon", obj["row"]))
            if obj.get("section") == "gear" or obj.get("key") in ("gear_name", "encumbrance", "quantity", "worn", "increase"):
                obj = dict(obj, row=self.get("gear", obj["row"]))
            if obj.get("section") == "talents" or str(obj.get("key", "")).startswith("talent"):
                obj = dict(obj, row=self.get("talent", obj["row"]))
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
        if key == "button" and isinstance(obj, str) and re.fullmatch(
                r"c:(?:start|edit|archive|step|delete|finish|start_test|counts|gm|train|raise_stat|specialise|talent|"
                r"box|place|mark|remove|award|pay|take|wear|wear_best|wear_add|take_off|spend|encounter|stim|patch|"
                r"day|night|week)::\S+", obj):
            return "⟨confirmation⟩"
        return super().nested(obj, key, table)


class Reader(journal.Reader):
    KNOWN = KNOWN

    def __init__(self, db, r, game, layout):
        super().__init__(db, r, game, layout, Handles(), LINKS, SCHEMA)
        # These scenarios exercise the original installation, including its two typed forms.
        if game.scenario.startswith(("eote_advancement.", "eote_progress_controls.")):
            r.typed_fixture = True
            prepare(game, [("without_trees",)])

    def read(self):
        changes = super().read()
        # An entirely unplaced talent has the original fact shape. Keep every placed field.
        for path, value in changes.items():
            if path.startswith("talent/") and value and value.get("granted") == 0:
                changes[path] = value = {k: v for k, v in value.items() if k != "granted"}
            if path.startswith("talent/") and value and all(value[k] is None for k in ("code", "spec", "box")):
                changes[path] = {k: v for k, v in value.items() if k not in ("code", "spec", "box")}
        return changes


class facts:
    readonly = staticmethod(journal.readonly)
    schema = staticmethod(lambda db: journal.schema(db, SCHEMA))
    describe = staticmethod(partial(journal.describe, folders=("eotebot/schema", "engine/schema")))
    Reader = Reader


def check_reference(row, counts):
    """No retired facts."""


class Inventory(scan.Inventory):
    TEXT_STEMS = (*scan.Inventory.TEXT_STEMS, "catalogue_campaigns", "catalogue_fights", "catalogue_recovery",
                  "catalogue_progress", "catalogue_creation")
    FOLDERS = (PACK.app, PACK.rules, "engine")
    UI_PATHS = (PACK.app + "/", "engine/discord/")
    FORM_MODULES = UI
    SQL_WRITERS = scan.JOURNAL_WRITERS
    CALLS = ("event",)

    def game_finish(self):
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
    groups = ("sheet/", "score/", "gear/")

    def __init__(self, seed, report=None):
        super().__init__(seed, report)
        path = Path(__file__).resolve().parents[2] / "tests/eote_fixture.json"
        fixture = json.loads(path.read_text(encoding="utf-8"))
        stats = fixture["characteristics"]
        self.armour = {i["key"]: i for i in fixture["gear"]["items"] if i["kind"] == "armour"}
        self.original_veil = self.armour["veil"]
        self.scores = {s["label"]: s["key"] for s in stats}
        self.base = next(s["key"] for s in stats if s["soak"])

    def check(self, row):
        if ["restore"] in row["input"].get("setup", ()):
            self.armour["veil"] = self.original_veil
        if ["new_suit"] in row["input"].get("setup", ()):
            self.armour["veil"] = dict(self.original_veil, soak=8, defence=3)
        super().check(row)

    def page(self, handle, text):
        row = self.state[f'sheet/["{handle}"]']
        codes = {v["code"] for k, v in self.state.items()
                 if k.startswith("gear/") and v["character"] == handle and v["worn"]}
        suits = [self.armour[k] for k in codes if k in self.armour]
        defence = max([0] + [s["defence"] for s in suits])
        soak = (sum if row.get("armourAdd") else max)([0] + [s["soak"] for s in suits])
        row = dict(row, soakExtra=row["soakExtra"] + soak,
                   **{k: min(4, max(row[k], defence)) for k in ("ranged", "melee")})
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
        if match := re.search(r"^Soak (?:· .* = (\d+)$|(\d+) · )", text, re.M):
            self.count["soak"] += 1
            base = self.state[f'score/["{handle}","{self.base}"]']["score"]
            if int(match[1] or match[2]) != base + row["soakExtra"]:
                raise ValueError("Soak disagrees with sheet")
