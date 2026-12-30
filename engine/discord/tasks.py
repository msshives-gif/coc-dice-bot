"""Keep interaction tasks alive until they finish, including across awaits."""
import asyncio
from contextvars import Context
from functools import partial
import logging

from engine import launch


pending = set()
_requests = set()
_late_failures = None
log = logging.getLogger(__name__)


class RequestBusy(Exception):
    """No room for another optional Discord read."""


class RequestLimit:
    """Reserve room before starting a read, including reads whose callers have left."""

    def __init__(self, maximum):
        self.maximum = maximum
        self.active = set()

    def batch(self, seconds):
        """Start each available read immediately, with one deadline for the list."""
        return partial(self._read, asyncio.get_running_loop().time() + seconds)

    async def run(self, seconds, fetch, *args, hold=None):
        return await self._read(asyncio.get_running_loop().time() + seconds, fetch, *args, hold=hold)

    async def _read(self, deadline, fetch, *args, hold=None):
        if asyncio.get_running_loop().time() >= deadline:
            raise asyncio.TimeoutError
        if len(self.active) >= self.maximum:
            raise RequestBusy
        task = asyncio.ensure_future(fetch(*args))
        self.active.add(task)
        task.add_done_callback(self.active.discard)
        if hold:
            hold(task)
        return await _until(task, deadline)


async def bounded(request, seconds):
    """Only wait for the read. Leave any processing of its result to the caller."""
    return await _until(request, asyncio.get_running_loop().time() + seconds)


async def _until(request, deadline):
    # Never cancel the request. During a global 429 sleep discord.py would
    # leave its shared gate closed and block every later REST call.
    task = asyncio.ensure_future(request)
    loop = asyncio.get_running_loop()
    accepted = False
    try:
        # wait never cancels its inputs, even if the waiter itself is cancelled.
        done, _ = await asyncio.wait((task,), timeout=deadline - loop.time())
        # Both the timer and the read can finish before the waiter gets its turn.
        if not done or loop.time() >= deadline:
            raise asyncio.TimeoutError
        accepted = True
        return task.result()
    finally:
        if not accepted:
            _requests.add(task)
            task.add_done_callback(_completed)


def _completed(task):
    global _late_failures
    _requests.discard(task)
    if task.cancelled() or (error := task.exception()) is None:
        return
    if isinstance(_resource_error(error), (MemoryError, _OutOfMemory)):
        raise SystemExit(1) from None
    if _late_failures is None:
        log.warning("Late Discord read failed (%s).", type(error).__name__)
        _late_failures = 0
        asyncio.get_running_loop().call_later(60, _summarize, context=Context())
    else:
        _late_failures += 1


def _summarize():
    global _late_failures
    if _late_failures:
        log.warning("%d more late Discord reads failed.", _late_failures)
        _late_failures = 0
        asyncio.get_running_loop().call_later(60, _summarize, context=Context())
    else:
        _late_failures = None


class _OutOfMemory(BaseException):
    """Cross discord.py's Exception handlers to the retained task's done callback."""


def _resource_error(error):
    # CommandInvokeError and even 'raise ... from None' can hide the cause.
    seen, stack = set(), [error]
    recursion = None
    while stack:
        exc = stack.pop()
        if not isinstance(exc, BaseException) or id(exc) in seen:
            continue
        if isinstance(exc, (MemoryError, _OutOfMemory)):
            return exc
        if isinstance(exc, RecursionError):
            recursion = exc
        seen.add(id(exc))
        stack.extend((exc.__cause__, exc.__context__, getattr(exc, "original", None)))
    return recursion


def propagate(error):
    """Keep broad delivery and translation fallbacks from hiding a request failure."""
    if launch._universal and (failure := _resource_error(error)) is not None:
        raise failure


def critical(it, error, *, key=None):
    """Stop on exhausted memory. Report recursion once per universal request."""
    if not launch._universal:
        return False
    failure = _resource_error(error)
    if failure is None:
        return False
    if isinstance(failure, (MemoryError, _OutOfMemory)):
        try:
            task = asyncio.current_task()
        except RuntimeError:
            task = None
        if task is None:
            raise SystemExit(1) from None
        # The gateway, live views and forms can run in tasks owned by discord.py.
        if task not in pending:
            task.add_done_callback(_finished)
        raise _OutOfMemory() from None
    extras = getattr(it, "extras", {})
    if not extras.get("recursion_reported"):
        extras["recursion_reported"] = True
        game = key or extras.get("routed_game") or getattr(launch.peek(), "key", "unselected")
        log.critical("RecursionError in game %s for interaction %s", game, it.id)
    return True


def _finished(task):
    pending.discard(task)
    if task.cancelled() or (error := task.exception()) is None:
        return
    if isinstance(_resource_error(error), (MemoryError, _OutOfMemory)):
        # asyncio propagates SystemExit from a callback to the owner of run_forever.
        raise SystemExit(1) from None
    log.error("Interaction task failed (%s)", type(error).__name__)


def schedule(handler):
    task = asyncio.create_task(handler)
    pending.add(task)
    task.add_done_callback(_finished if launch._universal else pending.discard)
