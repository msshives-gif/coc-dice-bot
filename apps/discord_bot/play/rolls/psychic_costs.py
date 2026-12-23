"""A psychic power's cost above the magic points left (Pulp Cthulhu p. 83; docs/PULP.md 4.4).

"Pay the cost" with too few magic points takes nothing: its post says the cost, the points left and the part that would
come from hit points, and carries "Roll CON" for the roller (an ordinary check, posted as /check posts it, read once).
The outcome is written by cocbot.pulp.psychic.settle and posted with the wound's lines and buttons (a success's hit) or
the Unconscious state (a failure). Presentation only.
"""
from __future__ import annotations

import logging
from typing import List, Optional

import discord

from engine.discord.post_views import drop_buttons
from engine.discord import announcer, replies
from engine.table import audience

from apps.discord_bot.play.rolls.roll_actions import redraw_roll
from apps.discord_bot.posts.questions import Question, QuestionModal

from apps.discord_bot.posts.panels import Ctx, OwnedView, ctx_for
from cocbot.rolls.outcome import outcome
from engine.errors import CharacterError, InvalidState
from cocbot.rolls.check_run import CheckArgs, run_check
from engine.storage.connection import get_conn
from engine.text.i18n import label, render, fallback_name, Msg, localize
from cocbot.db.repo_skill_defs import skill_names_by_lang
from cocbot.rulesets import PULP
from cocbot.pulp.psychic import (FAILED, costs, paid, held_power, offer, CON, VARIES, AlreadyPaid, pay, AMOUNT_MAX,
                                 needs_amount, CLOSED, PASSED, PENDING, power_failed, stored, pending_gate,
                                 retry_payment, settle)
from cocbot.pulp.spend_warnings import psychic_untalented
from cocbot.rolls.service import RollService
from cocbot.pulp import rules as R
from cocbot.campaigns.records import resource_max, resource_value
from cocbot.campaigns.service import CampaignService
from cocbot.db import repo_investigators as repo
from cocbot.pulp.service import PulpService
from cocbot.ui.wound_text import state_lines, wound_text
from cocbot.pulp.states import UNCONSCIOUS_CON, held
from cocbot.campaigns.hits import dead, plan
from engine.storage.one_tx import one_tx
from cocbot.campaigns.questions import check
from cocbot.characters.check_target import CheckTargetError

log = logging.getLogger(__name__)


def psychic_warnings(conn, roll, lang: str):
    """The same notice on a check's own post and on the answering side of a contest."""
    out = []
    if (roll.rules.ruleset == PULP and roll.subject_kind == "skill" and roll.subject_key in costs()
            and roll.replaced_by is None and outcome(roll).passed):
        payment = paid(conn, roll)
        if payment is None or payment.con != FAILED:
            out.append(render(f"fx18v_{roll.subject_key}", lang))
    if psychic_untalented(conn, roll):      # informs (the campaign history has it too); refuses nothing
        power = held_power(conn, roll.investigator_id)
        if power == "":
            out.append(render("fx18s_unnamed_power", lang, name=roll.investigator_name or "?"))
        elif power:
            by = skill_names_by_lang(conn)
            named = {k: {c: by[c].get(k) or fallback_name(k) for c in ("en", "zh")} for k in (power, roll.subject_key)}
            out.append(render("sw_s_psychic_other_campaign" if roll.campaign_id is not None else "sw_s_psychic_other",
                              lang, name=roll.investigator_name or "?", power=named[power],
                              what=named[roll.subject_key]))
        else:
            out.append(render("wn_psychic_line_campaign" if roll.campaign_id is not None else "wn_psychic_line", lang,
                              name=roll.investigator_name or "?"))
    return out


def offer_psychic(conn, roll) -> Optional[str]:
    """What the roll's "Pay the cost" button charges now ("1D6+1", "5", "varies"), or None."""
    return offer(conn, roll)


