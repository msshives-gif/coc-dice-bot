"""Buttons on a check result, the Push form and the effects of changing a roll.

The Luck button sits on the (possibly public) check message, so it does not
use ``OwnedView``: anyone may press it, and ``RollService`` answers "not
yours" for everyone but the roller. Every press re-reads the roll; the
confirmation carries the roll's ``state_version`` and the interaction ID, so
a stale or replayed confirmation cannot charge Luck twice.
"""
from __future__ import annotations

import dataclasses
import logging
from typing import Optional, Sequence, Tuple
from weakref import WeakValueDictionary
from dataclasses import asdict

import discord

from apps.discord_bot.posts import announcer
from apps.discord_bot.posts.questions import QuestionView, QuestionModal
from apps.discord_bot.posts.post_gate import gate
from apps.discord_bot.play.rolls.check_post import _talents, campaign_name, roll_embed
from apps.discord_bot.posts.replies import _err, _lang, _reply

from cocbot.rolls.outcome import outcome
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import CharacterError, NotFound
from cocbot.db.connection import get_conn
from cocbot.i18n import label, localize, render
from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
from cocbot.rolls.service import Roll, RollService
from cocbot.ui.roll_text import luck_prompt, actor_name, casting_failure
from cocbot.pulp.roll_talents import RollTalentService, RollStored
from cocbot.ui.pulp_text import apply_button_label
from cocbot.pulp.psychoanalysis import as_psy, offer_failure, recorded_patient
from cocbot.campaigns.sanity_loss import can_offer, standing_loss
from cocbot.rolls.push import can_push, refusal, PUSH_LINE_MAX, push
from cocbot.rolls.improvement import offer as offer_tick
from cocbot.combat_damage import damage_choices
from cocbot.combat import damage_rolled
from cocbot.pulp.insane_failures import damage_due
from cocbot.combat_luck import on_a_post, after_spend
from cocbot.campaigns.sanity_day import int_record, int_resettle
from cocbot.rolls.luck_pow import available
from cocbot.campaigns import wounds
from cocbot.pulp import judged, psychic, judged as J
from cocbot.db import repo_investigators
from cocbot.pulp.psychic import CON
from cocbot.rulesets import PULP
from cocbot.campaigns.standing import roll_campaign     # never a campaign roll

log = logging.getLogger(__name__)


# Discord owns a live view. After restart there may be no editable original,
# even though the roll itself is public.
_public_rolls = WeakValueDictionary()


def public_post(db_path, roll, message=None):
    if roll.private:
        return None
    if message is not None and not getattr(getattr(message, "flags", None), "ephemeral", False):
        return message
    live = _public_rolls.get((db_path, roll.id))
    return live.message if live else None


