"""Cross-version check for public offers. Run mixed TREE FOLDER make, then press."""
import asyncio
from dataclasses import replace
from itertools import count
import json
import os
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

mode, source, directory, phase = sys.argv[1:]
if mode != "mixed" or phase not in ("make", "press"):
    raise SystemExit("mixed TREE FOLDER make|press")
tree, folder = Path(source).resolve(), Path(directory).resolve()
os.chdir(tree)
sys.path[:0] = [str(tree / "tests"), str(tree)]
from helpers import fixed_database_path
from engine.launch import choose
from moshbot.game import GAME
from tools.offline import isolate

# Windows needs the event loop's local wakeup socket before the offline guard.
loop = asyncio.new_event_loop()
isolate(read_settings=True)
settings = folder / "settings"
DB = str(folder / "table.db")
transfer = folder / "offers.json"
if phase == "make" and (Path(DB).exists() or transfer.exists()):
    raise SystemExit("Use an empty test folder")
if phase == "press" and not (Path(DB).exists() and transfer.exists()):
    raise SystemExit("Run make first")
settings.write_text("DISCORD_TOKEN=offline\nMOSH_APPLICATION_ID=432\n", encoding="utf-8")
shutil.copyfile(tree / "tests/mosh_fixture.json", folder / "mosh-content.json")
if getattr(GAME, "may_unseal", None):
    data = json.loads((folder / "mosh-content.json").read_text(encoding="utf-8"))
    data["death"] = json.loads((tree / "tests/mosh_death_fixture.json").read_text(encoding="utf-8"))
    (folder / "mosh-content.json").write_text(json.dumps(data), encoding="utf-8")
choose(replace(GAME, env_file=str(settings), data_dir=str(folder), db_default=DB))

import discord
from engine.discord.bot import GameBot
from engine.discord import recovery
from engine.discord.controls import stamped
from engine.table import results
from engine.rolling import dice
from engine.storage.connection import get_conn
from fakes import fake_interaction, fake_thread, source_message
from engine.table.roster import roster
from roll_screen_game import A, B, C, HERE, Message, body, click, interaction as message, key, reply, submit

requests = count(10001 if phase == "make" else 20001)
missed = []


def query(sql):
    with get_conn(DB) as tx:
        return [tuple(row) for row in tx.execute(sql)]


def interaction(bot, user, channel, request):
    it = fake_interaction(user)
    it.id, it.client, it.channel_id = request or next(requests), bot, channel
    it.channel = fake_thread(channel, None, discord.ChannelType.text)
    return it


def button(view, label):
    item, = [b for b in view.children if getattr(b, "label", None) == label]
    return item


async def command(bot, path, user=A, **options):
    it = message(bot, user=user)
    target = bot.tree
    for word in path.split():
        target = target.get_command(word)
    args = (target.binding, it) if target.binding else (it,)
    await target.callback(*args, **options)
    return it


async def press(bot, page, label, user=A):
    it = message(bot, user=user)
    it.message = SimpleNamespace(flags=SimpleNamespace(ephemeral=True))
    if label == "Confirm":
        source_message(it, page["view"])
    if getattr(page["view"], "place", None) and hasattr(page["view"], "check_build"):
        assert await page["view"].interaction_check(it)
    await button(page["view"], label).callback(it)
    return it


async def finished(bot, name, user=A, stress=6):
    page = reply(await command(bot, "sheet", user, name=name))
    n = query("SELECT max(character_id) FROM characters")[0][0]
    scores = (("Stats and Saves", ("Lilt: 42\nGlint: 38\nGlee: 36\nHush: 29",)),)
    if not (tree / "engine/table/typed_box.py").exists():
        scores = (("Stats", ("42", "38")), ("Saves", ("36", "29")))
    for label, values in (("Details", (name, "Pond Singer", "")), *scores,
                          ("Health and Wounds", ("11", "14", "0", "3")),
                          ("Stress", (str(stress), "2"))):
        editor = reply(await press(bot, page, "Edit", user))
        form = reply(await press(bot, editor, label, user))
        await submit(bot, form, *values, user=user)
        page = reply(await command(bot, "sheet", user, sheet=n))
    await press(bot, page, "Finish", user)
    assert query(f"SELECT finished,stress FROM mosh_sheets WHERE character_id={n}") == [(1, stress)]
    return n


