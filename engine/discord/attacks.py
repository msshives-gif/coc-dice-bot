"""An attack: a test opened as a contest that names its answerer, the owner of the target's record.

The flow, for every game that attacks:

1. The attacker's post. ``start`` makes the attack test with the game's options and the target's number in
   ``options["target"]`` and ``contest="named"``; the game's start_test checks under the lock that the target is at
   this table, takes what the attack uses from the attacker's own record, and opens the contest naming the target
   (engine/table/journal.py::Journal.open_contest with ``sheet=``), or opens none when the target cannot answer.
2. The named defender's buttons. The game offers the kinds of answer the target has on that contest (offers keyed
   ``answer_<kind>``, engine/table/contracts.py::answer_with); only the target's owner may press them, and anyone
   else is refused privately in words naming who can act (engine/discord/roll_access.py::answerer). The answer writes
   the answering side only. Once the contest expires, the attacker may record no answer (``answer_unanswered``).
3. The result. What follows is the game's offers on the newest side's test, kept on the journal so every button
   survives a restart: a pending result's Apply and Decline are named follow-ups (Offer may "named") for the
   player of the record each part lands on, so a press writes only on the presser's own records; Fate stays on
   each side's own test until then.

For games that take a typed answer first, the kinds can instead be offered as a ruling on the saved
pair (contests.ruling). Both use action_groups.answer_control. The ruling has no third test.
A private option before either test uses OptionView, backed by the same character-specific check_options.

The engine never reads the game's damage, armour or wounds.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import partial
import json
import re
import time

import discord
from discord import app_commands

from engine import launch
from engine.table import shown_ids
from engine.config import GAME
from engine.game import resolve
from engine.discord import (
    sheet_receipts, controls, decisions, decision_types, delivery, picker, pick_listing, replies, rolls, sheets,
)
from engine.errors import CharacterError, InvalidState
from engine.storage import questions
from engine.storage.channel_links import linked_channel
from engine.storage.one_tx import one_tx
from engine.storage.requests import current
from engine.table import audience, results
from engine.text import limits, refusals
from engine.storage.connection import get_conn
from engine.table import contracts
from engine.text.i18n import localize, render


async def start(it, subject, options, *, character, target, number=None):
    """The attacker's post: the test of ``subject`` (a sheet value of ``character``), aimed at sheet ``target``."""
    return await rolls.start(it, subject, {**options, "target": target}, character=character, number=number,
                             contest="named")


def targets(it, current, more=()):
    """Choices for an attack's target: the sheets that rolled in this channel, then ``more``
    (the game's own rows, (number, name) pairs), each once, matching what was typed. A record its maker answers for
    (a card) says so."""
    game = contracts.current()
    with get_conn(it.client.db_path) as tx:
        rows = tx.execute(f"""
            SELECT character_id, name, variant FROM characters WHERE character_id IN (
                SELECT character_id FROM tests WHERE channel=? AND character_id IS NOT NULL AND {results.PUBLIC_TEST})
            ORDER BY character_id""", (str(it.channel_id),)).fetchall()
        # A made record is local to the place supplied by the game, even if it answered elsewhere.
        rows = [(n, name) for n, name, variant in rows if not contracts.made(variant)]
        variants = {number: variant for number, variant in tx.execute(
            f"SELECT character_id, variant FROM characters WHERE character_id IN "
            f"({','.join('?' * (len(rows) + len(more))) or 'NULL'})", [n for n, *_ in (*rows, *more)])}
    seen, choices = set(), []
    for number, name in (*map(tuple, rows), *more):
        if number in seen or current.casefold() not in f"{number} {name}".casefold():
            continue
        seen.add(number)
        variant = variants.get(number)
        mark = f" · {render(game.variants[variant])}" if variant and contracts.made(variant) else ""
        choices.append(app_commands.Choice(name=f"#{number} · {name}{mark}"[:limits.OPTION_TEXT], value=number))
    return choices[:limits.OPTIONS]


