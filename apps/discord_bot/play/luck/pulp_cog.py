"""/pulp: Pulp Cthulhu table actions for the caller's active hero in this channel's context.

Presentation only. The hero is resolved by PulpService exactly as its actions resolve it (a
campaign participant uses the campaign's values and rule profile; anyone else their active
personal hero, and not from a campaign channel). Luck spends confirm privately and post the
outcome publicly; everything else is ephemeral except /pulp table, and, for a campaign participant,
/pulp heal, an applied /pulp wound and talent changes (the Keeper sees them; those three write). Rules: docs/PULP.md.
"""
from __future__ import annotations

from typing import List, Optional

from engine.discord.post_views import join_views
from cocbot import event_kinds as ek
from apps.discord_bot.play.wounds.adjust_post import post_result
from engine.discord import announcer, sheet_receipts, replies
from engine.discord.channels import at_channel
import discord
from discord import app_commands
from apps.discord_bot.posts.option_labels import value_for
from apps.discord_bot.play.draft_pick import pulp_command
from discord.ext import commands

from apps.discord_bot.play.luck.pulp_views import rng, start_spend
from apps.discord_bot.play.sanity.insane_talent_draw import draw_insane_talent
from apps.discord_bot.posts.panels import Ctx, ctx_for
from cocbot.campaigns.service import CampaignService
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.text.i18n import label, localize, localized_names, render
from cocbot.pulp import data
from cocbot.pulp import rules as R, table_effects as TE
from cocbot.pulp.service import PulpService
from cocbot.pulp.talents import random_talents
from cocbot.rulesets import PULP
from cocbot.ui.pulp_text import REFERENCE_TOPICS, reference_text
from cocbot.ui.wound_text import heal_text, wound_text
from cocbot.ui.talent_text import keeper_applies, luck_cost_talents, talent_display, talents_messages
from cocbot.ui.luck_text import needs_pulp_text, recent_recovery_text, recovery_text
from cocbot.ui.table_text import random_talents_messages, table_text
from engine.text.post_text import split_message
from engine.storage.one_tx import one_tx
from cocbot.pulp.understanding import use
from cocbot.campaigns.hits import plan
from cocbot.campaigns.creation import talents_in_force
from cocbot.campaigns.sanity_bouts import is_bout_table, log_bout
from cocbot.campaigns.standing import require
from cocbot import weapon_list as WL
from cocbot.campaigns.modern import weapons_on
from apps.discord_bot.play.sanity.table_targets import resolve_target, no_pulp_talents, target_choices
from engine.table import audience

TABLE_CHOICES = [
    app_commands.Choice(name="Bout of madness (real time)", value="bout_real_time"),
    app_commands.Choice(name="Bout of madness (summary)", value="bout_summary"),
    app_commands.Choice(name="Insane talent", value="insane_talents"),
    app_commands.Choice(name="Failed casting", value="failed_casting"),
    app_commands.Choice(name="Random talents", value="random_talents"),
    app_commands.Choice(name="Bout of madness, standard 7e (real time)", value="bout_real_time_7e"),
    app_commands.Choice(name="Bout of madness, standard 7e (summary)", value="bout_summary_7e"),
    app_commands.Choice(name="Phobia (1D100)", value="phobias"),
    app_commands.Choice(name="Mania (1D100)", value="manias"),
]
HEAL_CHOICES = [
    app_commands.Choice(name="First Aid", value="first_aid"),
    app_commands.Choice(name="Medicine", value="medicine"),
    app_commands.Choice(name="Natural healing (one day)", value="natural"),
]
KIND_CHOICES = [
    app_commands.Choice(name="Pulp talent (an award)", value="pulp"),
    app_commands.Choice(name="Insane talent", value="insane"),
]
_TOPIC_NAMES = {
    "luck": "Luck spends and limits", "healing": "Healing", "dying": "Wounds and dying",
    "combat": "Combat tweaks", "psychic": "Psychic powers", "casting": "Casting",
    "dual_wielding": "Dual wielding", "mooks": "Mooks", "cash": "Cash and assets",
    "sanity": "Insanity", "firearms": "Firearms circumstances (both rulesets)",
}
TOPIC_CHOICES = [app_commands.Choice(name=_TOPIC_NAMES[t], value=t) for t in REFERENCE_TOPICS]
# random talents come from no table entry; their buttons need only the talents
_NO_ENTRY = data.TableEntry(0, 0, "", "")
# Talent sources by kind for talents added after creation (docs/PULP.md 2.19, 3.3).
_SOURCE = {"pulp": "award", "insane": "insanity"}


