"""Command helpers and restart-safe interaction routing for journal rolls."""
from __future__ import annotations

import dataclasses
import re
import time
from dataclasses import asdict
from functools import partial
from uuid import uuid4

import discord
from discord import app_commands

from engine.config import GAME
from engine.launch import logger
from engine.errors import CharacterError
from engine.discord import action_groups, announcer, cards, confirm as confirmation, delivery, interactions, replies, roll_posts, tasks
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table import actions, audience, contracts, prompts, results
from engine.table.confirmation import Button, OfferButton
from engine.table.journal import TooLate
from engine.table.records import (
    NUMBER, About, Action, Answer, Expect, LineForm, Menu, Offer, Outcome, Request, Subject, Version, Viewer, number_choice,
)
from engine.text.i18n import CATALOG, localize, render
from engine.text.post_text import escape_markdown

log = logger(__name__)
FORM = "jrf:"


def options(character=None, *, db=None):
    """The game's option descriptions: for building its command signature, or with a character (read from ``db``)
    that character's own (its weapons, the ammunition it has loaded)."""
    if character is None:
        return contracts.check_options()
    with get_conn(db) as tx:
        return contracts.check_options(tx, character)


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


def register_history(bot, description, option, *, project=None, after=None, sealed=None):
    """One private command. A game hosting its own follow-ups returns the viewer's card and controls together."""
    @bot.tree.command(name="rolls", description=description)
    @app_commands.rename(roll=GAME.commands.roll_number)
    @app_commands.describe(roll=option)
    async def rolls(interaction: discord.Interaction, roll: app_commands.Range[int, 1] = None):
        sent = await history(interaction, roll, bot=bot, project=project, sealed=sealed)
        if after:
            await after(bot.db_path, interaction, roll)
        return sent


def history_embed(display, lang):
    """Draw the game's history page on first display and after an action on that page."""
    embed = cards.draw(display, lang)
    if not display.footer:
        embed.remove_footer()
    return embed


async def history(it, number=None, *, bot=None, project=None, sealed=None):
    """Use the game's one projection. Never fall back to another viewer's result."""
    path = (bot or it.client).db_path
    if number is not None and (type(number) is not int or not 0 < number < 2**63):
        return await replies.private(it, render("jr_missing", replies.language(path, it)))
    if project is not None:
        lang = replies.language(path, it)
        try:
            display, line, view = project(bot, it, number, lang)
        except CharacterError as error:
            return await replies.reply_error(it, error, path)
        if display is None:
            return await replies.private(it, line, view)
        embed = history_embed(display, lang)
        fields = {"view": view} if view is not None else {}
        if line is not None:
            fields["content"] = line
        return await it.response.send_message(embed=embed, ephemeral=True, **fields)
    posts = roll_posts.Posts(it, press)
    if number is None:
        return await posts.recent()
    if sealed:
        with get_conn(path) as tx:
            row = tx.execute(f"SELECT character_id FROM tests WHERE test_id=? AND channel=? "
                             f"AND visibility='sealed' AND NOT {results.PUBLIC_TEST}", (number, posts.channel)).fetchone()
        if row:
            return await replies.private(it, sealed(row[0]))
    return await posts.private(number)


def _request(it, action, expect=Expect()):
    return Request(str(it.id), str(it.user.id), str(it.channel_id), action, expect,
                   in_place=GAME.commands.cast_actions)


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


async def _refused(it, result, about, *, here=False, named=None):
    """With `here` (a question's Confirm refused), the refusal and the roll as it is now replace the question."""
    delivery.record(it).status = delivery.Status.REFUSED
    posts = roll_posts.Posts(it, press)
    text = interactions.reason(result.why, posts.lang, roll=True)
    if about and about.kind == "contest" and result.why == "not_found":
        text = render("jr_invitation_missing", posts.lang)
    if about and (result.why in roll_posts.NOTICE_WHYS or here):
        number, _ = _target(it, about)
        if named is not None and about.kind == "test" and result.why == "out_of_date":
            number = about.id
            key = "jr_redrawn"
            if key in CATALOG:
                text = render(key, posts.lang)
        if number:
            await (posts.here if here else posts.private)(number, text, follow=result.why == "out_of_date")
            await posts.redraw(number)
            return
    await (confirmation.deliver if here else replies.private)(it, text)
    if about and about.kind == "contest" and results.unlinked(result.why):
        number, _ = _target(it, about)
        if number:
            await posts.redraw(number)
    if about and about.kind == "test" and f"test:{about.id}" in result.redraw:
        await posts.redraw(about.id, controls_only=True)


