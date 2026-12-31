"""A standard 7e investigator's Age step (cocbot.characters.age; docs/ROLLS.md "Age at creation"). Mocked
interactions against a real temporary database (the helpers of tests.test_pulp_discord_creation)."""
import json
import unittest
from unittest import mock

from tests.helpers import SeqRandom
from tests.fakes import HAVE_DISCORD, set_input
from tests import test_pulp_discord_creation as base     # the module, so its tests are not collected here too
from tests.test_pulp_discord_creation import ALICE, FULL, check_embed_limits, check_view_limits


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class AgeStepTests(unittest.TestCase):
    setUp, tearDown, arun, build, ctx, svc, click, step, inv = (
        base.PulpDiscordTests.setUp, base.PulpDiscordTests.tearDown, base.PulpDiscordTests.arun,
        base.PulpDiscordTests.build, base.PulpDiscordTests.ctx, base.PulpDiscordTests.svc,
        base.PulpDiscordTests.click, base.PulpDiscordTests.step, base.PulpDiscordTests.inv)

    def draft(self, age, name="Edna"):
        """Characteristics as the bot rolled them (FULL's numbers), so the step offers no skip."""
        from cocbot.characters.service import InvestigatorService
        from cocbot.mechanics import arrangement
        with self.svc() as conn:
            s = InvestigatorService(conn)
            inv = s.create(ALICE, name, "coc7e", age=age)
            s.set_characteristics(ALICE, inv.id, FULL)
            chars = {k: v for k, v in FULL.items() if k != "LUCK"}
            conn.execute("UPDATE coc_sheets SET char_rolls=? WHERE investigator_id=?",
                         (arrangement.dump("coc7e", None, chars), inv.id))
            conn.commit()
        return inv.id

    def test_a_step_waiting_on_a_choice_asks_its_question_once_per_pressable_copy(self):
        # What a step shows (draw_step) asks nothing, even drawn inside a read that is rolled back; making a split
        # pressable (attach) asks the one sheet.age question, once; a copy rebuilt for a stored question after a
        # restart asks none and answers to the stored one. The step with nothing pending asks nothing at all.
        from apps.discord_bot.creation.creation_views import attach, draw_step
        from apps.discord_bot.posts.questions import restoring_question
        from cocbot.campaigns import questions as store
        from engine.storage.connection import using_connection
        from engine.storage.one_tx import one_tx
        inv_id = self.draft(52)

        def asked():
            with self.svc() as conn:
                return [n for n, in conn.execute("SELECT question_id FROM questions WHERE kind IN ('sheet.step', "
                                                 "'sheet.age') AND investigator_id=?", (inv_id,))]
        split = (("STR", 4), ("CON", 3), ("DEX", 3))
        self.step(inv_id, "age")
        self.assertEqual(asked(), [])
        self.build(lambda: draw_step(self.ctx(), inv_id, "age", ag_split=split))
        self.assertEqual(asked(), [])
        with self.svc() as conn, one_tx(conn, dry=True) as tx, using_connection(self.db, tx):
            _, view = self.build(lambda: draw_step(self.ctx(), inv_id, "age", ag_split=split))
        self.assertEqual(asked(), [])
        self.assertFalse(any(":" in (item.custom_id or "") for item in view.children))     # no address yet
        self.build(lambda: attach(view))
        self.build(lambda: attach(view))
        (first,) = asked()
        self.assertEqual(view.question_id, first)
        _, again = self.step(inv_id, "age", ag_split=split)
        self.assertEqual(len(asked()), 2)
        with self.svc() as conn:
            row = store.get(conn, first)
        self.assertEqual(row["kind"], "sheet.age")
        token = restoring_question.set(row)
        try:
            _, restored = self.step(inv_id, "age", ag_split=split)
        finally:
            restoring_question.reset(token)
        self.assertEqual(len(asked()), 2)
        self.assertEqual(restored.question_id, first)
        self.assertNotEqual(again.question_id, first)

    def test_a_screen_whose_question_could_not_be_asked_stays_unusable(self):
        # The ask fails (the database is locked): the error reaches the caller, no row is left, and attaching the
        # same screen again refuses instead of returning buttons that answer to no question.
        import sqlite3
        from apps.discord_bot.creation.creation_views import attach, draw_step
        inv_id = self.draft(52)
        _, view = self.build(lambda: draw_step(self.ctx(), inv_id, "age", ag_split=(("STR", 4), ("CON", 3), ("DEX", 3))))
        with mock.patch("apps.discord_bot.posts.questions.one_tx", side_effect=sqlite3.OperationalError("locked")):
            with self.assertRaises(sqlite3.OperationalError):
                self.build(lambda: attach(view))
        with self.assertRaises(RuntimeError):
            self.build(lambda: attach(view))
        with self.svc() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0], 0)
        self.assertFalse(any(":" in (item.custom_id or "") for item in view.children))     # never made pressable
        self.assertIsNone(getattr(view, "question_id", None))

    def test_a_restart_rebuilds_the_other_creation_questions_on_their_stored_rows(self):
        # The method preview and the ruleset switch each ask one row when shown; the copy a
        # restart rebuilds (question_recovery.rebuild, as recover calls it) answers to that row: no second row,
        # the same question, every control addressed to it.
        from apps.discord_bot.creation.characteristic_methods import MethodPreview
        from apps.discord_bot.creation.pulp_options import render_ruleset
        from apps.discord_bot.posts.questions import restoring_question
        from apps.discord_bot.recovery.question_recovery import rebuild
        from cocbot.campaigns import questions as store
        from cocbot.mechanics import methods
        inv_id = self.draft(52)
        inv = self.inv(inv_id)
        shown = {
            "sheet.method": lambda: MethodPreview(self.ctx(), inv, methods.POINT_BUY, "STR 60", inv.rev).attach(),
            "sheet.ruleset": lambda: render_ruleset(self.ctx(), inv_id)[1],
        }
        for kind, show in shown.items():
            with self.subTest(kind):
                view = self.build(show)
                with self.svc() as conn:
                    rows = [n for n, in conn.execute("SELECT question_id FROM questions WHERE kind=?", (kind,))]
                self.assertEqual(rows, [view.question_id])
                address = f"question:{view.question_id}:"
                self.assertTrue(all(item.custom_id.startswith(address) for item in view.children))
                with self.svc() as conn:
                    q = store.get(conn, view.question_id)
                    token = restoring_question.set(q)
                    try:
                        again = self.build(lambda: rebuild(conn, self.db, q, "en"))
                    finally:
                        restoring_question.reset(token)
                    self.assertEqual(conn.execute("SELECT COUNT(*) FROM questions WHERE kind=?", (kind,)).fetchone()[0], 1)
                self.assertEqual(again.question_id, view.question_id)
                self.assertEqual([i.custom_id.rpartition(":")[0] for i in again.children],
                                 [i.custom_id.rpartition(":")[0] for i in view.children])

    def test_a_52_year_old_splits_previews_and_saves_once(self):
        # Keeper Rulebook p. 32, 50-59: 10 off STR/CON/DEX split by the player, APP -10, 3 EDU checks, MOV -2
        from apps.discord_bot.creation.review_views import resume
        inv_id = self.draft(52)
        step, state, _ = resume(self.ctx(), inv_id)
        self.assertEqual(step, "age")                            # before the occupation: its points come from EDU
        embed, view = self.step(inv_id, step, **state)
        _, (modal,), _ = self.click(view.age_buttons["ag_btn_split"].callback)
        self.assertEqual({k: ti.default for k, ti in modal.inputs.items()}, {"STR": "4", "CON": "3", "DEX": "3"})
        set_input(modal.inputs["STR"], "5")                      # 12: refused, nothing saved
        _, _, kw = self.click(modal.on_submit)
        self.assertIn("add up to 11", kw["content"])
        self.assertEqual(self.inv(inv_id).characteristics["STR"], 60)
        _, (modal,), _ = self.click(kw["view"].age_buttons["ag_btn_split"].callback)
        set_input(modal.inputs["STR"], "4")
        _, _, kw = self.click(modal.on_submit)
        self.assertIn("STR 60 → 56 (−4)", kw["embed"].description)          # the preview, before the save
        self.assertIsNone(self.inv(inv_id).age_band)
        # EDU 75: 90 is over it (+1D10 = 7 -> 82); 50 is not; 99 is over 82 (+10 -> 92)
        with mock.patch("cocbot.characters.age.random.Random", lambda: SeqRandom([90, 7, 50, 99, 10])):
            _, _, kw = self.click(kw["view"].age_buttons["ag_btn_save"].callback)
        check_embed_limits(self, kw["embed"])
        check_view_limits(self, kw["view"])
        inv = self.inv(inv_id)
        self.assertEqual({k: inv.characteristics[k] for k in ("STR", "CON", "DEX", "APP", "EDU")},
                         {"STR": 56, "CON": 52, "DEX": 47, "APP": 40, "EDU": 92})
        self.assertEqual(inv.derived().mov, 5)                   # 7 for these numbers, 2 less for age
        self.assertIn("EDU check 2: rolled 50 against 82: no gain", kw["embed"].description)
        self.assertNotIn("ag_btn_save", kw["view"].age_buttons)
        from cocbot.occupations.service import CreationService
        with self.svc() as conn:
            CreationService(conn).set_occupation(ALICE, inv_id, "accountant")
        embed, _ = self.step(inv_id, "review")
        self.assertIn("Age 52: −10 from STR/CON/DEX, APP −10, 3 EDU checks: applied", embed.description)

    def test_applied_once_and_an_age_change_to_another_band_asks_then_undoes(self):
        from apps.discord_bot.sheet.editor import modal as editor_form
        from cocbot.characters.service import InvestigatorService
        from engine.errors import InvalidState
        inv_id = self.draft(35)
        with self.svc() as conn:
            s = InvestigatorService(conn)
            s.apply_age(ALICE, inv_id, {}, rng=SeqRandom([80, 6]))           # EDU 75 -> 81
            with self.assertRaises(InvalidState):
                s.apply_age(ALICE, inv_id, {}, rng=SeqRandom([80, 6]))
            s.update_bio(ALICE, inv_id, age=39)                              # the same band: nothing asked
        modal = self.build(lambda: editor_form(self.ctx(), self.inv(inv_id), "bio"))
        set_input(modal.age_input, "61")
        _, _, kw = self.click(modal.on_submit)
        self.assertIn("EDU 81 → 75", kw["content"])                          # what is undone ...
        self.assertIn("60-69 is done again", kw["content"])                  # ... and what is done again
        self.assertEqual(self.inv(inv_id).age, 39)                           # asked first: nothing saved yet
        _, _, kw = self.click(kw["view"].children[0].callback)               # Undo and change the age
        inv = self.inv(inv_id)
        self.assertEqual((inv.age, inv.characteristics["EDU"]), (61, 75))
        self.assertIn("60-69", kw["embed"].description)                      # the step again, for the new band
        pending = kw["embed"].description                                    # kept dice: the check still explained
        self.assertIn("• 4 EDU improvement checks, rolled by the bot when you save: a 1D100 over the EDU of the "
                      "moment (now 75) adds 1D10; EDU stops at 99.\nEarlier rolls are kept", pending)
        with self.svc() as conn:
            s = InvestigatorService(conn)
            split = {"STR": 7, "CON": 7, "DEX": 6}
            more = s.apply_age(ALICE, inv_id, split, rng=SeqRandom([79, 95, 9, 89]))
            self.assertEqual(json.loads(more.age_band)["edu"],
                             [[80, 75, 6, 6], [79, 81, None, 0], [95, 81, 9, 9], [89, 90, None, 0]])
            back = s.update_bio(ALICE, inv_id, age=35, undo_age=True)
            self.assertEqual(back.characteristics, inv.characteristics)
            fewer = s.apply_age(ALICE, inv_id, rng=SeqRandom([]))
            self.assertEqual(json.loads(fewer.age_band)["edu"], [[80, 75, 6, 6]])
            s.update_bio(ALICE, inv_id, age=61, undo_age=True)
            self.assertEqual(s.apply_age(ALICE, inv_id, split, rng=SeqRandom([])).characteristics,
                             more.characteristics)

    def test_typed_edu_rejudges_the_dice_and_a_new_roll_replaces_them(self):
        from cocbot.characters.service import InvestigatorService
        iid = self.draft(35)
        with self.svc() as conn:
            s = InvestigatorService(conn)
            s.apply_age(ALICE, iid, rng=SeqRandom([74]))
            s.set_characteristics(ALICE, iid, {"EDU": 70})
            s.skip_age(ALICE, iid)
            s.undo_age(ALICE, iid)
            lower = s.apply_age(ALICE, iid, rng=SeqRandom([8]))
            self.assertEqual(lower.characteristics["EDU"], 78)
            s.set_characteristics(ALICE, iid, {"EDU": 80})
            higher = s.apply_age(ALICE, iid, rng=SeqRandom([]))
            self.assertEqual(json.loads(higher.age_band)["edu"], [[74, 80, None, 0]])
            self.assertEqual(s.undo_age(ALICE, iid).characteristics["EDU"], 80)
            s.set_characteristics(ALICE, iid, {"EDU": 70})
            self.assertEqual(s.apply_age(ALICE, iid, rng=SeqRandom([])).characteristics["EDU"], 78)
            s.roll_characteristics(ALICE, iid, rng=SeqRandom([3] * 24))
            fresh = s.apply_age(ALICE, iid, rng=SeqRandom([99, 4]))
            self.assertEqual(json.loads(fresh.age_band)["edu"], [[99, 60, 4, 4]])

    def test_an_application_names_the_dice_it_kept_and_the_ones_it_rolled_now(self):
        """A band with more checks than were kept, or a kept 1D100 whose 1D10 is drawn for the first time, says
        on the screen and in the campaign log which dice were kept; a fresh one says nothing about kept rolls."""
        from cocbot.characters.service import InvestigatorService
        from engine.text.i18n import localize

        def apply(s, iid, split, dice):
            with mock.patch("cocbot.characters.creation_log.record") as log:
                s.apply_age(ALICE, iid, split, rng=SeqRandom(dice))
            heading = localize(log.call_args[0][2], "en")
            return heading, self.step(iid, "age")[0].description
        more, d10 = self.draft(35), self.draft(35, "Ida")
        with self.svc() as conn:
            s = InvestigatorService(conn)
            heading, said = apply(s, more, {}, [80, 6])
            self.assertEqual(heading, "Age 35")
            self.assertNotIn("Earlier rolls", said)
            s.update_bio(ALICE, more, age=61, undo_age=True)
            heading, said = apply(s, more, {"STR": 7, "CON": 7, "DEX": 6}, [79, 95, 9, 89])
            self.assertEqual(heading, "Age 61 · Earlier rolls kept for EDU check 1 · Rolled now: EDU checks 2, 3, 4")
            self.assertIn("Earlier rolls kept for EDU check 1. Rolled now: EDU checks 2, 3, 4.\n", said)
            self.assertNotIn("Earlier rolls kept.\n", said)
            s.undo_age(ALICE, more)
            heading, said = apply(s, more, {"STR": 7, "CON": 7, "DEX": 6}, [])
            self.assertEqual(heading, "Age 61 · Earlier rolls kept")        # every die kept: as it was
            self.assertIn("Earlier rolls kept.\n", said)
            apply(s, d10, {}, [70])                                          # 70 against 75: no 1D10 yet
            s.update_bio(ALICE, d10, age=45, undo_age=True)
            s.set_characteristics(ALICE, d10, {"EDU": 60})
            heading, said = apply(s, d10, {"STR": 3, "CON": 1, "DEX": 1}, [6, 78, 7])
            self.assertEqual(heading, "Age 45 · Earlier rolls kept for the 1D100 of EDU check 1 · "
                                      "Rolled now: the 1D10 of EDU check 1 and EDU check 2")
            self.assertIn("• EDU check 1: rolled 70 against 60: +6 → 66.", said)

    def test_a_record_applied_before_the_dice_were_kept_keeps_its_own(self):
        """A draft whose age the live bot applied before the dice were kept (its record holds them, with no
        "rolls"): Undo then Apply, or a stale record applied again, draws nothing and gives the same lines."""
        from cocbot.characters.service import InvestigatorService
        iid, split = self.draft(45), {"STR": 3, "CON": 1, "DEX": 1}
        with self.svc() as conn:
            s = InvestigatorService(conn)
            applied = s.apply_age(ALICE, iid, split, rng=SeqRandom([87, 8, 55]))
            old = {k: v for k, v in json.loads(applied.age_band).items() if k != "rolls"}   # the old shape
            conn.execute("UPDATE coc_sheets SET age_band=? WHERE investigator_id=?", (json.dumps(old), iid))
            conn.commit()
        lines = [x for x in self.step(iid, "age")[0].description.splitlines() if "EDU check" in x]
        self.assertEqual(lines, ["• EDU check 1: rolled 87 against 75: +8 → 83.",
                                 "• EDU check 2: rolled 55 against 83: no gain."])
        with self.svc() as conn:
            s = InvestigatorService(conn)
            s.undo_age(ALICE, iid)
            self.assertEqual(json.loads(s.apply_age(ALICE, iid, split, rng=SeqRandom([])).age_band)["edu"], old["edu"])
            again = self.step(iid, "age")[0].description
            self.assertEqual([x for x in again.splitlines() if "EDU check" in x], lines)
            self.assertIn("Earlier rolls kept.", again)
            s.undo_age(ALICE, iid)
            conn.execute("UPDATE coc_sheets SET age_band=? WHERE investigator_id=?",
                         (json.dumps({"state": "stale", "was": old}), iid))
            conn.commit()
            self.assertEqual(json.loads(s.apply_age(ALICE, iid, split, rng=SeqRandom([])).age_band)["edu"], old["edu"])

    def test_a_partial_edit_then_apply_puts_back_first_and_applies_once(self):
        """Age 45 applied (3/1/1, EDU 93: +7, then 40), then only STR typed back to 60. Applying again puts back
        what is still as that application left it, keeps STR as typed, and applies once with the kept dice: the
        numbers of one application to 60/55/50/50/75. Undo then returns to those numbers before age."""
        from cocbot.characters.service import InvestigatorService
        from engine.text.i18n import localize
        iid, split = self.draft(45), {"STR": 3, "CON": 1, "DEX": 1}
        keys = ("STR", "CON", "DEX", "APP", "EDU")
        with self.svc() as conn:
            s = InvestigatorService(conn)
            s.apply_age(ALICE, iid, split, rng=SeqRandom([93, 7, 40]))
            s.set_characteristics(ALICE, iid, {"STR": 60})
        pending = self.step(iid, "age", ag_split=tuple(split.items()))[0].description
        self.assertIn("Still as that application left them, so put back first: CON 54 → 55, "
                      "DEX 49 → 50, APP 45 → 50, EDU 82 → 75. The band is then applied once", pending)
        self.assertIn("Typed since, so kept as typed: STR 60.", pending)
        self.assertIn("• CON 55 → 54 (−1)", pending)                    # the preview, from the numbers put back
        with self.svc() as conn, mock.patch("cocbot.characters.creation_log.record") as log:
            inv = InvestigatorService(conn).apply_age(ALICE, iid, split, rng=SeqRandom([]))     # no die drawn
        once = {"STR": 60 - 3, "CON": 55 - 1, "DEX": 50 - 1, "APP": 50 - 5, "EDU": 75 + 7}
        self.assertEqual({k: inv.characteristics[k] for k in keys}, once)
        self.assertEqual(json.loads(inv.age_band)["edu"], [[93, 75, 7, 7], [40, 82, None, 0]])
        self.assertEqual(localize(log.call_args[0][2], "en"), "Age 45 · Earlier rolls kept · Put back first: "
                         "CON 54 → 55, DEX 49 → 50, APP 45 → 50, EDU 82 → 75")
        self.assertEqual(log.call_args[0][3], "STR 60 → 57, CON 55 → 54, DEX 50 → 49, APP 50 → 45, EDU 75 → 82")
        applied = self.step(iid, "age", ag_undo=True)[0].description
        self.assertIn("• Put back first (still as the earlier application left them): CON 54 → 55, DEX 49 → 50, "
                      "APP 45 → 50, EDU 82 → 75.", applied)
        self.assertIn("Undo puts back: STR 57 → 60, CON 54 → 55, DEX 49 → 50, APP 45 → 50, EDU 82 → 75.", applied)
        with self.svc() as conn:
            back = InvestigatorService(conn).undo_age(ALICE, iid)
        self.assertEqual({k: back.characteristics[k] for k in keys}, {k: FULL[k] for k in keys})

    def test_putting_back_keeps_typed_values_and_skip_puts_nothing_back(self):
        """EDU typed over alone: the rest is put back and the kept checks are judged on the typed EDU. Every
        changed value typed over: nothing is put back (as before). Skip after a partial edit changes nothing."""
        from cocbot.characters.service import InvestigatorService
        split, keys = {"STR": 3, "CON": 1, "DEX": 1}, ("STR", "CON", "DEX", "APP", "EDU")
        edu, every, skip = self.draft(45), self.draft(45, "Ida"), self.draft(45, "Jo")
        with self.svc() as conn:
            s = InvestigatorService(conn)
            for iid in (edu, every, skip):
                s.apply_age(ALICE, iid, split, rng=SeqRandom([93, 7, 40]))
            s.set_characteristics(ALICE, edu, {"EDU": 70})
            s.set_characteristics(ALICE, every, {"STR": 61, "CON": 56, "DEX": 51, "APP": 52, "EDU": 76})
            s.set_characteristics(ALICE, skip, {"DEX": 50})
        self.assertNotIn("put back first", self.step(every, "age")[0].description)
        with self.svc() as conn:
            s = InvestigatorService(conn)
            got = s.apply_age(ALICE, edu, split, rng=SeqRandom([]))
            self.assertEqual({k: got.characteristics[k] for k in keys},
                             {"STR": 57, "CON": 54, "DEX": 49, "APP": 45, "EDU": 77})     # 93 over 70: +7
            got = s.apply_age(ALICE, every, split, rng=SeqRandom([]))
            self.assertEqual({k: got.characteristics[k] for k in keys},
                             {"STR": 58, "CON": 55, "DEX": 50, "APP": 47, "EDU": 83})
            self.assertNotIn("restored", json.loads(got.age_band))
            got = s.skip_age(ALICE, skip)
            self.assertEqual({k: got.characteristics[k] for k in keys},
                             {"STR": 57, "CON": 54, "DEX": 50, "APP": 45, "EDU": 82})

    def test_numbers_shown_after_putting_back_say_so(self):
        """A stale application with values to put back: the split's line, the checks' line and the split form's
        boxes say which number is the one after putting back when it is not the sheet's; the kept dice are named in
        check order; the log line lists what was put back and adds no "No numbers changed"."""
        from cocbot.characters.service import InvestigatorService
        from engine.text.i18n import localize
        iid, order, quiet = self.draft(45), self.draft(45, "Ida"), self.draft(45, "Jo")
        split = {"STR": 3, "CON": 1, "DEX": 1}
        with self.svc() as conn:
            s = InvestigatorService(conn)
            s.apply_age(ALICE, iid, split, rng=SeqRandom([93, 7, 40]))
            s.apply_age(ALICE, order, split, rng=SeqRandom([70, 40]))       # 70 against 75: no 1D10 yet
            s.apply_age(ALICE, quiet, split, rng=SeqRandom([40, 30]))       # no gain: EDU unchanged
            s.set_characteristics(ALICE, iid, {"STR": 60})
            s.set_characteristics(ALICE, order, {"EDU": 60})
            s.set_characteristics(ALICE, quiet, {"STR": 60})
            s.update_bio(ALICE, quiet, age=30)                               # one check, nothing taken
        embed, view = self.step(iid, "age")
        self.assertIn("you choose the split (after putting back: STR 60, CON 55, DEX 50).", embed.description)
        self.assertIn("a 1D100 over the EDU of the moment (75 after putting back) adds 1D10", embed.description)
        zh = self.step(iid, "age", lang="zh")[0].description
        self.assertIn("（恢复后 STR 60, CON 55, DEX 50）", zh)
        _, (modal,), _ = self.click(view.age_buttons["ag_btn_split"].callback)
        self.assertEqual({k: ti.label for k, ti in modal.inputs.items()},
                         {"STR": "STR (now 60): points off", "CON": "CON (55 after putting back): points off",
                          "DEX": "DEX (50 after putting back): points off"})
        with self.svc() as conn, mock.patch("cocbot.characters.creation_log.record") as log:
            s = InvestigatorService(conn)
            s.apply_age(ALICE, order, split, rng=SeqRandom([6]))
            self.assertEqual(localize(log.call_args[0][2], "en"), "Age 45 · Earlier rolls kept for the 1D100 of EDU "
                             "check 1 and EDU check 2 · Rolled now: the 1D10 of EDU check 1 · Put back first: "
                             "STR 57 → 60, CON 54 → 55, DEX 49 → 50, APP 45 → 50")
            s.apply_age(ALICE, quiet, rng=SeqRandom([]))
            self.assertEqual(localize(log.call_args[0][2], "en"), "Age 30 · Earlier rolls kept · Put back first: "
                             "CON 54 → 55, DEX 49 → 50, APP 45 → 50")
            self.assertEqual(len(log.call_args[0]), 3)                       # no "No numbers changed" after it

    def test_undoing_a_skip_of_a_stale_application_returns_to_it(self):
        """Skip after a partial edit, then Undo of the skip: the stale application is back, so Apply puts back
        first and applies once instead of stacking a second age on the first."""
        from cocbot.characters.service import InvestigatorService
        iid, split = self.draft(45), {"STR": 3, "CON": 1, "DEX": 1}
        with self.svc() as conn:
            s = InvestigatorService(conn)
            s.apply_age(ALICE, iid, split, rng=SeqRandom([93, 7, 40]))
            s.set_characteristics(ALICE, iid, {"STR": 60})
            s.skip_age(ALICE, iid)
            s.undo_age(ALICE, iid)
        self.assertIn("so put back first: CON 54 → 55", self.step(iid, "age")[0].description)
        with self.svc() as conn:
            inv = InvestigatorService(conn).apply_age(ALICE, iid, split, rng=SeqRandom([]))
        self.assertEqual({k: inv.characteristics[k] for k in ("STR", "CON", "DEX", "APP", "EDU")},
                         {"STR": 57, "CON": 54, "DEX": 49, "APP": 45, "EDU": 82})

    def test_a_skip_with_nothing_left_to_put_back_is_forgotten_by_its_undo(self):
        """Every value the application changed typed over, then Skip and Undo: nothing is left to put back, so the
        skip is forgotten to the kept dice (no stale record comes back to match a later typed APP 45). At 17 only Luck
        is left at the skip, then Luck is typed over: Undo forgets the skip too."""
        from cocbot.characters.service import InvestigatorService
        every, teen = self.draft(45), self.draft(17, "Ida")
        with self.svc() as conn:
            s = InvestigatorService(conn)
            s.apply_age(ALICE, every, {"STR": 3, "CON": 1, "DEX": 1}, rng=SeqRandom([93, 7, 40]))
            s.set_characteristics(ALICE, every, {"STR": 65, "CON": 65, "DEX": 65, "APP": 65, "EDU": 65})
            s.skip_age(ALICE, every)
            self.assertEqual(set(json.loads(s.undo_age(ALICE, every).age_band)), {"rolls"})
            s.set_characteristics(ALICE, every, {"APP": 45})
            self.assertEqual(s.apply_age(ALICE, every, {"STR": 2, "CON": 2, "DEX": 1},
                                         rng=SeqRandom([])).characteristics["APP"], 40)
            s.apply_age(ALICE, teen, {"STR": 3, "SIZ": 2}, rng=SeqRandom([5, 5, 5]))     # Luck 50 → 75
            s.set_characteristics(ALICE, teen, {"STR": 61, "SIZ": 66, "EDU": 71})
            s.skip_age(ALICE, teen)                                                         # Luck still to put back
            s.set_resources(ALICE, teen, luck=40)
            self.assertEqual(set(json.loads(s.undo_age(ALICE, teen).age_band)), {"rolls"})

    def test_a_split_recovered_after_a_restart_judges_room_on_the_put_back_numbers(self):
        """Age 85 took 80 points, leaving STR/CON/DEX 77 above the floor; APP typed since. Put back, they hold 157:
        the recovered decision is still available, as the screen and the save judge it."""
        from cocbot.characters import age as age_rules
        from cocbot.characters.service import InvestigatorService
        from cocbot.mechanics import arrangement
        from cocbot.occupations import creation_steps
        iid = self.draft(85)
        with self.svc() as conn:
            s = InvestigatorService(conn)
            s.set_characteristics(ALICE, iid, {"STR": 45, "CON": 45, "DEX": 70})
            s.apply_age(ALICE, iid, {"STR": 25, "CON": 25, "DEX": 30}, rng=SeqRandom([10, 10, 10, 10]))
            s.set_characteristics(ALICE, iid, {"APP": 45})
            chars = s.get(ALICE, iid).characteristics          # as the bot rolled them: no skip offered
            conn.execute("UPDATE coc_sheets SET char_rolls=? WHERE investigator_id=?",
                         (arrangement.dump("coc7e", None, chars), iid))
            conn.commit()
            inv = s.get(ALICE, iid)
            self.assertFalse(age_rules.hand_typed(inv))
            self.assertTrue(creation_steps.decision_available(conn, inv, "age"))

    def test_undo_gives_back_a_typed_hp_the_application_lowered(self):
        """HP 12 typed, then age 45 lowers CON and so the maximum to 11: the stored 12 is lowered with it. Undo
        gives back 12 while 11 is still in force, and keeps an HP typed since."""
        from cocbot.characters.service import InvestigatorService
        iid, split = self.draft(45), {"STR": 3, "CON": 1, "DEX": 1}
        with self.svc() as conn:
            s = InvestigatorService(conn)
            s.set_resources(ALICE, iid, hp=12)
            applied = s.apply_age(ALICE, iid, split, rng=SeqRandom([93, 7, 40]))
            self.assertEqual((applied.hp_current, applied.derived().hp_max), (11, 11))
        self.assertIn("EDU 82 → 75, HP 11 → 12.", self.step(iid, "age", ag_undo=True)[0].description)
        with self.svc() as conn, mock.patch("cocbot.characters.creation_log.record") as log:
            s = InvestigatorService(conn)
            self.assertEqual(s.undo_age(ALICE, iid).hp_current, 12)
        self.assertTrue(log.call_args[0][3].endswith("EDU 82 → 75, HP 11 → 12"), log.call_args)   # the log says it too
        with self.svc() as conn:
            s = InvestigatorService(conn)
            s.apply_age(ALICE, iid, split, rng=SeqRandom([]))
            s.set_resources(ALICE, iid, hp=9)
            self.assertEqual(s.undo_age(ALICE, iid).hp_current, 9)

    def test_the_age_undo_never_writes_hp_outside_a_draft(self):
        """The HP Undo gives back is written only on a draft: undo_age and the Bio form's age-change undo refuse or
        ask nothing for a finished investigator, the only kind that can join a campaign (tests/test_hp_writer.py)."""
        from cocbot.characters import age as age_rules
        from cocbot.characters.service import InvestigatorService
        from engine.errors import InvalidState
        iid = self.draft(45)
        with self.svc() as conn:
            s = InvestigatorService(conn)
            s.set_resources(ALICE, iid, hp=12)
            s.apply_age(ALICE, iid, {"STR": 3, "CON": 1, "DEX": 1}, rng=SeqRandom([93, 7, 40]))
            conn.execute("UPDATE coc_sheets SET status='ready' WHERE investigator_id=?", (iid,))
            conn.commit()
            with self.assertRaises(InvalidState):
                s.undo_age(ALICE, iid)
            self.assertIsNone(age_rules.change_question(s.get(ALICE, iid), 30))
            moved = s.update_bio(ALICE, iid, age=30, undo_age=True)
            self.assertEqual((moved.hp_current, moved.characteristics["CON"]), (11, 54))

    def test_typed_characteristics_after_the_step_ask_for_it_again(self):
        """A new set typed after age 52 was applied left it "applied", and an age change then undid the old
        band onto the typed numbers."""
        from cocbot.characters import age as age_rules
        from cocbot.characters.service import InvestigatorService
        inv_id = self.draft(52)
        typed = {"STR": 40, "CON": 45, "SIZ": 50, "DEX": 55, "APP": 45, "INT": 60, "POW": 50, "EDU": 70}
        with self.svc() as conn:
            s = InvestigatorService(conn)
            s.apply_age(ALICE, inv_id, {"STR": 4, "CON": 3, "DEX": 3}, rng=SeqRandom([10, 10, 10]))
            s.set_characteristics(ALICE, inv_id, typed)
            inv = s.get(ALICE, inv_id)
            self.assertEqual((age_rules.status(conn, inv), age_rules.change_question(inv, 30)),
                             (age_rules.PENDING, None))
            self.assertEqual(age_rules.review_note(conn, inv).code, "ag_line_stale")
            s.update_bio(ALICE, inv_id, age=30)
        self.assertEqual(self.inv(inv_id).characteristics, typed)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class AgeDecisionTests(unittest.TestCase):
    """Cut 29.7: the undo on the Age step and the Bio form's undo are the shared confirmation on a stored decision.
    Cancel (Keep on the Bio form) closes it on every copy, before and after a restart; Apply is judged against the
    sheet, so EDU checks and Luck are never rolled twice."""
    setUp, tearDown, arun, build, ctx, svc, click, step, inv = AgeStepTests.setUp, AgeStepTests.tearDown, \
        AgeStepTests.arun, AgeStepTests.build, AgeStepTests.ctx, AgeStepTests.svc, AgeStepTests.click, \
        AgeStepTests.step, AgeStepTests.inv
    draft = AgeStepTests.draft

    def copy(self, item):
        """Another copy of a stored decision, as a press after a restart draws it: (view, text)."""
        from apps.discord_bot.recovery.question_recovery import recover
        from engine.discord.controls import bare
        return self.build(lambda: recover(self.db, ALICE, None, "en", custom=bare(item.custom_id)))

    def row(self, view):
        from cocbot.campaigns import questions as store
        with self.svc() as conn:
            q = store.get(conn, view.question_id)
        return q["kind"], q["status"], q["answer"]

    def said(self, reply):
        _, args, kw = reply
        return " ".join(map(str, (*args, kw.get("content") or "")))

    def test_saving_twice_rolls_once(self):
        # 15-19: STR/SIZ −5 split, EDU −5, a second Luck roll kept if higher (Keeper Rulebook p. 32). Two screens
        # with the same split: the second Save is out of date and rolls nothing.
        inv_id = self.draft(17)
        split = (("STR", 3), ("SIZ", 2))
        _, first = self.step(inv_id, "age", ag_split=split)
        _, second = self.step(inv_id, "age", ag_split=split)
        self.assertNotEqual(first.question_id, second.question_id)
        with mock.patch("cocbot.characters.age.random.Random", lambda: SeqRandom([3, 3, 3])):
            self.click(first.age_buttons["ag_btn_save"].callback)
        after = self.inv(inv_id)
        with mock.patch("cocbot.characters.age.random.Random", lambda: SeqRandom([6, 6, 6])):
            reply = self.click(second.age_buttons["ag_btn_save"].callback)
        again = self.inv(inv_id)
        self.assertEqual((again.luck, again.characteristics, again.age_band, again.rev),
                         (after.luck, after.characteristics, after.age_band, after.rev))
        self.assertEqual((after.characteristics["EDU"], after.characteristics["STR"]), (70, 57))
        self.assertEqual(json.loads(after.age_band)["luck"][1], 45)      # the second Luck: 3D6×5 from 3, 3, 3
        self.assertIn("out of date", self.said(reply))
        self.assertEqual(self.row(second)[1], "open")                   # refused before answering: still open

        _, undo = self.step(inv_id, "age", ag_undo=True)
        self.click(undo.age_buttons["ag_btn_undo_confirm"].callback)
        _, pending = self.step(inv_id, "age", ag_split=split)
        restored, _ = self.copy(pending.age_buttons["ag_btn_save"])
        with mock.patch("cocbot.characters.age.random.Random") as source:
            saved = self.click(restored.age_buttons["ag_btn_save"].callback)[2]
            source.return_value.randint.assert_not_called()
        self.assertIn("Earlier rolls kept.", saved["embed"].description)
        self.assertIn("Luck: 50 and 45: 50 kept.", saved["embed"].description)
        self.assertEqual((self.inv(inv_id).luck, self.inv(inv_id).characteristics), (after.luck, after.characteristics))
        from cocbot.characters.service import InvestigatorService
        with self.svc() as conn:
            InvestigatorService(conn).set_characteristics(ALICE, inv_id, {"LUCK": 40})
        self.assertIn("Luck: 50 and 45: 50 kept. Luck on the sheet now: 40.", self.step(inv_id, "age")[0].description)

    def test_two_copies_after_a_partial_edit_apply_once(self):
        """Two copies of the Age step after only STR was typed over: the first Save puts back and applies once;
        the second is out of date and changes nothing, drawing no die."""
        inv_id, split = self.draft(45), (("STR", 3), ("CON", 1), ("DEX", 1))
        from cocbot.characters.service import InvestigatorService
        with self.svc() as conn:
            s = InvestigatorService(conn)
            s.apply_age(ALICE, inv_id, dict(split), rng=SeqRandom([93, 7, 40]))
            s.set_characteristics(ALICE, inv_id, {"STR": 60})
        _, first = self.step(inv_id, "age", ag_split=split)
        _, second = self.step(inv_id, "age", ag_split=split)
        with mock.patch("cocbot.characters.age.random.Random") as source:
            saved = self.click(first.age_buttons["ag_btn_save"].callback)[2]
            after = self.inv(inv_id)
            reply = self.click(second.age_buttons["ag_btn_save"].callback)
            source.return_value.randint.assert_not_called()
        self.assertIn("Put back first", saved["embed"].description)
        self.assertEqual(after.characteristics["EDU"], 82)
        self.assertIn("out of date", self.said(reply))
        again = self.inv(inv_id)
        self.assertEqual((again.characteristics, again.age_band, again.rev),
                         (after.characteristics, after.age_band, after.rev))

    def test_undo_cancelled_on_one_copy_is_closed_on_every_other_before_and_after_a_restart(self):
        from cocbot.characters.service import InvestigatorService
        inv_id = self.draft(35)
        with self.svc() as conn:
            InvestigatorService(conn).apply_age(ALICE, inv_id, {}, rng=SeqRandom([80, 6]))    # EDU 75 -> 81
        _, shown = self.step(inv_id, "age")
        _, _, kw = self.click(shown.age_buttons["ag_btn_undo"].callback)
        asking = kw["view"]
        self.assertEqual([b.label for b in asking.children if b.row == 0], ["Undo: confirm", "Cancel"])
        self.assertEqual(self.row(asking), ("sheet.age", "open", None))
        other, text = self.copy(asking.age_buttons["ag_btn_undo_confirm"])
        self.assertIn("Pending decision · Age", text)
        self.assertEqual(other.question_id, asking.question_id)
        _, _, kw = self.click(asking.age_buttons["action_cancel"].callback)
        self.assertEqual(kw["content"], "Cancelled.")
        self.assertEqual(self.row(asking), ("sheet.age", "withdrawn", "cancel"))
        self.assertIn("This was already cancelled.",
                      self.said(self.click(other.age_buttons["ag_btn_undo_confirm"].callback)))
        self.assertEqual(self.inv(inv_id).characteristics["EDU"], 81)                        # still applied
        view, text = self.copy(asking.age_buttons["ag_btn_undo_confirm"])                   # after a restart
        self.assertIsNone(view)
        self.assertTrue(text.startswith("This was already cancelled."), text)
        # Confirmed on one copy: the other copy's Cancel finds it used, and the undo happened once.
        _, _, kw = self.click(self.step(inv_id, "age")[1].age_buttons["ag_btn_undo"].callback)
        asking = kw["view"]
        other, _ = self.copy(asking.age_buttons["action_cancel"])
        self.click(asking.age_buttons["ag_btn_undo_confirm"].callback)
        self.assertEqual(self.inv(inv_id).characteristics["EDU"], 75)
        self.assertIn("used already", self.said(self.click(other.age_buttons["action_cancel"].callback)))
        self.assertEqual(self.row(asking), ("sheet.age", "answered", "ag_undone"))
        said, pending = self.step(inv_id, "age")
        self.assertIn("• 1 EDU improvement check, rolled by the bot when you save: a 1D100 over EDU (now 75) adds "
                      "1D10; EDU stops at 99.\nEarlier rolls are kept", said.description)
        with mock.patch("cocbot.characters.age.random.Random") as source:
            saved = self.click(pending.age_buttons["ag_btn_apply"].callback)[2]
            source.return_value.randint.assert_not_called()
        self.assertIn("Earlier rolls kept.", saved["embed"].description)
        self.assertIn("EDU check 1: rolled 80 against 75: +6 → 81.", saved["embed"].description)
        self.assertEqual(self.inv(inv_id).characteristics["EDU"], 81)

    def test_a_refused_split_comes_back_with_what_was_typed(self):
        inv_id = self.draft(52)
        _, view = self.step(inv_id, "age")
        _, (modal,), _ = self.click(view.age_buttons["ag_btn_split"].callback)
        set_input(modal.inputs["STR"], "9")
        _, _, kw = self.click(modal.on_submit)
        refused = kw["view"]
        self.assertEqual(self.row(refused), ("sheet.age", "open", None))
        copy, text = self.copy(refused.age_buttons["ag_btn_split"])
        self.assertIn("Pending decision · Age", text)
        _, (modal,), _ = self.click(copy.age_buttons["ag_btn_split"].callback)
        self.assertEqual(modal.inputs["STR"].default, "9")

    def test_keep_on_the_bio_form_closes_the_undo_for_every_copy(self):
        import discord
        from apps.discord_bot.sheet.editor import modal as editor_form
        from cocbot.characters.service import InvestigatorService
        inv_id = self.draft(35)
        with self.svc() as conn:
            InvestigatorService(conn).apply_age(ALICE, inv_id, {}, rng=SeqRandom([80, 6]))
        modal = self.build(lambda: editor_form(self.ctx(), self.inv(inv_id), "bio"))
        set_input(modal.age_input, "61")
        _, _, kw = self.click(modal.on_submit)
        asking = kw["view"]
        change, keep = asking.children
        self.assertEqual((change.label, change.style, keep.label, keep.style),
                         ("Undo and change the age", discord.ButtonStyle.danger, "Keep the age",
                          discord.ButtonStyle.secondary))
        other, text = self.copy(change)
        self.assertIn("Pending decision · Age", text)
        self.assertIn("60-69 is done again", text)
        self.assertEqual(other.question_id, asking.question_id)
        _, _, kw = self.click(keep.callback)
        self.assertEqual(kw["content"], "Nothing changed: the age stays.")
        self.assertEqual(self.row(asking), ("sheet.undo_age", "withdrawn", "cancel"))
        self.assertIn("This was already cancelled.", self.said(self.click(other.children[0].callback)))
        self.assertEqual(self.inv(inv_id).age, 35)
        view, text = self.copy(change)
        self.assertIsNone(view)
        self.assertTrue(text.startswith("This was already cancelled."), text)

    def test_cancel_on_an_older_undo_closes_it_and_other_sheet_step_receipts_stay(self):
        # The previous version stored the undo confirmation as sheet.step (the Age step with the undo flag).
        from apps.discord_bot.recovery.question_recovery import recover
        from cocbot.campaigns import questions as store
        from cocbot.characters.service import InvestigatorService
        from engine.errors import InvalidState
        from engine.storage.questions import finish
        inv_id = self.draft(35)
        with self.svc() as conn:
            InvestigatorService(conn).apply_age(ALICE, inv_id, {}, rng=SeqRandom([80, 6]))
        rev = self.inv(inv_id).rev

        def old(step, state):
            with self.svc() as conn, conn:
                return store.ask(conn, "sheet.step", dict(data=dict(guild=None, rev=rev, step=step, state=state),
                                                          prompt=None), "opener", user=ALICE, investigator=inv_id,
                                 channel=None)
        key = old("age", {"ag_undo": True})
        copies = [self.build(lambda: recover(self.db, ALICE, None, "en", custom=f"question:{key}:{s}"))[0]
                  for s in ("0a0a", "0b0b")]
        self.click(copies[0].age_buttons["action_cancel"].callback)
        self.assertIn("This was already cancelled.",
                      self.said(self.click(copies[1].age_buttons["ag_btn_undo_confirm"].callback)))
        view, text = self.build(lambda: recover(self.db, ALICE, None, "en", custom=f"question:{key}:0c0c"))
        self.assertIsNone(view)
        self.assertTrue(text.startswith("This was already cancelled."), text)
        self.assertEqual(self.inv(inv_id).characteristics["EDU"], 81)                    # still applied
        # Review also has a permanent Cancel. The archetype still gets the generic receipt.
        for step in ("review", "archetype"):
            with self.subTest(step=step):
                other = old(step, {})
                with self.svc() as conn, conn:
                    finish(conn, other, "withdrawn", str(ALICE), "cancel")
                with self.svc() as conn:
                    with self.assertRaises(InvalidState) as refused:
                        with store.answering(conn, other, ALICE, None, "x"):
                            pass
                code = "action_already_cancelled" if step == "review" else "fxc_form_replaced"
                self.assertEqual(refused.exception.args[0].code, code)
                _, text = self.build(lambda: recover(self.db, ALICE, None, "en", custom=f"question:{other}:0d0d"))
                notice = "This was already cancelled.\n" if step == "review" else ""
                self.assertEqual(text, notice + "Resume the draft with `/character edit investigator:%d` → **Occupation & skills**." % inv_id)

    def test_a_plain_age_write_from_another_channel_is_refused(self):
        from apps.discord_bot.creation.creation_views import render_step
        from apps.discord_bot.posts.panels import Ctx
        from tests import test_pulp_discord_creation as base
        from tests.fakes import fake_interaction, visible_reply
        inv_id = self.draft(30)
        rev = self.inv(inv_id).rev
        _, age = self.build(lambda: render_step(Ctx(self.db, ALICE, base.GUILD, "en", 901), inv_id, "age"))
        it = fake_interaction(ALICE)
        it.channel_id = 902
        self.arun(age.age_buttons["ag_btn_apply"].callback(it))
        self.assertIn("original channel", self.said(visible_reply(it)))
        self.assertEqual((self.inv(inv_id).rev, self.inv(inv_id).age_band), (rev, None))
