"""Public roll controls and private review. A repost redraws only the original public message."""
from contextlib import AsyncExitStack
from functools import partial
import re

import discord

from apps.im_bot import patrons
from apps.im_bot.patron_delivery import _lock, guarded, post_reveal
from engine.table import pings, shown_ids
from engine.storage.channel_links import linked_channel
from engine.storage.one_tx import one_tx
from engine.discord import notifications
from engine.discord import announcer, delivery, pick_controls, replies, roll_posts, roll_address, rolls, sheets
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.table import results
from engine.text.i18n import render
from imbot import influence as requests, standing
from imbot.influence import require
from imbot.patrons import access, label


def button(name, custom):
    item = discord.ui.Button(label=render("infl_" + name), custom_id=custom)
    item.callback = partial(reopen, custom=custom)
    return item


def controls(tx, test):
    if not test.campaign:
        return ()
    ask = requests.latest(tx, test.id)
    if ask and ask.version == test.version and ask.status == "waiting":
        return tuple(button(key, f"inf:{key}:{test.id}:{test.version}:{ask.attempt}") for key in ("withdraw", "open"))
    if not requests.rate() or not requests.eligible(tx, test):
        return ()
    item = button("ask", f"inf:ask:{test.id}:{test.version}:{ask.attempt if ask else 0}")
    personal = standing.current(test)
    item.disabled = bool(personal and not personal["proxy"] or ask and ask.version == test.version and ask.status != "withdrawn")
    return (item,)


def panel_link(tx, cid):
    if tx.execute("SELECT 1 FROM im_influence_requests WHERE campaign_id=? LIMIT 1", (cid,)).fetchone():
        return button("list", f"inf:list:{cid}:0:0")


def identity(it):
    return str(it.user.id), str(it.channel_id)


@guarded
async def reopen(it, custom):
    match = re.fullmatch(r"inf:(ask|withdraw|open|list):(\d{1,19}):(\d{1,19}):(\d{1,19})", custom)
    require(match and it.data.get("component_type", 2) == 2, "expired")
    key, *values = match.groups()
    number, version, attempt = map(int, values)
    require(max(number, version, attempt) < 2**63, "expired")
    if key == "list":
        return await listing(it, cid=number)
    if key == "open":
        return await show(it, address=(number, attempt))
    if not it.response.is_done():
        await it.response.defer()
    with get_conn(it.client.db_path) as db, one_tx(db) as conn:
        saved, text = requests.player(conn, *identity(it), number, version, attempt, withdraw=key == "withdraw")
        current = requests.latest(conn, number)
        if saved and key == "ask":
            link = tuple(linked_channel(conn, it.channel_id) or ())
            notify = pings.recipients(it.user.id, tx=conn, request=current.campaign)
            line = render("infl_record", number=shown_ids.shown(conn, number), version=version,
                          line=requests.post(conn, results.recorded_test(conn, number)))
    if saved and key == "ask":
        def check():
            with get_conn(it.client.db_path) as tx:
                if (not link or link[0] != current.campaign or tuple(linked_channel(tx, it.channel_id) or ()) != link
                        or requests.latest(tx, number) != current):
                    raise notifications.DestinationChanged

        notifications.pending(it, notify)
        try:
            await announcer.announce(it, str(it.channel_id), line, check=check, notify=notify,
                                     allowed_mentions=discord.AllowedMentions.none())
        except (discord.HTTPException, OSError):
            text = notifications.failure(it, "en", text + "\n" + render("un_not_notified"))
    if saved:
        try:
            sent = await update(it, number, gm=False)
        except (CharacterError, results.Unreadable):
            sent = False
        if not sent:
            text += "\n" + render("infl_player_failed")
    view = None
    if current and current.version == version and current.status == "waiting":
        view = sheets.Controls(it)
        view.add_item(button("withdraw", f"inf:withdraw:{number}:{version}:{current.attempt}"))
    await replies.private(it, text, view)


@guarded
async def listing(it, *, cid, page=0):
    with get_conn(it.client.db_path) as tx:
        requests.check_gm(tx, str(it.user.id), cid)
        queue = requests.queue(tx, cid)
        batch = queue[page:page+25]
        shown = shown_ids.shown_many(tx, (a.number for a in batch))
    view = sheets.Controls(it)
    options = [(f"{a.number}:{a.attempt}", render("infl_item", number=shown[a.number], version=a.version, attempt=a.attempt),
                render("infl_pending") if a.status == "waiting" else a.line())
               for a in batch]
    require(options, "expired")
    pick_controls.menu(view, options, render("infl_pick"), partial(pick, choices={k for k, _, _ in options}), row=0)
    if page:
        view.add(render("sheets_previous"), partial(listing, cid=cid, page=page-25))
    if len(queue) > page+25:
        view.add(render("sheets_next"), partial(listing, cid=cid, page=page+25))
    await replies.private(it, render("infl_queue"), view)


@guarded
async def pick(it, value, *, choices):
    require(value in choices, "expired")
    await show(it, address=tuple(map(int, value.split(":"))))


