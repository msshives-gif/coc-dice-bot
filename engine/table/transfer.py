"""One offer, two parties. Read the terms under the same lock that commits the handover."""
from __future__ import annotations

import hashlib
import json
import time
from collections import Counter
from uuid import uuid4
from dataclasses import dataclass

from engine.config import settings
from engine.storage import campaigns, questions
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table import actions, campaign_events as ek, contracts, housekeeping as sheets, pings, recovery
from engine.table.journal import Line
from engine.table.permits import EventPermit, EventScope
from engine.table.records import Action, Outcome, Post, Request
from engine.text.i18n import Msg, localize, render
from engine.text.post_text import display_name

LIFETIME = 7 * 86400
MOVED = "sheet.transfer"


def scope_name(scope, lang):
    if scope == "global":
        return render("give_scope_all", lang)
    kind, _, number = scope.partition(":")
    if number.isdecimal() and kind in ("guild", "campaign"):
        key = "give_scope_server" if kind == "guild" else "give_scope_campaign"
        return render(key, lang, number=number)
    return render("give_scope_other", lang)


@dataclass(frozen=True)
class Plan:
    character: int
    owner: str
    receiver: str
    name: str
    revision: int
    campaign: int | None
    table: str
    replaces: str
    pending: int | None
    selections: tuple[str, ...]
    dropped: tuple[str, ...]
    moves: tuple[int, ...]
    closes: tuple[tuple[int, str], ...]
    requests: tuple[int, ...]
    notes: tuple[Msg, ...]
    releases: int
    unfinished: tuple[recovery.Item, ...]

    def code(self):
        # A different seat, question or conflicting selection requires a fresh private review.
        return "ok_" + hashlib.sha256(repr(self).encode()).hexdigest()[:16]

    def receipt(self, lang, *, preview=False):
        title = "give_waiting" if self.unfinished else "give_review" if preview else "give_receipt"
        lines = [render(title, lang, n=self.character,
                        sheet=self.name, old=self.owner, new=self.receiver)]
        if self.campaign:
            lines.append(render("give_seat", lang, table=self.table))
        if self.replaces == "invited":
            lines.append(render("give_invite", lang))
        for key, values in (("give_selected", [scope_name(s, lang) for s in self.selections]),
                            ("give_dropped", [scope_name(s, lang) for s in self.dropped]),
                            ("give_questions", (len(self.moves),) if self.moves else ()),
                            ("give_closed", [f"{kind} #{q}" for q, kind in self.closes]),
                            ("give_requests", self.requests)):
            if values:
                lines.append(render(key, lang, items=", ".join(map(str, values))))
        lines.extend(localize(note, lang) for note in self.notes)
        lines.append(render("give_history", lang))
        return "\n".join(lines)


def seat_refusal(tx, cid, new, status, *, host):
    """Only a current player invitation can admit a new player through Discord."""
    if host and status == "removed":
        return Msg("give_removed")
    if status == "active" or tx.execute("SELECT 1 FROM campaign_cast WHERE campaign_id=? AND user_id=? "
                                        "AND status='active'", (cid, new)).fetchone():
        return Msg("give_seated")
    if host or status == "invited":
        return
    # History only selects the wording and deduplicates notices. A request can
    # replace a removal, then disappear when its sheet is archived.
    last = tx.execute("""
        SELECT kind,event_id FROM events WHERE campaign_id=? AND (
            (kind IN (?,?,?) AND json_extract(lines,'$[0].old')=?) OR
            (kind IN (?,?,?,?) AND json_extract(lines,'$[0].new')=?))
        ORDER BY event_id DESC LIMIT 1
    """, (cid, ek.REMOVE, ek.LEAVE, ek.ASSISTANT_REMOVE, new,
          ek.DENY, ek.INVITE, ek.JOIN, ek.ASSISTANT_ADD, new)).fetchone()
    renewed = status == "removed" or last and last[0] in (ek.REMOVE, ek.ASSISTANT_REMOVE, ek.DENY)
    return Msg("give_removed" if renewed else "give_uninvited",
               decision=last[1] if last else None, campaign=cid, receiver=new)


def claim_refusal(path, reason, character, sender, key=None):
    """One delivery attempt even if two copies of the control race or the bot restarts."""
    with get_conn(path) as conn, one_tx(conn) as tx:
        if key is not None:
            return questions.mark_notified(tx, key, sheets.OFFER)
        # No offer was created. Treat repeated picks of this sheet for the same
        # barred receiver under the same GM decision as one attempt.
        return questions.record_refusal(tx, "sheet.give.refusal", character, sender,
                                         reason.params["campaign"], reason.params["receiver"],
                                         reason.params["decision"])


