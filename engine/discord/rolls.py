"""Command helpers and restart-safe interaction routing for journal rolls."""
from __future__ import annotations

import logging
import re
import time
from functools import partial
from uuid import uuid4

import discord
from discord import app_commands

from engine.config import GAME
from engine.discord import announcer, interactions, replies, roll_posts
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table import actions, audience, contracts
from engine.table.confirmation import Button
from engine.table.journal import TooLate
from engine.table.records import About, Action, Answer, Expect, Offer, Outcome, Request, Version, Viewer
from engine.text.i18n import localize, render

log = logging.getLogger(GAME.logger_name(__name__))
FORM = "jrf:"


def options():
    """The game's option descriptions, for building its command signature."""
    return contracts.check_options()


async def suggestions(interaction, text, character=None):
    viewer = Viewer(str(interaction.user.id), character)
    with get_conn(interaction.client.db_path) as tx:
        if character is not None and not tx.execute(
                "SELECT 1 FROM characters WHERE owner=? AND character_id=?", (viewer.user, character)).fetchone():
            return []
        lang = replies.language(tx, interaction)
        rules = contracts.rules_in_force(tx, None, character)
        items = contracts.suggest_subjects(tx, text, viewer, "private", character, rules, "check")
        return [app_commands.Choice(name=(localize(item.label, lang) + (
            f" · {item.shown}" if item.shown is not None else ""))[:100], value=item.key) for item in items]


async def history(it, number=None):
    """Show recent numbers or privately reopen either side in its original channel."""
    posts = roll_posts.Posts(it, press)
    if number is None:
        return await posts.recent()
    if type(number) is not int or not 0 < number < 2**63:
        return await replies.private(it, render("jr_missing", posts.lang))
    return await posts.private(number)


def _request(it, action, expect=Expect()):
    return Request(str(it.id), str(it.user.id), str(it.channel_id), action, expect)


def _target(it, about):
    with get_conn(it.client.db_path) as tx:
        if about.kind == "contest":
            found = tx.execute("SELECT first_test_id FROM contests WHERE contest_id=? AND channel=?",
                               (about.id, str(it.channel_id))).fetchone()
            return (found[0] if found else None), None
        found = tx.execute("""
            SELECT t.roller, c.character_id FROM tests t LEFT JOIN characters c
            ON c.character_id=t.character_id AND c.owner=t.roller WHERE test_id=? AND t.channel=?
        """, (about.id, str(it.channel_id))).fetchone()
        if found and found[0] == str(it.user.id):
            return about.id, found[1]
        return None, None


async def _refused(it, result, about):
    posts = roll_posts.Posts(it, press)
    text = interactions.reason(result.why, posts.lang, roll=True)
    if about and about.kind == "contest" and result.why == "not_found":
        text = render("jr_invitation_missing", posts.lang)
    if about and result.why in ("expired", "closed", "already_answered", "out_of_date"):
        number, _ = _target(it, about)
        if number:
            await posts.private(number, text, follow=result.why == "out_of_date")
            await posts.redraw(number)
            return
    await replies.private(it, text)
    if about and about.kind == "test" and f"test:{about.id}" in result.redraw:
        await posts.redraw(about.id, controls_only=True)


async def _saved(it, result, new, confirm, place="channel"):
    try:
        await roll_posts.Posts(it, press).committed(result, new=new, confirm=confirm, place=place)
    except Exception:
        log.exception("Display failed for saved roll request %s", it.id)
        try:
            lang = replies.presser_language(None, it)
            await replies.private(it, interactions._saved(result, lang), log_failure=False)
        except Exception:
            pass


