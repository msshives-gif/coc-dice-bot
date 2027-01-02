"""A waiting list on a private campaign screen. Every page reads the viewer's feed again."""
from __future__ import annotations

from base64 import urlsafe_b64decode, urlsafe_b64encode
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from functools import partial
from hashlib import blake2s
import json
import re
from secrets import token_hex
import sqlite3
import struct

import discord

from engine.config import GAME
from engine.launch import logger
from engine.discord import announcer, decisions, replies
from engine.errors import CharacterError
from engine.game import resolve
from engine.storage import waiting_hidden
from engine.storage.channel_links import linked_channel
from engine.storage.connection import busy, get_conn
from engine.storage.one_tx import one_tx
from engine.table import audience
from engine.table.console_text import entry_key
from engine.text import limits
from engine.text.i18n import label, render, timestamp
from engine.text.post_text import escape_typed, split_message

log = logger(__name__)
PAGE = 6
ACTION_LIMIT = 3 * limits.ROW_WIDTH
PREFIX = "screen:jwait:"
HIDE = "screen:jwhide:"
SHOW = "screen:jwshow:"
# Compact the five unsigned numbers to leave room for a snapshot and a fresh suffix.
_MENU = re.compile(r"screen:jwhide:([A-Za-z0-9_-]{54}):([0-9a-f]{12})[0-9a-f]{12}")
# Older menus and the paging and Undo buttons use hex.
_ADDRESS = re.compile(r"(screen:j(?:wait|whide|wshow):)([0-9a-f]{1,16}):([0-9a-f]{1,16}):([0-9a-f]{1,16}):"
                      r"([0-9a-f]{1,16}):([0-9a-f]{1,16})")


def _id(value):
    return bool(re.fullmatch(r"[1-9][0-9]{0,19}", str(value))) and int(value) < 2**64


def _plain(text):
    return " ".join((text or "").split()).replace("`", "ʼ")


def _admitted(tx, items, campaign, viewer, lang):
    """The game supplies visible items. A registered decision also needs its kind's permission and label."""
    for item in items:
        if item.decision is not None and item.kind in decisions.kinds():
            phrase = decisions.waiting(tx, item.decision, viewer, lang, campaign=campaign)
            if phrase is None:
                continue
        elif item.detail:
            phrase = item.detail
        else:
            try:
                phrase = render(item.label, lang, **item.params)
            except KeyError:
                log.warning("Missing waiting label for a feed entry")
                item = replace(item, key="", decision=None)
                phrase = render("waiting_unknown", lang)
        yield item, phrase


def _caption(item, phrase, *, notice=False):
    name = limits.fit(_plain(item.name), 32, separators=())
    if notice:
        name = escape_typed(name)
    return " · ".join(filter(None, (name, _plain(phrase))))


def _digest(value):
    return blake2s(json.dumps(value, sort_keys=True, ensure_ascii=False).encode(), digest_size=12).hexdigest()


def _version(item, phrase):
    # Use the stored label and arguments when available. Decision and standalone
    # text are supplied already rendered. Never include relative age or page position.
    words = (item.label, item.params) if item.label and not item.detail and (
        item.decision is None or item.kind not in decisions.kinds()) else phrase
    return _digest((item.kind, words, item.name, item.subject, item.player_roll, item.guild, item.channel,
                    item.public_post, item.number, bool(item.reopen), item.instruction, item.link_label,
                    item.actions, item.source_event))


