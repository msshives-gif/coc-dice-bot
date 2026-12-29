"""Read only labels the option's own catalogue would show this caller."""


from collections import defaultdict
from functools import wraps

from discord import app_commands
from engine.errors import InvalidState
from engine.text.i18n import Msg


class Ambiguous(InvalidState):
    pass


def guard_labels(fn):
    """Apply the same private refusal before dispatching any sheet action."""
    @wraps(fn)
    async def guarded(self, interaction, *args, **kwargs):
        from engine.discord import replies
        try:
            return await fn(self, interaction, *args, **kwargs)
        except Ambiguous as exc:
            await replies.reply_error(interaction, exc, self.db_path)
    return guarded


def numbered(label, number):
    suffix = f" (#{number})"
    return label[:100 - len(suffix)] + suffix


def labels(rows, *, read=None, weapons=False, number_search=False):
    """Resolve across the whole visible set, including names and old unsuffixed labels.
    Each row is (value, literal name, displayed label). Reserve room for the ID."""
    index = defaultdict(set)
    for value, literal, label in rows:
        if number_search:
            index[numbered(literal, value).casefold()].add(value)
        for alias in (literal, label[:100]):
            if alias:
                index[alias.strip().casefold()].add(value)
    choices = []
    for value, _, label in rows:
        shown = label[:100]
        if len(index[shown.strip().casefold()]) > 1:
            shown = numbered(label, value)
            if index[shown.strip().casefold()] - {value}:
                # The extra suffix may itself be another person's literal name.
                shown = numbered(shown, value)
        index[shown.strip().casefold()].add(value)
        choices.append(app_commands.Choice(name=shown, value=value))
    if read is None:
        return choices
    matches = index[read.strip().casefold()]
    if len(matches) > 1:
        raise Ambiguous(Msg("weapon_ambiguous" if weapons else "investigator_ambiguous"))
    return matches.pop() if matches else read


def value_for(text, choices):
    wanted = (text or "").strip().casefold()
    matches = {c.value for c in choices if c.name.strip().casefold() == wanted}
    return matches.pop() if len(matches) == 1 else text
