"""Pleatworks commands and their offline Discord exercise, in their own interpreter."""
import asyncio
from dataclasses import replace
from datetime import timedelta
from itertools import count
import logging
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, patch

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]
from tools.packages import RULES
for package in ("apps", *RULES):
    sys.modules[package] = None

import discord
from helpers import fixed_database_path
from fakes import all_rows, fake_interaction, fake_thread, on_private_button, set_input
from engine.game import Commands, Game, Schema, Texts
from engine.launch import choose


def temporary_connection(conn, path):
    conn.execute("PRAGMA synchronous = OFF")


root = Path(sys.argv[1])
(root / "settings").write_text("DISCORD_TOKEN=offline\nPLEAT_APPLICATION_ID=837\n", encoding="utf8")
(root / "001_pleats.sql").write_text("""
    CREATE TABLE hems (id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER, fringe TEXT, trim TEXT, sewn INTEGER);
    CREATE TABLE tucks (id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER, colour TEXT, pressed INTEGER DEFAULT 0);
""", encoding="utf8")
entries = {"tucked": ("Tucked",), "sheets_value": ("Thread",),
           "choose_thread": ("Pick one thread.",), "no_trim": ("No trim.",),
           "tuck_flat": ("Already flat.",), "keep_spool": ("Keep this spool.",)}
game = Game(
    key="pleats", title="Pleatworks", env_prefix="PLEAT_", env_file=str(root / "settings"),
    data_dir=str(root), db_default=str(root / "shelf.db"), first_migration="001_pleats.sql",
    variants={"tucked": "tucked"}, default_variant="tucked", roles={"gm": "tucked", "hand": "tucked"},
    gm_roles=("gm",), adjust_digits=2,
    commands=Commands((), ("__main__:register",), dead_press="__main__:unknown"),
    texts=Texts({"en": "English"}, "__main__:entries"),
    schema=Schema((str(root), "engine/schema"), functions=("__main__:temporary_connection",)),
    # The shared screens one by one, as a game moving onto them does; the second game names the families.
    operations=("sheet_list", "sheet_view", "sheet_edit", "confirm", "pick_screens", "sheet_storage", "write_test",
                "steps", "step_entry", "step_start", "step_delete", "step_finish"),
    sheet_starts=("tucked", 100, "tucked", "tucked", "sheets_value"),
    creation_steps="__main__:order", step_view="__main__:panel",
    load_content=None, read_values="__main__:values", rules_in_force="__main__:rules",
    start_sheet="__main__:start", copy_sheet="__main__:copy", forget_sheet="__main__:forget",
    make_change="__main__:edit", sheet_forms="__main__:forms", value_list="__main__:definitions",
    creation_state="__main__:state", finish_sheet="__main__:finish", tell="__main__:tell",
    name_of="__main__:name", sheet_view="__main__:page", restore_screen="__main__:restore",
    sheet_storage="__main__:storage", read_result="__main__:read_result",
    pick_list="__main__:shelf", pick_card="__main__:label",
)
rolling = sys.argv[2:] == ["rolls"]


def post_controls(tx, test):
    if test.id == 1 and test.version == 1:
        return (discord.ui.Button(label="Pattern", custom_id="pattern:1"),)
    return ()


explicit = sys.argv[2:] == ["frame"]
if explicit:
    entries = {key: (*value, value[0]) for key, value in entries.items()}
    entries["wrap_return"] = ("Use Sheet to return.", "选择“角色卡”返回。")
    game = replace(game, operations=("steps", "sheet_list", "sheet_view", "confirm", "sheet_storage"),
                   texts=replace(game.texts, languages={"en": "English", "zh": "中文"}),
                   commands=replace(game.commands, open_draft="step_screens:open_draft",
                                    build_text="step_screens:build_text"),
                   creation_state=None, finish_sheet=None, start_sheet=None, forget_sheet=None,
                   pick_list=None, pick_card=None)
# A game that only shows its sheets: the page and nothing that writes, chosen like any game before anything loads.
WRITERS = ("creation_steps", "step_view", "start_sheet", "copy_sheet", "forget_sheet", "make_change", "finish_sheet", "creation_state", "sheet_forms",
           "value_list", "name_of", "tell", "pick_list", "pick_card", "sheet_storage", "read_result")
viewing = sys.argv[2:] == ["view"]
if viewing:
    game = replace(game, operations=("sheet_view",), **dict.fromkeys(WRITERS, None))
if rolling:
    names = ("read_values", "resolve_subject", "suggest_subjects", "check_options",
             "start_test", "read_result", "show_result", "offers_for", "answer", "answer_with", "touches")
    game = replace(game, operations=(*game.operations, "roll_screens"),
                   commands=replace(game.commands, free=("roll_screen_game:register",),
                                    post_controls="__main__:post_controls"),
                   **{name: "roll_screen_game:" + name for name in names})
choose(game)

from engine.discord import (
    announcer, sheet_receipts, channels, interactions, picker, pick_sources, recovery, replies, sheets,
    sheet_navigation, sheet_questions, sheet_viewer,
)
from engine.discord.bot import GameBot
from engine.discord.controls import bare, stamped
from engine.storage.generation import BARE_LIMIT
from engine.storage.channel_links import linked_channel
from engine.storage.connection import get_conn
from engine.storage.requests import prune
from engine.storage.migrate import migrate
from engine.table import audience, contracts as c, prompts, steps
from engine.storage import campaigns
from engine.table.confirmation import Button
from engine.table.journal import Line
from engine.table.records import Action, Expect, Made, Need, Outcome, Result, Rules
from engine.text import neutral
from engine.text.i18n import Msg, render
from engine.errors import CharacterError
from engine.text.preferences import language_from_locale
import arranged_screens
import roll_screen_game
import step_screens
import tick_screens

USER, CHANNEL = 2**64-1, 2**64-2
DB = str(root / "shelf.db")
requests = count(8429)
restored = []
shows = []
draws = []
missed = []
viewers = []
changes = []
posts = []
faults = {}
raises = TestCase().assertRaisesRegex


def unknown(bot, it):
    missed.append(it.id)


def rules(tx, campaign, character):
    return Rules({}, 38)


def storage():
    return (c.Storage("hems", "owner", ("fringe", "trim"), True, True),)


def forms():
    return (c.Form("pleat", faults.get("pleat", "draft"), (c.FormField("fringe", "Leave bare"), c.FormField("trim", "No trim"))),
            c.Form("tuck", "section", (c.FormField("colour", "Undyed"),)))


def definitions():
    return (c.Definition("fringe", "text"), c.Definition("trim", "counter", entry="signed"),
            c.Definition("colour", "text", many=True))


def name(tx, kind, key, owner, viewer, place):
    return {"pleat": "Pleat", "fringe": "Fringe", "tuck": "Tuck", "colour": "Colour"}.get(key)


def tucks(tx, character):
    return tx.execute("SELECT id, colour, pressed FROM tucks WHERE owner=? ORDER BY id", (character,)).fetchall()


def values(tx, character, keys, viewer, place, purpose):
    rev, fringe, trim = tx.execute("SELECT revision, fringe, trim FROM characters JOIN hems ON hems.owner=character_id "
                                    "WHERE character_id=?", (character,)).fetchone()
    if purpose == "edit":
        assert tx._conn.in_transaction
        assert keys in (("fringe", "trim"), ("colour",)) and place == "private"
    if purpose in faults:
        return faults[purpose]
    rows = tuple(c.Value("colour", colour, colour, rev, row) for row, colour, _ in tucks(tx, character))
    return c.Values(rev, (c.Value("fringe", fringe, fringe, rev), c.Value("trim", trim, trim, rev),
                          c.Value("colour", None, None, rev), *rows))


def flat(pressed):
    """While faults["flat"] is set a tuck pressed once is flat: its Press is greyed and a press refused."""
    return bool(faults.get("flat")) and pressed >= 1


def tuck(call, change):
    """A section's writes: a typed row, its removal after a question, and one row action."""
    revise = "UPDATE characters SET revision=revision+1 WHERE character_id=?"
    if change.kind in ("remove", "press"):
        assert change.data["section"] == "tucks"
        row = change.data["row"]
        found = call.tx.execute("SELECT pressed FROM tucks WHERE id=? AND owner=?", (row, call.character)).fetchone()
        if not found:
            return Outcome("refused", why="No such tuck.")
        if change.kind == "press" and flat(found[0]):
            return Outcome("refused", Msg("tuck_flat"))
        if change.kind == "remove" and not call.confirmed:
            return Outcome("needs", need=Need(("unpick",), f"Unpick tuck {row}?", {"row": row}))
        if change.kind == "remove":
            call.tx.execute("DELETE FROM tucks WHERE id=?", (row,))
        else:
            call.tx.execute("UPDATE tucks SET pressed=pressed+1 WHERE id=?", (row,))
    else:
        edit, = change.fields
        if edit.row is None:
            row = call.tx.execute("INSERT INTO tucks(owner, colour) VALUES (?, ?)",
                                  (call.character, edit.value)).lastrowid
        else:
            row = edit.row
            call.tx.execute("UPDATE tucks SET colour=? WHERE id=? AND owner=?", (edit.value, row, call.character))
    call.tx.execute(revise, (call.character,))
    call.journal.event("tuck", call.character, lines=(Line("tuck", None, change.kind, row=row),))
    return Outcome("done", redraw=(f"sheet:{call.character}", f"row:{row}"))


def start(call, name, variant):
    if faults.get("ask") and not call.confirmed:
        return Outcome("needs", need=Need(("trim",), "Start?", {}))
    call.tx.execute("INSERT INTO hems(owner, fringe, trim, sewn) VALUES (?, 'baste', 'ruffle', 0)", (call.character,))
    return Outcome("done")


def copy(call, source, target):
    if faults.get("ask") and not call.confirmed:
        return Outcome("needs", need=Need(("trim",), "Copy?", {}))
    old, = call.tx.execute("SELECT id FROM hems WHERE owner=?", (source,)).fetchone()
    new = call.tx.execute("INSERT INTO hems(owner, fringe, trim, sewn) SELECT ?, fringe, trim, sewn FROM hems "
                          "WHERE owner=?", (target, source)).lastrowid
    return Outcome("done", made=Made(rows={"hems": {old: new}}))


def forget(call, character):
    assert call.confirmed
    call.tx.execute("DELETE FROM hems WHERE owner=?", (character,))
    return Outcome("done", redraw=("list",))


SHELF = {f"reel-{n}": (f"Reel {n} {fibre}", fibre) for n, fibre in
         zip(range(1, 61), ("cotton", "silk", "linen") * 20)}


def shelf(tx, key, character, viewer):
    """The picker's list: 60 reels in three fibres, as the game orders them."""
    if key == "skeins":
        return tick_screens.skeins(tx, character, viewer)
    assert key == "reels" and place_ok(tx, character, viewer)
    tail = " · wound on a wide spool" * 4 if faults.get("long") else ""
    entries = tuple(c.Entry(k, label, f"{len(label)} turns{tail}", fibre, words="spindle" if k == "reel-7" else "",
                            disabled="tangled" if faults.get("tangled") and k == "reel-3" else "")
                    for k, (label, fibre) in SHELF.items())
    fibres = (("silk", "Silk"), ("cotton", "Cotton"), ("linen", "Linen"))
    fibres += tuple((f"f{n}", f"Fibre {n}") for n in range(22)) if faults.get("fibres") else ()
    hidden = dict(hidden=(c.Entry("reel-99", "Reel 99 wool", "", "cotton"),), hidden_note="Wool is put away.") \
        if faults.get("hidden") else {}
    return c.Picks(entries, fibres, "The shelf", "Dusty." + " Dusty." * (220 if faults.get("wordy") else 0), **hidden)


def place_ok(tx, character, viewer):
    return viewer.character == character


def label(tx, key, entry, character, viewer):
    found = SHELF.get(entry)
    lines = None if found is None else (f"**{found[0]}**", f"Fibre: {found[1]}")
    if lines and faults.get("prefill"):
        return c.Card(lines, form=("tuck", found[1]))
    if lines and faults.get("actions"):     # a card with a button of its own, red, greyed while the reel is stiff
        return c.Card(lines, (("take", ""), ("unwind", "Unwind")), ("unwind",) if faults.get("stiff") else (),
                      ("unwind",))
    return lines


# A screen of the game's own (a bench) that opens the picker on the same list: its own revision, writer and screens.
def bench_revision(tx, character):
    return tx.execute("SELECT count(*) FROM tucks WHERE owner=?", (character,)).fetchone()[0]