async def send_result(interaction: discord.Interaction, text: str, public: bool = False, parts=None, view=None,
                     allowed_mentions=None) -> None:
    """The whole text, in as many messages as it needs: the first answers the command, the rest follow, with the
    same visibility. ``parts``: the messages already split. ``view``: buttons on the last message,
    which the view holds (to remove them when it times out). ``allowed_mentions``: on every message, when given."""
    mentions = {"allowed_mentions": allowed_mentions} if allowed_mentions is not None else {}
    if not public:
        await replies.private(interaction, text, view, parts=parts, track=True, **mentions)
        return
    changes = sheet_receipts.Receipt(interaction)
    if changes.text:
        await announcer.post(interaction, text, view, receipt=changes)
        return
    from apps.discord_bot.posts.questions import fresh_recipients
    await replies.send_parts(None, None, text, view, notify=fresh_recipients(view), ping_it=interaction,
                             ephemeral=False, parts=parts, **mentions)


async def apply_wound(db_path: str, interaction: discord.Interaction, ctx: Ctx, hero, damage: int,
                      note: Optional[str] = None, *, reserve=None, off=0, question=None) -> bool:
    from apps.discord_bot.play.wounds.hit_resistance import personal_post, write_wound
    try:
        with get_conn(db_path) as conn, (question.answering(interaction, (damage, off))
                                         if question else one_tx(conn)) as tx:
            res = write_wound(tx, hero, damage, interaction.guild_id, ctx.channel_id, reserve=reserve, off=off)
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return False
    if res is None:
        camp = hero.ctx.campaign.name if hero.ctx else None
        hp, top = PulpService.hit_points(hero.inv)
        text = wound_text(hero.inv.name, R.wound_outcome(top, hp, 0), camp, ctx.lang, hero.inv.talents)
        if hero.ctx is None:
            await replies.private(interaction, f"{note}\n{text}")
        else:
            await interaction.response.send_message(f"{note}\n{text}"[:2000], ephemeral=False)
    elif hero.ctx:
        await post_result(db_path, interaction, res, ctx.lang, said=note, first_hit=reserve is None)
    else:
        await personal_post(db_path, interaction, hero.inv.id, hero.inv.name, res, ctx.lang, note,
                            "receipt" if reserve else "wound")
    return True


class UnderstandingView(announcer.View):
    def __init__(self, ctx, hero, request):
        super().__init__(timeout=900)
        self.name = hero.inv.name
        self.ctx, self.iid, self.rev = ctx, hero.inv.id, hero.inv.rev
        self.cid = hero.ctx.campaign.id if hero.ctx else None
        self.request = request
        self.used.label = label("fx18w_use", ctx.lang, 80)

    @discord.ui.button(style=discord.ButtonStyle.primary)
    async def used(self, interaction, button):
        ctx = self.ctx
        try:
            with get_conn(ctx.db_path) as db, one_tx(db) as tx:
                use(tx, interaction.user.id, ctx.owner_id, self.iid, self.rev, self.cid, self.request)
        except CharacterError as exc:
            await replies.reply_error(interaction, exc, ctx.db_path)
            return
        self.stop()
        await interaction.response.edit_message(
            content=f"**{self.name}** · {render(ek.UNDERSTANDING_USED, ctx.lang)}", view=None)


