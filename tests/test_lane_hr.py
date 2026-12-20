"""Lane Hr: at /character create the campaign's ruleset wins over a `ruleset` option it does not take.

docs/PULP.md "Making a character for a campaign". The expected rulesets, notes and controls come from the brief.
Shares lane Ha's Discord set-up (tests/test_lane_ha.py DiscordTests) without running its tests again.
"""
import re
import unittest

import tests.test_lane_ha as ha

SEVEN, PULP = "Call of Cthulhu 7e", "Pulp Cthulhu"
ZH_NAME = {SEVEN: "克苏鲁的呼唤第七版", PULP: "低俗克苏鲁"}
CODE = {"coc7e": SEVEN, "pulp": PULP}


CONTROL_EN = {SEVEN: "**Rules** on the sheet editor", PULP: "**Switch to Call of Cthulhu 7e** in **Pulp options**"}
CONTROL_ZH = {SEVEN: "角色卡编辑器上的“规则”", PULP: "低俗选项中的“切换为第七版”"}


def gone_en(campaign, plays, asked):
    return (f"When you used the command, campaign **{campaign}** played {plays} and took no investigator of another "
            f"ruleset, so this investigator uses {plays}, not {asked} as asked. To change its ruleset, use "
            f"{CONTROL_EN[plays]}.")


def gone_zh(campaign, plays, asked):
    p, a = ZH_NAME[plays], ZH_NAME[asked]
    return (f"使用命令时，**{campaign}** 团使用{p}，不接受其他规则的调查员，因此此调查员使用{p}，而非所选的{a}。"
            f"如需更改其规则，请使用{CONTROL_ZH[plays]}。")


NOTE_MARKS = ("as asked", "而非所选")        # in every form of the note, in each language