TAKEN = []      # the revisions the bench's take was told, in order


def bench_revision_now(character):
    with get_conn(DB) as tx:
        return bench_revision(tx, character)


def bench_take(tx, viewer, entry, kind, revision):
    TAKEN.append(revision)
    if faults.get("tangled") and entry == "reel-3":
        raise CharacterError("Tangled.")
    tx.execute("INSERT INTO tucks(owner, colour) VALUES (?, ?)", (viewer.character, f"{kind}:{SHELF[entry][0]}"))
    return f"{kind} {SHELF[entry][0]}"


async def bench_taken(it, character, result):
    await replies.screen(it, f"On the bench: {result}")


async def bench_back(it, character):
    await replies.screen(it, "The bench.")


async def bench_typed(it, character):
    await replies.screen(it, "Typed on the bench.")


picker.host(pick_sources.Host("bench", "reels", bench_revision, bench_take, bench_taken, bench_back, bench_typed))


def take(call, change):
    found = SHELF.get(change.data["entry"])
    if change.data["list"] != "reels" or found is None:
        return Outcome("refused", why="No such reel.")
    row = call.tx.execute("INSERT INTO tucks(owner, colour) VALUES (?, ?)", (call.character, found[0])).lastrowid
    call.tx.execute("UPDATE characters SET revision=revision+1 WHERE character_id=?", (call.character,))
    call.journal.event("tuck", call.character, lines=(Line("tuck", None, "take", row=row),))
    return Outcome("done", redraw=(f"sheet:{call.character}", f"row:{row}"))


def edit(call, change):
    if change.kind == "step" and not change.fields:
        field = "fringe" if change.data["control"] == "large" else change.data["step"]
        change = replace(change, fields=(c.Edit(field, "set", change.data["choice"] or "thread"),))
    if change.kind == "take":
        return take(call, change)
    if change.kind in ("remove", "press") or change.data.get("form") == "tuck":
        return tuck(call, change)
    if change.kind == "tack":
        if faults.get("blocked"):
            return Outcome("refused", Msg("tuck_flat"))
        if not call.confirmed:
            return Outcome("needs", need=Need(("pin",), "Tack?", {}))
        call.journal.event("tack", change.target)
        return Outcome("done")
    old, prior = call.tx.execute("SELECT fringe, trim FROM hems WHERE owner=?", (call.character,)).fetchone()
    changes.append(change.fields)
    fields = {e.key: e for e in change.fields}
    fringe = fields.get("fringe", c.Edit("fringe", "set", old))
    trim = fields.get("trim", c.Edit("trim", "set", prior))
    if "trim" in fields:
        assert trim.value
    if fringe.value == "knot" and not call.confirmed:
        return Outcome("needs", need=Need(("snag",), f"Tie {old}?", {"was": old}))
    call.tx.execute("UPDATE hems SET fringe=?, trim=? WHERE owner=?", (fringe.value, trim.value, call.character))
    call.tx.execute("UPDATE characters SET revision=revision+1 WHERE character_id=?", (call.character,))
    call.journal.event("pleat", call.character, lines=(Line("fringe", old, fringe.value),))
    return Outcome("done", redraw=(f"sheet:{call.character}",))


def state(tx, character):
    fringe, trim, sewn = tx.execute("SELECT fringe, trim, sewn FROM hems WHERE owner=?", (character,)).fetchone()
    if sewn:
        return c.Creation(("sew",), None)
    length = len(fringe + trim)
    need = Need(("kink", "curl"), f"Kink and curl over {length} loops?", {"loops": length})
    return c.Creation((), "sew", need=need)


def finish(call):
    current = state(call.tx, call.character)
    if current.next is None:
        return Outcome("refused", why="Already sewn.")
    if call.confirmed is None:
        return Outcome("needs", need=current.need)
    assert call.confirmed.need == current.need
    call.tx.execute("UPDATE hems SET sewn=1 WHERE owner=?", (call.character,))
    call.tx.execute("UPDATE characters SET revision=revision+1 WHERE character_id=?", (call.character,))
    return Outcome("done")


def page(tx, character, key, viewer, place):
    if faults.get("page") == "blank":
        return c.Page("", (), (" ",), "", ())
    if faults.get("page") == "malformed":
        return c.Page("Hem", (), "wrong", "", ())
    if faults.get("page"):
        raise ValueError("Cannot draw")
    assert place == "private" and viewer.character == character
    row, fringe, trim, sewn = tx.execute("SELECT id, fringe, trim, sewn FROM hems WHERE owner=?", (character,)).fetchone()
    sections = ()
    pages = ("edge", *faults.get("pages", ()), "seam")
    if key == "seam":
        rows = tuple(c.Row(n, colour, f"pressed {pressed}", (("press", "Press"),), (f"{colour} thread",),
                           greyed=("press",) * flat(pressed))
                     for n, colour, pressed in tucks(tx, character))
        sections = (c.Section("tucks", "Tucks", rows, "tuck", "No tucks.", "Add", "Unpick", pick="reels",
                              pick_label="From the shelf", full="The box is full." if faults.get("full") else "",
                              **(dict(buttons=(("tack", "Tack"),), greyed=("tack",)) if faults.get("flat") else {})),)
    return c.Page(f"Hem {row}", (("Fringe", fringe),), (trim, "Sewn" if sewn else "Loose"),
                  key or "edge", pages, sections, tone=faults.get("tone", ""))


def restore(tx, key, hint, viewer, place):
    restored.append((key, viewer.character, hint))
    return c.Screen(faults.get("redirect", key), {"index": int(hint)})


def weave(call):
    draws.append(call.request)
    number = call.journal.reserve("twist", "Swirl")
    call.journal.reading(number, call.dice(1, 43), (), (), source="thrown")
    call.journal.event("thread", call.character)
    return Outcome("done")


def read_result(tx, record, now, sides):
    return Result(record.id, record.version, True, "woven", False, (), record.history[-1].record)


def tell(tx, result, viewer, place):
    viewers.append(viewer)
    if "tell" in faults:
        if faults["tell"] == "raise":
            raise ValueError("Cannot tell")
        return faults["tell"]
    if result.status == "refused":
        assert place == "refusal"
        return ()
    assert viewer.user == str(USER)
    if result.tests:
        assert tx.execute("SELECT 1 FROM tests JOIN receipts USING(request) WHERE test_id=?", result.tests).fetchone()
        shows.append(place)
        return ("Hidden stitch" if place == "private" else "Posted stitch",)
    if place == "channel":
        if faults.get("announce"):
            return ("Tacked",)
        # The table sees a pressed tuck, whether a command or a button pressed it; the rest is the presser's.
        pressed = any('"press"' in lines for lines, in tx.execute(
            f"SELECT lines FROM events WHERE event_id IN ({','.join('?' * len(result.events))})", result.events))
        return ("Pressed in public",) if pressed else ()
    if "withdrawn" in result.redraw:
        return ("Withdrawn",)
    return ("Stitched",)


def register(bot):
    sheet_questions.register_change(bot, "tack")

    @bot.tree.command(name="tack", description="Tack cloth")
    async def tack(interaction, number: int):
        await sheets.change(interaction, c.Change("tack", number, (), ""))

    @bot.tree.command(name="unfold", description="Unfold cloth")
    async def unfold(interaction):
        await sheets.start(interaction, "Batiste", "tucked", limit=2)

    @bot.tree.command(name="folds", description="Find cloth")
    async def folds(interaction):
        await sheets.collection(interaction)

    @bot.tree.command(name="double", description="Double cloth")
    async def double(interaction, number: int):
        await sheets.copy(interaction, number, "Voile", limit=2)

    @bot.tree.command(name="twirl", description="Twirl cloth")
    async def twirl(interaction, number: int):
        await interactions.perform(interaction, Action("twirl", number), weave, public=True)


def query(sql):
    with get_conn(DB) as tx:
        return [tuple(row) for row in tx.execute(sql)]


def saved():
    return query("SELECT id, fringe, trim, sewn, revision FROM hems JOIN characters ON hems.owner=character_id"), \
        query("SELECT request FROM receipts ORDER BY request")


async def boot():
    bot = GameBot(DB)
    bot._connection.user = SimpleNamespace(id=837)
    bot.http.request = AsyncMock(side_effect=AssertionError("offline"))
    bot.tree.sync = AsyncMock(return_value=[])
    await bot.setup_hook()
    await bot.on_ready()
    bot.http.request.assert_not_awaited()
    return bot


def interaction(bot, user=USER, channel=CHANNEL, request=None):
    it = fake_interaction(user)
    it.id = request or next(requests)
    it.client, it.channel_id = bot, channel
    it.channel = fake_thread(channel, None)
    return it


def answer(it):
    (method, args, options), = it.response.calls
    if method == "defer":
        if options.get("ephemeral") and it.edited:
            page, = it.edited
            return page["content"], page.get("view")
        (args, options), = it.followup.calls
        assert options["ephemeral"]
        return args[0], options.get("view")
    if method == "edit_message":
        assert it.message.flags.ephemeral
        return options["content"], options.get("view")
    if method == "send_modal":
        return args[0]
    if method == "send_message" and not options.get("ephemeral") and it.followup.calls:
        posts.append(args[0])  # the table's post; the presser's screen follows privately
        (args, options), = it.followup.calls
        assert options["ephemeral"]
        return args[0], options.get("view")
    assert method == "send_message" and options["ephemeral"]
    return args[0], options.get("view")


def button(view, label):
    item, = [item for item in view.children if getattr(item, "label", None) == label]
    assert len(bare(item.custom_id)) <= BARE_LIMIT
    return item


async def press(bot, view, label, **kwargs):
    it = interaction(bot, **kwargs)
    if label in ("Confirm", "Cancel"):
        on_private_button(it, button(view, label))
    if await view.interaction_check(it):
        await button(view, label).callback(it)
    return answer(it)


async def command(bot, key, *args, **kwargs):
    it = interaction(bot, **kwargs)
    await bot.tree.get_command(key).callback(it, *args)
    return answer(it)


async def reject_old(bot, users, channel, buttons, form):
    """Exercise the original posts against occupied sheet, test and contest numbers."""
    with get_conn(DB) as conn:
        before = all_rows(conn)
        for user in users:
            for custom in (*buttons, form.custom_id):
                for prefix in ("", "!zz"):
                    it = interaction(bot, user, channel)
                    it.type = (discord.InteractionType.modal_submit if custom == form.custom_id
                               else discord.InteractionType.component)
                    it.data = dict(custom_id=prefix + bare(custom), component_type=2)
                    bot.dispatch("interaction", it)
                    await asyncio.gather(*recovery._TASKS)
                    assert answer(it) == (neutral.ENGLISH["control_expired"], None)
                    assert not missed and not it.followup.calls
        assert all_rows(conn) == before


async def stale(bot, custom, *, modal=False, source=None, **kwargs):
    it = interaction(bot, **kwargs)
    if source:
        on_private_button(it, button(source, "Confirm"))
    it.type = discord.InteractionType.modal_submit if modal else discord.InteractionType.component
    it.data = {"custom_id": stamped(custom), "component_type": 2}
    bot.dispatch("interaction", it)
    await asyncio.gather(*recovery._TASKS)
    assert not missed
    return answer(it)


async def submit(bot, modal, fringe, trim, request=None):
    for (_, _, control), value in zip(modal.inputs, (fringe, trim)):
        set_input(control, value)
    it = interaction(bot, request=request)
    await modal.on_submit(it)
    return answer(it)


async def refused(bot, both=False):
    it = interaction(bot)
    attempts = []
    send = it.response.send_message

    async def refuse(*args, **kwargs):
        attempts.append(kwargs.get("ephemeral", False))
        if both:
            raise discord.Forbidden(SimpleNamespace(status=403, reason="closed"), "closed")
        if not kwargs.get("ephemeral"):
            raise PermissionError("closed")
        return await send(*args, **kwargs)

    it.response.send_message = refuse
    await bot.tree.get_command("twirl").callback(it, 1)
    assert attempts == ([False, True, True] if both else [False, True]) and shows[-2:] == ["channel", "private"]
    assert draws.count(str(it.id)) == 1
    assert query(f"SELECT test_id FROM tests WHERE request='{it.id}'") == [(len(draws),)]
    if not both:
        assert answer(it)[0].splitlines() == ["I couldn’t post here. Here’s your private copy of roll #1.",
                                              "Hidden stitch"]


