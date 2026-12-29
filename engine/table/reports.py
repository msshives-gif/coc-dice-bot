"""Journal games' private report desk and separate, viewer-scoped text export."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass

from engine import launch
from engine.game import resolve
from engine.storage import campaigns, channel_links
from engine.table import audience, contracts, results, shown_ids
from engine.table.contracts import Filed, Share, Ticket
from engine.table.records import Viewer
from engine.text.i18n import render

CONTEXT_BYTES = 20 * 1024
FILE_BYTES = 12 * 1024
OUTBOX_CHARACTER = "investigator_id"  # stored column in engine schema 014
# A button can expire before the next interaction sweeps its open record.
REPORTABLE_QUESTION = """
    q.status='open' AND q.kind<>'sheet.give'
    AND CASE WHEN q.kind IN ('confirm','attack.action','attack.option') AND json_valid(q.snapshot)
             THEN coalesce(json_extract(q.snapshot,'$.until') >= ?, 1) ELSE 1 END
"""


def place(guild_id, campaign_id):
    return "rep_dm" if guild_id is None else "rep_campaign" if campaign_id else "rep_channel"


def last(conn, user):
    """Seconds since this person's latest saved ticket in this installation."""
    row = conn.execute("SELECT utc_epoch(strftime('%Y-%m-%dT%H:%M:%fZ','now')) - utc_epoch(created_at) FROM bug_reports "
                       "WHERE reporter_id=? ORDER BY utc_epoch(created_at) DESC LIMIT 1", (user,)).fetchone()
    return row[0] if row else None


@dataclass(frozen=True)
class _Scope:
    campaign: int | None
    role: str
    character: int | None
    revision: int | None
    variant: str

    @property
    def gm(self):
        return self.role in audience.gm_roles()


def _scope(tx, ticket):
    link = channel_links.linked_channel(tx, ticket.channel)
    campaign = link[0] if link else None
    role = audience.role(tx, campaign, ticket.user)
    if campaign:
        # Recheck ownership, even with a seat. Never substitute another sheet for a missing one.
        rows = tx.execute("""
            SELECT c.character_id,c.revision,c.variant FROM live_characters c JOIN campaign_cast p USING(character_id)
            WHERE p.campaign_id=? AND p.status='active' AND p.user_id=? AND c.owner=p.user_id
        """, (campaign, ticket.user)) if role else ()
    else:
        rows = tx.execute("SELECT character_id,revision,variant FROM live_characters WHERE owner=?", (ticket.user,))
    owned = [tuple(r) for r in rows if not contracts.made(r[2])]
    sheet = owned[0] if len(owned) == 1 else (None, None, launch.current().default_variant)
    return _Scope(campaign, role or ("outsider" if campaign else "personal"), *sheet)


def _resources(tx, ticket, scope):
    hook = launch.current().reports.resources
    if not hook or not scope.character:
        return {}
    try:
        values = resolve(hook)(tx, scope.character, Viewer(ticket.user, scope.character))
        return {key: n for key, n in values.items() if type(n) is int and abs(n) < 10**10}
    except Exception as exc:
        launch.raise_if_fatal(exc)
        return {"unreadable": True}


def _visible(tx, ticket, scope, number):
    if not number or not results.readable(tx, number, ticket.user, "private"):
        return False
    row = tx.execute("SELECT channel,local_channel,visibility,campaign_id FROM tests WHERE test_id=?",
                     (number,)).fetchone()
    if row[1] or not ticket.channel or row[0] != ticket.channel:
        return False
    # Don't carry a GM's unrevealed reading into a different campaign's report after relinking.
    return row[2] != "concealed" or (scope.gm and row[3] == scope.campaign) or bool(results.reveal_address(tx, number))


