"""Resolve campaign links without changing the location of a post."""
from contextlib import contextmanager
from contextvars import ContextVar

from engine.launch import current
from engine.storage import campaigns


_place = ContextVar("place", default=(None, None, False))


@contextmanager
def in_channel(channel_id, parent_id, *, thread=False):
    """Carry only the Discord relationship across nested service calls, never a campaign decision."""
    token = _place.set((str(channel_id) if channel_id is not None else None,
                        str(parent_id) if parent_id is not None else None, thread or parent_id is not None))
    try:
        yield
    finally:
        _place.reset(token)


def current_channel():
    return _place.get()[0]


def thread_parent(channel_id):
    here, parent, _ = _place.get()
    return parent if here == str(channel_id) else None


def in_thread():
    return _place.get()[2]


def linked_to_campaign(tx, channel, campaign) -> bool:
    """Is the channel linked to this campaign, directly or through its parent?"""
    link = linked_channel(tx, channel)
    return bool(link and link[0] == campaign)


def linked_channel(conn, channel_id, parent_id=None):
    """Return the active link (campaign, channel, guild), preferring an explicit thread link.

    A Console elsewhere can supply the parent saved with the roll or question. Look up
    both links afresh so unlinking and relinking take effect on the next action.
    """
    if channel_id is None or not current().campaign_gm_role:
        return None
    for candidate in (channel_id, thread_parent(channel_id) or parent_id):
        if candidate is not None:
            row = campaigns.linked(conn, candidate)
            if row:
                return row
    return None
