"""Watch the first Discord response and log late or missing answers."""
from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import wraps
from weakref import WeakKeyDictionary
from dataclasses import dataclass
from time import monotonic

import discord

from engine import launch
from engine.discord import notifications

log = logging.getLogger(__name__)


_diagnostics = ThreadPoolExecutor(1, thread_name_prefix="diagnostics")
_watches = WeakKeyDictionary()


def _executor():
    return _diagnostics if launch._universal else None


def _write(method, *args):
    try:
        method(*args)
    except Exception:
        pass


def background_log(method, *args):
    """Keep a slow or broken diagnostic sink out of the request path."""
    try:
        asyncio.get_running_loop().run_in_executor(_executor(), _write, method, *args)
    except Exception:
        pass  # The loop or its executor is shutting down.


def _warn(*args):
    _write(log.warning, *args)


def _background_warning(*args):
    background_log(log.warning, *args)


SLOW = 0.5


@contextmanager
def running(entry):
    """Attribute a late tick to the longest synchronous stretch that held it up."""
    if not _watches:
        yield
        return
    loop = asyncio.get_running_loop()
    watch = _watches.get(loop)
    if watch is None:
        yield
        return
    start = loop.time()
    game = launch.peek()
    try:
        yield
    finally:
        end = loop.time()
        if end >= watch.due and end - start > watch.longest:
            watch.longest = end - start
            watch.owner = (game.key if game else "-", entry)


@dataclass
class _Watch:
    due: float
    owner: tuple | None = None
    longest: float = 0


class _Measured:
    """Observe each uninterrupted coroutine step. Never count time suspended in an await."""
    def __init__(self, entry, coroutine):
        self.entry = entry
        self.coroutine = coroutine

    def __await__(self):
        iterator = self.coroutine.__await__()
        advance, value = iterator.send, None
        while True:
            try:
                with running(self.entry):
                    waiting = advance(value)
            except StopIteration as done:
                return done.value
            try:
                value = yield waiting
                advance = iterator.send
            except GeneratorExit:
                iterator.close()
                raise
            except BaseException as error:
                advance, value = iterator.throw, error


def measured(entry):
    def decorate(callback):
        if not launch._universal:
            return callback

        @wraps(callback)
        async def timed(*args, **kwargs):
            if not _watches:
                return await callback(*args, **kwargs)
            label = entry(*args, **kwargs) if callable(entry) else entry
            return await _Measured(label, callback(*args, **kwargs))
        return timed
    return decorate


def watch_loop(closed):
    """Schedule from the actual wake-up so one stall produces one warning."""
    loop = asyncio.get_running_loop()

    watch = _Watch(loop.time())
    if launch._universal:
        _watches[loop] = watch

    def tick(due):
        if closed():
            return
        now = loop.time()
        if now - due > SLOW:
            if launch._universal:
                game, entry = watch.owner or ("-", "unattributed")
                _background_warning("Event loop wake-up delayed %.3fs (game %s, entry %s)", now - due, game, entry)
            else:
                _background_warning("Event loop wake-up delayed %.3fs", now - due)
        watch.due, watch.owner, watch.longest = now + 0.1, None, 0
        loop.call_at(now + 0.1, tick, now + 0.1)

    tick(loop.time())


@dataclass
class _Attempt:
    start: float
    status: int | str = "pending"
    end: float | None = None
    backoff: bool = False


# Only the task awaiting the first response owns these measurements. Neither
# child tasks nor later follow-ups inherit them. Never retain URLs or headers.
_attempts = {}


def _details(attempts, start, now):
    parts = []
    for i, attempt in enumerate(attempts):
        part = f"+{attempt.start - start:.3f}s status={attempt.status}"
        if attempt.end is not None:
            part += f" http={attempt.end - attempt.start:.3f}s"
            if attempt.backoff:
                # discord.py sleeps after reading the body. This interval
                # includes any delay resuming the task after the sleep.
                until = attempts[i + 1].start if i + 1 < len(attempts) else now
                part += f" backoff_gap={until - attempt.end:.3f}s"
        parts.append(part)
    return " | ".join(parts) or "no HTTP attempt observed"


def _quiet(hook):
    """A diagnostic hook runs inside the request it observes: it must never fail that request."""
    async def guarded(session, ctx, params):
        try:
            await hook(session, ctx, params)
        except Exception:
            pass
    return guarded


def http_trace():
    """Diagnostics never stop startup: None leaves the session untraced."""
    try:
        return _http_trace()
    except Exception:
        _warn("HTTP timing is off: the installed HTTP client has no usable trace hooks")
        return None


