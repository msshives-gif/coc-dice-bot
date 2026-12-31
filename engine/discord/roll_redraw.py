"""Redraw a public roll at its saved address after a table-wide change."""
from engine.discord.roll_posts import Posts
from engine.storage.connection import get_conn


async def redraw_saved(it, press, channel, number, message, *, controls_only=False, closed_text=None):
    """Resolve the original channel under the post's lock, including cross-channel cleanup."""
    posts = Posts(it, press)
    posts.channel = channel

    def destination():
        if str(it.channel_id) == channel and hasattr(it.channel, "get_partial_message"):
            return it.channel
        return it.client.get_partial_messageable(int(channel))

    return await posts.redraw_post(number, message, resolve_channel=destination,
                                   controls_only=controls_only, closed_text=closed_text)


async def redraw_original(it, press, number, *, check):
    """Keep the acting interaction for private delivery failures."""
    posts = Posts(it, press)
    with get_conn(posts.path) as tx:
        row = tx.execute("SELECT channel FROM tests WHERE test_id=? AND visibility='public'",
                         (number,)).fetchone()
    if not row:
        return
    posts.channel = row[0]

    def resolve_channel():
        # Posts calls this under the message lock. The link may have changed while waiting.
        with get_conn(posts.path) as tx:
            check(tx, posts.channel)
        if posts.channel != str(it.channel_id):
            return it.client.get_partial_messageable(int(posts.channel))
        return getattr(it, "channel", None)

    return await posts.redraw(number, saved=True, resolve_channel=resolve_channel)
