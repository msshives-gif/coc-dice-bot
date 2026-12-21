from __future__ import annotations

import logging
from typing import Optional

import discord

from apps.discord_bot import announcer
from apps.discord_bot.pulp_next import _redraw_roll, _same_hero, _say, ctx_for
from apps.discord_bot.questions import Question
from apps.discord_bot.views import Ctx, OwnedView, reply_error
from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import label, localize, render

log = logging.getLogger(__name__)


# --- Psychoanalysis (cocbot.pulp.psychoanalysis; docs/PULP.md "Psychoanalysis") -----------------------------

def offer_treat(conn, roll) -> bool:
    from cocbot.pulp.psychoanalysis import offer_treat as offer
    return offer(conn, roll)


def offer_psy_fumble(conn, roll) -> bool:
    from cocbot.pulp.psychoanalysis import offer_fumble as offer
    return offer(conn, roll)


def _patient_options(conn, roll, people, lang: str):
    """One option per patient: SAN now of the maximum, marked when temporarily insane or no longer treatable by the
    roller."""
    from cocbot.campaigns.service import resource_max, resource_value
    from cocbot.pulp.psychoanalysis import barred
    out = []
    for i in people[:25]:
        temp = conn.execute("SELECT 1 FROM campaign_conditions WHERE campaign_id=? AND investigator_id=? AND "
                            "bot_key='temporary' AND removed_at IS NULL", (int(roll.campaign_id), i.id)).fetchone()
        code = ("am_psy_option_barred" if barred(conn, roll.campaign_id, roll.investigator_id, i.id)
                else "am_psy_option_temp" if temp else "am_psy_option")
        out.append(discord.SelectOption(label=render(code, lang, name=i.name, san=resource_value(i, "san"),
                                                     max=resource_max(i, "san"))[:100], value=str(i.id)))
    return out


async def treat_recorded(parent, interaction, lang, patient_id):
    """Luck made the recorded course a success. Its patient is already fixed."""
    from apps.discord_bot.pulp_views import rng
    from cocbot.pulp import psychoanalysis as PA
    from cocbot.pulp.one_tx import one_tx
    try:
        with parent.treat_button.question.answering(interaction, patient_id) as conn:
            done = PA.treat(conn, interaction.user.id, interaction.channel_id, parent.roll_id, patient_id, rng())
    except CharacterError as exc:
        await reply_error(interaction, exc, ctx_for(parent.db_path, interaction, lang))
        return
    await announcer.post(interaction, treat_text(done, lang, parent.db_path))
    await _redraw_roll(parent, interaction.message)


async def press_treat(parent, interaction: discord.Interaction, lang: str) -> None:
    """The roller picks whom the Psychoanalysis success treats (privately); the treatment is posted in the channel."""
    from cocbot.pulp.psychoanalysis import patients, treat_done
    from cocbot.rolls.service import RollService
    with get_conn(parent.db_path) as conn:
        roll = RollService(conn)._get(parent.roll_id)
    why = _same_hero(parent.db_path, interaction, roll)
    if why is not None:
        await _say(interaction, f"⚠️ {render(why, lang)}")
        return
    with get_conn(parent.db_path) as conn:
        done = treat_done(conn, roll.id)
        people = [] if done else patients(conn, roll)
        options = _patient_options(conn, roll, people, lang) if people else []
    if done or not people:
        await _say(interaction, f"⚠️ {render('am_psy_done' if done else 'am_psy_nobody', lang)}")
        return
    await interaction.response.send_message(render("am_psy_pick", lang), ephemeral=True,
                                            view=PatientPickView(parent, roll, options, lang, "treat",
                                                                 getattr(interaction, "message", None)))


async def press_psy_fumble(parent, interaction: discord.Interaction, lang: str, *, failed=False) -> None:
    """A Keeper names the patient of a failed or fumbled course of therapy."""
    from cocbot.campaigns.service import KEEPER_ROLES, CampaignService
    from cocbot.pulp.psychoanalysis import fumble_done, offer_failure, patients
    from cocbot.rolls.service import RollService
    with get_conn(parent.db_path) as conn:
        roll = RollService(conn)._get(parent.roll_id)
        keeper = roll is not None and CampaignService(conn).role_of(roll.campaign_id, interaction.user.id) in KEEPER_ROLES
        done = not offer_failure(conn, roll) if failed else roll is not None and fumble_done(conn, roll.id)
        people = patients(conn, roll) if keeper and not done else []
        options = _patient_options(conn, roll, people, lang) if people else []
    if not keeper:
        await _say(interaction, f"⚠️ {render('nt_keeper_only', lang)}")
        return
    if done or not people:
        code = "fx17w_therapy_changed" if failed else "am_psy_done" if done else "am_psy_nobody"
        await _say(interaction, f"⚠️ {render(code, lang)}")
        return
    code = "fx17w_patient" if failed else "am_psy_fumble_pick"
    await interaction.response.send_message(render(code, lang, healer=roll.investigator_name or "?"),
                                            ephemeral=True,
                                            view=PatientPickView(parent, roll, options, lang, "failure" if failed else "fumble",
                                                                 getattr(interaction, "message", None),
                                                                 owner=interaction.user.id))


