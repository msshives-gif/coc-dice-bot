"""Resolve what a `/check` argument means for the invoking player.

Pure application logic (no Discord). Given the raw text a player typed, the
player's ID and the guild, decide the target number:

1. A number (1-999)              -> used as-is, no character needed.
2. A characteristic / Luck / SAN -> the active investigator's current value.
3. A skill name (EN/ZH/alias)    -> the active investigator's trained value,
                                    else the skill's base (derived bases such
                                    as Dodge = DEX/2 use the investigator).
   With no active investigator, non-derived skills fall back to the base
   value, as before; derived skills need an investigator.

In a campaign channel the caller passes the campaign view of the player's
investigator (``investigator=``) so the campaign's current HP/SAN/Luck are
used instead of the personal collection's.

Skills are resolved under the ruleset in force: the investigator's own;
with no investigator, ``ruleset`` (the campaign's, from the caller) or else the
default ruleset. A skill that ruleset does not offer (the Pulp-only skills for
standard 7e) is an unknown skill, as before Pulp support existed.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, replace
from typing import Dict, Optional

from cocbot.characters.models import Investigator
from cocbot.characters.service import InvestigatorService
from cocbot.db.repo_skill_defs import guess_lang, resolve_skill
from engine.text.i18n import Msg
from cocbot.mechanics.derived import eval_derived_formula
from cocbot.rulesets import base_override, default_ruleset
from cocbot import specializations as specs
from engine.errors import ValidationError
from cocbot.specializations import split_name, OWN_LANGUAGE, is_own_language_name

NUMERIC_MIN, NUMERIC_MAX = 1, 999

# key -> (EN display, ZH display)
STAT_LABELS: Dict[str, tuple] = {
    "STR": ("STR", "力量"), "CON": ("CON", "体质"), "SIZ": ("SIZ", "体型"), "DEX": ("DEX", "敏捷"),
    "APP": ("APP", "外貌"), "INT": ("INT", "智力"), "POW": ("POW", "意志"), "EDU": ("EDU", "教育"),
    "LUCK": ("Luck", "幸运"), "SAN": ("SAN", "理智"),
}

_STAT_ALIASES: Dict[str, str] = {
    "str": "STR", "strength": "STR", "力量": "STR",
    "con": "CON", "constitution": "CON", "体质": "CON",
    "siz": "SIZ", "size": "SIZ", "体型": "SIZ", "体形": "SIZ",     # both spellings
    "dex": "DEX", "dexterity": "DEX", "敏捷": "DEX",
    "app": "APP", "appearance": "APP", "外貌": "APP", "外表": "APP",
    "int": "INT", "intelligence": "INT", "idea": "INT", "智力": "INT", "灵感": "INT",
    "pow": "POW", "power": "POW", "意志": "POW",
    "edu": "EDU", "education": "EDU", "know": "EDU", "教育": "EDU", "知识": "EDU",
    "luck": "LUCK", "幸运": "LUCK", "运气": "LUCK",
    "san": "SAN", "sanity": "SAN", "理智": "SAN", "san值": "SAN",
}


# Named rolls on a characteristic: the typed text -> its canonical name. CheckTarget.alias keeps
# it, so a talent can tell an Idea roll from an INT roll (cocbot/pulp/data.py NAMED_ROLLS).
_NAMED_ROLL_ALIASES: Dict[str, str] = {"idea": "idea", "灵感": "idea", "know": "know", "知识": "know"}


def named_roll_for(text: str) -> str:
    """The canonical named roll ("idea", "know") the text is, or "" for anything else."""
    return _NAMED_ROLL_ALIASES.get(text.strip().lower(), "")


def stat_key_for(text: str) -> Optional[str]:
    return _STAT_ALIASES.get(text.strip().lower())


_ACTIVE = object()   # sentinel: use the player's active personal investigator


class CheckTargetError(Exception):
    """User-facing explanation of why the check cannot be rolled."""


@dataclass(frozen=True)
class CheckTarget:
    value: int
    label: str                      # e.g. "Spot Hidden" / "STR" / "Target 60"
    detail: str                     # e.g. "trained", "base", "DEX=60 → DEX/2=30"
    kind: str                       # "numeric" | "characteristic" | "skill"
    investigator: Optional[Investigator] = None
    base_value: Optional[int] = None
    key: Optional[str] = None       # skill key or characteristic key ("LUCK", "SAN", ...); None for numbers
    alias: str = ""                 # the named roll typed ("idea" for INT, "know" for EDU); "" otherwise
    typed_number: Optional[str] = None


def _untrained_specialization(conn: sqlite3.Connection, text: str, lang: str, pending):
    """(Keeper Rulebook pp. 54, 66-67): "/check Survival (Sea)" for a specialization no sheet names yet is
    rolled at its family's base, whoever else has it. A planner can carry the definition until the roll is agreed.
    The next cleanup removes unused definitions. A tick can restore one (cocbot.rolls.improvement).
    Not for the families whose base is
    typed by the person naming one (Fighting, Firearms, a custom skill): their base is not known."""
    parsed = specs.parse_name(conn, text)
    if parsed is None or parsed[0] in specs.TYPED_BASE:
        return None
    try:
        if pending is None:
            key = specs.ensure(conn, *parsed)
        else:
            key, label, exists = specs.prepare(conn, *parsed)
            if not exists:
                family = parsed[0]
                parent = resolve_skill(family, lang=lang, conn=conn)
                if parent is None:
                    return None
                pending.append((key, family, label))
                return replace(parent, key=key, display_name=specs.spec_name(conn, family, label, lang))
    except ValidationError:
        return None
    return resolve_skill(key, lang=lang, conn=conn)


def names_own_language(conn: sqlite3.Connection, inv: object, text: str) -> bool:
    """"Language (English)" / "外语（English）" / "Language (Own) (English)" when English is the hero's own
    language: the own-language skill, never a second (foreign) entry for the same language (Keeper Rulebook
    pp. 66-67)."""
    if inv is None or not getattr(inv, "own_language", None):
        return False
    parsed = specs.parse_name(conn, text)
    if parsed is not None and parsed[0] == "language_foreign" and specs.is_own_language_name(inv, parsed[1]):
        return True
    label = specs.own_language_label(conn, text)
    if label is None:                   # the sheet's own form, "Language(Own): English" / "母语：English"
        head, sep, tail = str(text).replace("：", ":").partition(":")
        if sep and head.strip() and tail.strip():
            label = specs.own_language_label(conn, f"{head.strip()} ({tail.strip()})")
    return label is not None and specs.is_own_language_name(inv, label)


def resolve_check_target(
    conn: sqlite3.Connection,
    user_id: object,
    guild_id: Optional[object],
    raw: str,
    investigator: object = _ACTIVE,
    ruleset: Optional[str] = None,
    pending=None,
) -> CheckTarget:
    text = (raw or "").strip()
    if not text:
        raise CheckTargetError("Provide a target number or a skill name.")

    if text.isdigit():
        n = int(text)
        if not NUMERIC_MIN <= n <= NUMERIC_MAX:
            raise CheckTargetError(Msg("ct_target_range", lo=NUMERIC_MIN, hi=NUMERIC_MAX))
        return CheckTarget(value=n, label=f"Target {n}", detail="", kind="numeric", typed_number=text)

    if investigator is _ACTIVE:
        inv = InvestigatorService(conn).active(user_id, guild_id)
    else:
        inv = investigator  # type: ignore[assignment]
    parts = split_name(text)        # "外语 (French)" / "Language (中文)": the family part says the language
    lang = guess_lang(parts[0] if parts else text)

    stat = stat_key_for(text)
    if stat:
        label = STAT_LABELS[stat][1 if lang == "zh" else 0]
        if inv is None:
            raise CheckTargetError(
                f"**{label}** needs an active investigator. Use `/character select` (or `/check <number>`)."
            )
        value = inv.stat(stat)
        if value is None:
            raise CheckTargetError(f"**{inv.name}** has no {label} value yet. Set it with `/character edit`.")
        detail = "current" if stat == "SAN" else "characteristic"
        return CheckTarget(value=int(value), label=label, detail=detail, kind="characteristic", investigator=inv,
                           key=stat, alias=named_roll_for(text))

    from cocbot.occupations.choices import skill_offered
    in_force = inv.ruleset if inv is not None else (ruleset or default_ruleset())
    if is_own_language_name(inv, text) or names_own_language(conn, inv, text):   # "/check English", "/check
        skill = resolve_skill(OWN_LANGUAGE, lang=lang, conn=conn)   # Language (English)": the hero's own language
    else:
        skill = resolve_skill(text, lang=lang, conn=conn) or _untrained_specialization(conn, text, lang, pending)
    offered = {k: family for k, family, _ in pending or ()}
    if skill is None:
        raise CheckTargetError(Msg("check_unknown_skill", text=text))
    if not skill_offered(conn, in_force, offered.get(skill.key, skill.key)):
        raise CheckTargetError(Msg("ct_unknown", text=text))

    # Base value: plain, or derived from the investigator's characteristics.
    base: Optional[int]
    base_note = ""
    if skill.is_derived:
        if inv is None:
            raise CheckTargetError(
                f"**{skill.display_name}** is based on {skill.derived_formula}, so it needs an active "
                f"investigator. Use `/character select` (or `/check <number>`)."
            )
        base, base_note = eval_derived_formula(skill.derived_formula or "", inv.characteristics)
        if base is None:
            raise CheckTargetError(
                f"**{inv.name}** cannot roll {skill.display_name} yet ({base_note}). Set characteristics first."
            )
    else:
        base = int(skill.base)
    # the base follows the ruleset in force, with or without a sheet (e.g. Pulp Computer Use 00);
    # with a sheet that is the sheet's ruleset, as before. coc7e has no overrides.
    override = base_override(in_force, skill.key)
    if override is not None:
        base = override

    if inv is not None and skill.key in inv.skills:
        return CheckTarget(
            value=int(inv.skills[skill.key]), label=skill.display_name, detail="trained",
            kind="skill", investigator=inv, base_value=base, key=skill.key,
        )

    if inv is not None:
        detail = f"base, {base_note}" if base_note else "base"
    else:
        detail = "base — no active investigator"
    return CheckTarget(
        value=int(base), label=skill.display_name, detail=detail,
        kind="skill", investigator=inv, base_value=base, key=skill.key,
    )
