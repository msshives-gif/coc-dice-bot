"""Shared adapter helpers for single-language games using the action journal."""
from contextlib import contextmanager
import hashlib
import json
import importlib.util
from pathlib import Path

if __package__:
    from . import casebook, games, inventory, offline_game
else:
    import casebook
    import games
    import inventory
    import offline_game


def old_form(custom, view):
    """The previous page and form used a full random suffix without a route marker."""
    return custom + "0"


def content_digest(path):
    """Keep byte-level changes visible except for the checkout's newline convention."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")).hexdigest()


def header(r):
    """Fingerprint the fixture as installed, including any changes made by the harness."""
    return dict(game=r.key, content=content_digest(r.CONTENT))


def cases(prefix, r, exclusions=()):
    return casebook.selected(casebook.discover(belongs=games.claimed(prefix)), exclusions)


TABLES = {"sheet": ("characters", "character_id"), "roll": ("tests", "test_id")}


def absent(tables, g, group, number, *, problem=None):
    """An intentional miss must stay below the first allocated number under every renumbering."""
    table, key = tables[group]
    if g.db.execute(f"SELECT 1 FROM {table} WHERE {key}=?", (number,)).fetchone() is not None:
        return False
    if number >= g.r.FIRST:
        raise ValueError(problem or f"{number} names no {group} row, but a number meant to name none must be below "
                         f"{g.r.FIRST}: a renumbering could give a row that number")
    return True


def build_inventory(root, tree, r, scanner, facts, *, missing="missing text definition"):
    """Collect commands, catalogue entries and facts. Add game-specific entries before finish()."""
    inv = scanner.scan_tree(root)
    inv.commands(tree, root)
    texts = inv.items["text"]
    for key in list(texts):
        if not inventory.has_text(r, key):
            del texts[key]
    for key in r.i18n.CATALOG.keys() - texts.keys():
        raise ValueError(f"{missing} {key}")
    with r.prepared_db(r.seed) as (uri, _), facts.readonly(uri, r) as db:
        facts.describe(inv, root, facts.schema(db))
        inventory.check_writers(db, inv)
    return inv


def open_table(key, hooks, install):
    path = Path(__file__).with_name("offline_table.py")
    spec = importlib.util.spec_from_file_location("offline_" + key, path)
    r = importlib.util.module_from_spec(spec)
    r.shift_rolls = offline_game.shift_rolls
    r.key, r.packages, r.hooks, r.harness = key, games.GAMES, hooks, r
    adapter = games.load(key)
    r.discord_ids = lambda: games.ids(adapter)
    install(r)
    spec.loader.exec_module(r)
    prepared = r.prepared_db

    @contextmanager
    def scenario(*args, **kwargs):
        with prepared(*args, **kwargs) as pair:
            try:
                yield pair
            finally:
                restore_fixture(r)

    r.prepared_db = scenario
    return r


def persist_fixture(r, data):
    """Boot the same invented tables on either side of a case's restart."""
    if not hasattr(r, "original_fixture"):
        r.original_fixture = r.CONTENT.read_bytes()
    r.CONTENT.write_text(json.dumps(data), encoding="utf8")


def restore_fixture(r):
    if hasattr(r, "original_fixture"):
        r.CONTENT.write_bytes(r.original_fixture)
        del r.original_fixture


class links:
    """Every link in this game's facts is a handle when it is read. Nothing waits for the step's end."""
    def __init__(self, raw):
        pass

    def resolve(self, facts):
        return facts


async def registration():
    r = offline_game.harness()
    with r.prepared_db(r.seed) as (uri, _):
        bot = await r.offline_bot(uri)
        try:
            return bot.tree
        finally:
            await bot.close()


def spec(name, standard, zh):
    if standard or zh:
        raise ValueError(f"{name}: this game has one ruleset and one language")
    return dict(scenario=name, standard=False, language="en", sheets=False, recovery=True, added=True, fixture="en")


def classes(r):
    return r.Game, r.Game


def actor(r, label):
    return label


async def restart(g):
    """The tape decides whether the ready event runs alone or with a press on an old post."""
    if getattr(g.r, "host", None):
        await g.r.host.restart(g)
        g.live.clear()
        return
    uri = g.bot.db_path
    await g.bot.close()
    g.live.clear()
    g.bot = await g.r.offline_bot(uri)


