"""Private file delivery for games with installed form sets and their own transfer messages."""
from functools import partial

from engine import launch
from engine.discord import campaign_commands, forms, replies, sheet_command, sheets
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.table import audience, contracts
from engine.table.changes import valid_name
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_typed as escape


def viewer(tx, it, number, campaign, *, select, missing):
    """Check the reader again whenever a private character copy is loaded."""
    if campaign is None:
        access = audience.sheet_access(tx, it.user.id, number)
        if not access:
            raise InvalidState(Msg(select))
    else:
        access = campaign_commands.gm_sheet_access(tx, it.user.id, number, campaign, missing=missing)
    return contracts.Viewing(str(it.user.id), number, "en", it.channel_id, access=access.mode, campaign=campaign)


async def send(it, pdf, kind, load, report, *, deferred=False, heading="ready"):
    try:
        with get_conn(it.client.db_path) as tx:
            name, fields, notes = load(tx)
        if not deferred:
            await it.response.defer(ephemeral=True, thinking=True)
        notified = False

        async def waiting():
            nonlocal notified
            if not notified:
                notified = True
                await replies.private(it, render(pdf.key("waiting")))

        def install(started):
            started()
            return pdf.installed(kind)

        blank = await forms.queued(install, waiting)
        data, check = await forms.queued(lambda started: pdf.fill(kind, blank, fields, started=started), waiting)
        with get_conn(it.client.db_path) as tx:
            if load(tx) != (name, fields, notes):
                raise InvalidState(Msg(pdf.key("changed")))
    except launch.WorkerBusy:
        return await replies.private(it, render(pdf.key("busy")))
    except CharacterError as exc:
        return await replies.reply_error(it, exc, it.client.db_path)
    safe = forms.filename_stem(name, kind)
    lines = [render(pdf.key(heading), name=escape(name))]
    if check:
        lines.append(render(pdf.key("fit"), boxes=", ".join(escape(pdf.box(kind, field)) for field in check)))
    if notes:
        lines.append(report(notes))
    await forms.private_file(it, data, f"{safe}_{kind}.pdf", lines, lambda: render(pdf.key("spill")))


async def upload(it, pdf, kind, file, *, scope=None, deferred=False):
    if file.size > pdf.maximum:
        raise InvalidState(Msg(pdf.key("size")))
    try:
        with pdf.slots.download(scope or str(it.user.id), pdf.key("busy")):
            if not deferred:
                await it.response.defer(ephemeral=True, thinking=True)
            await launch.blocking(pdf.installed, kind)
            return await forms.attachment(it, file, partial(pdf.read, kind), deferred=True)
    except forms.DownloadError as exc:
        await replies.private(it, render(pdf.key("size" if str(exc) == "size" else "fetch")))
        return None


async def export_owned(it, pdf, sheet, export):
    number = sheet_command.selected_sheet(it, sheet)
    if number is None:
        return await replies.private(it, render(pdf.key("select")))
    return await export(it, number)


async def import_draft(it, pdf, file, variant, read_name, name_error, *, deferred=False):
    try:
        raw = await upload(it, pdf, "character", file, deferred=deferred)
        if raw is None:
            return
        name = read_name(raw)
        if not valid_name(name):
            raise InvalidState(name_error())
        return await sheets.start(it, name, variant, limit=launch.current().live_sheet_limit,
                                  data=dict(pdf=raw), attach_report=True)
    except CharacterError as exc:
        return await replies.reply_error(it, exc, it.client.db_path)