@dataclass
class Change:
    """One private interaction. The host passes this through to its usual panel."""
    pick: str = ""
    undo: int = 0
    browse: bool = False
    expected: str = ""
    notice: str = ""
    saved: int = 0
    applied: bool = False
    snapshot: str = ""
    dismissed: dict = field(default_factory=dict)
    players: int = 0

    def apply(self, tx, campaign, viewer, lang, entries, versions):
        if self.undo:
            key = next((k for k, number in self.dismissed.items() if number == self.undo), None)
            if not key or waiting_hidden.show(tx, self.undo, viewer, campaign) != key:
                self.notice = render("waiting_show_gone", lang)
                return
            del self.dismissed[key]
            code = "waiting_shown"
        else:
            key = self.pick
            if key in self.dismissed:
                self.saved = self.dismissed[key]
                self.notice = render("waiting_already", lang)
                return
            if key not in versions:
                self.notice = render("waiting_hide_gone", lang)
                return
            if self.expected and self.expected != self.snapshot:
                self.notice = render("action_changed", lang)
                return
            self.saved = waiting_hidden.hide(tx, campaign, viewer, key, versions[key])
            self.dismissed[key] = self.saved
            code = "waiting_hidden"
        self.applied = True
        item, phrase = next(pair for pair in entries if entry_key(pair[0]) == key)
        caption = limits.fit(_caption(item, phrase, notice=True), 200).rstrip(".。")
        self.notice = render(code, lang, item=caption)


def rows(tx, feed, campaign, character, viewer, lang, change=None, *, read_only=False):
    """Read completely before cleanup. Return None if a read-only draw needs a writer."""
    change = change or Change()
    raw = list(feed(tx, campaign, character, viewer, lang))
    entries = list(_admitted(tx, raw, campaign, viewer, lang))
    versions = {}
    for index, (item, phrase) in enumerate(entries):
        if key := entry_key(item):
            try:
                versions[key] = _version(item, phrase)
            except (TypeError, ValueError):
                log.warning("Waiting entry could not be compared")
                entries[index] = (replace(item, key="", decision=None), phrase)
    # Include hidden work too so a duplicate pick can recover its own Undo.
    change.snapshot = _digest(versions)[:12]
    try:
        stored = waiting_hidden.hidden(tx, campaign, viewer)
    except sqlite3.DatabaseError as exc:
        if busy(exc):
            raise
        # A broken preference store must not take the list down with it.
        log.warning("Waiting preferences unavailable (%s)", type(exc).__name__)
        change.browse = False
        change.notice = render("control_failed", lang)
        return [(replace(item, key="", decision=None), phrase) for item, phrase in entries]
    dismissed = {key: number for key, (number, digest) in stored.items() if versions.get(key) == digest}
    if character is None and stored:
        missing = stored.keys() - {entry_key(item) for item in raw}
        changed = (stored.keys() & versions.keys()) - dismissed.keys()
        if missing or changed:
            if read_only:
                return None
            waiting_hidden.forget(tx, campaign, viewer, missing | changed)
    change.dismissed = dismissed
    if change.undo or change.pick:
        change.apply(tx, campaign, viewer, lang, entries, versions)
    change.players = sum(1 for item, _ in entries if item.player_roll and entry_key(item) in change.dismissed)
    change.browse = change.browse and bool(change.dismissed)
    return [(item, phrase) for item, phrase in entries if (entry_key(item) in change.dismissed) == change.browse]


@contextmanager
def _draw(conn, feed, campaign, character, viewer, lang, change):
    """Use a read snapshot unless the viewer acts or a whole list has stale dismissals."""
    if not (change.pick or change.undo):
        with one_tx(conn, dry=True) as tx:
            items = rows(tx, feed, campaign, character, viewer, lang, change, read_only=True)
            if items is not None:
                yield tx, items
                return
    # Recheck both the feed and the preferences under the lock before pruning.
    with one_tx(conn) as tx:
        yield tx, rows(tx, feed, campaign, character, viewer, lang, change)


def _url(guild, item):
    if not item.instruction and all(map(_id, (guild, item.channel, item.public_post))):
        return f"https://discord.com/channels/{guild}/{item.channel}/{item.public_post}"


