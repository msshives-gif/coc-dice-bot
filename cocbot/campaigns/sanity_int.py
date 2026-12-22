"""Judge a loss's INT roll, record temporary insanity and follow changes from Luck or a push.

Roll INT and a typed INT check settle the same encounter. The loss and its eligibility
come from sanity_day.
"""
from __future__ import annotations

import re as _re
import sqlite3
from dataclasses import dataclass
from typing import Optional, Tuple

from cocbot.campaigns.records import resource_value
from cocbot.campaigns.sanity_day import (
    INT_LOSS, SHOCK_IDS, TEMPORARY, Insanity, News, _label_lang, _reverted, _set, _source,
    assess, int_due, int_rolled, sanity_moved, shock_events, shock_loss,
)
from cocbot.campaigns.service import CampaignService
from cocbot.campaigns.standing import require
from cocbot.characters.check_target import named_roll_for
from engine.errors import CharacterError, InvalidState
from cocbot.event_kinds import SANITY_INSANITY as INSANITY, SANITY_INT as INT_ROLL, SANITY_INT_AFTER as INT_LUCK
from engine.text.i18n import Msg, render
from engine.rolling import dice
from cocbot.pulp.roll_talents import chain
from cocbot.rolls.outcome import outcome


def check_int(conn: sqlite3.Connection, user_id: object, news: News, keeper: bool = False) -> None:
    """Refusals of "Roll INT" before anything is rolled: the loss's player only, once per loss, while they play.
    keeper: a Keeper or assistant of the campaign presses it for the player (the caller checked
    the role; the roll is still the investigator's)."""
    if not keeper and str(user_id) != news.user_id:
        raise InvalidState(Msg("s2_int_not_yours", name=news.name))
    # an ended campaign, a hero gone
    require(conn, news.campaign_id, news.investigator_id)
    if int_rolled(conn, news.campaign_id, news.investigator_id, news.event_id):
        raise InvalidState(Msg("s2_int_done", name=news.name))
    if _reverted(conn, news.event_id):
        raise InvalidState(Msg("s2_int_reverted", name=news.name))
    if shock_events(conn, news.event_id)[1] != news.event_id:
        raise InvalidState(Msg("fx17c3_use_combined"))
    left = shock_loss(conn, news.event_id)
    if left < INT_LOSS:
        raise InvalidState(Msg("s2_int_reduced", name=news.name, loss=left))
    p = CampaignService(conn)._participant(news.campaign_id, news.investigator_id)
    if p is None or p.status != "active":
        raise InvalidState(Msg("rs3_left", name=news.name))
    # Sanity 0 now: no INT roll
    san = resource_value(CampaignService(conn)._view(p), "san")
    if san is not None and int(san) <= 0:
        raise InvalidState(Msg("cs_s_int_at_zero_now", name=news.name))


@dataclass(frozen=True)
class IntResult:
    success: bool
    roll_id: int
    hours: Optional[int]
    insanity: Optional[Insanity]


def int_result(conn: sqlite3.Connection, user_id: object, news: News, roll_id: int, success: bool,
               lang: str, keeper: bool = False) -> IntResult:
    """The INT roll's result read for the player, once per loss: a failure, no insanity; a success, temporarily
    insane for 1D10 hours (rolled here) and the condition set."""
    svc = CampaignService(conn)
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        check_int(conn, user_id, news, keeper)
        svc._log(news.campaign_id, user_id, INT_ROLL, news.investigator_id, "int", None,
                 f"#{int(roll_id)} {'success' if success else 'failure'}", ref_id=news.event_id)
        # A typed check or either linked post answers the whole encounter.
        # The enclosing button transaction finishes its own question.
        conn.execute(
            "UPDATE questions SET status='answered', answer='roll', answered_by=:actor, "
            "ended_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE kind='int' AND status='open' "
            "AND campaign_id=:cid AND investigator_id=:iid AND question_id<>:pressed "
            f"AND event_id IN ({SHOCK_IDS})",
            dict(actor=str(user_id), cid=news.campaign_id, iid=news.investigator_id,
                 pressed=getattr(conn, "answering_id", 0), first=_source(conn, news.event_id)))
        hours = insanity = None
        if success:
            hours = dice.roll_dice(1, 10)[0]
            insanity = _set(svc, user_id, news.campaign_id, news.investigator_id, TEMPORARY,
                            render("s2_cond_temporary", _label_lang(lang), hours=hours), news.event_id, False)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return IntResult(bool(success), int(roll_id), hours, insanity)


# --- the INT roll follows its final result ------------------------------------------------------


def int_record(conn: sqlite3.Connection, roll) -> Optional[Tuple[int, int, int, int, bool]]:
    """(INT_ROLL line, campaign, investigator, loss event, success as read) of the loss's INT roll this roll stands for
    (itself, or the roll it pushes); None: not such a roll. success is True also once Luck or a push made it one."""
    if roll is None or getattr(roll, "campaign_id", None) is None:
        return None
    rid = chain(conn, roll.id)[0]
    r = conn.execute("SELECT event_id, campaign_id, investigator_id, ref_id, new_value FROM campaign_events WHERE kind=? "
                     "AND new_value LIKE ? ORDER BY event_id LIMIT 1", (INT_ROLL, f"#{int(rid)} %")).fetchone()
    if r is None:
        return None
    after = conn.execute("SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=?", (INT_LUCK, int(r[0]))).fetchone()
    return int(r[0]), int(r[1]), int(r[2]), int(r[3]), str(r[4]).endswith("success") or after is not None


