"""Campaign patron. Only the signed notice and a party projection can go to a channel."""
import asyncio
from io import BytesIO
from contextlib import AsyncExitStack, asynccontextmanager
from functools import partial, wraps
import re
from typing import Literal, NamedTuple
from uuid import uuid4

import discord
from discord import app_commands

from engine.discord import announcer, confirm, delivery, pick_controls, replies, sheet_page, sheets
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.table import audience
from engine.table.console_text import mention
from engine.table.contracts import Page
from engine.text.i18n import render
from engine.text.post_text import escape_markdown, split_message
from imbot import patron_pdf, patrons
from imbot.patrons import catalogue, label, require


class Address(NamedTuple):
    campaign: int
    channel: str
    revision: int
    gm: bool = False
    actor: str = ""
    key: str = ""
    page: int = 0
    faction: str = ""
    source: str = ""
    reader: bool = False

    def bind(self, it):
        require(str(it.channel_id) == self.channel, "place")
        require(not self.actor or str(it.user.id) == self.actor, "owner")
        return self._replace(actor=str(it.user.id))


def guarded(callback):
    @wraps(callback)
    async def call(it, *args, **kwargs):
        try:
            return await callback(it, *args, **kwargs)
        except CharacterError as exc:
            return await replies.reply_error(it, exc, it.client.db_path)
    return call


def register(bot):
    @bot.tree.command(name="patron", description="Read or resume this campaign’s patron, or start a new one.")
    @app_commands.describe(action="Create together or start privately as a GM. Omit to open the patron.",
                           sheet="GM only · Attach a filled patron PDF for a private preview.")
    async def patron(interaction, action: Literal["create", "private"] = None,
                     sheet: discord.Attachment = None):
        it = interaction
        try:
            with get_conn(bot.db_path) as tx:
                cid = patrons.access(tx, it.channel_id, it.user.id, gm=sheet is not None or action == "private")
                row = tx.execute("SELECT phase FROM im_patrons WHERE campaign_id=?", (cid,)).fetchone()
                private = bool(row and row[0] == "private" and audience.is_gm(tx, cid, it.user.id))
            at = Address(cid, str(it.channel_id), 0, private or action == "private")
            if sheet is not None:
                require(not action, "pdf_action")
                from apps.im_bot.patron_upload import upload  # review uses the patron editor on Confirm
                return await upload(it, at._replace(gm=True).bind(it), sheet)
            if action:
                return await save(it, at, action)
            await show(it, at)
        except CharacterError as exc:
            await replies.reply_error(it, exc, bot.db_path)


def _card(title, lines, footer="", *, fields=(), ready=False):
    page = Page(title, tuple(fields), tuple(lines), footer, (), tone="ready" if ready else "draft")
    sheet_page.checked(page)
    return sheet_page.card(page, page.lines)


def _choices(items, authors):
    return ", ".join(f"{escape_markdown(name or label('skip'))} {mention(user)}"
                     for name, user in zip(items, authors))


