"""Call of Cthulhu's side of /report (engine/discord/report.py): the stored report, the operator's snapshot and
the reporter's shareable file."""
from __future__ import annotations

import json
import time
from itertools import zip_longest

from cocbot import event_kinds as ek
from cocbot import report_context
from cocbot.campaigns import carried, questions, sanity_day, sanity_int, standing
from cocbot.campaigns.checks import _scope
from cocbot.campaigns.rules import STANDALONE_PROFILE
from cocbot.campaigns.membership import KEEPER_ROLES
from cocbot.campaigns.records import RESOURCES, resource_value
from cocbot.campaigns.service import CampaignService
from engine.errors import CharacterError
from engine.table.contracts import Filed, Share, Ticket
from engine.table.reports import REPORTABLE_QUESTION, last, place
from engine.text.i18n import render
from cocbot.pulp import con_checks, psychic, runs
from cocbot.rolls import improvement, opposed, push
from cocbot.rolls.service import RollService
from cocbot.ui.keeper_text import rules_summary

CONTEXT_BYTES = 20 * 1024


def _rolls(conn, channel):
    for roll in RollService(conn)._recent(channel, 10, by_channel=True):
        item = dict(roll_id=roll.id, user_id=roll.user_id, investigator_id=roll.investigator_id,
                    subject=roll.subject_label, target=roll.target, difficulty=roll.difficulty,
                    dice=roll.dice, bonus_penalty=roll.bonus_penalty, effective=roll.effective,
                    verdict=report_context.verdict(conn, roll),
                    attempt=roll.attempt, created_at=roll.created_at)
        if roll.combined:
            item["also"] = dict(subject=roll.combined.label, target=roll.combined.target, mode=roll.combined.mode)
        yield "rolls", item


def _history(conn, campaign):
    if campaign:
        for event in CampaignService(conn)._history(campaign.id):
            item = dict(event_id=event.id, kind=event.kind, investigator_id=event.investigator_id,
                        field=event.field, created_at=event.created_at, reverted=event.reverted_by_event_id is not None)
            # Reasons and backstory edits are free prose. Keep the field that changed.
            if event.kind != ek.SHEET_STORY:
                item.update(old=event.old_value, new=event.new_value)
            yield "history", item


def _live(conn, q):
    """Only use read-side checks. Never recover a view or try answering a question."""
    try:
        questions.check_subject(conn, q)
        kind = q["kind"]
        if kind == "run.end" and q["roll_id"]:
            run = runs.of_roll(conn, q["roll_id"])
            return run is not None and (run.active or run.end == runs.WAIT)
        if kind == "run.verdict" and q["roll_id"]:
            return runs.ruling_open(conn, RollService(conn)._get(q["roll_id"]))
        if kind in ("psychic", "psychic.pay", "psychic.amount", "psychic.hit") and q["roll_id"]:
            # Report what the roll still offers. A retry can refer to the later CON roll.
            roll = RollService(conn)._get(q["roll_id"])
            if kind == "psychic.hit":
                return False if not roll or psychic._expired(conn, roll) else None
            return psychic.offer(conn, roll) is not None
        if kind.startswith("con."):
            standing.require(conn, q["campaign_id"], q["investigator_id"])
        if kind == "con.wound" and q["event_id"] and q["campaign_id"] and q["investigator_id"]:
            if standing.pulp_changed(conn, q["campaign_id"]):
                return None  # The original button can survive a ruleset switch.
            return con_checks.con_roll_due(conn, q["campaign_id"], q["investigator_id"]) == q["event_id"]
        if kind == "int" and q["event_id"]:
            news = sanity_day.News(**json.loads(q["snapshot"])["data"])
            sanity_int.check_int(conn, q["user_id"], news)
            return True
        if kind in ("luck", "push", "tick", "tie", "personal.heal") and q["roll_id"]:
            question = questions.get(conn, q["question_id"])
            questions.check(conn, question)
            rolls = RollService(conn)
            if kind == "tie":
                result = opposed.answered(rolls, q["roll_id"])
                offer = opposed.tie_luck(rolls, result) if result else None
                return bool(offer and offer.roll.user_id == q["user_id"]
                            and offer.roll.id == question["snapshot"]["data"]["side"])
            roll = rolls.get(q["user_id"], q["roll_id"])
            standing.require_roll(conn, roll)
            if kind == "push":
                return push.can_push(rolls, roll)
            if kind == "tick":
                return improvement.offer(conn, roll)
            if kind == "luck":
                shown = dict(question["snapshot"]["data"]["options"])
                return any(o.difficulty in shown for o in rolls.luck_status(q["user_id"], roll.id).options)
        # A reminder in the Keeper console alone doesn't establish that a control will work.
        return None
    except CharacterError:
        return False
    except (KeyError, TypeError, ValueError, AttributeError):
        # Older snapshots may lack inputs the current reader needs.
        return None


