"""The Keeper picks the effect of Scary, Shadow and Handy before the roll (docs/PULP.md "Talents in play").

The owner: "player selects use talent -> keeper picks effect with a button -> player confirms or declines use -> roll
happens". Mocked interactions, a real temporary database; dice queued units first, then the tens dice.
"""
import json
import unittest
from types import SimpleNamespace

from engine.text.i18n import render
from tests import test_pulp_discord_play as play
from tests.fakes import HAVE_DISCORD, FakeFollowup, FakeResponse, check_controls
from engine.discord.controls import bare

if HAVE_DISCORD:
    from apps.discord_bot.recovery.question_recovery import recover

ALICE, BOB, KEEPER, TABLE, LOUNGE, GUILD = play.ALICE, play.BOB, play.KEEPER, play.TABLE, play.LOUNGE, play.GUILD
CAROL = 444444444444444444          # an assistant Keeper of the campaign
DAVE = 555555555555555555           # the Keeper of ANOTHER campaign
ELSEWHERE = 700000000000000077      # that campaign's channel
# a participant's /check hidden:true in the campaign's channel
KV_REFUSED = ("⚠️ Nothing rolled. Ask the Keeper to link a private channel for you both to **Masks** with "
              "`/keeper channel link:True`. Roll there without `hidden`.")


SKILLS = {"Intimidate": 50, "Stealth": 50, "Mechanical Repair": 50, "Spot Hidden": 50, "Handgun": 50}


def _it(uid, channel):
    """play.it's interaction for a button press: its edits of the request's message (Discord's edit of the original
    response) are recorded in ``edits``, and need the press acknowledged first."""
    p = play.it(uid, channel)
    p.response = FakeResponse()
    p.followup = FakeFollowup()
    p.edits = []

    async def edit_original_response(*a, **k):
        check_controls(k.get("view"), sent=k)
        assert p.response.is_done(), "the original response edited before the press was acknowledged"
        p.edits.append(("edit_original_response", a, k))
    p.edit_original_response = edit_original_response
    return p


class _Helpers(unittest.TestCase):
    pass


