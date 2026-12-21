"""Discord UI for stored rolls: the result embed, the Spend Luck flow and `/rolls`.

The Luck button sits on the (possibly public) check message, so it does not
use ``OwnedView``: anyone may press it, and ``RollService`` answers "not
yours" for everyone but the roller. Every press re-reads the roll; the
confirmation carries the roll's ``state_version`` and the interaction ID, so
a stale or replayed confirmation cannot charge Luck twice.
"""
from __future__ import annotations

import asyncio
import dataclasses
import logging
from dataclasses import dataclass
from time import monotonic
from typing import Optional, Sequence, Tuple
from weakref import WeakValueDictionary

import discord

from apps.discord_bot import announcer

from apps.discord_bot.questions import Question, QuestionView, QuestionModal, restoring

from cocbot.rolls.outcome import outcome
from cocbot.campaigns.checks import rules_note
from cocbot.campaigns.service import CampaignService
from cocbot.characters.check_target import CheckTargetError
from cocbot.characters.service import CharacterError, InvalidState, NotFound
from cocbot.db.connection import get_conn
from cocbot.i18n import label, localize, render
from cocbot.rolls.rules import LUCK_WINDOW_SECONDS, luck_kind_reason
from cocbot.rolls.service import LuckStatus, Roll, RollService
from cocbot.ui.check_embed_old import CheckEmbedInput, build_check_embed_old
from cocbot.ui.roll_text import detail_fields, difficulty_name, luck_prompt, recent_line, result_lines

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


def _lang(db_path: str, user_id: int, locale=None) -> str:
    from cocbot.preferences import get_language
    with get_conn(db_path) as conn:
        return get_language(conn, user_id, locale)


def _err(err: Exception, lang: str) -> str:
    if isinstance(err, CharacterError):
        payload = err.args[0] if err.args else str(err)
        return f"⚠️ {localize(payload, lang)}"
    log.exception("Unhandled error in roll UI", exc_info=err)
    return "⚠️ Something went wrong. Please try again."


async def _reply(interaction: discord.Interaction, text: str) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(text, ephemeral=True)
    else:
        await interaction.response.send_message(text, ephemeral=True)


def campaign_name(conn, roll: Roll) -> Optional[str]:
    if roll.campaign_id is None:
        return None
    camp = CampaignService(conn)._campaign(roll.campaign_id)
    return camp.name if camp else None


def outsider_line(conn, roll: Roll, display_name: str, lang: str) -> Optional[str]:
    """A check in a campaign's channel by someone who neither plays in it nor keeps it (never joined, a
    request pending, removed, left) is not a campaign roll: one line saying so and how to join (or that the request
    waits for the Keeper); None for everyone else. The roll stores no Luck scope for exactly these and the Keepers."""
    if roll.campaign_id is None or roll.luck_scope != "none":
        return None
    from cocbot.campaigns.service import KEEPER_ROLES
    svc = CampaignService(conn)
    camp = svc._campaign(roll.campaign_id)
    if camp is None or svc.role_of(camp.id, roll.user_id) in KEEPER_ROLES:
        return None
    member = svc._member(camp.id, roll.user_id)
    # the hint (how to join, or the waiting request) only while it is still true when drawn
    if svc._active_participant_of_user(camp.id, roll.user_id) is not None:
        code = "un_check_outsider_was"
    elif member is not None and member.status == "requested":
        code = "un_check_pending"
    else:
        code = "un_check_outsider"
    return render(code, lang, name=roll.investigator_name or display_name, campaign=camp.name)


def _talents(conn, roll: Roll, push: int = 0):
    """(Luck eligible now, the roll's TalentDisplay): the talent rows of its chain and the parts that get a
    button. roll_embed and roll_view both ask here, so the lines and the buttons agree. ``push``
    keeps places for the Push and next-step buttons (a count)."""
    from cocbot.pulp.roll_talents import MAX_COMPONENTS, RollTalentService
    svc = RollService(conn)
    eligible = svc.luck_status(roll.user_id, roll.id).eligible
    return eligible, RollTalentService(conn).display(roll, luck_eligible=eligible,
                                                     room=MAX_COMPONENTS - int(push))


def roll_embed(db_path: str, roll: Roll, display_name: str, lang: str,
               extra_lines: Sequence[str] = (), buttons: bool = True, show_conditions: bool = True) -> discord.Embed:
    """The check result, built only from the stored roll and its talent rows (so it looks the same before and
    after Luck). ``extra_lines`` are shown after the talent lines. ``buttons=False``: a message with no talent
    buttons (the Keeper's concealed check), so no line says to press one."""
    from cocbot.ui.pulp_text import roll_talent_lines
    from cocbot.ui.roll_text import actor_name
    from cocbot.rolls.combined import shown_numbers
    with get_conn(db_path) as conn:
        name = campaign_name(conn, roll)
        outside = outsider_line(conn, roll, display_name, lang)
        _, display = _talents(conn, roll)
        from apps.discord_bot.pulp_next import result_lines as next_lines
        steps = next_lines(conn, roll, lang)                  # a next step taken on the roll
        from apps.discord_bot.pulp_next import consequence_title
        heading = consequence_title(conn, roll, lang)
        one_lines = natural_one_lines(roll, lang, conn)
        from cocbot.pulp.table_effects import bout_done
        bout = roll.campaign_id is not None and bout_done(conn, roll.id)
        from apps.discord_bot.improvement_views import tick_line
        ticked = tick_line(conn, roll, lang)                  # the skill is ticked for improvement
        if ticked:
            steps = steps + [ticked]
        from apps.discord_bot.combat_views import result_lines as combat_lines
        ammo = announcer.earlier_ammo(conn, f"roll:{roll.id}") if not roll.private else ""
        combat = combat_lines(conn, roll, lang)
        result = outcome(roll)
        if not result.malfunction:
            steps += combat
        from cocbot.pulp.augment import lines as augment_lines
        steps = steps + augment_lines(conn, roll, lang)       # an augmented use, compared twice
        from cocbot.rolls.combined import dice_line, lines as combined_lines, title as combined_title
        from apps.discord_bot.improvement_views import missed_ticks
        from cocbot.campaigns.concealed import concealed_campaign
        if buttons or concealed_campaign(conn, roll.id) is None:
            steps += missed_ticks(conn, roll, lang)
        from cocbot.pulp.psychoanalysis import as_psy
        psy = as_psy(roll) if roll.rules.ruleset == "pulp" and not roll.replaced_by else None
        if psy and outcome(psy).passed:
            steps.append(render("fx18z_psy", lang))
        from cocbot.campaigns.sanity_bouts import trigger_line
        reminder = trigger_line(conn, lang, roll) if show_conditions else ""
        from apps.discord_bot.pulp_failures import result_line
        failure = result_line(conn, roll, lang) if display.rows else None
    if not buttons:
        display = dataclasses.replace(display, buttons=(), overflow=frozenset())
    if outside is not None:              # no campaign label, no Luck footer
        name = None
    talent_lines = roll_talent_lines(display, roll, lang, bout_done=bout, consequence_line=failure)
    actor = actor_name(roll, display_name)
    candidates = roll.dice.get("candidates") if roll.bonus_penalty else None
    inp = CheckEmbedInput(
        actor_name=actor,
        skill_name_display=roll.subject_label if roll.combined is None else combined_title(roll),
        combined_lines=[dice_line(roll, lang), *combined_lines(roll, lang)] if roll.combined else (),
        skill_value=roll.target,
        rolled=roll.natural,
        effective=shown_numbers(roll) if roll.luck_spent else None,
        bp_dice=abs(roll.bonus_penalty),
        bp_mode="bonus" if roll.bonus_penalty > 0 else "penalty" if roll.bonus_penalty < 0 else None,
        bp_candidates=candidates,
        base_value=roll.base_value,
        rules=roll.rules.to_check_rules(),
        # an opposed roll takes no Luck, so its note does not name Luck spending
        context_note=(rules_note(name, roll.rules_version, roll.rules,
                                 luck=luck_kind_reason(roll.facts()) is None and roll.opposed_of is None, lang=lang)
                      if name else None),
        # A fumble keeps its heading even when a required difficulty was missed.
        level_override=result.level,
        extra_lines=([outside] if outside else []) + result_lines(roll, lang) + talent_lines + steps
        + one_lines + list(extra_lines),
        roll_id=roll.id,
        words=check_words(lang),
    )
    embed = build_check_embed_old(inp)
    if heading:
        embed.title = heading.replace("{title}", embed.title)[:256]
        embed.color = discord.Color.gold()
    if roll.subject_key == "SAN" and not result.passed:
        action = render("rs3_involuntary", lang)
        if action in embed.description:
            embed.description = action + "\n" + embed.description.replace("\n" + action, "", 1)
    if result.waiting:
        embed.title = f"{roll.subject_label} — {render('fx17b2_pending', lang)}"
        embed.color = discord.Color.gold()
    if reminder:
        if len(embed.description) + len(reminder) < 4096:
            embed.description += "\n" + reminder
        else:
            embed.add_field(name="\u200b", value=reminder, inline=False)
    if ammo and len(embed.description) + len(ammo) + 1 <= 4096 and len(embed) + len(ammo) < 6000:
        embed.description = ammo + "\n" + embed.description
    if result.malfunction:
        embed.description = "\n".join([*combat, embed.description])
    if roll.opposed_by:
        embed.title = label("po_answered_line", lang, 256, id=roll.opposed_by, skill=roll.subject_label)
        embed.color = discord.Color.light_grey()
    return embed