def _sheet(doc, extra=()):
    gm = doc.secret is not None
    p = doc.public
    title = render("patron_for_gm" if gm else "patron_title", campaign=doc.campaign)
    lines = list(extra)
    fields = []
    if not doc.finished:
        lines.append(label("sealed" if doc.phase == "private" else "shared_gm" if gm else "public"))
        if not gm:
            missing = [s.title for s in doc.steps() if s.missing and s.key not in patrons.GM]
            if missing:
                lines.append(render("patron_missing", steps=", ".join(missing)))
            state = label("done" if p.get("influence_done") else "wait")
            lines.append(render("patron_work", state=state))
        key = doc.next_key()
        if not gm and key in patrons.GM:
            lines.append(label("gm_step"))
        else:
            step = next((s.title for s in doc.steps() if s.key == key), label("finish"))
            lines.append(render("patron_next" if gm else "patron_turn", step=step))
    for step in doc.steps():
        key = step.key
        if key in patrons.GM:
            continue
        if not step.summary:
            continue
        by = mention(p["by"][key]) if key in p["by"] else ""
        value = escape_markdown(step.summary)
        if key == "boons" and p["boons"]:
            by = ""
            value = _choices(p["boons"], p["authors"])
        fields.append((f"{step.title} {by}".strip(), value))
    if doc.finished:
        fields.append((label("starting"), _scores(p["starting"], p.get("contact_scores", []))))
    if gm:
        s = doc.secret
        fields.append((label("liabilities"), _choices(s["liabilities"], s["authors"]) or "—"))
        if s["rows"]:
            fields.append((label("influence"), _scores(s["rows"])))
        for key in ("notes", "notes2"):
            if s.get(key):
                fields.append((label(key), escape_markdown(s[key])))
        if s.get("pending"):
            lines.append(label("resolve"))
        if p.get("liabilities_done") and not doc.finished:
            grade, capped = doc.suggestion()
            lines.append(render("patron_grade", grade=grade))
            if capped:
                lines.append(label("capped"))
    footer = label("private_footer" if gm else "ready" if doc.finished else "draft")
    return _card(title, lines, footer, fields=fields, ready=doc.finished)


def _scores(rows, contacts=()):
    return ", ".join(" ".join(filter(None, (escape_markdown(row[0]), label("contact_score")
                     if i in contacts or not row[0] else "", f"{row[1]:+}")))
                     for i, row in enumerate(rows) if row) or "—"


class Board(announcer.View):
    """Actor-free public controls. IDs describe the visible step, never a private choice."""
    add = sheets.Controls.add

    def __init__(self, at):
        super().__init__(timeout=900)
        self.at = at

    def add_item(self, item):
        at = self.at
        if isinstance(item, discord.ui.Select):
            action = ("step", "pick", "remove")[item.row]
        else:
            action = next((x for x in ("manage", "show", "pdf", "history", "lock", "confirm", "back", "previous", "forward")
                           if item.label == label(x)), "form")
        step = "wait" if at.key in patrons.GM else at.key
        item.custom_id = f"patron:{at.campaign}:{at.revision}:{step}:{at.page}:{action}"
        if action == "confirm":
            # Two proposals on the same revision must never share a dispatch key.
            item.custom_id += ":" + uuid4().hex[:12]
        return super().add_item(item)


def _board(doc, channel, key="", page=0, prompt=None, history=()):
    assert doc.secret is None and doc.phase != "private"
    key = key if key in doc.editable() else doc.next_key()
    at = Address(doc.campaign, channel, doc.revision, key=key, page=page)
    view = Board(at)
    if doc.finished:
        view.add(label("show"), partial(show, at=at._replace(key="")))
        view.add(label("manage"), partial(show, at=at._replace(gm=True, key="")))
        view.add(label("pdf"), partial(download, at=at))
        return _sheet(doc), view
    if history:
        shown, page, count = pick_controls.window(history, page, size=6, measure=len, limit=1500)
        turn = at._replace(key="history", page=page)
        view.at = turn
        pick_controls.arrows(view, turn, count, _move, (label("previous"), label("forward")), row=2)
        view.add(label("back"), partial(show, at=at._replace(page=0, key="")), row=4)
        view.add(label("manage"), partial(show, at=at._replace(gm=True, page=0, key="")), row=4)
        return _sheet(doc, [label("history"), *shown]), view
    if prompt:
        warning, proposer, value, op = prompt
        choice = render("patron_removed", choice=doc.public["boons"][value]) if op == "remove" else value
        description = render("patron_choice", actor=mention(proposer.actor),
                             choice=doc.title(key) + " · " + escape_markdown(choice), warning=warning)
        view.add(label("confirm"), partial(save, at=proposer, key=key, value=value, op=op, confirmed=True))
        view.add(label("back"), partial(show, at=at))
        view.add(label("manage"), partial(show, at=at._replace(gm=True, key="")))
        return _sheet(doc, [description]), view
    return _editor(view, at, doc), view


