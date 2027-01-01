"""The Call of Cthulhu adapter: its harness (tools/replay/replay.py), fixtures, facts, inventory and casebook."""
from contextlib import contextmanager
import importlib
import importlib.util
import itertools
import os
from pathlib import Path
import re
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

if __package__:
    from . import coc_controls, balances_coc, casebook, facts_coc, games, inventory_coc, offline_game, references_coc
else:
    import coc_controls
    import balances_coc
    import casebook
    import facts_coc
    import games
    import inventory_coc
    import offline_game
    import references_coc

HERE = Path(__file__).resolve().parent
NAME, LABEL = "coc", "Call of Cthulhu"
PART_SIZE = 90  # Campaign creation cases take several Console presses per rule edit.
ID_START = 10000
CASE_PREFIX = ""
UI = ("apps.discord_bot.", "engine.discord.")              # where controls are built
PACKAGES = ("engine.", "cocbot.", "apps.discord_bot.")     # whose exceptions count as refusals
HANDLES = {"roll": "roll", "campaign": "campaign", "investigator": "hero"}
ACTIONS = True
FOUR_WAYS = False    # whole-game enforcement waits for the other groups
CONTROL_GROUPS = coc_controls
QUESTIONS = (
    "rules/campaign_rules//consequences/False/",
    "editor/editor//archive/False/archive", "sheet/delete//delete/False/delete:",
    "editor/editor//finish/False/finish", "editor/editor//roll/False/roll",
    *(f"section_remove/remove//remove/False/change:{section}"
      for section in ("weapons", "gear", "talents")),
)
# Recovery still reads these stored kinds even when no current screen asks them.
OLD_ROLL_QUESTIONS = ("tick", "push")
OLD_EDITOR_QUESTIONS = ("sheet.finish", "sheet.roll")
facts = facts_coc
Balances = balances_coc.Balances
links = references_coc.Links
check_reference = facts_coc.project_reference


def compound_ids(original):
    """Keep an adjustment's extra command and posts outside the normal scenario sequence."""
    return itertools.count(99000000), original + 90000000


def open_tree(root, install):
    sys.modules["dotenv"] = None
    for name in tuple(os.environ):
        if name.startswith("COC_") or name in ("DISCORD_TOKEN", "DISCORD_GUILD_ID"):
            del os.environ[name]
    os.environ["COC_DISCORD_GIVE"] = "1"
    spec = importlib.util.spec_from_file_location("offline_replay", HERE.parent / "replay/replay.py")
    r = importlib.util.module_from_spec(spec)
    install(r)      # the clock reads the harness's instant from its first line on
    spec.loader.exec_module(r)
    # Duplicate names can trigger a member lookup during autocomplete.
    # Exercise the client's offline fallback without starting HTTP.
    r.GameBot.fetch_user = AsyncMock(side_effect=OSError("offline"))
    r.sheet_pdf = importlib.import_module("cocbot.export.sheet_pdf")
    r.sheet_pdf.fill = forbid_blank
    # A report includes the checkout's Git revision even on identical code: the engine's (update 9), or an older
    # tree's in the game.
    for name in ("engine.version", "cocbot.bug_reports"):
        if importlib.util.find_spec(name) and hasattr(importlib.import_module(name), "bot_version"):
            importlib.import_module(name).bot_version = lambda root: "123456789abc"
    r.age = importlib.import_module("cocbot.characters.age")
    r.generation = importlib.import_module("cocbot.mechanics.generation")
    r.pulp_views = r.bot_module("pulp_creation_views")
    r.announcer = r.bot_module("announcer")
    r.i18n = importlib.import_module("engine.text.i18n")
    r.preferences = importlib.import_module("engine.text.preferences")
    r.neutral = importlib.import_module("engine.text.neutral")
    r.questions_store = importlib.import_module("cocbot.campaigns.questions")
    # The waiting list left questions.py for waiting.py; an older tree still has it in questions.py.
    r.waiting_store = (importlib.import_module("cocbot.campaigns.waiting")
                       if importlib.util.find_spec("cocbot.campaigns.waiting") else r.questions_store)
    r.day = importlib.import_module("cocbot.campaigns.sanity_day")
    r.horrors = importlib.import_module("cocbot.campaigns.sanity_used")
    r.tough = importlib.import_module("cocbot.pulp.tough_guy")
    r.runs = importlib.import_module("cocbot.pulp.runs")
    r.rules = importlib.import_module("cocbot.campaigns.rules")
    r.conscious = importlib.import_module("cocbot.pulp.conscious")
    r.help = importlib.import_module("cocbot.campaigns.self_help")
    r.therapy = importlib.import_module("cocbot.pulp.psychoanalysis")
    if getattr(r, "host", None):
        # The next round reuses the file path, player IDs and event numbers.
        # These screen preferences live only until a process restart.
        points = r.bot_module("point_forms")
        r.client_registries = [points._SHOW_ALL]
        if hasattr(points, "_MODE"):  # older trees also remembered Add versus Set
            r.client_registries.append(points._MODE)
        for stem, name in (("combat_views", "damage_posts"), ("wound_followups", "wound_posts"),
                           ("roll_views", "public_rolls"), ("sanity_day_views", "int_posts")):
            module = r.bot_module(stem)
            registry = getattr(module, r.bot_attribute(module, name), None)
            if registry is not None:
                r.client_registries.append(registry)
    return r