def psychic_label(charge: str, lang: str) -> str:
    if charge == VARIES:
        return label("np_btn_pay_varies", lang, 80)
    if charge == CON:                   # the cost waits for its CON roll
        return label("ps_btn_con", lang, 80)
    return label("np_btn_pay", lang, 80, cost=charge)


def payment_text(p, lang: str, hp_now: Optional[int] = None, hp_max: Optional[int] = None) -> str:
    """The post: who paid what for which power, the dice, MP old -> new; what is still owed, if any."""
    if p.expr == VARIES:
        how = render("np_how_entered", lang)
    elif p.dice:
        how = f"{p.expr}: " + " + ".join(str(d) for d in p.dice) + (f" + {p.mod}" if p.mod else "")
    else:
        how = render("np_how_push", lang)
    if p.con:                           # more than the magic points left: the CON roll
        return con_text(p, how, lang, hp_now, hp_max)
    lines = [render("np_paid", lang, name=p.investigator_name, skill=p.skill, how=how, cost=p.cost, old=p.old,
                    new=p.new)]
    if p.owed:
        lines.append(render("np_owed", lang, spent=p.spent, owed=p.owed))
    if p.power_failed:                  # a failed skill roll still costs (p. 83)
        lines.append(render("ps_power_failed", lang))
    return "\n".join(lines)


async def _psychic_pay(parent, interaction: discord.Interaction, lang: str, amount: object = None, question=None) -> None:
    try:
        with (question.answering(interaction, "pay") if question else get_conn(parent.db_path)) as conn:
            roll = RollService(conn)._get(parent.roll_id)
            p = pay(conn, interaction.user.id, interaction.guild_id, getattr(interaction, "channel_id", None),
                    parent.roll_id, amount, reason=render("np_reason", lang, skill=roll.subject_label if roll else "?",
                                                          id=parent.roll_id))
    except AlreadyPaid as e:
        await _already(parent, interaction, e.payment, lang)
        return
    except CharacterError as e:
        ctx = ctx_for(parent.db_path, interaction, lang)
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    if p.pending:                       # more than the magic points left: nothing taken, "Roll CON"
        await show_pending(parent, interaction, p, lang, bool(roll.private))
    else:
        await _send(interaction, payment_text(p, lang), bool(roll.private))
    await redraw_roll(parent, parent_message(parent, interaction))


async def _already(parent, interaction: discord.Interaction, p, lang: str) -> None:
    """The cost was paid, or waits for its CON roll: then its post again, with "Roll CON", to the roller."""
    if p.pending:
        await show_pending(parent, interaction, p, lang, True)
        return
    await replies.private(interaction, f"{render('ps_settled' if p.con else 'np_already', lang)}\n{payment_text(p, lang)}")


def parent_message(parent, interaction: discord.Interaction):
    """The roll's message: the one pressed, or, from the amount form, the one its button was on."""
    return getattr(parent, "psychic_message", None) or getattr(interaction, "message", None)


class PsychicAmountModal(QuestionModal):
    """The amount of a cost that varies (Telekinesis), in one line."""

    def __init__(self, parent, lang: str):
        super().__init__(title=label("np_modal_title", lang, 45))
        self.parent, self.lang = parent, lang
        self.amount = self.add_text(label("np_modal_field", lang, 45, max=AMOUNT_MAX), required=True, max_length=2)
        with get_conn(parent.db_path) as conn:
            roll = RollService(conn)._get(parent.roll_id)
        self.ask(parent.db_path, "psychic.amount", "opener", roll=roll.id, amounts=("mp",), user=roll.user_id,
                 campaign=roll.campaign_id, investigator=roll.investigator_id)
        self.opener = str(roll.user_id)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        """A private form: anyone else is answered before the stored question is read, the same words whether the
        question still exists or not."""
        return await replies.admit(interaction, audience.ACTOR, audience.About(actor=self.opener, private=True),
                                   self.parent.db_path)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await _psychic_pay(self.parent, interaction, self.lang, str(self.amount.value), self)


