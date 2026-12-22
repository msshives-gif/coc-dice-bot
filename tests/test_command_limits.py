"""Discord refuses the whole command upload, and the bot then exits at start-up, when one command breaks a limit: a
description over 100 characters did that on 2026-12-19 (/keeper party, 101 characters). Every command, option and
choice the bot registers is checked here against the limits Discord enforces at the upload."""
import asyncio
import os
import tempfile
import unittest

from tests.helpers import fresh_db
from tests.fakes import HAVE_DISCORD

if HAVE_DISCORD:
    from engine.discord.bot import GameBot, register_commands


def _problems(cmd, path, out):
    name = (path + " " + cmd.name).strip()
    if not 1 <= len(getattr(cmd, "description", "") or "") <= 100:
        out.append((name, "description"))
    if not 1 <= len(cmd.name) <= 32:
        out.append((name, "name"))
    params = getattr(cmd, "parameters", None) or []
    if len(params) > 25:
        out.append((name, "more than 25 options"))
    for p in params:
        if not 1 <= len(str(p.description or "")) <= 100:
            out.append((name + " " + p.name, "option description"))
        if not 1 <= len(p.name) <= 32:
            out.append((name + " " + p.name, "option name"))
        choices = getattr(p, "choices", None) or []
        if len(choices) > 25 or any(not 1 <= len(str(c.name)) <= 100 for c in choices):
            out.append((name + " " + p.name, "choices"))
    subs = getattr(cmd, "commands", None) or []
    if len(subs) > 25:
        out.append((name, "more than 25 subcommands"))
    for sub in subs:
        _problems(sub, name, out)


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class CommandLimitTests(unittest.TestCase):
    def test_every_command_fits_discords_upload_limits(self):
        from apps.discord_bot.campaigns.campaign_cog import CampaignCog
        from apps.discord_bot.keeper.keeper_cog import KeeperCog
        from apps.discord_bot.sheet.characters_cog import CharacterCog
        from apps.discord_bot.play.luck.pulp_cog import PulpCog

        async def build():
            tmp = tempfile.TemporaryDirectory()
            self.addCleanup(tmp.cleanup)
            db = os.path.join(tmp.name, "bot.sqlite3")
            fresh_db(db).close()
            bot = GameBot(db_path=db)
            for cog in (CharacterCog(bot, db), CampaignCog(bot, db), KeeperCog(bot, db), PulpCog(bot, db)):
                await bot.add_cog(cog)
            register_commands(bot)
            out = []
            for c in bot.tree.get_commands():
                _problems(c, "", out)
            await bot.close()
            return out

        self.assertEqual(asyncio.run(build()), [])
