"""Persistent decisions. The game supplies the meaning of the links and snapshot."""
from contextlib import contextmanager
import json

from engine.storage.one_tx import one_tx


class StaleAnswer(Exception):
    """A failed premise. Pass the refusal exception as the sole argument."""


def ask(tx, kind, snapshot, audience, *, user=None, campaign=None, character=None, test=None,
        subject=None, event=None, condition=None, episode=None, channel=None, message=None):
    return tx.execute(
        "INSERT INTO question_records(kind, snapshot, audience, user_id, campaign_id, character_id, "
        "test_id, object_id, event_id, condition_id, episode_id, channel_id, message_id) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (kind, snapshot, audience, user, campaign, character, test, subject, event, condition,
         episode, channel, message)).lastrowid


def mark_notified(tx, key, kind):
    """Only the first caller can claim a refusal notice for this open offer."""
    return tx.execute("""
        UPDATE question_records SET snapshot=json_set(snapshot,'$.notified',1)
        WHERE question_id=? AND kind=? AND status='open' AND json_type(snapshot,'$.notified') IS NULL
    """, (key, kind)).rowcount


def record_refusal(tx, kind, character, sender, campaign, receiver, decision):
    """Keep a closed delivery receipt without taking or superseding an open question."""
    return tx.execute("""
        INSERT INTO question_records(kind,character_id,campaign_id,user_id,event_id,audience,
                                     answered_by,snapshot,status,answer,ended_at)
        SELECT :kind,:sheet,:campaign,:receiver,:event,'actor',:sender,'{}','stale','blocked',
               strftime('%Y-%m-%dT%H:%M:%fZ','now')
        WHERE NOT EXISTS (SELECT 1 FROM question_records
            WHERE kind=:kind AND character_id=:sheet AND campaign_id=:campaign AND user_id=:receiver
              AND event_id IS :event AND answered_by=:sender)
    """, dict(kind=kind, sheet=character, campaign=campaign, receiver=receiver,
              event=decision, sender=sender)).rowcount


def successor(tx, key, snapshot):
    """Replace just the terms. Preserve the subject, audience and location of the retired decision."""
    row = tx.execute(
        "SELECT kind, audience, user_id, campaign_id, character_id, test_id, object_id, event_id, "
        "condition_id, episode_id, channel_id FROM question_records "
        "WHERE question_id=? AND status='stale' AND answer='replaced'", (key,)).fetchone()
    if not row:
        raise RuntimeError("Missing replaced question")
    return ask(tx, row[0], snapshot, row[1], user=row[2], campaign=row[3], character=row[4], test=row[5],
               subject=row[6], event=row[7], condition=row[8], episode=row[9], channel=row[10])


def revise(tx, key, snapshot):
    return tx.execute("UPDATE question_records SET snapshot=? WHERE question_id=? AND status='open'",
                      (snapshot, key)).rowcount


def present(tx, key, prompt, channel, message, *, delivery=None):
    changed = tx.execute("UPDATE question_records SET snapshot=json_set(snapshot,'$.prompt',?), "
                         "channel_id=coalesce(?,channel_id), message_id=coalesce(?,message_id) "
                         "WHERE question_id=? AND status='open'", (prompt, channel, message, key)).rowcount
    if delivery and changed:
        _delivery(tx, key, delivery)


def posted(tx, key, message, channel, *, delivery=None):
    # Acknowledgement of the first delivery can race the answer.
    changed = tx.execute("UPDATE question_records SET message_id=?, channel_id=coalesce(?,channel_id) "
                         "WHERE question_id=? AND message_id IS NULL", (message, channel, key)).rowcount
    if delivery and changed:
        _delivery(tx, key, delivery)


def move(tx, key, message, *, delivery=None):
    changed = tx.execute("UPDATE question_records SET message_id=? WHERE question_id=? AND status='open'",
                         (message, key)).rowcount
    if delivery and changed:
        _delivery(tx, key, delivery)


def _delivery(tx, key, delivery):
    """Bind a successful delivery to this exact destination in the same transaction as its address."""
    tx.execute("UPDATE question_records SET snapshot=json_set(snapshot,'$.delivery', "
               "json_object('visibility',?, 'recipient',?, 'channel',channel_id, 'message',message_id)) "
               "WHERE question_id=?", (*delivery, key))


def finish(tx, key, status, actor, answer):
    """Return whether this call won the decision."""
    if status == "open":
        raise ValueError("Expected a final status")
    return tx.execute(
        "UPDATE question_records SET status=?, answered_by=?, answer=?, ended_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
        "WHERE question_id=? AND status='open'", (status, actor, answer, key)).rowcount == 1


def is_open(tx, key):
    return tx.execute("SELECT 1 FROM question_records WHERE question_id=? AND status='open'",
                      (key,)).fetchone() is not None


def _claim(tx, req, answer):
    from engine.errors import InvalidState
    from engine.text import refusals
    if req.option_check:
        req.option_check(tx)
    if not finish(tx, req.option_question, "answered", req.actor, answer):
        raise InvalidState(refusals.message("used"))