def check_words(lang: str):
    """The roll embed's words in the viewer's language (cocbot.ui.check_embed_old._WORDS); None for
    English, which is upstream's own text."""
    if lang == "en":
        return None
    from cocbot.ui.check_embed_old import _BAND_LABELS, _WORDS
    words = {k: render(f"b16p1_w_{k}", lang) for k in _WORDS}
    words.update({band: render(f"b16p1_band_{level.name}", lang) for level, band in _BAND_LABELS.items()})
    return words


def roll_view(db_path: str, roll: Roll, display_name: str, lang: str, *, recovery=False) -> Optional["LuckButtonView"]:
    """The view for a roll message: the Luck button when Luck can be spent, and one button per talent part that
    can be applied to the roll now; None when there is neither."""
    from apps.discord_bot.pulp_next import fumble_cost, offer_fumble, offer_heal, offer_psychic
    from apps.discord_bot.pulp_next import offer_psy_fumble, offer_treat
    from cocbot.campaigns.sanity_loss import can_offer, standing_loss
    from cocbot.rolls.push import can_push
    with get_conn(db_path) as conn:
        push = can_push(RollService(conn), roll)     # a failed skill or characteristic check (judged too)
        # the next step on a Pulp hero's fumbled melee/firearms check, or a successful First Aid / Medicine
        fumble = fumble_cost(roll) if offer_fumble(conn, roll) else 0
        heal = offer_heal(conn, roll)
        from apps.discord_bot.pulp_next import offer_fatal
        fatal = offer_fatal(conn, roll)               # First Aid or Medicine on a dying patient
        psychic = offer_psychic(conn, roll) or ""     # a psychic power's cost, paid once
        from cocbot.rolls.improvement import offer as offer_tick
        tick = offer_tick(conn, roll)                 # the improvement tick, for the roller
        treat, psyf = offer_treat(conn, roll), offer_psy_fumble(conn, roll)     # Psychoanalysis
        from cocbot.pulp.psychoanalysis import as_psy, offer_failure, recorded_patient
        patient = recorded_patient(conn, as_psy(roll)) if treat and not recovery else None
        if patient is not None:
            patient_name = conn.execute("SELECT name FROM investigators WHERE investigator_id=?", (patient,)).fetchone()[0]
        failed_therapy = offer_failure(conn, roll)
        from apps.discord_bot.combat_views import damage_choices
        from cocbot.combat import damage_rolled
        damage = damage_choices(conn, roll)
        if damage and damage_rolled(conn, roll.id):
            damage = []
        from apps.discord_bot.pulp_run_views import controls
        run_buttons = controls(conn, roll, db_path, lang)
        n_damage = len(damage) + (3 if run_buttons else 0)
        from cocbot.pulp.insane_failures import damage_due
        injury = damage_due(conn, roll)
        from cocbot.ui.roll_text import casting_failure
        casting = (casting_failure(roll) and roll.campaign_id is not None and roll.investigator_id is not None
                   and not roll.private and not recovery)
        eligible, display = _talents(conn, roll, int(push) + int(bool(fumble)) + int(heal) + int(fatal)
                                     + int(bool(psychic)) + int(tick) + int(treat) + int(psyf or failed_therapy)
                                     + n_damage + bool(injury) + int(casting))
        from cocbot.combat_luck import on_a_post
        if eligible and on_a_post(conn, roll):      # its Luck is spent from the post it is in
            eligible = False
        sanity = can_offer(conn, roll)          # a participant's Sanity check, its loss not yet entered
        recorded = sanity and standing_loss(conn, roll.id) is not None
        from cocbot.campaigns.sanity_day import int_record
        shock = roll.subject_key == "INT" and int_record(conn, roll) is not None
        from apps.discord_bot.pulp_table_next import offer_bout
        bout = offer_bout(conn, roll)           # a declared insane talent failed, a bout due
        from cocbot.rolls.luck_pow import available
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
        from apps.discord_bot.pulp_table_next import casting_button
        view.add_item(casting_button(db_path, roll, lang))
    if pow_check:
        from apps.discord_bot.improvement_views import pow_button
        view.pow_button = pow_button(db_path, roll.id, lang, roll.private)
        view.add_item(view.pow_button)
    if patient is not None:
        view.recorded_patient = patient
        from apps.discord_bot.questions import Decision
        Decision(view.treat_button).ask(db_path, "therapy.recorded", "opener", amounts=("san",), user=roll.user_id, roll=roll.id,
                                        campaign=roll.campaign_id, investigator=patient)
        view.treat_button.label = label("fx18q_treat", lang, 80, name=patient_name)
    if failed_therapy:
        from apps.discord_bot.pulp_next import press_psy_fumble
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
    from apps.discord_bot.wound_views import actor_lang
    from cocbot.campaigns import wounds
    from cocbot.campaigns.sanity_day import int_resettle
    from cocbot.campaigns.service import CampaignService
    from cocbot.combat_luck import after_spend
    from cocbot.pulp import judged, psychic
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
        self.message = None         # the public message it is on (pulp_next.hold): its buttons go when time is up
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
            from cocbot.ui.pulp_text import apply_button_label
            for choice in applies:
                b = discord.ui.Button(label=apply_button_label(choice, lang), emoji="✋",
                                      style=discord.ButtonStyle.primary)
                from dataclasses import asdict
                from apps.discord_bot.questions import Decision
                question = Decision(b).ask(db_path, "roll.effect", "opener", user=roll.user_id, roll=roll.id,
                    campaign=roll.campaign_id, investigator=roll.investigator_id, data=dict(choice=asdict(choice)))
                b.callback = self._apply(choice, question)  # type: ignore[assignment]
                self.apply_buttons.append(b)
                self.add_item(b)
        self.sanity_button: Optional[discord.ui.Button] = None
        if sanity:                  # the Keeper enters the loss (apps/discord_bot/sanity_loss_views.py)
            self.sanity_button = discord.ui.Button(label=label("rs3_btn_loss", lang, 80), emoji="🧠",
                                                   style=discord.ButtonStyle.danger)
            self.sanity_button.callback = self._sanity  # type: ignore[assignment]
            self.add_item(self.sanity_button)
        self.fumble_button: Optional[discord.ui.Button] = None
        self.heal_button: Optional[discord.ui.Button] = None
        if fumble:                  # /pulp shrug_fumble for this roll (apps/discord_bot/pulp_next.py)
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
                from apps.discord_bot.questions import Decision
                from cocbot.db import repo_investigators
                with get_conn(db_path) as conn:
                    inv = repo_investigators.get(conn, roll.investigator_id)
                if inv:
                    Decision(self.heal_button).ask(db_path, "personal.heal", "opener", user=roll.user_id,
                        roll=roll.id, investigator=inv.id, amounts={"hp": inv.hp},
                        data=dict(version=roll.state_version))
        self.psychic_button: Optional[discord.ui.Button] = None
        if psychic:                 # the power's magic-point cost (apps/discord_bot/pulp_next.py)
            from apps.discord_bot.pulp_next import psychic_label
            self.psychic_button = discord.ui.Button(label=psychic_label(psychic, lang), emoji="🔮",
                                                    style=discord.ButtonStyle.primary)
            self.psychic_button.callback = self._next("psychic")  # type: ignore[assignment]
            self.add_item(self.psychic_button)
            from apps.discord_bot.questions import Decision
            from cocbot.pulp.psychic import CON
            if psychic != CON:
                Decision(self.psychic_button).ask(db_path, "psychic.pay", "opener", amounts=("mp",), user=roll.user_id,
                    campaign=roll.campaign_id, investigator=roll.investigator_id, roll=roll.id, data=dict(charge=psychic))
        self.tick_button: Optional[discord.ui.Button] = None
        if tick:                    # the roller ticks the skill (apps/discord_bot/improvement_views.py)
            from apps.discord_bot.improvement_views import tick_button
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
            from apps.discord_bot.pulp_next import first_aid_roll
            from cocbot.rulesets import PULP
            code = "sw_w_btn_fatal" if roll.rules.ruleset == PULP and first_aid_roll(roll) else "fx17c2_name_patient"
            self.fatal_button = discord.ui.Button(label=label(code, lang, 80), emoji="💀",
                                                  style=discord.ButtonStyle.danger)
            self.fatal_button.callback = self._next("fatal")  # type: ignore[assignment]
            self.add_item(self.fatal_button)
        self.bout_buttons = []
        if bout:                    # the Keeper rolls the bout (apps/discord_bot/pulp_table_next.py)
            from apps.discord_bot.pulp_table_next import BOUT_TABLES
            for key in BOUT_TABLES:
                b = discord.ui.Button(label=label(f"nt_btn_{key}", lang, 80), emoji="🌀",
                                      style=discord.ButtonStyle.danger)
                b.callback = self._bout(key)  # type: ignore[assignment]
                self.bout_buttons.append(b)
                self.add_item(b)
        if self.bout_buttons:
            from apps.discord_bot.questions import Decision
            self.bout_decision = Decision(*self.bout_buttons).ask(db_path, "roll.bout", "keeper",
                                 roll=roll.id, campaign=roll.campaign_id, investigator=roll.investigator_id)
        self.damage_buttons = []
        if injury:
            from apps.discord_bot.pulp_failures import injury_button
            self.add_item(injury_button(self, roll, injury))
        if damage:                  # Roll damage, the weapon picked (apps/discord_bot/combat_views.py)
            from apps.discord_bot.combat_views import add_damage_buttons
            add_damage_buttons(self, db_path, roll, lang, damage)
        # every button here acts only while the roll's campaign is active and its investigator
        # still plays in it (cocbot/campaigns/standing.py)
        from apps.discord_bot.post_gate import gate
        from cocbot.campaigns.standing import roll_campaign     # never a campaign roll
        about = (roll_campaign(roll), roll.investigator_id)
        gate(self, db_path, lambda: about)

    async def on_timeout(self) -> None:
        from apps.discord_bot.pulp_next import drop_buttons
        await drop_buttons(self)

    async def _tick(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.improvement_views import press_tick
        await press_tick(self, interaction)

    def _bout(self, key: str):
        async def cb(interaction: discord.Interaction) -> None:
            from apps.discord_bot.pulp_table_next import press_bout
            await press_bout(self, interaction, _lang(self.db_path, interaction.user.id,
                                                      getattr(interaction, "locale", None)), key)
        return cb

    def _next(self, which: str):
        async def cb(interaction: discord.Interaction) -> None:
            from apps.discord_bot.pulp_next import press_fumble, press_heal, press_psy_fumble, press_psychic, press_treat
            from apps.discord_bot.pulp_next import press_fatal
            lang = _lang(self.db_path, interaction.user.id, getattr(interaction, "locale", None))
            if which == "treat" and self.recorded_patient is not None:
                from apps.discord_bot.pulp_next import treat_recorded
                return await treat_recorded(self, interaction, lang, self.recorded_patient)
            press = {"fumble": press_fumble, "heal": press_heal, "psychic": press_psychic, "treat": press_treat,
                     "psy_fumble": press_psy_fumble, "fatal": press_fatal}[which]
            await press(self, interaction, lang)
        return cb

    async def _push(self, interaction: discord.Interaction) -> None:
        """The roller's Push opens the form; anyone else, or a roll that can no longer be pushed, is told
        privately. The form's submission decides again (cocbot/rolls/push.py)."""
        from cocbot.rolls.push import refusal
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
        from apps.discord_bot.sanity_loss_views import press_loss

        def refresh():
            with get_conn(self.db_path) as conn:
                roll = RollService(conn)._get(self.roll_id)
            return roll_view(self.db_path, roll, self.display_name, self.lang) if roll is not None else None
        await press_loss(interaction, self.db_path, self.roll_id, refresh)

    def _apply(self, choice, question):
        """A talent part applied after the roll: the service writes a new roll; the message shows
        it, with a rebuilt view. Only the roller may press (the service answers "not found" to anyone else)."""
        async def cb(interaction: discord.Interaction) -> None:
            from cocbot.pulp.roll_talents import RollStored, RollTalentService
            lang = _lang(self.db_path, interaction.user.id, getattr(interaction, "locale", None))
            from apps.discord_bot.pulp_psychic import with_cost
            from cocbot.pulp import judged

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
                    from apps.discord_bot.improvement_views import withdrawn_line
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
                from apps.discord_bot.pulp_next import hold, post_undone
                hold(view, message)
                self.stop()
                await post_undone(interaction, self.db_path, undone, lang, private=bool(new.private))
                from apps.discord_bot.pulp_psychic import post_psychic_luck
                from apps.discord_bot.wound_views import post_recovery_luck
                from apps.discord_bot.sanity_day_views import post_int_after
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
        lang = _lang(self.db_path, interaction.user.id, getattr(interaction, "locale", None))
        try:
            with get_conn(self.db_path) as conn:
                status = RollService(conn).luck_status(interaction.user.id, self.roll_id)
                name = campaign_name(conn, status.roll)
                from cocbot.combat_luck import on_a_post
                posted = on_a_post(conn, status.roll)       # Luck from the post it is in
                from apps.discord_bot.combat_views import damage_choices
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
        from cocbot.rolls.push import PUSH_LINE_MAX
        super().__init__(title=label("push_modal_title", lang, 45, id=parent.roll_id))
        self.parent, self.lang, self.roll_message = parent, lang, roll_message
        with get_conn(parent.db_path) as conn:
            roll = RollService(conn)._get(parent.roll_id)
        from apps.discord_bot.pulp_next import first_aid_roll
        field = "tr1_push_aid" if first_aid_roll(roll) is not None else "push_field"
        self.line = self.add_text(label(field, lang, 45), required=True, style=discord.TextStyle.paragraph,
                                  placeholder=label("tr1_push_action", lang, 100), max_length=PUSH_LINE_MAX)
        self.ask(parent.db_path, "push", "opener", roll=roll.id, campaign=roll.campaign_id,
                 user=roll.user_id, investigator=roll.investigator_id, data=dict(version=roll.state_version))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        from cocbot.rolls.push import push
        from cocbot.pulp import judged as J
        from apps.discord_bot.pulp_psychic import with_cost
        p, lang = self.parent, self.lang
        line = getattr(self, "submitted", self.line.value)

        def write(tx, reduce):
            out = push(RollService(tx), interaction.user.id, p.roll_id, str(line))
            return out, settle_change(tx, interaction, p.db_path, out.roll, J.PUSH, p.lang, reduce)

        async def post(interaction, written, note):
            out, (undone, int_now, rec, psy, _) = written
            new, first = out.roll, out.first
            from cocbot.ui.roll_text import actor_name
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
            from apps.discord_bot.pulp_next import hold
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
            from apps.discord_bot.pulp_next import post_undone
            from apps.discord_bot.pulp_psychic import post_psychic_luck
            from apps.discord_bot.wound_views import post_recovery_luck
            await post_undone(interaction, p.db_path, undone, p.lang, private=bool(new.private))
            await post_recovery_luck(interaction, rec, p.lang, pushed=True)
            await post_psychic_luck(interaction, p.db_path, psy, new, p.lang, pushed=True)
            from apps.discord_bot.sanity_day_views import post_int_after
            await post_int_after(interaction, p.db_path, int_now, new, p.lang)


        try:
            await with_cost(p.db_path, interaction, lang, p.roll_id, write, post, retry=True, question=self, answer="push", line=str(line))
        except NotFound:
            await _reply(interaction, f"⚠️ {render('push_not_yours', lang)}")
            return
        except CharacterError as e:
            await _reply(interaction, _err(e, lang))
            return


def settled_already(db_path: str, roll_id: int, user_id: object, lang: str) -> Optional[str]:
    """The roller presses Luck again on a roll whose Luck was already spent (its confirmation may
    never have reached them): the spend as it stands, and that what follows from it was settled with it. None: no Luck
    was spent on it by this user."""
    with get_conn(db_path) as conn:
        ev = conn.execute("SELECT luck_before, luck_after FROM roll_events WHERE roll_id=? AND kind='luck_spent' AND "
                          "actor_user_id=? ORDER BY event_id DESC LIMIT 1", (int(roll_id), str(user_id))).fetchone()
        roll = RollService(conn)._get(int(roll_id)) if ev is not None else None
    if roll is None or not roll.luck_spent:
        return None
    from cocbot.rolls.combined import shown_numbers
    return render("fx14l_luck_settled", lang, id=roll.id, cost=roll.luck_spent, natural=shown_numbers(roll, True),
                  effective=shown_numbers(roll), level=render(f"lvl_{outcome(roll).rolled.name}", lang),
                  before=ev[0], after=ev[1])


async def settled_reply(interaction: discord.Interaction, db_path: str, roll_id: int, lang: str,
                        display_name: str, fallback: str) -> None:
    """The already-spent reply (settled_already) carries the buttons that follow from the settled
    result (Roll damage, ...), so a failed edit of the roll's post strands nothing; else the fallback words."""
    settled = settled_already(db_path, roll_id, interaction.user.id, lang)
    if settled is None:
        await _reply(interaction, fallback)
        return
    with get_conn(db_path) as conn:
        roll = RollService(conn)._get(int(roll_id))
    view = roll_view(db_path, roll, display_name, lang) if roll is not None else None
    if view is None:
        await _reply(interaction, settled)
    elif interaction.response.is_done():
        await interaction.followup.send(settled, view=view, ephemeral=True)
    else:
        await interaction.response.send_message(settled, view=view, ephemeral=True)


class LuckConfirmView(QuestionView):
    """Private confirmation: one button per reachable difficulty, plus Cancel."""

    def __init__(self, db_path: str, status: LuckStatus, display_name: str, lang: str,
                 public_message: Optional[discord.Message] = None, extra_lines: Sequence[str] = (), after=None):
        super().__init__(timeout=LUCK_WINDOW_SECONDS)
        self.db_path, self.display_name, self.lang = db_path, display_name, lang
        self.extra_lines: Tuple[str, ...] = tuple(extra_lines)
        # a roll posted inside another post (a side of an opposed roll, a shot of several, a volley):
        # after(interaction, roll, follow) redraws that post in place of the roll's own message
        self.after = after
        self.roll = status.roll
        self.owner = status.roll.user_id
        self.version = status.roll.state_version
        # The private price menu may outlive the public invitation and the process that sent it.
        # Its question can retain the original public ID without storing a second roll.
        self.starter_id = None
        if self.roll.opposed_of == self.roll.id and not self.roll.opposed_by:
            public_message = getattr(after, "starter_message", None) or public_message
            saved = restoring("luck")
            if saved:
                self.starter_id = saved["message_id"]
        self.public_message = public_message
        self.option_buttons = []
        for option in status.options:
            text = render("luck_option_short", lang, difficulty=difficulty_name(option.difficulty, lang),
                          cost=option.cost)
            b = discord.ui.Button(label=text[:80], style=discord.ButtonStyle.success, emoji="🍀")
            b.callback = self._spend(option.difficulty)  # type: ignore[assignment]
            self.option_buttons.append(b)
            self.add_item(b)
        from apps.discord_bot.post_gate import gate     # the options, not Cancel
        from cocbot.campaigns.standing import roll_campaign
        about = (roll_campaign(status.roll), status.roll.investigator_id)
        gate(self, db_path, lambda: about)
        self.cancel_button = discord.ui.Button(label=label("kp_btn_cancel", lang, 80))
        self.cancel_button.callback = self._cancel  # type: ignore[assignment]
        self.add_item(self.cancel_button)

        self.ask(db_path, "luck", "opener", roll=self.roll.id, campaign=about[0], investigator=about[1],
                 user=self.owner, amounts={"luck": status.current_luck},
                 data=dict(version=self.version, display=display_name, extra=list(extra_lines),
                           options=[(o.difficulty, o.cost) for o in status.options]),
                 message=getattr(public_message, "id", None))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if str(interaction.user.id) != self.owner:
            await _reply(interaction, f"⚠️ {render('luck_not_yours', self.lang)}")
            return False
        return True

    def _spend(self, difficulty: str):
        async def cb(interaction: discord.Interaction) -> None:
            from cocbot.pulp import judged as J
            from apps.discord_bot.pulp_psychic import with_cost
            user = interaction.user.id

            def write(tx, reduce):
                result = RollService(tx).spend_luck(user, self.roll.id, difficulty, request_id=interaction.id,
                                                    expected_version=self.version)
                return result, settle_change(tx, interaction, self.db_path, result.roll, J.LUCK, self.lang, reduce)

            async def post(interaction, written, note):
                result, (undone, int_now, rec, psy, follow) = written
                r = result.roll
                from cocbot.rolls.combined import shown_numbers
                done = render("luck_spent_done", self.lang, cost=r.luck_spent, natural=shown_numbers(r, True),
                              effective=shown_numbers(r), level=render(f"lvl_{outcome(r).rolled.name}", self.lang),
                              before=result.luck_before, after=result.luck_after)
                shown = dict(self.question_data["options"]).get(difficulty)
                if shown is not None and shown != r.luck_spent:
                    done += "\n" + render("con1c_price", self.lang, old=shown, new=r.luck_spent)
                if result.tick_withdrawn:            # the Luck cost this roll the tick it had set
                    from apps.discord_bot.improvement_views import withdrawn_line
                    done += "\n" + withdrawn_line(self.db_path, result.tick_withdrawn, self.lang)
                if note:
                    done += "\n" + note
                embed = roll_embed(self.db_path, r, self.display_name, self.lang, self.extra_lines)
                # the roll redrawn with the next-step buttons its new result earns (Heal, Pay the cost, ...)
                view = roll_view(self.db_path, r, self.display_name, self.lang)
                from apps.discord_bot.pulp_next import post_undone
                from apps.discord_bot.pulp_psychic import post_psychic_luck
                from apps.discord_bot.wound_views import post_recovery_luck
                private = r.private and self.after is None
                try:
                    if private:
                        await interaction.response.edit_message(content=done, embed=embed, view=view)
                    else:
                        await interaction.response.edit_message(content=done, embed=None, view=None)
                except discord.HTTPException:       # what was settled stands; pressing again shows it
                    log.warning("Could not confirm the Luck spent on roll %s", r.id)
                await post_undone(interaction, self.db_path, undone, self.lang, private=private)
                await post_recovery_luck(interaction, rec, self.lang)          # a week's recovery roll
                await post_psychic_luck(interaction, self.db_path, psy, r, self.lang)   # a psychic cost's CON
                from apps.discord_bot.sanity_day_views import post_int_after
                await post_int_after(interaction, self.db_path, int_now, r, self.lang)
                if self.after is not None:
                    partial = getattr(getattr(interaction, "channel", None), "get_partial_message", None)
                    if self.starter_id and partial and not r.opposed_by:
                        from apps.discord_bot.combat_luck_views import recovered_after
                        with get_conn(self.db_path) as conn:
                            after = recovered_after(RollService(conn), self.db_path, r, self.lang,
                                                    partial(int(self.starter_id)))
                    else:
                        after = self.after
                    await after(interaction, r, follow)
                    return
                if private:
                    return
                if self.public_message is not None:
                    try:
                        changes = announcer.Receipt(message=self.public_message)
                        changes.attach(embed)
                        await self.public_message.edit(content=None, embed=embed, view=view,
                                                       allowed_mentions=discord.AllowedMentions.none())
                        changes.claim()
                        from apps.discord_bot.pulp_next import hold
                        hold(view, self.public_message)
                        return
                    except discord.HTTPException:
                        log.warning("Could not update public roll message for roll %s", r.id)
                from apps.discord_bot.pulp_next import tell_luck_unseen
                from cocbot.ui.roll_text import actor_name
                await tell_luck_unseen(interaction, r, actor_name(r, self.display_name), self.lang, view)

            try:
                # Delivery of the very same interaction returns its receipt, without another settlement.
                with get_conn(self.db_path) as conn:
                    replay = conn.execute("SELECT 1 FROM roll_events WHERE request_id=? AND roll_id=?",
                                          (str(interaction.id), self.roll.id)).fetchone()
                    if replay:
                        receipt = RollService(conn).spend_luck(user, self.roll.id, difficulty, request_id=interaction.id)
                if replay:
                    if self.roll.opposed_of:
                        await _reply(interaction, settled_already(self.db_path, self.roll.id, user, self.lang)
                                     or render("luck_already_spent", self.lang))
                        return
                    await post(interaction, (receipt, (None, None, None, None, {})), "")
                    return
                await with_cost(self.db_path, interaction, self.lang, self.roll.id, write, post, retry=True,
                                question=self, answer=difficulty)
            except CharacterError as e:
                if self.after is None:                  # with the buttons the result earns
                    await settled_reply(interaction, self.db_path, self.roll.id, self.lang, self.display_name,
                                        _err(e, self.lang))
                    return
                await _reply(interaction, settled_already(self.db_path, self.roll.id, user, self.lang) or _err(e, self.lang))
                return
        return cb

    async def _cancel(self, interaction: discord.Interaction) -> None:
        try:
            with self.answering(interaction, "cancel", withdrawn=True):
                pass
        except CharacterError as e:
            await _reply(interaction, _err(e, self.lang))
            return
        cancelled = render("kp_cancelled", self.lang)
        # a roll inside another post (after) is not redrawn here with its own buttons: its post has
        # them (damage from a set or a comparison comes from that post only)
        if self.roll.private and self.after is None:
            with get_conn(self.db_path) as conn:
                roll = RollService(conn).get(interaction.user.id, self.roll.id)
            embed = roll_embed(self.db_path, roll, self.display_name, self.lang, self.extra_lines)
            await interaction.response.edit_message(
                content=cancelled, embed=embed, view=roll_view(self.db_path, roll, self.display_name, self.lang))
            return
        await interaction.response.edit_message(content=cancelled, embed=None, view=None)


# --- a Keeper picks the effect of a declared part, then the roller rolls ---------------------------

@dataclass(frozen=True)
class CheckArgs:
    """The options of one /check, kept so the request's roll buttons make the same roll later."""
    target_or_skill: str
    bonus_penalty: int = 0
    difficulty: str = "regular"
    talents: bool = True
    hidden: bool = False
    declare: Optional[str] = None
    range: Optional[str] = None             # normal | long | very_long | point_blank (a ranged check)
    bullets: int = 0                        # automatic fire (apps/discord_bot/combat_views.auto_fire)
    shots: int = 0                          # several shots in a round (combat_views.several_shots)
    weapon: Optional[str] = None            # /check weapon:, the weapon named up front
    pick: Optional[object] = None           # the weapon picked (cocbot.combat_pick.Pick)
    same_target: Optional[bool] = None      # a shotgun's two shots at one target (True) or two
    also: Optional[str] = None              # a combined roll's second subject (cocbot.rolls.combined)
    need: str = "both"                      # both must succeed, or either is enough
    dual: bool = False                      # one hand's attack under dual wielding (cocbot.combat_dual)
    prompted: bool = False                  # a party prompt's roll (never read as a loss's INT roll)
    targets: int = 1
    yards: int = 0
    volley: Optional[int] = None


class PickNeeded(Exception):
    """A weapon-skill roll whose weapon is not picked yet: nothing is rolled; the caller asks
    (apps/discord_bot/weapon_pick_views.py) and comes back with CheckArgs.pick set."""

    def __init__(self, plan):
        super().__init__("pick needed")
        self.plan = plan


def args_pick(conn, plan, args: CheckArgs, lang: str):
    """The weapon for this roll: the one picked, else the one /check weapon: names (refused in words
    when it names none that fits), else None for a roll that is not asked; raises PickNeeded for a weapon-skill roll
    by an investigator with neither. Under the dual-wielding option the roll is checked first and
    the weapon marked (cocbot.combat_dual)."""
    if getattr(args, "dual", False):
        from cocbot import combat_dual as DW
        DW.before_pick(conn, plan)
        return DW.after_pick(conn, plan, _args_pick(conn, plan, args, lang))
    return _args_pick(conn, plan, args, lang)


def _args_pick(conn, plan, args: CheckArgs, lang: str):
    from cocbot import combat_pick as P
    if args.pick is not None:
        P.check_era(plan, args.pick)
        return args.pick
    if args.weapon and str(args.weapon).strip():
        return P.resolve(conn, plan, str(args.weapon), lang)
    if P.needs(conn, plan):
        raise PickNeeded(plan)
    return None


class RequestGone(Exception):
    """The plan made at a request's roll press is not for the campaign or the investigator the request was
    made for (``code``: the reason told to the roller). Nothing is rolled."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class PickChanged(Exception):
    """Leave the request open and show the selection another copy saved."""


class PickWithdrawn(Exception):
    """The person whose pick stands is no longer a Keeper or assistant of the request's campaign at
    "Roll with it". Nothing is rolled."""


def regular_only(target) -> bool:
    """A Sanity or Luck roll is made against the current value, at Regular only (Keeper Rulebook p. 154;
    Investigator Handbook p. 220): a difficulty asked for it is dropped and the post says so."""
    from cocbot.rolls.rules import NO_DICE_SUBJECTS
    return getattr(target, "kind", None) == "characteristic" and str(getattr(target, "key", "")).upper() in NO_DICE_SUBJECTS


def natural_one_lines(roll, lang: str, conn=None) -> list:
    """A natural 01 on a Luck or Sanity roll carries one reminder of what the book gives for it
    (Keeper Rulebook pp. 179 and 419 for Luck, p. 169 for Sanity)."""
    if roll is None or roll.subject_kind != "characteristic" or int(roll.natural or 0) != 1:
        return []
    key = str(roll.subject_key).upper()
    if key == "LUCK" and conn is not None:
        from cocbot.rolls.luck_pow import available
        if not available(conn, roll):
            return [render("fx18v_pow_used", lang)]
    return ([render("cs_s_luck_01", lang)] if key == "LUCK" else [render("cs_s_san_01", lang)] if key == "SAN" else [])


def difficulty_dropped_line(args, roll, lang: str) -> list:
    """The line a /check of SAN or Luck asked at Hard or Extreme carries (empty otherwise).
    A check typed as Idea carries the line saying what an Idea roll is (Keeper Rulebook pp. 90, 199-200)."""
    from cocbot.characters.check_target import named_roll_for
    if roll is not None and named_roll_for(str(getattr(args, "target_or_skill", "") or "")) == "idea":
        return [render("b16p1_idea", lang)]           # INT: never a Luck or Sanity roll
    if getattr(args, "difficulty", "regular") == "regular" or roll is None or roll.subject_kind != "characteristic":
        return []
    from cocbot.rolls.rules import NO_DICE_SUBJECTS
    if str(roll.subject_key).upper() not in NO_DICE_SUBJECTS:
        return []
    return [render("sw_s_regular_only", lang)]


def combined_plan(conn, user_id, guild_id, channel_id, plan, args, lang: str):
    """(the plan to roll, its cocbot.rolls.combined.Combined) for /check also:, refused in words
    (InvalidState) when the two cannot make a combined roll. A psychic power named second is rolled first, so its cost
    is asked as for any roll of it."""
    from apps.discord_bot.main import specialization_title
    from cocbot.campaigns.checks import plan_check
    from cocbot.i18n import Msg
    from cocbot.rolls import combined as CR
    other = specialization_title(conn, plan_check(conn, user_id, guild_id, channel_id, str(args.also),
                                                  hidden=args.hidden), lang)
    from cocbot.rolls.service import check_typed_dice
    check_typed_dice(other.target, args.bonus_penalty)
    with_ = CR.not_with(bullets=args.bullets, shots=args.shots > 1, range=args.range, weapon=args.weapon)
    if with_ is not None:
        raise InvalidState(Msg("b16r_not_with", option=with_))
    why = CR.plan_refusal(conn, plan.target, other.target)
    if why is not None:
        raise InvalidState(Msg(why))
    first, second = plan.target, other.target
    if CR.psychic_either(first, second, args.need):     # a psychic power needs both (P p. 85)
        raise InvalidState(Msg("fx16b_psychic_both"))
    if CR.psychic_first(first, second):
        plan, first, second = other, second, first
    label = second.label
    mode = args.need if args.need in CR.MODES else CR.BOTH
    return plan, CR.Combined(second.kind, str(second.key), label, int(second.value), mode, alias=second.alias)


def verify_request(conn, plan, pin, picker):
    campaign_id, investigator_id = pin
    if plan.campaign is None or plan.campaign.id != campaign_id:
        raise RequestGone("tk_gone_campaign")
    inv = plan.target.investigator
    if plan.context is None or inv is None or inv.id != investigator_id:
        raise RequestGone("tk_gone_hero")
    if picker is not None:
        try:
            CampaignService(conn).require_keeper(picker, campaign_id)
        except CharacterError:
            raise PickWithdrawn() from None


def run_check(db_path: str, user_id: object, guild_id: Optional[object], channel_id: Optional[object],
              args: CheckArgs, lang: str, request_id: Optional[object], *, declare: Optional[str] = None,
              keeper_picked: bool = False, pin: Optional[Tuple[int, int]] = None, picker: Optional[object] = None,
              judge_dying: bool = True, tx=None, standard_actor=None, judge_hit=None, question_subject=None):
    """The one path of a /check (the command, and the request's "Roll with it" and "Roll without the talent"): the
    plan made now (the hero and the campaign's rules as they are), then RollTalentService.check. ``declare`` replaces
    the stored option (the request's buttons). Returns (plan, CheckOutcome); refusals raise as the command's do.
    ``pin`` (campaign id, investigator id) is what a request was made for: a plan for another campaign
    or investigator raises RequestGone; ``picker`` (the user whose pick "Roll with it" carries) must still be a Keeper
    or assistant of that campaign, else PickWithdrawn. Both before anything is rolled. A weapon-skill
    roll by an investigator with no weapon picked or named raises PickNeeded, rolling nothing."""
    from contextlib import ExitStack, nullcontext
    from apps.discord_bot.main import specialization_title
    from cocbot.campaigns.checks import plan_check
    from cocbot.pulp.roll_talents import RollTalentService
    # A button that judges the roll in the same transaction supplies its one_tx connection.
    with (get_conn(db_path) if tx is None else nullcontext(tx)) as conn, ExitStack() as stack:
        plan = plan_check(conn, user_id, guild_id, channel_id, args.target_or_skill, hidden=args.hidden,
                          question_subject=question_subject)
        if tx is None and (judge_hit or (judge_dying and plan.target.key in ("CON", "INT") and plan.context is not None)):
            from cocbot.pulp.one_tx import one_tx
            conn = stack.enter_context(one_tx(conn))
            plan = plan_check(conn, user_id, guild_id, channel_id, args.target_or_skill, hidden=args.hidden,
                              question_subject=question_subject)
        if pin is not None:
            verify_request(conn, plan, pin, picker)
        plan = specialization_title(conn, plan, lang)
        from cocbot.rolls.service import check_typed_dice
        check_typed_dice(plan.target, args.bonus_penalty)
        also = None
        if args.also and str(args.also).strip():    # the second subject, read and checked before the dice
            plan, also = combined_plan(conn, user_id, guild_id, channel_id, plan, args, lang)
        bonus_penalty, difficulty = args.bonus_penalty, args.difficulty
        from cocbot.pulp.judged import waiting
        if regular_only(plan.target) or (judge_dying and also is None and
                                         waiting(conn, plan, args.target_or_skill, args.prompted)):
            difficulty = "regular"
        if args.range:                      # a range band sets the difficulty or adds a bonus die
            from apps.discord_bot.combat_views import band_dice
            from cocbot import combat
            if plan.target.kind != "skill" or not combat.ranged(conn, plan.target.key):
                from cocbot.i18n import Msg
                raise InvalidState(Msg("cb_range_not_ranged", skill=plan.target.label))
        # asked before anything is rolled (a combined roll takes no weapon)
        pick = args_pick(conn, plan, args, lang) if also is None else None
        from cocbot.combat_skill import SINGLE, switched      # a machine gun's single shot: Rifle
        plan = switched(conn, plan, pick, SINGLE, user_id, guild_id, channel_id, lang, args.hidden)
        if args.range:                      # a shotgun's shot keeps its difficulty (the pick's damage)
            from apps.discord_bot.combat_views import band_dice
            from cocbot import combat
            shot = pick is not None and combat.spreading_shot(pick.skill or plan.target.key, pick.damage)
            bonus_penalty, difficulty = band_dice(args.range, bonus_penalty, difficulty, shot, pick=pick,
                                                  throw=plan.target.key == combat.THROW_SKILL,
                                                  thrown_weapon=combat.thrown_weapon(pick))
        if pick is not None:                        # an empty gun is refused before the dice
            from cocbot.combat_ammo import refuse_empty
            inv = plan.target.investigator
            refuse_empty(conn, inv.id if inv is not None else None, pick, plan.target.key)
        out = RollTalentService(conn).check(
            plan, user_id, guild_id=guild_id, channel_id=channel_id, bonus_penalty=bonus_penalty,
            difficulty=difficulty, talents_on=args.talents, declare=declare if declare is not None else args.declare,
            request_id=request_id, keeper_picked=keeper_picked, pick=pick, also=also)
        if args.range and getattr(out, "roll", None) is not None:
            from cocbot import combat
            combat.record_range(conn, out.roll.id, args.range)
        if judge_hit and getattr(out, "roll", None) is not None:
            from cocbot.campaigns.service import CampaignService
            judge_hit(CampaignService(conn), out.roll)
        elif judge_dying and getattr(out, "roll", None) is not None:
            from cocbot.pulp.states import judge_con_roll, judge_dying_roll
            if judge_dying_roll(conn, out.roll) is None:    # or the CON roll to stay conscious
                if out.roll.subject_key == "CON" and out.roll.rules.ruleset != "pulp":
                    from apps.discord_bot.wound_views import judge_standard_check, judge_standard_dying
                    if standard_actor is None:
                        judge_standard_dying(conn, out.roll)
                    else:
                        wound = judge_standard_check(conn, out.roll, standard_actor, lang)
                        out = dataclasses.replace(out, wound=wound)
                else:
                    judge_con_roll(conn, out.roll)
            from cocbot.campaigns.sanity_day import judge_typed_int     # or the loss's INT roll
            if not getattr(args, "prompted", False):
                judge_typed_int(conn, out.roll, lang, typed=args.target_or_skill)
        if getattr(out, "roll", None) is not None:      # an augmented use's Sanity, once
            from cocbot.pulp.augment import settle as settle_augment
            try:
                settle_augment(conn, out.roll, user_id)
            except CharacterError:                      # the roll stands; its post says no Sanity was written
                log.warning("Could not write an augmented use's Sanity (roll %s)", out.roll.id, exc_info=True)
            # what the point sets (the day's insanity, permanent insanity at 0) is written now, before
            # any Discord call, on every path that rolls here; the post's reading later finds it set (assess is once)
            from cocbot.pulp.augment import san_line
            ev = san_line(conn, out.roll)
            if ev is not None:
                from cocbot.campaigns import sanity_day as SD
                try:
                    SD.assess(conn, user_id, out.roll.campaign_id, out.roll.investigator_id, ev, lang)
                except Exception:                       # noqa: BLE001 - the roll and the point stand; logged
                    log.warning("Could not judge an augmented use's Sanity (roll %s)", out.roll.id, exc_info=True)
    return plan, out


def _effect(effect: str) -> dict:
    return {c: render(f"pp_apply_{effect}", c) for c in ("en", "zh")}


async def post_request_roll(interaction, lang, content, view=None, **kw):
    """A recovered request is private, but its campaign roll belongs in the channel."""
    flags = getattr(getattr(interaction, "message", None), "flags", None)
    if not getattr(flags, "ephemeral", False):
        return await interaction.edit_original_response(content=content, view=view, **kw)
    sent = await interaction.followup.send(content=content, view=view, ephemeral=False, wait=True, **kw)
    try:
        await interaction.edit_original_response(content=render("pp_posted", lang), view=None)
    except discord.HTTPException:
        log.warning("Could not clear the recovered talent controls")
    return sent


class KeeperPickView(QuestionView):
    """The public request a /check posts when a Keeper picks a declared part's effect (nothing rolled
    yet). One button per possible effect for a Keeper or assistant of the campaign (checked on each press); for the
    roller "Roll without the talent" and "Cancel" always, and "Roll with it" once a Keeper has picked. The roll is made
    through run_check with the original command's interaction id. Recovered copies share the stored selection.
    The request is pinned to the campaign and investigator it was made for (a roll press whose fresh plan
    is for another closes it, rolling nothing; "Roll with it" also needs the picker still a Keeper or assistant there).
    Presses are handled one at a time, in arrival order (the request's line, its place taken before
    anything waits); "Roll with it" carries the pick drawn on its button, and a pick changed since rolls nothing. The request ends LUCK_WINDOW_SECONDS after it was posted,
    whatever is pressed in between.
    Every press is acknowledged before it waits its turn, and answers through the original response and
    follow-ups; a roll press that fails otherwise than by a stated refusal closes the request.
    It fails closed: a roll, a cancel and a "no longer applies" close the request before any edit; a pick
    is installed only once the edit showing it has returned; any failure while redrawing closes it."""

    def __init__(self, db_path: str, *, roller: object, display_name: str, hero: str, lang: str,
                 guild_id: Optional[object], channel_id: Optional[object], request_id: object, campaign_id: int,
                 investigator_id: int, args: CheckArgs, talent_key: str, part_id: str, effects: Sequence[str],
                 skill: str, typed: str = ""):
        super().__init__(timeout=LUCK_WINDOW_SECONDS)
        self.db_path, self.roller, self.display_name, self.lang = db_path, str(roller), display_name, lang
        self.guild_id, self.channel_id, self.request_id, self.campaign_id = guild_id, channel_id, request_id, campaign_id
        self.investigator_id = investigator_id
        self.args, self.talent_key, self.part_id, self.effects = args, talent_key, part_id, tuple(effects)
        self.resume = None  # opposed sides and sets have their own roll and post
        self.skill, self.typed = skill, typed
        self.who = f"{hero} · {display_name}" if hero and hero != display_name else display_name
        self.pick: Optional[str] = None
        self.picked_by = ""
        self.picked_by_id: Optional[object] = None
        self.closed = False
        self.posted_at = monotonic()
        self._last: Optional["asyncio.Future[None]"] = None     # the line's last place
        from dataclasses import asdict
        self.request_data = dict(roller=self.roller, display_name=display_name, hero=hero, lang=lang,
                                 guild_id=guild_id, channel_id=channel_id, request_id=request_id,
                                 campaign_id=campaign_id, investigator_id=investigator_id, args=asdict(args),
                                 talent_key=talent_key, part_id=part_id, effects=effects, skill=skill, typed=typed)
        self._draw(None)
        self.ask(db_path, "talent", "either", user=roller, campaign=campaign_id, channel=channel_id,
                 investigator=investigator_id, data=self.request_data)

    # --- what the message shows ---
    def _draw(self, pick: Optional[str]) -> None:
        """The buttons for a message showing the pick given (drawn before the edit that shows them; the
        pick is installed only once that edit has landed)."""
        self.clear_items()
        self.pick_buttons = {}
        for effect in self.effects:
            b = discord.ui.Button(label=label("tk_btn_pick", self.lang, 80, effect=_effect(effect)),
                                  style=discord.ButtonStyle.success if effect == pick
                                  else discord.ButtonStyle.secondary)
            b.callback = self._pick(effect)  # type: ignore[assignment]
            self.pick_buttons[effect] = b
            self.add_item(b)
        self.roll_with_button: Optional[discord.ui.Button] = None
        if pick is not None:
            self.roll_with_button = discord.ui.Button(label=label("tk_btn_roll_with", self.lang, 80),
                                                      style=discord.ButtonStyle.primary, emoji="🎲")
            # the button carries the pick drawn with it, the one on the roller's screen
            self.roll_with_button.callback = self._roll(True, pick)  # type: ignore[assignment]
            self.add_item(self.roll_with_button)
        self.roll_without_button = discord.ui.Button(label=label("tk_btn_roll_without", self.lang, 80),
                                                     style=discord.ButtonStyle.secondary)
        self.roll_without_button.callback = self._roll(False)  # type: ignore[assignment]
        self.add_item(self.roll_without_button)
        self.cancel_button = discord.ui.Button(label=label("tk_btn_cancel", self.lang, 80),
                                               style=discord.ButtonStyle.danger)
        self.cancel_button.callback = self._cancel  # type: ignore[assignment]
        self.add_item(self.cancel_button)

    def _talent(self) -> str:
        from cocbot.pulp.roll_talents import Choice
        from cocbot.ui.pulp_text import part_name
        c = Choice(self.talent_key, self.part_id, "")
        return part_name(self.talent_key, c.part)

    def content(self) -> str:
        return self._text(self.pick, self.picked_by)

    def _text(self, pick: Optional[str], picked_by: str) -> str:
        from cocbot.ui.roll_text import difficulty_name
        diff = {c: difficulty_name(self.args.difficulty, c) for c in ("en", "zh")}
        lines = [render("tk_request", self.lang, who=self.who, talent=self._talent(), skill=self.skill,
                        difficulty=diff)]
        if self.talent_key == "insane_appearance":
            lines.append(render("fx18w_looks_ask", self.lang))
        if self.args.bonus_penalty:                 # the dice the roller asked for
            lines.append(render("tk_request_bonus" if self.args.bonus_penalty > 0 else "tk_request_penalty",
                                self.lang, n=abs(self.args.bonus_penalty)))
        if self.typed:
            lines.append(render("tk_request_typed", self.lang))
        if pick is None:
            lines.append(render("tk_request_waiting", self.lang, who=self.who))
        else:
            lines.append(render("tk_request_picked", self.lang, keeper=picked_by, effect=_effect(pick),
                                who=self.who))
        return "\n".join(lines)[:2000]

    # --- presses ---
    def sent(self) -> None:
        """The request's message has been sent; its window is counted from now."""
        self.posted_at = monotonic()

    # the request's line, a chain of futures. A press takes its place as the first statement of its
    # callback, before anything can wait (discord.py runs each press as its own task, in arrival order, and nothing
    # between the task's start and the callback waits). The press's body runs once every earlier press has finished,
    # answers included; its place is released on every exit, and a released place lets the next press go only once
    # every press before it has finished too, so a failing press never opens the line early nor blocks it.
    def _join(self) -> Tuple[Optional["asyncio.Future[None]"], "asyncio.Future[None]"]:
        before, mine = self._last, asyncio.get_running_loop().create_future()
        self._last = mine
        return before, mine

    @staticmethod
    async def _turn(before: Optional["asyncio.Future[None]"]) -> None:
        if before is not None and not before.done():
            await asyncio.wait((before,))                   # never cancels the press before it

    @staticmethod
    def _leave(before: Optional["asyncio.Future[None]"], mine: "asyncio.Future[None]") -> None:
        def done(_=None) -> None:
            if not mine.done():
                mine.set_result(None)
        if before is None or before.done():
            done()
        else:
            before.add_done_callback(done)

    def _ended_code(self) -> Optional[Tuple[str, dict]]:
        """Closed (rolled, cancelled or no longer applying), or past its window counted from the posting."""
        if self.closed:
            return "tk_closed", {}
        if monotonic() - self.posted_at >= LUCK_WINDOW_SECONDS:
            return "tk_expired", {"minutes": LUCK_WINDOW_SECONDS // 60}
        return None

    async def _refuse(self, interaction: discord.Interaction, code: str, **params) -> None:
        lang = _lang(self.db_path, interaction.user.id, getattr(interaction, "locale", None))
        await _reply(interaction, f"⚠️ {render(code, lang, **params)}")

    def _close(self) -> None:
        self.closed = True
        self.stop()

    async def _gone(self, interaction: discord.Interaction, code: str, lang: str) -> None:
        """The request no longer applies. It is closed first, then the message
        says so; an edit that fails leaves it closed all the same."""
        self._close()
        await interaction.edit_original_response(
            content=render("tk_gone", self.lang, who=self.who, talent=self._talent(), skill=self.skill),
            embed=None, view=None)
        await interaction.followup.send(f"⚠️ {render(code, lang)}", ephemeral=True)

    async def _redraw(self, interaction: discord.Interaction, pick: Optional[str], picked_by: str,
                      picked_by_id: Optional[object], lang: str, *, save=True) -> bool:
        """Every redraw of the request (a pick, a withdrawn pick). The pick is installed only
        once the edit showing it has returned; any failure from drawing the buttons to that edit, whatever was
        raised and whether or not Discord applied it, closes the request, rolling nothing, and the presser is told
        when that still works. Returns whether the redraw landed."""
        try:
            self._draw(pick)
            self.tag()
            from cocbot.campaigns.questions import revise
            if save:
                with get_conn(self.db_path) as conn:
                    revise(conn, self.question_id, selection=[pick, picked_by, picked_by_id])
            await interaction.edit_original_response(content=self._text(pick, picked_by), embed=None, view=self)
        except BaseException as e:
            self._close()
            if not isinstance(e, Exception):
                raise                                                   # cancelled: nothing more can be said
            log.exception("Keeper request: the request could not be updated")
            await self._failed(interaction, lang, "tk_redraw_failed")
            return False
        self.pick, self.picked_by, self.picked_by_id = pick, picked_by, picked_by_id
        return True

    async def _failed(self, interaction: discord.Interaction, lang: str, code: str = "tk_failed") -> None:
        """A press that failed in a way not foreseen has closed the request; the presser is told (a roll
        press: that the roll may have been recorded; a redraw: that the request is closed and nothing
        was rolled), by the one way left once the press was acknowledged, when that still works."""
        try:
            await interaction.followup.send(f"⚠️ {render(code, lang)}", ephemeral=True)
        except Exception:
            log.exception("Keeper request: could not tell the presser that the press failed")

    def _pick(self, effect: str):
        async def cb(interaction: discord.Interaction) -> None:
            before, mine = self._join()                                 # its place, before anything waits
            try:
                # acknowledged at once (an update of the message, deferred), whatever is ahead in the
                # line; what it shows is then an edit of the message, or a follow-up only the presser sees. An
                # acknowledgement that failed ends the press here: nothing changed.
                await interaction.response.defer()
                await self._turn(before)
                ended = self._ended_code()
                if ended:
                    await self._refuse(interaction, ended[0], **ended[1])
                    return
                lang = _lang(self.db_path, interaction.user.id, getattr(interaction, "locale", None))
                if str(interaction.channel_id) != str(self.channel_id):
                    await self._refuse(interaction, "con1c_owner")
                    return
                try:
                    with get_conn(self.db_path) as conn:
                        svc = CampaignService(conn)
                        svc.require_keeper(interaction.user.id, self.campaign_id)   # on each press
                        here = svc.campaign_for_channel(self.channel_id)
                except CharacterError:
                    await self._refuse(interaction, "tk_not_keeper")
                    return
                if here is None or here.id != self.campaign_id:         # closed as a roll press closes it
                    await self._gone(interaction, "tk_gone_campaign", lang)
                    return
                await self._redraw(interaction, effect, interaction.user.display_name, interaction.user.id, lang)
            finally:
                self._leave(before, mine)
        return cb

    def _roll(self, with_talent: bool, shown: Optional[str] = None):
        async def cb(interaction: discord.Interaction) -> None:
            before, mine = self._join()                                 # its place, before anything waits
            try:
                await interaction.response.defer()                      # as for a pick
                await self._turn(before)
                await self._roll_body(interaction, with_talent, shown)
            finally:
                self._leave(before, mine)
        return cb

    async def _roll_body(self, interaction: discord.Interaction, with_talent: bool, shown: Optional[str]) -> None:
        """One failure boundary from the first read to the last answer. A stated refusal
        leaves the request open with nothing written (a failure while giving it, too); any other failure closes the
        request, since a roll may be stored, and the roller is pointed to /rolls."""
        lang, stated = self.lang, False
        try:
            if str(interaction.user.id) != self.roller:
                stated = True
                await self._refuse(interaction, "tk_not_roller")
                return
            ended = self._ended_code()
            if ended:
                stated = True
                await self._refuse(interaction, ended[0], **ended[1])
                return
            declare = f"{self.talent_key}:{self.part_id}:{shown}" if with_talent else ""
            lang = _lang(self.db_path, interaction.user.id, getattr(interaction, "locale", None))
            try:
                with self.answering(interaction, declare or "without") as tx:
                    if with_talent:
                        from cocbot.campaigns.questions import get
                        selection = get(tx, self.question_id)["snapshot"]["data"].get("selection", [None, "", None])
                        if selection != [shown, self.picked_by, self.picked_by_id] or shown != self.pick:
                            raise PickChanged()
                    if self.resume is not None:
                        post = self.resume(self, interaction, declare)
                    else:
                        _, out = run_check(self.db_path, interaction.user.id, self.guild_id, self.channel_id, self.args,
                                           self.lang, self.request_id, declare=declare, keeper_picked=with_talent,
                                           pin=(self.campaign_id, self.investigator_id),
                                           picker=selection[2] if with_talent else None, tx=tx)
                if self.resume is not None:
                    self._close()
                    await post
                    return
            except PickChanged:
                stated = True
                if await self._redraw(interaction, *selection, lang, save=False):
                    await self._refuse(interaction, "tk_pick_changed")
                return
            except RequestGone as e:                                    # closed, nothing rolled
                stated = True
                await self._gone(interaction, e.code, lang)
                return
            except PickWithdrawn:                                       # back to waiting for a Keeper
                stated = True
                if await self._redraw(interaction, None, "", None, lang):
                    await interaction.followup.send(f"⚠️ {render('tk_pick_withdrawn', lang)}", ephemeral=True)
                return
            except CheckTargetError as e:
                stated = True
                await _reply(interaction, f"❌ {e}")
                return
            except CharacterError as e:
                stated = True
                await _reply(interaction, _err(e, lang))                # the request stays open
                return
            self._close()                                               # rolled: nothing else lands on it
            roll = out.roll
            if roll is None:                                            # cannot happen: the pick is in the value
                raise RuntimeError("the roll press stored no roll")
            embed = roll_embed(self.db_path, roll, self.display_name, self.lang)
            view = roll_view(self.db_path, roll, self.display_name, self.lang)
            from apps.discord_bot.pulp_next import hold
            hold(view, await post_request_roll(interaction, self.lang, None, embed=embed, view=view))
            from apps.discord_bot.pulp_next import after_read          # a roll the bot read
            await after_read(self.db_path, interaction, roll, self.lang)
            try:                                                        # a list weapon
                from apps.discord_bot.weapon_pick_views import offer_add
                await offer_add(self.db_path, interaction, roll.id - 1, lang)
            except Exception:                                           # noqa: BLE001 - the roll is posted
                log.warning("Keeper request: the add-to-sheet question failed", exc_info=True)
        except Exception:
            if stated:
                raise                                                   # open as it stands, nothing written
            # not a stated refusal: a roll may already be stored, so the request closes and stays closed: no later
            # press on it rolls or cancels
            log.exception("Keeper request: the roll press failed")
            self._close()
            await self._failed(interaction, lang)

    async def _cancel(self, interaction: discord.Interaction) -> None:
        before, mine = self._join()                                     # its place, before anything waits
        try:
            await interaction.response.defer()                          # as for a pick
            await self._turn(before)
            if str(interaction.user.id) != self.roller:
                await self._refuse(interaction, "tk_not_roller")
                return
            ended = self._ended_code()
            if ended:
                await self._refuse(interaction, ended[0], **ended[1])
                return
            try:
                with self.answering(interaction, "cancel", withdrawn=True):
                    pass
            except CharacterError as exc:
                await _reply(interaction, _err(exc, self.lang))
                return
            self._close()
            await interaction.edit_original_response(
                content=render("tk_cancelled", self.lang, who=self.who, talent=self._talent(), skill=self.skill),
                embed=None, view=None)
        finally:
            self._leave(before, mine)

def keeper_request(db_path: str, plan, ask, args: CheckArgs, *, roller: object, display_name: str, lang: str,
                   guild_id: Optional[object], channel_id: Optional[object], request_id: object
                   ) -> Tuple[str, KeeperPickView]:
    """The request message (its text and view) for a /check whose declared part's effect a Keeper
    picks. The caller posts it publicly. It is pinned to the plan's
    campaign and investigator."""
    inv = plan.target.investigator
    view = KeeperPickView(db_path, roller=roller, display_name=display_name, hero=inv.name, lang=lang,
                          guild_id=guild_id, channel_id=channel_id, request_id=request_id,
                          campaign_id=plan.campaign.id, investigator_id=inv.id, args=args, talent_key=ask.talent_key,
                          part_id=ask.part_id, effects=ask.effects, skill=ask.subject or plan.target.label, typed=ask.typed)
    return view.content(), view


def recent_embed(db_path: str, user_id: int, lang: str) -> discord.Embed:
    with get_conn(db_path) as conn:
        rolls = RollService(conn).recent(user_id, limit=10)
        names = {}
        outside = {r.id for r in rolls if outsider_line(conn, r, "", lang) is not None}
        for r in rolls:
            if r.campaign_id and r.campaign_id not in names:
                names[r.campaign_id] = campaign_name(conn, r) or "?"
        from cocbot.pulp.runs import history_grade
        grades = {r.id: history_grade(conn, r, lang) for r in rolls}
    rolls = [dataclasses.replace(r, campaign_id=None, rules_version=None) if r.id in outside else r for r in rolls]
    lines = [recent_line(r, lang, names) + grades[r.id] for r in rolls] or [render("rolls_empty", lang)]
    while len("\n".join(lines)) > 4000 and len(lines) > 1:
        lines.pop()
    return discord.Embed(title=render("rolls_title", lang)[:256], description="\n".join(lines),
                         color=discord.Color.blurple())


def detail_embed(db_path: str, user_id: int, roll_id: int, lang: str, *, show_luck=True) -> discord.Embed:
    with get_conn(db_path) as conn:
        svc = RollService(conn)
        roll = svc.get(user_id, roll_id)               # NotFound unless it is the caller's
        events = svc.events(user_id, roll_id)
        status = svc.luck_status(user_id, roll_id)
        if status.eligible and not show_luck:
            status = None
        name = campaign_name(conn, roll)
        if outsider_line(conn, roll, "", lang) is not None:     # shown as the result shows it
            name, roll = None, dataclasses.replace(roll, rules_version=None)
        from cocbot.pulp.runs import history_grade
        grade = history_grade(conn, roll, lang)
    e = discord.Embed(title=render("rolls_detail_title", lang, id=roll.id, subject=roll.subject_label)[:256],
                      description=recent_line(roll, lang, {roll.campaign_id: name} if name else None) + grade,
                      color=discord.Color.blurple())
    from cocbot.pulp.roll_talents import chain_rows
    from cocbot.ui.pulp_text import roll_talent_field
    from cocbot.rolls.improvement import opposed_earns
    with get_conn(db_path) as conn:
        talents = roll_talent_field(chain_rows(conn, roll.id), roll, lang)
        side = opposed_earns(conn, roll)                                        # the comparison decides
    for n, v in detail_fields(roll, events, status, lang, name, opposed_earns=side):
        e.add_field(name=n, value=v or "—", inline=False)
    if talents:
        e.add_field(name=render("rt_field", lang)[:256], value=talents[:1024], inline=False)
    from apps.discord_bot.pulp_psychic import detail_line
    cost = detail_line(db_path, roll.id, lang)          # what a psychic power's cost took
    if cost:
        e.add_field(name=render("ps_detail_field", lang)[:256], value=cost[:1024], inline=False)
    return e


__all__ = ["CheckArgs", "KeeperPickView", "LuckButtonView", "LuckConfirmView", "PickNeeded", "PickWithdrawn", "RequestGone", "args_pick",
           "detail_embed", "keeper_request", "recent_embed", "roll_embed", "roll_view", "run_check"]
