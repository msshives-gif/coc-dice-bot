"""Transfers across a restart, and player actions that outlive a public post."""
import asyncio
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import json
import random
import re
from pathlib import Path
import sys
import time

from engine import instance
from engine.errors import InvalidState, NotFound
from engine.storage import questions
from engine.table import housekeeping, recovery, transfer
from engine.text.i18n import stored_time
from tests import early, test_campaign_investigators as play
from tests.helpers import fresh_db
from tests import test_keeper_adjust as table

ROOT = Path(__file__).resolve().parents[1]


def test_deadline_required():
    import pytest
    with pytest.raises(TypeError):
        recovery.Item("hit", 1, settler="gm", control="Decline", code="give_match")
    with pytest.raises(TypeError):
        housekeeping.Policy(blockers=("unclassified",))
    for role, control in (("wait", "expiry"), ("gm", ""), ("", "Decline")):
        with pytest.raises(ValueError):
            recovery.Item("hit", 1, recovery.NEVER, role, control, "give_match", "hit")


def test_deadlines_at_the_writers():
    import pytest
    from engine.table import attack_prompts, journal, prompts, test_sets
    from engine.table.records import Action, Request

    req = Request("1", "101", "501", Action("roll", 1, contest="open"))
    tx = SimpleNamespace(_journal_request=req)
    with pytest.raises(journal.InvalidContest):
        journal.Journal(tx, req, 100, 1).open_contest(1, None)
    with pytest.raises(journal.JournalError, match="deadline"):
        test_sets.TestSet(None, None, None).join(1, 1)
    for until in (None, "42", True):
        with pytest.raises(ValueError, match="deadline"):
            prompts.remember(None, SimpleNamespace(until=until), None)
        with pytest.raises(ValueError, match="deadline"):
            attack_prompts.open_prompt(None, "action", dict(until=until), "101", 1, None, "501")


