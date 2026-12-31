"""Experience packages (docs/PULP.md "Experience packages"). Guards: taking a package lowers Sanity by
its kept roll and opens points only for its skills, with a "two of" group refusing a third; dropping it gives the
points and the Sanity back, and taking it again reuses the roll; what it took from Sanity comes back exactly even when
current Sanity was stored in between, or when the Mythos package lowered the maximum; a Firearms skill
named with its base on the package screen takes package points."""
import random
import unittest

try:
    import discord  # noqa: F401
    HAVE_DISCORD = True
except ImportError:  # pragma: no cover
    HAVE_DISCORD = False

from cocbot.characters.experience import ExperienceService, PackageRejected, taken
from cocbot.characters.service import InvestigatorService
from engine.rolling import dice
from cocbot.occupations.service import CreationService
from tests.helpers import fresh_db

ALICE = "1001"
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 85, "LUCK": 50}


class ExperiencePackageTests(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()
        self.addCleanup(self.conn.close)
        self.addCleanup(dice.set_rng, dice.current_rng())
        dice.set_rng(random.Random(3))
        self.inv = InvestigatorService(self.conn)
        self.xp = ExperienceService(self.conn)
        self.id = self.inv.create(ALICE, "Ada").id
        self.inv.set_characteristics(ALICE, self.id, FULL)
        self.inv.update_bio(ALICE, self.id, age=30)
        CreationService(self.conn).set_occupation(ALICE, self.id, "police_detective")

    def test_taking_police_lowers_sanity_and_limits_points(self):
        hero = self.xp.take(ALICE, self.id, "police")
        roll = taken(self.conn, hero).roll["total"]
        self.assertTrue(1 <= roll <= 10)
        self.assertEqual(hero.san, 45 - roll)                   # POW 45, less the kept roll
        hero, _ = self.xp.allocate(ALICE, self.id, {"law": 20, "charm": 10, "persuade": 10})
        self.assertEqual((hero.skills["law"], hero.skills["charm"]), (25, 25))      # bases 5 and 15
        for refused in ({"fast_talk": 10}, {"accounting": 10}):  # a third of the two talking skills; off the list
            with self.assertRaises(PackageRejected):
                self.xp.allocate(ALICE, self.id, refused)
        self.assertEqual(CreationService(self.conn).check_for(hero).package_unspent, 20)

    def test_dropping_gives_points_and_sanity_back(self):
        first = taken(self.conn, self.xp.take(ALICE, self.id, "police")).roll
        self.xp.allocate(ALICE, self.id, {"law": 20})
        hero = self.xp.drop(ALICE, self.id)
        self.assertEqual((hero.san, hero.skills.get("law"), hero.experience_package), (45, None, None))
        again = self.xp.take(ALICE, self.id, "police")
        self.assertEqual(taken(self.conn, again).roll, first)    # the same roll, not a new one


    def test_taking_changing_and_dropping_say_so_in_the_log_and_the_change_says_what_sanity_does(self):
        """Only "Points spent" reached the campaign log, and the change question named no Sanity (25 December)."""
        from unittest import mock
        from cocbot.characters.experience import swap_sanity
        from engine.text.i18n import localize

        def logged(act):
            with mock.patch("cocbot.characters.creation_log.record") as log:
                hero = act()
            return hero, [" · ".join(localize(p, "en") for p in call[0][2:]) for call in log.call_args_list]

        dice.set_rng(mock.Mock(randint=mock.Mock(side_effect=[6, 8])))
        hero, lines = logged(lambda: self.xp.take(ALICE, self.id, "police"))
        self.assertEqual(lines, ["Experience package Police experience · starting Sanity −6"])
        self.assertEqual(localize(swap_sanity(self.conn, hero, "medical"), "en"),
                         "Starting Sanity: the 6 starting Sanity the current one took is given back, and the "
                         "new one takes a 1D10 roll, made when it is taken.")
        hero, lines = logged(lambda: self.xp.take(ALICE, self.id, "medical"))
        self.assertEqual(lines, ["Experience package Medical experience, replacing Police experience · "
                                 "starting Sanity −8"])
        self.assertIn("takes 6 (its kept roll)", localize(swap_sanity(self.conn, hero, "police"), "en"))
        _, lines = logged(lambda: self.xp.drop(ALICE, self.id))
        self.assertEqual(lines, ["Experience package Medical experience dropped · starting Sanity cost of 8 removed"])
        self.xp.take_mythos(ALICE, self.id, 12, False)
        _, lines = logged(lambda: self.xp.drop(ALICE, self.id))
        self.assertEqual(lines, ["Experience package Mythos experience dropped · no Sanity cost"])

    def test_sanity_comes_back_exactly_after_a_stored_value(self):
        hero = self.xp.take(ALICE, self.id, "police")
        roll = taken(self.conn, hero).roll["total"]
        # the editor's form with SAN typed (a draft's blank box stores nothing, it follows)
        self.inv.set_resources(ALICE, self.id, san=str(45 - roll))
        self.assertEqual(self.inv.get(ALICE, self.id).san_current, 45 - roll)
        self.assertEqual(self.xp.drop(ALICE, self.id).san, 45)

    def test_mythos_maximum_falling_is_given_back(self):
        self.inv.set_characteristics(ALICE, self.id, {**FULL, "POW": 90})
        self.inv.set_resources(ALICE, self.id, san="90")
        hero = self.xp.take_mythos(ALICE, self.id, "15", False)  # not a believer: only the maximum falls
        self.assertEqual((hero.derived().san_max, hero.san), (84, 84))
        self.assertEqual(self.xp.drop(ALICE, self.id).san, 90)

    def test_an_occultist_s_mythos_counts_the_package_and_stops_above_99(self):
        """Review showed only the elective's 10 while Finish wrote 25, and with a package of 95 Finish
        wrote 105 Mythos and a maximum Sanity of -6."""
        from cocbot.occupations import rules
        from engine.errors import InvalidState
        from cocbot import specializations as sp
        cs = CreationService(self.conn)
        cs.set_occupation(ALICE, self.id, "occultist")
        occ = cs.occupation_of(self.inv.get(ALICE, self.id))
        for j, p in rules.pick_positions(occ):
            s = occ.slots[j]
            key = "cthulhu_mythos" if s.mythos_max else next(
                (k for k in s.options if not sp.is_family(k) and k != "credit_rating"), None)
            if key is None:
                key = sp.ensure(self.conn, "language_foreign", "Latin")
                self.conn.commit()
            cs.set_pick(ALICE, self.id, j, p, key)
        cs.allocate(ALICE, self.id, "credit_rating", 20)
        cs.allocate(ALICE, self.id, "cthulhu_mythos", 10)
        self.xp.take_mythos(ALICE, self.id, "15", False)
        check = cs.check_for(self.inv.get(ALICE, self.id))
        self.assertEqual([r.total for r in check.rows if r.key == "cthulhu_mythos"], [25])
        self.xp.take_mythos(ALICE, self.id, "90", False)
        check = cs.check_for(self.inv.get(ALICE, self.id))
        self.assertTrue(any(getattr(e, "code", "") == "fx12b_mythos_over" and e.params["san_max"] == -1
                            for e in check.errors))
        with self.assertRaises(InvalidState):
            self.inv.finalize(ALICE, self.id, True)


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class PackageScreenNamingTests(unittest.TestCase):
    def test_refunds_acknowledge_before_the_writer(self):
        import asyncio
        from apps.discord_bot.creation import experience_views as xv
        from apps.discord_bot.creation.creation_views import render_step
        from apps.discord_bot.posts.panels import Ctx
        from engine.storage.connection import get_conn
        from tests.fakes import fake_interaction
        from tests.helpers import prepared_db

        async def refund(db, mythos):
            with get_conn(db) as conn:
                svc = InvestigatorService(conn)
                iid = svc.create(ALICE, "Ada", "coc7e").id
                svc.set_characteristics(ALICE, iid, FULL)
                svc.update_bio(ALICE, iid, age=30)
                CreationService(conn).set_occupation(ALICE, iid, "police_detective")
                xp = ExperienceService(conn)
                xp.take(ALICE, iid, "police")
                xp.allocate(ALICE, iid, {"law": 20})
            _, view = render_step(Ctx(db, int(ALICE), 1, "en"), iid, "allocation", screen="package",
                                  target="mythos" if mythos else xv.NONE)
            it = fake_interaction(int(ALICE))
            original = view.answering

            def answering(*args, **kwargs):
                self.assertTrue(it.response.is_done())
                return original(*args, **kwargs)

            view.answering = answering
            if mythos:
                await view.parent.mythos(it, "10", "no", view, "")
            else:
                await view._go(it)
            self.assertTrue(it.edited)

        for mythos in (False, True):
            with self.subTest(mythos=mythos), prepared_db(in_memory=True) as (db, _):
                asyncio.run(refund(db, mythos))

    def test_a_firearm_named_with_its_base_takes_package_points(self):
        import asyncio
        import os
        import tempfile
        from apps.discord_bot.creation import experience_views as xv
        from apps.discord_bot.creation.creation_views import render_step
        from apps.discord_bot.posts.panels import Ctx
        from engine.storage.connection import get_conn
        from cocbot.occupations.choices import load_package_points
        from tests.fakes import fake_interaction, set_input
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(dice.set_rng, dice.current_rng())           # its own dice, whatever a test before left
        dice.set_rng(random.Random(3))
        db = os.path.join(tmp.name, "bot.sqlite3")
        fresh_db(db).close()
        with get_conn(db) as conn:
            svc = InvestigatorService(conn)
            iid = svc.create(ALICE, "Ada").id
            svc.set_characteristics(ALICE, iid, FULL)
            svc.update_bio(ALICE, iid, age=30)
            CreationService(conn).set_occupation(ALICE, iid, "police_detective")
            ExperienceService(conn).take(ALICE, iid, "crime")
            ExperienceService(conn).allocate(ALICE, iid, {"handgun": 10})

        async def run():
            ctx = Ctx(db_path=db, owner_id=int(ALICE), guild_id=1, lang="en")
            _, view = render_step(ctx, iid, "allocation", screen="package")
            it = fake_interaction(int(ALICE))
            await next(b for b in view.add_buttons if "Firearms" in b.label).callback(it)
            naming = it.response.calls[-1][2]["view"]
            it = fake_interaction(int(ALICE))
            await naming.named(it, "Crossbow", None, "20")           # a new firearm with its base: four values
            picker = it.response.calls[-1][2]["view"]
            it = fake_interaction(int(ALICE))
            await picker.box_button.callback(it)
            modal = it.response.calls[-1][1][0]
            self.assertIn("Firearms (Crossbow) base 20: 0", modal.box.default)
            set_input(modal.box, "Firearms (Crossbow) base 20: 15")
            it = fake_interaction(int(ALICE))
            await modal.on_submit(it)
            await it.response.calls[-1][2]["view"].save_button.callback(fake_interaction(int(ALICE)))

        asyncio.run(run())
        with get_conn(db) as conn:
            self.assertEqual(load_package_points(conn, iid), {"handgun": 10, "firearms__crossbow": 15})
            self.assertEqual(InvestigatorService(conn).get(ALICE, iid).skills["firearms__crossbow"], 35)


if __name__ == "__main__":
    unittest.main()