def plan(tx, n, old, new, now, revision=None, *, host=False, problems=None, abandon=None, checks=None):
    row = tx.execute("SELECT owner,name,variant,revision FROM characters WHERE character_id=?", (n,)).fetchone()
    if not row:
        return Msg("give_deleted")
    if old != row[0]:
        return Msg("give_owner")
    if contracts.made(row[2]):
        return Msg("give_card")
    if sheets.archived(tx, n):
        return Msg("give_archived")
    if old == new:
        return Msg("give_self")
    if revision is not None and revision != row[3]:
        return Msg("give_changed")
    playing = sheets.seats(tx, n)
    if len(playing) > 1:
        return Msg("give_many")
    cid, table = playing[0] if playing else (None, "")
    policy = contracts._read("housekeeping", tx, n, old, new, cid, now)
    # Both routes evaluate the full policy. Only the CLI needs its numeric summary.
    if checks is not None:
        checks.update(policy.reviews)
    work = sheets.inspect(tx, n, old, now, policy)
    blockers = list(work.errors)
    for item in work.items:
        if abandon is not None and item.until is recovery.NEVER:
            abandon.append(item)
        else:
            blockers.append(item)
    if blockers:
        if problems is not None:
            problems.extend(blockers)
        first = blockers[0]
        return first.refusal if isinstance(first, recovery.Item) else first
    if not policy.collection_checked and contracts.full(tx, new):
        return Msg("give_full")
    replaces, pending = "", None
    if cid:
        person = tx.execute("SELECT role,status,pending_character_id FROM campaign_people "
                            "WHERE campaign_id=? AND user_id=?", (cid, new)).fetchone()
        if person:
            role, replaces, pending = person
            if role != contracts.current().campaign_player_role and replaces != "removed":
                return Msg("give_gm")
        if why := seat_refusal(tx, cid, new, replaces, host=host):
            return why
        if not tx.execute("SELECT 1 FROM campaign_cast JOIN campaign_people USING(campaign_id,user_id) "
                          "WHERE campaign_id=? AND character_id=? AND user_id=? AND campaign_people.status='active' "
                          "AND role=?", (cid, n, old, contracts.current().campaign_player_role)).fetchone():
            return Msg("give_many")
    selected, dropped = [], []
    for scope, taken in tx.execute("SELECT a.scope,b.character_id FROM active_characters a "
                                   "LEFT JOIN active_characters b ON a.scope=b.scope AND b.user_id=? "
                                   "WHERE a.character_id=? ORDER BY a.scope", (new, n)):
        (selected if taken is None else dropped).append(scope)
    requests = tuple(i for i, in tx.execute("SELECT campaign_id FROM campaign_people WHERE user_id=? "
                                             "AND status='requested' AND pending_character_id=? ORDER BY campaign_id",
                                             (old, n)))
    notes = policy.notes + tuple(item.refusal for item in policy.unfinished)
    return Plan(n, old, new, display_name(row[1], markdown=True), row[3], cid, display_name(table, markdown=True),
                replaces, pending, tuple(selected), tuple(dropped), work.follows, work.closes, requests, notes,
                policy.releases, policy.unfinished)


def refresh(path, user):
    """Expire or invalidate either party's offers before drawing their private list."""
    settled = []
    now = int(time.time())
    with get_conn(path) as conn, one_tx(conn) as tx:
        rows = tx.execute("""
            SELECT q.question_id,q.snapshot,c.owner,c.revision FROM question_records q
            LEFT JOIN characters c USING(character_id) WHERE q.kind=? AND q.status='open'
            AND (q.user_id=? OR json_extract(q.snapshot,'$.owner')=?) ORDER BY q.question_id
        """, (sheets.OFFER, user, user)).fetchall()
        for key, raw, owner, revision in rows:
            data = json.loads(raw)
            end = ("expired" if now >= data["until"] else "deleted" if owner is None else
                   "owner" if owner != data["owner"] else "changed" if revision != data["revision"] else None)
            if end and questions.finish(tx, key, "stale", None, end):
                settled.append(key)
    return settled


def seat_servers(tx, n, owner):
    return {guild for guild, in tx.execute("""
        SELECT DISTINCT l.guild_id FROM campaign_links l
        JOIN campaign_cast s USING(campaign_id) JOIN campaign_records c USING(campaign_id)
        WHERE s.character_id=? AND s.user_id=? AND s.status='active' AND c.status='active'
        AND l.guild_id IS NOT NULL
    """, (n, owner))}


def seat_access(tx, terms, guild, verified):
    if not terms.campaign:
        return True
    servers = seat_servers(tx, terms.character, terms.owner)
    return not servers or str(guild) in servers or verified in servers