def forbid_blank(*args, **kwargs):
    raise RuntimeError("offline proof does not open blank sheet files")


async def registration():
    r = offline_game.harness()
    bot = r.GameBot(db_path=":memory:")
    bot.login = bot.connect = bot.http.request = AsyncMock(side_effect=RuntimeError("offline"))
    bot.tree.sync = AsyncMock(return_value=[])
    try:
        await bot.setup_hook()
        bot.tree.sync.assert_awaited_once_with()
        return bot.tree
    finally:
        await bot.close()


def header(r):
    folder = r.host.paths[NAME].parent / "sheets" if getattr(r, "host", None) else r.source / "data/sheets"
    sheets = sorted(name for name in r.sheet_pdf.SHEET_FILES.values()
                    if (folder / name).is_file())
    return dict(blank_sheets=sheets)


def cases(r, exclusions=()):
    return casebook.selected([*r.cases, *casebook.discover(belongs=games.claimed(CASE_PREFIX))], exclusions)


def spec(name, standard, zh):
    spec = dict(scenario=name, standard=bool(standard), language="zh" if zh else "en",
                sheets=name[0] in "DEFGR", recovery=name.startswith("R."))
    if name[0].islower():
        spec.update(added=True, sheets=True, recovery=True)
    spec["fixture"] = "zh-standard" if zh and standard else spec["language"]
    return spec


def absent(g, group, number):
    """Keep an intentional miss below every allocated number, including on a shifted replay."""
    if group == "roll" and 0 < number < ID_START:
        return not g.db.execute("SELECT 1 FROM tests WHERE test_id=?", (number,)).fetchone()
    return False


def classes(r):
    return r.Game, r.SheetGame


def inventory(root, tree, r):
    inv = inventory_coc.build(root, tree, r)
    # "question" already records the stored kinds and their status transitions (facts_coc).
    for name in QUESTIONS:
        inv.add("confirmation", name, "tools/proof/game_coc.py")
        inv.items["confirmation"][name]["uses"] = 1
    for kind in ("draft.pick", "sheet.step", "sheet.finish", "sheet.package", "sheet.age"):
        if kind not in inv.items["question"]:
            raise ValueError(f"missing creation question writer: {kind}")
    for kind in (*OLD_ROLL_QUESTIONS, *OLD_EDITOR_QUESTIONS):
        if kind not in inv.items["question"]:  # keep the live writer's source where one remains
            inv.add("question", kind, "tools/proof/game_coc.py")
            inv.items["question"][kind]["uses"] = 1
    return inv


def actor(r, label):
    return {"keeper": r.K, "assistant": r.A}.get(label, label)


async def interrupted(*args, **kw):
    pass


async def restart(g):
    r = g.r
    if isinstance(g, r.SheetGame):
        # Reuse client shutdown and cache clearance. The tape
        # determines whether ready runs alone or with a press.
        with patch.object(g, "act", interrupted):
            await g.restart()
    elif getattr(r, "host", None):
        await r.host.restart(g)
    else:
        previous = g.bot
        g.bot = await r.offline_bot(previous.db_path)
        await previous.close()