def roll_view(db_path: str, roll: Roll, display_name: str, lang: str, *, recovery=False) -> Optional["LuckButtonView"]:
    """The view for a roll message: the Luck button when Luck can be spent, and one button per talent part that
    can be applied to the roll now; None when there is neither."""
    from apps.discord_bot.play.combat.fumbles import fumble_cost, offer_fumble
    from apps.discord_bot.play.wounds.heal_views import offer_heal
    from apps.discord_bot.play.wounds.pulp_psychic import offer_psychic
    from apps.discord_bot.play.sanity.psychoanalysis_views import offer_psy_fumble, offer_treat
    with get_conn(db_path) as conn:
        push = can_push(RollService(conn), roll)     # a failed skill or characteristic check (judged too)
        # the next step on a Pulp hero's fumbled melee/firearms check, or a successful First Aid / Medicine
        fumble = fumble_cost(roll) if offer_fumble(conn, roll) else 0
        heal = offer_heal(conn, roll)
        from apps.discord_bot.play.wounds.fatal_first_aid import offer_fatal
        fatal = offer_fatal(conn, roll)               # First Aid or Medicine on a dying patient
        psychic = offer_psychic(conn, roll) or ""     # a psychic power's cost, paid once
        tick = offer_tick(conn, roll)                 # the improvement tick, for the roller
        treat, psyf = offer_treat(conn, roll), offer_psy_fumble(conn, roll)     # Psychoanalysis
        patient = recorded_patient(conn, as_psy(roll)) if treat and not recovery else None
        if patient is not None:
            patient_name = conn.execute("SELECT name FROM investigators WHERE investigator_id=?", (patient,)).fetchone()[0]
        failed_therapy = offer_failure(conn, roll)
        damage = damage_choices(conn, roll)
        if damage and damage_rolled(conn, roll.id):
            damage = []
        from apps.discord_bot.play.combat.pulp_run_views import controls
        run_buttons = controls(conn, roll, db_path, lang)
        n_damage = len(damage) + (3 if run_buttons else 0)
        injury = damage_due(conn, roll)
        casting = (casting_failure(roll) and roll.campaign_id is not None and roll.investigator_id is not None
                   and not roll.private and not recovery)
        eligible, display = _talents(conn, roll, int(push) + int(bool(fumble)) + int(heal) + int(fatal)
                                     + int(bool(psychic)) + int(tick) + int(treat) + int(psyf or failed_therapy)
                                     + n_damage + bool(injury) + int(casting))
        if eligible and on_a_post(conn, roll):      # its Luck is spent from the post it is in
            eligible = False
        sanity = can_offer(conn, roll)          # a participant's Sanity check, its loss not yet entered
        recorded = sanity and standing_loss(conn, roll.id) is not None
        shock = roll.subject_key == "INT" and int_record(conn, roll) is not None
        from apps.discord_bot.play.sanity.pulp_table_next import offer_bout
        bout = offer_bout(conn, roll)           # a declared insane talent failed, a bout due
        pow_check = available(conn, roll)
    if recovery:
        if not (fatal or injury or failed_therapy or psyf or bout or run_buttons or pow_check):
            return None
        eligible = sanity = push = heal = tick = treat = False
        fumble, psychic, damage = 0, "", ()
        display = dataclasses.replace(display, buttons=())
    if (not eligible and not display.buttons and not sanity and not push and not fumble and not heal and not bout
            and not psychic and not tick and not treat and not psyf and not failed_therapy
            and not damage and not fatal and not run_buttons and not injury and not pow_check and not casting):
        return None
    view = LuckButtonView(db_path, roll, display_name, lang, luck=eligible, applies=display.buttons, sanity=sanity,
                          push=push, fumble=fumble, heal=heal, bout=bout, psychic=psychic, tick=tick, treat=treat,
                          psy_fumble=psyf, damage=damage, fatal=fatal, injury=injury)
    view.recovery = recovery
    if recorded and view.sanity_button:
        # Keep the Keeper's route to re-entry after a History reversal.
        view.sanity_button.label = label("tr2_loss_receipt", lang, 80)
        view.sanity_button.style = discord.ButtonStyle.secondary
    if shock and view.push_button:
        view.push_button.style = discord.ButtonStyle.secondary
    if casting:
        from apps.discord_bot.play.sanity.pulp_table_next import casting_button
        view.add_item(casting_button(db_path, roll, lang))
    if pow_check:
        from apps.discord_bot.play.rolls.improvement_views import pow_button
        view.pow_button = pow_button(db_path, roll.id, lang, roll.private)
        view.add_item(view.pow_button)
    if patient is not None:
        view.recorded_patient = patient
        from apps.discord_bot.posts.questions import Decision
        Decision(view.treat_button).ask(db_path, "therapy.recorded", "opener", amounts=("san",), user=roll.user_id, roll=roll.id,
                                        campaign=roll.campaign_id, investigator=patient)
        view.treat_button.label = label("fx18q_treat", lang, 80, name=patient_name)
    if failed_therapy:
        from apps.discord_bot.play.sanity.psychoanalysis_views import press_psy_fumble
        view.therapy_button = discord.ui.Button(label=label("fx17w_month", lang, 80))

        async def record(interaction):
            caller = _lang(db_path, interaction.user.id, getattr(interaction, "locale", None))
            await press_psy_fumble(view, interaction, caller, failed=True)
        view.therapy_button.callback = record
        view.add_item(view.therapy_button)
    if run_buttons:
        run_buttons(view)
    return view


def settle_change(tx, interaction, db, roll, how, lang, reduce):
    """Everything that follows a changed roll, before its transaction commits."""
    from apps.discord_bot.play.wounds.wound_views import actor_lang
    user = interaction.user.id
    undone = judged.undo(CampaignService(tx), roll, user, how)
    intelligence = int_resettle(tx, roll, user, lang)
    recovery = wounds.luck_resettle(tx, roll, user, actor_lang(db, interaction))
    code = {judged.PUSH: "b15j_ps_reason_push", judged.LUCK: "b14l_ps_reason",
            judged.TALENT: "con1b_talent_cost"}[how]
    payment = psychic.luck_resettle(tx, user, interaction.guild_id, getattr(interaction, "channel_id", None),
                                    roll, reason=render(code, lang, id=roll.id), reduce=reduce)
    combat = after_spend(tx, roll, user) if how != judged.PUSH else {}
    return undone, intelligence, recovery, payment, combat


