"""What /help's starting card is chosen from: the asker's sheets and campaign roles, read for one place (read only).

The card itself and its topics are declared in apps/im_bot/commands.py::guide."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from engine.launch import current
from engine.storage import campaigns
from engine.storage.channel_links import linked_channel
from engine.table import results
from engine.text.post_text import escape_markdown
from imbot.content import content
from imbot.campaigns import Roster


def rewards():
    return {"rewards": " · ".join(f"{escape_markdown(name)} {low}" + (f"–{high}" if low != high else "")
                                  for name, low, high in content().xp_rewards)}


def reminders():
    return {"reminders": "\n".join("• " + line for line in content().reminders)}


@dataclass(frozen=True)
class Situation:
    campaign: Optional[str]     # the name of this place's active campaign
    runs_here: bool             # a GM or assistant of this place's campaign
    runs_any: bool              # of any active campaign
    in_campaigns: bool          # this place has a campaign, or the asker plays in one
    playing: Optional[str]      # the sheet the asker plays in this place's campaign
    playing_id: Optional[int]
    draft: Optional[str]        # the asker's newest unfinished sheet
    draft_id: Optional[int]
    ready: Optional[str]        # eligible here, or the newest finished sheet away from a campaign
    ready_id: Optional[int]
    blocked: bool
    influence: bool


def read(tx, user, channel) -> Situation:
    game = current()
    link = linked_channel(tx, channel)
    here = campaigns.record(tx, link[0]) if link else None
    here = here if here and here[2] == "active" else None
    sheets = tx.execute("SELECT character_id, name, finished FROM live_characters JOIN im_sheets USING(character_id) "
                        "WHERE owner=? AND variant='im' ORDER BY character_id DESC", (str(user),)).fetchall()
    played = tx.execute("SELECT character_id FROM campaign_cast WHERE campaign_id=? AND user_id=? AND status='active'",
                        (here[0], str(user))).fetchone() if here else None
    playing = next((row for row in sheets if played and row[0] == played[0]), None)
    gms = set(game.gm_roles)
    roster = Roster(tx)
    draft = next((row for row in sheets if not row[2]), None)
    finished = [row for row in sheets if row[2] and row is not playing]
    eligible = {choice.id for choice in roster.choices(user, here[0])} if here and finished else set()
    ready = next((row for row in finished if not here or row[0] in eligible), None)
    runs_here = bool(here) and campaigns.role(tx, here[0], user) in gms
    waiting = (runs_here or playing) and any(not results.closed(tx, n) for n, in tx.execute("""
        SELECT test_id FROM im_influence_requests i JOIN tests t USING(test_id)
        WHERE i.status='waiting' AND t.channel=? AND (i.asker=? OR ?)
          AND i.campaign_id=?""", (str(channel), str(user), runs_here, here[0])))
    return Situation(
        campaign=here[1] if here else None,
        runs_here=runs_here, influence=bool(waiting),
        runs_any=bool(campaigns.active_roles(tx, user) & gms),
        in_campaigns=bool(link) or bool(roster.list_for(user, (game.campaign_player_role,))),
        playing=playing[1] if playing else None,
        playing_id=playing[0] if playing else None,
        draft=draft[1] if draft else None, draft_id=draft[0] if draft else None,
        ready=ready[1] if ready else None, ready_id=ready[0] if ready else None,
        blocked=bool(finished) and ready is None)
