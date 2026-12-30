"""The private roll list, one viewer's detail and its permitted alternatives."""
from __future__ import annotations

import dataclasses
from typing import Optional

from engine.table import shown_ids
from engine.config import GAME
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.table import audience, results
from engine.table.records import Display
from engine.text import limits
from engine.text.i18n import localize, render
from cocbot import combat as C
from cocbot.campaigns import questions
from cocbot.campaigns.concealed import concealed_campaign
from cocbot.campaigns.membership import roll_access
from cocbot.campaigns.hits import dead
from cocbot.campaigns.service import CampaignService
from cocbot.pulp.psychic import ABANDONED, AlreadyPaid, CLOSED, PASSED, PENDING, needs_amount, stored
from cocbot.pulp.roll_actions import heal_roll, heal_candidates, offer_heal
from cocbot.pulp.psychoanalysis import as_psy, offer_treat, recorded_patient
from cocbot.combat_damage import damage_choices, damage_gate
from cocbot.combat_luck import on_a_post
from cocbot.campaigns.standing import refusal, roll_campaign
from cocbot.campaigns.sanity_loss import can_enter, closed_unentered, expired_message, pending_bout, roll_of_loss
from cocbot.pulp.insane_failures import resisted_hit
from cocbot.pulp.table_effects import halved
from cocbot.rolls.push import can_push
from cocbot.rolls.opposed import answered
from cocbot.rolls.outcome import outcome
from cocbot.rolls.service import Roll, RollService
from cocbot.ui.roll_text import detail_fields, recent_line
from cocbot.pulp.runs import history_grade
from cocbot.pulp.roll_talents import chain_rows
from cocbot.ui.roll_talent_text import roll_talent_field
from cocbot.rolls.improvement import opposed_earns


def campaign_name(conn, roll: Roll) -> Optional[str]:
    if roll.campaign_id is None:
        return None
    camp = CampaignService(conn).campaign(roll.campaign_id)
    return camp.name if camp else None


def outsider_line(conn, roll: Roll, display_name: str, lang: str) -> Optional[str]:
    """Explain a nonparticipant's options in a campaign channel. A Keeper who
    passed a healing check needs the adjustment command instead of join advice."""
    if roll.campaign_id is None or roll.luck_scope != "none":
        return None
    svc = CampaignService(conn)
    camp = svc.campaign(roll.campaign_id)
    if camp is None:
        return None
    if audience.is_gm(svc.conn, camp.id, roll.user_id):
        skill = heal_roll(roll)
        if skill and outcome(skill).passed and not roll.replaced_by and not concealed_campaign(conn, roll.id):
            return render("check_keeper_heal", lang)
        return None
    member = svc.member(camp.id, roll.user_id)
    # the hint (how to join, or the waiting request) only while it is still true when drawn
    if svc.seat(camp.id, roll.user_id) is not None:
        code = "un_check_outsider_was"
    elif member is not None and member.status == "requested":
        code = "un_check_pending"
    else:
        code = "un_check_outsider"
    return render(code, lang, name=roll.investigator_name or display_name, campaign=camp.name)


def cost_line(p, lang: str, *, posted=False) -> str:
    """One line for the roll's message and its /rolls detail: what the cost took (or that it waits for CON)."""
    if p.con == ABANDONED:
        return render("ps_cost_deleted", lang, cost=p.cost)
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
                      hp_old=p.hp_old, hp_new=p.hp_new, con=p.con_shown)
    if p.con:
        # A later Luck spend or push can replace the failure. Only /rolls reads the live settlement.
        if posted:
            return render("sfb_cost_result", lang, cost=p.cost, name=p.investigator_name, con=p.con_shown)
        return render("ps_line_failed", lang, cost=p.cost, con=p.con_shown, name=p.investigator_name, old=p.old,
                      new=p.new)
    if p.owed:
        return render("np_line_paid_owed", lang, cost=p.cost, spent=p.spent, owed=p.owed, old=p.old, new=p.new)
    return render("np_line_paid", lang, cost=p.cost, old=p.old, new=p.new)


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


def _shared_damage(d):
    return d.detail.get("blast_yards") or d.detail.get("shots") or d.detail.get("targets", 1) > 1