async def make(bot):
    first = await finished(bot, "Elm")
    second = await finished(bot, "Birch")
    failed, = (await command(bot, "test", subject="Glee", sheet=first)).sent
    assert button(failed.data["view"], "Panic required").disabled
    pick, = (await command(bot, "panic", sheet=second, advantage=True)).sent
    if bot.tree.get_command("damage"):
        patient = await finished(bot, "Ivory")
    if GAME.commands.campaign_screen:
        caller = await finished(bot, "Mint", stress=4)
        mate = await finished(bot, "Fern", B, stress=2)
        with get_conn(DB) as tx:
            svc = roster(tx)
            cid = svc.create(C, "Harbor", HERE, 900).id
            for owner, character in ((A, caller), (B, mate)):
                svc.invite(C, cid, owner)
                svc.join(owner, cid, character)
        offer, = (await command(bot, "panic", sheet=caller)).sent
        preview = reply(await command(bot, "warden panic", C, sheet=caller))
        call, = (await press(bot, preview, "Confirm", C)).sent
        (folder / "crew.json").write_text(json.dumps([offer.id, key(offer.data, "2 · I am Close"),
                                                     call.id, key(call.data, "Panic Check required")]), encoding="utf-8")
    if bot.tree.get_command("damage"):
        preview = reply(await command(bot, "damage", sheet=patient, kind="mist", amount=13))
        (folder / "damage.json").write_text(json.dumps([patient, key(preview, "Confirm")]), encoding="utf-8")
    if bot.tree.get_command("treat"):
        setting = reply(await command(bot, "warden oxygen", C, move="set", people=2, amount=7))
        await press(bot, setting, "Confirm", C)
        plan, = (await command(bot, "treat", sheet=caller, treatment="dew", target="minimum", patient=mate)).sent
        (folder / "care.json").write_text(json.dumps([mate, plan.id, key(plan.data, "Apply care")]), encoding="utf-8")
    if GAME.uses("steps"):
        page = reply(await command(bot, "sheet", name="Cedar", guided=True))
        await press(bot, page, "Roll Stats")
        n, = query("SELECT character_id FROM mosh_drafts")[0]
        draft = reply(await command(bot, "sheet", sheet=n))
        (folder / "draft.json").write_text(json.dumps([n, key(draft, "Roll Saves")]), encoding="utf-8")
    if getattr(GAME, "may_unseal", None):
        page = reply(await command(bot, "sheet", B, sheet=mate))
        editor = reply(await press(bot, page, "Edit", B))
        form = reply(await press(bot, editor, "Health and Wounds", B))
        await submit(bot, form, "7", "14", "2", "3", user=B)
        preview = reply(await command(bot, "damage", B, sheet=mate, kind="mist", direct=True))
        hit, = (await press(bot, preview, "Confirm", B)).sent
        held, = (await click(bot, key(hit.data, "Death Save"), message=hit.id, user=C)).sent
        assert "sealed even" in held.data["content"]
        saved = [held.id, key(held.data, "Check vitals · one turn")]
        (folder / "vitals.json").write_text(json.dumps(saved), encoding="utf-8")
    if bot.tree.get_command("downtime"):
        money = reply(await command(bot, "credits change", sheet=second, amount=12, reason="Delivery"))
        await press(bot, money, "Confirm")
        course = reply(await command(bot, "downtime train", sheet=second, skill="cloud_pleating"))
        await press(bot, course, "Confirm")
        finish = reply(await command(bot, "downtime complete", sheet=second, skill="cloud_pleating"))
        (folder / "course.json").write_text(json.dumps([second, key(finish, "Confirm")]), encoding="utf-8")
    if bot.tree.get_command("contractor"):
        hire = reply(await command(bot, "contractor hire", name="Reed", sheet=caller, occupation="Kite mender"))
        await press(bot, hire, "Confirm")
        card, = query("SELECT character_id FROM mosh_contractors")[0]
        quote, = (await command(bot, "contractor pay", card=card, hazard=True)).sent
        (folder / "wage.json").write_text(json.dumps([quote.id, key(quote.data, "Not paid")]), encoding="utf-8")
    if bot.tree.get_command("ship"):
        new = reply(await command(bot, "ship new", C, name="Foam", model="Bell Barge"))
        await press(bot, new, "Confirm", C)
        ship, = query("SELECT character_id FROM mosh_ships")[0]
        hit = reply(await command(bot, "ship damage", C, ship=ship, amount=3))
        (folder / "ship.json").write_text(json.dumps([ship, key(hit, "Confirm")]), encoding="utf-8")
    if bot.tree.get_command("pdf"):
        from mosh_sheet_form import blank
        # Keep the older damage preview on its own ship so both changes can take effect.
        new = reply(await command(bot, "ship new", C, name="Cotton", model="Bell Barge"))
        await press(bot, new, "Confirm", C)
        ship, = query("SELECT max(character_id) FROM mosh_ships")[0]
        (folder / "ship.pdf").write_bytes(blank("ship"))
        raw = blank("ship", {"Cargo": "Wind chimes", "Beacon": True})
        file = SimpleNamespace(read=AsyncMock(return_value=raw), size=len(raw))
        preview = reply(await command(bot, "ship import", C, ship=ship, file=file))
        (folder / "manifest.json").write_text(json.dumps([ship, key(preview, "Confirm")]), encoding="utf-8")
    transfer.write_text(json.dumps([failed.id, key(failed.data, "Choose loss · 1"),
                                    pick.id, key(pick.data, "3 · Bell fog")]), encoding="utf-8")


