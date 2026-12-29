"""These checks find the roll, sheet and invitation available to the person pressing a control."""
from __future__ import annotations

import time

from engine.discord import interactions, replies
from engine.storage.connection import get_conn
from engine.table import audience, contracts, results
from engine.table.confirmation import OfferButton
from engine.table.records import Viewer
from engine.text.i18n import render
from engine.text.post_text import escape_markdown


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


async def answerer(it, button, *, path=None):
    """Who may press a contest's answer, checked before anything is read or opened, in words that name who can act:
    False when refused (the refusal is sent), else the sheet an answer for the named sheet is written on (None for
    a contest open to others, a named person, or the starter settling it as unanswered)."""
    return await invited_sheet(it, button.about.id, key=button.key, path=path)


async def invited_sheet(it, number, *, key="answer", path=None):
    """The same private audience check for a button and a numbered answer."""
    with get_conn(path or it.client.db_path) as tx:
        match = results.contest(tx, number, int(time.time()))
        if match is None or match.channel != str(it.channel_id):
            return None  # the runner says which
        rule, people, sheet = results.answerer(tx, match)
        if rule == audience.OTHERS:
            if path is None:
                return None  # The journal form inspects the button through the runner before opening.
            about = audience.About(channel=match.channel, actor=match.starter)
            return None if await replies.admit(it, rule, about, path, channel=True) else False
        if key == results.UNANSWERED:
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
    if gone and key != results.UNANSWERED:  # nobody can answer for a deleted record: say so, and who can end it
        language = replies.language(it.client.db_path, it)
        fallback = contracts.current().texts.refusals.get("invited_sheet_gone", "jr_named_gone")
        await replies.private(it, interactions.reason(assigned[1], language) if assigned else render(fallback, language))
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


def _current(it, about, key, place):
    """The offer with this key the roll makes now, to this presser, as a fresh button; None if it makes none."""
    _, character = _target(it, about)
    viewer = Viewer(str(it.user.id), character)
    with get_conn(it.client.db_path) as tx:
        offers = results.offers_for(tx, about, viewer, place, int(time.time()), str(it.channel_id))
    offer = next((o for o in offers if o.key == key), None)
    return OfferButton.shown(about, offer) if offer else None
