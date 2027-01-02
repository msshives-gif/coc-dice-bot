"""Offline play transcript. See README.md. Run with the checkout's test dependencies."""
import asyncio
import datetime as dt
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import time
from collections import Counter
from contextlib import closing
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import patch

if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: python replay.py SOURCE OUTPUT.jsonl")
    source, output = (Path(p).resolve() for p in sys.argv[1:])
    output.parent.mkdir(parents=True, exist_ok=True)
else:
    # cross_version starts a dedicated interpreter in each checkout.
    source = Path.cwd()
    restart_case = True
if (not all((source / p).is_file() for p in ("tests/helpers.py", "apps/discord_bot/main.py"))
        or not any((source / p).is_file() for p in ("engine/config.py", "cocbot/config.py"))):
    sys.exit("expected a bot checkout")
sys.dont_write_bytecode = True
sys.path[:] = [str(source)] + [p for p in sys.path if Path(p).resolve() not in
                                (Path(__file__).parent.resolve(), Path.cwd().resolve(), source)]
os.chdir(source)
host = globals().get("host")
if not host:
    sys.modules["dotenv"] = None  # config's optional import must fail before it can read a file
    os.environ["COC_DEFAULT_RULESET"] = ""
    os.environ["COC_SHEETS_DIR"] = str(source / "data" / "sheets")
import discord

# The tools checkout owns the adapter, even when replay loads an older game checkout.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "proof"))
import games as proof_games

adapter = proof_games.load(proof_games.LEGACY)

# Keep SQL defaults, comparisons and Python deadlines on the same timeline.
# A separate unpatched connection does SQLite's own formatting and date arithmetic.
real_datetime = dt.datetime
formatter = sqlite3.connect(":memory:")
sqlite_open = sqlite3.connect


class Clock(real_datetime):
    @classmethod
    def now(cls, tz=None):
        return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)


# Embed.timestamp checks isinstance(value, datetime.datetime) after the clock is installed.
epoch = Clock(2026, 1, 15, 12, tzinfo=dt.timezone.utc)
instant = epoch


def strftime(*args):
    args = tuple(instant.isoformat() if v == "now" else v for v in args)
    return formatter.execute("select strftime(" + ",".join("?" * len(args)) + ")", args).fetchone()[0]


def timed_db(*args, **kw):
    db = sqlite_open(*args, **kw)
    db.create_function("strftime", -1, strftime)
    if restart_case:
        # The Keeper's talent decision measures elapsed seconds in SQL.
        def julian(value):
            return formatter.execute("select julianday(?)",
                                     (instant.isoformat() if value == "now" else value,)).fetchone()[0]
        db.create_function("julianday", 1, julian)
    return db


# Install the clock before any test fixture can transitively bind datetime in the roll service.
if not host:
    dt.datetime = Clock
from tests import test_pulp_discord_play as play
try:
    from tests import test_keeper_adjust as rs
except ImportError:      # trees from before the test files were renamed
    from tests import test_lane_rs as rs
try:
    from tests.fakes import FakeResponse, FakeFollowup, set_input, as_discord
except ModuleNotFoundError as exc:
    if exc.name != "tests.fakes":
        raise
    from tests.test_discord_layer import FakeResponse, FakeFollowup, set_input, as_discord
try:
    from tests.test_roll_followups import Message as FakeMessage
except ImportError:      # trees from before the test files were renamed
    from tests.test_lane_nb import Message as FakeMessage
from tests.helpers import prepared_db, SeqRandom
if host:
    prepared_db = host.prepared_db
try:
    from tests.test_character_sheet_import import _pdf, as_fields
except ImportError:      # trees from before the test files were renamed
    from tests.test_lane_b16i import _pdf, as_fields



# Try earlier file names newest first, including names from before a second rename.
OLD_STEMS = {
    "bot": ("main",),
    "archetype_points_views": ("pulp_creation_views",),
    "bout_gate": ("sanity_loss_views",),
    "bout_roll": ("bout_views",),
    "campaign_context": ("keeper_target",),
    "campaign_requests": ("roster_views",),
    "channels": ("announcer",),
    "characteristic_methods": ("char_methods",),
    "creation_display": ("creation_standing",),
    "game_day_views": ("sanity_day_views",),
    "hit_resistance": ("insane_talent_effects", "pulp_failures"),
    "insane_talent_draw": ("insane_talent_views",),
    "judged_undo": ("undone",),
    "magic_point_shortfall": ("magic_views",),
    "party_prompts": ("party_views",),
    "play_control_recovery": ("screen_recovery",),
    "psychic_costs": ("pulp_psychic",),
    "pulp_options": ("pulp_creation_views",),
    "pulp_steps": ("pulp_creation_views",),
    "replies": ("roll_replies", "combat_replies"),
    "response_watch": ("announcer",),
    "rest_recovery_views": ("wound_views",),
    "roll_question_recovery": ("question_recovery", "questions"),
    "sanity_news": ("sanity_day_views",),
    "sanity_reduce_views": ("sanity_loss_views",),
    "sheet_and_check": ("keeper_sheet_and_check", "keeper_check"),
    "table_views": ("pulp_table_next",),
    "talent_recovery": ("sanity_day_views", "insane_talent_draw"),
    "talent_run_controls": ("fight_controls", "pulp_run_views"),
    "wound_followups": ("pulp_next",),
}
OLD_ATTRIBUTES = {
    "GameBot": "CocBot",
    "damage_posts": "_damage_posts",
    "wound_posts": "_wound_posts",
    "public_rolls": "_public_rolls",
    "int_posts": "_int_posts",
    "deliver": "_deliver",
    "started_at": "b16b_started_at",
}


def bot_attribute(module, name):
    return name if hasattr(module, name) else OLD_ATTRIBUTES[name]


def bot_module(stem):
    """The one Discord module with this file name, wherever this checkout keeps it.

    cross_version runs this script inside older checkouts too, so a bot module is
    never imported here by its dotted path: packages come and go between releases.
    """
    for candidate in (stem, *OLD_STEMS.get(stem, ())):
        found = [p for folder in ("apps/discord_bot", "engine/discord")
                 for p in (source / folder).rglob(candidate + ".py")]
        if found:
            break
    if len(found) != 1:
        sys.exit(f"expected one {stem}.py under apps/discord_bot or engine/discord, found {len(found)}")
    return import_module(".".join(found[0].relative_to(source).with_suffix("").parts))


bot_code = bot_module("bot")
GameBot = getattr(bot_code, bot_attribute(bot_code, "GameBot"))
register_commands = bot_code.register_commands
CharacterCog = bot_module("characters_cog").CharacterCog
campaign_cog = bot_module("campaign_cog")
CampaignCog = campaign_cog.CampaignCog
# Older checkouts kept both groups in campaign_cog.
KeeperCog = getattr(campaign_cog, "KeeperCog", None) or bot_module("keeper_cog").KeeperCog
PulpCog = bot_module("pulp_cog").PulpCog
dead_buttons = bot_module("dead_buttons")
if (source / "engine/discord/controls.py").is_file():
    from engine.discord import controls as wire, recovery
    from engine.storage.generation import read_generation
    from tests.fakes import check_controls
else:
    wire = None
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import InvestigatorService
try:
    from cocbot.characters.sheet_edit import SheetRestService
except ModuleNotFoundError as exc:
    if exc.name != "cocbot.characters.sheet_edit":
        raise
    from cocbot.characters.sheet_rest import SheetRestService  # earlier checkouts
from cocbot.pulp.service import PulpService
if (source / "engine/text/preferences.py").is_file():
    from engine.text.preferences import set_language
else:
    from cocbot.preferences import set_language
if (source / "engine/storage/connection.py").is_file():
    from engine.storage.connection import connect
else:
    from cocbot.db.connection import connect
# Select the dice singleton from the checkout being recorded, including pre-engine releases.
if (source / "engine/rolling/dice.py").is_file():
    from engine.rolling import dice as game_dice
else:
    from cocbot.mechanics import dice as game_dice

for module in list(sys.modules.values()):
    if (getattr(module, "__name__", "").split(".")[0] in {"apps", "tests", "cocbot", "engine"}
            and getattr(module, "__file__", None)):
        if not Path(module.__file__).resolve().is_relative_to(source):
            sys.exit(f"import from outside checkout: {module.__file__}")

K, A = rs.KEEPER, rs.CAROL
P, E, T = "hero", "peer", "third"
CY, FIN = 777777777777777777, 888888888888888888
GUN = ".38 revolver"
AUG = "insane_skill_augmentation:roll:"


def seed(db):
    ada, bob, masks, erin, lamp = rs._campaigns(db)
    inv, svc = InvestigatorService(db), CampaignService(db)
    svc.set_assistant(K, lamp, A, True)
    svc.set_rules(K, lamp, luck_spending=True)
    def add(cid, uid, name):
        pulp = cid == masks
        iid = inv.create(uid, name, ruleset="pulp" if pulp else "coc7e").id
        if pulp:
            PulpService(db).set_archetype(uid, iid, "beefcake")
        inv.set_characteristics(uid, iid, play.FULL)
        inv.finalize(uid, iid)
        svc.invite(K, cid, uid)
        svc.join(uid, cid, iid)
        return uid, iid, name
    tables = (((rs.ALICE, ada, "Ada"), (rs.ERIN, erin, "Erin"), add(masks, CY, "Cy")),
              ((rs.BOB, bob, "Bob"), add(lamp, FIN, "Fin"), add(lamp, rs.DORA, "Dora")))
    for players in tables:
        for uid, iid, name in players[:2]:
            for skill, target in (("Spot Hidden", 60), ("Psychology", 30), ("First Aid", 60),
                                  ("Medicine", 60), ("Psychoanalysis", 60), ("Brawl", 60),
                                  ("Handgun", 60), ("Submachine Gun", 60), ("Dodge", 50)):
                inv.set_skill(uid, iid, skill, target)
            add_weapon = SheetRestService(db).add_weapon
            add_weapon(uid, iid, name="Club", skill="Brawl", damage="1D6+DB")
            add_weapon(uid, iid, name="Kitchen knife", skill="Brawl", damage="1D4+DB")
            add_weapon(uid, iid, name=GUN, skill="Handgun", damage="1D10", attacks="1 (3)", ammo="12")
            add_weapon(uid, iid, name="Tommy gun", skill="Submachine Gun", damage="1D10+2",
                       attacks="1 or full auto", ammo="30", malfunction=96)
    return (masks, lamp), tables