def _current(it, at):
    """Navigation reads fresh. Old public controls cannot move or edit the new post."""
    with get_conn(it.client.db_path) as tx:
        patrons.access(tx, at.channel, at.actor, at.campaign, gm=at.gm)
        row = tx.execute("SELECT phase FROM im_patrons WHERE campaign_id=?", (at.campaign,)).fetchone()
        if row and row[0] == "private" and audience.is_gm(tx, at.campaign, at.actor):
            if not at.gm:
                at = at._replace(gm=True, key="", page=0)
        doc = patrons.read(tx, at.channel, at.actor, at.campaign, gm=at.gm)
    if not at.gm and at.revision and not at.reader:
        source = at.source or str(getattr(getattr(it, "message", None), "id", ""))
        require(doc.public.get("post") == [at.channel, source], "moved")
    return at, doc


def _old_post(it, address):
    channel, message = map(int, address)
    room = it.channel if channel == it.channel_id else it.client.get_channel(channel)
    if not hasattr(room, "get_partial_message"):
        room = it.client.get_partial_messageable(channel)
    return room.get_partial_message(message)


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


async def _publish(it, at, after, *, new=False, prompt=None):
    """Under the campaign lock, draw the signed line and card from one committed revision."""
    path = it.client.db_path
    with get_conn(path) as tx:
        doc = patrons.read(tx, at.channel, at.actor, at.campaign, gm=at.gm)
        address = doc.public.get("post")
        if address and not new:
            require(address[0] == at.channel, "moved")
        line = patrons.notice(tx, doc)
        if len(line) > 180 or "\n" in line:
            line = line.splitlines()[0][:179] + "…"
        options = {"allowed_mentions": discord.AllowedMentions.none()}
        if doc.phase != "private":
            party = patrons.read(tx, at.channel, at.actor, at.campaign)
            history = (patrons.history(tx, at.channel, at.actor, at.campaign) if at.key == "history" else ())
            card, view = _board(party, at.channel, at.key, at.page, prompt, history)
            options.update(embed=card, view=view)

    def check():
        with get_conn(path) as tx:
            patrons.read(tx, at.channel, at.actor, at.campaign, gm=at.gm, revision=doc.revision)

    try:
        if not it.response.is_done():
            await it.response.defer()
        if address and not new:
            try:
                check()
                await _old_post(it, address).edit(content=line, **options)
                delivery.shown(it)
                return
            except (discord.Forbidden, discord.NotFound, LookupError):
                pass
        sent = await announcer.announce(it, at.channel, line, check=check, fallback_on_forbidden=True, **options)
        if sent is None:
            raise OSError
        delivery.shown(it)
        if doc.phase != "private":
            with get_conn(path) as conn:
                patrons.bind_post(conn, at.channel, at.actor, at.campaign, doc.revision, sent.id)
        after.push_async_callback(_retire, it, address)
    except (discord.HTTPException, OSError, LookupError):
        if new and not at.gm:
            return await replies.edit_private(it, label("failed"), fallback=True)
        await replies.private(it, label("failed"))


def _returned(text, submitted):
    if submitted:
        text += " " + render("patron_returned", text=escape_markdown(submitted))
    return text


