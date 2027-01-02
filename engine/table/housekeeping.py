"""Sheet availability and the things an owner must settle before putting a sheet away."""
import json
from dataclasses import dataclass, field
from typing import Callable
from functools import partial

from engine.config import settings
from engine.storage import builds, campaigns, history, questions
from engine.table.campaigns import Membership
from engine.table import attack_prompts, contracts, prompts, recovery, results
from engine.table.journal import Line
from engine.table.records import Need, Outcome, Post
from engine.text.i18n import Msg, localize, render
from engine.text.post_text import display_name

OFFER = "sheet.give"


@dataclass(frozen=True)
class Closure:
    key: str
    label: Msg
    campaign: int | None = None
    channel: str | None = None
    finish: Callable | None = None
    announcement: Msg | None = None
    stays: bool = False
    questions: tuple[int, ...] = ()
    readings: tuple[tuple[str, int], ...] = ()
    refresh: object = None


@dataclass(frozen=True)
class Policy:
    ineligible: str = ""
    notes: tuple[Msg, ...] = ()
    personal: tuple[str, ...] = ()  # Close these on archive or transfer.
    follows: tuple[str, ...] = ()
    retained: tuple[str, ...] = ()  # An independent actor keeps these.
    collection_checked: bool = False
    blockers: tuple[recovery.Item, ...] = ()
    imported_contest_until: Callable | None = None
    # Reviewable during Give. A signed choice must precede transfer. Host
    # recovery signs these separately from its optional blanket abandonment.
    unfinished: tuple[recovery.Item, ...] = ()
    reviews: dict[str, int] = field(default_factory=dict)
    seal: Callable | None = None
    question: Callable | None = None
    releases: int = 0
    archive_ends_build: bool = False
    retire: Callable | None = None
    retirement_work: Callable | None = None
    keeps_question: Callable | None = None

    def __post_init__(self):
        if self.ineligible not in ("", "give_archived", "give_name", "give_full"):
            raise ValueError("Only sheet eligibility belongs outside the work scan")
        if not all(isinstance(note, Msg) for note in self.notes):
            raise TypeError("Transfer notes must be localizable messages")
        if not all(isinstance(item, recovery.Item) for item in self.blockers + self.unfinished):
            raise TypeError("Every blocker must be a recovery.Item")


def archived(tx, n):
    return tx.execute("SELECT 1 FROM archived_characters WHERE character_id=?", (n,)).fetchone() is not None


def seats(tx, n):
    return tuple(tx.execute(
        "SELECT campaign_id,name FROM campaign_cast s JOIN campaign_records c USING(campaign_id) "
        "WHERE s.character_id=? AND s.status='active' AND c.status='active' ORDER BY campaign_id", (n,)))


@dataclass(frozen=True)
class Work:
    items: tuple[recovery.Item, ...]
    closes: tuple[tuple[int, str], ...]
    follows: tuple[int, ...]
    errors: tuple[Msg, ...]
    forfeits: tuple[recovery.Item, ...] = ()

    shared: tuple[Closure, ...] = ()
    requests: tuple[tuple[int, str, int], ...] = ()

    def warning(self, *, deleting=False):
        lines = [c.label for c in self.shared if not c.stays]
        lines.extend(Msg("retire_join", campaign=display_name(name, markdown=True))
                     for _, name, _ in self.requests)
        lines.extend(item.forfeit for item in self.forfeits)
        notes = [c.label for c in self.shared if c.stays]
        if lines:
            notes.insert(0, Msg("delete_closes" if deleting else "archive_closes", choices=tuple(lines)))
        if notes:
            return Msg("retire_lines", lines=tuple(notes))

    def terms(self, prompt, shown, *, deleting=False):
        if warning := self.warning(deleting=deleting):
            shown["work"] = json.dumps([sorted(c.key for c in self.shared), self.requests,
                                        [(i.kind, i.record, i.details) for i in self.forfeits]])
            return Msg("archive_result", message=prompt, notice=warning)
        return prompt

    def notice(self):
        if self.forfeits:
            return Msg("archive_forfeit", choices=tuple(item.forfeit for item in self.forfeits))

    @property
    def blocks(self):
        return self.errors + tuple(item.refusal for item in self.items)


