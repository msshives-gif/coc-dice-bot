"""Improvement ticks and the development phase (docs/ROLLS.md "Improvement"). A real temporary database."""
import random
import unittest

from engine.rolling import dice
from tests.fakes import HAVE_DISCORD
from tests.helpers import SeqRandom, fresh_db

ALICE, KEEPER, GUILD, TABLE = 111111111111111111, 300000000000000001, 900000000000000001, 700000000000000001
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}


class SkillDevelopmentTests(unittest.TestCase):
    def setUp(self):
        from cocbot.characters.service import InvestigatorService
        self.conn = fresh_db()
        svc = InvestigatorService(self.conn)
        ada = svc.create(ALICE, "Ada")
        svc.set_characteristics(ALICE, ada.id, FULL)
        self.ada = svc.finalize(ALICE, ada.id).id
        svc.select(ALICE, self.ada, GUILD)
        svc.set_skill(ALICE, self.ada, "Library Use", 85)
        svc.set_skill(ALICE, self.ada, "Stealth", 60)

    def tearDown(self):
        dice.set_rng(random.Random())
        self.conn.close()

    def test_development_improves_over_the_value_gives_sanity_at_90_and_clears_ticks(self):
        from cocbot.rolls.improvement import develop, set_tick, ticked
        for skill in ("Library Use", "Stealth", "Spot Hidden"):
            set_tick(self.conn, ALICE, self.ada, skill, True)
        # sorted by key: library_use 85 rolls 97 (over: +8 → 93, reaches 90: 2D6 3+4), spot_hidden 25 rolls 10
        # (not over: no gain), stealth 60 rolls 96 (over 95: +2 → 62)
        dev = develop(self.conn, ALICE, self.ada, SeqRandom([97, 8, 3, 4, 10, 96, 2]))
        self.assertEqual([(g.skill, g.old, g.new) for g in dev.gains],
                         [("library_use", 85, 93), ("spot_hidden", 25, 25), ("stealth", 60, 62)])
        self.assertEqual((dev.san_before, dev.san_after), (45, 52))
        self.assertEqual(ticked(self.conn, self.ada), {})
        self.assertEqual(develop(self.conn, ALICE, self.ada, SeqRandom([])).gains, ())

    @unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
    def test_development_reports_only_a_gain_cut_short_by_the_skill_limit(self):
        from apps.discord_bot.play.rolls.improvement_views import development_text
        from cocbot.characters.service import InvestigatorService
        from cocbot.rolls.improvement import develop, set_tick
        svc = InvestigatorService(self.conn)
        for skill in ("Library Use", "Stealth"):
            svc.set_skill(ALICE, self.ada, skill, 195)
            set_tick(self.conn, ALICE, self.ada, skill, True)
        dev = develop(self.conn, ALICE, self.ada, SeqRandom([96, 10, 97, 5]))
        self.assertEqual(svc.get(ALICE, self.ada).skills["library_use"], 200)
        text = development_text(self.conn, dev, "en")
        self.assertIn("Library Use 1D100 96 → +5 (rolled 10, limit 200)", text)
        self.assertIn("Stealth 1D100 97 → +5\n", text)

    def test_house_rule_offers_the_tick_on_a_failed_skill_roll_and_not_on_a_success(self):
        from cocbot.campaigns.checks import plan_check
        from cocbot.campaigns.service import CampaignService
        from cocbot.rolls.improvement import offer
        from cocbot.rolls.service import RollService
        svc = CampaignService(self.conn)
        camp = svc.create(KEEPER, "Masks", channel_id=TABLE, guild_id=GUILD)
        svc.invite(KEEPER, camp.id, ALICE)
        svc.join(ALICE, camp.id, self.ada)
        rolls = RollService(self.conn)

        def roll(natural):
            dice.set_rng(SeqRandom([natural % 10, natural // 10]))
            return rolls.roll_check(plan_check(self.conn, ALICE, GUILD, TABLE, "Stealth"), ALICE, guild_id=GUILD,
                                    channel_id=TABLE)
        self.assertTrue(offer(self.conn, roll(30)))           # the book: a success offers it
        self.assertFalse(offer(self.conn, roll(80)))
        svc.set_rules(KEEPER, camp.id, improvement_on="failure")
        self.assertTrue(offer(self.conn, roll(80)))           # the house rule: a failure offers it
        self.assertFalse(offer(self.conn, roll(30)))


    def test_a_tick_is_not_a_skill_value(self):
        """A tick never changes a value, what is trained or what a base follows; it survives its value
        being cleared; a copy has none; Luck spent on the roll that set it takes it back."""
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        from cocbot.rolls.improvement import set_tick, tick_from_roll, ticked
        from cocbot.rolls.service import RollService
        svc = InvestigatorService(self.conn)
        set_tick(self.conn, ALICE, self.ada, "Dodge", True)
        set_tick(self.conn, ALICE, self.ada, "Stealth", True)
        self.assertNotIn("dodge", svc.get(ALICE, self.ada).skills)           # still untrained
        svc.set_characteristics(ALICE, self.ada, {**FULL, "DEX": 80})
        self.assertEqual(ticked(self.conn, self.ada), {"dodge": 40, "stealth": 60})   # Dodge follows DEX
        svc.set_skill(ALICE, self.ada, "Stealth", "")
        self.assertEqual(ticked(self.conn, self.ada), {"dodge": 40, "stealth": 20})   # at its base, still ticked
        self.assertEqual(ticked(self.conn, svc.copy(ALICE, self.ada).id), {})
        # a Pulp hero's natural success, ticked from its button, then bought up with Luck: the tick goes
        pia = svc.create(ALICE, "Pia", ruleset="pulp")
        PulpService(self.conn).set_archetype(ALICE, pia.id, "beefcake")
        svc.set_characteristics(ALICE, pia.id, FULL)
        pia = svc.finalize(ALICE, pia.id).id
        svc.select(ALICE, pia, GUILD)
        from cocbot.campaigns.checks import plan_check
        dice.set_rng(SeqRandom([5, 1]))                                     # 15 against Stealth 20
        roll = RollService(self.conn).roll_check(plan_check(self.conn, ALICE, GUILD, None, "Stealth"), ALICE,
                                                 guild_id=GUILD)
        tick_from_roll(self.conn, ALICE, roll.id)
        self.assertEqual(ticked(self.conn, pia), {"stealth": 20})
        out = RollService(self.conn).spend_luck(ALICE, roll.id, "hard")
        self.assertEqual((out.tick_withdrawn, ticked(self.conn, pia)), ("stealth", {}))


from tests import test_pulp_discord_play as play       # noqa: E402


class _PlayBase(unittest.TestCase):
    pass


for _name in ("setUp", "tearDown", "arun", "conn", "keeper_cmd", "campaign", "check"):
    setattr(_PlayBase, _name, getattr(play.PulpDiscordTests, _name))


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class DevelopmentChannelTests(_PlayBase):
    def test_restricted_skills_need_a_keeper_but_a_roll_can_improve_an_existing_value(self):
        from cocbot.characters.service import InvestigatorService
        from engine.errors import ValidationError
        from cocbot.rolls.improvement import set_tick, tick_from_roll
        self.campaign()
        with self.conn() as c:
            svc = InvestigatorService(c)
            with self.assertRaisesRegex(ValidationError, "Psychic Power.*keeper change"):
                svc.set_skill(ALICE, self.ada_id, "Telekinesis", 65)
            with self.assertRaisesRegex(ValidationError, "modern-game switch"):
                svc.set_skill(ALICE, self.ada_id, "Electronics", 68)
        post = self.keeper_cmd("change", play.it(KEEPER, TABLE), "Ada", "Divination", "62")
        self.assertIn("Psychic Power", play.text_of(post))
        self.assertFalse(post[2].get("ephemeral"))
        with self.conn() as c:
            svc = InvestigatorService(c)
            svc.set_skill(ALICE, self.ada_id, "Divination", 50)
            with self.assertRaises(ValidationError):
                svc.set_skill(ALICE, self.ada_id, "Divination", 51)
            with self.assertRaises(ValidationError):
                set_tick(c, ALICE, self.ada_id, "Divination", True)
            self.check(ALICE, "Divination", 2, 1, channel=play.LOUNGE)
            roll = self.check(ALICE, "Divination", 2, 2, channel=play.LOUNGE)["view"].roll_id
            # A manual mark left over from before the restriction cannot block the earned one.
            with c:
                c.execute("INSERT INTO investigator_ticks(investigator_id,skill_key) VALUES(?,'divination')",
                          (self.ada_id,))
            self.assertTrue(tick_from_roll(c, ALICE, roll)[1])
            self.assertEqual(c.execute("SELECT roll_id FROM investigator_ticks WHERE skill_key='divination'").fetchone()[0],
                             roll)
            from unittest.mock import patch
            from cocbot.rolls.history import detail
            set_tick(c, ALICE, self.ada_id, "Divination", False)
            with patch("cocbot.rolls.improvement.TICK_WINDOW_SECONDS", -1):
                display = detail(self.db, ALICE, roll, "en")
                self.assertIn(f"/character tick investigator:{self.ada_id} skill:Divination", str(display))
                self.assertTrue(set_tick(c, ALICE, self.ada_id, "Divination", True)[2])
            for _ in range(2):
                view = self.keeper_cmd("development", play.it(KEEPER, TABLE))[2]["view"]
                play.feed(98, 4)
                self.arun(view.buttons[self.ada_id].callback(play.it(ALICE, TABLE)))
                with self.assertRaises(ValidationError):
                    set_tick(c, ALICE, self.ada_id, "Divination", True)
            self.assertEqual(svc.get(ALICE, self.ada_id).skills["divination"], 54)

    def test_development_only_in_the_campaigns_channels(self):
        """Refused outside a channel linked to the campaign, and a press there too; nothing changes."""
        from cocbot.rolls.improvement import set_tick, ticked
        cid = self.campaign()
        with self.conn() as c:
            set_tick(c, play.ALICE, self.ada_id, "Spot Hidden", True)
        elsewhere = play.it(play.KEEPER, play.LOUNGE)
        kind, args, kw = self.keeper_cmd("development", elsewhere, str(cid))
        self.assertEqual((kind, kw.get("ephemeral"), "view" in kw), ("send_message", True, False))
        self.assertIn("channels", args[0])
        at_table = play.it(play.KEEPER, play.TABLE)
        _, _, kw = self.keeper_cmd("development", at_table, str(cid))
        button, = kw["view"].children
        press = play.it(play.ALICE, play.LOUNGE)                 # the post seen from a channel not linked
        self.arun(button.callback(press))
        kind, args, kw = press.response.calls[0]
        self.assertEqual((kind, kw.get("ephemeral")), ("send_message", True))
        self.assertIn("no longer one of the campaign's", args[0])
        with self.conn() as c:
            self.assertEqual(list(ticked(c, self.ada_id)), ["spot_hidden"])

    def test_a_roll_made_before_the_development_phase_earns_no_tick_after_it(self):
        """(KRB p. 94): a success rolled before /keeper development, its Tick pressed after the phase, is
        refused in words and ticks nothing; a success rolled after the phase ticks."""
        from engine.errors import InvalidState
        from cocbot.rolls.improvement import tick_from_roll, ticked
        self.campaign()
        # Both rolls and the intervening phase receive exactly the same SQLite timestamp.
        import sqlite3
        from unittest.mock import patch
        connect = sqlite3.connect
        with self.conn() as c:
            stamp = c.execute("SELECT strftime('%Y-%m-%dT%H:%M:%fZ','now')").fetchone()[0]

        def frozen(*args, **kwargs):
            c = connect(*args, **kwargs)
            c.create_function("strftime", 2, lambda *_: stamp)
            return c

        self.enterContext(patch("sqlite3.connect", frozen))
        old = self.check(play.ALICE, "Spot Hidden", 2, 1, channel=play.TABLE)["view"].roll_id
        confirm = self.keeper_cmd("development", play.it(play.KEEPER, play.TABLE))[2]["view"]
        with self.conn() as c:
            from cocbot.rolls.improvement import offer
            from cocbot.rolls.service import RollService
            self.assertTrue(offer(c, RollService(c)._get(old)))
        self.arun(confirm.confirm_button.callback(play.it(play.KEEPER, play.TABLE)))
        with self.conn() as c:
            with self.assertRaises(InvalidState) as e:
                tick_from_roll(c, play.ALICE, old)
            self.assertEqual(e.exception.args[0].code, "b16p1_tick_before_phase")
            self.assertEqual(ticked(c, self.ada_id), {})
        new = self.check(play.ALICE, "Spot Hidden", 2, 1, channel=play.TABLE)["view"].roll_id
        with self.conn() as c:
            self.assertTrue(tick_from_roll(c, play.ALICE, new)[1])


if __name__ == "__main__":
    unittest.main()
