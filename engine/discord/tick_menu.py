"""The menu of one page of a list ticked several at a time, and what the page says about every tick.

engine/table/ticks.py holds the bounds and what a press does; this draws them on a page of the picker
(engine/discord/picker.py::listing) and answers the menu. The ticks live with the screen that drew them: a press
hands the screen the ticks after it, and the screen draws itself again with them. Nothing here writes.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import discord

from engine.discord import replies
from engine.table import ticks
from engine.text import limits, refusals
from engine.text.i18n import render
from engine.text.post_text import escape_markdown

MARK = "✅ "        # before a ticked entry's line in the list
NAMES = 300         # the line naming ticks not shown on this page, at most this long


@dataclass(frozen=True)
class Replacement:
    shown: tuple[str, ...]
    selected: tuple[str, ...]


@dataclass
class Draft:
    """One live edition. A successful redraw hands off to a fresh edition, never reactivating this one."""
    revision: int
    keys: tuple[str, ...]
    claimed: bool = False
    saved: bool = False

    def claim(self):
        if self.claimed:
            return False
        self.claimed = True
        return True

    async def old(self, it):
        return await replies.refuse(it, "used" if self.saved else "changed", it.client.db_path)


def read(picks, revision, draft, change, lang, notes):
    """Validate a menu transition against the current offer, before replacing any surviving tick."""
    many = picks.many
    saved, missing = offered(picks, many.ticked)
    if not draft or draft.revision != revision:
        keys = saved
        if draft:
            notes.append(render(refusals.key("changed"), lang))
            notes.append(render("ticks_changed", lang, count=len(saved), entries=names(saved, picks)))
            missing = tuple(dict.fromkeys((*missing, *offered(picks, draft.keys)[1])))
    else:
        keys, missing = offered(picks, draft.keys)
        if change is not None:
            incoming, gone = offered(picks, change.selected)
            proposed = ticks.replaced(keys, change.shown, incoming)
            if gone:
                missing = tuple(dict.fromkeys((*missing, *gone)))
            elif not ticks.allowed(many, keys, proposed):
                notes.append(render("ticks_most", lang, most=many.most))
            else:
                keys = proposed
    if missing:
        notes.append(render("ticks_gone", lang, entries=names(missing, picks)))
    return Draft(revision, keys), keys != saved


def names(keys, picks):
    """The entries' names, from the list or from what it put away; a key alone when neither has it."""
    labels = {e.key: e.label for e in (*picks.hidden, *picks.entries)}
    return ", ".join(escape_markdown(labels.get(key, key)) for key in keys)


def offered(picks, ticked):
    """The ticks the list still offers, and the keys it no longer does."""
    keys = {e.key for e in picks.entries}
    return tuple(key for key in ticked if key in keys), tuple(key for key in ticked if key not in keys)


def _room(many, ticked, here):
    """How many this page's menu may hold ticked, and how many of the ticks it shows."""
    on_page = sum(key in here for key in ticked)
    return many.most - (len(ticked) - on_page), on_page


def reserve(picks, ticked, lang):
    """Longest possible summary for this filter, including the entire off-page line."""
    many = picks.many
    bound = max(many.most, len(picks.entries), len(ticked))
    count = render("ticks_range", lang, count=bound, most=bound, least=bound)
    limits_line = max(len(render("ticks_over", lang, count=bound, most=bound)),
                      len(render("ticks_under", lang, count=bound, least=bound)))
    return len(count) + NAMES + limits_line + len(render("ticks_full", lang)) + 3


def lines(picks, ticked, shown, lang):
    """How many are ticked, those ticked but not on this page, and what keeps the ticks from being saved."""
    many = picks.many
    key = "ticks_count" if not many.least else "ticks_exact" if many.least == many.most else "ticks_range"
    out = [render(key, lang, count=len(ticked), most=many.most, least=many.least)]
    here = {e.key for e in shown}
    if away := [key for key in ticked if key not in here]:
        out.append(limits.fit(render("ticks_elsewhere", lang, entries=names(away, picks)), NAMES))
    if problem := ticks.short(many, ticked):
        kind, count = problem
        out.append(render("ticks_over" if kind == "over" else "ticks_under", lang, count=count, most=many.most,
                          least=many.least))
    room, on_page = _room(many, ticked, here)
    if shown and room <= 0 and not on_page:
        out.append(render("ticks_full", lang))
    return out


def menu(view, options, many, ticked, placeholder, tick, *, disabled=False, transition=False):
    """The page's menu: one option per (key, label, line) shown, the ticked ones checked. A press replaces this
    page's ticks and keeps the others (ticks.replaced); `tick(interaction, ticked)` gets the ticks after it. A
    value the page did not offer changes nothing, and neither does a press that would tick more than the most."""
    here = [key for key, _, _ in options]
    ticks.checked(many)
    ticks.checked(replace(many, ticked=ticked))
    if (not 1 <= len(here) <= limits.OPTIONS or not all(isinstance(k, str) and 0 < len(k) <= 90 for k in here)
            or len(set(here)) != len(here)):
        raise ValueError("tick_menu.menu options require 1 to 25 unique keys of 1 to 90 characters")
    room, on_page = _room(many, ticked, here)
    labels = limits.distinct([label or key for key, label, _ in options], limits.OPTION_TEXT, separators=())
    select = discord.ui.Select(
        placeholder=limits.fit(placeholder, limits.PLACEHOLDER, separators=()), min_values=0,
        max_values=max(1, on_page, min(len(options), room)), disabled=disabled or (room <= 0 and not on_page),
        options=[discord.SelectOption(label=text, value=f"e:{key}", default=key in ticked,
                                      description=limits.fit(line, limits.OPTION_TEXT) or None)
                 for (key, _, line), text in zip(options, labels)])

    async def pressed(interaction):
        values = select.values
        keys = [value[2:] for value in values if isinstance(value, str) and value.startswith("e:")]
        if len(keys) != len(values) or len(set(keys)) != len(keys) or not set(keys) <= set(here):
            return await replies.refuse(interaction, "gone", interaction.client.db_path)
        after = ticks.replaced(ticked, here, keys)
        if not ticks.allowed(many, ticked, after):
            lang = replies.presser_language(interaction.client.db_path, interaction)
            return await replies.private(interaction, "⚠️ " + render("ticks_most", lang, most=many.most))
        await tick(interaction, Replacement(tuple(here), tuple(keys)) if transition else after)

    select.callback = pressed
    view.add_item(select)
    return select
