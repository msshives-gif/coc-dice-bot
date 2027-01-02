"""Run the registered IM commands on the shared offline channel."""
import asyncio
from dataclasses import replace
from itertools import count
import json
import os
from pathlib import Path
import re
import runpy
import sqlite3
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

mixed = sys.argv[1:2] == ["mixed"]
tests_dir = Path(sys.argv[2]) / "tests" if mixed else Path(__file__).resolve().parent
tree = tests_dir.parent
sys.path[:0] = [str(tests_dir), str(tree)]
sys.modules["cocbot"] = sys.modules["apps.discord_bot"] = None
from helpers import fixed_database_path
from imbot import game
from tools.offline import isolate


def populate(path, fixture=Path(__file__).with_name("im_fixture.json")):
    raw = json.loads(fixture.read_text(encoding="utf8"))
    for i in range(14):
        raw["skills"].append(dict(raw["skills"][0], name=f"Craft {i}", specialisations=[]))
    for i in range(75):
        raw["skills"][6+i%14]["specialisations"].append(
            dict(name="Arc [A.B]-1" if i == 68 else f"Pattern {i}", restricted=False, requirement="", subject=False))
    for i in range(4):
        raw["difficulties"].append(dict(name=f"Weather {i}", modifier=i, default=False))
    for i in range(16):
        raw["uses"].append(dict(raw["uses"][0], name=f"Melody {i}"))
    raw["reminders"].extend(f"Note {i}" for i in range(5))
    path.write_text(json.dumps(raw), encoding="utf8")


def temporary_connection(conn, path):
    conn.execute("PRAGMA synchronous = OFF")


folder = tempfile.TemporaryDirectory()
root = Path(sys.argv[3]) if mixed else Path(folder.name)
mode = sys.argv[1] if sys.argv[1:] and not mixed else "screens"
settings = root / "settings"
data = root / ("alternate.json" if mode == "reserved" else "im-content.json")
DB = str(root / "bot.db")
game.GAME = replace(game.GAME, env_file=str(settings), data_dir=str(root), db_default=DB,
                    read_result="imbot.history:absent" if mode == "description" else game.GAME.read_result,
                    schema=replace(game.GAME.schema, functions=("__main__:temporary_connection",)))
if mode != "missing":
    settings.write_text(("DISCORD_TOKEN=offline\n" if mode != "token" else "") +
                        ("IM_APPLICATION_ID=432\n" if mode != "id" else "") +
                        ("IM_CONTENT_FILE=alternate.json\n" if mode == "reserved" else ""), encoding="utf8")
if mode in ("broken", "reserved"):
    data.write_text("{}", encoding="utf8")
elif mode != "content":
    # A mixed-version replay switches the content and the code together on restart.
    populate(data, tree / "tests/im_fixture.json")
if mode == "reserved":
    os.environ["COC_DB_PATH"] = str(data)
if mode not in ("screens", "wounds", "treatment", "gear", "attacks"):
    isolate(read_settings=True)
    try:
        runpy.run_module("apps.im_bot.main", run_name="__main__")
    except SystemExit as exc:
        assert not Path(DB).exists()
        print(str(exc).replace(str(settings), "settings").replace(str(data), "content"))
        folder.cleanup()
        sys.exit(0)
    raise AssertionError("launcher continued")

from apps.im_bot import main, commands
from engine.discord import channels, post_views, rolls, roll_posts
if (tree / "engine/discord/roll_access.py").is_file():
    from engine.discord import roll_access
else:  # Mixed-version playback also loads the tree before roll access moved.
    from engine.discord import rolls as roll_access
from engine.discord.controls import bare
from engine.storage.generation import BARE_LIMIT
from engine.discord.bot import GameBot
import discord
from engine.rolling import dice
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from fakes import fake_interaction, fake_thread, source_message
import im_attacks
import im_gear
import im_wounds
from roll_screen_game import A, B, C, HERE, body, click, interaction as message, key, names, reply, restart, submit

requests = count(20001 if mixed and sys.argv[4] == "press" else 10001)
missed = []
now = 2000000000


def query(sql):
    with get_conn(DB) as tx:
        return [tuple(row) for row in tx.execute(sql)]


def pool(n=1):
    return query(f"SELECT fate_total,fate_now,fate_extra FROM im_sheets WHERE character_id={n}")[0]


async def boot():
    bot = GameBot(DB)
    bot._connection.user = SimpleNamespace(id=432)
    bot.http.request = AsyncMock(side_effect=AssertionError("offline"))
    bot.tree.sync = AsyncMock(return_value=[])
    await bot.setup_hook()
    bot.tree.sync.assert_awaited_once()
    bot.http.request.assert_not_awaited()
    assert not query("SELECT 1 FROM sqlite_master WHERE name='investigators'")
    return bot


def interaction(bot, user, channel, request):
    it = fake_interaction(user)
    it.id, it.client, it.channel_id = request or next(requests), bot, channel
    it.channel = fake_thread(channel, None, discord.ChannelType.text)
    return it


def button(view, label):
    result = [item for item in view.children if getattr(item, "label", None) == label]
    assert len(result) == 1, (label, [getattr(item, "label", None) for item in view.children])
    assert len(bare(result[0].custom_id)) <= BARE_LIMIT
    return result[0]


async def command(bot, path, user=A, channel=HERE, block=None, **options):
    it = message(bot, user=user, channel=channel, block=block)
    target = bot.tree
    for word in path.split():
        target = target.get_command(word)
    args = (target.binding, it) if target.binding else (it,)
    names = {p.display_name: p.name for p in target.parameters}
    await target.callback(*args, **{names.get(k, k): v for k, v in options.items()})
    return it


async def press(bot, page, label, user=A):
    it = message(bot, user=user)
    it.message = SimpleNamespace(flags=SimpleNamespace(ephemeral=True))
    if label == "Confirm":
        source_message(it, page["view"])
    await button(page["view"], label).callback(it)
    return it


async def make_sheet(bot, name, user):
    page = reply(await command(bot, "sheet", user, name=name))
    assert name in page["body"], page
    menu = reply(await press(bot, page, "Edit", user))
    scores = ("Characteristics", ("Spark: 44",))
    if mixed and not any(b.label == scores[0] for b in menu["view"].children):
        scores = ("Characteristics 1 · Spark", ("44", "", "", "", ""))
    for label, inputs in [scores, ("Fate", ("9", "9", "6"))]:
        form = reply(await press(bot, menu, label, user))
        if label == "Fate" and user == A:
            typo = reply(await submit(bot, form, "nine", "9", "6", user=user))["body"]
            # During an upgrade the old sender still uses its own refusal wording.
            from engine.text import box_text
            if mixed and "box_refused" not in box_text.ENGLISH:
                assert typo == "Check Fate total and try again. Nothing on this form was saved.", typo
            else:
                assert "Check Fate total" in typo and "> Fate total · nine" in typo, typo
                assert "Nothing on this form was saved." in typo and "Nothing was saved." not in typo, typo
        await submit(bot, form, *inputs, user=user)
        page = reply(await command(bot, "sheet", user, sheet=1 if user == A else 2))
        menu = reply(await press(bot, page, "Edit", user))
    prompt = reply(await press(bot, page, "Finish", user))
    assert "8 blank" in prompt["body"], prompt
    await click(bot, key(prompt, "Confirm"), user=user)
    assert pool(1 if user == A else 2) == (9, 9, 6)


def tree_limits(entries):
    for entry in entries:
        assert 0 < len(entry["name"]) <= 32 and 0 < len(entry["description"]) <= 100
        assert len(entry.get("options", [])) <= 25 and len(entry.get("choices", [])) <= 25
        for item in entry.get("choices", []):
            assert 0 < len(item["name"]) <= 100 and len(str(item["value"])) <= 100
        tree_limits(entry.get("options", []))


def post(it):
    assert len(it.sent) == 1, it.response.calls
    msg = it.sent[0]
    assert len(msg.data["embed"]) <= 6000 and len(body(msg.data)) <= 4096
    return msg


