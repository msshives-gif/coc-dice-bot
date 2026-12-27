"""Campaign-locked delivery of patron boards and signed disclosure notices."""
from contextlib import AsyncExitStack, asynccontextmanager
from functools import wraps

import discord

from engine.discord import announcer, channels, delivery, replies, sheets
from engine.errors import CharacterError
from engine.storage.channel_links import in_channel
from engine.storage.connection import get_conn
from engine.table import audience
from engine.text.i18n import render
from imbot import patron_reveals, patrons
from imbot.patrons import label, require


def guarded(callback):
    @wraps(callback)
    async def call(it, *args, **kwargs):
        try:
            return await callback(it, *args, **kwargs)
        except CharacterError as exc:
            return await replies.reply_error(it, exc, it.client.db_path)
    return call


def _board_room(it, channel, room=None):
    channel = int(channel)
    if room is None:
        room = it.channel if channel == it.channel_id else it.client.get_channel(channel)
    if not hasattr(room, "get_partial_message"):
        room = it.client.get_partial_messageable(channel)
    require(room.id == channel, "moved")
    return room


def _old_post(it, address, room=None):
    return _board_room(it, address[0], room).get_partial_message(int(address[1]))


async def _retire(it, address):
    if address:
        try:
            await _old_post(it, address).edit(content=label("retired"), embed=None, view=None)
        except (discord.HTTPException, OSError, LookupError):
            pass  # A deleted or uneditable post is also retired by the address/phase check.


@asynccontextmanager
async def _lock(it, at):
    lock = delivery.edit_lock(it.client.db_path, f"patron:{at.campaign}", None)
    if delivery.busy(lock) and not it.response.is_done():
        command = getattr(it, "type", None) is discord.InteractionType.application_command
        await it.response.defer(ephemeral=command)
    async with AsyncExitStack() as after, lock:
        yield after


async def _send(it, channel, room, check, line, *, board=False, **options):
    """A different channel must never fall back to the interaction's webhook."""
    if room:
        check()
        return await _board_room(it, channel, room).send(line, **options)
    return await announcer.announce(it, channel, line, check=check, fallback_on_forbidden=board, **options)


async def _publish(it, at, after, *, new=False, prompt=None, saved=None, retry=False, room=None):
    """Under the campaign lock, draw the signed line and card from one committed revision."""
    from apps.im_bot.patrons import _board  # the board binds the editor callbacks
    path = it.client.db_path

    def projection(tx):
        if saved:
            return patrons.committed(tx, at.channel, at.campaign, *saved)
        return patrons.read(tx, at.channel, at.actor, at.campaign, gm=at.gm)

    with get_conn(path) as tx:
        doc = projection(tx)
        address = doc.public.get("post")
        if address and not new:
            require(address[0] == at.channel, "moved")
        line = patrons.notice(tx, doc)
        if new and doc.finished and at.revision == 0 and not saved:
            line = render("patron_repost", campaign=doc.campaign)
        elif not doc.finished and (len(line) > 180 or "\n" in line):
            line = line.splitlines()[0][:179] + "…"
        options = {"allowed_mentions": discord.AllowedMentions.none()}
        if doc.phase != "private":
            party = doc if saved else patrons.read(tx, at.channel, at.actor, at.campaign)
            history = (patrons.history(tx, at.channel, at.actor, at.campaign) if at.key == "history" else ())
            card, view = _board(party, at.channel, at.key, at.page, prompt, history)
            options.update(embed=card, view=view)

    def check():
        with get_conn(path) as tx:
            require(projection(tx).revision == doc.revision, "stale")

    try:
        if not it.response.is_done():
            await it.response.defer()
        if address and not new:
            try:
                check()
                await _old_post(it, address, room).edit(content=line, **options)
                delivery.shown(it)
                return True
            except (discord.Forbidden, discord.NotFound, LookupError):
                pass
        sent = await _send(it, at.channel, room, check, line, board=True, **options)
        if sent is None:
            raise OSError
        delivery.shown(it)
        if doc.phase != "private":
            with get_conn(path) as conn:
                patrons.bind_post(conn, at.channel, at.actor, at.campaign, doc.revision, sent.id,
                                  saved=bool(saved), address=address)
        after.push_async_callback(_retire, it, address)
        return True
    except (discord.HTTPException, OSError, LookupError):
        if saved:
            if retry:
                raise
            await replies.private(it, label("undelivered"))
            return False
        if new and not at.gm:
            return await replies.edit_private(it, label("failed"), fallback=True)
        await replies.private(it, label("failed"))


