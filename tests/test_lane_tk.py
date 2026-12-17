"""Lane Tk: the Keeper picks the effect of Scary, Shadow and Handy before the roll (docs/PULP.md "Talents in play").

Expected values are authored here from the lane brief (the owner: "Those three should be before the roll"; "player
selects use talent -> keeper picks effect with a button -> player confirms or declines use -> roll happens"), never
computed by the code under test: the census of parts with two effects, the one-effect buttons as they were at e2236ea
(a bonus die below five net dice, a dropped penalty die below zero, one step easier above Regular), the settling table
of K3, and the dice of each roll (units first, then the tens dice). Mocked interactions, a real temporary database.
"""
import json
import re
import unittest

from cocbot.i18n import CATALOG, render
from cocbot.pulp import rules as R
from tests import test_pulp_discord_play as play
from tests.test_discord_layer import HAVE_DISCORD
from tests.test_pulp_talent_parts import ALL_TALENTS

ALICE, BOB, KEEPER, TABLE, LOUNGE, GUILD = play.ALICE, play.BOB, play.KEEPER, play.TABLE, play.LOUNGE, play.GUILD
CAROL = 444444444444444444          # an assistant Keeper of the campaign
DAVE = 555555555555555555           # the Keeper of ANOTHER campaign
ELSEWHERE = 700000000000000077      # that campaign's channel
CJK = re.compile(r"[一-鿿]")
NOT_USED = "The effect named in \x60declare:\x60 is not used"

# --- authored tables ------------------------------------------------------------------------------------------------
# K1: the parts whose data gives two effects (B5), and the subject each is rolled on here
TWO_EFFECTS = {("scary", "intimidate"): "intimidate", ("shadow", "stealth"): "stealth",
               ("handy", "repair"): "mechanical_repair"}
# K1: every part with ONE effect applied after the roll, its effect and a subject it acts on (as at e2236ea)
ONE_EFFECT = {("night_vision", "spot"): ("easier", "spot_hidden"), ("night_vision", "shoot"): ("drop_penalty", "handgun"),
              ("power_lifter", "lift"): ("bonus_die", "STR"), ("arcane_insight", "cast"): ("bonus_die", "POW"),
              ("fast_load", "load"): ("drop_penalty", "handgun"), ("beady_eye", "small"): ("drop_penalty", "handgun"),
              ("beady_eye", "melee"): ("drop_penalty", "handgun"), ("rapid_fire", "shots"): ("drop_penalty", "handgun")}


def _one_button(effect, difficulty, net):
    """The button rule at e2236ea for a part with one effect, written out."""
    return {"bonus_die": net < 5, "drop_penalty": net < 0, "easier": difficulty != "regular"}[effect]


SKILLS = {"Intimidate": 50, "Stealth": 50, "Mechanical Repair": 50, "Spot Hidden": 50, "Handgun": 50}
# K3: the effects possible by (difficulty, net dice as asked): "both", the one, or None
POSSIBLE = {("regular", 0): "bonus_die", ("regular", 5): None, ("hard", 0): "both", ("hard", 5): "easier",
            ("extreme", 0): "both", ("extreme", 5): "easier"}
# K3: who settles a part with both effects possible, by (roller, hidden)
BOTH_SETTLED_BY = {("participant, keeper rule", False): "keeper", ("participant, keeper rule", True): "player",
                   ("participant, player rule", False): "player", ("participant, player rule", True): "player",
                   ("outside a campaign", False): "player", ("outside a campaign", True): "player",
                   ("the Keeper in their own channel", False): "player",
                   ("the Keeper in their own channel", True): "player"}


class _Helpers(unittest.TestCase):
    pass


for _name in ("setUp", "tearDown", "arun", "conn", "inv", "set_res", "give", "pulp_cmd", "keeper_cmd", "campaign"):
    setattr(_Helpers, _name, getattr(play.PulpDiscordTests, _name))     # helpers only, no tests collected twice