def _recent(tx, ticket, scope):
    """Filter before limiting. Count only eligible rows, without decoding the backlog."""
    rows = tx.execute(f"""
        SELECT test_id, count(*) OVER () FROM tests
        WHERE iif(local_channel,NULL,channel)=? AND (
            {results.PUBLIC_TEST} OR (visibility='private' AND roller=?)
            OR (visibility='concealed' AND campaign_id=?))
        ORDER BY test_id DESC LIMIT 10
    """, (ticket.channel, ticket.user, scope.campaign if scope.gm else None))
    for number, total in rows:
        if _visible(tx, ticket, scope, number):
            yield number, total


def _reading(tx, number, viewer):
    """A readable test may include unreleased draws. Only the game's projection is exportable."""
    row = dict(test_id=number)
    try:
        test = results.recorded_test(tx, number)
        row.update(roller=test.roller, character_id=test.character, visibility=test.visibility,
                   created_at=test.created_at, version=test.version)
        hook = launch.current().reports.reading
        if hook:
            result = contracts.read_result(tx, test, int(time.time()), (None, None))
            view = resolve(hook)(tx, test, result, viewer)
            if view is not None:
                row["dice"] = [dict(sides=d.sides, faces=d.faces) for d in view.dice]
                if view.symbols:
                    row["symbols"] = view.symbols
                row["verdict"] = view.verdict
    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
        return dict(test_id=number, unreadable=True)
    return row


def _history(tx, scope):
    if scope.gm:
        yield from tx.execute("""
            SELECT event_id,kind,character_id,actor,quiet,reverts,created_at,count(*) OVER () AS total
            FROM events WHERE campaign_id=? ORDER BY event_id DESC LIMIT 15
        """, (scope.campaign,))


def _questions(tx, ticket, *, own=False):
    return tx.execute(f"""
        SELECT question_id,kind,audience,user_id,campaign_id,character_id,test_id,object_id,event_id,
               condition_id,episode_id,asked_at,count(*) OVER () AS total
        FROM question_records q WHERE channel_id=? AND {REPORTABLE_QUESTION}
        AND (? IS NULL OR (user_id=? AND audience IN ('actor','actor_or_gm')))
        ORDER BY asked_at DESC,question_id DESC LIMIT 30
    """, (ticket.channel, int(time.time()), ticket.user if own else None, ticket.user))


def _posts(tx, ticket, *, own=False):
    return tx.execute(f"""
        SELECT id,actor_id,{OUTBOX_CHARACTER} AS character_id,history_id,delivery,late,created_at,
               count(*) OVER () AS total FROM sheet_outbox
        WHERE channel_id=? AND delivery IN ('pending','private') AND (? IS NULL OR actor_id=?)
        ORDER BY created_at DESC,id DESC LIMIT 20
    """, (ticket.channel, ticket.user if own else None, ticket.user))


