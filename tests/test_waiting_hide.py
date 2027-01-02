"""Waiting controls affect exactly one viewer and one occurrence."""
import asyncio
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch


async def keeper(g):
    k = g.r.K
    form = await g.r.npc_form(g)
    roster = await g.keep("panel")
    pick = menu(roster)
    key = roster.get(pick)[2].options[0].value
    assert key.startswith("q")
    before = list(g.db.execute("SELECT * FROM question_records"))
    hidden = await g.option(roster, pick, who=k)
    assert hidden.has("=Undo")
    check_read_only_draw(g, k)
    mine = await g.keep("panel")
    assert "Waiting on you (0) · 1 dismissed" in str(g.line["messages"])
    assert mine.has("=Show dismissed (1)")
    duplicate = await g.option(roster, pick, who=k)
    assert "Already dismissed from your list; it is still open." in str(g.line["messages"])
    assert duplicate.get("=Undo")[2].custom_id == hidden.get("=Undo")[2].custom_id
    assistant = await g.cmd("keeper panel", who=g.r.A)
    assert assistant.get(menu(assistant))[2].options[0].value == key
    assert list(g.db.execute("SELECT * FROM question_records")) == before
    restored = await g.restart(hidden, "=Undo", k)
    assert restored.get(menu(restored))[2].options[0].value == key
    again = await g.option(restored, menu(restored), who=k)
    await g.dead(hidden, "=Undo", k, True)
    assert "Nothing to undo." in str(g.line["messages"])
    assert "1 dismissed" in str(g.line["messages"])
    await g.submit(form, k, (3,), formula="d6", impales=True, last_bonus=False)
    assert g.db.execute("SELECT status FROM question_records WHERE kind='npc'").fetchone()[0] == "answered"
    await g.keep("panel")
    assert not g.db.execute("SELECT 1 FROM waiting_hidden").fetchone()
    await g.press(again, "=Undo", k)
    assert "Nothing to undo." in str(g.line["messages"])
    await g.option(restored, menu(restored), who=k)
    assert "no longer on this list" in str(g.line["messages"])


def check_read_only_draw(g, viewer):
    """A current dismissal needs no cleanup, even on the whole roster."""
    import discord
    from cocbot.ui.keeper_text import waiting_feed
    from engine.discord import waiting
    from engine.storage.connection import get_conn, using_connection

    path = g.bot.db_path
    statements = []
    with get_conn(path) as db, using_connection(path, db):
        before = db.total_changes
        db.set_trace_callback(statements.append)
        embed, _ = waiting.panel(discord.Embed(), discord.ui.View(), path=path, viewer=g.uid(viewer),
                                 channel=g.ch, lang=g.lang, campaign=g.cid, feed=waiting_feed, row=4)
        assert "1 dismissed" in embed.description
        assert db.total_changes == before
        assert "BEGIN IMMEDIATE" not in statements


async def chain_renewal(g):
    """The Keeper dismisses a renewal on a replacement roll. A later revert renews it again."""
    from unittest.mock import patch
    from cocbot.campaigns.sanity_loss import apply_loss
    from cocbot.campaigns.service import CampaignService
    from cocbot.pulp.roll_talent_service import RollTalentService
    from engine.storage.one_tx import one_tx

    k = g.r.K

    def lose_and_revert(roll):
        loss = apply_loss(g.db, g.uid(k), roll, "1")
        with one_tx(g.db) as tx:
            CampaignService(tx).revert(g.uid(g.r.A), g.cid, loss.event_id)

    first = await g.check("SAN", 21)
    original = first.get("sanity_button")[0].roll_id
    lose_and_revert(original)
    # Supply the replacement link without depending on a particular talent being available.
    service = RollTalentService(g.db)
    with patch.object(service, "refusal", return_value=None):
        g.r.play.feed(3)
        new = service.apply(g.uid("hero"), original, "fixture", "die", "bonus_die").roll.id
    page = await g.keep("panel")
    await g.option(page, menu(page), who=k)
    assert g.posts.has("=Undo")
    lose_and_revert(new)
    await g.keep("panel")
    assert any("enter Sanity loss" in (embed.get("description") or "")
               for message in g.line["messages"] for embed in message.get("embeds", ()))


def menu(posts, label="Dismiss an item…"):
    for view, _ in posts.views:
        for i, control in enumerate(view.children):
            if getattr(control, "placeholder", "") == label:
                assert control.row == 3
                assert all(0 < len(o.value) <= 90 for o in control.options)
                return i
    raise AssertionError(label)


