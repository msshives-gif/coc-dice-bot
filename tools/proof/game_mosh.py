"""Offline Mothership adapter. Only the invented fixture is installed here."""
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

NAME, LABEL, CASE_PREFIX = "mosh", "Mothership", "mosh_"
ID_START = 70000
PART_SIZE = 50  # Many controls need a full campaign or battle before the first press.
PACK = games.GAMES[NAME]
UI = (PACK.discord + ".", "engine.discord.")
PACKAGES = ("engine.", PACK.rules + ".", PACK.discord + ".")
HANDLES = {"source": "sheet", "item": "ship_item", "enemy": "sheet", "ship": "sheet", "helper": "sheet", "card": "sheet", "attack": "armament", "patient": "sheet", "condition": "condition", "weapon": "weapon", "call": "question", "campaign": "campaign", "remove": "condition", "sheet": "sheet", "roll": "roll", "number": "roll"}
# Earlier jstep buttons used the full random suffix without the tick marker.
LEGACY = {key: (lambda custom, view: custom) for key in ("pick", "undo", "path", "paths")}
LEGACY_LABELS = {"stats": "Stats", "saves": "Saves"}
LEGACY.update(dict.fromkeys(LEGACY_LABELS, adapter.old_form))
LEGACY["required"] = lambda custom, view: custom.rsplit(":", 1)[0]
ACTIONS = True
FOUR_WAYS = True
# With no row selected the disabled button only points back to the list.
GREYED_PAIRS = tuple(
    (("engine.discord.sheets.show,key=rows,section=" + section, "Remove"),
     ("engine.discord.sheets.change,section=" + section, "Remove"))
    for section in ("conditions", "skills", "weapons")
)
# Shared confirmations as shown, including the revision and choice encoded by gear controls.
QUESTIONS = (
    "sheet/take//exception/False/change:skills",
    "sheet/remove//remove/False/change:skills",
    "sheet/step//discard/False/change:",
    "sheet/step//exception/False/change:",
    "sheet/edit//exception/False/change:",
    "sheet/finish//blanks/False/finish:",
    "sheet/start//exception/False/start:",

    "roll/start_test//enemy/False/channel",
    "sheet/archive//archive/False/archive:",
    "sheet/care//combat/False/change:",
    "sheet/contractor//contractor/False/change:",
    "sheet/crew//cast/False/change:",
    "sheet/damage//combat/False/change:",
    "sheet/delete//delete/False/delete:",
    "sheet/dock//dock/False/change:",
    "sheet/doff//combat/False/change:armour",
    "sheet/edit//combat/False/change:",
    "sheet/enemy//enemy/False/change:",
    "sheet/enemy_new//enemy_new/False/change:",
    "sheet/gm//cast/False/change:",
    "sheet/gm//combat/False/change:",
    "sheet/gm//dock/False/change:",
    "sheet/gm//session/False/change:",
    "sheet/hire//hire/False/change:",
    "sheet/horror//combat/False/change:",
    "sheet/manifest//manifest/False/change:",
    "sheet/manifest//ship/False/change:",
    "sheet/review9_r3060a08418//combat/False/change:armour",
    "sheet/review9_r60c7ec0f22//combat/False/change:armour",
    "sheet/review9_r9b37ea511e//combat/False/change:armour",
    "sheet/review9_rfbeddf82c2//combat/False/change:armour",
    "sheet/review6_effect_minus//combat/False/change:armour",
    "sheet/review6_keep_0//combat/False/change:armour",
    "sheet/review6_keep_2//combat/False/change:armour",
    "sheet/review7_keep_7//combat/False/change:armour",
    "sheet/review7_keep_9//combat/False/change:armour",
    "sheet/review7_r3060a08418//combat/False/change:armour",
    "sheet/review7_r60c7ec0f22//combat/False/change:armour",
    "sheet/review7_r9b37ea511e//combat/False/change:armour",
    "sheet/round2_c90ff17c69609a26//combat/False/change:armour",
    "sheet/review10_effect_plus//combat/False/change:armour",
    "sheet/review10_r9b37ea511e//combat/False/change:armour",
    "sheet/review11_effect_minus//combat/False/change:armour",
    "sheet/review12_effect//combat/False/change:armour",
    "sheet/review6_effect//combat/False/change:armour",
    "sheet/review6_effect_plus//combat/False/change:armour",
    "sheet/review6_keep_1//combat/False/change:armour",
    "sheet/review6_keep_4//combat/False/change:armour",
    "sheet/review7_effect//combat/False/change:armour",
    "sheet/review7_keep_5//combat/False/change:armour",
    "sheet/review7_keep_6//combat/False/change:armour",
    "sheet/review7_rfbeddf82c2//combat/False/change:armour",
    "sheet/review8_effect//combat/False/change:armour",
    "sheet/review8_effect_plus//combat/False/change:armour",
    "sheet/review8_rfbeddf82c2//combat/False/change:armour",
    "sheet/round1_//combat/False/change:armour",
    "sheet/round2_eb3ac7247c9e4ea6//combat/False/change:armour",
    "sheet/round3_//combat/False/change:armour",
    "sheet/round4_//combat/False/change:armour",
    "sheet/ship//ship/False/change:",
    "sheet/ship_new//ship_new/False/change:",
    "sheet/vitals//combat/False/change:",
)
links, registration, spec, classes = adapter.links, adapter.registration, adapter.spec, adapter.classes
actor, restart, tolerate = adapter.actor, adapter.restart, adapter.tolerate
randomness, Setup = adapter.randomness, adapter.Setup
shift = partial(adapter.shift, sections_with_ids=("mosh_skills", "mosh_conditions", "mosh_weapons", "mosh_attacks", "mosh_contractor_attacks"))