def handoff(tx, successor):
    """Pass this choice to a stored successor or return its key to the live continuation."""
    from engine.storage.requests import current
    req = current.get()
    if req and req.option_question:
        _claim(tx, req, "forward")
        parent = req.option_question
        if successor is not None and not tx.execute("UPDATE question_records SET snapshot=json_set(snapshot,'$.parent',?) "
                          "WHERE question_id=? AND status='open'", (req.option_question, successor)).rowcount:
            raise RuntimeError("Missing successor")
        req.option_question = req.option_check = None
        return parent


def record_choice_test(tx, number):
    """Claim once in the first test's write transaction. Later tests in a set share that choice."""
    from engine.errors import InvalidState
    from engine.storage.requests import current
    from engine.text import refusals
    req = current.get()
    if not req or not (req.option_question or req.option_parent):
        return
    if req.option_question:
        _claim(tx, req, "selected")
    key = req.option_question or req.option_parent
    while key:
        if not tx.execute("UPDATE question_records SET test_id=? WHERE question_id=? AND status='answered' "
                          "AND answered_by=? AND test_id IS NULL", (number, key, req.actor)).rowcount:
            raise InvalidState(refusals.message("used"))
        key, slot = tx.execute("SELECT json_extract(snapshot,'$.parent'), json_extract(snapshot,'$.group') "
                               "FROM question_records WHERE question_id=?", (key,)).fetchone()
        if slot:
            if not finish(tx, slot, "answered", req.actor, "selected"):
                raise InvalidState(refusals.message("used"))
            if not tx.execute("UPDATE question_records SET test_id=? WHERE question_id=? AND test_id IS NULL",
                              (number, slot)).rowcount:
                raise InvalidState(refusals.message("used"))
    req.option_question = req.option_check = req.option_parent = None


def acknowledge_expiry(tx, key, actor):
    """A channel sweep closed this question with no presser. Only its first acknowledgement wins."""
    return tx.execute(
        "UPDATE question_records SET answered_by=? WHERE question_id=? AND kind='confirm' "
        "AND status='stale' AND answer='expired' AND answered_by IS NULL", (actor, key)).rowcount == 1


def close_matching(tx, status, select_ids, bindings, *, answer=None, actor=None):
    """End a set together. Supply a fixed SELECT with named parameters, binding all input."""
    if status == "open":
        raise ValueError("Expected a final status")
    return tx.execute(
        "UPDATE question_records SET status=:_status, answered_by=coalesce(:_actor,answered_by), "
        "answer=coalesce(:_answer,answer), ended_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
        f"WHERE status='open' AND question_id IN ({select_ids})",
        dict(bindings, _status=status, _answer=answer, _actor=actor)).rowcount


def end_campaign(tx, campaign):
    close_matching(tx, "stale",
        "SELECT question_id FROM question_records WHERE status='open' AND campaign_id=:campaign AND question_id IS NOT :key",
        dict(campaign=int(campaign), key=getattr(tx, "answering_id", None)), answer="campaign.end")


@contextmanager
def answering(conn, key, actor, answer, *, read, closed, withdrawn=False, defer_stale=False, after=None):
    """Read and settle one decision under the write lock, including any successors.

    read returns the game's row with status. closed supplies its refusal. Only a
    failed premise before any write may persist a refusal. A surrounding action
    runner can instead take responsibility for the mark and receipt.
    """
    refusal = None
    with one_tx(conn) as tx:
        before = tx.total_changes
        row = read(tx, key)
        if not row or row["status"] != "open":
            raise closed(tx, row)
        try:
            yield tx, row
        except StaleAnswer as exc:
            if defer_stale:
                raise
            refusal = exc.args[0]
            if (tx.total_changes != before
                    or not finish(tx, key, "stale", str(actor), str(refusal.args[0]))
                    or tx.total_changes != before + 1):
                raise RuntimeError("Expected only one stale question on refusal") from exc
        else:
            result = getattr(tx, "receipt", answer)
            if not finish(tx, key, "withdrawn" if withdrawn else "answered", str(actor), str(result)):
                raise closed(tx, row)
            if after and not withdrawn:
                after(tx, row, result)
    if refusal is not None:
        raise refusal


def redirect(tx, keys, new):
    tx.executemany("UPDATE question_records SET user_id=? WHERE status='open' AND question_id=?", [(new, q) for q in keys])


def join_prompt(raw):
    data = json.loads(raw).get("data")
    return isinstance(data, dict) and ("deny" in data or "user" in data)


def cancel_join(tx, cid, user, character, *, reason="replaced"):
    """The first denial has a deny marker but no request event."""
    close_matching(tx, "stale", """
        SELECT question_id FROM question_records WHERE status='open'
        AND campaign_id=:cid AND character_id=:n AND (
            (kind='join' AND CAST(json_extract(snapshot,'$.data.user') AS TEXT)=:user)
            OR (kind='console' AND CAST(json_extract(snapshot,'$.data.deny') AS TEXT)=:user))
        """, dict(cid=cid, n=character, user=str(user)), answer=reason)