@guarded
async def save(it, at, key, value=None, *, op="", confirmed=False, submitted=""):
    """Serialize the commit and the channel edit. Never hold a SQLite transaction over Discord."""
    at = at.bind(it)
    creating = key in ("create", "private")
    home = at._replace(key="", page=0, faction="")
    async with _lock(it, at) as after:
        try:
            if not creating:
                now, doc = _current(it, at)
                if now.gm != at.gm or at.revision != doc.revision:
                    text = _returned(label("stale"), submitted)
                    if now.gm:
                        return await show(it, now, text=text)
                    await replies.private(it, text, allowed_mentions=discord.AllowedMentions.none())
                    return await _publish(it, at, after)
                if at.gm and doc.phase != "private" and (post := doc.public.get("post")):
                    require(post[0] == at.channel, "moved")
            with get_conn(it.client.db_path) as tx:
                _, phase = patrons.change(tx, at.channel, at.actor, at.campaign, at.revision,
                                          key, value, op=op, gm=at.gm, confirmed=confirmed)
        except patrons.ConfirmReset as exc:
            if not at.gm:
                return await _publish(it, at, after, prompt=(str(exc), at, value, op))
            view = sheets.Controls(it)
            view.add(label("confirm"), partial(save, at=at, key=key, value=value, op=op, confirmed=True))
            view.add(label("back"), partial(show, at=at))
            _private_ids(view, at)
            choice = (render("patron_removed", choice=doc.public["boons"][value]) if op == "remove"
                      else " · ".join(value) if isinstance(value, tuple) else value)
            text = render("patron_choice", actor=mention(at.actor), choice=escape_markdown(choice), warning=str(exc))
            return await replies.private(it, text, view, allowed_mentions=discord.AllowedMentions.none())
        except CharacterError as exc:
            if not submitted:
                raise
            text = replies.error_text(exc, "en", it.client.db_path)
            return await replies.private(it, _returned(text, submitted), allowed_mentions=discord.AllowedMentions.none())

        target = at if key == "influence" and op != "review" else home
        if phase == "private" and key not in ("take", "private"):
            return await show(it, target)
        if not at.gm and not creating:
            return await _publish(it, home, after)
        try:
            if at.gm:
                await show(it, target)
            else:
                await replies.private(it, label("posted"))
        finally:
            await _publish(it, home, after, new=creating or key in ("take", "finish"))


def _private_ids(view, at):
    for index, item in enumerate(view.children):
        item.custom_id = f"patron:private:{at.campaign}:{index}:{item.custom_id}"


@guarded
async def reopen(it, custom):
    """Dead controls route through the campaign handler. Never replay an expired confirmation."""
    if custom.startswith("patron:upload:"):
        return await replies.private(it, label("pdf_expired"))
    if custom.startswith("patron:input:"):
        fields = (item.get("component", item) for row in it.data.get("components", ())
                  for item in row.get("components", [row]))
        typed = " · ".join(item.get("value", "") for item in fields)
        return await replies.private(it, _returned(label("open"), typed), allowed_mentions=discord.AllowedMentions.none())
    private = re.match(r"patron:private:(\d{1,19}):", custom)
    if private and (cid := int(private[1])) < 2**63:
        with get_conn(it.client.db_path) as tx:
            gm = audience.is_gm(tx, cid, it.user.id)
        if gm:
            return await show(it, Address(cid, str(it.channel_id), 0, gm=True))
        return await replies.private(it, label("open"))
    match = re.fullmatch(r"patron:(\d{1,19}):(\d{1,19}):([a-z]+):(\d{1,6}):([a-z]+)(?::[a-f0-9]{12})?", custom)
    if not match or int(match[1]) >= 2**63:
        return await replies.private(it, label("open"))
    cid, revision, key, page, action = match.groups()
    at = Address(int(cid), str(it.channel_id), int(revision), key=key, page=int(page))
    now, doc = _current(it, at.bind(it))
    if now.gm or action == "manage":
        return await show(it, now._replace(gm=True, key="", page=0))
    if doc.finished:
        if action == "pdf":
            return await download(it, at)
        return await show(it, at._replace(key=""))
    if action == "back":
        return await show(it, at._replace(key="", page=0))
    if action in ("previous", "forward"):
        return await show(it, at._replace(key="history", page=at.page + (1 if action == "forward" else -1)))
    if action == "history":
        return await show(it, at._replace(key="history"))
    if action == "step" and len(values := it.data.get("values", [])) == 1:
        return await _step(it, values[0] if values[0] in doc.editable() else "", at=at._replace(page=0))
    if key in doc.editable():
        if action == "form" and key in patrons.TEXT and not (doc.route and key == "motivation"):
            return await _form(it, at=at)
        if action == "lock" and key == "boons":
            return await save(it, at, key, op="done")
        if action in ("pick", "remove") and len(values := it.data.get("values", [])) == 1:
            value = values[0]
            if action == "remove" and key == "boons" and value.isdecimal():
                return await _remove(it, value, at=at)
            if action == "pick":
                if value in ("<", ">"):
                    return await show(it, at._replace(page=at.page + (1 if value == ">" else -1)))
                return await _choose(it, value, at=at)
    return await replies.private(it, label("open"))


