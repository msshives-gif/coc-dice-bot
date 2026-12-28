"""Private Discord answers and safe error wording."""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from tests.fakes import HAVE_DISCORD, fake_interaction
from tests.helpers import fresh_db

if HAVE_DISCORD:
    from engine.discord import replies


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class Replies(unittest.IsolatedAsyncioTestCase):
    async def test_replayed_notice_preserves_private_editor_buttons(self):
        it = fake_interaction(1)
        await replies.update(it, content="Selected")
        self.assertEqual(it.response.calls, [("edit_message", (), {"content": "Selected"})])

    async def test_joined_pages_keep_the_original_checks_and_hidden_expiry(self):
        import discord
        from engine.discord.post_views import join_views
        from engine.discord import announcer
        from apps.discord_bot.play.post_gate import gate
        parts = [announcer.View(timeout=timeout) for timeout in (900, 1800)]
        for n in range(28):
            parts[n // 20].add_item(discord.ui.Button(label=str(n)))
        last = parts[-1].children[-1]
        callback = last.callback = AsyncMock()
        parts[-1].interaction_check = AsyncMock(return_value=True)
        joined = join_views(*parts)
        self.assertNotIn(last, joined.children)
        from apps.discord_bot.posts.questions import has_open_question
        last.keep_on_timeout = lambda: True
        self.assertTrue(has_open_question(joined))
        self.assertLessEqual(len(joined.to_components()), 5)
        gate(joined, "path", lambda: (1, 2))
        turn = fake_interaction(70)
        turn.message = SimpleNamespace(id=2001)
        await joined.children[-1].callback(turn)
        self.assertIn(last, joined.children)
        blocked = fake_interaction(70)
        with patch("apps.discord_bot.play.post_gate.refused", return_value="Left the campaign"):
            await last.callback(blocked)
        self.assertTrue(blocked.response.calls[0][2]["ephemeral"])
        callback.assert_not_awaited()
        with patch("apps.discord_bot.play.post_gate.refused", return_value=None):
            await last.callback(fake_interaction(70))
        parts[-1].interaction_check.assert_awaited_once()
        callback.assert_awaited_once()
        await joined.expire(parts[0])
        self.assertEqual(joined.children, parts[1].children)

    async def test_long_answer_keeps_the_lines_and_buttons_private(self):
        import discord

        it = fake_interaction(70)
        view = discord.ui.View()
        first, last = "a" * 1700, "b" * 1995 + "\n\nend"
        embeds = [discord.Embed(title="Result")]
        await replies.private(it, first + "\n" + last + "\n", view, embeds=embeds)
        self.assertEqual(it.response.calls, [("send_message", (first,), {"ephemeral": True})])
        self.assertEqual(it.followup.calls, [((last,), {"ephemeral": True, "embeds": embeds, "view": view})])

    async def test_failed_followup_logs_once_and_stops_the_answer(self):
        import discord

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

    async def test_a_reserved_reply_does_not_loop_if_discord_refuses_both_attempts(self):
        import discord
        from engine.discord import delivery

        it = fake_interaction(71)
        error = discord.HTTPException(SimpleNamespace(status=503, reason="busy"), "unavailable")
        it.edit_original_response = AsyncMock(side_effect=error)
        it.followup.send = AsyncMock(side_effect=error)
        await replies.defer_private(it)
        with self.assertLogs(replies.log, "WARNING"):
            with self.assertRaises(RuntimeError) as failed:
                await replies.private(it, "Your sheets")
            await replies.reply_error(it, failed.exception, None)
        it.edit_original_response.assert_awaited_once()
        it.followup.send.assert_awaited_once_with("Your sheets", ephemeral=True)
        self.assertFalse(delivery.seen(it))

    async def test_unexpected_details_only_reach_the_log(self):
        import discord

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
        from engine.errors import CharacterError
        from engine.text.i18n import Msg
        from engine.text.preferences import set_language

        it = fake_interaction(73)
        it.locale = "en-US"
        await it.response.defer()
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "bot.sqlite3"
            conn = fresh_db(str(db))
            set_language(conn, 73, "zh")
            from cocbot.campaigns.checks import plan_check
            from cocbot.rolls.service import RollService
            RollService(conn).roll_check(plan_check(conn, 73, 1, 2, "47"), 73, channel_id=2)
            conn.close()
            refusal = CharacterError(Msg("join_ruleset_mismatch", name="Lee", hero="pulp", campaign="coc7e"))
            await replies.reply_error(it, refusal, db)
            # The unexpected error and a roll display that failed after saving read the presser's saved language too.
            with self.assertLogs(replies.log, "ERROR"):
                await replies.reply_error(it, RuntimeError("internal"), db)
            from engine.discord import rolls
            broken = SimpleNamespace(Posts=lambda *_: SimpleNamespace(committed=AsyncMock(side_effect=RuntimeError)))
            it.client, it.id = SimpleNamespace(db_path=db), 74
            with patch.object(rolls, "roll_posts", broken), self.assertLogs(rolls.log, "ERROR"):
                await rolls._saved(it, SimpleNamespace(tests=[1]), True, None)
            said = [call[0][0] for call in it.followup.calls[1:]]
            self.assertEqual(said, ["⚠️ 出了点问题，请重试。", "已保存，但无法更新频道中的帖子。请用 /rolls roll:1 查看当前结果。"])
            del it.followup.calls[1:]
            it.locale = "zh-CN"
            with patch.object(replies, "get_conn", side_effect=sqlite3.OperationalError("locked")), \
                    self.assertLogs(replies.log, "ERROR"):
                await replies.reply_error(it, CharacterError(Msg("nb_used")), db)
        text = it.followup.calls[0][0][0]
        self.assertIn("**Lee** 使用低俗克苏鲁规则", text)
        self.assertIn("标准克苏鲁的呼唤第七版", text)
        self.assertIn("此按钮已被使用过", it.followup.calls[1][0][0])
