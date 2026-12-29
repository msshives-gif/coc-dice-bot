"""Private transfer of forms. Only the game interprets fields or decides who may read them."""
import asyncio
from io import BytesIO
import re

import discord

from engine import launch
from engine.forms import precheck
from engine.text import limits

NOTES_SHOWN = 12


class DownloadError(Exception):
    pass


def filename_stem(name, fallback):
    return re.sub(r"[^\w.-]+", "_", name or "").strip("._")[:60] or fallback


async def download(it, file, *, maximum=None, seconds=15, deferred=False, errors=(discord.HTTPException, OSError)):
    """Omit maximum only when admission has already checked the declared size."""
    if maximum is not None and precheck(file.size, maximum):
        raise DownloadError("size")
    if not deferred:
        await it.response.defer(ephemeral=True, thinking=True)
    try:
        if seconds is None:
            return await file.read()
        if not hasattr(asyncio, "timeout"):  # Python 3.10 has a separate asyncio.TimeoutError.
            try:
                return await asyncio.wait_for(file.read(), seconds)
            except asyncio.TimeoutError:
                raise DownloadError("fetch") from None
        async with asyncio.timeout(seconds):
            return await file.read()
    except errors:
        raise DownloadError("fetch") from None


async def attachment(it, file, read, **options):
    data = await download(it, file, **options)
    return await launch.blocking(read, data)


async def private_file(it, data, filename, lines, spill):
    pdf = discord.File(BytesIO(data), filename=filename)
    text = "\n".join(lines)
    if len(text) > limits.MESSAGE:
        details = discord.File(BytesIO(text.encode("utf-8")), filename="notes.txt")
        await it.followup.send(lines[0] + "\n" + spill(), ephemeral=True, files=[pdf, details])
    else:
        await it.followup.send(text, ephemeral=True, file=pdf)


def report_text(head: list[str], notes: list[str], more, last: str, limit: int = limits.MESSAGE) -> str:
    """The import's message within Discord's limit: the head, as many whole notes as fit (at most NOTES_SHOWN), the
    count of the rest (``more(n)``) and the last line (what Review holds), the count and the last line always kept.
    A head too long for even that is fitted by the one rule, the last line still whole."""
    for shown in range(min(len(notes), NOTES_SHOWN), -1, -1):
        rest = len(notes) - shown
        text = "\n".join([*head, *notes[:shown], *([more(rest)] if rest else []), last])
        if len(text) <= limit:
            return text
    tail = "\n".join(filter(None, (more(len(notes)) if notes else "", last)))
    return "\n".join(filter(None, (limits.fit("\n".join(head), limit - len(tail) - 1), limits.fit(tail, limit))))


def fit_report(text, fields, limit=limits.MESSAGE):
    """Keep controls with the report and retain the full private text as a single attachment."""
    if len(text) <= limit:
        return text
    fields["quote"] = text
    head, *notes = text.splitlines()
    return report_text([head], notes, lambda n: f"+{n}", "📎 Review.txt", limit=limit)


async def queued(work, waiting):
    """Notify once if work is still waiting for an executor or an inner slot."""
    started = asyncio.Event()
    loop = asyncio.get_running_loop()
    job = asyncio.create_task(launch.blocking(work, lambda: loop.call_soon_threadsafe(started.set)))
    try:
        await asyncio.wait({job}, timeout=0.25)
        if not started.is_set() and not job.done():
            await waiting()
        return await job
    finally:
        if not job.done():
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
