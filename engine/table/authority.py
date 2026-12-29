"""Who may write: the shared rules runner's checks before a writer runs (engine/table/actions.py::run).

The acting sheet, test, contest and offer each have an audience. Check each under the lock.
After the writer, check that a touched record changed exactly when an event names it
(engine/table/contracts.py::touches).
"""
from __future__ import annotations

import json
from dataclasses import replace

from engine.storage import builds
from engine.storage.channel_links import linked_channel
from engine.storage.one_tx import Shared
from engine.table import audience, contracts, results
from engine.table.journal import JournalError
from engine.table.records import About, Menu, Outcome, Request, Version, Viewer, number_choice
from engine.text import refusals


class Cancel(Exception):
    def __init__(self, outcome: Outcome):
        self.outcome = outcome


def _refuse(reason: str):
    raise Cancel(Outcome("refused", why=reason))


FOLLOW_UPS = ("answer", "answer_p", "inspect")  # presses of an offer on a test


def at_table(tx, req):
    """An ordinary owner action gets context, never extra rights. Explicit campaign writers use a scope."""
    if not req.in_place:
        return req
    if req.campaign is not None:
        raise ValueError("Choose either an explicit campaign or the acting sheet's table")
    if req.action.test is not None and req.action.kind in FOLLOW_UPS:
        try:
            record, sheet = results.test_subject(tx, req.action.test)
        except results.Unreadable:
            _refuse("unavailable")
        # The holder may have delegated a public roll. Keep its context for
        # the offer only. follow_up still checks its audience and exact record.
        if sheet == req.action.character and (record.actor == req.actor or (
                req.action.offer and sheet is not None and record.owner == req.actor and _public_reply(req, record))):
            return replace(req, campaign=record.campaign)
    action = req.action
    if action.offer and action.character is not None and contracts.current().named_campaign:
        people, _ = results.holder(tx, action.character)
        if req.actor not in people:
            cid = results.named_campaign(tx, action.character, action.test, action.contest, action.offer)
            if cid is not None and audience.is_gm(tx, cid, req.actor):
                return replace(req, campaign=cid)
    if (action.kind == "start_test" and not action.offer and action.character is not None
            and contracts.current().made_variants and contracts.current().named_campaign):
        cid = results.named_campaign(tx, action.character, key="start_test")
        if cid and (link := linked_channel(tx, req.channel)) and link[0] == cid and audience.is_gm(tx, cid, req.actor):
            return replace(req, campaign=cid)  # the game's scope must still authorize the write
    if req.action.character is not None and (link := linked_channel(tx, req.channel)):
        if tx.execute("SELECT 1 FROM campaign_cast WHERE campaign_id=? AND character_id=? "
                      "AND user_id=? AND status='active'", (link[0], req.action.character, req.actor)).fetchone():
            return replace(req, campaign=link[0])
    return req


def _public_reply(req, original):
    """A public invitation or named target can cross the cast boundary in the original place."""
    return req.in_place and not original.private and original.channel == req.channel


def authorize(tx: Shared, req: Request, scope) -> bool:
    """Check the acting record first. A different actor must still qualify for the specific offer."""
    action = req.action
    if press := builds.current.get():
        b = press.build
        if (req.actor, req.channel, action.character) != (b.owner, b.channel, b.character) or req.campaign:
            _refuse("unavailable")
    if req.campaign is not None and scope is None and not req.in_place:
        _refuse("unsupported_authority")
    if scope and not (action.kind == "start_test" or action.test is not None or action.contest is not None
                      or action.offer or scope.may):
        return True  # event-only writer with its own rights and refusal order
    historical = req.in_place and action.test is not None and action.kind in FOLLOW_UPS
    if not historical and not results.active(tx, req.campaign):
        _refuse("unavailable")
    rule = scope.may if scope else None
    subject = audience.About(req.channel, req.campaign, in_play=req.campaign is not None)
    if action.character is not None:
        people, _ = results.holder(tx, action.character)
        if not people:
            _refuse("sheet" if action.kind == "start_test" else "unavailable")
        subject = audience.About(req.channel, req.campaign, owner=people[0], in_play=req.campaign is not None)
    if action.test is not None:
        try:
            record, sheet = results.test_subject(tx, action.test)
        except results.Unreadable:
            _refuse("unavailable")
        if rule == audience.GM and action.offer and req.in_place and contracts.current().named_campaign and not record.private:
            # The named record may be on the other side of a public contest. The game checks the opener.
            subject = replace(subject, channel=record.channel, actor=record.actor)
        elif record.campaign == req.campaign:
            subject = audience.About(record.channel, record.campaign, record.actor, subject.owner, in_play=record.in_play)
        elif not (action.offer and action.character != sheet and _public_reply(req, record)):
            _refuse("unavailable")
    if rule or action.character is not None or req.campaign is not None:
        default = audience.OWNER if action.character is not None else audience.MEMBER
        if not audience.may(tx, rule or default, subject, req.actor):
            _refuse("sheet" if action.kind == "start_test" else "unavailable")
    if action.test is None:
        return True
    if not contracts.offer_channel(tx, record.channel, req.channel, record.campaign):
        _refuse("channel")
    roller = action.character == sheet and audience.may(tx, audience.ACTOR, record, req.actor)
    if not action.offer and rule and action.character == sheet:
        return True  # an explicitly scoped action on this test, independent of seeing its result
    if not roller and not (action.offer and (action.kind in FOLLOW_UPS or rule)):
        _refuse("unavailable")
    return roller