class LuckButtonView(QuestionView):
    """Attached to a check result whose roll can take Luck, or have a talent applied to it."""

    def __init__(self, db_path: str, roll: Roll, display_name: str, lang: str, extra_lines: Sequence[str] = (), *,
                 luck: bool = True, applies: Sequence = (), sanity: bool = False, push: bool = False,
                 fumble: int = 0, heal: bool = False, bout: bool = False, psychic: str = "", tick: bool = False,
                 treat: bool = False, psy_fumble: bool = False, damage: Sequence = (), fatal: bool = False, injury=None):
        super().__init__(timeout=LUCK_WINDOW_SECONDS)
        self.db_path, self.roll_id, self.display_name, self.lang = db_path, roll.id, display_name, lang
        self.extra_lines: Tuple[str, ...] = tuple(extra_lines)
        self.private = roll.private
        self.message = None         # the public message it is on (post_views.hold): its buttons go when time is up
        self.luck_button: Optional[discord.ui.Button] = None
        self.push_button: Optional[discord.ui.Button] = None
        if push:                    # the roller pushes a failed check (PushModal)
            self.push_button = discord.ui.Button(label=label("push_button", lang, 80), emoji="💪",
                                                 style=discord.ButtonStyle.primary)
            self.push_button.callback = self._push  # type: ignore[assignment]
            self.add_item(self.push_button)
        if luck:
            # The deadline leaves with the offer, even when a restart strips only the controls.
            code = ("tr1_luck_heal" if heal else "sfb_luck_hit" if damage else
                    "sfb_luck_retry" if not outcome(roll).passed else "luck_button")
            self.luck_button = discord.ui.Button(label=label(code, lang, 80), emoji="🍀",
                                                 style=discord.ButtonStyle.secondary)
            self.luck_button.callback = self._open  # type: ignore[assignment]
            self.add_item(self.luck_button)
        self.apply_buttons = []
        if applies:
            for choice in applies:
                b = discord.ui.Button(label=apply_button_label(choice, lang), emoji="✋",
                                      style=discord.ButtonStyle.primary)
                from apps.discord_bot.posts.questions import Decision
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
            self.add_item(self.sanity_button)
        self.fumble_button: Optional[discord.ui.Button] = None
        self.heal_button: Optional[discord.ui.Button] = None
        if fumble:                  # /pulp shrug_fumble for this roll (apps/discord_bot/play/combat/fumbles.py)
            self.fumble_button = discord.ui.Button(label=label("nb_btn_fumble", lang, 80, cost=fumble), emoji="🍀",
                                                   style=discord.ButtonStyle.primary)
            self.fumble_button.callback = self._next("fumble")  # type: ignore[assignment]
            self.add_item(self.fumble_button)
        if heal:                    # the healing /pulp heal gives for this roll
            self.heal_button = discord.ui.Button(label=label("nb_btn_heal", lang, 80), emoji="🩹",
                                                 style=discord.ButtonStyle.success)
            self.heal_button.callback = self._next("heal")  # type: ignore[assignment]
            self.add_item(self.heal_button)
            if roll.luck_scope == "personal":
                from apps.discord_bot.posts.questions import Decision
                with get_conn(db_path) as conn:
                    inv = repo_investigators.get(conn, roll.investigator_id)
                if inv:
                    Decision(self.heal_button).ask(db_path, "personal.heal", "opener", user=roll.user_id,
                        roll=roll.id, investigator=inv.id, amounts={"hp": inv.hp},
                        data=dict(version=roll.state_version))
        self.psychic_button: Optional[discord.ui.Button] = None
        if psychic:                 # the power's magic-point cost (apps/discord_bot/play/wounds/pulp_psychic.py)
            from apps.discord_bot.play.wounds.pulp_psychic import psychic_label
            self.psychic_button = discord.ui.Button(label=psychic_label(psychic, lang), emoji="🔮",
                                                    style=discord.ButtonStyle.primary)
            self.psychic_button.callback = self._next("psychic")  # type: ignore[assignment]
            self.add_item(self.psychic_button)
            from apps.discord_bot.posts.questions import Decision
            if psychic != CON:
                Decision(self.psychic_button).ask(db_path, "psychic.pay", "opener", amounts=("mp",), user=roll.user_id,
                    campaign=roll.campaign_id, investigator=roll.investigator_id, roll=roll.id, data=dict(charge=psychic))
        self.tick_button: Optional[discord.ui.Button] = None
        if tick:                    # the roller ticks the skill (apps/discord_bot/play/rolls/improvement_views.py)
            from apps.discord_bot.play.rolls.improvement_views import tick_button
            self.tick_button = tick_button(db_path, roll, lang, cost_pending=bool(psychic))
            self.tick_button.callback = self._tick  # type: ignore[assignment]
            self.add_item(self.tick_button)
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
        if bout:                    # the Keeper rolls the bout (apps/discord_bot/play/sanity/pulp_table_next.py)
            from apps.discord_bot.play.sanity.pulp_table_next import BOUT_TABLES
            for key in BOUT_TABLES:
                b = discord.ui.Button(label=label(f"nt_btn_{key}", lang, 80), emoji="🌀",
                                      style=discord.ButtonStyle.danger)
                b.callback = self._bout(key)  # type: ignore[assignment]
                self.bout_buttons.append(b)
                self.add_item(b)
        if self.bout_buttons:
            from apps.discord_bot.posts.questions import Decision
            self.bout_decision = Decision(*self.bout_buttons).ask(db_path, "roll.bout", "keeper",
                                 roll=roll.id, campaign=roll.campaign_id, investigator=roll.investigator_id)
        self.damage_buttons = []
        if injury:
            from apps.discord_bot.play.sanity.pulp_failures import injury_button
            self.add_item(injury_button(self, roll, injury))
        if damage:                  # Roll damage, the weapon picked (apps/discord_bot/play/combat/damage_views.py)
            from apps.discord_bot.play.combat.damage_views import add_damage_buttons
            add_damage_buttons(self, db_path, roll, lang, damage)
        # every button here acts only while the roll's campaign is active and its investigator
        # still plays in it (cocbot/campaigns/standing.py)
        about = (roll_campaign(roll), roll.investigator_id)
        gate(self, db_path, lambda: about)

    async def on_timeout(self) -> None:
        from apps.discord_bot.posts.post_views import drop_buttons
        await drop_buttons(self)

    async def _tick(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.play.rolls.improvement_views import press_tick
        await press_tick(self, interaction)

    def _bout(self, key: str):
        async def cb(interaction: discord.Interaction) -> None:
            from apps.discord_bot.play.sanity.pulp_table_next import press_bout
            await press_bout(self, interaction, _lang(self.db_path, interaction.user.id,
                                                      getattr(interaction, "locale", None)), key)
        return cb

    def _next(self, which: str):
        async def cb(interaction: discord.Interaction) -> None:
            from apps.discord_bot.play.combat.fumbles import press_fumble
            from apps.discord_bot.play.wounds.heal_views import press_heal
            from apps.discord_bot.play.wounds.pulp_psychic import press_psychic
            from apps.discord_bot.play.sanity.psychoanalysis_views import press_psy_fumble, press_treat
            from apps.discord_bot.play.wounds.fatal_first_aid import press_fatal
            lang = _lang(self.db_path, interaction.user.id, getattr(interaction, "locale", None))
            if which == "treat" and self.recorded_patient is not None:
                from apps.discord_bot.play.sanity.psychoanalysis_views import treat_recorded
                return await treat_recorded(self, interaction, lang, self.recorded_patient)
            press = {"fumble": press_fumble, "heal": press_heal, "psychic": press_psychic, "treat": press_treat,
                     "psy_fumble": press_psy_fumble, "fatal": press_fatal}[which]
            await press(self, interaction, lang)
        return cb

    async def _push(self, interaction: discord.Interaction) -> None:
        """The roller's Push opens the form; anyone else, or a roll that can no longer be pushed, is told
        privately. The form's submission decides again (cocbot/rolls/push.py)."""
        lang = _lang(self.db_path, interaction.user.id, getattr(interaction, "locale", None))
        try:
            with get_conn(self.db_path) as conn:
                svc = RollService(conn)
                roll = svc.get(interaction.user.id, self.roll_id)
                why = refusal(svc, roll)
        except NotFound:
            await _reply(interaction, f"⚠️ {render('push_not_yours', lang)}")
            return
        except CharacterError as e:
            await _reply(interaction, _err(e, lang))
            return
        if why is not None:
            await _reply(interaction, f"⚠️ {localize(why, lang)}")
            return
        source = None if getattr(self, "recovery", False) else getattr(interaction, "message", None)
        await interaction.response.send_modal(PushModal(self, lang, public_post(self.db_path, roll, source)))

    async def _sanity(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.play.sanity.sanity_loss_views import press_loss

        def refresh():
            with get_conn(self.db_path) as conn:
                roll = RollService(conn)._get(self.roll_id)
            return roll_view(self.db_path, roll, self.display_name, self.lang) if roll is not None else None
        await press_loss(interaction, self.db_path, self.roll_id, refresh)

    def _apply(self, choice, question):
        """A talent part applied after the roll: the service writes a new roll; the message shows
        it, with a rebuilt view. Only the roller may press (the service answers "not found" to anyone else)."""
        async def cb(interaction: discord.Interaction) -> None:
            lang = _lang(self.db_path, interaction.user.id, getattr(interaction, "locale", None))
            from apps.discord_bot.play.wounds.pulp_psychic import with_cost
            def write(tx, reduce):
                out = RollTalentService(tx).apply(interaction.user.id, self.roll_id, choice.talent_key,
                                                  choice.part_id, choice.effect, request_id=interaction.id)
                return out, settle_change(tx, interaction, self.db_path, out.roll, judged.TALENT, lang, reduce)

            async def post(interaction, written, note):
                out, (undone, int_now, rec, psy, _) = written
                new = out.roll
                embed = roll_embed(self.db_path, new, self.display_name, self.lang, self.extra_lines)
                view = roll_view(self.db_path, new, self.display_name, self.lang)
                # Preserve the description of a push through a replacement.
                message = getattr(interaction, "message", None)
                content = (getattr(message, "content", None) or None) if new.attempt == "pushed" else None
                if out.tick_withdrawn:
                    from apps.discord_bot.play.rolls.improvement_views import withdrawn_line
                    content = "\n".join(x for x in (content, withdrawn_line(self.db_path, out.tick_withdrawn, self.lang))
                                        if x)
                if note:
                    content = "\n".join(filter(None, (content, note)))
                changes = announcer.Receipt(message=message, fields={"weapon_ammo", "weapon_loaded_one", "tick"})
                if not new.private:
                    changes.attach(embed)
                await interaction.response.edit_message(content=content, embed=embed, view=view,
                                                        allowed_mentions=discord.AllowedMentions.none())
                if not new.private:
                    changes.claim(attack=f"roll:{new.id}")
                from apps.discord_bot.play.rolls.undone import post_undone
                from apps.discord_bot.posts.post_views import hold
                hold(view, message)
                self.stop()
                await post_undone(interaction, self.db_path, undone, lang, private=bool(new.private))
                from apps.discord_bot.play.wounds.pulp_psychic import post_psychic_luck
                from apps.discord_bot.play.wounds.wound_views import post_recovery_luck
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
            except NotFound:
                await _reply(interaction, f"⚠️ {render('rt_apply_not_yours', lang)}")
                return
            except CharacterError as e:
                await _reply(interaction, _err(e, lang))
                return
            except RollStored:
                log.exception("Could not read back the replacement. Transaction rolled back.")
                await _reply(interaction, render("pulp_changed", lang))
        return cb

    async def _open(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.play.rolls.luck_views import LuckConfirmView, settled_reply
        lang = _lang(self.db_path, interaction.user.id, getattr(interaction, "locale", None))
        try:
            with get_conn(self.db_path) as conn:
                status = RollService(conn).luck_status(interaction.user.id, self.roll_id)
                name = campaign_name(conn, status.roll)
                from cocbot.combat_luck import on_a_post
                posted = on_a_post(conn, status.roll)       # Luck from the post it is in
                from cocbot.combat_damage import damage_choices
                damage = bool(damage_choices(conn, status.roll))     # Luck first, then damage
        except NotFound:
            await _reply(interaction, f"⚠️ {render('luck_not_yours', lang)}")
            return
        except CharacterError as e:
            await _reply(interaction, _err(e, lang))
            return
        if posted and status.eligible:
            await _reply(interaction, f"⚠️ {render('fx15l_luck_from_post', lang)}")
            return
        if not status.eligible:
            if status.reason == "luck_already_spent":
                await settled_reply(interaction, self.db_path, self.roll_id, lang, self.display_name,
                                    f"⚠️ {render(status.reason, lang)}")
                return
            await _reply(interaction, f"⚠️ {render(status.reason, lang)}")
            return
        source = None if getattr(self, "recovery", False) else getattr(interaction, "message", None)
        view = LuckConfirmView(self.db_path, status, self.display_name, lang,
                               public_message=public_post(self.db_path, status.roll, source),
                               extra_lines=self.extra_lines)
        prompt = luck_prompt(status, lang, name) + ("\n" + render("cb_luck_before_damage", lang) if damage else "")
        embed = discord.Embed(description=prompt[:4000], color=discord.Color.green())
        if self.private:
            await interaction.response.edit_message(content=None, embed=embed, view=view)
        else:
            await interaction.response.send_message(embed=embed, view=view, ephemeral=True)


class PushModal(QuestionModal):
    """The one line saying what the investigator does to push the roll. On submit the pushed roll is posted
    with the line (privately for a private roll), and the first roll's message loses its Push and Luck buttons."""

    def __init__(self, parent: LuckButtonView, lang: str, roll_message=None):
        super().__init__(title=label("push_modal_title", lang, 45, id=parent.roll_id))
        self.parent, self.lang, self.roll_message = parent, lang, roll_message
        with get_conn(parent.db_path) as conn:
            roll = RollService(conn)._get(parent.roll_id)
        from apps.discord_bot.play.wounds.fatal_first_aid import first_aid_roll
        field = "tr1_push_aid" if first_aid_roll(roll) is not None else "push_field"
        self.line = self.add_text(label(field, lang, 45), required=True, style=discord.TextStyle.paragraph,
                                  placeholder=label("tr1_push_action", lang, 100), max_length=PUSH_LINE_MAX)
        self.ask(parent.db_path, "push", "opener", roll=roll.id, campaign=roll.campaign_id,
                 user=roll.user_id, investigator=roll.investigator_id, data=dict(version=roll.state_version))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.play.wounds.pulp_psychic import with_cost
        p, lang = self.parent, self.lang
        line = getattr(self, "submitted", self.line.value)

        def write(tx, reduce):
            out = push(RollService(tx), interaction.user.id, p.roll_id, str(line))
            return out, settle_change(tx, interaction, p.db_path, out.roll, J.PUSH, p.lang, reduce)

        async def post(interaction, written, note):
            out, (undone, int_now, rec, psy, _) = written
            new, first = out.roll, out.first
            who = actor_name(new, interaction.user.display_name)
            # the player's line once, after the heading in every language shown
            content = f'{render("push_post", p.lang, who=who, id=first.id)} {" ".join(str(line).split())}'
            if note:
                content += "\n" + note
            kwargs = {"content": content[:2000], "embed": roll_embed(p.db_path, new, p.display_name, p.lang, p.extra_lines),
                      "allowed_mentions": discord.AllowedMentions.none()}
            view = roll_view(p.db_path, new, p.display_name, p.lang)
            if view is not None:
                kwargs["view"] = view
            if new.private:
                kwargs["ephemeral"] = True
            from apps.discord_bot.posts.post_views import hold
            changes = announcer.Receipt()
            if not new.private:
                changes.attach(kwargs["embed"])
            hold(view, await interaction.response.send_message(**kwargs))
            if not new.private:
                changes.claim(attack=f"roll:{new.id}")
            if self.roll_message is not None and not first.private:
                p.stop()
                try:                                    # the first roll's message: no Push, no Luck; says where it went
                    first_view = roll_view(p.db_path, first, p.display_name, p.lang)
                    await self.roll_message.edit(content=None,
                                                 embed=roll_embed(p.db_path, first, p.display_name, p.lang, p.extra_lines),
                                                 view=first_view)
                    hold(first_view, self.roll_message)
                except discord.HTTPException:           # pragma: no cover - message gone
                    log.warning("Could not update roll %s after it was pushed", first.id)
            from apps.discord_bot.play.rolls.undone import post_undone
            from apps.discord_bot.play.wounds.pulp_psychic import post_psychic_luck
            from apps.discord_bot.play.wounds.wound_views import post_recovery_luck
            await post_undone(interaction, p.db_path, undone, p.lang, private=bool(new.private))
            await post_recovery_luck(interaction, rec, p.lang, pushed=True)
            await post_psychic_luck(interaction, p.db_path, psy, new, p.lang, pushed=True)
            from apps.discord_bot.play.sanity.sanity_day_views import post_int_after
            await post_int_after(interaction, p.db_path, int_now, new, p.lang)


        try:
            await with_cost(p.db_path, interaction, lang, p.roll_id, write, post, retry=True, question=self, answer="push", line=str(line))
        except NotFound:
            await _reply(interaction, f"⚠️ {render('push_not_yours', lang)}")
            return
        except CharacterError as e:
            await _reply(interaction, _err(e, lang))
            return


__all__ = ["LuckButtonView", "roll_view"]