async def press_psychic(parent, interaction: discord.Interaction, lang: str) -> None:
    """The roller pays the power's cost: rolled now, or, for a cost that varies, the amount the form asks."""
    try:
        with get_conn(parent.db_path) as conn:
            ask = needs_amount(conn, interaction.user.id, parent.roll_id)
    except AlreadyPaid as e:
        await _already(parent, interaction, e.payment, lang)
        return
    except CharacterError as e:
        await replies.reply_error(interaction, e, parent.db_path)
        return
    if ask:
        parent.psychic_message = getattr(interaction, "message", None)
        await interaction.response.send_modal(PsychicAmountModal(parent, lang))
        return
    await _psychic_pay(parent, interaction, lang, question=getattr(parent.psychic_button, "question", None))


def zero_outcome_code(maximum: int, loss: int) -> str:
    """What a hit of "loss" means on a hero already at 0 (Pulp, docs/PULP.md 2.16), as a string code."""
    outcome = R.wound_outcome(int(maximum), 0, int(loss)).outcome
    return {"dead": "fx_x_zero_dead", "dying": "fx_x_zero_dying"}.get(outcome, "fx_x_zero_nothing")


def con_text(p, how: str, lang: str, hp_now: Optional[int] = None, hp_max: Optional[int] = None) -> str:
    """The post for a cost that went to the CON roll: waiting for it (hp_now: the hero's hit points now, when known;
    at 0 the post says nothing more can come off them), or its outcome (hp_max: the hero's maximum, for what a
    personal hero's hit at 0 means)."""
    if p.con == CLOSED or (p.pending and not p.hp_part):
        return cost_line(p, lang)
    left = p.spent if p.con == PASSED else p.cost - p.hp_part
    lines = [render("ps_head", lang, name=p.investigator_name, skill=p.skill, how=how, cost=p.cost, mp=left)]
    if p.con == PENDING:
        zero = hp_now is not None and hp_now <= 0
        lines.append(render("ps_pending_zero" if zero else "ps_pending", lang, name=p.investigator_name, hp=p.hp_part))
        if p.power_failed:      # at 0 no hit points would come off, so none are lost for nothing
            lines.append(render("fx_x_ps_ahead_zero" if zero else "ps_for_nothing_ahead", lang))
    elif p.con == PASSED:
        at_zero = p.hp_old is not None and p.hp_old <= 0
        if at_zero and p.campaign_id is None and hp_max is not None:
            # outside a campaign nothing below judges the hit at 0, so the post says what the table judges
            lines.append(render("fx_x_ps_passed_at_zero_personal", lang, name=p.investigator_name, con=p.con_roll,
                                old=p.old, new=p.new, hp=p.hp_part, max=hp_max,
                                what={c: render(zero_outcome_code(hp_max, p.hp_part), c) for c in ("en", "zh")}))
        else:
            code = ("ps_passed_at_zero" if at_zero else
                    "ps_passed_zero" if p.hp_new is not None and p.hp_new <= 0 else "ps_passed")
            lines.append(render(code, lang, name=p.investigator_name, con=p.con_roll, old=p.old, new=p.new,
                                hp=p.hp_part, hp_old=p.hp_old, hp_new=p.hp_new))
        lines.append(render(("fx_x_ps_for_nothing_zero" if at_zero else "ps_for_nothing") if p.power_failed
                            else "ps_works", lang))
    else:
        lines.append(render("ps_failed", lang, name=p.investigator_name, con=p.con_roll, old=p.old, new=p.new))
        if p.campaign_id is None:
            lines.append(render("ps_failed_personal", lang))
    return "\n".join(lines)


