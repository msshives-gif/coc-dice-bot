"""Map game links and groups of related questions to shared decisions."""
import json

from engine.errors import InvalidState
from engine.storage import questions
from engine.storage.questions import StaleAnswer, answering, move, posted, present
from engine.text.i18n import Msg


def ask(tx, kind, snapshot, audience, user, campaign, investigator, roll, damage, event, condition,
        bout, channel, message):
    # Submenus and replacements can point to an already delivered post. Carry only exact public evidence.
    if message is not None and channel is not None and campaign is not None:
        row = tx.execute("SELECT json_extract(snapshot, '$.delivery') FROM questions WHERE campaign_id=? "
                         "AND channel_id=? AND message_id=? AND json_extract(snapshot,'$.delivery.visibility')='public' "
                         "AND json_extract(snapshot,'$.delivery.channel')=channel_id "
                         "AND json_extract(snapshot,'$.delivery.message')=message_id LIMIT 1",
                         (campaign, channel, message)).fetchone()
        if row:
            snapshot = dict(snapshot, delivery=json.loads(row[0]))
    return questions.ask(tx, kind, json.dumps(snapshot, ensure_ascii=False), audience, user=user,
                         campaign=campaign, character=investigator, test=roll, subject=damage,
                         event=event, condition=condition, episode=bout, channel=channel, message=message)


def revise(tx, key, snapshot):
    if not questions.revise(tx, key, json.dumps(snapshot, ensure_ascii=False)):
        raise InvalidState(Msg("nb_used"))


def finish(tx, key, status, actor, answer):
    if not questions.finish(tx, key, status, str(actor), str(answer)):
        raise InvalidState(Msg("nb_used"))


def withdraw_forms(tx, kind, user, iid, before=None):
    questions.close_matching(tx, "withdrawn",
        "SELECT question_id FROM questions WHERE status='open' AND kind=:kind AND user_id=:user "
        "AND investigator_id=:iid AND (:before IS NULL OR question_id<:before)",
        dict(kind=kind, user=str(user), iid=iid, before=before))


_EXPIRED = "utc_epoch(asked_at)<utc_epoch(strftime('%Y-%m-%dT%H:%M:%fZ','now','-60 days'))"


def expired(tx, key):
    return bool(tx.execute("SELECT " + _EXPIRED + " FROM questions WHERE question_id=?", (key,)).fetchone()[0])


def expire(tx):
    questions.close_matching(tx, "stale",
        "SELECT question_id FROM questions WHERE status='open' "
        "AND " + _EXPIRED,
        {}, answer="expired")


def end_campaign(tx, campaign):
    questions.close_matching(tx, "stale",
        "SELECT question_id FROM questions WHERE status='open' AND campaign_id=:campaign AND question_id IS NOT :key",
        dict(campaign=int(campaign), key=getattr(tx, "answering_id", None)), answer="campaign.end")


def retire_for_switch(tx):
    questions.close_matching(tx, "stale", "SELECT question_id FROM questions WHERE status='open'",
                             {}, answer="new database")


def withdraw_losses(tx, roll):
    questions.close_matching(tx, "withdrawn",
        "SELECT question_id FROM questions WHERE roll_id=:roll AND status='open' AND question_id<>:key "
        "AND (kind='loss' OR (kind='bout' AND json_type(snapshot,'$.data.loss') IS NOT NULL))",
        dict(roll=roll, key=tx.answering_id))


def answer_round(tx, actor, condition, key, original):
    questions.close_matching(tx, "answered",
        "SELECT question_id FROM questions WHERE condition_id=:condition AND status='open' AND question_id<>:key "
        "AND (question_id=:original OR json_extract(snapshot,'$.data.round_question')=:original)",
        dict(condition=condition, key=key, original=original), actor=str(actor), answer="roll")


def answer_encounter(tx, actor, campaign, investigator, first, shock_ids):
    questions.close_matching(tx, "answered",
        "SELECT question_id FROM questions WHERE kind='int' AND status='open' AND campaign_id=:cid "
        f"AND investigator_id=:iid AND question_id<>:pressed AND event_id IN ({shock_ids})",
        dict(cid=campaign, iid=investigator, pressed=getattr(tx, "answering_id", 0), first=first),
        actor=str(actor), answer="roll")
