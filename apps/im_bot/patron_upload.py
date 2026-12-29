"""Private patron imports. Keep the selected scope, revision and choices on this preview only."""
import asyncio
from engine import launch

import discord

from apps.im_bot.patron_delivery import _lock, _publish, guarded
from apps.im_bot.patrons import deliver_save, show
from engine.discord import pick_controls, replies, sheets
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.text.i18n import render
from engine.text.post_text import escape_markdown, split_groups, split_message
from imbot import patron_import, patron_pdf
from imbot.patrons import label, require

_uploads = set()


def _review_record(it, at):
    with get_conn(it.client.db_path) as tx:
        return patron_import.current(tx, at.channel, at.actor, at.campaign, at.revision)


async def upload(it, at, sheet):
    await it.response.defer(ephemeral=True, thinking=True)
    # All admission and release runs on the bot loop. Do not queue attachments.
    require(at.campaign not in _uploads and len(_uploads) < 2, "pdf_busy")
    _uploads.add(at.campaign)
    try:
        await launch.blocking(patron_pdf.installed)
        require(sheet.size <= patron_pdf.MAX_BYTES, "pdf_size")
        with get_conn(it.client.db_path) as tx:
            doc = patron_import.current(tx, at.channel, at.actor, at.campaign)
        try:
            async with asyncio.timeout(15):
                data = await sheet.read()
        except (discord.HTTPException, OSError):
            require(False, "pdf_fetch")
        fields = await launch.blocking(patron_pdf.read, data)
    finally:
        _uploads.remove(at.campaign)
    await _preview(it, at=at._replace(revision=doc.revision), fields=fields, answers={})


@guarded
async def _preview(it, *, at, fields, answers, public_only=None):
    at = at.bind(it)
    old = _review_record(it, at)
    party = patron_import.party_copy(old, fields)
    if public_only is None:
        public_only = bool(party)
    view = sheets.Controls(it)
    parts = None
    try:
        proposed = patron_import.propose(old, fields, answers, at.actor, public_only=public_only)
    except patron_import.Pick as pick:
        key, index = pick.position
        if pick.grant:
            text = render("patron_pdf_old_grant", value=escape_markdown(pick.typed))
        else:
            field = patron_pdf.GRID[index][0] if key == "row" else patron_pdf.FIELDS[key]
            text = render("patron_pdf_unknown", field=field, value=escape_markdown(pick.typed))
        choices = [(str(n), name, "") for n, name in enumerate(pick.names)]
        if pick.free:
            choices.insert(0, ("keep", label("pdf_keep"), ""))
        choices.append(("drop", label("pdf_drop_row" if key == "row" else "pdf_drop"), ""))
        option = pick.with_traceback(None)
        pick_controls.page_menu(
            view, choices, label("pdf_pick"),
            lambda press, value: _pick(press, value, at=at, fields=fields, answers=answers, pick=option,
                                       public_only=public_only),
            row=0, spot=at, move=lambda press, there: _preview(press, at=there, fields=fields, answers=answers,
                                                                public_only=public_only),
            labels=(label("previous"), label("forward")), position=lambda i, n: f" · {i}/{n}")
    except CharacterError as exc:
        if not old.revision:
            raise
        # Even a file with invalid GM entries can supply an unrelated public correction.
        text = replies.error_text(exc, replies.language(it.client.db_path, it), it.client.db_path)
    else:
        text = patron_import.preview(old, proposed, public_only=public_only, party=party)
        # Keep each label with its value and repeat the scope beside Confirm on long reviews.
        groups = []
        for line in text.split("\n"):
            if line.startswith("│ "):
                groups[-1].append(line)
            else:
                groups.append([line])
        parts = split_groups([], groups, limit=1850)
        if len(parts) > 1:
            parts[-1] = groups[0][0] + "\n" + parts[-1]

        async def confirm_upload(press):
            await _import(press, at=at, fields=fields, answers=answers, public_only=public_only)

        view.add(label("confirm"), confirm_upload, style=discord.ButtonStyle.success)
    if old.revision:
        async def switch(press):
            await _preview(press, at=at._replace(page=0), fields=fields, answers=answers,
                           public_only=not public_only)

        view.add(label("pdf_all" if public_only else "pdf_public"), switch, row=1)
    for item in view.children:
        item.custom_id = "patron:upload:" + item.custom_id
    parts = parts or split_message(text)
    for part in parts[:-1]:
        _review_record(it, at)
        if await replies.private(it, part, allowed_mentions=discord.AllowedMentions.none()) is None:
            return
    _review_record(it, at)
    await replies.private(it, parts[-1], view, allowed_mentions=discord.AllowedMentions.none())


@guarded
async def _pick(it, value, *, at, fields, answers, pick, public_only):
    if value == "keep" and pick.free:
        chosen = pick.typed
    elif value == "drop":
        chosen = ""
    else:
        require(value.isdecimal() and int(value) < len(pick.names))
        chosen = pick.names[int(value)]
    await _preview(it, at=at._replace(page=0), fields=fields, answers={**answers, pick.position: chosen},
                   public_only=public_only)


@guarded
async def _import(it, *, at, fields, answers, public_only):
    at = at.bind(it)
    async with _lock(it, at) as after:
        before = _review_record(it, at)
        with get_conn(it.client.db_path) as tx:
            phase = patron_import.confirm(tx, at.channel, at.actor, at.campaign, at.revision, fields, answers,
                                          public_only=public_only)
        if not phase:
            return await replies.private(it, label("pdf_same"))
        if phase == "finished":
            return await deliver_save(it, at, after, before.public.get("post"), text=label("pdf_done"),
                                      report=not public_only and any(s.following for s in before.known.scores))
        try:
            await show(it, at, text=label("pdf_done"))
        finally:
            if not at.revision or phase != "private":
                await _publish(it, at, after, new=not at.revision)