# A game may ask for an option before making a test. Until then there is no test
# number to recover from. Only the private question and its current terms exist.
PREFIX = "ja:"
_ADDRESS = re.compile(r"ja:([1-9][0-9]{0,18}):([0-9]+)\.([a-z0-9_]+)")


class Withdrawn(InvalidState):
    """The original subject no longer belongs to this request."""


class EarlierEdition(InvalidState):
    """The presser needs the current controls instead of the earlier action."""


@dataclass
class Prompt:
    path: str
    ask: decision_types.Ask

    @property
    def data(self):
        return self.ask.snapshot["data"]

    @property
    def stage(self):
        return self.ask.snapshot["stage"]

    @classmethod
    def open(cls, path, it, character, campaign, kind, data, stage, timeout):
        with get_conn(path) as conn, one_tx(conn) as tx:
            link = linked_channel(tx, it.channel_id)
            terms = dict(data=data, stage=stage, version=0, until=int(time.time()) + timeout,
                         linked=dict(campaign=link[0], channel=link[1], guild=link[2]) if link else None)
            if post := data.get("party_post"):
                # The slot belongs to a player on this post. Each menu belongs to its own opener.
                row = tx.execute("SELECT question_id FROM question_records WHERE kind='attack.slot' "
                                 "AND message_id=? AND user_id=? AND campaign_id=? AND channel_id=?",
                                 (post, data["roller"], campaign, it.channel_id)).fetchone()
                terms["group"] = row[0] if row else questions.ask(
                    tx, "attack.slot", "{}", "opener", user=data["roller"], character=character,
                    campaign=campaign, channel=it.channel_id, message=post)
            if kind not in ("action", "option"):
                raise ValueError("Unknown attack prompt")
            key = questions.ask(tx, "attack.action" if kind == "action" else "attack.option",
                                json.dumps(terms, ensure_ascii=False), "opener", user=str(it.user.id),
                                character=character, campaign=campaign, channel=it.channel_id)
            if kind == "action":
                questions.handoff(tx, key)
            return cls(path, decision_types.read_in(tx, key))

    def address(self, key):
        return f"{PREFIX}{self.ask.key}:{self.ask.snapshot['version']}.{key}"

    def check(self, tx, it, *, latest=False):
        now = decision_types.read_in(tx, self.ask.key)
        if not now or not now.snapshot:
            raise InvalidState(refusals.message("gone"))
        about = audience.About(actor=now.user, channel=now.channel, private=True)
        if why := audience.refusal(tx, audience.ACTOR, about, it.user.id, channel=it.channel_id):
            raise InvalidState(refusals.message(why, audience.ACTOR, private=True))
        saved = now.snapshot["linked"]
        link = linked_channel(tx, it.channel_id)
        if (tuple(link) if link else ()) != (tuple(saved[k] for k in ("campaign", "channel", "guild")) if saved else ()):
            raise Withdrawn(refusals.message("changed"))
        if now.answer in ("expired", "campaign.end", "withdrawn"):
            raise Withdrawn(refusals.message("expired"))
        number = tx.execute("SELECT test_id FROM question_records WHERE question_id IN (?,?) AND test_id IS NOT NULL",
                            (now.key, now.snapshot.get("group"))).fetchone()
        if number or now.status != "open":
            lang = replies.language(self.path, it)
            if number:
                receipt = render("jr_lookup_failed", lang, option=GAME.commands.roll_number, id=shown_ids.shown(tx, number[0]))
            elif now.answer == "applied":
                receipt = now.snapshot.get("receipt") or render("action_saved", lang)
            elif now.answer == "selected":
                raise InvalidState(refusals.message("expired"))
            else:
                raise InvalidState(refusals.message("used"))
            raise InvalidState(replies.refusal("used", lang) + " " + receipt)
        if int(time.time()) >= now.snapshot["until"]:
            raise InvalidState(refusals.message("expired"))
        wire = (getattr(it, "data", None) or {}).get("custom_id")
        if not latest and (now.snapshot != self.ask.snapshot or (
                isinstance(wire, str) and controls.bare(wire).startswith(PREFIX)
                and not controls.bare(wire).startswith(self.address("")))):
            raise EarlierEdition(refusals.message("changed"))
        return Prompt(self.path, now)

    def bind(self, it, validate):
        """Defer the actual claim until the writer or the next question exists."""
        def check(tx):
            self.check(tx, it)
            validate(tx)
            sheet_receipts.guard_link(tx, it.channel_id)

        req = current.get()
        if req is None:
            raise RuntimeError("A private choice requires its press")
        req.option_question, req.option_check = self.ask.key, check

    async def recover(self, it, error):
        """Re-read under the pressed message's lock. Never replay the stale action."""
        if not isinstance(error, (EarlierEdition, Withdrawn)):
            return await replies.reply_error(it, error, self.path)
        try:
            async with delivery.card_edit(it, self.path, it.channel_id):
                with get_conn(self.path) as conn, one_tx(conn) as tx:
                    try:
                        current_prompt = self.check(tx, it, latest=True)
                        if isinstance(error, Withdrawn):
                            raise error
                        view = resolve(launch.current().attack_prompt)(it, current_prompt)
                        if not view or not hasattr(view, "refresh"):
                            raise InvalidState(refusals.message("expired"))
                        text = view.refresh(tx, it)
                    except Withdrawn as gone:
                        questions.finish(tx, self.ask.key, "stale", str(it.user.id), "withdrawn")
                        text, view = "⚠️ " + localize(gone.args[0], replies.language(self.path, it)), None
                await replies.edit_private(it, text, view, fallback=True)
        except CharacterError as exc:
            await replies.reply_error(it, exc, self.path)

    def advance(self, tx, stage):
        terms = dict(self.ask.snapshot, stage=stage, version=self.ask.snapshot["version"] + 1)
        if not questions.revise(tx, self.ask.key, json.dumps(terms, ensure_ascii=False)):
            raise InvalidState(refusals.message("used"))
        return Prompt(self.path, decision_types.read_in(tx, self.ask.key))

    def finish(self, tx, it, key, receipt=None):
        if receipt:
            snapshot = json.dumps(dict(self.ask.snapshot, receipt=receipt), ensure_ascii=False)
            if questions.revise(tx, self.ask.key, snapshot) != 1:
                raise InvalidState(refusals.message("changed"))
        if not questions.finish(tx, self.ask.key, "answered", str(it.user.id), key):
            raise InvalidState(refusals.message("used"))


