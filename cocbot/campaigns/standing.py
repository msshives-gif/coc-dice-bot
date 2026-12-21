"""Whether a post's buttons may still act for the investigator a stored roll, loss or damage was
made for. They act only while the campaign that roll was made in is active AND the investigator is still an active
participant of it (one campaign at a time: then it is the campaign the hero plays in). Read from the present state at
the press; otherwise the press is answered in words and nothing is written (docs/CAMPAIGNS.md section 1).

A roll made in no campaign (the personal sheet) is not judged here: its own rules decide (the bot's reading). Closing
nor is a roll made in a campaign's channel that was never a campaign roll (a hero outside the campaign, a
Keeper's own hero: the roll took no campaign Luck scope); its buttons act as a personal roll's do."""
from __future__ import annotations

import sqlite3
from typing import Optional

from cocbot.characters.service import InvalidState
from cocbot.i18n import Msg


def refusal(conn: sqlite3.Connection, campaign_id: Optional[int], investigator_id: Optional[int]) -> Optional[Msg]:
    """Why a post made in campaign_id for investigator_id no longer acts; None: it may."""
    if campaign_id is None or investigator_id is None:
        return None
    camp = conn.execute("SELECT name, status FROM campaigns WHERE campaign_id=?", (int(campaign_id),)).fetchone()
    if camp is None:
        return None                     # gone altogether: the buttons' own readers answer that
    if camp[1] != "active":
        return Msg("fx13x_ended", campaign=camp[0])
    p = conn.execute("SELECT status FROM campaign_investigators WHERE campaign_id=? AND investigator_id=?",
                     (int(campaign_id), int(investigator_id))).fetchone()
    if p is None or p[0] != "active":
        r = conn.execute("SELECT name FROM investigators WHERE investigator_id=?", (int(investigator_id),)).fetchone()
        return Msg("fx13x_left", name=r[0] if r is not None else "?", campaign=camp[0])
    return None


def require(conn: sqlite3.Connection, campaign_id: Optional[int], investigator_id: Optional[int]) -> None:
    """Raise the refusal in words (InvalidState) when the post no longer acts."""
    why = refusal(conn, campaign_id, investigator_id)
    if why is not None:
        raise InvalidState(why)


def require_active(conn: sqlite3.Connection, campaign_id: Optional[int]) -> None:
    """A post acting in a campaign with no investigator of it (a Keeper's number roll in its
    channel): refused in words once the campaign has ended."""
    if campaign_id is None:
        return
    camp = conn.execute("SELECT name, status FROM campaigns WHERE campaign_id=?", (int(campaign_id),)).fetchone()
    if camp is not None and camp[1] != "active":
        raise InvalidState(Msg("fx13x_ended", campaign=camp[0]))


def roll_campaign(roll) -> Optional[int]:
    """The campaign a stored roll was a campaign roll of; None for a personal roll and for one made in a campaign's
    channel by someone who did not play in it."""
    if roll is None or getattr(roll, "luck_scope", "campaign") != "campaign":
        return None
    return getattr(roll, "campaign_id", None)


def opposed_number(roll) -> bool:
    return roll.subject_kind == "numeric" and roll.investigator_id is None and roll.opposed_of is not None


def may_roll_damage(conn, roll, user_id: object) -> bool:
    """The roller or a campaign Keeper can recover the post. An opposed NPC belongs to the Keepers."""
    from cocbot.campaigns.service import KEEPER_ROLES, CampaignService
    if opposed_number(roll) and roll.campaign_id is not None:
        camp = roll.campaign_id
    elif str(roll.user_id) == str(user_id):
        return True
    else:
        camp = roll_campaign(roll) if roll.investigator_id is not None else None
    return camp is not None and CampaignService(conn).role_of(camp, user_id) in KEEPER_ROLES


def require_roll(conn: sqlite3.Connection, roll) -> None:
    """require for a stored roll (cocbot.rolls.service.Roll)."""
    if roll is not None:
        require(conn, roll_campaign(roll), getattr(roll, "investigator_id", None))


def pulp_changed(conn, campaign_id) -> bool:
    from cocbot.campaigns.service import CampaignService
    from cocbot.rulesets import PULP
    return campaign_id is not None and CampaignService(conn).channel_rules(campaign_id)[1].ruleset != PULP


def require_pulp(conn, campaign_id, code="fx17c_talent_rules") -> None:
    if pulp_changed(conn, campaign_id):
        raise InvalidState(Msg(code))


__all__ = ["refusal", "require", "require_active", "require_roll", "roll_campaign", "pulp_changed", "require_pulp",
           "opposed_number", "may_roll_damage"]
