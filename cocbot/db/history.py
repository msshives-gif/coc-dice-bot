"""The game chooses the subject, line and consequences. Storage owns the journal."""
from engine.storage import campaigns, history, requests


# Start with the indexed note instead of checking a scalar subquery on every
# History line. CROSS JOIN keeps this order even with a filter on kind.
_BY_NOTE = "FROM event_notes n CROSS JOIN campaign_events USING(event_id) WHERE n.value=? AND "
BY_BELIEF = _BY_NOTE + "n.key='belief_source' AND reverted_by_event_id IS NULL"
BY_HIT = _BY_NOTE + "n.key='magic_after' AND reverted_by_event_id IS NULL"


def append(conn, campaign, investigator, actor, kind, field, old, new, reason, ref=None, reverts=None):
    req = requests.current.get()
    # Only changes eligible for sheet_event could carry a quiet mark.
    quiet = bool(req and req.quiet and investigator is not None and field is not None and kind != "roll")
    role = campaigns.role(conn, campaign, actor) or "anyone"
    return history.append(conn, int(campaign), investigator, str(actor), role, kind, field,
                          None if old is None else str(old), None if new is None else str(new),
                          reason=reason, ref=ref, reverts=reverts, quiet=quiet)


def reverse(conn, reversal, *events):
    history.reverse(conn, reversal, *events)


def annotate(conn, event, *, belief_source=None, mp_before=None, magic_after=None, magic_damage=None):
    for key, value in (("belief_source", belief_source), ("mp_before", mp_before),
                       ("magic_after", magic_after), ("magic_damage", magic_damage)):
        if value is not None:
            history.note(conn, event, key, value)
