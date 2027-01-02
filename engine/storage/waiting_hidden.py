"""Personal waiting list preferences. Never settle the record behind an entry."""
from secrets import randbelow


def hidden(tx, campaign, viewer):
    return {key: (number, digest) for key, number, digest in tx.execute(
        "SELECT entry,hidden_id,digest FROM waiting_hidden WHERE campaign_id=? AND viewer=?", (campaign, str(viewer)))}


def hide(tx, campaign, viewer, entry, digest):
    # SQLite reuses a deleted last rowid. An old Undo must not restore the next dismissal.
    # Fifteen hex digits leave room for four full-width IDs and the generation stamp.
    number = randbelow(2**60 - 1) + 1
    tx.execute("INSERT INTO waiting_hidden(hidden_id,campaign_id,viewer,entry,digest) VALUES (?,?,?,?,?) "
               "ON CONFLICT(campaign_id,viewer,entry) DO UPDATE SET hidden_id=excluded.hidden_id,"
               "digest=excluded.digest,hidden_at=excluded.hidden_at", (number, campaign, str(viewer), entry, digest))
    return number


def show(tx, number, viewer, campaign):
    row = tx.execute("DELETE FROM waiting_hidden WHERE hidden_id=? AND viewer=? AND campaign_id=? RETURNING entry",
                     (number, str(viewer), campaign)).fetchone()
    return row[0] if row else None


def forget(tx, campaign, viewer, keys):
    if keys:
        tx.executemany("DELETE FROM waiting_hidden WHERE campaign_id=? AND viewer=? AND entry=?",
                       [(campaign, str(viewer), key) for key in keys])
