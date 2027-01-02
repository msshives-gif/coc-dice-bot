"""Admit current controls, and route a press no live view took: one registry for every shared screen.

A shared screen registers the start of its controls' IDs with the opt-in that switches it on
(`engine/game.py::SCREENS`). A press is answered by the screen whose prefix it starts with, when the game
uses that screen; an ID in the engine's namespace that this version cannot route is from a newer version
and is told so; anything else goes to the game's own `Commands.dead_press`, last.

A game's older IDs whose record moved onto a shared screen are claimed first, one by one: a claiming route
(`claim`) answers only the IDs it says are its own, and every other ID of that shape stays the game's.
"""
from __future__ import annotations

import logging
import re
from collections.abc import Callable
from functools import partial
from typing import NamedTuple

import discord

from engine import launch
from engine.discord.registry import PerGame
from engine.discord.tasks import pending as _TASKS
from engine.discord import game_free, menu_reset, open_build, tasks
from engine.config import GAME
from engine.discord import (
    action_groups, announcer, attacks, confirm, controls, decisions, delivery, help, history, picker, replies, roll_posts, rolls,
    campaign_rules, join_offer, sheet_editor, sheet_open, sheets, step_place, steps, waiting,
)
from engine.game import SCREENS, resolve
from engine.storage.connection import busy, get_conn
from engine.table import prompts
from engine.table.receipts import answered
from engine.table.confirmation import Button
from engine.text.i18n import render

log = logging.getLogger(__name__)


def only_you(it) -> bool:
    """A button or form from an ephemeral card or one-to-one DM with no known different reader."""
    message = getattr(it, "message", None)
    if getattr(it, "type", None) not in _BOTH or message is None:
        return False
    channel = getattr(message, "channel", None) or getattr(it, "channel", None)
    kind = getattr(channel, "type", None)
    if kind == discord.ChannelType.group:
        return False
    direct = kind == discord.ChannelType.private
    # A submission is private even when the card that opened it is public. Check the card itself.
    if not direct and getattr(getattr(message, "flags", None), "ephemeral", False) is not True:
        return False
    for attr in ("interaction_metadata", "interaction"):
        meta = getattr(message, attr, None)
        reader = getattr(getattr(meta, "user", None), "id", None)
        if reader is not None:
            return str(reader) == str(it.user.id)
    recipient = getattr(getattr(channel, "recipient", None), "id", None) if direct else None
    return recipient is None or str(recipient) == str(it.user.id)


async def clear_dead(it) -> bool:
    """A dead press may change only its presser's private card. Leave shared posts intact and answer privately."""
    if not only_you(it):
        return False
    try:
        await it.response.edit_message(view=None)
    except discord.HTTPException:
        log.warning("Could not take dead buttons off a post")
        return False
    delivery.not_an_answer(it)
    return True


def refuse(it, code):
    # Even a language preference or an announcement sweep would touch the new database.
    if launch._universal and launch.peek() is None:
        return game_free.schedule(it)
    answer = replies.private(it, render(code, replies.language(None, it)))
    tasks.schedule(game_free.guard(it, answer) if launch._universal else answer)


def admit(it, *, gateway):
    """Validate before scheduling any callback or reply."""
    data = it.data or {}
    if not isinstance(data, dict):
        raise ValueError("Invalid control data")
    custom = data.get("custom_id")
    generation = controls.active
    message = getattr(it, "message", None)
    if not generation or not isinstance(custom, str) or not custom.startswith(generation.stamp):
        created = getattr(message, "created_at", None)
        if (generation and created and created > generation.started_at
                and not (isinstance(custom, str) and controls.has_marker(custom))):
            log.error("Unstamped control on a newer message (interaction %s)", it.id)
        return False
    if controls.stamped(custom) != custom:
        raise ValueError("Invalid control ID")
    if gateway:
        if it.type is discord.InteractionType.modal_submit:
            fields = data.get("components")
            if (not isinstance(fields, list) or not all(isinstance(field, dict) for field in fields)
                    or not isinstance(data.get("resolved", {}), dict)):
                raise ValueError("Invalid form data")
        else:
            kind = data.get("component_type")
            if type(kind) is not int or kind not in (2, 3, 5, 6, 7, 8):
                raise ValueError("Invalid component type")
    return True