def _context(tx, ticket, scope):
    settings = campaigns.latest_settings(tx, scope.campaign) if scope.campaign else None
    data = dict(campaign_id=scope.campaign, settings_version=settings[0] if settings else None,
                role=scope.role, character_id=scope.character, sheet_rev=scope.revision,
                resources=_resources(tx, ticket, scope), omitted={})
    viewer = Viewer(ticket.user, scope.character)
    sections = {
        "rolls": (dict(_reading(tx, n, viewer), total=total) for n, total in _recent(tx, ticket, scope)),
        "history": _history(tx, scope),
        "questions": _questions(tx, ticket),
        "announcer": _posts(tx, ticket),
    }

    def encode(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

    for key in sections:
        data[key] = []
        data["omitted"][key] = 2**63 - 1  # reserve enough room for every count
    left = CONTEXT_BYTES - len(encode(data).encode())
    for key, rows in sections.items():
        total = 0
        for row in rows:
            item = dict(row)
            total = item.pop("total")
            cost = len(encode(item).encode()) + bool(data[key])
            if cost <= left:
                data[key].append(item)
                left -= cost
        data["omitted"][key] = total - len(data[key])
    data["omitted"] = {k: n for k, n in data["omitted"].items() if n}
    return encode(data)


def save(tx, ticket: Ticket) -> Filed:
    scope = _scope(tx, ticket)
    roll = ticket.number if _visible(tx, ticket, scope, ticket.number) else None
    context = _context(tx, ticket, scope)
    number = tx.execute("""
        INSERT INTO bug_reports(reporter_id,guild_id,channel_id,campaign_id,character_id,sheet_rev,
                                roll_id,text,version,variant,language,context_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
    """, (ticket.user, ticket.guild, ticket.channel, scope.campaign, scope.character, scope.revision,
          roll, ticket.text, ticket.version, scope.variant, ticket.language, context)).lastrowid
    notes = ()
    if ticket.number is not None and not roll:
        notes = (render(launch.current().reports.missing_roll, ticket.language),)
    return Filed(number, scope.variant, place(ticket.guild, scope.campaign), notes)


def _lines(tx, ticket, scope, named):
    people = {ticket.user: "you"}

    def person(uid):
        return people.setdefault(uid, f"person {len(people)}")

    values = _resources(tx, ticket, scope)
    if values.get("unreadable"):
        yield "Your sheet · unreadable"
    elif values:
        yield "Your sheet · " + " · ".join(f"{k} {v}" for k, v in values.items())
    viewer = Viewer(ticket.user, scope.character)
    for number, _ in _recent(tx, ticket, scope):
        reading = _reading(tx, number, viewer)
        if reading.get("unreadable"):
            yield f"#{shown_ids.shown(tx, number)} · unreadable"
            continue
        dice = " ".join(f"d{d['sides']} {','.join(map(str, d['faces']))}" for d in reading.get("dice", ()))
        symbols = " / ".join(reading.get("symbols", ()))
        outcome = reading.get("verdict")
        verdict = {True: "passed", False: "failed"}.get(outcome, outcome)
        mark = " · reported roll" if number == named else ""
        yield " · ".join(filter(None, (f"#{shown_ids.shown(tx, number)}", person(reading["roller"]),
                                       reading["visibility"], dice, symbols, verdict))) + mark
    for row in _questions(tx, ticket, own=True):
        if row["test_id"] is not None and not _visible(tx, ticket, scope, row["test_id"]):
            continue
        if row["campaign_id"] is None or (row["campaign_id"] == scope.campaign and scope.role != "outsider"):
            yield f"Your open question · {row['kind']}"
    for row in _posts(tx, ticket, own=True):
        yield f"Your post · {row['delivery']}"
    for row in _history(tx, scope):
        yield f"History · {person(row['actor'])} · {row['kind']}"


def snapshot(tx, ticket: Ticket, filed: Filed) -> Share | None:
    """Read again in the file transaction. The private JSON is never an export source."""
    scope = _scope(tx, ticket)
    row = tx.execute("SELECT campaign_id,character_id,roll_id FROM bug_reports WHERE report_id=? AND reporter_id=?",
                     (filed.number, ticket.user)).fetchone()
    if not row or (scope.campaign, scope.character) != tuple(row[:2]):
        return None
    lines = [render("rep_gm_warning")] if scope.gm else []
    lines.append(f"Report #{filed.number} · {ticket.version} · {filed.variant} · {ticket.language} · "
                 f"{render(filed.place)} · {scope.role}")
    left = FILE_BYTES - len(("\n".join(lines) + "\n").encode()) - 32
    skipped = 0
    for line in _lines(tx, ticket, scope, row["roll_id"]):
        cost = len(line.encode()) + 1
        if cost > left:
            skipped += 1
        else:
            lines.append(line)
            left -= cost
    if skipped:
        lines.append(f"Omitted for space · {skipped}")
    body = "\n".join(lines) + "\n"
    tx.execute("INSERT INTO bug_report_shares(report_id,body) VALUES (?,?)", (filed.number, body))
    return Share(body, gm=scope.gm)