class CampaignControlTests(table.KeeperAdjustBase):
    def setUp(self):
        from tests.test_psychic_power_costs import psychic_campaigns
        super().setUp(seed=psychic_campaigns)

    def test_help_uses_the_published_join_option(self):
        from engine.discord import help, recovery

        def campaigns():
            it = self.it(table.ALICE, table.TABLE)
            it.client = self.bot
            it.data = {"component_type": 3, "values": ["campaigns"]}
            custom = help.PREFIX + "m"
            self.arun(recovery.route(custom).answer(it, custom))
            return it.response.calls[0][2]["embed"].description

        self.assertIn("/campaign join investigator:", campaigns())
        enabled = {str(table.GUILD): ("coc", "im")}
        with patch.multiple(self.bot, create=True, server_games=enabled, started={"coc", "im"}, failed=set()):
            self.assertIn("/campaign join character:", campaigns())

            # Read the actual invitation in an unlinked channel and submit its two
            # numbers as printed. The investigator and campaign are different records.
            from cocbot.campaigns.service import CampaignService
            svc = CampaignService(self.reader)
            svc.invite(table.KEEPER, self.lamp, table.DORA)
            empty = self.it(table.DORA, table.LAMP_CH)
            empty.client = self.bot
            self.arun(self.bot.tree.get_command("help").callback(empty))
            before = empty.response.calls[0][2]["embed"].description
            self.assertIn(f"/character create campaign:{self.lamp}", before)
            self.assertNotRegex(before, r"/campaign join [^`]*character:\d+")
            svc.leave(table.BOB, self.lamp)
            svc.invite(table.KEEPER, self.lamp, table.BOB)
            start = self.it(table.BOB, table.LOUNGE)
            start.client = self.bot
            self.arun(self.bot.tree.get_command("help").callback(start))
            body = start.response.calls[0][2]["embed"].description
            route, = re.findall(r"/campaign join character:(\d+) campaign:(\d+)", body)
            self.assertNotEqual(*route)
            join = self.it(table.BOB, table.LOUNGE)
            join.client = self.bot
            self.arun(self.campaign_cog.join.callback(self.campaign_cog, join, *route))
            self.assertEqual(svc.seat(self.lamp, table.BOB).character_id, self.bob_id)

    def test_settle_cost_before_archiving(self):
        from apps.discord_bot.play.rolls.roll_views import roll_view
        from apps.discord_bot.recovery.question_recovery import recover
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        from cocbot.rolls.service import RollService
        from tests.test_psychic_power_costs import PsychicPowerCostsTests

        owner = table.ALICE
        investigators = InvestigatorService(self.reader)
        self.put(mp=2)
        power = PsychicPowerCostsTests.check(self, "Divination", 30)
        table.play.feed(6)
        con = PsychicPowerCostsTests.press(self, power.psychic_button).response.calls[0][2]["view"].con_button
        work = housekeeping.inspect(self.reader, self.ada_id, str(owner), int(time.time()))
        assert any(con.label in refusal for refusal in work.blocks), work.blocks
        table.play.feed(0, 1)
        PsychicPowerCostsTests.press(self, con)
        CampaignService(self.reader).leave(owner, self.cid)
        investigators.select(owner, self.ada_id, everywhere=True)
        investigators.set_skill(owner, self.ada_id, "First Aid", 60)
        aid = PsychicPowerCostsTests.check(self, "First Aid", 30, table.LOUNGE)
        notices = []
        assert investigators.archive(owner, self.ada_id, notices=notices).is_archived
        assert "Heal on #3" in notices[0], notices

        def check_closed(button, expected):
            press = PsychicPowerCostsTests.press(self, button, channel=table.LOUNGE)
            assert expected in table.play.text_of(press.response.calls[0])
            custom = f"question:{button.question.question_id}:0"
            view, reason = recover(self.db, owner, table.LOUNGE, "en", custom=custom)
            assert view is None and expected in reason

        for restored in (False, True):
            if restored:
                investigators.restore(owner, self.ada_id)
                investigators.select(owner, self.ada_id, everywhere=True)
            check_closed(aid.heal_button, "Archiving this sheet ended")

        # Archive closes the other copy and forfeits Tick, but the healing stands.
        self.put(hp=10)
        aid = PsychicPowerCostsTests.check(self, "First Aid", 30, table.LOUNGE)

        async def copy():
            roll = RollService(self.reader)._get(aid.roll_id)
            return roll_view(self.db, roll, "Ada", "en")

        second = self.arun(copy())
        table.play.feed(2)
        PsychicPowerCostsTests.press(self, aid.heal_button, channel=table.LOUNGE)
        notices = []
        investigators.archive(owner, self.ada_id, notices=notices)
        assert "Tick" in notices[0] and "Heal" not in notices[0]
        investigators.restore(owner, self.ada_id)
        investigators.select(owner, self.ada_id, everywhere=True)
        check_closed(second.heal_button, "healing was given already")