async def resume_draft(bot):
    if (folder / "draft.json").exists():
        n, old = json.loads((folder / "draft.json").read_text(encoding="utf-8"))
        before = query("SELECT answers FROM mosh_drafts")
        assert json.loads(before[0][0])["stats"]["glint"]["value"] == 21
        await click(bot, old, user=B)
        assert before == query("SELECT answers FROM mosh_drafts")
        page = reply(await command(bot, "sheet", sheet=n))
        if GAME.uses("steps"):
            await click(bot, old)
            assert before == query("SELECT answers FROM mosh_drafts")
            await press(bot, page, "Roll Saves")
            after = json.loads(query("SELECT answers FROM mosh_drafts")[0][0])
            assert after["saves"]["glee"]["value"] == 13 and after["stats"] == json.loads(before[0][0])["stats"]
        else:
            assert button(page["view"], "Edit") and before == query("SELECT answers FROM mosh_drafts")
            assert query(f"SELECT finished,career FROM mosh_sheets WHERE character_id={n}") == [(0, None)]


async def resume(bot):
    mid, loss, other, row = json.loads(transfer.read_text(encoding="utf-8"))
    # Take the two stored message numbers before any press here sends a reply of its own.
    failed, pick = Message({}, "channel"), Message({}, "channel")
    assert (failed.id, pick.id) == (mid, other)
    if (folder / "manifest.json").exists():
        from fakes import visible_reply
        ship, custom = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        result = await click(bot, custom, user=C)
        cargo = query(f"SELECT cargo FROM mosh_ships WHERE character_id={ship}")
        if bot.tree.get_command("pdf"):
            assert cargo == [("Wind chimes",)]
        else:
            assert not result.sent and cargo == [("",)]
            kind, args, fields = visible_reply(result)
            assert fields.get("ephemeral") or kind == "edit_message" and result.message.flags.ephemeral
            assert args or fields.get("content")
    if (folder / "ship.json").exists():
        ship, custom = json.loads((folder / "ship.json").read_text(encoding="utf-8"))
        await click(bot, custom, user=C)
        expected = (0, 2) if bot.tree.get_command("ship") else (1, 0)
        assert query(f"SELECT hull,mdmg FROM mosh_ships WHERE character_id={ship}") == [expected]
    # Settle the quoted course before the Panic choice revises its sheet.
    if (folder / "course.json").exists():
        n, button_id = json.loads((folder / "course.json").read_text(encoding="utf-8"))
        await click(bot, button_id)
        await click(bot, button_id)
        expected = [("cloud_pleating",)] if bot.tree.get_command("downtime") else []
        assert query(f"SELECT code FROM mosh_skills WHERE character_id={n}") == expected
        assert query(f"SELECT credits FROM mosh_accounts WHERE character_id={n}") == [(0,)]
    menu = reply(await click(bot, loss, message=mid))
    await click(bot, key(menu, "Hush −1"), message=mid)
    assert failed.edits and "29 → 28" in body(failed.data)
    await click(bot, key(failed.data, "Panic required"), message=mid)
    await click(bot, row, message=other)
    assert "Bell fog" in body(failed.data) and "Bell fog" in body(pick.data)
    assert query("SELECT score FROM mosh_scores WHERE code='hush' ORDER BY character_id LIMIT 2") == [(28,), (29,)]
    assert query("SELECT count(DISTINCT character_id) FROM mosh_conditions WHERE code='reverse'") == [(2,)]
    if (folder / "crew.json").exists():
        mid, effect, other, required = json.loads((folder / "crew.json").read_text(encoding="utf-8"))
        await click(bot, effect, user=B, message=mid)
        await click(bot, required, message=other)
        current = bool(GAME.commands.campaign_screen)
        assert query("SELECT stress FROM mosh_sheets WHERE finished=1 ORDER BY character_id DESC LIMIT 1") == [(3 if current else 2,)]
        assert query("SELECT status FROM question_records WHERE kind='crew_check'") == [("answered" if current else "open",)]
        assert query("SELECT count(*) FROM campaign_cast WHERE status='active'") == [(2,)]
        assert not query("PRAGMA foreign_key_check")
    if (folder / "damage.json").exists():
        n, confirm = json.loads((folder / "damage.json").read_text(encoding="utf-8"))
        await click(bot, confirm)
        if not bot.tree.get_command("damage"):
            # A reader without combat must leave the new hit unapplied.
            assert query(f"SELECT health,wounds FROM mosh_sheets WHERE character_id={n}") == [(11, 0)]
            assert not query("SELECT 1 FROM mosh_defence")
            confirmations = query("SELECT snapshot,status FROM question_records WHERE kind='confirm'")
            assert [state for saved, state in confirmations if json.loads(saved)["button"] == confirm] == ["stale"]
            return
        await click(bot, confirm)
        assert query(f"SELECT health,wounds,bleeding FROM mosh_sheets JOIN mosh_defence USING(character_id) "
                     f"WHERE character_id={n}") == [(12, 1, 2)]
    if (folder / "care.json").exists():
        n, mid, apply = json.loads((folder / "care.json").read_text(encoding="utf-8"))
        settings, = query("SELECT settings FROM campaign_settings")
        assert json.loads(settings[0])["oxygen"] == {"total": 7, "people": 2}
        if bot.tree.get_command("treat"):
            await click(bot, apply, user=B, message=mid)
            await click(bot, apply, user=B, message=mid)
            assert query("SELECT stage FROM mosh_care") == [("done",)]
            assert query(f"SELECT minimum FROM mosh_sheets WHERE character_id={n}") == [(0,)]
            assert query(f"SELECT count(*) FROM mosh_conditions WHERE character_id={n}") == [(1,)]
        else:
            assert query("SELECT stage FROM mosh_care") == [("apply",)]
            assert query(f"SELECT minimum FROM mosh_sheets WHERE character_id={n}") == [(2,)]