def cost_line(p, lang: str, *, posted=False) -> str:
    """One line for the roll's message and its /rolls detail: what the cost took (or that it waits for CON)."""
    if p.con == CLOSED:
        return render("fxca_cost_closed", lang, cost=p.cost, name=p.investigator_name)
    if p.con == PENDING:
        if p.investigator_id is None:
            return render("fx18g_unpaid", lang, cost=p.cost)
        if not p.hp_part:
            return render("fx18f4_covered", lang, cost=p.cost, mp=p.old, name=p.investigator_name)
        return render("ps_line_pending", lang, cost=p.cost, mp=p.cost - p.hp_part, name=p.investigator_name)
    if p.con == PASSED:
        code = "ps_line_passed_zero" if p.hp_old is not None and p.hp_old <= 0 else "ps_line_passed"
        return render(code, lang, cost=p.cost, mp=p.spent, old=p.old, new=p.new, hp=p.hp_part,
                      hp_old=p.hp_old, hp_new=p.hp_new, con=p.con_roll)
    if p.con:
        # A later Luck spend or push can replace the failure. Only /rolls reads the live settlement.
        if posted:
            return render("sfb_cost_result", lang, cost=p.cost, name=p.investigator_name, con=p.con_roll)
        return render("ps_line_failed", lang, cost=p.cost, con=p.con_roll, name=p.investigator_name, old=p.old,
                      new=p.new)
    if p.owed:
        return render("np_line_paid_owed", lang, cost=p.cost, spent=p.spent, owed=p.owed, old=p.old, new=p.new)
    return render("np_line_paid", lang, cost=p.cost, old=p.old, new=p.new)


def roll_lines(conn, roll, lang: str) -> List[str]:
    """The roll message's psychic lines: the cost as it stands, or, while it is offered after a failed skill roll,
    that the power did not work and its cost is still owed."""
    p = stored(conn, roll.id)
    if p is not None:
        return [cost_line(p, lang, posted=True)]
    if offer(conn, roll) and power_failed(conn, roll.id):
        return [render("ps_line_owed", lang)]
    return []


def detail_line(db_path: str, roll_id: int, lang: str) -> Optional[str]:
    """/rolls roll:N: a stored cost, or how to pay after the button has expired."""
    with get_conn(db_path) as conn:
        p = stored(conn, roll_id)
        if p is not None:
            return cost_line(p, lang)
        question = conn.execute("SELECT user_id, campaign_id, investigator_id FROM questions "
                                "WHERE roll_id=? AND kind='psychic.pay' AND status='open' ORDER BY channel_id, question_id LIMIT 1",
                                (roll_id,)).fetchone()
        if question and not dead(conn, question["campaign_id"], question["investigator_id"]):
            try:
                needs_amount(conn, question["user_id"], roll_id)
            except AlreadyPaid:
                pass
            except CharacterError as exc:
                if getattr(exc.args[0], "code", None) == "np_expired":
                    return localize(exc.args[0], lang)
    return None


async def _send(interaction: discord.Interaction, text: str, private: bool, view=None) -> None:
    """The post, split at a line when long (replies.send_parts: nothing cut), the buttons on its last part."""
    if private:
        await replies.private(interaction, text, view, track=True, allowed_mentions=discord.AllowedMentions.none())
        return
    try:
        await announcer.post(interaction, text, view)
    except discord.HTTPException:
        log.warning("Could not post a psychic cost")


def _hp_max(db_path: str, p) -> Optional[int]:
    """A personal hero's maximum hit points (for what a hit at 0 means); None in a campaign or unknown."""
    if p.campaign_id is not None:
        return None
    try:
        with get_conn(db_path) as conn:
            inv = repo.get(conn, p.investigator_id)
        return None if inv is None else resource_max(inv, "hp")
    except Exception:                                   # noqa: BLE001 - only the wording depends on it
        return None


def _hp_now(conn, p) -> Optional[int]:
    """The paying hero's hit points now (in the campaign, or on the personal sheet); None when unknown."""
    try:
        if p.campaign_id is not None:
            svc = CampaignService(conn)
            part = svc._participant(p.campaign_id, p.investigator_id)
            return None if part is None else resource_value(svc._view(part), "hp")
        inv = repo.get(conn, p.investigator_id)
        return None if inv is None else inv.hp
    except Exception:                                   # noqa: BLE001 - only the wording depends on it
        return None


