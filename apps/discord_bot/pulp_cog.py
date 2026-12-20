"""/pulp: Pulp Cthulhu table actions for the caller's active hero in this channel's context.

Presentation only. The hero is resolved by PulpService exactly as its actions resolve it (a
campaign participant uses the campaign's values and rule profile; anyone else their active
personal hero, and not from a campaign channel). Luck spends confirm privately and post the
outcome publicly; everything else is ephemeral except /pulp table, and, for a campaign participant,
/pulp heal, an applied /pulp wound and talent changes (lane Kv: the Keeper sees them; lane Rs2: those three write). Rules: docs/PULP.md.
"""
from __future__ import annotations

from typing import List, Optional

import discord
from discord import app_commands
from discord.ext import commands

from apps.discord_bot.pulp_views import rng, start_spend
from apps.discord_bot.views import Ctx, reply_error
from cocbot.campaigns.quick_adjust import player_adjust
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import label, localize, localized_names, render
from cocbot.pulp import data
from cocbot.pulp import rules as R
from cocbot.pulp.service import PulpService, random_talents
from cocbot.rulesets import PULP
from cocbot.ui.pulp_text import (
    REFERENCE_TOPICS,
    heal_text,
    keeper_applies,
    luck_cost_talents,
    needs_pulp_text,
    random_talents_messages,
    recent_recovery_text,
    recovery_text,
    reference_text,
    split_message,
    table_text,
    talent_change_text,
    talent_display,
    talents_messages,
    wound_text,
)

