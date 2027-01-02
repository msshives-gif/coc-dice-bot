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
from engine.discord.roll_address import visible_channel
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


_TAG = re.compile(r"<([@#])(\u200b?)([!&]?)([0-9]+)>")
_ESCAPE = re.compile(r"\\([\\*_~\x60|\[])")


def _mention(match, it, lang):
    """Resolve a list mention from this interaction only. Typed tags stay inert."""
    marker, escaped, modifier, digits = match.groups()
    channel = marker == "#"
    role = modifier == "&"
    fallback = render("waiting_channel" if channel else "waiting_role" if role else "waiting_person", lang)
    if escaped or not it or not _id(digits):
        return fallback
    number = int(digits)
    if channel:
        found = visible_channel(it, number)
        return "#" + found.name if getattr(found, "name", None) else fallback
    lookup = getattr(getattr(it, "guild", None), "get_role" if role else "get_member", None)
    if not role and number == it.user.id:
        found = it.user
    else:
        found = lookup(number) if lookup else None
    return getattr(found, "name" if role else "display_name", None) or fallback


def _plain_name(text, lang):
    # Never resolve a tag inside a name, including a cached display name.
    return " ".join(_TAG.sub(lambda m: _mention(m, None, lang), text or "").split())


def _fit_fields(names, rooms):
    """Prefer all the endings when starts collide, including the last name in the group."""
    starts = [limits.fit(name, size, separators=()) for name, size in zip(names, rooms)]
    if len(set(starts)) == len(set(zip(starts, names))):
        return starts
    if len(set(rooms)) == 1:
        return limits.distinct(names, rooms[0], keep="end", separators=())
    return limits.apart(names, rooms, keep="end", separators=())


