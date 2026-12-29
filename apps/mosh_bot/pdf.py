"""One-shot private commands. Ship previews use the ordinary stored sheet question."""
from functools import partial

import discord
from discord import app_commands
from discord.ext.commands import GroupCog

from engine import launch
from engine.discord import announcer, campaign_commands, forms, replies, sheet_command, sheets
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.table import audience, contracts
from engine.table.changes import valid_name
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_typed as escape

from moshbot import character_pdf, manifest, sheet_forms as pdf, ships
from moshbot.content import content
from moshbot.pdf_values import parse, report


def character(tx, it, n, campaign):
    if campaign is not None:
        access = campaign_commands.gm_sheet_access(tx, it.user.id, n, campaign, missing="cast_target")
    elif not (access := audience.sheet_access(tx, it.user.id, n)):
        row = ships.card(tx, n)
        if row and ships.authority(tx, row, it.user.id):
            raise InvalidState(Msg("pdf_ship_number"))
        raise InvalidState(Msg("pdf_select"))
    variant, = tx.execute("SELECT variant FROM characters WHERE character_id=?", (n,)).fetchone()
    if variant != "mosh":
        raise InvalidState(Msg("pdf_ship_number" if variant == "ship" else "pdf_card"))
    viewer = contracts.Viewing(str(it.user.id), n, "en", it.channel_id, access=access.mode, campaign=campaign)
    return character_pdf.values(tx, n, viewer)


async def send(it, kind, load):
    try:
        with get_conn(it.client.db_path) as tx:
            name, fields, notes = load(tx)
        await it.response.defer(ephemeral=True, thinking=True)
        notified = False

        async def waiting():
            nonlocal notified
            if not notified:
                notified = True
                await replies.private(it, render("pdf_waiting"))

        def install(started):
            started()
            return pdf.installed(kind)

        blank = await forms.queued(install, waiting)
        data, check = await forms.queued(lambda started: pdf.fill(kind, blank, fields, started=started), waiting)
        with get_conn(it.client.db_path) as tx:
            if load(tx) != (name, fields, notes):
                raise InvalidState(Msg("pdf_changed"))
    except launch.WorkerBusy:
        return await replies.private(it, render("pdf_busy"))
    except CharacterError as exc:
        return await replies.reply_error(it, exc, it.client.db_path)
    safe = forms.filename_stem(name, kind)
    lines = [render("pdf_ready", name=escape(name))]
    if check:
        lines.append(render("pdf_fit", boxes=", ".join(map(escape, check))))
    if notes:
        lines.append(report(notes))
    await forms.private_file(it, data, f"{safe}_{kind}.pdf", lines, lambda: render("pdf_spill"))


async def warden(cog, it, n, campaign):
    try:
        cid = cog.resolve(it, campaign).id
    except CharacterError as exc:
        return await replies.reply_error(it, exc, it.client.db_path)
    return await send(it, "character", lambda tx: character(tx, it, n, cid))


async def ship(it, n, campaign, listing):
    def load(tx):
        row = next((r for r in listing(tx, it, campaign) if r["character_id"] == n), None)
        if not row:
            raise InvalidState(ships.unavailable(tx, it.channel_id, it.user.id, ships.card(tx, n), campaign=campaign))
        return manifest.values(tx, row, it.user.id)
    return await send(it, "ship", load)


def _target(it, n):
    with get_conn(it.client.db_path) as tx:
        cid = ships.membership(tx, it.channel_id, it.user.id)
        if not content().ships:
            raise InvalidState(Msg("ship_off"))
        if not cid or not audience.is_gm(tx, cid, it.user.id):
            raise InvalidState(Msg("pdf_warden"))
        if n is None:
            return cid, None
        row = ships.card(tx, n)
        if not row or row["campaign_id"] != cid:
            raise InvalidState(Msg("ship_place"))
        if row["status"] == "retired":
            raise InvalidState(Msg("ship_inactive", state=ships.state(row)))
        return cid, row["revision"]


async def upload(it, file, kind, n=None):
    try:
        cid, revision = _target(it, n) if kind == "ship" else (None, None)
        if file.size > pdf.MAX_BYTES:
            raise InvalidState(Msg("pdf_size"))
        with pdf.slots.download(cid or str(it.user.id), "pdf_busy"):
            await it.response.defer(ephemeral=True, thinking=True)
            await launch.blocking(pdf.installed, kind)
            raw = await forms.attachment(it, file, partial(pdf.read, kind), deferred=True)
        if kind == "ship":
            data = dict(pdf=raw, campaign=cid, revision=revision, move="import")
            return await sheets.change(it, contracts.Change("manifest", n, (), "", data),
                                       command=True, campaign=cid if n else None, attach_report=True)
        name = parse(kind, raw).values.get("name")
        if not valid_name(name):
            raise InvalidState(Msg("sheet_bad_name"))
        return await sheets.start(it, name, "mosh", limit=100, data=dict(pdf=raw), attach_report=True)
    except forms.DownloadError as exc:
        return await replies.private(it, render("pdf_size" if str(exc) == "size" else "pdf_fetch"))
    except CharacterError as exc:
        return await replies.reply_error(it, exc, it.client.db_path)


class Pdf(GroupCog, group_name="pdf", group_description="Private copies of official character sheets."):
    def __init__(self, bot, db_path):
        self.path = db_path

    @announcer.command(name="export", description="Get your own character as a filled PDF, including drafts.")
    async def export(self, interaction, sheet: app_commands.Range[int, 1] = None):
        n = sheet_command.selected_sheet(interaction, sheet)
        if n is None:
            return await replies.private(interaction, render("pdf_select"))
        return await send(interaction, "character", lambda tx: character(tx, interaction, n, None))

    @export.autocomplete("sheet")
    async def choices(self, interaction, current: str):
        return await sheet_command.owned_choices(interaction, current)

    @announcer.command(name="import", description="Attach a filled basic character PDF to make a new draft.")
    async def load(self, interaction, file: discord.Attachment):
        return await upload(interaction, file, "character")