async def _saved(it, result, new, confirm, place="channel", about=None):
    try:
        posts = roll_posts.Posts(it, press)
        return await posts.committed(result, new=new, confirm=confirm, place=place, about=about)
    except Exception as exc:
        tasks.propagate(exc)
        log.exception("Could not prepare committed roll for request %s", it.id)
        number = result.tests[0] if result.tests else about.id if about and about.kind == "test" else None
        return await replies.delivery_problem(it, number, partial=delivery.seen(it))


async def _run(it, operation, resume, about, *, new, confirm, place, terms, replacing=None):
    """`replacing`: the question whose terms changed, asked again here in its place (`_anew`)."""
    if confirm is not None and not await confirmation.prompt_answers(it, confirm):
        return None
    try:
        result = operation()
    except Exception as error:
        tasks.propagate(error)
        delivery.record(it).status = delivery.Status.REFUSED
        if not isinstance(error, TooLate):
            log.exception("Roll failed before commit for request %s", it.id)
        await replies.private(it, render("jr_failed", replies.language(it.client.db_path, it)))
        return
    if result.status in ("done", "replayed"):
        await _saved(it, result, new, confirm, place, about)
    elif result.status == "cancelled":
        await confirmation.closed(it, result, replies.language(it.client.db_path, it))
    elif confirm is not None and result.status == "refused" and confirmation.already_dismissed(it, confirm, result):
        await confirmation.report_end(it, confirm, fallback=result)
    elif result.status == "needs":
        # Beside a public post the question is a private message of its own; asked from a private copy of the roll,
        # it replaces that copy, and Cancel and the result return to it.
        what = ("invitation " if isinstance(terms.get("start", {}).get("contest"), int) else "") + place
        ask = confirmation.Ask("roll", terms, in_place=bool(terms.get("copy")), what=what)
        if replacing is not None:     # the old question's terms changed: said above the new one, which replaces it
            prompts.replace(it.client.db_path, replacing, str(it.id), str(it.user.id), clock=time.time)
            result = dataclasses.replace(result, why="out_of_date")
        await interactions.ask_confirmation(it, result, replies.language(it.client.db_path, it), resume,
                                            ask=ask, confirm=confirm or replacing, clock=time.time)
    elif confirm is not None and result.why == "out_of_date" and replacing is None:
        await _anew(it, confirm, terms, about, place)
    else:
        if replacing is not None:
            prompts.retire(it.client.db_path, replacing, str(it.user.id))
        await _refused(it, result, about, here=confirm is not None or replacing is not None,
                       named=terms.get("answer", {}).get("character"))
    return result


def _copy(it, about, place, confirm, copy):
    """The roll a private copy shows, when the question is asked from that copy: it replaces the copy."""
    if copy is not None or confirm is not None or about is None or place != "private":
        return copy
    return _target(it, about)[0] if replies.on_private_screen(it) else None


