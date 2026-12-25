"""A fresh HTTP connection after a quiet table must not wait for DNS again."""
import asyncio
import socket
from contextlib import nullcontext
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from engine.discord import bot as main, dns


class AddressRefresh(IsolatedAsyncioTestCase):
    def setUp(self):
        self.source = AsyncMock()
        self.resolver = dns.CachedResolver(self.source)
        self.addAsyncCleanup(self.resolver.close)

    async def test_cold_callers_share_one_slow_lookup(self):
        started = asyncio.Event()
        release = asyncio.Event()

        async def lookup(*args, **kwargs):
            started.set()
            await release.wait()
            return ["first"]

        self.source.resolve.side_effect = lookup
        first, second = [asyncio.create_task(self.resolver.resolve("dice.invalid")) for _ in range(2)]
        await asyncio.wait_for(started.wait(), 1)
        self.assertFalse(first.done())
        first.cancel()
        # Advance past the lost-packet delay without making the suite sleep for five seconds.
        loop = asyncio.get_running_loop()
        clock = loop.time
        with patch.object(loop, "time", lambda: clock() + 5):
            await asyncio.sleep(0.01)
        release.set()
        self.assertEqual(await second, ["first"])
        self.source.resolve.assert_awaited_once()

    async def test_serve_through_delay_and_failure_then_pick_up_change(self):
        slow = asyncio.Event()
        release = asyncio.Event()
        failed = asyncio.Event()
        changed = asyncio.Event()
        replies = iter(["old", failed, slow])

        async def lookup(*args, **kwargs):
            reply = next(replies)
            if reply == "old":
                return ["old"]
            reply.set()
            if reply is failed:
                raise OSError("offline")
            await release.wait()
            changed.set()
            return ["new"]

        self.source.resolve.side_effect = lookup

        async def address():
            return await asyncio.wait_for(self.resolver.resolve("discord.com", 443, socket.AF_UNSPEC), 0.3)

        with patch.object(dns, "FRESH", 0.05), patch.object(dns, "RETRY", 0.05):
            self.assertEqual(await address(), ["old"])
            await asyncio.wait_for(failed.wait(), 1)
            self.assertEqual(await address(), ["old"])
            await asyncio.wait_for(slow.wait(), 1)
            loop = asyncio.get_running_loop()
            clock = loop.time
            with patch.object(loop, "time", lambda: clock() + 5):
                await asyncio.sleep(0.01)
            self.assertEqual(await address(), ["old"])
            release.set()
            await asyncio.wait_for(changed.wait(), 1)
        self.assertEqual(await address(), ["new"])

    async def test_timer_failure_preserves_answer_and_address_rotation(self):
        self.source.resolve.return_value = ["a", "b"]
        loop = asyncio.get_running_loop()
        schedule = loop.call_later

        def schedule_unless_refresh(delay, callback, *args, **kwargs):
            if callback == self.resolver._refresh:
                raise RuntimeError("no timer")
            return schedule(delay, callback, *args, **kwargs)

        with patch.object(loop, "call_later", schedule_unless_refresh):
            first = await self.resolver.resolve("discord.com", 443, socket.AF_UNSPEC)
        second = await self.resolver.resolve("discord.com", 443, socket.AF_UNSPEC)
        self.assertEqual((first, second), (["a", "b"], ["b", "a"]))

    async def test_idle_hosts_refresh_and_shutdown_drains_both(self):
        active = set()
        seen = set()
        refreshing = asyncio.Event()

        async def lookup(host, port, family):
            key = host, port, family
            if key not in seen:
                seen.add(key)
                return ["first"]
            active.add(key)
            if len(active) == 2:
                refreshing.set()
            try:
                await asyncio.sleep(5)
            finally:
                active.remove(key)

        self.source.resolve.side_effect = lookup
        with patch.object(dns, "FRESH", 0.02):
            await self.resolver.resolve("discord.com", 443, socket.AF_UNSPEC)
            await self.resolver.resolve("discord.com", 80, socket.AF_UNSPEC)
            await self.resolver.resolve("discord.com", 443, socket.AF_INET)
            self.resolver.keep_gateway("gateway-region.discord.gg", 443, socket.AF_UNSPEC)
            await asyncio.wait_for(refreshing.wait(), 1)
            self.assertEqual(active, {("discord.com", 443, socket.AF_UNSPEC),
                                      ("gateway-region.discord.gg", 443, socket.AF_UNSPEC)})
            await self.resolver.close()
        self.assertFalse(active)
        self.source.close.assert_awaited_once()
        self.assertFalse(asyncio.all_tasks() - {asyncio.current_task()})


class OfflineLogin(IsolatedAsyncioTestCase):
    async def test_reopen_with_fallback_after_custom_and_default_sessions(self):
        bot = main.GameBot(":memory:")
        bot.http.request = AsyncMock(side_effect=RuntimeError("stop before network"))
        for fallback in (False, True, True):
            failure = patch.object(dns.aiohttp, "DefaultResolver", side_effect=TypeError)
            async with bot:
                with (failure if fallback else nullcontext()), self.assertRaisesRegex(RuntimeError, "stop before network"):
                    await bot.login("offline")
                session = bot.http._HTTPClient__session
                self.assertFalse(session.closed)
                self.assertEqual(session.connector.use_dns_cache, fallback)
            self.assertTrue(session.closed)
            bot.clear()