class PulpCog(commands.GroupCog, group_name="pulp",
              group_description="Pulp Cthulhu: Luck spends, healing, wounds, tables, talents"):
    def __init__(self, bot: commands.Bot, db_path: str) -> None:
        self.bot = bot
        self.db_path = db_path
        super().__init__()

    def ctx(self, interaction: discord.Interaction) -> Ctx:
        lang = replies.language(self.db_path, interaction)
        return ctx_for(self.db_path, interaction, lang)

    @staticmethod
    def _hero(conn, interaction: discord.Interaction):
        """The hero PulpService acts on here (raises its own refusals)."""
        return PulpService(conn).acting_hero(interaction.user.id, interaction.guild_id,
                                             getattr(interaction, "channel_id", None))

    def _table_scope(self, interaction: discord.Interaction):
        """The participant context for a table roll here: set when the caller plays in this channel's active
        campaign (a table roll is always public, so the campaign's rules are not read)."""
        channel = getattr(interaction, "channel_id", None)
        with get_conn(self.db_path) as conn:
            svc = CampaignService(conn)
            camp = svc.campaign_for_channel(channel)
            if camp is None or camp.status != "active":
                return None
            return svc.context(interaction.user.id, channel)

    async def _refuse(self, interaction: discord.Interaction, e: CharacterError, ctx: Ctx,
                      read_only: str = "", key: str = "pp_readonly_campaign_channel") -> None:
        """A refusal. For a read-only command (``read_only`` names it) used by a Keeper or non-member in a
        campaign channel, wording that fits a command that changes nothing."""
        payload = e.args[0] if e.args else None
        if read_only and getattr(payload, "code", None) == "pulp_campaign_channel":
            await send_result(interaction, render(key, ctx.lang, command=read_only))
            return
        await replies.reply_error(interaction, e, ctx.db_path)

    # --- Luck spends (2.2-2.6, talents 1.8) -------------------------------------------------------
    async def _spend(self, interaction: discord.Interaction, kind: str, **opts) -> None:
        await start_spend(interaction, self.ctx(interaction), kind, **opts)

    @announcer.command(name="scratch", description="It's Only a Scratch: 20 Luck for 1D6 hit points now")
    @pulp_command
    async def scratch(self, interaction: discord.Interaction) -> None:
        await self._spend(interaction, "scratch")

    @announcer.command(name="cheat_death", description="Avoiding Certain Death: spend ALL Luck (30+) for 1D6+1 HP")
    @pulp_command
    async def cheat_death(self, interaction: discord.Interaction) -> None:
        await self._spend(interaction, "avoid_death")

    @announcer.command(name="shrug_fumble", description=render("shrug_description", "en"))
    @pulp_command
    async def shrug_fumble(self, interaction: discord.Interaction) -> None:
        await self._spend(interaction, "ignore_fumble")

    @announcer.command(name="sanity", description="After a failed Sanity roll: halve the loss with Luck and/or use Resilient")
    @app_commands.describe(loss="The Sanity loss you rolled", resilient="Resilient talent: extra Luck, 1 per point",
                           halve="Halve the loss first (default yes). No = use the Resilient talent alone")
    @pulp_command
    async def sanity(self, interaction: discord.Interaction, loss: app_commands.Range[int, 1, 100],
                     resilient: app_commands.Range[int, 0, 100] = 0, halve: bool = True) -> None:
        await self._spend(interaction, "halve_sanity", loss=loss, resilient=resilient, halve=halve)

    @announcer.command(name="conscious", description="Stay conscious this round: 1 Luck, doubling every round")
    @app_commands.rename(round_number="round")
    @app_commands.describe(round_number="Which round you stay awake for (1 for the first)")
    @pulp_command
    async def conscious(self, interaction: discord.Interaction,
                        round_number: app_commands.Range[int, 1, 10]) -> None:
        await self._spend(interaction, "stay_conscious", round_number=round_number)

    @announcer.command(name="talent_luck", description="Use a talent that costs Luck (e.g. Tough Guy)")
    @app_commands.describe(talent="One of your talents with a Luck cost")
    @pulp_command
    async def talent_luck(self, interaction: discord.Interaction, talent: str) -> None:
        if talent.strip().casefold().endswith(" luck)"):
            talent = value_for(talent, self._luck_choices(interaction, ""))
        await self._spend(interaction, "talent_spend", talent_key=talent.strip().lower())

    @talent_luck.autocomplete("talent")
    @at_channel(1)
    async def _talent_luck_choices(self, interaction: discord.Interaction, current: str):
        return self._luck_choices(interaction, current)[:25]

    def _luck_choices(self, interaction, current):
        inv = self._hero_or_none(interaction)
        cur = current.lower().strip()
        return [app_commands.Choice(name=f"{talent_display(k)} ({cost} Luck)"[:100], value=k)
                for k, cost in (luck_cost_talents(inv) if inv else [])
                if not cur or cur in k.casefold() or cur in talent_display(k).casefold()]

    def _hero_or_none(self, interaction: discord.Interaction):
        try:
            with get_conn(self.db_path) as conn:
                return self._hero(conn, interaction).inv
        except CharacterError:
            return None

    # --- Luck recovery (2.9) -------------------------------------------------------------------------
    @announcer.command(name="recover", description="Roll Luck recovery for your investigator (outside campaigns)")
    @pulp_command
    async def recover(self, interaction: discord.Interaction) -> None:
        """Pulp heroes roll the Pulp recovery, standard 7e investigators the 7e one. A recovery of the same
        investigator in the last twelve hours is named first, and only "Run it again" rolls."""
        ctx = self.ctx(interaction)
        try:
            with get_conn(self.db_path) as conn:
                camp = CampaignService(conn).campaign_for_channel(ctx.channel_id)
                if camp is not None:
                    standard = CampaignService(conn).channel_rules(camp.id)[1].ruleset != PULP
                    await send_result(interaction, render("lk_recover_campaign_7e" if standard else "pp_recover_campaign",
                                                         ctx.lang))
                    return
                hero = self._hero(conn, interaction)
                last = PulpService(conn).last_recovery(investigator_id=hero.inv.id)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return

        def roll(named=None):
            with get_conn(self.db_path) as conn:
                return PulpService(conn).recover_luck(interaction.user.id, rng(), guild_id=interaction.guild_id,
                                                      channel_id=ctx.channel_id, request_id=interaction.id,
                                                      investigator=named)
        if last is None:
            try:
                res = roll()
            except CharacterError as e:
                await replies.reply_error(interaction, e, ctx.db_path)
                return
            await send_result(interaction, recovery_text(res, ctx.lang))
            return
        await confirm_recovery(interaction, ctx, hero.inv, last, interaction.id)

    # --- wounds (2.16) and healing (2.15) ------------------------------------------------------------
    @announcer.command(name="wound", description="Take damage from one hit: lowers your hero's HP and says what it means")
    @app_commands.describe(damage="Damage from one hit",
                           apply="Lower the HP (default yes). No = only say what the hit would mean")
    @pulp_command
    async def wound(self, interaction: discord.Interaction, damage: app_commands.Range[int, 0, 999],
                    apply: bool = True) -> None:
        ctx = self.ctx(interaction)
        try:
            with get_conn(self.db_path) as conn:
                hero = self._hero(conn, interaction)
        except CharacterError as e:
            await self._refuse(interaction, e, ctx, read_only="/pulp wound", key="pp_readonly_wound")
            return
        camp = hero.ctx.campaign.name if hero.ctx is not None else None
        if hero.rules.ruleset != PULP:
            await send_result(interaction, needs_pulp_text(hero.inv, camp, ctx.lang))
            return
        try:
            # the service's one reader of Pulp hit points refuses unknown values and a maximum of 0
            hp, hp_max = PulpService.hit_points(hero.inv)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        try:
            with get_conn(self.db_path) as conn:
                ask = apply and damage and plan(conn, hero.ctx.campaign.id if hero.ctx else None, hero.inv,
                                                "wound", damage).question
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        if not apply or damage == 0 or ask:
            w = R.wound_outcome(hp_max, hp, damage)
            from apps.discord_bot.play.wounds.hit_resistance import con_view, wound_choice
            text = wound_text(hero.inv.name, w, camp, ctx.lang, hero.inv.talents)
            if apply and damage:
                view = wound_choice(self.db_path, ctx.lang, hero, damage, interaction)
                await send_result(interaction, text + "\n" + view.prompt(damage), public=bool(hero.ctx), view=view)
            else:
                await send_result(interaction, text, view=con_view(
                    self.db_path, hero, damage, ctx.lang, interaction.id,
                    guild=interaction.guild_id, channel=interaction.channel_id))
            return
        await apply_wound(self.db_path, interaction, ctx, hero, damage)

    @announcer.command(name="heal", description="Roll First Aid, Medicine or a day of natural healing")
    @app_commands.describe(kind="How the hero is healed",
                           extreme="First Aid / Medicine: the roll was an Extreme success (heals the full 4)",
                           medicine="Natural healing: a Medicine roll for the hero succeeded today (+1)")
    @app_commands.choices(kind=HEAL_CHOICES)
    @pulp_command
    async def heal(self, interaction: discord.Interaction, kind: app_commands.Choice[str], extreme: bool = False,
                   medicine: bool = False) -> None:
        ctx = self.ctx(interaction)
        try:
            with get_conn(self.db_path) as conn:
                hero = self._hero(conn, interaction)
                if hero.rules.ruleset != PULP:
                    camp = hero.ctx.campaign.name if hero.ctx is not None else None
                    await send_result(interaction, needs_pulp_text(hero.inv, camp, ctx.lang))
                    return
                res = PulpService(conn).heal(interaction.user.id, kind.value, rng(), extreme=extreme,
                                             medicine_success=medicine, guild_id=interaction.guild_id,
                                             channel_id=ctx.channel_id, request_id=interaction.id)
                from cocbot.pulp.spend_warnings import heal_notes
                # Warn about a missing roll or a second day of healing.
                notes = [localize(n, ctx.lang) for n in heal_notes(conn, res, interaction.user.id)]
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        # a participant's healing is posted in the campaign's channel, where the Keeper sees it (applied)
        await send_result(interaction, "\n".join([heal_text(res, ctx.lang)] + notes), public=hero.ctx is not None)

    # --- roll tables (3.1-3.3, 4.3, 1.8) -------------------------------------------------------------
    @announcer.command(name="table", description="Roll on a Pulp table and post the result")
    @app_commands.describe(table="Which table",
                           investigator="Who it is about (a Keeper: a participant here; anyone else: their own)")
    @app_commands.choices(table=TABLE_CHOICES)
    @pulp_command
    async def table(self, interaction: discord.Interaction, table: app_commands.Choice[str],
                    investigator: Optional[str] = None) -> None:
        from apps.discord_bot.play.sanity.table_views import post_draw, table_view
        ctx = self.ctx(interaction)
        with get_conn(self.db_path) as conn:
            sheet_receipts.guard_link(conn, interaction.channel_id)
        try:                                        # who the result is about
            target = resolve_target(self.db_path, interaction, investigator)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        inv = None                                  # a Keeper's roll about nobody named had no inv here
        if table.value == "random_talents":
            # The acting Pulp hero's own number of creation talents, skipping talents it holds; 2 without one.
            # Fewer come back when fewer remain. The named one.
            inv = target.inv if target is not None else self._hero_or_none(interaction)
            n, held = R.DEFAULT_TALENTS, ()
            if inv is not None and inv.is_pulp:      # the number in force (its campaign's, else its own)
                with get_conn(self.db_path) as conn:
                    n, held = talents_in_force(conn, inv), inv.talents
        camp_ctx = self._table_scope(interaction)
        # who changes a resource a part names (the Keeper for a participant named here)
        in_campaign = keeper_applies(context=camp_ctx) or (target is not None and target.campaign_id is not None)
        about = target.name if target is not None else None
        parts = None
        if table.value == "insane_talents" and target and target.campaign_id and target.inv.is_pulp:
            try:
                draw = draw_insane_talent(self.db_path, ctx.lang, target, interaction.user.id, ctx.channel_id, rng())
            except CharacterError as e:
                await replies.reply_error(interaction, e, ctx.db_path)
                return
            if draw:
                text, view = draw
                await post_draw(interaction, self.db_path, ctx.lang, target, text, view, signed=True)
                return
        original = None
        if table.value == "random_talents":
            rolled = random_talents(n, rng(), exclude=held)
            parts = random_talents_messages(rolled, ctx.lang, wanted=n, campaign=in_campaign, about=about)
            text = "\n".join(parts)
            view = table_view(self.db_path, ctx.lang, target, None if not rolled else _NO_ENTRY,
                              talents=[(r.key, "pulp") for r in rolled])
        else:
            tr = R.roll_table(table.value, rng())
            extras = TE.roll_extras(tr, rng())
            standard = (no_pulp_talents(self.db_path, target) if target is not None
                        else inv is not None and not inv.is_pulp)
            text = table_text(tr, ctx.lang, campaign=in_campaign, rolled=extras, about=about, standard=standard)
            talents = ([(R.insane_talent_key(tr.entry.name), "insane")] if table.value == "insane_talents" else [])
            view = table_view(self.db_path, ctx.lang, target, tr.entry, extras, talents)
            from apps.discord_bot.play.sanity.pulp_amnesia import post as amnesia_post
            if is_bout_table(table.value) and target is not None and target.campaign_id is not None:
                try:
                    with get_conn(self.db_path) as db, one_tx(db) as tx:
                        require(tx, target.campaign_id, target.inv.id)
                        log_bout(CampaignService(tx), interaction.user.id, target.campaign_id, target.inv.id,
                                 table.value, tr.entry.name)
                        # Amnesia can suspend the investigator's talents.
                        am_lines, am_view = amnesia_post(self.db_path, interaction.user.id, target, table.value,
                                                        tr.entry, extras, ctx.lang, tx=tx)
                except CharacterError as e:
                    await replies.reply_error(interaction, e, ctx.db_path)
                    return
                original = text
                text = "\n".join([text] + am_lines)
                if am_view is not None:
                    view = join_views(view, am_view)
        await post_draw(interaction, self.db_path, ctx.lang, target, text, view,
                        parts=parts, original=original, signed=True)

    @table.autocomplete("investigator")
    @at_channel(1)
    async def _table_investigator_choices(self, interaction: discord.Interaction, current: str):
        return [app_commands.Choice(name=n, value=v) for n, v in target_choices(self.db_path, interaction, current)]

    # --- talents (1.8, 2.19, 3.3) ------------------------------------------------------------------------
    async def _pulp_hero(self, interaction: discord.Interaction, ctx: Ctx, read_only: str = ""):
        """The acting hero (PulpService.acting_hero) for talent commands, or None after replying (refusal
        or a standard 7e hero)."""
        try:
            with get_conn(self.db_path) as conn:
                hero = self._hero(conn, interaction)
        except CharacterError as e:
            await self._refuse(interaction, e, ctx, read_only)
            return None
        if not hero.inv.is_pulp:
            await send_result(interaction, needs_pulp_text(hero.inv, None, ctx.lang))
            return None
        return hero

    async def _talent_changed(self, interaction: discord.Interaction, hero, change, ctx: Ctx, names) -> None:
        if hero.ctx is None:
            await replies.private(interaction, render("kp_applied", ctx.lang))
        else:
            await announcer.post(interaction)


    @announcer.command(name="talents", description="List your hero's talents")
    @pulp_command
    async def talents(self, interaction: discord.Interaction) -> None:
        ctx = self.ctx(interaction)
        hero = await self._pulp_hero(interaction, ctx, read_only="/pulp talents")
        if hero is not None:    # split only between talents
            from apps.discord_bot.creation.pulp_talent_choice import choose_view
            view = choose_view(self.db_path, ctx.lang, interaction.user.id, hero.inv.id, hero.inv.talents,
                               public=hero.ctx is not None)          # make or change a talent's choice
            await send_result(interaction, "", parts=talents_messages(hero.inv, ctx.lang,
                                                                     campaign=keeper_applies(context=hero.ctx)),
                             view=view)
            if "insane_understanding" in hero.inv.talents and hero.rules.ruleset == PULP:
                await interaction.followup.send(render("fx18w_question", ctx.lang, name=hero.inv.name),
                                                ephemeral=hero.ctx is None,
                                                view=UnderstandingView(ctx, hero, interaction.id))

    @announcer.command(name="talent_add", description="Add an awarded pulp talent or an insane talent")
    @app_commands.describe(talent="The talent", kind="Pulp talent (an award) or insane talent")
    @app_commands.choices(kind=KIND_CHOICES)
    @pulp_command
    async def talent_add(self, interaction: discord.Interaction, talent: str,
                         kind: app_commands.Choice[str]) -> None:
        ctx = self.ctx(interaction)
        hero = await self._pulp_hero(interaction, ctx)
        if hero is None:
            return
        try:
            with get_conn(self.db_path) as conn:
                talent = value_for(talent, self._add_choices(kind.value, hero.inv, talent))
                change = PulpService(conn).add_talent(interaction.user.id, hero.inv.id, talent, kind.value,
                                                      _SOURCE[kind.value],
                                                      channel_id=getattr(interaction, "channel_id", None))
                names = localized_names(conn)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        await self._talent_changed(interaction, hero, change, ctx, names)
        from apps.discord_bot.creation.pulp_talent_choice import ask_choice
        await ask_choice(interaction, self.db_path, ctx.lang, hero.inv.id, change.talent_key, public=hero.ctx is not None)

    @talent_add.autocomplete("talent")
    @at_channel(1)
    async def _talent_add_choices(self, interaction: discord.Interaction, current: str):
        ns_kind = getattr(getattr(interaction, "namespace", None), "kind", None)
        kind = getattr(ns_kind, "value", ns_kind) or "pulp"
        return self._add_choices(kind, self._hero_or_none(interaction), current)

    def _add_choices(self, kind, inv, current):
        catalogue = R.insane_talents() if kind == "insane" else data.talents()
        held = set(inv.talents) if inv else set()
        cur = current.lower().strip()
        return [app_commands.Choice(name=entry.name[:100], value=key) for key, entry in catalogue.items()
                if key not in held and (not cur or cur in entry.name.lower())][:25]

    @announcer.command(name="talent_remove", description="Remove a talent from your hero")
    @app_commands.describe(talent="One of your hero's talents")
    @pulp_command
    async def talent_remove(self, interaction: discord.Interaction, talent: str) -> None:
        ctx = self.ctx(interaction)
        hero = await self._pulp_hero(interaction, ctx)
        if hero is None:
            return
        try:
            with get_conn(self.db_path) as conn:
                talent = value_for(talent, await self._talent_remove_choices(interaction, talent.strip()))
                change = PulpService(conn).remove_talent(interaction.user.id, hero.inv.id, talent)
                names = localized_names(conn)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        await self._talent_changed(interaction, hero, change, ctx, names)

    @talent_remove.autocomplete("talent")
    @at_channel(1)
    async def _talent_remove_choices(self, interaction: discord.Interaction, current: str):
        inv = self._hero_or_none(interaction)
        cur = current.lower().strip()
        return [app_commands.Choice(name=talent_display(k)[:100], value=k) for k in (inv.talents if inv else ())
                if not cur or cur in k.casefold() or cur in talent_display(k).casefold()][:25]

    # --- reference ("ref" items in docs/PULP.md) -------------------------------------------------------
    @announcer.command(name="reference", description="Short reminders of rules the bot does not automate (Pulp; firearms for both rulesets)")
    @app_commands.describe(topic="Which rules")
    @app_commands.choices(topic=TOPIC_CHOICES)
    async def reference(self, interaction: discord.Interaction, topic: app_commands.Choice[str]) -> None:
        ctx = self.ctx(interaction)
        text = reference_text(topic.value, ctx.lang)
        if topic.value == "firearms":
            with get_conn(self.db_path) as conn:
                svc = CampaignService(conn)
                camp = svc.campaign_for_channel(ctx.channel_id)
                if camp and weapons_on(conn, camp.id) and (svc.context(ctx.owner_id, ctx.channel_id)
                        or audience.is_gm(svc.conn, camp.id, ctx.owner_id)):
                    text += "\n" + render("fx17b2_modern_ref", ctx.lang)
                    for lang in (("en", "zh") if ctx.lang == "both" else (ctx.lang,)):
                        text += "\n" + " · ".join(w[lang] for w in WL.weapons() if w["era"] == "modern")
        await send_result(interaction, text)