def dispatch_control(bot, it, *, gateway):
    data = it.data
    custom = data["custom_id"]
    if gateway:
        store = bot._connection._view_store
        if it.type is discord.InteractionType.modal_submit:
            store.dispatch_modal(custom, it, data["components"], data.get("resolved", {}))
        else:
            custom = menu_reset.dispatch_id(it, custom)
            store.dispatch_view(data["component_type"], custom, it)
    live = _live(bot, it, custom)
    it.data = dict(data, custom_id=controls.bare(custom))
    if not live:
        catch(bot, it)


def _live(bot, it, custom):
    # discord.py schedules a live callback immediately before dispatching the event.
    # Do not race it. If the store layout changes, leave the interaction alone.
    store = getattr(bot._connection, "_view_store", None)
    if it.type is discord.InteractionType.modal_submit:
        modals = getattr(store, "_modals", None)
        return not isinstance(modals, dict) or custom in modals
    views = getattr(store, "_views", None)
    dynamic = getattr(store, "_dynamic_items", None)
    if not isinstance(views, dict) or not isinstance(dynamic, dict):
        return True
    key = (it.data.get("component_type"), custom)
    message = getattr(getattr(it, "message", None), "id", None)
    item = views.get(message, {}).get(key) or views.get(None, {}).get(key)
    owner = getattr(item, "view", None)
    return (any(pattern.fullmatch(custom) for pattern in dynamic)
            or owner is not None and not owner.is_finished())


async def _gone(it):
    await replies.private(it, render("action_gone", replies.language(it.client.db_path, it)))


async def _newer(it):
    # A roll-back meets the buttons of the version it replaced: answer, never stay silent.
    log.info("A control this version does not route (interaction %s)", it.id)
    await replies.private(it, render("control_newer", replies.language(it.client.db_path, it)))


# A button with no stored question (drawn before questions were stored, or never issued) cannot be told from one
# cancelled on the version that drew it, which kept a Cancel in memory only: it never acts. Only an answer saved for
# it is shown again, by the screen that asked (these kinds by the roll post, the rest by the sheet). Kept, as plan 2.4
# says, until 60 days after this update and a read-only check on a copy of the live database finds no open question
# an old button could address.
_UNSTORED = {"start_test": "roll", "answer": "roll", "answer_p": "roll"}


async def _decision(it, custom):
    """A Confirm or Cancel no live view took. An open stored question names the screen that asked it, and that screen
    answers it as its live button would; a settled or unstored one only shows its saved answer again. Cancel needs no
    screen of the game's."""
    # Only a button presses a confirmation: a menu carrying its ID writes nothing.
    if it.data.get("component_type") != 2:
        return await _gone(it)
    try:
        button = Button.decode("c" + custom[1:])
    except ValueError:
        return await _gone(it)
    if button.target and button.target >= 2**63:
        return await _gone(it)
    path = it.client.db_path
    if not await confirm.prompt_answers(it, button):    # a stranger gets the ordinary refusal, whatever is stored
        return None
    try:
        asked = prompts.recall(path, button)
    except prompts.Unreadable:
        return await _newer(it)
    cancelling = custom.startswith("x:")
    if asked and asked.asker == "join_offer":
        lang = replies.language(path, it)
        if not (only_you(it) and controls.on_message(it, button.encode())):
            return await join_offer.unavailable(it, lang, render("action_gone", lang))
        if asked.status != "open":
            return await join_offer.unavailable(it, lang, confirm.settled(asked.status, asked.ended, lang))
    if asked is None or asked.status != "open":
        with get_conn(path) as tx:
            saved = answered(tx, button)
        lang = replies.language(path, it)
        if saved is None and asked is not None:
            return await confirm.ended(it, button, asked, lang)
        if saved is None:       # nothing to act on, and nothing to call cancelled: no receipt is written
            return await replies.private(it, render("action_gone" if cancelling else "old_retry", lang))
        if cancelling or saved.status in ("cancelled", "refused"):
            return await confirm.closed(it, saved, lang)
        if asked and not asked.asker:
            asked = None    # replay only, as for an older receipt with no restart presenter
        name = asked.asker if asked else _UNSTORED.get(button.kind, "sheet")
    else:
        name = asked.asker
        if cancelling:
            return await confirm.cancel(it, button, confirm.Ask(name, asked.terms, in_place=asked.in_place))
        if not name:     # a live callback without a restart presenter
            return await replies.private(it, render("old_retry", replies.language(path, it)))
    asker = confirm.lookup(name)
    if asker is None or not GAME.uses(asker.screen):
        return await _newer(it)
    try:
        # An open question acts on its terms; a settled one replays its receipt, which the runner finds first.
        return await asker.again(it, prompts.for_screen(button, asked), asked)
    except prompts.Unreadable:
        return await _newer(it)


