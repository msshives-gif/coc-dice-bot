"""Autocomplete and spelling suggestions for /keeper change."""
from __future__ import annotations

import difflib
from typing import List, Optional

import discord
from discord import app_commands

from engine.discord import replies
from apps.discord_bot.campaigns.campaign_context import resolve_campaign
from cocbot.campaigns.quick_adjust import find_investigator
from cocbot.campaigns.membership import KEEPER_ROLES
from cocbot.campaigns.service import CampaignService
from cocbot.characters.check_target import STAT_LABELS
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.text.i18n import Msg, render
from cocbot.db.repo_skill_defs import search_skills, skill_names_by_lang
from cocbot.occupations.choices import all_skill_keys
from cocbot.characters.skill_bases import skill_bases
from cocbot.specializations import held


CHANGE_CHARS = ("STR", "CON", "SIZ", "DEX", "APP", "INT", "POW", "EDU")     # what /keeper change sets (not Luck, SAN)


def change_choices(db_path: str, interaction: discord.Interaction, current: str, *, read=None) -> List[app_commands.Choice[str]]:
    """The choices for /keeper change's what (the Keeper's language): the participant named in
    the investigator option first (its characteristics, then its skills by value), then any other skill of its
    ruleset that matches. Nothing for someone who is not a Keeper of the campaign."""
    ns = getattr(interaction, "namespace", None)
    cur = (current or "").strip().lower()
    out: List[app_commands.Choice[str]] = []
    try:
        with get_conn(db_path) as conn:
            lang = replies.language(conn, interaction)
            svc = CampaignService(conn)
            camp = resolve_campaign(svc, interaction.user.id, getattr(interaction, "channel_id", None),
                                    str(read[0]) if read else getattr(ns, "campaign", None), KEEPER_ROLES)
            inv = None
            ref = str(read[1]) if read else getattr(ns, "investigator", None)
            if ref:
                try:
                    inv = svc.entry(interaction.user.id, camp.id, find_investigator(svc, interaction.user.id, camp.id,
                                                                                    ref)).investigator
                except CharacterError:
                    inv = None
            from cocbot.rulesets import default_ruleset
            offered = set(all_skill_keys(conn, inv.ruleset if inv is not None else default_ruleset()))
            if inv is not None:
                from cocbot.campaigns import modern
                offered -= modern.hidden(conn, inv)
                for stat in CHANGE_CHARS:
                    en, zh = STAT_LABELS[stat]
                    value = inv.characteristics.get(stat)
                    if not cur or cur in en.lower() or cur in zh:
                        shown = en if lang == "en" else zh if lang == "zh" else f"{en} / {zh}"
                        out.append(app_commands.Choice(name=f"{shown} {'—' if value is None else value}"[:100],
                                                       value=en))
                if not cur or cur in "believer" or cur in "信徒":
                    out.append(app_commands.Choice(name=render("fx17c3_change", lang), value="Believer"))
                if "psychic_power" in inv.talents and (not cur or cur in "psychic power" or cur in "超能力"):
                    out.append(app_commands.Choice(name=render("fx17w_psychic", lang), value="Psychic Power"))
                if inv.is_pulp and (cur or read):
                    from cocbot.campaigns.keeper_talents import catalogue
                    for key, item in catalogue().items():
                        if cur in f"talent {item.name} {key} 天赋".casefold():
                            shown = render("fx18z_pick", lang, name=item.name)
                            out.append(app_commands.Choice(name=shown[:100], value=f"talent {key}"))
                by = skill_names_by_lang(conn)
                values = dict(inv.skills)
                spec_only = [k for k in held(conn, inv.id) if k not in values]
                if spec_only:
                    bases = skill_bases(conn, inv)
                    values.update({k: bases[k] for k in spec_only if bases.get(k) is not None})
                for key, value in sorted(values.items(), key=lambda kv: -kv[1]):
                    en = by["en"].get(key, key)
                    zh = by["zh"].get(key) or en
                    label = en if lang == "en" or zh == en else zh if lang == "zh" else f"{en} / {zh}"
                    if not cur or cur in en.lower() or cur in zh.lower() or cur in key:
                        out.append(app_commands.Choice(name=f"{label} {value}"[:100], value=key))
                offered.update(held(conn, inv.id))
            else:
                for stat in CHANGE_CHARS:
                    en, zh = STAT_LABELS[stat]
                    if not cur or cur in en.lower() or cur in zh:
                        out.append(app_commands.Choice(name=en if lang == "en" else zh if lang == "zh"
                                                       else f"{en} / {zh}", value=en))
            seen = {c.value for c in out}
            for key, label in search_skills(conn, current, len(offered) if read else 25 + len(seen), lang, only=offered):
                if key not in seen:
                    out.append(app_commands.Choice(name=label[:100], value=key))
    except CharacterError:
        return []
    return out if read else out[:25]


def closest_change_name(db_path: str, err: Exception, lang: str) -> Optional[str]:
    """For /keeper change's "no skill or characteristic" refusal, the closest name (a skill or
    characteristic whose name contains what was typed, else the nearest spelling); None for any other refusal."""
    payload = err.args[0] if err.args else None
    if not isinstance(payload, Msg) or payload.code != "sw_k_kc_unknown":
        return None
    typed = str(payload.params.get("text") or "").strip()
    if not typed:
        return None
    names = {STAT_LABELS[s][i]: STAT_LABELS[s][i] for s in CHANGE_CHARS for i in (0, 1)}
    with get_conn(db_path) as conn:
        found = search_skills(conn, typed, 1, lang)
        if found:
            return render("cs_k_kc_closest", lang, name=found[0][1])
        by = skill_names_by_lang(conn)
        for code in ("en", "zh"):
            names.update({n: n for n in by[code].values() if n})
    lower = {n.lower(): n for n in names}
    near = difflib.get_close_matches(typed.lower(), list(lower), n=1, cutoff=0.6)
    return render("cs_k_kc_closest", lang, name=lower[near[0]]) if near else None
