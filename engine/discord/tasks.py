"""Keep interaction tasks alive until they finish, including across awaits."""
import asyncio
import logging

from engine import launch


pending = set()
_requests = set()
log = logging.getLogger(__name__)


async def bounded(request, seconds):
    """Bound the single startup read's wait."""
    # Never cancel the request. During a global 429 sleep discord.py would
    # leave its shared gate closed and block every later REST call.
    task = asyncio.ensure_future(request)
    try:
        return await asyncio.wait_for(asyncio.shield(task), seconds)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        # Keep a strong reference and retrieve late errors without logging their contents.
        _requests.add(task)
        task.add_done_callback(_completed)
        raise


def _completed(task):
    _requests.discard(task)
    if not task.cancelled() and isinstance(_resource_error(task.exception()), (MemoryError, _OutOfMemory)):
        raise SystemExit(1) from None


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