def recover(it, callback, *args):
    """Give a game's dead control the same dispatch and private error handling as a shared route."""
    tasks.schedule(_recover(it, callback, *args))


async def _recover(it, callback, *args):
    try:
        delivery.record(it).leave_source = not only_you(it)
        await announcer.run(it, callback, it, *args, control=True)
    except Exception as error:
        if launch._universal and isinstance(error, launch.NoGame):
            log.error("No game while recovering interaction %s", it.id)
            return await game_free.reply(it)
        await replies.reply_error(it, error, it.client.db_path)


_BOTH = (discord.InteractionType.component, discord.InteractionType.modal_submit)


class Route(NamedTuple):
    prefix: str  # the start of every bare ID the screen makes
    screen: str  # its opt-in in engine/game.py::SCREENS
    answer: Callable  # async (interaction, bare ID)
    # The interactions it answers. Any other goes on to the game's own handler, or action_gone.
    takes: tuple = _BOTH


# Every ID a shared screen makes starts this way; no game may make one (tests/test_control_generation.py).
ENGINE_SHAPE = re.compile(r"(?:screen:)?j[a-z]+:|[a-z]:")
ROUTES: list[Route] = []


def register(prefix: str, screen: str, answer: Callable, takes: tuple = _BOTH) -> None:
    """A new namespace never reuses an old one. A prefix is one whole engine namespace, so no
    prefix can start another unless it repeats one; the check below says which."""
    if not ENGINE_SHAPE.fullmatch(prefix) or screen not in SCREENS:
        raise ValueError(f"Cannot route {prefix!r} for {screen!r}")
    clash = next((route.prefix for route in ROUTES
                  if route.prefix.startswith(prefix) or prefix.startswith(route.prefix)), None)
    if clash is not None:
        raise ValueError(f"{prefix!r} would shadow {clash!r}")
    ROUTES.append(Route(prefix, screen, answer, takes))


def route(custom: str) -> Route | None:
    found = next((route for route in ROUTES if custom.startswith(route.prefix)), None)
    if launch._universal and found and found.prefix == open_build.PREFIX:
        if not GAME.commands.open_draft:
            return None
        return found._replace(screen="sheet_edit" if GAME.uses("sheet_edit") else "steps")
    return found


class Claim(NamedTuple):
    prefix: str  # the start of a game's older IDs, outside the engine's namespace
    screen: str  # its opt-in in engine/game.py::SCREENS
    mine: Callable  # (bot, bare ID) -> whether this ID's record moved to the screen; read only, quick
    answer: Callable  # async (interaction, bare ID)
    takes: tuple = _BOTH


CLAIMS: list[Claim] = []
_game_claims = PerGame(list)


def claims() -> list[Claim]:
    return _game_claims.get(CLAIMS)


def claim(prefix: str, screen: str, mine: Callable, answer: Callable, takes: tuple = _BOTH) -> None:
    """A route that may answer "not mine": tried before the engine's own routes and namespace, it takes only the IDs
    ``mine`` accepts and leaves every other one to the game's handler. Its prefix is a game's, never the engine's."""
    registered = claims()
    if ENGINE_SHAPE.match(prefix) or screen not in SCREENS:
        raise ValueError(f"Cannot claim {prefix!r} for {screen!r}")
    clash = next((other.prefix for other in (*ROUTES, *registered)
                  if other.prefix.startswith(prefix) or prefix.startswith(other.prefix)), None)
    if clash is not None:
        raise ValueError(f"{prefix!r} would shadow {clash!r}")
    registered.append(Claim(prefix, screen, mine, answer, takes))