class Log(logging.Handler):
    def __init__(self):
        super().__init__()
        self.seen = []

    def emit(self, record):
        self.seen.append(record.getMessage())


async def boundaries(bot, view, listing, form):
    for show in (sheets.show, sheets.edit):
        it = interaction(bot, user=753)
        if show is sheets.edit:
            await show(it, 1, "pleat")
            assert "available" in answer(it)[0]
        else:       # someone else's sheet, and a number that names none: the same answer, nothing told apart
            await show(it, 1)
            other = interaction(bot, user=753)
            await show(other, 999)
            assert answer(it) == answer(other) == ("This is no longer available.", None), (answer(it), answer(other))
    for wrong, word in ((dict(user=753), "Only the person who opened this can use it."), (dict(channel=827), "channel")):
        live = interaction(bot, **wrong)
        assert not await view.interaction_check(live)
        assert word in answer(live)[0]
        assert word in (await stale(bot, listing.children[0].custom_id, **wrong))[0]
        # Give the other user authority on the current sheet, but no right to this open form.
        with get_conn(DB) as tx, tx:
            tx.execute("UPDATE characters SET owner=?", (str(wrong.get("user", USER)),))
        before = saved()
        it = interaction(bot, **wrong)
        await form.on_submit(it)
        assert word in answer(it)[0] and saved() == before
        with get_conn(DB) as tx, tx:
            tx.execute("UPDATE characters SET owner=?", (str(USER),))
    with raises(ValueError, "only a character"):
        await sheets.change(interaction(bot), c.Change("tack", 1, (), "spill"))
    huge = Button("delete", 2**63, "", None, str(USER), str(CHANNEL), 2**32-1, bytes(12), 1)
    with raises(ValueError, "target"):
        huge.encode()
    # The wire format cannot carry this target. Exercise the recovery check independently.
    with patch.object(Button, "decode", return_value=huge):
        assert "available" in (await stale(bot, "x:delete::invalid"))[0]
    parts = view.children[0].custom_id.split(":")
    parts[5] = "ab"
    for position, invalid in ((1, "jform"), (2, "+7"), (3, "+1"), (3, "01"), (3, "0"),
                              (4, f"{USER}.000000000"), (4, f"{USER}.+1"), (5, "")):
        altered = parts.copy()
        altered[position] = invalid
        assert "available" in (await stale(bot, ":".join(altered)))[0]
    assert "available" in (await stale(bot, form.custom_id))[0]
    assert "available" in (await stale(bot, view.children[0].custom_id, modal=True))[0]
    assert not restored
    for purpose in ("edit", "rule"):
        for bad in (None, 42, c.Values(False, ()), c.Values(49, ()), c.Values(0, (None,))):
            faults[purpose] = bad
            with raises(ValueError, "read_values"):
                if purpose == "edit":
                    await sheets.edit(interaction(bot), 1, "pleat")
                else:
                    await sheets.delete(interaction(bot), 1)
        del faults[purpose]
    faults["page"] = "blank"
    it = interaction(bot)
    await sheets.show(it, 1)
    assert answer(it) == ("This is no longer available.", None)
    faults.clear()
    it = interaction(bot)
    send = it.response.send_message

    async def private_only(*args, **kwargs):
        if not kwargs.get("ephemeral"):
            raise PermissionError("blocked")
        return await send(*args, **kwargs)

    it.response.send_message = private_only
    await announcer.run(it, announcer.post, it, "Ribbon")
    assert answer(it)[0].endswith("\nRibbon")


async def delivery_errors(bot, log):
    # This is a pre-commit thread error, separate from the silent successful fallback.
    it = interaction(bot)
    await announcer.run(it, replies.reply_error, it, PermissionError("blocked"), DB)
    assert "reply" in answer(it)[0]
    for bad in ("raise", None, 27, "   ", (), (9,)):
        faults["tell"] = bad
        it = interaction(bot)
        result = await interactions.perform(it, Action("weave", 2), weave, public=True)
        assert f"/rolls number:{result.tests[0]}" in answer(it)[0]
        assert str(it.id) in log.seen[-1]
    faults["tell"] = "  "
    it = interaction(bot)
    await sheets.copy(it, 2, "Blank", limit=20)
    assert answer(it)[0].startswith("Saved") and str(it.id) in log.seen[-1]
    faults["tell"] = "One line"
    it = interaction(bot)
    await interactions.perform(it, Action("weave", 2), weave)
    assert answer(it)[0] == "One line"
    faults.clear()
    for error in (TimeoutError, OSError):
        it = interaction(bot)
        send = it.response.send_message

        async def reject(*args, **kwargs):
            if not kwargs.get("ephemeral"):
                raise error()
            return await send(*args, **kwargs)

        it.response.send_message = reject
        outcome = await interactions.perform(it, Action("weave", 2), weave, public=True)
        assert f"private copy of roll #{outcome.tests[0]}" in answer(it)[0]
    for bad in ("broken", "malformed"):
        faults["page"] = bad
        it = interaction(bot)
        await sheets.copy(it, 2, bad, limit=20)
        assert answer(it)[0].startswith("Saved") and str(it.id) in log.seen[-1]
    faults.clear()
    _, prompt = await command(bot, "tack", 2)
    it = interaction(bot)
    it.message = SimpleNamespace(flags=SimpleNamespace(ephemeral=True))
    it.response.edit_message = AsyncMock(side_effect=discord.Forbidden(SimpleNamespace(status=403, reason="gone"), "gone"))
    await button(prompt, "Confirm").callback(it)
    # The prompt is gone: the outcome and the redrawn screen come as a new private message, not a bare "Saved."
    text, view = answer(it)
    assert text != "Saved." and view is not None and str(it.id) in log.seen[-1], (text, log.seen[-1:])


async def decision_orders(bot, log):
    faults["ask"] = True
    confirmations = []
    for creating in (True, False):
        it = interaction(bot)
        if creating:
            await sheets.start(it, "Mesh", "tucked", limit=20)
        else:
            await sheets.copy(it, 2, "Braid", limit=20)
        _, view = answer(it)
        confirmations.append(button(view, "Confirm").custom_id)
        text, _ = await press(bot, view, "Confirm")
        after = saved()
        assert "Stitched" in text
        assert (await press(bot, view, "Confirm"))[0] == text and saved() == after
        assert "already" in (await press(bot, view, "Cancel"))[0]
        if creating:
            number, = query("SELECT character_id FROM characters WHERE name='Mesh'")[0]
    faults.clear()
    with get_conn(DB) as tx, tx:
        tx.execute("UPDATE hems SET trim='-4' WHERE owner=?", (number,))
    it = interaction(bot)
    await sheets.edit(it, number, "pleat")
    modal = answer(it)
    signed = modal.children[1].component
    assert not signed.default and signed.placeholder == (
        "Now -4. A number sets it. Use + or - to change it, or =-8 to set it to -8.")
    before = saved(), len(changes)
    set_input(signed, "+3")
    text, controls = await submit(bot, modal, "baste", "")
    assert controls and "-4" in text and (saved(), len(changes)) == before
    for fringe, trim, expected in (("cord", "", (c.Edit("fringe", "set", "cord"),)),
                                   ("cord", "=-8", (c.Edit("trim", "set", "-8"),)),
                                   ("cord", "-2", (c.Edit("trim", "subtract", "2"),)),
                                   ("cord", "+8", (c.Edit("trim", "add", "8"),)),
                                   ("cord", "8", (c.Edit("trim", "set", "8"),)),
                                   ("", "", (c.Edit("fringe", "clear", ""),))):
        it = interaction(bot)
        await sheets.edit(it, number, "pleat")
        await submit(bot, answer(it), fringe, trim)
        assert changes[-1] == expected
    need = Need(("snag",), "Weave?", {})

    def ask(call):
        return weave(call) if call.confirmed else Outcome("needs", need=need)

    it = interaction(bot)
    await interactions.perform(it, Action("wave", 2), ask, preview=lambda ctx: (Expect(), need), public=True)
    _, view = answer(it)
    confirmed = interaction(bot)
    confirmations.append(button(view, "Confirm").custom_id)
    confirmed.message = SimpleNamespace(flags=SimpleNamespace(ephemeral=True))
    confirmed.channel.send = AsyncMock()
    before = len(draws)
    result = await button(view, "Confirm").callback(confirmed)
    assert result.status == "done"
    assert confirmed.response.calls == [("edit_message", (), {"content": f"Saved roll #{result.tests[0]}.", "view": None})]
    assert not confirmed.followup.calls and confirmed.channel.send.await_count == 1
    assert confirmed.channel.send.await_args.args == ("Posted stitch",)
    assert "reference" not in confirmed.channel.send.await_args.kwargs
    repeated = interaction(bot)
    assert (await button(view, "Confirm").callback(repeated)).status == "replayed"
    assert answer(repeated)[0] == "Hidden stitch" and len(draws) == before + 1
    assert "already" in (await press(bot, view, "Cancel"))[0]
    private = interaction(bot)
    private.message = confirmed.message
    private.channel.send = AsyncMock()
    await interactions.perform(private, Action("wave", 2), weave, public=True)
    assert private.response.is_done() and not private.followup.calls
    assert private.channel.send.await_args.args == ("Posted stitch",)
    it = interaction(bot)
    await interactions.perform(it, Action("wave", 2), ask, preview=lambda ctx: (Expect(), need), public=True)
    _, lost = answer(it)
    restart = await boot()
    snapshot = saved()
    again, _ = await stale(restart, button(lost, "Confirm").custom_id)
    assert again == "This screen timed out or the bot restarted. Nothing was saved by this press.\nPlease start again."
    for code in confirmations:
        replay, _ = await stale(restart, code)
        assert "Stitched" in replay or "Hidden stitch" in replay
        assert saved() == snapshot
    await restart.close()

    refused_edit = discord.Forbidden(SimpleNamespace(status=403, reason="gone"), "gone")
    cancel = interaction(bot)
    on_private_button(cancel, button(lost, "Cancel"))
    cancel.response.edit_message = AsyncMock(side_effect=refused_edit)
    await button(lost, "Cancel").callback(cancel)
    assert cancel.response.edit_message.await_count == 2
    # The Cancel is kept; its answer comes anew, saying the old buttons are to be ignored.
    assert answer(cancel) == ("I couldn’t remove the buttons. Ignore the old Confirm button.\nCancelled.", None)
    cancelled = saved()     # the Cancel is kept, as a receipt, though its prompt could not be closed
    assert cancelled[0] == snapshot[0] and cancelled[1] == sorted([*snapshot[1], (str(cancel.id),)])
    retry = interaction(bot, request=cancel.id)     # the same press delivered again, after settlement
    retry.message = cancel.message
    await button(lost, "Cancel").callback(retry)
    assert retry.response.calls[0][0] == "send_message"
    assert answer(retry) == ("This was already cancelled.", None)
    assert (await press(bot, lost, "Cancel"))[0] == "This was already cancelled."   # another press: said so
    assert (await press(bot, lost, "Confirm"))[0] == "This was already cancelled." and saved() == cancelled

    for failure, blocked in ((refused_edit, False), (TimeoutError(), False), (refused_edit, True)):
        it = interaction(bot)
        await interactions.perform(it, Action("wave", 2), ask, preview=lambda ctx: (Expect(), need), public=True)
        _, view = answer(it)
        it = interaction(bot)
        it.message = SimpleNamespace(flags=SimpleNamespace(ephemeral=True))
        it.response.edit_message = AsyncMock(side_effect=failure)
        it.channel.send = AsyncMock(side_effect=PermissionError())
        if blocked:
            send = it.followup.send

            async def only_private(*args, **kwargs):
                if not kwargs.get("ephemeral"):
                    raise PermissionError("closed")
                return await send(*args, **kwargs)

            it.followup.send = only_private
        before = len(draws)
        result = await button(view, "Confirm").callback(it)
        assert result.status == "done" and len(draws) == before + 1
        assert answer(it)[0] == f"Saved roll #{result.tests[0]}." and str(it.id) in log.seen[-1]
        (args, options), = it.followup.calls
        if blocked:
            assert options["ephemeral"] and "couldn’t post" in args[0] and "Hidden stitch" in args[0]
        else:
            assert not options.get("ephemeral") and args == ("Posted stitch",)


async def type_into(bot, form, value):
    set_input(form.inputs[0][2], value)
    it = interaction(bot)
    await form.on_submit(it)
    return answer(it)


