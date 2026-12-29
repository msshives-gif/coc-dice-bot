"""Check both the written widget and the independent import of an invented form."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from io import BytesIO
from threading import Event
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from engine import forms
from tests.form_fixture import form


def test_editable_boxes_and_exclusions():
    reader = pytest.importorskip("pypdf").PdfReader
    kinds = dict(Title="text", Ready="check", Waiting="check", Group="group", Example="omit_text")
    blank = form(kinds, {"Example": "discard"})
    assert forms.run("blank", blank, kinds) == dict(Title="", Ready=False, Waiting=False)
    values = dict(Title="North", Ready=True, Waiting=False)
    data, _ = forms.run("fill", blank, kinds, values)
    widgets = reader(BytesIO(data)).pages[0]["/Annots"]
    assert widgets[1].get_object()["/AS"] == "/Marked"
    assert widgets[2].get_object()["/AS"] == "/Off"
    assert not widgets[-1].get_object().get("/V")
    assert forms.run("read", data, kinds) == values
    with pytest.raises(forms.Failure, match="nonblank"):
        forms.run("blank", data, kinds)


def test_widget_faults_precede_bad_values():
    pytest.importorskip("pypdf")
    from imbot import patron_form
    from tests.im_patron_form import NAMES, form as patron
    mixed = patron({NAMES[0]: "a" * 2049}, names=NAMES[:-1])
    with pytest.raises(patron_form.Failure) as exc:
        patron_form.run("read", mixed)
    assert (exc.value.reason, exc.value.field) == ("wrong", NAMES[-1])
    with pytest.raises(patron_form.Failure, match="unexpected fields or widgets"):
        patron_form.run("blank", patron({NAMES[0]: "sample"}, names=(*NAMES, "Extra")))


def test_linked_investigator_blank_propagates(monkeypatch, tmp_path):
    from apps.discord_bot.sheet import sheet_pdf_command as command
    from engine import config, launch

    original = tmp_path / "source"
    original.write_bytes(b"invented")
    (tmp_path / command.sp.SHEET_FILES["standard"]).hardlink_to(original)
    monkeypatch.setattr(launch, "_universal", True)
    monkeypatch.setattr(command, "sp", SimpleNamespace(
        BLANKS=command.sp.BLANKS, blank_path=command.sp.blank_path, libraries_missing=lambda: []))
    with pytest.raises(config.ConfigurationError):
        command.not_ready("standard", "en", tmp_path)


def test_private_defer_before_worker_queue(monkeypatch, tmp_path):
    from apps.discord_bot.sheet import sheet_pdf_command as command
    from engine import launch

    # Both export commands share send_pdf. Keep every worker occupied until the first loop turn ends.
    async def exercise(pool):
        release = Event()
        monkeypatch.setattr(launch, "_workers", {launch.current().key: pool})
        monkeypatch.setattr(launch, "_universal", True)
        monkeypatch.setattr(command, "get_conn", lambda path: nullcontext())
        monkeypatch.setattr(command, "not_ready", lambda *args: None)
        monkeypatch.setattr(command, "sp", SimpleNamespace(
            sheet_values=lambda *args: SimpleNamespace(kind="standard"),
            sheets_dir=lambda: tmp_path, blank_path=command.sp.blank_path,
            CJK_FONT_FILE="font", fill=lambda *args: SimpleNamespace(data=b"file")))
        monkeypatch.setattr(command, "notes", lambda *args: [])
        answer = AsyncMock()
        monkeypatch.setattr(command, "private_file", answer)
        people = [SimpleNamespace(response=AsyncMock()) for _ in range(2)]
        for _ in range(launch.WORKERS_PER_GAME):
            pool.submit(release.wait)
        tasks = [asyncio.create_task(command.send_pdf(it, "offline", "en",
                                                       lambda tx: (SimpleNamespace(name="Ada"), ()),
                                                       keeper=bool(i)))
                 for i, it in enumerate(people)]
        try:
            await asyncio.sleep(0)
            for it in people:
                it.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
            answer.assert_not_awaited()
        finally:
            release.set()
            await asyncio.gather(*tasks)
        assert answer.await_count == 2

    with ThreadPoolExecutor(launch.WORKERS_PER_GAME) as pool:
        asyncio.run(exercise(pool))


def test_waiting_notice_releases_queued_export():
    from engine.discord.forms import queued

    async def exercise():
        slots = forms.Slots()
        slots.exports.acquire()
        slots.exports.acquire()
        calls = []

        async def notify():
            calls.append("waiting")
            slots.exports.release()

        def fill(started):
            with slots.job("fill"):
                started()
                calls.append("fill")

        await queued(fill, notify)
        await queued(fill, notify)
        assert calls == ["waiting", "fill", "fill"]

    asyncio.run(exercise())


def test_investigator_transfer_has_separate_failure_boundary(monkeypatch):
    import discord
    from apps.discord_bot.sheet import sheet_import_command as importer

    async def exercise():
        answer = AsyncMock()
        monkeypatch.setattr(importer.replies, "private", answer)
        ctx = SimpleNamespace(ctx=lambda it: SimpleNamespace(lang="en"))
        sheet = SimpleNamespace(size=12, read=AsyncMock())
        for error in (OSError(), TimeoutError()):
            sheet.read.side_effect = error
            with pytest.raises(type(error)):
                await importer.import_command(ctx, AsyncMock(), sheet)
        answer.assert_not_awaited()
        sheet.read.side_effect = discord.HTTPException(SimpleNamespace(status=400, reason="bad"), "bad")
        await importer.import_command(ctx, AsyncMock(), sheet)
        assert answer.await_args.args[1] == importer.render("b16i_download_failed", "en")

        # The original transfer has no asyncio timeout context. Only parsing uses wait_for.
        sheet.read.side_effect = None
        sheet.read.return_value = b"plain"
        monkeypatch.setattr(asyncio, "timeout", Mock(side_effect=AssertionError("download timer")), raising=False)
        await importer.import_command(ctx, AsyncMock(), sheet)
        assert importer.render("b16i_not_pdf", "en") in answer.await_args.args[1]

    asyncio.run(exercise())


def test_timed_download_without_timeout_context(monkeypatch):
    from engine.discord import forms as transfers, form_commands

    async def exercise():
        monkeypatch.delattr(asyncio, "timeout", raising=False)
        it = SimpleNamespace(user=SimpleNamespace(id=83), response=AsyncMock())
        file = SimpleNamespace(size=5, read=AsyncMock(return_value=b"hello"))
        assert await transfers.download(it, file) == b"hello"
        file.read.assert_awaited_once()
        it.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)

        async def blocked():
            await asyncio.Event().wait()

        file.read = blocked
        with pytest.raises(transfers.DownloadError, match="fetch"):
            await transfers.download(it, file, seconds=0.01)

        pdf = SimpleNamespace(maximum=10, slots=forms.Slots(), key=lambda key: "jr_denied",
                              installed=lambda kind: None, read=Mock())
        file.read = AsyncMock(side_effect=OSError())

        async def reply(it, message):
            assert not pdf.slots.active

        answer = AsyncMock(side_effect=reply)
        monkeypatch.setattr(form_commands.replies, "private", answer)
        assert await form_commands.upload(it, pdf, "record", file) is None
        answer.assert_awaited_once()
        pdf.read.assert_not_called()

    asyncio.run(exercise())