def int_later(conn: sqlite3.Connection, roll) -> Optional[str]:
    """Why Luck or a push can no longer change an INT roll of a loss (a message code; None: nothing
    here stops it), as for the other rolls the bot judges: once its loss was reverted or reduced below 5, or a later
    change to that investigator's Sanity or insanity stands (sanity_moved), its result stands. A
    success too (its temporary insanity may have been taken back with the loss)."""
    rec = int_record(conn, roll)
    if rec is None:
        return None
    ev, cid, iid, loss, _ = rec
    if _reverted(conn, loss) or shock_loss(conn, loss) < INT_LOSS:
        return "b16s_int_later"
    return "b16s_int_later" if sanity_moved(conn, cid, iid, ev, loss) else None


def int_resettle(conn: sqlite3.Connection, roll, actor_id: object, lang: str) -> Optional[Tuple[int, IntResult]]:
    """Luck or a push made the loss's failed INT roll a success: temporarily insane for 1D10 hours, as
    a success at once would have been, once (INT_LUCK). Inside the caller's transaction. Returns (the loss event, the
    reading); None: nothing to settle."""
    if roll is None or not outcome(roll).regular_passed:
        return None
    rec = int_record(conn, roll)
    if rec is None or rec[4] or int_later(conn, roll) is not None:
        return None
    ev, cid, iid, loss, _ = rec
    svc = CampaignService(conn)
    svc._log(cid, actor_id, INT_LUCK, iid, "int", None, f"#{int(roll.id)} success", ref_id=ev)
    hours = dice.roll_dice(1, 10)[0]
    insanity = _set(svc, actor_id, cid, iid, TEMPORARY, render("s2_cond_temporary", _label_lang(lang), hours=hours),
                    loss, False)
    return loss, IntResult(True, int(roll.id), hours, insanity)


def int_reading(conn: sqlite3.Connection, roll) -> Optional[Tuple[int, IntResult]]:
    """(the loss event, the reading) of the loss's INT roll this roll was read as, rebuilt from what
    was written (for the post of a typed INT check); None: not such a roll."""
    rec = int_record(conn, roll)
    if rec is None:
        return None
    ev, cid, iid, loss, success = rec
    if not success:
        return loss, IntResult(False, int(roll.id), None, None)
    r = conn.execute("SELECT event_id, field, old_value, new_value FROM campaign_events WHERE campaign_id=? AND kind=? "
                     "AND investigator_id=? AND field=? AND ref_id=? AND event_id>? ORDER BY event_id LIMIT 1",
                     (cid, INSANITY, iid, TEMPORARY, loss, ev)).fetchone()
    if r is None:
        return loss, IntResult(True, int(roll.id), None, None)
    m = _re.search(r"[0-9]+", str(r[3] or ""))
    return loss, IntResult(True, int(roll.id), int(m.group(0)) if m else None,
                           Insanity(TEMPORARY, str(r[3]), int(r[0]), held=r[2] is None))


def typed_as_int(typed: Optional[str]) -> bool:
    """The check was typed as INT itself (`INT`, `intelligence`, `智力`), not as a named roll on it
    (Idea, Keeper Rulebook pp. 90, 199-200) or anything else."""
    text = str(typed or "").strip()
    return bool(text) and named_roll_for(text) == "" and text.lower() in ("int", "intelligence", "智力")


def judge_typed_int(conn: sqlite3.Connection, roll, lang: str, typed: Optional[str] = None) -> Optional["News"]:
    """An ordinary INT check (`/check INT`) by a participant whose loss's INT roll is due (int_due) is
    that roll, read once as Roll INT reads it (int_result). Returns the loss's News when it was read.
    Only a check typed as INT itself (typed_as_int: never Idea), never a combined roll; the caller leaves out a party
    prompt's roll (never read: its post says so)."""
    if (getattr(roll, "subject_kind", None) != "characteristic" or (getattr(roll, "subject_key", None) or "").upper()
            != "INT" or getattr(roll, "luck_scope", None) != "campaign" or roll.campaign_id is None
            or roll.investigator_id is None or not typed_as_int(typed)
            or getattr(roll, "combined", None) is not None or int_record(conn, roll) is not None):
        return None
    loss = int_due(conn, roll.campaign_id, roll.investigator_id)
    if loss is None:
        return None
    news = assess(conn, roll.user_id, roll.campaign_id, roll.investigator_id, loss, lang)
    if news is None or not news.int_roll or news.int_rolled:
        return None
    try:
        int_result(conn, roll.user_id, news, roll.id, outcome(roll).regular_passed, lang)
    except CharacterError:
        return None
    return news
