"""Let the Keeper roll on the failed casting table from the original check."""
from __future__ import annotations

import discord

from apps.discord_bot.play.sanity.table_targets import Target
from apps.discord_bot.play.sanity.table_views import table_view
from apps.discord_bot.posts.panels import Ctx, reply_error

from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import CharacterError, InvalidState
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label
from cocbot.pulp import rules as R
from cocbot.pulp import table_effects as TE
from cocbot.rolls.service import RollService
from cocbot.ui.pulp_text import table_text
from cocbot.ui.roll_text import casting_failure


def casting_button(db_path, roll, lang):
    """An optional Keeper table roll. Applying an effect stays a separate, targeted action."""
    button = discord.ui.Button(label=label("fx18z_cast_btn", lang, 80))

    async def press(interaction):
        from apps.discord_bot.play.luck.pulp_views import rng
        from apps.discord_bot.play.sanity.sanity_day_views import send_post
        try:
            with get_conn(db_path) as conn:
                svc = CampaignService(conn)
                now = RollService(conn)._get(roll.id)
                here = svc.campaign_for_channel(interaction.channel_id)
                if (not now or not casting_failure(now) or now.replaced_by or not here
                        or here.id != roll.campaign_id or svc.channel_rules(here.id)[1].ruleset != "pulp"
                        or now.investigator_id != roll.investigator_id or now.campaign_id != here.id):
                    raise InvalidState(Msg("fx17c_talent_rules"))
                target = Target(svc.entry(interaction.user.id, here.id, now.investigator_id).investigator, here.id)
        except CharacterError as e:
            await reply_error(interaction, e, Ctx(db_path, interaction.user.id, interaction.guild_id, lang))
            return
        result = R.roll_table("failed_casting", rng())
        extras = TE.roll_extras(result, rng())
        text = table_text(result, lang, campaign=True, rolled=extras, about=target.name)
        view = table_view(db_path, lang, target, result.entry, extras)
        await send_post(interaction, text, view, allowed_mentions=discord.AllowedMentions.none())

    button.callback = press
    return button