def unclassified(tx, schema, character=None):
    """Check installed dependencies. At run time only an affected sheet is blocked."""
    known = {"active_characters", "archived_characters", schema.sheet_table, *schema.sheet_data}
    known.update({"campaign_people": pending_requests, "campaign_cast": seats, "open_builds": builds.read})
    known.update(key for key, scan in schema.sheet_work.items() if scan)
    missing = {"question_records"} - known
    for table, column in tx.execute("""
        SELECT DISTINCT m.name, fk."from" FROM sqlite_master m JOIN pragma_foreign_key_list(m.name) fk
        WHERE m.type='table' AND fk."table" IN ('characters', ?)
    """, (schema.sheet_table,)):
        if table in known:
            continue
        # Only identifiers supplied by SQLite itself, escaped even for a future quoted name.
        source, field = (value.replace('"', '""') for value in (table, column))
        if character is None or tx.execute(
                f'SELECT 1 FROM "{source}" WHERE "{field}"=? LIMIT 1', (character,)).fetchone():
            missing.add(table)
    return sorted(missing)


def retirement(tx, n, owner, now, *, deleting=False):
    """Turn the raw scan into the work this owner can actually settle."""
    return inspect(tx, n, owner, now, retiring=True, deleting=deleting)


def inspect(tx, n, owner, now, policy=None, *, retiring=False, deleting=False):
    """Discover work once. Expiry precedes any decision about host authority."""
    archiving = policy is None
    if archiving:
        policy = contracts._read("housekeeping", tx, n, owner, None, None, now)
    items, closes, follows, errors, forfeits = [], [], [], [], []

    shared = []
    requests = ()
    classified, readings = set(), set()
    if retiring:
        for table in unclassified(tx, contracts.current().schema, n):
            errors.append(Msg("retire_unknown", table=table))
        requests = pending_requests(tx, n, owner)
        if policy.retirement_work:
            for entry in policy.retirement_work(tx, n, owner, now, deleting):
                if isinstance(entry, Msg):
                    errors.append(entry)
                else:
                    shared.append(entry)
                    classified.update(entry.questions)
                    readings.update(entry.readings)
                    if not entry.stays:
                        closes.extend((key, "") for key in entry.questions)

    def block(item, question=None):
        if not item.expired(now):
            if archiving and item.forfeit:
                forfeits.append(item)
                if question:
                    closes.append(question)
            elif retiring and question and item.kind in ("confirm", "attack.action", "attack.option"):
                key, kind = question
                label = Msg("retire_confirm" if kind == "confirm" else "retire_attack", number=key)
                # A private confirmation has no public audience, even if the
                # channel has since been linked. Its own button explains why.
                if kind == "confirm" and user != owner:
                    label = Msg("retire_private", number=key)
                shared.append(Closure(f"{kind}:{key}", label, cid, channel if cid else None))
                closes.append(question)
            elif retiring and policy.retire and (closure := policy.retire(tx, item, deleting)):
                shared.append(closure)
                if question:
                    closes.append(question)
            else:
                items.append(item)
        elif question:
            closes.append(question)

    for item in policy.blockers:
        if (item.kind, item.record) not in readings:
            block(item)
    if policy.ineligible:
        errors.append(Msg(policy.ineligible))
    if retiring and (build := builds.read(tx, n)):
        # The shared card is itself edited after commit. Never infer a table
        # from the channel the owner happened to use.
        shared.append(Closure(f"build:{build.run}", Msg("retire_build", n=n),
                              finish=None if policy.archive_ends_build else _end_build))
    elif builds.read(tx, n) and not (archiving and policy.archive_ends_build):
        block(recovery.Item("shared_build", n, recovery.NEVER, "owner", Msg("give_stop"),
                            "give_build", f"shared build #{n}", recovery.end_build))
    for test, number, cid in tx.execute(
            f"SELECT test_id,coalesce(shown_id,test_id),campaign_id FROM tests WHERE character_id=? "
            f"AND visibility='sealed' AND NOT {results.PUBLIC_TEST}", (n,)):
        if ("sealed", test) in readings or recovery.abandoned(tx, n, "sealed", test):
            continue
        if policy.seal:
            if item := policy.seal(tx, n, cid, test, number):
                block(item)
        else:
            errors.append(Msg("give_block", kind="sealed", number=number))
    for number, until, created, first, shown in tx.execute("""
        SELECT c.contest_id,c.until,t.created_at,c.first_test_id,coalesce(t.shown_id,t.test_id)
        FROM contests c JOIN tests t ON t.test_id=c.first_test_id
        WHERE c.state='open' AND (t.character_id=? OR c.may LIKE ?)
    """, (n, f"%:sheet:{n}")):
        if recovery.forfeited(tx, first):
            continue
        if deleting:
            shared.append(Closure(f"contest:{number}", Msg("retire_contest", number=shown), stays=True))
            continue
        if until is None and policy.imported_contest_until:
            until = policy.imported_contest_until(created)
        if until is None:
            errors.append(Msg("give_block", kind="contest", number=shown))
            continue
        block(recovery.Item("contest", number, until, "wait", "expiry", "give_match", details=dict(number=shown)))
    rows = tx.execute("""
        SELECT q.question_id,q.kind,q.audience,q.snapshot,q.character_id,t.character_id,q.test_id,q.user_id,coalesce(q.campaign_id,t.campaign_id),q.channel_id
        FROM question_records q LEFT JOIN tests t ON t.test_id=q.test_id
        WHERE q.status='open' AND (q.character_id=? OR t.character_id=?
             OR q.kind IN ('confirm','attack.action','attack.option')
             OR (? AND EXISTS (SELECT 1 FROM json_each(q.snapshot,'$.characters') WHERE value=?)))
        ORDER BY q.question_id
    """, (n, n, retiring, n))
    for key, kind, audience, raw, direct, rolled, test, user, cid, channel in rows:
        if key in classified:
            continue
        if kind in (OFFER, "sheet.give.refusal"):
            # Offers have their own lifecycle. A refusal is a delivery receipt with no work to settle.
            continue
        if kind in ("confirm", "attack.action", "attack.option"):
            snapshot = json.loads(raw)
            if kind == "confirm":
                effect = prompts.disposition(tx, snapshot, n, archiving=archiving)
            else:
                effect = attack_prompts.disposition(snapshot, direct, n)
            if effect == "block" and type(snapshot.get("until")) is int:
                # Attack menus reject at equality. Confirmations accept that second.
                last = snapshot["until"] if kind == "confirm" else snapshot["until"] - 1
                code, details, forfeit = "give_attack_open", dict(number=key), None
                if kind == "confirm":
                    number = prompts.roll_number(tx, snapshot)
                    code = "give_confirm_open" if number else "give_confirm_wait"
                    details = dict(number=number) if number else {}
                    if archiving and user == owner and prompts.personal(tx, snapshot, n):
                        forfeit = (Msg("archive_confirmation", number=number) if number else
                                   Msg("archive_confirmation_until", until=last))
                effect = recovery.Item(kind, key, last, "wait", "expiry", code, details=details, forfeit=forfeit)
        elif kind in ("join", "console", "campaign.leave", "campaign.remove", "campaign.end", "campaign.unlink",
                      "campaign.assistant"):
            # Request cancellation handles the matching join and denial. Other
            # campaign controls recheck the roster and keep their own audience.
            continue
        elif retiring and policy.keeps_question and policy.keeps_question(
                kind, audience, direct, rolled, n, asked_owner=user == owner):
            continue  # The retiring sheet is a historical reference, not the decision's subject.
        elif deleting and kind in policy.retained + policy.follows:
            effect = "close"
        elif kind in policy.retained:
            continue  # The addressee field can name the subject of a GM ruling.
        elif kind in policy.follows:
            effect = "follow"
        elif kind == "attack.slot" or kind in policy.personal:
            effect = "close"
        elif policy.question:
            effect = policy.question(tx, kind, test, key, now, audience)
        else:
            effect = None
        if isinstance(effect, recovery.Item):
            block(effect, (key, kind))
            continue
        if effect == "retain" or (effect is None and n not in (direct, rolled)
                                  and kind in ("confirm", "attack.action", "attack.option")):
            continue
        if effect == "close":
            closes.append((key, kind))
        elif effect == "follow":
            follows.append(key)
        else:
            # An unknown schema is an eligibility error, never permission to abandon data.
            errors.append(Msg("retire_question" if retiring else "give_block", kind=kind, number=key))
    return Work(tuple(items), tuple(closes), tuple(follows), tuple(errors), tuple(forfeits), tuple(shared), requests)