def _passengers(names, available):
    count = len(names) if len(", ".join(names)) <= available else min(len(names), max(1, available // 9))
    more = f" +{len(names) - count}" if len(names) > count else ""
    space = available - len(more) - 2 * (count - 1)
    names = names[:count]
    sizes = [0] * count
    for left, i in enumerate(sorted(range(count), key=lambda i: len(names[i]))):
        sizes[i] = min(len(names[i]), space // (count - left))
        space -= sizes[i]
    return ", ".join(_fit_fields(names, sizes)) + more


def _option(item, phrase, it, lang, room, name, subject):
    """Keep people and roll references ahead of long instructions."""
    def resolve_tag(match):
        # A shorter caption must not introduce a person missing from the visible list line.
        source = it if match[1] == "#" or match[0] in phrase else None
        return _plain_name(_mention(match, source, lang), lang)

    text = item.menu_text or phrase
    words = _plain_name(_TAG.sub(resolve_tag, _ESCAPE.sub(r"\1", text)), lang)
    if item.menu_people:
        names = [_plain_name(_ESCAPE.sub(r"\1", person), lang) for person in item.menu_people]
        people = _passengers(names, room - min(len(words), 28) - 3)
        return f"{people} · {words}"
    parts = [name, f"#{item.number}" if item.number else "", subject]
    if len(words) > room:
        person = next((resolve_tag(m) for m in _TAG.finditer(text)
                       if m[1] == "@" and not m[2] and m[3] != "&"), "")
        if person and person not in words[:room]:
            parts.append(person)
    return " · ".join(filter(None, (*parts, words)))


def _captions(entries, it, lang, room):
    """Use the same identifying fields in both menus and the private receipt."""
    names = _fit_fields([_plain_name(i.name, lang) for i, _ in entries], [40] * len(entries))
    subjects = _fit_fields([_plain_name(i.subject, lang) for i, _ in entries], [28] * len(entries))
    texts = [_option(item, phrase, it, lang, room, name, subject)
             for (item, phrase), name, subject in zip(entries, names, subjects)]
    fitted = limits.distinct(texts, room, separators=())
    for index, caption in enumerate(fitted):
        if caption in fitted[:index]:
            for n in range(2, len(fitted) + 2):
                tag = f" ({n})"
                option = limits.fit(caption, room - len(tag), separators=()) + tag
                if option not in fitted:
                    fitted[index] = option
                    break
    return fitted


def _labels(entries, it, lang):
    if not entries:
        return []
    prefixes = [f"{n} · " for n, _, _ in entries]
    room = limits.OPTION_TEXT - max(map(len, prefixes))
    captions = _captions([(i, phrase) for _, i, phrase in entries], it, lang, room)
    return [prefix + caption for prefix, caption in zip(prefixes, captions)]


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
    interaction: discord.Interaction | None = None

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
            if key not in versions:
                self.notice = render("waiting_hide_gone", lang)
                return
            if key in self.dismissed:
                self.saved = self.dismissed[key]
                code = "waiting_already"
            elif self.expected and self.expected != self.snapshot:
                self.notice = render("action_changed", lang)
                return
            else:
                self.saved = waiting_hidden.hide(tx, campaign, viewer, key, versions[key])
                self.dismissed[key] = self.saved
                code = "waiting_hidden"
        self.applied = code != "waiting_already"
        index = next(i for i, (item, _) in enumerate(entries) if entry_key(item) == key)
        caption = _captions(entries, self.interaction, lang, 200)[index].rstrip(".。?？")
        text = escape_typed(caption)
        self.notice = render(code, lang, item=text) if self.applied else text + " · " + render(code, lang)


def _joint_entries(entries, change):
    """Combine admitted alternatives. Older menus could dismiss each one separately."""
    groups = {}
    for item, phrase in entries:
        if item.joint and (key := entry_key(item)):
            groups.setdefault(item.joint, {})[key] = phrase
    words, omitted, restore = {}, set(), set()
    for choices in groups.values():
        if len(choices) < 2:
            continue
        hidden = [k for k in choices if k in change.dismissed]
        undo = next((k for k in hidden if change.dismissed[k] == change.undo), None)
        # Keep a previous preference, including its Undo address. One Restore
        # clears both if the viewer had already dismissed both alternatives.
        primary = undo or (hidden[0] if hidden else next(iter(choices)))
        if undo:
            restore.update(set(hidden) - {primary})
        if change.pick in choices:
            change.pick = primary
        omitted.update(choices.keys() - {primary})
        words[primary] = " / ".join(dict.fromkeys(choices.values()))
    for key in omitted:
        change.dismissed.pop(key, None)
    if omitted:
        entries = [(item, words.get(entry_key(item), phrase))
                   for item, phrase in entries if entry_key(item) not in omitted]
    return entries, restore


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
    entries, restore = _joint_entries(entries, change)
    if change.undo or change.pick:
        change.apply(tx, campaign, viewer, lang, entries, versions)
        if change.applied and restore:
            waiting_hidden.forget(tx, campaign, viewer, restore)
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
            page.append((number, item, line, part))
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
                 guild=it.guild_id, standalone=True, empty=empty, action=action, change=change, interaction=it)


def panel(embed, view, *, path, viewer, channel, lang, campaign, character=None, start=0, feed, row,
          guild=None, standalone=False, empty=None, action=None, change=None, interaction=None):
    """Attach a list to a private screen or fill a standalone embed."""
    turn = None
    change = change or Change()
    if interaction and str(interaction.user.id) != str(viewer):
        interaction = None
    change.interaction = interaction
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
        else:
            groups = [[pair for pair in items if pair[0].player_roll == player] for player in (False, True)]
            longest = max(map(len, groups))
            if not 0 <= start < longest:
                start = 0
            counts = (count - change.players, change.players)
            heading = "\n".join(filter(None, (
                group(part, lang, start, channel=channel, player=bool(i), dismissed=counts[i], browse=change.browse)
                for i, part in enumerate(groups))))
            visible = [(n, item, limits.fit(phrase, 108, separators=())) for n, (item, phrase) in enumerate(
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
    entries = {}
    for n, item, phrase in visible:
        if key := entry_key(item):
            entries.setdefault(key, (n, item, phrase))
    options = {}
    for key, text in zip(entries, _labels(entries.values(), interaction, lang)):
        value = f"undo:{change.dismissed[key]:x}" if change.browse else key
        options[key] = discord.SelectOption(label=text, value=value)
    if change.browse and change.dismissed:
        options["back"] = discord.SelectOption(label=render("waiting_return", lang), value="back")
    elif change.dismissed:
        address = PREFIX + "x" + scope + ":0"
        browse = discord.ui.Button(row=4, custom_id=address, style=discord.ButtonStyle.secondary,
                                   label=label("waiting_browse", lang, limits.BUTTON_LABEL, n=count))
        browse.callback = partial(press, custom=address)
        view.add_item(browse)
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
