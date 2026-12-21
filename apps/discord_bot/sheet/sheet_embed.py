"""Build investigator lists and sheets, including the fields shared with the Keeper."""
from __future__ import annotations

import dataclasses
from typing import Dict, Mapping, Optional, Tuple

import discord

from cocbot.characters.models import STATUS_DRAFT, Investigator
from cocbot.characters.service import InvestigatorService
from cocbot.db.repo_skill_defs import skill_display_names
from cocbot.i18n import Msg, label, render, decode_msgs, localized_names
from cocbot.campaigns.service import CampaignService
from cocbot.specializations import (OWN_LANGUAGE,
                                    names_for)         # a specialization: the family in the viewer's language
from cocbot.ui.keeper_text import campaign_sheet_note, skill_cap_msg
from cocbot.campaigns.creation import (hp_in_force,      # the hit points Finish writes
                                       low_hp_in_force, creation_rules)
from cocbot.ui.creation_text import (occupation_title,           # the occupation whose rules were checked
                                     creation_notes_text)
from cocbot.export.sheet_import import sheet_field
from cocbot.campaigns.sanity_day import day_line     # Sanity lost today, for the player too
from cocbot.pulp.states import keys_of, mark_sheet      # the states beside HP
from cocbot.campaigns.carried import sheet_line
from cocbot.skill_names import skill_name
from cocbot.rolls.improvement import ticked
from cocbot import specializations as specs          # read now, from the sheet as it is
from cocbot.ui.sheet_text import ListPage, build_sheet_text

_STATUS_COLOR = {
    "draft": discord.Color.light_grey(),
    "ready": discord.Color.dark_teal(),
    "archived": discord.Color.dark_grey(),
}


def build_sheet_embed(
    inv: Investigator, skill_names: Mapping[str, str], active_here: bool = False, lang: str = "en",
    occupation=None,
) -> discord.Embed:
    text = build_sheet_text(inv, skill_names, active_here, lang, occupation)
    e = discord.Embed(title=text.title, description=text.description,
                      color=_STATUS_COLOR.get(inv.status, discord.Color.blurple()))
    for name, value, inline in text.fields:
        e.add_field(name=name, value=value or "—", inline=inline)
    e.set_footer(text=text.footer)
    return e


def build_list_embed(page: ListPage, archived_hidden: int = 0) -> discord.Embed:
    e = discord.Embed(title="Your investigators", description=page.description,
                      color=discord.Color.dark_teal())
    footer = "⭐ = active here · pick one below to open it"
    if page.footer:
        footer = f"{page.footer} · {footer}"
    if archived_hidden:
        footer += f" · {archived_hidden} archived hidden (show_archived:True)"
    e.set_footer(text=footer)
    return e


def campaign_context_for(svc: InvestigatorService, inv: Investigator, channel_id: Optional[int]):
    """The campaign context when ``inv`` is its owner's investigator in this channel's campaign."""
    cctx = CampaignService(svc.conn).context(inv.owner_user_id, channel_id)
    return cctx if cctx is not None and cctx.investigator.id == inv.id else None


def with_own_language(inv: Investigator) -> Investigator:
    """The investigator as its sheet lists it: an own language named but given no value is shown at its EDU base."""
    edu = inv.characteristics.get("EDU")
    if not inv.own_language or OWN_LANGUAGE in inv.skills or edu is None:
        return inv
    return dataclasses.replace(inv, skills={**inv.skills, OWN_LANGUAGE: int(edu)})