def issue(path, n, old, new, guild, channel, *, replaced=None, verified=None, notes=None):
    if not settings.DISCORD_GIVE:
        return Outcome("refused", Msg("give_disabled"))
    with get_conn(path) as conn, one_tx(conn) as tx:
        now = int(time.time())
        terms = plan(tx, n, old, new, now)
        if isinstance(terms, Msg):
            return Outcome("refused", terms)
        if not seat_access(tx, terms, guild, verified):
            return Outcome("refused", Msg("give_link_member"))
        if notes is not None:
            notes.extend(terms.notes)
        if replaced is not None:
            replaced.extend(key for key, in tx.execute(
                "SELECT question_id FROM question_records WHERE character_id=? AND status='open' AND kind=?",
                (n, sheets.OFFER)))
        sheets.close_offer(tx, n, old, "replaced")
        snapshot = dict(owner=old, revision=terms.revision, name=terms.name, guild=str(guild), until=now + LIFETIME)
        if terms.unfinished:
            snapshot["review"] = True
        key = questions.ask(tx, "sheet.give", json.dumps(snapshot), "actor", user=new,
                            channel=str(channel), character=n)
        return Outcome("done", detail=key, notify=pings.recipients(old, waiting=(new,)))


def scope(tx, request):
    n = request.action.character
    if request.actor == "host" and request.action.data.get("operator") is _OPERATOR:
        return EventScope("host", (EventPermit(MOVED, n),), record_campaign=True)
    if not tx.execute("SELECT 1 FROM question_records WHERE question_id=? AND character_id=? AND user_id=? "
                      "AND status='open' AND kind=?", (request.action.data["question"], n, request.actor,
                                                       sheets.OFFER)).fetchone():
        raise ValueError("Expected an open offer for the receiver")
    return EventScope("owner", (EventPermit(MOVED, n),), record_campaign=True)


def _move(call, p, lang, abandoned=()):
    tx, n, old, new, cid = call.tx, p.character, p.owner, p.receiver, p.campaign
    key = call.action.data.get("question")
    contracts._function("housekeeping")(tx, n, old, new, cid, apply=True)
    tx.execute("UPDATE characters SET owner=? WHERE character_id=?", (new, n))
    sheets.cancel_requests(tx, n, old)
    if cid and key is not None:
        campaigns.take_invited_seat(tx, cid, n, old, new, contracts.current().campaign_player_role)
    elif cid:
        if p.replaces:
            sheets.clear_request(tx, cid, new, p.pending)
        campaigns.move_seat(tx, cid, n, old, new)
    tx.executemany("DELETE FROM active_characters WHERE character_id=? AND scope=?", [(n, s) for s in p.dropped])
    tx.execute("UPDATE active_characters SET user_id=? WHERE character_id=?", (new, n))
    questions.redirect(tx, p.moves, new)
    for q, _ in p.closes:
        questions.finish(tx, q, "stale", call.actor, "transferred")
    if key is None:
        sheets.close_offer(tx, n, call.actor, "owner")
    else:
        snapshot = json.loads(tx.execute("SELECT snapshot FROM question_records WHERE question_id=?", (key,)).fetchone()[0])
        snapshot["receipt"] = p.receipt(lang).split("\n", 1)[1]
        questions.revise(tx, key, json.dumps(snapshot))
        if not questions.finish(tx, key, "answered", new, "accepted"):
            raise RuntimeError("Offer changed during handover")
    sheets.revise(tx, n, old, p.revision)
    reason = "Host move" if key is None else ""
    if abandoned:
        reason += " - abandoned " + ", ".join(item.description for item in abandoned)
    event = call.journal.event("sheet.transfer", n, reason=reason,
                               lines=(Line("owner", old, new), *(item.line() for item in abandoned)))
    for item in abandoned:
        if item.finish:
            item.finish(tx, item.record, event)
    posts = ()
    if cid and key is not None:
        gm = pings.primary_gm(tx, cid)
        notify = pings.recipients(call.actor, waiting=(gm, old))
        text = render("give_signed", lang, n=n, sheet=p.name, old=old, new=new, when=call.now,
                      gm=f"<@{gm}>" if gm else "")
        posts = (Post.capture(tx, cid, None, text, notify=notify),)
    return Outcome("done", detail=p, announcements=posts)


_OPERATOR = object()


