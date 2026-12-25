"""Interrupt real, composed writers after each SQLite statement that changes rows."""
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from pathlib import Path

import pytest

from cocbot.campaigns import lifecycle, questions, sanity_day, wounds
from cocbot.campaigns.checks import plan_check
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import InvestigatorService
from cocbot import weapon_list
from cocbot.combat_pick import Pick, UNARMED, from_list
from cocbot.combat_sets import auto_fire_roll, shots_roll
from cocbot.occupations.service import CreationService
from cocbot.pulp import judged, psychic, states_std
from cocbot.pulp.service import PulpService
from cocbot.rolls import improvement, opposed, push
from cocbot.rolls.check_run import CheckArgs, run_check
from cocbot.rolls.service import RollService
from engine.errors import InvalidState
from engine.rolling import dice
from engine.storage.connection import get_conn, install_functions, using_connection
from engine.storage.one_tx import one_tx
from tests.fakes import HAVE_DISCORD
from tests.helpers import SeqRandom, prepared_image, store_rules
from tests.test_keeper_adjust import ALICE, BOB, ERIN, GUILD, KEEPER, LAMP_CH, TABLE, _campaigns
from tests.test_pulp_discord_play import FULL, it
from tests.test_rolls import d100
from tools import owners, transaction_writers

if HAVE_DISCORD:
    from apps.discord_bot.play.rolls.roll_views import settle_change


def test_no_manual_transactions():
    # Keep a small failing example here. Selfcheck runs both on the whole checkout.
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / "cocbot").mkdir()
        (root / "cocbot" / "other.py").write_text('db.execute("DELETE FROM posts")\ndb.commit()')
        violation, = owners.check(root)
        assert "write posts through" in violation
        violation, = transaction_writers.check(root)
        assert "use one_tx instead of commit" in violation
    assert list(transaction_writers.problems("if db.in_transaction: db.commit()"))
    for source in ("with self.conn: save()", "with get_conn(p) as c, c: save()", "sqlite3.connect(p)",
                   "async with conn: pass", "fn(conn.commit)", "conn.isolation_level = None",
                   "conn.autocommit = True", "SQL = '/* tag */ RELEASE x'\nc.execute(SQL)",
                   "c.execute('-- tag\\nROLLBACK')", "with one_tx(conn): await send()"):
        assert list(transaction_writers.problems(source)), source


class Interrupted(BaseException):
    """Even a writer which catches ordinary errors must unwind on interruption."""


class Interruptible(sqlite3.Connection):
    remaining = None
    inside = False

    def execute(self, sql, *args):
        if self.remaining is None or self.inside:
            return super().execute(sql, *args)
        # Triggers (including callbacks into Python) are part of the firing statement.
        before = self.total_changes
        self.inside = True
        try:
            cursor = super().execute(sql, *args)
        finally:
            self.inside = False
        if self.total_changes != before:
            self.remaining -= 1
            if not self.remaining:
                raise Interrupted(sql)
        return cursor

    def executemany(self, sql, rows):
        cursor = self.cursor()
        for row in rows:
            cursor = self.execute(sql, row)
        return cursor


@contextmanager
def interruptible_db(seed):
    image, ids = prepared_image(seed)
    rng = dice.current_rng()
    try:
        with closing(sqlite3.connect(":memory:", factory=Interruptible)) as conn:
            conn.row_factory = sqlite3.Row
            install_functions(conn)
            conn.deserialize(image)
            conn.execute("PRAGMA foreign_keys=ON")
            yield conn, ids
    finally:
        dice.set_rng(rng)


@pytest.fixture
def db():
    with interruptible_db(None) as (conn, _):
        yield conn


@pytest.fixture
def campaign_db():
    with interruptible_db(_campaigns) as pair:
        yield pair


def interrupt_each(db, press):
    assert not db.in_transaction
    original = db.serialize()
    step = 1
    while True:
        db.remaining = step
        try:
            result = press()
        except Interrupted:
            assert not db.in_transaction
            assert db.serialize() == original, step  # all tables, indexes and sequences
            step += 1
        else:
            assert step > 1 and db.remaining == 1
            assert not db.in_transaction
            return result
        finally:
            db.remaining = None


