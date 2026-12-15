"""/pulp: Pulp Cthulhu table actions for the caller's active hero in this channel's context.

Presentation only. The hero is resolved by PulpService exactly as its actions resolve it (a
campaign participant uses the campaign's values and rule profile; anyone else their active
personal hero, and not from a campaign channel). Luck spends confirm privately and post the
outcome publicly; everything else is ephemeral except /pulp table. Rules: docs/PULP.md.
"""
from __future__ import annotations

from typing import List

import discord
from discord import app_commands
from discord.ext import commands

from apps.discord_bot.pulp_views import confirm_then_post, rng
from apps.discord_bot.views import Ctx, reply_error
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import CharacterError, InvalidState, InvestigatorService
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, localized_names, render
from cocbot.pulp import data
from cocbot.pulp import rules as R
from cocbot.pulp.service import PulpService, random_talents
from cocbot.rulesets import PULP
from cocbot.ui.pulp_text import (
    REFERENCE_TOPICS,
    confirm_text,
    heal_text,
    luck_cost_talents,
    needs_pulp_text,
    outcome_text,
    random_talents_text,
    recovery_text,
    reference_text,
    table_text,
    talent_change_text,
    talent_display,
    talents_text,
    wound_text,
)

TABLE_CHOICES = [
    app_commands.Choice(name="Bout of madness (real time) / 疯狂发作（即时）", value="bout_real_time"),
    app_commands.Choice(name="Bout of madness (summary) / 疯狂发作（总结）", value="bout_summary"),
    app_commands.Choice(name="Insane talent / 疯狂天赋", value="insane_talents"),
    app_commands.Choice(name="Failed casting / 施法失败", value="failed_casting"),
    app_commands.Choice(name="Random talents / 随机天赋", value="random_talents"),
]
HEAL_CHOICES = [
    app_commands.Choice(name="First Aid / 急救", value="first_aid"),
    app_commands.Choice(name="Medicine / 医学", value="medicine"),
    app_commands.Choice(name="Natural healing (one day) / 自然恢复（一天）", value="natural"),
]
KIND_CHOICES = [
    app_commands.Choice(name="Pulp talent (an award) / 低俗天赋（奖励）", value="pulp"),
    app_commands.Choice(name="Insane talent / 疯狂天赋", value="insane"),
]
_TOPIC_NAMES = {
    "luck": "Luck spends and limits / 幸运", "healing": "Healing / 治疗", "dying": "Wounds and dying / 伤势与濒死",
    "combat": "Combat tweaks / 战斗调整", "psychic": "Psychic powers / 超能力", "casting": "Casting / 施法",
    "dual_wielding": "Dual wielding / 双持武器", "mooks": "Mooks / 杂兵", "cash": "Cash and assets / 现金与资产",
    "sanity": "Insanity / 疯狂",
}
TOPIC_CHOICES = [app_commands.Choice(name=_TOPIC_NAMES[t], value=t) for t in REFERENCE_TOPICS]
# Talent sources by kind for talents added after creation (docs/PULP.md 2.19, 3.3).
_SOURCE = {"pulp": "award", "insane": "insanity"}


