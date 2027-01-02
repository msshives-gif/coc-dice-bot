"""Structural coverage of the write boundary and each Discord entry point."""
import asyncio
import re
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from cocbot.ui.sheet_changes import lines
from engine.storage.connection import get_conn
from engine.storage.requests import request, typed
from tests.helpers import fresh_db, prepared_db
from tests.test_pulp_discord_play import ALICE, BOB, TABLE, LOUNGE, heroes, it
from tests.fakes import HAVE_DISCORD

if HAVE_DISCORD:
    from engine.discord import announcer, sheet_receipts, sheet_viewer
    from engine.discord.bot import GameBot, register_commands


def test_sheet_writes_have_triggers():
    # Inspect the installed schema, including columns reached by dynamic UPDATEs.
    # Only drafts use allocations and creation inputs. An INSERT of a new hero,
    # copy and deletion of an archived hero aren't edits.
    creation = {"creation_step", "creation_campaign_id", "creation_validated", "skill_point_stat",
                "creation_talents", "core_pending", "char_rolls", "creation_notes", "experience_package",
                "experience_json", "experience_san", "age_band", "imported_sheet", "quick_skills", "occupation_id"}
    metadata = {"investigator_id", "character_id", "owner", "revision", "status", "status_before_archive", "created_at",
                "campaign_id", "from_campaign_id", "added_by", "removed_by", "state_source", "carried",
                "carried_at", "detail", "added_at", "updated_at", "archived_at", "rev", "source", "roll_id", "kind"}
    drafts = {"investigator_quick_values", "investigator_occupation_picks", "investigator_skill_points"}
    errors = []
    with closing(fresh_db()) as conn:
        tables = {name for name, in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
                  if name.startswith("investigator") or name in ("campaign_conditions", "carried_marks", "coc_sheets", "characters")}
        triggers = dict(conn.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger'"))
        files = [p for folder in ("cocbot", "apps", "engine", "data/sql") for p in Path(folder).rglob("*")
                 if p.suffix in (".py", ".sql")]
        for table in tables - drafts:
            for op in (("UPDATE",) if table in ("coc_sheets", "characters") else ("INSERT", "UPDATE", "DELETE")):
                sql = triggers.get(f"sheet_{table}_{op}", "")
                missing = set()
                if "sheet_write(" not in sql:
                    missing.add(table)
                else:
                    for _, column, *_ in conn.execute(f"PRAGMA table_info({table})"):
                        sides = ("NEW",) if op == "INSERT" else ("OLD",) if op == "DELETE" else ("OLD", "NEW")
                        if column not in creation | metadata:
                            if any(f"{side}.{column}," not in sql.replace(")", ",") for side in sides):
                                missing.add(column)
                for field in missing:
                    pattern = re.compile(rf"\b{field}\b", re.I)
                    locations = [f"{p}:{n}" for p in files for n, line in
                                 enumerate(p.read_text(encoding="utf8").splitlines(), 1) if pattern.search(line)]
                    errors.append(f"{op} {table}.{field} bypasses sheet_outbox at {locations[:10]}")
    assert not errors, "\n".join(errors)


def _line(field, old, new, *, lang="en", detail=None, reason=None, name="Ada"):
    row = dict(interaction_id="1", investigator_id=1, id=1, name=name, language=lang, field=field,
               detail=detail, old_value=old, new_value=new, reason=reason)
    (text, _), = lines(None, [row])
    return text


def test_camera_and_watch_edits_only_show_the_changed_gear():
    def gear(before, after):
        return _line("gear", before, after, name="Dr. Philippa Thunderbottom")

    camera = "Camera, Bantam Field model"
    watch = camera + "\nWatch, average quality"
    packed = watch + "; Lockpick set; Backpack Leather"
    assert gear("Tripod Camera", camera) == (
        "**Dr. Philippa Thunderbottom** · Gear: added Camera, Bantam Field model; removed Tripod Camera")
    assert gear(camera, packed) == (
        "**Dr. Philippa Thunderbottom** · Gear: added Watch, average quality; Lockpick set; Backpack Leather")
    assert gear(packed, watch) == "**Dr. Philippa Thunderbottom** · Gear: removed Lockpick set; Backpack Leather"
    assert gear(watch, watch + "\nLockpick set") == "**Dr. Philippa Thunderbottom** · Gear: added Lockpick set"


def test_sheet_line_text_lists_and_private_fields():
    assert _line("age", 30, 31) == "**Ada** · Age 30 → 31"
    assert _line("residence", None, "York") == "**Ada** · Residence — → York"
    assert _line("residence", "York", None) == "**Ada** · Residence York → —"
    assert _line("occupation", "Guide", "Assistant to the professor of ancient history and archaeology") == (
        "**Ada** · Job title only Guide → Assistant to the professor of ancient history and…")
    prefix = "Assistant to the professor of ancient history at the University of "
    assert _line("occupation", prefix + "York", prefix + "Bath") == "**Ada** · Job title only …York → …Bath"
    assert _line("story", None, "Aunt *June*\r\nUncle Ben", detail="people") == (
        r"**Ada** · Significant people: added Aunt \*June\*; Uncle Ben")
    assert _line("my_story", "Went to sea.", None) == "**Ada** · My story: removed Went to sea."
    assert _line("assets", "Maps; Watch", "Maps; Brass watch", reason="Old\n**lost**") == (
        r"**Ada** · Assets: added Brass watch; removed Watch — _Old; \*\*lost\*\*_")
    assert _line("gear", "Hat; Hat", "Hat；Coat", lang="both") == (
        "**Ada** · Gear: added Coat; removed Hat / 装备：添加 Coat; 移除 Hat")
    assert _line("gear", "Hat; Red coat", " Red   coat\nHat ", lang="both") == (
        "**Ada** · Gear: spacing or order changed / 装备：仅调整了间距或顺序")
    assert _line("notes", None, "secret\naddress") == "**Ada** · Notes · edited"
    assert _line("portrait_url", "private", None) == "**Ada** · Portrait · edited"


def test_list_overflow_counts_copies_and_keeps_whole_names():
    items = "\n".join(f"Item {i}" for i in range(27))
    assert _line("gear", None, items) == (
        "**Ada** · Gear: added 27 items: Item 0; Item 1; Item 2; Item 3; Item 4; Item 5; "
        "Item 6; Item 7; Item 8; Item 9; … and 17 more")
    assert _line("gear", "A" * 180, "B" * 180 + "; map; map", lang="both") == (
        "**Ada** · Gear: added 3 items: map; map; … and 1 more; removed 1 item… / "
        "装备：添加 3 项: map; map; …另有 1 项; 移除 1 项…")
    case = "Leather camera case with detachable shoulder strap"
    large = ("Large waterproof metal case with foam padding, two side handles, a secure lock, "
             "and a reinforced frame for the camera and lenses")
    assert _line("gear", case, large) == f"**Ada** · Gear: added 1 item…; removed 1 item: {case}"
    assert _line("gear", large, case) == f"**Ada** · Gear: added 1 item: {case}; removed 1 item…"


@pytest.fixture
def sheet_press(request, route):
    """Stop just before the press that commits the change."""
    pytest.importorskip("discord")
    from tests import test_keeper_adjust as adjust, test_keeper_discord as keeper, test_opposed_rolls as opposed
    from tests import test_pulp_discord_play as play, test_sheet_sections as sections, test_wound_recovery as wounds
    from tests.fakes import fake_thread, set_input
    from tests.helpers import store_rules

    table = dict(gear=sections.SectionTests, set=adjust.InputTests, history=keeper.KeeperDiscordTests,
                 contest=opposed.OpposedRollsTests, recovery=wounds.WoundRecoveryTests)[route]()
    request.addfinalizer(table.doCleanups)
    table.setUp()
    request.addfinalizer(table.tearDown)
    private = SimpleNamespace(flags=SimpleNamespace(ephemeral=True))
    if route == "gear":
        thread = fake_thread(TABLE + 2, TABLE)
        open_list = table.it(channel=thread.id)
        open_list.channel = thread
        page = sections.sheets.draw(open_list, table.ada_id, "rows", place=sheet_viewer.Place("story", "gear"))[1]
        table.arun(table.labelled(page, "Add").callback(open_list))
        form = open_list.response.calls[-1][1][0]
        set_input(getattr(form.children[0], "component", form.children[0]), "Map; Rope")
        press = table.it(channel=thread.id, modal=True)
        press.channel = thread
        return table, press, form, "Gear: added Map; Rope", "public"
    if route == "set":
        table.put(mp=8)
        button = table.adjust(mp="2", confirm=False)[2]["view"].confirm_button
        return table, it(ALICE, TABLE, message=private), button, "MP 8 → 2", "public"
    if route == "history":
        button = table.history_hp(table.setup_campaign())
        return table, table.history_press(button), button, "HP 9 → 12", "claimed"
    if route == "contest":
        first = table.start(ALICE, "Spot Hidden", 3)["view"]
        reply, _ = table.against(first, play.BOB, "DEX", 80)
        side = next(b for b in reply["view"].side_luck_buttons if "Bob" in b.label)
        opened = opposed.it(play.BOB, LOUNGE, message=opposed.FakeMessage())
        table.arun(side.callback(opened))
        button = opened.response.calls[0][2]["view"].option_buttons[0]
        return table, opposed.it(play.BOB, LOUNGE, message=private), button, "Luck 50 → 40", "claimed"
    with table.conn() as db:
        store_rules(db, table.lamp, play.KEEPER, luck_spending=True)
    table.put(iid=table.bob_id, hp=12, luck=50)
    view = table.kadjust("Bob", channel=wounds.LAMP_CH, hp="-6")[2]["view"]
    play.feed(0, 1)
    table.press(view.con_button, play.BOB, wounds.LAMP_CH)
    post = table.keeper_cmd("recovery", it(play.KEEPER, wounds.LAMP_CH))
    button = post[2]["view"].buttons[table.bob_id]
    dice = table.press(button, play.KEEPER, wounds.LAMP_CH).response.calls[0][2]["view"]
    dice.select._values = ["none"]
    press = it(play.KEEPER, wounds.LAMP_CH, message=wounds.Message())
    press.edit_original_response = AsyncMock()
    play.feed(1, 1, 2, 3)
    return table, press, dice.select, "HP 6 → 11", "claimed"


@pytest.mark.parametrize("route", ["gear", "set", "history", "recovery"])
def test_sheet_press_after_restart(sheet_press, route):
    import discord
    from apps.discord_bot.recovery import dead_buttons
    from engine.discord import recovery
    from tests.fakes import source_message

    table, press, control, change, _ = sheet_press
    press.message.id = 10003
    press.message.created_at = discord.utils.utcnow()
    press.message.flags = SimpleNamespace(ephemeral=True)
    press.channel = getattr(press, "channel", SimpleNamespace(id=press.channel_id))
    press.channel.send = AsyncMock(return_value=SimpleNamespace(id=10007, channel=press.channel))
    if route == "gear":
        press.data = control.to_dict()
    else:
        press.type = discord.InteractionType.component
        source_message(press, control.view, control.view.children.index(control))
        if route == "recovery":
            press.data["values"] = ["none"]

    async def restart():
        press.client = GameBot(db_path=table.db)
        try:
            register_commands(press.client)
            press.client.dispatch("interaction", press)
            await asyncio.gather(*dead_buttons._TASKS, *recovery._TASKS)
            if route == "recovery":
                # The old choice reopens the question. Make the choice on the restored picker.
                _, args, kw = press.response.calls[0]
                assert kw["ephemeral"] and "which dice?" in args[0]
                picker = kw["view"].select
                picker._values = ["none"]
                choose = it(press.user.id, press.channel_id, message=press.message)
                choose.client, choose.channel = press.client, press.channel
                choose.edit_original_response = AsyncMock()
                await picker.callback(choose)
                assert "posted in the channel" in choose.edit_original_response.await_args.kwargs["content"]
        finally:
            await press.client.close()

    table.arun(restart())
    kind, args, kw = press.response.calls[0]
    if route == "gear":
        assert kw["ephemeral"] and "Nothing was saved" in args[0] and kw["view"]
    elif route == "set":
        assert kind == "edit_message" and len(press.response.calls) == 1 and set(kw) == {"view"}
        status, = kw["view"].children
        assert status.disabled and status.label == "Out of date. Continue below."
        (args, kw), = press.followup.calls
        assert kw["ephemeral"] and "Nothing was saved by this press." in args[0] and "/adjust" in args[0]
    elif route == "history":
        assert kind == "edit_message" and "Change reverted" in kw["content"]
    if route in ("history", "recovery"):
        press.channel.send.assert_awaited_once()
        sent = press.channel.send.await_args
        assert change in (sent.args[0] if sent.args else sent.kwargs["content"])
    else:
        press.channel.send.assert_not_awaited()


def test_deferred_announcement_keeps_only_named_users_on_forbidden_fallback():
    discord = pytest.importorskip("discord")
    press = it(ALICE)
    refused = discord.Forbidden(SimpleNamespace(status=403, reason="refused"), "channel refused")
    press.channel = SimpleNamespace(id=press.channel_id, send=AsyncMock(side_effect=refused))
    text = " ".join(f"<@{i}>" for i in range(101, 202)) + " <@999> @everyone <@&42>"
    asyncio.run(announcer.announce(press, str(press.channel_id), text, check=lambda: None,
                                   notify=["101", 101, *range(102, 202)], fallback_on_forbidden=True))
    assert press.response.calls[0][0] == "defer"
    (args, fallback), = press.followup.calls
    assert args == (text,)
    for payload in (press.channel.send.await_args.kwargs, fallback):
        assert payload["allowed_mentions"].to_dict() == {"parse": [], "users": list(range(101, 201))}


def test_channel_access_and_limit_span_multiple_posts():
    discord = pytest.importorskip("discord")
    from engine.discord import notifications

    press = it(ALICE)

    async def lookup(uid):
        if uid == 101:
            raise discord.NotFound(SimpleNamespace(status=404, reason="member"), {"code": 10007})
        if uid == 102:
            raise OSError("no response")
        return SimpleNamespace(id=uid)

    press.channel = SimpleNamespace(guild=SimpleNamespace(fetch_member=lookup),
                                    permissions_for=lambda m: SimpleNamespace(view_channel=m.id != 103))

    async def send(ids):
        from engine.discord import replies
        sent = AsyncMock()
        await replies.addressed(press, sent, (), {}, ids)
        return sent.await_args.kwargs["allowed_mentions"].to_dict().get("users", [])

    async def exercise():
        assert await send([ALICE, 101, 102, 103, 104]) == [102, 104]
        assert await send([104, *range(105, 202)]) == list(range(105, 201))

    asyncio.run(exercise())
    warning = notifications.warning(press, "en")
    assert all(f"<@{uid}>" in warning for uid in (101, 103, 201))
    assert "<@102>" not in warning and "<@104>" not in warning


def test_only_definite_refusals_keep_notifications_on_public_fallback():
    discord = pytest.importorskip("discord")
    from yarl import URL
    from engine.discord import interactions, response_watch

    async def exercise(path, route, failure):
        press = it(ALICE, TABLE)
        press.client = SimpleNamespace(db_path=path)
        await press.response.defer()
        text = "<@101> please answer"

        async def attempt(*args, **kwargs):
            if failure == "retry":
                # Simulate discord.py retrying the same serialized POST on a reset.
                trace = response_watch.http_trace()
                params = SimpleNamespace(method="POST", url=URL("https://example.invalid/messages"))
                for _ in range(2):
                    for callback in trace.on_request_start:
                        await callback(None, SimpleNamespace(), params)
                pytest.fail("A second addressed request reached the wire")
            if failure == "timeout":
                raise TimeoutError
            if failure == "reset":
                raise ConnectionResetError
            raise discord.HTTPException(SimpleNamespace(status=failure, reason="failed"), "failed")

        press.channel = SimpleNamespace(id=TABLE, send=AsyncMock(side_effect=attempt))
        if route == "reply":
            await interactions.send_public(press, content=text, from_private=True, notify=[101])
        elif route == "receipt":
            await sheet_receipts._announce(press, str(TABLE), text, notify=[101])
        else:
            with patch.object(announcer, "_lines", return_value=[(text, [1])]), patch.object(announcer, "_mark"):
                await announcer.deliver(path, [{"channel_id": str(TABLE)}], it=press, notify=[101])
        first = press.channel.send.await_args.kwargs["allowed_mentions"].to_dict()
        assert first == {"parse": [], "users": [101]}
        (_, fallback), = press.followup.calls
        expected = first if failure in (403, 404) else {"parse": []}
        assert fallback["allowed_mentions"].to_dict() == expected

    with prepared_db(in_memory=True) as (path, _):
        for route in ("reply", "receipt", "outbox"):
            for failure in (403, 404, 503, "timeout", "reset", "retry"):
                asyncio.run(exercise(path, route, failure))


@pytest.mark.parametrize("status", [403, 404])
@pytest.mark.parametrize("both_refused", [False, True])
@pytest.mark.parametrize("route", ["gear", "set", "history", "contest", "recovery"])
def test_refused_sheet_post_tries_the_same_part_once_before_private_delivery(sheet_press, route, status, both_refused):
    import discord
    from engine.discord import delivery

    table, press, control, change, success = sheet_press
    callback = control.on_submit if route == "gear" else control.callback
    press.client = table.bot
    press.channel = getattr(press, "channel", SimpleNamespace(id=press.channel_id))
    error = discord.Forbidden if status == 403 else discord.NotFound
    response = SimpleNamespace(status=status, reason="refused")
    press.channel.send = AsyncMock(side_effect=error(response, "channel refused"))
    webhook = press.followup.send
    attempts = []

    async def send(*args, **kw):
        if not kw.get("ephemeral"):
            attempts.append((args, kw))
            if both_refused:
                raise error(response, "webhook refused")
        return await webhook(*args, **kw)

    press.followup.send = send
    table.arun(callback(press))
    # After a failed recovery card the original final drain tries the bare receipt.
    assert len(attempts) == press.channel.send.await_count == (2 if both_refused and route == "recovery" else 1)
    for index, ((args, kw), original) in enumerate(zip(attempts, press.channel.send.await_args_list)):
        assert change in (args[0] if args else kw["content"])
        expected = {"history": ALICE, "recovery": BOB}.get(route)
        allowed = {"parse": []}
        if expected and index == 0:
            allowed["users"] = [expected]
            assert f"<@{expected}>" in (args[0] if args else kw["content"])
        assert kw["allowed_mentions"].to_dict() == allowed
        assert original.args == args
        assert original.kwargs == {k: v for k, v in kw.items() if k not in ("wait", "ephemeral")}
        if route in ("contest", "recovery") and "content" in kw:
            assert kw["wait"] is True
    with table.conn() as db:
        states = db.execute("SELECT delivery FROM sheet_outbox WHERE interaction_id=?", (str(press.id),))
        assert {r[0] for r in states} == ({"private"} if both_refused else {success})
    if both_refused:
        assert press.followup.calls and all(kw.get("ephemeral") for _, kw in press.followup.calls)
        note = {"history": "It may not have been posted", "contest": "/rolls roll:", "recovery": "/rolls roll:"}
        assert note.get(route, change) in str(press.followup.calls)
    else:
        assert len(press.followup.calls) == 1 and not press.followup.calls[0][1].get("ephemeral")
        # The comparison also retires the old card. Recovery edits its prompt again.
        assert delivery.record(press).sent == (3 if route in ("contest", "recovery") else 2)


def test_creation_log():
    pytest.importorskip("discord")
    from cocbot.campaigns.service import CampaignService
    from cocbot.characters.service import InvestigatorService
    from engine.storage import campaigns
    from tests.test_arrangement import DICE_7E
    from tests.helpers import SeqRandom
    from tests.test_pulp_discord_play import GUILD, KEEPER

    async def save(path):
        press = it(ALICE, TABLE)
        press.client = SimpleNamespace(db_path=path)
        press.channel = SimpleNamespace(id=TABLE, send=AsyncMock())

        async def create():
            with get_conn(path) as db:
                camp = CampaignService(db).create(KEEPER, "Night", channel_id=TABLE, guild_id=GUILD)
                svc = InvestigatorService(db)
                iid = svc.create(ALICE, "Draft", "coc7e", creation_campaign_id=camp.id).id
                svc.roll_characteristics(ALICE, iid, SeqRandom(DICE_7E))
                svc.roll_characteristics(ALICE, iid, SeqRandom(DICE_7E))
                svc.set_characteristics(ALICE, iid, {"APP": 35})
                svc.update_bio(ALICE, iid, age=30)
                svc.skip_age(ALICE, iid)
                # One press can refund several skills. Announce the final total only.
                from cocbot.occupations.service import CreationService
                from cocbot.pulp.service import PulpService
                hero = svc.create(ALICE, "Hero", "pulp", creation_campaign_id=camp.id)
                pulp = PulpService(db)
                pulp.set_archetype(ALICE, hero.id, "beefcake")
                creation = CreationService(db)
                creation.set_occupation(ALICE, hero.id, "accountant")
                creation.allocate_archetype(ALICE, hero.id, {"climb": 30, "listen": 20})
                pulp.set_archetype(ALICE, hero.id, "dreamer")
                # Relink after commit but before the first public send.
                with db:
                    campaigns.unlink(db, camp.id, TABLE)
                CampaignService(db).create(KEEPER, "Other", channel_id=TABLE, guild_id=GUILD)
            await press.response.send_message("saved", ephemeral=True)

        await announcer.run(press, create)
        await announcer.sweep(path, it=press)
        press.channel.send.assert_not_awaited()
        with get_conn(path) as db:
            rows = db.execute("SELECT * FROM sheet_outbox ORDER BY id").fetchall()
            assert all(row["delivery"] == "private" for row in rows)
            text = " ".join(line for line, ids in lines(db, rows))
            assert "Rolled · STR 45" in text and "Re-rolled · STR 45" in text
            assert "Typed · STR 45, CON 60, SIZ 55, DEX 80, APP 35, INT 70, POW 50, EDU 65" in text
            assert "Age already included" in text
            assert text.count("archetype 20") == 1 and "archetype 50" not in text
        assert press.followup.calls[-1][1]["ephemeral"]
        assert "/character edit investigator:" in press.followup.calls[-1][0][0]

    with prepared_db(in_memory=True) as (path, _):
        asyncio.run(save(path))


def test_finished_editor_saves_and_refreshes_inside_and_outside_a_campaign():
    pytest.importorskip("discord")
    from apps.discord_bot.posts.panels import Ctx
    from apps.discord_bot.sheet.editor import render_panel
    from cocbot.characters.service import InvestigatorService
    from tests.fakes import set_input
    from tests.test_pulp_discord_play import GUILD, masks

    async def edit(path, iid, channel, value):
        ctx = Ctx(path, ALICE, GUILD, channel_id=channel)
        _, panel = render_panel(ctx, iid)
        opening = it(ALICE, channel)
        await panel.skill_button.callback(opening)
        form = opening.response.calls[0][1][0]
        set_input(form.skill_input, "Cthulhu Mythos")
        set_input(form.value_input, str(value))
        submit = it(ALICE, channel)
        submit.channel = SimpleNamespace(id=channel, send=AsyncMock())
        await form.on_submit(submit)
        (kind, _, updated), = submit.response.calls
        assert kind == "edit_message" and updated["embed"] is not None
        with get_conn(path) as conn:
            assert InvestigatorService(conn).get(ALICE, iid).skills["cthulhu_mythos"] == value
        assert not submit.followup.calls
        submit.channel.send.assert_awaited_once()
        (line,), options = submit.channel.send.await_args
        assert "Cthulhu Mythos" in line and "ephemeral" not in options and "reference" not in options
        assert options["allowed_mentions"].to_dict() == {"parse": []}
        if channel == TABLE:
            assert "history #" in updated["content"] and "Keeper" in updated["content"]

    with prepared_db(heroes) as (path, ids):
        asyncio.run(edit(path, ids[0], LOUNGE, 4))
        with get_conn(path) as db:
            masks(db, ids[0])
        asyncio.run(edit(path, ids[0], TABLE, 92))


@pytest.mark.parametrize("drawing_error", [False, True])
def test_pending_public_line_never_fills_another_players_private_list(drawing_error):
    discord = pytest.importorskip("discord")
    from apps.discord_bot.sheet.characters_cog import CharacterCog
    from engine.discord import delivery, replies, sheets
    from tests.fakes import fake_interaction
    from tests.test_pulp_discord_play import BOB

    async def exercise(path, iid):
        with request(ALICE, TABLE, None), get_conn(path) as db, db:
            db.execute("UPDATE coc_sheets SET luck=luck-1 WHERE investigator_id=?", (iid,))
        bob = fake_interaction(BOB, name="Bob")
        bob.client = SimpleNamespace(db_path=path)
        bob.channel_id = TABLE
        bob.channel = SimpleNamespace(id=TABLE, send=AsyncMock())
        cog = CharacterCog(bob.client, path)
        error = discord.HTTPException(SimpleNamespace(status=503, reason="busy"), "unavailable")
        bob.edit_original_response = AsyncMock(side_effect=error)
        with patch.object(sheets, "draw", side_effect=ValueError("private detail") if drawing_error else sheets.draw):
            try:
                await cog.app_command.get_command("list").callback(cog, bob)
            except ValueError as exc:
                await replies.reply_error(bob, exc, path)
        assert bob.response.calls == [("defer", (), {"ephemeral": True, "thinking": True})]
        bob.edit_original_response.assert_awaited_once()
        ((answer,), options), = bob.followup.calls
        assert options["ephemeral"] and delivery.seen(bob)
        assert "Ada" not in answer and "private detail" not in answer
        assert ("Bob" in answer) != drawing_error
        await announcer.sweep(path, it=bob)
        bob.channel.send.assert_awaited_once()
        assert "Late · **Ada** · Luck 50 → 49" in bob.channel.send.await_args.args[0]
        with get_conn(path) as db:
            assert tuple(db.execute("SELECT delivery, late FROM sheet_outbox").fetchone()) == ("public", 1)

    with prepared_db(heroes) as (path, ids):
        asyncio.run(exercise(path, ids[0]))


def test_all_interactions_and_recovery():
    discord = pytest.importorskip("discord")
    from engine.discord import replies
    from apps.discord_bot.campaigns.campaign_cog import CampaignCog
    from apps.discord_bot.keeper.keeper_cog import KeeperCog
    from apps.discord_bot.sheet.characters_cog import CharacterCog
    from apps.discord_bot.play.luck.pulp_cog import PulpCog

    async def exercise(path, iid):
        bot = GameBot(path)
        for cls in (CharacterCog, CampaignCog, KeeperCog, PulpCog):
            await bot.add_cog(cls(bot, path))
        register_commands(bot)

        async def edit(interaction):
            with get_conn(path) as db, db:
                db.execute("UPDATE coc_sheets SET luck=luck-1 WHERE investigator_id=?", (iid,))
                db.execute("UPDATE coc_sheets SET gear='rope' WHERE investigator_id=?", (iid,))

        @bot.tree.command(name="edit")
        async def command(interaction):
            await edit(interaction)

        class Controls(announcer.View):
            @discord.ui.button(label="edit")
            async def button(self, interaction, button):
                await edit(interaction)

        class Form(announcer.Modal, title="edit"):
            async def on_submit(self, interaction):
                await edit(interaction)

        controls = Controls()
        select = discord.ui.Select(options=[discord.SelectOption(label="one")])  # Discord refuses an empty menu
        select.callback = edit
        controls.add_item(select)
        for n, callback in enumerate((command.callback, controls.button.callback, select.callback, Form().on_submit)):
            interaction = it(ALICE, TABLE if n == 0 else LOUNGE)
            await callback(interaction)
            (kind, (line,), kw), = interaction.response.calls
            assert kind == "send_message" and not kw.get("ephemeral")
            assert kw["allowed_mentions"].to_dict() == {"parse": []}
            assert line.startswith(f"**Ada** · Luck {50-n} → {49-n} of 99 (-1)")
            assert ("Gear: added rope" in line) == (n == 0)
            assert not interaction.followup.calls
        with get_conn(path) as db:
            assert db.execute("SELECT channel_id FROM sheet_outbox WHERE interaction_id=?",
                              (str(interaction.id),)).fetchone()[0] == str(LOUNGE)

        async def fail(interaction):
            await edit(interaction)
            with get_conn(path) as db, db:
                db.execute("UPDATE characters SET name='never' WHERE character_id=?", (iid,))
                raise ValueError("after commit")

        interaction = it(ALICE)
        with pytest.raises(ValueError):
            await announcer.run(interaction, fail, interaction)
        assert "Luck 46 → 45" in interaction.response.calls[0][1][0]
        with request(ALICE, TABLE, None):
            await edit(it(ALICE))
        late = it(ALICE, TABLE)
        await announcer.sweep(path, it=it(ALICE, LOUNGE))
        await announcer.sweep(path, it=late)
        await announcer.sweep(path, it=late)
        assert "Late · **Ada** · Luck 45 → 44" in late.response.calls[0][1][0]
        assert not late.followup.calls
        refused = it(ALICE)
        refused.response.send_message = AsyncMock(side_effect=[PermissionError(), SimpleNamespace(resource=None)])
        await command.callback(refused)
        assert refused.response.send_message.call_args.kwargs["ephemeral"]
        with get_conn(path) as db:
            assert db.execute("SELECT delivery FROM sheet_outbox ORDER BY id DESC").fetchone()[0] == "private"
        async def rich(interaction):
            await edit(interaction)
            await interaction.response.edit_message(content="Saved")
            await announcer.post(interaction, "Ruling", controls, signed=True)

        public = it(ALICE)
        public.channel = SimpleNamespace(id=LOUNGE, send=AsyncMock())
        await announcer.run(public, rich, public)
        public.channel.send.assert_awaited_once()
        (ruling,), options = public.channel.send.await_args
        assert options["view"] is controls and "ephemeral" not in options
        assert "Luck 43 → 42" in ruling and ruling.endswith("Ruling")
        assert not public.followup.calls

        async def secret(interaction):
            typed("a private reason", quiet=True)
            await edit(interaction)
            await announcer.post(interaction)

        private = it(ALICE)
        private.channel = SimpleNamespace(id=LOUNGE, send=AsyncMock())
        await announcer.run(private, secret, private)
        private.channel.send.assert_not_awaited()
        assert private.response.calls[0][2]["ephemeral"]
        assert "Luck 42 → 41" in private.response.calls[0][1][0]
        assert not private.followup.calls

        async def elsewhere(interaction):
            await edit(interaction)
            other = SimpleNamespace(channel=SimpleNamespace(id=TABLE))
            changes = sheet_receipts.Receipt(message=other)
            assert not changes.text
            changes.claim()

        other = it(ALICE, LOUNGE)
        await announcer.run(other, elsewhere, other)
        assert "Luck 41 → 40" in other.response.calls[0][1][0]
        with request(ALICE, TABLE, None):
            await edit(it(ALICE))
        channel = SimpleNamespace(send=AsyncMock())
        startup = SimpleNamespace(get_channel=lambda cid: channel if cid == TABLE else None)
        await announcer.sweep(path, bot=startup)
        await announcer.sweep(path, bot=startup)
        channel.send.assert_awaited_once()
        assert channel.send.call_args.args[0] == "Late · **Ada** · Luck 40 → 39 of 99 (-1)"
        with get_conn(path) as db:
            assert [tuple(r) for r in db.execute(
                "SELECT delivery,late FROM sheet_outbox ORDER BY id DESC LIMIT 4"
            )] == [("public", 1), ("public", 0), ("quiet", 0), ("claimed", 0)]
        # A private roll's change is visible. Neither private notes nor History
        # reasons are inputs to the public renderer.
        async def concealed(interaction):
            with get_conn(path) as db, db:
                db.execute("UPDATE coc_sheets SET notes='keeper only',char_pow=60 WHERE investigator_id=?", (iid,))
                db.execute("UPDATE coc_sheets SET luck=38 WHERE investigator_id=?", (iid,))
            await interaction.response.send_message("secret check 01", ephemeral=True)

        hidden = it(ALICE)
        hidden.channel = SimpleNamespace(id=LOUNGE, send=AsyncMock())
        await announcer.run(hidden, concealed, hidden)
        hidden.channel.send.assert_awaited_once()
        (body,), options = hidden.channel.send.await_args
        assert not hidden.followup.calls and "ephemeral" not in options
        assert "Luck 39 → 38" in body and "POW" in body
        assert "secret check" not in body and "keeper only" not in body

        # A command can fail after a commit, before its error handler fills the private reservation.
        reserved = it(ALICE, TABLE)
        reserved.channel = SimpleNamespace(id=TABLE, send=AsyncMock())
        reserved.edit_original_response = AsyncMock()
        with pytest.raises(ValueError) as error:
            await announcer.run(reserved, fail, reserved, defer_private=True)
        await replies.reply_error(reserved, error.value, path)
        reserved.edit_original_response.assert_awaited_once()
        assert not reserved.followup.calls
        reserved.channel.send.assert_awaited_once()
        assert "Luck 38 → 37" in reserved.channel.send.await_args.args[0]
        await bot.close()

    with prepared_db(heroes) as (path, ids):
        asyncio.run(exercise(path, ids[0]))