class TransferTests(play.Base):
    def test_give_off(self):
        from tests.housekeeping_kinds import check_give_switch
        asyncio.run(check_give_switch(self.conn, ":memory:", self.ada.id, play.ALICE))

    def test_question_kinds(self):
        from tests.housekeeping_kinds import check_kinds
        from cocbot.campaigns import questions as store

        db, n, owner = self.conn, self.ada.id, play.ALICE
        check_kinds(db, "coc", n, owner)
        self.camps.leave(owner, self.camp.id)
        for kind in ("personal.heal", "wound", "preview", "roll.effect", "table"):
            store.ask(db, kind, {}, "opener", user=owner, investigator=n)
        keeper = store.ask(db, "table", {}, "keeper", user=owner, investigator=n)
        db.commit()
        plan = transfer.plan(db, n, owner, "404", int(time.time()))
        assert isinstance(plan, transfer.Plan), plan
        assert "personal.heal" in plan.receipt("en", preview=True)
        assert self.inv.archive(owner, n).is_archived
        assert all(not questions.is_open(db, k) for k, _ in plan.closes)
        assert questions.is_open(db, keeper)

    def test_imported_contest_without_a_stored_deadline(self):
        from cocbot.campaigns.checks import plan_check
        from cocbot.rolls import opposed
        from cocbot.rolls.service import RollService

        db, n, owner = self.conn, self.ada.id, play.ALICE
        play.d100(48)
        check = plan_check(db, owner, play.GUILD, play.CH, "STR")
        opposed.start(RollService(db), check, owner, guild_id=play.GUILD, channel_id=play.CH)
        deadline, = db.execute("SELECT until FROM contests").fetchone()
        # Present the imported shape to readers without changing the immutable origin.
        db.execute("CREATE TEMP VIEW contests AS SELECT contest_id,version,state,first_test_id,second_test_id,"
                   "starter,channel,may,NULL AS until,first_post,second_post,'import' AS origin FROM main.contests")
        work = housekeeping.inspect(db, n, owner, deadline)
        assert any(i.kind == "contest" and i.until == deadline for i in work.items)
        assert not housekeeping.inspect(db, n, owner, deadline + 1).blocks
        assert isinstance(transfer.plan(db, n, owner, "404", deadline + 1), transfer.Plan)

    def test_player_windows(self):
        from cocbot.campaigns.checks import plan_check
        from cocbot.rolls.service import RollService
        from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
        from engine.text.i18n import utc_epoch

        db, n, owner = self.conn, self.ada.id, play.ALICE
        for talent, note in (("psychic_power", "divination"), ("power_lifter", "")):
            db.execute("INSERT INTO investigator_talents (investigator_id,talent_key,kind,source,note) "
                       "VALUES (?,?,'pulp','award',?)", (n, talent, note))
        db.commit()
        self.inv.set_skill(owner, n, "Divination", 50)
        for subject, face, expected in (("STR", 62, {"luck", "push", "talent"}),
                                        ("Divination", 30, {"cost", "tick"})):
            play.d100(face)
            check = plan_check(db, owner, play.GUILD, play.CH, subject)
            roll = RollService(db).roll_check(check, owner, guild_id=play.GUILD, channel_id=play.CH)
            deadline = int(utc_epoch(roll.created_at)) + LUCK_WINDOW_SECONDS
            items = housekeeping.inspect(db, n, owner, deadline).items
            assert expected <= {item.kind for item in items if item.record == roll.id}, items
            assert all(f"<t:{deadline}:" in item.refusal for item in items)
            assert isinstance(transfer.plan(db, n, owner, "404", deadline + 1), transfer.Plan)
            assert not housekeeping.inspect(db, n, owner, deadline + 1).blocks
        self.camps.leave(owner, self.camp.id)
        with patch("time.time", return_value=deadline + 1):
            assert self.inv.archive(owner, n).is_archived

    def test_personal_roll_controls_end_at_archive(self):
        from cocbot import combat_damage, combat_pick
        from cocbot.campaigns.checks import plan_check
        from cocbot.pulp import psychic
        from cocbot.rolls import improvement, push
        from cocbot.rolls.service import RollService

        db, n, owner = self.conn, self.ada.id, play.ALICE
        self.camps.leave(owner, self.camp.id)
        for talent, note in (("psychic_power", "divination"), ("power_lifter", "")):
            db.execute("INSERT INTO investigator_talents (investigator_id,talent_key,kind,source,note) "
                       "VALUES (?,?,'pulp','award',?)", (n, talent, note))
        db.commit()
        self.inv.set_skill(owner, n, "Divination", 50)
        svc = RollService(db)
        for subject, face, labels in (("STR", 62, ("Luck", "Push", "Talent choice")),
                                      ("Divination", 30, ("Optional psychic cost", "Tick")),
                                      ("Brawl", 5, ("Unrolled damage",))):
            play.d100(face)
            plan = plan_check(db, owner, play.GUILD, "999", subject)
            pick = combat_pick.resolve(db, plan, "Unarmed") if subject == "Brawl" else None
            roll = svc.roll_check(plan, owner, guild_id=play.GUILD, channel_id="999", pick=pick)
            assert not isinstance(transfer.plan(db, n, owner, "404", int(time.time())), transfer.Plan)
            notices = []
            self.inv.archive(owner, n, notices=notices)
            assert all(f"{word} on #{roll.shown}" in notices[0] for word in labels), notices
            self.inv.restore(owner, n)
            self.inv.select(owner, n, everywhere=True)
            assert not housekeeping.inspect(db, n, owner, int(time.time())).blocks
            with self.assertRaisesRegex(InvalidState, "Archiving"):
                if subject == "STR":
                    assert not svc.luck_status(owner, roll.id).eligible
                    push.push(svc, owner, roll.id, "Try again")
                elif subject == "Divination":
                    assert not psychic.offer(db, roll)
                    improvement.tick_from_roll(db, owner, roll.id)
                else:
                    combat_damage.roll_damage(db, owner, roll.id, combat_damage.PICK_KEY)

    def test_hit_and_luck_are_not_inheritable(self):
        from cocbot import combat_damage, combat_pick
        from cocbot.campaigns import standing
        from cocbot.campaigns.checks import plan_check
        from cocbot.rolls.service import RollService

        db, owner, receiver = self.conn, play.ALICE, "404"
        svc = RollService(db)

        def refusal():
            return transfer.plan(db, self.ada.id, owner, receiver, int(time.time())).code

        play.d100(62)
        check = plan_check(db, owner, play.GUILD, play.CH, "STR")
        roll = svc.roll_check(check, owner, guild_id=play.GUILD, channel_id=play.CH)
        assert refusal() == "give_window"
        play.d100(5)
        check = plan_check(db, owner, play.GUILD, play.CH, "Brawl")
        hit = svc.roll_check(check, owner, guild_id=play.GUILD, channel_id=play.CH,
                             pick=combat_pick.resolve(db, check, "Unarmed"))
        assert refusal() == "give_damage"
        damage = next(i for i in housekeeping.inspect(db, self.ada.id, owner, int(time.time())).items
                      if i.kind == "damage")
        assert "rolls" in damage.refusal
        assert not housekeeping.inspect(db, self.ada.id, owner, damage.until + 1).blocks
        errors, _ = transfer.host_move(":memory:", db, self.ada.id, receiver, close=True, abandon=True)
        assert any(e.code == "give_damage" for e in errors)
        with patch("time.time", return_value=time.time() + 25 * 3600):
            assert isinstance(transfer.plan(db, self.ada.id, owner, receiver, int(time.time())), transfer.Plan)
        play.d100(5)
        personal = plan_check(db, owner, play.GUILD, "999", "Brawl")
        svc.roll_check(personal, owner, guild_id=play.GUILD, channel_id="999",
                       pick=combat_pick.resolve(db, personal, "Unarmed"))
        from engine.storage.one_tx import one_tx
        with one_tx(db, dry=True) as tx, patch("time.time", return_value=time.time() + 25 * 3600):
            errors, receipt = transfer.host_move(":memory:", tx, self.ada.id, receiver, close=True)
            assert not errors and receipt["review_old_damage"] == 1
        # Exercise the write guard independently of the planning refusal.
        db.execute("UPDATE characters SET owner=? WHERE character_id=?", (receiver, self.ada.id))
        db.commit()
        assert standing.may_roll_damage(db, hit, play.KEEPER)
        with self.assertRaises(NotFound):
            combat_damage.roll_damage(db, owner, hit.id, combat_damage.PICK_KEY)
        with self.assertRaises(InvalidState):
            svc.spend_luck(owner, roll.id, "regular")

    def test_membership_in_a_linked_server(self):
        from engine.discord import transfer as screen
        from engine.storage.connection import using_connection

        path, n, old, receiver = ":memory:", self.ada.id, play.ALICE, "404"
        other = 99
        member = SimpleNamespace(id=404, bot=False, guild=SimpleNamespace(id=other))
        guild = SimpleNamespace(fetch_member=AsyncMock(return_value=member))
        client = SimpleNamespace(get_guild={play.GUILD: guild}.get)
        from dataclasses import replace
        from engine import config
        enabled = replace(config.settings_for(config.current()), DISCORD_GIVE=True)
        with patch.dict(config._settings, coc=enabled), using_connection(path, self.conn):
            denied = transfer.issue(path, n, old, receiver, other, play.CH2)
            assert denied.why.code == "give_link_member"
            verified = asyncio.run(screen.linked_membership(SimpleNamespace(client=client), path, n, old, other, member))
            guild.fetch_member.assert_awaited_once_with(404)
            key = transfer.issue(path, n, old, receiver, other, play.CH2, verified=verified).detail

            def press(choice, proof=None):
                return transfer.answer(path, key, receiver, str(play.CH2), choice, "42", "en", verified=proof)

            assert press("accept").why.code == "give_link_member"
            confirm = press("accept", verified).detail.code()
            assert press(confirm).why.code == "give_link_member"
            self.conn.execute("UPDATE campaign_links SET guild_id='77' WHERE campaign_id=?", (self.camp.id,))
            self.conn.commit()
            assert press(confirm, verified).why.code == "give_link_member"
            assert press(confirm, "77").status == "done"

    def test_signed_notices_survive_both_private_failures(self):
        from engine.discord import transfer as screen
        from engine.table.records import Outcome, Post

        plan = transfer.plan(self.conn, self.ada.id, play.ALICE, "404", int(time.time()))
        assert "global" not in plan.receipt("en", preview=True)
        post = Post("Moved", self.camp.id, ("551", "552"), notify=(play.ALICE, play.KEEPER))
        result = Outcome("done", detail=plan, announcements=(post,))
        ask = SimpleNamespace(key=1, user="404", snapshot=dict(owner=play.ALICE, guild="50"), status="open")
        dm = AsyncMock(side_effect=RuntimeError("DM failed"))
        it = SimpleNamespace(user=SimpleNamespace(id=404), channel_id=501, id=40,
                             client=SimpleNamespace(get_user=lambda uid: SimpleNamespace(send=dm)))
        reply = AsyncMock(side_effect=OSError)
        publish = AsyncMock(side_effect=[OSError, True])
        replies = SimpleNamespace(private=reply, split_message=screen.replies.split_message)
        with (patch.object(screen, "replies", replies),
              patch.object(screen, "post_views", SimpleNamespace(publish=publish)),
              self.assertRaises(OSError)):
            asyncio.run(screen.deliver(it, None, ask, result, "en", ""))
        dm.assert_awaited_once()
        reply.assert_awaited_once()
        assert [call.args[3] for call in publish.await_args_list] == [("551",), ("552",)]
        assert all(call.kwargs["notify"] == post.notify for call in publish.await_args_list)

    def test_clear_first_denial_only_for_this_seat(self):
        from engine.table.housekeeping import clear_request

        db, cid, n = self.conn, self.camp.id, self.ada.id
        self.camps.leave(play.ALICE, cid)
        db.execute("UPDATE campaign_people SET status='requested', pending_character_id=? "
                   "WHERE user_id=? AND campaign_id=?", (n, play.ALICE, cid))
        for user in (play.ALICE, "404"):
            questions.ask(db, "console", json.dumps(dict(data=dict(deny=user))), "actor",
                          user=play.KEEPER, campaign=cid, character=n)
        clear_request(db, cid, play.ALICE, n)
        assert [s for s, in db.execute("SELECT status FROM question_records WHERE kind='console' "
                                      "ORDER BY question_id")] == ["stale", "open"]