def _questions(conn, channel, viewer=None, *, now=None):
    # Console waiting filters by Keeper audience. Here we need every open audience in just this channel.
    rows = conn.execute(
        "SELECT q.*, i.name, max(0, strftime('%s','now') - CAST(utc_epoch(asked_at) AS INTEGER)) AS age_seconds "
        "FROM questions q LEFT JOIN characters i ON i.character_id=q.investigator_id "
        f"WHERE q.channel_id=? AND {REPORTABLE_QUESTION} ORDER BY utc_epoch(asked_at) DESC, question_id DESC LIMIT ?",
        (channel, int(time.time()) if now is None else now, 30 if viewer is None else -1))
    for row in rows:
        users = ()
        if viewer is not None:
            try:
                q = dict(row, snapshot=json.loads(row["snapshot"])) if row["audience"] == "rollers" else row
                if row["audience"] == "rollers":
                    users = q["snapshot"]["data"]["users"]
                    if not isinstance(users, list) or not all(isinstance(u, str) for u in users):
                        continue
                if not questions.allowed(conn, q, viewer, channel):
                    continue
            except (ValueError, TypeError, KeyError):
                continue
        item = {key: row[key] for key in ("question_id", "kind", "audience", "investigator_id", "roll_id",
                                         "event_id", "damage_id", "user_id", "age_seconds")}
        if users:
            item["users"] = users
        live = _live(conn, row)
        if viewer is not None and live is False and row["kind"] in (
                "run.end", "run.verdict", "psychic", "psychic.pay", "psychic.amount", "psychic.hit",
                "luck", "push", "tick", "tie"):
            continue
        yield "questions", dict(item, created_at=row["asked_at"], live=live)


def _announcements(conn, channel, viewer=None):
    # Failed public delivery either stays pending for retry or fell back to a private reply.
    rows = conn.execute(
        "SELECT id, interaction_id, actor_id, investigator_id, field, history_id, delivery, late, "
        "strftime('%Y-%m-%dT%H:%M:%fZ',created_at,'unixepoch') AS created_at "
        "FROM sheet_outbox WHERE channel_id=? AND delivery IN ('pending','private') "
        "AND (? IS NULL OR actor_id=?) ORDER BY sheet_outbox.created_at DESC, id DESC LIMIT ?",
        (channel, viewer, viewer, 20 if viewer is None else report_context.READER_LIMIT))
    for row in rows:
        yield "announcer", dict(row)