async def mixed_post(bot, phase):
    """A real public offer is pressed once after switching the engine on the same database."""
    from roll_screen_game import Message
    transfer = root / "offer.json"
    if phase == "make":
        await make_sheet(bot, "Amber", A)
        initial = post(await command(bot, "test", subject="Spark"))
        editor = reply(await press(bot, reply(await command(bot, "sheet", sheet=1)), "Edit"))
        title = next(label for label in names(editor) if label.startswith("Characteristics"))
        opened = reply(await press(bot, editor, title))
        transfer.write_text(json.dumps([initial.id, key(initial.data, ADD), title,
                                        button(editor["view"], title).custom_id, bare(opened.custom_id)]))
    else:
        mid, offer, title, button_id, form_id = json.loads(transfer.read_text())
        original = Message({}, "channel")
        assert original.id == mid
        before = pool()
        purchase = await click(bot, offer, message=mid)
        assert pool() == (before[0], before[1] - 1, before[2]) and "bought +1" in body(reply(purchase))
        assert original.edits == 1 and "bought +1" in body(original.data), original.data
        before = query("SELECT * FROM im_characteristics")
        posted = discord.ui.View()
        posted.add_item(discord.ui.Button(label=title, custom_id=button_id))
        answer = reply(await click(bot, bare(button_id), source=posted))
        if (tree / "engine/table/typed_box.py").exists():
            assert answer.title == "Characteristics" and "Spark: 44" in answer.box.input.default
        else:
            assert "Characteristics 1 · Spark" in names(answer)
        expired = reply(await click(bot, form_id, modal=True))
        # The receiving version supplies the expiry notice on mixed-version presses.
        from engine.text import box_text
        notice = ("This screen timed out or the bot restarted. Nothing was saved by this press."
                  if hasattr(box_text, "outdated") else "This form expired.")
        assert notice in expired["body"] and any(s.startswith("Characteristics") for s in names(expired))
        assert query("SELECT * FROM im_characteristics") == before
    await bot.close()


async def campaign_posts(bot):
    """A followup can reach a linked place that refuses ordinary posts, but must never repeat a part."""
    refused = discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Cannot post")

    async def publish(text, *sends):
        it = interaction(bot, A, HERE, None)
        await it.response.send_message("Saved", ephemeral=True)
        it.channel.send = AsyncMock(side_effect=sends)
        posted = await post_views.publish(it, DB, 1, [str(HERE)], text, "en")
        assert it.channel.send.await_count == len(sends)
        return posted, it.followup.calls

    posted, calls = await publish("Left", refused)
    assert posted and len(calls) == 1 and calls[0][0] == ("Left",) and not calls[0][1].get("ephemeral")
    posted, calls = await publish("Joined", None)
    assert posted and not calls
    posted, calls = await publish("Long post. " * 200, None, refused)
    assert not posted and len(calls) == 1 and calls[0][1]["ephemeral"]


def corruption_balances():
    """An independent purse of counters. Undo puts counters aside, redo returns just those counters."""
    from imbot import corruption, corruption_changes

    talent = dict(entry="blue_string", option="Harbour", taking=1)
    protection = dict(entry="pollen", option="", taking=1)
    extra = (1, "malignancy", "Rain", "", 3)
    visited = set()

    def sweep(track, purse, aside, actions, *, due=False, held=False, wet=False, protected=False):
        visible = due and len(purse) > 4 and not protected
        assert (track.total, bool(track.due)) == (len(purse), visible), actions
        if len(actions) == 6:
            return
        # Equal model and sheet states at this depth have identical remaining sequences.
        state = (len(actions), purse, aside, due, held, wet, protected, repr(track))
        if state in visited:
            return
        visited.add(state)
        for amount in (-9, -2, 1, 6):
            changed = replace(track, takings=track.takings.copy())
            changed.gain(amount)
            coins = purse[:amount] if amount < 0 else purse + "x" * amount + ("xxx" if wet else "")
            debt = due if amount < 0 else len(coins) > 4 and (due or not protected)
            sweep(changed, coins, aside, actions + [amount], held=held, wet=wet, protected=protected,
                  due=debt)
        sweep(replace(track, entries=[] if wet else [extra]), purse, aside, actions + ["toggle row"],
              due=due, held=held, wet=not wet, protected=protected)
        if visible:
            changed = replace(track)
            corruption_changes._resolve(None, changed, "hand_pass", [], None)
            sweep(changed, purse, aside, actions + ["pass"], held=held, wet=wet)
        changed = replace(track, takings=track.takings.copy())
        lines = []
        after = ([talent] if held else []) + ([] if protected else [protection])
        corruption_changes.adjust_grants(changed, track.held, after, lines)
        assert any(line.startswith("Threshold check paused.") for line in lines) == visible, actions
        sweep(changed, purse, aside, actions + ["toggle protection"], due=due, held=held,
              wet=wet, protected=not protected)
        changed = replace(track, takings=track.takings.copy())
        after = ([] if held else [talent]) + ([protection] if protected else [])
        corruption_changes.adjust_grants(changed, track.held, after, [])
        if held:
            keep = max(0, len(purse) - len(aside))
            sweep(changed, purse[:keep], purse[keep:], actions + ["remove"], due=due, wet=wet, protected=protected)
        else:
            coins = aside if aside is not None else ("xxxxxxxx" if wet else "xxxxx")
            sweep(changed, purse + coins, coins, actions + ["take"], due=due or (aside is None and not protected),
                  held=True, wet=wet, protected=protected)

    track = corruption.Track(0, False, {}, {"mutation": 2, "malignancy": 2}, 0, [], [])
    sweep(track, "", None, [])
    # A temporary score advance can hide an unpaid check but cannot settle it.
    track.gain(5)
    higher = replace(track, limits={"mutation": 3, "malignancy": 2})
    assert not higher.due and replace(higher, limits=track.limits).due
    corruption_changes._resolve(None, track, "hand_pass", [], None)
    assert not replace(track, limits={"mutation": 1, "malignancy": 2}).due
    track.total = 0
    # A repeatable grant in a single form submission is two gains, each with its own extra.
    track.entries = [extra]
    with patch.dict(corruption.content().talents.entries["blue_string"], repeat="choose"):
        corruption_changes.adjust_grants(track, [], [talent, dict(talent, taking=2, option="Garden")], [])
    assert track.total == 16