def host_move(path, tx, n, receiver, *, close=False, abandon=False):
    """The host already holds the file lock and transaction. No Discord account impersonates it."""
    row = tx.execute("SELECT owner FROM characters WHERE character_id=?", (n,)).fetchone()
    if not row:
        return (Msg("give_deleted"),), {}
    owner, = row
    problems = []
    items = []
    checks = {}
    now = int(time.time())
    p = plan(tx, n, owner, receiver, now, host=True, problems=problems,
             abandon=items if abandon else None, checks=checks)
    if isinstance(p, Msg) and not problems:
        problems.append(p)
    if problems:
        return tuple(problems), checks
    offers, = tx.execute("SELECT count(*) FROM question_records WHERE kind=? AND status='open' "
                         "AND character_id=? AND json_extract(snapshot,'$.until')>?", (sheets.OFFER, n, now)).fetchone()
    counts = dict(characters=1, seats=int(bool(p.campaign)), selections=len(p.selections),
                  conflicts=len(p.dropped), redirected=len(p.moves), closed=len(p.closes), offers=offers,
                  requests=len(p.requests), replaced=int(bool(p.replaces)), releases=p.releases)
    counts.update(checks)
    items.extend(p.unfinished)
    counts.update(Counter("abandoned_" + item.kind for item in items))
    if not close and (offers or p.closes or p.requests or p.replaces or p.releases):
        return (Msg("give_operator_close"),), counts
    action = Action(MOVED, n, data=dict(operator=_OPERATOR))
    req = Request("host:" + uuid4().hex, "host", "0", action, campaign=p.campaign)
    outcome = actions.run(path, req, lambda call: _move(call, p, "en", items), inside=tx)
    if outcome.status != "done":
        raise RuntimeError("Host transfer failed")
    return (), counts


def answer(path, key, actor, channel, choice, request, lang, member_error=None, *, verified=None):
    if not settings.DISCORD_GIVE:
        return Outcome("refused", Msg("give_disabled"))
    with get_conn(path) as conn, one_tx(conn) as tx:
        row = tx.execute("SELECT character_id,user_id,snapshot,status,answer FROM question_records "
                         "WHERE question_id=? AND kind=?", (key, sheets.OFFER)).fetchone()
        if not row:
            return Outcome("refused", Msg("give_deleted"))
        n, new, raw, status, end = row
        data = json.loads(raw)
        old = data["owner"]
        now = int(time.time())
        if status == "open" and now >= data["until"]:
            questions.finish(tx, key, "stale", None, "expired")
            status, end = "stale", "expired"
        if actor not in (old, new):
            return Outcome("refused", Msg("give_parties", old=old, new=new))
        if status != "open":
            return Outcome("refused", Msg(settled_text(end, actor == old)))
        reviewing = choice == "review_work" or choice.startswith("leave_")
        if (actor == old) != (choice == "withdraw" or reviewing):
            return Outcome("refused", Msg("give_parties", old=old, new=new))
        current = tx.execute("SELECT owner,revision FROM characters WHERE character_id=?", (n,)).fetchone()
        if not current or current[0] != old:
            end = "owner" if current else "deleted"
            questions.finish(tx, key, "stale", actor, end)
            return Outcome("refused", Msg(ENDED[end]))
        if current[1] != data["revision"]:
            questions.finish(tx, key, "stale", actor, "changed")
            return Outcome("refused", Msg("give_changed"))
        if choice in ("decline", "withdraw"):
            end = "declined" if choice == "decline" else "withdrawn"
            questions.finish(tx, key, "answered" if choice == "decline" else end, actor, end)
            return Outcome("done", detail=Msg(settled_text(end, actor == old)))
        if member_error:
            return Outcome("refused", Msg(member_error))
        p = plan(tx, n, old, new, now, data["revision"])
        if isinstance(p, Msg):
            if p.code in ("give_owner", "give_deleted", "give_changed", "give_archived"):
                questions.finish(tx, key, "stale", actor, p.code.removeprefix("give_"))
            return Outcome("refused", p)
        if reviewing:
            if choice == "review_work":
                return Outcome("needs", detail=p)
            # Only the giver can discard a still available, specifically named
            # choice. No-answer prerequisites have no forfeit button.
            for item in p.unfinished:
                if item.forfeit and choice == f"leave_{item.record}" and item.settler_id == actor:
                    sheets.forfeit(tx, n, actor, item, "give")
                    return Outcome("done", detail=Msg("give_left", action=item.forfeit))
            return Outcome("refused", Msg("give_review_again"))
        # Links may change while Discord is checking membership outside the lock.
        if not seat_access(tx, p, data["guild"], verified):
            return Outcome("refused", Msg("give_link_member"))
        if p.unfinished and not data.get("review"):
            data["review"] = True
            questions.revise(tx, key, json.dumps(data))
        if choice == "accept":
            return Outcome("needs", detail=p)
        if p.unfinished:
            return Outcome("refused", p.unfinished[0].refusal)
        if choice != p.code():
            return Outcome("refused", Msg("give_again"))
        action = Action(MOVED, n, data=dict(question=key))
        req = Request(request, new, channel, action, campaign=p.campaign)
        return actions.run(path, req, lambda call: _move(call, p, lang), inside=tx)


def settled_text(end, owner):
    if end == "withdrawn" and owner:
        return "give_you_withdrew"
    return ENDED.get(end, "give_changed")


ENDED = {key: "give_" + key for key in ("accepted", "declined", "withdrawn", "expired", "archived",
                                        "deleted", "replaced", "owner")}
ENDED["changed"] = "give_list_changed"