def pick(view):
    select, = [item for item in view.children if isinstance(item, discord.ui.Select)]
    return select


async def confirmed_section(bot, number):
    """An acknowledged private action, a changed quote and a failed public announcement."""
    async def question():
        it = interaction(bot)
        place = sheet_viewer.Place("seam", "tucks", defer_private=True)
        await sheets.change(it, c.Change("tack", number, (), ""), screen=place)
        assert it.response.calls[0][0] == "defer"
        return button(answer(it)[1], "Confirm")

    yes = await question()
    faults["blocked"] = True
    it = on_private_button(interaction(bot), yes)
    await yes.callback(it)
    assert it.edited[0]["content"].startswith("Already flat.")
    faults.clear()
    yes = await question()
    faults["announce"] = True
    it = on_private_button(interaction(bot), yes)
    it.message.id = 409
    send = it.followup.send

    async def only_private(*args, **kwargs):
        if not kwargs.get("ephemeral"):
            raise discord.Forbidden(SimpleNamespace(status=403, reason="blocked"), "blocked")
        return await send(*args, **kwargs)

    it.channel = SimpleNamespace(id=it.channel_id, send=only_private)
    it.followup.send = only_private
    # Both delivery and its fallback must recheck the link through sheet_receipts.
    with patch.object(sheet_receipts, "guard_link", wraps=sheet_receipts.guard_link) as guard:
        async with replies.host_lock(it):
            task = asyncio.create_task(yes.callback(it))
            await asyncio.sleep(0)
            assert it.response.calls[0][0] == "defer" and not task.done()
        await asyncio.wait_for(task, 5)
        assert guard.call_count >= 2
    assert it.edited[0]["content"].startswith("Stitched")
    (notice, _), = it.followup.calls
    assert "Saved" in notice[0] and "Stitched" not in notice[0]
    faults.clear()


async def sections(bot, number):
    """A page's rows: add, select, edit, a row action, removal after a question, and a restart in between."""
    it = interaction(bot)
    await sheets.show(it, number, index=1)
    text, page = answer(it)
    assert "**Tucks**\nNo tucks." in text, text
    text, rows = await press(bot, page, "Tucks")
    assert "No tucks." in text and [b.label for b in rows.children] == ["Add", "From the shelf", "View sheet"]
    for colour in ("indigo", "ochre"):
        form = await press(bot, rows, "Add")
        assert form.inputs[0][2].default is None and form.title == "Tuck"
        text, rows = await type_into(bot, form, colour)
        assert text.startswith("Stitched") and f"▸ #" in text and colour in text.split("▸")[1], text
    (first,), (second,) = query(f"SELECT id FROM tucks WHERE owner={number} ORDER BY id")
    # The number tells two rows apart in the select.
    assert [o.label for o in pick(rows).options] == [f"#{first} indigo", f"#{second} ochre"] and pick(rows).options[1].default
    ochre = rows

    async def choose(view, row):
        it = interaction(bot)
        pick(view)._values = [str(row)]
        await pick(view).callback(it)
        return answer(it)

    text, rows = await choose(rows, first)
    assert f"▸ #{first} indigo" in text
    form = await press(bot, rows, "Edit")
    assert form.inputs[0][2].default == "indigo"
    text, rows = await type_into(bot, form, "teal")
    assert f"▸ #{first} teal · pressed 0" in text
    text, rows = await press(bot, rows, "Press")
    assert f"▸ #{first} teal · pressed 1\nteal thread" in text and "ochre thread" not in text
    # The game tells the table about a press: it is posted, and the presser gets the screen back.
    assert posts[-1] == "Pressed in public" and len(posts) == 1, posts
    # A press holds only for the sheet its message showed. Two at once are one.
    before = saved()
    text, _ = await press(bot, ochre, "Press")
    assert text.startswith("Something changed.") and f"▸ #{second} ochre · pressed 0" in text and saved() == before
    await asyncio.gather(press(bot, rows, "Press"), press(bot, rows, "Press"))
    assert query(f"SELECT pressed FROM tucks WHERE id={first}") == [(2,)]
    old_form = await press(bot, rows, "Edit")
    with get_conn(DB) as tx, tx:
        tx.execute("DELETE FROM tucks WHERE id=?", (second,))
    text, _ = await press(bot, ochre, "Edit")
    assert text.startswith("This is no longer available.\n") and "ochre" not in text
    # The sheet gains a page before this one. The section is still found, live and after a restart.
    faults["pages"] = ("lining",)
    assert "**Tucks**" in (await press(bot, rows, "Press"))[0]
    restart = await boot()
    text, view = await stale(restart, button(rows, "Press").custom_id)
    assert text.startswith("This screen timed out or the bot restarted. Nothing was saved by this press.\nPlease start again.\n")
    assert f"▸ #{first} teal" in text and button(view, "Press"), (text, button(rows, "Back").custom_id)
    it = interaction(restart)
    it.type = discord.InteractionType.component
    it.data = {"custom_id": stamped(pick(rows).custom_id), "component_type": 3, "values": [str(first)]}
    restart.dispatch("interaction", it)
    await asyncio.gather(*recovery._TASKS)
    assert f"▸ #{first} teal" in answer(it)[0]
    again, view = await stale(restart, old_form.custom_id, modal=True)
    assert again.startswith("This screen timed out or the bot restarted. Nothing was saved by this press.\nEnter it again.") and "**Tucks**" in again and view
    text, ask = await press(restart, view, "Unpick")
    assert text == f"Unpick tuck {first}?"
    text, rows = await press(restart, ask, "Confirm")
    assert text.startswith("Stitched") and "No tucks." in text
    assert not query(f"SELECT 1 FROM tucks WHERE owner={number}")
    faults.clear()
    await confirmed_section(restart, number)
    # Past ten windows a new row can still be reached, and so can the highest row number after a restart.
    with get_conn(DB) as tx, tx:
        tx.executemany("INSERT INTO tucks(owner, colour) VALUES (?, 'puce')", [(number,)]*250)
    text, rows = await type_into(restart, await press(restart, rows, "Add"), "plum")
    assert "▸ #" in text and "plum · pressed 0" in text and "11/11" in text
    # From the private screen itself: the table gets its post, and the screen pressed shows its new state in
    # place, not in a second message under the old one.
    it = interaction(restart)
    it.type, it.message = discord.InteractionType.component, SimpleNamespace(flags=SimpleNamespace(ephemeral=True))
    await button(rows, "Press").callback(it)
    assert [call[0] for call in it.response.calls] == ["defer"] and it.followup.calls[-1][0][0] == "Pressed in public"
    assert len(it.edited) == 1 and "plum · pressed 1" in it.edited[0]["content"], (it.followup.calls, it.edited)
    rows = it.edited[0]["view"]
    # Where the post went decides where the screen goes: never onto a public message, always once, privately.
    gone = discord.HTTPException(SimpleNamespace(status=500, reason="down"), "down")

    def private_press(*, channel_ok, public_ok):
        it = interaction(restart)
        it.type, it.message = discord.InteractionType.component, SimpleNamespace(flags=SimpleNamespace(ephemeral=True))
        it.response.defer = AsyncMock(side_effect=gone)
        sent = []

        async def channel_send(*args, **kwargs):
            if not channel_ok:
                raise PermissionError()
            sent.append(args[0])
            return SimpleNamespace(id=len(sent), flags=SimpleNamespace(ephemeral=False))
        it.channel = SimpleNamespace(id=it.channel_id, send=channel_send)
        if not public_ok:
            reply = it.response.send_message

            async def refuse_public(*args, **kwargs):
                if not kwargs.get("ephemeral"):
                    raise gone
                return await reply(*args, **kwargs)
            it.response.send_message = refuse_public
        return it, sent

    # The defer fails and the channel takes the post: the unused response edits the pressed screen.
    it, sent = private_press(channel_ok=True, public_ok=True)
    await button(rows, "Press").callback(it)
    (method, _, shown), = it.response.calls
    assert sent == ["Pressed in public"] and method == "edit_message" and "pressed 2" in shown["content"], (sent, it.response.calls, it.followup.calls, it.edited)
    assert not it.edited and not it.followup.calls
    rows = shown["view"]
    # The defer and the channel fail: the post is the public original response, so the screen is a new private one.
    it, sent = private_press(channel_ok=False, public_ok=True)
    await button(rows, "Press").callback(it)
    (method, args, options), = it.response.calls
    assert method == "send_message" and not options.get("ephemeral") and args[0] == "Pressed in public"
    (args, options), = it.followup.calls
    assert options["ephemeral"] and "pressed 3" in args[0] and not it.edited
    rows = options["view"]
    # Nothing public works: the private notice is the original response; the screen is a new private one.
    it, sent = private_press(channel_ok=False, public_ok=False)
    await button(rows, "Press").callback(it)
    (method, args, options), = it.response.calls
    assert method == "send_message" and options.get("ephemeral") and "pressed 3" not in args[0], it.response.calls
    (args, options), = it.followup.calls
    assert options["ephemeral"] and "pressed 4" in args[0] and options["view"] and not it.edited
    rows = options["view"]
    # A form from the private screen whose edit Discord refuses (the screen dismissed): screen and result anew.
    form = await press(restart, rows, "Edit")
    set_input(form.inputs[0][2], "plum2")
    it = interaction(restart)
    it.type, it.message = discord.InteractionType.modal_submit, SimpleNamespace(flags=SimpleNamespace(ephemeral=True))
    it.response.edit_message = AsyncMock(side_effect=discord.NotFound(SimpleNamespace(status=404, reason="gone"), "gone"))
    await form.on_submit(it)
    (method, args, options), = it.response.calls
    assert method == "send_message" and options["ephemeral"] and "plum2" in args[0] and options["view"], args
    with get_conn(DB) as tx, tx:
        tx.execute("DELETE FROM tucks")
        tx.execute("INSERT INTO tucks(id, owner, colour) VALUES (?, ?, 'rust')", (2**63-1, number))
    it = interaction(restart)
    it.type = discord.InteractionType.component
    it.data = {"custom_id": stamped(pick(rows).custom_id), "component_type": 3, "values": [str(2**63-1)]}
    restart.dispatch("interaction", it)
    await asyncio.gather(*recovery._TASKS)
    assert f"▸ #{2**63-1} rust" in answer(it)[0]
    with get_conn(DB) as tx, tx:
        tx.execute("DELETE FROM tucks")
    await restart.close()


def audiences():
    """Who may press on made-up records: what a named defender needs, and the reasons a lost seat gives."""
    from engine.storage import campaigns
    from engine.table import audience as a
    hand, other, gone, gm, stranger = "601", "602", "603", "604", "605"
    with get_conn(DB) as tx, tx:
        cid = campaigns.create(tx, "Bolt", gm)
        for user, role, status in ((hand, "hand", "active"), (other, "hand", "active"), (gone, "hand", "removed"),
                                   (gm, "gm", "active")):
            campaigns.set_person(tx, cid, user, role, status)

    def why(rule, about, *users):
        return [a.refusal(DB, rule, about, user) for user in users]
    mine = "not_yours"
    named = a.About(campaign=cid, actor=hand, people=(other,), in_play=True)
    assert why("named", named, other, hand, gm, stranger) == [None, mine, mine, mine]
    # several named people, the actor among them; a sheet's owner is the user the caller resolved at the press
    both = replace(named, people=(hand, other))
    assert why("named", both, hand, other) == [None, None]
    assert why("named", replace(named, people=()), other, gm) == [mine, mine]          # a sheet no one holds now
    # named, or a GM: a defender no player holds, or one who left (told so, alone)
    assert why("named_or_gm", replace(named, people=()), gm, hand) == [None, mine]
    assert why("named_or_gm", replace(named, people=(gone,)), gm, gone, stranger) == [None, "left", mine]
    # someone else answers: the actor is told it is theirs to start, an outsider is not
    assert why("others", named, hand, stranger, other) == ["starter", mine, None]
    # opened as a GM: a demoted opener is told the role is what fails, a removed one that the seat is
    assert why("actor_if_gm", replace(named, actor=gm), gm, hand) == [None, mine]
    with get_conn(DB) as tx, tx:
        campaigns.set_person(tx, cid, gm, "hand", "active")
    assert why("actor_if_gm", replace(named, actor=gm), gm) == ["no_longer_gm"]
    assert why("actor", replace(named, actor=gone), gone) == ["left"]
    # sides with no seat rule (a stored rollers question): a listed roller who left still answers
    assert why("sides", a.About(campaign=cid, people=(gone, hand)), gone, gm) == [None, mine]
    for bad, says in ((replace(game, gm_roles=("nobody",)), "gm_roles names 'nobody'"),
                      (replace(game, campaign_gm_role="hand"), "must include campaign_gm_role")):
        with raises(SystemExit, says):
            bad.resolve_startup()