def tolerate(r, name, g, exc, emit):
    """The closed bill deliberately has no next action. Compare the entire last edition again as an absence assertion."""
    if not isinstance(exc, r.Missing) or name != "A.psychic.hp-dead" or g.n != 4:
        return False
    emit(dict(scenario=name, step=5, actor="hero", language=g.lang, input=dict(
        inspect=g.line["messages"][-1]["post"], channel=g.ch, guild=r.play.GUILD),
        messages=g.reader.ids.text(g.line["messages"]), dice=[], facts=g.reader.read()))
    return True


@contextmanager
def randomness(r):
    """These modules construct fresh generators instead of using the dice singleton."""
    rng = SimpleNamespace(Random=r.game_dice.current_rng)
    with patch.object(r.generation, "random", rng), patch.object(r.age, "random", rng), \
            patch.object(r.pulp_views, "make_rng", r.game_dice.current_rng):
        yield


def suggestion(ids, option, choice):
    label, value = choice.name, choice.value
    group = {"investigator": "hero", "campaign": "campaign", "occupation": "occupation"}.get(option)
    if group and str(value).isdecimal():
        label = re.sub(r"\(#(\d+)\)$", lambda m: f"(#⟨{ids.get(group, m[1])}⟩)", label)
        value = ids.get(group, value)
    elif option == "weapon" and re.fullmatch(r"w\d+", str(value)):
        value = ids.get("weapon", value[1:])
    return dict(label=label, value=value)


class Setup:
    """Intercept the three direct fixture writes in the reference scripts."""
    def __init__(self, game, db):
        self.game, self.db = game, db

    def __getattr__(self, key):
        return getattr(self.db, key)

    def execute(self, sql, args=()):
        if sql.startswith(("UPDATE investigators SET hp_current=?", "UPDATE coc_sheets SET hp_current=?")):
            self.game.setup.append(["hp", args[0]])
        elif sql.startswith("INSERT INTO investigator_talents(") and "'psychic_power'" in sql:
            self.game.setup.append(["power", sql.split("'")[-2]])
        elif sql.startswith("INSERT INTO investigator_weapons "):
            if "Empty" not in args:  # empty_gun records its own owner and capacity
                self.game.setup.append(["weapon", "Heavy pistol", "Handgun", "3D10"])
        return self.db.execute(sql, args)


