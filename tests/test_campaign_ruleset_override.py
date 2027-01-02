"""At /character create the campaign's ruleset wins over a `ruleset` option it does not take.

docs/PULP.md "Making a character for a campaign".
Shares the Discord set-up (tests/test_campaign_creation_limits.py DiscordTests) without running its tests again.
"""
import re
import unittest

import tests.test_campaign_creation_limits as ha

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


class CampaignRulesetOverrideTests(unittest.TestCase):
    setUp = ha.DiscordTests.setUp
    arun, build, conn, ctx, campaign = (ha.DiscordTests.arun, ha.DiscordTests.build, ha.DiscordTests.conn,
                                        ha.DiscordTests.ctx, ha.DiscordTests.campaign)
    heroes, create, made_for, lang = (ha.DiscordTests.heroes, ha.DiscordTests.create, ha.DiscordTests.made_for,
                                      ha.DiscordTests.lang)

    def choice(self, ruleset):
        from discord import app_commands
        return None if ruleset is None else app_commands.Choice(name=CODE[ruleset], value=ruleset)

    def hero(self, name):
        return next(i for i in self.heroes() if i.name == name)

    def check_fresh_sections(self, it, iid):
        from apps.discord_bot.sheet import weapon_list_views as weapons
        from engine.discord import picker, sheets

        warning = "⚠️ Join Night requires Standard 7e.\nSwitch rulesets or pick another campaign."
        for place in (weapons.REVIEW, *(weapons.EDITOR._replace(section=s) for s in ("weapons", "gear", "talents"))):
            with self.subTest(place=place):
                _, view = self.build(lambda: sheets.draw(it, iid, "rows", place=place))
                self.assertTrue(view.card.description.startswith(warning), view.card.description)
        for entry in ("", "shuriken"):
            with self.subTest(entry=entry):
                spot = picker.Spot("weapons_review", entry=entry)
                text, _ = self.build(lambda: picker._draw(it, iid, spot))
                self.assertIn(warning, text)

    def test_draft_sections_and_weapon_picker_keep_the_join_warning(self):
        from apps.discord_bot.sheet import weapon_list_views as weapons
        from cocbot.characters import sheet_values
        from cocbot.characters.sheet_edit import SheetRestService
        from engine.discord import picker, sheets
        from tests.fakes import on_private_button
        from tests.test_menu_reset import EditingFollowup

        cid = self.campaign("Night", 7001, ruleset="pulp")
        iid = ha.DiscordTests.draft(self, cid, "pulp")
        with self.conn() as db:
            rest = SheetRestService(db)
            gun = rest.add_weapon(ha.D_ALICE, iid, name="Ruby", skill="Handgun")
            rest.set_gear(ha.D_ALICE, iid, "Torch")
        host = ha.interaction(ha.D_ALICE)
        host.client = self.bot
        pages = []
        for key, row in (("weapons", gun.id), ("gear", 1)):
            place = weapons.EDITOR._replace(section=key, row=row)
            pages.append(self.build(lambda: sheets.draw(host, iid, "rows", place=place))[1])
        spot = picker.Spot("weapons_review", entry="shuriken")
        _, picker_view = self.build(lambda: picker._draw(host, iid, spot))
        with self.conn() as db:
            ha.CampaignService(db).set_rules(ha.D_KEEPER, cid, ruleset="coc7e", allow_other_ruleset=False)
        self.check_fresh_sections(host, iid)
        for post, (view, key) in enumerate(zip(pages, ("weapons", "gear")), 720):
            with self.subTest(key):
                button = view.form_buttons["add:" + key]
                it = on_private_button(ha.interaction(ha.D_ALICE), button)
                it.message.id, it.message.embeds = post, [view.card]
                it.client, it.followup = self.bot, EditingFollowup()
                self.build(lambda: self.bot._connection._view_store.add_view(view, post))
                self.addCleanup(view.stop)
                self.arun(button.callback(it))
                self.assertEqual(it.response.calls[0][0], "send_modal")
                self.assertEqual(len(it.followup.edits), 1)
                (message, edit), = it.followup.edits
                self.assertEqual(message, post)
                self.assertTrue(edit["embed"].description.startswith("⚠️ Join Night requires Standard 7e."))
                self.assertTrue(edit["embed"].description.endswith(view.card.description))
                self.assertTrue(view.children[0].options[0].default)
        take = picker_view.children[0]
        it = on_private_button(ha.interaction(ha.D_ALICE), take)
        it.client = self.bot
        self.arun(take.callback(it))
        with self.conn() as db:
            self.assertEqual(len(sheet_values.load_weapons(db, iid)), 2)

    def test_join_warning_on_the_first_form_press_and_each_step_until_resolved(self):
        from apps.discord_bot.creation.creation_views import render_step
        from apps.discord_bot.creation.campaign_choice_views import render_campaign_choice
        from apps.discord_bot.creation.pulp_options import render_ruleset
        from apps.discord_bot.sheet.editor import render_panel, render_story, sharing
        from tests.fakes import on_private_button
        from tests.test_menu_reset import EditingFollowup

        warning = "⚠️ Join Night requires Standard 7e.\nSwitch rulesets or pick another campaign."
        cid = self.campaign("Night", 7001, ruleset="pulp")
        other = self.campaign("Day", 7002, ruleset="pulp")
        ctx = self.ctx()
        one, two = [ha.DiscordTests.draft(self, cid, "pulp", name, "pulp_archaeologist", "adventurer")
                    for name in ("Ada", "Bea")]
        embed, view = self.build(lambda: render_step(ctx, one, "choices"))
        sheet, editor = self.build(lambda: render_panel(ctx, two))
        story, backstory = self.build(lambda: render_story(ctx, two))
        gear, equipment = self.build(lambda: render_story(ctx, two, "story"))
        _, talents = self.build(lambda: render_step(ctx, one, "talents"))
        self.assertNotIn(warning, embed.description)
        with self.conn() as db:
            ha.CampaignService(db).set_rules(ha.D_KEEPER, cid, ruleset="coc7e", allow_other_ruleset=False)

        for post, card, button in ((707, embed, view.form_buttons[0]), (708, sheet, editor.bio_button),
                                   (709, story, backstory.edit_select), (710, gear, equipment.edit_select)):
            it = on_private_button(ha.interaction(ha.D_ALICE), button)
            if post in (709, 710):
                button._values = [button.options[0].value if post == 709 else "look"]
                it.data.update(component_type=3, values=button.values)
            it.message.id, it.message.embeds = post, [card]
            it.client, it.followup = self.bot, EditingFollowup()
            self.build(lambda: self.bot._connection._view_store.add_view(button.view, post))
            self.addCleanup(button.view.stop)
            self.arun(button.callback(it))
            self.assertEqual(it.response.calls[0][0], "send_modal")
            (message, edit), = it.followup.edits
            self.assertEqual(message, post)
            self.assertTrue(edit["embed"].description.startswith(warning))
        for tab in ("backstory", "story"):
            card, _ = self.build(lambda: render_story(ctx, one, tab))
            self.assertTrue(card.description.startswith(warning))
        pending, _ = self.build(lambda: render_ruleset(ctx, two))
        self.assertTrue(pending.description.startswith(warning))
        _, _, prompt = ha.DiscordTests.click(self, talents.propose, ("lore",))
        self.assertTrue(prompt["content"].startswith(warning))
        self.assertIsNone(prompt["embed"])
        _, review = self.build(lambda: render_step(ctx, one, "review"))
        _, args, fields = ha.DiscordTests.click(self, review.go, ("choice", "lore"))
        self.assertTrue((args[0] if args else fields["content"]).startswith(warning))
        it = on_private_button(ha.interaction(ha.D_ALICE), editor.build_open_button)
        it.client = self.bot
        self.arun(editor.build_open_button.callback(it))
        self.assertTrue(ha.visible_reply(it)[2]["content"].startswith(warning))
        reopened = ha.interaction(ha.D_ALICE)
        reopened.client = self.bot
        self.arun(sharing(reopened, ctx, two, self.hero("Bea").rev, recovered=True))
        (_, args, options), = reopened.response.calls
        self.assertTrue(options["ephemeral"])
        self.assertIn(warning, args[0])
        self.assertIn("Everyone here can see personal details", args[0])
        for step in ("allocation", "review", "occupation", "characteristics", "archetype", "talents", "choices"):
            _, _, fields = ha.DiscordTests.click(self, view._goto(step))
            self.assertTrue(fields["embed"].description.startswith(warning), step)
            view = fields["view"]
        _, choose = self.build(lambda: render_campaign_choice(ctx, one))
        _, _, fields = ha.DiscordTests.click(self, choose.choose, str(other))
        self.assertNotIn(warning, fields["embed"].description)
        self.assertNotIn(warning, self.build(lambda: render_step(ctx, one, "choices"))[0].description)
        self.assertTrue(self.build(lambda: render_step(ctx, two, "choices"))[0].description.startswith(warning))
        with self.conn() as db:
            ha.InvestigatorService(db).switch_ruleset(ha.D_ALICE, two, "coc7e")
        self.assertNotIn(warning, self.build(lambda: render_step(ctx, two, "characteristics"))[0].description)
        with self.conn() as db:
            ha.CampaignService(db).set_rules(ha.D_KEEPER, cid, ruleset="pulp")
        age, _ = self.build(lambda: render_step(self.ctx("both"), two, "age"))
        self.assertTrue(age.description.startswith("⚠️ Join Night requires Pulp."))
        self.assertIn("加入「Night」须用低俗。", age.description)
        self.assertIn("请切换规则集或另选战役。", age.description)
        with self.conn() as db:
            ha.CampaignService(db).set_rules(ha.D_KEEPER, cid, allow_other_ruleset=True)
        self.assertNotIn("⚠️ Join ", self.build(lambda: render_step(ctx, two, "age"))[0].description)

    def test_warning_identifies_a_campaign_even_when_its_name_cannot_be_split(self):
        from apps.discord_bot.creation.creation_views import render_step, show_join_notice
        cases = (("1" * 40, None), ("<@123456789012345678>", None),
                 ("The Very Long Campaign", "The Very Long…"), ("**Bold** _x_", r"\*\*Bold\*\* \_x\_"))
        for i, (name, expected) in enumerate(cases):
            with self.subTest(name=name):
                cid = self.campaign(name, 7100 + i, ruleset="pulp")
                iid = ha.DiscordTests.draft(self, cid, "pulp", f"Ada {i}")
                with self.conn() as db:
                    ha.CampaignService(db).set_rules(ha.D_KEEPER, cid, ruleset="coc7e", allow_other_ruleset=False)
                ctx = self.ctx("both")
                card, view = self.build(lambda: render_step(ctx, iid, "age"))
                short = expected or f"#{cid}"
                self.assertIn(f"⚠️ Join {short} requires Standard 7e.", card.description)
                self.assertIn(f"⚠️ 加入「{short}」须用标准七版。", card.description)
                if name.startswith("**"):
                    card.description = "x" * 4096
                    with self.conn() as db:
                        show_join_notice(card, view, db, self.hero(f"Ada {i}"), ctx)
                    self.assertIn(f"Join {name} requires Standard 7e.", card.author.name)
                    self.assertEqual(card.description, "x" * 4096)

    def test_campaign_ruleset_through_the_command_and_the_form(self):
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

    # --- the campaign gone before the form comes back, after an override --------------------------------
    def test_campaign_gone_after_an_override(self):
        from apps.discord_bot.creation.pulp_options import render_options
        from apps.discord_bot.sheet.editor import render_panel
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
                                conn.execute("UPDATE campaign_records SET status='archived' WHERE campaign_id=?", (cid,))
                            else:
                                conn.execute("PRAGMA foreign_keys=OFF")
                                conn.execute("DELETE FROM campaign_records WHERE campaign_id=?", (cid,))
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

    # --- the option's description is true and within Discord's limit ---------------------------------------------
    def test_the_ruleset_option_says_the_campaign_wins(self):
        param = next(p for p in self.chars.create.parameters if p.name == "ruleset")
        self.assertLessEqual(len(param.description), 100)
        self.assertRegex(param.description, re.compile(r"campaign that takes no other wins"))
        from cocbot.catalogue import CATALOG
        self.assertNotIn("ha_create_mismatch", CATALOG)


if __name__ == "__main__":
    unittest.main()
