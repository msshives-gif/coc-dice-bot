"""Build waiting entries from the original record and a known public post."""
from engine.table import results
from engine.table.console_text import Waiting


def player(tx, campaign, character):
    """The active player of this live sheet, independent of who rolled."""
    row = tx.execute("""
        SELECT a.user_id FROM campaign_cast a JOIN live_characters c USING(character_id)
        WHERE a.campaign_id=? AND a.character_id=? AND a.status='active' AND a.user_id=c.owner
    """, (campaign, character)).fetchone()
    return row[0] if row else None


def present(tx, campaign, character, *, card=False):
    if card:
        return tx.execute("SELECT 1 FROM live_characters WHERE character_id=?", (character,)).fetchone() is not None
    return player(tx, campaign, character) is not None


def on_roll(tx, test, detail, *, key, **options):
    return Waiting("test", key=key, detail=detail, asked_at=test.created_at, channel=test.channel,
                   public_post=results.post_id(tx, test.id, test.channel), **options)


def on_event(tx, event, detail, purpose=None, *, key, fallback=None, **options):
    """A fallback (event, purpose, label) supplies only the link, never the time of the wait."""
    row = tx.execute("SELECT created_at FROM events WHERE event_id=?", (event,)).fetchone()
    address = results.receipt_address(tx, event, purpose) if row and purpose else None
    if not address and fallback:
        source, kind, label = fallback
        options["link_label"] = label
        address = results.receipt_address(tx, source, kind)
    channel, post = address or (None, None)
    return Waiting("event", key=key, source_event=event, detail=detail, asked_at=row[0] if row else None, channel=channel,
                   public_post=post, **options)