async def _run(it, operation, resume, about, *, new, confirm, place):
    if confirm is not None and not await interactions.prompt_answers(it, confirm):
        return None
    if confirm and confirm in it.client.cancelled_prompts:
        return await interactions.cancel(it, confirm)
    try:
        result = operation()
    except Exception as error:
        if not isinstance(error, TooLate):
            log.exception("Roll failed before commit for request %s", it.id)
        await replies.private(it, render("jr_failed", replies.language(it.client.db_path, it)))
        return
    if result.status in ("done", "replayed"):
        await _saved(it, result, new, confirm, place)
    elif result.status == "needs":
        lang = replies.language(it.client.db_path, it)
        question = localize(result.need.text, lang)
        if result.why == "out_of_date":
            question = render("action_changed", lang) + "\n" + question
        await interactions._answer(it, question,
                                   interactions.Decision(result.confirmation, lang, resume),
                                   replace_prompt=bool(confirm))
    else:
        await _refused(it, result, about)
    return result


async def start(it, subject, options, *, character=None, number=None, contest=None,
                expect=Expect(), button=None, place="channel", confirm=None):
    """Roll a sheet subject or a typed name and value. A contest number answers an invitation."""
    about = About("contest", contest) if isinstance(contest, int) else None
    action = Action("start_test", character, number=number, typed_name=None if character else subject)
    request = _request(it, action, expect)
    operation = partial(actions.start_test, it.client.db_path, request, subject, options, contest=contest,
                        shown=button, place=place, confirm=confirm, clock=time.time)
    resume = partial(start, subject=subject, options=options, character=character, number=number, contest=contest,
                     expect=expect, button=button, place=place)
    return await _run(it, operation, resume, about, new=True, confirm=confirm, place=place)


async def _answer(it, button, place, *, number=None, confirm=None):
    about = About("test", button.target) if isinstance(button, Button) else button.about
    _, character = _target(it, about)
    request = _request(it, Action("answer", character))
    operation = partial(actions.answer, it.client.db_path, request, about, button, Answer(number=number),
                        place=place, confirm=confirm, clock=time.time)
    resume = partial(_answer, button=button, place=place, number=number)
    return await _run(it, operation, resume, about, new=False, confirm=confirm, place=place)


async def recover(it, button=None):
    """A number survives in Confirm. Free text lives only on the original prompt."""
    lang = replies.language(it.client.db_path, it)
    if button:
        if not await interactions.prompt_answers(it, button):
            return None
        if button.kind in ("answer", "answer_p") and button.offer and button.target:
            place = "private" if button.kind == "answer_p" else "channel"
            return await _answer(it, button, place, number=button.number, confirm=button)
    with get_conn(it.client.db_path) as conn, one_tx(conn) as tx:
        saved = actions.recorded(tx, str(it.id)) or (button and actions.answered(tx, button))
    if saved and saved.tests:
        return await _saved(it, saved, False, button)
    if button and button in it.client.cancelled_prompts:
        return await interactions.cancel(it, button)
    return await replies.private(it, render("action_again", lang))


async def press(it, custom):
    """Live controls and recovered IDs both select a fresh action under the table lock."""
    if custom.startswith(roll_posts.TURN):
        return await roll_posts.Posts(it, press).turn(custom)
    try:
        button, place = roll_posts.decode(custom)
    except ValueError:
        return await replies.private(it, render("jr_denied", replies.language(it.client.db_path, it)))
    _, character = _target(it, button.about)
    request = _request(it, Action("inspect", character))
    try:
        result = actions.inspect_button(it.client.db_path, request, button, place, clock=time.time)
    except Exception:
        log.exception("Could not read roll control for request %s", it.id)
        return await replies.private(it, render("jr_unknown", replies.language(it.client.db_path, it)))
    if isinstance(result, Offer):
        if result.number or button.about.kind == "contest":
            form = Input(it, button, place, result.label)
            if form.overflow:
                return await replies.private(it, form.overflow)
            return await it.response.send_modal(form)
        return await _answer(it, button, place)
    if result.status == "replayed":
        return await _saved(it, result, False, None)
    return await _refused(it, result, button.about)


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