async def check():
    global now
    bot = await boot()
    if mixed:
        return await mixed_post(bot, sys.argv[4])
    if mode in ("wounds", "treatment", "gear", "attacks"):
        # Wounds (in two halves), gear and attacks each run in their own interpreter, beside the rest.
        bot = await (im_gear.check(bot) if mode == "gear" else im_attacks.check(bot) if mode == "attacks"
                     else im_wounds.check(bot, mode == "treatment"))
        return await bot.close()
    corruption_balances()
    await campaign_posts(bot)
    from apps.im_bot import influence
    gone = interaction(bot, A, HERE, None)
    gone.data = {"component_type": 2}
    await influence.reopen(gone, "inf:ask:999999:1:0")
    assert "out of date" in str(gone.followup.calls)
    entries = {c.name: c.to_dict(bot.tree) for c in bot.tree.get_commands()}
    tree_limits(entries.values())
    for name in ("test", "answer"):
        opts = {o["name"]: o for o in entries[name]["options"]}
        for field in ("buy", "buy_extra", "advantage", "disadvantage"):
            assert opts[field]["min_value"] == 0 and opts[field]["max_value"] == 100
        for field in ("value", "modifier", "added"):
            assert opts[field]["min_value"] < 0 < opts[field]["max_value"]
        assert len(opts["difficulty"]["choices"]) == 7 and len(opts["kind"]["choices"]) == 3
        assert opts["subject"]["autocomplete"] and opts["sheet"]["autocomplete"]
    assert opts["contest"]["autocomplete"] and "opposed" not in opts
    other = next(o for o in entries["fate"]["options"] if o["name"] == "other")
    assert len(next(o for o in other["options"] if o["name"] == "use")["choices"]) == 18
    thread = message(bot)
    thread.channel = fake_thread(HERE, None)
    thread.guild_id = 456
    thread.client = SimpleNamespace(db_path=DB, get_channel=lambda _: None,
                                    fetch_channel=AsyncMock(side_effect=PermissionError))
    assert await channels.channel_scope(thread) is not None
    # Only this tree's screens use the guide checker. The mixed replay can load older tests without it.
    from help_names import help_check_guide
    from engine.text.i18n import CATALOG
    from engine.discord import help

    # A new player's starting card, then every topic opened as a press on an expired panel.
    start = reply(await command(bot, "help"))
    assert "/sheet name:" in start["embed"].description
    help_check_guide(unittest.TestCase(), bot.tree, (k for k in CATALOG if k.startswith(("im_start_", "im_also_"))))
    help_check_guide(unittest.TestCase(), bot.tree, ("camp_players_text", "camp_help_more_text", "help_corr_text",
                                                    "help_extended_text",
                                                    "help_standing_text", "help_standing_gm_text",
                                                    "infl_player_help", "infl_gm_help", "infl_failed", "infl_place", "infl_relink"))
    # Unknown membership must not offer standalone advice, even from a saved page address.
    busy = sqlite3.OperationalError("database is locked")
    busy.sqlite_errorcode = sqlite3.SQLITE_BUSY
    with patch.object(help, "get_conn", side_effect=busy):
        opened = message(bot)
        opened.data = {"component_type": 2}
        await help.restore(opened, help.PREFIX + "p:xp:0")
        fallback = reply(opened)
        assert "busy" in fallback["embed"].description
        assert "xp" not in {option.value for option in fallback["view"].menu.options}
    cards = [start["embed"]]
    for option in start["view"].children[0].options:
        opened = message(bot)
        opened.data = {"component_type": 3, "values": [option.value]}
        await help.restore(opened, help.PREFIX + "m")
        cards.append(reply(opened)["embed"])
        assert cards[-1].title == option.label, (cards[-1].title, option.label)
        view = reply(opened)["view"]
        while hasattr(view, "next_button") and not view.next_button.disabled:
            opened = message(bot)
            await view.next_button.callback(opened)
            page = reply(opened)
            cards.append(page["embed"])
            view = page["view"]
    guide = "\n".join(card.description for card in cards)
    for part in ("Note 4", "Ask the guild", "/fate other", "restart", "GM", "30 minutes", "/answer", "newly available",
                 "/xp award", "/xp spend", "/xp manual", "talent:True", "Lantern festival", "guided:True",
                 "Creation XP", "Finish starts play", "Continue to editor"):
        assert part in guide, part
    assert all(len(card.description or "") <= 4096 for card in cards)
    await make_sheet(bot, "Amber", A)
    await make_sheet(bot, "Birch", B)
    patron_readers(bot)
    for path in ("sheet", "fate session", "fate other"):
        args = {"use": "Chorus"} if path == "fate other" else {}
        assert "doesn’t match any of your sheets" in reply(await command(bot, path, sheet=2, **args))["body"]
    assert query("SELECT finished FROM im_sheets") == [(1,), (1,)]
    it = message(bot)
    it.namespace = SimpleNamespace(value=None, sheet=None)
    assert [o.value for o in await commands._sheets(it, "")] == [1]
    assert any("Kiting" in o.name for o in await commands._subjects(it, "kit"))
    assert len(await commands._subjects(it, "")) == 25
    it.namespace.sheet = 2
    assert not await commands._subjects(it, "")
    first = post(await command(bot, "test", subject="Kiting", sheet=1, difficulty="Stormy", modifier=-20,
                               advantage=1, disadvantage=2, added=-1, buy=1, buy_extra=1))
    print("Full test", len(first.data["embed"]), body(first.data), sep="\n")
    for text in ("Amber <@872>", "Target 11", "-13 (Stormy) -20", "Advantage 3, Disadvantage 2",
                 "86 → 68", "typed -1", "-6 SL · Dust", "ordinary Fate · Advantage", "extra Fate · Advantage"):
        assert text in body(first.data)
    assert pool() == (9, 8, 5)
    assert "#1" in reply(await command(bot, "rolls"))["body"]
    assert names(reply(await command(bot, "rolls", number=1))) == names(first.data)
    assert not names(reply(await command(bot, "rolls", B, number=1)))
    assert "#1" not in reply(await command(bot, "rolls", B))["body"]
    bot = await offers(bot, first)
    bot = await contests(bot)
    bot = await outside(bot)
    bot = await replay_deleted_form(bot)
    await patron_race(bot)
    await bot.close()


async def patron_race(bot):
    """The first followup inherits the visibility of a waiting slash command's defer."""
    place = 931
    await command(bot, "campaign create", C, place, name="Harbour")
    start = bot.tree.get_command("patron").callback
    shared, private = (interaction(bot, C, place, None) for _ in range(2))
    shared.type = private.type = discord.InteractionType.application_command

    async def send(*args, **kwargs):
        await asyncio.sleep(0)  # Give the second command the lock wait during delivery.
        return SimpleNamespace(id=600)

    shared.channel.send = send
    await asyncio.gather(start(shared, action="create"), start(private, action="private"))
    (kind, _, options), = private.response.calls
    (args, followup), = private.followup.calls
    assert "already has a patron" in args[0] and followup["ephemeral"]
    assert kind == "defer" and options.get("ephemeral"), (kind, options)

    from apps.im_bot import patrons as screen
    from imbot import patron_pdf as pdf
    cid, = query("SELECT campaign_id FROM im_patrons")[0]
    at = screen.Address(cid, str(place), 1, gm=True, actor=str(C))
    with patch.object(pdf, "BLANK", "absent.pdf"), unittest.TestCase().assertLogs(pdf.log):
        export = message(bot, user=C, channel=place)
        await screen.download(export, at, gm=True)
        upload = await command(bot, "patron", C, place, sheet=SimpleNamespace())
        for request in (export, upload):
            words = reply(request)["body"]
            assert "isn’t installed" in words and "absent.pdf" not in words and not request.sent

    # Removing the assistant during the first send must cut off the rest of the private preview.
    from engine.table.roster import roster
    with get_conn(DB) as tx:
        roster(tx).set_assistant(C, cid, B, True)
    it = interaction(bot, B, place, None)
    await it.response.defer(ephemeral=True, thinking=True)
    send = it.followup.send

    async def revoke(*args, **kwargs):
        result = await send(*args, **kwargs)
        if len(it.followup.calls) == 1:
            with get_conn(DB) as tx:
                roster(tx).set_assistant(C, cid, B, False)
        return result

    it.followup.send = revoke
    fields = dict.fromkeys(pdf.NAMES, "")
    for faction, score, contact, intel in pdf.GRID:
        fields.update({faction: "Orchard", score: "-2", contact: "C" * 120, intel: "I" * 180})
    from apps.im_bot import patron_upload
    await patron_upload._preview(it, at=at._replace(actor=str(B)), fields=fields, answers={})
    assert all(opts["ephemeral"] and not opts.get("view") for _, opts in it.followup.calls)
    first, last = it.followup.calls
    assert "INTEL 1" in first[0][0] and "current GM" in last[0][0] and "INTEL" not in last[0][0]


def patron_headings(card, view=None, form=None):
    # Discord does not resolve mentions here. Values and descriptions may credit the author.
    labels = [card.title, card.footer.text, *(field.name for field in card.fields)]
    if view:
        for item in view.children:
            labels.extend([getattr(item, "label", ""), getattr(item, "placeholder", "")])
            for option in getattr(item, "options", ()):
                labels.extend([option.label, option.description])
    if form:
        labels.append(form.title)
    for text in labels:
        assert not re.search(r"<[@#][!&]?\d+>|\b\d{17,20}\b", text or ""), text