def test_host_move(tmp_path, monkeypatch):
    from cocbot.characters.service import InvestigatorService
    from cocbot.campaigns.service import CampaignService

    path = tmp_path / "game.sqlite3"
    monkeypatch.setenv("BOT_LOCK_DIR", str(tmp_path))
    with closing(fresh_db(str(path))) as db:
        inv = InvestigatorService(db)
        n = inv.create("101", "Quartz", ruleset="pulp").id
        inv.set_characteristics("101", n, play.FULL)
        inv.finalize("101", n)
        camps = CampaignService(db)
        cid = camps.create("303", "Quay", channel_id=501, guild_id=50).id
        camps.set_rules("303", cid, ruleset="pulp")
        db.execute("INSERT INTO investigator_talents (investigator_id,talent_key,kind,source,note) "
                   "VALUES (?, 'psychic_power','pulp','award','divination')", (n,))
        db.commit()
        inv.set_skill("101", n, "Divination", 50)
        camps.invite("303", cid, "101")
        camps.join("101", cid, n)
        q = questions.ask(db, "tick", "{}", "actor", user="101", character=n)
        db.commit()
        from engine.storage.one_tx import one_tx
        with one_tx(db, dry=True) as tx:
            errors, counts = transfer.host_move(path, tx, n, "202")
            assert errors[0].code == "give_operator_close" and counts["closed"] == 1
            questions.ask(tx, "future.action", "{}", "actor", user="101", character=n)
            errors, _ = transfer.host_move(path, tx, n, "202", close=True, abandon=True)
            assert errors[0].code == "give_block"

        from cocbot.db import roll_details
        from cocbot.pulp import psychic
        from cocbot.rolls.service import RollService
        from cocbot.campaigns.checks import plan_check
        from dataclasses import asdict
        from cocbot.rolls.rules import LUCK_WINDOW_SECONDS

        deadline = int(time.time()) - 60
        try:
            play.d100(5)
            check = plan_check(db, "101", "50", "501", "Divination")
            start = deadline - LUCK_WINDOW_SECONDS
            stamp = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(start))
            with patch("time.time", return_value=start), patch("engine.table.test_sets._stamp", return_value=stamp):
                roll = RollService(db).roll_check(check, "101", guild_id="50", channel_id="501")
        finally:
            play.dice.set_rng(random.Random())
        payment = psychic.Payment(roll.id, "101", n, "Quartz", cid, "divination", "6", (), 0, 6, 2, 2,
                                  roll.created_at, con=psychic.PENDING, hp_part=4)
        assert roll_details.record_cost(db, roll.id, json.dumps(asdict(payment)))
        db.commit()
        with patch("time.time", return_value=deadline), one_tx(db, dry=True) as tx:
            errors, _ = transfer.host_move(path, tx, n, "202", close=True, abandon=True)
            item = next(i for i in errors if i.kind == "psychic")
            assert item.until == deadline and "Pay the cost (6 MP)" in item.refusal
        assert not housekeeping.inspect(db, n, "101", deadline + 1).blocks
        assert isinstance(transfer.plan(db, n, "101", "202", deadline + 1), transfer.Plan)

    def run(*opts):
        return early.run([sys.executable, "-I", "-B", "-X", "utf8", "scripts/move_character.py",
                          "--game", "coc", "--db", str(path), "--character", str(n), "--to", "202", *opts],
                         cwd=ROOT, timeout=30)

    with instance.hold(path, "test", ROOT, database=True):
        assert "in use" in run("--close-open-work").stderr
    rehearsal = run("--dry-run", "--close-open-work")
    assert rehearsal.returncode == 0 and "abandoned_psychic" not in rehearsal.stdout, rehearsal.stderr
    from engine.storage.connection import connect
    with closing(connect(path)) as db:
        assert db.execute("SELECT owner FROM characters WHERE character_id=?", (n,)).fetchone()[0] == "101"
        assert psychic.stored(db, roll.id).pending
        result = run("--close-open-work")
        assert result.returncode == 0, result.stderr
        assert "closed=1" in result.stdout and "Quartz" not in result.stdout and "101" not in result.stdout
        assert db.execute("SELECT user_id FROM campaign_cast WHERE character_id=?", (n,)).fetchone()[0] == "202"
        assert db.execute("SELECT status FROM question_records WHERE question_id=?", (q,)).fetchone()[0] == "stale"
        actor, when = db.execute("SELECT actor,created_at FROM events WHERE kind='sheet.transfer' "
                                 "AND campaign_id=?", (cid,)).fetchone()
        paid = psychic.stored(db, roll.id)
        assert paid.pending and paid.spent == 0
        assert actor == "host" and stored_time(when) is not None

    from cocbot.ui.keeper_text import event_line
    with closing(connect(path)) as db:
        event = next(event for event in CampaignService(db).history("303", cid) if event.kind == "sheet.transfer")
        shown = event_line(event, "en")
        assert "abandoned" not in shown, shown
        assert "Host" in shown and "<@101>" in shown and "<@202>" in shown


