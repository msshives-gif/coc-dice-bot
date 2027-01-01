"""A check the Keeper rolls for a participant out of the player's sight (docs/CAMPAIGNS.md, "The Keeper's
concealed check").

A concealed check is an ordinary ``rolls`` row: the Keeper (or an assistant) is its roller (``user_id``), the
participant's investigator is its investigator, its visibility is ``private`` and its Luck scope ``none``. What marks it
concealed is its record in the campaign's history, a ``concealed_roll`` campaign event whose ``ref_id`` is the roll,
written in the transaction that stores the roll. The player's ``/rolls`` lists the player's own rolls only (by roller),
so it never lists one. "Post it" writes a ``concealed_post`` event once (decided under the write lock).
"""
from __future__ import annotations

from collections import Counter
import sqlite3
from typing import Callable, Optional

from engine.storage.one_tx import one_tx
from engine.table import results
from cocbot.campaigns import questions
from cocbot.event_kinds import CONCEALED_ROLL as CONCEALED, CONCEALED_POST as POSTED
from cocbot.rolls.outcome import outcome
from cocbot.campaigns.checks import CheckPlan
from cocbot.campaigns.membership import was_posted
from cocbot.campaigns.service import CampaignService
from cocbot.characters.check_target import resolve_check_target
from engine.errors import InvalidState, NotFound, ValidationError
from engine.text.i18n import Msg, encode_msgs
from engine.text.post_text import escape_markdown
from cocbot.rolls.service import Roll, RollService, check_typed_dice


def _result_line(roll, label):
    return Msg("ks_history", id=roll.shown, what=label[:60], target=roll.target,
               difficulty=Msg(f"diff_{roll.difficulty}"), natural=f"{roll.natural:02d}",
               level=Msg(f"lvl_{outcome(roll).level.name}"))


def hidden_results(conn, prompt, actor, channel, *, player=None, investigator=None):
    """One command interaction identifies every copy, even after the picker is gone."""
    rows = conn.execute(
        "SELECT question_id FROM questions WHERE kind='party.hidden' AND status='answered' "
        "AND json_extract(snapshot,'$.data.prompt')=? ORDER BY question_id", (str(prompt),))
    rolls = []
    for key, in rows:
        q = questions.get(conn, key)
        if player is not None and q["snapshot"]["data"]["player"] != player:
            if q["investigator_id"] == investigator:
                raise InvalidState(Msg("party_seat_changed"))
            continue
        if not questions.allowed(conn, q, actor, channel):
            raise InvalidState(Msg("screen_party"))
        if player is None:
            seat = conn.execute("SELECT user_id FROM campaign_cast WHERE campaign_id=? AND character_id=?",
                                (q["campaign_id"], q["investigator_id"])).fetchone()
            if seat and str(seat[0]) != q["snapshot"]["data"]["player"]:
                raise InvalidState(Msg("party_seat_changed"))
        roll = RollService(conn).get(actor, q["roll_id"], links=False)
        if str(channel) != roll.channel_id or roll.campaign_id != q["campaign_id"]:
            raise InvalidState(Msg("screen_party"))
        rolls.append(roll)
    if not rolls:
        return None
    codes = ", ".join(f"#{roll.shown}" for roll in rolls)
    counts = Counter(roll.investigator_name for roll in rolls)
    lines = []
    for roll in rolls:
        who = escape_markdown(roll.investigator_name or "?")
        if not roll.investigator_name or counts[roll.investigator_name] > 1:
            who = Msg("party_hidden_result", who=who, result=Msg("list_number", id=roll.investigator_id))
        lines.append(Msg("party_hidden_result", who=who, result=_result_line(roll, roll.subject_label)))
    return Msg("party_hidden_done", rolls=codes, results=lines)


