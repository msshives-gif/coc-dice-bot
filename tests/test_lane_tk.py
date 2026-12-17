"""Lane Tk: the Keeper picks the effect of Scary, Shadow and Handy before the roll (docs/PULP.md "Talents in play").

Expected values are authored here from the lane brief (the owner: "Those three should be before the roll"; "player
selects use talent -> keeper picks effect with a button -> player confirms or declines use -> roll happens"), never
computed by the code under test: the census of parts with two effects, the one-effect buttons as they were at e2236ea
(a bonus die below five net dice, a dropped penalty die below zero, one step easier above Regular), the settling table
of K3, and the dice of each roll (units first, then the tens dice). Mocked interactions, a real temporary database.
Lane Tk2 (the z-tests): a request pinned to its campaign and investigator, one press at a time, its window counted from
the posting, names that ping nobody, the messages' wording and the bilingual rules summary, authored from that brief.
Lane Tk3 (the y-tests): a roll press that fails closes its request, every press acknowledged before it waits its turn,
the window counted from the sending, a pick that did not land, a pick in a channel that left the campaign, and the two
tests review B showed missing, authored from that brief.
"""
import asyncio
import json
import re
import unittest

from cocbot.i18n import CATALOG, render
from cocbot.pulp import rules as R
from tests import test_pulp_discord_play as play
from tests.test_discord_layer import HAVE_DISCORD, FakeResponse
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


def _it(uid, channel, landed=None, gate=None, response=None):
    """Lane Tk3, Y2: play.it's interaction with what a press that was acknowledged answers through: Discord's edit of
    the original response (the request's message), recorded in ``edits``; it needs the press acknowledged first, and
    the fake response still allows one first response. Lane Tk2, Z2: the edit lands only once ``gate`` is set (None:
    at once), noting the order in which edits land in ``landed`` as (user, keyword arguments)."""
    p = play.it(uid, channel)
    if response is not None:
        p.response = response
    p.edits = []

    async def edit_original_response(*a, **k):
        assert p.response.is_done(), "the original response edited before the press was acknowledged"
        if gate is not None:
            await gate.wait()
        p.edits.append(("edit_original_response", a, k))
        if landed is not None:
            landed.append((uid, k))
    p.edit_original_response = edit_original_response
    return p