@guarded
async def show(it, at, *, text=""):
    command = not at.revision
    at, doc = _current(it, at.bind(it))
    if not at.gm and not at.reader and (command or not doc.finished):
        if command:
            await replies.private(it, label("posted"))
        async with _lock(it, at) as after:
            at, doc = _current(it, at)
            if not at.gm:
                return await _publish(it, at, after, new=command)
    at = at._replace(revision=doc.revision, reader=not at.gm)
    if ((at.key == "take" and doc.phase != "party")
            or (at.key == "finish" and (doc.finished or doc.next_key() != "finish"))):
        at = at._replace(key="")
    view = sheets.Controls(it)
    if at.key == "history":
        with get_conn(it.client.db_path) as tx:
            lines = patrons.history(tx, at.channel, at.actor, at.campaign, gm=at.gm)
        if at.gm:
            lines = [part for line in lines for part in split_message(line, 3500)]
        shown, page, count = pick_controls.window(lines, at.page, size=6, measure=len, limit=3500)
        pick_controls.arrows(view, at._replace(page=page), count, _move, (label("previous"), label("forward")), row=0)
        view.add(label("back"), partial(show, at=at._replace(key="", page=0)), row=1)
        title = render("patron_for_gm" if at.gm else "patron_title", campaign=at.campaign)
        card = _card(title + " · " + label("history"), shown)
    elif at.key in ("take", "finish"):
        require(at.gm, "gm")
        yes, no = confirm.buttons(label("confirm"), label("back"))
        yes.callback = partial(save, at=at, key=at.key)
        no.callback = partial(show, at=at._replace(key=""))
        view.add_item(yes)
        view.add_item(no)
        card = _sheet(doc, [label("confirm_" + at.key)])
    else:
        card = _editor(view, at, doc)
        if at.gm:
            view.add(label("pdf_party"), partial(download, at=at), row=4)
            view.add(label("pdf_gm"), partial(download, at=at, gm=True), row=4)
        elif doc.finished:
            view.add(label("pdf"), partial(download, at=at), row=4)
    _private_ids(view, at)
    await replies.private(it, text, view, embed=card, allowed_mentions=discord.AllowedMentions.none())


async def _move(it, there):
    await show(it, there)