async def post_reveal(it, at, after, address):
    """Only the committed party projection travels from a test to a different channel."""
    if not address or address[0] == at.channel:
        return await _post_saved(it, at, after, address, False, False)
    target = address[0]
    try:
        room = await channels.destination(it, [target])
        require(room and str(room.id) == target, "moved")
        parent = room.parent_id if room.type in channels.THREADS else None
        with in_channel(target, parent):
            await _announce_change(it, at._replace(channel=target), after, address, False, room=room)
    except (CharacterError, discord.HTTPException, OSError, LookupError):
        await replies.private(it, render("infl_board_failed", channel=target))


async def _post_saved(it, at, after, address, report, new):
    try:
        with get_conn(it.client.db_path) as tx:
            doc = patrons.committed(tx, at.channel, at.campaign, at.revision + 1, address)
            announce = not new and patron_reveals.announced_change(tx, doc)
        if announce:
            return await _announce_change(it, at, after, address, report)
        sent = await _publish(it, at._replace(key=""), after, new=new, saved=(at.revision + 1, address))
    except CharacterError:
        return await replies.private(it, label("undelivered"))
    if sent and new and not report:
        # The finished board itself confirms success to a GM still at the table.
        with get_conn(it.client.db_path) as tx:
            report = not audience.is_gm(tx, at.campaign, at.actor)
    if report and sent:
        await replies.private(it, label("updated"))


async def _announce_change(it, at, after, address, report, *, room=None):
    """Retry only the unfinished delivery, never the save. All attempts hold the campaign lock."""
    revision = at.revision + 1
    edited = posted = False

    def check():
        with get_conn(it.client.db_path) as tx:
            doc = patrons.committed(tx, at.channel, at.campaign, revision, address)
            return patrons.notice(tx, doc)

    async def complete(press):
        nonlocal posted
        posted = True
        if press is not it or report:
            await replies.private(press, label("updated" if press is it else "announced"))

    async def send(press, cleanup):
        nonlocal edited
        try:
            if not edited:
                edited = await _publish(press, at._replace(key=""), cleanup, saved=(revision, address),
                                        retry=True, room=room)
                with get_conn(press.client.db_path) as tx:
                    # A replacement board already posted the signed line as a new message.
                    replaced = patrons.board_address(tx, at.campaign, revision) != address
                if replaced:
                    return await complete(press)
            message = await _send(press, at.channel, room, check, check(),
                                  allowed_mentions=discord.AllowedMentions.none())
            if message is None:
                raise OSError
        except (discord.HTTPException, OSError, LookupError):
            if room:
                raise
            view = sheets.Controls(press)
            view.add(label("retry"), retry)
            return await replies.private(press, label("retry_notice"), view)
        except CharacterError:
            if room:
                raise
            return await replies.private(press, label("retry_old"))
        delivery.shown(press)
        await complete(press)

    @guarded
    async def retry(press):
        bound = at.bind(press)
        async with _lock(press, bound) as cleanup:
            with get_conn(press.client.db_path) as tx:
                patrons.access(tx, bound.channel, bound.actor, bound.campaign, gm=True)
            if posted:
                return await replies.private(press, label("announced"))
            await send(press, cleanup)

    await send(it, after)
