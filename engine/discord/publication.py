"""Publish only guild commands, from one worker after READY."""
import asyncio
from contextlib import suppress
from contextvars import Context
from datetime import datetime, timedelta, timezone
import hashlib
import json
from time import monotonic
from types import SimpleNamespace

import discord

from engine import launch
from engine.discord import command_sets, merged, response_watch, tasks
from engine.storage.bot_store import Published, owners_of

log = launch.logger(__name__)

_CURRENT = "up to date."
_UPDATING = "being updated."
_WAIT = "waiting to retry."
_DENIED = ("update failed because the bot has no permission to add commands here. "
           "Ask someone with Manage Server to check the installation.")
_INVALID = "update refused by Discord. The person who runs the bot can check the operator's log."
_RATE = "update delayed by Discord's rate limit, waiting to retry."
_DAILY = "daily command creation limit reached, waiting to retry at midnight UTC."
_LIMIT = "held back by the command limit. Someone with Manage Server can use /bot disable."
_WRONG = "publication stopped. Contact the person who runs the bot."


def digest(payload):
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode("utf8")).hexdigest()


def utcnow():
    return datetime.now(timezone.utc)


def command_names(commands):
    if not isinstance(commands, list):
        raise ValueError("Missing command list")
    names = []
    for command in commands:
        name = command.get("name") if isinstance(command, dict) else None
        if not isinstance(name, str) or not name.strip() or not name.isprintable():
            raise ValueError("Invalid command name")
        if "type" in command and (type(command["type"]) is not int or command["type"] < 1):
            raise ValueError("Invalid command type")
        names.append(name)
    return tuple(names)