def _editor(view, at, doc):
    keys = doc.editable()
    key = at.key or ("" if doc.finished else doc.next_key())
    at, home = at._replace(key=key), at._replace(key="", page=0, faction="")
    if keys:
        titles = {s.key: s.title for s in doc.steps()}
        options = [(k, titles.get(k, label(k)), "") for k in keys]
        pick_controls.menu(view, options, label("edit"), partial(_step, at=home), row=0)
    if not at.gm and not at.reader:
        view.add(label("manage"), partial(show, at=home._replace(gm=True)), row=4)
    elif at.gm and not doc.finished:
        if doc.phase == "party":
            view.add(label("take"), partial(show, at=home._replace(key="take")), row=4)
        view.add(label("finish"), partial(show, at=home._replace(key="finish")), row=4,
                 disabled=doc.next_key() != "finish", style=discord.ButtonStyle.success)
    view.add(label("history"), partial(show, at=home._replace(key="history")), row=4)
    if key not in keys:
        return _sheet(doc)
    if key == "influence":
        return _rows(view, at, doc)
    extra = [] if key == doc.next_key() else [render("patron_editing", step=doc.title(key))]
    p = doc.public
    if key in patrons.TEXT and not (key == "motivation" and doc.route):
        view.add(label("custom" if key in ("motivation", "demeanour") else key), partial(_form, at=at), row=3)
    values = doc.options(key)
    if at.faction:
        values = list(catalogue()["factions"][at.faction])
    if key in ("boons", "liabilities"):
        boons = key == "boons"
        items = p[key] if boons else doc.secret[key]
        limit = catalogue()["extra"] if boons else 1 + len(p["boons"])
        full = len(items) >= (patrons.LIST_LIMIT if doc.finished else limit)
        if full:
            values = []
        if not doc.finished:
            if boons:
                required = bool(doc.needs_first())
                hint = "patron_required" if required else "patron_more" if doc.route else "patron_limit"
                extra.append(label("room") if required and full else render(hint, count=limit))
                view.add(label("lock"), partial(save, at=at, key=key, op="done"),
                         disabled=required or bool(p.get("locked")), row=3)
            else:
                left = limit - len(items)
                extra.append(render("patron_pair", count=left) if left >= 0 else
                             render("patron_pdf_excess", count=-left))
                view.add(label("skip"), partial(save, at=at, key=key), disabled=full, row=3)
        remove = [(str(i), f"{i+1} · {v or label('skip')}", "") for i, v in enumerate(items)]
        if remove:
            pick_controls.menu(view, remove, label("remove"), partial(_remove, at=at), row=2)
    if values:
        title = label("duty" if at.faction else "path" if key == "motivation" and doc.route else key)
        hints = {}
        if at.faction or key == "duty":
            hints = catalogue()["factions"][at.faction or p["faction"]]
        elif key == "payment":
            hints = {catalogue()["default"]: label("default")}
        options = [(v, v, hints.get(v, "")) for v in values]
        pick_controls.page_menu(view, options, title, partial(_choose, at=at), row=1, spot=at,
                                move=show, labels=(label("previous"), label("forward")),
                                position=lambda i, n: f" · {i}/{n}")
    return _sheet(doc, extra)


async def _step(it, key, *, at):
    await show(it, at._replace(key=key))


@guarded
async def _choose(it, value, *, at):
    now, doc = _current(it, at.bind(it))
    if now.gm != at.gm:
        return await show(it, now)
    if at.gm and at.key == "faction" and doc.finished and doc.revision == at.revision:
        if not at.faction:
            require(value in doc.options("faction"))
            return await show(it, at._replace(faction=value, page=0))
        value = (at.faction, value)
    await save(it, at, at.key, value)


async def _remove(it, index, *, at):
    await save(it, at, at.key, int(index), op="remove")


async def _resolve(it, value, *, at):
    action, index = value.split(":")
    await save(it, at, "influence", int(index), op=action)


