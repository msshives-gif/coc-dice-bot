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
from tests import early
from tests.form_fixture import filled_form, form, prepared_forms


BOXES = dict(Title="text", Ready="check", Waiting="check", Group="group", Example="omit_text")
NORTH = dict(Title="North", Ready=True, Waiting=False)


def _boxes():
    blank = form(BOXES, {"Example": "discard"})
    return forms.run("blank", blank, BOXES), filled_form(blank, BOXES, NORTH)


boxes = prepared_forms(_boxes)


@early.ahead(boxes)
def test_editable_boxes_and_exclusions():
    reader = pytest.importorskip("pypdf").PdfReader
    empty, (pdf, _, imported) = boxes().result()
    assert empty == dict(Title="", Ready=False, Waiting=False)
    data = bytes.fromhex(pdf)
    widgets = reader(BytesIO(data)).pages[0]["/Annots"]
    assert widgets[1].get_object()["/AS"] == "/Marked"
    assert widgets[2].get_object()["/AS"] == "/Off"
    assert not widgets[-1].get_object().get("/V")
    assert imported == NORTH
    with pytest.raises(forms.Failure, match="nonblank"):
        forms.run("blank", data, BOXES)


def test_flat_form_with_older_worker_header():
    pytest.importorskip("pypdf")
    from dataclasses import asdict
    from engine.forms import worker

    header = asdict(forms.Limits())
    del header["nested"]
    kinds = {"Meadow": "text"}
    data = form(kinds)
    assert worker._fields(data, kinds, header, blank=True) == {"Meadow": ""}
    _, filled = worker._fill(data, kinds, {"Meadow": "sunny"}, header)
    assert worker._fields(filled, kinds, header) == {"Meadow": "sunny"}


def _radio_options():
    kinds = dict(Band="radio", Title="text", Waiting="check", Extra="group", Label="text_group")
    presets = dict(Band="/Pick2", Title="Sample ", Waiting=True)
    limits = forms.Limits(report_groups=True, presets=tuple(presets.items()),
                          radios=(("Band", tuple(f"/Pick{i}" for i in range(4))),))
    return kinds, presets, limits


def _choices():
    kinds, presets, limits = _radio_options()
    blank = form(kinds, dict(presets, Extra=True, Label="Sample"), radios={"Band": 4})
    checked = forms.run("blank", blank, kinds, limits=limits)
    sample = forms.run("read", blank, kinds, limits=limits)
    filled = {key: filled_form(blank, kinds, dict(Band=key, Title="", Waiting=False), limits=limits)
              for key in ("/Pick0", "")}
    return blank.hex(), checked, sample, filled


choices = prepared_forms(_choices)


@early.ahead(choices)
def test_declared_samples_and_exclusive_choices():
    pdf = pytest.importorskip("pypdf")
    from engine.forms import worker

    kinds, presets, limits = _radio_options()
    original, checked, sample, filled = choices().result()
    blank = bytes.fromhex(original)
    assert checked == presets
    assert sample == dict(presets, Extra=True, Label=True)
    for selection in ("/Pick0", ""):
        data, _, imported = filled[selection]
        data = bytes.fromhex(data)
        root = pdf.PdfReader(BytesIO(data)).root_object["/AcroForm"]["/Fields"][0].get_object()
        assert "/DV" not in root and root["/V"] == (selection or "/Off")
        assert [c.get_object()["/AS"] for c in root["/Kids"]] == [selection or "/Off"] + ["/Off"] * 3
        assert imported == dict(Band=selection, Title="", Waiting=False)

    from dataclasses import asdict
    for change in (dict(Band="/Pick1"), dict(Title="Sample"), dict(Waiting=False)):
        with pytest.raises(worker.Refused, match="nonblank"):
            worker._fields(form(kinds, presets | change, radios={"Band": 4}), kinds, asdict(limits), blank=True)
    writer = pdf.PdfWriter(clone_from=BytesIO(blank))
    kids = writer.root_object["/AcroForm"]["/Fields"][0].get_object()["/Kids"]
    for key, value in (("/AS", pdf.generic.NameObject("/Pick0")), ("/Ff", pdf.generic.NumberObject(0))):
        kids[0].get_object()[pdf.generic.NameObject("/AS")] = pdf.generic.NameObject("/Off")
        kids[0].get_object()[pdf.generic.NameObject(key)] = value
        buffer = BytesIO()
        writer.write(buffer)
        with pytest.raises(worker.Refused, match="Band") as fault:
            worker._fields(buffer.getvalue(), kinds, asdict(limits))
        assert fault.value.args[0] == ("value" if key == "/AS" else "wrong")

    # A reprint of an unselected button differs from a selection outside the map.
    for state, reason in ((b"/Pick1", "wrong"), (b"/Pick2", "value")):
        altered = blank.replace(state, b"/Other")
        with pytest.raises(worker.Refused) as fault:
            worker._fields(altered, kinds, asdict(limits))
        assert fault.value.args == (reason, "Band")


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


NESTED = dict.fromkeys(("top", "orchard.top", "orchard.west", "lake.top"), "text")
PLACES = dict(zip(NESTED, ("sun", "soil", "q" * 100, "")))


def _terminals():
    sample = form(NESTED, {"lake.top": "mint"}, nested=True, pages=2)
    limits = forms.Limits(nested=True, presets=(("lake.top", "mint"),))
    centres = forms.run("positions", sample, NESTED, limits=limits)
    return sample.hex(), centres, filled_form(sample, NESTED, PLACES, limits=limits)


terminals = prepared_forms(_terminals)


@early.ahead(terminals)
def test_qualified_terminals_require_opt_in():
    reader = pytest.importorskip("pypdf").PdfReader
    sample, centres, (pdf, fit, imported) = terminals().result()
    with pytest.raises(forms.Failure):
        forms.run("blank", bytes.fromhex(sample), NESTED)
    assert centres["orchard.top"][0] == 1 and centres["lake.top"][0] == 2
    assert fit == ["orchard.west"]
    fields = reader(BytesIO(bytes.fromhex(pdf))).get_fields()
    assert "/V" not in fields["orchard"] and len(fields["orchard"]["/Kids"]) == 2
    assert {k: fields[k]["/V"] for k in NESTED} == PLACES
    assert imported == PLACES
