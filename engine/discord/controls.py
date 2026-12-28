"""Wire IDs for the selected database."""
from __future__ import annotations

from dataclasses import replace
from types import FunctionType

from engine import launch
from engine.discord.registry import PerGame
from engine.storage.generation import BARE_LIMIT, MARKER, STAMP_WIDTH, Generation


_generations: PerGame[Generation | None] = PerGame(lambda: None)


class _Active:
    def __bool__(self):
        return _generations.get(None) is not None

    def __getattr__(self, name):
        generation = _generations.get(None)
        if generation is None:
            raise AttributeError(name)
        return getattr(generation, name)

    def __repr__(self):
        game = launch.peek()
        if game is None:
            return "<no game selected>"
        generation = _generations.by_game.get(game.key)
        if generation is None:
            return f"<{game.key}: no generation installed>"
        return f"<{game.key} generation {generation.number} ({generation.stamp})>"


# Installed before the gateway opens, also available to timeout edits without an interaction.
active: Generation | _Active | None = _Active() if launch._universal else None


_markers = {MARKER}


def declare_markers(markers) -> None:
    if not launch._universal:
        raise RuntimeError("Game markers require universal mode")
    global _markers
    _markers = {MARKER, *markers}


def install(generation: Generation, *, marker: str | None = None) -> None:
    global active
    if launch._universal:
        if marker is not None:
            generation = replace(generation, marker=marker)
        _generations.by_game[launch.current().key] = generation
        # This module can be imported before the launcher selects universal mode.
        if not isinstance(active, _Active):
            active = _Active()
    else:
        if marker is not None or generation.marker != MARKER:
            raise ValueError("Game markers require universal mode")
        active = generation


def use_legacy(lineage: str) -> bool:
    """Only a matching, installed database may issue and accept old application IDs."""
    generation = _generations.get(None)
    if not generation or generation.lineage != lineage:
        return False
    install(generation, marker=MARKER)
    return True


def bare(custom: str) -> str:
    """For already admitted controls and local references to a view after publication."""
    return custom[STAMP_WIDTH:] if has_marker(custom) else custom


def has_marker(custom: str) -> bool:
    return custom[:1] in _markers


def stamped(custom: str) -> str:
    generation = _generations.get(active)
    if generation is None:
        raise RuntimeError("Control generation has not been loaded")
    if has_marker(custom) and not custom.startswith(generation.stamp):
        raise ValueError("Cannot republish a control from another generation")
    value = bare(custom)
    if not value or has_marker(value) or len(value) > BARE_LIMIT:
        raise ValueError("Invalid or oversized control ID")
    return generation.stamp + value


def on_message(it, button=None):
    """Whether the control pressed is one of the message's own buttons. A recovered press carries only an ID, which
    names a sheet and a person but could have come from anywhere."""
    custom = (getattr(it, "data", None) or {}).get("custom_id")
    mapped = getattr(it, "extras", {}).get("delivery")
    code = getattr(mapped, "build_id", None) or (bare(custom) if isinstance(custom, str) else None)
    if not isinstance(custom, str) or (button is not None and code != button):
        return False
    try:
        expected = stamped(custom)
    except ValueError:
        return False
    rows = getattr(getattr(it, "message", None), "components", None)
    return rows is not None and any(
        getattr(item, "custom_id", None) == expected for row in rows for item in getattr(row, "children", ()))


def prepare(view, *, form=False):
    """Change the actual dispatch keys before discord.py serializes and registers them."""
    if form:
        view.custom_id = stamped(view.custom_id)
    for item in view.walk_children():
        custom = getattr(item, "custom_id", None)
        if custom is not None:
            item.custom_id = stamped(custom)


def same_callback(a, b):
    """Allow a module function to register again on re-import, never a new receiver or closure."""
    return a is b or (isinstance(a, FunctionType) and isinstance(b, FunctionType)
                      and a.__closure__ is b.__closure__ is None
                      and a.__qualname__ == a.__name__ == b.__qualname__ == b.__name__
                      and a.__module__ == b.__module__ and a.__code__ == b.__code__
                      and a.__defaults__ == b.__defaults__ and a.__kwdefaults__ == b.__kwdefaults__)
