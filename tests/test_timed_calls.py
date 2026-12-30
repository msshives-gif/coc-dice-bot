"""Caller deadlines must leave the shared HTTP client usable and retain admission limits."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

discord = pytest.importorskip("discord")

from apps.discord_bot.keeper import adjust_commands as adjust
from engine import forms
from engine.discord import form_commands, notifications, replies, tasks
from engine.discord import forms as transfers
from engine.errors import InvalidState
from engine.storage.connection import get_conn
from tests.helpers import prepared_db
from tests.limited_http import global_limit
from tests.test_keeper_adjust import _campaigns
from tests.test_pulp_discord_play import ALICE, BOB, KEEPER, TABLE, it


def test_limits_survive_until_the_actual_read_finishes(monkeypatch, caplog):
    from cocbot.characters.service import InvestigatorService

    wait = tasks._until
    monkeypatch.setattr(tasks, "_until",
                        lambda request, deadline: wait(request, asyncio.get_running_loop().time() + 0.025))
    monkeypatch.setattr(tasks, "_late_failures", None)
    for limit in (adjust._players, notifications._members, transfers._downloads):
        monkeypatch.setattr(limit, "maximum", 1)

    async def exercise(path):
        async with global_limit() as http:
            press = it(KEEPER, TABLE)
            fetch = Mock(side_effect=http.get_user)
            press.guild = SimpleNamespace(get_member=lambda uid: None if uid == ALICE else press.user,
                                          fetch_member=fetch)
            choices = await adjust.investigator_choices(path, press, "Erin")
            assert any(f"<@{ALICE}>" in choice.name for choice in choices)
            full = await adjust.investigator_choices(path, press, "Erin")
            assert [(c.name, c.value) for c in full] == [(c.name, c.value) for c in choices]
            row = next(c for c in full if f"<@{ALICE}>" in c.name)
            assert await adjust.investigator_value(path, press, None, row.name) == row.value
            fetch.assert_called_once()

        async with global_limit() as http:
            press = it(KEEPER, TABLE)
            fetch = Mock(side_effect=http.get_user)
            thread = AsyncMock()
            press.channel = SimpleNamespace(guild=SimpleNamespace(fetch_member=fetch),
                type=discord.ChannelType.private_thread, fetch_member=thread,
                permissions_for=lambda _: SimpleNamespace(view_channel=True, manage_threads=False))
            first = await notifications.prepare(press, [ALICE])
            assert first.pending == [ALICE]
            second = await notifications.prepare(press, [BOB])
            assert second.part(f"<@{BOB}>").to_dict() == {"users": [BOB], "parse": []}
            fetch.assert_called_once()
        thread.assert_not_awaited()
        assert first.pending == [ALICE]

        # Attachments normally use the CDN. Send this invented read through the REST gate.
        async with global_limit() as http:
            async def read():
                await http.get_user(ALICE)
                return b"late"

            file = SimpleNamespace(size=5, read=AsyncMock(side_effect=read))
            pdf = SimpleNamespace(maximum=10, slots=forms.Slots(), key=lambda _: "action_busy",
                                  installed=lambda kind: None, read=Mock())
            answer = AsyncMock()
            monkeypatch.setattr(form_commands.replies, "private", answer)
            assert await form_commands.upload(it(ALICE), pdf, "sheet", file) is None
            with pytest.raises(InvalidState, match="Try again"):
                await form_commands.upload(it(ALICE), pdf, "sheet", file)
            assert await form_commands.upload(it(BOB), pdf, "sheet", file) is None
            assert "Try again" in answer.await_args.args[1]
            file.read.assert_awaited_once()
        assert not pdf.slots.active and answer.await_count == 2
        pdf.read.assert_not_called()

        release = asyncio.Event()

        async def fail():
            await release.wait()
            raise OSError("private detail")

        file.read = fail
        with pytest.raises(transfers.DownloadError, match="fetch"):
            await transfers.download(it(ALICE), file)
        release.set()
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert caplog.text.count("Late Discord read failed (OSError)") == 1
        assert "private detail" not in caplog.text

    with prepared_db(_campaigns, in_memory=True) as (path, ids):
        with get_conn(path) as db:
            InvestigatorService(db).update_bio(ALICE, ids[0], name="Erin")
        asyncio.run(exercise(path))


def test_private_thread_checks_start_together_and_report_missing_members():
    ids = list(range(101, 151))
    denied = {148, 150}

    async def exercise():
        def lookup(excluded):
            started = set()
            together = asyncio.Event()

            async def fetch(uid):
                started.add(uid)
                if len(started) == len(ids):
                    together.set()
                await together.wait()
                if uid in excluded:
                    raise discord.NotFound(SimpleNamespace(status=404, reason="Missing"), {"code": 10007})
                return uid

            return fetch

        press = it(KEEPER, TABLE)
        press.channel = SimpleNamespace(guild=SimpleNamespace(fetch_member=lookup(set())),
            type=discord.ChannelType.private_thread, fetch_member=lookup(denied),
            permissions_for=lambda _: SimpleNamespace(view_channel=True, manage_threads=False))
        await replies.send_parts(press.response.send_message, None, "Question", None, notify=ids, ping_it=press)
        (_, _, options), = press.response.calls
        assert options["allowed_mentions"].to_dict()["users"] == [uid for uid in ids if uid not in denied]
        assert notifications.warning(press, "en").endswith("<@148> <@150>")

    asyncio.run(exercise())


def test_download_finishing_as_the_timeout_fires_never_reaches_the_parser(monkeypatch):
    async def exercise():
        loop = asyncio.get_running_loop()
        clock = loop.time

        async def read():
            # The read and its timer are both ready when the stalled loop resumes.
            monkeypatch.setattr(loop, "time", lambda: clock() + 15.2)
            return b"late"

        parse = Mock()
        with pytest.raises(transfers.DownloadError, match="fetch"):
            await transfers.attachment(it(ALICE), SimpleNamespace(read=read), parse)
        parse.assert_not_called()

    asyncio.run(exercise())
