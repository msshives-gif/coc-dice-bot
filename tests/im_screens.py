"""Run the registered IM commands on the shared offline channel."""
import asyncio
from dataclasses import replace
from itertools import count
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]
sys.modules["cocbot"] = sys.modules["apps.discord_bot"] = None
from imbot import game
from tools.offline import isolate


def populate(path):
    raw = json.loads(Path(__file__).with_name("im_fixture.json").read_text(encoding="utf8"))
    for i in range(14):
        raw["skills"].append(dict(raw["skills"][0], name=f"Craft {i}", specialisations=[]))
    for i in range(75):
        raw["skills"][6+i%14]["specialisations"].append(
            dict(name=f"Pattern {i}", restricted=False, requirement="", subject=False))
    for i in range(4):
        raw["difficulties"].append(dict(name=f"Weather {i}", modifier=i, default=False))
    for i in range(16):
        raw["uses"].append(dict(raw["uses"][0], name=f"Melody {i}"))
    raw["reminders"].extend(f"Note {i}" for i in range(5))
    path.write_text(json.dumps(raw), encoding="utf8")


def temporary_connection(conn, path):
    conn.execute("PRAGMA synchronous = OFF")


folder = tempfile.TemporaryDirectory()
root = Path(folder.name)
mode = sys.argv[1] if sys.argv[1:] else "screens"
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
    populate(data)
if mode == "reserved":
    os.environ["COC_DB_PATH"] = str(data)
if mode != "screens":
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
from engine.discord import rolls, roll_posts
from engine.discord.bot import GameBot
from engine.rolling import dice
from engine.storage.connection import get_conn
from fakes import fake_interaction, fake_thread
from roll_screen_game import A, B, C, HERE, body, click, interaction as message, key, names, reply, restart, submit

requests = count(10001)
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
    it.channel = fake_thread(channel, None)
    return it


def button(view, label):
    result = [item for item in view.children if item.label == label]
    assert len(result) == 1, (label, [item.label for item in view.children])
    assert len(result[0].custom_id) <= 100
    return result[0]


async def command(bot, path, user=A, channel=HERE, block=None, **options):
    it = message(bot, user=user, channel=channel, block=block)
    target = bot.tree
    for word in path.split():
        target = target.get_command(word)
    args = (target.binding, it) if target.binding else (it,)
    await target.callback(*args, **options)
    return it


async def press(bot, page, label, user=A):
    it = message(bot, user=user)
    await button(page["view"], label).callback(it)
    return it


async def make_sheet(bot, name, user):
    page = reply(await command(bot, "sheet", user, name=name))
    assert name in page["body"], page
    menu = reply(await press(bot, page, "Edit", user))
    for label, inputs in [("Characteristics 1 · Spark", ("44", "", "", "", "")),
                          ("Fate", ("9", "9", "6"))]:
        form = reply(await press(bot, menu, label, user))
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


async def check():
    global now
    bot = await boot()
    entries = {c.name: c.to_dict(bot.tree) for c in bot.tree.get_commands()}
    tree_limits(entries.values())
    assert set(entries) == {"sheet", "test", "answer", "rolls", "fate", "help"}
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
    guide = body(reply(await command(bot, "help")))
    for part in ("Note 4", "Ask the guild", "/fate other", "restart", "GM", "30 minutes", "/answer", "newly available"):
        assert part in guide
    assert len(guide) <= 4096
    await make_sheet(bot, "Amber", A)
    await make_sheet(bot, "Birch", B)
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
    await bot.close()


ADD = "+1 SL · 1 ordinary Fate"
EXTRA = "+1 SL · 1 extra Fate"
BURN = "Burn 1 Fate · choose 1–100"
ANSWER = "Answer an opposed roll"


async def offers(bot, msg):
    old = key(msg.data, ADD)
    bot = await restart(bot)
    for kw, reason in ((dict(user=B), "available to you"), (dict(channel=923), "another channel")):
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
    bot = await restart(bot)
    for kw in (dict(user=B), dict(channel=923)):
        assert "can’t use" in reply(await click(bot, key(prompt, "Confirm"), **kw))["body"]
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
    question = reply(await command(bot, "test", subject="Drumming", choose=12, no_spend=True))
    assert "Guild only." in question["body"] and "Burn one Fate" in question["body"]
    one = post(await press(bot, question, "Confirm"))
    assert "Chosen 12" in body(one.data) and names(one.data) == ["Set added SL"]
    assert "spending disabled" in body(one.data)
    assert pool() == (7, 3, 3)
    question = reply(await command(bot, "test", subject="Drumming"))
    assert "Roll anyway?" in question["body"] and "Burn" not in question["body"]
    post(await press(bot, question, "Confirm"))
    question = reply(await command(bot, "test", subject="Spark", choose=13))
    assert "Burn" in question["body"] and "restricted" not in question["body"]
    post(await press(bot, question, "Confirm"))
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
    answer = await click(bot, key(prompt, "Confirm"))
    assert "start again" in reply(answer)["body"]
    assert pool() == (6, 2, 3)
    prompt = reply(await command(bot, "fate other", use="Anthem"))
    await press(bot, prompt, "Confirm")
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
        await click(bot, key(prompt, "Confirm"))
    assert pool() == (5, 5, 0) and query("SELECT count(*) FROM events WHERE kind='session'") == [(1,)]
    copied = reply(await command(bot, "sheet", sheet=1, name="Cedar"))
    assert "Cedar" in copied["body"] and pool(3) == (5, 5, 0)
    assert "Choose your sheet" in reply(await command(bot, "test", subject="Spark"))["body"]
    collection = reply(await command(bot, "sheet"))
    assert "Cedar" in str(names(collection)) and "Birch" not in str(names(collection))
    old = key(post(await command(bot, "test", sheet=3, subject="Spark")).data, ADD)
    prompt = reply(await press(bot, copied, "Delete"))
    await click(bot, key(prompt, "Confirm"))
    assert not query("SELECT 1 FROM characters WHERE character_id=3")
    before = query("SELECT count(*) FROM events")
    declined = reply(await click(bot, old))
    assert not names(declined)
    assert query("SELECT count(*) FROM events") == before
    await waiting_answer(bot)
    dice.set_rng(SimpleNamespace(randint=lambda low, high: 3))
    for kind, expected in (("attack", "Attack · Critical"), ("manifesting", "power · Critical")):
        thrown = post(await command(bot, "test", C, subject="Bell", value=50, kind=kind))
        assert expected in body(thrown.data)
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


async def waiting_answer(bot):
    first = post(await command(bot, "test", subject="Spark", opposed=True))
    number = query("SELECT max(contest_id) FROM contests")[0][0]
    pending = reply(await command(bot, "answer", B, contest=number, subject="Spark", choose=85))
    before = pool(2)
    form = reply(await click(bot, key(first.data, BURN)))
    prompt = reply(await submit(bot, form, "1"))
    await click(bot, key(prompt, "Confirm"))
    refused = reply(await press(bot, pending, "Confirm", B))
    assert "out of date" in refused["body"] and "Chosen 01" in body(refused)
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
with patch.object(roll_posts, "time", clock), patch.object(rolls, "time", clock), patch.object(commands, "time", clock):
    asyncio.run(check())
folder.cleanup()
