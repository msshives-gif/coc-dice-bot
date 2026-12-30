"""Build waiting entries from the original record and a known public post."""
from engine.table import results
from engine.table.console_text import Waiting


def on_roll(tx, test, detail, **options):
    return Waiting("test", detail=detail, asked_at=test.created_at, channel=test.channel,
                   public_post=results.post_id(tx, test.id, test.channel), **options)


def on_event(tx, event, detail, purpose=None, *, fallback=None, **options):
    """A fallback (event, purpose, label) supplies only the link, never the time of the wait."""
    row = tx.execute("SELECT created_at FROM events WHERE event_id=?", (event,)).fetchone()
    address = results.receipt_address(tx, event, purpose) if row and purpose else None
    if not address and fallback:
        source, kind, label = fallback
        options["link_label"] = label
        address = results.receipt_address(tx, source, kind)
    channel, post = address or (None, None)
    return Waiting("event", detail=detail, asked_at=row[0] if row else None, channel=channel,
                   public_post=post, **options)