def concealed_check(conn: sqlite3.Connection, actor_id: object, campaign_id: int, investigator_id: int, raw: str, *,
                    bonus_penalty: int = 0, difficulty: str = "regular", guild_id: Optional[object] = None,
                    channel_id: Optional[object] = None, dice_requested: bool = False,
                    title: Optional[Callable[[CheckPlan], CheckPlan]] = None, party_prompt=None, party_player=None) -> Roll:
    """Roll ``raw`` (a skill, a characteristic or a number) for an active participant of a campaign ``actor_id``
    keeps, with that investigator's values in the campaign and the campaign's rules. Stored and logged in one
    transaction; refusals (Keeper roles, active participant, the subject) write nothing. ``title``: the /check label
    step (a specialization named in the viewer's language)."""
    svc = CampaignService(conn)
    with one_tx(conn):
        entry = svc.entry(actor_id, campaign_id, investigator_id)       # Keeper roles; an active participant
        camp = svc.require_keeper(actor_id, campaign_id)
        version, rules = svc.channel_rules(camp.id)
        inv = entry.investigator
        if party_prompt is not None:
            player = str(entry.participant.user_id)
            if party_player is not None and str(party_player) != player:
                raise InvalidState(Msg("party_seat_changed"))
            prior = hidden_results(conn, party_prompt, actor_id, channel_id, player=player, investigator=inv.id)
            if prior:
                raise InvalidState(prior)
        target = resolve_check_target(conn, actor_id, guild_id, raw, investigator=inv, ruleset=rules.ruleset)
        check_typed_dice(target, dice_requested or bonus_penalty)  # the two options may cancel
        if target.investigator is None:                                 # a plain number is not their value
            raise ValidationError(Msg("ks_subject_needed", name=inv.name))
        plan = CheckPlan(target, rules, camp, version, None, hidden=True, concealed=True)
        from cocbot.rolls.rules import NO_DICE_SUBJECTS     # SAN and Luck at Regular only, as /check rolls them
        if getattr(target, "kind", None) == "characteristic" and str(getattr(target, "key", "")).upper() in NO_DICE_SUBJECTS:
            difficulty = "regular"
        if title is not None:
            plan = title(plan)
        from cocbot.pulp.roll_talent_service import RollTalentService       # /check's automatic talent die
        roll = RollTalentService(conn).roll_auto(plan, actor_id, guild_id=guild_id, channel_id=channel_id,
                                                 bonus_penalty=bonus_penalty, difficulty=difficulty)
        line = _result_line(roll, plan.target.label)
        svc.log_event(camp.id, actor_id, CONCEALED, inv.id, "roll", None, encode_msgs([line]), ref_id=roll.id)
        if party_prompt is not None:
            # The check, event and answered question commit together. An invalid
            # choice leaves no outstanding question or consumed opportunity.
            data = dict(prompt=str(party_prompt), player=player)
            key = questions.ask(conn, "party.hidden", dict(data=data), "opener_keeper",
                                user=actor_id, campaign=camp.id, investigator=inv.id, roll=roll.id, channel=channel_id)
            questions.finish(conn, key, "answered", actor_id, "roll")
    return roll


def concealed_campaign(conn: sqlite3.Connection, roll_id: int) -> Optional[int]:
    """The campaign a concealed check was rolled in; None when the roll is not one."""
    r = conn.execute("SELECT campaign_id FROM campaign_events WHERE kind=? AND ref_id=? ORDER BY event_id LIMIT 1",
                     (CONCEALED, int(roll_id))).fetchone()
    return None if r is None else int(r[0])


def post_concealed(conn: sqlite3.Connection, actor_id: object, roll_id: int, record: bool = True, *,
                   address: tuple[str, str] | None = None, parent: str | int | None = None) -> Roll:
    """"Post it": a Keeper or assistant of its campaign makes a concealed check public, once. Logs ``concealed_post``;
    a second press is refused (InvalidState) and writes nothing. ``record=False``: the same refusals, nothing written
    (asked before the post is sent; the post is recorded only once it went out)."""
    with one_tx(conn):
        campaign_id = concealed_campaign(conn, roll_id)
        if campaign_id is None:
            raise NotFound(Msg("roll_not_found"))
        svc = CampaignService(conn)
        svc.require_keeper(actor_id, campaign_id)
        if was_posted(conn, campaign_id, roll_id):
            raise InvalidState(Msg("ks_already_posted"))
        roll = RollService(conn)._get(roll_id)
        if not record:
            return roll  # type: ignore[return-value]
        svc.log_event(campaign_id, actor_id, POSTED, roll.investigator_id, "roll", None, f"#{roll.shown}", ref_id=roll.id)
        results.end_publication(conn, roll.id)
        if address:
            results.note_reveal(conn, roll.id, *address, parent=parent)
    return roll  # type: ignore[return-value]


__all__ = ["CONCEALED", "POSTED", "concealed_campaign", "concealed_check", "post_concealed", "was_posted"]