def finished_damage(db_path, user, channel, *, roll=None, question=None):
    """A Keeper can still see the final distribution when no picker remains."""
    with get_conn(db_path) as conn:
        if question is None:
            row = conn.execute("SELECT question_id FROM questions WHERE roll_id=? AND channel_id=? "
                               "AND kind='damage.post' ORDER BY question_id DESC LIMIT 1",
                               (roll, str(channel))).fetchone()
            question = questions.get(conn, row[0]) if row else None
        if not question or not questions.allowed(conn, question, user, channel):
            return None
        try:
            questions.check_subject(conn, question)
        except CharacterError:
            return None
        d = C.damage_by_id(conn, question["damage_id"])
        if not d or d.campaign_id != question["campaign_id"] or not _shared_damage(d):
            return None
        d, _ = C.standing_damage(conn, d)
        if C.damage_complete(conn, d):
            return d
    return None


def _display_roll(conn, roll: Roll) -> Roll:
    """Only the audience shown to the roller changes. Actions still use the original roll."""
    if (roll.private and roll.campaign_id and
            roll_access(conn, roll.campaign_id, roll.id, roll.user_id, roll.user_id) == "public"):
        return dataclasses.replace(roll, visibility="public")
    return roll


def loss_line(conn, roll, lang):
    return localize(expired_message(conn, roll), lang) if closed_unentered(conn, roll) else ""


def recent(db_path: str, user_id: int, lang: str, channel=None) -> Display:
    with get_conn(db_path) as conn:
        svc = RollService(conn)
        numbers = results.recent(conn, user_id, channel, per_channel=GAME.commands.rolls_per_channel)
        rolls = svc.with_references([svc.get(user_id, n, links=False) for n in numbers])
        names = {}
        outside = {r.id for r in rolls if outsider_line(conn, r, "", lang) is not None}
        for r in rolls:
            if r.campaign_id and r.campaign_id not in names:
                names[r.campaign_id] = campaign_name(conn, r) or "?"
        grades = {r.id: history_grade(conn, r, lang) for r in rolls}
        rolls = [_display_roll(conn, r) for r in rolls]
    rolls = [dataclasses.replace(r, campaign_id=None, rules_version=None) if r.id in outside else r for r in rolls]
    lines = [recent_line(r, lang, names) + grades[r.id] for r in rolls] or [render("rolls_empty", lang)]
    while len("\n".join(lines)) > limits.DESCRIPTION and len(lines) > 1:
        lines.pop()
    return Display(render("rolls_title", lang), 0x5865F2, tuple(lines), (), "")


def detail(db_path: str, user_id: int, roll_id: int, lang: str, *, show_luck=True) -> Display:
    with get_conn(db_path) as conn:
        svc = RollService(conn)
        roll = svc.get(user_id, roll_id)               # NotFound unless it is the caller's
        incoming = resisted_hit(conn, roll) if roll.private else None
        events = svc.events(user_id, roll_id)
        status = svc.luck_status(user_id, roll_id)
        if status.eligible and not show_luck:
            status = None
        name = campaign_name(conn, roll)
        if outsider_line(conn, roll, "", lang) is not None:     # shown as the result shows it
            name, roll = None, dataclasses.replace(roll, rules_version=None)
        grade = history_grade(conn, roll, lang)
        parts = chain_rows(conn, roll.id)
        talents = roll_talent_field(parts, roll, lang, shown_ids.shown_many(conn, (t.roll_id for t in parts)))
        side = opposed_earns(conn, roll)                                        # the comparison decides
        closed = loss_line(conn, roll, lang)
        roll = _display_roll(conn, roll)
        summary = recent_line(roll, lang, {roll.campaign_id: name} if name else None, time_style="f") + grade
        fields = [(n, v or "—") for n, v in detail_fields(roll, events, status, lang, name,
                                                           opposed_earns=side, conn=conn)]
    if incoming:
        effect = render("fx17d2_half", lang, damage=incoming, half=halved(incoming))
        talents = "\n".join(filter(None, (talents, effect)))
    if talents:
        fields.append((render("rt_field", lang), talents))
    cost = detail_line(db_path, roll.id, lang)
    if cost:
        fields.append((render("ps_detail_field", lang), cost))
    title = render("rolls_detail_title", lang, id=roll.shown, subject=roll.subject_label)
    return Display(title, 0x5865F2, tuple(filter(None, (summary, closed))), tuple(fields), "")