TABLE_CHOICES = [
    app_commands.Choice(name="Bout of madness (real time)", value="bout_real_time"),
    app_commands.Choice(name="Bout of madness (summary)", value="bout_summary"),
    app_commands.Choice(name="Insane talent", value="insane_talents"),
    app_commands.Choice(name="Failed casting", value="failed_casting"),
    app_commands.Choice(name="Random talents", value="random_talents"),
    app_commands.Choice(name="Bout of madness, standard 7e (real time)", value="bout_real_time_7e"),   # sweep S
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
# lane Nt: random talents come from no table entry; their buttons need only the talents
_NO_ENTRY = data.TableEntry(0, 0, "", "")
# Talent sources by kind for talents added after creation (docs/PULP.md 2.19, 3.3).
_SOURCE = {"pulp": "award", "insane": "insanity"}


async def send_parts(interaction: discord.Interaction, text: str, public: bool = False, parts=None, view=None,
                     allowed_mentions=None) -> None:
    """The whole text, in as many messages as it needs (CX4): the first answers the command, the rest follow, with the
    same visibility. ``parts``: the messages already split (lane T3, V9). ``view``: buttons on the last message (lane
    Nb), which the view holds (to remove them when it times out). ``allowed_mentions``: on every message, when given."""
    from apps.discord_bot.pulp_next import hold
    parts = parts or split_message(text)
    last = len(parts) - 1
    mentions = {"allowed_mentions": allowed_mentions} if allowed_mentions is not None else {}
    extra = {"view": view} if view is not None and last == 0 else {}
    sent = await interaction.response.send_message(parts[0], ephemeral=not public, **extra, **mentions)
    if extra:
        hold(view, sent)
    for n, part in enumerate(parts[1:], start=1):
        extra = {"view": view} if view is not None and n == last else {}
        sent = await interaction.followup.send(part, ephemeral=not public, **extra, **mentions)
        if extra:
            hold(view, sent)


async def apply_wound(db_path: str, interaction: discord.Interaction, ctx: Ctx, hero, damage: int,
                      note: Optional[str] = None) -> bool:
    """An applied /pulp wound (lane Rs2): a participant's through /adjust's writer (logged in the campaign history,
    revertible by the Keeper) and posted; a personal hero's sheet privately. ``note``: a line put first (Tough Guy).
    False: refused, nothing written."""
    camp = hero.ctx.campaign.name if hero.ctx is not None else None
    changes, hit, zero = (), None, False     # lane S1: the states the hit set, the hit's event, a hit at 0 judged
    already_dead = False
    try:
        with get_conn(db_path) as conn:
            if hero.ctx is not None:
                res = player_adjust(conn, interaction.user.id, ctx.channel_id, {"hp": f"-{damage}"})
                c = res.changes[0]
                w, written = R.wound_outcome(c.maximum, c.old, damage), res.written
                changes = res.states
                zero = res.zero_hit is not None
                if zero and not changes:
                    from cocbot.pulp.states import DEAD, held
                    already_dead = DEAD in held(conn, res.campaign.id, res.investigator.id)
                if res.hp_event_id is not None:
                    hit = (res.campaign.id, hero.inv.id, res.hp_event_id)
            else:
                w, new = PulpService(conn).wound_personal(interaction.user.id, damage, interaction.guild_id,
                                                          ctx.channel_id)
                written = new != w.hp_before
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return False
    nxt = None
    if written and w.outcome == "con_roll":     # lane Nb, N3: the CON roll, and staying conscious with Luck
        from apps.discord_bot.pulp_next import WoundNextView
        nxt = WoundNextView(ctx, str(interaction.id), (hero.inv.id, hero.inv.name), hit)
    if nxt is None:                             # lane S1, H2: a dying hero's buttons
        from apps.discord_bot.pulp_next import dying_view
        nxt = dying_view(db_path, changes, ctx.lang, str(interaction.id))
    from cocbot.ui.pulp_text import state_lines
    text = wound_text(hero.inv.name, w, camp, ctx.lang, hero.inv.talents, applied=written,
                      judged=bool(changes) or zero, already_dead=already_dead) + state_lines(changes, ctx.lang)
    if zero and not changes:            # a hit on a hero at 0 that changes no state says so (in the public post)
        text += "\n" + render("s1_zero_nothing", ctx.lang, name=hero.inv.name, loss=damage)
    if damage:                          # lane CB: armour on the sheet, said (the bot cannot know it applies)
        from apps.discord_bot.combat_views import armour_note
        with get_conn(db_path) as conn:
            worn = armour_note(conn, hero.inv.id, hero.inv.name, ctx.lang)
        if worn:
            text += "\n" + worn
    await send_parts(interaction, f"{note}\n{text}" if note else text, public=hero.ctx is not None, view=nxt)
    return True


class UnderstandingView(discord.ui.View):
    def __init__(self, ctx, hero, request):
        super().__init__(timeout=900)
        self.name = hero.inv.name
        self.ctx, self.iid, self.rev = ctx, hero.inv.id, hero.inv.rev
        self.cid = hero.ctx.campaign.id if hero.ctx else None
        self.request = request
        self.used.label = label("fx18w_use", ctx.lang, 80)

    @discord.ui.button(style=discord.ButtonStyle.primary)
    async def used(self, interaction, button):
        from cocbot.pulp.one_tx import one_tx
        from cocbot.pulp.understanding import use
        ctx = self.ctx
        try:
            with get_conn(ctx.db_path) as db, one_tx(db) as tx:
                use(tx, interaction.user.id, ctx.owner_id, self.iid, self.rev, self.cid, self.request)
        except CharacterError as exc:
            await reply_error(interaction, exc, ctx)
            return
        self.stop()
        await interaction.response.edit_message(
            content=f"**{self.name}** · {render('fx18w_understanding', ctx.lang)}", view=None)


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
        return PulpService(conn).acting_hero(interaction.user.id, interaction.guild_id,
                                             getattr(interaction, "channel_id", None))

    @staticmethod
    async def _send(interaction: discord.Interaction, text: str, public: bool = False, parts=None, view=None) -> None:
        await send_parts(interaction, text, public, parts, view)

    def _table_scope(self, interaction: discord.Interaction):
        """The participant context for a table roll here: set when the caller plays in this channel's active
        campaign (lane Kv: a table roll is always public, so the campaign's rules are not read)."""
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
        campaign channel, wording that fits a command that changes nothing (lane C2 assumption A5)."""
        payload = e.args[0] if e.args else None
        if read_only and getattr(payload, "code", None) == "pulp_campaign_channel":
            await self._send(interaction, render(key, ctx.lang, command=read_only))
            return
        await reply_error(interaction, e, ctx)

    # --- Luck spends (2.2-2.6, talents 1.8) -------------------------------------------------------
    async def _spend(self, interaction: discord.Interaction, kind: str, **opts) -> None:
        await start_spend(interaction, self.ctx(interaction), kind, **opts)

    @app_commands.command(name="scratch", description="It's Only a Scratch: 20 Luck for 1D6 hit points now")
    async def scratch(self, interaction: discord.Interaction) -> None:
        await self._spend(interaction, "scratch")

    @app_commands.command(name="cheat_death", description="Avoiding Certain Death: spend ALL Luck (30+) for 1D6+1 HP")
    async def cheat_death(self, interaction: discord.Interaction) -> None:
        await self._spend(interaction, "avoid_death")

    @app_commands.command(name="shrug_fumble", description="Spend Luck so a fumble or malfunction causes no extra trouble")
    async def shrug_fumble(self, interaction: discord.Interaction) -> None:
        await self._spend(interaction, "ignore_fumble")

    @app_commands.command(name="sanity", description="After a failed Sanity roll: halve the loss with Luck and/or use Resilient")
    @app_commands.describe(loss="The Sanity loss you rolled", resilient="Resilient talent: extra Luck, 1 per point",
                           halve="Halve the loss first (default yes). No = use the Resilient talent alone")
    async def sanity(self, interaction: discord.Interaction, loss: app_commands.Range[int, 1, 100],
                     resilient: app_commands.Range[int, 0, 100] = 0, halve: bool = True) -> None:
        await self._spend(interaction, "halve_sanity", loss=loss, resilient=resilient, halve=halve)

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
    @app_commands.command(name="recover", description="Roll Luck recovery for your investigator (outside campaigns)")
    async def recover(self, interaction: discord.Interaction) -> None:
        """Pulp heroes roll the Pulp recovery, standard 7e investigators the 7e one (lane Lk). A recovery of the same
        investigator in the last twelve hours is named first, and only "Run it again" rolls."""
        ctx = self.ctx(interaction)
        try:
            with get_conn(self.db_path) as conn:
                camp = CampaignService(conn).campaign_for_channel(ctx.channel_id)
                if camp is not None:
                    standard = CampaignService(conn).channel_rules(camp.id)[1].ruleset != PULP
                    await self._send(interaction, render("lk_recover_campaign_7e" if standard else "pp_recover_campaign",
                                                         ctx.lang))
                    return
                hero = self._hero(conn, interaction)
                last = PulpService(conn).last_recovery(investigator_id=hero.inv.id)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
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
                await reply_error(interaction, e, ctx)
                return
            await self._send(interaction, recovery_text(res, ctx.lang))
            return
        from apps.discord_bot.keeper_views import ConfirmView
        from apps.discord_bot.pulp_views import _close
        view: ConfirmView

        async def again(it: discord.Interaction) -> None:
            _close(view)
            try:
                # the prompt's key is the command's id: a second press replays it; bound to the hero it named
                res = roll((hero.inv.id, hero.inv.name))
            except CharacterError as e:
                await reply_error(it, e, ctx)
                return
            text = recovery_text(res, ctx.lang)
            if res.replayed:
                text = f"{render('pp_replayed', ctx.lang)}\n{text}"
            parts = split_message(text)
            await it.response.edit_message(content=parts[0], embed=None, view=None)
            for part in parts[1:]:
                await it.followup.send(part, ephemeral=True)

        async def cancel(it: discord.Interaction) -> None:
            _close(view)
            await it.response.edit_message(content=render("kp_cancelled", ctx.lang), embed=None, view=None)

        view = ConfirmView(ctx, again, cancel)
        view.confirm_button.label = label("lk_btn_again", ctx.lang, 80)
        await interaction.response.send_message(recent_recovery_text(last, ctx.lang, name=hero.inv.name), view=view,
                                                ephemeral=True)

    # --- wounds (2.16) and healing (2.15) ------------------------------------------------------------
    @app_commands.command(name="wound", description="Take damage from one hit: lowers your hero's HP and says what it means")
    @app_commands.describe(damage="Damage from one hit",
                           apply="Lower the HP (default yes). No = only say what the hit would mean")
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
            await self._send(interaction, needs_pulp_text(hero.inv, camp, ctx.lang))
            return
        try:
            # DX7: the service's one reader of Pulp hit points refuses unknown values and a maximum of 0
            hp, hp_max = PulpService.hit_points(hero.inv)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        from cocbot.pulp.insane_failures import CON
        if not apply or damage == 0 or CON in hero.inv.talents:
            w = R.wound_outcome(hp_max, hp, damage)
            from apps.discord_bot.pulp_failures import con_view, wound_choice
            text = wound_text(hero.inv.name, w, camp, ctx.lang, hero.inv.talents)
            if apply and damage:
                view = wound_choice(self.db_path, ctx.lang, hero, damage, interaction)
                await self._send(interaction, text + "\n" + view.prompt(damage), public=bool(hero.ctx), view=view)
            else:
                await self._send(interaction, text, view=con_view(self.db_path, hero, damage, ctx.lang, interaction.id))
            return
        await apply_wound(self.db_path, interaction, ctx, hero, damage)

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
                if hero.rules.ruleset != PULP:
                    camp = hero.ctx.campaign.name if hero.ctx is not None else None
                    await self._send(interaction, needs_pulp_text(hero.inv, camp, ctx.lang))
                    return
                res = PulpService(conn).heal(interaction.user.id, kind.value, rng(), extreme=extreme,
                                             medicine_success=medicine, guild_id=interaction.guild_id,
                                             channel_id=ctx.channel_id, request_id=interaction.id)
                from cocbot.pulp.spend_warnings import heal_notes      # lane Wn: no roll behind it, a second day
                notes = [localize(n, ctx.lang) for n in heal_notes(conn, res, interaction.user.id)]
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        # lane Kv: a participant's healing is posted in the campaign's channel, where the Keeper sees it (lane Rs2: applied)
        await self._send(interaction, "\n".join([heal_text(res, ctx.lang)] + notes), public=hero.ctx is not None)

    # --- roll tables (3.1-3.3, 4.3, 1.8) -------------------------------------------------------------
    @app_commands.command(name="table", description="Roll on a Pulp table and post the result")
    @app_commands.describe(table="Which table",
                           investigator="Who it is about (a Keeper: a participant here; anyone else: their own)")
    @app_commands.choices(table=TABLE_CHOICES)
    async def table(self, interaction: discord.Interaction, table: app_commands.Choice[str],
                    investigator: Optional[str] = None) -> None:
        from apps.discord_bot.pulp_table_next import resolve_target, table_view
        from cocbot.pulp import table_effects as TE
        ctx = self.ctx(interaction)
        try:                                        # lane Nt, T2: who the result is about
            target = resolve_target(self.db_path, interaction, investigator)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        inv = None                                  # sweep S: a Keeper's roll about nobody named had no inv here
        if table.value == "random_talents":
            # The acting Pulp hero's own number of creation talents, skipping talents it holds; 2 without one
            # (fix round FX9; lane C2 assumption A9). Fewer come back when fewer remain (CX14). Lane Nt: the named one.
            inv = target.inv if target is not None else self._hero_or_none(interaction)
            n, held = R.DEFAULT_TALENTS, ()
            if inv is not None and inv.is_pulp:      # lane Ha: the number in force (its campaign's, else its own)
                from cocbot.campaigns.creation import talents_in_force
                with get_conn(self.db_path) as conn:
                    n, held = talents_in_force(conn, inv), inv.talents
        camp_ctx = self._table_scope(interaction)
        # lane T3, V7 / T4, W4: who changes a resource a part names (lane Nt: the Keeper for a participant named here)
        in_campaign = keeper_applies(context=camp_ctx) or (target is not None and target.campaign_id is not None)
        about = target.name if target is not None else None
        parts = None
        if table.value == "random_talents":
            rolled = random_talents(n, rng(), exclude=held)
            parts = random_talents_messages(rolled, ctx.lang, wanted=n, campaign=in_campaign, about=about)
            text = "\n".join(parts)
            view = table_view(self.db_path, ctx.lang, target, None if not rolled else _NO_ENTRY,
                              talents=[(r.key, "pulp") for r in rolled])
        else:
            tr = R.roll_table(table.value, rng())
            extras = TE.roll_extras(tr, rng())
            from apps.discord_bot.pulp_table_next import no_pulp_talents     # fix run Y, Y7
            standard = (no_pulp_talents(self.db_path, target) if target is not None
                        else inv is not None and not inv.is_pulp)
            text = table_text(tr, ctx.lang, campaign=in_campaign, rolled=extras, about=about, standard=standard)
            talents = ([(R.insane_talent_key(tr.entry.name), "insane")] if table.value == "insane_talents" else [])
            view = table_view(self.db_path, ctx.lang, target, tr.entry, extras, talents)
            from apps.discord_bot.pulp_amnesia import post as amnesia_post    # lane Am: talents suspended
            from cocbot.campaigns.sanity_bouts import is_bout_table, log_bout
            if is_bout_table(table.value) and target is not None and target.campaign_id is not None:
                from cocbot.campaigns.service import CampaignService
                from cocbot.campaigns.standing import require
                from cocbot.pulp.one_tx import one_tx
                try:
                    with get_conn(self.db_path) as db, one_tx(db) as tx:
                        require(tx, target.campaign_id, target.inv.id)
                        log_bout(CampaignService(tx), interaction.user.id, target.campaign_id, target.inv.id,
                                 table.value, tr.entry.name)
                        am_lines, am_view = amnesia_post(self.db_path, interaction.user.id, target, table.value,
                                                        tr.entry, extras, ctx.lang, tx=tx)
                except CharacterError as e:
                    await reply_error(interaction, e, ctx)
                    return
                text = "\n".join([text] + am_lines)
                if am_view is not None:
                    from apps.discord_bot.pulp_next import join_views
                    view = join_views(view, am_view)
        await self._send(interaction, text, public=True, parts=parts, view=view)

    @table.autocomplete("investigator")
    async def _table_investigator_choices(self, interaction: discord.Interaction, current: str):
        from apps.discord_bot.pulp_table_next import target_choices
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
            await self._send(interaction, needs_pulp_text(hero.inv, None, ctx.lang))
            return None
        return hero

    async def _talent_changed(self, interaction: discord.Interaction, hero, change, ctx: Ctx, names) -> None:
        """CX6: in a campaign channel the change is announced like other table events (publicly; lane Kv: a
        campaign's stored private rule is not read); the campaign history has the event too."""
        text = talent_change_text(change, ctx.lang, names)
        public = hero.ctx is not None
        await self._send(interaction, text, public=public)

    @app_commands.command(name="talents", description="List your hero's talents")
    async def talents(self, interaction: discord.Interaction) -> None:
        ctx = self.ctx(interaction)
        hero = await self._pulp_hero(interaction, ctx, read_only="/pulp talents")
        if hero is not None:    # lane T3, V9: split only between talents
            from apps.discord_bot.pulp_talent_choice import choose_view
            view = choose_view(self.db_path, ctx.lang, interaction.user.id, hero.inv.id, hero.inv.talents,
                               public=hero.ctx is not None)          # lane Hc: make or change a talent's choice
            await self._send(interaction, "", parts=talents_messages(hero.inv, ctx.lang,
                                                                     campaign=keeper_applies(context=hero.ctx)),
                             view=view)
            if "insane_understanding" in hero.inv.talents and hero.rules.ruleset == PULP:
                await interaction.followup.send(render("fx18w_question", ctx.lang, name=hero.inv.name),
                                                ephemeral=hero.ctx is None,
                                                view=UnderstandingView(ctx, hero, interaction.id))

    @app_commands.command(name="talent_add", description="Add an awarded pulp talent or an insane talent")
    @app_commands.describe(talent="The talent", kind="Pulp talent (an award) or insane talent")
    @app_commands.choices(kind=KIND_CHOICES)
    async def talent_add(self, interaction: discord.Interaction, talent: str,
                         kind: app_commands.Choice[str]) -> None:
        ctx = self.ctx(interaction)
        hero = await self._pulp_hero(interaction, ctx)
        if hero is None:
            return
        try:
            with get_conn(self.db_path) as conn:
                change = PulpService(conn).add_talent(interaction.user.id, hero.inv.id, talent, kind.value,
                                                      _SOURCE[kind.value],
                                                      channel_id=getattr(interaction, "channel_id", None))
                names = localized_names(conn)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        await self._talent_changed(interaction, hero, change, ctx, names)
        from apps.discord_bot.pulp_talent_choice import ask_choice          # lane Hc: its choice, asked now
        await ask_choice(interaction, self.db_path, ctx.lang, hero.inv.id, change.talent_key, public=hero.ctx is not None)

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
        hero = await self._pulp_hero(interaction, ctx)
        if hero is None:
            return
        try:
            with get_conn(self.db_path) as conn:
                change = PulpService(conn).remove_talent(interaction.user.id, hero.inv.id, talent)
                names = localized_names(conn)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        await self._talent_changed(interaction, hero, change, ctx, names)

    @talent_remove.autocomplete("talent")
    async def _talent_remove_choices(self, interaction: discord.Interaction, current: str):
        inv = self._hero_or_none(interaction)
        cur = current.lower().strip()
        return [app_commands.Choice(name=talent_display(k)[:100], value=k) for k in (inv.talents if inv else ())
                if not cur or cur in talent_display(k).lower()][:25]

    # --- reference ("ref" items in docs/PULP.md) -------------------------------------------------------
    @app_commands.command(name="reference", description="Short reminders of rules the bot does not automate (Pulp; firearms for both rulesets)")
    @app_commands.describe(topic="Which rules")
    @app_commands.choices(topic=TOPIC_CHOICES)
    async def reference(self, interaction: discord.Interaction, topic: app_commands.Choice[str]) -> None:
        ctx = self.ctx(interaction)
        text = reference_text(topic.value, ctx.lang)
        if topic.value == "firearms":
            from cocbot import weapon_list as WL
            from cocbot.campaigns.modern import weapons_on
            from cocbot.campaigns.service import CampaignService, KEEPER_ROLES
            with get_conn(self.db_path) as conn:
                svc = CampaignService(conn)
                camp = svc.campaign_for_channel(ctx.channel_id)
                if camp and weapons_on(conn, camp.id) and (svc.context(ctx.owner_id, ctx.channel_id)
                        or svc.role_of(camp.id, ctx.owner_id) in KEEPER_ROLES):
                    text += "\n" + render("fx17b2_modern_ref", ctx.lang)
                    for lang in (("en", "zh") if ctx.lang == "both" else (ctx.lang,)):
                        text += "\n" + " · ".join(w[lang] for w in WL.weapons() if w["era"] == "modern")
        await self._send(interaction, text)


__all__: List[str] = ["PulpCog", "TABLE_CHOICES", "TOPIC_CHOICES"]