def _context(conn, channel, campaign, inv, rules, lang):
    def encode(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

    data = dict(rolls=[], history=[], questions=[], announcer=[], investigator=None,
                rules=rules_summary(rules, lang) if rules else None)
    marks = []
    if inv:
        _, marks = carried.in_force(conn, inv.id)
        data["investigator"] = {key: resource_value(inv, key) for key in RESOURCES}
        data["investigator"]["conditions"] = []

    # Reserve space for the largest possible omission counts. Count via indexes without
    # decoding a backlog of rolls, snapshots or History entries under the write lock.
    def count(source, *args):
        return conn.execute("SELECT count(*) FROM " + source, args).fetchone()[0]

    now = int(time.time())
    left = data["omitted"] = dict(
        rolls=count("rolls WHERE channel_id=?", channel),
        history=count("campaign_events WHERE campaign_id=?", campaign.id) if campaign else 0,
        questions=count(f"questions q WHERE q.channel_id=? AND {REPORTABLE_QUESTION}", channel, now),
        announcer=count("sheet_outbox WHERE delivery IN ('pending','private') AND channel_id=?", channel),
        conditions=len(marks))
    remaining = CONTEXT_BYTES - len(encode(data).encode())

    def add(group, row):
        nonlocal remaining
        target = data["investigator"]["conditions"] if group == "conditions" else data[group]
        cost = len(encode(row).encode()) + bool(target)
        if cost <= remaining:
            target.append(row)
            remaining -= cost
            left[group] -= 1

    for stream in (_rolls(conn, channel), _history(conn, campaign)):
        for entry in stream:
            add(*entry)
    for mark in marks[:30]:
        add("conditions", mark.name(lang))
    for pair in zip_longest(_questions(conn, channel, now=now), _announcements(conn, channel)):
        for entry in pair:
            if entry:
                add(*entry)
    if any(left.values()):
        data["omitted"] = {key: n for key, n in left.items() if n}
    else:
        del data["omitted"]
    return encode(data)


def _named_roll(conn, user, channel, campaign_id, number):
    if channel is None or number is None or number <= 0:
        return None
    try:
        named = RollService(conn)._get(number)
    except OverflowError:
        return None
    if not named or named.channel_id != channel:
        return None
    if named.user_id == str(user):
        return named.id
    # Same active role reader as /rolls. A channel can have changed campaigns since the roll.
    if campaign_id is not None and named.campaign_id == campaign_id and standing.may_roll_damage(conn, named, user):
        return named.id
    return None


def save(conn, ticket: Ticket) -> Filed:
    """The private report and the operator's snapshot, in the engine's transaction."""
    user, guild, channel, lang = ticket.user, ticket.guild, ticket.channel, ticket.language
    campaign, _, inv, _, rules = _scope(conn, user, guild, channel)
    campaign_id = campaign.id if campaign else None
    roll_id = _named_roll(conn, user, channel, campaign_id, ticket.number)
    ruleset = rules.ruleset if rules else inv.ruleset if inv else STANDALONE_PROFILE.ruleset
    context = _context(conn, channel, campaign, inv, rules, lang)
    number = conn.execute(
        "INSERT INTO bug_reports(reporter_id,guild_id,channel_id,campaign_id,investigator_id,sheet_rev,"
        "roll_id,text,version,ruleset,language,context_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (user, guild, channel, campaign_id, inv.id if inv else None, inv.rev if inv else None,
         roll_id, ticket.text, ticket.version, ruleset, lang, context)).lastrowid
    notes = (render("rep_unrecognised", lang),) if ticket.number is not None and roll_id is None else ()
    return Filed(number, ruleset, place(guild, campaign_id), notes)


def snapshot(conn, ticket: Ticket, filed: Filed) -> Share:
    """The reporter's shareable file, read afresh and kept with the report. A changed scope keeps no file."""
    user, guild, channel = ticket.user, ticket.guild, ticket.channel
    row = conn.execute("SELECT report_id, created_at, reporter_id, campaign_id, investigator_id, version, ruleset, "
                       "roll_id, language FROM bug_reports WHERE report_id=?", (filed.number,)).fetchone()
    campaign, _, inv, _, rules = _scope(conn, user, guild, channel)
    if (campaign.id if campaign else None, inv.id if inv else None) != (row["campaign_id"], row["investigator_id"]):
        raise ValueError("Report scope changed between transactions")
    view = report_context.collect(conn, channel, campaign, inv, rules, user,
                                  (q for _, q in _questions(conn, channel, user)),
                                  _announcements(conn, channel, user))
    shown = {key: row[key] for key in row.keys() if key != "campaign_id"}
    body = report_context.share_text(dict(shown, place=filed.place), **view)
    conn.execute("INSERT INTO bug_report_shares(report_id, body) VALUES (?,?)", (filed.number, body))
    return Share(body, gm=view["role"] in KEEPER_ROLES)