async def check():
    audiences()
    log = Log()
    logging.getLogger("engine").addHandler(log)
    # A screen switched on without the screens its controls open would offer controls a restart cannot route.
    screens = ("sheet_list", "sheet_view", "sheet_edit", "confirm")
    for alone, missing in ((screens[:3], "confirm"), (("confirm",), "sheet_view or roll_post")):
        with raises(SystemExit, f"needs screen {missing} in operations"):
            replace(game, operations=alone).resolve_startup()
    bot = await boot()
    assert not game.facilities.outbox and not game.facilities.questions
    assert not query("SELECT name FROM sqlite_master WHERE name IN ('sheet_outbox', 'questions', 'campaigns')")
    with get_conn(DB) as tx:
        assert not linked_channel(tx, CHANNEL) and not channels.gm_mention(tx, 7)
        prune(tx)
    assert channels.post_channels(DB, 7, CHANNEL) == []
    await announcer.sweep(DB, bot=bot)
    text, view = await command(bot, "unfold")
    assert "Hem 1" in text
    assert "Only the person who opened this can use it." in (await press(bot, view, "Edit", user=983))[0]
    assert "available" in (await command(bot, "double", 1, user=983))[0]
    assert viewers[-1].character is None
    live = interaction(bot)
    live.type = discord.InteractionType.component
    live.data = {"custom_id": button(view, "Next").custom_id, "component_type": 2}
    live.message = SimpleNamespace(id=383)
    bot._connection.store_view(view, live.message.id)
    bot.dispatch("interaction", live)
    assert not recovery._TASKS and not missed
    await button(view, "Next").callback(live)
    assert "seam" in answer(live)[0]
    view.stop()
    _, listing = await command(bot, "folds")
    _, view = await press(bot, listing, "#1 Batiste · draft")
    _, second = await press(bot, view, "Next")
    # the full game's page; the game that only shows its sheets draws Previous and Tucks alone (view_check)
    assert [b.label for b in second.children] == ["Previous", "Tucks", "Edit", "Finish", "Delete", "Your sheets"]
    _, editor = await press(bot, view, "Edit")
    form = await press(bot, editor, "Pleat")
    await boundaries(bot, view, listing, form)
    assert [item.component.default for item in form.children] == ["baste", None]
    assert form.children[1].text == "Thread"
    before = saved()
    submit_id = next(requests)
    _, edited = await submit(bot, form, "flax", "tuft", submit_id)
    after = saved()
    replay, reopened = await stale(bot, form.custom_id, modal=True, request=submit_id)
    assert "Stitched" in replay and "flax" in replay and reopened and "Nothing was saved" not in replay
    assert saved() == after
    assert after[0] == [(1, "flax", "tuft", 0, 1)] and len(after[1]) == len(before[1]) + 1
    assert (await submit(bot, form, "flax", "tuft", submit_id))[0].startswith("Stitched")
    assert saved() == after
    text, decision = await press(bot, edited, "Finish")
    assert text == "Kink and curl over 8 loops?" and [b.label for b in decision.children] == ["Confirm", "Cancel"]
    assert saved() == after
    cancel = interaction(bot)
    on_private_button(cancel, button(decision, "Cancel"))
    await button(decision, "Cancel").callback(cancel)
    assert cancel.response.calls == [("edit_message", (), {"content": "Cancelled.", "view": None})]
    assert saved() == (after[0], sorted([*after[1], (str(cancel.id),)]))    # the Cancel is kept, as a receipt
    after = saved()
    assert (await press(bot, decision, "Confirm"))[0] == "This was already cancelled." and saved() == after
    cancelled_finish = decision
    _, decision = await press(bot, edited, "Finish")
    # Confirm and Cancel answer a stranger, and their owner elsewhere, the same way (the prompt is private)
    for wrong, word in ((dict(user=983), "Only the person who opened this can use it."),
                        (dict(channel=372), "original channel")):
        assert word in (await press(bot, decision, "Cancel", **wrong))[0]
        assert word in (await press(bot, decision, "Confirm", **wrong))[0]
    assert saved() == after
    form = await press(bot, editor, "Pleat")
    _, typed = await submit(bot, form, "knot", "")
    assert saved() == after
    _, edited = await submit(bot, form, "burlap", "")
    assert "burlap" in (await submit(bot, form, "flax", "tuft", submit_id))[0]
    current, controls = await submit(bot, form, "reset", "")
    previous = "This form was already saved. This copy made no further changes."
    assert current.startswith(previous) and "burlap" in current and controls
    new = saved()
    assert new[0] == [(1, "burlap", "tuft", 0, 2)]
    text, fresh = await press(bot, decision, "Confirm")
    # Asked again: the old question is closed as replaced, in the runner's lock (its receipt), and nothing else.
    assert "10 loops?" in text and "changed" in text and saved()[0] == new[0] and len(saved()[1]) == len(new[1]) + 1
    assert (await press(bot, decision, "Cancel"))[0] == render("action_replaced", "en")
    assert (await press(bot, decision, "Confirm"))[0] == render("action_replaced", "en")
    new = saved()
    unsubmitted = await press(bot, editor, "Pleat")
    _, tack = await command(bot, "tack", 1)
    await refused(bot)
    await bot.close()
    bot = await boot()
    assert log.seen == [], log.seen
    snapshot = saved()
    await reject_old(bot, (USER, 743, 744), CHANNEL,
                     [v.children[0].custom_id for v in (listing, edited, editor)], form)
    for control, word, expected in ((listing, "Your sheets", ("list", None, "0")),
                                    (edited, "burlap", ("page", 1, "0")),
                                    (second, "seam", ("page", 1, "1")),
                                    (editor, "Edit", ("edit", 1, "0"))):
        text, restored_view = await stale(bot, control.children[0].custom_id)
        assert word in text and restored_view and restored[-1] == expected
    retry, page = await stale(bot, form.custom_id, modal=True)
    assert retry.startswith(previous) and "burlap" in retry and page
    assert "Nothing was saved by this press." in (await stale(bot, unsubmitted.custom_id, modal=True))[0]
    assert restored[-1] == ("form", 1, "0")
    # A Cancel is kept across the restart: its Confirm still says so, and writes nothing.
    assert (await stale(bot, button(cancelled_finish, "Confirm").custom_id))[0] == "This was already cancelled."
    assert "Only the person who opened this can use it." in (await stale(bot, form.custom_id, modal=True, user=743))[0]
    # A typed change asked before the restart reads its stored terms: the sheet changed since, so it asks again.
    text, again = await stale(bot, button(typed, "Confirm").custom_id)
    assert "changed" in text and "Confirm" in [b.label for b in again.children] and saved()[0] == snapshot[0]
    snapshot = saved()
    code = button(fresh, "Confirm").custom_id
    expired = replace(Button.decode(bare(code)), until=1).encode()
    # A code no question was stored for (here a forged deadline) never acts, and is told to start again.
    assert "start again" in (await stale(bot, expired))[0] and saved() == snapshot
    assert "Stitched" in (await stale(bot, button(tack, "Confirm").custom_id))[0]
    assert "Stitched" in (await stale(bot, button(tack, "Confirm").custom_id))[0]
    assert "already" in (await stale(bot, button(tack, "Cancel").custom_id))[0]
    assert query("SELECT kind FROM events WHERE kind='tack'") == [("tack",)]
    _, reopened = await stale(bot, editor.children[0].custom_id)
    _, updated = await submit(bot, await press(bot, reopened, "Pleat"), "knot", "")
    live_request = next(requests)
    assert "knot" in (await press(bot, updated, "Confirm", request=live_request))[0]
    typed_id = button(updated, "Confirm").custom_id
    applied = saved()
    await bot.close()
    bot = await boot()
    assert "knot" in (await stale(bot, typed_id, request=live_request))[0] and saved() == applied
    assert "Stitched" in (await stale(bot, button(tack, "Confirm").custom_id))[0] and saved() == applied
    text, revised = await stale(bot, code)
    assert "8 loops?" in text and saved()[0] == applied[0]
    code = button(revised, "Confirm").custom_id
    assert "Sewn" in (await stale(bot, code))[0]
    assert saved()[0] == [(1, "knot", "tuft", 1, 4)]
    assert "Hem 2" in (await command(bot, "double", 1))[0]
    assert "limit" in (await command(bot, "unfold"))[0]
    assert len(saved()[0]) == 2
    await refused(bot, both=True)
    assert any(f"committed request {draws[-1]}" in line for line in log.seen), log.seen
    _, reopened = await stale(bot, edited.children[0].custom_id)
    text, decision = await press(bot, reopened, "Delete")
    assert "Batiste" in text
    history = [query(f"SELECT {column}, character_id FROM {table}")
               for column, table in (("test_id", "tests"), ("event_id", "events"))]
    await bot.close()
    bot = await boot()
    # A game with confirm and the sheet's screens alone answers its sheet's questions after a restart.
    delete_id = button(decision, "Confirm").custom_id
    await stale(bot, delete_id, source=decision)
    assert query("SELECT character_id FROM characters") == [(2,)]
    assert all(history) and history == [query(f"SELECT {column}, character_id FROM {table}")
                                       for column, table in (("test_id", "tests"), ("event_id", "events"))]
    assert "Stitched" in (await stale(bot, code))[0]
    # A sheet-only game hears that an engine ID it does not route (a roll post's, a namespace this version
    # lacks) comes from a newer version; its own handler gets the rest.
    for custom in ("jr:old", "jzz:1:2", "screen:jzz:1:2:3::k"):
        assert (await stale(bot, custom))[0] == render("control_newer", "en"), custom
    # A confirmation no question was stored for is never acted on, nor called cancelled, and writes nothing.
    mine = Button("start_test", 1, "", None, str(USER), str(CHANNEL), 2**31 - 1, bytes(12), 2).encode()
    before = saved()
    assert (await stale(bot, mine))[0] == render("old_retry", "en")
    assert (await stale(bot, "x" + mine[1:]))[0] == render("action_gone", "en") and saved() == before
    # A stored roll question in a sheet-only game: its Confirm is from a newer version here, its Cancel still
    # works (Cancel needs no screen of the game's).
    prompts.remember(DB, Button.decode(mine), prompts.Asked("roll", {"answer": {}}, False))
    assert (await stale(bot, mine))[0] == render("control_newer", "en")
    cancel = interaction(bot)
    cancel.type, cancel.data = discord.InteractionType.component, {"custom_id": stamped("x" + mine[1:]),
                                                                   "component_type": 2}
    control = SimpleNamespace(custom_id=cancel.data["custom_id"])
    cancel.message = SimpleNamespace(flags=SimpleNamespace(ephemeral=True),
                                     components=[SimpleNamespace(children=[control])])
    bot.dispatch("interaction", cancel)
    await asyncio.gather(*recovery._TASKS)
    assert cancel.response.calls == [("edit_message", (), {"content": "Cancelled.", "view": None})]
    unrelated = interaction(bot)
    unrelated.type, unrelated.data = discord.InteractionType.component, {"custom_id": stamped("pleat:7"), "component_type": 2}
    bot.dispatch("interaction", unrelated)
    assert missed == [unrelated.id]
    missed.clear()
    bot.dead_press = None
    assert "available" in (await stale(bot, "pleat:old"))[0]
    await sections(bot, 2)
    await reels(bot, 2)
    await greyed(bot, 2)
    await hosted(bot, 2)
    await carded(bot, 2)
    await listed(bot, 2)
    await declared(bot, 2)
    await read_only(bot, 2)
    await delivery_errors(bot, log)
    await decision_orders(bot, log)
    await guided(bot)
    await tick_screens.check(bot)
    await arranged_screens.check(bot)
    await bot.close()


def order(tx, character):
    fringe, trim, sewn = tx.execute("SELECT fringe,trim,sewn FROM hems WHERE owner=?", (character,)).fetchone()
    if sewn or not tx.execute("SELECT 1 FROM characters WHERE character_id=? AND name='Wrap'", (character,)).fetchone():
        return ()
    return (steps.Step("fringe", "Ends", fringe, () if fringe else ("Add fringe",)),
            *(steps.Step(f"pin{i}", f"Pin {i}", "Pinned", available=False) for i in range(9)),
            steps.Step("trim", "Edge", trim, () if trim else ("Add trim",), bool(fringe)))


