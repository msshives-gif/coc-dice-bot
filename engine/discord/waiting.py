"""A waiting list on a private campaign screen. Every page reads the viewer's feed again."""
from __future__ import annotations

import re
from functools import partial

import discord

from engine.config import GAME
from engine.launch import logger
from engine.discord import announcer, decisions, replies
from engine.errors import CharacterError
from engine.game import resolve
from engine.storage.channel_links import linked_channel
from engine.storage.connection import busy, get_conn
from engine.table import audience
from engine.text import limits
from engine.text.i18n import label, render, timestamp
from engine.text.post_text import split_message

log = logger(__name__)
PAGE = 6
PREFIX = "screen:jwait:"
# Five unsigned numbers in hex, including two full Discord ids, fit even at the largest row numbers.
_ADDRESS = re.compile(r"screen:jwait:([0-9a-f]{1,16}):([0-9a-f]{1,16}):([0-9a-f]{1,16}):"
                      r"([0-9a-f]{1,16}):([0-9a-f]{1,16})")


def _id(value):
    return bool(re.fullmatch(r"[1-9][0-9]{0,19}", str(value))) and int(value) < 2**64


def _plain(text):
    return " ".join((text or "").split()).replace("`", "ʼ")


def rows(tx, feed, campaign, character, viewer, lang):
    """The game supplies visible items. A registered decision also needs its kind's permission and label."""
    for item in feed(tx, campaign, character, viewer, lang):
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
                phrase = render("waiting_unknown", lang)
        yield item, phrase


def _url(guild, item):
    if not item.instruction and all(map(_id, (guild, item.channel, item.public_post))):
        return f"https://discord.com/channels/{guild}/{item.channel}/{item.public_post}"


def group(items, lang, start=0, *, channel=None):
    """A group has its own count and overflow. Keep the names and subjects distinct after fitting."""
    page = items[start:start + PAGE]
    if not page:
        return ""
    title = "waiting_players" if page[0][0].player_roll else "waiting_title"
    lines = ["**" + render(title, lang, n=len(items)) + "**"]
    subjects = limits.distinct([_plain(item.subject) for item, _ in page], 28, separators=())
    formatted, rooms = [], []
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
        rooms.append(max(4, min(32, 82 - len(phrase + age + where))))
        if linked:
            # A typed subject cannot close the link and supply its own target.
            visible = phrase.replace("\\", "＼").replace("[", "［").replace("]", "］")
            phrase = f"[{visible}]({linked})"
        elif item.instruction:
            phrase += " · " + render(item.instruction, lang)
        formatted.append(f"{phrase} · {age}{where}")
    names = limits.apart([_plain(item.name) for item, _ in page], rooms, separators=())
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


def _pages(tx, entries, guild):
    """Pack whole entries where possible. Even an entry spanning pages keeps its number."""
    page, size = [], 0
    for number, (item, phrase) in enumerate(entries, 1):
        link = linked_channel(tx, item.channel) if item.public_post else None
        url = _url(item.guild or (link and link[2]) or guild, item)
        prefix = timestamp(item.asked_at, "R")
        if url:
            prefix += f" · [{item.link_label}]({url})"
        prefix += " · "
        for part in split_message(phrase, limits.DESCRIPTION - len(prefix)):
            line = prefix + part
            if len(page) == PAGE or size + len(line) > limits.DESCRIPTION:
                yield page
                page, size = [], 0
            page.append((number, item, line))
            size += len(line) + 1
    if page:
        yield page


def _standalone(pages, start, view, action, empty, lang):
    if not pages:
        return render(empty, lang) if empty else "", None
    index = start // PAGE
    if index >= len(pages):
        index = 0
    page = pages[index]
    controls = {code: text for _, item, _ in page for text, code in item.actions}
    for code, text in controls.items():
        button = discord.ui.Button(label=text, custom_id=code)
        button.callback = partial(action, custom=code)
        view.add_item(button)
    turn = None
    if len(pages) > 1:
        target = (index + 1) % len(pages)
        following = pages[target]
        turn = target * PAGE, following[0][0], following[-1][0]
    return "\n".join(line for _, _, line in page), turn


def listing(it, campaign, start, feed, *, title, empty, action=None):
    """Standalone private panel. Only actions belonging to the displayed entries are attached."""
    return panel(discord.Embed(title=render(title)), announcer.View(timeout=900),
                 path=it.client.db_path, viewer=it.user.id, channel=it.channel_id, campaign=campaign,
                 lang=replies.language(it.client.db_path, it), feed=feed, row=4, start=start,
                 guild=it.guild_id, standalone=True, empty=empty, action=action)


def panel(embed, view, *, path, viewer, channel, lang, campaign, character=None, start=0, feed, row,
          guild=None, standalone=False, empty=None, action=None):
    """Attach a list to a private screen or fill a standalone embed."""
    turn = None
    try:
        with get_conn(path) as tx:
            items = list(rows(tx, feed, campaign, character, viewer, lang))
            if any(not isinstance(item.player_roll, bool) for item, _ in items):
                raise ValueError("Invalid waiting group")
            if standalone:
                pages = list(_pages(tx, items, guild))
        if standalone:
            heading, turn = _standalone(pages, start, view, action, empty, lang)
        else:
            groups = [[pair for pair in items if pair[0].player_roll == player] for player in (False, True)]
            longest = max(map(len, groups))
            if not 0 <= start < longest:
                start = 0
            heading = "\n".join(filter(None, (group(part, lang, start, channel=channel) for part in groups)))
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
    if standalone:
        embed.description = heading
    else:
        _prepend(embed, heading)
    if turn:
        target, first, last = turn
        address = PREFIX + ":".join(f"{int(n or 0):x}" for n in (viewer, channel, campaign, character, target))
        key = "waiting_one" if standalone and first == last else "waiting_page"
        button = discord.ui.Button(row=row, custom_id=address, label=label(
            key, lang, limits.BUTTON_LABEL, first=first, last=last))
        button.callback = partial(press, custom=address)
        view.add_item(button)
    return embed, view


async def press(interaction, custom):
    """Live or recovered, the same address, admission and host. Only a private message may be replaced."""
    path = interaction.client.db_path
    match = _ADDRESS.fullmatch(custom)
    if not match or (getattr(interaction, "data", None) or {}).get("component_type", 2) != 2:
        return await replies.refuse(interaction, "gone", path)
    viewer, channel, campaign, character, start = (int(part, 16) for part in match.groups())
    if not viewer or not 0 < campaign < 2**63 or character >= 2**63 or start % PAGE:
        return await replies.refuse(interaction, "gone", path)
    about = audience.About(actor=viewer, channel=channel or None, campaign=campaign, private=True,
                           in_play=GAME.waiting_members)
    role = audience.ACTOR if GAME.waiting_members else audience.ACTOR_IF_GM
    if not await replies.admit(interaction, role, about, path, channel=True):
        return
    try:
        embed, view = resolve(GAME.waiting_host)(interaction, campaign, character or None, start)
    except CharacterError as error:
        return await replies.reply_error(interaction, error, path)
    return await replies.in_place(interaction, "", view, embed=embed)