async def resume_vitals(bot):
    mid, custom = json.loads((folder / "vitals.json").read_text(encoding="utf-8"))
    test, = query("SELECT test_id FROM tests WHERE visibility='sealed'")[0]
    assert not query("SELECT 1 FROM posts WHERE about_kind='reveal'")
    with get_conn(DB) as tx:
        assert test not in results.recent(tx, C, HERE, per_channel=True)
        admitted = results.readable(tx, test, str(C), "private")
        lookup = {"roll": test}
        if bot.tree.get_command("rolls").get_parameter("code"):
            from engine.table import shown_ids
            lookup = {"code": shown_ids.shown(tx, test)}
    if not getattr(GAME, "may_unseal", None):
        # This older reader admits the roller on a numbered private lookup.
        # The old evaluator cannot interpret this reading. Never rely on that for privacy.
        assert admitted
        old = reply(await command(bot, "rolls", C, **lookup))
        print("Older numbered lookup:", old["body"])
        assert not old.get("embed")
        await click(bot, custom, message=mid, user=A)
        assert not query("SELECT 1 FROM posts WHERE about_kind='reveal'")
        return
    assert not admitted
    assert not reply(await command(bot, "rolls", C, **lookup)).get("embed")
    await click(bot, custom, message=mid, user=975)
    assert not query("SELECT 1 FROM posts WHERE about_kind='reveal'")
    # Publication commits a posts address instead of an action receipt.
    it = message(bot, user=A)
    it.channel.send = AsyncMock()
    it.type = discord.InteractionType.component
    it.message = SimpleNamespace(id=mid, flags=SimpleNamespace(ephemeral=False))
    it.data = dict(custom_id=stamped(custom), component_type=2)
    bot.dispatch("interaction", it)
    await asyncio.gather(*recovery._TASKS)
    it.channel.send.assert_awaited_once()
    assert "d10 · 4" in it.channel.send.call_args.kwargs["embed"].description
    await click(bot, custom, message=mid, user=C)
    assert query("SELECT about_id FROM posts WHERE about_kind='reveal'") == [(test,)]