def projection(path, user, channel, number, lang, *, controls, line, show_luck):
    """A permitted action on someone else's roll grants no access to their card."""
    try:
        return detail(path, user, number, lang, show_luck=show_luck), line, None
    except CharacterError:
        if not controls and line is None:
            damage = finished_damage(path, user, channel, roll=number)
            if damage:
                return None, None, damage
            with get_conn(path) as conn:
                roll = RollService(conn)._get(number)
                if (not roll or roll.private or roll.visibility != "public" or not roll.campaign_id
                        or not audience.is_gm(conn, roll.campaign_id, user)):
                    raise
                closed = loss_line(conn, roll, lang)
                if closed:
                    return None, f"#{roll.shown} · {closed}", None
                if pending_bout(conn, number) or can_enter(conn, user, number):
                    return None, render("sanity_elsewhere", lang, id=roll.shown), None
                payment = stored(conn, roll.id)
                if payment and payment.con == ABANDONED:
                    title = render("rolls_detail_title", lang, id=roll.shown, subject=render("ps_detail_field", lang))
                    return None, title + "\n" + cost_line(payment, lang), None
                return None, render("roll_keeper_idle", lang, id=roll.shown, roller=f"<@{roll.user_id}>"), None
        with get_conn(path) as conn:
            roll = RollService(conn)._get(number)
            keeper = roll and roll.campaign_id and audience.is_gm(conn, roll.campaign_id, user)
        hint = render("fx16a_rolls_keeper" if keeper else "con1c_on_roll", lang, id=roll.shown)
        return None, "\n".join(filter(None, (hint, line))), None


# The Sanity follow-ups whose stored event is a loss, or an insanity naming its loss.
SANITY_FOLLOW_UPS = ("int", "san.bout", "mythos", "san.talent", "san.add")


def _question_roll(conn, q):
    """The roll a stored question belongs to: its own, or for a Sanity follow-up the roll whose loss it follows."""
    if q["roll_id"] is not None:
        return q["roll_id"]
    if q["kind"] in SANITY_FOLLOW_UPS and q["event_id"] and q["campaign_id"] and q["investigator_id"]:
        return roll_of_loss(conn, q["campaign_id"], q["investigator_id"], q["event_id"])
    return None


def hint(conn, user, channel, number, question):
    if not number and question is not None:
        found = _question_roll(conn, question)
        number = None if found is None else str(found)
    roll = RollService(conn)._get(int(number)) if number and len(number) <= 18 else None
    if roll is None:
        return None, False
    own = str(roll.user_id) == str(user) and str(roll.channel_id) == str(channel)
    return (roll.shown if own else None), True


def options(conn, roll, user, channel, listed):
    """Live options in the original channel. An old menu can predate a newly injured patient."""
    if (not roll or str(roll.user_id) != str(user) or str(roll.channel_id) != str(channel)
            or refusal(conn, roll_campaign(roll), roll.investigator_id) or on_a_post(conn, roll)):
        return {}
    svc = RollService(conn)
    campaign = roll.luck_scope == "campaign" and not roll.private
    heal = campaign and offer_heal(conn, roll)
    if heal and listed is not None:
        heal = any(inv.id not in listed for inv in heal_candidates(conn, roll))
    treat = campaign and offer_treat(conn, roll) and recorded_patient(conn, as_psy(roll)) is None
    return dict(push=can_push(svc, roll), luck=svc.luck_status(user, roll.id).eligible, heal=heal, treat=treat)


def campaign_post(conn, roll, channel):
    return (not roll.private and roll.channel_id is not None and str(roll.channel_id) == str(channel)
            and roll.campaign_id is not None and roll.luck_scope == "campaign"
            and not refusal(conn, roll.campaign_id, roll.investigator_id))


def pending_damage(conn, roll, channel, lang):
    opposed = roll.opposed_of is not None
    damage = damage_choices(conn, roll, opposed)
    if not damage or C.damage_rolled(conn, roll.id):
        return None, None, None
    if C.before_picks(conn, roll):
        return None, None, render("fx15w_old_roll", lang)
    damage_gate(conn, roll)
    if roll.channel_id is None or str(roll.channel_id) != str(channel):
        return None, None, render("b16b_rolls_damage_elsewhere", lang, id=roll.shown)
    if opposed:
        out = answered(RollService(conn), roll.opposed_of)
        if out is None or out.winner is None or out.winner.id != roll.id:
            return None, None, None
        return None, out, None
    return damage, None, None
