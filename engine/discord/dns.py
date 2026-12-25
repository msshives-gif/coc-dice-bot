"""Keep the last usable HTTP addresses while DNS catches up."""
from __future__ import annotations

import asyncio
import logging
import socket
from collections import OrderedDict
from contextlib import suppress
from dataclasses import dataclass
from time import monotonic

import discord

from engine.discord.response_watch import SLOW, background_log

aiohttp = discord.http.aiohttp
log = logging.getLogger(__name__)

FRESH = 10  # Match aiohttp's normal DNS cache lifetime.
RETRY = 5
IDLE = 3600
MAX_ENTRIES = 1000


@dataclass
class _Entry:
    addresses: list
    updated: float
    used: float
    next_address: int = 0
    timer: asyncio.TimerHandle | None = None
    served_age: float | None = None
    retry_at: float = 0

    def answer(self):
        # TCPConnector's round robin normally lives in its disabled DNS cache.
        i = self.next_address
        self.next_address = (i + 1) % len(self.addresses)
        return self.addresses[i:] + self.addresses[:i]

    def cancel_timer(self):
        if self.timer:
            self.timer.cancel()
            self.timer = None


class CachedResolver(aiohttp.abc.AbstractResolver):
    def __init__(self, resolver, family=socket.AF_UNSPEC):
        self._resolver = resolver
        self._entries = OrderedDict()
        self._pending = {}  # Independent of cache eviction and caller cancellation.
        self._warn_after = OrderedDict()
        self._fixed = {("discord.com", 443, family), ("gateway.discord.gg", 443, family)}
        self._gateway = None
        self._sweep = None
        self._closed = False

    def _periodic(self, key):
        return key in self._fixed or key == self._gateway

    def keep_gateway(self, host, port, family):
        """READY can name a regional resume host before we ever connect to it."""
        if self._closed:
            return
        previous = self._gateway
        self._gateway = key = host, port, family
        if previous in self._entries and not self._periodic(previous):
            self._entries[previous].cancel_timer()
        entry = self._entries.get(key)
        if entry is None or entry.timer is None:
            self._start(key, entry)

    async def resolve(self, host, port=0, family=socket.AF_INET):
        if self._closed:
            raise OSError("Resolver closed")
        key = host, port, family
        entry = self._entries.get(key)
        if entry is None:
            # Only the caller's own deadline applies. A cancelled waiter must
            # neither lose a late answer nor start a second native lookup.
            task = self._start(key, None)
            try:
                entry = await asyncio.shield(task)
            except asyncio.CancelledError:
                if self._closed and task.cancelled():
                    raise OSError("Resolver closed") from None
                raise
        else:
            self._entries.move_to_end(key)
            now = monotonic()
            entry.used = now
            age = now - entry.updated
            if age >= FRESH:
                if entry.served_age is None:
                    entry.served_age = age
                    if entry.retry_at:
                        background_log(log.info, "HTTP %s DNS served kept addresses aged %.1fs after refresh failure",
                                       host, age)
                if now >= entry.retry_at:
                    with suppress(Exception):
                        self._start(key, entry)
        return entry.answer()

    def _start(self, key, entry):
        if key in self._pending:
            return self._pending[key]
        if entry:
            entry.cancel_timer()
        lookup = self._lookup(key, entry)
        try:
            task = asyncio.create_task(lookup)
        except Exception:
            lookup.close()
            raise
        self._pending[key] = task

        def finished(done):
            self._pending.pop(key, None)
            if not done.cancelled():
                done.exception()  # A background refresh may have no waiter.

        task.add_done_callback(finished)
        return task

    async def _lookup(self, key, entry):
        host, port, family = key
        start = monotonic()
        try:
            addresses = await self._resolver.resolve(host, port, family=family)
            if not addresses:
                raise OSError("No addresses")
        except Exception as exc:
            if entry:
                entry.retry_at = monotonic() + RETRY
            with suppress(Exception):
                self._report(host, entry, start, type(exc).__name__)
            raise
        else:
            now = monotonic()
            if entry and now - start > SLOW:
                with suppress(Exception):
                    self._report(host, entry, start, None)
            # The old entry may have aged out during an in-flight refresh.
            # A concurrent miss still joined this task and must get its result.
            if key not in self._entries:
                entry = _Entry(addresses, now, now)
                self._entries[key] = entry
                if len(self._entries) > MAX_ENTRIES:
                    oldest = next(k for k in self._entries if not self._periodic(k))
                    self._entries.pop(oldest).cancel_timer()
            else:
                entry.addresses = addresses
                entry.updated = now
                entry.next_address = 0
                entry.served_age = None
                entry.retry_at = 0
            return entry
        finally:
            # A broken timer must never replace a result or the original DNS error.
            if not self._closed:
                with suppress(Exception):
                    if entry and key in self._entries and self._periodic(key):
                        delay = RETRY if entry.retry_at else FRESH
                        entry.timer = asyncio.get_running_loop().call_later(delay, self._refresh, key, entry)
                self._schedule_sweep()

    def _refresh(self, key, entry):
        entry.timer = None
        if not self._closed and self._periodic(key):
            with suppress(Exception):
                self._start(key, entry)

    def _schedule_sweep(self):
        if self._sweep is None and (self._entries or self._warn_after):
            with suppress(Exception):
                self._sweep = asyncio.get_running_loop().call_later(60, self._expire)

    def _expire(self):
        self._sweep = None
        now = monotonic()
        for key, entry in list(self._entries.items()):
            if not self._periodic(key) and now - entry.used >= IDLE:
                self._entries.pop(key).cancel_timer()
        for host, until in list(self._warn_after.items()):
            if now >= until:
                del self._warn_after[host]
        self._schedule_sweep()

    def _report(self, host, entry, start, error):
        now = monotonic()
        if error:
            if now < self._warn_after.get(host, 0):
                return
            self._warn_after[host] = now + 3600
            self._warn_after.move_to_end(host)
            if len(self._warn_after) > MAX_ENTRIES:
                self._warn_after.popitem(last=False)
        if entry is None:
            detail = "no previous addresses"
        elif entry.served_age is not None:
            detail = f"served kept addresses aged {entry.served_age:.1f}s, now {now - entry.updated:.1f}s"
        else:
            detail = f"idle, previous addresses aged {now - entry.updated:.1f}s"
        background_log(log.warning if error else log.info, "HTTP %s DNS %s took %.3fs (%s, %s)",
                       host, "refresh" if entry else "lookup", now - start, error or "success", detail)

    async def close(self):
        if self._closed:
            return
        self._closed = True
        if self._sweep:
            self._sweep.cancel()
        for entry in self._entries.values():
            entry.cancel_timer()
        pending = list(self._pending.values())
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        self._entries.clear()
        self._warn_after.clear()
        await self._resolver.close()


async def install(http):
    resolver = CachedResolver(aiohttp.DefaultResolver())
    try:
        http.connector = aiohttp.TCPConnector(limit=0, resolver=resolver, use_dns_cache=False)
    except Exception:
        await resolver.close()
        raise
    return resolver