for _name in ("setUp", "tearDown", "arun", "conn", "inv", "set_res", "give", "pulp_cmd", "keeper_cmd", "campaign"):
    setattr(_Helpers, _name, getattr(play.PulpDiscordTests, _name))     # helpers only, no tests collected twice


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
        """The campaign's rules changed through the service; roll_visibility "private" (refused there now) is
        stored by hand, as a rules row from before."""
        from cocbot.campaigns.service import CampaignService
        from tests.helpers import store_rules
        with self.conn() as c:
            if changes.get("roll_visibility") == "private":
                store_rules(c, self.cid, KEEPER, **changes)
            else:
                CampaignService(c).set_rules(KEEPER, self.cid, **changes)


    def check(self, subject="intimidate", difficulty="hard", declare="scary", uid=ALICE, channel=TABLE, bp=0,
              hidden=False, dice=(5, 2, 7, 7, 7, 7, 7)):
        play.feed(*dice)
        i = play.it(uid, channel)
        i.client = self.bot
        self.arun(self.bot.tree.get_command("check").callback(
            i, subject, bp, play.choice(difficulty) if difficulty else None, True, hidden, declare))
        return i

    def request(self, **kw):
        from apps.discord_bot.play.rolls.keeper_pick_views import KeeperPickView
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

    # the test's own reads go through one connection kept for the test (opened as get_conn opens one),
    # not a new connection per read. Each SELECT runs on its own, outside any transaction, so it reads what is
    # committed at that moment, as a new connection would (SQLite checks the file for changes at the start of
    # every read). Every read is fetched whole, so no read is left holding the file. It is dropped before the test
    # replaces the database file (_screen) and before the base tearDown removes it.
    def reader(self):
        if getattr(self, "_reader", None) is None:
            from engine.storage.connection import connect
            self._reader = connect(self.db)
        return self._reader

    def drop_reader(self):
        if getattr(self, "_reader", None) is not None:
            self._reader.close()
            self._reader = None

    def tearDown(self):
        self.drop_reader()
        super().tearDown()

    def q(self, sql, *args):
        return [tuple(r) for r in self.reader().execute(sql, args).fetchall()]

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
        """The answer only the presser sees: a follow-up, the press having been acknowledged."""
        self.assertEqual(press.response.calls, [("defer", (), {})])
        args, k = press.followup.calls[0]
        self.assertTrue(k.get("ephemeral"))
        return args[0]

    def shown(self, press):
        """The one edit of the request's message a press made, through the original response."""
        self.assertEqual(press.response.calls, [("defer", (), {})])
        self.assertEqual(len(press.edits), 1, press.edits)
        return press.edits[0]


    def test_the_roll_message_tells_to_name_it_before_the_roll(self):
        from engine.text.preferences import set_language
        self.table()
        for lang in ("en", "zh", "both"):
            with self.conn() as c:
                set_language(c, ALICE, lang)
            i = self.check(declare=None, channel=LOUNGE)
            desc = i.response.calls[0][2]["embed"].description
            view = i.response.calls[0][2].get("view")
            with self.subTest(lang=lang):
                self.assertFalse([b for b in (view.apply_buttons if view else ()) if b.label.startswith("Scary")])
                # talent lines follow post_text.data_lang: Chinese in zh, English in en and bilingual
                self.assertIn(render("tk_part_declare_first", "zh" if lang == "zh" else "en"), desc)


    # --- the request rolls nothing; who may press; one roll -------------------------------------------------------
    def test_a_request_rolls_nothing(self):
        self.table()
        before = self.state()
        i, text, view = self.request()
        self.assertEqual(text.count(f"<@{KEEPER}>"), 1)
        self.assertEqual(i.response.calls[0][2]["allowed_mentions"].to_dict(), {"users": [KEEPER], "parse": []})
        self.assertEqual(self.state(), before)
        self.assertNotIn("ephemeral", i.response.calls[0][2])
        self.assertIn("Ada · User asks to use **Scary** on **Intimidate** (Hard)", text)
        self.assertEqual(sorted(view.pick_buttons), ["bonus_die", "easier"])
        self.assertIsNone(view.roll_with_button)
        self.press(view.pick_buttons["easier"], KEEPER)
        self.assertEqual(self.state(), before)                  # the Keeper's pick writes nothing either

    def test_keeper_own_talent_request_is_silent_at_delivery(self):
        from apps.discord_bot.posts.questions import Decision, fresh_recipients
        from engine.discord import announcer, replies
        from engine.storage.requests import request
        import discord

        self.table()
        press = play.it(KEEPER, TABLE)

        async def send():
            with request(KEEPER, TABLE, "en", press.id, self.db):
                view = announcer.View()
                button = discord.ui.Button(label="Choose")
                view.add_item(button)
                Decision(button).ask(self.db, "talent", "either", user=KEEPER, campaign=self.cid)
                await replies.send_parts(None, None, "Talent choice", view, notify=fresh_recipients(view),
                                         ping_it=press, track=False)

        self.arun(send())
        (_, args, options), = press.response.calls
        self.assertEqual(args, ("Talent choice",))
        self.assertFalse(getattr(options.get("allowed_mentions"), "users", None))

    def test_who_may_press(self):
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
                    self.assertIn("Only Ada’s player can use this.", self.ephemeral(p))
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
        self.assertIn("Only Ada’s player can use this.", self.ephemeral(p))
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], 0)

    def test_appearance_outside_the_examples_needs_the_keepers_agreement(self):
        self.table()
        self.give("insane_appearance", "insane", "insanity")
        _, _, view = self.request(subject="Disguise", declare="insane_appearance", difficulty=None)
        self.assertFalse(self.q("SELECT 1 FROM rolls"))
        self.press(view.pick_buttons["bonus_die"], KEEPER)
        result = self.press(view.roll_with_button, ALICE, dice=(7, 9, 8))
        self.assertEqual(self.last()[1:4], (1, "regular", 87))
        self.assertIn("social", self.shown(result)[2]["embed"].description)

    def test_talent_request_keeps_the_weapon_choice(self):
        self.table()
        self.give("insane_appearance", "insane", "insanity")
        first = self.check(subject="Handgun", declare="insane_appearance", difficulty=None)
        menu = first.response.calls[0][2]["view"]
        menu.select._values = ["none"]
        self.press(menu.select, ALICE)
        pressed = self.press(menu.none_button, ALICE)
        request = pressed.followup.calls[-1][1]["view"]
        self.press(request.roll_without_button, ALICE, dice=(2, 3))
        self.assertEqual(self.q("SELECT test_id FROM question_records WHERE question_id=?", menu.prompt.ask.key),
                         [(1,)])

    def test_repeated_private_pick(self):
        self.table()
        _, _, request = self.request()
        custom = bare(request.pick_buttons["bonus_die"].custom_id)
        first, _ = recover(self.db, KEEPER, TABLE, "en", custom=custom)
        other, _ = recover(self.db, KEEPER, TABLE, "en", custom=custom)
        counts = []
        for view, effect in ((first, "bonus_die"), (first, "bonus_die"), (other, "bonus_die"), (other, "easier")):
            event = _it(KEEPER, TABLE)
            event.message = SimpleNamespace(flags=SimpleNamespace(ephemeral=True))
            self.arun(view.pick_buttons[effect].callback(event))
            counts.append(len(event.followup.calls))
        self.assertEqual(counts, [1, 0, 0, 1])

    def test_recovered_roll_must_confirm_the_latest_pick_in_the_channel(self):
        self.table()
        _, _, request = self.request()
        from cocbot.campaigns.waiting import keeper_waiting
        self.assertEqual([q.kind for q in keeper_waiting(self.reader(), self.cid, keeper=KEEPER)], ["talent"])
        self.press(request.pick_buttons["bonus_die"], KEEPER)
        self.assertFalse(keeper_waiting(self.reader(), self.cid, keeper=KEEPER))
        custom = bare(request.roll_with_button.custom_id)
        player, _ = recover(self.db, ALICE, TABLE, "en", custom=custom)
        keeper, _ = recover(self.db, KEEPER, TABLE, "en", custom=custom)
        pick = _it(KEEPER, TABLE)
        pick.message = SimpleNamespace(flags=SimpleNamespace(ephemeral=True))
        self.arun(keeper.pick_buttons["easier"].callback(pick))
        (args, public), = pick.followup.calls
        self.assertFalse(public.get("ephemeral"))
        self.assertIn("Ada", args[0])
        self.assertIn("one difficulty level easier", args[0])
        self.assertEqual(public["view"].roll_with_button.label, "Roll with it")
        stale = self.press(player.roll_with_button, ALICE)
        self.assertIn("one difficulty level easier", self.shown(stale)[2]["content"])
        self.assertFalse(self.q("SELECT 1 FROM rolls"))
        confirm = _it(ALICE, TABLE)
        confirm.message = SimpleNamespace(flags=SimpleNamespace(ephemeral=True))
        play.feed(5, 4)
        self.arun(player.roll_with_button.callback(confirm))
        self.assertEqual(self.last()[1:4], (0, "regular", 45))
        post = confirm.followup.calls[0][1]
        self.assertFalse(post.get("ephemeral"))
        self.assertIn("one difficulty level easier", post["embed"].description)

    def test_one_roll_and_then_the_request_is_closed(self):
        from cocbot.rolls.check_run import run_check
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

    # --- the roll is the declared roll ------------------------------------------------------------------
    def test_the_roll_is_the_declared_roll(self):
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


    # --- the rule -----------------------------------------------------------------------------------------
    def test_the_rule_through_keeper_rules(self):
        from cocbot.campaigns.rules import CampaignRules
        from cocbot.campaigns.service import CampaignService
        from cocbot.ui.keeper_text import rules_summary
        self.table()
        call = self.keeper_cmd("rules", play.it(KEEPER, TABLE))
        self.assertIn("Keeper chooses the effect of Scary, Shadow or Handy", play.text_of(call))
        call = self.keeper_cmd("rules", play.it(KEEPER, TABLE), talent_pick=play.choice("player"))
        self.assertIn("Player chooses the effect", play.text_of(call))
        with self.conn() as c:
            _, rules = CampaignService(c).rules(KEEPER, self.cid)
        self.assertEqual(rules.talent_pick, "player")
        self.assertNotIn("Scary", rules_summary(CampaignRules(), "en"))          # a standard 7e campaign
        self.assertIn("由守秘人选择效果", rules_summary(CampaignRules(ruleset="pulp"), "zh"))
        both = rules_summary(CampaignRules(ruleset="pulp", talent_pick="player"), "both")
        self.assertEqual(both.count("Player chooses the effect"), 1)
        self.assertEqual(both.count("由玩家选择效果"), 1)
        for line in both.split("\n"):
            self.assertFalse("Player chooses" in line and "由玩家选择效果" in line, line)


    def everything(self):
        """The row count of every table in the database."""
        names = [r[0] for r in self.q("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        return {n: self.q(f'SELECT COUNT(*) FROM "{n}"')[0][0] for n in names}

    # --- the window is counted from the posting --------------------------------------------------------
    def test_the_request_ends_thirty_minutes_after_it_was_posted(self):
        from unittest import mock
        ended = ("⚠️ This request has ended: it lasts 30 minutes from when it was posted. Nothing was rolled; a new "
                 "`/check` starts afresh.")
        clock = [1000.0]
        self.table()
        with mock.patch("apps.discord_bot.play.rolls.keeper_pick_views.monotonic", lambda: clock[0]):
            _, _, view = self.request()
            clock[0] = 1000.0 + 28 * 60                                         # minute 28: a bystander, a pick
            self.assertEqual(self.ephemeral(self.press(view.cancel_button, BOB)),
                             "⚠️ Only Ada’s player can use this.")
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
            custom = bare(view.cancel_button.custom_id)
            self.arun(view.expire_request())
            self.assertEqual(self.q("SELECT status,answer FROM questions WHERE question_id=?", view.question_id),
                             [("stale", "expired")])
            self.assertIn("30 minutes", recover(self.db, KEEPER, TABLE, "en", custom=custom)[1])
            # control: a request posted at minute 31 still rolls at minute 31 + 29:59
            _, _, view = self.request()
            clock[0] += 29 * 60 + 59
            p = self.press(view.roll_without_button, ALICE, dice=(5, 2))
            self.assertEqual(self.shown(p)[0], "edit_original_response")
            self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], 1)

    # --- names cannot ping -------------------------------------------------------------------------------
    def test_a_hero_named_with_mentions_pings_nobody(self):
        from discord.utils import MISSING
        from discord.webhook.async_ import interaction_message_response_params
        name = "<@222222222222222222> @everyone"
        self.table()
        with self.conn() as c:
            c.execute("UPDATE characters SET name=? WHERE character_id=?", (name, self.ada_id))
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
        # the private-result line is gone (a request's result is always the public message)
        for what, call in posts.items():
            content, allowed = sent(call)
            with self.subTest(post=what):
                self.assertIn(name, content)
                self.assertEqual(allowed, {"users": [KEEPER], "parse": []} if what == "request" else {"parse": []})


if __name__ == "__main__":
    unittest.main()