class Mixin(adapter.Mixin):
    def campaign_here(self):
        from engine.storage.channel_links import linked_channel
        link = linked_channel(self.db, self.ch, (self.place or {}).get("parent"))
        return link and link[0]

    def warden(self, campaign):
        from engine import launch
        from engine.table import audience
        rows = self.db.execute("SELECT user_id FROM campaign_people WHERE campaign_id=? AND status='active' "
                               "ORDER BY role=? DESC, user_id", (campaign, launch.current().campaign_gm_role))
        for user, in rows:
            if audience.is_gm(self.db, campaign, user):
                return self.actor_name(user)
        raise AssertionError(f"No active Warden in campaign {campaign}")

    def actor_name(self, user):
        return next((name for name, ids in self.players.items() if str(ids[0]) == user), user)

    def person(self, item, msg):
        """A public receipt can ask someone other than its poster to act."""
        from engine.discord.controls import bare

        if msg is not None and not msg.flags.ephemeral:
            code = bare(item.custom_id or "")
            if code.startswith("ship:fight:crew:"):
                row = self.db.execute("SELECT owner FROM mosh_ship_movements JOIN mosh_engagements USING(open_event) "
                                      "JOIN mosh_ship_crew USING(ship_id) JOIN characters USING(character_id) "
                                      "WHERE seal_event=? ORDER BY character_id LIMIT 1", (code.split(":")[3],)).fetchone()
                if row:
                    return self.actor_name(row[0])
            elif code.startswith(("ship:same:", "ship:fight:", "hire:override:", "hire:clear:")) or code.endswith(":all"):
                return self.warden(self.campaign_here())
            if user := self.recipient(code):
                return self.actor_name(user)
        return super().person(item, msg)

    def recipient(self, code):
        family, _, rest = code.partition(":")
        key, _, action = rest.partition(":")
        if not key.isdecimal():
            return
        if family == "jd":
            row = self.db.execute("SELECT user_id FROM question_records WHERE question_id=? AND kind='crew_check'",
                                  (key,)).fetchone()
            return row and row[0]
        if family == "crew":
            # Any open recipient can take a group effect. Exercise the first seat.
            row = self.db.execute("SELECT owner FROM mosh_offers JOIN characters USING(character_id) "
                                  "WHERE test_id=? AND slot=? AND status='open' ORDER BY character_id LIMIT 1",
                                  (key, action)).fetchone()
            return row and row[0]
        if family == "care":
            from moshbot import care
            row = self.db.execute("SELECT owner,snapshot,stage,campaign_id FROM mosh_care JOIN characters USING(character_id) "
                                  "WHERE event_id=?", (key,)).fetchone()
            if row:
                return self.warden(row[3]) if care.warden_only(json.loads(row[1]), row[2]) else row[0]
        if family == "dock":
            table = "mosh_survivors" if action == "survived" else "mosh_projects"
        elif family == "vitals":
            table = "mosh_deaths"
        else:
            return
        row = self.db.execute(f"SELECT owner FROM {table} JOIN characters USING(character_id) "
                              "WHERE event_id=? ORDER BY character_id LIMIT 1", (key,)).fetchone()
        return row and row[0]