def patron_readers(bot):
    """Sweep every public step and form before and after Finish, with planted GM values."""
    from apps.im_bot import patrons as screen
    from engine.errors import InvalidState
    from engine.table.roster import roster
    from imbot import patrons

    with get_conn(DB) as source, get_conn(root / "reader.db") as tx:
        source.backup(tx)
        table = roster(tx)
        cid = table.create(C, "Lantern", HERE).id
        table.invite(C, cid, A)
        table.join(A, cid, 1)
        receipts = []
        seen = []
        for key, value, op in (
            ("create", None, ""), ("faction", "Lantern Guild", ""), ("duty", "Lamplighter", ""),
            ("motivation", "Shelter", ""), ("demeanour", "Patient", ""), ("boons", None, "done"),
            ("liabilities", "Brass Shadow", ""), ("notes", "Violet", ""), ("notes2", "Saffron", ""),
            ("background", "Bridge", ""), ("influence", ["Thorns", "-6", "Whisper", "Raven"], 2),
            ("influence", None, "review"), ("payment", "Tin", ""), ("name", "Lark", ""),
            ("finish", None, ""), ("influence", ["Embers", "7", "Quill", "Charcoal"], 0)):
            notice, phase = patrons.change(tx, HERE, C, cid, len(receipts), key, value, op=op, gm=True)
            receipts.append(notice)
            doc = patrons.read(tx, HERE, A, cid)
            seen.extend((doc, patrons.notice(tx, doc), patrons.history(tx, HERE, A, cid),
                         doc.options("liabilities"), doc.effects()))
            for step in ["", *doc.editable()]:
                card, view = screen._board(doc, str(HERE), step)
                patron_headings(card, view)
                seen.extend((card.to_dict(), view.to_components(), doc.options(step)))
                if step in patrons.TEXT:
                    at = screen.Address(cid, str(HERE), doc.revision, actor=str(A), key=step)
                    form = screen.Edit(at, doc, None)
                    patron_headings(card, form=form)
                    seen.append(form.to_dict())
            if key == "background":
                log = patrons.history(tx, HERE, A, cid)
                card, view = screen._board(doc, str(HERE), history=log)
                seen.extend((card.to_dict(), view.to_components()))
                with unittest.TestCase().assertRaises(patrons.ConfirmReset) as error:
                    patrons.change(tx, HERE, A, cid, doc.revision, "faction", "Orchard")
                at = screen.Address(cid, str(HERE), doc.revision, actor=str(A), key="faction")
                warning = (str(error.exception), at, "Orchard", "")
                card, view = screen._board(doc, str(HERE), "faction", prompt=warning)
                seen.extend((card.to_dict(), view.to_components()))
        private = patrons.read(tx, HERE, C, cid, gm=True)
        patron_headings(screen._sheet(private))
        influence_readers(bot, tx, cid)
        assert "Brass Shadow" in str(screen._sheet(private).to_dict())
        assert "Whisper" in str(patrons.history(tx, HERE, C, cid, gm=True))
        case = unittest.TestCase()
        for reader in (patrons.read, patrons.history):
            with case.assertRaises(InvalidState):
                reader(tx, HERE, A, cid, gm=True)
            with case.assertRaises(InvalidState):
                reader(tx, HERE, B, cid)
        doc = patrons.read(tx, HERE, A, cid)
        it = interaction(bot, A, HERE, None)
        view = screen.sheets.Controls(it)
        card = screen._editor(view, screen.Address(cid, str(HERE), doc.revision, reader=True), doc)
        assert "Lantern Guild +3" in str(card.to_dict())
        assert all(getattr(item, "label", "") != "GM view" for item in view.children)
        from imbot import patron_pdf
        party = patron_pdf.values(doc, gm=False)
        assert party == patron_pdf.values(private, gm=False)
        assert party["FACTION 1"] == "Lantern Guild" and party["INFL 1"] == "+3"
        assert not party["LIABILITIES"] and not party["NOTES 2"]
        with case.assertRaises(InvalidState):
            patron_pdf.values(doc, gm=True)
        shown = str((seen, receipts, card.to_dict(), view.to_components(), party))
        for marker in ("Brass Shadow", "Violet", "Saffron", "Thorns", "Whisper", "Raven", "Embers",
                       "Quill", "Charcoal", "-6", "+7"):
            assert marker not in shown, marker
        # One stale rename, one followed, one never shared, a reveal and a removal.
        for key, value, op in (("follow", 1, ""), ("influence", ["Orchard", "2", "Veil", ""], 1),
                               ("influence", ["Harbour", "1", "", ""], 3), ("reveal", 3, ""),
                               ("influence", ["Birch", "-1", "", ""], 4), ("follow", 4, ""),
                               ("influence", ["", "", "", ""], 4)):
            patrons.change(tx, HERE, C, cid, doc.revision, key, value, op=op, gm=True, confirmed=True)
            doc = patrons.read(tx, HERE, A, cid)
        current = patrons.read(tx, HERE, C, cid, gm=True)
        board, buttons = screen._board(doc, str(HERE))
        reader = screen._editor(screen.sheets.Controls(it),
                                screen.Address(cid, str(HERE), doc.revision, reader=True), doc)
        pdf = patron_pdf.values(doc, gm=False)
        assert pdf == patron_pdf.values(current, gm=False)
        assert (pdf["INFL 1"], pdf["INFL 2"], pdf["INFL 3"]) == ("+3", "+2", "+1")
        for card in (reader, board):
            shown = str(card.to_dict())
            assert all(name in shown for name in ("Lantern Guild +3", "Orchard +2", "Following", "Harbour +1"))
            assert "Birch" not in shown
        assert not pdf["FACTION 4"] and "Birch" in str(patrons.history(tx, HERE, A, cid))
        output = str((doc, board.to_dict(), buttons.to_components(), reader.to_dict(), pdf,
                      patrons.history(tx, HERE, A, cid), patrons.notice(tx, doc),
                      patrons.sheet_link(tx, 1, HERE), doc.options("liabilities"), doc.effects()))
        for marker in ("Brass Shadow", "Violet", "Thorns", "Whisper", "Quill", "Veil", "Embers", "+7", "-6", "Charcoal"):
            assert marker not in output, marker
        patron_files(private)


def influence_readers(bot, tx, cid):
    """A never-shown contact or faction cannot become visible through a private answer."""
    from apps.im_bot import patrons as screen
    from engine.errors import InvalidState
    from engine.storage.connection import using_connection
    from engine.table import actions, audience, contracts, results
    from engine.table.records import Action, About, Request, Viewer
    from imbot import cast, history, influence, patron_pdf, patrons, sheet

    user, gm, channel = str(A), str(C), str(HERE)
    with using_connection(DB, tx):
        req = Request(str(next(requests)), user, channel, Action("start_test", 1), in_place=True)
        outcome = actions.start_test(DB, req, "Spark", {}, clock=lambda: now)
        number, = outcome.tests
        assert influence.player(tx, user, channel, number, 1, 0)[0]
        _, doc, _, reading, _ = influence.review(tx, gm, channel, number, 1)
        chosen = influence.Selection.bind(doc, 2, reading)
        assert influence.decide(tx, gm, channel, number, 1, "private", chosen)[0]
        detail = influence.review(tx, gm, channel, number, 1)[-1]
        assert "Thorns -6" in detail and "-12 SL" in detail and "-16 SL" in detail
        with unittest.TestCase().assertRaises(InvalidState):
            influence.review(tx, user, channel, number, 1)
        state = results.position(tx, About("test", number), now)
        assert state.result.detail.final.score == -4
        page = contracts.Viewing(user, 1, channel=channel, access=audience.EDIT)
        seen = [sheet.sheet_view(tx, 1, "", page, "private"), cast.log(tx, 1, "Amber"),
                influence.owner_lines(tx, 1), influence.latest(tx, number), influence.queue(tx, cid),
                influence.player(tx, user, channel, number, 1, 0), state]
        it = interaction(bot, A, HERE, None)
        posts = roll_posts.Posts(it, rolls.press)
        for public in (False, True):
            copy = posts.draw(number, public=public)
            seen.extend((copy["content"], copy["embed"].to_dict(), copy["view"].to_components()))
            for size in ("line", "full", "post"):
                seen.append(history.show_result(tx, state, Viewer(user, 1), "channel" if public else "private", size))
        party = patrons.read(tx, HERE, A, cid)
        board, view = screen._board(party, channel)
        reader = screen._editor(screen.sheets.Controls(it), screen.Address(cid, channel, party.revision,
                                                                          reader=True), party)
        seen.extend((party, board.to_dict(), view.to_components(), reader.to_dict(), patrons.history(tx, HERE, A, cid),
                     patrons.notice(tx, party), patrons.sheet_link(tx, 1, HERE), patron_pdf.values(party, gm=False),
                     patron_pdf.values(doc, gm=False)))
        shown = str(seen)
        assert "GM answered privately" in shown and "Unadjusted result" in shown
        for marker in ("Thorns", "Whisper", "Raven", "-6 SL", "-12 SL", "-16 SL"):
            assert marker not in shown, marker


