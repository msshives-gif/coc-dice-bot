"""What an insanity still offers the Keeper after its post: one insane talent draw, and its end after rest or
development. The buttons and a return to the campaign (rejoin) read the same answers here."""
from cocbot import event_kinds as ek
from cocbot.campaigns import questions, sanity_day as SD
from cocbot.campaigns.self_help import phase_event
from cocbot.pulp import rules as R


def talent_receipt(conn, event):
    # Restoring a withdrawn onset gives it a new ID. Temporary and indefinite insanity
    # from the same loss still have separate draws, including a draw whose Add was never used.
    row = conn.execute(
        "SELECT q.question_id FROM campaign_events e JOIN campaign_events prior "
        "ON prior.kind=e.kind AND prior.campaign_id=e.campaign_id AND prior.investigator_id=e.investigator_id "
        "AND prior.field=e.field AND (prior.event_id=e.event_id OR prior.ref_id=e.ref_id) "
        "JOIN questions q ON q.event_id=prior.event_id AND q.kind='san.add' "
        "WHERE e.event_id=? ORDER BY q.question_id LIMIT 1", (event,)).fetchone()
    return questions.get(conn, row[0]) if row else None


def legacy_award(conn, event):
    """Before san.add, the only receipt for a completed Add was the hero's campaign history."""
    rows = conn.execute(
        "SELECT a.new_value, a.investigator_id FROM campaign_events e JOIN campaign_events a ON a.campaign_id=e.campaign_id "
        "AND a.investigator_id=e.investigator_id WHERE e.event_id=? AND a.event_id>e.event_id "
        f"AND a.kind='{ek.PULP_TALENT_ADD}' AND a.reverted_by_event_id IS NULL "
        "AND NOT EXISTS (SELECT 1 FROM questions q WHERE q.kind='san.add' AND q.investigator_id=e.investigator_id "
        "AND q.event_id>e.event_id AND q.event_id<a.event_id AND q.status='answered') ORDER BY a.event_id", (event,))
    keys = {entry.name: key for key, entry in R.insane_talents().items()}
    for name, iid in rows:
        if name in keys and conn.execute("SELECT 1 FROM investigator_talents WHERE investigator_id=? AND talent_key=?",
                                         (iid, keys[name])).fetchone():
            return name
    return None


def draw_open(conn, event):
    """This onset's post offered an insane talent roll and nothing was drawn for it. A further loss while already
    insane sets its indefinite insanity without that offer (its loss has a SANITY_BOUT_AGAIN line)."""
    row = conn.execute("SELECT field, ref_id FROM campaign_events WHERE event_id=? AND kind=?",
                       (event, ek.SANITY_INSANITY)).fetchone()
    if not row or row[0] not in (SD.TEMPORARY, SD.INDEFINITE):
        return False
    if row[0] == SD.INDEFINITE and conn.execute("SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=?",
                                                (ek.SANITY_BOUT_AGAIN, row[1])).fetchone():
        return False
    return not talent_receipt(conn, event) and not legacy_award(conn, event)


def recovery_period(conn, campaign_id, kind):
    return (phase_event(conn, campaign_id) if kind == SD.INDEFINITE
            else SD.current_day(conn, campaign_id)[0])


def last_removal(conn, campaign_id, condition_id):
    # Revert restores the same condition id. A button drawn before the removal stays spent.
    return conn.execute("SELECT MAX(event_id) FROM campaign_events WHERE campaign_id=? "
                        f"AND kind='{ek.CONDITION_REMOVE}' AND ref_id=?", (campaign_id, condition_id)).fetchone()[0]


def can_recover(inv, conditions):
    return inv.san != 0 and not any(m.bot_key == SD.PERMANENT for m in conditions)


def recovery_open(conn, campaign_id, inv, conditions, condition_id, kind, period, removed):
    """An End insanity offer made in this period for this mark can still be taken (the caller checks the mark is held)."""
    return (can_recover(inv, conditions) and removed == last_removal(conn, campaign_id, condition_id)
            and period == recovery_period(conn, campaign_id, kind))