class Hooks:
    LAST_TABLES = ("mosh_attacks", "mosh_contractor_attacks")

    @staticmethod
    def populate(r):
        if not r.host:
            # Installation diagnostics show the leaf folder. Keep it stable across runs.
            r.folder = r.folder / "mosh"
            r.folder.mkdir()
        r.CONTENT = r.folder / "mosh-content.json"
        fixture = json.loads((r.source / "tests/mosh_fixture.json").read_text(encoding="utf-8"))
        fixture["death"] = json.loads((r.source / "tests/mosh_death_fixture.json").read_text(encoding="utf-8"))
        r.CONTENT.write_text(json.dumps(fixture, ensure_ascii=False), encoding="utf-8")

    @staticmethod
    def load(r):
        if (r.source / "moshbot/sheet_forms.py").exists():
            from moshbot import sheet_forms
            sheet_forms.TIMEOUT = 180  # A busy replay worker can wait for CPU.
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


header = adapter.header
cases = partial(adapter.cases, CASE_PREFIX)
absent = partial(adapter.absent, adapter.TABLES | {"ship_item": ("mosh_ship_items", "item_id"), "weapon": ("mosh_weapons", "weapon_id"), "campaign": ("campaign_records", "campaign_id"),
                                                 "condition": ("mosh_conditions", "condition_id")}, problem="Use a small number for an absent record")


def suggestion(ids, option, choice):
    if option == "item" and str(choice.value).isdecimal():
        return dict(label=ids.text(choice.name), value=ids.get("ship_item", choice.value))
    value = ids.get(HANDLES[option], choice.value) if option in ("enemy", "ship", "helper", "sheet", "campaign", "weapon", "condition", "card", "attack") else choice.value
    return dict(label=ids.text(choice.name), value=value)