async def start(it, subject, options, *, character=None, number=None, contest=None,
                expect=Expect(), button=None, place="channel", confirm=None, copy=None, replacing=None, campaign=None):
    """Roll a sheet subject or a typed name and value. A contest number answers an invitation."""
    about = About("contest", contest) if isinstance(contest, int) else None
    copy = _copy(it, about, place, confirm, copy)
    action = Action("start_test", character, number=number, typed_name=None if character else subject)
    request = _request(it, action, expect)
    if campaign is not None:
        request = dataclasses.replace(request, campaign=campaign, in_place=False)
    operation = partial(actions.start_test, it.client.db_path, request, subject, options, contest=contest,
                        shown=button, place=place, confirm=confirm, clock=time.time, ask_only=replacing is not None)
    resume = partial(start, subject=subject, options=options, character=character, number=number, contest=contest,
                     expect=expect, button=button, place=place, copy=copy, campaign=campaign)
    terms = {"start": dict(subject=subject if isinstance(subject, str) else asdict(subject), options=options,
                           character=character, number=number, contest=contest, expect=asdict(expect),
                           button=button.encode() if button else None, place=place), "copy": copy}
    if campaign is not None:
        terms["start"]["campaign"] = campaign
    return await _run(it, operation, resume, about, new=True, confirm=confirm, place=place, terms=terms,
                      replacing=replacing)


async def _answer(it, button, place, *, number=None, confirm=None, character=None, copy=None, replacing=None):
    about = About("test", button.target) if isinstance(button, Button) else button.about
    kind = about.kind == "contest"  # a kind of answer the game offered: the answering side is posted as new
    copy = _copy(it, about, place, confirm, copy)
    named = character  # a named follow-up, or a contest's named answer, comes with the record it writes on
    if not kind and character is None:
        _, character = _target(it, about)
    request = _request(it, Action("answer", character))
    operation = partial(actions.answer, it.client.db_path, request, about, button, Answer(choice=number_choice(number)),
                        place=place, confirm=confirm, clock=time.time, ask_only=replacing is not None)
    resume = partial(_answer, button=button, place=place, number=number, character=named, copy=copy)
    answer = dict(button=button.encode(), place=place, number=number)
    if named is not None:
        answer["character"] = named
    terms = {"answer": answer, "copy": copy}
    return await _run(it, operation, resume, about, new=kind, confirm=confirm, place=place, terms=terms,
                      replacing=replacing)


async def answerer(it, button, *, path=None):
    """Who may press a contest's answer, checked before anything is read or opened, in words that name who can act:
    False when refused (the refusal is sent), else the sheet an answer for the named sheet is written on (None for
    a contest open to others, a named person, or the starter settling it as unanswered)."""
    with get_conn(path or it.client.db_path) as tx:
        match = results.contest(tx, button.about.id, int(time.time()))
        if match is None or match.channel != str(it.channel_id):
            return None  # the runner says which
        rule, people, sheet = results.answerer(tx, match)
        if rule == audience.OTHERS:
            if path is None:
                return None  # The journal form inspects the button through the runner before opening.
            about = audience.About(channel=match.channel, actor=match.starter)
            return None if await replies.admit(it, rule, about, path, channel=True) else False
        if button.key == results.UNANSWERED:
            if assigned := results.settlement(tx, match):
                if audience.may(tx, audience.NAMED_OR_GM, assigned[0], it.user.id):
                    return None
                await replies.private(it, interactions.reason(assigned[1], replies.language(it.client.db_path, it)))
                return False
            found = tx.execute("SELECT c.character_id FROM tests t JOIN characters c ON c.character_id=t.character_id"
                               " WHERE t.test_id=?", (match.first,)).fetchone()
            name, words = _holder_words(tx, found[0], audience.ACTOR) if found else (None, None)
            if str(it.user.id) != match.starter:
                # This invitation and its starter are public even on a private copy.
                await replies.refuse(it, "not_yours", it.client.db_path, audience=words or audience.ACTOR,
                                     name=name or f"<@{match.starter}>")
                return False
            return None
        name, words = (_holder_words(tx, sheet, rule) if sheet is not None else (None, None))
        campaign = results.named_campaign(tx, sheet, contest=match.id)
        gone = sheet is not None and not people
        assigned = results.settlement(tx, match) if gone else None
    if gone and button.key != results.UNANSWERED:  # nobody can answer for a deleted record: say so, and who can end it
        language = replies.language(it.client.db_path, it)
        await replies.private(it, interactions.reason(assigned[1], language) if assigned else render("jr_named_gone", language))
        return False
    about = audience.About(match.channel, campaign, match.starter, people=people, name=name)
    return sheet if await replies.admit(it, rule, about, channel=True, words=words) else False


