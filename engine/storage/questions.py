"""Persistent decisions. The game supplies the meaning of the links and snapshot."""
from contextlib import contextmanager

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
