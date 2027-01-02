"""Host the shared check offers alongside the game's own follow-up decisions."""
from __future__ import annotations

import dataclasses
import logging
from typing import Optional, Sequence, Tuple
from dataclasses import asdict

import discord
from engine.table.test_sets import run_set

from engine.discord.post_views import JoinedView, hold
from engine.discord import announcer, sheet_receipts, delivery, replies
from apps.discord_bot.play.rolls.roll_actions import current_card, sent_roll
from apps.discord_bot.posts.questions import Decision, Question
from apps.discord_bot.play.post_gate import gate
from apps.discord_bot.play.rolls.check_post import roll_embed, talent_display

from cocbot.rolls.outcome import outcome
from engine.errors import CharacterError, NotFound
from engine.storage.connection import get_conn
from engine.text.i18n import Msg, label, render, utc_epoch
from engine.text import limits
from engine.table import audience
from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
from cocbot.rolls.service import Roll, RollService
from cocbot.ui.roll_text import casting_failure
from cocbot.pulp.roll_actions import offer_heal
from cocbot.pulp.roll_talent_service import RollTalentService, RollStored
from cocbot.ui.roll_talent_text import apply_button_label
from cocbot.pulp.psychoanalysis import as_psy, offer_failure, recorded_patient
from cocbot.campaigns.sanity_loss import can_offer, closed_unentered, standing_loss
from cocbot.rolls import improvement, offers
from apps.discord_bot.play.rolls import offer_posts
from cocbot.combat_damage import damage_choices
from cocbot.combat import damage_rolled
from cocbot.pulp.insane_failures import damage_due
from cocbot.rolls.luck_pow import available
from cocbot.pulp import judged
from cocbot.db import repo_investigators
from cocbot.pulp.psychic import CON
from cocbot.rulesets import PULP
from cocbot.campaigns.standing import roll_campaign

log = logging.getLogger(__name__)


def public_post(roll, message):
    if roll.private:
        return None
    if message is not None and not getattr(getattr(message, "flags", None), "ephemeral", False):
        return message
    return None