def treat_text(t, lang: str, db_path: str = "") -> str:
    """The Treat post: who treated whom, the 1D3, SAN old -> new, the halved insanity; in a standard 7e campaign the
    month's therapy and what a success can do in play (words only)."""
    from cocbot.rulesets import PULP as _PULP
    from cocbot.ui.quick_adjust_text import result_text
    name = t.result.investigator.name
    lines = [render("am_psy_treated", lang, healer=t.healer, name=name, roll=t.roll), result_text(t.result, lang)]
    if db_path and t.result.campaign:
        from cocbot.campaigns.sanity_day import INDEFINITE
        from cocbot.campaigns.service import CampaignService
        with get_conn(db_path) as conn:
            marks = CampaignService(conn).conditions(t.result.campaign.id, t.result.investigator.id)
        if any(m.bot_key == INDEFINITE for m in marks):
            lines.append(render("tr2_psy_mark", lang, name=name))
    if t.halved is not None and t.halved.old is None:
        lines.append(render("fx18f2_halve", lang, name=name))
    elif t.halved is not None:
        lines.append(render("am_psy_halved", lang, name=name, old=t.halved.old, new=t.halved.new))
    if t.ruleset != _PULP:
        from cocbot.pulp.psychoanalysis import MONTH_DAYS, days_kept
        kept = False
        if db_path:                             # counted where the campaign keeps game days
            with get_conn(db_path) as conn:
                kept = days_kept(conn, t.result.campaign.id)
        lines += [render("b16s_psy_month_counted", lang, days=MONTH_DAYS) if kept else render("am_psy_std_month", lang),
                  render("am_psy_std_play", lang)]
    return "\n".join(filter(None, lines))