def claimed(bot, it, custom: str) -> Claim | None:
    """The claiming route that answers this ID, or None (the ID goes on as if no claim existed)."""
    kind = getattr(it, "type", None)
    for found in claims():
        if (custom.startswith(found.prefix) and kind in found.takes and GAME.uses(found.screen)
                and found.mine(bot, custom)):
            return found
    return None


async def _roll_press(it, custom):
    # Only a button may press an offer: a menu or a form carrying its ID writes nothing.
    if it.type is discord.InteractionType.component and it.data.get("component_type") == 2:
        return await rolls.press(it, custom)
    return await _gone(it)


async def _roll_form(it, custom):
    return await rolls.recover(it)


register(campaign_rules.PREFIX, "campaign_rules", campaign_rules.restore)
register("screen:jbegin:", "step_start", steps.expired_start)
register("screen:jstep:", "steps", steps.restore)
register(attacks.PREFIX, "attack_options", attacks.restore)
register(action_groups.PREFIX, "action_groups", action_groups.restore)
register(roll_posts.PREFIX, "roll_post", _roll_press)
register(rolls.FORM, "roll_form", _roll_form, (discord.InteractionType.modal_submit,))
if launch._universal:
    register(open_build.PREFIX, "steps", open_build.expired)  # route() selects the screen per press
elif GAME.commands.open_draft:
    register(open_build.PREFIX, "sheet_edit" if GAME.uses("sheet_edit") else "steps", open_build.expired)
register("screen:jpick:", "picker", picker.restore)
for _key, _screen in sheets.SCREENS.items():
    register(f"screen:j{_key}:", _screen, sheet_open.restore)
register("screen:jsec:", "sheet_view", sheet_open.restore)
register("screen:jopen:", "sheet_view", sheet_open.restore, (discord.InteractionType.component,))
register(sheets.TAB, "sheet_view", sheet_open.restore, (discord.InteractionType.component,))  # a page's tab
register("c:", "confirm", _decision, (discord.InteractionType.component,))
register("x:", "confirm", _decision, (discord.InteractionType.component,))
register(decisions.PREFIX, "decisions", decisions.restore)
register(history.PREFIX, "history", history.restore, (discord.InteractionType.component,))
for prefix in (waiting.PREFIX, waiting.HIDE, waiting.SHOW):
    register(prefix, "waiting", partial(waiting.press, restored=True), (discord.InteractionType.component,))
register(help.PREFIX, "help", help.restore, (discord.InteractionType.component,))


def prepare_decisions():
    """Validate declarations before login. The game owns the grammar of all its older controls."""
    decisions.kinds()
    for prefix, mine, key in decisions.legacy():
        if not any(c.prefix == prefix and c.mine is mine for c in claims()):
            claim(prefix, "decisions", mine, partial(decisions.restore_old, identify=key),
                  (discord.InteractionType.component,))


def catch(bot, it):
    """Route a dead control after admission. The game's own handler comes last."""
    kind = getattr(it, "type", None)
    if kind not in (discord.InteractionType.component, discord.InteractionType.modal_submit):
        return False
    custom = (it.data or {}).get("custom_id", "")
    try:
        taken = claimed(bot, it, custom)
    except Exception as exc:
        if tasks.critical(it, exc):
            raise
        if busy(exc):
            tasks.schedule(replies.database_busy(it))
            return True
        log.exception("Failed to identify control for interaction %s", it.id)
        refuse(it, "control_failed")
        return True
    if taken:
        tasks.schedule(_recover(it, taken.answer, custom))
        return True
    found = route(custom)
    if found and kind in found.takes and GAME.uses(found.screen):
        handler = _recover(it, found.answer, custom)
    elif (found and found.screen == "steps" and kind in found.takes and GAME.commands.step_restore
          and (parsed := step_place.parse(custom, unbound=True)) and parsed[1].code is not None):
        # A host adopting the frame before its changes move. The host still checks audience and channel.
        handler = _recover(it, resolve(GAME.commands.step_restore), *parsed)
    elif found and kind in found.takes or not found and ENGINE_SHAPE.match(custom):
        handler = _recover(it, _newer)
    elif bot.dead_press:
        # Also a route's ID on an interaction it does not take, as before the router.
        bot.dead_press(bot, it)
        return True
    else:
        handler = _recover(it, _gone)
    tasks.schedule(handler)
    return True