def patron_files(doc):
    from imbot import patron_import, patron_pdf as pdf
    from engine.errors import InvalidState
    from im_patron_form import NAMES, form

    case = unittest.TestCase()
    with case.assertLogs(pdf.log, level="WARNING") as missing, case.assertRaisesRegex(InvalidState, "installed"):
        pdf.installed()
    path = root / "patron.pdf"
    assert str(path) in " ".join(missing.output)
    try:
        from pypdf import PdfReader
    except ImportError:
        return
    from io import BytesIO
    path.write_bytes(form(names=NAMES[:-1]))
    with case.assertLogs(pdf.log, level="WARNING") as missing, case.assertRaisesRegex(InvalidState, "installed"):
        pdf.installed()
    assert "INTEL 11" in str(missing.output)
    for unsafe in (form(defaults={"NOTES 2": "HiddenDefault"}),
                   form({"Other": "HiddenDefault"}, names=(*NAMES, "Other"))):
        path.write_bytes(unsafe)
        with case.assertLogs(pdf.log) as logs, case.assertRaisesRegex(InvalidState, "installed"):
            pdf.installed()
        assert "HiddenDefault" not in str(logs.output) and str(path) in " ".join(logs.output)
    path.write_bytes(form())
    # The isolated interpreter needs its own dependency, even when the parent has it.
    missing_library = SimpleNamespace(stdout=b'[["pypdf"], null]\n')
    with patch("subprocess.run", return_value=missing_library), case.assertLogs(pdf.log) as logs, \
            case.assertRaisesRegex(InvalidState, "installed"):
        pdf.installed()
    assert "PDF helper could not load pypdf" in str(logs.output)
    with case.assertRaisesRegex(InvalidState, "encrypted"):
        pdf.read(form(encrypted=True))
    with case.assertRaisesRegex(InvalidState, "too large"):
        pdf.read(b"x" * (pdf.MAX_BYTES + 1))

    # Exercise the actual reader, including normalization into an independent, initially empty record.
    doc.public.update(background="B" * 300, boons=["Signal Bell"], authors=[str(C)])
    doc.secret.update(notes="one\n---\ntwo", notes2="HiddenGlyph🚦" + "S" * 388, liabilities=["Brass Shadow", None],
                      authors=[str(C)] * 2)
    doc.secret["rows"][-1] = ["Rook", 0, "", "X" * 180]
    expected = dict.fromkeys(NAMES, "")
    expected.update({"PATRON NAME": "Lark", "FACTION": "Lantern Guild", "DUTY": "Lamplighter",
                     "MOTIVATION": "Shelter", "DEMEANOUR": "Patient", "PAY GRADE": "Tin",
                     "BOONS": "Spare Wick\nSignal Bell", "LIABILITIES": "Brass Shadow\n-",
                     "NOTES 1": "B" * 300, "NOTES 2": "one\n\\---\ntwo\n---\nHiddenGlyph🚦" + "S" * 388,
                     "FACTION 1": "Embers", "INFL 1": "+7", "CONTACTS 1": "Quill", "INTEL 1": "Charcoal",
                     "FACTION 2": "Orchard", "INFL 2": "-3",
                     "FACTION 3": "Thorns", "INFL 3": "-6", "CONTACTS 3": "Whisper", "INTEL 3": "Raven",
                     "FACTION 11": "Rook", "INFL 11": "+0", "INTEL 11": "X" * 180})
    import logging
    blank = pdf.installed()
    with patch("subprocess.run", side_effect=AssertionError("unchanged blank checked again")):
        assert pdf.installed() == blank
    with case.assertLogs(level="WARNING") as logs:
        data, warnings = pdf.fill(blank, pdf.values(doc, gm=True))
        logging.warning("ordinary log still works")
    assert "ordinary log" in str(logs.output) and "HiddenGlyph" not in str(logs.output)
    assert "NOTES 1" in warnings and "NOTES 2" in warnings and "INTEL 11" in warnings
    fields = pdf.read(data)
    assert fields == expected
    assert all(not f.get("/Ff", 0) & 1 for f in PdfReader(BytesIO(data)).get_fields().values())
    fresh = type(doc)(doc.campaign, 0, "private", dict(boons=[], authors=[], by={}),
                      dict(liabilities=[], authors=[], rows=[]))
    # A Duty edit must leave automatic rows following the choices in either scope,
    # even when a GM export carries the old scores in its grid.
    draft = patron_import.propose(fresh, {**fields, **dict.fromkeys(pdf.ROW_BOXES, "")}, {}, C)
    draft.revision = 1
    assert draft.secret["rows"][1][:2] == ["Orchard", -2]
    with patch.dict(patron_import.catalogue()["boons"], {"Blue Lens": {"changes": {"Orchard": 2}}}):
        for gm in (False, True):
            edited = {**pdf.values(draft, gm=gm), "DUTY": "Glassblower"}
            updated = patron_import.propose(draft, edited, {}, C)
            assert updated.secret["rows"][1][:2] == ["Orchard", 0]
            assert not updated.secret.get("manual") and not updated.secret.get("pending")
    result = patron_import.propose(fresh, fields, {}, C)
    assert result.secret["rows"] == doc.secret["rows"]
    assert result.secret["notes"] == "one\n---\ntwo" and result.secret["notes2"] == "HiddenGlyph🚦" + "S" * 388
    assert pdf.values(result, gm=True) == expected
    party, _ = pdf.fill(blank, pdf.values(doc, gm=False))
    assert all(value not in party for value in (b"HiddenGlyph", b"Whisper", b"Charcoal", b"Brass Shadow"))
    public = pdf.read(party)
    assert not any(public[k] for k in ("NOTES 2", "LIABILITIES", "INTEL 1", "CONTACTS 1"))
    proposed = patron_import.propose(doc, {**public, "PATRON NAME": "Kite"}, {}, C)
    assert proposed.secret == doc.secret and proposed.public["name"] == "Kite"
    assert proposed.public["starting"] == doc.public["starting"]
    assert pdf.notes("---  \r\nsecond\r\\---") == ("", "second\n---")
    with case.assertRaisesRegex(InvalidState, "separator"):
        pdf.notes("first\n---\nsecond\n---  \nthird")
    # A route change can leave a choice that is valid to retain but unavailable to add.
    # A literal leading slash must not select the similarly named ordinary entry.
    with patch.dict(patron_import.catalogue()["boons"], {"Restricted": {"guide": True}, r"\Signal Bell": {}}):
        with case.assertRaises(patron_import.Pick) as pick:
            patron_import.propose(doc, {**fields, "BOONS": "Restricted"}, {}, C)
        assert "Restricted" not in pick.exception.names
        edited = patron_import.propose(doc, {**fields, "BOONS": r"\Signal Bell"}, {}, C)
        assert edited.public["boons"] == [r"\Signal Bell"]
        edited.public.update(boons=["Restricted"], demeanour="Patien")
        again = patron_import.propose(edited, {**pdf.values(edited, gm=True), "PATRON NAME": "Kite"}, {}, C)
        assert again.public["boons"] == ["Restricted"] and again.public["demeanour"] == "Patien"
    from imbot import patron_reveals
    doc.public.update(starting=[["Orchard", 2], ["Orchard", 4]], contact_scores=[1])
    doc.known = patron_reveals.initial(doc, "At creation", legacy=True)
    party = pdf.values(doc, gm=False)
    assert party["FACTION 1"] == "Orchard" and party["FACTION 2"] == "Orchard contact"
    assert not party["CONTACTS 2"] and not party["INTEL 2"]
    # A full legacy grid may have creation pairs with no live counterpart.
    doc.public.update(starting=[[f"Past {i}", 2] for i in range(11)], contact_scores=[])
    doc.known = patron_reveals.initial(doc, "At creation", legacy=True)
    score = doc.known.assign(0)
    score.share(doc.known.live[0], "2026-01-15")
    party = pdf.values(doc, gm=False)
    assert "Embers +7" in party["NOTES 2"] and "Quill" not in party["NOTES 2"]
    assert party["FACTION 1"] == "Past 0" and party["FACTION 11"] == "Past 10"
    assert patron_import.party_copy(doc, party) == "party"


async def replay_deleted_form(bot):
    page = reply(await command(bot, "sheet", name="Ada"))
    number, = query("SELECT character_id FROM characters WHERE name='Ada'")[0]
    menu = reply(await press(bot, page, "Edit"))
    form = reply(await press(bot, menu, "Fate"))
    saved = await submit(bot, form, "9", "9", "6")
    assert pool(number) == (9, 9, 6)
    events = query("SELECT event_id FROM events")
    live = await submit(bot, form, "7", "7", "4")
    defaults = await submit(bot, form, *(field.component.default or "" for field in form.children))
    spend = reply(await command(bot, "xp spend", sheet=number))
    bot = await restart(bot)
    # Recovery must answer the old form even while a different connection owns the writer.
    with get_conn(DB) as writer, one_tx(writer):
        expired = await click(bot, bare(spend.custom_id), modal=True)
        assert expired.response.calls[0][0] == "defer"
        assert "This screen timed out or the bot restarted. Nothing was saved by this press." in reply(expired)["body"]
    recovered = await click(bot, bare(form.custom_id), modal=True)
    for retry in (live, defaults, recovered):
        page = reply(retry)
        assert page["body"].startswith("This form was already saved. This copy made no further changes."), page
        assert "Ada" in page["body"], page
        assert not retry.sent and "Edit" in names(page)
    assert events == query("SELECT event_id FROM events") and pool(number) == (9, 9, 6)
    page = reply(await command(bot, "sheet", sheet=number))
    decision = reply(await press(bot, page, "Delete"))
    await click(bot, key(decision, "Confirm"), source=decision["view"])
    bot = await restart(bot)
    events = query("SELECT event_id FROM events")
    replay = reply(await click(bot, bare(form.custom_id), modal=True, request=saved.id))
    assert replay["body"].splitlines()[-4:] == [
        "Fate total → 9", "Fate available → 9", "Extra Fate → 6", "This is no longer available."], replay
    assert not query(f"SELECT 1 FROM characters WHERE character_id={number}")
    assert events == query("SELECT event_id FROM events")
    return bot