class PatientPickView(Question, OwnedView):
    """The patient of a Psychoanalysis roll, picked once: "treat" (the roller) or "fumble" (a Keeper)."""

    def __init__(self, parent, roll, options, lang: str, what: str, roll_message=None, owner=None):
        super().__init__(Ctx(db_path=parent.db_path, owner_id=int(owner if owner is not None else roll.user_id),
                             guild_id=roll.guild_id, lang=lang, channel_id=roll.channel_id))
        self.parent, self.roll_id, self.lang, self.what, self.roll_message = parent, roll.id, lang, what, roll_message
        self.db_path = parent.db_path
        self.campaign_id = roll.campaign_id
        self.used = False
        self.select = discord.ui.Select(placeholder=label("am_psy_pick_short", lang, 100), options=options, row=0)
        self.select.callback = self._picked  # type: ignore[assignment]
        self.add_item(self.select)
        self.details = dict(what=what, options=[[o.label, o.value] for o in options], owner=self.ctx.owner_id)
        self.ask(parent.db_path, "therapy", "opener", user=self.ctx.owner_id, amounts=("san",), campaign=roll.campaign_id,
                 roll=roll.id, data=self.details)

    async def _picked(self, interaction: discord.Interaction) -> None:
        if self.used:
            await _say(interaction, f"⚠️ {render('nb_used', self.lang)}")
            return
        values = getattr(self.select, "values", None) or []
        if not values:
            return
        self.used = True
        await self._do(interaction, int(values[0]))

    async def _do(self, interaction: discord.Interaction, patient_id: int, anyway: Optional[int] = None,
                  question=None, over=False, month=None) -> None:
        from apps.discord_bot.pulp_views import rng
        from cocbot.pulp import psychoanalysis as PA
        from cocbot.pulp.one_tx import one_tx
        from cocbot.campaigns.sanity_day import assess
        try:
            with (question or month or self).answering(interaction, (patient_id, over), selected=patient_id) as conn:
                if self.what == "failure":
                    done = PA.record_failure(conn, interaction.user.id, self.roll_id, patient_id, anyway)
                    counted = PA.days_kept(conn, self.campaign_id)
                elif self.what == "treat":
                    done = PA.treat(conn, interaction.user.id, getattr(interaction, "channel_id", None),
                                    self.roll_id, patient_id, rng(), anyway=anyway)
                else:
                    answer = (question.bout_event, over) if question else None
                    done = PA.apply_fumble(conn, interaction.user.id, self.roll_id, patient_id, rng(), answer=answer,
                                           anyway=anyway)
                    assessed = assess(conn, interaction.user.id, self.campaign_id, patient_id,
                                      done.result.san_event if done.result else None, self.lang)
        except PA.BoutPending as e:
            from apps.discord_bot.sanity_loss_views import BoutQuestionView

            async def settle(press, prompt, ended):
                await self._do(press, patient_id, anyway=anyway, question=prompt, over=ended)

            self.bout_data = dict(therapy=self.details, patient=patient_id, anyway=anyway)
            prompt = BoutQuestionView(self, self.campaign_id, e.event, e.name, answer=settle)
            await prompt.present(interaction, localize(e.args[0], self.lang), edit=True)
            return
        except PA.TreatAgain as e:          # treated less than a game month ago: asked first
            await interaction.response.edit_message(content=localize(e.args[0], self.lang),
                                                    view=_TreatAgainView(self, patient_id, e.event))
            return
        except CharacterError as e:
            self.used = False
            await reply_error(interaction, e, ctx_for(self.parent.db_path, interaction, self.lang))
            return
        self.stop()
        view = None
        if self.what == "failure":
            text = render("fx17w_recorded", self.lang, name=done, id=self.roll_id)
            if not counted:
                text += "\n" + render("am_psy_std_month", self.lang)
        elif self.what == "treat":
            text = treat_text(done, self.lang, self.parent.db_path)
        elif done.result is None:
            text = render("fx17c2_therapy_still", self.lang, healer=done.healer, name=question.name)
        else:
            from apps.discord_bot.sanity_day_views import follow, with_lines
            from cocbot.ui.quick_adjust_text import result_text
            res = done.result
            extra, view, news = follow(self.parent.db_path, interaction.user.id, self.campaign_id, res.investigator.id,
                                       res.san_event, self.lang, assessed=assessed)
            text = "\n".join([render("am_psy_fumbled", self.lang, healer=done.healer, name=res.investigator.name,
                                     roll=done.roll),
                              with_lines(result_text(res, self.lang, insanity_line=news is None), extra, res.reason)])
        if question:
            await question._close(interaction, "fx14l_bout_over_closed" if over else "fx13z_bout_still_closed")
            if over:
                text = render("fx13z_bout_over_said", self.lang, name=question.name) + "\n" + text
        else:
            await interaction.response.edit_message(content=render("pp_posted", self.lang), view=None)
        from apps.discord_bot.sanity_day_views import send_parts
        try:
            await announcer.post(interaction, text, view)
        except discord.HTTPException:
            log.warning("Could not post the Psychoanalysis result of roll %s", self.roll_id)
            await interaction.followup.send(f"{render('pp_post_failed', self.lang)}\n{text}"[:2000], ephemeral=True)
        await _redraw_roll(self.parent, self.roll_message)


class _TreatAgainView(Question, OwnedView):
    """"Treat anyway" or Cancel, for the roller, after a patient treated less than a game month ago."""

    def __init__(self, pick: "PatientPickView", patient_id: int, event: int):
        super().__init__(pick.ctx)
        self.event = event
        self.pick, self.patient_id = pick, int(patient_id)
        self.go = discord.ui.Button(label=label("b16s_btn_treat_anyway", pick.lang, 80), emoji="🛋️",
                                    style=discord.ButtonStyle.primary)
        self.go.callback = self._go  # type: ignore[assignment]
        self.cancel = discord.ui.Button(label=label("kp_btn_cancel", pick.lang, 80))
        self.cancel.callback = self._cancel  # type: ignore[assignment]
        self.add_item(self.go)
        self.add_item(self.cancel)
        self.ask(pick.ctx.db_path, "therapy.month", "opener", amounts=("san",), campaign=pick.campaign_id,
                 investigator=patient_id, user=pick.ctx.owner_id, roll=pick.roll_id, data=dict(**pick.details, event=event))

    async def _go(self, interaction: discord.Interaction) -> None:
        if self.is_finished():
            await _say(interaction, render("nb_used", self.pick.lang))
            return
        self.stop()
        await self.pick._do(interaction, self.patient_id, anyway=self.event, month=self)

    async def _cancel(self, interaction: discord.Interaction) -> None:
        try:
            with self.answering(interaction, "cancel", withdrawn=True):
                pass
        except CharacterError as exc:
            await reply_error(interaction, exc, self.ctx)
            return
        self.stop()
        self.pick.used = False
        await interaction.response.edit_message(content=render("kp_cancelled", self.pick.lang), view=None)
