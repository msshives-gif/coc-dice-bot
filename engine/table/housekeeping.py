"""Sheet availability and the things an owner must settle before putting a sheet away."""
import json
from dataclasses import dataclass, field
from typing import Callable

from engine.config import settings
from engine.storage import builds, campaigns, history, questions
from engine.table import attack_prompts, contracts, prompts, recovery, results
from engine.table.journal import Line
from engine.table.records import Outcome
from engine.text.i18n import Msg
from engine.text.post_text import display_name

OFFER = "sheet.give"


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

    def notice(self):
        if self.forfeits:
            return Msg("archive_forfeit", choices=tuple(item.forfeit for item in self.forfeits))

    @property
    def blocks(self):
        return self.errors + tuple(item.refusal for item in self.items)


def inspect(tx, n, owner, now, policy=None):
    """Discover work once. Expiry precedes any decision about host authority."""
    archiving = policy is None
    if archiving:
        policy = contracts._read("housekeeping", tx, n, owner, None, None, now)
    items, closes, follows, errors, forfeits = [], [], [], [], []

    def block(item, question=None):
        if not item.expired(now):
            if archiving and item.forfeit:
                forfeits.append(item)
                if question:
                    closes.append(question)
            else:
                items.append(item)
        elif question:
            closes.append(question)

    for item in policy.blockers:
        block(item)
    if policy.ineligible:
        errors.append(Msg(policy.ineligible))
    if builds.read(tx, n) and not (archiving and policy.archive_ends_build):
        block(recovery.Item("shared_build", n, recovery.NEVER, "owner", Msg("give_stop"),
                            "give_build", f"shared build #{n}", recovery.end_build))
    for test, number, cid in tx.execute(
            f"SELECT test_id,coalesce(shown_id,test_id),campaign_id FROM tests WHERE character_id=? "
            f"AND visibility='sealed' AND NOT {results.PUBLIC_TEST}", (n,)):
        if recovery.abandoned(tx, n, "sealed", test):
            continue
        if policy.seal:
            if item := policy.seal(tx, n, cid, test, number):
                block(item)
        else:
            errors.append(Msg("give_block", kind="sealed", number=number))
    for number, until, created in tx.execute("""
        SELECT c.contest_id,c.until,t.created_at FROM contests c JOIN tests t ON t.test_id=c.first_test_id
        WHERE c.state='open' AND (t.character_id=? OR c.may LIKE ?)
    """, (n, f"%:sheet:{n}")):
        if until is None and policy.imported_contest_until:
            until = policy.imported_contest_until(created)
        if until is None:
            errors.append(Msg("give_block", kind="contest", number=number))
            continue
        block(recovery.Item("contest", number, until, "wait", "expiry", "give_match", details=dict(number=number)))
    rows = tx.execute("""
        SELECT q.question_id,q.kind,q.audience,q.snapshot,q.character_id,t.character_id,q.test_id,q.user_id
        FROM question_records q LEFT JOIN tests t ON t.test_id=q.test_id
        WHERE q.status='open' AND (q.character_id=? OR t.character_id=?
             OR q.kind IN ('confirm','attack.action','attack.option')) ORDER BY q.question_id
    """, (n, n))
    for key, kind, audience, raw, direct, rolled, test, user in rows:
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
        elif kind in ("join", "console", "campaign.leave", "campaign.remove", "campaign.end", "campaign.unlink"):
            # Request cancellation handles the matching join and denial. Other
            # campaign controls recheck the roster and keep their own audience.
            continue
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
        if effect == "retain" or (effect is None and n not in (direct, rolled)):
            continue
        if effect == "close":
            closes.append((key, kind))
        elif effect == "follow":
            follows.append(key)
        else:
            # An unknown schema is an eligibility error, never permission to abandon data.
            errors.append(Msg("give_block", kind=kind, number=key))
    return Work(tuple(items), tuple(closes), tuple(follows), tuple(errors), tuple(forfeits))


def forfeit(tx, n, actor, item, reason):
    # A run or task has its own end record. Immutable tests use the indexed
    # reference so restoring a sheet cannot bring a discarded roll back.
    event = history.append(tx, None, n, actor, "owner", "sheet.forfeit", item.kind,
                           item.record, reason, ref=None if item.finish else item.record)
    if item.finish:
        item.finish(tx, item.record, event)


def settle_archive(tx, n, actor, work):
    for item in work.forfeits:
        if item.kind != "confirm":  # Its own question is closed below.
            forfeit(tx, n, actor, item, "archived")
    cancel_requests(tx, n, actor)
    close_offer(tx, n, actor, "archived")
    for key, _ in work.closes:
        questions.finish(tx, key, "stale", actor, "archived")


def revise(tx, n, actor, revision):
    contracts.revise(tx, n)
    after, = tx.execute("SELECT revision FROM characters WHERE character_id=?", (n,)).fetchone()
    contracts._function("housekeeping")(tx, n, actor, None, None, revisions=(revision, after))


def close_offer(tx, n, actor, why):
    questions.close_matching(tx, "stale", "SELECT question_id FROM question_records "
                             "WHERE character_id=:n AND kind=:kind AND status='open'",
                             dict(n=n, kind=OFFER), answer=why, actor=actor)


def cancel_requests(tx, n, user):
    for cid, in tx.execute("SELECT campaign_id FROM campaign_people WHERE pending_character_id=? "
                           "AND status='requested' AND user_id=?", (n, user)).fetchall():
        clear_request(tx, cid, user, n)


def clear_request(tx, cid, user, n):
    campaigns.clear_pending(tx, cid, user)
    if n is not None:
        questions.cancel_join(tx, cid, user, n)


def toggle(call):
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
        work = inspect(tx, n, actor, call.now)
        if work.blocks:
            return Outcome("refused", work.blocks[0])
        settle_archive(tx, n, actor, work)
        tx.execute("INSERT INTO archived_characters VALUES (?,?,?)", (n, call.now, actor))
    revise(tx, n, actor, row[1])
    call.journal.event("sheet.restore" if restore else "sheet.archive", n, lines=(Line("archived", restore, not restore),))
    archived_key = "archive_done" if settings.DISCORD_GIVE else "archive_done_no_give"
    message = Msg("archive_restored" if restore else archived_key, n=n)
    if not restore and (notice := work.notice()):
        message = Msg("archive_result", message=message, notice=notice)
    return Outcome("done", detail=message)
