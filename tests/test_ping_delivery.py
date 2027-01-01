"""A new public post must survive a partial lookup and never cross a campaign boundary."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

discord = pytest.importorskip("discord")
import aiohttp

from cocbot.campaigns.service import CampaignService
from engine.discord import announcer, delivery, notifications, post_views, replies
from engine.storage.connection import get_conn
from engine.storage.requests import request
from tests.helpers import prepared_db
from tests.test_pulp_discord_play import ALICE, BOB, GUILD, KEEPER, TABLE, heroes, it


def channel(lookup):
    return SimpleNamespace(id=TABLE, guild=SimpleNamespace(fetch_member=lookup), send=AsyncMock(),
                           permissions_for=lambda user: SimpleNamespace(view_channel=user != 103))


def test_bound_response_survives_slow_and_disconnected_members():
    stopped = []

    async def lookup(uid):
        if uid == 101:
            try:
                await asyncio.Event().wait()
            finally:
                stopped.append(uid)
        if uid == 102:
            raise aiohttp.ServerDisconnectedError()
        return uid

    press = it(ALICE, TABLE)
    press.channel = channel(lookup)
    first = press.response.send_message

    async def exercise():
        await replies.send_parts(first, None, "Please answer", None, notify=(101, 102, 103, 104), ping_it=press)
        assert not stopped  # The deadline returned the answer. Only loop shutdown may cancel the read.

    asyncio.run(exercise())
    (kind, args, options), = press.response.calls
    assert kind == "send_message" and stopped == [101]
    assert options["allowed_mentions"].to_dict() == {"users": [101, 102, 104], "parse": []}
    assert all(f"<@{uid}>" in args[0] for uid in (101, 102, 104))
    assert notifications.warning(press, "en").endswith("<@103>")


def test_lookup_cancellation_is_not_a_membership_result():
    press = it(ALICE)
    press.channel = channel(AsyncMock(side_effect=asyncio.CancelledError))
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(notifications.prepare(press, [BOB]))


def test_reassignment_inside_member_lookup_never_sends_to_new_campaign():
    async def exercise(path):
        with get_conn(path) as db:
            campaign = CampaignService(db).create(KEEPER, "First", channel_id=TABLE, guild_id=GUILD)

        async def reassign(uid):
            with get_conn(path) as db:
                service = CampaignService(db)
                service.unlink_channel(KEEPER, campaign.id, TABLE)
                service.create(KEEPER, "Second", channel_id=TABLE, guild_id=GUILD)
            return uid

        press = it(KEEPER, TABLE)
        press.client = SimpleNamespace(db_path=path)
        press.channel = channel(reassign)
        await press.response.send_message("Saved", ephemeral=True)
        with patch.object(announcer, "replies", wraps=replies) as answers:
            answers.uncertain_post.return_value = "May have been posted"
            assert not await post_views.announce(press, path, campaign.id, "Original", "en", notify=(BOB,))
            answers.uncertain_post.assert_not_called()
        press.channel.send.assert_not_awaited()
        (args, options), = press.followup.calls
        assert options["ephemeral"] and f"<@{BOB}>" in args[0]
        assert "could not post it in the campaign's channel" in args[0]

    with prepared_db(in_memory=True) as (path, _):
        asyncio.run(exercise(path))


def test_refused_channel_post_keeps_player_and_keeper_on_separate_followups():
    from cocbot.campaigns.checks import plan_check
    from cocbot.pulp.roll_talent_service import RollTalentService
    from engine.discord import sheet_receipts
    from tests.test_pulp_discord_play import masks

    async def exercise(path, iid, reachable):
        press = it(ALICE, TABLE)
        press.channel = channel(AsyncMock(side_effect=lambda uid: 103 if uid == KEEPER and not reachable else uid))
        press.channel.send.side_effect = discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "")
        await press.response.send_message("Saved", ephemeral=True)

        async def send(text, **options):
            return await sheet_receipts._announce(press, str(TABLE), text, **options)

        with get_conn(path) as db:
            masks(db, iid)
            plan = plan_check(db, ALICE, GUILD, TABLE, "SAN")
            roll = RollTalentService(db).check(plan, ALICE, guild_id=GUILD, channel_id=TABLE).roll
        with request(ALICE, TABLE, None, press.id, path):
            body = f"<@{BOB}> @everyone <@&123>"
            if reachable:
                await replies.send_parts(send, send, body, None, notify=(BOB,), gm_subject=roll, ping_it=press)
            else:
                # A typed tag on an earlier row must not use Bob's allowance.
                await replies.send_parts(send, send, None, None, parts=[f"Typed <@{BOB}>", body],
                                         notify_parts=[(), (BOB,)], gm_subject=roll, ping_it=press)
        assert press.channel.send.await_count == (2 if reachable else 3)
        if not reachable:
            assert press.followup.calls[0][1]["allowed_mentions"].to_dict() == {"parse": []}
        (player, receipt), (gm, instruction) = press.followup.calls[-2:]
        assert gm[0].count(f"<@{KEEPER}>") == 1
        assert instruction["allowed_mentions"].to_dict() == ({"users": [KEEPER], "parse": []} if reachable else {"parse": []})
        assert player[0] == f"<@{BOB}> @everyone <@&123>"
        assert receipt["allowed_mentions"].to_dict() == {"users": [BOB], "parse": []}
        assert delivery.record(press).pings[str(BOB)] == "sent"
        assert delivery.record(press).pings[str(KEEPER)] == ("sent" if reachable else "channel")

    for reachable in (True, False):
        with prepared_db(heroes, in_memory=True) as (path, ids):
            asyncio.run(exercise(path, ids[0], reachable))


def test_controls_without_text_are_sent_without_game_notice(monkeypatch):
    async def exercise():
        view = discord.ui.View()
        view.add_item(discord.ui.Button(label="Continue"))
        send = AsyncMock()
        press = it(ALICE, TABLE)
        assert await replies.send_parts(send, send, None, view, ping_it=press, track=False) is send.return_value
        send.assert_awaited_once_with(None, view=view)

    monkeypatch.setattr(replies, "GAME", SimpleNamespace(commands=SimpleNamespace(gm_notice=None)))
    asyncio.run(exercise())


def test_addressed_change_without_fallback_survives_503_for_silent_sweep():
    async def exercise(path, iid):
        press = it(KEEPER, TABLE)
        busy = discord.HTTPException(SimpleNamespace(status=503, reason="busy"), "unavailable")
        press.response.send_message = AsyncMock(side_effect=busy)
        with request(KEEPER, TABLE, None, press.id, path):
            with get_conn(path) as db, db:
                db.execute("UPDATE coc_sheets SET luck=luck-1 WHERE investigator_id=?", (iid,))
            with pytest.raises(discord.HTTPException) as failure:
                await announcer._post(press, "Ruling", view=None, receipt=None, fallback=False, attack=None,
                                      signed=False, fallback_view=False, check=None, parts=None, standalone=False, notify=())
            assert failure.value.status == 503
            sent = press.response.send_message.await_args
            assert sent.kwargs["allowed_mentions"].to_dict() == {"users": [ALICE], "parse": []}
            with get_conn(path) as db:
                assert db.execute("SELECT delivery FROM sheet_outbox").fetchone()[0] == "pending"

        retry = it(KEEPER, TABLE)
        await announcer.sweep(path, it=retry)
        await announcer.sweep(path, it=retry)
        (_, args, options), = retry.response.calls
        assert "Late · **Ada** · Luck 50 → 49" in args[0]
        assert options["allowed_mentions"].to_dict() == {"parse": []}
        with get_conn(path) as db:
            assert tuple(db.execute("SELECT delivery, late FROM sheet_outbox").fetchone()) == ("public", 1)

    with prepared_db(heroes, in_memory=True) as (path, ids):
        asyncio.run(exercise(path, ids[0]))


@pytest.mark.parametrize("refused", [False, True])
def test_reassignment_after_first_part_stops_later_parts_and_fallback(refused):
    async def exercise(path):
        with get_conn(path) as db:
            campaign = CampaignService(db).create(KEEPER, "First", channel_id=TABLE, guild_id=GUILD)

        async def first(*args, **kwargs):
            with get_conn(path) as db:
                service = CampaignService(db)
                service.unlink_channel(KEEPER, campaign.id, TABLE)
                service.create(KEEPER, "Second", channel_id=TABLE, guild_id=GUILD)
            if refused:
                raise discord.Forbidden(SimpleNamespace(status=403, reason="No access"), "No access")

        press = it(KEEPER, TABLE)
        press.client = SimpleNamespace(db_path=path)
        press.channel = channel(AsyncMock(return_value=BOB))
        press.channel.send.side_effect = first
        await press.response.send_message("Saved", ephemeral=True)
        body = "Original\n" + "a" * 1999
        from engine.discord import sheet_receipts
        guard = notifications.link_guard(press)
        send = sheet_receipts.campaign_sender(press, press.channel.send, guard)
        with pytest.raises(notifications.DestinationChanged):
            await replies.send_parts(send, send, body, None, ping_it=press, notify=(BOB,), check=guard)
        press.channel.send.assert_awaited_once()
        assert not press.followup.calls

    with prepared_db(in_memory=True) as (path, _):
        asyncio.run(exercise(path))


def test_public_loading_response_is_cleared_before_private_warning():
    async def exercise():
        press = it(ALICE)
        press.type = discord.InteractionType.application_command
        delivery.watch(press)
        await press.response.defer()
        notifications.pending(press, (BOB,))
        press.original_response = AsyncMock(return_value=SimpleNamespace(flags=SimpleNamespace(loading=True)))
        press.delete_original_response = AsyncMock()
        await replies.private(press, notifications.warning(press, "en"))
        press.delete_original_response.assert_awaited_once()
        assert press.followup.calls[0][1]["ephemeral"]

    asyncio.run(exercise())