def panel(tx, character, key, detail):
    if key == "review":
        if explicit:
            return None
        return steps.Panel(finish=steps.Control("close", "Finish"))
    if key == "trim" and detail == "sample":
        return steps.Panel(preview=steps.Preview(steps.Control("sew", "Save"),
                           steps.Control("change", "Edit again", detail=""),
                           steps.Control("drop", "Cancel", detail="")))
    if key != "review":
        choices = tuple(c.Entry(str(i), f"Thread {i}") for i in range(26))
        more = (steps.Control("type", "Type", (c.FormField("fringe", "Leave bare", caption="Fringe"),)),) if explicit else ()
        return steps.Panel((*more, steps.Control("sew", "Sew", kind="step"), steps.Control("sample", "Preview", detail="sample"),
                            steps.Control("small", "Small", choices=choices[:25], disabled=True),
                            steps.Control("large", "Large", choices=choices, disabled=key != "trim")))


async def guided(bot):
    with TestCase().assertRaisesRegex(SystemExit, "sheet_starts.*step_start"):
        replace(game, sheet_starts=game.sheet_starts[:4]).resolve_startup()
    with get_conn(DB) as tx, tx:
        for user in (USER, 412):
            number = tx.execute("INSERT INTO characters(owner,name,variant) VALUES (?, 'Wrap', 'tucked')",
                                (str(user),)).lastrowid
            tx.execute("INSERT INTO hems(owner,fringe,trim,sewn) VALUES (?, '', '', 0)", (number,))
    mine = number - 1
    text, first = sheets.draw(interaction(bot), mine)
    assert "Step 1 of 11" in text and button(first, "Back").disabled
    assert not any(getattr(item, "label", None) == "Delete" for item in first.children)
    menus = [m for m in first.children if isinstance(m, discord.ui.Select)]
    assert [m.disabled for m in menus] == [True, True, False]
    assert menus[-1].placeholder == "Go to another step…" and not any(o.default for o in menus[-1].options)
    assert [b.label for b in first.children if getattr(b, "style", None) == discord.ButtonStyle.primary] == ["Sew"]
    assert button(first, "Next: Pin 0").disabled
    assert not button(first, "Next").disabled
    _, listing = sheets.draw(interaction(bot), key="list")
    assert bare(button(listing, "Tucked").custom_id).startswith("screen:jbegin:")
    assert button(listing, "Thread")
    _, second = sheets.draw(interaction(bot, user=412), number)
    assert (await press(bot, second, "Sew"))[1] is None
    text, edge = await press(bot, first, "Sew")
    assert "Add trim" in text and "Step 11" in text
    assert "changed" in (await press(bot, first, "Sew"))[0]
    assert "Step 1" in (await press(bot, edge, "Back"))[0]
    restart = await boot()
    text, edge = await stale(restart, button(edge, "Sew").custom_id)
    assert "Step 11" in text
    text, review = await press(restart, edge, "Review")
    assert "Add trim" not in text and button(review, "Finish").disabled
    text, review = await press(restart, review, "Next")
    assert "Add trim" in text and button(review, "Finish").disabled
    _, fix = await press(restart, review, "11. Edit Edge")
    assert button((await press(restart, fix, "Back"))[1], "11. Edit Edge")
    text, page = await press(restart, fix, "Next")
    direct = "see its card" not in text
    text, fix = await chosen(restart, page, "e:25")
    stayed = "Thread 25" in text
    _, sample = await press(restart, fix, "Preview")
    for label in ("Edit again", "Cancel"):
        _, edit_again = await press(restart, sample, label)
        _, sample = await press(restart, edit_again, "Preview")
    assert button(sample, "Cancel") and button(sample, "Edit again")
    _, sample = await stale(restart, button(sample, "Save").custom_id)
    _, parent = await press(restart, sample, "Back")
    assert button((await press(restart, parent, "Back"))[1], "11. Edit Edge")
    text, ready = await press(restart, sample, "Save")
    assert "Review" in text and not button(ready, "Finish").disabled
    assert (direct, stayed, "11. **Edge**" in text) == (True, True, True)
    _, earlier = await press(restart, ready, "Previous")
    assert not button(earlier, "Finish").disabled and button(earlier, "1. Edit Ends")
    assert query(f"SELECT trim FROM hems WHERE owner={number}") == [("",)]
    hint, reopened = await stale(restart, button(listing, "Tucked").custom_id, modal=True)
    assert "/sheet" not in hint and "Nothing was saved" in hint and not button(reopened, "Tucked").disabled
    with get_conn(DB) as tx, tx:
        tx.execute("DELETE FROM characters WHERE character_id=?", (mine,))
    assert "/sheet" in (await press(restart, ready, "Finish"))[0]
    await restart.close()


def choice(view, value):
    """The select holding this value, set to it."""
    select, = [item for item in view.children if isinstance(item, discord.ui.Select)
               and any(option.value == value for option in item.options)]
    select._values = [value]
    return select


async def chosen(bot, view, value, **kwargs):
    it = interaction(bot, **kwargs)
    if await view.interaction_check(it):
        await choice(view, value).callback(it)
    return answer(it)


async def restored_pick(bot, custom, value=None):
    it = interaction(bot)
    it.message = SimpleNamespace(created_at=bot.started_at - timedelta(seconds=1))
    it.type = discord.InteractionType.component
    it.data = {"custom_id": stamped(custom), "component_type": 3 if value else 2, **({"values": [value]} if value else {})}
    bot.dispatch("interaction", it)
    await asyncio.gather(*recovery._TASKS)
    return answer(it)


async def reels(bot, number):
    """The list picker: pages, a category, search, a card, Take, a stale card, a full list and a restart."""
    with get_conn(DB) as tx, tx:
        tx.execute("DELETE FROM sqlite_sequence WHERE name='tucks'")  # sections() reached the highest row number
    it = interaction(bot)
    await sheets.show(it, number, index=1)
    _, rows = await press(bot, answer(it)[1], "Tucks")
    text, listing = await press(bot, rows, "From the shelf")
    assert text.startswith("**The shelf**\nDusty.\nReel 1 cotton · 13 turns") and "1/3" in text, text
    entries, = [i for i in listing.children if isinstance(i, discord.ui.Select) and i.options[0].value.startswith("e:")]
    assert len(entries.options) == 25 and entries.options[0].description == "13 turns"
    assert "Only the person who opened this can use it." in (await press(bot, listing, "Next", user=983))[0]
    text, second = await press(bot, listing, "Next")
    assert "Reel 26 silk" in text and "2/3" in text and button(second, "Previous")
    # A turn of the page on a private screen changes that message in place.
    turn = interaction(bot)
    turn.type, turn.message = discord.InteractionType.component, SimpleNamespace(flags=SimpleNamespace(ephemeral=True))
    await button(second, "Next").callback(turn)
    (method, _, shown), = turn.response.calls
    assert method == "edit_message" and "3/3" in shown["content"], turn.response.calls
    text, silk = await chosen(bot, second, "c:silk")
    assert "Category: Silk" in text and "Reel 2 silk" in text and "cotton ·" not in text and "1/3" not in text, text
    form = await press(bot, silk, "Search")
    set_input(form.words, "  REEL 5 ")  # every word must match, in any case
    it = interaction(bot)
    await form.on_submit(it)
    text, found = answer(it)
    assert "6 found for “REEL 5” in Silk." in text and "Reel 35 silk" in text and "Reel 2 silk" not in text, text
    text, cleared = await press(bot, found, "Clear search")
    assert "found for" not in text and "Category: Silk" in text
    set_input(form.words, "wool")
    it = interaction(bot)
    await form.on_submit(it)
    assert "Nothing in Silk matches “wool”." in answer(it)[0]
    # A form opened from a private screen replaces that screen when submitted, as a press on it does.
    it = interaction(bot)
    it.type, it.message = discord.InteractionType.modal_submit, SimpleNamespace(flags=SimpleNamespace(ephemeral=True))
    await form.on_submit(it)
    (method, _, shown), = it.response.calls
    assert method == "edit_message" and "Nothing in Silk matches “wool”." in shown["content"], it.response.calls
    text, card = await chosen(bot, found, "e:reel-35")
    assert text == "**The shelf**\n**Reel 35 silk**\nFibre: silk", text
    with patch.dict(faults, prefill=True):
        _, choice_card = await chosen(bot, found, "e:reel-35")
        preset = await press(bot, choice_card, "Take")
        assert preset.inputs[0][2].default == "silk"
    before = query(f"SELECT count(*) FROM tucks WHERE owner={number}")
    # Another write after the card was drawn: Take holds only for the sheet the card showed.
    await type_into(bot, await press(bot, rows, "Add"), "plain")
    assert "changed" in (await type_into(bot, preset, "silk"))[0].lower()
    text, _ = await press(bot, card, "Take")
    assert text.startswith("Something changed.") and query(f"SELECT count(*) FROM tucks WHERE owner={number}") == [
        (before[0][0] + 1,)], text
    text, card = await chosen(bot, found, "e:reel-35")
    text, taken = await press(bot, card, "Take")
    reel = query(f"SELECT max(id) FROM tucks WHERE owner={number}")[0][0]
    assert text.startswith("Stitched") and f"▸ #{reel} Reel 35 silk" in text, text
    assert "6 found" in (await press(bot, card, "Back to the list"))[0]
    text, back = await press(bot, card, "Cancel")
    assert "**Tucks**" in text and "From the shelf" in [getattr(b, "label", None) for b in back.children]
    typed = await press(bot, listing, "Type it")
    assert typed.title == "Tuck" and typed.inputs[0][2].default is None
    # A full list: the section says so, and neither Add nor the picker can add.
    faults["full"] = True
    text, full = await press(bot, rows, "View sheet")
    text, full = await press(bot, full, "Tucks")
    assert "The box is full." in text and button(full, "Add").disabled and button(full, "From the shelf").disabled
    text, card = await chosen(bot, listing, "e:reel-12")
    assert "The box is full." in text and button(card, "Take").disabled
    faults.clear()
    # Lines too long for 25 in one message: fewer entries a page, and every page lists each entry's line.
    faults["long"] = True
    text, long = await press(bot, rows, "From the shelf")
    pages = int(text.rsplit("/", 1)[1].split()[0])
    assert len(text) <= 2000 and "Reel 1 cotton · 13 turns · wound" in text and pages > 3, text
    text, later = await press(bot, long, "Next")
    listed, = [i for i in later.children if isinstance(i, discord.ui.Select) and i.options[0].value.startswith("e:")]
    assert len(text) <= 2000 and text.count(" turns · wound on a wide spool") == len(listed.options), text
    faults.clear()
    # 25 categories fill the select, so "every category" becomes a button once one is chosen.
    faults["fibres"] = True
    _, many = await press(bot, rows, "From the shelf")
    assert [len(choice(many, "c:silk").options), button(many, "Next").label] == [25, "Next"]
    text, one = await chosen(bot, many, "c:silk")
    assert "Category: Silk" in text and "Category" not in (await press(bot, one, "Every category"))[0]
    faults.clear()
    # A category the list no longer offers, chosen on a screen drawn before: every category, not a failure.
    text, _ = await chosen(bot, many, "c:f3")
    assert "Category" not in text and "Reel 1 cotton" in text, text
    # An entry the list no longer holds.
    del SHELF["reel-12"]
    assert "That entry is no longer on the list." in (await chosen(bot, listing, "e:reel-12"))[0]
    SHELF["reel-12"] = ("Reel 12 linen", "linen")
    # After a restart the picker reopens where it was; a search is lost, and it says so; no button writes.
    restart = await boot()
    snapshot = saved(), query("SELECT count(*) FROM tucks")
    text, view = await restored_pick(restart, button(second, "Next").custom_id)
    assert text.startswith("This screen timed out or the bot restarted. Nothing was saved by this press.") and "2/3" in text and view, text
    text, view = await restored_pick(restart, button(found, "Clear search").custom_id)
    assert text.startswith("This screen timed out or the bot restarted. Nothing was saved by this press.") and "Category: Silk" in text and "found for" not in text, text
    text, view = await restored_pick(restart, choice(found, "e:reel-50").custom_id, "e:reel-50")
    # The held search is dropped on a card too, and the card says so (its Back goes to the unfiltered list).
    assert text == "This screen timed out or the bot restarted. Nothing was saved by this press.\nSearch again to filter the list.\n**The shelf**\n**Reel 50 silk**\nFibre: silk", text
    text, view = await restored_pick(restart, button(card, "Take").custom_id)
    assert "Nothing was saved by this press." in text and "**Reel 12 linen**" in text and (saved(), query("SELECT count(*) FROM tucks")) == snapshot
    # Take arriving as a form instead of a press writes nothing, as before the router.
    assert "were not applied" in (await stale(restart, button(card, "Take").custom_id, modal=True))[0]
    assert (saved(), query("SELECT count(*) FROM tucks")) == snapshot
    text, _ = await press(restart, view, "Take")
    assert text.startswith("Stitched") and "Reel 12 linen" in text
    await restart.close()


