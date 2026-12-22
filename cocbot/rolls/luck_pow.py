"""A natural 01 on Luck can improve POW once (Keeper Rulebook pp. 179, 419)."""
from __future__ import annotations

from cocbot import event_kinds as ek
from cocbot.event_kinds import LUCK_POW_GAIN as GAIN
from cocbot.campaigns import concealed, standing
from cocbot.campaigns.membership import Forbidden, KEEPER_ROLES
from cocbot.campaigns.service import CampaignService
from cocbot.characters.sheet_log import playing_campaign_id
from cocbot.characters.service import InvestigatorService
from cocbot.characters.collection import touch
from engine.errors import InvalidState
from cocbot.db import repo_investigators as repo
from engine.text.i18n import Msg
from engine.rolling import dice
from cocbot.mechanics import generation
from engine.storage.one_tx import one_tx
from cocbot.rolls.service import RollService


def eligible(roll):
    return (roll is not None and roll.investigator_id is not None and roll.subject_kind == "characteristic"
            and roll.subject_key == "LUCK" and roll.natural == 1 and roll.replaced_by is None)


def available(conn, roll):
    return eligible(roll) and not conn.execute("SELECT 1 FROM luck_pow_checks WHERE roll_id=?", (roll.id,)).fetchone()


def _write(conn, inv, value):
    # On a finished sheet MP maximum and starting SAN derive from POW on read. Preserve both current pools,
    # including any excess MP. The campaign writes its own single revertible line with the actual actor.
    if inv.status == "ready":
        touch(conn, inv.id)
        repo.update(conn, inv.id, {"char_pow": value})
    else:
        InvestigatorService(conn).set_characteristics(inv.owner_user_id, inv.id, {"POW": value})


def improve(conn, actor, roll_id, request_id):
    with one_tx(conn) as tx:
        roll = RollService(tx)._get(roll_id)
        if not eligible(roll):
            raise InvalidState(Msg("roll_not_found"))
        hidden = concealed.concealed_campaign(tx, roll.id)
        cid = hidden or standing.roll_campaign(roll)
        iid = roll.investigator_id
        svc = CampaignService(tx)
        standing.require(tx, cid, iid)
        inv = repo.get(tx, iid)
        if inv is None or inv.is_archived or inv.characteristics.get("POW") is None:
            raise InvalidState(Msg("fx18v_pow_missing"))
        owner = str(actor) == str(inv.owner_user_id)
        if hidden and not tx.execute("SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=?",
                                     (ek.CONCEALED_POST, roll.id)).fetchone():
            owner = False
        if not owner and (cid is None or svc.role_of(cid, actor) not in KEEPER_ROLES):
            raise Forbidden(Msg("fx18v_pow_who"))
        # A personal check can only be used by its owner. Like a sheet edit, its gain belongs in
        # the investigator's own active campaign history, never another campaign hosting the post.
        history = cid or playing_campaign_id(tx, iid)
        if not available(tx, roll) or tx.execute("SELECT 1 FROM luck_pow_checks WHERE request_id=?",
                                                (str(request_id),)).fetchone():
            raise InvalidState(Msg("fx18v_pow_used"))
        old = int(inv.characteristics["POW"])
        check = dice.roll_dice(1, 100)[0]
        gain = dice.roll_dice(1, 10)[0] if check > old or check >= 96 else None
        new = min(old + (gain or 0), generation.investigator_max(inv, "POW"))
        tx.execute("INSERT INTO luck_pow_checks (roll_id, request_id, actor_user_id, pow_before, percentile, "
                   "gain_die, pow_after) VALUES (?,?,?,?,?,?,?)", (roll.id, str(request_id), str(actor), old,
                                                                  check, gain, new))
        if new != old:
            _write(tx, inv, new)
            if history is not None:
                svc._log(history, actor, GAIN, iid, "pow", old, new, ref_id=roll.id)
        return inv.name, old, check, gain, new, inv.derived().mp_max, repo.get(tx, iid).derived().mp_max


def revert(svc, actor, ev, reason):
    """Inside CampaignService.revert's transaction. Read again after taking the write lock."""
    conn = svc.conn
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    if svc._event(ev.campaign_id, ev.id).reverted_by_event_id is not None:
        raise InvalidState(Msg("already_reverted"))
    inv = svc.entry(actor, ev.campaign_id, ev.investigator_id).investigator
    current = inv.characteristics.get("POW")
    if str(current) != ev.new_value:
        raise InvalidState(Msg("changed_since", field="POW", current=current, expected=ev.new_value))
    _write(conn, inv, int(ev.old_value))
    return svc._log(ev.campaign_id, actor, ek.REVERT, inv.id, "pow", current, ev.old_value, reason, reverts=ev.id)