def prepare(g, instructions):
    if instructions and instructions[0][0] == "housekeeping":
        from cases._housekeeping import prepare
        return prepare(g, instructions[0][1])
    for op, *values in instructions:
        if op == "blanks":
            from mosh_sheet_form import blank
            for kind in ("character", "ship"):
                target = g.r.folder / (kind + ".pdf")
                if kind in values:
                    target.write_bytes(blank(kind))
                else:
                    target.unlink(missing_ok=True)
        elif op == "old_route":
            g.db.execute("UPDATE mosh_drafts SET answers=json_set(answers, '$.route', 0, "
                         "'$.picks', json_array('cloud_pleating','tea_dowsing','sky_tending'))")
            g.db.commit()
        elif op == "prerequisite_form":
            from moshbot.content import catalogue, read_file
            data = json.loads(g.r.CONTENT.read_text("utf8"))
            mark = next(v for v in data["sheet_forms"]["character"] if v["field"] == "Kite_Bells")
            mark["keys"] = ["skill:tea_dowsing"]
            adapter.persist_fixture(g.r, data)
            catalogue.install(read_file(g.r.CONTENT))
        elif op == "new_version":
            g.db.execute("UPDATE mosh_drafts SET version='earlier'")
            g.db.commit()
        elif op == "invalid_content":
            check_invalid(g.r)
        elif op in ("battle_loadouts", "without_economy", "without_battle", "without_upkeep", "without_ships", "old_content", "restore_content", "death_table"):
            from moshbot.content import catalogue, read_file, validate
            if op == "death_table":
                data = json.loads(g.r.CONTENT.read_text(encoding="utf-8"))
                catalogue.install(validate(dict(data, death=values[0])))
            elif op == "battle_loadouts":
                data = json.loads(g.r.CONTENT.read_text(encoding="utf-8"))
                for profile in data["ships"]["list"]:
                    if profile["name"] == "Tin Kite":
                        profile["needs_weapon"] = True
                    if profile["name"] == "Bell Barge":
                        profile.update(hardpoints=99, weapons=[dict(name=f"{i:02d}"+"Z"*58, bonus=0) for i in range(99)])
                catalogue.install(validate(data))
            elif op in ("without_economy", "without_upkeep", "without_battle"):
                data = json.loads(g.r.CONTENT.read_text(encoding="utf-8"))
                data["ships"].pop(op.removeprefix("without_"))
                catalogue.install(validate(data))
            elif op == "without_ships":
                data = json.loads(g.r.CONTENT.read_text(encoding="utf-8"))
                data.pop("ships")
                catalogue.install(validate(data))
            elif op == "old_content":
                data = json.loads(g.r.CONTENT.read_text(encoding="utf-8"))
                data.pop("creation")
                data.pop("downtime", None)
                catalogue.install(validate(data))
            else:
                catalogue.install(read_file(g.r.CONTENT))
        else:
            raise ValueError(op)


def check_invalid(r):
    from moshbot.content import read_file  # after selecting the offline installation
    path = r.folder / "invalid.json"
    bad = json.loads(r.CONTENT.read_text(encoding="utf-8"))
    bad["skills"][0]["bonus"] = True
    path.write_text(json.dumps(bad), encoding="utf-8")
    try:
        read_file(path)
    except SystemExit as error:
        if "skills[0].bonus" in str(error):
            return
        raise
    raise AssertionError("Startup accepted a broken skill")


