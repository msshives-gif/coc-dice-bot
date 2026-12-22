"""Draw the campaign sheet shared by the Keeper command, Console and page buttons."""
from __future__ import annotations

import discord

from apps.discord_bot.sheet.sheet_embed import build_sheet_embed
from cocbot.campaigns.service import CampaignService
from cocbot.db.repo_skill_defs import skill_display_names
from cocbot.i18n import label as _label
from cocbot.specializations import names_for
from cocbot.ui.creation_text import occupation_title
from cocbot.ui.keeper_text import sheet_conditions
from cocbot.campaigns.sanity_day import day_line
from cocbot.campaigns.sanity_used import tally_line
from cocbot.pulp.states import keys_of
from cocbot.pulp.condition_text import mark_sheet


def keeper_sheet_embed(conn, actor_id: object, campaign_id: int, investigator_id: int, lang: str) -> discord.Embed:
    """The participant's sheet for a Keeper or assistant of the campaign (an active participant only): what the
    player's own sheet view shows (the campaign's values; the campaign note that tells the player how to change them is
    left out). Refusals raise as CampaignService.entry's do."""
    from apps.discord_bot.sheet.sheet_embed import creation_notes_field, made_for_field, mark_ticks, with_own_language
    svc = CampaignService(conn)
    entry = svc.entry(actor_id, campaign_id, investigator_id)
    shown = with_own_language(entry.investigator)
    names = skill_display_names(conn, shown.skills.keys())
    names.update(names_for(conn, list(shown.skills), lang, investigator=shown))
    ticks = mark_ticks(conn, shown.id, names, lang)          # as the player's own sheet shows them
    # Show the same occupation title as on the player's sheet.
    embed = build_sheet_embed(shown, names, active_here=False, lang=lang, occupation=occupation_title(conn, shown, lang))
    # Progress towards getting used to each horror.
    used = tally_line(conn, campaign_id, investigator_id, lang)
    # Sanity lost today.
    today = (_label("s2_field_today", lang, 256),
             (day_line(conn, campaign_id, investigator_id, lang) + (f"\n{used}" if used else ""))[:1024])
    if entry.conditions:
        conditions = entry.conditions
        line = sheet_conditions(conditions, lang)
        while len(line) > 1024:
            conditions = conditions[:-1]
            line = sheet_conditions(conditions, lang) + "…"
        embed.description += "\n" + line
    # Show states beside HP.
    mark_sheet(embed, keys_of(entry.conditions), lang)
    from apps.discord_bot.sheet.sheet_pages import _add_fitting, add_main_parts
    # Reserve the condition names and HP marks before fitting skills, notes and ticks.
    fields = [(f.name, f.value) for f in embed.fields]
    embed.clear_fields()
    fields.extend(f for f in (ticks, creation_notes_field(conn, shown, lang),
                              made_for_field(conn, shown, lang), today) if f is not None)
    _add_fitting(embed, fields, lang)
    # Include money, weapons, fellow investigators and portrait.
    return add_main_parts(conn, embed, shown, lang)