def group(items, lang, start=0, *, channel=None, player=False, dismissed=0, browse=False):
    """A group has its own count and overflow. Keep the names and subjects distinct after fitting."""
    page = items[start:start + PAGE]
    if not page and (not dismissed or browse):
        return ""
    title = render("waiting_players" if player else "waiting_title", lang, n=len(items))
    if dismissed:
        title = ("" if browse else title + " · ") + render("waiting_count", lang, n=dismissed)
    if not page:
        return "**" + title + "**"
    lines = ["**" + title + "**"]
    subjects = limits.distinct([_plain(item.subject) for item, _ in page], 28, separators=())
    formatted = []
    for (item, phrase), subject in zip(page, subjects):
        phrase = limits.fit(phrase, 108, separators=())
        if subject:
            phrase += f" · `{subject}`"
        age = timestamp(item.asked_at, "R")
        where = ""
        linked = _url(item.guild, item)
        if _id(item.channel) and (not linked and not item.instruction or str(channel) != str(item.channel)
                                  or item.number and not item.reopen):
            where = f" · <#{item.channel}>"
        if item.number:
            where += " · " + (item.reopen if item.reopen and _id(item.channel) else f"#{item.number}")
        if linked:
            # A typed subject cannot close the link and supply its own target.
            visible = phrase.replace("\\", "＼").replace("[", "［").replace("]", "］")
            phrase = f"[{visible}]({linked})"
        elif item.instruction:
            phrase += " · " + render(item.instruction, lang)
        formatted.append(f"{phrase} · {age}{where}")
    names = limits.distinct([_plain(item.name) for item, _ in page], 32, separators=())
    for name, line in zip(names, formatted):
        lines.append((f"`{name}` · " if name else "") + line)
    more = len(items) - start - PAGE
    if more > 0:
        lines.append(render("waiting_more", lang, n=more))
    return "\n".join(lines)


def _prepend(embed, heading):
    """Give the list first claim on the description. Keep timestamps and links whole."""
    if not heading:
        return
    body = heading + "\n\n" + (embed.description or "")
    if len(body) > limits.DESCRIPTION:
        cut = body.rfind("\n", 0, limits.DESCRIPTION + 1)
        for part in split_message(body[cut + 1:], limits.FIELD_VALUE):
            embed.add_field(name="\u200b", value=part or "—", inline=False)
        body = body[:cut]
    embed.description = body
    trim(embed)


def trim(embed):
    excess = len(embed) - limits.EMBED_TOTAL
    for index, field in reversed(list(enumerate(embed.fields))):
        if excess <= 0:
            break
        room = max(1, len(field.value) - excess)
        value = limits.fit(field.value, room, separators=(), lines_only="<t:" in field.value)
        embed.set_field_at(index, name=field.name, value=value, inline=False)
        excess -= len(field.value) - len(value)


def _action_groups(entries):
    for number, (item, phrase) in enumerate(entries, 1):
        if len(item.actions) <= ACTION_LIMIT:
            yield number, item, phrase
        else:
            for i in range(0, len(item.actions), ACTION_LIMIT):
                yield number, replace(item, actions=item.actions[i:i + ACTION_LIMIT]), phrase


def _pages(tx, entries, guild):
    """Pack whole entries where possible. Even an entry spanning pages keeps its number."""
    page, size, actions = [], 0, set()
    for number, item, phrase in _action_groups(entries):
        link = linked_channel(tx, item.channel) if item.public_post else None
        url = _url(item.guild or (link and link[2]) or guild, item)
        prefix = timestamp(item.asked_at, "R")
        if url:
            prefix += f" · [{item.link_label}]({url})"
        prefix += " · "
        for part in split_message(phrase, limits.DESCRIPTION - len(prefix)):
            line = prefix + part
            codes = {code for _, code in item.actions}
            if len(page) == PAGE or size + len(line) > limits.DESCRIPTION or len(actions | codes) > ACTION_LIMIT:
                yield page
                page, size, actions = [], 0, set()
            actions.update(codes)
            page.append((number, item, line, phrase))
            size += len(line) + 1
    if page:
        yield page