class Publisher:
    def __init__(self, client):
        self.client = client
        self.application = None
        self.task = None
        self.wake = asyncio.Event()
        self.queue = {}
        self.forced = set()
        self.retry = {}
        self.not_before = {}
        self.refused = set()
        self.reported = set()
        self.signals = {}
        self.states = {}
        self.removed = set()
        self.deleting = set()
        self.active = None
        self.abandoned = False
        self.next_upload = 0
        self.mismatch = False
        self.global_check = None
        self.global_names: tuple[str, ...] | None = ()

    def check_globals(self):
        """Only a logged-in READY can start this check. Reconnects reuse its result."""
        if self.global_check is None and self.client.application_id and self._allowed():
            self.global_check = Context().run(asyncio.create_task, self._read_globals())

    async def _read_globals(self):
        try:
            commands = await tasks.bounded(self.client.http.get_global_commands(int(self.application)), 30)
            names = command_names(commands)
        except (Exception, SystemExit) as exc:
            tasks.critical(SimpleNamespace(id="global commands"), exc)
            self.global_names = None
            log.warning("Could not check global commands (%s).", type(exc).__name__)
            return
        self.global_names = names
        if names:
            log.warning("Old global commands registered (%d): %s", len(names), names)

    def global_notice(self):
        if self.global_names is None:
            return "I could not check for old global commands. The bot will check again at its next start."
        if self.global_names:
            count = len(self.global_names)
            subject = "1 old command" if count == 1 else f"{count} old commands"
            return (f"At startup I found {subject} still registered for this bot from an earlier separate start. "
                    "Some commands may appear twice in Discord's list. The older entry may lack newer "
                    "options. The person who runs the bot can remove them with scripts/global_commands.py.")

    def _allowed(self):
        actual = self.client.application_id
        if not self.application or (actual is not None and str(actual) != self.application):
            if not self.mismatch:
                log.error("Command publication stopped: check the configured application.")
                self.mismatch = True
        return not self.mismatch

    def _project(self, guild):
        keys = self.client.server_games.get(guild, ())
        try:
            payload, owners, included = command_sets.guild_set(self.client, keys)
        except (merged.MergeRefused, command_sets.TooManyCommands) as exc:
            if isinstance(exc, merged.MergeRefused):
                titles = " and ".join(self.client.titles.get(k, k) for k in exc.keys)
                reason = (f"held back: /{exc.name} cannot be shared by {titles} ({exc.reason}). "
                          "Someone with Manage Server can use /bot disable.")
                shared = [exc.name]
            else:
                reason, shared = _LIMIT, []
            self.states[guild] = reason
            if guild not in self.reported:
                self.reported.add(guild)
                log.error("Guild %s held back (%s), games %s, shared names %s",
                          guild, type(exc).__name__, sorted(keys), shared)
            return None
        fingerprint = digest(payload)
        if (guild, fingerprint) in self.refused:
            self.states[guild] = _INVALID
            return None
        row = self.client.published.get(guild)
        if (guild not in self.forced and row and row.digest == fingerprint
                and row.owners.keys() == owners.keys()
                and all(owners_of(row.owners, n) == owners_of(owners, n) for n in owners)):
            self.states[guild] = _CURRENT
            return None
        return payload, owners, included, fingerprint

    def _enqueue(self, guild, *, force=False, delay=0):
        if guild in self.removed and guild not in self.deleting:
            return
        if force:
            self.forced.add(guild)
        now = monotonic()
        self.queue[guild] = max(now + delay, self.not_before.get(guild, 0))
        self.states[guild] = _WAIT if self.queue[guild] > now else _UPDATING
        if self.not_before.get(guild, 0) > now:
            self.states[guild] = _RATE
        self.wake.set()

    def _drop(self, guild):
        self.queue.pop(guild, None)
        self.retry.pop(guild, None)
        self.states.pop(guild, None)
        self.forced.discard(guild)
        self.wake.set()

    @response_watch.measured("publication")
    async def ready(self):
        if not self._allowed():
            return
        guilds = {str(server.id): server for server in self.client.guilds}
        tracked = set(self.client.published) | self.queue.keys() | self.states.keys()
        tracked.update(p.guild for p in self.client.previews.values())
        for guild in tracked - guilds.keys() - self.deleting:
            await asyncio.sleep(0)
            if self.client.get_guild(int(guild)) is None:
                await self.client.on_guild_remove(SimpleNamespace(id=guild))
            else:
                self.join(guild)
        for guild, server in guilds.items():
            await asyncio.sleep(0)
            server = self.client.get_guild(server.id)
            if server is None:
                continue
            await self.available(server)
            if self.client.get_guild(server.id) is not server:
                continue
            if guild in self.queue or guild == self.active or self.states.get(guild) == _DENIED:
                continue
            try:
                if self._project(guild):
                    self._enqueue(guild)
            except (Exception, SystemExit) as exc:
                self._failure(guild, exc)
        if not self.task or self.task.done():
            self.task = Context().run(asyncio.create_task, self._publish_queued())

    async def available(self, server):
        guild = str(server.id)
        row = self.client.published.get(guild)
        joined = getattr(getattr(server, "me", None), "joined_at", None)
        if row and row.published_at and joined and joined.isoformat() > row.published_at:
            # Both the removal and the new membership may have been offline.
            await self.client.on_guild_remove(server)
        if guild in self.removed and self.client.get_guild(server.id) is not None:
            self.join(guild)

    async def stop(self):
        for task in (self.task, self.global_check):
            if task:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    def join(self, guild):
        self.deleting.discard(guild)
        self.removed.discard(guild)
        self.retry.pop(guild, None)
        self.refused = {entry for entry in self.refused if entry[0] != guild}
        self._enqueue(guild, force=True)

    async def remove(self, guild):
        if self.client.get_guild(int(guild)) is not None:
            self.join(guild)
            return
        if self.active == guild:
            self.abandoned = True
        self.removed.add(guild)
        self.deleting.add(guild)
        self._drop(guild)
        try:
            await self._delete(guild)
        except (Exception, SystemExit) as exc:
            self._failure(guild, exc)

    async def _delete(self, guild):
        async with self.client.store.writer() as db:
            if guild in self.deleting:
                if self.client.get_guild(int(guild)) is not None:
                    self.join(guild)
                    return
                self.client.store.remove(db, self.application, guild)
                self.client.published.pop(guild, None)
                self.deleting.discard(guild)

    def changed(self, guild, *, games):
        if games or self.states.get(guild) == _DENIED:
            self.retry.pop(guild, None)
            self._enqueue(guild)

    def unavailable(self, guild):
        """An old command in the picker is not evidence of a pending guild update."""
        row = self.client.published.get(guild)
        if row and row.uncertain:
            self.stale(guild)
            return "stale"
        if guild in self.queue or self.active == guild:
            return "stale"
        return "unavailable"

    def stale(self, guild_id):
        if guild_id is None:
            return
        guild = str(guild_id)
        now = monotonic()
        if (self.states.get(guild) == _DENIED or guild in self.removed
                or now < self.signals.get(guild, 0)):
            return
        self.signals[guild] = now + 3600
        if self.active == guild:
            return  # This server already has a replacement on the wire.
        self.forced.add(guild)
        if guild not in self.queue:
            self._enqueue(guild)

    def status(self, guild):
        if self.mismatch:
            return _WRONG
        if guild not in self.states:
            if self._project(guild):
                return _UPDATING
        return self.states[guild]

    async def _publish_queued(self):
        while True:
            try:
                self.wake.clear()
                if not self.queue:
                    await self.wake.wait()
                    continue
                guild = min(self.queue, key=self.queue.get)
                wait = max(self.queue[guild], self.next_upload) - monotonic()
                if wait > 0:
                    with suppress(TimeoutError):
                        await asyncio.wait_for(self.wake.wait(), wait)
                    continue
                await self._turn(guild)
                await asyncio.sleep(0)
            except (Exception, SystemExit) as exc:
                self._failure(self.active or "worker", exc)

    @response_watch.measured("publication")
    async def _turn(self, guild):
        self.queue.pop(guild)
        self.active = guild
        self.abandoned = False
        try:
            if guild in self.deleting:
                await self._delete(guild)
            if self.abandoned or guild in self.removed or not self._allowed():
                return
            if projected := self._project(guild):
                await self._upload(guild, *projected)
        except (Exception, SystemExit) as exc:
            self._failure(guild, exc)
        finally:
            self.active = None

    def _failure(self, guild, exc):
        if not tasks.critical(SimpleNamespace(id=guild), exc):
            log.error("Command publication failed for guild %s (%s)", guild, type(exc).__name__)
        if guild in self.queue or guild == "worker":
            return
        attempt = self.retry.get(guild, 0)
        self.retry[guild] = attempt + 1
        self._enqueue(guild, force=True, delay=(60, 300, 1800, 7200)[min(3, attempt)])

    def _tomorrow(self, guild):
        now = utcnow()
        tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        self._enqueue(guild, delay=(tomorrow - now).total_seconds())
        self.states[guild] = _DAILY

    async def _upload(self, guild, payload, owners, included, fingerprint):
        roots = {}
        for key in included:
            commands = merged.snapshot(self.client, key)
            roots[key] = commands, digest(commands)
        # Reserve possible creates and invalidate the receipt BEFORE the PUT.
        # A timeout, cancellation or crash can leave either set on Discord.
        async with self.client.store.writer() as db:
            if self.abandoned or guild in self.removed:
                return
            day = utcnow().date().isoformat()
            used = self.client.store.usage(db, self.application, guild, day)
            previous = self.client.published.get(guild) or Published("", {}, "", day, used)
            # An empty owner records a possible create already reserved today.
            # Across midnight only names present in both sets are guaranteed.
            reserved = {name: previous.owners.get(name, "") for name in owners}
            covered = {n for n in previous.owners if owners_of(previous.owners, n) or previous.day == day}
            created = used + len(owners.keys() - covered)
            if created > 200:
                self._tomorrow(guild)
                return
            pending = Published("", reserved, "", day, created)
            self.client.store.record(db, self.application, guild, pending, {})
            self.client.published[guild] = pending
        self.forced.discard(guild)
        self.states[guild] = _UPDATING
        try:
            await self.client.http.bulk_upsert_guild_commands(int(self.application), int(guild), payload)
        except (discord.HTTPException, discord.RateLimited) as exc:
            tasks.critical(SimpleNamespace(id=guild), exc)
            if self.abandoned:
                return
            limited = isinstance(exc, discord.RateLimited)
            if not limited and exc.status not in (400, 403, 429):
                raise
            daily = not limited and exc.code == 30034
            if limited:
                self.not_before[guild] = monotonic() + exc.retry_after
            # Discord kept the previous set. Roll back only this attempt,
            # including its reservation, without clearing an earlier uncertainty.
            async with self.client.store.writer() as db:
                if self.abandoned:
                    return
                rejected = previous._replace(day=day, created=200) if daily else previous
                self.client.store.record(db, self.application, guild, rejected, {})
                self.client.published[guild] = rejected
            if limited:
                self._enqueue(guild, force=True)
            elif daily:
                self._tomorrow(guild)
            elif exc.status == 400:
                self.refused.add((guild, fingerprint))
                log.error("Discord refused guild %s commands (code %s)", guild, exc.code)
                if guild not in self.queue:
                    self.states[guild] = _INVALID
            elif exc.status == 403:
                if guild not in self.queue:
                    self.forced.add(guild)
                    self.states[guild] = _DENIED
            else:
                raise
            return
        finally:
            self.next_upload = monotonic() + 2

        sent = Published(fingerprint, owners, utcnow().isoformat(), day, created)
        async with self.client.store.writer() as db:
            if self.abandoned or guild in self.removed or guild in self.deleting:
                return
            self.client.store.record(db, self.application, guild, sent, roots)
            self.client.published[guild] = sent
            for key, (commands, _) in roots.items():
                self.client.known_roots[key] = commands
        log.info("Published server commands for guild %s.", guild)
        self.retry.pop(guild, None)
        if guild not in self.queue:
            self.states[guild] = _CURRENT
