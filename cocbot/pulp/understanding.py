"""Insane understanding (Pulp p. 78). The Keeper answers at the table."""
from cocbot import event_kinds as ek
from cocbot.event_kinds import UNDERSTANDING_USED as EVENT
from cocbot.campaigns.service import CampaignService
from cocbot.characters.sheet_log import playing_campaign_id
from cocbot.characters.collection import touch
from engine.errors import InvalidState
from cocbot.db import repo_investigators as repo
from engine.text.i18n import Msg
from cocbot.pulp.service import PulpService
from cocbot.rulesets import PULP

KEY = "insane_understanding"


def use(tx, actor, owner, iid, rev, cid, request):
    from cocbot.pulp.amnesia import refusal
    svc = CampaignService(tx)
    if str(actor) != str(owner):
        if cid is None:
            raise InvalidState(Msg("pulp_changed"))
        svc.require_keeper(actor, cid)
    inv = PulpService(tx)._after_creation(owner, iid)
    active = playing_campaign_id(tx, iid)
    if cid is not None and (active != cid or svc.channel_rules(cid)[1].ruleset != PULP):
        raise InvalidState(Msg("pulp_changed"))
    if KEY not in inv.talents:
        raise InvalidState(Msg("nb_used"))
    why = refusal(tx, iid, KEY)
    if why:
        raise InvalidState(why)
    receipt = tx.execute("INSERT OR IGNORE INTO understanding_uses(request_id,investigator_id,actor_user_id) "
                         "VALUES (?,?,?)", (str(request), iid, str(actor)))
    if not receipt.rowcount:
        raise InvalidState(Msg("nb_used"))
    touch(tx, iid, rev)
    repo.remove_talent(tx, iid, KEY)
    if active:
        svc._log(active, actor, EVENT, iid, "talent", KEY, None, ref_id=receipt.lastrowid)


def restore(svc, actor, event, reason):
    from cocbot.campaigns.keeper_talents import check_later_changes
    tx, iid = svc.conn, event.investigator_id
    if not tx.in_transaction:
        tx.execute("BEGIN IMMEDIATE")
    check_later_changes(tx, event, KEY)
    latest = tx.execute("SELECT MAX(use_id) FROM understanding_uses WHERE investigator_id=?", (iid,)).fetchone()[0]
    inv = repo.get(tx, iid)
    if (not inv or not inv.is_pulp or KEY in inv.talents or latest != event.ref_id
            or svc._event(event.campaign_id, event.id).reverted_by_event_id is not None):
        raise InvalidState(Msg("pulp_changed"))
    touch(tx, iid)
    repo.add_talent(tx, iid, KEY, "insane", "insanity")
    return svc._log(event.campaign_id, actor, ek.REVERT, iid, KEY, None, KEY, reason, reverts=event.id)