async def recovered_rolls(g):
    from cases.pending_answers import sanity, wounds
    from engine.text.preferences import set_language
    answer = await sanity(g, "int")
    set_language(g.db, g.uid(answer.who), "both")
    answer.posts = await g.restart(answer.posts, answer.key, answer.who)
    card, = g.line["messages"]
    result = await answer.send(g, answer.who)
    updated = next(m for m in g.line["messages"] if m.get("post") == card["post"])
    assert updated["private"] and updated["content"] == (
        "Completed · Roll INT: Ada. Posted in the channel. / 已完成 · 进行智力检定：Ada。 已发布到频道。")
    assert not any("Roll INT" in c["label"] and not c["disabled"] for c in updated["controls"])
    assert {r[0] for r in g.db.execute("SELECT kind FROM question_records WHERE status='open'")} >= {"mythos", "san.bout"}
    for button in ("~The Mythos", "~real time", "~summary", "~insane talent"):
        assert result.has(button), button

    set_language(g.db, g.uid(answer.who), "en")
    dying = await wounds(g, "con.dying")
    dying.posts = await g.restart(dying.posts, dying.key, dying.who)
    prompt, = g.line["messages"]
    await dying.send(g, dying.who)
    receipt = next(m for m in g.line["messages"] if m.get("post") == prompt["post"])
    assert receipt["private"] and "Completed · Roll CON (dying)" in receipt["content"]
    assert not any("Roll CON" in c["label"] and not c["disabled"] for c in receipt["controls"])


async def replaced_ruling(g, route):
    from cases.pending_answers import combat

    async def current(kinds, retired=None):
        (post, context), = g.db.execute("SELECT message_id,context FROM posts WHERE side=2")
        live = json.loads(context)
        rows = list(g.db.execute("SELECT question_id,kind,message_id FROM questions "
                                 "WHERE kind IN ('swap','defence') AND status='open'"))
        assert sorted(row[1] for row in rows) == sorted(kinds), [tuple(r) for r in rows]
        assert all(mid == post and live[kind] == q and q in live["questions"] for q, kind, mid in rows)
        roster = await g.keep("panel")
        text = str(g.line["messages"])
        assert not g.db.execute("SELECT 1 FROM waiting_hidden").fetchone()
        if retired and retired != post:
            assert f"/{retired})" not in text
        if kinds:
            assert len(roster.get(menu(roster))[2].options) == 1
            assert "Waiting on you (1)" in text and f"/{post})" in text
        else:
            assert f"/{post})" not in text and "Waiting on you (1)" not in text
        return roster, post, live

    if route == "side":
        page = await g.r.opposed(g, "Brawl", 34, "Brawl", 39, weapon="Club")
    else:
        answer = await combat(g, route if route in ("tie", "swap") else "defence")
        page = answer.posts
    kinds = ("swap",) if route in ("tie", "side") else ("swap", "defence")
    roster, old, before = await current(kinds)
    if route == "tie":
        # A plain tie stays answerable until the spend, even across panel refreshes.
        assert (await current(kinds))[1:] == (old, before)
        await g.option(roster, menu(roster), who=g.r.K)
        await answer.send(g, answer.who)
    elif route in ("swap", "defence"):
        await answer.send(g, answer.who)
        kinds = ()
    else:
        prices = await g.press(page, "side_luck_buttons.0")
        if route == "restored":
            await g.restart()
            await g.dead(prices, "option_buttons.0", g.r.P, True, components=True)
        else:
            await g.press(prices, "option_buttons.0")
    _, new, after = await current(kinds, old)
    assert (old == new) == (route == "restored")
    if route == "side":
        assert before["revision"][2:] == after["revision"][2:]  # Same winner, new ruling.
    for kind in ("swap", "defence"):
        if before[kind] and kind != route:
            row = g.db.execute("SELECT status,answer FROM questions WHERE question_id=?", (before[kind],)).fetchone()
            assert tuple(row) == ("stale", "replaced")