def ask(db, actor, cid, kind="console", channel=TABLE, **fields):
    with one_tx(db):
        return questions.ask(db, kind, {"data": {}}, "owner", user=actor, campaign=cid,
                             channel=channel, **fields)


def answer_once(db, key, actor, write, channel=TABLE):
    def press():
        with one_tx(db) as outer, questions.answering(outer, key, actor, channel, "yes") as tx:
            with using_connection(":memory:", tx):
                return write(tx)

    result = interrupt_each(db, press)
    assert questions.get(db, key)["status"] == "answered"
    done = db.serialize()
    with pytest.raises(InvalidState):
        press()
    assert db.serialize() == done
    return result


def tie(db, ada, erin, readings=(4, 5)):
    inv = InvestigatorService(db)
    pick = Pick(UNARMED, skill="brawl", damage="1D3+DB")
    inv.set_skill(ALICE, ada, "Brawl", 60)
    inv.set_skill(ERIN, erin, "Brawl", 60)
    d100(*readings)
    first = opposed.start(RollService(db), plan_check(db, ALICE, GUILD, TABLE, "Brawl"), ALICE,
                          guild_id=GUILD, channel_id=TABLE, pick=pick)
    opposed.answer(RollService(db), first.id, ERIN, lambda c: plan_check(c, ERIN, GUILD, TABLE, "Brawl"),
                   guild_id=GUILD, channel_id=TABLE, pick=pick)
    improvement.tick_from_roll(db, ALICE, first.id)
    pulp = PulpService(db)
    pulp.add_talent(ALICE, ada, "heavy_hitter", "pulp", "award")
    pulp.talent_spend(ALICE, "heavy_hitter", guild_id=GUILD, channel_id=TABLE, request_id="purchase")
    return first.id


def test_opposed_payment(campaign_db):
    db, (ada, _, cid, erin, _) = campaign_db
    first = tie(db, ada, erin)

    def spend(tx):
        result = opposed.spend_tie_luck(RollService(tx), first, ERIN, request_id="tie")
        questions.ask(tx, "swap", {"data": {}}, "owner", user=ERIN, roll=first)
        return result

    answer_once(db, ask(db, ERIN, cid), ERIN, spend)
    assert not improvement.is_ticked(db, ada, "brawl")
    assert InvestigatorService(db).get(ALICE, ada).luck == 50
    assert InvestigatorService(db).get(ERIN, erin).luck == 46


@pytest.mark.skipif(not HAVE_DISCORD, reason="Discord adapter")
def test_side_luck_refunds_heavy_hitter(campaign_db):
    import asyncio
    from apps.discord_bot.play.combat.combat_luck_views import open_luck

    db, (ada, _, _, erin, _) = campaign_db
    first = tie(db, ada, erin, (34, 45))
    inv = InvestigatorService(db)
    assert inv.get(ALICE, ada).luck == 40 and improvement.is_ticked(db, ada, "brawl")

    async def after(interaction, roll, follow):
        assert len(follow["opposed"]["hh_back"]) == 1

    async def press():
        opening = it(ERIN, TABLE)
        await open_luck(opening, ":memory:", first + 1, after)
        menu = opening.response.calls[0][2]["view"]
        await menu.option_buttons[0].callback(it(ERIN, TABLE))

    with using_connection(":memory:", db):
        asyncio.run(press())
    assert not improvement.is_ticked(db, ada, "brawl")
    assert inv.get(ALICE, ada).luck == 50
    assert inv.get(ERIN, erin).luck == 35