async def restore(it, custom):
    """Dispatch the actual control or submitted field on the saved stage, never its translated label."""
    path = it.client.db_path
    match = _ADDRESS.fullmatch(custom)
    if not match or int(match[1]) >= 2**63:
        return await replies.refuse(it, "gone", path)
    ask = decisions.read(path, int(match[1]))
    if not ask or not ask.kind.startswith("attack.") or not ask.snapshot or "linked" not in ask.snapshot:
        return await replies.refuse(it, "gone", path)
    about = audience.About(actor=ask.user, channel=ask.channel, private=True)
    if not await replies.admit(it, audience.ACTOR, about, path, channel=True):
        return
    prompt = Prompt(path, ask)
    modal = it.type is discord.InteractionType.modal_submit
    if not modal and (not replies.on_private_control(it) or not controls.on_message(it, custom)):
        return await replies.refuse(it, "gone", path)
    try:
        with get_conn(path) as tx:
            prompt.check(tx, it)
    except CharacterError as exc:
        return await prompt.recover(it, exc)
    view = resolve(launch.current().attack_prompt)(it, prompt)
    if view is None:
        return await replies.refuse(it, "expired", path)
    if (not modal and match[3] == "entry" and prompt.stage.get("mode") == "list"
            and isinstance(view, OptionView) and it.data.get("component_type") == discord.ComponentType.select.value):
        # Today's page can be empty. Route the old offered value through the game's availability check.
        values = it.data.get("values")
        if isinstance(values, list) and len(values) == 1 and isinstance(values[0], str):
            return await view._listed(it, values[0])
        return await replies.refuse(it, "gone", path)
    if modal:
        fields = decisions.form_values(it.data)
        value = fields.get(match[3])
        if len(fields) == 1 and value and value.strip() and hasattr(view, "submitted"):
            return await view.submitted(it, match[3], value)
    else:
        for item in view.children:
            if item.custom_id != custom or item.disabled or item.type.value != it.data.get("component_type"):
                continue
            if isinstance(item, discord.ui.Select):
                values = it.data.get("values")
                if not isinstance(values, list) or len(values) != 1 or not isinstance(values[0], str):
                    break
                item._values = values
            return await item.callback(it)
    await replies.refuse(it, "gone", path)