def _options(specs, text, lang):
    """Match displayed labels and keep the types used by the command."""
    labels = {localize(item.label, lang).casefold(): item for item in specs}
    values = {item.key: item.default for item in specs}
    if len(labels) != len(specs) or len(values) != len(specs):
        raise _OptionError(render("jr_more", lang) + "\n" + "\n".join(localize(s.label, lang) for s in specs))
    seen = set()
    for spec, raw in _entries(labels, text, lang):
        if spec.key in seen:
            raise _OptionError(render("jr_once", lang, name=localize(spec.label, lang)) + "\n" + _accepted(spec, lang))
        seen.add(spec.key)
        if raw:
            try:
                values[spec.key] = _option_value(spec, raw)
            except ValueError as exc:
                message = _accepted(spec, lang)
                if spec.choices and isinstance(exc, _NotInteger):
                    message = render("jr_integer", lang) + "\n" + message
                raise _OptionError(message) from exc
    return values


class Input(announcer.Modal):
    LABELS = True

    def __init__(self, it, button, place, label=None):
        lang = replies.language(it.client.db_path, it)
        self.invitation = button.about.kind == "contest"
        title = render("jr_answer", lang) if self.invitation else localize(label, lang) if label else render("jr_number", lang)
        super().__init__(title=title[:45], custom_id=FORM + uuid4().hex, timeout=900)
        self.button, self.place = button, place
        self.overflow = ""
        self.owner, self.channel = it.user.id, it.channel_id
        if not self.invitation:
            self.number = self.add_text(title[:45], required=True, max_length=20)
            return
        with get_conn(it.client.db_path) as tx:
            self.sheets = dict(tx.execute("SELECT character_id, revision FROM characters WHERE owner=?",
                                          (str(self.owner),)))
        default = next(iter(self.sheets)) if len(self.sheets) == 1 else None
        if GAME.commands.quick_answer:
            self.sheet = None
            self.default_sheet = default
            self.subject = self.add_text(render("jr_subject", lang)[:45], required=True)
            self.number = self.add_text(render("jr_value", lang)[:45], max_length=20)
            return
        self.sheet = self.add_text(render("jr_sheet", lang)[:45], default, max_length=19)
        self.subject = self.add_text(render("jr_subject", lang)[:45], required=True)
        self.number = self.add_text(render("jr_value", lang)[:45], max_length=20)
        self.specs = options()
        self.lang = lang
        labels = [localize(s.label, lang) for s in self.specs]
        hints = ", ".join(labels)
        template = None
        if len(hints) > 100:
            template = "\n".join(label + "=" for label in labels)
            hints = None
            if len(template) > 4000:
                self.overflow = render("jr_more", lang) + "\n" + "\n".join(labels)
                return
        self.settings = self.add_text(render("jr_options", lang)[:45], template, placeholder=hints or None,
                                      max_length=4000, style=discord.TextStyle.paragraph)

    async def on_submit(self, it):
        if not await replies.admit(it, audience.ACTOR, audience.About(channel=self.channel, actor=self.owner,
                                                                      private=True), channel=True):
            return None
        lang = replies.language(it.client.db_path, it)
        try:
            number = _integer(self.number.value) if self.number.value.strip() else None
            if not self.invitation:
                if number is None:
                    raise _NotInteger()
            else:
                subject = self.subject.value.strip()
                if self.sheet is None:
                    character = self.default_sheet if number is None else None
                    selections = {}
                else:
                    character = _integer(self.sheet.value) if self.sheet.value.strip() else None
                    selections = _options(self.specs, self.settings.value, self.lang)
                if not subject or (character is None) == (number is None) or (character is not None and character < 1):
                    raise ValueError("Choose a sheet or a value")
        except _OptionError as exc:
            return await replies.private(it, str(exc), allowed_mentions=discord.AllowedMentions.none())
        except _NotInteger:
            return await replies.private(it, render("jr_integer", lang))
        except ValueError:
            return await replies.private(it, render("jr_invalid", lang))
        if not self.invitation:
            return await _answer(it, self.button, self.place, number=number)
        expect = Expect((Version("sheet", character, self.sheets.get(character, -1)),)) if character else Expect()
        return await start(it, subject, selections, character=character, number=number, contest=self.button.about.id,
                           expect=expect, button=self.button, place=self.place)

    async def on_error(self, interaction, error):
        await replies.reply_error(interaction, error, interaction.client.db_path)