def _standalone(pages, start, view, action, empty, lang):
    if not pages:
        return (render(empty, lang) if empty else ""), None, []
    index = start // PAGE
    if index >= len(pages):
        index = 0
    page = pages[index]
    controls = {code: text for _, item, _, _ in page for text, code in item.actions}
    for i, (code, text) in enumerate(controls.items()):
        button = discord.ui.Button(label=text, custom_id=code, row=i // limits.ROW_WIDTH)
        button.callback = partial(action, custom=code)
        view.add_item(button)
    turn = None
    if len(pages) > 1:
        target = (index + 1) % len(pages)
        following = pages[target]
        turn = target * PAGE, following[0][0], following[-1][0]
    return "\n".join(line for _, _, line, _ in page), turn, [(n, item, phrase) for n, item, _, phrase in page]


def listing(it, campaign, start, feed, *, title, empty, action=None, change=None):
    """Standalone private panel. Only actions belonging to the displayed entries are attached."""
    return panel(discord.Embed(title=render(title)), announcer.View(timeout=900),
                 path=it.client.db_path, viewer=it.user.id, channel=it.channel_id, campaign=campaign,
                 lang=replies.language(it.client.db_path, it), feed=feed, row=4, start=start,
                 guild=it.guild_id, standalone=True, empty=empty, action=action, change=change)


def panel(embed, view, *, path, viewer, channel, lang, campaign, character=None, start=0, feed, row,
          guild=None, standalone=False, empty=None, action=None, change=None):
    """Attach a list to a private screen or fill a standalone embed."""
    turn = None
    change = change or Change()
    try:
        with get_conn(path) as conn, _draw(conn, feed, campaign, character, viewer, lang, change) as (tx, items):
            if any(not isinstance(item.player_roll, bool) for item, _ in items):
                raise ValueError("Invalid waiting group")
            if standalone:
                pages = list(_pages(tx, items, guild))
        count = len(change.dismissed)
        if standalone:
            heading, turn, visible = _standalone(pages, start, view, action, empty, lang)
            if count:
                suffix = render("waiting_count", lang, n=count)
                embed.title = suffix if change.browse else f"{embed.title} ({len(items)}) · {suffix}"
                if not items:
                    heading = render("waiting_browse", lang)
        else:
            groups = [[pair for pair in items if pair[0].player_roll == player] for player in (False, True)]
            longest = max(map(len, groups))
            if not 0 <= start < longest:
                start = 0
            counts = (count - change.players, change.players)
            heading = "\n".join(filter(None, (
                group(part, lang, start, channel=channel, player=bool(i), dismissed=counts[i], browse=change.browse)
                for i, part in enumerate(groups))))
            visible = [(n, item, phrase) for n, (item, phrase) in enumerate(
                (pair for part in groups for pair in part[start:start + PAGE]), start + 1)]
            if longest > PAGE:
                target = start + PAGE if start + PAGE < longest else 0
                turn = target, target + 1, min(target + PAGE, longest)
    except Exception as exc:
        if busy(exc) or standalone and isinstance(exc, CharacterError):
            raise
        # A failure part way through a feed must not look like a complete list. No stored text in the log.
        if standalone:
            view.clear_items()
        log.warning("Waiting list unavailable (%s)", type(exc).__name__)
        heading = render("waiting_unavailable", lang)
        visible = []
        change.dismissed.clear()
    if standalone:
        embed.description = heading
    else:
        _prepend(embed, heading)
    numbers = tuple(int(n or 0) for n in (viewer, channel, campaign, character))
    scope = ":".join(f"{n:x}" for n in numbers)
    if turn:
        target, first, last = turn
        address = PREFIX + ("x" if change.browse else "") + f"{scope}:{target:x}"
        key = "waiting_one" if standalone and first == last else "waiting_page"
        button = discord.ui.Button(row=row, custom_id=address, label=label(
            key, lang, limits.BUTTON_LABEL, first=first, last=last))
        button.callback = partial(press, custom=address)
        view.add_item(button)
    options = {}
    for n, item, phrase in visible:
        key = entry_key(item)
        if key and key not in options:
            text = limits.fit(f"{n} · {_caption(item, phrase)}", limits.OPTION_TEXT, separators=())
            value = f"undo:{change.dismissed[key]:x}" if change.browse else key
            options[key] = discord.SelectOption(label=text, value=value)
    if change.dismissed:
        code, value = ("waiting_return", "back") if change.browse else ("waiting_browse", "dismissed")
        options[value] = discord.SelectOption(label=render(code, lang), value=value)
    if options:
        # The gateway can suppress picking the same value on the same menu after Undo.
        place = urlsafe_b64encode(struct.pack(">5Q", *numbers, start)).decode().rstrip("=")
        address = f"{HIDE}{place}:{change.snapshot}{token_hex(6)}"
        code = "waiting_restore" if change.browse else "waiting_hide_pick"
        menu = discord.ui.Select(row=3, custom_id=address, placeholder=render(code, lang), options=list(options.values()))
        menu.callback = partial(press, custom=address, menu=menu)
        view.add_item(menu)
    if change.saved:
        address = f"{SHOW}{scope}:{change.saved:x}"
        undo = discord.ui.Button(row=4, label=render("waiting_undo", lang), custom_id=address,
                                 style=discord.ButtonStyle.secondary)
        undo.callback = partial(press, custom=address)
        view.add_item(undo)
    return embed, view


async def press(interaction, custom, *, menu=None, restored=False):
    """Live or recovered, the same address, admission and host. Only a private message may be replaced."""
    path = interaction.client.db_path
    data = getattr(interaction, "data", None) or {}
    current = _MENU.fullmatch(custom)
    browse = custom.startswith(PREFIX + "x")
    if current:
        viewer, channel, campaign, character, number = struct.unpack(">5Q", urlsafe_b64decode(current[1] + "=="))
        prefix = HIDE
    else:
        match = _ADDRESS.fullmatch(custom.replace(PREFIX + "x", PREFIX, 1) if browse else custom)
        if not match:
            return await replies.refuse(interaction, "gone", path)
        prefix = match[1]
        viewer, channel, campaign, character, number = (int(part, 16) for part in match.groups()[1:])
    if data.get("component_type", 3 if menu is not None else 2) != (3 if prefix == HIDE else 2):
        return await replies.refuse(interaction, "gone", path)
    change = Change(browse=browse)
    start = number
    if prefix == HIDE:
        values = data.get("values", menu.values if menu is not None else None)
        if (not isinstance(values, list) or len(values) != 1 or not isinstance(values[0], str)
                or not 0 < len(values[0]) <= 90):
            return await replies.refuse(interaction, "gone", path)
        value = values[0]
        if value in ("dismissed", "back"):
            change.browse, start = value == "dismissed", 0
        elif re.fullmatch(r"undo:[0-9a-f]{1,15}", value):
            change.undo, start = int(value[5:], 16), 0
        else:
            change.pick = value
            change.expected = current[2] if current else ""
    elif prefix == SHOW:
        if not 0 < number < 2**63:
            return await replies.refuse(interaction, "gone", path)
        change.undo, start = number, 0
    if not viewer or not 0 < campaign < 2**63 or character >= 2**63 or start % PAGE:
        return await replies.refuse(interaction, "gone", path)
    about = audience.About(actor=viewer, channel=channel or None, campaign=campaign, private=True,
                           in_play=GAME.waiting_members)
    role = audience.ACTOR if GAME.waiting_members else audience.ACTOR_IF_GM
    if not await replies.admit(interaction, role, about, path, channel=True):
        return
    try:
        embed, view = resolve(GAME.waiting_host)(interaction, campaign, character or None, start, change=change)
    except CharacterError as error:
        return await replies.reply_error(interaction, error, path)
    if restored:
        from engine.discord import recovery

        # Navigation still works. Only an unapplied choice needs the restart explanation.
        if (change.pick or change.undo) and not change.applied:
            lead = render("old_screen", replies.language(path, interaction))
            change.notice = (lead + "\n" + change.notice).rstrip()
        if not recovery.only_you(interaction):
            return await replies.private(interaction, change.notice, view, embed=embed)
    return await replies.in_place(interaction, change.notice, view, embed=embed)
