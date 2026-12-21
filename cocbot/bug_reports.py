"""Local diagnostic snapshots. The optional issue link has a separate, narrow input list."""
from __future__ import annotations

import heapq
import json
import re
from pathlib import Path
from urllib.parse import urlencode, urlsplit, urlunsplit

from cocbot.campaigns import carried
from cocbot.campaigns.checks import _scope
from cocbot.campaigns.rules import STANDALONE_PROFILE
from cocbot.campaigns.service import RESOURCES, CampaignService, resource_value
from cocbot.characters.service import NotFound
from cocbot.config import settings
from cocbot.i18n import render
from cocbot.preferences import get_language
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
    except (OSError, UnicodeError):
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
            if event.kind != "fx18z_story":
                item.update(old=event.old_value, new=event.new_value)
            yield "history", item


def _questions(conn, channel):
    # Console waiting filters by Keeper audience. Here we need every open audience in just this channel.
    rows = conn.execute(
        "SELECT question_id, kind, audience, investigator_id, asked_at AS created_at, "
        "max(0, cast(strftime('%s','now') - strftime('%s',asked_at) AS INTEGER)) AS age_seconds "
        "FROM questions WHERE channel_id=? AND status='open' ORDER BY asked_at DESC, question_id DESC", (channel,))
    for row in rows:
        yield "questions", dict(row)


def _announcements(conn, channel):
    # Failed public delivery either stays pending for retry or fell back to a private reply.
    rows = conn.execute(
        "SELECT id, interaction_id, actor_id, investigator_id, field, history_id, delivery, late, "
        "strftime('%Y-%m-%dT%H:%M:%fZ',created_at,'unixepoch') AS created_at "
        "FROM sheet_outbox WHERE channel_id=? AND delivery IN ('pending','private') "
        "ORDER BY sheet_outbox.created_at DESC, id DESC", (channel,))
    for row in rows:
        yield "announcer", dict(row)


def _context(conn, channel, campaign, inv, rules, lang):
    def encode(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

    data = dict(rolls=[], history=[], questions=[], announcer=[], investigator=None,
                rules=rules_summary(rules, lang) if rules else None)
    if inv:
        _, marks = carried.in_force(conn, inv.id)
        data["investigator"] = {key: resource_value(inv, key) for key in RESOURCES}
        data["investigator"]["conditions"] = [mark.name(lang) for mark in marks]

    # All four streams are newest first in UTC. Stop at the first entry that would not fit,
    # without materialising a long backlog or slicing JSON or a multibyte character.
    remaining = CONTEXT_BYTES - len(encode(data).encode())
    for group, row in heapq.merge(_rolls(conn, channel), _history(conn, campaign),
                                  _questions(conn, channel), _announcements(conn, channel),
                                  key=lambda pair: pair[1]["created_at"], reverse=True):
        remaining -= len(encode(row).encode()) + bool(data[group])
        if remaining < 0:
            break
        data[group].append(row)
    return encode(data)


def place(guild_id, campaign_id):
    return "rep_dm" if guild_id is None else "rep_campaign" if campaign_id else "rep_channel"


def _with_link(reply, url, text, version, ruleset, lang, kind):
    # Never pass a report row or a Discord interaction to the link builder. Rebuild the
    # query from scratch, including when a configured form already had query parameters.
    if not url or any(c in url for c in "()<> \n\r\t"):
        return reply
    try:
        base = urlsplit(url)
    except ValueError:
        return reply
    if base.scheme != "https" or not base.hostname or base.username is not None:
        return reply
    language = "zh" if lang == "zh" else "en"  # one form and one copy of the text in bilingual mode

    def message(length):
        excerpt = text[:length] + ("…" if length < len(text) else "")
        title = " ".join(excerpt.split()[:10])[:80]
        body = render("rep_body", language, text=excerpt, version=version, ruleset=ruleset,
                      language=lang, place=render(kind, language))
        link = urlunsplit((base.scheme, base.netloc, base.path, urlencode(dict(title=title, body=body)), ""))
        return reply + "\n" + render("rep_link", language, url=link)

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


def report(conn, user, guild, channel, locale, text, roll=None):
    """Save one consistent snapshot. Only the acknowledgement leaves this function."""
    lang = get_language(conn, user, locale)
    if not text.strip():
        return render("rep_empty", lang)
    if len(text) > TEXT_LIMIT:
        return render("rep_long", lang, limit=TEXT_LIMIT)
    channel = str(channel) if channel is not None else None
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM bug_reports WHERE reporter_id=? AND "
                        "created_at>strftime('%Y-%m-%dT%H:%M:%fZ','now','-20 seconds') LIMIT 1",
                        (str(user),)).fetchone():
            return render("rep_slow", lang)
        roll_id = None
        if roll is not None and channel is not None:
            try:
                named = RollService(conn).get(user, roll)
                if named.channel_id == channel:
                    roll_id = named.id
            except NotFound:
                pass
        campaign, _, inv, _, rules = _scope(conn, user, guild, channel)
        campaign_id = campaign.id if campaign else None
        ruleset = rules.ruleset if rules else inv.ruleset if inv else STANDALONE_PROFILE.ruleset
        version = bot_version(settings.ROOT)
        context = _context(conn, channel, campaign, inv, rules, lang)
        number = conn.execute(
            "INSERT INTO bug_reports(reporter_id,guild_id,channel_id,campaign_id,investigator_id,sheet_rev,"
            "roll_id,text,version,ruleset,language,context_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (str(user), guild, channel, campaign_id, inv.id if inv else None, inv.rev if inv else None,
             roll_id, text, version, ruleset, lang, context)).lastrowid
    reply = render("rep_saved", lang, id=number) + "\n" + render("rep_reader", lang)
    if roll is not None and roll_id is None:
        reply += "\n" + render("rep_unrecognised", lang)
    return _with_link(reply, settings.ISSUES_URL, text, version, ruleset, lang, place(guild, campaign_id))
