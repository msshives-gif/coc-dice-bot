"""Run a campaign action and its optional question under one journal lock."""
from contextlib import contextmanager
import json

from engine.errors import InvalidState, NotFound
from engine.storage import campaigns, questions
from engine.table.roster import roster
from engine.text.i18n import Msg
from engine.storage.connection import using_connection
from engine.storage.questions import StaleAnswer
from engine.table import actions, audience, contracts
from engine.table.records import Action, Outcome, Request
from engine.text import refusals


def perform(path, key, actor, channel, cid, kind, writer, *, target=None, question=None, answer=None,
            selected=None, **details):
    """Keep the game's refusal order and only deliver a new reply after commit."""
    data = dict(target=None if target is None else str(target), question=question, **details)
    action = Action("campaign." + kind, data=data)
    request = Request(str(key), str(actor), str(channel), action, campaign=cid)
    reply = stale = None

    def write(call):
        nonlocal reply, stale
        if question is None:
            reply = writer(call.tx)
        else:
            try:
                answering = contracts._function("campaign_answering")
                with answering(call.tx, question, actor, channel, answer, selected=selected, defer_stale=True) as tx:
                    tx.presser = actor
                    with using_connection(path, tx):
                        reply = writer(tx)
            except StaleAnswer as exc:
                stale = exc.args[0]
                return Outcome("refused", why=str(stale.args[0]), close_question=question)
        return Outcome("done")

    result = actions.run(path, request, write)
    if stale:
        raise stale
    if result.status != "done":
        raise InvalidState(refusals.message("used"))
    return reply


def membership_scope(tx, request, permits=()):
    """Bind membership changes to the reviewed sheets. A game may also close ongoing tasks."""
    kind, data, cid = request.action.kind, request.action.data, request.campaign
    if kind in ("campaign.join", "campaign.invite", "campaign.approve"):
        character = data["character"]
        if kind == "campaign.join":
            # The initial lookup preceded the lock. A deleted sheet must be refused
            # before the journal tries to read its opening values.
            roster(tx).find(request.actor, character)
        else:
            person = campaigns.person(tx, cid, data["target"])
            character = person[5] if person and person[3] == "requested" else None
        ids = () if character is None else (character,)
    elif kind in ("campaign.leave", "campaign.remove", "campaign.end"):
        target = data["target"]
        ids = tuple(n for n, in tx.execute(
            "SELECT character_id FROM campaign_cast WHERE campaign_id=? AND status='active' "
            "AND (? IS NULL OR user_id=?) ORDER BY character_id", (cid, target, target)))
    else:
        return None
    return contracts.EventScope("anyone", permits, characters=ids, question=data["question"],
                                record_campaign=bool(permits))


def _read(tx, key):
    return tx.execute("SELECT * FROM question_records WHERE question_id=?", (key,)).fetchone()


def _closed(tx, row):
    if row and row["status"] == "withdrawn":
        return InvalidState(Msg("action_already_cancelled"))
    if row and row["answer"] == "campaign.end":
        return InvalidState(refusals.message("campaign_question_closed"))
    if row and row["answer"] in ("archived", "deleted"):
        return InvalidState(Msg("join_" + row["answer"]))
    if row and row["status"] == "stale":
        return InvalidState(refusals.message("campaign_request_replaced"))
    return InvalidState(refusals.message("used"))


def _admit(tx, row, actor, channel):
    if row["kind"] not in ("join", "console") or row["audience"] != audience.ACTOR_IF_GM:
        raise InvalidState(refusals.message("gone"))
    about = audience.About(row["channel_id"], row["campaign_id"], row["user_id"], private=True)
    if why := audience.refusal(tx, row["audience"], about, actor, channel=channel):
        raise InvalidState(refusals.message(why, row["audience"], private=True))


def _current(tx, row, selected=None):
    data = json.loads(row["snapshot"])["data"]
    user = data.get("user" if row["kind"] == "join" else "deny")
    cid = row["campaign_id"]
    member = campaigns.person(tx, cid, user)
    if (not user or not member or member[3] != "requested" or member[5] != row["character_id"]
            or selected is not None and selected != row["character_id"]
            or roster(tx).membership_revision(cid, user, request=True) != data.get("request_event")):
        raise InvalidState(refusals.message("campaign_request_replaced"))
    return data


def review(tx, key, actor, channel):
    row = _read(tx, key)
    if not row:
        raise NotFound(refusals.message("used"))
    _admit(tx, row, actor, channel)
    if row["status"] != "open":
        raise _closed(tx, row)
    return row, _current(tx, row)


@contextmanager
def answering(conn, key, actor, channel, answer, *, withdrawn=False, selected=None,
              defer_stale=False, public=None):
    """An unauthorized press never retires a GM's question. A replaced application does."""
    with questions.answering(conn, key, actor, answer, read=_read, closed=_closed,
                             withdrawn=withdrawn, defer_stale=defer_stale) as (tx, row):
        _admit(tx, row, actor, channel)
        expected = "cancel" if withdrawn else "approve" if row["kind"] == "join" else "confirm"
        if answer != expected:
            raise InvalidState(refusals.message("gone"))
        if not withdrawn:
            try:
                _current(tx, row, selected)
            except InvalidState as exc:
                raise questions.StaleAnswer(exc) from exc
        yield tx


def linked_scope(tx, request, *, event=None, gm=True, test=False, missing="cast_target", place="secret_place"):
    """One linked campaign write, optionally with a fresh check on a cast member or a typed check."""
    from engine.storage.channel_links import linked_to_campaign
    from engine.table import authority, results
    from engine.table.outcomes import refuse

    cid, action = request.campaign, request.action
    if not cid or request.in_place or not results.active(tx, cid):
        raise authority.Cancel(refuse("camp_inactive"))
    if not linked_to_campaign(tx, request.channel, cid) or action.contest or action.test or action.offer:
        raise authority.Cancel(refuse(place))
    if gm and not audience.is_gm(tx, cid, request.actor):
        raise authority.Cancel(refuse("refuse_gm"))
    if action.character is not None and not roster(tx).player(cid, action.character):
        raise authority.Cancel(refuse(missing))
    permits = (contracts.EventPermit(event, action.character),) if event else ()
    return contracts.EventScope("anyone", permits, may=audience.GM if gm else audience.MEMBER,
                                versions=(contracts.TestPermit(),) if test else (), record_campaign=True)
