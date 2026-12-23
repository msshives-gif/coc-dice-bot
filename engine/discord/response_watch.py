"""Watch the first Discord response and log late or missing answers."""
from __future__ import annotations

import asyncio
import logging
from time import monotonic

import discord

log = logging.getLogger(__name__)


def _warn(*args):
    try:
        log.warning(*args)
    except Exception:
        pass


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
            None, _warn, "Interaction %s %r arrived %.3fs late, answer took %.3fs (late count %d)",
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
        self.deadline = asyncio.get_running_loop().call_later(90, self.finish, False)

    def __getattr__(self, name):
        method = getattr(self.response, name)
        if name not in ("send_message", "edit_message", "send_modal", "defer", "autocomplete", "pong"):
            return method

        async def answer(*args, **kwargs):
            result = await method(*args, **kwargs)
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
                loop.run_in_executor(None, _warn, "Interaction %s %r arrival delay %.3fs, " + outcome + " %.3fs",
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