@dataclass(frozen=True)
class Menu:
    """The game's wording of one check option and the keys that lead to further choices."""
    title: str
    placeholder: str
    entries: tuple[contracts.Entry, ...]
    browse: str
    warn: str
    warning: str
    proceed: str
    back: str


class OptionView(sheets.Controls):
    """A private character option, a searchable list and a choice needing a warning."""

    def __init__(self, it, prompt, host, lang, timeout):
        super().__init__(it)
        self.prompt, self.host, self.lang = prompt, host, lang
        self.timeout = timeout
        self.user, self.channel = int(prompt.ask.user), prompt.ask.channel
        self.db_path = prompt.path
        self.draw()

    def text(self):
        return self.body

    def refresh(self, tx, it):
        self.host.validate(tx, it)
        self.draw()
        if self.mode == "list" and self.prompt.stage.get("values") != self._values():
            self._advance(tx, self.prompt.stage, (render(refusals.key("changed"), self.lang),))
        return self.body

    def _values(self):
        return [o.value for o in self.list_select.options] if self.list_select else []

    def draw(self, above=()):
        self.clear_items()
        stage, lang = self.prompt.stage, self.lang
        self.mode = stage["mode"]
        self.spot = picker.Spot(**stage.get("spot", {}))
        menu = self.host.menu(stage)
        if self.mode == "main":
            pages = limits.pages(menu.entries, limits.OPTIONS)
            page = min(self.spot.page, len(pages) - 1)
            entries = pages[page]
            self.select = self.choose_keys([(e.key, e.label, e.line) for e in entries], "", menu.placeholder,
                                           self._main, row=0, icons={e.key: e.mark for e in entries if e.mark})
            self.select.custom_id = self.prompt.address("choose")
            if len(pages) > 1:
                for key, offset in (("previous", -1), ("next", 1)):
                    button = self.add(render("sheets_" + key, lang), partial(self._show, mode="main",
                                      spot=picker.Spot(page=page + offset)), disabled=not 0 <= page + offset < len(pages))
                    button.custom_id = self.prompt.address(key)
            self.body = "\n".join((*above, menu.title))
            return
        if self.mode == "list":
            picks = self.host.listing(self.spot)
            lines, self.spot = pick_listing.listing(self, picks, self.spot, lang, title=picks.title, move=self._move,
                                              search=self._search, raw_pick=self._listed, above=above, choose_line=False,
                                              address=self.prompt.address)
            self.body = "\n".join(filter(None, lines))
            self.list_select = next((i for i in self.children if isinstance(i, discord.ui.Select)), None)
            self.back_button = self.add(menu.back, self._back)
        else:
            self.body = menu.warning
            self.none_button = self.add(menu.proceed, self._none, row=1, emoji=menu.entries[-1].mark,
                                        style=discord.ButtonStyle.danger)
            self.none_button.custom_id = self.prompt.address("confirm")
            self.back_button = self.add(menu.back, self._back, row=1, emoji="⬅️")
        self.back_button.custom_id = self.prompt.address("back")

    async def _show(self, it, mode, spot=picker.Spot(), *, value=None):
        expected = self.prompt
        try:
            async with delivery.card_edit(it, self.db_path, self.channel):
                with get_conn(self.db_path) as conn, one_tx(conn) as tx:
                    expected.check(tx, it)
                    if self.is_finished():
                        raise InvalidState(refusals.message("expired"))
                    if mode == "list" and self.mode != "list" and value != self.host.menu(self.prompt.stage).browse:
                        raise InvalidState(refusals.message("search_closed"))
                    self.host.validate(tx, it)
                    stage = dict(self.prompt.stage, mode=mode, spot=spot._asdict())
                    visible = self._advance(tx, stage)
                await self._edit(it, visible)
        except CharacterError as error:
            await self.prompt.recover(it, error)

    def _advance(self, tx, stage, above=()):
        visible = tuple(self.children)
        self.prompt = self.prompt.advance(tx, dict(stage))
        self.draw(above)
        if self.mode == "list":
            # Recovery must validate against what was offered, even when today's page differs.
            self.prompt.stage.update(values=self._values(), spot=self.spot._asdict())
            questions.revise(tx, self.prompt.ask.key, json.dumps(self.prompt.ask.snapshot, ensure_ascii=False))
        return visible

    async def _edit(self, it, visible):
        # The dispatcher keeps the previous IDs registered until the edit returns.
        for item in visible:
            item._update_view(self)
        await replies.edit_private(it, self.body, self, fallback=True)
        for item in visible:
            item._update_view(None)

    async def _back(self, it):
        await self._show(it, "main")

    async def _main(self, it, value):
        menu = self.host.menu(self.prompt.stage)
        if value not in {e.value for e in self.select.options}:
            return await replies.refuse(it, "gone", self.db_path)
        if value in (menu.browse, menu.warn):
            return await self._show(it, "list" if value == menu.browse else "none", value=value)
        await self._pick(it, value)

    async def _move(self, it, there):
        await self._show(it, "list", there)

    async def _search(self, it, there):
        try:
            with get_conn(self.db_path) as tx:
                self.prompt.check(tx, it)
                self.host.validate(tx, it)
        except CharacterError as error:
            return await self.prompt.recover(it, error)
        await picker.ask_words(it, there, self._move, tag=self._tag_form)

    def _tag_form(self, form):
        form.custom_id = self.prompt.address("words")
        form.words.custom_id = "words"

    async def submitted(self, it, key, value):
        if key != "words" or self.mode != "list" or len(value) > limits.FORM_HINT:
            return await replies.refuse(it, "search_closed", self.db_path)
        await self._move(it, self.spot._replace(words=" ".join(value.split()), page=0, entry="", room=0))

    async def _listed(self, it, key):
        await self._pick(it, key, listed=True)

    async def _none(self, it):
        await self._pick(it, self.host.menu(self.prompt.stage).warn)

    async def _pick(self, it, key, *, listed=False):
        expected = self.prompt
        try:
            async with delivery.card_edit(it, self.db_path, self.channel):
                with get_conn(self.db_path) as conn, one_tx(conn) as tx:
                    expected.check(tx, it)
                    if self.is_finished():
                        raise InvalidState(refusals.message("expired"))
                    self.host.validate(tx, it)
                    if listed:
                        if self.mode != "list" or key not in expected.stage.get("values", self._values()):
                            raise InvalidState(refusals.message("gone"))
                        key = key[2:]
                    choice, warning = self.host.select(tx, self.prompt.stage, key, listed)
                    if warning:
                        stage = self.host.stage(tx) if not listed else dict(
                            self.prompt.stage, spot=self.spot._replace(room=0)._asdict())
                        visible = self._advance(tx, stage, (warning,))
                    else:
                        def validate(writer):
                            self.host.validate(writer, it)
                            fresh, changed = self.host.select(writer, expected.stage, key, listed)
                            if changed or fresh != choice:
                                raise InvalidState(refusals.message("changed"))

                        expected.bind(it, validate)
                        sheet_receipts.guard_link(tx, it.channel_id)
                if warning:
                    return await self._edit(it, visible)
            # The continuation takes its own publication and message locks. Never
            # hold a private card while waiting on a public comparison.
            async def close(**fields):
                async with delivery.card_edit(it, self.db_path, self.channel) as update:
                    return await update(**fields)
            await self.host.selected(it, choice, close, self.prompt.ask.key)
            with get_conn(self.db_path) as tx:
                if not questions.is_open(tx, expected.ask.key):
                    self.stop()
        except CharacterError as error:
            await self.prompt.recover(it, error)
