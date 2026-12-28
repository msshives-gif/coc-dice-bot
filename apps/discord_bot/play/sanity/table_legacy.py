"""Read only the addresses and wire layouts issued by earlier table posts."""
import re

import discord

from apps.discord_bot.posts.questions import old_key, owns_decision
from cocbot.campaigns.sanity_bouts import PICK_TABLES, pick_name
from cocbot.pulp import data, rules, table_results
from cocbot.ui.table_text import table_text
from engine.discord import controls, decision_types
from engine.text.i18n import render


def _picked(ask, message):
    # This one old id did not store the draw. Accept only a complete, exact
    # rendering of one list entry on the original post. Never throw a second die.
    saved = ask.snapshot["data"]
    if saved.get("picked"):
        return "picked"
    entry = table_results.entry_of(saved)
    if not entry or not entry.condition or not entry.condition.pick:
        return None
    pick = entry.condition.pick
    table = data.tables()[PICK_TABLES[pick]]
    content = getattr(message, "content", None)
    if not content:
        return None
    for lang in ("en", "zh", "both"):
        end = "\n" + render("fx13s_pick_rolled", lang, name=ask.name)
        if not content.endswith(end):
            continue
        for item in table.entries:
            for n in range(item.low, item.high + 1):
                result = rules.TableRoll(table.key, table.die, n, item)
                if content == table_text(result, lang, about=ask.name) + end:
                    name = pick_name(pick, item, "en" if lang == "both" else lang)
                    return "condition", {"line": name}


def _choice(custom, message, ask):
    buttons = []
    for row in getattr(message, "components", ()) or ():
        group = [(controls.bare(b.custom_id), b) for b in row.children
                 if old_key(controls.bare(getattr(b, "custom_id", "") or "")) == ask.key]
        if group:
            if buttons:
                return None
            buttons = group
    ids = [code for code, _ in buttons]
    if (custom not in ids or len(set(ids)) != len(ids)
            or any(not isinstance(b, discord.Button) or b.disabled for _, b in buttons)):
        return None
    if ids == [f"question:{ask.key}:picked"] and ask.kind == "table.mark":
        return _picked(ask, message)
    if any(not re.fullmatch("[0-9a-f]{32}", code.split(":")[-1]) for code in ids):
        return None
    from apps.discord_bot.play.sanity.table_views import _draw
    choices = [c for c in _draw(ask, None, "en").choices if c.key != "picked"]
    if ([b.style.name for _, b in buttons] != [c.style for c in choices]
            or any(c.emoji and str(b.emoji) != c.emoji for (_, b), c in zip(buttons, choices))):
        return None
    return choices[ids.index(custom)].key


def _language(it, ask, fallback):
    from apps.discord_bot.play.sanity.table_views import _draw
    message = getattr(it, "message", None)
    for row in getattr(message, "components", ()) or ():
        for item in row.children:
            if old_key(controls.bare(getattr(item, "custom_id", "") or "")) == ask.key:
                matches = [lang for lang in ("en", "zh", "both")
                           if any(c.label == item.label for c in _draw(ask, None, lang).choices)]
                if len(matches) == 1:
                    return matches[0]
    return fallback


def _opening_form(tx, ask, lang):
    # The submitted form has a current id even when the source button predates it.
    from cocbot.campaigns import questions
    if not ask.snapshot["data"].get("lang") and lang != "en":
        questions.revise(tx, ask.key, lang=lang)


LEGACY = decision_types.Legacy("question:", owns_decision, old_key, _choice, _language, _opening_form)