async def rolls(g):
    k = g.r.K
    await g.check("SAN", 25)
    page = await g.keep("panel")
    first = page.get(menu(page))[2].options[0].value
    detail = await g.panel()
    assert detail.get(menu(detail))[2].options[0].value == first
    await g.option(page, menu(page), who=k)
    detail = await g.panel()
    assert detail.has("=Show dismissed (1)")
    await g.check("SAN", 26)
    page = await g.keep("panel")
    second, = page.get(menu(page))[2].options
    assert second.value != first
    old = await g.restart(page, "=Show dismissed (1)", k)
    restore = menu(old, "Restore an item…")
    back = await g.option(old, restore, who=k)
    options = back.get(menu(back))[2].options
    assert [o.value for o in options] == [first, second.value]
    assert options[0].label.split(" · ", 1)[1] != options[1].label.split(" · ", 1)[1]
    await live(g, back, k)


async def seated(g):
    from cases.eote_healing import pending_care, GM

    await pending_care(g)
    await other_room(g)
    page = await g.cmd("rolls", pending=True, who="peer")
    key = page.get(menu(page))[2].options[0].value
    await g.option(page, menu(page), who="peer")
    mine = await g.cmd("rolls", pending=True, who="peer")
    assert mine.has("Show dismissed (1)")
    current = await g.cmd("rolls", pending=True, who=GM)
    assert current.get(menu(current))[2].options[0].value == key
    await live(g, current, GM)


def with_guild(g, **lookups):
    """Populate the offline interaction's cache before the real command or menu runs."""
    interaction = g.r.interaction

    def make(*args, **kwargs):
        it = interaction(*args, **kwargs)
        it.guild = SimpleNamespace(id=it.guild_id, **lookups)
        return it

    return patch.object(g.r, "interaction", make)


async def other_room(g):
    from cases.eote_healing import GM, scalar

    original = g.ch
    g.at(987)
    await g.cmd("gm channel", who=GM, campaign=str(scalar(g, "SELECT campaign_id FROM campaign_records")))
    seen = []

    def permissions(user):
        seen.append(user.id)
        return SimpleNamespace(view_channel=False, read_message_history=True)

    room = SimpleNamespace(name="staff-private", permissions_for=permissions)
    with with_guild(g, get_channel_or_thread=lambda n: room if str(n) == str(original) else None):
        page = await g.cmd("rolls", pending=True, who="peer")
        for label in ("Dismiss an item…", "Restore an item…"):
            select = menu(page, label)
            option = page.get(select)[2].options[0]
            assert option.label.endswith(" · channel"), option.label
            assert str(g.uid("peer")) in map(str, seen)
            seen.clear()
            if label.startswith("Dismiss"):
                hidden = await g.option(page, select, who="peer")
                assert "staff-private" not in str(g.line["messages"])
                page = await g.press(hidden, "Show dismissed (1)", who="peer")
            else:
                await g.option(page, select, who="peer")
    g.at(original)


async def ship_hits(g):
    from cases.mosh_battle import start, WARDEN
    from engine.table import shown_ids
    ship, _ = await start(g)
    for face in (74, 99):
        await g.cmd("ship check", ship=ship, subject="battle", feed=[face])
    await g.cmd("ship set", ship=ship, who=WARDEN, name="C" * 39)
    page = await g.cmd("warden waiting", who=WARDEN)
    labels = {o.value: o.label.split(" · ", 1)[1] for o in page.get(menu(page))[2].options}
    hits = list(g.db.execute("SELECT test_id,amount FROM mosh_ship_hits WHERE status='pending'"))
    assert len(hits) == 2
    for test, amount in hits:
        caption = labels[f"hit:{test}"]
        assert caption.startswith(f"Apply hit #{shown_ids.shown(g.db, test)} · "), labels
        assert f"ship #{ship} · {amount} MDMG" in caption, caption
    test, amount = hits[0]
    index = list(labels).index(f"hit:{test}")
    hidden = await g.option(page, menu(page), index, who=WARDEN)
    first = f"Apply hit #{shown_ids.shown(g.db, test)} · Own failure · ship #{ship} · {amount} MDMG"
    assert first in g.line["messages"][0]["content"], g.line["messages"]
    restore = await g.press(hidden, "Show dismissed (1)", who=WARDEN)
    assert first in restore.get(menu(restore, "Restore an item…"))[2].options[0].label


async def death_name(g):
    from cases.mosh_table import cast, final_wound, WARDEN

    sheet = await cast(g)
    edit = await g.press(await g.cmd("sheet", sheet=sheet), "Edit")
    await g.fill(await g.press(edit, "Details"), "A" * 70, "Pond Singer", "Night watch")
    await final_wound(g, sheet)
    with with_guild(g, get_member=lambda n: SimpleNamespace(display_name="<@&123456789012345678>")):
        page = await g.cmd("warden waiting", who=WARDEN)
    caption = page.get(menu(page))[2].options[0].label
    assert caption.startswith("1 · role · Death Save") and "<@" not in caption, caption