def follow_up(tx: Shared, req: Request, offer, roller: bool) -> None:
    """Check the resolved offer, including direct quotes, and bind its write to the named record."""
    action = req.action
    if offer is None:
        if not roller:
            _refuse("unavailable")
        return
    if action.test is None:
        owner = results.holder(tx, action.character)[0]
        subject = audience.About(req.channel, req.campaign, req.actor, owner[0] if owner else None,
                                 in_play=req.campaign is not None)
        sheet = action.character
    else:
        subject, sheet = results.test_subject(tx, action.test)
    if results.offer_refusal(tx, offer, subject, Viewer(req.actor, action.character), sheet, action.test):
        _refuse("not_yours" if offer.may in results.NAMED_AUDIENCES else "unavailable")
    if action.character != (offer.sheet if offer.may in results.NAMED_AUDIENCES else sheet):
        _refuse("unavailable")


def check_choice(offer, action):
    if isinstance(offer.opens, Menu):
        _refuse("out_of_date")  # the menu itself never writes
    if offer.choice is None:
        if action.choice is not None:
            _refuse("out_of_date")
    elif not offer.choice.accepts(action.choice if action.choice is not None else number_choice(action.number)):
        _refuse("number" if offer.choice.kind == "number" else "out_of_date")


def invitation(tx: Shared, req: Request, now: int, scope):
    """After receipt lookup, both entry points observe the same refusal order."""
    number = req.action.contest
    match = results.contest(tx, number, now)
    if match is None:
        _refuse("not_found")
    if match.channel != req.channel:
        _refuse("channel")
    subject, first_sheet = results.test_subject(tx, match.first)
    authorize(tx, req, scope)
    settle = req.action.offer == results.UNANSWERED
    # Recheck current roles under the write lock, including on a recovered button.
    assigned = results.settlement(tx, match) if settle else None
    if assigned and not audience.may(tx, audience.NAMED_OR_GM, assigned[0], req.actor):
        _refuse(assigned[1])
    closing = settle and req.in_place and (assigned is not None or req.actor == match.starter)
    if not closing and subject.campaign != req.campaign and not _public_reply(req, subject):
        _refuse("unavailable")
    if match.state == "answered":
        state = results.position(tx, About("contest", number), now)
        current = results.refusal_result(tx, state)
        raise Cancel(Outcome("refused", "already_answered", tests=(match.first, match.second),
                              contests=(number,), current=current))
    try:
        rule, people, sheet = results.answerer(tx, match)
    except results.Unreadable:
        _refuse("unavailable")  # an answerer this version cannot read
    about = audience.About(match.channel, req.campaign, match.starter, people=people, in_play=req.campaign is not None)
    if settle:
        if (rule == audience.OTHERS or (not assigned and not audience.may(tx, audience.ACTOR, about, req.actor))
                or req.action.character is not None or match.state != "expired"):
            _refuse("unavailable")
    else:
        if req.in_place and match.state == "open":
            if why := results.invitation_refusal(tx, subject.channel, subject.campaign):
                _refuse(why)
        if sheet is not None and not people and contracts.current().commands.cast_invitations:
            _refuse(refusals.message("invited_sheet_gone"))
        reason = audience.refusal(tx, rule, about, req.actor)
        if reason == audience.STARTER:
            # One person may control both sides of an open contest between two made records.
            # authorize above has independently checked the answering record.
            pair = (first_sheet, req.action.character)
            if not (contracts.current().made_variants and req.action.kind == "start_test"
                    and rule == audience.OTHERS and len([v for v, in tx.execute(
                        "SELECT variant FROM characters WHERE character_id IN (?,?)", pair)
                        if contracts.made(v)]) == 2):
                _refuse("starter")
            reason = None
        if reason:
            _refuse("not_yours")
        if sheet is not None and req.action.character != sheet:
            _refuse("unavailable")
    if match.state == "expired" and not settle:
        _refuse("expired")
    if (match.state != ("expired" if settle else "open")
            or Version("contest", number, match.version) not in req.expect.versions):
        _refuse("out_of_date")
    current = results.position(tx, About("contest", number), now)
    if not current.reads:
        raise Cancel(Outcome("refused", "unknown", current=results.refusal_result(tx, current)))
    opener = current.histories[0]
    return match, Version("test", opener.id, opener.version)


def revisions(tx, characters):
    return {i: (row[0] if (row := tx.execute("SELECT revision FROM characters WHERE character_id=?",
                                              (i,)).fetchone()) else None) for i in characters}


def check_touched(tx, request, before, events):
    """One change across two records: a record the action touched changed exactly when one of its events names
    it, as the event's own character or a line's."""
    named = set()
    for character, lines in tx.execute(f"SELECT character_id, lines FROM events WHERE event_id IN "
                                       f"({','.join('?' * len(events))})", events).fetchall() if events else ():
        named.add(character)
        named.update(line.get("character") for line in json.loads(lines))
    for character, revision in before.items():
        changed = revisions(tx, (character,))[character] != revision
        if changed != (character in named):
            raise JournalError("A touched record changed without a line naming it" if changed
                               else "A line names a record that did not change")
