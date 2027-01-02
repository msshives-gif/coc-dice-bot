"""Finish quotes read through real draft and import services."""
import unittest
from itertools import product
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from tests import test_creation_review
from tests import test_pulp_discord_creation as base
from tests.fakes import GUILD, HAVE_DISCORD, fake_interaction, on_private_button
from tests.test_pulp_discord_creation import ALICE, LANGS, check_embed_limits, check_view_limits


class Message:
    id = 40

    def __init__(self, public, drop_description=False):
        self.flags = SimpleNamespace(ephemeral=not public)
        self.drop_description = drop_description
        self.other = SimpleNamespace(filename="Review.txt", description="player notes")
        self.attachments = [self.other]

    async def edit(self, **changes):
        if self.drop_description:
            for upload in changes.get("attachments", ()):
                if hasattr(upload, "fp"):
                    upload.description = None
        vars(self).update(changes)  # Discord retains omitted fields
        return self


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class FinishTermsTests(unittest.TestCase):
    base = test_creation_review.CreationReviewTests
    setUp, tearDown, arun, build, sub = base.setUp, base.tearDown, base.arun, base.build, base.sub
    ctx, svc, click, step, inv = base.ctx, base.svc, base.click, base.step, base.inv
    seven, check_quote = base.seven, base.check_quote

    def test_review_and_its_finish_quote_count_the_last_interest_points(self):
        from cocbot.occupations.service import CreationService
        iid = self.seven(credit=40)
        for left, word in ((1, "point"), (2, "points")):
            with self.svc() as conn:
                CreationService(conn).allocate_batch(ALICE, iid, {
                    "accounting": (60, 0), "law": (55, 0), "library_use": (45, 0),
                    "listen": (50, 0), "spot_hidden": (50, 0), "climb": (0, 50),
                    "charm": (0, 50), "persuade": (0, 60 - left)})
            embed, view = self.step(iid, "review")
            note = f"{left} personal interest {word} unspent."
            self.assertIn(note, embed.description)
            self.assertIn(f"Spend {left} interest {word}", [b.label for b in view.fix_buttons])
            self.assertEqual(view.finish_btn.label, f"Finish ({left} {word} unspent)…")
            armed = self.click(view.finish_btn.callback)[2]["view"]
            self.assertIn(note, "\n".join(armed.terms["notes"]))
            self.assertEqual(armed.finish_btn.label, f"Confirm: finish and lose {left} {word}")

    def test_an_import_with_one_warning_says_one_warning(self):
        from cocbot.export import sheet_import as si
        from tests.test_character_sheet_import import as_fields
        source = self.inv(self.seven(credit=40))
        with self.svc() as conn:
            fields = dict(as_fields(conn, source), investigator_name="Lou")
            iid = si.import_sheet(conn, ALICE, si.read_fields(fields)).investigator.id
            conn.commit()
            self.assertEqual(len(si.finish_warnings(conn, self.inv(iid))), 1)
        _, view = self.step(iid, "review")
        self.assertEqual(view.finish_btn.label, "Finish (1 warning)")
        armed = self.click(view.finish_btn.callback)[2]["view"]
        self.assertEqual(armed.finish_btn.label, "Finish anyway (1 warning)")

    def test_named_language_note_finishes_on_the_second_press(self):
        from cocbot.export import sheet_import as si
        from cocbot.rolls.improvement import ticks
        from tests.test_character_sheet_import import as_fields
        source = self.inv(self.seven(credit=40))
        for lang in LANGS:
            with self.subTest(lang=lang):
                with self.svc() as conn:
                    fields = dict(as_fields(conn, source), investigator_name="Lou" + lang,
                                  skill_language_own_name="Welsh", skill_language_own="17",
                                  skill_accounting_check="/Yes", skill_custom_1_name="Fine Coding",
                                  skill_custom_1="43", skill_custom_1_check="/Yes")
                    iid = si.import_sheet(conn, ALICE, si.read_fields(fields)).investigator.id
                    conn.commit()
                embed, view = self.step(iid, "review", lang)
                self.assertIn("Welsh", embed.description)
                if lang == "en":
                    self.assertIn("marks to apply Accounting", embed.description)
                    self.assertIn("Dropped Fine Coding", embed.description)
                armed = self.click(view.finish_btn.callback)[2]["view"]
                self.check_quote(armed)
                self.click(armed.finish_btn.callback)
                self.assertEqual(self.inv(iid).status, "ready")
                with self.svc() as conn:
                    self.assertEqual(list(ticks(conn, iid)), ["accounting"])

    def test_unmarked_import_has_no_mark_line(self):
        from apps.discord_bot.sheet.editor import render_panel
        from cocbot.export import sheet_import as si
        from tests.test_character_sheet_import import as_fields
        source = self.inv(self.seven(credit=40))
        with self.svc() as conn:
            fields = dict(as_fields(conn, source), investigator_name="Lou")
            iid = si.import_sheet(conn, ALICE, si.read_fields(fields)).investigator.id
            fields.update(investigator_name="Ida", investigator_occupation="")
            basic = si.import_sheet(conn, ALICE, si.read_fields(fields)).investigator.id
            conn.commit()
        embed, view = self.step(iid, "review")
        self.assertNotIn("Improvement marks", embed.description)
        self.assertIn("marks", view.terms["totals"])
        _, editor = self.build(lambda: render_panel(self.ctx(), basic))
        post = Message(False)
        self.press(post, editor.finish_button)
        self.assertIn("Starting Luck", post.content)
        self.assertNotIn("Improvement marks", post.content)

    def test_paper_mark_by_key_and_name_counts_once(self):
        import json
        from dataclasses import replace
        from cocbot.export.sheet_import import marks_at_finish
        from cocbot.occupations.service import CreationService
        iid = self.seven(credit=40)
        record = dict(ticks=["accounting", "credit_rating"], ticks_named=["Accounting", "Credit Rating"])
        with self.svc() as conn:
            for points in (0, 20):
                if points:
                    CreationService(conn).allocate(ALICE, iid, "accounting", occupation_points=points)
                marked = replace(self.inv(iid), imported_sheet=json.dumps(record))
                self.assertEqual(marks_at_finish(conn, marked), (["accounting"], ["credit_rating"], []))

    def press(self, message, item, who=ALICE):
        from engine.discord import delivery
        it = on_private_button(fake_interaction(who), item)
        message.components = it.message.components
        it.message, it.client, it.channel_id = message, self.bot, 900
        it.edit_original_response = it.response.edit_message = message.edit
        delivery.watch(it, control=True)
        self.arun(item.callback(it))
        return it

    def accept_unchanged(self, post):
        """Compare the digest on the editor control with the runner's actual locked recheck."""
        from engine.table.confirmation import Button
        quote = post.view.button.digest
        shown = Button.shown
        reads = []

        def capture(parts):
            button = shown(parts)
            reads.append(button.digest)
            return button

        with patch.object(Button, "shown", capture):
            self.press(post, post.view.children[0])
        self.assertEqual(reads, [quote])

    def test_unchecked_finish_warns_before_losing_the_switch_even_on_recheck(self):
        from apps.discord_bot.sheet.editor import render_panel
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService

        for recheck in (False, True):
            with self.subTest(recheck=recheck):
                with self.svc() as conn:
                    cid = CampaignService(conn).create(base.BOB, f"Night {int(recheck)}", channel_id=910 + recheck,
                                                       guild_id=base.GUILD).id
                    svc = InvestigatorService(conn)
                    iid = svc.create(ALICE, f"Ada {recheck}", "coc7e", creation_campaign_id=cid).id
                    svc.set_characteristics(ALICE, iid, base.FULL)
                _, editor = self.build(lambda: render_panel(self.ctx(), iid))
                post = Message(False)
                if recheck:
                    self.press(post, editor.finish_button)
                    self.assertNotIn("⚠️ Join ", post.content)
                    self.assertNotIn("Only drafts", post.content)
                with self.svc() as conn:
                    CampaignService(conn).set_rules(base.BOB, cid, ruleset="pulp", allow_other_ruleset=False)
                self.press(post, post.view.children[0] if recheck else editor.finish_button)
                self.assertEqual(self.inv(iid).status, "draft")
                self.assertLess(post.content.index(f"Ada {recheck}"), post.content.index("⚠️ Join "))
                self.assertTrue(post.content.endswith(
                    f"⚠️ Join Night {int(recheck)} requires Pulp.\nOnly drafts can switch rulesets.\n"
                    "Switch before Finish or pick another campaign."), post.content)
                self.accept_unchanged(post)
                self.assertEqual(self.inv(iid).status, "ready")

    def test_cap_change_at_confirm_is_visible_with_join_terms(self):
        from cocbot.campaigns.service import CampaignService

        iid = self.seven(credit=40)
        with self.svc() as conn:
            campaigns = CampaignService(conn)
            cid = campaigns.create(base.BOB, "Night", channel_id=910, guild_id=GUILD).id
            campaigns.set_creation_campaign(ALICE, iid, cid, guild_id=GUILD)
        self.check_sheet_and_campaign_renames(iid, cid)
        with self.svc() as conn:
            CampaignService(conn).set_rules(base.BOB, cid, ruleset="pulp", allow_other_ruleset=False)
        _, view = self.step(iid, "review", "both", confirm=True)
        with self.svc() as conn:
            CampaignService(conn).set_rules(base.BOB, cid, skill_cap=75)
        reply = self.click(view.finish_btn.callback)[2]
        self.assertEqual(self.inv(iid).status, "draft")
        self.assertTrue(reply["view"].confirm)
        self.assertNotIn("Values changed", reply["content"])
        footer = reply["embed"].footer.text
        self.assertIn("Starting skill cap 80 → 75", footer)
        self.assertIn("初始技能上限 80 → 75", footer)
        self.assertIn("Join Day requires Pulp.", footer)
        self.click(reply["view"].finish_btn.callback)
        self.assertEqual(self.inv(iid).status, "ready")

    def test_unspent_finish_rechecks_the_campaign_below_the_skills(self):
        from cocbot.campaigns.service import CampaignService
        for recheck in (False, True):
            with self.subTest(recheck=recheck):
                iid = self.seven(credit=40, name=f"Ada {recheck}")
                with self.svc() as conn:
                    campaigns = CampaignService(conn)
                    name = f"**Bold** _{int(recheck)}_"
                    cid = campaigns.create(base.BOB, name, channel_id=910 + recheck,
                                           guild_id=GUILD).id
                    campaigns.set_creation_campaign(ALICE, iid, cid, guild_id=GUILD)
                _, view = self.step(iid, "review", "both")
                if recheck:
                    view = self.click(view.finish_btn.callback)[2]["view"]
                    self.assertTrue(view.confirm)
                with self.svc() as conn:
                    CampaignService(conn).set_rules(base.BOB, cid, ruleset="pulp", allow_other_ruleset=False)
                reply = self.click(view.finish_btn.callback)[2]
                self.assertEqual(self.inv(iid).status, "draft")
                card, armed = reply["embed"], reply["view"]
                self.assertTrue(armed.confirm and card.fields)
                self.assertIn("Nothing on the sheet stops Finish.", card.description)
                self.assertIn("角色卡本身没有阻止完成的问题。", card.description)
                self.assertIn(f"Join {name} requires Pulp.\nOnly drafts can switch rulesets.\n"
                              "Switch before Finish or pick another campaign.", card.footer.text)
                self.assertIn(f"加入「{name}」须用低俗。\n只有草稿能切换规则集。\n请在完成前切换或另选战役。", card.footer.text)
                self.click(armed.finish_btn.callback)
                self.assertEqual(self.inv(iid).status, "ready")

    def test_full_armed_review_can_gain_a_warning_on_menu_reset(self):
        from cocbot.campaigns.service import CampaignService
        from cocbot.ui import skills_panel
        from engine.discord import delivery, menu_reset
        from engine.text import limits
        from tests.test_menu_reset import EditingFollowup

        iid = self.seven(credit=40)
        with self.svc() as conn:
            campaigns = CampaignService(conn)
            cid = campaigns.create(base.BOB, "Lantern Nights", channel_id=910, guild_id=GUILD).id
            campaigns.set_creation_campaign(ALICE, iid, cid, guild_id=GUILD)
        # Fill the real skills packer without needing hundreds of installed skills.
        with patch("apps.discord_bot.creation.review_views.skills_panel", wraps=skills_panel) as panel:
            panel.panel_lines.return_value = ["Skill 50"] * 700
            card, view = self.step(iid, "review", "both", confirm=True)
        self.assertIsNotNone(view.guard)
        self.assertGreater(len(card), 5600)
        self.assertFalse(card.footer.text)
        self.assertIn("Nothing stops Finish.", card.description)
        with self.svc() as conn:
            CampaignService(conn).set_rules(base.BOB, cid, ruleset="pulp", allow_other_ruleset=False)

        menu = view.step_menu
        it = on_private_button(fake_interaction(ALICE), menu)
        it.data.update(component_type=3, values=[menu.options[0].value])
        it.message.id, it.message.embeds = 707, [card]
        it.client, it.followup = self.bot, EditingFollowup()
        delivery.watch(it, control=True).form = True
        with patch.dict(self.bot._connection._view_store._synced_message_views, {it.message.id: view}):
            self.arun(menu_reset.redraw(it, view))
        (_, edit), = it.followup.edits
        self.assertIs(edit["view"], view)
        fresh = edit["embed"]
        self.assertIn("Nothing on the sheet stops Finish.", fresh.description)
        self.assertIn("Join Lantern Nights requires Pulp.", fresh.footer.text)
        self.assertIn("加入「Lantern Nights」须用低俗。", fresh.footer.text)
        self.assertLessEqual(len(fresh), limits.EMBED_TOTAL)

    def check_sheet_and_campaign_renames(self, iid, cid):
        from cocbot.characters.service import InvestigatorService
        from engine.storage import campaigns

        _, review = self.step(iid, "review", "both")
        with self.svc() as conn:
            InvestigatorService(conn).update_bio(ALICE, iid, name="Fern")
        armed = self.click(review.finish_btn.callback)[2]
        with self.subTest("sheet"):
            self.assertEqual(armed["embed"].footer.text, "The sheet changed.\n角色卡已更改。")
        with self.svc() as conn, conn:
            campaigns.rename(conn, cid, "Day")
        fresh = self.click(armed["view"].finish_btn.callback)[2]
        self.assertEqual(self.inv(iid).status, "draft")
        self.assertEqual(fresh["embed"].footer.text, "Campaign Night → Day\n战役 Night → Day")

    def test_plain_draft_routes(self):
        from apps.discord_bot.sheet.editor import render_panel
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.service import CreationService
        from cocbot.specializations import ensure
        from tests.test_campaign_creation_limits import THREE
        from tests.test_pulp_discord_creation import FULL, PulpDiscordTests
        for route in ("7e", "Pulp", "basic"):
            with self.subTest(route=route):
                if route == "basic":
                    with self.svc() as conn:
                        svc = InvestigatorService(conn)
                        iid = svc.create(ALICE, route, "coc7e").id
                        svc.set_characteristics(ALICE, iid, FULL)
                        svc.set_resources(ALICE, iid, san="0")
                    _, editor = self.build(lambda: render_panel(self.ctx(), iid))
                    blocked = Message(False)
                    it = self.press(blocked, editor.finish_button)
                    text = it.followup.calls[0][0][0]
                    self.assertIn("Not finished yet", text)
                    self.assertIn("Starting Sanity is 0", text)
                    self.assertFalse(getattr(blocked, "view", None))
                    with self.svc() as conn:
                        InvestigatorService(conn).set_resources(ALICE, iid, san="")
                    _, editor = self.build(lambda: render_panel(self.ctx(), iid))
                    post = Message(False)
                    self.press(post, editor.finish_button)
                    self.accept_unchanged(post)
                else:
                    if route == "7e":
                        iid = self.seven(credit=40)
                    else:
                        iid = PulpDiscordTests.pulp_hero(self, route, True, "adventurer", "DEX", THREE[:2])
                        with self.svc() as conn:
                            creation = CreationService(conn)
                            creation.set_occupation(ALICE, iid, "pulp_archaeologist")
                            creation.set_pick(ALICE, iid, 7, 0, "astronomy")
                            with conn:
                                latin = ensure(conn, "language_foreign", "Latin")
                            creation.set_pick(ALICE, iid, 3, 0, latin)
                            creation.allocate(ALICE, iid, "credit_rating", occupation_points=20)
                    _, view = self.step(iid, "review")
                    armed = self.click(view.finish_btn.callback)[2]["view"]
                    self.check_quote(armed)
                    self.click(armed.finish_btn.callback)
                self.assertEqual(self.inv(iid).status, "ready")

    def long_import(self):
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        from cocbot.export import sheet_import as si, sheet_pdf as pdf
        from tests.test_character_sheet_import import as_fields
        src = self.inv(self.seven(credit=40))
        with self.svc() as conn:
            fields = dict(as_fields(conn, src), investigator_name="Iris", investigator_occupation="",
                          characteristic_con="500", attribute_hit_point_current="2", attribute_luck_starting="88",
                          skill_accounting_check="/Yes")
            for key in pdf.FIXED[pdf.sheet_values(conn, src, []).kind]:
                fields[f"skill_{key}"] = "incorrect value xxx"
            iid = si.import_sheet(conn, ALICE, si.read_fields(fields)).investigator.id
            InvestigatorService(conn).set_characteristics(ALICE, iid, {"CON": 55})
            campaigns = CampaignService(conn)
            cid = campaigns.create(base.BOB, "Night", channel_id=900, guild_id=GUILD).id
            campaigns.set_creation_campaign(ALICE, iid, cid, guild_id=GUILD)
            inv = self.inv(iid)
            self.assertFalse(inv.occupation_id)
            self.assertEqual(inv.hp, 12)
            n = len(si.finish_warnings(conn, inv))
        return inv, cid, n

    def check_long_question(self, post, n):
        warning = ("⚠️ Join Night requires Pulp.\nOnly drafts can switch rulesets.\n"
                   "Switch before Finish or pick another campaign.")
        self.assertLessEqual(len(post.content), 2000)
        self.assertTrue(post.content.endswith("📎 Review.txt\n" + warning), post.content)
        full = post.attachments[-1].fp.read().decode()
        self.assertTrue(full.endswith(warning))
        self.assertEqual(full.count("⚠️"), n + 1)
        self.assertIn("Finish unchecked skips", full)
        return full

    def test_unchecked_import_keeps_paper_values_and_all_warnings(self):
        from apps.discord_bot.sheet.editor import render_panel
        from cocbot.campaigns.service import CampaignService
        from cocbot.rolls.improvement import ticks
        inv, cid, n = self.long_import()
        iid = inv.id
        with self.svc() as conn:
            CampaignService(conn).set_rules(base.BOB, cid, ruleset="pulp", allow_other_ruleset=False)
        post = Message(False)
        _, editor = self.build(lambda: render_panel(self.ctx(), iid))
        self.press(post, editor.finish_button)
        self.assertIn("HP 2/12", post.content)
        self.assertIn("Starting Luck 88", post.content)
        other, _ = post.attachments
        self.assertIn("marks to apply Accounting", self.check_long_question(post, n))
        # A mark becomes unavailable without changing any warning or the draft revision.
        with patch("cocbot.rolls.improvement.holding_refusal", return_value="unavailable"):
            self.press(post, post.view.children[0])
            self.assertIn("Dropped Accounting", self.check_long_question(post, n))
            self.assertEqual(self.inv(iid).status, "draft")
        self.press(post, post.view.children[0])
        self.assertIn("marks to apply Accounting", self.check_long_question(post, n))
        self.assertEqual(self.inv(iid).rev, inv.rev)
        self.accept_unchanged(post)
        self.assertEqual(post.attachments, [other])
        done = self.inv(iid)
        self.assertEqual((done.status, done.hp, done.starting_luck), ("ready", 2, 88))
        self.assertFalse(done.creation_validated)
        with self.svc() as conn:
            self.assertEqual(list(ticks(conn, iid)), ["accounting"])

    def test_keeper_rechecks_long_unchecked_import_on_shared_card(self):
        from dataclasses import replace
        from apps.discord_bot.sheet.editor import render_panel
        from cocbot.campaigns.service import CampaignService
        from engine.discord.open_build import Card
        from engine.storage import builds
        from engine.storage.one_tx import one_tx

        inv, cid, n = self.long_import()
        post = Message(True)
        _, editor = self.build(lambda: render_panel(replace(self.ctx(), channel_id=900), inv.id))
        with self.svc() as conn, one_tx(conn) as tx:
            builds.start(tx, inv.id, ALICE, GUILD, 900, "begin")
            tx.execute("UPDATE open_builds SET message='40' WHERE character_id=?", (inv.id,))
            Card(builds.read(tx, inv.id), "en", message=post).bind(editor)
        self.press(post, editor.finish_button, base.BOB)
        self.assertNotIn("⚠️ Join ", post.content)
        self.assertEqual(post.attachments[-1].fp.read().decode().count("⚠️"), n)
        with self.svc() as conn:
            CampaignService(conn).set_rules(base.BOB, cid, ruleset="pulp", allow_other_ruleset=False)
        self.press(post, post.view.children[0], base.BOB)
        self.assertEqual(self.inv(inv.id).status, "draft")
        self.assertIn(f"<@{base.BOB}>", post.content)
        self.check_long_question(post, n)
        self.press(post, post.view.children[0], base.BOB)
        self.assertEqual(self.inv(inv.id).status, "ready")

    def test_replace_only_this_quote(self):
        from dataclasses import replace
        from apps.discord_bot.creation.creation_views import render_step
        from apps.discord_bot.recovery.question_recovery import recover
        from cocbot.sheet import review as findings
        from engine.discord.controls import bare
        from engine.discord.open_build import Card, escape
        from engine.storage import builds
        from engine.storage.one_tx import one_tx
        real = findings.findings

        def longer(*args):
            f = real(*args)
            if route == "stop":
                # Simulate long notes without Fix buttons, leaving room for Stop on the card.
                f.optional.clear()
                f.notes.clear()
            if tail:
                f.notes.extend(findings.Finding(findings.NOTE, ("中英 mixed " * 40 + tail,)) for _ in range(20))
            return f

        for route, drop in product(("private", "public", "stop", "retire"), (False, True)):
            with self.subTest(route=route, drop=drop), patch.object(findings, "findings", longer):
                public = route != "private"
                iid = self.seven(credit=40, name=f"Quote{route}{drop}")
                post = Message(public, drop)
                ctx = replace(self.ctx(), channel_id=900)
                tail = "first"
                _, post.view = self.build(lambda: render_step(ctx, iid, "review"))
                if public:
                    with self.svc() as conn, one_tx(conn) as tx:
                        builds.start(tx, iid, ALICE, GUILD, 900, f"begin{iid}")
                        tx.execute("UPDATE open_builds SET message='40' WHERE character_id=?", (iid,))
                        build = builds.read(tx, iid)
                    Card(build, "en", message=post).bind(post.view)

                def finish():
                    self.press(post, post.view.finish_btn)

                for tail in ("first", "second"):
                    finish()
                    other, quote = post.attachments
                    self.assertIs(other, post.other)
                    self.assertEqual(quote.description is None, drop)
                    self.assertTrue(quote.fp.read().decode().endswith(tail))
                if route in ("stop", "retire"):
                    notes = SimpleNamespace(filename="Notes.txt")
                    post.attachments.append(notes)
                if route == "stop":
                    self.press(post, post.view.build_open_button)
                elif route == "retire":
                    # Private Stop fetches the public post before retiring it.
                    post.fetch = AsyncMock(return_value=post)
                    channel = SimpleNamespace(get_partial_message=lambda mid: post)
                    stop = self.build(lambda: escape(fake_interaction(ALICE), build, "en"))
                    private = Message(False)
                    private.id = 41
                    with patch.object(self.bot, "get_channel", return_value=channel):
                        self.press(private, stop.children[0])
                    post.fetch.assert_awaited_once()
                if route in ("stop", "retire"):
                    self.assertIsNone(post.view)
                    self.assertEqual(post.attachments, [post.other, notes])
                    self.assertEqual(self.inv(iid).status, "draft")
                    continue
                if not public:
                    code = bare(post.view.finish_btn.custom_id)
                    post.view, body = self.build(lambda: recover(self.db, ALICE, 900, "en", custom=code))
                    self.assertIn("Press Finish", body)
                    self.assertNotIn("no longer available", body)
                    finish()
                    self.assertTrue(post.attachments[-1].fp.read().decode().endswith(tail))
                tail = ""
                finish()
                self.assertEqual(post.attachments, [post.other])
                self.assertEqual(self.inv(iid).status, "draft")
                tail = "again"
                finish()
                self.assertEqual(len(post.attachments), 2)
                self.assertTrue(post.attachments[-1].fp.read().decode().endswith(tail))
                self.press(post, post.view.guard.cancel)
                self.assertEqual(post.attachments, [post.other])
                finish()
                self.assertEqual(len(post.attachments), 2)
                post.view.step_menu._values = ["sheet"]
                self.press(post, post.view.step_menu)
                self.assertEqual(post.attachments, [post.other])
                self.press(post, post.view.finish_button)
                finish()
                finish()
                self.assertEqual(self.inv(iid).status, "ready")
                self.assertEqual(post.attachments, [post.other])

    def test_same_loss_cancel_failed_copy_and_join(self):
        from dataclasses import replace
        from unittest.mock import patch
        from apps.discord_bot.creation.creation_views import render_step
        from apps.discord_bot.recovery.question_recovery import recover
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.service import CreationService
        from engine.discord.controls import bare
        from tests.fakes import visible_reply

        ctx = replace(self.ctx(), channel_id=900)
        iid = self.seven(credit=40)
        with self.svc() as conn:
            camps = CampaignService(conn)
            cid = camps.create(base.BOB, "Night", channel_id=900, guild_id=base.GUILD).id
            camps.invite(base.BOB, cid, ALICE)
            CreationService(conn).allocate_batch(ALICE, iid, {"accounting": (10, 0)})

        def armed():
            return self.build(lambda: render_step(ctx, iid, "review", confirm=True))[1]

        old = armed()
        self.check_quote(old)
        with self.svc() as conn:
            CreationService(conn).allocate_batch(ALICE, iid, {"accounting": (0, 10)})
        fresh = self.click(old.finish_btn.callback)[2]
        self.assertIn("Values changed", fresh["embed"].description)
        self.assertIn("**Occupation** 40 of 300 · 260 left", fresh["embed"].description)
        self.assertIn("**Personal interest** 10 of 160 · 150 left", fresh["embed"].description)
        self.assertEqual(self.inv(iid).status, "draft")
        confirm = armed()
        self.assertEqual(confirm.finish_btn.label, old.finish_btn.label)
        raw = bare(confirm.finish_btn.custom_id)
        def reopen():
            return self.build(lambda: recover(self.db, ALICE, 900, "en", custom=raw))
        copy, _ = reopen()
        self.click(copy.guard.cancel.callback)
        self.assertIn("already cancelled", self.click(confirm.finish_btn.callback)[1][0])
        self.assertIn("already cancelled", reopen()[1])
        self.assertEqual(self.inv(iid).status, "draft")

        it, last = fake_interaction(ALICE), armed()
        with patch.object(InvestigatorService, "_save_created_copy", side_effect=OSError) as save:
            self.arun(last.finish_btn.callback(it))
            self.assertIn("could not be saved", visible_reply(it)[2]["content"])
            self.assertEqual(self.inv(iid).status, "ready")
            self.click(last.finish_btn.callback)
            save.assert_called_once()
        join = visible_reply(it)[2]["view"].join_button
        self.assertEqual(join.label, "Join Night")
        self.assertIn("joined", self.click(join.callback)[2]["content"])

    def test_long_quote_rechecks_the_last_note(self):
        from unittest.mock import patch
        from cocbot.sheet import review
        iid, real = self.seven(credit=40), review.findings
        tail = "末尾"

        def many(*args):
            found = real(*args)
            found.notes.extend(review.Finding(review.NOTE, ("中英 mixed " * 40 + str(i),)) for i in range(20))
            found.notes.append(review.Finding(review.NOTE, (tail,)))
            return found

        with patch.object(review, "findings", many):
            for lang in ("zh", "both"):
                tail = "末尾"
                _, v = self.step(iid, "review", lang)
                reply = self.click(v.finish_btn.callback)[2]
                check_embed_limits(self, reply["embed"])
                check_view_limits(self, reply["view"])
                self.assertTrue(reply["attachments"][0].fp.read().decode().endswith(tail))
                tail = "已变更"
                fresh = self.click(reply["view"].finish_btn.callback)[2]
                self.assertTrue(fresh["attachments"][0].fp.read().decode().endswith(tail))
                self.assertIn("请重新核对后再确认。", fresh["embed"].footer.text)
                self.assertEqual(self.inv(iid).status, "draft")