def _holder_words(tx, sheet, rule):
    """A named record's name as a refusal shows it, and the wording for one its maker answers for."""
    found = tx.execute("SELECT name, variant FROM characters WHERE character_id=?", (sheet,)).fetchone()
    if not found:
        return None, None
    made = found[1] in contracts.current().made_variants
    return escape_markdown(found[0]), ("made" if made and rule != audience.NAMED_OR_GM else None)


async def follower(it, button, place):
    """Who may press a test's named follow-up (Offer.may "named"), checked before anything is written, in words
    that name who can act: False when refused (the refusal is sent), the record it writes on, or None when the
    button is no named follow-up (the runner decides)."""
    with get_conn(it.client.db_path) as tx:
        try:
            declined, withheld, owner_only = [], set(), set()
            offers = results.offers_for(tx, button.about, Viewer(str(it.user.id)), place, int(time.time()),
                                        str(it.channel_id), declined=declined, withheld=withheld, owner_only=owner_only)
        except Exception as exc:
            tasks.propagate(exc)
            return None  # the runner reads it again and says why
        if button.key in withheld:
            await replies.refuse(it, "not_yours", it.client.db_path, hidden=True)
            return False
        offer = next((o for o in offers if o.key == button.key and o.may in results.NAMED_AUDIENCES), None)
        if offer is None:
            offer = results.unavailable_named(declined, button.key)
            if offer and offer.unavailable != "out_of_date":
                if actions.recorded(tx, str(it.id)):
                    return None  # Same delivery, let the runner replay its receipt.
                await replies.private(it, interactions.reason(offer.unavailable, replies.language(it.client.db_path, it)))
                await roll_posts.Posts(it, press).redraw(button.about.id)
                return False
        if offer is None:
            # The roller's own controls on a post that names someone else too (a contest naming its answerer):
            # the other person is told whose they are. Elsewhere the runner's words stand.
            found = tx.execute("SELECT t.roller, t.character_id FROM tests t JOIN contests c ON c.contest_id="
                               "t.contest_id WHERE t.test_id=? AND c.may<>?", (button.about.id, audience.OTHERS)
                               ).fetchone()
            if not found and button.key in owner_only:
                await replies.refuse(it, "not_yours", it.client.db_path, audience=audience.OWNER)
                return False
            if not found or found[0] == str(it.user.id):
                return None
            name, words = _holder_words(tx, found[1], audience.ACTOR) if found[1] is not None else (None, None)
            about = audience.About(channel=str(it.channel_id), actor=found[0], name=name)
            return None if await replies.admit(it, audience.ACTOR, about, channel=True, words=words) else False
        people, _ = results.holder(tx, offer.sheet)
        name, words = _holder_words(tx, offer.sheet, offer.may)
        cid = results.named_campaign(tx, offer.sheet, button.about.id, key=offer.key)
    about = audience.About(str(it.channel_id), cid, people=people, name=name)
    return offer.sheet if await replies.admit(it, offer.may, about, channel=True, words=words) else False


def _current(it, about, key, place):
    """The offer with this key the roll makes now, to this presser, as a fresh button; None if it makes none."""
    _, character = _target(it, about)
    viewer = Viewer(str(it.user.id), character)
    with get_conn(it.client.db_path) as tx:
        offers = results.offers_for(tx, about, viewer, place, int(time.time()), str(it.channel_id))
    offer = next((o for o in offers if o.key == key), None)
    return OfferButton.shown(about, offer) if offer else None


