"""The game's action data and participation checks under the runner's lock."""
from functools import partial

from engine.storage import campaigns
from engine.table import campaign_actions
from engine.table.contracts import EventScope

from cocbot.characters import journal as sheets
from cocbot.characters.models import STATUS_READY

# The scope reader expects this key even when an invitation names only a user.
perform = partial(campaign_actions.perform, hero=None)


def event_scope(tx, request):
    kind, data = request.action.kind, request.action.data
    cid = request.campaign
    if kind == "campaign.damage":
        return EventScope("anyone", (), characters=(data["hero"],), question=data["question"])
    if kind == "damage.armour":
        return EventScope("anyone", (), question=data["question"])
    if kind in ("table", "table.mark", "table.hit", "amnesia"):
        return EventScope("anyone", (), characters=(data["hero"],), question=data["question"])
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
    elif kind == "console" and "event" in data:
        rows = tx.execute("SELECT character_id FROM events WHERE campaign_id=? AND event_id=? "
                          "AND character_id IS NOT NULL", (cid, data["event"]))
        ids = tuple(i for i, in rows)
    elif kind in ("campaign.leave", "campaign.remove", "campaign.end"):
        target = data["target"]
        rows = tx.execute("SELECT investigator_id FROM campaign_investigators WHERE campaign_id=? "
                          "AND status='active' AND (? IS NULL OR user_id=?) ORDER BY user_id", (cid, target, target))
        ids = tuple(i for i, in rows)
    else:
        return sheets.event_scope(tx, request)
    return EventScope("anyone", (), characters=ids, question=data["question"])