def prepare(g, instructions):
    if instructions and instructions[0][0] == "housekeeping":
        from cases._housekeeping import prepare
        return prepare(g, instructions[0][1])
    r = g.r
    # A named fixture is already on the tape. Its internal writes must
    # not also become legacy HP and weapon instructions for the main cast.
    db = g.db.db if isinstance(g.db, Setup) else g.db
    for op, *args in instructions:
        if op == "hp":
            r.fixture_hp(g.db, args[0], g.iid[r.P])
            g.db.commit()
        elif op == "power":
            g.db.execute("INSERT INTO investigator_talents(investigator_id,talent_key,kind,source,note) "
                         "VALUES (?, 'psychic_power','pulp','award',?)", (g.iid[r.P], args[0]))
            g.db.commit()
        elif op == "campaign_draft":
            service = r.InvestigatorService(g.db)
            hero = service.create(g.uid(r.P), args[0], ruleset="pulp", creation_campaign_id=g.cid)
            service.set_characteristics(g.uid(r.P), hero.id, dict(r.play.FULL, CON=55, SIZ=65))
        elif op == "creation_talent":
            g.db.execute("INSERT INTO investigator_talents(investigator_id,talent_key,kind,source) "
                         "VALUES (?, ?, 'pulp', 'creation')", (g.iid[r.P], args[0]))
            g.db.commit()
        elif op == "empty_gun":
            r.SheetRestService(g.db).add_weapon(g.uid(r.P), g.iid[r.P], name="Empty", skill="Handgun",
                                                damage="1D10", ammo="0", ammo_capacity=args[0])
        elif op == "weapon":
            r.SheetRestService(g.db).add_weapon(g.uid(r.E), g.iid[r.E], name=args[0], skill=args[1], damage=args[2])
        elif op in ("talent", "skill"):
            getattr(r.Game, op)(g, *args)
        elif op == "recipient_language":
            from engine.text.preferences import set_language
            set_language(db, *args)
            db.commit()
        elif op == "reserves":
            inv = r.InvestigatorService(db)
            for seat in ("hero", "peer", "third"):
                uid = g.uid(seat)
                inv.create(uid, "Spare " + g.name[seat], ruleset="coc7e" if g.standard else "pulp")
        elif op == "unfinished_talent":
            from cocbot.pulp.service import PulpService
            actor = g.uid(r.P)
            inv = r.InvestigatorService(db).find(actor, r.HERO)
            PulpService(db).set_creation_talents(actor, inv.id, ["keen_vision", args[0]])
        elif op == "second_patient":
            r.fixture_hp(db, 8, g.iid["third"])
            db.commit()
        elif op == "crowded_cast":
            # Same ready, invited characters as the 7e fixture, enough for page two.
            inv, svc = r.InvestigatorService(db), r.CampaignService(db)
            names = args[0] if args else [f"Guest {n}" for n in range(24)]
            for n, name in enumerate(names):
                user = 919191910000000000 + n
                iid = inv.create(user, name, ruleset="coc7e").id
                inv.set_characteristics(user, iid, r.play.FULL)
                inv.finalize(user, iid)
                svc.invite(r.K, g.cid, user)
                svc.join(user, g.cid, iid)
        elif op == "long_roll_numbers":
            # Bilingual recovery instructions wrap at 80 characters. Exercise
            # the wrapped layout with distinct long IDs in both replay modes.
            if not g.db.execute("UPDATE sqlite_sequence SET seq=seq+10000 WHERE name='tests'").rowcount:
                g.db.execute("INSERT INTO sqlite_sequence VALUES('tests',10000)")
            g.db.commit()
        elif op == "drop_unused":
            importlib.import_module("cocbot.specializations").drop_unused(g.db)
            g.db.commit()
        elif op == "modern_game":
            r.CampaignService(g.db).set_rules(r.K, g.cid, modern_game=args[0])
        elif op == "failure_ticks":
            r.CampaignService(g.db).set_rules(r.K, g.cid, improvement_on="failure")
        elif op == "old_roll_question":
            version, number = g.db.execute("SELECT state_version,roll_id FROM rolls ORDER BY roll_id DESC LIMIT 1").fetchone()
            snapshot = dict(data=dict(version=version), prompt=None, premises=None, sets=None, amounts=None)
            r.questions_store.ask(g.db, args[0], snapshot, "opener", user=g.uid(r.P), campaign=g.cid,
                                  investigator=g.iid[r.P], roll=number)
            g.db.commit()
        elif op == "relink":
            svc = r.CampaignService(g.db)
            svc.unlink_channel(r.K, g.cid, args[0])
            svc.create(r.K, "Other", args[0], r.play.GUILD)
        elif op == "end_payment":
            tg = importlib.import_module("cocbot.pulp.tough_guy")
            iid = g.iid[r.P]
            tg.end(db, g.uid(r.P), g.cid, iid, tg.open_payment(db, g.cid, iid).event)
        elif op == "age_questions":
            g.db.execute("UPDATE question_records SET asked_at='2025-01-01T00:00:00.000Z' WHERE status='open'")
            g.db.commit()
        else:
            raise ValueError(f"unknown fixture {op}")


def _old_catalogue(custom, view):
    """The weapons list before update 12 tagged every control and its search form screen:catalogue:<channel>:<hero>::
    (docs/code/stored-names.md). The candidate's picker ID gives the channel, the hero and the random suffix."""
    controls = importlib.import_module("engine.discord.controls")
    _, _, channel, hero, _, suffix = controls.bare(custom).split(":")
    return controls.stamped(f"screen:catalogue:{channel}:{hero}::{suffix}")


def _old_check(custom, view, *, kind):
    controls = importlib.import_module("engine.discord.controls")
    suffix = "a5" * 16
    if kind == "plain":
        return controls.stamped(suffix)
    if kind == "numbered":
        return controls.stamped(f"roll:{view.roll_id}:{suffix}")
    path = getattr(view, "parent", view).db_path
    with importlib.import_module("engine.storage.connection").get_conn(path) as tx:
        number, = tx.execute("SELECT max(question_id) FROM questions WHERE kind=?", (kind,)).fetchone()
    return controls.stamped(f"question:{number}:{suffix}")


