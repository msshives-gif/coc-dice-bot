"""A small game with a shared workshop."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import replace
from pathlib import Path
import sqlite3
import tempfile
from threading import Barrier

import pytest

from engine import launch
from engine.discord import campaign_requests, decision_types
from engine.discord.campaign_screen import Context, Screen
from engine.errors import InvalidState, NotFound
from engine.game import Game
from engine.launch import current
from engine.rolling import dice
from engine.storage import campaigns, history, migrate, questions, requests
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table import actions, audience, contracts, lifecycle, records, results
from engine.table.roster import roster
from engine.table.action_preview import preview_input
from engine.table.actions import run
from engine.table.campaigns import Forbidden, Membership, require, require_active, resolve_campaign
from engine.table.confirmation import Button, OfferButton
from engine.table.contracts import EventPermit, EventScope, Value, Values
from engine.table.journal import JournalError, Line, Pays, UnauthorizedRecord, UnsettledDebit, WrongPrice
from engine.table.records import Action, Need, Outcome, Request, Rules, Throw
from engine.text import i18n
from tests.fakes import fake_interaction
from tests.helpers import SeqRandom


def rules(tx, campaign, character):
    return Rules({}, 1)


def values(tx, character, keys, viewer, place, purpose):
    revision, balance = tx.execute("SELECT revision, tokens FROM characters JOIN wallets USING(character_id) "
                                   "WHERE character_id=?", (character,)).fetchone()
    return Values(revision, (Value("tokens", balance, balance, revision),))


def scope(tx, request):
    if request.action.kind == "campaign.approve":
        return EventScope("manager", (), question=request.action.data["question"], may="gm")
    if request.action.kind == "visit":
        return EventScope("guest", ())
    if request.action.kind != "shop":
        return None
    costs = tx.execute("SELECT character_id, fee FROM wallets WHERE shop=? ORDER BY character_id",
                       (request.campaign,)).fetchall()
    return EventScope("anyone", tuple(EventPermit("fee", i, {"tokens": -fee}) for i, fee in costs),
                      optional=(EventPermit("note", 1), EventPermit("delivery", 3, {"tokens": -1}),
                                EventPermit("credit", 1, adjusts=("tokens",))), question=7)


def journal_tables(conn):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='receipts'").fetchone():
        conn.executescript((Path(__file__).resolve().parents[1] / "engine/schema/010_journal.sql").read_text("utf8"))
        conn.commit()


@pytest.fixture(scope="module")
def workshop_image():
    with get_conn(":memory:") as conn:
        journal_tables(conn)
        conn.executescript("""
            CREATE TABLE wallets (character_id INTEGER PRIMARY KEY, shop INTEGER, tokens INTEGER, fee INTEGER);
            CREATE TABLE user_preferences(user_id TEXT, language TEXT);
            INSERT INTO characters(owner,name,variant) VALUES ('A','Red','x'), ('B','Blue','x'), ('C','Green','x');
            INSERT INTO wallets VALUES (1,4,10,2), (2,4,8,3), (3,5,7,1);
        """)
        schema = Path(__file__).resolve().parents[1] / "engine/schema"
        with conn:
            migrate._atomic_batch(conn, (schema / "012_active_characters.sql").read_text("utf8") +
                                  (schema / "013_campaigns.sql").read_text("utf8") +
                                  (schema / "014_history.sql").read_text("utf8") +
                                  (schema / "015_questions.sql").read_text("utf8") +
                                  (schema / "016_tests.sql").read_text("utf8") +
                                  (schema / "017_posts.sql").read_text("utf8") +
                                  (schema / "022_archive.sql").read_text("utf8"))
        with conn:
            conn.executescript((schema / "020_shown_ids.sql").read_text("utf8"))
        conn.execute("PRAGMA foreign_keys=ON")
        with conn:
            conn.execute("INSERT INTO question_records(question_id,kind,audience,snapshot) "
                         "VALUES (7,'rent','manager','{}'), (8,'rent','manager','{}')")
            conn.execute("INSERT INTO campaign_records(campaign_id,name,created_by) VALUES(4,'Workshop','M')")
            for actor in ("M", "17"):
                campaigns.set_person(conn, 4, actor, "manager", "active")
        return conn.serialize()


@pytest.fixture
def workshop(monkeypatch, workshop_image):
    game = replace(current(), key="workshop", title="Workshop", campaign_gm_role="manager", event_scope=__name__ + ":scope",
                   history_quiet_exclusions=Game.history_quiet_exclusions,
                   read_result=__name__ + ":finish_result", may_change=__name__ + ":repair",
                   rules_in_force=__name__ + ":rules", read_values=__name__ + ":values")
    monkeypatch.setattr(launch, "_game", game)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "workshop.db"
        path.write_bytes(workshop_image)
        with get_conn(path) as conn:
            yield path, conn, Request("collect", "M", "c", Action("shop"), campaign=4)


def finish_result(tx, item, now, sides):
    from engine.table.records import Comparison, Result
    if hasattr(item, "history"):
        return Result(item.id, item.version, True, "done", False, (), None)
    return Comparison(item.id, item.state, item.version, None, sides, (), "first", "finish", 1)


def repair(test, how):
    return None if how == "repair" else "closed"


def trial_scope(tx, request):
    action = request.action
    if action.kind == "start_test":
        may = "gm" if isinstance(action.contest, int) and audience.is_gm(tx, request.campaign, request.actor) else None
        return EventScope("owner", (), versions=(contracts.TestPermit(),), may=may)
    if action.offer == "judge":
        return EventScope("manager", (EventPermit("judge", 1),), may="gm")
    if action.offer == "retry":
        return EventScope("owner", (), versions=(contracts.TestPermit(action.test, 2),))
    return None


def trial_channel(tx, original, channel, campaign):
    return original == channel or (campaign == 4 and channel == "annex")


def trial_start(call, subject, options, contest, replaces):
    test = call.journal.reserve(subject.key, subject.label)
    faces = call.dice(3, 6) if subject.key == "pool" else call.dice(1, 100)
    call.journal.reading(test, faces, (), (), source="thrown")
    if contest == "named":
        call.journal.open_contest(test, call.now + 60, sheet=2, gm=True)
    elif contest == "open":
        call.journal.open_contest(test, call.now + 60)
    elif isinstance(contest, int):
        call.journal.answer_contest(contest, test)
    return Outcome("done")


def trial_result(tx, item, now, sides):
    if isinstance(item, records.Contest):
        verdict = ("gm", "tie", None) if item.state == "answered" else (None, None, None)
        return records.Comparison(item.id, item.state, item.version, item.until, sides, (), *verdict)
    if item.version == 1:
        return records.Result(item.id, 1, "waiting", "Pending", False, (), None)
    return records.Result(item.id, 2, True, "Second attempt", True, (), None)


def trial_display(tx, state, viewer, place, size):
    return records.Display(state.test.label, 0, (state.result.word,), (), "")


def trial_offers(tx, state, viewer, place, now):
    if not state.test:
        return (records.Offer((), None, state.reads, "answer", "Answer", "anyone"),)
    if state.test.version != 1:
        return ()
    if state.test.subject == "line":
        return (records.Offer((), None, state.reads, "retry", "Repair", "actor",
                              opens=records.LineForm("Repair", "How", "Tools", 50)),)
    if state.test.subject == "shop":
        menu = records.Offer((), None, state.reads, "shop", "Repair", "actor", opens=records.Menu(("1", "2")))
        return (menu, *(records.Offer(({"credit": -n},), None, state.reads, str(n), f"Pay {n}", "actor")
                        for n in (1, 2)))
    field = (records.ChoiceSpec("misses", "dice", (1, 3)) if state.test.subject == "pool"
             else records.ChoiceSpec("score", "number", (9, 10)))
    return (records.Offer((), None, state.reads, "retry", "Retry", "actor", choice=field),
            records.Offer((), None, state.reads, "judge", "Judge", "gm"))


def trial_answer(call, about, key, typed):
    if key == "judge":
        assert call.authority == "manager"
        call.journal.event("judge", 1)
        # Even a game returning the internal reading cannot put it in the press outcome.
        return Outcome("done", current=results.read_result(call.tx, about, call.now))
    elif typed.choice.key == "misses":
        picks = typed.choice.value
        faces = list(results.recorded_test(call.tx, about.id).history[0].record)
        for die, face in zip(picks, call.dice(len(picks), 6)):
            faces[die - 1] = face
        call.journal.reading(about.id, dict(picks=picks, faces=faces), (), (), source="thrown", choice=typed.choice)
    else:
        call.journal.reading(about.id, [typed.choice.value], (), (), source="chosen", choice=typed.choice)
    return Outcome("done")


@pytest.fixture
def trials(workshop, monkeypatch):
    path, db, req = workshop
    game = replace(contracts.current(), gm_roles=("manager",), event_scope=__name__ + ":trial_scope",
                   start_test=__name__ + ":trial_start", read_result=__name__ + ":trial_result",
                   offers_for=__name__ + ":trial_offers", answer=__name__ + ":trial_answer",
                   offer_channel=__name__ + ":trial_channel", show_result=__name__ + ":trial_display")
    monkeypatch.setattr(launch, "_game", game)
    with db:
        campaigns.set_person(db, 4, "A", "player", "active")
        campaigns.set_person(db, 4, "B", "player", "active")
    return path, db, replace(req, actor="A", action=Action("roll", 1))


def test_campaign_invitation(trials):
    path, db, player = trials
    subject = records.Subject("skill", "percentile", "Craft", 3, {})
    invitation, = actions.start_test(path, player, subject, {}, contest="named").contests
    outsider = replace(player, request="reply")
    assert actions.start_test(path, outsider, subject, {}, contest=invitation).why == "not_yours"
    manager = replace(outsider, actor="M")
    assert actions.start_test(path, manager, subject, {}, contest=invitation).why == "unavailable"
    manager = replace(manager, action=Action("roll", 2))
    answer = actions.start_test(path, manager, subject, {}, contest=invitation)
    side = results.recorded_test(db, answer.tests[0])
    assert (side.character, side.roller, side.campaign) == (2, "M", 4)
    with db:
        db.execute("UPDATE tests SET visibility='private' WHERE test_id=?", (side.id,))
    again = actions.start_test(path, replace(manager, request="again"), subject, {}, contest=invitation)
    assert (again.why, again.current) == ("already_answered", None)


def test_invitation_stays_in_original_channel(trials):
    path, db, player = trials
    subject = records.Subject("skill", "percentile", "Craft", 3, {})
    invitation, = actions.start_test(path, player, subject, {}, contest="open").contests
    about = records.About("contest", invitation)
    viewer = records.Viewer("B", 2)
    offer, = results.offers_for(db, about, viewer, "channel", 10, "c")
    assert actions.start_test(path, replace(player, request="self"), subject, {}, contest=invitation).why == "starter"
    other = replace(player, actor="B", action=Action("roll", 2), channel="annex", request="remote")
    result = actions.answer(path, other, about, offer, records.Answer(subject),
                            dice=lambda *_: pytest.fail("rolled outside the invitation channel"))
    assert result.why == "channel"
    assert not results.offers_for(db, about, viewer, "channel", 10, "annex")


def test_judge_can_act_without_seeing(trials):
    path, db, player = trials
    test, = actions.start_test(path, player, records.Subject("skill", "percentile", "Craft", 3, {}), {}).tests
    about, viewer = records.About("test", test), records.Viewer("M", 1)
    judge, = results.offers_for(db, about, viewer, "private", 10, "c")
    button = OfferButton.shown(about, judge)
    with db:
        db.execute("UPDATE tests SET visibility='private' WHERE test_id=?", (test,))
    assert not results.offers_for(db, about, viewer, "private", 10, "c")
    req = replace(player, request="judge", actor="M")
    assert actions.answer(path, replace(req, actor="B"), about, button).why == "unavailable"
    answer = actions.answer(path, req, about, button)
    assert (answer.status, answer.current) == ("done", None)
    unused = records.Answer(choice=records.number_choice(7))
    refused = actions.answer(path, replace(req, request="unused"), about, button, unused)
    assert (refused.why, refused.current) == ("out_of_date", None)
    assert db.execute("SELECT actor FROM events WHERE kind='judge'").fetchone()[0] == "M"
    with db:
        db.execute("UPDATE tests SET last_roll_or_choice_at=NULL WHERE test_id=?", (test,))
    stale = actions.answer(path, replace(req, request="hidden"), about, replace(button, version=9))
    assert (stale.why, stale.current) == ("out_of_date", None)


def test_group_prices_and_form_address(trials):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from engine.discord import action_groups
    from engine.discord.controls import bare

    path, db, player = trials
    test, = actions.start_test(path, player, records.Subject("skill", "shop", "Craft", 3, {}), {}).tests
    about = records.About("test", test)
    menu, *prices = results.offers_for(db, about, records.Viewer("A", 1), "channel", 10, "c")
    assert action_groups.primary((menu, *prices)) == (menu,)
    send = AsyncMock()
    it = SimpleNamespace(channel_id="c", response=SimpleNamespace(is_done=lambda: False, send_message=send),
                         followup=SimpleNamespace(send=AsyncMock()))
    asyncio.run(action_groups.submenu(it, path, OfferButton.shown(about, menu), menu, records.Viewer("A", 1),
                                     "en", lambda b: b.encode(), action_groups.press))
    assert send.await_args.kwargs["ephemeral"]
    first, second = send.await_args.kwargs["view"].children
    address = OfferButton.decode(bare(first.custom_id))
    assert address.matches(about, prices[0])
    assert not address.matches(about, replace(prices[0], price=({"credit": -2},)))
    assert OfferButton.decode(bare(second.custom_id)).matches(about, prices[1])
    line = replace(menu, choice=None, style="primary", emoji="📈", row=1,
                   opens=records.LineForm("Repair", "How", "Tools", 50))
    item = action_groups.control(line, about, "en", lambda b: b.encode(), action_groups.press)
    address = OfferButton.decode(bare(item.custom_id))
    assert item.row == 1 and item.style.name == "primary" and str(item.emoji) == "📈"
    assert address.matches(about, line)
    hosted = replace(line, subjects=("craft",))
    assert OfferButton.shown(about, hosted).matches(about, replace(hosted, label="New caption"))
    assert not address.matches(about, menu)
    assert not address.matches(about, replace(line, opens=replace(line.opens, maximum=100)))

    from engine.discord import roll_posts, roll_layout, rolls
    crowded = [action_groups.control(line, about, "en", lambda b: b.encode(), rolls.press) for _ in range(6)]
    roll_layout._rows(crowded, arrows=False)
    assert all(b.row is None for b in crowded)
    # A journal button must never submit a hosted form without collecting the text.
    number, = actions.start_test(path, replace(player, request="form"),
                                 records.Subject("skill", "line", "Craft", 3, {}), {}).tests
    target = records.About("test", number)
    hosted, = results.offers_for(db, target, records.Viewer("A", 1), "channel", 10, "c")
    it.client, it.user, it.id = SimpleNamespace(db_path=path), SimpleNamespace(id="A"), 123
    send.reset_mock()
    button = OfferButton.shown(target, hosted)
    assert actions.inspect_button(path, replace(player, request="123"), button, "channel") == hosted
    asyncio.run(rolls.press(it, roll_posts.code(button, "channel")))
    assert send.await_count == 1 and send.await_args.kwargs["ephemeral"]
    assert not db.execute("SELECT 1 FROM receipts WHERE request='123'").fetchone()


def test_keeper_needs_active_cast(trials, monkeypatch):
    path, db, player = trials
    subject = records.Subject("skill", "percentile", "Craft", 3, {})
    typed, = actions.start_test(path, replace(player, action=Action("roll", typed_name="Craft")), subject, {}).tests
    other, = actions.start_test(path, replace(player, request="other"), subject, {}).tests
    with db:
        campaigns.link(db, 4, "c", "g", "M")
    monkeypatch.setattr(launch, "_game", replace(current(), event_scope="cocbot.rolls.offers:_test_scope"))
    for sheet, number in ((1, other), (None, typed)):
        req = replace(player, actor="M", request="review", action=Action("review", sheet, number))
        assert run(path, req, lambda call: Outcome("done")).why == "unavailable"


def test_scope_binds_each_grant_once(trials):
    path, db, player = trials
    subject = records.Subject("skill", "percentile", "Craft", 3, {})
    first, = actions.start_test(path, player, subject, {}).tests
    other, = actions.start_test(path, replace(player, request="other"), subject, {}).tests
    reads = (records.Version("test", first, 1),)
    req = replace(player, request="change", action=Action("answer", 1, first, "retry"), expect=records.Expect(reads))

    def extra(call):
        call.journal.adjust(first, {}, (), ())
        call.journal.adjust(target, {}, (), ())
        return Outcome("done")

    before = db.serialize()
    for target in (other, first):
        with pytest.raises(UnauthorizedRecord):
            run(path, req, extra, quote=lambda _: records.Offer((), None, reads, "retry", "Retry", "actor"))
        assert db.serialize() == before

    def two_fresh(call):
        for _ in range(2):
            test = call.journal.reserve("skill", "Craft")
            call.journal.reading(test, {}, (), (), source="chosen", choice=records.number_choice(1))
        return Outcome("done")

    with pytest.raises(UnauthorizedRecord):
        run(path, replace(req, action=Action("start_test", 1)), two_fresh)
    assert db.serialize() == before


@pytest.mark.parametrize("mode", ("percentile", "pool"))
def test_campaign_trials(trials, mode):
    path, db, player = trials
    subject = records.Subject("skill", mode, "Craft", 3, {})
    assert run(path, player, None).why == "unsupported_authority"
    assert actions.start_test(path, replace(player, actor="B"), subject, {}).why == "sheet"
    first = actions.start_test(path, player, subject, {}, dice=lambda n, s: [2, 5, 3] if n == 3 else [42])
    about = records.About("test", first.tests[0])
    state = results.position(db, about, 10)
    card = contracts.show_result(db, state, records.Viewer("A", 1), "private", "full")
    assert state.result.passed == "waiting" and "Pending" in card.lines

    def offers(user, channel="c"):
        return results.offers_for(db, about, records.Viewer(user, 1), "private", 10, channel)

    retry, = offers("A")
    judge, = offers("M", "annex")
    assert not offers("B") and not offers("M", "outside")
    manager = replace(player, actor="M", channel="annex", request="decision")
    button = OfferButton.decode(OfferButton.shown(about, judge).encode())
    assert actions.answer(path, replace(manager, channel="outside"), about, button).why == "channel"
    with db:
        campaigns.set_person(db, 4, "M", "player", "active")
    assert actions.answer(path, manager, about, button).why == "unavailable"
    with db:
        campaigns.set_person(db, 4, "M", "manager", "active")

    def write_extra(call):
        call.journal.event("judge", 1)
        call.journal.adjust(about.id, {}, (), ())
        return Outcome("done")

    direct = replace(manager, action=Action("answer", 1, about.id, "judge"), expect=records.Expect(state.reads))
    with pytest.raises(UnauthorizedRecord):
        run(path, direct, write_extra, quote=lambda _: judge)
    assert actions.answer(path, manager, about, button).status == "done"
    assert actions.answer(path, manager, about, button).status == "replayed"
    assert [tuple(row) for row in db.execute("SELECT actor, kind FROM events")] == [("M", "judge")]

    player = replace(player, request="revise")
    submit = OfferButton.shown(about, retry)

    def press(choice):
        return actions.answer(path, player, about, submit, records.Answer(choice=choice), dice=lambda n, s: [6, 4])

    stranger = replace(player, actor="B", action=Action("roll", 2))
    assert actions.answer(path, stranger, about, submit).why == "unavailable"
    reason = "number" if mode == "percentile" else "out_of_date"
    assert press(None).why == reason
    assert press(records.Choice("other", 9)).why == reason
    for value in (True, 9.0, 8, (), (1, 1), (1, 2), (True,)):
        assert press(records.Choice(retry.choice.key, value)).why == reason
    choice = records.Choice("misses", (1, 3)) if mode == "pool" else records.Choice("score", 9)
    old = replace(retry, choice=replace(retry.choice, values=retry.choice.values[:1]))
    assert actions.answer(path, player, about, OfferButton.shown(about, old),
                          records.Answer(choice=choice)).why == "out_of_date"
    assert press(choice).status == "done"
    assert not offers("A")
    assert actions.answer(path, replace(player, request="extra"), about, submit,
                          records.Answer(choice=choice)).why == "out_of_date"
    latest = results.position(db, about, 11)
    assert latest.result.passed is True and latest.result.counts_as_failed
    entry = latest.test.history[-1]
    if mode == "pool":
        assert entry.record == {"picks": [1, 3], "faces": [6, 5, 4]}
        assert entry.chosen is None and entry.throws == (Throw(6, (6, 4)),)
    else:
        assert entry.chosen == 9 and not entry.throws


def test_workshop_set(workshop):
    import json
    from types import SimpleNamespace
    from engine.table.test_sets import run_set

    _, db, _ = workshop
    with run_set(db) as batch:
        for size in (6, 8):
            batch.begin()
            dice.roll_dice(1, size)
            n = batch.new_test("A", 1, None, "finish", "finish", "c", 1, {})
            batch.join(1, n, until=batch.now + 60)
            dice.roll_dice(1, 4)
    assert [json.loads(r[0])[0]["sides"] for r in db.execute(
        "SELECT throws FROM test_versions ORDER BY test_id")] == [6, 8]
    assert [t["sides"] for t in json.loads(db.execute("SELECT outcome FROM receipts").fetchone()[0])["throws"]] == [4, 4]
    with run_set(db) as batch:
        item = SimpleNamespace(id=1)
        assert batch.allow(item, "repeat") == "closed"
        assert batch.allow(item, "repair") is None
        db.execute("UPDATE wallets SET tokens=8 WHERE character_id=1")
        batch.adjust(1, 2, {}, "A", "fee", {}, None, {"tokens": (10, 8)})
        batch.begin()
        dice.roll_dice(1, 12)
        batch.new_test("A", 1, None, "finish", "finish", "c", 1, {})
    saved = db.execute("SELECT outcome FROM receipts WHERE request=?", (batch.request,)).fetchone()
    assert json.loads(saved[0])["tests"] == [1, 3]
    assert db.execute("SELECT count(*) FROM payments WHERE version=2").fetchone()[0] == 1


def test_return_batch(workshop):
    _, db, _ = workshop
    with one_tx(db) as tx:
        first, second = (history.append(tx, 4, i, "M", "manager", "lend", "tool", None, "saw",
                                        quiet=True, ref=-1) for i in (1, 2))
        history.note(tx, first, "mp_before", 0)
    with one_tx(db) as tx:
        back = history.append(tx, 4, None, "M", "manager", "return", "tool", "saw", None, reverts=first)
        with pytest.raises(sqlite3.OperationalError, match="rowid"):
            tx.execute("""INSERT OR REPLACE INTO event_notes(rowid,event_id,key,value)
                          SELECT rowid,?,'belief_source',0 FROM event_notes
                          WHERE event_id=? AND key='mp_before'""", (back, first))
        history.reverse(tx, back, first, second)
        history.note(tx, second, "rack", 2)
        with pytest.raises(sqlite3.IntegrityError):
            history.note(tx, first, "mp_before", 1)
    with one_tx(db) as tx, pytest.raises(sqlite3.IntegrityError):
        history.note(tx, first, "shelf", 3)
    with pytest.raises(sqlite3.IntegrityError, match="import"), db:
        db.execute("INSERT INTO events(origin,kind,actor,lines,created_at) VALUES ('import','lend','M','[]',1)")
    assert [tuple(r) for r in db.execute("SELECT event_id, reversed_by FROM event_reversals ORDER BY event_id")] == [
        (first, back), (second, back)]
    assert tuple(db.execute("SELECT quiet, ref, origin FROM events WHERE event_id=?", (first,)).fetchone()) == (
        1, -1, "action")


def test_quiet_workshop_changes_do_not_reserve_a_kind(workshop):
    _, db, _ = workshop
    with requests.request("M", "c", "en") as req, one_tx(db):
        req.quiet = True
        event = history.append_change(db, 4, 1, "M", "roll", "tokens", 1, 2, None)
    assert db.execute("SELECT quiet FROM events WHERE event_id=?", (event,)).fetchone()[0] == 1


def test_workshop_campaign(workshop, monkeypatch):
    _, db, _ = workshop
    game = replace(current(), roles={"manager": "boss", "worker": "hand", "foreman": "lead"},
                   gm_roles=("manager", "foreman"), campaign_player_role="worker", campaign_assistant_role="foreman",
                   campaign_roster=None, campaign_rules=None,
                   operations=tuple(op for op in current().operations if op != "campaign_rules"), campaign_participant=None, campaign_answering=None,
                   texts=replace(current().texts, refusals={}))
    monkeypatch.setattr(launch, "_game", game)
    table = roster(db)
    shop = table.create("M", "Kiln")
    table.link_channel("M", shop.id, "kiln")
    table.set_assistant("M", shop.id, "F", True)
    table.invite("F", shop.id, "A")
    assert table.join("A", shop.id, 1) == "active"
    assert table.role_of(shop.id, "A") == "worker"
    table.leave("A", shop.id)
    assert not table.participations(1)
    assert table.join("B", shop.id, 2) == "requested"
    assert table.pending("M", shop.id)[0][1].name == "Blue"
    table.approve("F", shop.id, "B")
    with pytest.raises(Forbidden):
        lifecycle.end(db, "F", shop.id)
    assert lifecycle.end(db, "M", shop.id)[1:] == (["Blue"], ["kiln"])
    assert not table.participations(2)
    assert table.get("M", shop.id)[0].status == "archived"
    table.link_channel("M", 4, "kiln")


class WorkshopScreen(Screen):
    words = {"request_line": "apprentice", "approve": "accept", "deny": "decline",
             "back": "return", "replaced": "new_application"}


def workshop_answering(conn, key, actor, channel, answer, *, selected, defer_stale):
    # The screen must catch a replacement even when the game only checks the question is open.
    assert questions.is_open(conn, key)
    return one_tx(conn)


def test_restored_review_cannot_approve_a_second_application_for_the_same_character(workshop, monkeypatch):
    path, db, _ = workshop
    game = replace(current(), roles={"manager": "boss", "worker": "hand"}, gm_roles=("manager",),
                   campaign_player_role="worker", campaign_assistant_role=None, campaign_roster=None, campaign_rules=None,
                   operations=tuple(op for op in current().operations if op != "campaign_rules"),
                   campaign_participant=None, campaign_answering=__name__ + ":workshop_answering",
                   commands=replace(current().commands, campaign_screen=__name__ + ":WorkshopScreen"))
    monkeypatch.setattr(launch, "_game", game)
    game.resolve_startup()
    labels = {"apprentice": "Review {name}", "accept": "Accept", "decline": "Decline",
              "return": "Back", "new_application": "Apply again"}
    for code, line in labels.items():
        monkeypatch.setitem(i18n.CATALOG, code, (line,))
    table = roster(db)
    table.join("B", 4, 2)
    ctx = Context(path, 17, None, "en", 53)

    async def approve_after_restart():
        card, view = campaign_requests.render_request(ctx, 4, "B")
        assert card.description == "Review Blue"
        table.deny("M", 4, "B")
        table.join("B", 4, 2)
        saved = decision_types.read_in(db, view.question_id)
        review = campaign_requests.restore_request(ctx, saved.campaign, saved.character, saved.key,
                                                   saved.snapshot["data"])
        press = fake_interaction(ctx.owner_id)
        approve = next(button for button in review.children if button.label == "Accept")
        await approve.callback(press)
        _, args, kwargs = press.response.calls[0]
        assert kwargs["ephemeral"] and "Apply again" in args[0]

    asyncio.run(approve_after_restart())
    assert table.member(4, "B").status == "requested"


def test_workshop_records(workshop, monkeypatch):
    path, conn, req = workshop
    game = replace(current(), roles={"manager": "boss", "worker": "hand"}, gm_roles=(),
                   campaign_participant=None, texts=replace(current().texts, refusals={}))
    monkeypatch.setattr(launch, "_game", game)
    table = Membership(conn)
    with conn:
        n = campaigns.create(conn, "West", "A")
        campaigns.rename(conn, n, "East")
        campaigns.link(conn, n, "9", None, "A")
        campaigns.link(conn, n, "2", None, "A")
        campaigns.set_person(conn, n, "A", "manager", "active")
        assert table.channels("A", n) == ["9", "2"]
        assert campaigns.unlink(conn, n, "2") == 1
        campaigns.save_settings(conn, n, 1, "clay", "A")
        assert tuple(campaigns.latest_settings(conn, n)) == (1, "clay")
        campaigns.set_person(conn, 4, "A", "worker", "active")
        campaigns.set_person(conn, 4, "X", "guest", "invited")
        # The linked shop takes precedence only for a matching role. A number selects, never grants.
        assert resolve_campaign(table, "A", "9", None, ("worker",)).id == 4
        assert resolve_campaign(table, "A", "9", "4", ("manager",)).id == 4
        with pytest.raises(Forbidden):
            table.require_gm("A", 4)
        with pytest.raises(NotFound):
            table.get("X", 4)
        assert {m.user_id for m in table.members("M", 4)} == {"M", "17", "A"}

        campaigns.activate(conn, n, 1, "A")
        assert table.playing_elsewhere(1, 4).name == "East"
        assert table.active_participants(n)[0].character_id == 1
        require(conn, n, 1)
        campaigns.release(conn, n, 1)
        with pytest.raises(InvalidState):
            require(conn, n, 1)
        require_active(conn, n)
        campaigns.archive(conn, n)
        with pytest.raises(InvalidState):
            require_active(conn, n)
        assert table.get("A", n)[0].status == "archived"
        assert [c.id for c, role in table.list_for("A")] == [4]
        assert tuple(campaigns.record(conn, n))[1:3] == ("East", "archived")
        campaigns.link(conn, 4, "9", None, "M")
        assert table.campaign_for_channel("9").id == 4

    def visit(call):
        assert call.authority == "anyone"
        return Outcome("done")

    assert run(path, replace(req, actor="X", action=Action("visit")), visit).status == "done"
    assert tuple(conn.execute("SELECT json_type(outcome,'$.role'), json_extract(outcome,'$.rules_version') "
                              "FROM receipts").fetchone()) == ("null", 1)


def collect(call, fault=None):
    assert call.authority == "manager"
    for i, old, fee in ((1, 10, 2), (2, 8, 3)):
        with one_tx(call.tx) as tx:
            tx.execute("UPDATE wallets SET tokens=tokens-? WHERE character_id=?", (fee, i))
            if fault == "missing" and i == 2:
                continue
            if fault == "balance" and i == 2:
                tx.execute("UPDATE wallets SET tokens=0 WHERE character_id=2")
            if fault == "price" and i == 2:
                fee = 1
            payer = 1 if fault == "payer" else i
            call.journal.event("fee", i, lines=(Line("tokens", old, old - fee),),
                               pays=Pays("entry", payer, i, "wallet", False))
    if fault == "other":
        call.journal.event("note", 2)
    if fault in ("note", "credit"):
        call.tx.execute("UPDATE wallets SET tokens=9 WHERE character_id=1")
        call.journal.event(fault, 1, lines=(Line("tokens", 8, 9),))
    if fault == "silent":
        call.tx.execute("UPDATE wallets SET tokens=6 WHERE character_id=3")
    if fault == "extra":
        call.journal.event("note", 1)
        call.journal.event("note", 1)
    return Outcome("done")


def test_only_the_authorized_events(workshop):
    path, conn, req = workshop
    before = conn.serialize()
    for fault, error in (("other", UnauthorizedRecord), ("missing", UnauthorizedRecord),
                         ("payer", UnsettledDebit), ("price", WrongPrice), ("balance", UnsettledDebit),
                         ("extra", UnauthorizedRecord), ("note", UnsettledDebit), ("silent", UnsettledDebit)):
        with pytest.raises(error):
            run(path, req, lambda call: collect(call, fault))
        assert conn.serialize() == before

    def confirm(call):
        assert call.authority == "manager"
        if not call.confirmed:
            return Outcome("needs", need=Need(("fee",), "Collect?", {}, ({"tokens": -2}, {"tokens": -3})))
        return collect(call, "credit")

    req = replace(req, actor="17", channel="22")
    button = Button.shown(run(path, req, confirm).confirmation)
    result = run(path, req, confirm, confirm=button, preview=lambda ctx: preview_input(ctx, confirm, req.expect))
    assert result.status == "done"
    assert conn.execute("SELECT tokens FROM wallets WHERE character_id=1").fetchone()[0] == 9
    assert run(path, req, None).status == "replayed"


def test_two_connections(workshop):
    path, conn, req = workshop
    start = Barrier(2)

    def press():
        start.wait(timeout=10)
        return run(path, req, collect)

    with ThreadPoolExecutor(2) as pool:
        results = [pool.submit(press) for _ in range(2)]
    a, b = (future.result() for future in results)
    assert {a.status, b.status} == {"done", "replayed"}
    assert a.events == b.events and len(a.events) == 2
    assert [r[0] for r in conn.execute("SELECT tokens FROM wallets ORDER BY character_id")] == [8, 5, 7]
    assert [tuple(r) for r in conn.execute("SELECT character_id,authority FROM events ORDER BY event_id")] == [
        (1, "manager"), (2, "manager")]
    assert conn.execute("SELECT count(*) FROM receipts").fetchone()[0] == 1


def test_workshop_delivery_and_answer(workshop):
    _, db, _ = workshop
    with one_tx(db) as tx:
        key = questions.ask(tx, "fire", "{}", "manager", campaign=4, character=1, subject=19)
        questions.posted(tx, key, "31", "c")
        questions.present(tx, key, "Glaze?", None, None)
        questions.move(tx, key, "32")

    def read(tx, number):
        return tx.execute("SELECT * FROM question_records WHERE question_id=?", (number,)).fetchone()

    def press():
        return questions.answering(db, key, "M", "yes", read=read, closed=lambda *_: ValueError("decided"))

    before = db.serialize()
    with pytest.raises(RuntimeError, match="only one stale question"), press() as (tx, row):
        questions.ask(tx, "fire", "{}", "manager")
        raise questions.StaleAnswer(ValueError("cooled"))
    assert db.serialize() == before
    with press() as (tx, row):
        assert (row["message_id"], row["channel_id"], row["snapshot"]) == ("32", "c", '{"prompt":"Glaze?"}')
        other = questions.ask(tx, "fire", "{}", "manager", subject=19)
        assert questions.revise(tx, other, '{"batch":1}')
        questions.close_matching(tx, "withdrawn", "SELECT question_id FROM question_records "
                                 "WHERE object_id=:item AND question_id<>:key", dict(item=19, key=key))
    assert read(db, other)["status"] == "withdrawn"
    assert read(db, key)["answer"] == "yes"
    with pytest.raises(ValueError, match="decided"), press():
        pytest.fail("second answer")


def test_refusal(workshop):
    path, conn, req = workshop
    before = conn.serialize()
    stale = Outcome("refused", why="changed", close_question=7)

    def edited(call):
        call.tx.execute("DELETE FROM wallets")
        return stale

    def recorded(call):
        with one_tx(call.tx) as tx:
            history.append(tx, 4, 1, "M", "manager", "lend", "tool", None, "saw")
        return stale

    def caught(call):
        with one_tx(call.tx) as inner:
            with pytest.raises(UnauthorizedRecord):
                replace(call.journal, tx=inner).event("note", 3)
        return stale

    for writer in (edited, recorded, caught, lambda call: replace(stale, close_question=8)):
        with pytest.raises(JournalError):
            run(path, req, writer)
        assert conn.serialize() == before
    assert run(path, req, lambda call: stale) == stale
    assert run(path, req, collect) == stale
    assert [tuple(r) for r in conn.execute("SELECT status,answered_by FROM question_records ORDER BY question_id")] == [
        ("stale", "M"), ("open", None)]
    assert conn.execute("SELECT count(*) FROM receipts").fetchone()[0] == 1


def test_legacy_dice_and_nested_calls(workshop):
    path, conn, req = workshop
    rng = dice.current_rng()

    saved = []

    def write(call):
        saved.extend((copy_context(), dice.current_rng(), call.journal))
        with pytest.raises(RuntimeError, match="Nested"):
            run(path, req, collect)
        dice.roll_d100_raw()
        call.dice(2, 6)
        dice.current_rng().randint(1, 8)
        dice.parse_and_roll("1d4")
        assert call.journal.throws == (Throw(10, (0,)), Throw(10, (9,)), Throw(6, (2, 4)),
                                       Throw(8, (6,)), Throw(4, (3,)))
        call.journal.event("note", 1)
        return collect(call)

    try:
        dice.set_rng(SeqRandom([0, 9, 2, 4, 6, 3, 1, 2]))
        assert run(path, req, write).status == "done"
        context, observer, journal = saved
        record = journal.throws
        context.run(dice.roll_d10)
        assert context.run(run, path, req, None).status == "replayed"

        def later(call):
            observer.randint(1, 6)
            assert not call.journal.throws
            return Outcome("refused")

        context.run(run, path, replace(req, request="later"), later)
        assert journal.throws == record
    finally:
        dice.set_rng(rng)