def roll_view(db_path: str, roll: Roll, display_name: str, lang: str, *, recovery=False) -> Optional["RollActionsView"]:
    """The view for a roll message: the Luck button when Luck can be spent, and one button per talent part that
    can be applied to the roll now; None when there is neither."""
    from apps.discord_bot.play.combat.fumbles import fumble_cost, offer_fumble
    from apps.discord_bot.play.rolls.psychic_costs import offer_psychic
    from apps.discord_bot.play.sanity.psychoanalysis_views import offer_psy_fumble, offer_treat
    with get_conn(db_path) as conn:
        quoted = offer_posts.choices(conn, roll) if not recovery and not roll.opposed_of else {}
        push, tick = quoted.get("push"), quoted.get("tick")
        # the next step on a Pulp hero's fumbled melee/firearms check, or a successful First Aid / Medicine
        fumble = fumble_cost(roll) if offer_fumble(conn, roll) else 0
        heal = offer_heal(conn, roll)
        from apps.discord_bot.play.wounds.fatal_first_aid import offer_fatal
        fatal = offer_fatal(conn, roll)               # First Aid or Medicine on a dying patient
        psychic = offer_psychic(conn, roll) or ""     # a psychic power's cost, paid once
        treat, psyf = offer_treat(conn, roll), offer_psy_fumble(conn, roll)     # Psychoanalysis
        patient = recorded_patient(conn, as_psy(roll)) if treat and not recovery else None
        if patient is not None:
            patient_name = conn.execute("SELECT name FROM investigators WHERE investigator_id=?", (patient,)).fetchone()[0]
        failed_therapy = offer_failure(conn, roll)
        damage = damage_choices(conn, roll)
        if damage and damage_rolled(conn, roll.id):
            damage = []
        from apps.discord_bot.play.combat.talent_run_controls import controls
        run_buttons = controls(conn, roll, db_path, lang)
        injury = damage_due(conn, roll)
        casting = (casting_failure(roll) and roll.campaign_id is not None and roll.investigator_id is not None
                   and not roll.private and not recovery)
        display = talent_display(conn, roll)
        eligible = quoted.get("luck")
        sanity = can_offer(conn, roll) and not closed_unentered(conn, roll)          # a participant's Sanity check, its loss not yet entered
        from cocbot.campaigns.sanity_loss import latest_reverted_loss_event
        recorded = sanity and standing_loss(conn, roll.id) is not None
        reopened = sanity and not recorded and latest_reverted_loss_event(conn, roll.id) is not None
        from apps.discord_bot.play.sanity.bout_roll import offer_bout
        bout = offer_bout(conn, roll)           # a declared insane talent failed, a bout due
        pow_check = available(conn, roll)
    if recovery:
        # Stored decisions already have their own controls in question_recovery.
        # This extra view supplies only actions which do not register questions.
        run_buttons = injury = None
        bout = False
        if not (fatal or failed_therapy or psyf or pow_check):
            return None
        eligible = sanity = push = heal = tick = treat = False
        fumble, psychic, damage = 0, "", ()
        display = dataclasses.replace(display, buttons=())
    if (not eligible and not display.buttons and not sanity and not push and not fumble and not heal and not bout
            and not psychic and not tick and not treat and not psyf and not failed_therapy
            and not damage and not fatal and not run_buttons and not injury and not pow_check and not casting):
        return None
    view = RollActionsView(db_path, roll, display_name, lang, luck=eligible, applies=display.buttons, sanity=sanity,
                          push=push, fumble=fumble, heal=heal, bout=bout, psychic=psychic, tick=tick, treat=treat,
                          psy_fumble=psyf, damage=damage, fatal=fatal, injury=injury)
    view.recovery = recovery
    if (recorded or reopened) and view.sanity_button:
        # Keep the Keeper's route to re-entry after a History reversal.
        view.sanity_button.label = label("san_loss_check" if recorded else "san_loss_enter", lang, 80)
        view.sanity_button.style = discord.ButtonStyle.secondary
    if casting:
        from apps.discord_bot.play.rolls.failed_casting import casting_button
        view.add_item(casting_button(db_path, roll, lang))
    if pow_check:
        from apps.discord_bot.play.rolls.improvement_views import pow_button
        view.pow_button = pow_button(db_path, roll.id, lang, roll.private)
        view.add_item(view.pow_button)
    if patient is not None:
        view.recorded_patient = patient
        Decision(view.treat_button).ask(db_path, "therapy.recorded", "opener", amounts=("san",), user=roll.user_id, roll=roll.id,
                                        campaign=roll.campaign_id, investigator=patient)
        view.treat_button.label = label("fx18q_treat", lang, 80, name=patient_name)
    if failed_therapy:
        from apps.discord_bot.play.sanity.psychoanalysis_views import press_psy_fumble
        view.therapy_button = discord.ui.Button(label=label("fx17w_month", lang, 80))

        async def record(interaction):
            caller = replies.language(db_path, interaction)
            await press_psy_fumble(view, interaction, caller, failed=True)
        view.therapy_button.callback = record
        view.add_item(view.therapy_button)
    if run_buttons:
        run = announcer.View()
        run.display_name = display_name
        run_buttons(run)
        view.run_buttons = run.run_buttons
        view.include(run)
    return view


def settle_change(tx, interaction, db, roll, how, lang, reduce):
    """Everything that follows a changed roll, before its transaction commits."""
    return offers.settle(tx, interaction.user.id, interaction.guild_id, getattr(interaction, "channel_id", None),
                         roll, how, lang, replies.language(db, interaction), reduce)