class CensusDataTests(unittest.TestCase):
    def test_k1_exactly_three_parts_have_two_effects_and_the_one_effect_parts_are_as_before(self):
        two = {(k, p.id) for k in ALL_TALENTS for p in R.talent_parts(k) if R.keeper_choice(p.apply)}
        self.assertEqual(two, set(TWO_EFFECTS))
        one = {(k, p.id): p.apply[0] for k in ALL_TALENTS for p in R.talent_parts(k)
               if len(p.apply) == 1 and not p.declare}
        self.assertEqual(one, {k: v[0] for k, v in ONE_EFFECT.items()})
        walked = 0
        for difficulty in ("regular", "hard", "extreme"):
            for net in range(-5, 6):
                for apply in (("easier", "bonus_die"), ("bonus_die", "easier")):
                    self.assertIsNone(R.after_roll_effect(apply, net, difficulty))
                for effect in ("bonus_die", "drop_penalty", "easier"):
                    want = effect if _one_button(effect, difficulty, net) else None
                    self.assertEqual(R.after_roll_effect((effect,), net, difficulty), want, (effect, difficulty, net))
                walked += 1
        self.assertEqual(walked, 33)


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class KeeperPickTests(_Helpers):
    # --- fixtures ---
    def skill(self, name, value, uid=ALICE, iid=None):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(uid, iid or self.ada_id, name, value)

    def table(self):
        """Campaign Masks at TABLE with Ada joined (Pulp), CAROL its assistant; DAVE keeps campaign Other elsewhere."""
        from cocbot.campaigns.service import CampaignService
        for name, value in SKILLS.items():
            self.skill(name, value)
        for key in ("scary", "shadow", "handy"):
            self.give(key)
        self.cid = self.campaign()
        with self.conn() as c:
            svc = CampaignService(c)
            svc.set_assistant(KEEPER, self.cid, CAROL, True)
            svc.create(DAVE, "Other", channel_id=ELSEWHERE, guild_id=GUILD)
        return self.cid

    def rule(self, **changes):
        from cocbot.campaigns.service import CampaignService
        with self.conn() as c:
            CampaignService(c).set_rules(KEEPER, self.cid, **changes)

    def keeper_hero(self, talents=("scary",)):
        """K's own finished Pulp hero (a Keeper's personal hero rolling in their channel: no campaign context)."""
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        with self.conn() as c:
            svc = InvestigatorService(c)
            h = svc.create(KEEPER, "Kit", ruleset="pulp")
            PulpService(c).set_archetype(KEEPER, h.id, "beefcake")
            svc.set_characteristics(KEEPER, h.id, play.FULL)
            hid = svc.finalize(KEEPER, h.id).id
            svc.select(KEEPER, hid, GUILD)
            for k in talents:
                PulpService(c).add_talent(KEEPER, hid, k, "pulp", "award")
            for name, value in SKILLS.items():
                svc.set_skill(KEEPER, hid, name, value)
        return hid

    def check(self, subject="intimidate", difficulty="hard", declare="scary", uid=ALICE, channel=TABLE, bp=0,
              hidden=False, dice=(5, 2, 7, 7, 7, 7, 7)):
        play.feed(*dice)
        i = play.it(uid, channel)
        self.arun(self.bot.tree.get_command("check").callback(
            i, subject, bp, play.choice(difficulty) if difficulty else None, True, hidden, declare))
        return i

    def request(self, **kw):
        from apps.discord_bot.roll_views import KeeperPickView
        i = self.check(**kw)
        kind, args, k = i.response.calls[0]
        self.assertEqual(kind, "send_message")
        self.assertIsInstance(k.get("view"), KeeperPickView, play.text_of(i.response.calls[0]))
        return i, args[0], k["view"]

    def press(self, button, uid, dice=(), channel=TABLE):
        if dice:
            play.feed(*dice)
        p = play.it(uid, channel)
        self.arun(button.callback(p))
        return p

    def q(self, sql, *args):
        with self.conn() as c:
            return [tuple(r) for r in c.execute(sql, args)]

    def state(self):
        """Every table a request could touch, and the investigator's own row."""
        counts = tuple(self.q(f"SELECT COUNT(*) FROM {t}")[0][0]
                       for t in ("rolls", "roll_talents", "campaign_events", "pulp_events"))
        return counts, self.q("SELECT * FROM investigators WHERE investigator_id=?", self.ada_id), \
            self.q("SELECT * FROM campaign_investigators ORDER BY 1, 2")

    def last(self):
        return self.q("SELECT roll_id, bonus_penalty, difficulty, natural, visibility FROM rolls "
                      "ORDER BY roll_id DESC")[0]

    def ephemeral(self, press):
        kind, args, k = press.response.calls[0]
        self.assertEqual(kind, "send_message")
        self.assertTrue(k.get("ephemeral"))
        return args[0]

    # --- invariant 1: no button after the roll, in a campaign and outside; the service refuses ---------------------
    def test_i1_no_two_effect_part_ever_gets_a_button_and_one_effect_parts_keep_theirs(self):
        from cocbot.campaigns.checks import plan_check
        from cocbot.characters.service import CharacterError
        from cocbot.pulp.roll_talents import RollTalentService
        self.table()
        for key in ("night_vision", "power_lifter", "arcane_insight", "fast_load", "beady_eye", "rapid_fire"):
            self.give(key)
        subjects = sorted(set(TWO_EFFECTS.values()) | {s for _, s in ONE_EFFECT.values()})
        walked, refused = 0, 0
        with self.conn() as c:
            svc = RollTalentService(c)
            for channel in (TABLE, LOUNGE):
                for subject in subjects:
                    plan = plan_check(c, ALICE, GUILD, channel, subject)
                    for difficulty in ("regular", "hard", "extreme"):
                        for net in range(-5, 6):
                            roll = svc.check(plan, ALICE, guild_id=GUILD, channel_id=channel, bonus_penalty=net,
                                             difficulty=difficulty, talents_on=False).roll
                            got = {(b.talent_key, b.part_id): b.effect for b in svc.display(roll).buttons}
                            want = {part: effect for part, (effect, s) in ONE_EFFECT.items()
                                    if s == subject and _one_button(effect, difficulty, net)}
                            with self.subTest(channel=channel, subject=subject, difficulty=difficulty, net=net):
                                self.assertEqual(got, want)
                                walked += 1
                            for (key, pid), s in TWO_EFFECTS.items():
                                if s != subject:
                                    continue
                                for effect in ("easier", "bonus_die"):
                                    before = self.state()
                                    with self.assertRaises(CharacterError) as e:
                                        svc.apply(ALICE, roll.id, key, pid, effect, request_id=f"x{roll.id}{effect}")
                                    self.assertEqual(e.exception.args[0].code, "tk_apply_before_roll")
                                    self.assertEqual(self.state(), before)
                                    refused += 1
        self.assertEqual(walked, 2 * len(subjects) * 3 * 11)
        self.assertEqual(refused, 2 * 3 * 3 * 11 * 2)

    def test_i1_the_roll_message_tells_to_name_it_before_the_roll(self):
        from cocbot.preferences import set_language
        self.table()
        for lang in ("en", "zh", "both"):
            with self.conn() as c:
                set_language(c, ALICE, lang)
            i = self.check(declare=None, channel=LOUNGE)
            desc = i.response.calls[0][2]["embed"].description
            view = i.response.calls[0][2].get("view")
            with self.subTest(lang=lang):
                self.assertFalse([b for b in (view.apply_buttons if view else ()) if b.label.startswith("Scary")])
                # talent lines follow pulp_text.data_lang: Chinese in zh, English in en and bilingual
                self.assertIn(render("tk_part_declare_first", "zh" if lang == "zh" else "en"), desc)

    # --- invariant 2: the settling table ---------------------------------------------------------------------------
    def _plans(self):
        """(roller label, user, channel, rule) for the four rollers of the table."""
        return [("participant, keeper rule", ALICE, TABLE, "keeper"), ("participant, player rule", ALICE, TABLE, "player"),
                ("outside a campaign", ALICE, LOUNGE, "keeper"), ("the Keeper in their own channel", KEEPER, TABLE, "keeper")]

    def test_i2_the_settling_table(self):
        from cocbot.campaigns.checks import plan_check
        from cocbot.pulp.roll_talents import settle
        self.table()
        self.keeper_hero(("scary", "shadow", "handy"))
        walked = 0
        for who, uid, channel, rule in self._plans():
            self.rule(talent_pick=rule)
            for hidden in (False, True):
                for (key, pid), subject in TWO_EFFECTS.items():
                    part = next(p for p in R.talent_parts(key) if p.id == pid)
                    with self.conn() as c:
                        plan = plan_check(c, uid, GUILD, channel, subject, hidden=hidden)
                    for (difficulty, net), possible in POSSIBLE.items():
                        s = settle(plan, part, net, difficulty)
                        if possible is None:
                            want = ("impossible", ())
                        elif possible == "both":
                            want = (BOTH_SETTLED_BY[(who, hidden)], ("easier", "bonus_die"))
                        else:
                            want = ("one", (possible,))
                        with self.subTest(who=who, hidden=hidden, part=key, difficulty=difficulty, net=net):
                            self.assertEqual((s.who, s.effects), want)
                            walked += 1
        self.assertEqual(walked, 4 * 2 * 3 * 6)

    def test_i2_the_table_through_the_command(self):
        """/check declare:scary for each roller and hidden: Hard (both possible), Regular (one), Regular at five dice
        (none)."""
        self.table()
        self.keeper_hero()
        walked = 0
        for who, uid, channel, rule in self._plans():
            self.rule(talent_pick=rule)
            for hidden in (False, True):
                before = self.state()
                i = self.check(uid=uid, channel=channel, hidden=hidden)
                text = play.text_of(i.response.calls[0])
                with self.subTest(who=who, hidden=hidden, case="hard"):
                    if BOTH_SETTLED_BY[(who, hidden)] == "keeper":
                        self.assertNotIn("ephemeral", i.response.calls[0][2])
                        self.assertIn("A Keeper of this campaign picks its effect", text)
                    else:
                        self.assertIn("Say which use of Scary", text)
                        self.assertIn("scary:intimidate:easier", text)
                        self.assertIn("scary:intimidate:bonus_die", text)
                    self.assertEqual(self.state(), before)
                rolls = self.q("SELECT COUNT(*) FROM rolls")[0][0]
                self.check(uid=uid, channel=channel, hidden=hidden, difficulty=None)            # Regular: one
                with self.subTest(who=who, hidden=hidden, case="regular"):
                    self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], rolls + 1)
                    self.assertEqual(self.q("SELECT talent_key, how, effect FROM roll_talents ORDER BY row_id DESC")[0],
                                     ("scary", "declared", "bonus_die"))
                before = self.state()
                i = self.check(uid=uid, channel=channel, hidden=hidden, difficulty=None, bp=5)  # none possible
                with self.subTest(who=who, hidden=hidden, case="regular, five dice"):
                    self.assertIn("Scary cannot give a bonus die on this roll", play.text_of(i.response.calls[0]))
                    self.assertEqual(self.state(), before)
                walked += 1
        self.assertEqual(walked, 8)

    # --- K4: declare and the list ---------------------------------------------------------------------------------
    def test_k4_declare_list_follows_who_settles(self):
        self.table()
        cb = self.bot.tree.get_command("check")._params["declare"].autocomplete

        def ask(difficulty=None, bp=0, hidden=False, channel=TABLE):
            i = play.it(ALICE, channel)
            i.namespace.target_or_skill = "intimidate"
            if difficulty:
                i.namespace.difficulty = play.choice(difficulty)
            i.namespace.bonus_penalty = bp
            i.namespace.hidden = hidden
            return [(c.name, c.value) for c in self.arun(cb(i, ""))]
        keeper = [("Scary: the Keeper picks the effect (before the roll)", "scary:intimidate")]
        both = [("Scary: the roll one difficulty level easier", "scary:intimidate:easier"),
                ("Scary: a bonus die", "scary:intimidate:bonus_die")]
        self.assertEqual(ask("hard"), keeper)
        self.assertEqual(ask("extreme"), keeper)
        self.assertEqual(ask("hard", hidden=True), both)
        self.assertEqual(ask("hard", channel=LOUNGE), both)
        self.assertEqual(ask(), [("Scary: a bonus die", "scary:intimidate:bonus_die")])
        self.assertEqual(ask("hard", bp=5), [("Scary: the roll one difficulty level easier", "scary:intimidate:easier")])
        self.assertEqual(ask(bp=5), [])
        self.rule(talent_pick="player")
        self.assertEqual(ask("hard"), both)

    def test_k4_an_effect_typed_where_the_keeper_picks_is_not_used(self):
        self.table()
        for value in ("scary", "scary:intimidate", "scary:intimidate:bonus_die", "Scary:intimidate:easier"):
            before = self.state()
            _, text, view = self.request(declare=value)
            with self.subTest(value=value):
                self.assertEqual(self.state(), before)
                self.assertEqual(view.effects, ("easier", "bonus_die"))
                (self.assertIn if value.count(":") == 2 else self.assertNotIn)(NOT_USED, text)

    # --- invariants 3, 4, 5: the request rolls nothing; who may press; one roll ----------------------------------
    def test_i3_a_request_rolls_nothing(self):
        self.table()
        before = self.state()
        i, text, view = self.request()
        self.assertEqual(self.state(), before)
        self.assertNotIn("ephemeral", i.response.calls[0][2])
        self.assertIn("Ada · User asks to use **Scary** on **Intimidate** (Hard)", text)
        self.assertEqual(sorted(view.pick_buttons), ["bonus_die", "easier"])
        self.assertIsNone(view.roll_with_button)
        self.press(view.pick_buttons["easier"], KEEPER)
        self.assertEqual(self.state(), before)                  # the Keeper's pick writes nothing either

    def test_i4_who_may_press(self):
        self.table()
        _, text, view = self.request()
        for uid in (ALICE, BOB, DAVE):
            before = self.state()
            p = self.press(view.pick_buttons["easier"], uid)
            with self.subTest(picker=uid):
                self.assertIn("Only a Keeper of this campaign can pick the effect", self.ephemeral(p))
                self.assertIsNone(view.pick)
                self.assertIsNone(view.roll_with_button)
                self.assertEqual(self.state(), before)
        for uid in (KEEPER, CAROL, BOB):
            for button in (view.roll_without_button, view.cancel_button):
                p = self.press(button, uid)
                with self.subTest(roller_button=button.label, uid=uid):
                    self.assertIn("Only the player who asked can roll or cancel this", self.ephemeral(p))
        for uid, effect in ((KEEPER, "easier"), (CAROL, "bonus_die"), (KEEPER, "easier")):
            p = self.press(view.pick_buttons[effect], uid)
            kind, _, k = p.response.calls[0]
            with self.subTest(keeper=uid, effect=effect):
                self.assertEqual(kind, "edit_message")
                self.assertEqual(view.pick, effect)
                self.assertIs(k["view"], view)
                self.assertIn(render(f"pp_apply_{effect}", "en"), k["content"])
                self.assertIsNotNone(view.roll_with_button)
        p = self.press(view.roll_with_button, KEEPER)
        self.assertIn("Only the player who asked", self.ephemeral(p))
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], 0)

    def test_i5_one_roll_and_then_the_request_is_closed(self):
        from apps.discord_bot.roll_views import run_check
        self.table()
        i, _, view = self.request()
        self.press(view.pick_buttons["bonus_die"], KEEPER)
        first = self.press(view.roll_with_button, ALICE, dice=(5, 2, 7))
        self.assertEqual(first.response.calls[0][0], "edit_message")
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], 1)
        for button, uid in ((view.roll_with_button, ALICE), (view.roll_without_button, ALICE),
                            (view.cancel_button, ALICE), (view.pick_buttons["easier"], KEEPER)):
            p = self.press(button, uid, dice=(1, 1, 1))
            with self.subTest(button=button.label):
                self.assertIn("This request is closed", self.ephemeral(p))
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], 1)
        self.assertTrue(view.is_finished())
        # the same request id at the service: the stored roll, replayed, nothing written
        before = self.state()
        _, out = run_check(self.db, ALICE, GUILD, TABLE, view.args, "en", i.id, declare="scary:intimidate:bonus_die",
                           keeper_picked=True)
        self.assertTrue(out.replayed)
        self.assertEqual(out.roll.id, self.last()[0])
        self.assertEqual(self.state(), before)
        # a cancelled request: every button refuses
        _, _, view = self.request()
        p = self.press(view.cancel_button, ALICE)
        self.assertEqual(p.response.calls[0][0], "edit_message")
        self.assertIn("withdrew the request", p.response.calls[0][2]["content"])
        self.assertIsNone(p.response.calls[0][2]["view"])
        for button, uid in ((view.roll_without_button, ALICE), (view.pick_buttons["easier"], KEEPER),
                            (view.cancel_button, ALICE)):
            self.assertIn("This request is closed", self.ephemeral(self.press(button, uid)))
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], 1)

    # --- invariant 6: the roll is the declared roll ------------------------------------------------------------------
    def test_i6_the_roll_is_the_declared_roll(self):
        """One Hard Intimidate roll per effect with fixed dice, against a hand-written expectation, and the same roll
        declared by the player with /check declare:scary:intimidate:<effect> in a player-rule campaign."""
        self.table()
        # (effect, dice, rolls row: net dice, difficulty, natural)
        expected = [("easier", (5, 2), (0, "regular", 25)), ("bonus_die", (5, 7, 2), (1, "hard", 25))]
        for effect, dice, row in expected:
            i, _, view = self.request()
            self.press(view.pick_buttons[effect], KEEPER)
            p = self.press(view.roll_with_button, ALICE, dice=dice)
            rid = self.last()[0]
            with self.subTest(effect=effect):
                self.assertEqual(self.last()[1:4], row)
                self.assertEqual(self.q("SELECT talent_key, part_id, how, effect, luck_cost, actor_user_id, request_id "
                                        "FROM roll_talents WHERE roll_id=?", rid),
                                 [("scary", "intimidate", "declared", effect, 0, str(ALICE), str(i.id))])
                desc = p.response.calls[0][2]["embed"].description
                self.assertIn(f"**Scary**: declared before the roll: {render(f'pp_apply_{effect}', 'en')}, applied "
                              f"by the bot.", desc)
                self.assertIsNone(p.response.calls[0][2]["content"])
        self.rule(talent_pick="player")
        for effect, dice, row in expected:
            self.check(declare=f"scary:intimidate:{effect}", dice=dice)
            with self.subTest(effect=effect, by="player"):
                self.assertEqual(self.last()[1:4], row)

    def test_i6_the_keepers_history_line_reads_as_for_a_declared_part(self):
        from cocbot.campaigns.service import CampaignService
        from cocbot.ui.keeper_text import event_line
        self.table()
        self.rule(roll_visibility="private")
        _, _, view = self.request()
        self.press(view.pick_buttons["bonus_die"], KEEPER)
        self.press(view.roll_with_button, ALICE, dice=(5, 7, 2))
        with self.conn() as c:
            evs = [e for e in CampaignService(c).history(KEEPER, self.cid) if e.kind == "roll"]
        self.assertEqual(len(evs), 1)
        self.assertIn("🤖 Auto · Scary: declared before the roll: a bonus die", event_line(evs[0], "en"))
        self.assertIn(f"#{self.last()[0]} Intimidate 50 (hard)", event_line(evs[0], "en"))

    # --- invariant 7: fresh at the roll ------------------------------------------------------------------------------
    def test_i7_the_press_follows_the_state_at_the_press(self):
        from cocbot.pulp.service import PulpService
        self.table()
        # the talent lost between the request and the press: refused, nothing written, the request still open
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], KEEPER)
        with self.conn() as c:
            PulpService(c).remove_talent(ALICE, self.ada_id, "scary")
        before = self.state()
        p = self.press(view.roll_with_button, ALICE, dice=(5, 2))
        self.assertIn("does not have Scary", self.ephemeral(p))
        self.assertEqual(self.state(), before)
        self.assertFalse(view.closed)
        p = self.press(view.roll_without_button, ALICE, dice=(5, 2))      # still open: rolls without the talent
        self.assertEqual(p.response.calls[0][0], "edit_message")
        self.assertEqual(self.last()[1:4], (0, "hard", 25))
        self.assertEqual(self.q("SELECT COUNT(*) FROM roll_talents WHERE roll_id=?", self.last()[0])[0][0], 0)
        self.give("scary")
        # the rule switched to the player between the pick and the press: the roll is made, with the effect picked
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], KEEPER)
        self.rule(talent_pick="player")
        p = self.press(view.roll_with_button, ALICE, dice=(5, 2))
        self.assertEqual(p.response.calls[0][0], "edit_message")
        self.assertEqual(self.last()[1:5], (0, "regular", 25, "public"))
        self.rule(talent_pick="keeper")
        # the campaign's visibility changed to private: the roll is made private
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], KEEPER)
        self.rule(roll_visibility="private")
        p = self.press(view.roll_with_button, ALICE, dice=(5, 2))
        self.assertEqual(self.last()[4], "private")
        self.assertIn("its result is private", p.response.calls[0][2]["content"])
        self.assertTrue(p.followup.calls[0][1]["ephemeral"])
        # and back to public: the request message becomes the result
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], KEEPER)
        self.rule(roll_visibility="public")
        p = self.press(view.roll_with_button, ALICE, dice=(5, 2))
        self.assertEqual(self.last()[4], "public")
        self.assertIsNotNone(p.response.calls[0][2]["embed"])
        self.assertEqual(p.followup.calls, [])

    # --- invariant 8: a private campaign ----------------------------------------------------------------------------
    def test_i8_private_campaign_public_request_private_result(self):
        self.table()
        self.rule(roll_visibility="private")
        i, text, view = self.request(dice=())
        self.assertNotIn("ephemeral", i.response.calls[0][2])                   # the request is public
        self.press(view.pick_buttons["bonus_die"], KEEPER)
        events = self.q("SELECT COUNT(*) FROM campaign_events WHERE kind='roll'")[0][0]
        p = self.press(view.roll_with_button, ALICE, dice=(5, 7, 2))           # 25 against Hard 25
        kind, _, k = p.response.calls[0]
        self.assertEqual(kind, "edit_message")
        self.assertIsNone(k["embed"])
        self.assertIsNone(k["view"])
        line = k["content"]
        self.assertEqual(line.count("\n"), 0)
        for shown in ("25", "75", "uccess", "ail", "Critical", "Fumble", "🎲"):
            self.assertNotIn(shown, line)
        self.assertEqual(len(p.followup.calls), 1)
        _, fk = p.followup.calls[0]
        self.assertTrue(fk["ephemeral"])
        self.assertIn("25", fk["embed"].description)
        rid = self.last()[0]
        self.assertEqual(self.q("SELECT COUNT(*) FROM campaign_events WHERE kind='roll'")[0][0], events + 1)
        self.assertEqual(self.q("SELECT ref_id FROM campaign_events WHERE kind='roll' ORDER BY event_id DESC")[0][0],
                         rid)

    # --- invariant 9: the rule -----------------------------------------------------------------------------------------
    def test_i9_the_rule_through_keeper_rules(self):
        from cocbot.campaigns.rules import CampaignRules
        from cocbot.campaigns.service import CampaignService
        from cocbot.ui.keeper_text import rules_summary
        self.table()
        call = self.keeper_cmd("rules", play.it(KEEPER, TABLE))
        self.assertIn("two-effect talents (Scary, Shadow, Handy): the Keeper picks the effect", play.text_of(call))
        call = self.keeper_cmd("rules", play.it(KEEPER, TABLE), talent_pick=play.choice("player"))
        self.assertIn("the player picks the effect", play.text_of(call))
        with self.conn() as c:
            _, rules = CampaignService(c).rules(KEEPER, self.cid)
        self.assertEqual(rules.talent_pick, "player")
        self.assertNotIn("two-effect", rules_summary(CampaignRules(), "en"))          # a standard 7e campaign
        self.assertIn("由守秘人选择效果", rules_summary(CampaignRules(ruleset="pulp"), "zh"))
        both = rules_summary(CampaignRules(ruleset="pulp", talent_pick="player"), "both")
        self.assertEqual(both.count("the player picks the effect"), 1)
        self.assertEqual(both.count("由玩家选择效果"), 1)
        for line in both.split("\n"):
            self.assertFalse("the player picks" in line and "由玩家选择效果" in line, line)