def test_failed_refund_only_undoes_refund(campaign_db):
    db, (ada, _, cid, erin, _) = campaign_db
    first = tie(db, ada, erin)
    db.execute(f"""CREATE TEMP TRIGGER decline BEFORE UPDATE OF luck ON coc_sheets
                   WHEN NEW.investigator_id={ada} BEGIN SELECT RAISE(ABORT,'declined'); END""")
    key = ask(db, ERIN, cid)
    before = db.serialize()

    def deny_undo(op, action, *_):
        if op == sqlite3.SQLITE_SAVEPOINT and action == "ROLLBACK":
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    db.set_authorizer(deny_undo)
    try:
        with pytest.raises(sqlite3.IntegrityError, match="declined"):
            with questions.answering(db, key, ERIN, TABLE, "yes") as tx:
                opposed.spend_tie_luck(RollService(tx), first, ERIN, request_id="tie")
    finally:
        db.set_authorizer(None)
    assert db.serialize() == before
    result = opposed.spend_tie_luck(RollService(db), first, ERIN, request_id="tie")
    assert result.hh_back[0]["failed"]
    assert InvestigatorService(db).get(ALICE, ada).luck == 40
    assert InvestigatorService(db).get(ERIN, erin).luck == 46
    assert db.execute("SELECT count(*) FROM pulp_events WHERE kind='talent_spend'").fetchone()[0] == 1


def test_end(campaign_db):
    db, (ada, _, cid, erin, other) = campaign_db
    pending = ask(db, ALICE, cid)
    answer_once(db, ask(db, KEEPER, cid, "campaign.end"), KEEPER, lambda tx: lifecycle.end(tx, KEEPER, cid))
    assert questions.get(db, pending)["status"] == "stale"
    assert not lifecycle.released(db, cid)
    assert lifecycle.released(db, other) == ["Bob"]


def test_selection(campaign_db):
    db, (ada, *_) = campaign_db
    svc = InvestigatorService(db)
    copy = svc.copy(ALICE, ada)
    before = svc.get(ALICE, ada).rev
    answer_once(db, ask(db, ALICE, None), ALICE, lambda tx: InvestigatorService(tx).select(ALICE, copy.id, GUILD))
    assert svc.active(ALICE, GUILD).id == copy.id
    assert svc.get(ALICE, ada).rev == before + 1


def test_creation(db):
    def create(tx):
        svc = InvestigatorService(tx)
        draft = svc.create(ALICE, "Test")
        svc.set_characteristics(ALICE, draft.id, FULL)
        return svc.finalize(ALICE, draft.id)

    assert answer_once(db, ask(db, ALICE, None), ALICE, create).status == "ready"
    assert db.execute("SELECT count(*) FROM investigators").fetchone()[0] == 2


def test_optional_archive_inside_answer(db):
    svc = InvestigatorService(db)
    hero = svc.create(ALICE, "Draft")
    svc.set_characteristics(ALICE, hero.id, FULL)
    svc.set_skill(ALICE, hero.id, "Listen", 55)
    key = ask(db, ALICE, None)
    for mode in ("ROLLBACK", "ABORT"):
        db.execute(f"""CREATE TEMP TRIGGER decline BEFORE INSERT ON investigator_skills
                       WHEN NEW.investigator_id <> {hero.id} BEGIN SELECT RAISE({mode},'copy failed'); END""")
        if mode == "ROLLBACK":
            with pytest.raises(sqlite3.IntegrityError, match="copy failed"):
                with questions.answering(db, key, ALICE, TABLE, "yes") as tx:
                    InvestigatorService(tx).finalize(ALICE, hero.id)
            assert questions.get(db, key)["status"] == "open"
            assert svc.get(ALICE, hero.id).status == "draft"
            db.execute("DROP TRIGGER decline")
        else:
            with questions.answering(db, key, ALICE, TABLE, "yes") as tx:
                writer = InvestigatorService(tx)
                writer.finalize(ALICE, hero.id)
                assert writer.finish_copy is False
            assert questions.get(db, key)["status"] == "answered"
            assert svc.get(ALICE, hero.id).status == "ready"
            assert db.execute("SELECT count(*) FROM investigators").fetchone()[0] == 1