async def greyed(bot, number):
    """A button the game greys is drawn disabled, and again after a restart. A press that still arrives, from a copy
    drawn while it was pressable or on the greyed button itself, gets the game's own answer and writes nothing."""
    it = interaction(bot)
    await sheets.show(it, number, index=1)
    _, rows = await press(bot, answer(it)[1], "Tucks")
    _, rows = await type_into(bot, await press(bot, rows, "Add"), "slate")
    tuck = query(f"SELECT max(id) FROM tucks WHERE owner={number}")[0][0]
    text, before = await press(bot, rows, "Press")
    assert f"▸ #{tuck} slate · pressed 1" in text and not button(before, "Press").disabled, text
    faults["flat"] = True                         # pressed once is now flat: nothing else about the sheet changed
    it = interaction(bot)
    await sheets.show(it, number, key="rows", place=sheet_viewer.Place("seam", "tucks", row=tuck))
    text, now = answer(it)
    assert f"▸ #{tuck} slate · pressed 1" in text and button(now, "Press").disabled, text
    assert button(now, "Tack").disabled           # a section's own button, greyed the same way
    snapshot = saved(), query("SELECT * FROM tucks")
    for view in (before, now):
        answered = (await press(bot, view, "Press"))[0]
        assert answered == "Already flat.", answered
    assert (saved(), query("SELECT * FROM tucks")) == snapshot
    restart = await boot()
    text, view = await stale(restart, button(now, "Press").custom_id)
    assert f"▸ #{tuck} slate · pressed 1" in text and button(view, "Press").disabled, text
    faults.clear()
    await restart.close()


async def hosted(bot, number):
    """The picker opened from a screen of the game's own (a Host). Take reads the card and the host's own revision
    again under the write: either changed, nothing is written and the picker is drawn as it is now. A card's own
    buttons, a red one and a greyed one; an entry disabled with its reason; its other names found by a search; after
    a restart the ID finds the host; two hosts never share a code."""
    count = f"SELECT count(*) FROM tucks WHERE owner={number}"
    faults["tangled"] = True
    it = interaction(bot)
    await picker.open_host(it, number, "bench")
    text, listing = answer(it)
    assert text.startswith("**The shelf**\nDusty.\nReel 1 cotton · 13 turns") and "\nReel 3 linen · tangled · 12 turns" in text, text
    assert choice(listing, "e:reel-3").options[2].description == "tangled · 12 turns"
    text, card = await chosen(bot, listing, "e:reel-3")
    assert text == "**The shelf**\n**Reel 3 linen**\nFibre: linen\n⚠️ tangled" and button(card, "Take").disabled, text
    before = query(count)
    assert (await press(bot, card, "Take"))[0] == "⚠️ Tangled."     # a press that still arrives: the game's answer
    faults.clear()
    form = await press(bot, listing, "Search")
    set_input(form.words, "spindle")
    it = interaction(bot)
    await form.on_submit(it)
    text, found = answer(it)
    assert "1 found for “spindle”." in text and "Reel 7 cotton" in text and "spindle" not in text.split("\n", 3)[3]
    # The card changed between the card and Take; then the host's own revision changed.
    _, card = await chosen(bot, listing, "e:reel-20")
    SHELF["reel-20"] = ("Reel 20 rayon", "silk")
    text, card = await press(bot, card, "Take")
    assert text == "Something changed. Check the new details.\n**The shelf**\n**Reel 20 rayon**\nFibre: silk", text
    with get_conn(DB) as tx, tx:
        tx.execute("INSERT INTO tucks(owner, colour) VALUES (?, 'plain')", (number,))
    text, card = await press(bot, card, "Take")
    assert text.startswith("Something changed.") and query(count) == [(before[0][0] + 1,)], text
    text, _ = await press(bot, card, "Take")
    assert text == "On the bench: take Reel 20 rayon" and query(count) == [(before[0][0] + 2,)], text
    # The same copy pressed again (a double click): "used", privately, and no second write.
    assert (await press(bot, card, "Take"))[0] == "⚠️ This was already saved." and query(count) == [(before[0][0] + 2,)]
    assert TAKEN[-1] == bench_revision_now(number) - 1        # the host's take was told the card's revision
    _, card = await chosen(bot, listing, "e:reel-20")
    del SHELF["reel-20"]
    text, _ = await press(bot, card, "Take")                         # gone meanwhile: the list, no write
    assert text.startswith("Something changed. Check the new details.\n**The shelf**\nDusty.\n"
                           "That entry is no longer on the list.\nReel 1 cotton"), text
    SHELF["reel-20"] = ("Reel 20 silk", "silk")
    faults.update(actions=True, stiff=True)
    _, card = await chosen(bot, listing, "e:reel-14")
    assert button(card, "Unwind").disabled and button(card, "Unwind").style is discord.ButtonStyle.danger
    faults.pop("stiff")
    _, card = await chosen(bot, listing, "e:reel-14")
    assert (await press(bot, card, "Unwind"))[0] == "On the bench: unwind Reel 14 silk"
    faults.clear()
    assert (await press(bot, card, "Cancel"))[0] == "The bench."
    # Previous and Next on a list of pages, each greyed at its end; neither on one page. Type it is the host's form.
    assert button(listing, "Previous").disabled and not button(listing, "Next").disabled
    assert (await press(bot, listing, "Type it"))[0] == "Typed on the bench."
    _, middle = await press(bot, listing, "Next")
    _, last = await press(bot, middle, "Next")
    assert not button(last, "Previous").disabled and button(last, "Next").disabled
    assert not [b for b in found.children if getattr(b, "label", None) in ("Previous", "Next")]
    # A search that finds nothing on the list but would find what the list put away: the game says why.
    faults["hidden"] = True
    form = await press(bot, listing, "Search")
    set_input(form.words, "wool")
    it = interaction(bot)
    await form.on_submit(it)
    assert answer(it)[0].endswith("Nothing matches “wool”.\nWool is put away."), answer(it)[0]
    # A long note: every page still fits one message, and the pages together list every reel.
    faults["wordy"] = True
    it = interaction(bot)
    await picker.open_host(it, number, "bench")
    page, seen = answer(it), set()
    while True:
        assert len(page[0]) <= 2000, len(page[0])
        menu = next(i for i in page[1].children if isinstance(i, discord.ui.Select))
        seen |= {o.value for o in menu.options}
        if button(page[1], "Next").disabled:
            break
        page = await press(bot, page[1], "Next")
    assert len(seen) == len(SHELF), len(seen)
    faults.clear()
    _, second = await press(bot, listing, "Next")
    restart = await boot()
    snapshot = query(count)
    text, view = await restored_pick(restart, button(second, "Next").custom_id)
    assert text.startswith("This screen timed out or the bot restarted. Nothing was saved by this press.") and "2/3" in text and view, text
    text, view = await restored_pick(restart, button(card, "Take").custom_id)
    assert "Nothing was saved by this press." in text and "**Reel 14 silk**" in text and query(count) == snapshot, text
    # A host code outside its band never aliases a host by its remainder.
    custom = button(second, "Next").custom_id
    code = str(picker.HOST_CODES + picker.HOSTS["bench"].code)
    assert code in custom
    text, view = await restored_pick(restart, custom.replace("." + code + ".", "." + str(int(code) + 20000) + "."))
    assert text == "This is no longer available." and view is None, text
    await restart.close()
    twin = next(key for key in map(str, range(10**6)) if pick_sources.Host(key, "", *[None] * 4).code
                == picker.HOSTS["bench"].code)
    for other in (pick_sources.Host(twin, "reels", bench_revision, bench_take, bench_taken, bench_back),
                  pick_sources.Host("bench", "reels", bench_revision, bench_take, bench_taken, bench_typed)):
        try:
            picker.host(other)      # another code's twin, or another declaration under a key already taken
            raise AssertionError("a host was replaced or shared a code")
        except ValueError:
            pass


async def pressed_after_restart(bot, custom, **kwargs):
    """A dead press through the router, as Discord delivers it: the interaction, to read what was sent."""
    it = interaction(bot, **kwargs)
    it.type, it.data = discord.InteractionType.component, {"custom_id": stamped(custom), "component_type": 2}
    bot.dispatch("interaction", it)
    await asyncio.gather(*recovery._TASKS)
    return it


async def carded(bot, number):
    """A page drawn as a card (it has a tone) that turns by arrows: its card goes with it, live and after a restart,
    and a text screen replacing it clears it."""
    faults["tone"] = "ready"
    try:
        text, view = sheets.draw(interaction(bot), number)
        assert text == "" and view.card.title == "Hem 2" and [b.label for b in view.children][0] == "Next", text
        live = interaction(bot)
        await button(view, "Next").callback(live)
        (_, _, sent), = live.response.calls
        assert sent["embed"].title == "Hem 2" and sent["ephemeral"], sent
        restart = await boot()
        it = await pressed_after_restart(restart, bare(button(view, "Next").custom_id))
        (_, _, sent), = it.response.calls
        assert sent["embed"].title == "Hem 2" and sent["ephemeral"], sent
        await restart.close()
        # A picker card is text. It replaces the sheet card, and the sheet can replace it in turn.
        pick = interaction(bot)
        pick.type = discord.InteractionType.component
        pick.message = SimpleNamespace(flags=SimpleNamespace(ephemeral=True), embeds=[sent["embed"]])
        await picker.show(pick, number, spot=picker.Spot("bench", entry="reel-1"))
        (kind, _, shown), = pick.response.calls
        assert kind == "edit_message" and shown["embed"] is None and "Reel 1 cotton" in shown["content"], shown
        back = interaction(bot)
        back.type = discord.InteractionType.component
        back.message = SimpleNamespace(flags=SimpleNamespace(ephemeral=True), embeds=[])
        await sheets.show(back, number)
        (kind, _, sent), = back.response.calls
        assert kind == "edit_message" and sent["embed"].title == "Hem 2" and not sent["content"], sent
        # a text screen in place of the card clears it
        faults.pop("tone")
        replaced = interaction(bot)
        replaced.type = discord.InteractionType.component
        replaced.message = SimpleNamespace(flags=SimpleNamespace(ephemeral=True), embeds=[sent["embed"]])
        await sheets.show(replaced, number)
        (kind, _, sent), = replaced.response.calls
        assert kind == "edit_message" and sent["embed"] is None, (kind, sent)
    finally:
        faults.pop("tone", None)


def selected(candidate):
    """Select another declaration, for the engine and the router alike."""
    from engine import launch
    return patch.object(launch, "_game", candidate), patch.object(recovery, "GAME", candidate)


def spools(tx, viewer):
    items = tuple(c.SheetEntry(str(n), name, category="used", mark="✓",
                               card=c.Card((), (("view", "Inspect"), ("delete", "Discard")),
                                           greyed=() if faults.get("discard") else ("delete",), danger=("delete",)))
                  for n, name in tx.execute("SELECT character_id, name FROM characters WHERE owner=?", (viewer.user,)))
    if faults.get("mixed"):
        items += (c.SheetEntry("999999", "Other player's sheet"),)
    return c.Picks(items, (("new", "New"), ("used", "Used")))