def _old_roll(custom, view):
    """The text-only Luck correction had no footer and put the number on plain buttons."""
    controls = importlib.import_module("engine.discord.controls")
    return controls.stamped(f"roll:{view.roll_id}:" + "a5" * 16)


def _old_console(custom, view=None):
    """Before the range was stored, a waiting button had the same tag as its panel."""
    from uuid import uuid4
    controls = importlib.import_module("engine.discord.controls")
    _, _, _, channel, campaign, hero, _ = controls.bare(custom).split(":")
    address = f"screen:console:{int(channel, 16)}:{int(hero, 16)}:{int(campaign, 16)}:{uuid4().hex}"
    return controls.stamped(address[:controls.BARE_LIMIT])


def _old_history(custom, view):
    from uuid import uuid4
    controls = importlib.import_module("engine.discord.controls")
    p = view.place
    address = f"screen:history:{p.channel or 0}:{p.character or 0}:{p.campaign}:{uuid4().hex}"
    return controls.stamped(address[:controls.BARE_LIMIT])


def _old_collection(custom, view, detail=""):
    controls = importlib.import_module("engine.discord.controls")
    _, _, channel, _, _, suffix = controls.bare(custom).split(":")
    return controls.stamped(f"screen:list:{channel}:0:{detail}:{suffix}")


def _old_delete(custom, view):
    controls = importlib.import_module("engine.discord.controls")
    button = importlib.import_module("engine.table.confirmation").Button.decode("c" + controls.bare(custom)[1:])
    return controls.stamped(f"screen:delete:{button.channel}:{button.target}::abcd1234")


def _old_editor(custom, view):
    controls = importlib.import_module("engine.discord.controls")
    _, _, channel, hero, hint, suffix = controls.bare(custom).split(":")
    page = ("edit", "backstory", "story")[int(hint.split(".")[1])]
    return controls.stamped(f"screen:{page}:{channel}:{hero}::{suffix}")


def _old_weapons(custom, view):
    controls = importlib.import_module("engine.discord.controls")
    _, _, channel, hero, detail, suffix = controls.bare(custom).split(":")
    row = detail.split(".")[3]
    return controls.stamped(f"screen:weapons:{channel}:{hero}:{row if row != '0' else ''}:{suffix}")


def _old_contest(custom, view):
    controls = importlib.import_module("engine.discord.controls")
    kind, number, _ = controls.bare(custom).split(":")
    if kind == "ja":
        owner = view.found.__self__ if hasattr(view, "found") else view
        kind, number = "fight_back", owner.prompt.data["roll"]
    return controls.stamped(f"{kind}:{number}:" + "a5" * 16)


def _old_damage(custom, view):
    controls = importlib.import_module("engine.discord.controls")
    _, key, choice = controls.bare(custom).split(":")
    suffix = f"{2 * int(key) + int(choice == 'apply'):032x}"
    return controls.stamped(f"question:{key}:{suffix}")


def _old_table(custom, view):
    controls = importlib.import_module("engine.discord.controls")
    _, key, choice = controls.bare(custom).split(":")
    suffix = f"{2 * int(key) + int(choice in ('take', 'kill')):032x}"
    if choice == "talent" or hasattr(view, "on_submit"):
        return controls.stamped(suffix)
    return controls.stamped(f"question:{key}:" + ("picked" if choice == "picked" else suffix))


# ID shapes older versions drew, by name, for driver.Actions.dead's legacy presses.
LEGACY = {"attack.menu": lambda custom, view: importlib.import_module("engine.discord.controls").stamped("a5" * 16),
          "attack.search": lambda custom, view: importlib.import_module("engine.discord.controls").stamped(
              "weapon_search:" + "a5" * 16),
          "contest": _old_contest, **{"check." + kind: (lambda custom, view, k=kind: _old_check(custom, view, kind=k))
             for kind in ("plain", "numbered", *OLD_ROLL_QUESTIONS, "luck")},
          "editor": _old_editor, "roll": _old_roll, "catalogue": _old_catalogue, "console": _old_console,
          "damage": _old_damage, "table": _old_table, "history": _old_history,
          "weapons": _old_weapons, "collection.live": _old_collection,
          "collection.all": lambda custom, view: _old_collection(custom, view, "archived"),
          "collection.delete": _old_delete}