def roll(*faces):
    sequence = iter(faces)
    dice.set_rng(SimpleNamespace(randint=lambda low, high: next(sequence)))


async def choose(bot, page, row):
    it = message(bot)
    it.message = SimpleNamespace(flags=SimpleNamespace(ephemeral=True))
    select, = [item for item in page["view"].children if isinstance(item, discord.ui.Select)]
    select._values = [str(row)]
    await select.callback(it)
    return reply(it)


ADD = "+1 SL · 1 ordinary Fate"
EXTRA = "+1 SL · 1 extra Fate"
BURN = "Burn 1 Fate · choose 1–100"
ANSWER = "Answer an opposed roll"


async def offers(bot, msg):
    old = key(msg.data, ADD)
    bot = await restart(bot)
    for kw, reason in ((dict(user=B), "character’s player"), (dict(channel=923), "another channel")):
        assert reason in reply(await click(bot, old, **kw))["body"]
    await click(bot, key(msg.data, "Keep original dice"))
    assert "kept original" in body(msg.data)
    await click(bot, key(msg.data, "Reverse again"))
    assert "86 → 68" in body(msg.data)
    form = reply(await click(bot, key(msg.data, "Set added SL")))
    assert form.title == "Set added SL"
    await submit(bot, form, "1")
    assert "typed +1" in body(msg.data) and pool() == (9, 8, 5)
    assert "out of date" in reply(await click(bot, old))["body"]
    extra = key(msg.data, EXTRA)
    paid = await click(bot, extra)
    await click(bot, extra, request=paid.id)
    await click(bot, extra)
    assert pool() == (9, 8, 4) and "bought +1" in body(msg.data)
    await click(bot, key(msg.data, "Reroll · 1 ordinary Fate"))
    assert "ordinary Fate · Reroll" in body(msg.data) and pool() == (9, 7, 4)
    assert not any("Reroll" in label for label in names(msg.data))
    form = reply(await click(bot, key(msg.data, BURN)))
    assert form.title == BURN
    prompt = reply(await submit(bot, form, "7"))
    assert "Burn one Fate" in prompt["body"]
    # the live Confirm answers a stranger as the recovered one does below
    assert "Only the person who opened this can use it." in reply(await click(bot, key(prompt, "Confirm"), user=B))["body"]
    bot = await restart(bot)
    for kw, why in ((dict(user=B), "Only the person who opened this can use it."), (dict(channel=923), "original channel")):
        assert why in reply(await click(bot, key(prompt, "Confirm"), **kw))["body"]
    assert pool() == (9, 7, 4)
    await click(bot, key(prompt, "Confirm"))
    assert pool() == (8, 6, 4) and "Chosen 07" in body(msg.data), (pool(), body(msg.data))
    assert query("SELECT count(*) FROM events WHERE paid_test_id=1") == [(5,)]
    assert msg.edits >= 6
    second = post(await command(bot, "test", subject="Spark"))
    await click(bot, key(second.data, "Reroll · 1 extra Fate"))
    second.blocked = PermissionError()
    paid = await click(bot, key(second.data, ADD))
    assert len(paid.followup.calls) == 1
    assert "/rolls number:2" in paid.followup.calls[-1][0][0] and paid.followup.calls[-1][1]["ephemeral"]
    assert "ordinary Fate · +1 SL" in body(reply(paid))
    assert pool() == (8, 5, 3) and "extra Fate · Reroll" in body(second.data)
    assert query("SELECT count(*) FROM events WHERE paid_test_id=2") == [(2,)]
    return bot


async def contests(bot):
    global now
    first = post(await command(bot, "test", subject="Spark", opposed=True))
    assert "/answer contest:1" in body(first.data) and first.data["embed"].footer.text == "Roll #3"
    missing = reply(await command(bot, "answer", B, contest=3, subject="Spark"))
    assert "no open opposed test" in missing["body"]
    elsewhere = reply(await command(bot, "answer", B, 923, contest=1, subject="Spark"))
    assert elsewhere["body"] == missing["body"] and "embed" not in elsewhere
    invite = key(first.data, ANSWER)
    bot = await restart(bot)
    form = reply(await click(bot, invite, user=B))
    second = post(await submit(bot, form, "Spark", "", user=B))
    assert first.id != second.id and "Tie. The GM decides." in body(first.data)
    print("Contest", len(second.data["embed"]), body(second.data), sep="\n")
    assert "Amber" in body(second.data) and "Birch" in body(second.data)
    for page in (first.data, second.data, reply(await command(bot, "rolls", B, number=4))):
        assert page["embed"].footer.text == "Rolls #3 and #4"
    await click(bot, key(first.data, ADD))
    assert all("#3 wins" in body(msg.data) for msg in (first, second))
    await click(bot, key(second.data, EXTRA), user=B)
    assert all("Tie." in body(msg.data) for msg in (first, second))
    assert pool() == (8, 4, 3) and pool(2) == (9, 9, 5)
    assert "answered" in reply(await click(bot, invite, user=C))["body"]
    elsewhere = reply(await command(bot, "answer", C, 923, contest=1, subject="Bell", value=50))
    assert elsewhere["body"] == missing["body"] and "embed" not in elsewhere
    page = reply(await click(bot, invite, user=C, channel=923))
    assert "another channel" in page["body"] and "embed" not in page
    assert names(reply(await command(bot, "rolls", B, number=3))) == names(second.data)
    assert not names(reply(await command(bot, "rolls", C, number=4)))
    typed = post(await command(bot, "test", C, subject="Bells", value=38, kind="attack", opposed=True))
    other = post(await command(bot, "test", subject="Spark", opposed=True))
    hints = await commands._contests(message(bot, user=B), "")
    assert [h.value for h in hints] == [3, 2]
    assert not await commands._contests(message(bot, user=B, channel=923), "")
    assert [h.value for h in await commands._contests(message(bot), "")] == [2]
    both = post(await command(bot, "answer", B, contest=2, subject="Kiting", sheet=2, difficulty="Sunlit",
                              modifier=3, advantage=2, disadvantage=2, added=1, buy=1, buy_extra=1))
    assert "Bells (38)" in body(both.data) and "Target 72" in body(typed.data), body(typed.data)
    assert pool(2) == (9, 8, 4)
    form = reply(await click(bot, key(other.data, ANSWER), user=C))
    result = post(await submit(bot, form, "Gong", "75", user=C))
    assert "Gong (75)" in body(result.data)
    post(await command(bot, "test", subject="Kiting", opposed=True))
    race = await asyncio.gather(*(command(bot, "answer", user, contest=4, subject="Bell", value=52,
                                          kind="manifesting", no_spend=True) for user in (B, C)))
    assert sum(bool(it.sent) for it in race) == 1
    assert query("SELECT count(*) FROM tests WHERE contest_id=4") == [(2,)]
    assert query("SELECT json_extract(record, '$.inputs.kind') FROM test_versions "
                 "WHERE test_id=(SELECT second_test_id FROM contests WHERE contest_id=4)") == [("manifesting",)]
    assert "spending disabled" in body(next(it.sent[0].data for it in race if it.sent))
    waiting = post(await command(bot, "test", subject="Spark", opposed=True))
    unpaid = key(waiting.data, ADD)
    invite = key(waiting.data, ANSWER)
    now += 1800
    assert await commands._contests(message(bot, user=C), "5")
    now += 1
    assert not await commands._contests(message(bot, user=C), "")
    for control, user in ((invite, B), (unpaid, A)):
        why = reply(await click(bot, control, user=user))["body"]
        assert why == "Time is up for this roll.", why
    latest = query("SELECT max(test_id) FROM tests")[0][0]
    expired = reply(await command(bot, "rolls", number=latest))
    assert not names(expired) and "stands alone" in body(expired)
    return bot