def test_adjust_and_revert(campaign_db):
    db, (ada, _, cid, *_) = campaign_db
    answer_once(db, ask(db, KEEPER, cid), KEEPER, lambda tx: CampaignService(tx).adjust(
        KEEPER, cid, ada, {"hp": 20, "mp": 5}, confirmed=True))
    assert InvestigatorService(db).get(ALICE, ada).hp == 20
    event = db.execute("SELECT max(event_id) FROM campaign_events WHERE field='mp'").fetchone()[0]
    answer_once(db, ask(db, KEEPER, cid), KEEPER, lambda tx: CampaignService(tx).revert(KEEPER, cid, event))
    assert InvestigatorService(db).get(ALICE, ada).mp == 9


def test_recovery(campaign_db):
    db, (ada, _, cid, erin, _) = campaign_db
    answer_once(db, ask(db, KEEPER, cid), KEEPER, lambda tx: PulpService(tx).recover_luck_campaign(
        KEEPER, cid, SeqRandom([2] * 30), request_id="recover"))
    assert all(InvestigatorService(db).get(user, iid).luck > 50 for user, iid in [(ALICE, ada), (ERIN, erin)])


def test_roll_and_luck(campaign_db):
    db, (ada, _, cid, *_) = campaign_db
    InvestigatorService(db).set_skill(ALICE, ada, "Listen", 60)

    def roll(tx):
        d100(65)
        return run_check(":memory:", ALICE, GUILD, TABLE, CheckArgs("Listen"), "en", "check")[1].roll

    first = answer_once(db, ask(db, ALICE, cid), ALICE, roll)
    answer_once(db, ask(db, ALICE, cid), ALICE,
                lambda tx: RollService(tx).spend_luck(ALICE, first.id, "regular", request_id="spend"))
    assert InvestigatorService(db).get(ALICE, ada).luck == 45


def settle_luck(db, cid, actor, channel, roll):
    interaction = it(actor, channel)

    def write(tx):
        dice.set_rng(SeqRandom([2, 3]))
        spent = RollService(tx).spend_luck(actor, roll.id, "regular", request_id=interaction.id)
        return settle_change(tx, interaction, ":memory:", spent.roll, judged.LUCK, "en", None)

    return answer_once(db, ask(db, actor, cid, channel=channel), actor, write, channel)


@pytest.mark.skipif(not HAVE_DISCORD, reason="Discord adapter")
def test_recovery_luck(campaign_db):
    db, (_, bob, _, _, lamp) = campaign_db
    store_rules(db, lamp, KEEPER, luck_spending=True)
    CampaignService(db).adjust(KEEPER, lamp, bob, {"hp": 6}, confirmed=True)
    post = wounds.post_recovery(db, KEEPER, lamp)

    def recover(tx):
        d100(60)
        roll = RollService(tx).roll_check(plan_check(tx, BOB, GUILD, LAMP_CH, "CON"), BOB,
                                          guild_id=GUILD, channel_id=LAMP_CH)
        wounds.roll_recovery(tx, BOB, lamp, post.event, bob, 0, roll=roll)
        return roll

    roll = answer_once(db, ask(db, BOB, lamp, channel=LAMP_CH), BOB, recover, LAMP_CH)
    settle_luck(db, lamp, BOB, LAMP_CH, roll)
    hero = InvestigatorService(db).get(BOB, bob)
    assert (hero.luck, hero.hp) == (45, 8)


@pytest.mark.skipif(not HAVE_DISCORD, reason="Discord adapter")
def test_psychic_luck(campaign_db):
    db, (ada, _, cid, *_) = campaign_db
    with db:
        db.execute("INSERT INTO investigator_talents(investigator_id,talent_key,kind,source,note) "
                   "VALUES (?, 'psychic_power', 'pulp', 'award', 'divination')", (ada,))
    InvestigatorService(db).set_skill(ALICE, ada, "Divination", 50)
    CampaignService(db).adjust(KEEPER, cid, ada, {"mp": 2}, confirmed=True)
    d100(30)
    power = RollService(db).roll_check(plan_check(db, ALICE, GUILD, TABLE, "Divination"), ALICE,
                                      guild_id=GUILD, channel_id=TABLE)

    def pay(tx):
        dice.set_rng(SeqRandom([6]))
        psychic.pay(tx, ALICE, GUILD, TABLE, power.id)

    def settle(tx):
        d100(60)
        roll = RollService(tx).roll_check(plan_check(tx, ALICE, GUILD, TABLE, "CON"), ALICE,
                                          guild_id=GUILD, channel_id=TABLE)
        psychic.settle(tx, ALICE, GUILD, TABLE, power.id, roll)
        return roll

    answer_once(db, ask(db, ALICE, cid), ALICE, pay)
    roll = answer_once(db, ask(db, ALICE, cid), ALICE, settle)
    settle_luck(db, cid, ALICE, TABLE, roll)
    hero = InvestigatorService(db).get(ALICE, ada)
    assert (hero.luck, hero.hp, hero.mp) == (45, 20, 0)
    assert psychic.stored(db, power.id).con == psychic.PASSED