SCHEMA = journal.SCHEMA | {
    "mosh_accounts": ("account", "character_id credits debtors survived response"),
    "mosh_debt_relief": ("relief", "character_id absorbed"),
    "mosh_projects": ("project", "character_id track event_id test_id stage terms"),
    "mosh_survivors": ("survivor", "event_id character_id claimed"),
    "mosh_deaths": ("vitals", "event_id character_id campaign_id channel test_id seal_event duration_event loss_event"),
    "mosh_enemy_ships": ("enemy", "character_id campaign_id model class thrusters battle systems hull max_hull mdmg output armed needs_weapon fuel max_fuel notes status reason"),
    "mosh_engagements": ("engagement", "open_event campaign_id ship_id enemy_id band range_event end_event"),
    "mosh_ship_movements": ("movement", "seal_event open_event enemy_course enemy_burn course burn reveal_event controls_event advantage inclusive crew_test enemy_test outcome_event status"),
    "mosh_ship_hits": ("ship_hit", "test_id open_event character_id kind amount automatic applied_event reading status"),
    "mosh_ships": ("ship","character_id campaign_id model make source jump class thrusters battle battle_base systems hull max_hull mdmg output needs_weapon fuel max_fuel cores crew_capacity cryopods escape_pods hardpoints upgrade_slots others transponder captain cargo notes status retired_reason"),
    "mosh_ship_items": ("ship_item","item_id character_id kind name bonus"),
    "mosh_ship_terms": ("terms", "character_id employer bankruptcy debt resupply"),
    "mosh_ship_fittings": ("fitting", "item_id name changes price event_id reading"),
    "mosh_ship_repairs": ("repair", "character_id entry kind source face name effect effects status event_id worsened_by closed_by cost repeat_of"),
    "mosh_ship_crew": ("aboard","character_id ship_id event_id"),
    "mosh_contractors": ("contractors","character_id campaign_id hirer occupation face salary combat instinct loyalty wounds max_wounds armour ap dr controller beneficiary notes owed status"),
    "mosh_contractor_attacks": ("contractor_attacks","attack_id character_id name damage special"),
    "mosh_contract_terms": ("contract_terms", "character_id supplied armour_note"),
    "mosh_contract_weapons": ("contract_weapons", "attack_id character_id profile"),
    "mosh_loyalty": ("loyalty", "test_id character_id used cleared publication"),
    "mosh_motivations": ("motivations","character_id face note shown"),
    "mosh_wages": ("wages","event_id character_id kind stage months amount due reading closed_by"),
    "mosh_horrors": ("horror", "character_id campaign_id combat instinct ap wounds max_wounds health max_health notes"),
    "mosh_attacks": ("armament", "attack_id character_id name damage special"),
    "mosh_drafts": ("draft", "character_id revision version answers manual"),
    "mosh_origins": ("origin", "character_id method class_changed"),
    "mosh_care": ("care", "event_id test_id campaign_id channel source_id character_id snapshot stage last_event"),
    "mosh_defence": ("defence", "character_id armour ap dr special bleeding pending"),
    "mosh_weapons": ("weapon", "weapon_id character_id profile shots manual"),
    "mosh_offers": ("offer", "test_id slot character_id condition_id status"),
    "mosh_sheets": ("sheet", "character_id finished career health max_health wounds max_wounds stress minimum notes"),
    "mosh_scores": ("score", "character_id code score"),
    "mosh_skills": ("skill", "skill_id character_id code"),
    "mosh_conditions": ("condition", "condition_id character_id code note"),
}
LINKS = journal.LINKS | {"enemy_id": "sheet", "open_event": "event", "range_event": "event", "end_event": "event",
                         "reveal_event": "event", "outcome_event": "event", "crew_test": "roll", "enemy_test": "roll",
                         "controls_event": "event", "applied_event": "event", "worsened_by": "event", "ship_id": "sheet", "item_id": "ship_item", "closed_by": "event", "hirer": "sheet", "seal_event": "event", "duration_event": "event", "loss_event": "event",
                         "attack_id": "armament", "source_id": "sheet", "last_event": "event", "weapon_id": "weapon", "condition_id": "condition", "skill_id": "skill"}
KNOWN = (("bug_reports", "report_id", "report"),
         ("campaign_records", "campaign_id", "campaign"), ("question_records", "question_id", "question"),
         ("characters", "character_id", "sheet"), ("tests", "test_id", "roll"),
         ("mosh_skills", "skill_id", "skill"), ("mosh_conditions", "condition_id", "condition"),
         ("mosh_weapons", "weapon_id", "weapon"), ("mosh_attacks", "attack_id", "armament"),
         ("mosh_contractor_attacks", "attack_id", "armament"), ("mosh_ship_items", "item_id", "ship_item"))


