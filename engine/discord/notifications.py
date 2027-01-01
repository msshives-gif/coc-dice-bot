"""A public post can notify each addressed user on one part and one attempt."""
import asyncio
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

import discord

from engine.discord import delivery, tasks
from engine.storage.channel_links import linked_channel
from engine.storage.connection import get_conn
from engine.storage.requests import current
from engine.table import pings
from engine.text import limits, neutral

_members = tasks.RequestLimit(256)


class _Addressed(discord.AllowedMentions):
    """Distinguish opt-in sends from existing callers' Discord options."""


@dataclass(frozen=True)
class GMNotice:
    """The game identifies new decisions and supplies their public wording."""

    user: str
    tasks: tuple[str, ...]
    titles: tuple[str, ...]
    inline: tuple[tuple[str, str], ...] = ()

    @staticmethod
    def task_line(tasks):
        return " · ".join(dict.fromkeys(tasks))

    def address(self, text, *, separate=False):
        """Return the optional standalone instruction and the original post's body."""
        tag = f"<@{self.user}>"
        body = text or ""
        heading = self.task_line(self.tasks)
        for prompt, instruction in self.inline:
            if prompt in body:
                heading = instruction
                break
        else:
            prompt = None
        for title in self.titles:
            if title in heading:
                heading = heading.replace(title, tag, 1)
                break
        else:
            heading = f"{tag} · {heading}"
        if separate:
            return heading.strip(), body.replace(prompt, "", 1) if prompt else text
        if prompt:
            return None, body.replace(prompt, heading, 1)
        return None, "\n".join(filter(None, (heading, body)))


class Recipients:
    def __init__(self, ids, state=None):
        self.state = state
        self.pending = list(dict.fromkeys(map(int, ids or ())))[:limits.MENTION_USERS]

    def part(self, text, *, owners=None):
        # Only test the exact tokens supplied by the game. Never discover IDs from text.
        users = [uid for uid in self.pending if (owners is None or uid in owners)
                 and f"<@{uid}>" in (text or "")]
        if not users:
            return discord.AllowedMentions.none()
        self.pending = [uid for uid in self.pending if uid not in users]
        mentions = _Addressed(users=[discord.Object(id=uid) for uid in users],
                          everyone=False, roles=False, replied_user=False)
        mentions.state = self.state
        return mentions


def row_owners(lines, owners, parts):
    """Map each addressed row to the parts holding its tag. The parts come from
    split_message on the newline-joined rows. A typed tag in another row cannot count.
    """
    text = "\n".join(lines)
    tags = []
    offset = 0
    for line, owner in zip(lines, owners):
        if owner is not None:
            token = f"<@{owner}>"
            start = line.find(token)
            if start >= 0:
                tags.append((offset + start, offset + start + len(token), int(owner)))
        offset += len(line) + 1
    offset = 0
    result = []
    for part in parts:
        start = text.index(part, offset)  # splits can discard whitespace
        offset = start + len(part)
        result.append([uid for left, right, uid in tags if start <= left and right <= offset])
    return result


def tags(text, users):
    """Add missing addresses before splitting, including names beyond the ping limit."""
    missing = " ".join(f"<@{u}>" for u in users if f"<@{u}>" not in (text or ""))
    return "\n".join(filter(None, (missing, text))) if missing else text


async def _reason(channel, uid, lookup):
    guild = getattr(channel, "guild", None)
    if not guild or not hasattr(guild, "fetch_member"):
        return
    try:
        member = guild.get_member(uid) if hasattr(guild, "get_member") else None
        if member is None:
            try:
                member = await lookup(guild.fetch_member, uid)
            except discord.NotFound as error:
                if error.code == 10007:  # Unknown Member, not a missing guild or channel.
                    return "missing"
                return
        perms = channel.permissions_for(member)
        if not perms.view_channel:
            return "channel"
        if getattr(channel, "type", None) == discord.ChannelType.private_thread and not perms.manage_threads:
            try:
                await lookup(channel.fetch_member, uid)
            except discord.NotFound as error:
                if error.code == 10007:
                    return "channel"
    except (tasks.RequestBusy, discord.DiscordException, discord.http.aiohttp.ClientError, OSError, asyncio.TimeoutError,
            AttributeError, TypeError, ValueError):
        # A cache miss, rate limit, unknown parent or failed lookup proves nothing.
        return


class DestinationChanged(OSError):
    """The public destination changed while a send was being prepared."""


