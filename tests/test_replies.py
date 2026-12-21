"""Private Discord answers and safe error wording."""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from tests.fakes import HAVE_DISCORD, fake_interaction
from tests.helpers import fresh_db


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class Replies(unittest.IsolatedAsyncioTestCase):
    async def test_long_answer_keeps_the_lines_and_buttons_private(self):
        import discord
        from apps.discord_bot.posts import replies

        it = fake_interaction(70)
        view = discord.ui.View()
        first, last = "a" * 1700, "b" * 1995 + "\n\nend"
        embeds = [discord.Embed(title="Result")]
        await replies.private(it, first + "\n" + last + "\n", view, embeds=embeds)
        self.assertEqual(it.response.calls, [("send_message", (first,), {"ephemeral": True})])
        self.assertEqual(it.followup.calls, [((last,), {"ephemeral": True, "embeds": embeds, "view": view})])

    async def test_failed_followup_logs_once_and_stops_the_answer(self):
        import discord
        from apps.discord_bot.posts import replies

        it = fake_interaction(71)
        await it.response.defer()
        expired = discord.NotFound(SimpleNamespace(status=404, reason="expired"), "Unknown interaction")
        it.followup.send = AsyncMock(side_effect=expired)
        with self.assertLogs(replies.log, "ERROR") as logs:
            sent = await replies.private(it, "x" * 2001)
        self.assertIsNone(sent)
        it.followup.send.assert_awaited_once()
        (entry,) = logs.output
        self.assertIn("Traceback", entry)
        self.assertIn("Unknown interaction", entry)

    async def test_unexpected_details_only_reach_the_log(self):
        import discord
        from apps.discord_bot.posts import replies

        it = fake_interaction(72)
        try:
            raise RuntimeError("internal detail")
        except RuntimeError as exc:
            error = exc
        with self.assertLogs(replies.log, "ERROR") as logs:
            await replies.reply_error(it, error, None)
        self.assertIn("Traceback", logs.output[0])
        self.assertIn("RuntimeError: internal detail", logs.output[0])
        self.assertEqual(it.response.calls[0][1], ("⚠️ Something went wrong. Please try again.",))
        await replies.reply_error(it, discord.HTTPException(SimpleNamespace(status=500, reason="failed"), ""), None)
        self.assertFalse(it.followup.calls)

    async def test_refusal_uses_saved_language_or_locale_when_lookup_fails(self):
        from apps.discord_bot.posts import replies
        from cocbot.characters.service import CharacterError
        from cocbot.i18n import Msg
        from cocbot.preferences import set_language

        it = fake_interaction(73)
        it.locale = "en-US"
        await it.response.defer()
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "bot.sqlite3"
            conn = fresh_db(str(db))
            set_language(conn, 73, "zh")
            conn.close()
            refusal = CharacterError(Msg("join_ruleset_mismatch", name="Lee", hero="pulp", campaign="coc7e"))
            await replies.reply_error(it, refusal, db)
            it.locale = "zh-CN"
            with patch.object(replies, "get_conn", side_effect=sqlite3.OperationalError("locked")), \
                    self.assertLogs(replies.log, "ERROR"):
                await replies.reply_error(it, CharacterError(Msg("nb_used")), db)
        text = it.followup.calls[0][0][0]
        self.assertIn("**Lee** 使用低俗克苏鲁规则", text)
        self.assertIn("标准克苏鲁的呼唤第七版", text)
        self.assertIn("此按钮已被使用过", it.followup.calls[1][0][0])
