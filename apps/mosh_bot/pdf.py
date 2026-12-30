"""One-shot private commands. Ship previews use the ordinary stored sheet question."""

import discord
from discord import app_commands
from discord.ext.commands import GroupCog

from engine.discord import announcer, campaign_commands, form_commands, replies, sheet_command, sheets
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.table import audience, contracts
from engine.text.i18n import Msg

from moshbot import character_pdf, enemies, manifest, sheet_forms as pdf, ships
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


async def send(it, kind, load, *, heading="ready"):
    return await form_commands.send(it, pdf.FORMS, kind, load, report, heading=heading)


async def warden(cog, it, n, campaign):
    try:
        cid = cog.resolve(it, campaign).id
    except CharacterError as exc:
        return await replies.reply_error(it, exc, it.client.db_path)
    return await send(it, "character", lambda tx: character(tx, it, n, cid))


async def ship(it, n, campaign, listing):
    def load(tx):
        if (enemy := enemies.card(tx, n)) and enemies.authority(tx, enemy["campaign_id"], it.user.id):
            raise InvalidState(Msg("enemy_only"))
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
        if (enemy := enemies.card(tx, n)) and enemy["campaign_id"] == cid:
            raise InvalidState(Msg("enemy_only"))
        row = ships.card(tx, n)
        if not row or row["campaign_id"] != cid:
            raise InvalidState(Msg("ship_place"))
        if row["status"] == "retired":
            raise InvalidState(Msg("ship_inactive", state=ships.state(row)))
        return cid, row["revision"]


async def upload(it, file, kind, n=None):
    if kind == "character":
        return await form_commands.import_draft(
            it, pdf.FORMS, file, "mosh", lambda raw: parse(kind, raw).values.get("name"),
            lambda: Msg("pdf_name", box=Msg("field_name")))
    try:
        cid, revision = _target(it, n)
        raw = await form_commands.upload(it, pdf.FORMS, kind, file, scope=cid)
        if raw is None:
            return
        data = dict(pdf=raw, campaign=cid, revision=revision, move="import")
        return await sheets.change(it, contracts.Change("manifest", n, (), "", data),
                                   command=True, campaign=cid if n else None, attach_report=True)
    except CharacterError as exc:
        return await replies.reply_error(it, exc, it.client.db_path)


class Pdf(GroupCog, group_name="pdf", group_description="Private copies of official character sheets."):
    def __init__(self, bot, db_path):
        self.path = db_path

    @announcer.command(name="export", description="Get your own character as a filled PDF, including drafts.")
    async def export(self, interaction, sheet: app_commands.Range[int, 1] = None):
        return await form_commands.export_owned(
            interaction, pdf.FORMS, sheet,
            lambda it, n: send(it, "character", lambda tx: character(tx, it, n, None), heading="owner"))

    @export.autocomplete("sheet")
    async def choices(self, interaction, current: str):
        return await sheet_command.owned_choices(interaction, current)

    @announcer.command(name="import", description="Attach a filled basic character PDF to make a new draft.")
    async def load(self, interaction, file: discord.Attachment):
        return await upload(interaction, file, "character")