def options(doc, d):
    choices, rows = {}, []
    for slot, row in sorted(doc.known.live.items()):
        key = str(row.id)
        choices[key] = requests.Selection.bind(doc, slot, d)
        kind = label("new_contact" if row.contact else "faction")
        score = doc.known.at(slot)
        known = label("unseen")
        if score:
            known = label("table") + " · " + score.line() + (" · " + label("live") if score.following else "")
        rows.append((key, f"{slot+1} · {kind} · {row.cells[1]:+} · {row.cells[0]}", known))
    return choices, rows


@guarded
async def select(it, value, *, address, choices):
    require(value in choices, "expired")
    await show(it, address=address, selected=choices[value])


@guarded
async def show(it, *, address, selected=None, confirm=False, notice=""):
    with get_conn(it.client.db_path) as tx:
        ask, doc, test, d, line = requests.review(tx, *identity(it), *address, selected=selected)
    view = sheets.Controls(it)
    if ask.status == "waiting" and requests.rate():
        if selected and not selected.current(doc, d):
            notice, selected, confirm = render("patron_row_changed"), None, False
        if confirm and selected:
            line += "\n" + render("infl_warning")
            view.add(render("infl_confirm"), partial(settle, address=address, selected=selected, choice="revealed"),
                     style=discord.ButtonStyle.danger)
            view.add(render("infl_back"), partial(show, address=address, selected=selected))
        else:
            line += "\n" + render("infl_instruction")
            choices, rows = options(doc, d)
            if rows:
                pick_controls.menu(view, rows, render("infl_choose"), partial(select, address=address, choices=choices),
                                   row=0, selected=str(selected.row) if selected else "")
            view.add(render("infl_apply"), partial(settle, address=address, selected=selected, choice="private"),
                     disabled=not selected)
            view.add(render("infl_reveal"), partial(show, address=address, selected=selected, confirm=True),
                     disabled=not selected)
            view.add(render("infl_decline"), partial(decline, address=address))
    elif ask.status == "waiting":
        line += "\n" + render("infl_gm_off")
        view.add(render("infl_decline"), partial(decline, address=address))
    elif ask.status in ("private", "revealed", "declined") and ask.version == test.version:
        view.add(render("infl_retry"), partial(retry, address=address))
    await replies.private(it, "\n".join(filter(None, (notice, line))), view if view.children else None,
                          allowed_mentions=discord.AllowedMentions.none())


@guarded
async def decline(it, *, address):
    with get_conn(it.client.db_path) as tx:
        ask, *_ = requests.review(tx, *identity(it), *address)
    if ask.status != "waiting":
        return await show(it, address=address)
    await it.response.send_modal(Reason(it, address))


class Reason(announcer.Modal):
    def __init__(self, it, address):
        super().__init__(title=render("infl_decline"))
        self.actor = identity(it)
        self.address = address
        self.reason = self.add_text(render("infl_reason"), max_length=200)

    async def on_submit(self, interaction):
        if identity(interaction) != self.actor:
            return await replies.private(interaction, render("patron_owner"))
        await settle(interaction, address=self.address, selected=None, choice="declined",
                     reason=self.reason.value)


async def update(it, number, *, gm):
    """Same edit lock as Fate. Never replace a missing public post with a private copy."""
    actor, channel = identity(it)
    path = it.client.db_path
    with get_conn(path) as tx:
        mid = results.post_id(tx, number, channel)
    if not mid:
        return False
    async with delivery.edit_lock(path, channel, mid):
        with get_conn(path) as tx:
            ask = requests.latest(tx, number)
            if not ask or mid != results.post_id(tx, number, channel):
                return False
            if gm:
                requests.check_gm(tx, actor, ask.campaign)
                access(tx, channel, actor, ask.campaign, gm=True)
            elif actor != ask.asker:
                return False
        data = roll_posts.Posts(it, rolls.press).draw(number, public=True)
        if not data:
            return False
        try:
            await roll_address.public_message(it, channel, mid).edit(**data)
        except (discord.HTTPException, OSError, LookupError):
            return False
        return True


@guarded
async def settle(it, *, address, selected, choice, reason=""):
    if not it.response.is_done():
        await it.response.defer()
    async with AsyncExitStack() as stack:
        if choice == "revealed":
            with get_conn(it.client.db_path) as tx:
                ask, *_ = requests.review(tx, *identity(it), *address)
            at = patrons.Address(ask.campaign, str(it.channel_id), selected.revision, gm=True, actor=str(it.user.id))
            after = await stack.enter_async_context(_lock(it, at))
        with get_conn(it.client.db_path) as conn:
            saved, notice, board = requests.decide(conn, *identity(it), *address, choice, selected, reason)
        if board:
            await post_reveal(it, at, after, board[2])
    if not saved:
        return await show(it, address=address, notice=notice)
    await deliver(it, address)


@guarded
async def retry(it, *, address):
    with get_conn(it.client.db_path) as tx:
        ask, _, test, _, _ = requests.review(tx, *identity(it), *address)
        require(ask.status in ("private", "revealed", "declined") and ask.version == test.version, "changed")
    await deliver(it, address)


async def deliver(it, address):
    try:
        sent = await update(it, address[0], gm=True)
    except CharacterError:
        return await replies.private(it, render("infl_blocked"))
    await show(it, address=address, notice=render("infl_sent" if sent else "infl_failed"))