class _Deadline(FakeResponse):
    """Lane Tk3, Y2: a response past Discord's deadline for a first response once ``expired`` is set: any first
    response then fails as Discord answers it (404, Unknown interaction)."""
    expired = False

    async def _record(self, kind, *a, **k):
        if self.expired:
            import discord
            from types import SimpleNamespace
            raise discord.NotFound(SimpleNamespace(status=404, reason="Not Found"),
                                   {"code": 10062, "message": "Unknown interaction"})
        await super()._record(kind, *a, **k)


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
        p = _it(uid, channel)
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
        """The answer only the presser sees: a follow-up, the press having been acknowledged (lane Tk3, Y2)."""
        self.assertEqual(press.response.calls, [("defer", (), {})])
        args, k = press.followup.calls[0]
        self.assertTrue(k.get("ephemeral"))
        return args[0]

    def shown(self, press):
        """The one edit of the request's message a press made, through the original response (lane Tk3, Y2)."""
        self.assertEqual(press.response.calls, [("defer", (), {})])
        self.assertEqual(len(press.edits), 1, press.edits)
        return press.edits[0]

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
            kind, _, k = self.shown(p)
            with self.subTest(keeper=uid, effect=effect):
                self.assertEqual(kind, "edit_original_response")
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
        self.assertEqual(self.shown(first)[0], "edit_original_response")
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
        self.assertEqual(self.shown(p)[0], "edit_original_response")
        self.assertIn("withdrew the request", self.shown(p)[2]["content"])
        self.assertIsNone(self.shown(p)[2]["view"])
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
                desc = self.shown(p)[2]["embed"].description
                self.assertIn(f"**Scary**: declared before the roll: {render(f'pp_apply_{effect}', 'en')}, applied "
                              f"by the bot.", desc)
                self.assertIsNone(self.shown(p)[2]["content"])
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
        self.assertEqual(self.shown(p)[0], "edit_original_response")
        self.assertEqual(self.last()[1:4], (0, "hard", 25))
        self.assertEqual(self.q("SELECT COUNT(*) FROM roll_talents WHERE roll_id=?", self.last()[0])[0][0], 0)
        self.give("scary")
        # the rule switched to the player between the pick and the press: the roll is made, with the effect picked
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], KEEPER)
        self.rule(talent_pick="player")
        p = self.press(view.roll_with_button, ALICE, dice=(5, 2))
        self.assertEqual(self.shown(p)[0], "edit_original_response")
        self.assertEqual(self.last()[1:5], (0, "regular", 25, "public"))
        self.rule(talent_pick="keeper")
        # the campaign's visibility changed to private: the roll is made private
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], KEEPER)
        self.rule(roll_visibility="private")
        p = self.press(view.roll_with_button, ALICE, dice=(5, 2))
        self.assertEqual(self.last()[4], "private")
        self.assertIn("its result is private", self.shown(p)[2]["content"])
        self.assertTrue(p.followup.calls[0][1]["ephemeral"])
        # and back to public: the request message becomes the result
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], KEEPER)
        self.rule(roll_visibility="public")
        p = self.press(view.roll_with_button, ALICE, dice=(5, 2))
        self.assertEqual(self.last()[4], "public")
        self.assertIsNotNone(self.shown(p)[2]["embed"])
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
        kind, _, k = self.shown(p)
        self.assertEqual(kind, "edit_original_response")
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

    # --- lane Tk2, Z1: a request is pinned to the campaign and the investigator it was made for --------------------
    GONE = ("Ada · User's request to use **Scary** on **Intimidate** no longer applies. Nothing was rolled; a new "
            "`/check` starts afresh.")
    WHY_CAMPAIGN = "⚠️ This channel is no longer the table of the campaign this request was made in, so nothing was rolled."
    WHY_HERO = ("⚠️ The investigator this request was made for is no longer the one you play in this campaign, so nothing "
                "was rolled.")
    WAITING = ("🎭 Ada · User asks to use **Scary** on **Intimidate** (Hard). A Keeper of this campaign picks its effect.\n"
               "Waiting for a Keeper. Meanwhile Ada · User can roll without the talent or cancel.")

    def everything(self):
        """The row count of every table in the database."""
        with self.conn() as c:
            names = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' "
                                             "AND name NOT LIKE 'sqlite_%'")]
            return {n: c.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0] for n in names}

    def _unlink(self):
        from cocbot.campaigns.service import CampaignService
        with self.conn() as c:
            CampaignService(c).unlink_channel(KEEPER, self.cid, TABLE)

    def _relink(self):
        """Review B's case: the channel moves to DAVE's campaign Other (Pulp, private rolls), where Ada plays too."""
        from cocbot.campaigns.service import CampaignService
        self._unlink()
        with self.conn() as c:
            svc = CampaignService(c)
            other = svc.campaign_for_channel(ELSEWHERE).id
            svc.set_rules(DAVE, other, ruleset="pulp", roll_visibility="private")
            svc.invite(DAVE, other, ALICE)
            svc.join(ALICE, other, self.ada_id)
            svc.link_channel(DAVE, other, TABLE, guild_id=GUILD)

    def _archive(self):
        with self.conn() as c:
            c.execute("UPDATE campaigns SET status='archived' WHERE campaign_id=?", (self.cid,))
            c.commit()

    def _leave(self):
        from cocbot.campaigns.service import CampaignService
        with self.conn() as c:
            CampaignService(c).leave(ALICE, self.cid)

    def _rejoin(self):
        """Review B's case: the roller leaves and joins again with Newt, Intimidate 80, who holds Scary too."""
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        self._leave()
        with self.conn() as c:
            svc = InvestigatorService(c)
            h = svc.create(ALICE, "Newt", ruleset="pulp")
            PulpService(c).set_archetype(ALICE, h.id, "beefcake")
            svc.set_characteristics(ALICE, h.id, play.FULL)
            newt = svc.finalize(ALICE, h.id).id
            PulpService(c).add_talent(ALICE, newt, "scary", "pulp", "award")
            svc.set_skill(ALICE, newt, "Intimidate", 80)
            CampaignService(c).invite(KEEPER, self.cid, ALICE)
            CampaignService(c).join(ALICE, self.cid, newt)

    def test_z1_a_request_rolls_only_for_its_campaign_and_investigator(self):
        cases = [("channel unlinked", self._unlink, self.WHY_CAMPAIGN),
                 ("relinked to another campaign", self._relink, self.WHY_CAMPAIGN),
                 ("campaign archived", self._archive, self.WHY_CAMPAIGN),
                 ("roller left", self._leave, self.WHY_HERO),
                 ("rejoined with another hero holding Scary", self._rejoin, self.WHY_HERO)]
        walked = 0
        for name, change, why in cases:
            for with_talent in (True, False):
                if walked:
                    self.tearDown()
                    self.setUp()
                self.table()
                _, _, view = self.request()
                self.press(view.pick_buttons["bonus_die"], KEEPER)
                change()
                before = (self.everything(), self.state())
                button = view.roll_with_button if with_talent else view.roll_without_button
                p = self.press(button, ALICE, dice=(5, 7, 2))
                with self.subTest(case=name, with_talent=with_talent):
                    kind, _, k = self.shown(p)
                    self.assertEqual(kind, "edit_original_response")
                    self.assertEqual((k["content"], k["embed"], k["view"]), (self.GONE, None, None))
                    self.assertEqual(p.followup.calls, [((why,), {"ephemeral": True})])
                    self.assertEqual((self.everything(), self.state()), before)        # no row in any table
                    self.assertTrue(view.closed)
                    self.assertTrue(view.is_finished())
                    for b, uid in ((view.roll_without_button, ALICE), (view.pick_buttons["easier"], KEEPER)):
                        self.assertEqual(self.ephemeral(self.press(b, uid, dice=(1, 1, 1))), "⚠️ This request is closed.")
                    self.assertEqual(self.everything(), before[0])
                walked += 1
        self.assertEqual(walked, 10)

    def test_z1_a_pick_by_someone_no_longer_a_keeper_is_cleared(self):
        from cocbot.campaigns.service import CampaignService
        self.table()
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], CAROL)                          # the assistant picks
        with self.conn() as c:
            CampaignService(c).set_assistant(KEEPER, self.cid, CAROL, False)    # and is demoted
        before = (self.everything(), self.state())
        p = self.press(view.roll_with_button, ALICE, dice=(5, 2))
        kind, _, k = self.shown(p)
        self.assertEqual(kind, "edit_original_response")
        self.assertEqual((k["content"], k["embed"]), (self.WAITING, None))
        self.assertIs(k["view"], view)
        self.assertEqual(p.followup.calls, [(("⚠️ Whoever picked the effect is no longer a Keeper of this campaign: the "
                                              "pick was cleared and nothing was rolled. Wait for a Keeper to pick "
                                              "again.",), {"ephemeral": True})])
        self.assertEqual((self.everything(), self.state()), before)
        self.assertEqual((view.pick, view.roll_with_button, view.closed), (None, None, False))
        self.assertEqual(self.ephemeral(self.press(view.pick_buttons["bonus_die"], CAROL)),
                         "⚠️ Only a Keeper of this campaign can pick the effect.")
        self.press(view.pick_buttons["easier"], KEEPER)                         # a Keeper picks again: it rolls
        p = self.press(view.roll_with_button, ALICE, dice=(5, 2))
        self.assertEqual(self.shown(p)[0], "edit_original_response")
        self.assertEqual(self.last()[1:4], (0, "regular", 25))

    def test_z1_controls_the_hero_values_and_the_rules_at_the_press(self):
        """What Z1 leaves fresh at the press: the skill's value (the rule and the visibility: test_i7)."""
        self.table()
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], KEEPER)
        self.skill("Intimidate", 90)
        p = self.press(view.roll_with_button, ALICE, dice=(5, 2))
        self.assertEqual(self.shown(p)[0], "edit_original_response")
        self.assertEqual(self.q("SELECT target, difficulty, natural FROM rolls ORDER BY roll_id DESC")[0],
                         (90, "regular", 25))

    # --- lane Tk2, Z2: one press at a time; the roll is the pick on the roller's screen ------------------------------
    def _overlap(self, first, second, dice=(), past_deadline=False):
        """Press ``first`` with its message edit held until ``second`` has been pressed too, as Discord can deliver
        two presses while the first one's answer is on its way. Returns (the message edits in the order they landed,
        the first press, the second). Lane Tk3, Y2: ``past_deadline``: the second press's deadline for a first
        response passes while the first one's answer is held."""
        landed = []
        gate = asyncio.Event()
        (b1, u1), (b2, u2) = first, second
        p1, p2 = _it(u1, TABLE, landed, gate), _it(u2, TABLE, landed, response=_Deadline())
        if dice:
            play.feed(*dice)

        async def run():
            t1 = asyncio.ensure_future(b1.callback(p1))
            for _ in range(5):
                await asyncio.sleep(0)
            t2 = asyncio.ensure_future(b2.callback(p2))
            for _ in range(5):
                await asyncio.sleep(0)
            p2.response.expired = past_deadline
            gate.set()
            await asyncio.gather(t1, t2)
        self.arun(run())
        return landed, p1, p2

    def test_z2_a_pick_change_then_a_roll_press(self):
        self.table()
        # "Roll with it" on the screen that showed easier, pressed while the change to a bonus die is on its way
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], KEEPER)
        shown = view.roll_with_button
        landed, k, a = self._overlap((view.pick_buttons["bonus_die"], KEEPER), (shown, ALICE), dice=(5, 2))
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], 0)
        self.assertEqual(self.ephemeral(a), "⚠️ The Keeper's pick changed before your roll: nothing was rolled. The "
                                            "request shows the current pick.")
        self.assertEqual([who for who, _ in landed], [KEEPER])
        self.assertIn("Picked by User: **a bonus die**.", landed[-1][1]["content"])
        self.assertFalse(view.closed)
        p = self.press(view.roll_with_button, ALICE, dice=(5, 7, 2))           # the screen now shows a bonus die
        self.assertEqual(self.shown(p)[0], "edit_original_response")
        self.assertEqual(self.q("SELECT effect FROM roll_talents"), [("bonus_die",)])
        self.assertEqual(self.last()[1:4], (1, "hard", 25))
        # "Roll without the talent" and "Cancel" pressed while a pick change is on its way: the last edit is theirs
        for button, final in (("roll_without_button", "result"), ("cancel_button", "cancel")):
            _, _, view = self.request()
            self.press(view.pick_buttons["easier"], KEEPER)
            rolls = self.q("SELECT COUNT(*) FROM rolls")[0][0]
            landed, k, a = self._overlap((view.pick_buttons["bonus_die"], KEEPER), (getattr(view, button), ALICE),
                                         dice=(5, 2))
            with self.subTest(button=button):
                self.assertEqual([who for who, _ in landed], [KEEPER, ALICE])
                last = landed[-1][1]
                if final == "result":
                    self.assertIsNone(last["content"])
                    self.assertIsNotNone(last["embed"])
                    self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], rolls + 1)
                    self.assertEqual(self.q("SELECT COUNT(*) FROM roll_talents WHERE roll_id=?", self.last()[0]),
                                     [(0,)])
                else:
                    self.assertEqual(last["content"], "Ada · User withdrew the request to use **Scary** on "
                                                      "**Intimidate**. Nothing was rolled.")
                    self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], rolls)
                    self.assertIsNone(last["view"])
                self.assertIsNot(last["view"], view)                            # never the request again

    def test_z2_a_roll_press_then_a_pick_change(self):
        self.table()
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], KEEPER)
        landed, a, k = self._overlap((view.roll_with_button, ALICE), (view.pick_buttons["bonus_die"], KEEPER),
                                     dice=(5, 2))
        self.assertEqual(self.q("SELECT effect FROM roll_talents"), [("easier",)])     # what the roller's press carried
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], 1)
        self.assertEqual(self.last()[1:4], (0, "regular", 25))
        self.assertEqual(self.ephemeral(k), "⚠️ This request is closed.")
        self.assertEqual([who for who, _ in landed], [ALICE])                    # the result, never the request again
        self.assertIsNot(landed[-1][1]["view"], view)
        self.assertIsNone(landed[-1][1]["content"])
        self.assertIsNotNone(landed[-1][1]["embed"])

    # --- lane Tk2, Z3: the window is counted from the posting --------------------------------------------------------
    def test_z3_the_request_ends_thirty_minutes_after_it_was_posted(self):
        from unittest import mock
        ended = ("⚠️ This request has ended: it lasts 30 minutes from when it was posted. Nothing was rolled; a new "
                 "`/check` starts afresh.")
        clock = [1000.0]
        self.table()
        with mock.patch("apps.discord_bot.roll_views.monotonic", lambda: clock[0]):
            _, _, view = self.request()
            clock[0] = 1000.0 + 28 * 60                                         # minute 28: a bystander, a pick
            self.assertEqual(self.ephemeral(self.press(view.cancel_button, BOB)),
                             "⚠️ Only the player who asked can roll or cancel this.")
            self.assertEqual(self.shown(self.press(view.pick_buttons["easier"], KEEPER))[0], "edit_original_response")
            for minute in (30, 31):
                clock[0] = 1000.0 + minute * 60
                for button, uid in ((view.roll_with_button, ALICE), (view.roll_without_button, ALICE),
                                    (view.cancel_button, ALICE), (view.pick_buttons["bonus_die"], KEEPER)):
                    before = self.everything()
                    p = self.press(button, uid, dice=(5, 2))
                    with self.subTest(minute=minute, button=button.label):
                        self.assertEqual(self.ephemeral(p), ended)
                        self.assertEqual(self.everything(), before)
            self.assertEqual(view.pick, "easier")
            # control: a request posted at minute 31 still rolls at minute 31 + 29:59
            _, _, view = self.request()
            clock[0] += 29 * 60 + 59
            p = self.press(view.roll_without_button, ALICE, dice=(5, 2))
            self.assertEqual(self.shown(p)[0], "edit_original_response")
            self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], 1)

    # --- lane Tk2, Z4: names cannot ping -------------------------------------------------------------------------------
    def test_z4_a_hero_named_with_mentions_pings_nobody(self):
        from discord.utils import MISSING
        from discord.webhook.async_ import interaction_message_response_params
        name = "<@222222222222222222> @everyone"
        self.table()
        with self.conn() as c:
            c.execute("UPDATE investigators SET name=? WHERE investigator_id=?", (name, self.ada_id))
            c.commit()

        def sent(call):
            """The content and the allowed_mentions Discord would get for this call, built by discord.py itself with
            the bot's default."""
            kind, args, k = call
            content = args[0] if args else k.get("content")
            params = interaction_message_response_params(
                type=4, content=content, allowed_mentions=k.get("allowed_mentions", MISSING),
                previous_allowed_mentions=self.bot.allowed_mentions)
            return content, params.payload["data"].get("allowed_mentions")
        i, _, view = self.request()
        posts = {"request": i.response.calls[0]}
        posts["pick line"] = self.shown(self.press(view.pick_buttons["easier"], KEEPER))
        posts["cancel line"] = self.shown(self.press(view.cancel_button, ALICE))
        self.rule(roll_visibility="private")
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], KEEPER)
        posts["private-result line"] = self.shown(self.press(view.roll_with_button, ALICE, dice=(5, 2)))
        for what, call in posts.items():
            content, allowed = sent(call)
            with self.subTest(post=what):
                self.assertIn(name, content)
                self.assertEqual(allowed, {"parse": []})

    # --- lane Tk2, Z5: what the messages say ---------------------------------------------------------------------------
    def test_z5_the_line_on_an_undeclared_roll_is_true_whoever_settles(self):
        line = ("Intimidate rolls are one difficulty level easier or get a bonus die (picked before the roll). Not applied "
                "by the bot: it works only when named before the roll, in `/check declare:` (next time).")
        self.table()
        for who, channel, rule, hidden in (("the Keeper picks", TABLE, "keeper", False),
                                           ("player rule", TABLE, "player", False),
                                           ("hidden", TABLE, "keeper", True), ("outside", LOUNGE, "keeper", False)):
            self.rule(talent_pick=rule)
            i = self.check(declare=None, channel=channel, hidden=hidden)
            desc = i.response.calls[0][2]["embed"].description
            with self.subTest(who=who):
                self.assertIn(line, desc)
                self.assertNotIn("Keeper picks", desc)
        # the same parts as /pulp talents lists them
        listing = play.text_of(self.pulp_cmd("talents", play.it(ALICE, LOUNGE)))
        self.assertIn("Its effect: the roll one difficulty level easier or a bonus die (picked before the roll).", listing)
        self.assertNotIn("Keeper picks", listing)

    def test_z5_the_request_names_the_dice_asked_for(self):
        self.table()
        for bp, want in ((2, "Bonus dice asked for: 2."), (-1, "Penalty dice asked for: 1."), (0, None)):
            _, text, view = self.request(bp=bp)
            with self.subTest(bp=bp):
                lines = text.split("\n")
                if want is None:
                    self.assertNotIn("dice asked for", text)
                    self.assertEqual(len(lines), 2)
                else:
                    self.assertEqual(lines[1], want)
                self.press(view.pick_buttons["easier"], KEEPER)
                self.assertEqual(want is not None, "dice asked for" in view.content())

    # --- lane Tk2, Z6: the rules summary in bilingual mode -----------------------------------------------------------
    PAIRS = (("the player picks the effect", "由玩家选择效果"), ("Luck spending on", "幸运消耗开启"),
             ("talents per hero 2", "每名英雄天赋数 2"), ("starting skills capped at 80", "起始技能上限 80"),
             ("rolls public", "检定公开"))

    def test_z6_bilingual_rules_and_info_name_each_setting_once_per_language(self):
        from cocbot.preferences import set_language
        from cocbot.ui.keeper_text import roster_screen
        from cocbot.campaigns.rules import CampaignRules
        self.table()
        self.rule(talent_pick="player")
        with self.conn() as c:
            set_language(c, KEEPER, "both")
            set_language(c, ALICE, "both")
        rules = play.text_of(self.keeper_cmd("rules", play.it(KEEPER, TABLE)))
        i = play.it(ALICE, TABLE)
        self.arun(self.campaign_cog.app_command.get_command("info").callback(self.campaign_cog, i))
        info = i.response.calls[0][2]["embed"].description
        footer = roster_screen("Masks", [], 0, 2, CampaignRules(ruleset="pulp", talent_pick="player",
                                                                 luck_spending=True), "keeper", "both").footer
        for where, text in (("/keeper rules", rules), ("/campaign info", info), ("Keeper panel footer", footer)):
            pairs = self.PAIRS + {"/campaign info": (("Your role: Player", "你的身份：玩家"),),
                                  "Keeper panel footer": (("your role: Keeper", "你的身份：守秘人"),)}.get(where, ())
            for en, zh in pairs:
                with self.subTest(where=where, setting=en):
                    self.assertEqual((text.count(en), text.count(zh)), (1, 1), text)
                    for line in text.split("\n"):
                        self.assertFalse(en in line and zh in line, line)

    def test_z6_bilingual_rules_reply_fits_with_a_long_name_and_every_option(self):
        """An 80-character name, bilingual, a standard campaign switched to Pulp in one command: with every option
        changed, and with review B's set (Pulp, private rolls, other rulesets; at the base commit 2,100 characters, cut
        mid-command). Luck spending is left unset so the note on it turning on is in the reply, the longest case."""
        from cocbot.campaigns.service import CampaignService
        from cocbot.preferences import set_language
        long_name = "N" * 80
        with self.conn() as c:
            set_language(c, KEEPER, "both")
        option_sets = {
            "every option": dict(critical_max=5, fumble=play.choice("only_100"), roll_visibility=play.choice("private"),
                                 ruleset=play.choice("pulp"), luck_cap=play.choice(25), talents=4, certain_death=False,
                                 halve_sanity=False, fumble_cost=play.choice(25), other_rulesets=True, skill_cap=200,
                                 talent_pick=play.choice("player")),
            "review B's set": dict(roll_visibility=play.choice("private"), ruleset=play.choice("pulp"),
                                   other_rulesets=True)}
        for n, (label, options) in enumerate(option_sets.items()):
            with self.conn() as c:
                cid = CampaignService(c).create(KEEPER, long_name, channel_id=TABLE + 1000 + n, guild_id=GUILD).id
            text = play.text_of(self.keeper_cmd("rules", play.it(KEEPER, TABLE), campaign=str(cid), **options))
            with self.subTest(options=label):
                self.assertIn(long_name, text)
                self.assertLessEqual(len(text), 2000)
                self.assertTrue(text.endswith("可用 `/keeper rules luck_spending:False` 关闭。"), text[-200:])
                self.assertEqual(text.count("Luck spending on rolls is now **on**"), 1)

    # --- lane Tk2, Z7: tests the review showed missing ---------------------------------------------------------------
    def test_z7_the_declare_list_reads_a_raw_difficulty(self):
        self.table()
        cb = self.bot.tree.get_command("check")._params["declare"].autocomplete
        keeper = [("Scary: the Keeper picks the effect (before the roll)", "scary:intimidate")]
        both = [("Scary: the roll one difficulty level easier", "scary:intimidate:easier"),
                ("Scary: a bonus die", "scary:intimidate:bonus_die")]
        for raw, channel, want in (("hard", TABLE, keeper), ("Hard", TABLE, keeper), ("extreme", TABLE, keeper),
                                   ("hard", LOUNGE, both), ("regular", TABLE, [("Scary: a bonus die",
                                                                                "scary:intimidate:bonus_die")])):
            i = play.it(ALICE, channel)
            i.namespace.target_or_skill = "intimidate"
            i.namespace.difficulty = raw                    # as Discord passes a choice option: its raw value
            with self.subTest(raw=raw, channel=channel):
                self.assertEqual([(c.name, c.value) for c in self.arun(cb(i, ""))], want)

    def test_z7_roll_with_an_effect_no_longer_possible_is_refused(self):
        import dataclasses
        from apps.discord_bot.roll_views import CheckArgs, run_check
        from cocbot.characters.service import CharacterError
        self.table()
        # (stored options, effect carried, refusal): one effect possible and the other carried; both possible (the
        # Keeper settles) and an effect the part does not have carried
        for args, effect, code in ((CheckArgs("intimidate", 0, "regular", declare="scary"), "easier", "rt_impossible"),
                                   (CheckArgs("intimidate", 5, "hard", declare="scary"), "bonus_die", "rt_impossible"),
                                   (CheckArgs("intimidate", 0, "hard", declare="scary"), "drop_penalty", "rt_choose")):
            before = self.everything()
            with self.subTest(effect=effect):
                with self.assertRaises(CharacterError) as e:
                    run_check(self.db, ALICE, GUILD, TABLE, args, "en", 4242, declare=f"scary:intimidate:{effect}",
                              keeper_picked=True)
                self.assertEqual(e.exception.args[0].code, code)
                self.assertEqual(self.everything(), before)
        # through the request: the stored options made Regular after the pick of easier (as if the roll changed)
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], KEEPER)
        view.args = dataclasses.replace(view.args, difficulty="regular")
        before = self.everything()
        p = self.press(view.roll_with_button, ALICE, dice=(5, 2))
        self.assertIn("Scary cannot give the roll one difficulty level easier", self.ephemeral(p))
        self.assertEqual(self.everything(), before)
        self.assertFalse(view.closed)

    # --- lane Tk3, Y1: one request, one roll, whatever fails -----------------------------------------------------------
    FAILED = ("⚠️ Something failed during the roll, and the roll may have been recorded: look at `/rolls`, and start a "
              "new `/check` if needed. This request is closed.")

    def test_y1_a_roll_press_that_fails_closes_the_request(self):
        """A failure planted after the roll's commit (the roll stored, then an error, as review B's held database gave
        at the first read after the commit): one roll, the roller told, the retry refused as closed. A failure planted
        in the plan, before anything is written: closed, nothing stored."""
        import sqlite3
        from unittest import mock
        from cocbot.pulp.roll_talents import RollTalentService
        real = RollTalentService.check

        def after_commit(svc, *a, **k):
            real(svc, *a, **k)
            raise sqlite3.OperationalError("database is locked")

        def in_the_plan(*a, **k):
            raise sqlite3.OperationalError("database is locked")
        walked = 0
        for where, planted, rolls in (("after the commit", (RollTalentService, "check", after_commit), [(56,)]),
                                      ("in the plan", ("cocbot.campaigns.checks.plan_check", in_the_plan), [])):
            for first in ("with", "without"):
                for retry in ("with", "without", "cancel"):
                    if walked:
                        self.tearDown()
                        self.setUp()
                    self.table()
                    _, _, view = self.request()
                    self.press(view.pick_buttons["easier"], KEEPER)
                    buttons = {"with": view.roll_with_button, "without": view.roll_without_button,
                               "cancel": view.cancel_button}
                    before = self.everything()
                    patch = mock.patch.object(*planted) if len(planted) == 3 else mock.patch(*planted)
                    with patch, self.assertLogs("apps.discord_bot.roll_views", "ERROR"):
                        p = self.press(buttons[first], ALICE, dice=(6, 5))      # 56
                    with self.subTest(where=where, first=first, retry=retry):
                        self.assertEqual(self.ephemeral(p), self.FAILED)
                        self.assertEqual(p.edits, [])
                        self.assertEqual((view.closed, view.is_finished()), (True, True))
                        r = self.press(buttons[retry], ALICE, dice=(5, 2))
                        self.assertEqual(self.ephemeral(r), "⚠️ This request is closed.")
                        self.assertEqual(r.edits, [])
                        self.assertEqual(self.q("SELECT natural FROM rolls"), rolls)
                        if not rolls:
                            self.assertEqual(self.everything(), before)
                    walked += 1
        self.assertEqual(walked, 12)

    # --- lane Tk3, Y2: a press is acknowledged at once -----------------------------------------------------------------
    def test_y2_a_press_waiting_its_turn_was_acknowledged_before_it_waited(self):
        """The first press's answer held past the second press's deadline for a first response (the fake refuses any
        first response after it)."""
        self.table()
        # a roll press behind a pick change: rolled once, its result shown
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], KEEPER)
        landed, k, a = self._overlap((view.pick_buttons["bonus_die"], KEEPER), (view.roll_without_button, ALICE),
                                     dice=(5, 2), past_deadline=True)
        self.assertEqual(a.response.calls, [("defer", (), {})])
        self.assertEqual(self.q("SELECT bonus_penalty, difficulty, natural FROM rolls"), [(0, "hard", 25)])
        self.assertEqual([who for who, _ in landed], [KEEPER, ALICE])
        self.assertIsNone(landed[-1][1]["content"])
        self.assertIn("`25`", landed[-1][1]["embed"].description)
        self.assertEqual(a.followup.calls, [])
        # refused presses behind a held answer: told so, nothing rolled
        for first, second, told in (
                (("pick_buttons", "bonus_die", KEEPER), ("roll_with_button", None, ALICE),
                 "⚠️ The Keeper's pick changed before your roll: nothing was rolled. The request shows the current pick."),
                (("roll_with_button", None, ALICE), ("pick_buttons", "bonus_die", KEEPER), "⚠️ This request is closed.")):
            _, _, view = self.request()
            self.press(view.pick_buttons["easier"], KEEPER)
            rolls = self.q("SELECT COUNT(*) FROM rolls")[0][0]
            b1, b2 = ((getattr(view, n)[e] if e else getattr(view, n)) for n, e, _ in (first, second))
            landed, p1, p2 = self._overlap((b1, first[2]), (b2, second[2]), dice=(5, 2), past_deadline=True)
            with self.subTest(second=second[0]):
                self.assertEqual(self.ephemeral(p2), told)
                self.assertEqual(p2.edits, [])
                self.assertEqual([who for who, _ in landed], [first[2]])
                self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], rolls + (first[2] == ALICE))

    # --- lane Tk3, Y3: small rules ---------------------------------------------------------------------------------------
    def test_y3_the_window_counts_from_when_the_message_was_sent(self):
        from unittest import mock
        from tests.test_discord_layer import FakeResponse as Plain
        clock = [1000.0]

        class Slow(Plain):
            async def send_message(self, *a, **k):
                clock[0] += 2.0                             # the request takes two seconds to post
                await super().send_message(*a, **k)
        self.table()
        with mock.patch("apps.discord_bot.roll_views.monotonic", lambda: clock[0]), \
                mock.patch.object(play, "FakeResponse", Slow):
            _, _, view = self.request()
            clock[0] = 1002.0 + 29 * 60 + 59                    # 29:59 after it was sent, 30:01 after it was built
            p = self.press(view.roll_without_button, ALICE, dice=(5, 2))
        self.assertEqual(self.shown(p)[0], "edit_original_response")
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], 1)

    def test_y3_a_pick_whose_edit_did_not_land_is_not_the_pick(self):
        import discord
        self.table()
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], KEEPER)
        on_the_message = list(view.children)
        shown = view.roll_with_button
        p = _it(KEEPER, TABLE)

        async def fails(*a, **k):
            from types import SimpleNamespace
            raise discord.NotFound(SimpleNamespace(status=404, reason="Not Found"), {"code": 10015})
        p.edit_original_response = fails
        with self.assertRaises(discord.NotFound):
            self.arun(view.pick_buttons["bonus_die"].callback(p))
        self.assertEqual((view.pick, view.closed), ("easier", False))
        self.assertEqual(len(view.children), len(on_the_message))
        for now, was in zip(view.children, on_the_message):
            self.assertIs(now, was)
        self.assertIs(view.roll_with_button, shown)
        p = self.press(shown, ALICE, dice=(5, 2))                      # the table's screen: easier
        self.assertEqual(self.shown(p)[0], "edit_original_response")
        self.assertEqual(self.q("SELECT effect FROM roll_talents"), [("easier",)])
        self.assertEqual(self.last()[1:4], (0, "regular", 25))

    def test_y3_a_pick_where_the_channel_left_the_campaign_closes_the_request(self):
        walked = 0
        for name, change in (("channel unlinked", self._unlink), ("relinked to another campaign", self._relink),
                             ("campaign archived", self._archive)):
            if walked:
                self.tearDown()
                self.setUp()
            self.table()
            _, _, view = self.request()
            self.press(view.pick_buttons["easier"], KEEPER)
            change()
            before = (self.everything(), self.state())
            p = self.press(view.pick_buttons["bonus_die"], KEEPER)
            with self.subTest(case=name):
                kind, _, k = self.shown(p)
                self.assertEqual((k["content"], k["embed"], k["view"]), (self.GONE, None, None))
                self.assertEqual(p.followup.calls, [((self.WHY_CAMPAIGN,), {"ephemeral": True})])
                self.assertEqual((view.closed, view.is_finished()), (True, True))
                self.assertEqual((self.everything(), self.state()), before)
                for b, uid in ((view.roll_with_button, ALICE), (view.roll_without_button, ALICE)):
                    self.assertEqual(self.ephemeral(self.press(b, uid, dice=(5, 2))), "⚠️ This request is closed.")
                self.assertEqual(self.everything(), before[0])
            walked += 1
        self.assertEqual(walked, 3)

    # --- lane Tk3, Y4: tests the review showed missing ---------------------------------------------------------------
    def test_y4_roll_without_the_talent_whoever_picked_and_whatever_became_of_them(self):
        from cocbot.campaigns.service import CampaignService

        def demote():
            with self.conn() as c:
                CampaignService(c).set_assistant(KEEPER, self.cid, CAROL, False)
        walked = 0
        for case, picker, after in (("no pick", None, None), ("the Keeper picked", KEEPER, None),
                                    ("the assistant picked", CAROL, None),
                                    ("the assistant picked and was demoted", CAROL, demote)):
            if walked:
                self.tearDown()
                self.setUp()
            self.table()
            _, _, view = self.request()
            if picker:
                self.press(view.pick_buttons["bonus_die"], picker)
            if after:
                after()
            p = self.press(view.roll_without_button, ALICE, dice=(5, 2))
            with self.subTest(case=case):
                kind, _, k = self.shown(p)
                self.assertIn("`25`", k["embed"].description)
                self.assertEqual(p.followup.calls, [])
                self.assertEqual(self.q("SELECT bonus_penalty, difficulty, natural FROM rolls"), [(0, "hard", 25)])
                self.assertEqual(self.q("SELECT COUNT(*) FROM roll_talents"), [(0,)])
                self.assertTrue(view.closed)
            walked += 1
        self.assertEqual(walked, 4)

    def test_y4_the_window_refuses_at_exactly_thirty_minutes_and_accepts_just_before(self):
        from unittest import mock
        ended = ("⚠️ This request has ended: it lasts 30 minutes from when it was posted. Nothing was rolled; a new "
                 "`/check` starts afresh.")
        clock = [1000.0]
        self.table()
        with mock.patch("apps.discord_bot.roll_views.monotonic", lambda: clock[0]):
            _, _, view = self.request()                             # posted at 1000.0
            clock[0] = 1000.0 + 1799.75                             # a quarter second before the end
            p = self.press(view.roll_without_button, ALICE, dice=(5, 2))
            self.assertEqual(self.shown(p)[0], "edit_original_response")
            self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], 1)
            clock[0] = 5000.0
            _, _, view = self.request()                             # posted at 5000.0
            clock[0] = 5000.0 + 1800.0                              # exactly 30 minutes
            before = self.everything()
            p = self.press(view.roll_without_button, ALICE, dice=(5, 2))
            self.assertEqual(self.ephemeral(p), ended)
            self.assertEqual(self.everything(), before)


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
        self.assertEqual(len(self.CODES), 29)          # lane Tk's 20, lane Tk2's 8, lane Tk3's 1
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
                               channel_id=TABLE, request_id=1, campaign_id=1, investigator_id=1,
                               args=CheckArgs("handgun", 0, "extreme"),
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