def tolerate(r, name, g, exc, emit):
    return False


@contextmanager
def randomness(r):
    yield     # every die comes from the engine's dice, which each step feeds


class Setup:
    def __init__(self, game, db):
        self.game, self.db = game, db

    def __getattr__(self, key):
        return getattr(self.db, key)


class Mixin:
    async def legacy_prompt(self, it, kind, sheet, campaign, section=None):
        """Rebuild a stale sheet interaction with no live view, using this run's numbers."""
        import discord
        from engine.discord import recovery, sheet_navigation, sheet_viewer

        self.typed(it, "press" if kind == "edit" else "submit")
        if kind == "edit":
            item = discord.ui.Button(label="Edit")
            view = discord.ui.View().add_item(item)
            it.data = {"component_type": 2}
        else:
            view = item = discord.ui.Modal(title="Change")
            it.data = {"components": [{"type": 1, "components": [
                {"type": 4, "custom_id": "name", "value": "Bramble"}]}]}
        place = sheet_viewer.Place(*section) if section else None
        ids = self.reader.ids.raw
        sheet_navigation.tag(view, it, kind, ids[sheet], 0, place, campaign=ids[campaign])
        it.data["custom_id"] = item.custom_id
        route = recovery.route(item.custom_id)
        assert it.type in route.takes
        await route.answer(it, item.custom_id)

    def typed(self, i, mode):
        """A press is a component interaction and a form a modal submission, as Discord delivers them: the shared
        screens answer a press on a private screen in place of that screen only then (replies.on_private_screen)."""
        import discord
        i.type = discord.InteractionType.modal_submit if mode == "submit" else discord.InteractionType.component

    def furnish(self, channel):
        """A located channel can still post and edit, as Discord's channel object can."""
        if not getattr(self.r, "host", None):
            self.bot.get_channel = self.channels.get
            self.bot.get_partial_messageable = self.room
        room = self.room(channel.id)
        channel.send, channel.get_partial_message = room.send, room.get_partial_message
        return channel

    async def pick(self, posts, value, who="hero", feed=()):
        """Choose an option by its value, in whichever menu of the post offers it (the picker has two)."""
        for view, msg in reversed(posts.views):
            for item in getattr(view, "children", ()):
                if hasattr(item, "options") and any(o.value == value for o in item.options):
                    return await self.click((view, msg, item), "menu", who, value, feed)
        raise self.r.Missing(f"no menu offers {value}")

    async def fill(self, posts, *values, who="hero", feed=()):
        """Answer a form's fields in order, as a person types them."""
        return await self.submit(posts, who=who, feed=feed, **{f"#{i}": v for i, v in enumerate(values)})


def shift(seed, uniform_width, cross_digits=False, *, sections_with_ids):
    """Each allocated table starts elsewhere in its four-digit range (offline_table.number_ranges), so every stored
    number differs and keeps its width. Two probes, each reported, never a gate on its own:
    --uniform-width moves every start to six digits, for displays whose layout depends on a number's length;
    --cross-digits starts each section table five rows below a different power of ten (9995, 99995, …), so a
    scenario with several rows crosses a digit boundary inside one table, for anything ordered by text."""
    def shifted(db):
        if db.execute("PRAGMA database_list").fetchone()[2]:
            raise ValueError("expected an in-memory fixture")
        rows = db.execute("SELECT name, seq FROM sqlite_sequence ORDER BY name").fetchall()
        sections = 0
        for i, (name, seq) in enumerate(rows, 1):
            if db.execute(f'SELECT 1 FROM "{name}" LIMIT 1').fetchone():
                raise ValueError(f"unexpected seed rows in {name}")
            if cross_digits and name in sections_with_ids:
                sections += 1
                value = 10 ** (3 + sections) - 6
            elif uniform_width:
                value = seq + 100000
            else:
                value = seq + 401 + i
            db.execute("UPDATE sqlite_sequence SET seq=? WHERE name=?", (value, name))
        offline_game.shift_rolls(db)
        db.commit()
        print(f"Shifted {len(rows)} tables", *(name for name, _ in rows), flush=True)
        return seed(db)
    return shifted
