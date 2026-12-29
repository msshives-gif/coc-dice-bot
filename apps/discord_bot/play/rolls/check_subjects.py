"""Skill and characteristic choices shared by /check and /keeper party."""
from __future__ import annotations

from typing import List, Optional

from discord import app_commands
from apps.discord_bot.posts.option_labels import value_for

from cocbot.campaigns import modern
from cocbot.characters.check_target import STAT_LABELS, stat_key_for
from cocbot.db.repo_skill_defs import search_skills, skill_names_by_lang
from cocbot.occupations.choices import all_skill_keys
from cocbot.characters.skill_bases import skill_bases
from cocbot.specializations import held


def subject_choices(conn, lang: str, current: str, inv, ruleset: str,
                    stat_names: bool = False, *, modern_game: Optional[bool] = None, limit=25) -> List[app_commands.Choice[str]]:
    """/check's target_or_skill choices: ``inv``'s skills by value and its characteristics, then the other skills of
    ``ruleset`` that match. `/keeper party` offers the same list with no investigator (``inv`` None) and
    ``stat_names``: the characteristics, Luck and Sanity by name, without values. For party suggestions
    ``modern_game`` comes from the channel. For an investigator, their campaigns decide instead."""
    choices: List[app_commands.Choice[str]] = []
    offered = set(all_skill_keys(conn, ruleset))
    if inv is not None or modern_game is False:   # /keeper party uses the channel's switch without an investigator
        offered -= modern.hidden(conn, inv, ruleset)
    cur = current.strip().lower()
    if inv is not None:
        by = skill_names_by_lang(conn)
        values = dict(inv.skills)
        spec_only = [k for k in held(conn, inv.id) if k not in values]   # picked, at its base
        if spec_only:
            bases = skill_bases(conn, inv)
            values.update({k: bases[k] for k in spec_only if bases.get(k) is not None})
        for key, value in sorted(values.items(), key=lambda kv: -kv[1]):
            en = by["en"].get(key, key)
            zh = by["zh"].get(key) or en
            label = en if lang == "en" or zh == en else zh if lang == "zh" else f"{en} / {zh}"
            if not cur or cur in en.lower() or cur in zh.lower() or cur in key:
                choices.append(app_commands.Choice(name=f"{label} {value} ({inv.name})"[:100], value=key))
    if inv is not None or stat_names:
        for stat, (en, zh) in STAT_LABELS.items():
            value = inv.stat(stat) if inv is not None else None
            if (value is not None or inv is None) and (not cur or cur in en.lower() or cur in zh):
                shown = en if lang == "en" else zh if lang == "zh" else f"{en} / {zh}"
                choices.append(app_commands.Choice(name=shown if value is None else f"{shown} {value}", value=en))
    seen = {c.value for c in choices}
    if inv is not None:                  # the hero's own specializations; nobody else's
        offered.update(held(conn, inv.id))
    for key, label in search_skills(conn, current, len(offered) if limit is None else limit + len(seen), lang, only=offered):
        if key not in seen:
            if stat_key_for(label):
                label = f"{label} [{key}]"
            choices.append(app_commands.Choice(name=label[:100], value=key))
    if inv is None and stat_names and cur:
        choices.sort(key=lambda choice: choice.name.casefold() != cur)
    return choices[:limit]


def subject_value(conn, lang, text, inv, ruleset, *, numeric=False, modern_game=None):
    raw = (text or "").strip()
    if numeric and raw[:7].casefold() == "target " and raw[7:].isdigit() and len(raw) <= 100:
        return raw[7:]
    # Plain names and keys already go through the typed parser, including aliases.
    if not raw or not (" / " in raw or raw.endswith((")", "]")) or raw[-1].isdigit() or len(raw) == 100):
        return text
    return value_for(text, subject_choices(conn, lang, "", inv, ruleset, stat_names=inv is None,
                                           modern_game=modern_game, limit=None))