async def live(g, page, actor):
    hidden = await g.live_press(page, menu(page), 0, who=actor)
    undo = "=Undo" if g.game.NAME == "coc" else "Undo"
    restored = await g.live_press(hidden, undo, who=actor)
    again = await g.live_press(restored, menu(restored), 0, who=actor)
    assert again.has(undo)
    assert g.db.execute("SELECT 1 FROM waiting_hidden WHERE viewer=?", (str(g.uid(actor)),)).fetchone()


async def redirected(g):
    from cases.mosh_table import WARDEN, cast
    from cases.mosh_downtime import confirmed
    from engine.storage.one_tx import one_tx
    from engine.table import transfer

    sheet = await cast(g)
    await confirmed(g, "warden panic", WARDEN, sheet=sheet)
    page = await g.cmd("warden waiting", who=WARDEN)
    await live(g, page, WARDEN)
    receiver = str(g.uid("peer"))
    with one_tx(g.db) as tx:
        errors, counts = transfer.host_move(g.bot.db_path, tx, sheet, receiver)
    assert not errors and counts["redirected"] == 1
    current = await g.cmd("warden waiting", who=WARDEN)
    caption = current.get(menu(current))[2].options[0].label
    assert "<@" not in caption and "<#" not in caption, caption
    # Even an old menu with the same question id cannot dismiss the redirected call.
    old = await g.option(page, menu(page), who=WARDEN)
    assert not old.has("Undo") and f"<@{receiver}>" in str(g.line["messages"])


def caption_for(number, item, phrase, it, lang):
    from engine.discord import waiting
    return waiting._labels([(number, item, phrase)], it, lang)[0]


def test_menu_names_do_not_change_a_preexisting_dismissal():
    import sqlite3
    from dataclasses import replace
    from engine.discord import waiting
    from engine.table.console_text import Waiting

    item = Waiting("crew_check", key="q1", detail=r"Call #1 · <@873> · A\_B\\C in <#965>")
    room = SimpleNamespace(name="lounge", permissions_for=lambda user: SimpleNamespace(
        view_channel=user.id == 3, read_message_history=True))
    guild = SimpleNamespace(get_member=lambda n: SimpleNamespace(display_name="Alex") if n == 873 else None,
                            get_channel_or_thread=lambda n: room if n == 965 else None)
    it = SimpleNamespace(guild=guild, guild_id=20, user=SimpleNamespace(id=3), channel_id=100)
    assert caption_for(1, item, item.detail, it, "en") == r"1 · Call #1 · Alex · A_B\C in #lounge"
    assert caption_for(1, item, item.detail, None, "en") == r"1 · Call #1 · person · A_B\C in channel"
    # Digest captured from 3d14c1c1, before menus had separate display text.
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE waiting_hidden (campaign_id, viewer, entry, hidden_id, digest)")
    db.execute("INSERT INTO waiting_hidden VALUES (1,'3','q1',42,'076a3055f80c0bce1c8d0983')")
    change = waiting.Change()

    def visible():
        return waiting.rows(db, lambda *_: [item], 1, None, 3, "en", change)

    assert not visible()
    snapshot = change.snapshot
    item = replace(item, menu_text="Short offer", menu_people=("Elm" * 30, "Ash" * 30))
    caption = caption_for(2, item, item.detail, it, "en")
    assert caption.startswith("2 · Elm") and "Ash" in caption and len(caption) <= 100
    assert not visible()
    assert change.snapshot == snapshot
    item = replace(item, detail="Changed question")
    assert visible()
    assert change.snapshot != snapshot
    item = replace(item, menu_text="Different label")
    assert visible()
    db.close()


