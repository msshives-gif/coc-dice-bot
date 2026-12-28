"""A public post can notify each addressed user on one part and one attempt."""
from contextlib import contextmanager
from contextvars import ContextVar

import discord

from engine.text import limits


class _Addressed(discord.AllowedMentions):
    """Distinguish opt-in sends from existing callers' Discord options."""


class Recipients:
    def __init__(self, ids):
        self.pending = list(dict.fromkeys(map(int, ids or ())))[:limits.MENTION_USERS]

    def part(self, text, *, owners=None):
        # Only test the exact tokens supplied by the game. Never discover IDs from text.
        users = [uid for uid in self.pending if (owners is None or uid in owners)
                 and f"<@{uid}>" in (text or "")]
        if not users:
            return discord.AllowedMentions.none()
        self.pending = [uid for uid in self.pending if uid not in users]
        return _Addressed(users=[discord.Object(id=uid) for uid in users],
                          everyone=False, roles=False, replied_user=False)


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


def address(ids, args, options):
    if ids:
        options["allowed_mentions"] = Recipients(ids).part(args[0] if args else options.get("content"))


def addressed(options):
    return isinstance(options.get("allowed_mentions"), _Addressed)


def fallback(options, error):
    """Only a definite refusal can carry the opt-in allowance to another route."""
    if addressed(options):
        if getattr(error, "status", None) not in (403, 404):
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
    try:
        yield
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