class Mixin(coc_controls.People):
    """CoC fixture helpers and the legacy adjustment command's in-step confirmation."""

    def furnish(self, channel):
        # Give the fault injector the same sender a standalone post finds via the client.
        if self.action.get("channel_failure"):
            return self.room(channel.id) if getattr(self.r, "host", None) else self.bot.get_channel(channel.id)
        return channel

    async def perform(self, who, action, feed=()):
        if fault := action.get("channel_failure"):
            result = await super().perform(who, action, feed)
            # Playback runs the recorded input without the case's assertions.
            expected = [fault]
            if retry := action.get("refuse_once"):
                expected.append(retry)
            if self.send_faults != expected:
                raise ValueError(f"expected send faults {expected}, got {self.send_faults}")
            return result
        if not action.get("sample_pdf"):
            return await super().perform(who, action, feed)
        # Exercise the command, loader, sheet projection and private file delivery.
        # Substitute only the template boundary. Never open a publisher's blank.
        command = importlib.import_module("apps.discord_bot.sheet.sheet_pdf_command")

        def sample(blank, values, font):
            data = self.r._pdf({"investigator_name": values.text["investigator_name"]})
            return self.r.sheet_pdf.FillResult(data, [], [])

        template = SimpleNamespace(**(vars(command.sp) | {"fill": sample}))
        with patch.object(command, "not_ready", return_value=None), patch.object(command, "sp", template):
            return await super().perform(who, action, feed)


    def tracks_actions(self, view):
        if any("screen:jrules:" in str(getattr(x, "custom_id", "")) for x in (view, *view.children)):
            return self.recording
        return super().tracks_actions(view)

    async def press(self, posts, key, who="hero", value=None, feed=()):
        # These menus open forms. Record the gateway's menu reset too, or the next
        # input in a long build addresses the copy from before that extra edit.
        if key == "edit_select" and isinstance(value, str) and (
                value.startswith("backstory:") or value in ("chars1", "chars2", "look", "money", "story")):
            options = posts.get(key)[2].options
            index = next(i for i, option in enumerate(options) if option.value == value)
            return await self.live_press(posts, key, index, who, feed)
        return await super().press(posts, key, who, value, feed)

    async def detail(self, who="hero", number=None):
        if number and self.db.execute("SELECT 1 FROM tests WHERE test_id=?", (number,)).fetchone():
            return await self.cmd("rolls", who=who, **self.shown(number))
        return await super().detail(who, number)

    def _partial_channel(self, cid, **kwargs):
        # Resolve persisted addresses without adding channel capabilities to unrelated screens.
        def partial(mid):
            post = self.deliveries[str(mid)]
            if post.to != "everyone" or str(post.place) != str(cid):
                raise LookupError(mid)
            return post
        return SimpleNamespace(id=cid, get_partial_message=partial)

    async def characters(self):
        # Recording and replay both create the client here. The messages
        # survive, but the new process cannot borrow any live host view.
        held = getattr(sys.modules.get("engine.discord.post_views"), "_held", None)
        if held is not None:
            held.clear()
        await super().characters()

        def channel(cid):
            async def send(*args, **kw):
                if getattr(self.r, "host", None):
                    self.r.host.sending()
                return self.r.Message(self, channel=cid).record("channel", args, kw)
            target = self.channels.get(cid, SimpleNamespace(id=cid))
            async def history(**kwargs):
                for post in self.deliveries.values():
                    if post.to == "everyone" and str(post.place) == str(cid):
                        yield SimpleNamespace(author=target.guild.me, content=post.content, id=post.id)

            target.send = send
            target.guild = SimpleNamespace(me=self.bot.user or SimpleNamespace(id=1))
            target.history = history
            target.permissions_for = lambda member: SimpleNamespace(read_message_history=True)
            return target
        if getattr(self.r, "host", None):
            self.room = channel
        else:
            self.bot.get_channel = channel
            self.bot.get_partial_messageable = self._partial_channel

    def talent(self, key):
        self.setup.append(["talent", key])
        super().talent(key)

    def skill(self, name, value):
        self.setup.append(["skill", name, value])
        super().skill(name, value)

    def empty_gun(self, capacity):
        self.setup.append(["empty_gun", capacity])
        prepare(self, self.setup[-1:])

    def relink(self, channel):
        self.setup.append(["relink", channel])
        prepare(self, self.setup[-1:])

    def age_questions(self):
        self.setup.append(["age_questions"])
        prepare(self, self.setup[-1:])

    async def legacy_prompt(self, it, kind, resume, warned=False):
        """The old campaign commands on the Masks fixture, including their real stored data.
        Use the original presenters still used by unmoved kinds, with no live callbacks."""
        panels = importlib.import_module("apps.discord_bot.posts.panels")
        recovery = importlib.import_module("apps.discord_bot.recovery.question_recovery")
        cid = self.cid
        path = self.r.host.path(self) if getattr(self.r, "host", None) else self.bot.db_path
        ctx = panels.Ctx(path, it.user.id, it.guild_id, self.lang, self.ch)
        data = dict(guild=it.guild_id)
        render = self.r.i18n.render
        if kind.startswith("sheet."):
            questions = importlib.import_module("apps.discord_bot.posts.questions")
            iid = self.iid["hero"]
            rev, = self.db.execute("SELECT rev FROM coc_sheets WHERE investigator_id=?", (iid,)).fetchone()
            data.update(rev=rev)
            if kind == "sheet.characteristics":
                data["keys"] = ["STR", "CON", "DEX", "SIZ", "APP"]
            if kind in OLD_EDITOR_QUESTIONS:
                data.update(confirm=kind.split(".")[1], in_campaign=True)
                view = panels.ConfirmView(ctx, None, None)
                view.ask(ctx.db_path, kind, "opener", investigator=iid, user=it.user.id, channel=self.ch, data=data)
                return await it.response.send_message(kind, ephemeral=True, view=view)
            view = questions.QuestionModal(title=kind)
            view.add_text("Value")
            view.ask(ctx.db_path, kind, "opener", investigator=iid, user=it.user.id, channel=self.ch, data=data)
            return await it.response.send_modal(view)
        if kind == "history":
            svc = self.r.CampaignService(self.db)
            events = (e for e in svc.history(it.user.id, cid) if e.revertible)
            event = next(e for e in events if not warned or e.kind == "condition_remove" and e.new_value)

            names = {e.investigator.id: e.investigator.name for e in svc.roster(it.user.id, cid)}
            data.update(event=event.id, names=names, start=0, prev=[])
            line = importlib.import_module("cocbot.ui.keeper_text").event_line(event, self.lang, names)
            text = render("history_confirm", self.lang, line=line)
            if warned:
                heal = next(e for e in svc.history(it.user.id, cid) if e.id == int(event.new_value))
                text += "\n" + render("fx12c_revert_heal", self.lang, new=heal.new_value, old=heal.old_value)
        elif kind != "end":
            data.update(target=self.uid("hero"), reason="Retired" if kind == "remove" else None)
        if kind == "end":
            text = render("sw_k_end_confirm", self.lang, campaign="Masks", id=cid, n=3,
                          who="**Ada**, **Erin**, **Cy**")
        elif kind == "remove":
            text = render("kp_confirm_remove_player", self.lang, campaign="Masks", user=f"<@{data['target']}>")
        elif kind == "leave":
            text = render("camp_leave_confirm", self.lang, campaign="Masks")
        view = panels.ConfirmView(ctx, None, None)
        if kind == "history":
            view.confirm_button.label = render("tr3_keeper_confirm", self.lang)
            view.ask(ctx.db_path, "console", "opener_keeper", event=event.id, campaign=cid, user=it.user.id,
                     channel=self.ch, prompt=text, data=data)
        else:
            view.ask(ctx.db_path, "campaign." + kind, "opener" if kind == "leave" else "opener_keeper",
                     campaign=cid, user=it.user.id, channel=self.ch, prompt=text, data=data)
        if resume:
            q = self.r.questions_store.get(self.db, view.question_id)
            token = recovery.restoring_question.set(q)
            try:
                view = recovery.resume(ctx.db_path, q, self.lang, None)
            finally:
                recovery.restoring_question.reset(token)
        await it.response.send_message(text, ephemeral=True, view=view)

    def typed(self, i, mode):
        """A press is a component interaction and a form a modal submission, as Discord delivers them: the shared
        screens answer a press on a private screen in place of that screen only then (replies.on_private_screen)."""
        import discord
        if not getattr(self.r, "host", None):
            self.bot.get_partial_messageable = self._partial_channel
        i.type = discord.InteractionType.modal_submit if mode == "submit" else discord.InteractionType.component

    def compound(self, command_name, kw, action):
        if not self.added and command_name == "adjust" and kw.get("mp") == "2":
            action["confirm"] = None

    async def confirm_inside(self, i, cmd, bound, options, action, normalize):
        r = self.r
        # Preserve replay's compound interaction and its request numbering.
        ids, original = self.ids, i.id
        self.ids, i.id = compound_ids(original)
        try:
            if host := getattr(r, "host", None):
                await host.slash(self, i, cmd, options)
            else:
                await cmd.callback(*bound, i, **options)
        finally:
            self.ids = ids
        if self.recording:
            self.action["confirm"] = normalize(self.address(*self.posts.get("confirm_button")))
        view, post, button = self.locate(self.action["confirm"], normalize)
        self.identify(button, "pressed")
        if self.tracks_actions(view):
            self.hits.add(("attempted", "action:" + self.control_action(view, button)))
        click = r.play.it(i.user.id, self.ch, original, post)
        click.response, click.followup = r.Response(self, click), r.Followup(self)
        if host:
            return await host.control(self, click, self.action["confirm"], view, button, {}, ())
        if await view.interaction_check(click):
            await r.as_discord(button.callback, click)