def _rows(view, at, doc):
    rows = doc.secret["rows"]
    options = [(str(i), render("patron_row", n=i+1), rows[i][0] if i < len(rows) and rows[i] else "")
               for i in range(patrons.ROWS)]
    pick_controls.menu(view, options, label("records"), partial(_form, at=at), row=1)
    lines = []
    if not doc.finished:
        lines = [label("reconcile"), _scores(patrons.starting_rows(doc))]
        lines.extend(f"{name} · {e['adjust']}" for name, e in doc.effects() if "adjust" in e)
        if any(e.get("contact") for _, e in doc.effects()):
            lines.append(label("contact_hint"))
        pending = doc.secret.get("pending", [])
        if pending:
            lines.append(label("recheck"))
            options = []
            for i in pending:
                proposal = doc.secret["proposal"][i:i+1]
                value = _scores(proposal) if proposal else label("empty")
                lines.append(render("patron_pending", n=i+1) + " · " + value)
                for action in ("use", "keep"):
                    options.append((f"{action}:{i}", render("patron_row", n=i+1) + " · " + label(action), value))
            pick_controls.menu(view, options, label("resolve"), partial(_resolve, at=at), row=3)
        view.add(label("review"), partial(save, at=at, key="influence", op="review"),
                 disabled=bool(pending or doc.public.get("influence_done")), row=2)
    fields = [(render("patron_row", n=i+1), " · ".join(escape_markdown(str(x)) for x in row if x != ""))
              for i, row in enumerate(rows) if row]
    return _card(render("patron_for_gm", campaign=doc.campaign), lines or [label("influence")],
                 label("private_footer"), fields=fields, ready=doc.finished)


@guarded
async def _form(it, index=None, *, at):
    now, doc = _current(it, at.bind(it))
    if now.gm != at.gm or at.key not in doc.editable() or at.revision != doc.revision:
        if now.gm:
            return await show(it, now, text=label("stale"))
        await replies.private(it, label("stale"))
        return await show(it, at)
    await it.response.send_modal(Edit(now._replace(source=str(it.message.id)), doc, index))


class Edit(announcer.Modal):
    def __init__(self, at, doc, index):
        super().__init__(title=label(at.key))
        self.custom_id = "patron:input:" + self.custom_id
        self.at = at
        self.index = ""
        if at.key == "influence":
            self.index = i = int(index)
            require(0 <= i < patrons.ROWS)
            rows = doc.secret["rows"]
            row = (rows[i] if i < len(rows) else None) or [""] * 4
            data = catalogue()
            score = render("patron_score", low=data["low"], high=data["high"])
            self.inputs = [self.add_text(title, default, max_length=limit) for title, default, limit in zip(
                (label("faction"), score, label("contacts"), label("intel")), row, (64, 5, 120, 180))]
        else:
            limit = patrons.TEXT[at.key]
            hidden = at.key in patrons.GM
            default = (doc.secret if hidden else doc.public).get(at.key)
            self.inputs = [self.add_text(label(at.key), default, required=not hidden, max_length=limit,
                                         style=discord.TextStyle.long if limit > 100 else discord.TextStyle.short)]

    async def on_submit(self, interaction):
        values = [item.value.strip() for item in self.inputs]
        await save(interaction, self.at, self.at.key, values if len(values) > 1 else values[0], op=self.index,
                   submitted=" · ".join(item.value for item in self.inputs))


@guarded
async def download(it, at, *, gm=False):
    """No file ever goes through the table announcer, including on a failed private send."""
    at = at.bind(it)
    require(not gm or at.gm, "gm")
    _, doc = _current(it, at)
    require(at.gm or doc.finished, "gm")
    if not it.response.is_done():
        await it.response.defer(ephemeral=True, thinking=True)
    fields = patron_pdf.values(doc, gm=gm)
    blank = await asyncio.to_thread(patron_pdf.installed)
    data, check = await asyncio.to_thread(patron_pdf.fill, blank, fields)
    name = re.sub(r"[^\w -]", "_", doc.public.get("name", "")).strip() or "Patron"
    kind = label("pdf_gm" if gm else "pdf_party")
    filename = f"{name} - {kind}" + ("" if doc.finished else " - draft") + ".pdf"
    text = kind + (" · " + render("patron_pdf_fit", fields=", ".join(check)) if check else "")
    # Rendering ran off the event loop. Check authority and the exact revision again at delivery.
    with get_conn(it.client.db_path) as tx:
        patrons.read(tx, at.channel, at.actor, at.campaign, gm=at.gm, revision=doc.revision)
    await replies.private(it, text, file=discord.File(BytesIO(data), filename=filename))
