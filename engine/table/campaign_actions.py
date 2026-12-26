"""Run a campaign action and its optional question under one journal lock."""
from engine.errors import InvalidState
from engine.storage.connection import using_connection
from engine.storage.questions import StaleAnswer
from engine.table import actions, contracts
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