def forfeit(tx, n, actor, item, reason):
    # A run or task has its own end record. Immutable tests use the indexed
    # reference so restoring a sheet cannot bring a discarded roll back.
    event = history.append(tx, None, n, actor, "owner", "sheet.forfeit", item.kind,
                           item.record, reason, ref=None if item.finish else item.record)
    if item.finish:
        item.finish(tx, item.record, event)


def _end_build(tx, actor, why, call):
    builds.ending(tx, call.character)
    recovery.end_build(tx, call.character, None)


def retire_item(n, item, tx, actor, why, call):
    record_retirement(tx, n, actor, item.kind, item.record, why)


def record_retirement(tx, n, actor, kind, record, why):
    history.append(tx, None, n, actor, "owner", "sheet.retired", kind, record, why, ref=record)


def retire_reading(tx, n, item, label, *, public=True, finish=None, parts=()):
    cid, channel, visibility = tx.execute(
        "SELECT campaign_id,channel,visibility FROM tests WHERE test_id=?", (item.record,)).fetchone()
    if not public or visibility != "public" and not cid:
        channel = None
    version = results.recorded_test(tx, item.record).version
    return Closure(f"{item.kind}:{item.record}:{version}:{parts}", label, cid if public else None, channel,
                   finish or partial(retire_item, n, item))