async def show_pending(parent, interaction: discord.Interaction, p, lang: str, private: bool) -> None:
    """The post for a cost above the magic points left, with "Roll CON" for the roller."""
    view = PsychicConView(parent, p, lang, parent_message(parent, interaction))
    with get_conn(parent.db_path) as conn:
        hp = _hp_now(conn, p)
    await _send(interaction, payment_text(p, lang, hp_now=hp), private, view)


def _wound(conn, s, user_id, guild_id, channel_id, lang: str):
    """Capture the failed roll's mark or the successful roll's wound for the follow-up buttons."""
    p, res = s.payment, s.result
    if p.con != PASSED:
        mark = None if p.campaign_id is None else held(conn, p.campaign_id, p.investigator_id).get(UNCONSCIOUS_CON)
        return state_lines(s.states, lang) + "\n" + render("fx12c_conscious_or_luck", lang), mark
    if not p.hp_part:
        return "\n" + render("fx18p_zero", lang), None
    if res is not None:
        c = next((c for c in res.changes if c.field == "hp"), None)
        if c is None:
            return "", None
        top, inv, camp, states = c.maximum, res.investigator, res.campaign.name, res.states
    else:
        inv = PulpService(conn).acting_hero(user_id, guild_id, channel_id).inv
        top, camp, states = PulpService.hit_points(inv)[1], None, ()
    w = res.receipt.wound if res else R.wound_outcome(top, p.hp_old, p.hp_part)
    if p.hp_old is not None and p.hp_old <= 0:      # nothing came off: the hit at 0 as judged, and what it set
        lines = state_lines(states, lang)
        if not lines and res is not None:
            lines = "\n" + render("s1_zero_nothing", lang, name=p.investigator_name, loss=p.hp_part)
        return lines, (w, states, res)
    text = ("\n" + wound_text(p.investigator_name, w, camp, lang, getattr(inv, "talents", ()), applied=True)
            if w.outcome != "hurt" else "") + state_lines(states, lang)
    return text, (w, states, res)


async def with_cost(db, interaction, lang, roll_id, write, post, *, retry=False, question=None, answer="pay", line=None):
    """Collect a contingent answer before rolling. Never commit the cost check,
    a push, a replacement or a Luck spend while its HP payment is unresolved."""
    from apps.discord_bot.play.wounds.hit_resistance import HitChoice
    user = interaction.user.id
    view = None
    from apps.discord_bot.posts.questions import restoring
    resumed = restoring("psychic.hit")
    with get_conn(db) as conn, (question.answering(interaction, answer)
                                if question and not resumed else one_tx(conn)) as tx:
        if resumed:
            check(tx, resumed)
        roll = RollService(tx)._get(roll_id)
        if retry:
            p = retry_payment(tx, roll_id) if roll and roll.subject_key == "CON" else None
        else:
            p = pending_gate(tx, user, roll_id)
        if p and (p.hp_part or resumed) and p.user_id == str(user):
            inv = repo.get(tx, p.investigator_id)
            if inv and (resumed or plan(tx, p.campaign_id, inv, "psychic", p.hp_part).question == "resist"):
                def answer(tx, live, reduce):
                    try:
                        now = retry_payment(tx, roll_id) if retry else pending_gate(tx, user, roll_id)
                    except AlreadyPaid as exc:
                        raise InvalidState(Msg("ps_settled")) from exc
                    if not now or now.cost != p.cost:
                        raise InvalidState(Msg("pulp_changed"))
                    return write(tx, reduce)

                request = resumed["snapshot"]["data"]["request"] if resumed else interaction.id
                view = HitChoice(db, lang, inv, p.campaign_id, request, answer, post,
                                 private=bool(roll.private), owner_only=True)
                view.ask(db, "psychic.hit", "opener", user=user, investigator=inv.id, campaign=p.campaign_id,
                         roll=roll_id, amounts={"hp": inv.hp, "mp": inv.mp}, tx=tx,
                         data=dict(retry=retry, damage=p.hp_part, request=request, line=line,
                                   parent=question.question_id if question else None))
        if view is None:
            if resumed:
                raise InvalidState(Msg("ps_settled"))
            result = write(tx, None)
    if view is None:
        await post(interaction, result, "")
    else:
        text = render("con1b_cost", lang, hero=inv.name, damage=p.hp_part)
        if not retry and question:
            shown = question.question_data["hp"]
            if shown != p.hp_part:
                text += "\n" + render("con1c_short", lang, old=shown, new=p.hp_part)
            question.shown_hp = p.hp_part
        await replies.private(interaction, text, view=view)


