"""Closing fix round (CX1-CX16 of the fix-round-2 review thread), Discord side: mocked interactions
against a real temporary database, with the helpers of tests/test_pulp_discord_play.py.

Expected values: Luck costs from the book via docs/PULP.md (2.2-2.6: Scratch 20, fumble 10, halving
twice the loss, Resilient 1 per point, staying conscious 1, 2, 4..., all Luck for Avoiding Certain
Death), the review thread's repair statements, and for CX10 the 28dc1fe answer
"Unknown skill or characteristic: `<text>`.". Skipped without discord.py.
"""
import unittest
from types import SimpleNamespace

from tests import test_pulp_discord_play as play
from tests.test_discord_layer import HAVE_DISCORD, FakeFollowup
from tests.test_pulp_discord_play import ALICE, BOB, GUILD, KEEPER, LOUNGE, TABLE, choice, feed, it, text_of

_HELPERS = ("setUp", "tearDown", "arun", "conn", "inv", "set_res", "give", "pulp_cmd", "keeper_cmd", "confirm",
            "spend", "public", "campaign", "campaign_values")


class _Base(unittest.TestCase):
    pass


for _name in _HELPERS:
    setattr(_Base, _name, getattr(play.PulpDiscordTests, _name))     # helpers only: its tests are not collected here


class FailingFollowup(FakeFollowup):
    """A channel the bot may not post in: public follow-ups fail, private ones work."""

    async def send(self, *a, **k):
        import discord
        if not k.get("ephemeral"):
            raise discord.HTTPException(SimpleNamespace(status=403, reason="Forbidden"), "Missing Access")
        self.calls.append((a, k))


