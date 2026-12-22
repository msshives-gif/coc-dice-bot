"""Local diagnostic snapshots. The optional issue link has a separate, narrow input list."""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from itertools import zip_longest
from math import ceil
from pathlib import Path
from urllib.parse import urlencode, urlsplit, urlunsplit

from cocbot import event_kinds as ek
from cocbot import report_context
from cocbot.campaigns import carried, questions, sanity_day, sanity_int, standing
from cocbot.campaigns.checks import _scope
from cocbot.campaigns.rules import STANDALONE_PROFILE
from cocbot.campaigns.membership import KEEPER_ROLES
from cocbot.campaigns.records import RESOURCES, resource_value
from cocbot.campaigns.service import CampaignService
from engine.errors import CharacterError
from engine.config import settings
from engine.text.i18n import render
from engine.text.preferences import get_language, language_from_locale
from cocbot.pulp import con_checks
from cocbot.rolls import improvement, opposed, push
from cocbot.rolls.outcome import outcome
from cocbot.rolls.service import RollService
from cocbot.ui.keeper_text import rules_summary

TEXT_LIMIT = 1000
CONTEXT_BYTES = 20 * 1024


def bot_version(root: Path) -> str:
    """Resolve HEAD in a checkout, including a linked worktree, without invoking git."""
    git = root / ".git"
    try:
        if git.is_file():
            git = root / git.read_text().strip().removeprefix("gitdir: ")
        head = (git / "HEAD").read_text().strip()
        if head.startswith("ref: refs/"):
            ref = head[5:]
            if (git / "commondir").is_file():
                git = git / (git / "commondir").read_text().strip()
            if (git / ref).is_file():
                head = (git / ref).read_text().strip()
            else:
                with (git / "packed-refs").open(encoding="utf-8") as refs:
                    head = next((line.split()[0] for line in refs if line.rstrip().endswith(" " + ref)), "")
        if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", head):
            return head
    except (OSError, ValueError):
        pass
    return "unknown"