async def listed(bot, number):
    first, second = selected(replace(game, sheet_entries="__main__:spools"))
    with first, second:
        _, view = sheets.draw(interaction(bot), key="list")
        pick = f"e:{number}"
        assert any(o.label.startswith("✓ ") for o in choice(view, pick).options)
        _, empty = await chosen(bot, view, "c:new")
        assert all(o.value != pick for item in empty.children for o in getattr(item, "options", ()))
        _, used = await chosen(bot, empty, "c:used")
        custom = bare(choice(used, pick).custom_id)
        _, detail = await restored_pick(bot, custom, pick)
        assert not button(detail, "Inspect").disabled
        discard = button(detail, "Discard")
        assert discard.disabled and discard.style == discord.ButtonStyle.danger
        # Enabling it elsewhere cannot turn the greyed control on this card into an action.
        with patch.dict(faults, discard=True):
            text, question = await press(bot, detail, "Discard")
        assert text and question is None, "greyed Discard opened a question"
        with patch.dict(faults, mixed=True), raises(ValueError, "own sheets"):
            sheets.draw(interaction(bot), key="list")
        # The entry stops offering deletion between the question and Confirm.
        with patch.dict(faults, discard=True):
            _, active = sheets.draw(interaction(bot), key="list", listing={"entry": str(number)})
            _, question = await press(bot, active, "Discard")
        text, _ = await press(bot, question, "Confirm")
        assert "no longer available" in text
        text, reopened = await restored_pick(bot, discard.custom_id)
        assert text.startswith("This screen timed out or the bot restarted. Nothing was saved by this press.\nScreen reopened. Your choice wasn’t applied. Choose again.")
        assert button(reopened, "Discard").disabled
        _, back = await press(bot, detail, "Back to the list")
        assert next(o for o in choice(back, "c:used").options if o.default).value == "c:used"
        _, other = sheets.draw(interaction(bot, user=GM), key="list")
        assert all(o.value != pick for item in other.children for o in getattr(item, "options", ()))

    custom = replace(game, operations=("sheet_list", "sheet_view", "confirm", "picker"),
                     sheet_entries="__main__:spools", forget_sheet=None, delete_sheet="__main__:discard_sheet")
    custom.resolve_startup()
    first, second = selected(custom)
    with first, second, patch.dict(faults, discard=True):
        _, detail = sheets.draw(interaction(bot), key="list", listing={"entry": str(number)})
        assert not button(detail, "Discard").disabled
        assert (await press(bot, detail, "Discard"))[0] == "Keep this spool."


def discard_sheet(call):
    return Outcome("refused", why=Msg("keep_spool"))


async def declared(bot, number):
    """Controls of screens the game does not use are not drawn, and a redraw does not reach them either. A game that
    reads lists (pick_list) without the screen that draws the picker does not start."""
    with raises(SystemExit, "needs screen pick_screens( or picker)? in operations: pick_list is set"):
        replace(game, operations=("sheet_list", "sheet_view", "sheet_edit", "confirm")).resolve_startup()
    # the picker without the editor: its Type it, the section's form, is not offered
    picking = replace(game, operations=("sheet_view", "confirm", "pick_screens"), creation_state=None)
    picking.resolve_startup()
    first, second = selected(picking)
    with first, second:
        _, view = picker._draw(interaction(bot), number, spot=picker.Spot(sheet_viewer.Place("seam", "tucks")))
        assert "Type it" not in [getattr(b, "label", None) for b in view.children], view.children
        # a deletion's redraw without the list: the receipt alone, never "Your sheets"
        assert sheets.redraw(interaction(bot), SimpleNamespace(redraw=(), made=None), removed=True) == ("", None)
        assert sheets.redraw(interaction(bot), SimpleNamespace(redraw=("edit:2",), made=None)) == ("", None)
    with selected(game)[0]:
        _, view = picker._draw(interaction(bot), number, spot=picker.Spot(sheet_viewer.Place("seam", "tucks")))
        assert "Type it" in [getattr(b, "label", None) for b in view.children]


GM = 971


async def read_only(bot, number):
    """A GM of the campaign a sheet plays in reads it, for that campaign only, and changes nothing: no writer is
    drawn, a writer reached anyway refuses privately, live and after a restart, and the sheet is as it was."""
    with get_conn(DB) as tx:
        tx.executescript(f"""INSERT INTO campaign_records(name, created_by) VALUES ('Masks', '{GM}'), ('London', '{GM+1}');
            INSERT INTO campaign_people(campaign_id, user_id, role, status) VALUES (1, '{GM}', 'gm', 'active'),
                (2, '{GM+1}', 'gm', 'active'), (2, '{GM}', 'hand', 'active');
            INSERT INTO campaign_cast(campaign_id, character_id, user_id) VALUES (1, {number}, '{USER}');""")
    assert audience.sheet_access(DB, GM, number, 1) == (audience.VIEW, 1)
    assert audience.sheet_access(DB, GM, number) is None                 # no campaign named
    assert audience.sheet_access(DB, GM + 1, number, 1) is None          # a GM of another campaign
    assert audience.sheet_access(DB, GM + 1, number, 2) is None          # ... which the sheet does not play in
    tuck = query(f"SELECT id FROM tucks WHERE owner={number} ORDER BY id")[0][0]
    snapshot = saved(), query("SELECT * FROM tucks")
    note = "Only you see this sheet; it cannot be changed from here."
    faults["pleat"] = "always"          # a form open to the owner now: the owner's page has Edit, the GM's never
    assert "Edit" in [b.label for b in sheets.draw(interaction(bot), number, "page", 1)[1].children]
    text, page = sheets.draw(interaction(bot, user=GM), number, "page", 1, campaign=1)
    assert text.startswith(note) and [b.label for b in page.children] == ["Previous", "Tucks"], text
    text, rows = sheets.draw(interaction(bot, user=GM), number, "rows", place=sheet_viewer.Place("seam", "tucks", row=tuck),
                              campaign=1)
    assert text.startswith(note) and [getattr(b, "label", None) for b in rows.children] == [None, "View sheet"]
    for key in ("edit", "form"):
        assert sheets.draw(interaction(bot, user=GM), number, key, campaign=1)[1] is None
    assert sheets.draw(interaction(bot, user=GM), number, "page", 1, campaign=1, public=True)[1] is None
    for write in (lambda it: sheets.edit(it, number, "tuck", place=sheet_viewer.Place("seam", "tucks")),
                  lambda it: sheets.change(it, c.Change("press", number, (), "", {"section": "tucks", "row": tuck})),
                  lambda it: sheets.finish(it, number), lambda it: sheets.delete(it, number)):
        it = interaction(bot, user=GM)
        await write(it)
        (method, _, options), = it.response.calls
        assert method == "send_message" and options["ephemeral"], (method, options)
    restart = await boot()
    it = await pressed_after_restart(restart, bare(button(page, "Previous").custom_id), user=GM)
    (_, args, options), = it.response.calls
    assert args[0].startswith(note) and [b.label for b in options["view"].children] == ["Previous", "Tucks"], args
    owner = interaction(bot)
    await sheets.edit(owner, number, "pleat")
    assert await stale(restart, answer(owner).custom_id, modal=True, user=GM) == (
        "⚠️ Only the person who opened this can use it.", None)
    # A restored page redirected to the editor must still refuse a read-only viewer.
    faults["redirect"] = "edit"
    text, view = await stale(restart, bare(button(page, "Previous").custom_id), user=GM)
    assert (text, view) == ("This is no longer available.", None), (text, view)
    faults.pop("redirect")
    assert (saved(), query("SELECT * FROM tucks")) == snapshot
    # This game has no participation history. Only the live callback knows who held the page.
    with get_conn(DB) as tx, tx:
        campaigns.set_person(tx, 1, GM, "gm", "removed")
    it = interaction(bot, user=GM)
    await button(page, "Previous").callback(it)
    assert "Only a current GM" in it.response.calls[0][1][0], it.response.calls
    assert await stale(restart, bare(button(page, "Previous").custom_id), user=GM) == (
        "This is no longer available.", None)
    await restart.close()
    faults.pop("pleat")
    assert (saved(), query("SELECT * FROM tucks")) == snapshot


async def view_check():
    """A game that only shows its sheets: it starts with no writer, and its page and sections draw only what it
    declares, so a restart answers every control drawn, through the router of that same declaration."""
    assert game.operations == ("sheet_view",) and launch_game() is game
    bot = await boot()
    with get_conn(DB) as tx, tx:
        tx.execute("INSERT INTO characters(character_id, owner, name, variant) VALUES (1, ?, 'Batiste', 'tucked')",
                   (str(USER),))
        tx.execute("INSERT INTO hems(owner, fringe, trim, sewn) VALUES (1, 'baste', 'tuft', 0)")
    _, page = sheets.draw(interaction(bot), 1, "page", 1)
    _, rows = sheets.draw(interaction(bot), 1, "rows", place=sheet_viewer.Place("seam", "tucks"))
    assert [b.label for b in page.children] == ["Previous", "Tucks"], page.children
    assert [b.label for b in rows.children] == ["View sheet"], rows.children
    restart = await boot()          # an arrow's ID names the page it was on, which comes back as it is
    it = await pressed_after_restart(restart, bare(button(page, "Previous").custom_id))
    (_, args, options), = it.response.calls
    assert "seam" in args[0] and [b.label for b in options["view"].children] == ["Previous", "Tucks"], args
    await restart.close()
    await bot.close()


def launch_game():
    from engine import launch
    return launch.current()


def secret_stitches():
    from engine.table.secrecy import Disclosure

    hidden = Disclosure()
    assert hidden.observe(12, "Monday") is None
    assert hidden.shown is None
    assert hidden.reveal(12, "Tuesday") == 12
    assert hidden.observe(18, "Wednesday") is None and hidden.shown == 12
    assert hidden.follow(True, 18, "Thursday") == 18
    assert hidden.observe(0, "Friday") == 0
    hidden.follow(False, 0, "Saturday")
    assert hidden.observe(-3, "Sunday") is None and hidden.shown == 0
    assert hidden.reveal(0, "Monday") is None and hidden.date == "Friday"


def limits():
    secret_stitches()
    it = interaction(None)
    # A host's longest ID keeps the host and its search, as a section's does.
    controls = sheets.Controls(it)
    controls.add("Reel", sheets.collection)
    picker._tag(controls, it, 2**63-1, picker.Spot("bench", "silk", 9999, "reel-11", "lost"))
    custom = controls.children[0].custom_id
    assert len(custom) <= BARE_LIMIT and f"{USER}.{picker.HOST_CODES + picker.HOSTS['bench'].code + 10**4}" in custom
    # The longest picker ID gives up the entry, then the page and category, and keeps the section and its search.
    controls = sheets.Controls(it)
    controls.add("Reel", sheets.collection)
    spot = picker.Spot(sheet_viewer.Place("seam", "tucks"), "silk", 9999, "reel-11", "lost")
    picker._tag(controls, it, 2**63-1, spot)
    custom = controls.children[0].custom_id
    assert len(custom) == BARE_LIMIT and picker._TAG.fullmatch(custom), custom
    assert f"{USER}.{spot.place.code + 10**4}:" in custom
    for key in sheets.SCREENS:
        controls = sheets.Controls(it)
        controls.add("Hem", sheets.collection)
        rows = key == "rows"
        place = sheet_viewer.Place("seam", next(k for k in map(str, range(10**5))
                                          if sheet_viewer.Place("seam", k).code > 999), 2**40, 2**63-1)
        sheet_navigation.tag(controls, it, key, 2**63-1, 0 if rows else 99999999, place if rows else None)
        custom = controls.children[0].custom_id
        # The longest section ID gives up its row, then its window, and keeps the section.
        assert len(custom) == BARE_LIMIT and (f"{USER}.{place.code}.0.0:" if rows else f"{USER}.99999999:") in custom
        assert sheets._TAG.fullmatch(custom)
    for kind in ("finish", "delete", "edit", "p"*28):
        button_id = Button(kind, 2**63-1, "", -(2**63), str(USER), str(CHANNEL), 2**32-1, bytes(12), 2**32-1).encode()
        assert len(button_id) <= BARE_LIMIT and len("x" + button_id[1:]) <= BARE_LIMIT
    for locale in (discord.Locale.american_english, discord.Locale.chinese, discord.Locale.german, None):
        lang = language_from_locale(locale)
        for key, default in neutral.ENGLISH.items():
            if key.startswith(("sheets_", "action_", "jr_")):
                params = dict(name="Flax", option="number", id=381, value=-4, low=2, high=9)
                expected = "Thread" if key == "sheets_value" else default.format(**params)
                assert render(key, lang, **params) == expected


# The shared schema supplies a queue. Remove it from this disposable game
# before startup to catch any delivery access when that facility is off.
with get_conn(DB) as db:
    migrate(db)
    db.execute("DROP TABLE sheet_outbox")

if not viewing:
    limits()
with fixed_database_path(DB):
    exercise = step_screens.check if explicit else roll_screen_game.check if rolling else view_check if viewing else check
    asyncio.run(exercise())