async def _anew(it, old, terms, about, place):
    """The terms changed under a roll question's Confirm. An offer the roll still makes is asked again in place, with
    its new price; the new run may only ask (actions.run's ask_only), never act unseen, and keeps every check of the
    offer and the contest. One that can no longer be offered gives the refusal and the roll as it is now, in place."""
    copy = terms.get("copy")
    if "answer" in terms:
        shown, saved = _shown(terms["answer"]["button"]), terms["answer"]
        target = shown.about if isinstance(shown, OfferButton) else About("test", shown.target)
        fresh = _current(it, target, shown.key if isinstance(shown, OfferButton) else shown.offer, place)
        if fresh is not None:
            return await _answer(it, fresh, place, number=saved["number"], character=saved.get("character"), copy=copy,
                                 replacing=old)
    else:
        saved = dict(terms["start"])
        contest = saved["contest"]
        fresh = _current(it, About("contest", contest), "answer", place) if saved["button"] else None
        if not saved["button"] or fresh is not None:
            return await start(it, saved["subject"] if isinstance(saved["subject"], str) else Subject(**saved["subject"]),
                               saved["options"], character=saved["character"], number=saved["number"],
                               contest=contest, button=fresh, place=place, copy=copy, replacing=old,
                               campaign=saved.get("campaign"))
    prompts.retire(it.client.db_path, old, str(it.user.id))
    return await _refused(it, Outcome("refused", why="out_of_date"), about, here=True)


def _shown(code):
    """A stored offer: the posted offer button, or a confirmation's own button for an answer asked again."""
    if code is None:
        return None
    return Button.decode(code) if code.startswith("c:") else OfferButton.decode(code)


async def _again(it, button, asked):
    """A Confirm pressed with no live view: asked again from its stored terms, as the live button would. A button
    with no stored question comes here only with a saved answer (engine/discord/recovery.py): it is replayed."""
    if asked is None:
        return await recover(it, button)
    try:
        terms = asked.terms
        copy = terms.get("copy")
        if "answer" in terms:
            answer = terms["answer"]
            shown, place, number = _shown(answer["button"]), answer["place"], answer["number"]
        else:
            start_ = dict(terms["start"])
            subject = start_.pop("subject")
            subject = subject if isinstance(subject, str) else Subject(**subject)
            saved = start_.pop("expect")
            expect = Expect(tuple(Version(**v) for v in saved["versions"]), saved["values"], saved["until"])
            options, shown = start_.pop("options"), _shown(start_.pop("button"))
            keys = dict(character=start_["character"], number=start_["number"], contest=start_["contest"],
                        place=start_["place"], campaign=start_.get("campaign"))
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise prompts.Unreadable(button.kind) from exc
    if "answer" in terms:
        return await _answer(it, shown, place, number=number, confirm=button, character=terms["answer"].get("character"),
                             copy=copy)
    return await start(it, subject, options, expect=expect, button=shown, confirm=button, copy=copy, **keys)


def _back(it, terms):
    """The private copy of the roll a question replaced, as it is now."""
    copy = terms.get("copy")
    return roll_posts.Posts(it, press).copy(copy) if copy else None


async def recover(it, button=None):
    """A number survives in Confirm. A question drawn before its terms were stored (or a form) has only its id."""
    lang = replies.language(it.client.db_path, it)
    if button:
        if not await confirmation.prompt_answers(it, button):
            return None
        if button.kind in ("answer", "answer_p") and button.offer and button.target:
            place = "private" if button.kind == "answer_p" else "channel"
            return await _answer(it, button, place, number=button.number, confirm=button)
    with get_conn(it.client.db_path) as conn, one_tx(conn) as tx:
        saved = actions.recorded(tx, str(it.id)) or (button and actions.answered(tx, button))
    if saved and saved.status == "cancelled":
        return await confirmation.closed(it, saved, lang)
    if saved and saved.tests:
        return await _saved(it, saved, False, button)
    return await replies.private(it, render("action_again", lang))


confirmation.asks("roll", "roll_post", _again, _back, shared=True)