class Handles(journal.Handles):
    KNOWN = KNOWN
    join_offers = frozenset()

    def get(self, group, value):
        # An optional Finish offer must not consume a later call's question handle.
        if group == "question" and str(value).isdecimal() and int(value) in self.join_offers:
            group = "join_offer"
        return super().get(group, value)

    NUMBER = re.compile(r"(#|report-|code:|ship:|card:|roll:|number:|sheet:|campaign:)([0-9a-f]{6}\b|\d{4,})")
    ROW_GROUPS = {"mosh_weapons": "weapon", "mosh_skills": "skill", "mosh_conditions": "condition"}
    JSON_LINKS = journal.Handles.JSON_LINKS | {"profit_test": "roll", "enemy": "sheet", "seal_event": "event", "open_event": "event", "hit_test": "roll", "partner": "roll", "helper": "sheet", "hirer": "sheet", "attack_id": "armament", "weapon_id": "weapon", "weapon": "weapon", "confirm_question": "question", "close_question": "question",
                                             "question": "question", "campaign": "campaign", "characters": "sheet",
                                             "cid": "campaign", "request_event": "event", "seat": "event",
                                             "remove": "condition", "patient": "sheet", "care_event": "event", "condition": "condition"}

    def field(self, table, column, value, raw, messages, links, interactions=None):
        if table == "mosh_loyalty" and column == "publication" and value:
            return messages[value]
        fact = super().field(table, column, value, raw, messages, links, interactions)
        if table == "mosh_care" and column == "snapshot" and "care_post" in fact:
            fact["care_post"] = messages[fact["care_post"]]
        return fact

    def nested(self, obj, key="", table=""):
        if isinstance(obj, dict) and obj.get("operation") == "siphon" and obj.get("source"):
            obj = dict(obj, source=self.get("sheet", obj["source"]))
        if isinstance(obj, dict) and obj.get("operation") == "remove" and str(obj.get("item")).isdecimal():
            obj = dict(obj, item=self.get("ship_item", obj["item"]))
        if isinstance(obj, dict) and obj.get("key") in ("ship", "contract") and obj.get("old"):
            obj = dict(obj, old=self.get("roll", obj["old"]))
        if isinstance(obj, dict) and obj.get("key") == "ship" and obj.get("row"):
            obj = dict(obj, row=self.get("sheet", obj["row"]))
        if isinstance(obj, dict) and obj.get("key") == "crew" and obj.get("asked"):
            obj = dict(obj, asked=self.get("roll", obj["asked"]))
        if key == "passengers" and isinstance(obj, list):
            return [[self.get("sheet", n), *rest] for n, *rest in obj]
        # A confirmation address binds raw IDs. Replay verifies it by pressing the actual control.
        if key == "button" and isinstance(obj, str) and re.fullmatch(r"c:(?:start|step|finish|start_test|enemy_new|enemy|manifest|ship_new|ship|hire|contractor|vitals|dock|archive|delete|horror|gm|crew|care|damage|effect(?:_plus|_minus)?|review\w*|round\w*|bleed\w*|keep_\d+|reduce_\w+|take|remove|edit|doff)::\S+", obj):
            return "⟨confirmation⟩"
        if isinstance(obj, dict) and obj.get("row") and (obj.get("key") == "shots" or obj.get("section") == "weapons"):
            obj = dict(obj, row=self.get("weapon", obj["row"]))
        if isinstance(obj, dict) and obj.get("row") and obj.get("section") == "skills":
            obj = dict(obj, row=self.get("skill", obj["row"]))
        if isinstance(obj, dict) and obj.get("row") and obj.get("key") in ("condition", "skill"):
            obj = dict(obj, row=self.get(obj["key"], obj["row"]))
        if isinstance(obj, dict) and obj.get("row") and obj.get("key") == "opening":
            obj = dict(obj, row=self.get("sheet", obj["row"]))
        return super().nested(obj, key, table)


class Reader(journal.Reader):
    def identify(self):
        self.ids.join_offers = {n for n, in self.db.execute(
            "SELECT question_id FROM question_records WHERE kind='confirm' AND json_extract(snapshot,'$.asker')='join_offer'")}
        super().identify()

    def __init__(self, db, r, game, layout):
        super().__init__(db, r, game, layout, Handles(), LINKS, SCHEMA)

    KNOWN = KNOWN


class facts:
    readonly = staticmethod(journal.readonly)
    schema = staticmethod(lambda db: journal.schema(db, SCHEMA))
    describe = staticmethod(partial(journal.describe, folders=("moshbot/schema", "engine/schema")))
    Reader = Reader


def check_reference(row, counts):
    """No retired facts."""