async def outside(bot):
    async def confirmed(question):
        it = await press(bot, question, "Confirm")
        msg = post(it)
        assert msg.delivery == "channel" and msg.reference is None
        kind, _, data = it.response.calls[0]
        assert kind == "edit_message" and data["content"].startswith("Saved roll #")
        return msg

    question = reply(await command(bot, "test", subject="Drumming", choose=12, no_spend=True))
    assert "Guild only." in question["body"] and "Burn one Fate" in question["body"]
    from engine.discord import replies
    ready, finish = asyncio.Event(), asyncio.Event()
    edit = replies.edit_private

    async def delay(*args, **kwargs):
        if not ready.is_set():
            ready.set()
            await finish.wait()
        return await edit(*args, **kwargs)

    with patch.object(replies, "edit_private", delay):
        first = asyncio.create_task(confirmed(question))
        await asyncio.wait_for(ready.wait(), 3)
        try:
            again = await asyncio.wait_for(press(bot, question, "Confirm"), 3)
        finally:
            finish.set()
            one = await first
    kind, _, kw = again.response.calls[0]
    assert kind == "send_message" and kw["ephemeral"] and not again.sent, again.response.calls
    assert "Chosen 12" in body(one.data) and names(one.data) == ["Set added SL"]
    assert "spending disabled" in body(one.data)
    assert pool() == (7, 3, 3)
    question = reply(await command(bot, "test", subject="Drumming"))
    assert "Roll anyway?" in question["body"] and "Burn" not in question["body"]
    await confirmed(question)
    fallback = message(bot, block="channel")
    fallback.message = SimpleNamespace(flags=SimpleNamespace(ephemeral=True))
    question = reply(await command(bot, "test", subject="Drumming"))
    await button(question["view"], "Confirm").callback(fallback)
    public = post(fallback)
    assert fallback.attempts == [False, False] and public.delivery == "followup"
    assert query("SELECT message_id FROM posts WHERE about_kind='test' ORDER BY about_id DESC LIMIT 1") == [(str(public.id),)]
    blocked = message(bot, block="public")
    blocked.message = SimpleNamespace(flags=SimpleNamespace(ephemeral=True))
    question = reply(await command(bot, "test", subject="Drumming"))
    await button(question["view"], "Confirm").callback(blocked)
    assert blocked.attempts == [False, False, True]
    assert not blocked.sent and blocked.followup.calls[-1][1]["ephemeral"]
    assert "private copy" in blocked.followup.calls[-1][0][0]
    question = reply(await command(bot, "test", subject="Spark", choose=13))
    assert "Burn" in question["body"] and "restricted" not in question["body"]
    await confirmed(question)
    denied = reply(await command(bot, "test", subject="Spark", block="public"))
    assert "private copy" in denied["body"] and ADD in names(denied)
    with unittest.TestCase().assertLogs("engine", level="ERROR") as errors:
        lost = await command(bot, "test", subject="Spark", block="both")
    assert any(str(lost.id) in line for line in errors.output)
    assert lost.attempts == [False, True, True]
    latest = query("SELECT max(test_id) FROM tests")[0][0]
    assert f"#{latest}" in reply(await command(bot, "rolls"))["body"]
    assert pool() == (6, 2, 3)
    prompt = reply(await command(bot, "fate other", use="Anthem"))
    bot = await restart(bot)
    # Asked before the restart: the stored terms (the use typed with the command) answer the Confirm as the live
    # button would.
    answer = await click(bot, key(prompt, "Confirm"))
    assert not answer.sent and answer.response.calls[0][0] == "edit_message"
    assert pool() == (5, 1, 3)
    for source in ("now", "extra", "extra", "extra"):
        paid = reply(await command(bot, "fate other", use="Chorus", source=source))
        assert "Sing together" in paid["body"]
    assert pool() == (5, 0, 0)
    assert "Not enough Fate" in reply(await command(bot, "fate other", use="Chorus"))["body"]
    prompt = reply(await command(bot, "fate session", sheet=1))
    assert "Start another session" in prompt["body"] and pool() == (5, 0, 0)
    bot = await restart(bot)
    for _ in range(2):
        assert not (await click(bot, key(prompt, "Confirm"))).sent
    assert pool() == (5, 5, 0) and query("SELECT count(*) FROM events WHERE kind='session'") == [(1,)]
    copied = reply(await command(bot, "sheet", sheet=1, name="Cedar"))
    assert "Cedar" in copied["body"] and pool(3) == (5, 5, 0)
    assert "Choose your sheet" in reply(await command(bot, "test", subject="Spark"))["body"]
    it = message(bot)
    it.edit_original_response = AsyncMock(side_effect=discord.HTTPException(
        SimpleNamespace(status=503, reason="busy"), "unavailable"))
    await bot.tree.get_command("sheet").callback(it)
    it.edit_original_response.assert_awaited_once()
    collection = reply(it)
    assert "Cedar" in str(names(collection)) and "Birch" not in str(names(collection))
    await several_sheets(bot)
    await cross_roll_spending(bot)
    old = key(post(await command(bot, "test", sheet=3, subject="Spark")).data, ADD)
    prompt = reply(await press(bot, copied, "Delete"))
    await click(bot, key(prompt, "Confirm"), source=prompt["view"])
    assert not query("SELECT 1 FROM characters WHERE character_id=3")
    before = query("SELECT count(*) FROM events")
    declined = reply(await click(bot, old))
    assert not names(declined)
    assert query("SELECT count(*) FROM events") == before
    await waiting_answer(bot)
    dice.set_rng(SimpleNamespace(randint=lambda low, high: 3))
    for kind, expected in (("attack", "Attack · Critical"), ("manifesting", "power · Critical")):
        thrown = post(await command(bot, "test", C, subject="Bell", value=50, kind=kind))
        assert expected in body(thrown.data) and f"(50)** · <@{C}>" in body(thrown.data), body(thrown.data)
    empty = reply(await command(bot, "test", C, subject="Bell"))
    assert "sheet" in empty["body"]
    with get_conn(DB) as tx, tx:
        tx.execute("UPDATE tests SET rules_version=777 WHERE test_id IN (1,3)")
    legacy = reply(await command(bot, "rolls", number=1))
    for item in ("installed rules", "8 / 6", "Chosen 7", "Stormy", "Test value 44"):
        assert item in body(legacy)
    assert not names(legacy)
    for user in (B, C):
        public = reply(await command(bot, "rolls", user, number=1))
        assert "Chosen 7" in body(public) and "8 / 6" not in body(public) and "Keep original" not in body(public)
        assert "Added SL 1" in body(public) and "Added SL -1" not in body(public)
    contest = reply(await command(bot, "rolls", B, number=4))
    assert "installed rules" in body(contest) and not names(contest)
    await long_post(bot)
    return bot