def test_push(campaign_db):
    db, (ada, _, cid, *_) = campaign_db
    d100(80)
    first = RollService(db).roll_check(plan_check(db, ALICE, GUILD, TABLE, "Listen"), ALICE,
                                       guild_id=GUILD, channel_id=TABLE)

    def again(tx):
        d100(10)
        return push.push(RollService(tx), ALICE, first.id, "Listen from the hallway")

    answer_once(db, ask(db, ALICE, cid), ALICE, again)
    assert RollService(db)._get(first.id).pushed_by


def test_opposed_and_tick(campaign_db):
    db, (ada, _, cid, *_) = campaign_db

    def challenge(tx):
        d100(10)
        return opposed.start(RollService(tx), plan_check(tx, ALICE, GUILD, TABLE, "Listen"),
                             ALICE, guild_id=GUILD, channel_id=TABLE)

    first = answer_once(db, ask(db, ALICE, cid), ALICE, challenge)

    def respond(tx):
        d100(80)
        return opposed.answer(RollService(tx), first.id, ERIN, lambda c: plan_check(c, ERIN, GUILD, TABLE, "Listen"),
                              guild_id=GUILD, channel_id=TABLE)

    answer_once(db, ask(db, ERIN, cid), ERIN, respond)
    answer_once(db, ask(db, ALICE, cid), ALICE, lambda tx: improvement.tick_from_roll(tx, ALICE, first.id))
    assert improvement.is_ticked(db, ada, "listen")


def test_day_and_rest(campaign_db):
    db, (ada, _, cid, *_) = campaign_db
    CampaignService(db).adjust(KEEPER, cid, ada, {"hp": 18}, confirmed=True)
    answer_once(db, ask(db, KEEPER, cid), KEEPER, lambda tx: sanity_day.begin_day(tx, KEEPER, cid))
    answer_once(db, ask(db, KEEPER, cid), KEEPER, lambda tx: wounds.day_rest(tx, KEEPER, cid))
    assert InvestigatorService(db).get(ALICE, ada).hp > 18


def test_shots(campaign_db):
    db, (ada, _, cid, *_) = campaign_db
    pick = from_list(weapon_list.get("revolver_38"), "pulp", "en")
    args = CheckArgs("Handgun", shots=2, pick=pick)

    def fire(tx):
        dice.set_rng(SeqRandom([1] * 20))
        return shots_roll(tx, ALICE, GUILD, TABLE, args, "en", "shots")

    answer_once(db, ask(db, ALICE, cid), ALICE, fire)
    assert db.execute("SELECT count(*) FROM rolls").fetchone()[0] == 2


@pytest.mark.skipif(not HAVE_DISCORD, reason="Discord adapter")
def test_volley_luck(campaign_db):
    db, (ada, _, cid, *_) = campaign_db
    InvestigatorService(db).set_skill(ALICE, ada, "Submachine Gun", 60)
    args = CheckArgs("Submachine Gun", bullets=3, pick=from_list(weapon_list.get("mp18"), "pulp", "en"))

    def fire(tx):
        d100(65)
        return auto_fire_roll(tx, ALICE, GUILD, TABLE, args, "en", "volley")[0]

    damage = answer_once(db, ask(db, ALICE, cid), ALICE, fire)
    roll = RollService(db)._get(damage.roll_id)
    combat = settle_luck(db, cid, ALICE, TABLE, roll)[-1]
    assert combat["set"]["rolled"]
    assert InvestigatorService(db).get(ALICE, ada).luck == 45


