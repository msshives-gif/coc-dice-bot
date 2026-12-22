"""Ruleset names and bilingual campaign notes for joins, refusals and rule settings."""
from __future__ import annotations

from typing import Sequence

from cocbot.i18n import Msg, localize, render
from cocbot.startup import current


def ruleset_name(ruleset: str, lang: str) -> str:
    game = current()
    return render(game.variants.get(ruleset, game.variants[game.default_variant]), lang)


def readable_rulesets(msg: Msg) -> Msg:
    """The same message with stored codes shown as ruleset names in each language;
    any other message is returned unchanged."""
    params = current().texts.variant_params.get(getattr(msg, "code", ""))
    if not params:
        return msg
    values = dict(msg.params)
    for p in params:
        if isinstance(values.get(p), str):
            values[p] = {lang: ruleset_name(values[p], lang) for lang in current().texts.languages}
    return Msg(msg.code, **values)


def notes_text(notes: Sequence[Msg], lang: str) -> str:
    """Join notes (``CampaignService.join_warnings``) as bullet lines, ruleset names readable."""
    return "\n".join("• " + localize(readable_rulesets(n), lang) for n in notes)
