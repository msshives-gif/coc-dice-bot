"""Private Discord answers and safe error wording."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from tests.fakes import HAVE_DISCORD, fake_interaction
from tests.helpers import fresh_db


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class Replies(unittest.IsolatedAsyncioTestCase):
    async def test_long_answer_keeps_the_lines_and_buttons_private(self):
        import discord
        from apps.discord_bot.posts import replies

        it = fake_interaction(70)
        view = discord.ui.View()
        first, last = "a" * 1700, "b" * 500 + "\nend"
        await replies.private(it, first + "\n" + last, view)
        self.assertEqual(it.response.calls, [("send_message", (first,), {"ephemeral": True})])
        self.assertEqual(it.followup.calls, [((last,), {"ephemeral": True, "view": view})])

    async def test_failed_followup_is_logged_and_raised(self):
        from apps.discord_bot.posts import replies

        it = fake_interaction(71)
        await it.response.defer()
        it.followup.send = AsyncMock(side_effect=TimeoutError("expired"))
        with self.assertLogs(replies.log, "ERROR") as logs, self.assertRaises(TimeoutError):
            await replies.private(it, "receipt")
        self.assertIn("TimeoutError: expired", logs.output[0])

    async def test_unexpected_details_only_reach_the_log(self):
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

    async def test_refusal_uses_the_pressers_preference_and_ruleset_names(self):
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
        text = it.followup.calls[0][0][0]
        self.assertIn("**Lee** 使用低俗克苏鲁规则", text)
        self.assertIn("标准克苏鲁的呼唤第七版", text)
