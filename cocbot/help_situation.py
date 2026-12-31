"""What /help's starting card is chosen from: the asker's investigators and roles, read for one place (read only).

The card itself and its topics are declared in apps/discord_bot/coc_commands.py::help_page."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from cocbot.campaigns.creation import campaign_for_creation, channel_campaign, latest_rules
from cocbot.characters.collection import MAX_LIVE_INVESTIGATORS
from cocbot.db import repo_investigators
from cocbot.occupations.creation_steps import draft_direction
from engine.text.i18n import Msg
from cocbot.rulesets import PULP
from engine.storage import builds, campaigns

RUNS = ("keeper", "assistant")


@dataclass(frozen=True)
class Situation:
    invitation: tuple[str, int] | None
    full: bool
    campaign: Optional[str]     # the name of this place's active campaign
    pulp_here: bool             # this place's campaign plays Pulp
    runs_here: bool             # Keeper or assistant of this place's campaign
    runs_any: bool              # Keeper or assistant of any active campaign
    playing: Optional[str]      # the investigator the asker plays in this place's campaign
    luck_spending: bool
    draft: Optional[str]        # the asker's most recently changed draft
    draft_id: Optional[int]
    draft_action: Optional[Msg]
    shared_channel: Optional[str]
    ready: Optional[str]        # eligible here, or the latest finished investigator outside a campaign
    ready_id: Optional[int]
    blocked: bool               # has finished investigators, none can join here
    pulp_owned: bool            # one of the asker's drafts or finished investigators is a Pulp hero


def read(conn, user, channel) -> Situation:
    here = channel_campaign(conn, channel)
    role = campaigns.role(conn, here.id, user) if here else None
    owned = conn.execute(
        "SELECT investigator_id, name, status, ruleset, experience_package FROM investigators WHERE owner_user_id=? "
        "AND status IN ('draft', 'ready') ORDER BY updated_at DESC, investigator_id DESC", (str(user),)).fetchall()
    played = conn.execute(
        "SELECT character_id FROM campaign_cast WHERE campaign_id=? AND user_id=? AND status='active'",
        (here.id, str(user))).fetchone() if here else None
    playing = next((row for row in owned if played and row[0] == played[0]), None)
    busy = {row[0] for row in conn.execute(
        "SELECT p.character_id FROM campaign_cast p JOIN campaigns c USING(campaign_id) "
        "WHERE p.user_id=? AND p.status='active' AND c.status='active'", (str(user),))}
    invite = conn.execute(
        "SELECT c.name,c.campaign_id FROM campaign_people p JOIN campaign_records c USING(campaign_id) "
        "WHERE p.user_id=? AND p.status='invited' AND c.status='active' "
        "ORDER BY c.campaign_id IS ? DESC, c.campaign_id DESC LIMIT 1",
        (str(user), here.id if here else None)).fetchone()
    target = campaign_for_creation(conn, invite[1]) if invite else here

    def fits(row):
        return target.accepts(row[3]) and (target.packages or not row[4])

    draft = next((repo_investigators.get(conn, row[0]) for row in owned
                  if row[2] == "draft" and (not invite or fits(row))), None)
    shared = builds.read(conn, draft.id) if draft else None
    finished = [row for row in owned if row[2] == "ready" and row is not playing]
    # CreationCampaign carries both join gates (CampaignRoster._join_gate). Keep the query read-only and
    # independent of how many investigators the player has.
    if target:
        ready = next((row for row in finished if row[0] not in busy and fits(row)), None)
    else:
        ready = min(finished, key=lambda row: row[0] in busy, default=None)
    return Situation(
        invitation=tuple(invite) if invite else None,
        full=len(owned) >= MAX_LIVE_INVESTIGATORS,
        campaign=here.name if here else None,
        pulp_here=bool(here and here.ruleset == PULP),
        runs_here=role in RUNS,
        runs_any=bool(campaigns.active_roles(conn, user) & set(RUNS)),
        playing=playing[1] if playing else None,
        luck_spending=bool(playing and latest_rules(conn, here.id)[1].luck_spending),
        draft=draft.name if draft else None, draft_id=draft.id if draft else None,
        draft_action=draft_direction(conn, draft) if draft else None,
        shared_channel=shared.channel if shared else None,
        ready=ready[1] if ready else None, ready_id=ready[0] if ready else None,
        blocked=bool(finished) and ready is None,
        pulp_owned=any(row[3] == PULP for row in owned))