def _http_trace():
    """Observe the existing session. Connection creation includes DNS and TLS in aiohttp."""
    # Use the HTTP implementation loaded by discord.py 2.7.1.
    trace = discord.http.aiohttp.TraceConfig()

    async def start(session, ctx, params):
        ctx.host = params.url.raw_host
        ctx.phases = {}
        ctx.attempt = None
        attempts = _attempts.get(asyncio.current_task())
        if attempts is not None and params.url.path.endswith("/callback"):
            ctx.attempt = _Attempt(monotonic())
            attempts.append(ctx.attempt)

    def finish(ctx, phase):
        began = ctx.phases.pop(phase, None)
        if began is None:
            return
        duration = monotonic() - began
        if phase == "DNS" and "connect/TLS" in ctx.phases:
            ctx.phases["connect/TLS"] += duration  # report the lookup only once
        if duration > SLOW:
            _background_warning("HTTP %s %s took %.3fs", ctx.host, phase, duration)

    def phase(name, begin, end):
        async def entered(session, ctx, params):
            ctx.phases[name] = monotonic()

        async def left(session, ctx, params):
            finish(ctx, name)

        begin.append(_quiet(entered))
        end.append(_quiet(left))

    async def headers(session, ctx, params):
        if attempt := ctx.attempt:
            response = params.response
            attempt.status = response.status
            attempt.end = monotonic()
            attempt.backoff = (response.status >= 500 or response.status == 429 and "Via" in response.headers
                               or response.headers.get("X-Ratelimit-Remaining") == "0")

    async def body(session, ctx, params):
        if ctx.attempt:
            ctx.attempt.end = monotonic()

    async def failed(session, ctx, params):
        if attempt := ctx.attempt:
            attempt.end = monotonic()
            attempt.status = type(params.exception).__name__
            attempt.backoff = getattr(params.exception, "errno", None) in (54, 10054)
        for name in reversed(tuple(ctx.phases)):
            finish(ctx, name)

    trace.on_request_start.append(notifications.before_request)
    trace.on_request_end.append(notifications.after_request)
    trace.on_request_start.append(_quiet(start))
    trace.on_request_end.append(_quiet(headers))
    trace.on_response_chunk_received.append(_quiet(body))
    trace.on_request_exception.append(_quiet(failed))
    phase("DNS", trace.on_dns_resolvehost_start, trace.on_dns_resolvehost_end)
    phase("connect/TLS", trace.on_connection_create_start, trace.on_connection_create_end)
    phase("pool", trace.on_connection_queued_start, trace.on_connection_queued_end)
    return trace


def _control(it):
    data = getattr(it, "data", None) or {}
    if "custom_id" in data:
        # Screen detail can include typed names. Untagged IDs are opaque, even on old posts.
        kind, sep, rest = data["custom_id"].partition(":")
        if kind == "screen" and ":" in rest:
            return "screen:" + rest.partition(":")[0]
        return kind if sep else "component"
    return getattr(getattr(it, "command", None), "qualified_name", None) or data.get("name") or "?"


# Arrival alone can be clock skew. Report the first immediately, then one sample and
# count per minute, even if the burst stops before another interaction arrives.
_late_count = 0
_next_late = 0.0


def _report_late(sample):
    global _late_count, _next_late
    try:
        _next_late = monotonic() + 60
        asyncio.get_running_loop().run_in_executor(
            _executor(), _warn, "Interaction %s %r arrived %.3fs late, answer took %.3fs (late count %d)",
            *sample, _late_count)
    except Exception:
        pass
    _late_count = 0


class _TimedResponse:
    """Time the initial Discord answer, including a defer, independently of later edits and delivery."""

    _timed = True  # seen through engine/discord/delivery.py's recorder too

    def __init__(self, it):
        self.start = monotonic()
        self.late = max(0.0, (discord.utils.utcnow() - it.created_at).total_seconds())
        self.it = it
        self.response = it.response
        self.attempted = False
        self.deadline = asyncio.get_running_loop().call_later(90, self.finish, False)

    def __getattr__(self, name):
        method = getattr(self.response, name)
        if name not in ("send_message", "edit_message", "send_modal", "defer", "autocomplete", "pong"):
            return method

        async def answer(*args, **kwargs):
            first = not self.attempted
            self.attempted = True
            started = monotonic()
            task = asyncio.current_task()
            if first:
                attempts = _attempts[task] = []
            try:
                result = await method(*args, **kwargs)
            except Exception as exc:
                if first:
                    try:
                        now = monotonic()
                        _background_warning(
                            "Interaction %s %r first %s failed, %.3fs before call, %.3fs in call, "
                            "%s status=%s code=%s, attempts %s", self.it.id, _control(self.it), name,
                            started - self.start, now - started, type(exc).__name__, getattr(exc, "status", None),
                            getattr(exc, "code", None), _details(attempts, self.start, now))
                    except Exception:
                        pass
                raise
            finally:
                if first:
                    _attempts.pop(task, None)
            try:
                now = monotonic()
                if first and attempts and (now - self.start > SLOW or len(attempts) > 1):
                    _background_warning("Interaction %s first %s, %.3fs before call, %.3fs in call, attempts %s",
                                        self.it.id, name, started - self.start, now - started,
                                        _details(attempts, self.start, now))
            except Exception:
                pass  # Discord already accepted the answer.
            self.finish()
            return result
        return answer

    def finish(self, answered=True):
        global _late_count
        try:
            if self.deadline is None:
                return
            self.deadline.cancel()
            self.deadline = None
            now = monotonic()
            elapsed = now - self.start
            if answered and self.late <= 2 and elapsed <= 2:
                return
            loop = asyncio.get_running_loop()
            sample = (self.it.id, _control(self.it), self.late, elapsed)
            if not answered or elapsed > 2:
                outcome = "answer took" if answered else "unanswered after"
                loop.run_in_executor(_executor(), _warn, "Interaction %s %r arrival delay %.3fs, " + outcome + " %.3fs",
                                     *sample)
            else:
                _late_count += 1
                if _late_count == 1:
                    if now >= _next_late:
                        _report_late(sample)
                    else:
                        loop.call_later(_next_late - now, _report_late, sample)
        except Exception:
            pass  # Diagnostics must never change the answer or mask its exception.


def watch_response(it):
    """Dispatch precedes checks, live callbacks and dead-button recovery. discord.py 2.7 caches
    the response in _cs_response. Keep the original object responsible for every operation."""
    try:
        if getattr(it.response, "_timed", False) is True:
            return it.response
        timer = _TimedResponse(it)
        if isinstance(it, discord.Interaction):
            it._cs_response = timer
        else:
            it.response = timer
        return timer
    except Exception:
        return None
