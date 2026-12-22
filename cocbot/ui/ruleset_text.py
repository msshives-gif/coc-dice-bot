"""Ruleset names and bilingual campaign notes for joins, refusals and rule settings."""
from __future__ import annotations

from typing import Sequence

from cocbot.i18n import Msg, localize, render
from cocbot.rulesets import PULP


def ruleset_name(ruleset: str, lang: str) -> str:
    return render("pp_ruleset_pulp" if ruleset == PULP else "pp_ruleset_coc7e", lang)


# Messages whose parameters carry ruleset codes, and which parameters they are.
RULESET_PARAMS = {"join_ruleset_mismatch": ("hero", "campaign"), "join_ruleset_mixed": ("hero", "campaign"),
                  "rules_ruleset_mixed": ("ruleset",)}


def readable_rulesets(msg: Msg) -> Msg:
    """The same message with ruleset codes ('pulp', 'coc7e') shown as ruleset names in each language;
    any other message is returned unchanged."""
    params = RULESET_PARAMS.get(getattr(msg, "code", ""))
    if not params:
        return msg
    values = dict(msg.params)
    for p in params:
        if isinstance(values.get(p), str):
            values[p] = {lang: ruleset_name(values[p], lang) for lang in ("en", "zh")}
    return Msg(msg.code, **values)


def notes_text(notes: Sequence[Msg], lang: str) -> str:
    """Join notes (``CampaignService.join_warnings``) as bullet lines, ruleset names readable."""
    return "\n".join("• " + localize(readable_rulesets(n), lang) for n in notes)
