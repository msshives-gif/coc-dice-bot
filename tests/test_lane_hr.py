"""Lane Hr: at /character create the campaign's ruleset wins over a `ruleset` option it does not take.

docs/PULP.md "Making a character for a campaign". Expected values are written here by hand from the brief: the table
of outcomes, the exact English lines of the note, the controls it names. None is computed by the code under test.
Shares lane Ha's Discord set-up (tests/test_lane_ha.py DiscordTests) without running its tests again.
"""
import re
import unittest

import tests.test_lane_ha as ha
from cocbot.campaigns.service import NAME_MAX_LEN, CampaignService

SEVEN, PULP = "Call of Cthulhu 7e", "Pulp Cthulhu"
ZH_NAME = {SEVEN: "克苏鲁的呼唤第七版", PULP: "低俗克苏鲁"}
CODE = {"coc7e": SEVEN, "pulp": PULP}


def note_en(campaign, plays, asked):
    """The note, as the brief asks for it, written out in English."""
    return (f"Campaign **{campaign}** plays {plays} and takes no investigator of another ruleset, so this investigator "
            f"uses {plays}, not {asked} as asked. For a {asked} investigator, use `/character create` with "
            f"`campaign:` No campaign, or a campaign that takes {asked}.")


def note_zh(campaign, plays, asked):
    p, a = ZH_NAME[plays], ZH_NAME[asked]
    return (f"**{campaign}** 团使用{p}，不接受其他规则的调查员，因此此调查员使用{p}，而非所选的{a}。"
            f"如需{a}调查员，请使用 `/character create` 并将 `campaign:` 设为“不为任何团”，或设为接受{a}的团。")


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


# Invariant 1, written out: (the campaign's ruleset, other rulesets allowed, the ruleset option) ->
# (the stored ruleset, the ruleset named as asked for in the note, or None: no note). For a campaign chosen by the
# option, by the channel, or as the player's only one.
TABLE = [
    ("coc7e", False, None,    "coc7e", None),
    ("coc7e", False, "coc7e", "coc7e", None),
    ("coc7e", False, "pulp",  "coc7e", "pulp"),
    ("coc7e", True,  None,    "coc7e", None),
    ("coc7e", True,  "coc7e", "coc7e", None),
    ("coc7e", True,  "pulp",  "pulp",  None),
    ("pulp",  False, None,    "pulp",  None),
    ("pulp",  False, "coc7e", "pulp",  "coc7e"),
    ("pulp",  False, "pulp",  "pulp",  None),
    ("pulp",  True,  None,    "pulp",  None),
    ("pulp",  True,  "coc7e", "coc7e", None),
    ("pulp",  True,  "pulp",  "pulp",  None),
]
# With "No campaign" picked (in the campaign's own channel), or no campaign at all: the option, else the default
# (the suite's COC_DEFAULT_RULESET is coc7e), never a note.
NO_CAMPAIGN_TABLE = {None: "coc7e", "coc7e": "coc7e", "pulp": "pulp"}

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

    def hero(self, name, archive=True):
        """The stored investigator; then archived, since a player may hold only so many live ones."""
        inv = next(i for i in self.heroes() if i.name == name)
        if archive:
            with self.conn() as conn:
                conn.execute("UPDATE investigators SET status='archived' WHERE investigator_id=?", (inv.id,))
                conn.commit()
        return inv

    # --- invariant 1: the table, through the command and the form ------------------------------------------------
    def test_hr1_the_table_through_the_command_and_the_form(self):
        n = 0
        for camp_rs, allow, option, stored, asked in TABLE:
            for source in ("option", "channel", "only", "no campaign"):
                n += 1
                guild, chan, lounge = 50_000 + n, 60_000 + n, 70_000 + n
                name = f"C{n}"
                cid = self.campaign(name, chan, guild=guild, ruleset=camp_rs, allow_other_ruleset=allow)
                hero = f"H{n}"
                args = {"option": ((self.choice(option), str(cid)), lounge), "channel": ((self.choice(option),), chan),
                        "only": ((self.choice(option),), lounge),
                        "no campaign": ((self.choice(option), "none"), chan)}[source]
                with self.subTest(camp=camp_rs, allow=allow, option=option, source=source):
                    modal, (kind, _, kw) = self.create(*args[0], guild=guild, channel=args[1], name=hero)
                    self.assertIsNotNone(modal)                                          # the form opened
                    self.assertEqual(kind, "send_message")
                    inv, content = self.hero(hero), kw["content"]
                    if source == "no campaign":
                        self.assertEqual((inv.ruleset, inv.creation_campaign_id),
                                         (NO_CAMPAIGN_TABLE[option], None))
                        self.assertFalse(any(m in content for m in NOTE_MARKS), content)
                        continue
                    self.assertEqual((inv.ruleset, inv.creation_campaign_id), (stored, cid))
                    if asked is None:
                        self.assertFalse(any(m in content for m in NOTE_MARKS), content)
                    else:
                        self.assertEqual(content.count(note_en(name, CODE[stored], CODE[asked])), 1, content)
        for option, stored in NO_CAMPAIGN_TABLE.items():                                 # no campaign at all
            n += 1
            with self.subTest(source="none at all", option=option):
                _, (_, _, kw) = self.create(self.choice(option), guild=50_000 + n, channel=60_000 + n, name=f"H{n}")
                inv = self.hero(f"H{n}")
                self.assertEqual((inv.ruleset, inv.creation_campaign_id), (stored, None))
                self.assertFalse(any(m in kw["content"] for m in NOTE_MARKS), kw["content"])

    # --- invariant 2: the note in each language, once, within limits with the longest campaign name --------------
    def test_hr2_the_note_in_every_language_within_limits(self):
        long = "N" * (NAME_MAX_LEN - 2)
        cases = [(f"{long}S7", "coc7e", "pulp"), (f"{long}SP", "pulp", "coc7e")]
        n = 0
        for name, camp_rs, option in cases:
            cid = self.campaign(name, 7000 + len(name) + (camp_rs == "pulp"), ruleset=camp_rs)
            plays, asked = CODE[camp_rs], CODE[option]
            for lang in ("en", "zh", "both"):
                n += 1
                self.lang(ha.D_ALICE, lang)
                with self.subTest(camp=camp_rs, lang=lang):
                    _, (_, _, kw) = self.create(self.choice(option), str(cid), name=f"L{n}")
                    content = kw["content"]
                    self.assertLessEqual(len(content), 2000)
                    want = {"en": (1, 0), "zh": (0, 1), "both": (1, 1)}[lang]
                    self.assertEqual((content.count(note_en(name, plays, asked)),
                                      content.count(note_zh(name, plays, asked))), want, content)
                    self.assertEqual(self.hero(f"L{n}").ruleset, camp_rs)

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
                        inv = self.hero(f"G{n}", archive=False)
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