def settle_archive(tx, n, actor, work, *, deleting=False, lang="en", call=None):
    why = "deleted" if deleting else "archived"
    posts = []
    name, = tx.execute("SELECT name FROM characters WHERE character_id=?", (n,)).fetchone()
    sheet = display_name(name, markdown=True)
    for closure in work.shared:
        if closure.stays:
            continue
        if closure.finish:
            closure.finish(tx, actor, why, call)
        if closure.campaign or closure.channel:
            text = (localize(closure.announcement, lang) if closure.announcement else
                    render("deleted_closed" if deleting else "archived_closed", lang,
                           sheet=sheet, work=closure.label))
            posts.append(Post.capture(tx, closure.campaign, closure.channel, text) if closure.campaign else
                         Post(text, None, (closure.channel,)))
    for item in work.forfeits:
        if item.kind != "confirm":
            forfeit(tx, n, actor, item, why)
    for cid, campaign, _ in cancel_requests(tx, n, actor, reason=why):
        text = render("deleted_join" if deleting else "archived_join", lang, actor=actor,
                      campaign=display_name(campaign, markdown=True), sheet=sheet)
        posts.append(Post.capture(tx, cid, None, text))
    close_offer(tx, n, actor, why)
    for key, _ in work.closes:
        questions.finish(tx, key, "stale", actor, why)
    return tuple(posts)


def revise(tx, n, actor, revision):
    contracts.revise(tx, n)
    after, = tx.execute("SELECT revision FROM characters WHERE character_id=?", (n,)).fetchone()
    contracts._function("housekeeping")(tx, n, actor, None, None, revisions=(revision, after))


def close_offer(tx, n, actor, why):
    questions.close_matching(tx, "stale", "SELECT question_id FROM question_records "
                             "WHERE character_id=:n AND kind=:kind AND status='open'",
                             dict(n=n, kind=OFFER), answer=why, actor=actor)


def pending_requests(tx, n, user):
    membership = Membership(tx)
    return tuple((cid, name, membership.membership_revision(cid, user, request=True) or 0)
                 for cid, name in tx.execute("""
        SELECT p.campaign_id,r.name FROM campaign_people p JOIN campaign_records r USING(campaign_id)
        WHERE pending_character_id=? AND p.status='requested' AND p.user_id=? ORDER BY p.campaign_id
    """, (n, user)))


def cancel_requests(tx, n, user, *, reason="replaced"):
    cleared = pending_requests(tx, n, user)
    for cid, _, _ in cleared:
        clear_request(tx, cid, user, n, reason=reason)
    return cleared


def clear_request(tx, cid, user, n, *, reason="replaced"):
    campaigns.clear_pending(tx, cid, user)
    if n is not None:
        questions.cancel_join(tx, cid, user, n, reason=reason)


def toggle(call, *, reviewing=False, lang="en"):
    posts = ()
    refresh = ()
    tx, n, actor = call.tx, call.character, call.actor
    row = tx.execute("SELECT variant,revision FROM characters WHERE character_id=? AND owner=?", (n, actor)).fetchone()
    restore = call.action.kind == "sheet.restore"
    if not row or contracts.made(row[0]) or row[1] != call.action.data["revision"] or archived(tx, n) != restore:
        return Outcome("refused", Msg("give_changed"))
    if restore:
        if contracts.full(tx, actor):
            return Outcome("refused", Msg("archive_full"))
        tx.execute("DELETE FROM archived_characters WHERE character_id=?", (n,))
    else:
        if playing := seats(tx, n):
            names = ", ".join(display_name(name, markdown=True) for _, name in playing)
            return Outcome("refused", Msg("archive_seated", campaigns=names))
        work = retirement(tx, n, actor, call.now)
        if work.blocks:
            return Outcome("refused", work.blocks[0])
        if not call.confirmed and (reviewing or work.shared or work.requests):
            shown = dict(revision=row[1])
            prompt = work.terms(Msg("archive_ask", n=n), shown)
            return Outcome("needs", need=Need(("archive",), prompt, shown))
        posts = settle_archive(tx, n, actor, work, lang=lang, call=call)
        refresh = tuple(c.refresh for c in work.shared if c.refresh)
        tx.execute("INSERT INTO archived_characters VALUES (?,?,?)", (n, call.now, actor))
    revise(tx, n, actor, row[1])
    call.journal.event("sheet.restore" if restore else "sheet.archive", n, lines=(Line("archived", restore, not restore),))
    archived_key = "archive_done" if settings.DISCORD_GIVE else "archive_done_no_give"
    message = Msg("archive_restored" if restore else archived_key, n=n)
    if not restore and (notice := work.notice()):
        message = Msg("archive_result", message=message, notice=notice)
    return Outcome("done", detail=message, announcements=posts, retired_posts=refresh)
