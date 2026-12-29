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

from engine.errors import InvalidState
from engine.table.campaigns import require, require_active, refusal
from engine.text.i18n import Msg
from cocbot.rulesets import PULP
from engine.table import audience, recovery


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
    if opposed_number(roll) and roll.campaign_id is not None:
        camp = roll.campaign_id
    elif str(roll.user_id) == str(user_id):
        if roll.investigator_id is None or conn.execute(
                "SELECT 1 FROM investigators WHERE investigator_id=? AND owner_user_id=? AND status<>'archived'",
                (roll.investigator_id, str(user_id))).fetchone():
            return True
        camp = roll_campaign(roll)
    else:
        camp = roll_campaign(roll) if roll.investigator_id is not None else None
    return camp is not None and audience.is_gm(conn, camp, user_id)


def require_player_roll(conn, roll):
    """The original player can read past rolls after a move, but cannot spend or mark the new sheet."""
    require_roll(conn, roll)
    if recovery.forfeited(conn, roll.id):
        raise InvalidState(Msg("archive_ended"))
    if roll.investigator_id is not None and not conn.execute(
            "SELECT 1 FROM investigators WHERE investigator_id=? AND owner_user_id=? AND status<>'archived'",
            (roll.investigator_id, str(roll.user_id))).fetchone():
        raise InvalidState(Msg("give_no_longer"))


def require_roll(conn: sqlite3.Connection, roll) -> None:
    """require for a stored roll (cocbot.rolls.service.Roll)."""
    if roll is not None:
        require(conn, roll_campaign(roll), getattr(roll, "investigator_id", None))


def pulp_changed(conn, campaign_id) -> bool:
    from cocbot.campaigns.roster import CampaignRoster
    return campaign_id is not None and CampaignRoster(conn).channel_rules(campaign_id)[1].ruleset != PULP


def require_pulp(conn, campaign_id, code="fx17c_talent_rules") -> None:
    if pulp_changed(conn, campaign_id):
        raise InvalidState(Msg(code))


__all__ = ["refusal", "require", "require_active", "require_roll", "roll_campaign", "pulp_changed", "require_pulp",
           "opposed_number", "may_roll_damage"]