def sheet_embed(svc: InvestigatorService, inv: Investigator, guild_id: Optional[int],
                channel_id: Optional[int] = None, lang: str = "en") -> discord.Embed:
    """The sheet; in a campaign channel the investigator plays in, with a note naming the campaign."""
    cctx = campaign_context_for(svc, inv, channel_id)
    shown = with_own_language(cctx.investigator if cctx is not None else inv)
    shown = hp_in_force(svc.conn, shown)                    # one reading with the PDF and Finish
    names = skill_display_names(svc.conn, shown.skills.keys())
    names.update(names_for(svc.conn, list(shown.skills), lang, investigator=shown))
    ticks = mark_ticks(svc.conn, inv.id, names, lang)       # ticked skills marked in the list
    active = svc.active(inv.owner_user_id, guild_id)
    embed = build_sheet_embed(shown, names, active_here=bool(active and active.id == inv.id), lang=lang,
                              occupation=occupation_title(svc.conn, shown, lang))
    if ticks is not None:
        embed.add_field(name=ticks[0], value=ticks[1], inline=False)
    notes = creation_notes_field(svc.conn, shown, lang)      # stored when creation was finished from Review
    if notes is not None:
        embed.add_field(name=notes[0], value=notes[1], inline=False)
    made_for = made_for_field(svc.conn, inv, lang)          # in any channel, draft or finished
    if made_for is not None:
        embed.add_field(name=made_for[0], value=made_for[1], inline=False)
    if inv.imported_sheet:                                  # a draft made from an imported sheet
        imported = sheet_field(svc.conn, inv, lang)
        if imported is not None:
            embed.add_field(name=imported[0], value=imported[1], inline=False)
    if cctx is not None:
        conditions = CampaignService(svc.conn).conditions(cctx.campaign.id, inv.id)
        names = ({c: ", ".join(x.shown(c) for x in conditions) for c in ("en", "zh")} if lang == "both" and conditions
                 else [x.shown(lang) for x in conditions])      # the bot's conditions in the reader's language
        title, text = campaign_sheet_note(cctx.campaign.name, names, lang)
        text = f"{text}\n{day_line(svc.conn, cctx.campaign.id, inv.id, lang)}"[:1024]
        embed.add_field(name=title, value=text, inline=False)
        mark_sheet(embed, keys_of(conditions), lang)
    else:                                                   # marks carried, read only
        carried = sheet_line(svc.conn, inv.id, lang)
        if carried is not None:
            embed.add_field(name=carried[0], value=carried[1], inline=False)
    from apps.discord_bot.sheet.sheet_rest_views import add_main_parts      # money, weapons, fellows, portrait
    return add_main_parts(svc.conn, embed, shown, lang)


def mark_ticks(conn, investigator_id: int, names: Dict[str, str], lang: str) -> Optional[Tuple[str, str]]:
    """The investigator's ticked skills marked 📈 in ``names`` (the skills list), and the "Improvement ticks"
    field naming every ticked skill with its value now (a skill at its base is not in the list); None: no ticks. The
    player's sheet and the Keeper's draw it the same way."""
    ticks = ticked(conn, investigator_id)
    if not ticks:
        return None
    for key in ticks:
        if key in names:
            names[key] = f"{names[key]} 📈"
    listed = ", ".join(f"{skill_name(conn, k, lang)} {v}" for k, v in ticks.items())
    return label("b3_sheet_ticks_title", lang, 256), render("b3_sheet_ticks", lang, n=len(ticks), list=listed)[:1024]


def low_hp_line(conn, inv: Investigator, lang: str) -> Optional[str]:
    """For a Pulp draft made for a Pulp campaign, the hit points that campaign's rule gives it at
    Finish (said when the rule is low-pulp hit points, or when it overrides the draft's own low-pulp switch); None
    otherwise."""
    forced = low_hp_in_force(conn, inv)
    if forced is None or (not forced and not inv.low_pulp_hp):
        return None
    hp = hp_in_force(conn, inv).derived().hp_max
    return render("cs_k_made_for_low_hp" if forced else "cs_k_made_for_full_hp", lang, hp="—" if hp is None else hp)


def made_for_field(conn, inv: Investigator, lang: str) -> Optional[Tuple[str, str]]:
    """The campaign the investigator was made for (a draft: with the cap in force); None: no campaign."""
    cr = creation_rules(conn, inv)
    if cr.campaign is None:
        return None
    if inv.status == STATUS_DRAFT:
        value = render("ha_sheet_value_draft", lang, campaign=cr.campaign.name, cap=skill_cap_msg(cr.cap or 0))
        hp = low_hp_line(conn, inv, lang)            # why the sheet shows these hit points
        if hp:
            value += " · " + hp
    else:
        value = render("ha_sheet_value", lang, campaign=cr.campaign.name)
    return label("ha_sheet_title", lang, 256), value[:1024]


def creation_notes_field(conn, inv: Investigator, lang: str) -> Optional[Tuple[str, str]]:
    """The "Keeper notes (from creation)" field in the viewer's language, or None when there are none."""
    from cocbot.i18n import label
    notes = [Msg("tr3_pdf_belief", state=Msg("fx17c3_believer" if inv.believer else "fx17c3_nonbeliever"))
             if getattr(note, "code", None) == "fx17y_assumed" else note
             for note in decode_msgs(inv.creation_notes)]
    live = [Msg("fx13p_own_dup", name=specs.display_names(conn, fam, label), own=inv.own_language)
            for key, fam, label, *_ in specs.carried(conn, specs.own_language_twins(conn, inv, list(inv.skills)))]
    if not notes and not live:
        return None
    title, text = creation_notes_text([*live, *notes], lang, localized_names(conn))
    return (label("fx13p_notes_title", lang, 256) if live else title), text