async def check():
    extra = GAME.commands.campaign_screen and (phase == "make" or (folder / "crew.json").exists())
    faces = iter(([55, 1, 3] + ([2] if extra else [])) if phase == "make" else ([3, 6] if extra else [3]))
    if GAME.uses("steps") and phase == "make":
        faces = iter([*faces, 1, 2, 3, 4])
    if phase == "make" and getattr(GAME, "may_unseal", None):
        faces = iter([*faces, 10, 4])
    dice.set_rng(SimpleNamespace(randint=lambda low, high: next(faces)))
    bot = GameBot(DB)
    bot._connection.user = SimpleNamespace(id=432)
    bot.http.request = AsyncMock(side_effect=AssertionError("offline"))
    bot.tree.sync = AsyncMock(return_value=[])
    try:
        await bot.setup_hook()
        if phase == "press" and (folder / "damage.json").exists() and bot.tree.get_command("damage"):
            faces = iter([*faces, 1])
        if phase == "make" and bot.tree.get_command("contractor"):
            faces = iter([*faces, 2, 3, 2])
        if phase == "make" and getattr(GAME, "may_unseal", None) and data.get("ships", {}).get("upkeep"):
            # Each new ship rolls one cosmetic entry, leaving the stored hit and import terms unchanged.
            faces = iter([*faces, 1, 1, 1, 1])
        await (make(bot) if phase == "make" else resume(bot))
        assert next(faces, None) is None
        if phase == "press" and (folder / "draft.json").exists():
            faces = iter([2, 3, 4, 5] if GAME.uses("steps") else [])
            await resume_draft(bot)
            assert next(faces, None) is None
        if phase == "press" and (folder / "vitals.json").exists():
            await resume_vitals(bot)
        if phase == "press" and (folder / "wage.json").exists():
            mid, custom = json.loads((folder / "wage.json").read_text(encoding="utf-8"))
            await click(bot, custom, message=mid, user=A)
            await click(bot, custom, message=mid, user=A)
            # Old readers leave the new quote open. A current reader settles it once.
            supported = bool(bot.tree.get_command("contractor"))
            expected = [("quote", 14)] + ([("unpaid", 14)] if supported else [])
            assert query("SELECT stage,due FROM mosh_wages ORDER BY event_id") == expected
            assert query("SELECT owed FROM mosh_contractors") == [(int(supported),)]
            assert query("SELECT closed_by IS NULL FROM mosh_wages WHERE stage='quote'") == [(int(not supported),)]
        bot.http.request.assert_not_awaited()
        print("Mothership mixed", phase, "OK")
    finally:
        await bot.close()


try:
    with fixed_database_path(DB):
        loop.run_until_complete(check())
finally:
    loop.close()
