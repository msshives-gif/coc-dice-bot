"""Choose a campaign channel and look up the primary Keeper."""
from __future__ import annotations

from typing import Optional

from cocbot.db.connection import get_conn
from cocbot.ui.keeper_text import mention


def post_channel(db_path: str, campaign_id: int, here: Optional[object]) -> Optional[str]:
    """Where a campaign's public line goes. No channel is stored as the main one: the channel the action happened in
    when it is one of the campaign's, else the first linked; None when it has none."""
    with get_conn(db_path) as conn:
        linked = [r[0] for r in conn.execute("SELECT channel_id FROM campaign_channels WHERE campaign_id=? "
                                             "ORDER BY utc_epoch(added_at) NULLS LAST, rowid", (int(campaign_id),))]
    if not linked:
        return None
    return str(here) if here is not None and str(here) in linked else linked[0]


def keeper_mention(conn, campaign_id: int) -> str:
    """The primary Keeper's mention ('' when the campaign has none)."""
    r = conn.execute("SELECT user_id FROM campaign_members WHERE campaign_id=? AND role='keeper' AND status='active'",
                     (int(campaign_id),)).fetchone()
    return mention(r[0]) if r else ""
