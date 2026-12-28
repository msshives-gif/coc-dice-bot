"""Open the Discord forms with both languages enabled, including a long investigator name."""
from types import SimpleNamespace

import discord

from apps.discord_bot.creation import (age_views, allocation_views, archetype_points_views, characteristic_methods,
                                       choices_form, creation_views, experience_views, occupation_views, point_forms,
                                       points_views, pulp_talent_choice, skill_picker_views, specialization_views)
from apps.discord_bot.keeper import keeper_views, party_views
from apps.discord_bot.play.combat import ammo_views, damage_views, soak_views
from apps.discord_bot.play.rolls import contest, psychic_costs, roll_views
from apps.discord_bot.play.sanity import sanity_loss_views, sanity_reduce_views, table_views
from apps.discord_bot.posts.panels import Ctx
from apps.discord_bot.sheet import editor
from cocbot.campaigns.service import CampaignService
from engine.discord import picker
from cocbot.characters import age, sheet_edit
from cocbot.characters.service import InvestigatorService
from cocbot.occupations.service import CreationService
from tests import test_pulp_discord_play as play
from tests.test_keeper_adjust import ALICE, GUILD, KEEPER, TABLE, KeeperAdjustBase


class BilingualForms(KeeperAdjustBase):
    def forms(self, roll):
        ctx = Ctx(self.db, ALICE, GUILD, "both", TABLE)
        keeper = Ctx(self.db, KEEPER, GUILD, "both", TABLE)
        chars = InvestigatorService(self.reader)
        draft = chars.create(ALICE, "Elizabeth Rutherford", "coc7e")
        chars.set_characteristics(ALICE, draft.id, play.FULL)
        CreationService(self.reader).set_occupation(ALICE, draft.id, "antiquarian")
        inv = chars.get(ALICE, draft.id)
        _, choices = creation_views.render_step(ctx, inv.id, "choices")
        yield choices_form.ChoicesModal(choices, 0)
        step = SimpleNamespace(ctx=ctx, investigator_id=inv.id, rev=inv.rev, split=None, sent=None,
                               query=None, picker=None, family="language_foreign", two_fields=True,
                               lang="both", talent_key="lore", defer_name=False)
        yield age_views.AgeModal(step, 50)
        yield age_views.AgeSplitModal(step, age.band_for(50), inv.characteristics)
        yield characteristic_methods.MethodModal(ctx, inv, "point_buy")
        yield occupation_views.OccupationSearchModal(step)
        yield occupation_views.HomebrewModal(step)
        yield skill_picker_views.SkillSearchModal(step)
        yield specialization_views.SpecNameModal(step)
        yield pulp_talent_choice.TalentChoiceModal(step)
        yield experience_views.MythosModal(step)
        points = SimpleNamespace(ctx=ctx, investigator_id=inv.id, rev=inv.rev, keys=["spot_hidden"], values={},
                                 names={}, mode="set", left=100, unknown=set(), points={}, extra=lambda key: 0)
        yield experience_views.PackagePointsModal(points)
        yield archetype_points_views.ArchetypePointsModal(points)
        yield point_forms.SkillEditModal(points, "spot_hidden", True)
        yield points_views.PointsBoxModal(points, "interest")
        points.left = (100, 100)
        yield allocation_views.InterestPointsModal(points, "spot_hidden")

        yield editor.CreateModal(ctx)
        yield editor.modal(ctx, inv, "bio", review=True)
        yield editor.modal(ctx, inv, "skill")
        yield editor.modal(ctx, inv, "chars2", keys= ("POW", "LUCK"))
        yield editor.modal(ctx, inv, "resources")
        for part in range(len(sheet_edit.BACKSTORY_FORMS)):
            yield editor.modal(ctx, inv, f"backstory{part}")
        for page in ("story", "gear"):
            yield editor.modal(ctx, inv, page)
        yield editor.modal(ctx, inv, "look")
        yield editor.modal(ctx, inv, "money")
        from engine.discord import sheets, sheet_viewer
        from engine.table import contracts
        viewer = contracts.Viewer(str(ALICE), inv.id, "both")
        for form in contracts.sheet_forms():
            yield sheets.SheetForm(self.reader, play.it(ALICE, TABLE), viewer, form, 0, "both",
                                   place=sheet_viewer.Place("story", form.key))
        yield picker.SearchForm(play.it(ALICE, TABLE), picker.Spot(), "both", None)   # both weapon lists' search

        entry = CampaignService(self.reader).entry(KEEPER, self.cid, self.ada_id)
        yield keeper_views.AdjustModal(keeper, self.cid, entry)
        yield keeper_views.ChangeModal(keeper, self.cid, self.ada_id, inv.name)
        yield keeper_views.ConditionModal(keeper, self.cid, self.ada_id, inv.name)
        panel = SimpleNamespace(ctx=keeper, ro=SimpleNamespace(campaign_id=self.cid, luck=False),
                                loss=None, creature=None, award=None)
        yield party_views.LossModal(panel)
        yield party_views.AwardModal(panel)
        panel.ro.luck = True
        yield party_views.AwardModal(panel)

        parent = SimpleNamespace(ctx=ctx, db_path=self.db, lang="both", roll_id=roll, uses=False, sheet=None, prompt=None,
                                 name=inv.name, contest=None, allowance=10, allow_declare=True, _damage=lambda: None)
        yield ammo_views.SizeModal(parent)
        from engine.discord import decisions, decision_types
        ask = SimpleNamespace(kind="damage.armour", key=1, subject=1, campaign=1, audience="keeper",
                              snapshot={"data": {"armour": 1}})
        yield decisions.form(self.db, ask, "armour", "both")
        yield damage_views.NpcDamageModal(parent, "both")
        yield damage_views.BonusModal(parent, "club", "both")
        yield soak_views.SoakModal(parent)
        yield contest.Response(parent, "both").form(1)
        yield psychic_costs.PsychicAmountModal(parent, "both")
        from engine.discord.action_groups import Line
        from cocbot.rolls.offers import form
        from cocbot.rolls.service import RollService
        from engine.storage.connection import get_conn
        with get_conn(self.db) as tx:
            yield Line(parent, 1, "test", form(RollService(tx)._get(roll)), "both", None, 2**64 - 1)
        yield sanity_loss_views.SanityLossModal(self.db, roll, inv.name, "both")
        shock = SimpleNamespace(roll_id=roll, event_id=1, loss=10)
        yield sanity_reduce_views.ResilientModal(parent, shock, "both", None)
        from engine.discord import decisions, decision_types
        choice = decision_types.Choice("condition", "Add", form=table_views.pick_form("phobia", 80, "both"))
        yield decisions._Form(self.db, SimpleNamespace(key=1), choice, None)

    def test_bilingual_payload_limits(self):
        roll = play.PulpDiscordTests.check(self, ALICE, "SAN", 0, 8, channel=TABLE)["view"].roll_id

        async def check():
            for form in self.forms(roll):
                with self.subTest(form=type(form).__name__):
                    self.assertLessEqual(len(form.title), 45)
                    for item in form.walk_children():
                        if isinstance(item, discord.ui.Label):
                            self.assertLessEqual(len(item.text), 45)
                            self.assertLessEqual(len(item.description or ""), 100)
                        if isinstance(item, discord.ui.TextInput):
                            self.assertLessEqual(len(item.to_component_dict().get("label") or ""), 45)
                            self.assertLessEqual(len(item.placeholder or ""), 100)
                        if isinstance(item, discord.ui.Select):
                            self.assertLessEqual(len(item.placeholder or ""), 150)
                        for option in getattr(item, "options", ()):
                            self.assertLessEqual(len(option.label), 100)
        self.arun(check())
        self.assertLessEqual(len(self.bot.tree.get_command("report").get_parameter("roll").description), 100)