class PulpCog(commands.GroupCog, group_name="pulp",
              group_description="Pulp Cthulhu: Luck spends, healing, wounds, tables, talents"):
    def __init__(self, bot: commands.Bot, db_path: str) -> None:
        self.bot = bot
        self.db_path = db_path
        super().__init__()

    def ctx(self, interaction: discord.Interaction) -> Ctx:
        from cocbot.preferences import get_language
        with get_conn(self.db_path) as conn:
            lang = get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
        return Ctx(db_path=self.db_path, owner_id=interaction.user.id, guild_id=interaction.guild_id, lang=lang,
                   channel_id=getattr(interaction, "channel_id", None))

    @staticmethod
    def _hero(conn, interaction: discord.Interaction):
        """The hero PulpService acts on here (raises its own refusals)."""
        return PulpService(conn)._resolve(interaction.user.id, interaction.guild_id,
                                          getattr(interaction, "channel_id", None))

    @staticmethod
    async def _send(interaction: discord.Interaction, text: str, public: bool = False) -> None:
        await interaction.response.send_message(text[:2000], ephemeral=not public)

    # --- Luck spends (2.2-2.6, talents 1.8) -------------------------------------------------------
    async def _spend(self, interaction: discord.Interaction, kind: str, **opts) -> None:
        ctx = self.ctx(interaction)
        guild, channel = interaction.guild_id, getattr(interaction, "channel_id", None)
        try:
            with get_conn(self.db_path) as conn:
                hero = self._hero(conn, interaction)
                camp = hero.ctx.campaign.name if hero.ctx is not None else None
                if hero.rules.ruleset != PULP:
                    await self._send(interaction, needs_pulp_text(hero.inv, camp, ctx.lang))
                    return
                prompt = confirm_text(kind, hero.inv, hero.rules, camp, ctx.lang, **opts)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return

        def run(svc: PulpService, it: discord.Interaction):
            where = dict(guild_id=guild, channel_id=channel, request_id=it.id)
            uid = it.user.id
            if kind == "scratch":
                return svc.scratch(uid, rng(), **where)
            if kind == "avoid_death":
                return svc.avoid_death(uid, rng(), **where)
            if kind == "ignore_fumble":
                return svc.ignore_fumble(uid, **where)
            if kind == "halve_sanity":
                return svc.halve_sanity(uid, opts["loss"], opts.get("resilient", 0), **where)
            if kind == "stay_conscious":
                return svc.stay_conscious(uid, opts["round_number"], **where)
            return svc.talent_spend(uid, opts["talent_key"], **where)

        await confirm_then_post(interaction, ctx, prompt, run, lambda res: outcome_text(res, ctx.lang, camp))

    @app_commands.command(name="scratch", description="It's Only a Scratch: 20 Luck for 1D6 hit points now")
    async def scratch(self, interaction: discord.Interaction) -> None:
        await self._spend(interaction, "scratch")

    @app_commands.command(name="cheat_death", description="Avoiding Certain Death: spend ALL Luck (30+) for 1D6+1 HP")
    async def cheat_death(self, interaction: discord.Interaction) -> None:
        await self._spend(interaction, "avoid_death")

    @app_commands.command(name="shrug_fumble", description="Spend Luck so a fumble or malfunction causes no extra trouble")
    async def shrug_fumble(self, interaction: discord.Interaction) -> None:
        await self._spend(interaction, "ignore_fumble")

    @app_commands.command(name="sanity", description="After a failed Sanity roll: halve the loss for twice its Luck")
    @app_commands.describe(loss="The Sanity loss you rolled", resilient="Resilient talent: extra Luck, 1 per point")
    async def sanity(self, interaction: discord.Interaction, loss: app_commands.Range[int, 1, 100],
                     resilient: app_commands.Range[int, 0, 100] = 0) -> None:
        await self._spend(interaction, "halve_sanity", loss=loss, resilient=resilient)

    @app_commands.command(name="conscious", description="Stay conscious this round: 1 Luck, doubling every round")
    @app_commands.rename(round_number="round")
    @app_commands.describe(round_number="Which round you stay awake for (1 for the first)")
    async def conscious(self, interaction: discord.Interaction,
                        round_number: app_commands.Range[int, 1, 10]) -> None:
        await self._spend(interaction, "stay_conscious", round_number=round_number)

    @app_commands.command(name="talent_luck", description="Use a talent that costs Luck (e.g. Tough Guy)")
    @app_commands.describe(talent="One of your talents with a Luck cost")
    async def talent_luck(self, interaction: discord.Interaction, talent: str) -> None:
        await self._spend(interaction, "talent_spend", talent_key=talent.strip().lower())

    @talent_luck.autocomplete("talent")
    async def _talent_luck_choices(self, interaction: discord.Interaction, current: str):
        inv = self._hero_or_none(interaction)
        cur = current.lower().strip()
        return [app_commands.Choice(name=f"{talent_display(k)} ({cost} Luck)"[:100], value=k)
                for k, cost in (luck_cost_talents(inv) if inv else [])
                if not cur or cur in talent_display(k).lower()][:25]

    def _hero_or_none(self, interaction: discord.Interaction):
        try:
            with get_conn(self.db_path) as conn:
                return self._hero(conn, interaction).inv
        except CharacterError:
            return None

    # --- Luck recovery (2.9) -------------------------------------------------------------------------
    @app_commands.command(name="recover", description="Roll Luck recovery for your hero (outside campaigns)")
    async def recover(self, interaction: discord.Interaction) -> None:
        ctx = self.ctx(interaction)
        try:
            with get_conn(self.db_path) as conn:
                if CampaignService(conn).campaign_for_channel(ctx.channel_id) is not None:
                    await self._send(interaction, render("pp_recover_campaign", ctx.lang))
                    return
                hero = self._hero(conn, interaction)
                if hero.rules.ruleset != PULP:
                    await self._send(interaction, needs_pulp_text(hero.inv, None, ctx.lang))
                    return
                res = PulpService(conn).recover_luck(interaction.user.id, rng(), guild_id=interaction.guild_id,
                                                     channel_id=ctx.channel_id, request_id=interaction.id)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        await self._send(interaction, recovery_text(res, ctx.lang))

    # --- wounds (2.16) and healing (2.15) ------------------------------------------------------------
    @app_commands.command(name="wound", description="What would this much damage in one hit mean for your hero?")
    @app_commands.describe(damage="Damage from one hit")
    async def wound(self, interaction: discord.Interaction, damage: app_commands.Range[int, 0, 999]) -> None:
        ctx = self.ctx(interaction)
        try:
            with get_conn(self.db_path) as conn:
                hero = self._hero(conn, interaction)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        camp = hero.ctx.campaign.name if hero.ctx is not None else None
        if hero.rules.ruleset != PULP:
            await self._send(interaction, needs_pulp_text(hero.inv, camp, ctx.lang))
            return
        hp, hp_max = hero.inv.hp, hero.inv.derived().hp_max
        if hp is None or hp_max is None:
            await reply_error(interaction, InvalidState(Msg("pulp_hp_unknown")), ctx)
            return
        w = R.wound_outcome(hp_max, hp, damage)
        await self._send(interaction, wound_text(hero.inv.name, w, camp, ctx.lang))

    @app_commands.command(name="heal", description="Roll First Aid, Medicine or a day of natural healing")
    @app_commands.describe(kind="How the hero is healed",
                           extreme="First Aid / Medicine: the roll was an Extreme success (heals the full 4)",
                           medicine="Natural healing: a Medicine roll for the hero succeeded today (+1)")
    @app_commands.choices(kind=HEAL_CHOICES)
    async def heal(self, interaction: discord.Interaction, kind: app_commands.Choice[str], extreme: bool = False,
                   medicine: bool = False) -> None:
        ctx = self.ctx(interaction)
        try:
            with get_conn(self.db_path) as conn:
                hero = self._hero(conn, interaction)
                camp = hero.ctx.campaign.name if hero.ctx is not None else None
                if hero.rules.ruleset != PULP:
                    await self._send(interaction, needs_pulp_text(hero.inv, camp, ctx.lang))
                    return
                inv = hero.inv
                hp, hp_max = inv.hp, inv.derived().hp_max
                if hp is None or hp_max is None:
                    raise InvalidState(Msg("pulp_hp_unknown"))
                quick = "quick_healer" in inv.talents
                h = R.healing(kind.value, rng(), extreme=extreme, quick_healer=quick, medicine_success=medicine)
                new_hp = min(hp_max, hp + h.amount)        # hit points never above the maximum
                if hero.ctx is None and new_hp != hp:
                    InvestigatorService(conn).set_resources(interaction.user.id, inv.id, hp=new_hp)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        await self._send(interaction, heal_text(inv.name, h, hp, hp_max, new_hp, hero.ctx is None, ctx.lang,
                                                quick_healer=quick, medicine_success=medicine))

    # --- roll tables (3.1-3.3, 4.3, 1.8) -------------------------------------------------------------
    @app_commands.command(name="table", description="Roll on a Pulp table and post the result")
    @app_commands.describe(table="Which table")
    @app_commands.choices(table=TABLE_CHOICES)
    async def table(self, interaction: discord.Interaction, table: app_commands.Choice[str]) -> None:
        ctx = self.ctx(interaction)
        if table.value == "random_talents":
            text = random_talents_text(random_talents(R.DEFAULT_TALENTS, rng()), ctx.lang)
        else:
            text = table_text(R.roll_table(table.value, rng()), ctx.lang)
        await self._send(interaction, text, public=True)

    # --- talents (1.8, 2.19, 3.3) ------------------------------------------------------------------------
    async def _pulp_hero(self, interaction: discord.Interaction, ctx: Ctx):
        """The hero for talent commands, or None after replying (refusal or a standard 7e hero)."""
        try:
            with get_conn(self.db_path) as conn:
                inv = self._hero(conn, interaction).inv
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return None
        if not inv.is_pulp:
            await self._send(interaction, needs_pulp_text(inv, None, ctx.lang))
            return None
        return inv

    @app_commands.command(name="talents", description="List your hero's talents")
    async def talents(self, interaction: discord.Interaction) -> None:
        ctx = self.ctx(interaction)
        inv = await self._pulp_hero(interaction, ctx)
        if inv is not None:
            await self._send(interaction, talents_text(inv, ctx.lang))

    @app_commands.command(name="talent_add", description="Add an awarded pulp talent or an insane talent")
    @app_commands.describe(talent="The talent", kind="Pulp talent (an award) or insane talent")
    @app_commands.choices(kind=KIND_CHOICES)
    async def talent_add(self, interaction: discord.Interaction, talent: str,
                         kind: app_commands.Choice[str]) -> None:
        ctx = self.ctx(interaction)
        inv = await self._pulp_hero(interaction, ctx)
        if inv is None:
            return
        try:
            with get_conn(self.db_path) as conn:
                change = PulpService(conn).add_talent(interaction.user.id, inv.id, talent, kind.value,
                                                      _SOURCE[kind.value])
                names = localized_names(conn)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        await self._send(interaction, talent_change_text(change, ctx.lang, names))

    @talent_add.autocomplete("talent")
    async def _talent_add_choices(self, interaction: discord.Interaction, current: str):
        ns_kind = getattr(getattr(interaction, "namespace", None), "kind", None)
        kind = getattr(ns_kind, "value", ns_kind) or "pulp"
        catalogue = R.insane_talents() if kind == "insane" else data.talents()
        inv = self._hero_or_none(interaction)
        held = set(inv.talents) if inv else set()
        cur = current.lower().strip()
        return [app_commands.Choice(name=entry.name[:100], value=key) for key, entry in catalogue.items()
                if key not in held and (not cur or cur in entry.name.lower())][:25]

    @app_commands.command(name="talent_remove", description="Remove a talent from your hero")
    @app_commands.describe(talent="One of your hero's talents")
    async def talent_remove(self, interaction: discord.Interaction, talent: str) -> None:
        ctx = self.ctx(interaction)
        inv = await self._pulp_hero(interaction, ctx)
        if inv is None:
            return
        try:
            with get_conn(self.db_path) as conn:
                change = PulpService(conn).remove_talent(interaction.user.id, inv.id, talent)
                names = localized_names(conn)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        await self._send(interaction, talent_change_text(change, ctx.lang, names))

    @talent_remove.autocomplete("talent")
    async def _talent_remove_choices(self, interaction: discord.Interaction, current: str):
        inv = self._hero_or_none(interaction)
        cur = current.lower().strip()
        return [app_commands.Choice(name=talent_display(k)[:100], value=k) for k in (inv.talents if inv else ())
                if not cur or cur in talent_display(k).lower()][:25]

    # --- reference ("ref" items in docs/PULP.md) -------------------------------------------------------
    @app_commands.command(name="reference", description="Short reminders of Pulp rules the bot does not automate")
    @app_commands.describe(topic="Which rules")
    @app_commands.choices(topic=TOPIC_CHOICES)
    async def reference(self, interaction: discord.Interaction, topic: app_commands.Choice[str]) -> None:
        ctx = self.ctx(interaction)
        await self._send(interaction, reference_text(topic.value, ctx.lang))


__all__: List[str] = ["PulpCog", "TABLE_CHOICES", "TOPIC_CHOICES"]