async def press(it, custom):
    """Live controls and recovered IDs both select a fresh action under the table lock."""
    if GAME.commands.cast_actions and (match := re.fullmatch(
            r"jr:(reveal|repost):([1-9][0-9]{0,18}):([1-9][0-9]{0,18})", custom)):
        campaign, number = int(match[2]), int(match[3])
        if max(campaign, number) < 2**63:
            return await roll_posts.Posts(it, press).reveal(number, campaign, again=match[1] == "repost")
    if custom.startswith(roll_posts.TURN):
        return await roll_posts.Posts(it, press).turn(custom)
    try:
        button, place = roll_posts.decode(custom)
    except ValueError:
        return await replies.private(it, render("jr_denied", replies.language(it.client.db_path, it)))
    if GAME.commands.cast_actions and button.about.kind == "test":
        with get_conn(it.client.db_path) as tx:
            readable = results.readable(tx, button.about.id, str(it.user.id), place)
        if not readable:
            return await replies.private(it, render("jr_missing", replies.language(it.client.db_path, it)))
    _, character = _target(it, button.about)
    # The record a contest's named answer or a named follow-up writes on; None for the roller's own controls.
    named = await (answerer(it, button) if button.about.kind == "contest" else follower(it, button, place))
    if named is False:
        return None
    if named is not None or button.about.kind == "contest":
        character = named
    request = _request(it, Action("inspect", character))
    try:
        result = actions.inspect_button(it.client.db_path, request, button, place, clock=time.time)
    except Exception as exc:
        tasks.propagate(exc)
        log.exception("Could not read roll control for request %s", it.id)
        return await replies.private(it, render("jr_unknown", replies.language(it.client.db_path, it)))
    if isinstance(result, Offer):
        if button.about.kind == "contest" and button.key != "answer":
            return await _answer(it, button, place, character=named)
        if isinstance(result.opens, Menu):
            return await action_groups.submenu(it, it.client.db_path, button, result, Viewer(request.actor, character),
                                               replies.language(it.client.db_path, it),
                                               partial(roll_posts.code, place="private"), press)
        if isinstance(result.opens, LineForm) or result.choice not in (None, NUMBER):
            # Only the standard number field has a Discord form and a restartable snapshot.
            return await replies.private(it, render("jr_denied", replies.language(it.client.db_path, it)))
        if result.choice or button.about.kind == "contest":
            form = Input(it, button, place, result.label, named=named)
            if form.overflow:
                return await replies.private(it, form.overflow)
            return await it.response.send_modal(form)
        return await _answer(it, button, place, character=named)
    if result.status == "replayed":
        return await _saved(it, result, False, None, place, about=button.about)
    return await _refused(it, result, button.about, named=named)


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

    def __init__(self, it, button, place, label=None, *, named=None):
        self.named = named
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
            rows = tx.execute("SELECT character_id, revision, variant FROM characters WHERE owner=?",
                              (str(self.owner),)).fetchall()
        self.sheets = {row[0]: row[1] for row in rows}
        played = [row[0] for row in rows if not contracts.made(row[2])]  # a card is never anyone's only sheet
        default = played[0] if len(played) == 1 else None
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
                    specs = self.specs
                    if character is not None and character in self.sheets:  # the answering sheet's own options
                        specs = options(character, db=it.client.db_path)
                    selections = _options(specs, self.settings.value, self.lang)
                if not subject or (character is None) == (number is None) or (character is not None and character < 1):
                    raise ValueError("Choose a sheet or a value")
        except _OptionError as exc:
            return await replies.private(it, str(exc), allowed_mentions=discord.AllowedMentions.none())
        except _NotInteger:
            return await replies.private(it, render("jr_integer", lang))
        except ValueError:
            return await replies.private(it, render("jr_invalid", lang))
        if not self.invitation:
            return await _answer(it, self.button, self.place, number=number, character=self.named)
        expect = Expect((Version("sheet", character, self.sheets.get(character, -1)),)) if character else Expect()
        return await start(it, subject, selections, character=character, number=number, contest=self.button.about.id,
                           expect=expect, button=self.button, place=self.place)

    async def on_error(self, interaction, error):
        await replies.reply_error(interaction, error, interaction.client.db_path)
