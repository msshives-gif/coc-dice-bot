"""Roll suggestions and form parsing translate between displayed choices and typed values."""
from __future__ import annotations

import re

from discord import app_commands

from engine.discord import replies
from engine.storage.connection import get_conn
from engine.table import contracts
from engine.table.records import Viewer
from engine.text.i18n import localize, render


async def suggestions(interaction, text, character=None):
    viewer = Viewer(str(interaction.user.id), character)
    with get_conn(interaction.client.db_path) as tx:
        if character is not None and not tx.execute(
                "SELECT 1 FROM live_characters WHERE owner=? AND character_id=?", (viewer.user, character)).fetchone():
            return []
        lang = replies.language(tx, interaction)
        rules = contracts.rules_in_force(tx, None, character)
        items = contracts.suggest_subjects(tx, text, viewer, "private", character, rules, "check")
        return [app_commands.Choice(name=(localize(item.label, lang) + (
            f" · {item.shown}" if item.shown is not None else ""))[:100], value=item.key) for item in items]


class _NotInteger(ValueError):
    pass


def _integer(text):
    if not text.strip().removeprefix("+").removeprefix("-").isdecimal():
        raise _NotInteger()
    try:
        number = int(text)
    except ValueError as exc:
        raise _NotInteger() from exc
    if not -(2**63) <= number < 2**63:
        raise _NotInteger("Number outside storage range")
    return number


class _OptionError(ValueError):
    """A localized explanation for the person filling in the form."""


def _alternatives(names):
    return "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))


def _entries(labels, text, lang):
    """Consume complete labels and choices before interpreting punctuation."""
    start = rf"({_alternatives(labels)})\s*="
    assignment = re.compile(start, re.IGNORECASE)
    separator = re.compile(rf",\s*(?={start})", re.IGNORECASE)
    for line in text.splitlines():
        line = line.strip()
        while line:
            match = assignment.match(line)
            spec = labels.get(match[1].casefold()) if match else None
            if spec is None:
                if not labels:
                    raise _OptionError(render("jr_none", lang))
                if line.casefold() in labels:
                    raise _OptionError(_accepted(labels[line.casefold()], lang))
                names = "\n".join(localize(s.label, lang) for s in labels.values())
                raise _OptionError(render("jr_labels", lang, name=line.partition("=")[0].strip(), value=names))
            rest = line[match.end():].lstrip()
            # A choice can itself contain a comma followed by another label.
            choice = None
            if spec.choices:
                choices = _alternatives(map(str, spec.choices))
                choice = re.match(rf"(?:{choices})\s*(?=$|{separator.pattern})", rest, re.IGNORECASE)
            boundary = separator.search(rest, choice.end() if choice else 0)
            yield spec, rest[:boundary.start()].strip() if boundary else rest
            line = rest[boundary.end():] if boundary else ""


def _accepted(spec, lang):
    name = localize(spec.label, lang)
    if spec.choices:
        return render("jr_choose", lang, name=name, value="\n".join(map(str, spec.choices)))
    if spec.kind == "toggle":
        return render("jr_toggle", lang, name=name)
    if spec.range:
        low, high = spec.range
        return render("jr_range", lang, name=name, low=low, high=high)
    if spec.kind == "number":
        return render("jr_whole", lang, name=name)
    return render("jr_text", lang, name=name)


def _option_value(spec, raw):
    if spec.choices:
        if all(type(choice) is int for choice in spec.choices):
            raw = str(_integer(raw))
        choice, = [v for v in spec.choices if str(v).casefold() == raw.casefold()]
        return choice
    if spec.kind == "toggle":
        if raw.lower() not in ("yes", "no", "true", "false"):
            raise ValueError("Invalid switch")
        return raw.lower() in ("yes", "true")
    if spec.kind == "number" or spec.range:
        value = _integer(raw)
        if spec.range and not spec.range[0] <= value <= spec.range[1]:
            raise ValueError("Outside range")
        return value
    return raw
