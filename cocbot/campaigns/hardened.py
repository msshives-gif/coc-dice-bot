"""Batch 16 N-4: Mythos Hardened, a campaign option off by default (Keeper Rulebook p. 169; Pulp Cthulhu's development
phase points there too). docs/CAMPAIGNS.md "Mythos Hardened".

With the option on, a participant whose Cthulhu Mythos is above their current Sanity becomes hardened: a mark the bot
SETS at the moment it sees that true (after a Sanity loss is written, after a Cthulhu Mythos gain, when the Keeper
switches the option on) and never removes (the page: it is permanent, even when Sanity later rises above Cthulhu
Mythos). It is a campaign condition with its own key, so it is shown where marks are shown and travels with the
investigator like the other carried marks (cocbot.campaigns.carried). A Keeper may remove it on the Console, as any mark.

While the option is on and the mark is held, every Sanity loss the bot works out from dice (the Sanity loss form on a
roll, the party prompt's loss: cocbot.campaigns.sanity_loss.apply_loss, the one place a rolled loss is decided) is
halved, rounding down as the Pulp halving rounds (cocbot.pulp.rules.halve_sanity_loss; the page gives no rounding: the
bot's reading). A Pulp hero's Luck does not halve it a second time (the books do not say how the two combine: halved
once, the bot's reading); the Resilient talent still takes points off. A loss TYPED as a number (`/adjust`, `/keeper
adjust`, the Console) is written as typed, with a line saying the hero is hardened (the bot's reading: the one typing it
decides the number). The loss that sets the mark is not halved itself: the page halves losses from that point on.
"""
from __future__ import annotations

import sqlite3
from typing import List, Optional, Tuple

from cocbot.campaigns.service import CampaignService

HARDENED = "mythos_hardened"        # campaign_conditions.bot_key
LABEL = "Mythos Hardened"           # the stored label (the name shown comes from the key, in the reader's language)


def option_on(conn: sqlite3.Connection, campaign_id: Optional[int]) -> bool:
    if campaign_id is None:
        return False
    try:
        return bool(CampaignService(conn).channel_rules(int(campaign_id))[1].mythos_hardened)
    except Exception:                                   # noqa: BLE001 - a campaign that cannot be read: off
        return False


def held(conn: sqlite3.Connection, campaign_id: int, investigator_id: int) -> bool:
    return conn.execute("SELECT 1 FROM campaign_conditions WHERE campaign_id=? AND investigator_id=? AND bot_key=? AND "
                        "removed_at IS NULL", (int(campaign_id), int(investigator_id), HARDENED)).fetchone() is not None


def applies(conn: sqlite3.Connection, campaign_id: Optional[int], investigator_id: int) -> bool:
    """Whether a Sanity loss of this participant is halved now: the option on in the campaign and the mark held."""
    return campaign_id is not None and option_on(conn, campaign_id) and held(conn, campaign_id, investigator_id)


def halve(loss: int) -> int:
    """The loss halved, rounding down as the Pulp halving rounds (cocbot.pulp.rules.halve_sanity_loss)."""
    return max(0, int(loss)) // 2


def _condition(svc: CampaignService, campaign_id: int, investigator_id: int) -> bool:
    """Cthulhu Mythos above current Sanity now."""
    p = svc._participant(campaign_id, investigator_id)
    if p is None or p.status != "active":
        return False
    inv = svc._view(p)
    san = inv.san
    cm = int(inv.skills.get("cthulhu_mythos", 0) or 0)
    return san is not None and cm > int(san)


def check(svc: CampaignService, campaign_id: int, investigator_id: int, actor_id: object) -> bool:
    """Inside the caller's transaction: set the mark when the option is on, it is not held and Cthulhu Mythos is above
    current Sanity. True when it was set now (the caller's post says so once)."""
    if not option_on(svc.conn, campaign_id) or held(svc.conn, campaign_id, investigator_id):
        return False
    if not _condition(svc, campaign_id, investigator_id):
        return False
    add(svc, campaign_id, investigator_id, actor_id)
    return True


def add(svc: CampaignService, campaign_id: int, investigator_id: int, actor_id: object) -> int:
    """The mark written with its history line (a condition the bot set, as the other marks are)."""
    cur = svc.conn.execute("INSERT INTO campaign_conditions (campaign_id, investigator_id, label, added_by, bot_key) "
                           "VALUES (?, ?, ?, ?, ?)", (int(campaign_id), int(investigator_id), LABEL, str(actor_id),
                                                      HARDENED))
    cond = int(cur.lastrowid)
    svc._log(campaign_id, actor_id, "condition_add", investigator_id, "condition", None, LABEL, None, ref_id=cond)
    return cond


def check_all(svc: CampaignService, campaign_id: int, actor_id: object) -> List[str]:
    """When the option is switched on: every active participant who meets the condition now gets the mark (inside the
    caller's transaction). The names of those marked now."""
    out: List[str] = []
    for p in svc.active_participants(campaign_id):
        if check(svc, campaign_id, p.investigator_id, actor_id):
            out.append(svc._view(p).name)
    return out


def check_tx(conn: sqlite3.Connection, campaign_id: int, investigator_id: int, actor_id: object) -> bool:
    """check() in its own transaction (for a writer that has committed already, as a Mythos gain from a sheet edit)."""
    svc = CampaignService(conn)
    if not option_on(conn, campaign_id):
        return False
    with svc._tx():
        return check(svc, campaign_id, investigator_id, actor_id)


def halved_loss(conn: sqlite3.Connection, campaign_id: Optional[int], investigator_id: int,
                loss: int) -> Tuple[int, bool]:
    """(the loss to write, whether Mythos Hardened halved it)."""
    if loss > 0 and applies(conn, campaign_id, investigator_id):
        return halve(loss), True
    return loss, False


__all__ = ["HARDENED", "LABEL", "add", "applies", "check", "check_all", "check_tx", "halve", "halved_loss", "held",
           "option_on"]