def _rolls(conn, channel):
    for roll in RollService(conn)._recent(channel, 10, by_channel=True):
        result = outcome(roll)
        item = dict(roll_id=roll.id, user_id=roll.user_id, investigator_id=roll.investigator_id,
                    subject=roll.subject_label, target=roll.target, difficulty=roll.difficulty,
                    dice=roll.dice, bonus_penalty=roll.bonus_penalty, effective=roll.effective,
                    verdict="waiting" if result.waiting else result.level.name,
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


def _questions(conn, channel, viewer=None):
    # Console waiting filters by Keeper audience. Here we need every open audience in just this channel.
    rows = conn.execute(
        "SELECT q.*, i.name, max(0, strftime('%s','now') - CAST(utc_epoch(asked_at) AS INTEGER)) AS age_seconds "
        "FROM questions q LEFT JOIN investigators i ON i.investigator_id=q.investigator_id "
        "WHERE q.channel_id=? AND q.status='open' ORDER BY utc_epoch(asked_at) DESC, question_id DESC LIMIT ?",
        (channel, 30 if viewer is None else -1))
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
        yield "questions", dict(item, created_at=row["asked_at"], live=_live(conn, row))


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
    def count(source, key):
        return conn.execute("SELECT count(*) FROM " + source, (key,)).fetchone()[0]

    left = data["omitted"] = dict(
        rolls=count("rolls WHERE channel_id=?", channel),
        history=count("campaign_events WHERE campaign_id=?", campaign.id) if campaign else 0,
        questions=count("questions WHERE status='open' AND channel_id=?", channel),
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
    for pair in zip_longest(_questions(conn, channel), _announcements(conn, channel)):
        for entry in pair:
            if entry:
                add(*entry)
    if any(left.values()):
        data["omitted"] = {key: n for key, n in left.items() if n}
    else:
        del data["omitted"]
    return encode(data)


def place(guild_id, campaign_id):
    return "rep_dm" if guild_id is None else "rep_campaign" if campaign_id else "rep_channel"


def issue_link(url):
    """Return the form URL and a startup diagnostic that never logs credentials or query values."""
    if not url:
        return None, render("rep_link_off")
    if not url.isprintable() or any(c in url for c in '()<> "\\`{}|^'):
        return None, render("rep_link_invalid")
    try:
        base = urlsplit(url)
        if base.scheme != "https":
            return None, render("rep_link_https")
        if base.username is not None or base.password is not None:
            return None, render("rep_link_auth")
        if not base.hostname or base.port == 0:
            return None, render("rep_link_invalid")
    except ValueError:
        return None, render("rep_link_invalid")
    return base, render("rep_link_on", host=base.hostname)


def _with_link(reply, url, text, version, ruleset, lang, kind, filename=None, keeper=False):
    # Never pass a report row or a Discord interaction to the link builder.
    base, _ = issue_link(url)
    if not base:
        return reply
    language = "zh" if lang == "zh" else "en"  # one form and one copy of the text in bilingual mode

    def message(length):
        excerpt = text[:length] + ("…" if length < len(text) else "")
        title = " ".join(excerpt.split()[:10])[:80]
        body = render("rep_body", language, text=excerpt, version=version, ruleset=ruleset,
                      language=lang, place=render(kind, language))
        if filename:
            body += "\n" + render("rep_attach", language, filename=filename)
        query = urlencode(dict(title=title, body=body))
        if base.query:
            query = base.query + "&" + query
        link = urlunsplit((base.scheme, base.netloc, base.path, query, ""))
        result = reply + "\n" + render("rep_link", language, url=link)
        if filename:
            result += "\n" + render("rep_read_file", lang, filename=filename)
            if keeper:
                result += "\n" + render("rep_keeper_warning", lang)
        return result

    full = message(len(text))
    if len(full) <= 2000:
        return full
    low, high, best = 0, len(text) - 1, reply
    while low <= high:
        mid = (low + high) // 2
        candidate = message(mid)
        if len(candidate) <= 2000:
            best, low = candidate, mid + 1
        else:
            high = mid - 1
    return best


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


@dataclass(frozen=True)
class Reply:
    text: str
    filename: str | None = None
    body: str | None = None
    fallback: str | None = None


def report(conn, user, guild, channel, locale, text, roll=None):
    """This command owns its connection. Even the preference read can meet an exclusive lock."""
    conn.execute("PRAGMA busy_timeout=1000")  # the answer must reach Discord within its 3 seconds
    lang = language_from_locale(locale)
    try:
        lang = get_language(conn, user, locale)
        return _save(conn, user, guild, channel, lang, text, roll)
    except sqlite3.OperationalError as error:
        if (getattr(error, "sqlite_errorcode", 0) & 0xff) not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise
        return Reply(render("rep_busy", lang) + "\n" + text[:TEXT_LIMIT])


def _save(conn, user, guild, channel, lang, text, roll):
    if not text.strip():
        return Reply(render("rep_empty", lang))
    if len(text) > TEXT_LIMIT:
        return Reply(render("rep_long", lang, limit=TEXT_LIMIT))
    channel = str(channel) if channel is not None else None
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        recent = conn.execute(
            "SELECT round(20 - (utc_epoch(strftime('%Y-%m-%dT%H:%M:%fZ','now')) - utc_epoch(created_at)), 3) FROM bug_reports "
            "WHERE reporter_id=? AND utc_epoch(created_at) > utc_epoch(strftime('%Y-%m-%dT%H:%M:%fZ','now','-20 seconds')) "
            "ORDER BY utc_epoch(created_at) DESC LIMIT 1", (str(user),)).fetchone()
        if recent:
            return Reply(render("rep_slow", lang, seconds=ceil(recent[0])) + "\n" + text)
        campaign, _, inv, _, rules = _scope(conn, user, guild, channel)
        campaign_id = campaign.id if campaign else None
        roll_id = _named_roll(conn, user, channel, campaign_id, roll)
        ruleset = rules.ruleset if rules else inv.ruleset if inv else STANDALONE_PROFILE.ruleset
        version = bot_version(settings.ROOT)
        context = _context(conn, channel, campaign, inv, rules, lang)
        number = conn.execute(
            "INSERT INTO bug_reports(reporter_id,guild_id,channel_id,campaign_id,investigator_id,sheet_rev,"
            "roll_id,text,version,ruleset,language,context_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (str(user), guild, channel, campaign_id, inv.id if inv else None, inv.rev if inv else None,
             roll_id, text, version, ruleset, lang, context)).lastrowid
    # SQLITE_FULL on an optional insert can roll back its entire transaction.
    kind = place(guild, campaign_id)
    try:
        conn.execute("PRAGMA busy_timeout=300")  # the file is optional: do not spend the reply's time waiting for it
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT report_id, created_at, reporter_id, investigator_id, version, ruleset, roll_id, "
                               "language FROM bug_reports WHERE report_id=?", (number,)).fetchone()
            campaign, _, inv, _, rules = _scope(conn, user, guild, channel)
            if (campaign.id if campaign else None, inv.id if inv else None) != (campaign_id, row["investigator_id"]):
                raise ValueError("Report scope changed between transactions")
            view = report_context.collect(conn, channel, campaign, inv, rules, str(user),
                                          (q for _, q in _questions(conn, channel, str(user))),
                                          _announcements(conn, channel, str(user)))
            body = report_context.share_text(dict(row, place=kind), **view)
            conn.execute("INSERT INTO bug_report_shares(report_id, body) VALUES (?,?)", (number, body))
    except Exception:
        # Never substitute the operator snapshot, even on older databases.
        body = None
    reply = render("rep_saved", lang, id=number) + "\n" + render("rep_reader", lang)
    if roll is not None and roll_id is None:
        reply += "\n" + render("rep_unrecognised", lang)
    try:
        args = (reply, settings.ISSUES_URL, text, version, ruleset, lang, kind)
        if body:
            filename = f"report-{number}.txt"
            message = _with_link(*args, filename, keeper=view["role"] in KEEPER_ROLES)
            if message != reply:
                return Reply(message, filename, body, _with_link(*args))
        return Reply(_with_link(*args))
    except Exception:
        # The report has already committed. A broken optional form cannot undo that.
        return Reply(reply)