class PsychicConView(Question, OwnedView):
    """"Roll CON" for a cost above the magic points left, for the roller; settled once."""

    def __init__(self, parent, p, lang: str, roll_message=None):
        super().__init__(Ctx(db_path=parent.db_path, owner_id=int(p.user_id), guild_id=None, lang=lang))
        self.refusal_name = p.investigator_name         # the hero the public post names
        self.parent, self.roll_id, self.lang, self.roll_message = parent, p.roll_id, lang, roll_message
        self.busy, self.message = False, None
        button = label("ps_btn_con", lang, 80) if p.hp_part else label("np_btn_pay", lang, 80, cost=p.cost)
        self.con_button = discord.ui.Button(label=button, emoji="🎲",
                                            style=discord.ButtonStyle.primary, row=0)
        self.con_button.callback = self._con  # type: ignore[assignment]
        self.add_item(self.con_button)
        with get_conn(parent.db_path) as conn:
            inv = repo.get(conn, p.investigator_id)
        self.ask(parent.db_path, "psychic", "opener", user=p.user_id, investigator=p.investigator_id,
                 campaign=p.campaign_id, roll=p.roll_id, data=dict(cost=p.cost, hp=p.hp_part),
                 amounts=({"mp": inv.mp, "hp": inv.hp} if p.hp_part else {"mp": inv.mp}) if inv else None)

    async def on_timeout(self) -> None:
        await drop_buttons(self)

    async def _settled(self, interaction: discord.Interaction, payment) -> None:
        await replies.private(interaction, f"{render('ps_settled', self.lang)}\n"
                                f"{payment_text(payment, self.lang, hp_max=_hp_max(self.parent.db_path, payment))}")

    async def _con(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.play.rolls.followup_checks import post_stored_check
        lang, db = self.lang, self.parent.db_path
        if self.busy:
            await replies.refuse(interaction, "used", db)
            return
        channel = getattr(interaction, "channel_id", None)
        def write(conn, reduce):
            pending = pending_gate(conn, interaction.user.id, self.roll_id)
            roll = RollService(conn)._get(self.roll_id)
            con_roll, code = None, "np_reason"
            if pending.hp_part:
                _, out = run_check(db, interaction.user.id, interaction.guild_id, channel, CheckArgs("CON"), lang,
                                   interaction.id, judge_dying=False, tx=conn)
                con_roll = out.roll
                code = "ps_reason_passed" if outcome(con_roll).regular_passed else "ps_reason_failed"
            s = settle(conn, interaction.user.id, interaction.guild_id, channel, self.roll_id, con_roll,
                       reason=render(code, lang, skill=roll.subject_label, id=self.roll_id), reduce=reduce)
            if con_roll is None:
                extra, hit = "\n" + render("fx18f4_no_con", lang), None
            else:
                extra, hit = _wound(conn, s, interaction.user.id, interaction.guild_id, channel, lang)
            shown = getattr(self, "shown_hp", self.question_data["hp"])
            if pending.hp_part != shown:
                extra += "\n" + render("con1c_short", lang, old=shown, new=pending.hp_part)
            return roll, con_roll, s, extra, hit

        async def post(interaction, result, note):
            roll, con_roll, s, extra, hit = result
            self.busy = True
            if con_roll is not None:
                await post_stored_check(interaction, db, con_roll, lang)
            self.con_button.disabled = True
            self.stop()
            message = self.message or getattr(interaction, "message", None)
            if message is not None:
                try:
                    await message.edit(content=cost_line(s.payment, self.lang, posted=True), view=self)
                except discord.HTTPException:
                    log.warning("Could not disable Roll CON")
            nxt = _hit_view(db, interaction, lang, s, hit, f"ps:{self.roll_id}")
            await _send(interaction, payment_text(s.payment, lang, hp_max=_hp_max(db, s.payment)) + extra + ("\n" + note if note else ""),
                        bool(roll.private), nxt)
            await redraw_roll(self.parent, self.roll_message)

        try:
            await with_cost(db, interaction, lang, self.roll_id, write, post, question=self)
        except CheckTargetError as e:
            await replies.private(interaction, f"❌ {localize(e.args[0] if e.args else e, lang)}")
            return
        except AlreadyPaid as e:
            await self._settled(interaction, e.payment)
            return
        except CharacterError as e:
            await replies.reply_error(interaction, e, db)
            return



def _hit_view(db: str, interaction: discord.Interaction, lang: str, s, hit, key: str):
    """A failed CON offers Luck to stay conscious. A successful one may cause a wound."""
    from apps.discord_bot.play.wounds.wound_followups import WoundNextView, dying_view
    if s.payment.con == FAILED:
        from apps.discord_bot.play.wounds.wound_followups import ConsciousView
        p = s.payment
        view = ConsciousView(ctx_for(db, interaction, lang), f"nb_conscious:{key}", p.campaign_id,
                             p.investigator_id, p.investigator_name)
        view.psychic_payment = p
        view.psychic_mark = hit
        return view
    if hit is None:
        return None
    w, states, res = hit
    if w.outcome == "con_roll" and (s.payment.hp_old or 0) > 0:
        about = (s.payment.investigator_id, s.payment.investigator_name)
        event = (res.campaign.id, s.payment.investigator_id, res.hp_event_id) if (
            res is not None and res.hp_event_id is not None) else None
        return WoundNextView(ctx_for(db, interaction, lang), key, about, event)
    return dying_view(db, states, lang, key)


async def post_psychic_luck(interaction: discord.Interaction, db: str, s, con_roll, lang: str, pushed: bool = False, *, talent=False) -> None:
    """(p. 83): after Luck on a roll, a psychic cost's CON roll it was is settled again from its success (the
    rest of the cost off hit points, cocbot.pulp.psychic.luck_resettle), posted with the hit's lines and buttons.
    s is what luck_resettle wrote, in the Luck spend's own transaction
    (luck_views.LuckConfirmView; a refusal there spends nothing); None: nothing to say."""
    if s is None:
        return
    channel = getattr(interaction, "channel_id", None)
    try:
        with get_conn(db) as conn:
            extra, hit = _wound(conn, s, interaction.user.id, interaction.guild_id, channel, lang)
    except CharacterError:
        log.warning("Could not read the wound of a psychic cost settled again (roll %s)", con_roll.id)
        extra, hit = "", None
    nxt = _hit_view(db, interaction, lang, s, hit, f"b14l_ps:{con_roll.id}")
    text = render("con1b_talent_paid" if talent else "b15j_ps_push" if pushed else "b14l_ps_luck", lang, name=s.payment.investigator_name, con=con_roll.id) + "\n" + payment_text(
        s.payment, lang, hp_max=_hp_max(db, s.payment)) + extra
    await _send(interaction, text, bool(getattr(con_roll, "private", False)), nxt)


__all__ = ["PsychicAmountModal", "PsychicConView", "con_text", "cost_line", "detail_line", "offer_psychic",
           "payment_text", "post_psychic_luck", "press_psychic", "psychic_label", "roll_lines", "show_pending",
           "psychic_warnings", "with_cost"]