class HrTests(unittest.TestCase):
    setUp = ha.DiscordTests.setUp
    arun, build, conn, ctx, campaign = (ha.DiscordTests.arun, ha.DiscordTests.build, ha.DiscordTests.conn,
                                        ha.DiscordTests.ctx, ha.DiscordTests.campaign)
    heroes, create, made_for, lang = (ha.DiscordTests.heroes, ha.DiscordTests.create, ha.DiscordTests.made_for,
                                      ha.DiscordTests.lang)

    def choice(self, ruleset):
        from apps.discord_bot.characters_cog import app_commands
        return None if ruleset is None else app_commands.Choice(name=CODE[ruleset], value=ruleset)

    def hero(self, name):
        return next(i for i in self.heroes() if i.name == name)

    def test_hr1_campaign_ruleset_through_the_command_and_the_form(self):
        # Each way of finding a campaign, including overriding the option in either direction.
        cases = (
            # source, campaign rules, allow other, requested, stored, override note
            ("option", "coc7e", False, "pulp", "coc7e", True),
            ("channel", "pulp", False, "coc7e", "pulp", True),
            ("only", "pulp", False, None, "pulp", False),
            ("only", "coc7e", False, "pulp", "coc7e", True),
            ("channel", "pulp", False, "pulp", "pulp", False),
            ("option", "coc7e", True, "pulp", "pulp", False),
            ("channel", "pulp", True, "coc7e", "coc7e", False),
            ("none", "pulp", False, None, "coc7e", False),
            ("none", "coc7e", False, "pulp", "pulp", False),
            ("empty", None, False, "pulp", "pulp", False),
            ("empty", None, False, None, "coc7e", False),
        )
        for n, (source, rules, allow, option, stored, overridden) in enumerate(cases):
            guild, chan, lounge = 50_000 + n, 60_000 + n, 70_000 + n
            name, hero = f"C{n}", f"H{n}"
            cid = None
            if rules:
                cid = self.campaign(name, chan, guild=guild, ruleset=rules, allow_other_ruleset=allow)
            args = [self.choice(option)]
            if source == "option":
                args.append(str(cid))
            elif source == "none":
                args.append("none")
                cid = None
            channel = lounge if source in ("option", "only") else chan
            with self.subTest(source=source, rules=rules, option=option):
                modal, (kind, _, kw) = self.create(*args, guild=guild, channel=channel, name=hero)
                self.assertIsNotNone(modal)
                self.assertEqual(kind, "send_message")
                inv, content = self.hero(hero), kw["content"]
                self.assertEqual((inv.ruleset, inv.creation_campaign_id), (stored, cid))
                if overridden:
                    self.assertIn(f"Campaign **{name}** plays {CODE[stored]}", content)
                    self.assertEqual(content.count(f"not {CODE[option]} as asked"), 1, content)
                    self.assertIn("No campaign", content)
                else:
                    self.assertFalse(any(m in content for m in NOTE_MARKS), content)

    # --- invariant 3: the campaign gone before the form comes back, after an override --------------------------------
    def test_hr3_campaign_gone_after_an_override(self):
        from apps.discord_bot.pulp_creation_views import render_options
        from apps.discord_bot.views import render_panel
        n = 0
        for camp_rs, option in (("coc7e", "pulp"), ("pulp", "coc7e")):
            for how in ("archived", "deleted"):
                for lang in ("en", "zh", "both"):
                    n += 1
                    name, chan = f"Gone {n}", 7100 + n
                    cid = self.campaign(name, chan, ruleset=camp_rs)
                    self.lang(ha.D_ALICE, lang)
                    with self.subTest(camp=camp_rs, how=how, lang=lang):
                        it = ha.interaction(ha.D_ALICE, channel=chan)
                        self.arun(self.chars.create.callback(self.chars, it, self.choice(option)))
                        modal = it.response.calls[0][1][0]
                        with self.conn() as conn:
                            if how == "archived":
                                conn.execute("UPDATE campaigns SET status='archived' WHERE campaign_id=?", (cid,))
                            else:
                                conn.execute("PRAGMA foreign_keys=OFF")
                                conn.execute("DELETE FROM campaigns WHERE campaign_id=?", (cid,))
                            conn.commit()
                        ha.set_input(modal.name_input, f"G{n}")
                        it2 = ha.interaction(ha.D_ALICE)
                        self.arun(modal.on_submit(it2))
                        content = it2.response.calls[0][2]["content"]
                        inv = self.hero(f"G{n}")
                        self.assertEqual((inv.ruleset, inv.creation_campaign_id), (camp_rs, None))
                        plays, asked = CODE[camp_rs], CODE[option]
                        want = {"en": (1, 0), "zh": (0, 1), "both": (1, 1)}[lang]
                        self.assertEqual((content.count(gone_en(name, plays, asked)),
                                          content.count(gone_zh(name, plays, asked))), want, content)
                        self.assertNotIn("or a campaign that takes", content)    # not the line for an open campaign
                        if lang != "zh":
                            self.assertIn(f"Campaign **{name}** is no longer open", content)
                        self.assertLessEqual(len(content), 2000)
        # the controls the note names are on such a draft, under those names
        seven = next(i for i in self.heroes() if i.ruleset == "coc7e" and i.name.startswith("G"))
        pulp = next(i for i in self.heroes() if i.ruleset == "pulp" and i.name.startswith("G"))
        _, view = self.build(lambda: render_panel(self.ctx("en"), seven.id))
        self.assertIn("Rules", [getattr(b, "label", None) for b in view.children])
        _, view = self.build(lambda: render_panel(self.ctx("en"), pulp.id))
        self.assertIn("Pulp options", [getattr(b, "label", None) for b in view.children])
        _, view = self.build(lambda: render_options(self.ctx("en"), pulp.id))
        self.assertIn("Switch to Call of Cthulhu 7e", [getattr(b, "label", None) for b in view.children])

    # --- H3: the option's description is true and within Discord's limit ---------------------------------------------
    def test_hr4_the_ruleset_option_says_the_campaign_wins(self):
        param = next(p for p in self.chars.create.parameters if p.name == "ruleset")
        self.assertLessEqual(len(param.description), 100)
        self.assertRegex(param.description, re.compile(r"campaign that takes no other wins"))
        from cocbot.i18n import CATALOG
        self.assertNotIn("ha_create_mismatch", CATALOG)


if __name__ == "__main__":
    unittest.main()
