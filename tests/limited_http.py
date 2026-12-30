"""One rate-limited read and a subsequent upload on the real discord.py client."""
import asyncio
from contextlib import asynccontextmanager
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch


def _response(status, data):
    return SimpleNamespace(status=status, reason="test", headers={"content-type": "application/json", "Via": "test"},
                           text=AsyncMock(return_value=json.dumps(data)))


@asynccontextmanager
async def global_limit():
    """Use the pinned client's actual retry and global gate, with no network session."""
    import discord

    calls = []
    release = asyncio.Event()
    sleep = asyncio.sleep

    async def pause(delay):
        if delay == 7.25:
            await release.wait()
        else:
            await sleep(delay)

    @asynccontextmanager
    async def request(method, url, **kwargs):
        calls.append(method)
        if len(calls) == 1:
            yield _response(429, {"retry_after": 7.25, "global": True})
        else:
            yield _response(200, [])

    http = discord.http.HTTPClient(asyncio.get_running_loop(), max_ratelimit_timeout=30)
    http._HTTPClient__session = SimpleNamespace(request=request)
    http._global_over = asyncio.Event()
    http._global_over.set()
    with patch.object(discord.http.asyncio, "sleep", pause):
        yield http
        assert not http._global_over.is_set()
        later = asyncio.create_task(http.bulk_upsert_guild_commands(432, 81, []))
        await sleep(0)
        assert calls == ["GET"]
        release.set()
        await asyncio.wait_for(asyncio.shield(later), 2)
        assert http._global_over.is_set() and calls == ["GET", "GET", "PUT"]
