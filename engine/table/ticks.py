"""Several entries of one list ticked together: the bounds a game sets, and what one page's press does to them.

The picker (engine/discord/picker.py) draws a list a page at a time, and a page's menu holds that page's entries
only. Ticks are kept by entry key across pages, categories and searches: a press replaces the ticks of the
entries its page showed and keeps every other tick. The game decides quantities, prerequisites, duplicates,
costs and which entries need names; the picker carries keys and these bounds, nothing else.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Many:
    """A list whose entries are ticked several at a time (Picks.many), then saved together.

    `most`: how many may be ticked, zero for removal only. `least`: how few may be saved; 0 makes saving none a real
    choice. `ticked`: the checked defaults, what is chosen now, in the game's order; a key the list no longer
    offers is dropped and named. `action`: the save button's label in the viewer's language (empty: the shared
    Save)."""
    most: int
    least: int = 0
    ticked: tuple[str, ...] = ()
    action: str = ""
    exact: bool = False  # finish needs most, even if a partial set can be saved


def checked(many) -> Many:
    if (not isinstance(many, Many) or type(many.most) is not int or type(many.least) is not int
            or not 0 <= many.least <= many.most or not isinstance(many.ticked, tuple)
            or not all(isinstance(key, str) and key for key in many.ticked)
            or len(set(many.ticked)) != len(many.ticked) or not isinstance(many.action, str)):
        raise TypeError("Picks.many must be a Many of text keys, with 0 <= least <= most")
    return many


def replaced(ticked: tuple[str, ...], shown, values, *, page_last=False) -> tuple[str, ...]:
    """One page's press: the ticks of the entries `shown` become `values`. Every other tick stays where it was;
    a new tick joins the end, in the page's order."""
    shown, chosen = tuple(shown), set(values)
    kept = tuple(key for key in ticked if key not in shown or (not page_last and key in chosen))
    return kept + tuple(key for key in shown if key in chosen and key not in kept)


def allowed(many: Many, before, after) -> bool:
    """Whether a press may leave `after` ticked: within the most, or by unticking only (a lowered limit is met
    one untick at a time)."""
    return len(after) <= many.most or set(after) <= set(before)


def short(many: Many, ticked) -> tuple[str, int] | None:
    """What keeps `ticked` from being saved, as ("over", how many to untick) or ("under", how many to tick)."""
    if len(ticked) > many.most:
        return "over", len(ticked) - many.most
    if len(ticked) < many.least:
        return "under", many.least - len(ticked)
    return None