class RollActionsView(Question, JoinedView):
    """Offer the actions available on this check, including Push, Luck, talents and follow-up rolls."""

    def __init__(self, db_path: str, roll: Roll, display_name: str, lang: str, extra_lines: Sequence[str] = (), *,
                 recovery=False, luck=None, applies: Sequence = (), sanity: bool = False, push=None,
                 fumble: int = 0, heal: bool = False, bout: bool = False, psychic: str = "", tick=None,
                 treat: bool = False, psy_fumble: bool = False, damage: Sequence = (), fatal: bool = False, injury=None):
        start = utc_epoch(roll.created_at)
        self.offers = announcer.View(timeout=LUCK_WINDOW_SECONDS)
        self.offers.deadline = start + LUCK_WINDOW_SECONDS + 0.05 if start else None
        self.steps = announcer.View(timeout=LUCK_WINDOW_SECONDS)
        super().__init__((self.offers, self.steps), compact=True, page_key=f"rollpage:{roll.id}",
                         page_owner=roll.user_id)
        self.db_path, self.roll_id, self.display_name, self.lang = db_path, roll.id, display_name, lang
        self.recovery = recovery
        self.post_channel_id = roll.channel_id
        self.post_in_thread = bool(roll.thread_parent) or self.post_in_thread
        self.extra_lines: Tuple[str, ...] = tuple(extra_lines)
        self.private = roll.private
        self.roller, self.hero_name = str(roll.user_id), roll.investigator_name
        self.message = None         # the public message it is on (post_views.hold): its buttons go when time is up
        self.luck_button: Optional[discord.ui.Button] = None
        self.push_button, self.tick_button = None, None
        if push:
            self.push_button = offer_posts.attach(self, roll, push)
        if luck:
            # The deadline leaves with the offer, even when a restart strips only the controls.
            code = ("tr1_luck_heal" if heal else "sfb_luck_hit" if damage else
                    "sfb_luck_retry" if not outcome(roll).passed else "luck_button")
            self.luck_button = offer_posts.attach(self, roll, dataclasses.replace(luck, label=Msg(code)))
        self.apply_buttons = []
        if applies:
            for choice in applies:
                b = discord.ui.Button(label=apply_button_label(choice, lang), emoji="✋",
                                      style=discord.ButtonStyle.primary)
                question = Decision(b).ask(db_path, "roll.effect", "opener", user=roll.user_id, roll=roll.id,
                    campaign=roll.campaign_id, investigator=roll.investigator_id, data=dict(choice=asdict(choice)))
                b.callback = self._apply(choice, question)  # type: ignore[assignment]
                self.apply_buttons.append(b)
                self.add_item(b)
        self.sanity_button: Optional[discord.ui.Button] = None
        if sanity:                  # the Keeper enters the loss (apps/discord_bot/play/sanity/sanity_loss_views.py)
            self.sanity_button = discord.ui.Button(label=label("rs3_btn_loss", lang, 80), emoji="🧠",
                                                   style=discord.ButtonStyle.danger)
            self.sanity_button.callback = self._sanity  # type: ignore[assignment]
            # A stored question in steps may outlive this button.
            loss = announcer.View(timeout=LUCK_WINDOW_SECONDS + 2)
            loss.deadline = self.offers.deadline
            self.include(loss)
            self.add_to(loss, self.sanity_button)
        self.fumble_button: Optional[discord.ui.Button] = None
        self.heal_button: Optional[discord.ui.Button] = None
        if fumble:                  # /pulp shrug_fumble for this roll (apps/discord_bot/play/combat/fumbles.py)
            from apps.discord_bot.play.combat.fumbles import fumble_state
            with get_conn(db_path) as conn:
                state = fumble_state(conn, roll, label("nb_btn_fumble", lang, 80, cost=fumble), lang)
            self.fumble_button = discord.ui.Button(**state, emoji="🍀", style=discord.ButtonStyle.primary)
            self.fumble_button.callback = self._next("fumble")  # type: ignore[assignment]
            self.add_item(self.fumble_button)
        if heal:                    # the healing /pulp heal gives for this roll
            self.heal_button = discord.ui.Button(label=label("nb_btn_heal", lang, 80), emoji="🩹",
                                                 style=discord.ButtonStyle.success)
            self.heal_button.callback = self._next("heal")  # type: ignore[assignment]
            self.add_item(self.heal_button)
            if roll.luck_scope == "personal":
                with get_conn(db_path) as conn:
                    inv = repo_investigators.get(conn, roll.investigator_id)
                if inv:
                    Decision(self.heal_button).ask(db_path, "personal.heal", "opener", user=roll.user_id,
                        roll=roll.id, investigator=inv.id, amounts={"hp": inv.hp},
                        data=dict(version=roll.state_version))
        self.psychic_button: Optional[discord.ui.Button] = None
        if psychic:                 # the power's magic-point cost (apps/discord_bot/play/rolls/psychic_costs.py)
            from apps.discord_bot.play.rolls.psychic_costs import psychic_label
            self.psychic_button = discord.ui.Button(label=psychic_label(psychic, lang), emoji="🔮",
                                                    style=discord.ButtonStyle.primary)
            self.psychic_button.callback = self._next("psychic")  # type: ignore[assignment]
            self.add_item(self.psychic_button)
            if psychic != CON:
                Decision(self.psychic_button).ask(db_path, "psychic.pay", "opener", amounts=("mp",), user=roll.user_id,
                    campaign=roll.campaign_id, investigator=roll.investigator_id, roll=roll.id, data=dict(charge=psychic))
        if tick:
            # Let the absolute deadline win the race with discord.py's inactivity timeout.
            self.offers.timeout = LUCK_WINDOW_SECONDS + 2
            self.tick_button = offer_posts.attach(self, roll, tick)
        self.recorded_patient = None
        self.treat_button: Optional[discord.ui.Button] = None
        self.psy_fumble_button: Optional[discord.ui.Button] = None
        if treat:                   # a Psychoanalysis success treats another participant
            self.treat_button = discord.ui.Button(label=label("am_btn_treat", lang, 80), emoji="🛋️",
                                                  style=discord.ButtonStyle.success)
            self.treat_button.callback = self._next("treat")  # type: ignore[assignment]
            self.add_item(self.treat_button)
        if psy_fumble:              # a fumbled Psychoanalysis, for the Keeper
            self.psy_fumble_button = discord.ui.Button(label=label("am_btn_psy_fumble", lang, 80), emoji="💥",
                                                       style=discord.ButtonStyle.danger)
            self.psy_fumble_button.callback = self._next("psy_fumble")  # type: ignore[assignment]
            self.add_item(self.psy_fumble_button)
        self.fatal_button: Optional[discord.ui.Button] = None
        if fatal:
            from apps.discord_bot.play.wounds.fatal_first_aid import first_aid_roll
            code = "sw_w_btn_fatal" if roll.rules.ruleset == PULP and first_aid_roll(roll) else "fx17c2_name_patient"
            self.fatal_button = discord.ui.Button(label=label(code, lang, 80), emoji="💀",
                                                  style=discord.ButtonStyle.danger)
            self.fatal_button.callback = self._next("fatal")  # type: ignore[assignment]
            self.add_item(self.fatal_button)
        self.bout_buttons = []
        if bout:                    # the Keeper rolls the bout (apps/discord_bot/play/sanity/bout_roll.py)
            from apps.discord_bot.play.sanity.bout_roll import BOUT_TABLES
            for key in BOUT_TABLES:
                b = discord.ui.Button(label=label(f"nt_btn_{key}", lang, 80), emoji="🌀",
                                      style=discord.ButtonStyle.danger)
                b.callback = self._bout(key)  # type: ignore[assignment]
                self.bout_buttons.append(b)
                self.add_item(b)
        if self.bout_buttons:
            self.bout_decision = Decision(*self.bout_buttons).ask(db_path, "roll.bout", "keeper",
                                 roll=roll.id, campaign=roll.campaign_id, investigator=roll.investigator_id)
        self.damage_buttons = []
        if injury:
            from apps.discord_bot.play.wounds.hit_resistance import injury_button
            self.add_item(injury_button(self, roll, injury))
        if damage:                  # Roll damage, the weapon picked (apps/discord_bot/play/combat/damage_views.py)
            from apps.discord_bot.play.combat.damage_views import add_damage_buttons
            add_damage_buttons(self, roll, lang, damage)
        # A personal roll stays personal even in a campaign channel. For a campaign roll,
        # the campaign must still be active and the investigator must still play in it (cocbot/campaigns/standing.py).
        about = (roll_campaign(roll), roll.investigator_id)
        gate(self, db_path, lambda: about)

    def expired_published(self, message):
        from apps.discord_bot.play.rolls.deadlines import remember
        remember(self.db_path, self.roll_id, message.id)

    def expired_edit(self, part):
        if self.sanity_button not in part.children and self.tick_button not in part.children:
            return {}
        with get_conn(self.db_path) as conn:
            roll = RollService(conn)._get(self.roll_id)
            if not roll or roll.replaced_by:
                return {}
            if not closed_unentered(conn, roll) and not improvement.lapsed(conn, roll):
                return {}
            from engine.table import results
            context = results.post_context(conn, roll.id, roll.channel_id)
        extra = self.extra_lines
        if "keeper" in context:
            from apps.discord_bot.play.rolls.followup_checks import delegation
            extra = [delegation(roll, None, self.lang, context)]
        return dict(embed=roll_embed(self.db_path, roll, self.display_name, self.lang, extra))

    def add_item(self, item):
        if len(self.steps.children) == limits.CONTROLS:
            self.steps = announcer.View(timeout=LUCK_WINDOW_SECONDS)
            self.include(self.steps)
        return self.add_to(self.steps, item)

    def _bout(self, key: str):
        async def cb(interaction: discord.Interaction) -> None:
            from apps.discord_bot.play.sanity.bout_roll import press_bout
            await press_bout(self, interaction, replies.language(self.db_path, interaction), key)
        return cb

    def refusal_words(self, interaction) -> dict:
        """Someone else's press on this roll's buttons: the hero named on a public roll's public post, nothing more
        on a hidden roll or a private message."""
        hidden = self.private or replies.on_private_control(interaction)
        return dict(hidden=hidden, name=None if hidden else self.hero_name)

    def _next(self, which: str):
        async def cb(interaction: discord.Interaction) -> None:
            from apps.discord_bot.play.combat.fumbles import press_fumble
            from apps.discord_bot.play.wounds.heal_views import press_heal
            from apps.discord_bot.play.rolls.psychic_costs import press_psychic
            from apps.discord_bot.play.sanity.psychoanalysis_views import press_psy_fumble, press_treat
            from apps.discord_bot.play.wounds.fatal_first_aid import press_fatal
            lang = replies.language(self.db_path, interaction)
            if which == "treat" and self.recorded_patient is not None:
                from apps.discord_bot.play.sanity.psychoanalysis_views import treat_recorded
                return await treat_recorded(self, interaction, lang, self.recorded_patient)
            # The roller's own buttons answer anyone else before the rules look at the roll: a hidden roll's are
            # a private control, so no name and the same words whether the roll still exists or not.
            if which in ("heal", "psychic") and not await replies.admit(interaction, audience.ACTOR, audience.About(
                    actor=self.roller, name=None if self.private else self.hero_name, private=self.private),
                    self.db_path):
                return
            press = {"fumble": press_fumble, "heal": press_heal, "psychic": press_psychic, "treat": press_treat,
                     "psy_fumble": press_psy_fumble, "fatal": press_fatal}[which]
            await press(self, interaction, lang)
        return cb

    async def _sanity(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.play.sanity.sanity_loss_views import press_loss

        def refresh():
            with get_conn(self.db_path) as conn:
                roll = RollService(conn)._get(self.roll_id)
            return roll_view(self.db_path, roll, self.display_name, self.lang) if roll is not None else None
        await press_loss(interaction, self.db_path, self.roll_id, None if getattr(self, "recovery", False) else refresh)

    def _apply(self, choice, question):
        """A talent part applied after the roll: the service writes a new roll; the message shows
        it, with a rebuilt view. Only the roller may press (the service answers "not found" to anyone else)."""
        async def cb(interaction: discord.Interaction) -> None:
            lang = replies.language(self.db_path, interaction)
            from apps.discord_bot.play.rolls.psychic_costs import with_cost
            def write(tx, reduce):
                with run_set(tx):
                    out = RollTalentService(tx).apply(interaction.user.id, self.roll_id, choice.talent_key,
                                                      choice.part_id, choice.effect, request_id=interaction.id)
                    return out, settle_change(tx, interaction, self.db_path, out.roll, judged.TALENT, lang, reduce)

            async def post(interaction, written, note):
                await replies.committed(interaction, show(interaction, written, note),
                                        number=written[0].roll.id, path=self.db_path)

            async def show(interaction, written, note):
                out, (undone, int_now, rec, psy, _) = written
                new = out.roll
                async with delivery.card_edit(interaction, self.db_path, self.post_channel_id) as edit:
                    embed, view = current_card(self.db_path, new.id, self.display_name, self.lang, self.extra_lines)
                    # Preserve the description of a push through a replacement.
                    message = getattr(interaction, "message", None)
                    content = (getattr(message, "content", None) or None) if new.attempt == "pushed" else None
                    if out.tick_withdrawn:
                        from apps.discord_bot.play.rolls.improvement_views import withdrawn_line
                        content = "\n".join(x for x in (content, withdrawn_line(self.db_path, out.tick_withdrawn, self.lang))
                                            if x)
                    if note:
                        content = "\n".join(filter(None, (content, note)))
                    changes = sheet_receipts.Receipt(message=message, fields={"weapon_ammo", "weapon_loaded_one", "tick"})
                    if not new.private:
                        changes.attach(embed)
                    await edit(content=content, embed=embed, view=view,
                               allowed_mentions=discord.AllowedMentions.none())
                    if not new.private:
                        changes.claim(attack=f"roll:{new.id}")
                    if new.id != self.roll_id and not getattr(self, "recovery", False) and message is not None:
                        await sent_roll(interaction, self.db_path, new, view, message, replaces=self.roll_id)
                    else:
                        hold(view, message)
                    self.stop()
                from apps.discord_bot.play.rolls.judged_undo import post_undone
                await post_undone(interaction, self.db_path, undone, lang, private=bool(new.private))
                from apps.discord_bot.play.rolls.psychic_costs import post_psychic_luck
                from apps.discord_bot.play.wounds.rest_recovery_views import post_recovery_luck
                from apps.discord_bot.play.sanity.sanity_day_views import post_int_after
                await post_recovery_luck(interaction, rec, lang)
                await post_psychic_luck(interaction, self.db_path, psy, new, lang, talent=True)
                await post_int_after(interaction, self.db_path, int_now, new, lang)

            try:
                with get_conn(self.db_path) as conn:
                    service = RollTalentService(conn)
                    prior = service._prior(interaction.id, interaction.user.id, "applied")
                    if prior:
                        receipt = service.apply(interaction.user.id, self.roll_id, choice.talent_key,
                                                choice.part_id, choice.effect, request_id=interaction.id)
                if prior:
                    await post(interaction, (receipt, (None, None, None, None, {})), "")
                    return
                await with_cost(self.db_path, interaction, lang, self.roll_id, write, post, retry=True, question=question)
            except NotFound:    # not the roller's: someone else's on a public post, nothing more on a private one
                await replies.refuse(interaction, "not_yours", self.db_path, audience=audience.ACTOR,
                                     **self.refusal_words(interaction))
                return
            except CharacterError as e:
                await replies.reply_error(interaction, e, self.db_path)
                return
            except RollStored:
                log.exception("Could not read back the replacement. Transaction rolled back.")
                await replies.private(interaction, render("pulp_changed", lang))
        return cb


__all__ = ["RollActionsView", "roll_view", "public_post", "settle_change"]