def failing_press(user, channel):
    press = it(user, channel)
    press.followup = FailingFollowup()
    press.edits = []

    async def edit_original_response(**k):
        press.edits.append(k)
    press.edit_original_response = edit_original_response
    return press


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class Fix2DiscordTests(_Base):
    def events(self, kind):
        with self.conn() as c:
            return c.execute("SELECT kind, new_value, old_value FROM campaign_events WHERE kind=? ORDER BY event_id",
                             (kind,)).fetchall()

    def set_campaign(self, cid, **values):
        with self.conn() as c:
            for k, v in values.items():
                c.execute(f"UPDATE campaign_investigators SET {k}=? WHERE campaign_id=?", (v, cid))
            c.commit()

    def lang(self, user, value):
        from cocbot.preferences import set_language
        with self.conn() as c:
            set_language(c, user, value)

    # --- CX1: one prompt, at most one change ------------------------------------------------------
    def test_cx1_second_press_of_any_luck_prompt_changes_nothing(self):
        """The service side of CX1: a second press, delivered by calling the Confirm callback directly,
        returns the stored result and charges nothing twice (the request key is the prompt's). It does not
        show live Discord behaviour: the view has stopped, so the real dispatcher would not deliver that
        press at all (see the confirm helper's docstring; docs/PULP.md section 7, known limits)."""
        self.give("resilient")
        self.give("tough_guy")
        cases = (("scratch", (), 20), ("shrug_fumble", (), 10), ("sanity", (4, 1), 9),   # halve 4: 8, Resilient 1
                 ("talent_luck", ("tough_guy",), 10), ("conscious", (1,), 1), ("cheat_death", (), 60))
        for name, args, cost in cases:
            with self.subTest(name=name):
                self.set_res(hp=10, luck=60)
                call = self.pulp_cmd(name, it(ALICE), *args)
                view = call[2]["view"]
                feed(3, 3, 3)
                first = self.confirm(call)
                self.assertEqual(self.inv().luck, 60 - cost)
                self.assertTrue(view.is_finished())
                self.assertTrue(all(item.disabled for item in view.children))
                second = self.confirm(call)                             # another press, another interaction id
                self.assertNotEqual(first.id, second.id)
                self.assertEqual(self.inv().luck, 60 - cost)
                self.assertIn("already done", second.response.calls[0][2]["content"])
                self.assertEqual(second.followup.calls, [])

    def test_cx1_next_round_button_pressed_twice_charges_once(self):
        """Two presses of the next-round button, delivered by calling its callback directly, open two prompts
        with one key, so round 2 is charged once. Live, the stopped view would not receive the second press;
        this pins the key derivation and the service's replay, not Discord's dispatch."""
        self.set_res(luck=60)
        call = self.pulp_cmd("conscious", it(ALICE), 1)
        press = self.confirm(call)
        self.assertEqual(self.inv().luck, 59)
        nxt = press.response.calls[0][2]["view"]
        prompts = []
        for _ in range(2):                                             # planted: two presses, two prompts
            opener = it(ALICE)
            self.arun(nxt.next_button.callback(opener))
            prompts.append(opener.response.calls[0])
        self.assertTrue(nxt.is_finished())
        for prompt in prompts:
            self.confirm(prompt)
        self.assertEqual(self.inv().luck, 57)                          # round 2 costs 2, once
        with self.conn() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM pulp_events WHERE kind='stay_conscious'").fetchone()[0], 2)

    def test_cx1_keeper_recovery_pressed_twice_rolls_once(self):
        """A second Confirm, delivered by calling the callback directly, replays the stored recovery. Shows
        the service's replay, not Discord's dispatch to a stopped view."""
        cid = self.campaign()
        self.set_campaign(cid, luck=40)
        call = self.keeper_cmd("luck_recovery", it(KEEPER, TABLE))
        feed(90, 5, 5)
        self.confirm(call, uid=KEEPER, channel=TABLE)
        self.assertEqual(self.campaign_values(cid)[0], 60)              # 2D10+10: 5 + 5 + 10
        second = self.confirm(call, uid=KEEPER, channel=TABLE)
        self.assertEqual(self.campaign_values(cid)[0], 60)
        self.assertIn("already done", second.response.calls[0][2]["content"])

    # --- CX4: split, never cut; English-only data once -------------------------------------------------
    def test_cx4_talent_list_is_sent_whole_in_bilingual_mode(self):
        from cocbot.db import repo_investigators as repo
        from cocbot.pulp import data
        from cocbot.pulp import rules as R
        from cocbot.ui.pulp_text import talent_display
        keys = list(data.talents()) + list(R.insane_talents())
        with self.conn() as c:                                          # planted: all 59 talents
            for k in keys:
                repo.add_talent(c, self.ada_id, k, "pulp" if data.talent(k) else "insane",
                                "award" if data.talent(k) else "insanity")
            c.commit()
        self.lang(ALICE, "both")
        interaction = it(ALICE)
        self.pulp_cmd("talents", interaction)
        parts = [interaction.response.calls[0][1][0]] + [a[0] for a, _ in interaction.followup.calls]
        self.assertGreater(len(parts), 1)
        for p in parts:
            self.assertLessEqual(len(p), 2000)
        self.assertTrue(all(k.get("ephemeral") for _, k in interaction.followup.calls))
        whole = "\n".join(parts)
        for k in keys:      # lane T1: listed part by part, each talent's heading once (nothing doubled)
            self.assertEqual(whole.count(f"**{talent_display(k)}** ("), 1, k)
            for p in R.talent_parts(k):
                self.assertIn(p.text, whole, (k, p.id))

    # --- CX6: talent changes are visible -------------------------------------------------------------
    def test_cx6_draft_refused_and_campaign_change_announced_and_logged(self):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            svc = InvestigatorService(c)
            draft = svc.create(ALICE, "Dee", ruleset="pulp")
            svc.select(ALICE, draft.id, GUILD)
        call = self.pulp_cmd("talent_add", it(ALICE), "keen_vision", choice("pulp"))
        self.assertIn("still being created", text_of(call))
        call = self.pulp_cmd("talent_remove", it(ALICE), "keen_vision")       # planted: removal on a draft
        self.assertIn("still being created", text_of(call))
        with self.conn() as c:
            InvestigatorService(c).select(ALICE, self.ada_id, GUILD)
        self.campaign()
        call = self.pulp_cmd("talent_add", it(ALICE, TABLE), "keen_vision", choice("pulp"))
        self.assertFalse(call[2]["ephemeral"])                          # announced at the table
        self.assertIn("Added **Keen Vision**", text_of(call))
        self.assertEqual([tuple(r) for r in self.events("pulp_talent_add")], [("pulp_talent_add", "Keen Vision", None)])
        call = self.pulp_cmd("talent_remove", it(ALICE), "keen_vision")        # planted: from outside the channel
        self.assertTrue(call[2]["ephemeral"])
        self.assertEqual(len(self.events("pulp_talent_remove")), 1)

    # --- CX7, as changed by lane Kv: a stored private rule no longer keeps Pulp outcomes private ------------
    def private_campaign(self):
        """A rules version saying private, stored by hand (/keeper rules no longer offers it)."""
        from tests.helpers import store_rules
        cid = self.campaign()
        with self.conn() as c:
            store_rules(c, cid, KEEPER, roll_visibility="private")
        from cocbot.campaigns.service import CampaignService
        with self.conn() as c:
            self.assertEqual(CampaignService(c).channel_rules(cid)[1].roll_visibility, "private")
        return cid

    def test_cx7_private_campaign_spend_goes_to_the_player_and_history(self):
        """Lane Kv: under a stored private rule the spend is posted in the channel, and in the history."""
        cid = self.private_campaign()
        self.set_campaign(cid, hp=10)
        feed(4)
        prompt, press = self.spend("scratch", channel=TABLE)
        self.assertEqual(press.response.calls[0][2]["content"], "✅ Done — the result is posted in the channel.")
        self.assertIn("Luck 50 − 20 = 30; 1D6 rolled 4, HP 10 + 4 = 14", self.public(press))
        self.assertEqual(self.campaign_values(cid)[0], 30)
        self.assertEqual(len(self.events("pulp_scratch")), 1)

    def test_cx7_control_public_campaign_posts(self):
        cid = self.campaign()
        self.set_campaign(cid, hp=10)
        feed(4)
        _, press = self.spend("scratch", channel=TABLE)
        self.assertIn("Ada", self.public(press))

    def test_cx7_planted_table_and_keeper_recovery_in_a_private_campaign(self):
        """Lane Kv: under a stored private rule a table roll is posted (a participant's and a Keeper's), with no
        "private roll" line, and the recovery's table is posted."""
        self.private_campaign()
        feed(6)
        call = self.pulp_cmd("table", it(ALICE, TABLE), choice("bout_real_time"))
        self.assertFalse(call[2]["ephemeral"])
        self.assertIn("Flee in panic", text_of(call))
        self.assertEqual(self.events("roll"), [])
        feed(6)
        call = self.pulp_cmd("table", it(KEEPER, TABLE), choice("bout_real_time"))
        self.assertFalse(call[2]["ephemeral"])
        self.assertEqual(self.events("roll"), [])
        call = self.keeper_cmd("luck_recovery", it(KEEPER, TABLE))
        feed(90, 5, 5)
        press = self.confirm(call, uid=KEEPER, channel=TABLE)
        self.assertEqual(press.response.calls[0][2]["content"], "✅ Done — the result is posted in the channel.")
        self.assertIn("Luck recovery for **Masks**", self.public(press))
        self.assertEqual(len(self.events("pulp_recover_luck")), 1)
        # control: outside campaigns a table roll is public as before
        feed(6)
        self.assertFalse(self.pulp_cmd("table", it(ALICE), choice("bout_real_time"))[2]["ephemeral"])

    # --- CX9: wound with stored HP above the maximum ---------------------------------------------------
    def test_cx9_wound_above_the_maximum(self):
        cid = self.campaign()
        self.set_campaign(cid, hp=30)                                  # maximum 24
        text = text_of(self.pulp_cmd("wound", it(ALICE, TABLE), 5))
        self.assertIn("(HP 24 of 24) taking 5 damage in one hit: HP 24 − 5 → 19", text)

    # --- CX10: /check under the ruleset in force --------------------------------------------------------
    def test_cx10_check_and_autocomplete_follow_the_ruleset(self):
        for text in ("telekinesis", "千里眼", "念力"):          # lane S: Lore is a standard skill too now
            interaction = it(BOB)
            self.arun(self.bot.tree.get_command("check").callback(interaction, text, 0, None, True))
            self.assertEqual(interaction.response.calls[0][1][0], f"❌ Unknown skill or characteristic: `{text}`.")
        interaction = it(ALICE)
        self.arun(self.bot.tree.get_command("check").callback(interaction, "lore", 0, None, True))
        self.assertIn("embed", interaction.response.calls[0][2])         # a Pulp hero rolls Lore
        auto = self.bot.tree.get_command("check")._params["target_or_skill"].autocomplete
        bob = [c.value for c in self.arun(auto(it(BOB), "lo"))]
        ada = [c.value for c in self.arun(auto(it(ALICE), "lo"))]
        self.assertIn("lore", bob)                                      # lane S: an uncommon standard skill
        self.assertIn("lore", ada)
        self.assertNotIn("clairvoyance", [c.value for c in self.arun(auto(it(BOB), "clair"))])
        self.assertIn("clairvoyance", [c.value for c in self.arun(auto(it(ALICE), "clair"))])
        self.assertNotIn("telekinesis", [c.value for c in self.arun(auto(it(BOB), "念"))])
        self.assertIn("locksmith", bob)                                 # control: standard skills stay

    # --- CX11: /keeper rules in a standard 7e campaign ----------------------------------------------------
    def test_cx11_other_rulesets_line_only_for_pulp_or_when_on(self):
        from cocbot.campaigns.service import CampaignService
        with self.conn() as c:
            CampaignService(c).create(KEEPER, "Plain", channel_id=TABLE, guild_id=GUILD)    # standard 7e, nobody in it
        text = text_of(self.keeper_cmd("rules", it(KEEPER, TABLE)))
        self.assertIn("Rules for **Plain**", text)
        self.assertNotIn("Other rulesets", text)
        text = text_of(self.keeper_cmd("rules", it(KEEPER, TABLE), 2))      # planted: a 7e change (critical_max)
        self.assertIn("critical 01-02", text)
        self.assertNotIn("Other rulesets", text)
        text = text_of(self.keeper_cmd("rules", it(KEEPER, TABLE), other_rulesets=True))
        self.assertIn("Other rulesets: **allowed**", text)
        text = text_of(self.keeper_cmd("rules", it(KEEPER, TABLE), other_rulesets=False, ruleset=choice("pulp")))
        self.assertIn("Other rulesets: **not allowed**", text)

    # --- CX13: a refused public post is not reported as posted ---------------------------------------------
    def test_cx13_refused_post_shows_the_outcome_privately(self):
        self.set_res(hp=10, luck=60)
        call = self.pulp_cmd("scratch", it(ALICE))
        press = failing_press(ALICE, LOUNGE)
        feed(4)
        self.arun(call[2]["view"].confirm_button.callback(press))
        self.assertEqual(self.inv().luck, 40)                           # the change was made
        self.assertEqual(len(press.edits), 1)
        self.assertIn("did not let the bot post", press.edits[0]["content"])
        self.assertIn("Ada", press.edits[0]["content"])
        self.assertNotIn("posted in the channel", press.edits[-1]["content"])

    def test_cx13_planted_keeper_recovery_post_refused(self):
        cid = self.campaign()
        call = self.keeper_cmd("luck_recovery", it(KEEPER, TABLE))
        press = failing_press(KEEPER, TABLE)
        feed(90, 5, 5)
        self.arun(call[2]["view"].confirm_button.callback(press))
        self.assertIn("did not let the bot post", press.edits[0]["content"])
        self.assertIn("Luck recovery for **Masks**", press.edits[0]["content"])
        self.assertEqual(self.campaign_values(cid)[0], 70)             # Luck 50 + 20


if __name__ == "__main__":
    unittest.main()