class Inventory(scan.Inventory):
    TEXT_STEMS = (*scan.Inventory.TEXT_STEMS, "catalogue_campaigns", "catalogue_combat", "catalogue_care", "catalogue_creation", "catalogue_downtime", "catalogue_contractors", "catalogue_economy", "catalogue_battle", "catalogue_ships", "catalogue_pdf")
    FOLDERS = (PACK.app, PACK.rules, "engine")
    UI_PATHS = (PACK.app + "/", "engine/discord/")
    FORM_MODULES = UI
    SQL_WRITERS = scan.JOURNAL_WRITERS
    CALLS = ("event",)

    def binding(self, path, module, n, top_level):
        if module == "engine.table.campaign_events" and isinstance(n, ast.Assign):
            for kind in scan.literals(n.value):
                self.add("event", "history." + kind, f"{path}:{n.lineno}")

    def game_call(self, n, fn, target, aliases, path, stem, owner, loc, scopes, ancestry):
        if fn == "event" and target.endswith(".journal.event"):
            dynamic = {
                ("moshbot/ships.py", "'ship_' + kind"): tuple("ship_" + k for k in (
                    "crew", "set", "damage", "fuel", "adjust", "retire", "import", "inspection", "issue", "repair", "engage", "move", "fit", "distress", "outcome")),
                ("moshbot/contractors.py", "'contract_' + kind"): tuple("contract_" + k for k in (
                    "weapon", "gear", "kit", "control", "adjust", "damage", "dismiss", "job", "extreme", "rename")),
                ("moshbot/warden.py", "op"): ("adjust", "condition", "crew", "call", "withdraw"),
                ("moshbot/accounts.py", "data.get('operation', op)"): ("funds", "debtors", "pay", "debt", "score"),
                ("moshbot/downtime.py", "data.get('operation', 'course')"): ("course", "graduate"),
                ("moshbot/downtime.py", "kind"): ("grants", "conversion", "allocation", "basis", "ruling"),
            }
            kinds = dynamic.get((path, ast.unparse(n.args[0]))) or scan.literals(n.args[0])
            for kind in kinds:
                self.add("event", "history." + kind, loc)


def inventory(root, tree, r):
    inv = adapter.build_inventory(root, tree, r, Inventory, facts, missing="Missing text definition")
    inv.finish()
    inv.items["greyed_pairs"] = GREYED_PAIRS
    for name in QUESTIONS:
        inv.add("question", name, "tools/proof/game_mosh.py")
        inv.items["question"][name]["uses"] = 1
    return inv


class Balances(journal.Balances):
    """Compare displayed counters to the saved sheet after each step."""
    groups = ("sheet/", "score/")

    def __init__(self, seed, report=None):
        super().__init__(seed, report)
        fixture = json.loads((Path(__file__).resolve().parents[2] / "tests/mosh_fixture.json").read_text(encoding="utf-8"))
        self.scores = {s["name"]: s["code"] for group in ("stats", "saves") for s in fixture[group]}

    def pages(self, text):
        # Numbered crew call statuses can outlive the sheet. A sheet title also has a build status.
        if match := re.search(r"^#⟨(s\d+)⟩ · [^\n]+ · (?:Ready|Draft|Missing scores)$", text, re.M):
            yield match[1], text

    def page(self, handle, text):
        saved = self.state[f'sheet/["{handle}"]']
        for label, code in self.scores.items():
            if value := re.search(rf"^{re.escape(label)} · (-?\d+)$", text, re.M):
                self.count[code] += 1
                fact = self.state[f'score/["{handle}","{code}"]']
                if fact["score"] != int(value[1]):
                    raise ValueError(f"{label} disagrees with sheet")
        for label, key in (("Stress", "stress"), ("Minimum Stress", "minimum"),
                           ("Health", "health"), ("Wounds", "wounds")):
            if value := re.search(rf"^{label} · (\d+)$", text, re.M):
                self.count[key] += 1
                if int(value[1]) != saved[key]:
                    raise ValueError(f"{label} disagrees with sheet")
