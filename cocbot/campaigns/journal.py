"""Campaign participation and tests, resolved again under the runner's lock."""
from engine.errors import InvalidState
from engine.storage import campaigns
from engine.storage.channel_links import linked_channel
from engine.storage.connection import using_connection
from engine.table import actions, audience
from engine.table.contracts import EventScope, TestPermit
from engine.table.journal import version_of
from engine.table.records import Action, Outcome, Request
from engine.text.i18n import Msg

from cocbot.campaigns import questions
from cocbot.characters import journal as sheets
from cocbot.characters.models import STATUS_READY


def _test_scope(tx, request):
    """Allow one reading or one change to the addressed roll. The service still decides eligibility."""
    action, campaign = request.action, request.campaign
    may = None
    if campaign is not None:
        link = linked_channel(tx, request.channel)
        if not link or link[0] != campaign:
            return None
        # Keeper authority needs an investigator in the active cast. Typed names and departed
        # or deleted investigators do not qualify.
        if action.character is not None and audience.is_gm(tx, campaign, request.actor) and tx.execute(
                "SELECT 1 FROM campaign_cast WHERE campaign_id=? AND character_id=? AND status='active'",
                (campaign, action.character)).fetchone():
            may = audience.GM
    versions = ()
    if action.kind == "start_test":
        versions = (TestPermit(replaces=action.test),)
    elif action.test is not None and action.offer:
        version = version_of(tx, action.test)
        if version:
            versions = (TestPermit(action.test, version + 1),)
    return EventScope(request.authority, (), versions=versions, may=may)


def event_scope(tx, request):
    kind, data = request.action.kind, request.action.data
    if kind == "start_test" or request.action.test is not None or request.action.contest is not None:
        return _test_scope(tx, request)
    cid = request.campaign
    if kind in ("campaign.join", "campaign.approve", "campaign.invite"):
        hero = data["hero"]
        if kind != "campaign.join":
            person = campaigns.person(tx, cid, data["target"])
            hero = person[5] if person else None
        # Only a ready hero can enter. Reading a draft's effective HP would
        # consult creation settings before ownership and availability checks.
        rows = tx.execute("SELECT investigator_id FROM coc_sheets WHERE investigator_id=? AND status=?",
                          (hero, STATUS_READY))
        ids = tuple(i for i, in rows)
    elif kind in ("campaign.leave", "campaign.remove", "campaign.end"):
        target = data["target"]
        rows = tx.execute("SELECT investigator_id FROM campaign_investigators WHERE campaign_id=? "
                          "AND status='active' AND (? IS NULL OR user_id=?) ORDER BY user_id", (cid, target, target))
        ids = tuple(i for i, in rows)
    else:
        return sheets.event_scope(tx, request)
    return EventScope("anyone", (), characters=ids, question=data["question"])


def perform(path, key, actor, channel, cid, kind, writer, *, target=None, hero=None, question=None, answer=None):
    """Keep the game's refusal order and only deliver a new reply after commit."""
    data = dict(target=None if target is None else str(target), hero=hero, question=question)
    action = Action("campaign." + kind, data=data)
    request = Request(str(key), str(actor), str(channel), action, campaign=cid)
    reply = stale = None

    def write(call):
        nonlocal reply, stale
        if question is None:
            reply = writer(call.tx)
        else:
            try:
                with questions.answering(call.tx, question, actor, channel, answer, defer_stale=True) as tx:
                    tx.presser = actor
                    with using_connection(path, tx):
                        reply = writer(tx)
            except questions.StaleAnswer as exc:
                stale = exc.args[0]
                return Outcome("refused", why=str(stale.args[0]), close_question=question)
        return Outcome("done")

    result = actions.run(path, request, write)
    if stale:
        raise stale
    if result.status != "done":
        raise InvalidState(Msg("nb_used"))
    return reply