def shift(seed, uniform_width, cross_digits=False):
    """Distinct higher starting numbers in the private fixture, for renumber.py. Its sheets already cross 9999/10000."""
    if cross_digits:
        raise SystemExit("--cross-digits is the second game's probe; the first game's shift crosses 9999 for its sheets")
    def shifted(db):
        if db.execute("PRAGMA database_list").fetchone()[2]:
            raise ValueError("expected an in-memory fixture")
        tables = dict(db.execute("SELECT name,sql FROM sqlite_master WHERE type='table' ORDER BY name"))
        # Ordinary rowid allocators lack a sequence. Recreate only these empty
        # tables and their indexes before seeding, keeping all constraints.
        decisions = "question_records" if "question_records" in tables else "questions"
        for table in (decisions, "bug_reports", "sheet_outbox"):
            if "AUTOINCREMENT" in tables[table].upper():
                continue
            if db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                raise ValueError(f"expected empty {table}")
            objects = list(db.execute("SELECT sql FROM sqlite_master WHERE tbl_name=? AND type!='table' "
                                      "AND sql IS NOT NULL", (table,)))
            tables[table], count = re.subn(r"INTEGER PRIMARY KEY\b", "INTEGER PRIMARY KEY AUTOINCREMENT",
                                           tables[table], flags=re.I)
            if count != 1:
                raise ValueError(f"no unique allocator for {table}")
            db.execute(f"DROP TABLE {table}")
            db.execute(tables[table])
            for sql, in objects:
                db.execute(sql)

        numbered = [name for name, sql in tables.items() if "AUTOINCREMENT" in sql.upper()]
        db.execute("BEGIN")
        db.execute("PRAGMA defer_foreign_keys=ON")
        for i, name in enumerate(numbered, 1):
            amount = 1000 * i + 37
            # Blast receipts iterate JSON keys in decimal string order.
            # Keep the fixture's 9/10 digit boundary at 9999/10000 for the
            # identity-only check. Also support probing the display change.
            if name in ("investigators", "characters") and not uniform_width:
                amount = 9990
            key, = [c[1] for c in db.execute(f'PRAGMA table_info("{name}")') if c[5]]
            if db.execute(f'SELECT 1 FROM "{name}" LIMIT 1').fetchone():
                if name not in ("skill_defs", "occupations"):
                    raise ValueError(f"unexpected seed rows in {name}")
                db.execute(f'UPDATE "{name}" SET {key}={key}+?', (amount,))
                if name == "skill_defs":
                    for child in ("skill_def_aliases", "skill_def_i18n"):
                        db.execute(f"UPDATE {child} SET skill_id=skill_id+?", (amount,))
            if not db.execute("UPDATE sqlite_sequence SET seq=seq+? WHERE name=?", (amount, name)).rowcount:
                db.execute("INSERT INTO sqlite_sequence VALUES(?,?)", (name, amount))
        offline_game.shift_rolls(db)
        db.commit()
        print(f"Shifted {len(numbered)} tables", *numbered, flush=True)
        return seed(db)

    return shifted