def encode(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


roots = (str(source), source.as_posix())


def clean(x):
    if isinstance(x, str):
        if "-" in x and ":" in x:
            x = re.sub(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|\+00:00)?", "<time>", x)
        if "<t:" in x:
            x = re.sub(r"<t:\d+", "<t:TIME", x)
        return x.replace(roots[0], "<source>").replace(roots[1], "<source>")
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    return x


def snapshot(db, ids, cid, *, sheets=False):
    views = {"question_records": ("questions", ["question_id"]),
             "campaign_records": ("campaigns", ["campaign_id"]),
             "campaign_links": ("campaign_channels", ["channel_id"]),
             "campaign_people": ("campaign_members", ["campaign_id", "user_id"]),
             "campaign_cast": ("campaign_investigators", ["campaign_id", "investigator_id"]),
             "campaign_settings": ("campaign_rules", ["campaign_id", "version"])}
    tables = {name for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "payments" in tables:
        tables.difference_update(("tests", "test_versions", "payments", "contests"))
        for name, key in (("rolls", "roll_id"), ("roll_events", "event_id")):
            tables.add(name)
            views[name] = name, [key]
    if "event_reversals" in tables:
        tables.difference_update(("events", "event_notes", "event_reversals"))
        for name in ("campaign_events", "sheet_quiet_events"):
            tables.add(name)
            views[name] = name, ["event_id"]
    result = {}
    roll_details = db.execute("SELECT 1 FROM sqlite_master WHERE type='view' AND name='coc_roll_details'").fetchone()
    for table in sorted(tables):
        if roll_details and table in ("coc_sanity_losses", "coc_psychic_costs"):
            continue  # apply the campaign and investigator filters to the whole roll
        if table.startswith(("sqlite_", "skill_", "occupation", "schema_")) or table in ("user_preferences", "control_generation"):
            continue
        split = table in ("coc_sheets", "active_characters") or table in views
        if table in views:
            table, pk = views[table]
        if table == "coc_sheets":
            table, pk = "investigators", ["investigator_id"]
        elif table == "active_characters":
            table, pk = "active_investigators", ["user_id", "scope"]
        elif table in ("characters", "receipts") and db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='coc_sheets'").fetchone():
            continue
        cols = "*"
        if table == "investigators" and not sheets:
            cols = "investigator_id,name,hp_current,mp_current,san_current,luck,char_pow,rev"
        source = "coc_roll_details" if roll_details and table == "rolls" else table
        cursor = db.execute(f'SELECT {cols} FROM "{source}"')
        names = [d[0] for d in cursor.description]
        rows = {}
        for row in cursor:
            data = dict(zip(names, row))
            if not sheets and (data.get("campaign_id") not in (None, cid)
                               or data.get("investigator_id") not in (None, *ids)):
                continue
            if sheets and table == "investigators" and data["investigator_id"] not in ids:
                continue
            # Natural primary keys, including composite receipt keys.
            if not rows and not split:
                pk = [r[1] for r in sorted(db.execute(f'PRAGMA table_info("{table}")'), key=lambda r: r[5]) if r[5]]
            key = "|".join(str(data[c]) for c in pk) if pk else str(len(rows))
            if key in rows:
                raise ValueError(f"ambiguous row key in {table}: {key}")
            for col, raw in data.items():
                if isinstance(raw, str) and raw.startswith(("{", "[")):
                    try:
                        data[col] = json.loads(raw)
                    except ValueError:
                        pass
            rows[key] = data
        if rows:
            result[table] = rows
    return result


def delta(before, after):
    changed = {"campaign_conditions": {}}
    for table in before.keys() | after.keys():
        old, new = before.get(table, {}), after.get(table, {})
        keep = table in ("investigators", "campaign_conditions")
        rows = {k: new.get(k, {"deleted": True}) for k in old.keys() | new.keys()
                if keep or old.get(k) != new.get(k)}
        if rows or keep:
            changed[table] = rows
    return changed


def control(item):
    info = {"type": item.type.name, "disabled": getattr(item, "disabled", False)}
    for field in ("label", "text", "placeholder", "default", "min_values", "max_values", "description", "required"):
        if field == "label" and isinstance(item, discord.ui.TextInput):
            value = item.to_component_dict().get("label")
        else:
            value = getattr(item, field, None)
        if value is not None and isinstance(value,(str,int,bool)):
            info[field] = value
    if getattr(item, "emoji", None):
        info["emoji"] = str(item.emoji)
    if hasattr(item, "options"):
        info["options"] = [dict(label=o.label, value=o.value, description=getattr(o, "description", None), default=o.default)
                           for o in item.options]
    if getattr(item, "component", None):
        info["component"] = control(item.component)
    return info


class Message(FakeMessage):
    def __init__(self, game, private=False):
        super().__init__()
        self.game, self.id = game, next(game.ids)
        self.flags = SimpleNamespace(ephemeral=private)
        self.created_at, self.edited_at = instant, None
        self.view, self.content, self.embeds = None, "", []

    async def edit(self, **kw):
        await super().edit(**kw)
        return self.record("edit", (), kw)

    def record(self, kind, args, kw):
        if "view" in kw:
            self.view = kw["view"]
            if wire:
                check_controls(self.view)
                # A public sheet turn checks the stamped button against the post's current edition.
                if self.view and any(sheet_tab(b) for b in self.view.children):
                    self.components = [discord.ActionRow(row) for row in self.view.to_components()]
                elif self.view is None and hasattr(self, "components"):
                    self.components = []
        if "embed" in kw or "embeds" in kw:
            self.embeds = kw.get("embeds") or ([kw["embed"]] if kw.get("embed") else [])
        if args or "content" in kw:
            self.content = args[0] if args else kw["content"]
        data = dict(kind=kind, message=self.id, private=self.flags.ephemeral, content=self.content,
                    embeds=[e.to_dict() for e in self.embeds],
                    controls=[control(x) for x in self.view.children] if self.view else [])
        self.game.record(data, self.view, self)
        return self


class Response(FakeResponse):
    def __init__(self, game, interaction):
        super().__init__()
        self.game, self.i = game, interaction

    async def _record(self, kind, *args, **kw):
        await super()._record(kind, *args, **kw)
        if kind == "send_modal":
            form = args[0]
            self.game.record(dict(kind=kind, title=form.title, controls=[control(x) for x in form.children]),
                             form, self.i.message)
        elif kind == "defer":
            if kw.get("thinking"):
                self.i.reserved_private = kw.get("ephemeral", False)
            self.game.record(dict(kind=kind, private=kw.get("ephemeral", False)))
        else:
            msg = self.i.message if kind == "edit_message" else Message(self.game, kw.get("ephemeral", False))
            self.i.original = msg.record(kind, args, kw)

    async def send_message(self, *a, **kw):
        await super().send_message(*a, **kw)
        return self.i.original

    async def edit_message(self, *a, **kw):
        await super().edit_message(*a, **kw)
        return self.i.original


class Followup(FakeFollowup):
    def __init__(self, game):
        super().__init__()
        self.game = game

    async def send(self, *a, **kw):
        await super().send(*a, **kw)
        return Message(self.game, kw.get("ephemeral", False)).record("followup", a, kw)


class Missing(Exception):
    """A changed post may leave no next button. Keep the transcript up to that point."""


def find(view, key):
    if isinstance(key, int):
        return view.children[key] if len(view.children) > key else None
    if key.startswith("="):  # e.g. the Gear section beside the Gear and weapons tab
        hits = [x for x in view.children if getattr(x, "label", None) == key[1:]]
        if len(hits) > 1:
            raise Missing(f"ambiguous control {key}")
        return hits[0] if hits else None
    if key.startswith("~"):
        return next((x for x in view.children if key[1:] in (getattr(x, "label", "") or "")), None)
    obj = view
    for part in key.split("."):
        if isinstance(obj, dict):
            obj = obj.get(part)
        elif part.isdigit():
            obj = obj[int(part)] if obj and len(obj) > int(part) else None
        else:
            obj = getattr(obj, part, None)
    return obj if obj in view.children else None


class Posts:
    def __init__(self):
        self.views = []

    def get(self, key, required=True):
        for v, msg in reversed(self.views):
            item = find(v, key)
            if item is not None:
                return v, msg, item
        if required:
            raise Missing(f"control {key} unavailable")

    def has(self, key):
        return bool(self.get(key, False))

    def form(self):
        for v, msg in self.views:
            if isinstance(v, discord.ui.Modal):
                return v, msg
        raise Missing("form unavailable")


class Queue(SeqRandom):
    def __init__(self, values, trace):
        super().__init__([*values, *([1] * 80)])
        self.trace = trace

    def randint(self, a, b):
        value = super().randint(a, b)
        self.trace.append([a, b, value])
        return value


def dice(n):
    return (n % 10, (n // 10) % 10)


class Game:
    def __init__(self, bot, db, fixtures, standard, zh, write):
        self.bot, self.db, self.write = bot, db, write
        self.standard, self.lang = standard, "zh" if zh else "en"
        self.cid, self.ch = fixtures[0][standard], (rs.TABLE, rs.LAMP_CH)[standard]
        self.players = dict(zip((P, E, T), fixtures[1][standard]))
        self.iid = {k: v[1] for k, v in self.players.items()}
        self.name = {k: v[2] for k, v in self.players.items()}
        self.ids = proof_games.ids(adapter)
        # Discord owns posted views. Keep them alive for the bot's weak lookups even
        # when a script discards the Posts result before the next interaction.
        self.live = []
        self.n = 0
        if zh:
            for actor in (P, E, T, K, A):
                set_language(db, self.uid(actor), "zh")

    def uid(self, actor):
        return self.players[actor][0] if actor in self.players else actor

    def talent(self, key):
        insane = key.startswith("insane")
        PulpService(self.db).add_talent(self.uid(P), self.iid[P], key,
                                        "insane" if insane else "pulp", "insanity" if insane else "award")

    def skill(self, name, value):
        InvestigatorService(self.db).set_skill(self.uid(P), self.iid[P], name, value)

    def record(self, data, view=None, msg=None):
        self.line["messages"].append(data)
        if view:
            self.live.append(view)
            self.posts.views.append((view, msg))

    async def act(self, who, label, callback, feed=(), msg=None, **inputs):
        global instant
        self.n += 1
        instant = epoch + dt.timedelta(seconds=self.n)
        self.posts = Posts()
        self.line = dict(step=self.n, actor={K:"keeper", A:"assistant"}.get(who, who),
                         action=label, inputs=inputs, messages=[])
        i = play.it(self.uid(who), self.ch, next(self.ids), msg)
        self.pressed = i    # read by tools/proof/play.py (a deliberate selection), never written to the tape
        if isinstance(self, SheetGame):
            i.client = self.bot
            self.line["inputs"]["channel"] = self.ch
        i.original = msg
        i.response, i.followup = Response(self, i), Followup(self)
        async def edit(**kw):
            # The acknowledgement alone allocates no visible post. A first
            # followup already creates its own Message in Followup.send.
            if hasattr(i, "reserved_private"):
                i.original = Message(self, i.reserved_private)
                del i.reserved_private
            return i.original.record("edit_original", (), kw)
        async def original():
            return i.original
        i.edit_original_response, i.original_response = edit, original
        # SeqRandom refuses invalid or exhausted queues. Extra ones cover incidental duration/effect dice.
        self.line["dice"] = []
        game_dice.set_rng(Queue(feed, self.line["dice"]))
        try:
            await callback(i)
        except Exception as exc:
            self.line["exception"] = dict(type=type(exc).__name__, message=str(exc))
            raise
        finally:
            self.write(self.line)
        return self.posts

    async def cmd(self, name, *args, who=P, feed=(), **kw):
        parts = name.split()
        cmd = self.bot.tree.get_command(parts[0])
        if len(parts) == 2:
            cmd = cmd.get_command(parts[1])
        async def invoke(i):
            bound = [cmd.binding] if cmd.binding else []
            if name == "adjust" and kw.get("mp") == "2":
                # Keep replay time and IDs of later actions aligned with the old single-step command.
                ids, original_id = self.ids, i.id
                self.ids, i.id = adapter.compound_ids(original_id)
                try:
                    await cmd.callback(*bound, i, *args, **kw)
                finally:
                    self.ids = ids
                if self.posts.has("confirm_button"):
                    view, msg, item = self.posts.get("confirm_button")
                    click = play.it(i.user.id, self.ch, original_id, msg)
                    click.response, click.followup = Response(self, click), Followup(self)
                    if await view.interaction_check(click):
                        await as_discord(item.callback, click)
                return
            await cmd.callback(*bound, i, *args, **kw)
        def value(x):
            if isinstance(x, SimpleNamespace) and hasattr(x, "id"):
                return x.id
            return getattr(x, "value", x)
        return await self.act(who, "/" + name, invoke, feed, args=list(map(value, args)),
                              **{k:value(v) for k,v in kw.items()})

    async def check(self, subject, n, who=P, extra=(), **kw):
        return await self.cmd("check", subject, who=who, feed=dice(n)+extra, **kw)

    async def keep(self, name, *args, **kw):
        return await self.cmd("keeper " + name, *args, who=K, **kw)

    async def press(self, posts, key, who=P, value=None, feed=()):
        return await self.click(posts.get(key), key, who, value, feed)

    async def click(self, button, key, who, value=None, feed=()):
        view, msg, item = button
        async def invoke(i):
            if bare_id(getattr(item, "custom_id", "") or "").startswith("jd:"):
                i.type = discord.InteractionType.component
                i.data = {"custom_id": item.custom_id, "component_type": item.type.value}
            if wire and sheet_tab(item):
                i.data = {"custom_id": item.custom_id, "component_type": 2}
            if value is not None:
                item._values = [str(x) for x in (value if isinstance(value, tuple) else (value,))]
            if await view.interaction_check(i):
                await as_discord(item.callback, i)
        return await self.act(who, f"press {key}", invoke, feed, msg, message=msg.id, value=value)

    async def submit(self, posts, who=P, feed=(), **fields):
        form, msg = posts.form()
        async def invoke(i):
            if bare_id(form.custom_id).startswith("jd:") and "points" in fields:
                i.type = discord.InteractionType.modal_submit
                i.data = dict(custom_id=form.custom_id, components=[
                    dict(type=4, custom_id=k, value=v) for k, v in fields.items()])
                return await as_discord(form.on_submit, i)
            for key, val in fields.items():
                if key.startswith("#") and key[1:].isdecimal():
                    item = form.children[int(key[1:])].component
                elif key.isdecimal():
                    item = form.inputs[int(key)]
                    if isinstance(val, tuple):
                        item._values = list(val)
                        continue
                else:
                    item = form.inputs[key] if hasattr(form, "inputs") and key in form.inputs else getattr(form, key)
                set_input(item[0] if isinstance(item, tuple) else item, val)
            if await form.interaction_check(i):
                await as_discord(form.on_submit, i)
        return await self.act(who, "submit", invoke, feed, msg, fields=fields)

    async def panel(self, history=False):
        roster = await self.keep("panel")
        detail = await self.press(roster, "pick", K, self.iid[P])
        if not history:
            return detail
        return await self.press(detail, "~历史" if self.lang == "zh" else "~History", K)

    async def revert(self, event=None):
        if not event:
            event = self.db.execute("select max(event_id) from campaign_events where investigator_id=? "
                                    "and field='hp' and reverted_by_event_id is null", (self.iid[P],)).fetchone()[0]
        hist = await self.panel(True)
        if event and hist.has("revert_select") and str(event) in [o.value for o in hist.get("revert_select")[2].options]:
            ask = await self.press(hist, "revert_select", K, event)
            self.last_revert = await self.press(ask, "confirm_button", K)
            return True
        return False

    async def dead(self, posts, key, who, restart, *, fresh=False):
        if key == "form":
            item, msg = posts.form()
        else:
            _, msg, item = posts.get(key)
        async def invoke(i):
            if fresh and restart_case:
                await self.bot.on_ready()
            i.type = discord.InteractionType.modal_submit if key == "form" else discord.InteractionType.component
            i.data = {"custom_id": wire.stamped(bare_id(item.custom_id)) if wire else item.custom_id, "component_type": 2}
            if restart_case and key != "form":
                i.data["component_type"] = item.type.value
            if msg:
                started = getattr(self.bot, bot_attribute(self.bot, "started_at"))
                msg.created_at = started + dt.timedelta(seconds=-1 if restart else 1)
            await dispatch_dead(self.bot, i)
        action = "restart" if restart else "expired"
        if restart_case:
            if not fresh:
                action = "old control"
            return await self.act(who, action, invoke, msg=msg, control=key, message=msg.id if msg else None)
        return await self.act(who, action, invoke, msg=msg, control=key)

    async def detail(self, who=P, number=None):
        number = number or self.db.execute("select max(roll_id) from rolls").fetchone()[0]
        if number:
            return await self.cmd("rolls", number, who=who)
        return Posts()


# A. An attack, a pending answer and the last editable damage post are separate objects.
async def push(g, roll, n):
    form = await g.press(roll, "push_button")
    return await g.submit(form, feed=dice(n)+(2, 2, 2), line="Try the side door")


async def buy(g, roll, index=0):
    menu = await g.press(roll, "luck_button")
    return await g.press(menu, f"option_buttons.{index}")


async def opposed(g, subject, first, reply, second, actor=E, **kw):
    roll = await g.check(subject, first, opposed=True, **kw)
    form = await g.press(roll, "against_button", actor)
    answer = await g.submit(form, actor, dice(second), subject=reply, dice="0")
    if answer.has("select"):
        answer = await g.press(answer, "select", actor, "unarmed", dice(second))
    return answer


async def npc_form(g, attacker=False):
    result = await opposed(g, "Brawl", 34, "45", 4, K, weapon="Club")
    won = await g.press(result, "~The other side attacked" if attacker else "~Fought back", K)
    return await g.press(won, "damage_buttons.0", K)


async def armour(g, post, n):
    return await g.submit(await g.press(post, "armour_button", K), K, points=str(n))


async def attack(g, route, n=8):
    if route == "heavy":
        roll = await g.check("Handgun", 41, E, weapon="Heavy pistol")
        return await g.press(roll, "damage_buttons.0", E, feed=(n//3,n//3,n-2*(n//3)))
    if route == "single":
        roll = await g.check("Handgun", 41, E, weapon=GUN)
        return await g.press(roll, "damage_buttons.0", E, feed=(n,))
    if route == "shots":
        return await g.check("Handgun", 41, E, (3, 5, 1, 4, 3, 7), weapon=GUN, shots=2)
    if route == "auto":
        return await g.check("Submachine Gun", 31, E, (6, 4, 3), weapon="Tommy gun", bullets=6)
    if route == "sweep":
        return await g.check("Submachine Gun", 44, E, (5,5,4,4,4,1,2,4,4,4,4,6,6),
                             weapon="Tommy gun", bullets=12, targets=3, yards=6)
    if route == "blast":
        roll = await g.check("Throw", 11, E, weapon="list:grenade")
        return await g.press(roll, "damage_buttons.0", E, feed=(5,6,6,6))
    if route in ("npc","npc-attack"):
        return await g.submit(await npc_form(g, route=="npc-attack"), K, (4,3,2), formula="d6+3", impales=True, last_bonus=False)
    raise ValueError(route)


async def pick(g, post, target=P):
    pick = await g.press(post, "apply_button", K)
    return await g.press(pick, "select", K, g.iid[target])


async def apply(g, route, post, target=P, index=0):
    result = await pick(g, post, target)
    if route == "blast":
        result = await g.press(result, index, K)
    elif route == "sweep":
        result = await g.press(result, "select", K, index+1)
    elif route == "shots" and result.has("select"):
        result = await g.press(result, "select", K, (1,2))
    return result


def fixture_hp(db, hp, iid):
    split = db.execute("SELECT 1 FROM sqlite_master WHERE name='coc_sheets'").fetchone()
    table = "coc_sheets" if split else "investigators"
    db.execute(f"UPDATE {table} SET hp_current=? WHERE investigator_id=?", (hp, iid))


async def initial(g, state):
    cap = 12 if g.standard else 24
    if state in ("above", "below", "one", "zero", "dying"):
        # Start with no prior wound. Establish actual marks with the game's own hits.
        hp = dict(above=cap//2+1, below=cap//2-1, one=1, zero=1, dying=cap//2)[state]
        fixture_hp(g.db, hp, g.iid[P])
        g.db.commit()
    if state in ("zero", "dying", "dead"):
        return await g.cmd("adjust", hp=str(-dict(zero=1, dying=cap//2, dead=cap+1)[state]))


async def pay_tough(g):
    ask = await g.cmd("pulp talent_luck", "tough_guy")
    return await g.press(ask, "confirm_button")


async def handle(g, result, defence, post=None):
    if result.has("resist"):
        key = "take" if defence == "take" else "resist"
        result = await g.press(result, key, feed=((5,9,2)*8 if defence == "fail" else (1,1)*8))
    if result.has("kill"):
        result = await g.press(result, "kill", K)
    if defence == "early" and result.has("~Apply Tough Guy"):
        result = await g.press(result, "~Apply Tough Guy")
    if defence == "late":
        offered = next((p for p in (post, result) if p and p.has("~Tough Guy (")), None)
        if offered:
            result = await g.press(await g.press(offered, "~Tough Guy ("), "confirm_button")
    return result


async def combat(g, route, protection, defence, state="full", undo=False, damage=8):
    await initial(g, state)
    defend(g, defence)
    if route == "heavy":
        SheetRestService(g.db).add_weapon(g.uid(E), g.iid[E], name="Heavy pistol", skill="Handgun", damage="3D10")
    post = await attack(g, route, damage)
    if protection:
        await armour(g, post, protection)
    if defence == "early":
        await pay_tough(g)
    targets = (P,T,E) if route in ("sweep","blast") else (P,)
    for index, target in enumerate(targets):
        result = await apply(g, route, post, target, index)
        await handle(g, result, defence if target == P else "", post)
    if undo and await g.revert():
        if route in ("auto","shots","sweep"):
            # A split or partial undo may only offer a refusal on the old post.
            pick_again = await g.press(post, "apply_button", K)
            if pick_again.has("select"):
                remaining = await g.press(pick_again, "select", K, g.iid[P])
                if remaining.has("select"):
                    value = remaining.get("select")[2].options[0].value
                    await g.press(remaining, "select", K, value)
        else:
            await handle(g, await apply(g, route, post), defence, post)


def defend(g, defence):
    if defence in ("early","late"):
        g.talent("tough_guy")
    elif defence in ("pass","fail","take"):
        g.talent("insane_constitution")


async def typed(g, route, n):
    hp = str(-n)
    if route == "adjust":
        return await g.cmd("adjust", hp=hp)
    if route == "mixed":
        return await g.cmd("adjust", hp=hp, mp="-2", san="-5", luck="-2")
    if route in ("pay","stop","both"):
        ask = await g.cmd("adjust", mp=str(-9-n), hp="-3" if route == "both" else None)
        return await g.press(ask, "stop_at_zero" if route == "stop" else "pay")
    if route == "wound":
        return await g.cmd("pulp wound", n)
    if route == "console":
        form = await g.press(await g.panel(), 0, K)
        result = await g.submit(form, K, hp=hp, mp="", san="", luck="", reason="Impact")
        if result.has("confirm_button"):
            return await g.press(result, "confirm_button", K)
        return result
    if route in ("open","quiet"):
        return await g.keep("adjust", g.name[P], hp=hp, quiet=route=="quiet")
    raise ValueError(route)


async def direct(g, route, n, state="full", defence="", undo=False):
    await initial(g, state)
    defend(g, defence)
    if defence == "early":
        await pay_tough(g)
    await handle(g, await typed(g, route, n), defence)
    if undo and await g.revert():
        await handle(g, await typed(g, route, n), defence)


async def injury(g):
    g.talent("insane_strength")
    return await g.check("STR", 95, extra=(9,3,4), declare="insane_strength")


async def table(g, what):
    key, feed = {"casting":("failed_casting",(12,2,5)), "surge":("failed_casting",(16,3,4,2)),
                 "battered":("bout_summary_7e" if g.standard else "bout_summary",(3,6)),
                 "bout":("bout_real_time",(3,5))}[what]
    return await g.cmd("pulp table", play.choice(key), g.name[P], who=K, feed=feed)


async def effect(g, what, state, defence="", undo=False):
    await initial(g, state)
    defend(g, defence)
    if defence == "early":
        await pay_tough(g)
    if what == "onset":
        await g.cmd("adjust", san="-9")
        await g.cmd("adjust", hp="-3")
        what = "battered"
    result = await injury(g) if what == "injury" else await table(g, what)
    key = "~Apply" if what == "injury" else "apply_button"
    await handle(g, await g.press(result, key, K), defence)
    if undo and await g.revert():
        if g.last_revert.has("apply_button"):
            await g.press(g.last_revert, "apply_button", K)
        else:
            await handle(g, await g.press(result, key, K), defence)


async def heal(g, skill="First Aid", n=30):
    roll = await g.check(skill, n, E)
    pick = await g.press(roll, "heal_button", E)
    return await g.press(pick, "select", E, g.iid[P], (2,))


async def failing(g, hourly, n):
    post = await initial(g, "dying")
    if hourly:
        post = await heal(g)
        await g.keep("day")
    await g.press(post, "con_button", feed=dice(n))


async def divination(g):
    g.db.execute("INSERT INTO investigator_talents(investigator_id,talent_key,kind,source,note) "
                 "VALUES (?, 'psychic_power','pulp','award','divination')", (g.iid[P],))
    g.db.commit()
    g.skill("Divination", 50)
    await g.cmd("adjust", mp="2")


async def psychic(g, mode, state="full"):
    await initial(g, state)
    await divination(g)
    power = await g.check("Divination", 80 if mode.startswith("power") else 30)
    if mode == "power-first":
        power = await push(g, power, 15)
    bill = await g.press(power, "psychic_button", feed=(6,))
    if mode == "power-pending":
        await push(g, power, 15)
    con = await g.press(bill, "con_button", feed=dice(60 if mode in ("fail","push","luck") else 10))
    if mode == "luck":
        con = await buy(g, con)
    elif mode == "push":
        con = await push(g, con, 20)
    await handle(g, con, "")
    await g.detail(number=1)

async def personal(g, answer):
    await initial(g, "dying")
    await g.press(await g.cmd("campaign leave"), "confirm_button")
    g.ch = rs.LOUNGE
    query = await g.cmd("adjust", hp="-4")
    await g.press(query, answer, E)
    result = await g.press(query, answer)
    if result.has("undo"):
        await g.press(result, "undo")


async def soak(g, amount):
    g.talent("tough_guy")
    paid = await pay_tough(g)
    form = await g.press(paid, "soak_button")
    await g.submit(form, damage=str(amount), off="5")

# B. Cache the actual component, even when the first press removes it from the view.
async def augmented_shot(g):
    g.talent("insane_accuracy")
    g.talent("insane_skill_augmentation")
    g.skill("Handgun", 15)
    g.skill("Cthulhu Mythos", 40)
    await g.check("Handgun", 11, extra=(1,), weapon=GUN, declare="insane_accuracy")
    return await g.check("Handgun", 33, extra=(3,), weapon=GUN, declare=AUG)


async def patient(g, roll, key, actor):
    select = await g.press(roll, key, actor)
    return await g.press(select, "select", actor, g.iid[E], (2,))


async def fatal(g, skill):
    await initial(g, "dying")
    if skill == "Medicine":
        await heal(g)
    # The peer is the healer. Push through their form.
    failed = await g.check(skill, 80, E)
    form = await g.press(failed, "push_button", E)
    pushed = await g.submit(form, E, dice(90), line="Try surgery")
    picker = await g.press(pushed, "fatal_button", E)
    return await g.press(picker, "select", E, g.iid[P])


async def loss(g):
    await g.keep("change", g.name[P], "Believer", "no")
    await g.keep("change", g.name[P], "Cthulhu Mythos", "4")
    modal = await g.press(await g.check("SAN", 90), "sanity_button", K)
    return await g.submit(modal, K, (4,), loss="1/1D6", creature="")


async def question(g, kind, cache):
    if kind == "short-zero":
        await initial(g, "one")
        return await g.press(await g.cmd("adjust", hp="-6", mp="-12"), "pay")
    if kind == "cost":
        await divination(g)
        cache["roll"] = await g.check("Divination", 30)
        return await g.press(cache["roll"], "psychic_button", feed=(6,))
    if kind == "console":
        form = await g.press(await g.panel(), 0, K)
        return await g.submit(form, K, hp="-4", mp="-2", san="-2", luck="-3", reason="Trap")
    if kind == "constitution":
        defend(g, "pass")
        cache["post"] = await attack(g, "single")
        return await pick(g, cache["post"])
    if kind in ("zero","killing","auto-zero"):
        await initial(g, "zero" if kind == "zero" else "dying")
        if kind == "zero":
            return await g.cmd("adjust", hp="-7")
        route = "blast" if kind == "killing" else "auto"
        cache["post"] = await attack(g, route)
        return await apply(g, route, cache["post"], P, 1)
    if kind == "shortfall":
        return await g.cmd("adjust", hp="-2", mp="-12", san="-2", luck="-1")
    if kind in ("bout","table-bout"):
        await table(g, "bout")
        if kind == "table-bout":
            return await g.press(await table(g, "surge"), "apply_button", K)
        return await g.cmd("adjust", hp="-3", san="-5")
    if kind == "ring":
        cache["post"] = await attack(g, "blast")
        return await pick(g, cache["post"])
    if kind == "npc":
        result = await opposed(g, "Brawl", 34, "45", 4, K, weapon="Club")
        cache["winner"] = await g.press(result, "~Fought back", K)
        return await g.press(cache["winner"], "damage_buttons.0", K)
    if kind == "shot":
        cache["roll"] = await augmented_shot(g)
        return cache["roll"]
    if kind in ("aid","medicine"):
        return await fatal(g, "First Aid" if kind == "aid" else "Medicine")
    if kind == "injury":
        cache["roll"] = await injury(g)
        return cache["roll"]
    if kind == "tough":
        g.talent("tough_guy")
        hit = await g.cmd("adjust", hp="-7")
        return await g.press(hit, "~Tough Guy (")
    if kind == "month":
        await g.keep("day")
        await patient(g, await g.check("Psychoanalysis", 80), "therapy_button", K)
        return await patient(g, await g.check("Psychoanalysis", 100), "psy_fumble_button", K)
    if kind in ("belief","reduce"):
        cache["loss"] = await loss(g)
        if kind == "belief":
            return await g.press(cache["loss"], "sanity_buttons.belief_button", K)
        return await g.press(cache["loss"], "reduce_button")
    if kind in ("day","rest","development"):
        if kind == "development":
            await g.cmd("adjust", san="-10")
        else:
            await g.cmd("adjust", san="-5")
            await g.check("INT", 40, extra=(3,))
        return await g.keep(kind)
    if kind in ("luck","set-luck"):
        if kind == "luck":
            cache["roll"] = await g.check("Spot Hidden", 61)
            return await g.press(cache["roll"], "luck_button")
        cache["roll"] = await attack(g, "shots")
        choices = await g.press(cache["roll"], "set_luck_button", E)
        return await g.press(choices, "select", E, 1)
    if kind == "effect":
        g.talent("scary")
        g.skill("Intimidate", 60)
        return await g.check("Intimidate", 45, difficulty=play.choice("hard"), declare="scary")
    raise ValueError(kind)


async def intervene(g, kind, change, cache):
    if change in ("hp","mp","san","luck"):
        actor = E if kind in ("month","set-luck") else P
        await g.cmd("adjust", who=actor, **{change:"+1" if change=="hp" and kind in
                                         ("zero","killing","auto-zero","aid","medicine","short-zero") else "-1"})
    elif change == "armour":
        await armour(g, cache["post"], 2)
    elif change == "leave":
        actor = E if kind in ("month","set-luck") else P
        await g.press(await g.cmd("campaign leave", who=actor), "confirm_button", actor)
    elif change == "end":
        await g.press(await g.keep("end"), "confirm_button", K)
    elif change == "revert":
        await g.revert()
    elif change == "winner":
        menu = await g.press(cache["winner"], "side_luck_buttons.0")
        await g.press(menu, "option_buttons.1")
    elif change == "spent":
        await buy(g, cache["roll"])
    elif change == "reduced":
        await g.press(await g.press(cache["loss"], "reduce_button"), "confirm_button")
    elif change == "belief":
        prompt = await g.press(cache["loss"], "sanity_buttons.belief_button", K)
        await g.press(prompt, 0, K)
    elif change == "new-period":
        await g.keep("day")
        if kind == "development":
            await g.keep("development")
    elif change == "miss":
        await g.check("Handgun", 89, extra=(8,), weapon=GUN)


# First choice is the one probed for stale state, repeat presses and authorisation.
questions = {
    "short-zero": (K, ("kill","ignore"), ("hp","mp")),
    "cost": (P, ("con_button",), ("mp","hp","spent")),
    "console": (K, ("confirm_button","cancel_button"), ("mp","hp","san","luck")),
    "constitution": (P, ("resist","take"), ("hp","armour")),
    "zero": (K, ("kill","ignore"), ("hp","revert")),
    "shortfall": (P, ("pay","stop_at_zero"), ("mp","hp","san","luck")),
    "bout": (K, ("over_button","still_button"), ("san","hp")),
    "table-bout": (K, ("still_button","over_button"), ("san",)),
    "ring": (K, (0,1,2), ("armour","hp")),
    "npc": (K, ("form","plain","invalid"), ("hp","winner")),
    "shot": (K, ("~Hit","~Miss"), ("miss","luck","spent")),
    "aid": (K, ("die","other"), ("hp","revert")),
    "medicine": (K, ("die","other"), ("hp","revert")),
    "injury": (K, ("~Apply",), ("hp","spent")),
    "tough": (P, ("confirm_button","cancel_button"), ("hp","luck","revert")),
    "month": (K, ("go","cancel"), ("san",)),
    "belief": (K, (0,), ("reduced","san","luck")),
    "reduce": (P, ("confirm_button","cancel_button"), ("belief","san","luck")),
    "day": (K, (0,), ("new-period","san")),
    "rest": (K, (0,), ("new-period","san")),
    "development": (K, ("~Ada",), ("new-period","san")),
    "luck": (P, ("option_buttons.0","option_buttons.1","option_buttons.2","cancel_button"), ("spent","luck")),
    "set-luck": (E, ("option_buttons.0","option_buttons.1","cancel_button"), ("luck",)),
    "effect": (K, ("pick_buttons.bonus_die","pick_buttons.easier"), ("luck",)),
    "killing": (K, ("kill","ignore"), ("hp","revert","armour")),
    "auto-zero": (K, ("kill","ignore"), ("hp","revert")),
}


async def waiting(g, kind, change, key):
    owner = questions[kind][0]
    cache = {}
    posts = await question(g, kind, cache)

    if change in ("expired","restart"):
        if change == "restart":
            # Recreate only the client and command tree. No view registrations survive.
            old = g.bot
            g.bot = await offline_bot(old.db_path)
            await old.close()
        await g.dead(posts, key, owner, change == "restart")
        if kind == "ring":
            reopened = await g.dead(cache["post"], "apply_button", K, True)
            if reopened.has("apply_button"):
                await apply(g, "blast", reopened, P, 2)
            elif reopened.has("select"):
                rings = await g.press(reopened, "select", K, g.iid[P])
                await g.press(rings, 2, K)
        if change == "restart":
            detail = await g.detail(owner, 1 if kind in ("ring","set-luck") else None)
            if kind in ("aid","medicine") and detail.has("fatal_button"):
                picker = await g.press(detail, "fatal_button", K)
                ask = await g.press(picker, "select", K, g.iid[P])
                if ask.has("die"):
                    await g.press(ask, "die", K)
            if kind == "month" and detail.has("psy_fumble_button"):
                ask = await patient(g, detail, "psy_fumble_button", K)
                if ask.has("go"):
                    await g.press(ask, "go", K, feed=(3,))
            if kind == "killing" and detail.has("apply_button"):
                ask = await apply(g, "blast", detail, P, 1)
                if ask.has("kill"):
                    await g.press(ask, "kill", K)
            if kind in ("constitution","auto-zero"):
                await g.detail(E, 1)
                if owner != K:
                    await g.detail(K, 1)
            if kind in ("day","rest","development"):
                renewed = await g.keep(kind)
                if renewed.has("~End insanity"):
                    await g.press(renewed, "~End insanity", K)
            if kind in ("shot","injury") and detail.has(key):
                await g.press(detail, key, owner)
            if kind == "npc" and detail.has("damage_buttons.0"):
                form = await g.press(detail, "damage_buttons.0", K)
                await g.submit(form, K, (4,), formula="1d6+1", impales=True, last_bonus=False)
            if kind == "cost" and detail.has("psychic_button"):
                await g.press(detail, "psychic_button", feed=(2,3))
            if kind == "luck" and detail.has("luck_button"):
                await buy(g, detail)
        return
    saved = None if kind == "npc" else posts.get(key)
    await intervene(g, kind, change, cache)
    actor = {"peer":T, "player":P, "assistant":A, "keeper":K}.get(change, owner)
    for attempt in range(2 if change=="twice" else 1):
        if kind == "npc":
            result = await g.submit(posts, actor, (4,), formula="??" if key=="invalid" else "d6+2",
                                    impales=key=="form", last_bonus=False)
        else:
            result = await g.click(saved, key, actor, feed=(2,3,2,2))
        if kind == "effect" and change != "twice" and result.has("roll_with_button"):
            action = {"decline":"roll_without_button","cancel":"cancel_button"}.get(change, "roll_with_button")
            await g.press(result, action, feed=(5,4,2))
        if kind == "belief" and change=="answer":
            await g.press(cache["loss"], "reduce_button")

# C. Record the next decision as well as the initial verdict.
async def skill_roll(g, n, action="observe", option=0):
    roll = await g.check("Brawl", n, weapon="unarmed") if action=="ignore" else await g.check("Spot Hidden", n)
    if action == "luck":
        await buy(g, roll, option)
    elif action == "push":
        await push(g, roll, option)
    elif action == "ignore":
        await g.press(await g.press(roll, "fumble_button"), "confirm_button")
    elif action == "tick-luck":
        button = roll.get("tick_button")
        await g.click(button, "tick_button", P)
        await buy(g, roll)
        await g.click(button, "tick_button", P)
    elif roll.has("tick_button"):
        await g.press(roll, "tick_button")
    await g.detail()


async def augmented(g, mythos, n, action):
    g.talent("insane_skill_augmentation")
    g.skill("Cthulhu Mythos", mythos)
    post = await g.check("Spot Hidden", n, declare=AUG)
    if action == "push":
        await push(g, post, 8)
    elif action == "luck":
        await buy(g, post)
    await g.detail()


async def combined(g, reverse, action, need):
    g.talent("keen_vision")
    first, second = ("Spot Hidden","Psychology")[::(-1 if reverse else 1)]
    n = {"tick":25,"push":84,"luck":75,"partial":45}[action]
    post = await g.check(first, n, extra=(8 if action=="push" else 1,), also=second, need=play.choice(need))
    if action == "push":
        if post.has("push_button"):
            await push(g, post, 21)
    elif action == "luck" and post.has("luck_button"):
        await buy(g, post)
    elif post.has("tick_button"):
        await g.press(post, "tick_button")
    await g.detail()


async def contest(g, n, opponent):
    # Same level with different targets, including the two endpoints.
    await opposed(g, "Spot Hidden", n, opponent, n)
    await g.detail(number=1)
    await g.detail(E, 2)


async def reverse_winner(g, tie):
    if tie:
        won = await opposed(g, "Brawl", 4, "Brawl", 5, weapon="Kitchen knife")
        now = await g.press(won, "luck_button", E)
        if now.has("damage_buttons.0"):
            await g.press(now, "damage_buttons.0", E, feed=(2,2))
    else:
        result = await opposed(g, "Spot Hidden", 41, "Spot Hidden", 21)
        menu = await g.press(result, "side_luck_buttons.0")
        await g.press(menu, "option_buttons.1")
    await g.detail(number=1)
    await g.detail(E, 2)


async def owed(g, kind, difficulty, n):
    if kind == "int":
        post = await g.cmd("adjust", san="-5")
    elif kind == "conscious":
        post = await g.cmd("adjust", hp="-6" if g.standard else "-12")
    else:
        post = await initial(g, "dying")
    await g.check("INT" if kind=="int" else "CON", n, extra=(4,), difficulty=play.choice(difficulty))
    key = "buttons.int_button" if kind=="int" else "con_button"
    if post.has(key):
        await g.press(post, key, feed=(1,2,3))
    await g.detail()


async def therapy(g, mode):
    await g.cmd("adjust", who=E, san="-5")
    await g.check("INT", 30, E, (7,))
    if mode == "luck":
        roll = await g.check("Psychoanalysis", 65)
        await patient(g, roll, "therapy_button", K)
        await g.keep("day")
        saved = await buy(g, roll)
        await g.press(saved, "treat_button", feed=(2,))
    else:
        roll = await g.check("Psychoanalysis", 20 if mode=="treat" else 100)
        await patient(g, roll, "treat_button" if mode=="treat" else "psy_fumble_button", P if mode=="treat" else K)
    await g.detail()


async def healing(g, skill, later, natural):
    await g.cmd("adjust", hp="-5")
    if later:
        await g.keep("day")
    result = await heal(g, skill, natural)
    if result.has("go"):
        await g.press(result, "go", E, feed=(2,))
    await g.detail(E)


async def run_talent(g, dodge, ending):
    if dodge:
        skill, talent, kw = "Dodge", "insanely_hard_to_hit", {}
    else:
        skill, talent, kw = "Handgun", "insane_accuracy", {"weapon":GUN}
    g.talent(talent)
    first = await g.check(skill, 11, extra=(1,), declare=talent, **kw)
    await g.check(skill, 31, extra=(2,), **kw)
    if ending == "day":
        await g.keep("day")
    elif ending == "miss":
        await g.check(skill, 89, extra=(9,), **kw)
    elif ending == "end":
        await g.press(first, "~End of fight")
    else:
        g.talent("insane_skill_augmentation")
        g.skill("Cthulhu Mythos", 40)
        partial = await g.check(skill, 33, extra=(3,), declare=AUG, **kw)
        key = ("~Dodge succeeds" if dodge else "~Hit") if ending=="hit" else ("~Dodge fails" if dodge else "~Miss")
        await g.press(partial, key, K)
    await g.check(skill, 51, extra=(2,), **kw)
    await g.detail()


async def extreme(g, weapon, back):
    if back:
        result = await opposed(g, "Brawl", 5, "45", 31, K, weapon=weapon)
        post = await g.press(result, "~The other side attacked", K)
    else:
        post = await g.check("Brawl", 5, weapon=weapon)
    await g.press(post, "damage_buttons.0", feed=(2,3))
    await g.detail(number=1)

async def clairvoyance(g, order, n):
    g.db.execute("INSERT INTO investigator_talents(investigator_id,talent_key,kind,source,note) "
                 "VALUES (?, 'psychic_power','pulp','award','clairvoyance')", (g.iid[P],))
    g.db.commit()
    g.skill("Clairvoyance", 50)
    first = await g.check("Clairvoyance", 80)
    if order == "before":
        await g.press(first, "psychic_button", feed=(2,))
    second = await push(g, first, n)
    if order == "after":
        await g.press(first, "psychic_button", feed=(2,))
    second.views = [(v, m) for v, m in second.views if getattr(v, "roll_id", None) == 2]
    await g.press(second, "psychic_button")
    await g.detail(number=1)
    await g.detail(number=2)


async def skill_pair(g, first, second):
    await g.cmd("adjust", hp="-9")
    await heal(g, first)
    attempt = await heal(g, second)
    if attempt.has("go"):
        await g.press(attempt, "go", E, feed=(2,))
    await g.keep("day")
    later = await heal(g, second)
    if later.has("go"):
        await g.press(later, "go", E, feed=(2,))


def bare_id(custom):
    return wire.bare(custom) if wire else custom


def sheet_tab(item):
    return bare_id(getattr(item, "custom_id", "") or "").startswith("screen:jtab:")


async def dispatch_dead(bot, interaction):
    if wire:
        bot.dispatch("interaction", interaction)
        await asyncio.gather(*dead_buttons._TASKS, *recovery._TASKS)
    elif dead_buttons.answered(bot, interaction) is False:
        await dead_buttons.reply(bot, interaction)


async def offline_bot(uri):
    if host:
        return host.client
    bot = GameBot(db_path=uri)
    if wire:
        with closing(connect(uri)) as db:
            wire.active = read_generation(db)
    for cog in (CampaignCog, KeeperCog, PulpCog):
        await bot.add_cog(cog(bot, uri))
    register_commands(bot)
    return bot


async def run():
    global instant, restart_case
    counts = Counter()
    started = time.perf_counter()
    names = set()
    baselines = {}
    with output.open("w", encoding="utf-8", newline="\n") as out, patch.object(sqlite3, "connect", timed_db):
        for name, desc, scenario, args, std, zh in cases:
            restart_case = name.startswith("R.")
            if name in names:
                raise ValueError(name)
            names.add(name)
            counts[name[0]] += 1
            instant = epoch

            def write(row):
                counts["states" if row["step"]=="state" else "steps"] += 1
                out.write(encode(clean(dict(scenario=name, **row))) + "\n")

            with prepared_db(seed, in_memory=True) as (uri, fixtures):
                db = connect(uri)
                sheets = name[0] in "DEFGR"
                cls = SheetGame if sheets else Game
                g = cls(await offline_bot(uri), db, fixtures, std, zh, write)

                def read_state():
                    ids = set(g.iid.values())
                    if sheets:
                        ids.update(row[0] for row in db.execute(
                            "SELECT investigator_id FROM investigators WHERE owner_user_id=?", (str(g.uid(P)),)))
                    return snapshot(db, ids, g.cid, sheets=sheets)

                game_dice.set_rng(SeqRandom([]))
                # prepared_db copies the same immutable seed image for every case.
                scope = (sheets, std, zh)
                if scope not in baselines:
                    baselines[scope] = read_state()
                before = baselines[scope]
                try:
                    if sheets:
                        await g.characters()
                    if name.startswith(("D.", "R.panels.draft.")):
                        # These modules construct fresh generators instead of using the dice singleton.
                        from cocbot.mechanics import generation
                        from cocbot.characters import age
                        pulp_creation_views = bot_module("pulp_creation_views")
                        rng = SimpleNamespace(Random=game_dice.current_rng)
                        with patch.object(generation, "random", rng), patch.object(age, "random", rng), \
                                patch.object(pulp_creation_views, "make_rng", game_dice.current_rng):
                            await scenario(g, *args)
                    else:
                        await scenario(g, *args)
                except Exception as exc:
                    missing = isinstance(exc, Missing)
                    counts["missing" if missing else "exceptions"] += 1
                    if not g.n or "exception" not in g.line:
                        g.n += 1
                        write(dict(step=g.n, action="unavailable" if missing else "exception", messages=[],
                                   **({"reason":str(exc)} if missing else
                                      {"exception":dict(type=type(exc).__name__, message=str(exc))})))
                    print(name, g.n, type(exc).__name__, str(exc))
                finally:
                    write(dict(step="state", description=desc, language=g.lang, ruleset="7e" if std else "pulp",
                               rows=delta(before, read_state())))
                    db.close()
                    g.live.clear()
                    await g.bot.close()
    print(len(names), dict(counts), f"{time.perf_counter()-started:.2f} s")


cases = []


def case(name, desc, scenario, *args, std=False, zh=False):
    cases.append((name, desc, scenario, args, std, zh))


states = ("full","above","below","one","zero","dying","dead")
defences = ("none","pass","fail","take","early","late")
for route in ("single","shots","auto","sweep","blast","npc","npc-attack"):
    for protection in (0,2):
        for defence in defences:
            case(f"A.post.{route}.armour{protection}.{defence}",
                 f"Apply {route} with armour {protection}, defence {defence}. Revert and apply again when unprotected by talent.",
                 combat,route,protection,defence,"full",defence=="none")
    for std, label in enumerate(("pulp","7e")):
        for j, state in enumerate(states):
            if not std and j==0:
                continue
            case(f"A.post.{route}.{label}.{state}",
                 f"Apply {route} at {state} with armour {2*(j%2)}.",combat,route,2*(j%2),"",state,std=std)
    if route in ("single","sweep","blast"):
        case(f"A.post.{route}.zh", f"Chinese {route} with armour and resistance.",combat,route,2,"pass",zh=True)
for std, label in enumerate(("pulp","7e")):
    cap = 12 if std else 24
    for n in (cap//2-1,cap//2,cap,cap+1):
        for protection in (0,2):
            case(f"A.threshold.{label}.{n}.{protection}", f"Apply {n} rolled damage with armour {protection}.",
                 combat,"heavy",protection,"","full",False,n,std=std)
    for route in ("adjust","mixed","open","quiet","console","pay","both","stop","wound"):
        if std and route=="wound":
            continue
        for j,state in enumerate(states):
            n = (cap//2-1,cap//2,cap,cap+1)[j%4]
            case(f"A.typed.{route}.{label}.{state}",f"{route} for {n} at {state}." + (" Revert and retry." if not j and route!="stop" else ""),
                 direct,route,n,state,"",not j and route!="stop",std=std)
        if route!="stop":
            for n in (cap//2,cap,cap+1):
                case(f"A.typed.{route}.{label}.full-{n}",f"{route} for {n} at full HP.",direct,route,n,std=std)
        if not std and route!="stop":
            for defence in defences[1:]:
                case(f"A.typed.{route}.{defence}",f"{route} for 7 with {defence} defence.",direct,route,7,"full",defence)
    for n in (80,100):
        case(f"A.dying.{label}.{n}", f"Dying CON fails on {n}.",failing,False,n,std=std)
        if std:
            case(f"A.hourly.{n}", f"First Aid stabilises the patient, hourly CON fails on {n}.",failing,True,n,std=True)
for what in ("casting","battered","injury"):
    for state in states:
        case(f"A.effect.{what}.{state}",f"Apply {what} at {state}." + (" Revert and retry." if state=="full" else ""),
             effect,what,state,"",state=="full")
    for defence in defences[1:]:
        case(f"A.effect.{what}.{defence}",f"Apply {what} with {defence} defence.",effect,what,"full",defence)
case("A.effect.onset","Battered after another hit since insanity began.",effect,"onset","above")
case("A.effect.7e","Apply the standard bout summary to a standard investigator.",effect,"battered","above",std=True)
for mode in ("pass","fail","push","luck"):
    case(f"A.psychic.{mode}",f"Pay Divination from MP and HP, cost CON {mode}.",psychic,mode)
for route in ("adjust","console","mixed","wound","pay"):
    case(f"A.typed.{route}.zh",f"Chinese {route} for 12.",direct,route,12,zh=True)
for state in states[1:]:
    case(f"A.psychic.hp-{state}", f"Pay the cost from {state} HP.", psychic,"pass",state)
for amount in (3,7,17,29):
    case(f"A.soak.{amount}", f"Enter {amount} damage on the paid Tough Guy receipt.",soak,amount)
for answer in ("kill","ignore"):
    case(f"A.personal.{answer}", f"Leave at 0 HP, {answer} on the personal sheet, then undo.", personal,answer,std=True)

for kind, (owner,keys,changes) in questions.items():
    std = kind in ("month","aid","medicine","auto-zero","zero","killing","short-zero")
    for idx, key in enumerate(keys):
        case(f"B.{kind}.answer-{idx+1}", f"Answer {kind} with {key}.", waiting,kind,"answer",key,std=std)
    more = ("decline","cancel") if kind=="effect" else ()
    for change in ("twice","peer","player" if owner==K else "keeper","assistant","leave","end",
                   "restart","expired",*changes,*more):
        case(f"B.{kind}.{change}", f"Open {kind} then probe {change} with {keys[0]}.",
             waiting,kind,change,keys[0],std=std)
for kind in ("shortfall","day","ring","luck","zero","bout","aid","effect"):
    case(f"B.{kind}.zh",f"Chinese {kind} prompt and a repeated answer.",waiting,kind,"twice",questions[kind][1][0],
         std=kind in ("zero","aid"),zh=True)
levels = {"fumble":100,"fail":80,"regular":41,"hard":20,"extreme":5,"critical":1}
for std, label in enumerate(("pulp","7e")):
    for level, n in levels.items():
        case(f"C.skill.{label}.{level}",f"Spot Hidden at {level}, tick if offered, then inspect the roll.",skill_roll,n,std=std)
        for opponent in ("CON","Spot Hidden","DEX"):
            case(f"C.opposed.{label}.{level}.{opponent.replace(' ','-')}",
                 f"{level} against the same number on {opponent}, inspect both sides.",contest,n,opponent,std=std)
    for n, targets in ((61,("regular","hard","extreme")),(41,("hard","extreme")),(20,("extreme",))):
        for ix, goal in enumerate(targets):
            case(f"C.luck.{label}.{n}.{goal}", f"Buy {goal} from {n} and reopen the roll.",skill_roll,n,"luck",ix,std=std)
    for n in (15,81,100):
        case(f"C.push.{label}.{n}",f"Push a failed skill to {n} and inspect it.",skill_roll,80,"push",n,std=std)
    case(f"C.tick.{label}", "Tick a success, spend Luck, retry the old tick.",skill_roll,41,"tick-luck",std=std)
    for kind in ("dying","conscious","int"):
        for diff in ("regular","hard","extreme"):
            for n in (42,90):
                case(f"C.owed.{label}.{kind}.{diff}.{n}",f"Type {diff} for the waiting {kind} roll at {n}, retry original offer.",
                     owed,kind,diff,n,std=std)
    for skill in ("First Aid","Medicine"):
        for when in ("same","later"):
            for n in (5,30):
                case(f"C.heal.{label}.{skill.replace(' ','-')}.{when}.{n}",
                     f"Use {skill} at {n} on the {when} day.",healing,skill,when=="later",n,std=std)
    for weapon in ("Kitchen knife","Club"):
        for back in (False,True):
            case(f"C.extreme.{label}.{weapon.split()[0]}.{'defend' if back else 'attack'}",
                 f"Extreme {weapon} damage while {'fighting back' if back else 'attacking'}.",extreme,weapon,back,std=std)
    for mode in (("treat",) if not std else ("treat","luck","fumble")):
        case(f"C.therapy.{label}.{mode}",f"Psychoanalysis on temporary insanity, {mode}.",therapy,mode,std=std)
case("C.fumble.ignore","Spend Pulp Luck to ignore a fumble.",skill_roll,100,"ignore")
for mythos in (10,40):
    for n in (5,11,24,48,80):
        for action in ["read"] + (["luck"] if n==48 else []) + (["push"] if n==80 else []):
            case(f"C.augment.{mythos}.{n}.{action}",f"Augment Spot Hidden at {n}, Mythos {mythos}, {action}.",
                 augmented,mythos,n,action)
for first in (True,False):
    for need in ("both","either"):
        for action in ("tick","push","luck","partial"):
            case(f"C.combined.{int(first)}.{need}.{action}",
                 f"Keen Vision {'second' if first else 'first'}, require {need}, try {action}.",combined,first,action,need)
for tie in (True,False):
    case("C.winner."+("tie" if tie else "loss"),"Change an opposed result by spending Luck.",reverse_winner,tie)
    for end in ("hit","miss","day","end","ruled-miss"):
        case(f"C.run.{'dodge' if tie else 'shot'}.{end}",
             f"Start {'Insanely hard to hit' if tie else 'Insane accuracy'}, then {end} and roll again.",run_talent,tie,end)
for mode in ("power-first","power-pending"):
    case(f"C.psychic.{mode}",f"Push Divination with the cost {'pending' if mode.endswith('pending') else 'still unopened'}.",
         psychic,mode)
for n in (100,61,25,5,1):
    case(f"C.skill.zh.{n}",f"Chinese skill verdict and roll detail at {n}.",skill_roll,n,zh=True)
case("C.luck.zh","Buy Hard in Chinese.",skill_roll,61,"luck",1,zh=True)
case("C.push.zh","Chinese push to a fumble.",skill_roll,80,"push",100,zh=True)
case("C.owed.zh","Chinese INT after loss.",owed,"int","hard",42,zh=True)
for order in ("before","after"):
    for n in (15,85):
        case(f"C.psychic.{order}.{n}",f"Pay the base cost {order} pushing Clairvoyance to {n}, then pay the extra cost.",
             clairvoyance,order,n)
for std, label in enumerate(("pulp","7e")):
    for first, second in (("First Aid","Medicine"),("Medicine","First Aid"),("First Aid","First Aid"),("Medicine","Medicine")):
        case(f"C.pair.{label}.{first.split()[0]}.{second.split()[0]}",f"Try {first} then {second} now and again tomorrow.",
             skill_pair,first,second,std=std)


# D–G use the same clock, handlers, messages and database, with the character cog installed.
class SheetGame(Game):
    async def characters(self):
        if host:
            return
        await self.bot.add_cog(CharacterCog(self.bot, self.bot.db_path))
        # The fake guild's other channels also deliver locally.
        def channel(cid):
            async def send(*args, **kw):
                return Message(self).record("channel", args, kw)
            return SimpleNamespace(id=cid, send=send)
        self.bot.get_channel = channel

    async def restart(self, old=None, key="form", who=P):
        if host:
            uri = await host.restart(self)
        else:
            uri = self.bot.db_path
            await self.bot.close()
        if restart_case:
            # Scripts retain the dead messages for clicks. The new client must not
            # find their old views through the process-wide weak dictionaries.
            combat_views, wound_followups, roll_views, sanity_day_views = map(
                bot_module, ("combat_views", "wound_followups", "roll_views", "sanity_day_views"))
            self.live.clear()
            for module, name in ((combat_views, "damage_posts"), (wound_followups, "wound_posts"),
                                 (roll_views, "public_rolls"), (sanity_day_views, "int_posts")):
                registry = getattr(module, bot_attribute(module, name), None)
                if registry is not None:  # older trees kept the roll addresses in memory
                    registry.clear()
        self.bot = await offline_bot(uri)
        await self.characters()
        if old is not None:
            return await self.dead(old, key, who, True, fresh=True)
        async def ready(i):
            await self.bot.on_ready()
        return await self.act("bot", "restart", ready)

    async def press(self, posts, key, who=P, value=None, feed=()):
        button = posts.get(key)
        item = button[2]
        if getattr(item, "disabled", False):
            raise Missing(f"control {key} disabled")
        if hasattr(item, "options"):
            chosen = value if isinstance(value, tuple) else (value,)
            if not item.min_values <= len(chosen) <= item.max_values or not set(map(str, chosen)) <= {
                    o.value for o in item.options}:
                raise Missing(f"{key} option {value} unavailable")
        return await self.click(button, key, who, value, feed)

    async def option(self, posts, key, index=0, who=P):
        options = posts.get(key)[2].options
        if len(options) <= index:
            raise Missing(f"{key} option {index} unavailable")
        return await self.press(posts, key, who, options[index].value)

    async def form(self, posts, key, **values):
        return await self.submit(await self.press(posts, key), **values)

    async def edit(self, name=None):
        return await self.cmd("character edit", name or self.name[P])

    async def pages(self, name=None, public=False):
        post = await self.cmd("character view", name or self.name[P], public)
        for index in (1, 2, 0):
            post = await self.press(post, index)

    async def leave(self):
        await self.press(await self.cmd("campaign leave"), "confirm_button")


def screen(posts):
    if not posts.views:
        raise Missing("screen unavailable")
    return posts.views[-1][0]


# Cross-version setup also drives the release with direct editor buttons.
PHONE = (source / "apps/discord_bot/creation/characteristic_views.py").is_file()


async def characteristics(g, editor, who=P):
    if not PHONE:
        return editor
    return await g.press(editor, "characteristics_button", who)


async def edit_form(g, editor, key, who=P):
    if PHONE and key in ("chars1", "chars2"):
        return await g.press(await characteristics(g, editor, who), "edit_select", who, key)
    return await g.press(editor, key + "_button", who)


async def fill_box(g, page, key, **fields):
    if not PHONE:
        return await g.form(page, key + "_button", **fields)
    return await g.submit(await g.press(page, "edit_select", value=key), **fields)


async def previous_story(g, editor):
    page = await g.press(editor, "story_button")
    page = await g.form(page, 3, description="Tall", ideology="Evidence", people="Aunt June")
    page = await g.form(page, 4, locations="Dock", possessions="Compass", traits="Patient")
    page = await g.form(page, 5, injuries="Scar", phobias="Spiders")
    page = await g.form(page, 6, tomes="Atlas", encounters="Lights")
    page = await g.press(page, "key_select", value="people")
    page = await g.press(page, 2)
    page = await g.form(page, 3, text_input="Once a sailor.")
    gear = await g.press(page, 4)
    gear = await g.form(gear, 0, **{"#0": "Rope, lamp and chalk"})
    page = await g.press(gear, 4)  # selected or not, the list now has a menu, Add, Edit, Remove, Back
    page = await g.form(page, 5, pronouns_input="they", portrait_input="https://example.org/portrait.png")
    page = await g.form(page, 6, cash_input="$17", assets_input="Boat")
    return await g.press(page, 7)


async def story(g, editor):
    if not PHONE:
        return await previous_story(g, editor)
    page = await g.press(editor, "story_button")
    for key, text in dict(description="Tall", ideology="Evidence", people="Aunt June", locations="Dock",
                          possessions="Compass", traits="Patient", injuries="Scar", phobias="Spiders",
                          tomes="Atlas", encounters="Lights").items():
        page = await fill_box(g, page, "backstory:" + key, **{key: text})
    page = await g.press(page, "key_select", value="people")
    page = await fill_box(g, page, "story", text_input="Once a sailor.")
    page = await g.press(page, 2)
    gear = await g.press(page, "edit_select", value="gear")
    gear = await g.form(gear, 0, **{"#0": "Rope, lamp and chalk"})
    page = await g.press(gear, 4)
    page = await fill_box(g, page, "look", pronouns_input="they", portrait_input="https://example.org/portrait.png")
    page = await fill_box(g, page, "money", cash_input="$17", assets_input="Boat")
    return await g.press(page, "edit_select", value="weapons")


async def weapon(g, page):
    add = int(hasattr(screen(page).children[0], "options"))
    return await g.form(page, add, **{"#0": "Pocket pistol", "#1": "Handgun",
                                     "#2": "1D8", "#3": "10", "#4": "1;2;96;yes;6"})


def variants(family, suffix, desc, fn, *args, langs=(False, True), rules=(False, True)):
    for std in rules:
        for zh in langs:
            case(f"{family}.{'7e' if std else 'pulp'}.{suffix}.{'zh' if zh else 'en'}", desc, fn,
                 *args, std=std, zh=zh)


# Forms shared by D and E. Probe the server's numeric boundaries.
async def limits(g, draft_sheet, key, fields):
    if draft_sheet:
        page = await g.submit(await new_sheet(g, "free"), **BIO)
        if not g.standard:
            page = await g.press(page, "step_menu", value="sheet")
    else:
        await place(g, "free")
        page = await g.edit()
    if key == "age":
        await g.form(page, "bio_button", **fields)
    elif key in ("point_buy","quick_fire"):
        if not g.standard:
            arch = await g.press(await g.press(page, "archetype_button"), "arch_select", value="beefcake")
            page = await g.press(await g.press(arch, "core_buttons.0"), "step_menu", value="sheet")
        preview = await g.form(await characteristics(g, page), key+"_button", **fields)
        if not preview.get("save_button")[2].disabled:
            await g.press(preview, "save_button")
        else:
            retry = await g.form(preview, 1, box=BUY if key=="point_buy" else QUICK[g.standard])
            await g.press(retry, "save_button")
    else:
        await g.submit(await edit_form(g, page, key), **fields)
    await g.cmd("character view", HERO if draft_sheet else g.name[P])


def boundary_cases(draft_sheet, std):
    def edge(key, label, **fields):
        variants("D" if draft_sheet else "E", f"edge.{key}.{label}", f"Submit {key} at {label}.",
                 limits, draft_sheet, key, fields, langs=(False,), rules=(std,))

    top = 99 if draft_sheet else 200
    for n in (-1,0,top,top+1):
        edge("chars1", n, SIZ=str(n), CON="55")
        edge("chars2", n, POW=str(n), INT="60")
    for n in (-1,0,200,201):
        edge("skill", n, skill_input="Navigate", value_input=str(n))
    if not draft_sheet:
        for field, maximum in (("hp",12 if std else 24),("mp",9),("san",99),("luck",99)):
            for n in (maximum,maximum+1):
                edge("resources", f"{field}{n}", **{field+"_input":str(n)})
        return
    for n in ((0,1,150,151) if std else (14,15,90,91)):
        edge("age", n, age_input=str(n))
    for n in (-1,0,99,100):
        edge("chars2", f"luck{n}", LUCK=str(n))
    if std:
        for n in (14,15,90,91):
            edge("point_buy", n, box=f"{n} 45 55 45 40 60 45 65")
        edge("point_buy", 461, box="61 55 65 50 40 70 50 70")
    edge("quick_fire", "off-by-one", box=QUICK[std].replace("80","81"))


# D. Keep the same player through the wizard. Always name the new sheet on reopen.
HERO = "Morgan"
BIO = dict(name_input=HERO, age_input="30", residence_input="Boston", birthplace_input="Leeds")
ROLLS = (4,4,4,3,4,4,3,4,5,5,4,3,3,4,4,4,3,4,4,4,4,3,4,4,4)
QUICK = ("90 60 60 50 40 80 50 70", "50 60 60 50 40 80 50 70")
BUY = "60 55 65 50 40 70 50 70"


async def campaign_options(g, *, campaign=None, ruleset=None, **changes):
    """Follow the same private Console route in the old replay and the proof harness."""
    def button(en, zh):
        return "=" + (zh if g.lang == "zh" else en)

    panel = await g.keep("panel", campaign=campaign)
    page = await g.press(panel, button("Rules", "规则"), K)
    if ruleset:
        page = await g.press(page, 0, K, ruleset)
    # Allowing a mixed table exposes the age switch in a Pulp campaign.
    for _ in range(2):
        menu = page.get(1)[2]
        flags = {o.value[2:]: o for o in menu.options}
        selected = tuple(o.value for k, o in flags.items() if changes.get(k, o.default))
        if selected == tuple(o.value for o in menu.options if o.default):
            break
        page = await g.press(page, 1, K, selected)
    numbers = [f"{k}: {v}" for k, v in changes.items() if k not in flags]
    if numbers:
        form = await g.press(page, button("Numbers…", "数值…"), K)
        page = await g.submit(form, who=K, raw="\n".join(numbers))
    save, confirm = button("Save", "保存"), button("Confirm", "确认")
    if not page.get(save)[2].disabled:
        page = await g.press(page, save, K)
        if page.has(confirm):
            page = await g.press(page, confirm, K)
    return page


async def new_sheet(g, where):
    rules = "coc7e" if g.standard else "pulp"
    if where == "free":
        g.ch = rs.LOUNGE
        return await g.cmd("character create", play.choice(rules), "none")
    await campaign_options(g, allow_other_ruleset=False, skill_cap=80 if where=="cap" else 0)
    return await g.cmd("character create", play.choice("pulp" if g.standard else "coc7e"))


def ticked(posts, key, *labels):
    """The values of a menu's options shown with these labels, one each in the order asked: what a value holds is
    the screen's own business. A label the menu lacks, or shows twice, stops the case."""
    options = posts.get(key)[2].options
    found = [[o.value for o in options if o.label == label] for label in labels]
    if any(len(values) != 1 for values in found):
        raise Missing(f"{key} labels {labels} not each on the menu once")
    return tuple(values[0] for values in found)


async def numbers(g, page, method, archetype="beefcake"):
    if not g.standard:
        arch = await g.press(page, "arch_select", value=archetype)
        page = await g.press(arch, "core_buttons.0")
        page = await g.press(page, "step_menu" if PHONE else "pulp_nav", value="sheet")
    page = await characteristics(g, page)
    if method == "manual":
        page = await fill_box(g, page, "chars1", STR="60" if g.standard else "85", CON="55",
                            SIZ="65", DEX="70", APP="50")
        page = await fill_box(g, page, "chars2", INT="80", POW="45", EDU="75", LUCK="50")
    elif method == "roll":
        page = await g.press(page, "roll_button", feed=ROLLS)
        arrange = await g.press(page, "arrange_button")
        swap = await g.press(arrange, "pick", value=("DEX","APP" if g.standard else "CON"))
        page = await g.press(swap, "save_button")
    else:
        preview = await g.form(page, method+"_button", box=BUY if method=="point_buy" else QUICK[g.standard])
        page = await g.press(preview, "save_button")
        page = await fill_box(g, page, "chars2", LUCK="55")
    if PHONE:
        page = await g.press(page, "step_menu", value="sheet")
    if not g.standard:
        talents = await g.press(page, "talents_button")
        pick = await g.press(talents, 0, value=ticked(talents, 0, "Keen Vision", "Quick Healer"))
        if pick.has("take_button"):
            await g.press(pick, "take_button")
        page = await g.edit(HERO)
    return page


async def occupation(g, page, name="Accountant"):
    page = await g.press(page, "creation_button")
    if page.has("age_buttons.ag_btn_apply"):
        page = await g.press(page, "age_buttons.ag_btn_apply", feed=(10,))
        page = await g.press(page, "age_buttons.ag_btn_next")
    results = await g.form(page, "search_button", query_input=name)
    card = results if results.has("take_button") else await g.option(results, "sel")
    return await g.press(card, "take_button")


def first_skill(form, points):
    return form.form()[0].box.default.split(":")[0] + f": {points}"


async def allocate(g, page, pool, values):
    text = "\n".join(f"{skill}: {n}" for skill, n in values.items())
    preview = await g.form(page, "box_buttons."+pool, box=text)
    return await g.press(preview, "save_button")


async def accountant(g, page):
    page = await occupation(g, page)
    page = await g.press(page, "picker_buttons.0")
    page = await g.press(page, "category_select", value="social")
    return await g.press(page, "skill_select", value=("charm","fast_talk"))


async def wizard(g, where, method, finish):
    page = await g.submit(await new_sheet(g, where), **BIO)
    page = await numbers(g, page, method)
    if finish == "basic":
        page = await g.form(page, "skill_button", skill_input="Listen", value_input="65")
        await g.press(await g.press(page, "finish_button"), 0)
        await g.pages(HERO)
        return
    page = await accountant(g, page)
    names = ("Accounting","Law","Library Use","Listen","Persuade","Spot Hidden","Charm","Fast Talk","Credit Rating")
    hobbies = ("Navigate","Occult","Stealth","Track","First Aid")
    if method == "quick_fire":
        if page.has("switch_button"):
            page = await g.press(page, "switch_button")
        values = (70,60,60,50,50,50,40,40,40) if g.standard else (80,70,70,60,60,50,50,50,40)
        page = await allocate(g, page, "quick", dict(zip(names, values)))
        interest = dict.fromkeys(hobbies[:4 if g.standard else 5], 20)
    else:
        form = await g.press(page, "edit_select", value="credit_rating")
        page = await g.submit(form, occ_input="40", int_input="0")
        if page.has("save_button"):
            page = await g.press(page, "save_button")
        values = (40,40,30,30,30,30,30,30) if method=="manual" else (30,25,20,15,15,20,20,10)
        page = await allocate(g, page, "occupation", dict(zip(names, values)))
        interest = dict.fromkeys(hobbies[:4], 40 if method=="manual" else 20)
    page = await allocate(g, page, "interest", interest)
    if not g.standard:
        page = await allocate(g, page, "archetype", {"Climb":40,"Swim":30,"Throw":30})
    await weapon(g, await story(g, await g.edit(HERO)))
    review = await g.press(await g.edit(HERO), "finish_button")
    done = await g.press(review, "finish_btn")
    if done.has("finish_btn"):
        await g.press(done, "finish_btn")
    await g.pages(HERO)


for method in ("manual","roll","quick_fire","point_buy"):
    for where in ("free","cap","open"):
        for finish in ("review","basic"):
            variants("D", f"{where}.{method}.{finish}", f"Create by {method} ({where}), finish via {finish}.",
                     wizard, where, method, finish, rules=(True,) if method=="point_buy" else (False,True))


def emoji(page, symbol):
    for j, child in enumerate(screen(page).children):
        if str(getattr(child, "emoji", None)) == symbol:
            return j
    raise Missing(f"{symbol} unavailable")


async def draft(g, mode, stop_before_pick=False):
    form = await new_sheet(g, "free")
    page = await g.submit(form, **BIO)
    if mode in ("duplicate", "twice"):
        await g.submit(form if mode=="twice" else await new_sheet(g, "free"), **BIO)
        await g.cmd("character list")
        return
    if mode == "rules":
        editor = await g.edit(HERO)
        switch = await g.press(editor, "rules_button") if g.standard else await g.press(
            await g.press(editor, "pulp_options_button"), "switch_button")
        await g.press(switch, "confirm_button")
        await g.edit(HERO)
        return
    if mode == "campaign":
        picker = await g.press(await g.edit(HERO), "campaign_button")
        await g.press(picker, "campaign_select", value=g.cid)
        await g.edit(HERO)
        return
    if mode == "random":
        chosen = await g.press(await g.press(page, "arch_select", value="beefcake"), "core_buttons.0")
        rolled = await g.press(chosen, "roll_button", feed=ROLLS)
        talents = rolled if rolled.has("random_button") else await g.press(await g.edit(HERO), "talents_button")
        await g.press(talents, "random_button", feed=(1,1,2,2))
        return
    page = await numbers(g, page, "manual")
    if mode == "stale":
        old = await edit_form(g, page, "chars1")
        await g.submit(await edit_form(g, await g.edit(HERO), "chars1"), CON="65")
        await g.submit(old, CON="20")
        await g.edit(HERO)
    elif mode in ("resume","restart","double-points","old-points"):
        points = await accountant(g, page)
        preview = await g.form(points, "box_buttons.occupation", box="Credit Rating: 35")
        if mode == "old-points":
            other = await g.cmd("character allocate", "Credit Rating", 45, investigator=HERO)
            await g.press(other, "save_button")
        await g.press(preview, "save_button")
        if mode == "double-points":
            await g.press(preview, "save_button")
        if mode == "restart":
            await g.restart(points, "all_button")
        await g.press(await g.edit(HERO), "creation_button")
        await g.edit(HERO)
    elif mode == "age":
        age = await g.press(page, "creation_button")
        age = await g.form(age, "age_buttons.ag_btn_age", age_input="45")
        split = await g.form(age, "age_buttons.ag_btn_split", STR="2", CON="2", DEX="1")
        await g.press(split, "age_buttons.ag_btn_save", feed=(99,3,10))
        ask = await g.form(await g.edit(HERO), "bio_button", age_input="25")
        await g.press(ask, 0)
    elif mode == "talent":
        talents = await g.press(page, "talents_button")
        cleared = await g.press(talents, 0, value=())
        choose = await g.press(cleared, 1, value=ticked(cleared, 1, "Lore"))
        if choose.has("take_button"):
            choose = await g.press(choose, "take_button")
        await g.form(choose, emoji(choose, "✏️"), value_input="Sea legends")
        talents = await g.press(await g.edit(HERO), "talents_button")
        choose = await g.press(talents, 2, value=ticked(talents, 2, "Fast Load"))
        if choose.has("take_button"):
            choose = await g.press(choose, "take_button")
        await g.option(choose, 0)
    elif mode == "homebrew":
        occ = await g.cmd("character occupation", "Accountant", HERO)
        back = await g.press(occ, "back_button")
        custom = await g.form(back, "custom_button", name_input="Signal reader", credit_input="10-60",
                              formula_input="EDU*4")
        await g.press(custom, "take_button")
    elif mode == "choices":
        choices = await occupation(g, page, "Athlete")
        await g.form(choices, "form_buttons.0", **{"0":"charm"})
    else:
        if mode in ("reconcile", "discard"):
            page = await g.form(page, "skill_button", skill_input="Climb", value_input="55")
        points = await accountant(g, page)
        if mode == "interest":
            picker = await g.press(points, emoji(points, "🎯"))
            found = await g.form(picker, emoji(picker, "🔎"), query_input="Navigate")
            # A menu opening a modal also refreshes the posted menu on the gateway.
            if hasattr(g, "live_press") and not stop_before_pick:
                add = await g.live_press(found, "skill_select", 0)
            else:
                add = await g.press(found, "skill_select", value="navigate")
            saved = await g.press(await g.submit(add, box="Navigate: 30"), "save_button")
            edited = await allocate(g, saved, "interest", {"Navigate": 25})
            await allocate(g, edited, "interest", {"Navigate": 0})
        elif mode == "specialization":
            picker = await g.press(points, emoji(points, "🎯"))
            found = await g.form(picker, emoji(picker, "🔎"), query_input="Language")
            spec = await g.press(found, "skill_select", value="language_foreign")
            named = await g.form(spec, "type_button", name_input="Norwegian")
            preview = await g.form(named, "box_button", box="Language (Norwegian): 25")
            await g.press(preview, "save_button")
        elif mode in ("package","mythos"):
            package = await g.press(points, emoji(points, "🎖️"))
            if mode == "mythos":
                form = await g.press(package, "pick", value="mythos")
                await g.submit(form, value="12", believer="yes")
            else:
                chosen = await g.option(package, "pick")
                form = await g.press(chosen, "box_button")
                await g.press(await g.submit(form, box=first_skill(form, 15)), "save_button")
            review = await g.press(await g.edit(HERO), "finish_button")
            form = await g.press(review, fix_key(review, "form"))
            await g.submit(form, **{key:"A storm at sea" for key in screen(form).inputs})
        elif mode == "archetype":
            await allocate(g, points, "archetype", {"Climb": 15})
        elif mode == "review":
            await allocate(g, points, "occupation", {"Credit Rating":40})
            review = await g.press(await g.edit(HERO), "finish_button")
            await g.form(review, fix_key(review, "gear"), text_input="Compass")
        elif mode in ("reconcile","discard"):
            review = await g.press(await g.edit(HERO), "finish_button")
            await g.press(review, "reconcile_select", value=("convert" if mode=="reconcile" else mode)+":climb")


def fix_key(page, kind):
    for i, fix in enumerate(screen(page).fixes):
        if fix.go and fix.go[0] == kind:
            return f"fix_buttons.{i}"
    raise Missing(f"review fix {kind} unavailable")


for mode in ("duplicate","twice","rules","campaign","stale","resume","restart","double-points","old-points",
             "homebrew","choices","interest","specialization","mythos","package","review","reconcile",
             "age","random","talent","archetype","discard"):
    rules = (True,) if mode=="age" else (False,) if mode in ("random","talent","archetype") else (False,True)
    variants("D", "draft."+mode, f"Draft wizard branch: {mode}.", draft, mode, rules=rules)


async def cap_test(g, where, value):
    page = await numbers(g, await g.submit(await new_sheet(g, where), **BIO), "manual")
    points = await accountant(g, page)
    preview = await g.form(points, "box_buttons.occupation", box=f"Listen: {value-20}")
    if preview.has("save_button") and not preview.get("save_button")[2].disabled:
        await g.press(preview, "save_button")
    await g.cmd("character view", HERO)


for where in ("cap","open"):
    for value in (80,81):
        variants("D", f"{where}.listen.{value}", f"Try Listen {value} under the campaign's starting skill rule.",
                 cap_test, where, value)


async def extras(g, route):
    if route == "offer":
        await g.leave()
        page = await g.submit(await g.cmd("character create"), **BIO)
        page = await numbers(g, page, "manual")
        offer = await g.press(await g.press(page, "finish_button"), 0)
        await g.press(offer, "join_button" if offer.has("join_button") else 0)
        await decide_join(g)
        return
    page = await g.submit(await new_sheet(g, "free"), **BIO)
    if route == "options":
        page = await g.press(await g.edit(HERO), "pulp_options_button")
        page = await g.press(page, "low_button")
        for n in (0,4):
            page = await g.press(page, "talents_select", value=n)
        return
    page = await numbers(g, page, "manual")
    if route == "reroll":
        page = await g.press(await characteristics(g, page), "roll_button")
        await g.press(page, 0, feed=ROLLS)
    elif route == "new-core":
        arch = await g.press(await g.press(page, "archetype_button"), "arch_select", value="egghead")
        chosen = await g.press(arch, "core_buttons.0")
        await g.press(chosen, "reroll_button", feed=(4,3,4,3))
    elif route == "review-bio":
        points = await accountant(g, page)
        package = await g.press(points, emoji(points, "🎖️"))
        await g.press(package, "pick", value="medical")
        await g.form(await g.edit(HERO), "bio_button", age_input="23")
        review = await g.press(await g.edit(HERO), "finish_button")
        await g.form(review, fix_key(review, "bio"), age_input="32")
    elif route == "skip":
        age = await g.press(page, "creation_button")
        skipped = await g.press(age, "age_buttons.ag_btn_skip")
        ask = await g.press(skipped, "age_buttons.ag_btn_undo")
        await g.press(ask, "age_buttons.ag_btn_undo_confirm")
    await g.edit(HERO)


for route in ("offer","reroll","review-bio","skip","new-core","options"):
    rules = (False,) if route in ("options","new-core") else (True,) if route=="skip" else (False,True)
    variants("D", "extra."+route, f"Creation branch: {route}.", extras, route, rules=rules)


async def special(g, route):
    page = await g.submit(await new_sheet(g, "free"), **BIO)
    page = await numbers(g, page, "manual", "adventurer" if route=="arch-spec" else "beefcake")
    if route == "choice-spec":
        choices = await occupation(g, page)
        pick = await g.press(choices, "picker_buttons.0")
        found = await g.form(pick, emoji(pick, "🔎"), query_input="Language")
        name = await g.press(found, "skill_select", value="language_foreign")
        group = await g.form(name, "type_button", name_input="Dutch")
        await g.press(group, "save_button")
    elif route in ("multi","radio"):
        choices = await occupation(g, page, "Asylum Nurse" if route=="multi" else "Police Detective")
        form = await g.press(choices, "form_buttons.0")
        answers = {}
        for i, part in enumerate(screen(form).parts):
            if part.kind == "name":
                answers[str(i)] = "French"
            elif part.kind == "radio":
                answers[str(i)] = part.options[0]
            else:
                answers[str(i)] = tuple(part.options[:part.count])
        await g.submit(form, **answers)
    else:
        points = await accountant(g, page)
        if route == "arch-spec":
            pool = await g.press(points, emoji(points, "🔎"))
            found = await g.form(pool, emoji(pool, "🔎"), query_input="Fighting")
            spec = await g.press(found, "skill_select", value="fighting")
        else:
            pool = await g.press(await g.press(points, emoji(points, "🎖️")), "pick", value="war:rank_and_file")
            spec = await g.press(pool, "add_buttons.0")
        name = "Oar" if route=="arch-spec" else "Coastal"
        extra = {"base_input":"10"} if route=="arch-spec" else {}
        named = await g.form(spec, "type_button", name_input=name, **extra)
        form = await g.press(named, "box_button")
        line = next(line for line in form.form()[0].box.default.splitlines() if name in line)
        preview = await g.submit(form, box=line.split(":")[0]+": 10")
        saved = await g.press(preview, "save_button")
        if route == "package-spec":
            spent = await g.press(saved, emoji(saved, "🎖️"))
            discard = await g.press(spent, "pick", value="none")
            await g.press(discard, 0)
    await g.press(await g.edit(HERO), "creation_button")


for route in ("choice-spec","package-spec","arch-spec","multi","radio"):
    variants("D", "special."+route, f"Skill choices and naming ({route}).", special, route,
             rules=(False,) if route=="arch-spec" else (False,True))

for standard in (False, True):
    boundary_cases(True, standard)


# E. Ready sheets. A participant away from the table is still playing.
async def place(g, where):
    if where == "free":
        await g.leave()
    if where != "table":
        g.ch = rs.LOUNGE


PICKER_SEARCH, PICKER_TAKE = 2, 0     # positions on the shared picker's list and card (any language)


async def equipment(g, where, action):
    await place(g, where)
    editor = await g.edit()
    if action == "story":
        await weapon(g, await story(g, editor))
    else:
        page = await g.press(await g.press(await g.press(editor, "story_button"), 2), "edit_select", value="weapons")
        if action == "list":
            # the shared picker: Search after its two menus (entries, kinds); the first match's card; Take
            matches = await g.form(await g.press(page, 2), PICKER_SEARCH, words="knife")
            card = await g.option(matches, 0)
            await g.press(card, PICKER_TAKE)
        elif action == "reload":
            page = await g.option(page, 0, 2)
            result = await g.press(page, 6)
            if isinstance(screen(result), discord.ui.Modal):
                result = await g.submit(result, size="18")
            if not result.has(6):
                await g.press(result, 0)
        elif action == "armour":
            for value in ("4", "0", ""):
                page = await g.form(page, 3, **{"#0": value})
        elif action == "weapon":
            page = await weapon(g, page)
            page = await g.option(page, 0, 4)
            page = await g.form(page, 4, **{"#0": "Sidearm", "#4": "1;1;98;yes;7"})
            page = await g.option(page, 0, 4)
            page = await g.press(page, 6)
            if not page.has(6):
                page = await g.press(page, 0)
            remove = await g.press(await g.option(page, 0, 4), 5)
            await g.press(remove, 0)  # confirm the selected weapon
    await g.pages(public=where=="table")


edits = {
    "bio": ("bio", dict(name_input="Robin", age_input="34", occupation_input="Sailor",
                        residence_input="London", birthplace_input="Bath")),
    "body": ("chars1", dict(CON="25", SIZ="45", STR="80")),
    "mind": ("chars2", dict(INT="65", POW="25", EDU="70")),
    "skill": ("skill", dict(skill_input="Spot Hidden", value_input="0")),
    "mythos": ("skill", dict(skill_input="Cthulhu Mythos", value_input="75")),
    "custom": ("skill", dict(skill_input="Fighting (Oar)", value_input="51", base_input="10")),
    "resources": ("resources", dict(hp_input="5", mp_input="3", san_input="25", luck_input="10")),
    "zero": ("resources", dict(hp_input="0", mp_input="0", san_input="0", luck_input="0")),
}


async def player_edit(g, where, kind, mode):
    await place(g, where)
    editor = await g.edit()
    key, fields = edits[kind]
    form = await edit_form(g, editor, key)
    if mode == "restart":
        await g.restart(form)
        form = await edit_form(g, await g.edit(), key)
    if mode == "stale":
        await g.cmd("character skill", "Spot Hidden", 78, g.name[P])
    await g.submit(form, **fields)
    if mode == "twice":
        await g.submit(form, **fields)
    await g.cmd("character view", "Robin" if kind == "bio" and mode != "stale" else g.name[P])


async def skills(g, where, skill):
    await place(g, where)
    for n in (75, 75, 0, 200, None):
        await g.cmd("character skill", skill, n, g.name[P])
    await g.pages()


async def keeper_edit(g, route, what, value):
    if route in ("console", "twice", "stale"):
        form = await g.press(await g.panel(), 3, K)
        if route == "stale":
            await g.keep("change", g.name[P], what, "40")
        for _ in range(2 if route == "twice" else 1):
            await g.submit(form, K, what=what, value=value, reason="Training")
    else:
        if route == "away":
            g.ch = rs.LOUNGE
        await g.keep("change", g.name[P], what, value, reason="Training", quiet=route=="quiet",
                     campaign=str(g.cid) if route=="away" else None)
    await g.cmd("character view", g.name[P])


for where in ("table", "away", "free"):
    for kind in edits:
        if where != "free" and kind in ("resources", "zero"):
            continue
        for mode in (("save", "twice", "stale", "restart") if where=="free" else ("save",)):
            variants("E", f"{where}.{kind}.{mode}", f"Edit {kind} on a finished sheet ({where}, {mode}).",
                     player_edit, where, kind, mode, langs=(False, True) if mode=="save" else (False,))
    for action in ("story", "weapon", "reload", "armour", "list"):
        variants("E", f"{where}.{action}", f"Edit {action} and read all three pages ({where}).",
                 equipment, where, action)
    for skill in ("Cthulhu Mythos", "Spot Hidden"):
        variants("E", f"{where}.command.{skill.split()[0]}", f"Set, repeat, zero, maximise and clear {skill}.",
                 skills, where, skill)
for route in ("command", "console", "quiet", "away", "twice", "stale"):
    for what, value in (("CON","25"), ("POW","20"), ("SIZ","35"), ("INT","+5"),
                        ("Spot Hidden","0"), ("Cthulhu Mythos","75")):
        variants("E", f"keeper.{route}.{what.split()[0]}", f"Keeper sets {what} to {value} via {route}.",
                 keeper_edit, route, what, value, langs=(False, True) if route in ("command","console") else (False,))


async def side_path(g, route):
    if route == "belief":
        await g.keep("change", g.name[P], "Believer", "no")
        await g.cmd("character skill", "Cthulhu Mythos", 3, g.name[P])
        ask = await g.press(await g.edit(), "belief_button")
        await g.press(ask, "confirm_button")
    elif route == "archive":
        await place(g, "free")
        page = await g.press(await g.edit(), "select_button")
        await g.press(await g.press(page, "archive_button"), 0)
        await g.cmd("character list", True)
        await g.cmd("character restore", g.name[P])
    elif route == "options":
        await place(g, "free")
        await g.press(await g.edit(), "pulp_options_button")
    elif route == "noop":
        await place(g, "free")
        for field in ("chars1","chars2","resources","bio"):
            await g.submit(await edit_form(g, await g.edit(), field))
        await g.form(await g.edit(), "skill_button", skill_input="Spot Hidden", value_input="60")
    elif route == "unchanged":
        form = await g.press(await g.edit(), "bio_button")
        await g.cmd("character skill", "Spot Hidden", 60, g.name[P])
        await g.submit(form, birthplace_input="Liverpool")
    elif route == "same-channel":
        await g.leave()
        await g.form(await g.edit(), "resources_button", hp_input="5", luck_input="40")
    elif route == "key-loss":
        page = await g.press(await g.edit(), "story_button")
        page = await fill_box(g, page, "backstory:people", people="June")
        page = await g.press(page, "key_select", value="people")
        await fill_box(g, page, "backstory:people", people="")
    elif route == "stale-story":
        form = await g.press(await g.press(await g.edit(), "story_button"), "edit_select", value="backstory:people")
        await g.cmd("character skill", "First Aid", 55, g.name[P])
        await g.submit(form, people="June")
    elif route == "keeper-pages":
        sheet = await g.press(await g.panel(), 2, K)
        for index in (1,2,0):
            sheet = await g.press(sheet, index, K)
    elif route == "joined-form":
        await g.leave()
        form = await g.press(await g.edit(), "resources_button")
        await g.cmd("campaign join", g.name[P])
        await decide_join(g)
        await g.submit(form, hp_input="2", luck_input="5")
    await g.cmd("character view", g.name[P])


for route in ("belief","archive","options","noop","unchanged","same-channel","key-loss","stale-story","keeper-pages","joined-form"):
    variants("E", route, f"Finished editor branch: {route}.", side_path, route,
             rules=(False,) if route=="options" else (False,True))


for standard in (False, True):
    boundary_cases(False, standard)


# F. Change tables through the player's and Keeper's own controls.
async def decide_join(g, approve=True, repeat=False):
    roster = await g.keep("panel")
    ask = await g.press(roster, "requests", K, g.uid(P))
    await g.press(ask, 0 if approve else 1, K)
    if repeat:
        await g.press(ask, 0 if approve else 1, K)


async def travel(g, route, marks):
    name = g.name[P]
    user = SimpleNamespace(id=g.uid(P), bot=False)
    if marks:
        await g.submit(await g.press(await g.panel(), 1, K), K, label_input="Phobia: fog", reason="At sea")
        await g.cmd("character tick", "Spot Hidden", True, name)
        await g.cmd("adjust", hp="-6" if g.standard else "-24")
    if route == "end":
        await g.press(await g.keep("end"), "confirm_button", K)
        await g.pages()
        return
    if route == "copy":
        await g.cmd("character copy", name, "Twin")
        await g.cmd("character view", "Twin")
        name = "Twin"
    if route == "remove":
        await g.press(await g.keep("remove", user), "confirm_button", K)
    else:
        await g.leave()
    await g.cmd("character view", name)
    if route == "leave":
        return
    if route == "cross":
        g.ch = rs.TABLE if g.standard else rs.LAMP_CH
        await campaign_options(g, allow_other_ruleset=False)
        await g.cmd("campaign join", name)
        await campaign_options(g, allow_other_ruleset=True)
    if route == "invite":
        await g.keep("invite", user)
    await g.cmd("campaign join", name)
    if route == "pending":
        return
    if route == "replace":
        request = await g.press(await g.keep("panel"), "requests", K, g.uid(P))
        await g.cmd("character copy", name, "Twin")
        name = "Twin"
        await g.cmd("campaign join", name)
        await g.press(request, 0, K)
    if route == "deny":
        await decide_join(g, False, True)
        await g.cmd("campaign join", name)
    if route == "approve-invite":
        await g.keep("invite", user)
    elif route != "invite":
        await decide_join(g, repeat=route=="approve")
    await g.keep("sheet", name)
    await g.pages(name)
    if route == "cross":
        await g.leave()
        g.ch = rs.LAMP_CH if g.standard else rs.TABLE
        await g.cmd("campaign join", name)
        await decide_join(g)


for route in ("pending","approve","deny","leave","remove","invite","approve-invite","cross","copy","replace","end"):
    for marks in (False, True):
        variants("F", f"{route}.{'marks' if marks else 'clean'}",
                 f"Campaign membership via {route}, {'with' if marks else 'without'} injury, phobia and tick.",
                 travel, route, marks)


# G. The suite's tiny AcroForm wrapped in an offline attachment.
class Attachment:
    def __init__(self, tag, data):
        self.value, self.data, self.size = tag + ".pdf", data, len(data)

    async def read(self):
        return self.data


async def exchange(g, route):
    name = g.name[P]
    if route == "export":
        await g.cmd("character pdf", name)
        await g.keep("pdf", name)
        return
    await g.leave()
    inv = InvestigatorService(g.db).get(g.uid(P), g.iid[P])
    fields = as_fields(g.db, inv)
    fields.update(investigator_name="Rita", skill_spot_hidden_check="/Yes")
    if route in ("marks", "unconscious", "dying"):
        fields["attribute_sanity_temporary_insanity_check"] = "/Yes"
        if route == "marks":
            fields["attribute_major_wound_check"] = "/Yes"
        else:
            fields["attribute_unconsious_check"] = "/Yes"
            if route == "dying":
                fields["attribute_dying_check"] = "/Yes"
    if route == "warning":
        fields.update(attribute_hit_point_max="99", skill_custom_1_name="Brass casting", skill_custom_1="37")
    if route == "foreign":
        fields = {"unrelated": "123"}
    pdf = Attachment(route, b"invalid PDF" if route=="broken" else _pdf(dict(sorted(fields.items()))))
    post = await g.cmd("character import", pdf)
    if route in ("foreign", "broken"):
        return
    if route == "duplicate":
        post = await g.cmd("character import", pdf)
        await g.cmd("character list")
    if route == "review":
        card = await g.cmd("character occupation", "Accountant", "Rita")
        await g.press(card, "take_button")
        review = await g.press(await g.edit("Rita"), "finish_button")
        confirmed = await g.press(review, "finish_btn")
        await g.press(confirmed, "finish_btn")
    else:
        await g.press(await g.press(post, "finish_button"), 0)
    name = "Rita (imported)" if route=="duplicate" else "Rita"
    await g.pages(name)
    if route in ("marks", "unconscious", "dying", "warning"):
        await g.cmd("campaign join", name)
        await decide_join(g)
        await g.keep("sheet", name)
        await g.pages(name)


for route in ("export","basic","review","marks","unconscious","dying","warning","duplicate","foreign","broken"):
    variants("G", route, f"PDF exchange ({route}).", exchange, route)


# R. A fresh client can see only saved questions, rolls and the original messages.
def cuts(group, fn, kinds, routes="old rolls", rules=(False, True)):
    for what in kinds.split():
        for route in routes.split():
            for std in rules:
                rule = "7e" if std else "pulp"
                case(f"R.{group}.{what}.{route}.{rule}", f"Restart at {what}, resume via {route} ({rule}).",
                     fn, what, route, std=std)


async def resume(g, old, key, who, route, number=None):
    if route in ("old", "twice", "copies"):
        live = await g.restart(old, key, who)
        if route == "twice":
            live = await g.restart(live, key if live.has(key) else 0, who)
        return live
    await g.restart()
    if route == "panel":
        await g.keep("panel")
    if number and route in ("rolls", "panel"):
        return await g.detail(who, number)
    return Posts()


async def r_roll(g, what, route):
    if what.startswith("concealed"):
        post = await g.keep("check", g.name[P], "Spot Hidden", feed=dice(27))
        if what.endswith("posted"):
            await g.press(post, "post_button", K)
            await g.restart()
        else:
            live = await resume(g, post, "post_button", K, route, 1)
            if live.has("post_button"):
                await g.press(live, "post_button", K)
        for actor in (P, E, A, K):
            detail = await g.detail(actor, 1)
        await g.keep("panel")
        if what == "concealed" and not live.has("post_button"):
            await g.press(detail, "post_button", K)
        return
    if what.startswith("opposed") or what == "attacker":
        if what in ("opposed", "opposed-form"):
            post = await g.check("Spot Hidden", 41, opposed=True)
            key = "against_button"
            if what == "opposed-form":
                post, key = await g.press(post, key, E), "form"
            live = await resume(g, post, key, E, route, 1)
            if route == "old" and not live.has("against_button"):
                live = await g.detail(E, 1)
            await g.detail(P, 1)
            await g.keep("panel")
            await g.detail(K, 1)
            form = await g.press(live, "against_button", E)
            await g.submit(form, E, dice(21), subject="Spot Hidden", dice="0")
        elif what in ("opposed-done","opposed-menu","opposed-tick"):
            post = await opposed(g, "Spot Hidden", 41, "Spot Hidden", 21)
            if what == "opposed-menu":
                offer = await g.press(post, "side_luck_buttons.0")
                live = await resume(g, offer, "option_buttons.1", P, route, 1)
                await g.press(live, "option_buttons.1")
                await g.detail(P, 1)
                await g.detail(E, 2)
                return
            if what == "opposed-tick":
                live = await resume(g, post, "~Tick", E, route, 2)
                if not live.has("~Tick"):
                    live = await g.detail(E, 2)
                await g.press(live, "~Tick", E)
                await g.detail(E, 2)
                return
            live = await resume(g, post, "side_luck_buttons.0", P, route, 1)
            if not live.has("~Spend Luck") and route == "old":
                live = await g.detail(P, 1)
            await g.detail(E, 2)
            await g.keep("panel")
            offer = await g.press(live, "~Spend Luck")
            await g.press(offer, "option_buttons.1")
        else:
            post = await opposed(g, "Brawl", 34, "45", 4, K, weapon="Club")
            live = await resume(g, post, "~The other side attacked", K, route, 1)
            if route == "copies":
                other = await g.detail(A, 1)
            await g.press(live, "~The other side attacked", K)
            if route == "copies":
                await g.press(other, "~The other side attacked", A)
        await g.detail(P, 1)
        await g.detail(E, 2)
        return
    if what.startswith("psychic"):
        await divination(g)
        post = await g.check("Divination", 30)
        key = "psychic_button"
        if what != "psychic":
            post = await g.press(post, key, feed=(6,))
            key = "con_button"
        if what == "psychic-paid":
            await g.press(post, key, feed=dice(10))
            await g.restart()
            post = await g.detail(P, 1)
            await g.detail(P, 2)
            if post.has("psychic_button"):
                await g.press(post, "psychic_button", feed=(5,))
            if post.has("~Tick"):
                await g.press(post, "~Tick")
        else:
            live = await resume(g, post, key, P, route, 1)
            if what == "psychic":
                live = await g.press(live, key, feed=(6,))
                # The edit on the power redirects to the actual cost post.
                live.views = live.views[:1]
            con = await g.press(live, "~Roll CON", feed=dice(60))
            if con.has("luck_button"):
                await buy(g, con)
        await g.detail(P, 1)
        return
    if what in ("shot", "effect", "injury"):
        post = await question(g, what, {})
        key = questions[what][1][0]
        live = await resume(g, post, key, K, route, 2 if what=="shot" else 1)
        result = await g.press(live, key, K)
        if what == "effect":
            result = await g.dead(post, "roll_without_button", P, True)
            await g.press(result, "roll_with_button", feed=(5,4,2))
        await g.detail()
        return
    action = what.split("-")[-1]
    n = 25 if action == "tick" else 75
    post = await g.check("Spot Hidden", n, **(dict(also="Psychology", need=play.choice("both"))
                                               if what.startswith("combined") else {}))
    key = action + "_button"
    if what == "form-push":
        post, key = await g.press(post, key), "form"
    if what == "menu-luck":
        post, key = await g.press(post, key), "option_buttons.0"
    live = await resume(g, post, key, P, route, 1)
    if action == "tick" and route == "old" and not live.has("~Tick"):
        await g.detail(P, 1)
        return
    if not live.views:
        live = await g.detail(P, 1)
    if action == "push":
        if any(isinstance(view, discord.ui.Modal) for view, _ in live.views):
            await g.submit(live, feed=dice(18), line="Try again")
        elif live.has("~Reopen"):
            await g.submit(await g.press(live, "~Reopen"), feed=dice(18), line="Try again")
        else:
            await push(g, live, 18)
    elif action == "luck":
        if live.has("option_buttons.0"):
            await g.press(live, "option_buttons.0")
        else:
            await buy(g, live)
    else:
        await g.press(live, "~Tick")
    await g.detail(P, 1)


cuts("rolls", r_roll, "push luck form-push menu-luck tick combined-tick combined-push combined-luck "
     "opposed opposed-form opposed-done opposed-menu opposed-tick attacker concealed")
cuts("rolls", r_roll, "concealed-posted", "rolls")
cuts("rolls", r_roll, "shot injury psychic psychic-con", rules=(False,))
cuts("rolls", r_roll, "effect", "old", (False,))
cuts("rolls", r_roll, "psychic-paid", "rolls", (False,))
cuts("twice", r_roll, "menu-luck form-push attacker", "twice")
cuts("twice", r_roll, "attacker", "copies")
cuts("twice", r_roll, "psychic-con shot", "twice", (False,))


async def r_fight(g, what, route):
    if what.startswith("tough"):
        g.talent("tough_guy")
        receipt = await pay_tough(g)
        if what == "tough-form":
            form = await g.press(receipt, "soak_button")
            live = await g.restart(form)
            if not live.has("~Reopen"):
                live = await g.dead(receipt, "soak_button", P, True)
            form = await g.press(live, "~Reopen" if live.has("~Reopen") else "soak_button")
            await g.submit(form, damage="7", off="5")
            return
        if what != "tough-paid":
            first = await g.cmd("adjust", hp="-3")
            await g.press(first, "~Apply Tough Guy")
        if what == "tough-second":
            hit = await g.cmd("adjust", hp="-6")
            live = await resume(g, hit, "~Apply Tough Guy", P, route)
            await g.press(live, "~Apply Tough Guy")
        elif route == "old":
            live = await g.restart(receipt, "soak_button")
            await g.submit(await g.press(live, "soak_button"), damage="6",
                           off="5" if what=="tough-paid" else "2")
        else:
            await g.restart()
            await g.keep("panel")
            hit = await g.cmd("adjust", hp="-6")
            await g.press(hit, "~Apply Tough Guy")
        await g.cmd("character view", g.name[P])
        return
    if what.startswith("jam"):
        post = await g.check("Submachine Gun", 96, weapon="Tommy gun")
        key = "fumble_button"
        if what == "jam-confirm":
            post, key = await g.press(post, key), "confirm_button"
        live = await resume(g, post, key, P, route, 1)
        if not live.views and route == "old":
            live = await g.detail(P, 1)
        if live.has("~Resume"):
            live = await g.press(live, "~Resume")
        if live.has("fumble_button"):
            live = await g.press(live, "fumble_button")
        if not live.has("confirm_button"):
            live = await g.cmd("pulp shrug_fumble")
        await g.press(live, "confirm_button")
        await g.detail(P, 1)
        return
    if what == "npc":
        form = await npc_form(g)
        live = await resume(g, form, "form", K, route, 2)
        form = await g.press(live, "~Reopen", K)
        post = await g.submit(form, K, (4,), formula="d6+2", impales=True, last_bonus=False)
        await pick(g, post)
        await g.detail(K, 2)
        return
    if what == "attack":
        roll = await g.check("Handgun", 41, E, weapon=GUN)
        live = await resume(g, roll, "damage_buttons.0", E, route, 1)
        if not live.has("~Roll damage"):
            live = await g.detail(E, 1)
        post = await g.press(live, "~Roll damage", E, feed=(5,))
        await pick(g, post)
    else:
        kind = what.split("-")[0]
        post = await attack(g, kind if kind in ("shots","sweep","auto","blast") else "single")
        old, key = post, "apply_button"
        if what == "picker":
            old, key = await g.press(post, key, K), "select"
        elif what == "armour-form":
            old, key = await g.press(post, "armour_button", K), "form"
        elif what == "armour":
            await armour(g, post, 3)
        elif what in ("shots", "shots-pick", "sweep", "sweep-pick"):
            choice = await pick(g, post)
            if what.endswith("pick"):
                old, key = choice, "select"
            else:
                await g.press(choice, "select", K, 1)
        elif kind == "blast":
            await apply(g, "blast", post, P, 2)
            if what == "blast-ring":
                old, key = await pick(g, post, T), "~Half"
        live = await resume(g, old, key, K, route, 1)
        if what == "armour-form":
            await g.submit(await g.press(live, "~Reopen", K), K, points="3")
            live = await g.detail(K, 1)
        if route == "copies":
            other = await g.detail(A, 1)
        if key == "select":
            value = g.iid[P] if what == "picker" else 1
            # A combined view can have a hit menu and a participant menu both called select.
            await g.press(live, 0, K, value)
        elif what == "blast-ring":
            await g.press(live, key, K)
        elif key == "apply_button" and live.has("select") and not live.has(key):
            target = T if kind in ("shots", "sweep", "blast") else P
            chosen = await g.press(live, "select", K, g.iid[target])
            if kind == "blast":
                await g.press(chosen, 1, K)
            elif kind == "sweep":
                await g.press(chosen, "select", K, 2)
            elif kind == "shots" and chosen.has("select"):
                await g.press(chosen, "select", K, (1, 2))
        elif kind in ("shots", "sweep", "blast"):
            await apply(g, kind, live, T, 1)
        else:
            await pick(g, live)
        if route == "copies":
            if key == "select":
                await g.press(other, 0, A, value)
            else:
                await g.press(other, key, A)
        if kind in ("shots","blast","sweep"):
            left = await g.detail(K, 1)
            if what.endswith("pick"):
                await apply(g, kind, left, T, 1)
                left = await g.detail(K, 1)
            if kind != "shots":
                await apply(g, kind, left, E, 2)
    await g.detail(E, 1)
    final = await g.detail(K, 1)
    if what in ("sweep","shots","blast") and final.has("select"):
        stale = await g.option(final, "select", who=K)
        if stale.has("~Full"):
            await g.press(stale, "~Full", K)


cuts("fight", r_fight, "attack damage picker armour-form armour shots shots-pick auto sweep sweep-pick "
     "blast blast-ring npc", "old panel")
cuts("fight", r_fight, "jam jam-confirm", rules=(False,))
cuts("fight", r_fight, "tough-paid tough-part", "old panel", (False,))
cuts("fight", r_fight, "tough-second tough-form", "old", (False,))
cuts("twice", r_fight, "picker blast-ring npc shots-pick", "twice")
cuts("twice", r_fight, "picker blast-ring shots-pick", "copies")


async def r_hurt(g, what, route):
    if what in ("conscious","major","dying","hourly"):
        if what in ("conscious","major"):
            post = await g.cmd("adjust", hp="-6" if g.standard else "-12")
        else:
            post = await initial(g, "dying")
            if what == "hourly":
                post = await heal(g)
                await g.keep("day")
        if route == "typed":
            await g.restart()
            await g.check("CON", 60)
        else:
            actor = K if route=="panel" else P
            if route == "panel":
                await g.restart()
                await g.keep("panel")
                live = await g.dead(post, "con_button", K, True)
            else:
                live = await resume(g, post, "con_button", actor, route)
            if route == "copies":
                other = await g.dead(post, "con_button", K, True)
            await g.press(live, "con_button", actor, feed=dice(60))
            if route == "copies":
                await g.press(other, "con_button", K, feed=dice(20))
        await g.detail()
        await g.keep("panel")
    elif what.startswith("avoid"):
        post = await initial(g, "dead" if what == "avoid-dead" else "dying")
        if what == "avoid-confirm":
            post = await g.press(post, "avoid_button")
        key = "confirm_button" if what=="avoid-confirm" else "avoid_button"
        if route == "typed":
            await g.restart()
            live = await g.cmd("pulp cheat_death")
        else:
            live = await resume(g, post, key, P, route)
        if live.has("avoid_button"):
            live = await g.press(live, "avoid_button")
        if live.has("~Resume"):
            live = await g.press(live, "~Resume")
        await g.press(live, "confirm_button", feed=(3,))
        await g.keep("panel")
    elif what in ("killing","fatal"):
        post = await question(g, "killing" if what=="killing" else "aid", {})
        key = "kill" if what=="killing" else "die"
        live = await resume(g, post, key, K, route, 1 if what=="killing" else 2)
        if route == "copies":
            other = await g.dead(post, key, A, True)
        await g.press(live, key, K)
        if route == "copies":
            await g.press(other, key, A)
        await g.keep("panel")
    elif what.startswith("week"):
        hit = await g.cmd("adjust", hp="-6")
        await g.press(hit, "con_button", feed=dice(10))
        post = await g.keep("recovery")
        key = "~Bob"
        if what != "week":
            post = await g.press(post, key, K)
            key = "select"
        if what == "week-luck":
            post = await g.press(post, key, K, "none", dice(60))
            live = await resume(g, post, "luck_button", P, route, 2)
            if not live.views:
                live = await g.detail(P, 2)
            if live.has("option_buttons.0"):
                await g.press(live, "option_buttons.0")
            else:
                await buy(g, live)
        else:
            live = await resume(g, post, key, K, route)
            if not live.views:
                live = await g.keep("recovery")
                if live.has("~Post it again"):
                    await g.press(live, "~Cancel", K)
                    live = await g.dead(post, key, K, True)
            if live.has("~Bob"):
                live = await g.press(live, "~Bob", K)
            await g.press(live, "select", K, "none", dice(20)+(2,3))
        await g.keep("recovery")
    else:
        await g.cmd("adjust", hp="-4")
        await g.cmd("adjust", hp="-3", who=T)
        natural = 65 if what in ("aid-luck", "aid-saved") else 25
        post = await g.check("First Aid", natural, E)
        key = "luck_button" if natural==65 else "heal_button"
        if what == "aid-saved":
            menu = await g.press(post, "luck_button", E)
            post = await g.press(menu, "option_buttons.0", E)
            key = "heal_button"
        if what in ("aid-picker","aid-used","aid-second"):
            post = await g.press(post, key, E)
            key = "select"
            if what != "aid-picker":
                await g.press(post, key, E, g.iid[P], (2,))
        if what == "aid-second":
            post = await g.check("First Aid", 24, E)
            key = "heal_button"
        number = 2 if what=="aid-second" else 1
        live = await resume(g, post, key, E, route, number)
        if not live.views:
            live = await g.detail(E, number)
        if what == "aid-luck":
            menu = live if live.has("option_buttons.0") else await g.press(live, "luck_button", E)
            live = await g.press(menu, "option_buttons.0", E)
            if not live.has("heal_button"):
                live = await g.detail(E, number)
        if live.has("heal_button"):
            live = await g.press(live, "heal_button", E)
        if what != "aid-used" or live.has("select"):
            await g.press(live, "select", E, g.iid[T], (2,))
        await g.detail(E, number)
        await g.keep("panel")


cuts("hurt", r_hurt, "conscious", "old panel typed", (False,))
cuts("hurt", r_hurt, "major hourly", "old panel typed", (True,))
cuts("hurt", r_hurt, "dying", "old panel typed")
cuts("hurt", r_hurt, "aid aid-luck aid-saved aid-picker aid-used aid-second")
cuts("hurt", r_hurt, "fatal killing", "old panel", (True,))
cuts("hurt", r_hurt, "avoid avoid-dead avoid-confirm", "old typed", (False,))
cuts("hurt", r_hurt, "week week-picker", "old panel", (True,))
cuts("hurt", r_hurt, "week-luck", "old rolls", (True,))
cuts("twice", r_hurt, "major hourly fatal killing", "twice copies", (True,))
cuts("twice", r_hurt, "dying", "twice copies")
cuts("twice", r_hurt, "aid-picker", "twice")


async def r_sanity(g, what, route):
    if what == "party":
        readout = await g.keep("party", "SAN")
        form = await g.press(readout, "loss_button", K)
        await g.submit(form, K, loss="1/1D6", creature="")
        post = await g.press(readout, "all_button", K)
        await g.press(post, "roll_button", P, feed=dice(15))
        if route == "panel":
            await g.restart()
            await g.keep("panel")
            live = await g.dead(post, "roll_button", K, True)
            menu = await g.press(live, "roll_button", K)
            await g.option(menu, "select", who=K)
        else:
            live = await resume(g, post, "roll_button", E, route)
            if route == "copies":
                other = await g.dead(post, "roll_button", K, True)
            await g.press(live, "roll_button", E, feed=dice(85)+(4,))
            if route == "copies":
                menu = await g.press(other, "roll_button", K)
                if menu.has("select"):
                    await g.option(menu, "select", who=K)
        await g.dead(post, "roll_button", P, True)
        remaining = E if route=="panel" else T
        last = await g.dead(post, "roll_button", remaining, True)
        if last.has("roll_button"):
            await g.press(last, "roll_button", remaining, feed=dice(25))
        await g.keep("panel")
        return
    if what in ("reduce","reduce-confirm","belief","convert"):
        post = await loss(g)
        who = P if what.startswith("reduce") else K
        key = "reduce_button" if who==P else "~First-hand"
        if what in ("reduce-confirm","convert"):
            post = await g.press(post, key, who)
            key = "confirm_button" if who==P else "~Convert"
        live = await resume(g, post, key, who, route, 1)
        if not live.views and what == "reduce":
            if route == "old":
                live = await g.detail(P, 1)
            await g.keep("panel")
        elif not live.views:
            live = await g.dead(post, key, who, True)
        if live.has("~Resume"):
            live = await g.press(live, "~Resume", who)
        if what == "reduce" and not live.has("confirm_button"):
            live = await g.press(live, "reduce_button")
        if what == "belief" and live.has("~First-hand"):
            live = await g.press(live, "~First-hand", K)
        if who == P:
            await g.press(live, "confirm_button")
        elif live.has("~Convert"):
            await g.press(live, "~Convert", K)
        await g.keep("panel")
        return
    if what == "help":
        await g.cmd("adjust", san="-3")
        phase = await g.keep("development")
        post = await g.press(phase, "~"+g.name[P])
        if route == "typed":
            await g.restart()
            live = await g.keep("development")
            live.views = [(v,m) for v,m in live.views if getattr(v, "investigator_id", None) == g.iid[P]]
        else:
            live = await resume(g, post, "~Self-help", P, route)
        if route == "copies":
            other = await g.dead(post, "~Self-help", K, True)
        await g.press(live, "~Self-help", feed=dice(20)+(2,))
        if route == "copies":
            await g.press(other, "~Self-help", K, feed=dice(18)+(3,))
        await g.keep("panel")
        return
    if what == "running":
        await table(g, "bout")
        await g.restart()
        await g.keep("panel")
        ask = await g.cmd("adjust", san="-5")
        await g.press(ask, "still_button", K)
        return
    if what == "over":
        post = await question(g, "bout", {})
        live = await resume(g, post, "over_button", K, route)
        await g.press(live, "over_button", K)
        return
    post = await g.cmd("adjust", san="-5")
    if what == "int":
        if route == "typed":
            await g.restart()
            await g.check("INT", 30, extra=(4,))
        else:
            live = await resume(g, post, "~Roll INT", P, route)
            if route == "copies":
                other = await g.dead(post, "~Roll INT", K, True)
            await g.press(live, "~Roll INT", feed=dice(30)+(4,))
            if route == "copies":
                await g.press(other, "~Roll INT", K, feed=dice(80))
        await g.keep("panel")
        return
    post = await g.check("INT", 30, extra=(4,))
    key = {"bout":"~real time","summary":"~summary","mythos":"~The Mythos",
           "talent":"~insane talent","add":"~Add"}[what]
    actor = K
    if what == "add":
        post = await g.press(post, "~insane talent", K, feed=(4,))
        actor = P
    live = await resume(g, post, key, actor, route, 1)
    if not live.has(key) and route == "panel":
        live = await g.dead(post, key, actor, True)
    if route == "copies":
        other = await g.dead(post, key, A, True)
    if what == "talent" and live.has(key):
        live = await g.press(live, key, actor, feed=(4,))
        key, actor = "~Add", P
    elif what == "talent" and not live.has(key):
        await g.keep("panel")
        await g.detail(K, 1)
        live = await g.cmd("pulp table", play.choice("insane_talents"), g.name[P], who=K, feed=(4,))
        key, actor = "~Add", P
    if what == "add" and not live.has(key):
        live = await g.detail(P, 1)
        await g.keep("panel")
    await g.press(live, key, actor, feed=(3,4,2))
    if route == "copies":
        await g.press(other, key, A, feed=(2,3))
    await g.keep("panel")


cuts("sanity", r_sanity, "party belief bout summary mythos", "old panel")
cuts("sanity", r_sanity, "reduce reduce-confirm", rules=(False,))
cuts("sanity", r_sanity, "convert talent add", "old panel", (False,))
cuts("sanity", r_sanity, "int help", "old typed")
cuts("sanity", r_sanity, "running", "typed")
cuts("sanity", r_sanity, "over", "old")
cuts("twice", r_sanity, "int party mythos bout help", "twice copies")


console_forms = {
    "adjust": (0, dict(hp="-3", mp="-2", san="", luck="", reason="Ice")),
    "condition": (1, dict(label_input="Phobia: rain", reason="Flood")),
    "change": (3, dict(what="Spot Hidden", value="71", reason="Lessons")),
}


async def r_panel(g, what, route):
    actor, key = K, "confirm_button"
    if what == "set":
        post, actor = await g.cmd("adjust", hp="9"), P
    elif what in console_forms:
        index, fields = console_forms[what]
        post, key = await g.press(await g.panel(), index, K), "form"
    elif what == "confirm":
        post = await question(g, "console", {})
    elif what == "remove":
        await g.submit(await g.press(await g.panel(), 1, K), K, **console_forms["condition"][1])
        post = await g.option(await g.panel(), "remove_select", who=K)
    elif what == "history":
        await g.cmd("adjust", hp="-3")
        post = await g.option(await g.panel(True), "revert_select", who=K)
    elif what == "join":
        await travel(g, "pending", False)
        post = await g.press(await g.keep("panel"), "requests", K, g.uid(P))
        key = 0
    elif what == "development":
        for who in (P,E):
            await g.cmd("character tick", "Spot Hidden", True, g.name[who], who=who)
        post = await g.keep("development")
        await g.press(post, "~"+g.name[P], feed=(85,3))
        actor, key = E, "~"+g.name[E]
    elif what == "rest":
        await g.cmd("adjust", hp="-4")
        post, key = await g.keep("day"), "rest_button"
    else:
        post = await g.keep("luck_recovery")

    if what == "history" and route in ("old", "twice") and bare_id(post.get(key)[2].custom_id).startswith("jd:"):
        await g.restart(post, key, actor)
        if route == "twice":
            await g.restart(post, key, actor)
        await g.keep("panel")
        await g.cmd("character view", g.name[P])
        return
    if route == "panel":
        await g.restart()
        roster = await g.keep("panel")
        if what in console_forms:
            live = await g.press(await g.panel(), index, K)
        elif what == "history":
            live = await g.option(await g.panel(True), "revert_select", who=K)
        elif what == "join":
            live = await g.press(roster, "requests", K, g.uid(P))
        elif what == "development":
            live = await g.keep("development")
        elif what == "rest":
            await g.keep("rest")
            await g.keep("panel")
            return
        elif what == "luck-recovery":
            live = await g.keep("luck_recovery")
        elif what == "set":
            live = await g.cmd("adjust", hp="9")
        else:
            live = await g.dead(post, key, actor, True)
    else:
        live = await resume(g, post, key, actor, route)
    if route == "copies":
        other = await g.dead(post, key, K, True)
    if not (route == "panel" and what in console_forms) and live.has("~Resume"):
        live = await g.press(live, "~Resume", actor)
    if what in console_forms:
        if route != "panel":
            live = await g.press(live, "~Reopen", K)
        live = await g.submit(live, K, **fields)
        if live.has("confirm_button"):
            await g.press(live, "confirm_button", K)
    elif what == "development":
        await g.press(live, key, E, feed=(85,3))
        if route == "copies":
            await g.press(other, key, K, feed=(90,4))
        if route == "panel":
            await g.press(live, "~"+g.name[P])
    elif what == "join":
        await g.press(live, 0, K)
    else:
        if what == "set" and not any(not b.disabled for v, _ in live.views for b in v.children):
            await g.cmd("character view", g.name[P])
            live = await g.cmd("adjust", hp="9")
        await g.press(live, key, actor)
    await g.keep("panel")
    await g.cmd("character view", g.name[P])


cuts("panels", r_panel, "set adjust condition change confirm history join development rest luck-recovery", "old panel")
cuts("panels", r_panel, "remove", "old")
cuts("twice", r_panel, "adjust condition change confirm history development rest", "twice")
cuts("twice", r_panel, "development", "copies")


async def r_outbox(g, what, route):
    announcer = bot_module("announcer")
    if what in ("quiet","mixed"):
        await g.keep("change", g.name[P], "Psychology", "41", quiet=True, reason="Private study")
    if what != "quiet":
        # Cut between the committed edit and the first send. Keep the real outbox and acknowledgement.
        async def interrupted(*args, **kwargs):
            pass
        with patch.object(announcer, bot_attribute(announcer, "deliver"), interrupted):
            await g.cmd("character skill", "Spot Hidden", 73, g.name[P])
            if what == "pair":
                await g.cmd("character skill", "Psychology", 51, g.name[E], who=E)
    await g.restart()
    await g.restart()
    await g.cmd("character view", g.name[P])


cuts("announcer", r_outbox, "pending quiet mixed pair", "startup")


# Stop a D or E path immediately before one named interaction. Use only the inputs
# from that interaction on recovery, never a callback on the discarded client.
class CutHere(Exception):
    pass


async def pause_sheet(g, path, args, key, occurrence=1, modal=False):
    press, submit = g.press, g.submit
    seen = 0
    pending = None
    last_fields = None
    async def click(page, button, who=P, value=None, feed=()):
        nonlocal seen, pending
        if path is wizard and who == K:  # Campaign setup precedes the player’s first form.
            return await press(page, button, who, value, feed)
        if button == 0 and key in ("roll_button", "finish_button") and hasattr(screen(page), "asks"):
            button_key = key
        else:
            button_key = button
        # The occupation card and the earlier talent menu both have a Take.
        if button == "take_button" and hasattr(screen(page), "table_selects"):
            button_key = "talent_take"
        if button == "edit_select" and value != "credit_rating":
            button_key = value
        if button_key == key:
            seen += 1
            if seen == occurrence:
                if not modal:
                    raise CutHere(page, button, value, feed, last_fields if key=="save_button" else None)
                pending = await press(page, button, who, value, feed)
                return pending
        return await press(page, button, who, value, feed)

    async def enter(form, who=P, feed=(), **fields):
        nonlocal last_fields
        if path is wizard and who == K:
            return await submit(form, who, feed, **fields)
        last_fields = fields
        if form is pending or key == "new":
            raise CutHere(form, "form", None, feed, fields)
        return await submit(form, who, feed, **fields)

    with patch.object(g, "press", click), patch.object(g, "submit", enter):
        try:
            await path(g, *args)
        except CutHere as cut:
            return cut.args
    raise Missing(f"screen before {key} #{occurrence} unavailable")


story_forms = {"people": "backstory:people", "places": "backstory:locations", "scars": "backstory:injuries",
               "tomes": "backstory:tomes", "story": "story", "gear": "gear", "portrait": "look", "money": "money"}


async def rest_page(g, editor, stage):
    page = await g.press(editor, "story_button")
    if stage in ("people","places","scars","tomes","story","connection","more"):
        return page
    page = await g.press(page, 2)
    if stage == "gear":
        return await g.press(page, "edit_select", value="gear")
    if stage in story_forms or stage == "weapons":
        return page
    page = await g.press(page, "edit_select", value="weapons") if PHONE else await g.press(page, 7)
    if stage == "list":
        return await g.press(page, 2)
    if stage in ("edit","reload"):
        return await g.option(page, 0, 4 if stage=="edit" else 2)
    return page


async def r_editor(g, stage, route):
    if stage in edits:
        key, fields = edits[stage]
        if stage == "resources":
            await place(g, "free")
        post = await edit_form(g, await g.edit(), key)
    else:
        if stage in story_forms:
            key, count, action = story_forms[stage], 1, "story"
        else:
            action = "weapon" if stage in ("edit","add") else stage
            key, count = (PICKER_SEARCH, 3) if stage == "list" else ({"add": 1, "edit": 4, "armour": 3, "reload": 6}[stage], 1)
        if stage == "gear":
            key, count = 0, 1
        post, _, _, _, fields = await pause_sheet(g, equipment, ("table",action), key, count, True)
    live = await g.restart(post)
    if live.has("~Reopen"):
        form = await g.press(live, "~Reopen")
    else:
        editor = await g.edit()
        if stage in edits:
            form = await edit_form(g, editor, key)
        else:
            page = await rest_page(g, editor, stage)
            if stage in story_forms and stage != "gear":
                form = await g.press(page, "edit_select", value=key)
            else:
                form = await g.press(page, key)
    await g.submit(form, **fields)
    await g.cmd("character view", "Robin" if stage=="bio" else g.name[P])


cuts("panels", r_editor, "bio body mind skill resources people places scars tomes story gear portrait money "
     "add edit armour reload list", "form")


def draft_cuts(method, std):
    # Name every distinct screen on the ordinary reviewed and unchecked D paths.
    yield "new", "new"
    if not std:
        yield "archetype", "arch_select"
        yield "core", "core_buttons.0"
        yield "navigation", "step_menu"
    yield "editor", "characteristics_button"
    if method == "manual":
        yield "body", "chars1", 1, True
        yield "mind", "chars2", 1, True
    elif method == "roll":
        yield "roll", "roll_button"
        yield "rolled", "arrange_button"
        yield "arrange", "pick"
        yield "swap", "save_button"
    else:
        yield "method", method+"_button"
        yield "values", method+"_button", 1, True
        yield "preview", "save_button"
        yield "luck", "chars2", 1, True
    if not std:
        yield "talents", 0
    yield "skill", "skill_button", 1, True
    yield "unchecked", "finish_button", 2
    yield "creation", "creation_button"
    if std:
        yield "age", "age_buttons.ag_btn_apply"
        yield "aged", "age_buttons.ag_btn_next"
    yield "occupation", "search_button"
    yield "search", "search_button", 1, True
    yield "card", "take_button"
    yield "choices", "picker_buttons.0"
    yield "categories", "category_select"
    yield "choose", "skill_select"
    if method != "quick_fire":
        yield "points", "edit_select"
        yield "credit", "edit_select", 1, True
    pools = ["quick" if method=="quick_fire" else "occupation", "interest"]
    if not std:
        pools.append("archetype")
    for j, pool in enumerate(pools, 1 if method=="manual" else 2):
        yield pool+"-box", "box_buttons."+pool
        yield pool+"-form", "box_buttons."+pool, 1, True
        yield pool+"-save", "save_button", j
    yield "backstory", "story_button"
    for stage, button in story_forms.items():
        if stage == "gear":
            yield stage, 0, 1 if std else 2, True
        else:
            yield stage, button, 1, True
    yield "connection", "key_select"
    yield "more", 2
    yield "weapons", "weapons"
    yield "add", 0, 2 if std else 3, True
    yield "review", "finish_btn"
    if method in ("roll","point_buy"):
        yield "unspent", "finish_btn", 2


async def r_draft(g, method, stage, target):
    finish = "basic" if stage in ("skill","unchecked") else "review"
    old, key, value, feed, fields = await pause_sheet(g, wizard, ("cap",method,finish), *target)
    live = await g.restart(old, key)
    button = target[0]
    if stage in ("body", "mind", "luck", "weapons") or stage in story_forms and stage != "gear":
        button, value = "edit_select", button
    if stage == "unchecked":
        return await g.edit(HERO)
    if stage == "new":
        form = await g.cmd("character create", play.choice("pulp" if g.standard else "coc7e"))
        await g.submit(form, **fields)
        await g.edit(HERO)
        return
    if live.has("~Reopen"):
        await g.submit(await g.press(live, "~Reopen"), feed=feed, **fields)
    elif live.has(button):
        result = await g.press(live, button, value="credit_rating" if stage=="credit" else value, feed=feed)
        if key == "form":
            await g.submit(result, **fields)
    else:
        editor = await g.edit(HERO)
        page = editor
        if stage in story_forms or stage in ("connection","more","weapons","add"):
            page = await rest_page(g, editor, stage)
        elif stage in ("archetype","core","navigation"):
            page = await g.press(editor, "archetype_button")
            if stage == "core":
                page = await g.press(page, "arch_select", value="beefcake")
        elif stage == "talents":
            page = await g.press(editor, "talents_button")
        elif stage in ("body","mind","luck","roll","method","values","rolled"):
            page = await characteristics(g, editor)
        elif stage in ("swap","arrange"):
            page = await g.press(await characteristics(g, editor), "arrange_button")
            if stage == "swap":
                page = await g.press(page, "pick", value=("DEX","APP" if g.standard else "CON"))
        elif stage == "preview":
            page = await g.form(await characteristics(g, editor), method+"_button", box=BUY if method=="point_buy" else QUICK[g.standard])
        elif stage in ("unchecked","review","unspent"):
            page = await g.press(editor, "finish_button")
            if stage=="unspent":
                page = await g.press(page, "finish_btn")
        elif stage in ("age","aged","occupation","search","card","choices","categories","choose","points","credit") or "-" in stage:
            page = await g.press(await g.edit(HERO), "creation_button")
            if stage == "card":
                page = await g.form(page, "search_button", query_input="Accountant")
            if stage in ("categories","choose"):
                page = await g.press(page, "picker_buttons.0")
                if stage == "choose":
                    page = await g.press(page, "category_select", value="social")
            if stage in ("points","credit") or "-" in stage:
                if not page.has("edit_select"):
                    page = await g.press(page, "step_menu", value="allocation")
                if stage.endswith("-save"):
                    page = await g.form(page, "box_buttons."+stage.split("-")[0], **fields)
        result = await g.press(page, button, value="credit_rating" if stage=="credit" else value, feed=feed)
        if key == "form":
            await g.submit(result, **fields)
    await g.edit(HERO)


for std, rule in enumerate(("pulp","7e")):
    for method in ("manual","roll","quick_fire","point_buy"):
        if method == "point_buy" and not std:
            continue
        for stage, *target in draft_cuts(method, std):
            case(f"R.panels.draft.{method}.{stage}.{rule}", f"Restart at {stage} during {method} creation ({rule}).",
                 r_draft, method, stage, target, std=bool(std))


# Less common branches use D's manual draft so that the saved choices are the only variables.
async def draft_branch(g, path, mode, target):
    replacements = {"interest": {"add_button": "skill_select", "edit_button": "box_buttons.interest"},
                    "archetype": {"edit_button": "box_buttons.archetype"},
                    "arch-spec": {"add_buttons.0": "skill_select"}, "package": {"edit_button": "box_button"}}
    target = (replacements.get(mode, {}).get(target[0], target[0]), *target[1:])
    args = (mode, True) if mode == "interest" and target[0] == "skill_select" else (mode,)
    old, key, value, feed, fields = await pause_sheet(g, path, args, *target)
    live = await g.restart(old, key)
    if live.has("~Reopen"):
        await g.submit(await g.press(live, "~Reopen"), feed=feed, **fields)
    elif live.has(key):
        await g.press(live, key, value=value, feed=feed)
    else:
        page = await g.edit(HERO)
        if mode == "campaign":
            await g.press(await g.press(page, "campaign_button"), key, value=value)
        elif mode == "options":
            await g.press(await g.press(page, "pulp_options_button"), key)
        elif mode == "reconcile":
            await g.press(await g.press(page, "finish_button"), key, value=value)
        elif mode == "talent":
            choices = await g.press(page, "talents_button")
            if choices.has("take_button"):
                cleared = await g.press(choices, 0, value=())
                pending = await g.press(cleared, 1, value=ticked(cleared, 1, "Lore"))
                lore = await g.press(pending, "take_button")
            else:
                choices = await g.press(choices, "~Talent choices")
                lore = await g.press(choices, 0, value="lore")
            await g.form(lore, emoji(lore, "✏️"), **fields)
        elif mode == "random":
            await g.press(await g.press(page, "talents_button"), key, feed=feed)
        else:
            page = await g.press(await g.edit(HERO), "creation_button")
            if mode == "interest" and key != "form":
                page = await g.press(page, emoji(page, "🎯"))
                page = await g.form(page, emoji(page, "🔎"), query_input="Navigate")
            elif mode == "specialization":
                page = await g.press(page, emoji(page, "🎯"))
                page = await g.form(page, emoji(page, "🔎"), query_input="Language")
                page = await g.press(page, "skill_select", value="language_foreign")
            elif mode == "choice-spec":
                page = await g.press(page, "picker_buttons.0")
                page = await g.form(page, emoji(page, "🔎"), query_input="Language")
                page = await g.press(page, "skill_select", value="language_foreign")
            elif mode == "arch-spec":
                page = await g.press(page, emoji(page, "🔎"))
                page = await g.form(page, emoji(page, "🔎"), query_input="Fighting")
            elif mode in ("package","mythos"):
                page = await g.press(page, emoji(page, "🎖️"))
                if mode=="mythos":
                    value = "mythos"
            if page.has(target[0]):
                result = await g.press(page, target[0], value=value, feed=feed)
                if key=="form":
                    await g.submit(result, **fields)
    await g.edit(HERO)


for path, mode, target, rules in (
    (draft, "rules", ("confirm_button",), (False,True)),
    (draft, "campaign", ("campaign_select",), (False,True)),
    (draft, "homebrew", ("custom_button",1,True), (False,True)),
    (draft, "interest", ("add_button",), (False,True)),
    (draft, "interest", ("edit_button",1,True), (False,True)),
    (draft, "specialization", ("type_button",1,True), (False,True)),
    (draft, "package", ("pick",), (False,True)),
    (draft, "package", ("edit_button",), (False,True)),
    (draft, "package", ("edit_button",1,True), (False,True)),
    (draft, "mythos", ("pick",1,True), (False,True)),
    (draft, "reconcile", ("reconcile_select",), (False,True)),
    (draft, "age", ("age_buttons.ag_btn_age",1,True), (True,)),
    (draft, "age", ("age_buttons.ag_btn_split",1,True), (True,)),
    (draft, "age", ("age_buttons.ag_btn_save",), (True,)),
    (draft, "age", (0,), (True,)),
    (draft, "random", ("random_button",), (False,)),
    (draft, "talent", (1,2,True), (False,)),
    (draft, "archetype", ("edit_button",1,True), (False,)),
    (extras, "options", ("low_button",), (False,)),
    (extras, "reroll", ("roll_button",2), (False,True)),
    (extras, "new-core", ("reroll_button",), (False,)),
    (extras, "skip", ("age_buttons.ag_btn_undo_confirm",), (True,)),
    (special, "choice-spec", ("type_button",1,True), (False,True)),
    (special, "multi", ("form_buttons.0",1,True), (False,True)),
    (special, "radio", ("form_buttons.0",1,True), (False,True)),
    (special, "package-spec", ("add_buttons.0",), (False,True)),
    (special, "arch-spec", ("add_buttons.0",), (False,)),
):
    for std in rules:
        leaf = str(target[0]) + (".form" if len(target)==3 else "")
        case(f"R.panels.draft.extra.{mode}.{leaf}.{'7e' if std else 'pulp'}",
             f"Restart in the {mode} branch at {leaf}.", draft_branch, path, mode, target, std=std)


if __name__ == "__main__":
    asyncio.run(run())