class RuleTests(unittest.TestCase):
    def test_i9_an_older_row_reads_keeper_player_stores_and_bad_values_are_refused(self):
        from cocbot.campaigns.rules import CampaignRules, RulesError, from_json, validate
        older = ('{"critical_max": 1, "fumble": "raw", "luck_spending": true, "roll_visibility": "public", '
                 '"ruleset": "pulp", "schema": 1}')
        self.assertEqual(from_json(older).talent_pick, "keeper")
        self.assertEqual(CampaignRules().to_json(),
                         '{"critical_max": 1, "fumble": "raw", "luck_spending": false, "roll_visibility": "public", '
                         '"schema": 1}')
        player = validate({"talent_pick": "player"})
        self.assertEqual(json.loads(player.to_json())["talent_pick"], "player")
        self.assertEqual(from_json(player.to_json()).talent_pick, "player")
        self.assertNotIn("talent_pick", json.loads(validate({"talent_pick": "keeper"}).to_json()))
        for bad in ("Keeper", "both", "", None, 1, True, ["keeper"]):
            with self.subTest(value=bad), self.assertRaises(RulesError) as e:
                validate({"talent_pick": bad})
            self.assertEqual(e.exception.args[0].code, "tk_rules_talent_pick")


class StringTests(unittest.TestCase):
    CODES = [c for c in CATALOG if c.startswith("tk_")]

    def test_i10_every_string_in_both_languages(self):
        self.assertEqual(len(self.CODES), 20)
        for code in self.CODES:
            en, zh = CATALOG[code]
            with self.subTest(code=code):
                self.assertEqual(set(re.findall(r"{(\w+)}", en)), set(re.findall(r"{(\w+)}", zh)))
                self.assertIsNone(CJK.search(en))
                if code != "tk_rules_pulp":                     # "{pulp} · {pick}": no words of its own
                    self.assertRegex(zh, CJK)
                    self.assertNotEqual(en, zh)

    @unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
    def test_i10_the_request_and_its_buttons_fit_in_every_language(self):
        import asyncio
        from apps.discord_bot.roll_views import CheckArgs, KeeperPickView

        async def build(lang, pick):
            v = KeeperPickView(":memory:", roller=ALICE, display_name="User", hero="Ada", lang=lang, guild_id=GUILD,
                               channel_id=TABLE, request_id=1, campaign_id=1, args=CheckArgs("handgun", 0, "extreme"),
                               talent_key="handy", part_id="repair", effects=("easier", "bonus_die"),
                               skill="Operate Heavy Machinery", typed="easier")
            v.pick, v.picked_by = pick, "Keeper"
            v._draw()
            return v
        loop = asyncio.new_event_loop()
        try:
            for lang in ("en", "zh", "both"):
                for pick in (None, "easier", "bonus_die"):
                    v = loop.run_until_complete(build(lang, pick))
                    text = v.content()
                    with self.subTest(lang=lang, pick=pick):
                        self.assertLessEqual(len(text), 2000)
                        self.assertEqual(len(v.children), 4 if pick is None else 5)
                        for item in v.children:
                            self.assertLessEqual(len(item.label), 80)
                            self.assertFalse(item.label.endswith("…"), item.label)
                        for line in text.split("\n"):           # one language per line in bilingual mode
                            if lang == "both" and CJK.search(line):
                                for english in ("asks to use", "Waiting for", "Picked by", "the roll one difficulty",
                                                "is not used"):
                                    self.assertNotIn(english, line)
                            elif lang == "both":
                                self.assertIsNone(CJK.search(line), line)
                        if lang == "both":
                            self.assertEqual(len(text.split("\n")), 6)
                        if lang == "zh":
                            self.assertNotIn("asks to use", text)
                            self.assertNotIn("Extreme", text)
        finally:
            loop.close()

    def test_i10_one_line_per_refusal_and_answer_in_both(self):
        for code in ("tk_not_keeper", "tk_not_roller", "tk_closed", "tk_apply_before_roll", "tk_rules_talent_pick"):
            text = render(code, "both", talent="Scary", modes="keeper, player")
            with self.subTest(code=code):
                parts = text.split("\n") if "\n" in text else text.split(" / ")
                self.assertEqual(len(parts), 2)
                self.assertIsNone(CJK.search(parts[0]))
                self.assertRegex(parts[1], CJK)


if __name__ == "__main__":
    unittest.main()