def _drafts(env):
    tmp_path = early.folder()
    env["BOT_LOCK_DIR"] = str(tmp_path)
    script = [sys.executable, "-I", "-B", "-X", "utf8", "tests/housekeeping_drafts.py"]
    made = early.run([*script, str(tmp_path)], cwd=ROOT, env=env, timeout=30)
    assert made.returncode == 0, made.stderr
    path = str(tmp_path / "mosh-data" / "local.db")
    cli = [*script, "--game", "mosh", "--db", path, "--character", made.stdout.strip(), "--to", "202"]
    denied = early.run(cli, cwd=ROOT, env=env, timeout=30)
    assert denied.returncode == 1 and "1 x panic" in denied.stderr, denied.stderr
    moved = early.run([*cli, "--abandon-open-work"], cwd=ROOT, env=env, timeout=30)
    assert moved.returncode == 0 and "abandoned_panic=1" in moved.stdout, moved.stderr
    assert "abandoned_sealed=1" in moved.stdout
    result = early.run([*script, "resume", path], cwd=ROOT, env=env, timeout=30)
    assert result.returncode == 0, result.stderr


def _draft_checks():
    return early.start("handover", _drafts, early.environ())


@early.ahead(_draft_checks)
def test_guided_drafts():
    _draft_checks().result()