async def several_sheets(bot):
    it = message(bot)
    it.namespace = SimpleNamespace(value=None, sheet=None)
    suggest = bot.tree.get_command("test")._params["subject"].autocomplete
    answer = bot.tree.get_command("answer")._params["subject"].autocomplete
    for sheet, typed in (("Parkside", "park"), ("Spark", "spark"), ("Cedar", "spa")):
        with get_conn(DB) as tx, tx:
            tx.execute("UPDATE characters SET name=? WHERE character_id=3", (sheet,))
        first = (await suggest(it, typed))[:2]
        assert [c.name for c in first] == ["Spark · Amber (44)", f"Spark · {sheet} (44)"]
    by_name = await answer(it, "ceDa")
    assert len(by_name) == 25 and all("Cedar" in c.name for c in by_name)
    with get_conn(DB) as tx, tx:
        tx.execute("UPDATE im_sheets SET finished=0 WHERE character_id=3")
    assert [c.name for c in await suggest(it, "Spark")] == ["Spark · Amber (44)"]
    it.namespace.sheet = 3
    assert not await answer(it, "Spark")
    it.namespace.sheet = None
    for command_name in ("test", "answer", "sheet"):
        sheets = bot.tree.get_command(command_name)._params["sheet"].autocomplete
        assert bool(await sheets(it, "Cedar")) == (command_name == "sheet")
    with get_conn(DB) as tx, tx:
        tx.execute("UPDATE im_sheets SET finished=1 WHERE character_id=3")
        tx.execute("UPDATE characters SET name='Amber' WHERE character_id=3")
    assert [c.name for c in await suggest(it, "Spark")] == ["Spark · Amber #1 (44)", "Spark · Amber #3 (44)"]
    with get_conn(DB) as tx, tx:
        tx.execute("UPDATE characters SET name='Cedar' WHERE character_id=3")
        tx.execute("UPDATE im_characteristics SET score=52 WHERE character_id=3 AND short_name='Sp'")
    choices = await suggest(it, "kITing")
    assert [c.name for c in choices[:2]] == ["Kiting · Amber (44)", "Kiting · Cedar (52)"]
    assert all("Kiting" in c.name and "Birch" not in c.name for c in choices)
    assert len({c.value for c in choices}) == len(choices)
    many = await suggest(it, "Pattern")
    assert len(many) == 25 and all("Pattern" in c.name for c in many)
    assert [c.name for c in (await suggest(it, "Pattern 7"))[:2]] == [
        "Craft 7 (Pattern 7) · Amber (44)", "Craft 7 (Pattern 7) · Cedar (52)"]
    selected = choices[1].value
    it.namespace.sheet = 1
    assert [c.name for c in await suggest(it, "Spark")] == ["Spark · 44"]
    it.namespace.sheet = None
    sent = post(await command(bot, "test", subject=selected))
    assert "Cedar" in body(sent.data) and "Target 52" in body(sent.data)
    denied = reply(await command(bot, "test", B, subject=selected))
    assert "your sheets" in denied["body"]
    first = post(await command(bot, "test", B, subject="Spark", opposed=True))
    number = query("SELECT max(contest_id) FROM contests")[0][0]
    before = query("SELECT count(*) FROM tests")
    conflicts = [await command(bot, "test", subject=selected, sheet=1),
                 await command(bot, "answer", contest=number, subject=selected, sheet=1)]
    assert not any(attempt.sent for attempt in conflicts), [len(attempt.sent) for attempt in conflicts]
    for attempt in conflicts:
        assert reply(attempt)["body"] == "Choose one sheet for both your subject (#3) and the sheet option (#1)."
    assert query("SELECT count(*) FROM tests") == before
    second = (await answer(it, "Drumming"))[1]
    assert second.name == "Drumming · Cedar (52)"
    automatic = reply(await command(bot, "answer", contest=number, subject=second.value))
    prompt = reply(await command(bot, "answer", contest=number, subject=second.value, sheet=3))
    assert automatic["body"] == prompt["body"]
    result = await press(bot, prompt, "Confirm")
    msg = post(result)
    assert msg.delivery == "channel" and msg.reference is None
    assert "Cedar" in body(first.data) and "Target 52" in body(msg.data)
    assert query("SELECT character_id FROM tests ORDER BY test_id DESC LIMIT 3") == [(3,), (2,), (3,)]
    punctuated = (await suggest(it, "[A.B]-1"))[1]
    posted = body(post(await command(bot, "test", subject=punctuated.value, sheet=3)).data)
    assert "Craft 12" in posted and "A.B" in posted and "Cedar" in posted and "Target 52" in posted
    with get_conn(DB) as tx, tx:
        tx.execute("UPDATE characters SET name=? WHERE character_id=3", ("Cedar"*14,))
        tx.execute("INSERT INTO im_specialisations(character_id,skill,name,subject,advances) VALUES (3,?,?,?,1)",
                   ("Kiting", "S"*32, "T"*32))
    row, = await suggest(it, "T"*32)
    assert len(row.name) <= 100 and len(row.value) <= 100 and "Cedar" in row.name and row.name.endswith("(57)")
    assert "Target 57" in body(post(await command(bot, "test", subject=row.value)).data)
    with get_conn(DB) as tx, tx:
        tx.execute("UPDATE characters SET name=? WHERE character_id=1", ("Cedar"*14,))
        tx.execute("UPDATE im_characteristics SET score=44 WHERE character_id=3 AND short_name='Sp'")
    twins = await suggest(it, "Pattern 69")
    assert all(len(c.name) <= 100 for c in twins)
    assert "#1" in twins[0].name and "#3" in twins[1].name
    with get_conn(DB) as tx, tx:
        tx.execute("UPDATE characters SET name='Amber' WHERE character_id=1")
        tx.execute("UPDATE im_characteristics SET score=52 WHERE character_id=3 AND short_name='Sp'")


async def cross_roll_spending(bot):
    first, second, third = [post(await command(bot, "test", sheet=3, subject="Spark")) for _ in range(3)]
    add = key(second.data, ADD)
    burn = key(third.data, BURN)
    form = reply(await click(bot, burn))
    decision = reply(await submit(bot, form, "7"))
    assert "5/5/0" in decision["body"]
    await click(bot, key(first.data, "Reroll · 1 ordinary Fate"))
    assert pool(3) == (5, 4, 0)
    paid = reply(await click(bot, add))
    assert "bought +1" in body(paid) and "bought +1" in body(second.data)
    assert "out of date" in reply(await click(bot, add))["body"]
    stale = reply(await click(bot, burn))
    assert isinstance(stale, dict) and "out of date" in stale["body"]
    # The Burn is still offered, at the new price: asked again in place, nothing spent.
    again = await press(bot, decision, "Confirm")
    kind, _, data = again.response.calls[0]
    assert kind == "edit_message" and "changed" in data["content"] and "5/3/0" in data["content"], data
    assert pool(3) == (5, 3, 0) and "Chosen" not in body(third.data)
    for _ in range(2):
        await click(bot, key(first.data, ADD))
    assert pool(3) == (5, 1, 0)
    a, b = [post(await command(bot, "test", sheet=3, subject="Spark")) for _ in range(2)]
    number = query(f"SELECT about_id FROM posts WHERE about_kind='test' AND message_id='{a.id}'")[0][0]
    await click(bot, key(b.data, ADD))
    assert pool(3) == (5, 0, 0)
    assert a.edits == 0 and {ADD, BURN, "Reroll · 1 ordinary Fate"} <= set(names(a.data))
    refused = reply(await click(bot, key(a.data, ADD)))
    assert "Not enough Fate" in refused["body"] and pool(3) == (5, 0, 0)
    assert names(a.data) == ["Set added SL"] == names(reply(await command(bot, "rolls", number=number)))
    assert "bought +0" in body(a.data) and "bought +1" in body(b.data)
    assert ADD in names(third.data)
    prompt = reply(await command(bot, "fate session", sheet=3))
    await press(bot, prompt, "Confirm")


async def waiting_answer(bot):
    first = post(await command(bot, "test", subject="Spark", opposed=True))
    number = query("SELECT max(contest_id) FROM contests")[0][0]
    pending = reply(await command(bot, "answer", B, contest=number, subject="Spark", choose=85))
    before = pool(2)
    form = reply(await click(bot, key(first.data, BURN)))
    prompt = reply(await submit(bot, form, "1"))
    await click(bot, key(prompt, "Confirm"))
    # The invitation is still open: the typed answer is asked again in place, at the new price; nothing is spent.
    again = await press(bot, pending, "Confirm", B)
    kind, _, data = again.response.calls[0]
    assert kind == "edit_message" and data["content"].startswith("Something changed. Check the new details.\n"), data
    assert pool(2) == before and ANSWER in names(first.data)


async def long_post(bot):
    # Stress both embeds with long labels, two full payment lists and doubles.
    with get_conn(DB) as tx, tx:
        tx.execute("UPDATE characters SET name=?", ("A"*70,))
        tx.execute("UPDATE im_sheets SET fate_total=12, fate_now=12, fate_extra=8")
    options = dict(subject="Kiting", difficulty="Stormy", advantage=1, disadvantage=17,
                   added=-4, buy=10, buy_extra=7, modifier=-45)
    first = post(await command(bot, "test", opposed=True, **options))
    number = query("SELECT max(contest_id) FROM contests")[0][0]
    second = post(await command(bot, "answer", B, contest=number, **options))
    assert body(second.data).count("Spent") == 34 and "Tie." in body(first.data)
    print("Large pair", len(body(second.data)), len(second.data["embed"]))


def draw(low, high):
    assert (low, high) == (1, 10)
    return next(faces)


faces = iter([8, 6]*100)
dice.set_rng(SimpleNamespace(randint=draw))
clock = SimpleNamespace(time=lambda: now)
with patch.object(roll_posts, "time", clock), patch.object(rolls, "time", clock), patch.object(roll_access, "time", clock), patch.object(commands, "time", clock):
    with fixed_database_path(DB):
        asyncio.run(check())
folder.cleanup()
