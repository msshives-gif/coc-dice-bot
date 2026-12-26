"""Campaign records for writers that already own a transaction."""
from uuid import uuid4

from engine.launch import current
from engine.storage import campaigns, requests
from engine.storage.one_tx import history_request


def append(tx, campaign, character, actor, authority, kind, field, old, new, *,
           reason=None, ref=None, reverts=None, quiet=False):
    # A standalone write has no continuation. Nested writes share their outer
    # identity, separate from any receipt with a narrower accounting scope.
    request = history_request(tx) or "history:" + uuid4().hex
    return tx.execute("""
        INSERT INTO events(request, action, campaign_id, character_id, actor, authority, kind,
                           lines, reason, reason_given, ref, reverts, quiet, reads, created_at)
        VALUES (?, coalesce((SELECT min(event_id) FROM events WHERE request=?),
                            (SELECT seq+1 FROM sqlite_sequence WHERE name='events'), 1),
                ?, ?, ?, ?, ?, json_array(json_object('key',?,'old',?,'new',?,'asked',NULL,'row',NULL)),
                ?, ?, ?, ?, ?, '[]', strftime('%Y-%m-%dT%H:%M:%fZ','now'))
    """, (request, request, campaign, character, actor, authority, kind, field, old, new,
          reason if reason is not None else "", reason is not None, ref, reverts, quiet)).lastrowid


def append_change(conn, campaign, character, actor, kind, field, old, new, reason, ref=None, reverts=None):
    req = requests.current.get()
    quiet = bool(req and req.quiet and character is not None and field is not None
                 and kind not in current().history_quiet_exclusions)
    role = campaigns.role(conn, campaign, actor) or "anyone"
    return append(conn, int(campaign), character, str(actor), role, kind, field,
                  None if old is None else str(old), None if new is None else str(new),
                  reason=reason, ref=ref, reverts=reverts, quiet=quiet)


def reverse(tx, reversal, *events):
    """The game chooses all affected events, including the named one."""
    tx.executemany("INSERT INTO event_reversals(event_id, reversed_by) VALUES (?,?)",
                   ((event, reversal) for event in dict.fromkeys(events) if event is not None))


def note(tx, event, key, value):
    tx.execute("INSERT INTO event_notes(event_id, key, value) VALUES (?,?,?)", (event, key, value))


def entries(tx, campaign, character=None, *, event=None):
    """Newest first. Let the game filter by viewer before counting visible rows."""
    sql = "SELECT event_id, kind, actor, ref FROM events WHERE campaign_id=?"
    args = [int(campaign)]
    if character is not None:
        sql += " AND character_id=?"
        args.append(int(character))
    if event is not None:
        sql += " AND event_id=?"
        args.append(event)
    return tx.execute(sql + " ORDER BY event_id DESC", args)