def link_guard(it, channel=None, *, path=None, target=None, expected=None):
    """Bind the destination before the first await, including an initially unlinked room."""
    req = current.get()
    path = path or (req and req.path) or getattr(getattr(it, "client", None), "db_path", None)
    target = target or getattr(channel, "id", None) or getattr(it, "channel_id", None)
    if not path or target is None:
        return None
    if channel is None and str(target) == str(getattr(it, "channel_id", None)):
        channel = getattr(it, "channel", None)
    parent = getattr(channel, "parent_id", None)

    def read():
        with get_conn(path) as tx:
            return tuple(linked_channel(tx, target, parent) or ())

    if expected is None:
        expected = read()

    def check():
        if read() != expected:
            raise DestinationChanged

    return check


def targets(it, ids):
    # Rebuilding recipients as plain tuples or lists in announcer.py, sheet_receipts.py or replies.py drops RollCall.
    if isinstance(ids, pings.RollCall):
        return ids
    return pings.recipients(getattr(getattr(it, "user", None), "id", None), waiting=ids)


def pending(it, ids):
    """A failed route can be replaced. An addressed POST cannot be repeated."""
    state = delivery.record(it).pings
    for uid in targets(it, ids):
        state.setdefault(uid, "failed")
    return state


async def prepare(it, ids, channel=None, *, new_request=False):
    state = pending(it, ids)
    if new_request:
        # One interaction can post two distinct decisions, each with its own controls.
        for uid in targets(it, ids):
            if state[uid] == "sent":
                state[uid] = "failed"
    users = [u for u in targets(it, ids) if state[u] not in ("sent", "attempted", "reported")]
    room = set(list(state)[:limits.MENTION_USERS])
    for uid in users:
        if uid not in room:
            state[uid] = "overflow"
    users = [u for u in users if u in room]
    channel = channel or getattr(it, "channel", None)
    if users and getattr(channel, "guild", None):
        # One deadline for the whole group. The sender owns the acknowledgement.
        lookup = _members.batch(0.45)
        results = await asyncio.gather(*(_reason(channel, int(uid), lookup) for uid in users))
        for uid, reason in zip(users, results):
            state[uid] = reason or "failed"
    return Recipients((u for u in users if state[u] == "failed"), state)


def failure(it, lang, text):
    """Keep a private failure note and its missing addressees together."""
    note = warning(it, lang)
    if not note:
        return text
    state = delivery.record(it).pings
    for uid in state:
        if state[uid] != "sent":
            state[uid] = "reported"
    return text + "\n" + note


def warning(it, lang):
    state = delivery.record(it).pings
    lines = []
    for reason in ("missing", "channel", "overflow", "failed"):
        users = [u for u, why in state.items() if ("failed" if why == "attempted" else why) == reason]
        if users:
            lines.append(neutral.ping_text(reason, lang) + " " + " ".join(f"<@{u}>" for u in users))
    return "\n".join(lines)


def addressed(options):
    return isinstance(options.get("allowed_mentions"), _Addressed)


def fallback(options, error):
    """Only a definite refusal can carry the opt-in allowance to another route."""
    if addressed(options):
        if getattr(error, "status", None) not in (403, 404):
            options["allowed_mentions"].uncertain = True
            options["allowed_mentions"] = discord.AllowedMentions.none()


# discord.py can retry a serialized POST before it returns control to the caller.
# Stop that retry before transmission. The caller can then fall back silently.
_attempts = ContextVar("notification_attempts", default=None)


@contextmanager
def attempt(options):
    if not addressed(options):
        yield
        return
    token = _attempts.set(set())
    mentions = options["allowed_mentions"]
    try:
        yield
    except BaseException as error:
        if mentions.state is not None and getattr(error, "status", None) not in (403, 404):
            for user in mentions.users:
                # An inner sender may already have named the missed user in its private answer.
                if mentions.state.get(str(user.id)) != "reported":
                    mentions.state[str(user.id)] = "attempted"
        raise
    else:
        if mentions.state is not None and not getattr(mentions, "uncertain", False):
            for user in mentions.users:
                mentions.state[str(user.id)] = "sent"
    finally:
        _attempts.reset(token)


async def before_request(session, ctx, params):
    attempts = _attempts.get()
    if attempts is not None and params.method == "POST":
        if params.url in attempts:
            raise OSError("Uncertain delivery of an addressed post")
        attempts.add(params.url)


async def after_request(session, ctx, params):
    attempts = _attempts.get()
    if attempts is not None and params.response.status == 429:
        attempts.discard(params.url)  # A rate limit is a definite refusal.