__all__: List[str] = ["PulpCog", "TABLE_CHOICES", "TOPIC_CHOICES", "UnderstandingView", "apply_wound",
                      "confirm_recovery", "send_result"]


async def confirm_recovery(interaction, ctx, inv, last, request):
    from apps.discord_bot.posts.panels import ConfirmView
    from apps.discord_bot.play.luck.pulp_views import close_confirmation
    view: ConfirmView

    async def again(it: discord.Interaction) -> None:
        close_confirmation(view)
        try:
            # the prompt's key is the command's id: a second press replays it; bound to the hero it named
            with view.answering(it, "recover") as tx:
                res = PulpService(tx).recover_luck(it.user.id, rng(), guild_id=ctx.guild_id,
                                                channel_id=ctx.channel_id, request_id=request,
                                                investigator=(inv.id, inv.name))
        except CharacterError as e:
            await replies.reply_error(it, e, ctx.db_path)
            return
        text = recovery_text(res, ctx.lang)
        if res.replayed:
            text = f"{render('pp_replayed', ctx.lang)}\n{text}"
        parts = split_message(text)
        if not parts:
            await it.response.edit_message(view=None)
            return
        await it.response.edit_message(content=parts[0], embed=None, view=None)
        for part in parts[1:]:
            await it.followup.send(part, ephemeral=True)

    async def cancel(it: discord.Interaction) -> None:
        close_confirmation(view)
        await it.response.edit_message(content=render("kp_cancelled", ctx.lang), embed=None, view=None)

    view = ConfirmView(ctx, again, cancel)
    view.ask(ctx.db_path, "personal.luck", "opener", user=ctx.owner_id, investigator=inv.id,
             channel=ctx.channel_id, amounts={"luck": inv.luck}, data=dict(request=request, guild=ctx.guild_id))
    view.confirm_button.label = label("lk_btn_again", ctx.lang, 80)
    await replies.private(interaction, recent_recovery_text(last, ctx.lang, name=inv.name), view=view)