def test_plain_labels_use_only_visible_mentions():
    from engine.table.console_text import Waiting
    import discord
    from unittest.mock import Mock

    thread = Mock(spec=discord.Thread)
    thread.parent = object()
    thread.name = "lounge"
    thread.guild = SimpleNamespace(id=20)
    thread.is_private.return_value = True
    thread.members = [SimpleNamespace(id=99)]
    perms = SimpleNamespace(view_channel=True, manage_threads=False, read_message_history=True)
    thread.permissions_for.return_value = perms
    guild = SimpleNamespace(get_member=lambda n: SimpleNamespace(display_name="Alex"),
                            get_channel_or_thread=lambda n: thread)
    it = SimpleNamespace(guild=guild, guild_id=20, user=SimpleNamespace(id=3), channel_id=100)
    item = Waiting("test", menu_text="<@873> · <#965>")
    assert caption_for(1, item, "no mention", it, "en") == "1 · person · channel"
    thread.members = [SimpleNamespace(id=3)]
    assert caption_for(1, item, "<@873>", it, "en") == "1 · Alex · #lounge"
    thread.members = []
    perms.manage_threads = True
    assert caption_for(1, item, "<@873>", it, "en") == "1 · Alex · #lounge"
    perms.view_channel = False
    assert caption_for(1, item, "<@873>", it, "zh") == "1 · Alex · 频道"


def test_grouped_passengers_keep_their_different_endings():
    from engine.table.console_text import Waiting

    ends = ("Alpha", "Beta", "Gamma", "Delta")
    names = tuple("Same Long Passenger Name " + end for end in ends)
    item = Waiting("test", menu_people=names, menu_text="All 4 shares · #1 · channel")
    label = caption_for(1, item, "", None, "en")
    assert len(label) <= 100 and all(end in label for end in ends), label


async def two_groups(g):
    from dataclasses import replace
    import discord
    from engine.discord import waiting
    from engine.table.console_text import Waiting

    entries = [Waiting("test", key=f"q{i}", detail="Please check", player_roll=i > 0,
                       name="A" * 55 + last, subject="B" * 50 + last)
               for i, last in enumerate(("Elm", "Ash", "Ash"))]
    _, view = waiting.panel(discord.Embed(), discord.ui.View(), path=g.bot.db_path, viewer=g.uid(g.r.K),
                            channel=g.ch, lang="en", campaign=g.cid, feed=lambda *_: entries, row=4)
    captions = [o.label.split(" · ", 1)[1] for o in view.children[0].options]
    assert len(set(captions)) == 3, captions
    for caption, end in zip(captions, ("Elm", "Ash", "Ash")):
        assert all(part.endswith(end) for part in caption.split(" · ")[:2]), captions

    # Both options could already have been dismissed on an older screen.
    entries = [Waiting("test", key="q1", detail="Switch?"), Waiting("test", key="q2", detail="Defend?")]

    def draw(change):
        return waiting.rows(g.db, lambda *_: entries, g.cid, None, g.uid(g.r.K), "en", change)

    undo = waiting.Change(pick="q2")
    draw(undo)
    draw(waiting.Change(pick="q1"))
    entries = [replace(item, joint="post") for item in entries]
    assert not draw(waiting.Change())
    restored, = draw(waiting.Change(undo=undo.saved))
    assert restored[1] == "Switch? / Defend?"
    assert not g.db.execute("SELECT 1 FROM waiting_hidden").fetchone()


def test_shipped_feeds_supply_an_identity():
    """A host can list an unkeyed item. No installed feed should produce one."""
    from tests import source_scan

    missing = source_scan.start().result()["unkeyed"]
    assert not missing, missing


def _start():
    from functools import partial
    from tests import early

    run = partial(early.run, cwd=Path(__file__).resolve().parents[1], env=early.environ(), timeout=45)
    return [early.start("waiting " + game, run, [sys.executable, "-I", "-B", "-X", "utf8", __file__, game])
            for game in ("coc", "eote", "mosh")]


def test_waiting():
    for job in _start():
        result = job.result()
        assert result.returncode == 0, result.stdout + result.stderr


test_waiting.early_starter = _start


if __name__ == "__main__":
    sys.path.insert(0, str(Path.cwd() / "tools/proof"))
    import driver
    import games
    import offline_game

    game = games.load(sys.argv[1])
    world = driver.World(offline_game.open_tree(Path.cwd(), game), game, sites={})

    async def check():
        from cases.waiting import psychic
        if game.NAME == "coc":
            from functools import partial
            for route in ("side", "tie", "npc", "restored", "swap", "defence"):
                spec = game.spec("waiting.ruling." + route, False, False)
                await world.scenario(spec, lambda row: None, partial(replaced_ruling, route=route))
        for case in {"coc": (recovered_rolls, keeper, rolls, psychic, chain_renewal, two_groups), "eote": (seated,),
                     "mosh": (redirected, death_name, ship_hits)}[game.NAME]:
            spec = game.spec("waiting." + case.__name__, False, False)
            await world.scenario(spec, lambda row: None, case)

    asyncio.run(check())