def test_occupation_and_no_op(db):
    inv = InvestigatorService(db).create(ALICE, "Draft", "pulp")
    InvestigatorService(db).set_characteristics(ALICE, inv.id, FULL)

    def choose(tx):
        svc = CreationService(tx)
        first = svc.set_occupation(ALICE, inv.id, "pulp_archaeologist")
        svc.set_occupation(ALICE, inv.id, "pulp_archaeologist")
        assert svc.investigators.get(ALICE, inv.id).rev == first.rev
        svc.set_pick(ALICE, inv.id, 7, 0, "astronomy")
        svc.allocate(ALICE, inv.id, "archaeology", occupation_points=30)

    answer_once(db, ask(db, ALICE, None), ALICE, choose)
    assert db.execute("SELECT occupation_points FROM investigator_skill_points WHERE investigator_id=? "
                      "AND skill_key='archaeology'", (inv.id,)).fetchone()[0] == 30


def test_dry_and_raw_ownership(campaign_db):
    db, (ada, _, cid, *_) = campaign_db
    original = db.serialize()
    db.execute("BEGIN IMMEDIATE")
    key = ask(db, ALICE, cid)
    with one_tx(db) as outer:
        with one_tx(outer, dry=True) as preview, states_std.rulings(preview, cid, ada, ()):
            CampaignService(preview).leave(ALICE, cid)
            InvestigatorService(preview).set_skill(ALICE, ada, "Listen", 70)
        assert not hasattr(outer, "zero_rulings")
        assert "Ada" in lifecycle.released(db, cid)
        assert questions.get(db, key)
    db.rollback()
    assert db.serialize() == original


@pytest.mark.parametrize("route", ["cursor", "executemany"])
def test_no_new_transaction_after_rollback(db, route):
    db.execute("CREATE TEMP TABLE sample (n INTEGER PRIMARY KEY)")
    with pytest.raises(RuntimeError, match="Transaction ended"):
        with one_tx(db) as tx:
            tx.execute("INSERT INTO sample VALUES (1)")
            with pytest.raises(sqlite3.IntegrityError):
                tx.execute("INSERT OR ROLLBACK INTO sample VALUES (1)")
            if route == "cursor":
                tx.cursor().execute("INSERT INTO sample VALUES (2)")
            else:
                tx.executemany("INSERT INTO sample VALUES (?)", [(2,)])
            pytest.fail("Write accepted after rollback")
    assert not db.in_transaction
    assert not db.execute("SELECT * FROM sample").fetchall()


def test_transaction_boundaries():
    class Broken(sqlite3.Connection):
        fault = None

        def execute(self, sql, *args):
            result = super().execute(sql, *args)
            if self.fault and sql.startswith(self.fault):
                raise Interrupted(sql)
            return result

    with closing(sqlite3.connect(":memory:", factory=Broken)) as conn:
        conn.execute("CREATE TABLE sample (n)")
        for conn.fault in ("BEGIN", "RELEASE"):
            with pytest.raises(Interrupted, match=conn.fault):
                with one_tx(conn) as outer, one_tx(outer) as inner, one_tx(inner):
                    conn.execute("INSERT INTO sample VALUES (1)")
            assert not conn.in_transaction
            assert not conn.execute("SELECT * FROM sample").fetchall()
        if hasattr(conn, "autocommit"):
            conn.autocommit = True
            with pytest.raises(ValueError, match="autocommit"):
                with one_tx(conn, dry=True):
                    pass
    with tempfile.TemporaryDirectory() as directory:
        with pytest.raises(RuntimeError, match="unfinished"):
            with get_conn(Path(directory) / "sample.db") as conn:
                conn.execute("CREATE TABLE sample (n)")
                conn.execute("INSERT INTO sample VALUES (0)")
                with one_tx(conn):
                    conn.execute("INSERT INTO sample VALUES (1)")
        with get_conn(Path(directory) / "sample.db") as conn:
            assert not conn.execute("SELECT * FROM sample").fetchall()
