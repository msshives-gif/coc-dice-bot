"""Show the consequences of a roll and post any follow-up for CON, INT or an augmented skill."""
from __future__ import annotations

import logging

import discord

from apps.discord_bot.play.combat.fumbles import fumble_chain_key
from apps.discord_bot.play.rolls.judged_undo import undone_code
from apps.discord_bot.play.wounds.fatal_first_aid import fatal_lines
from apps.discord_bot.play.wounds.wound_followups import ConsciousView, dying_followup
from apps.discord_bot.posts.panels import Ctx
from engine.discord.post_views import hold

from cocbot import event_kinds as ek
from cocbot.campaigns.sanity_int import int_record
from engine.errors import CharacterError
from cocbot.combat_luck import on_a_post
from engine.storage.connection import get_conn
from engine.text.i18n import render
from cocbot.pulp import judged as J
from cocbot.pulp.roll_actions import pulp_action_recorded
from cocbot.pulp.amnesia import held_at
from cocbot.pulp.states import DYING, STABILISED, held_keys, MAJOR_WOUND
from cocbot.pulp.con_checks import dying_roll_outcome
from cocbot.pulp.condition_text import names_text
from cocbot.rolls.outcome import outcome
from cocbot.rolls.push import can_push
from cocbot.rolls.service import RollService
from cocbot.rulesets import PULP

log = logging.getLogger(__name__)


def _int_note(conn, roll) -> str:
    """The INT roll's line on a failure, by the buttons roll_view gives its post (Luck, Push)."""
    svc = RollService(conn)
    try:
        luck = svc.luck_status(roll.user_id, roll.id).eligible and not on_a_post(conn, roll)
    except CharacterError:
        luck = False
    push = can_push(svc, roll)
    return {(True, True): "b16s_int_note", (True, False): "fx16c_int_note_luck", (False, True): "fx16c_int_note_push",
            (False, False): "fx16c_int_note_none"}[(bool(luck), bool(push))]


def consequence_title(conn, roll, lang):
    """Outcomes where the ordinary success/failure heading alone would mislead."""
    if roll.subject_key == "INT":
        rec = int_record(conn, roll)
        if rec and not rec[4]:
            return render("tr2_int_safe", lang, name=roll.investigator_name or "?")
    from apps.discord_bot.play.rolls.psychic_costs import offer_psychic
    if roll.rules.ruleset == PULP and offer_psychic(conn, roll):
        return render("tr2_power_wait", lang, title="{title}")


def result_lines(conn, roll, lang: str):
    """Lines the roll's message adds once a next step was taken on it."""
    out = [render("nb_fumble_ignored", lang)] if pulp_action_recorded(conn, fumble_chain_key(conn, roll.id)) else []
    keys = held_keys(conn, roll.campaign_id, roll.investigator_id)       # informs; never refuses
    if roll.subject_key in ("SAN", "INT"):
        keys = tuple(k for k in keys if k != MAJOR_WOUND)
    dying = dying_roll_outcome(conn, roll.id) if roll.campaign_id is not None else None
    judged = judged_lines(conn, roll, lang)     # a judged roll's outcome, as it now stands
    if dying == "stale":        # the Dying mark no longer fitted; removed, nothing judged
        hp = conn.execute(f"SELECT old_value FROM campaign_events WHERE kind='{ek.DYING_ROLL}' AND ref_id=?",
                          (int(roll.id),)).fetchone()
        out.append(render("fx_x_dying_roll_stale", lang, name=roll.investigator_name or "?",
                          hp=hp[0] if hp else "?"))
    elif judged is not None:
        out += judged
    elif dying is not None:     # a dying hero's ordinary CON check was the dying roll
        out.append(render(f"s1_dying_roll_{dying}", lang, name=roll.investigator_name or "?"))
    elif keys and not _std_state_roll(roll, keys):
        out.append(render("s1_roll_line", lang, name=roll.investigator_name or "?", states=names_text(keys, lang)))
    from apps.discord_bot.play.rolls.psychic_costs import psychic_warnings, roll_lines
    out += roll_lines(conn, roll, lang)     # the cost as it stands (or still owed after a failed roll)
    # Show the loss's INT roll before any Luck spend.
    rec = int_record(conn, roll) if (roll.subject_key or "").upper() == "INT" else None
    if roll.subject_key == "CON" and (judged is not None or dying in ("held", "died")):
        out.append(render("fx18v_regular", lang, target=roll.target))
    if rec is not None:             # a failure's line names only the Luck and Push its post carries
        code = "b16s_int_note_insane" if rec[4] else _int_note(conn, roll)
        out.append(render(code, lang, name=roll.investigator_name or "?"))
    if roll.subject_key == "telekinesis" and not outcome(roll).passed:     # armour is not pushed (P p. 85)
        if can_push(RollService(conn), roll):
            out.append(render("fx14l_tk_no_push", lang))
    out += fatal_lines(conn, roll, lang)
    out += psychic_warnings(conn, roll, lang)
    # Check whether talents were suspended when the hero rolled.
    if roll.rules.ruleset == PULP and held_at(conn, roll.investigator_id, roll.created_at) is not None:
        out.append(render("am_roll_line", lang, name=roll.investigator_name or "?"))
    return out


def judged_lines(conn, roll, lang: str):
    """The lines a judged CON roll (cocbot.pulp.judged), its push or its replacement carries: its
    outcome as it now stands (held, failed, or a failure undone by Luck, a push or a talent). None: none of these (the
    other lines apply; the psychic cost's CON roll is said by its cost's lines); a Pulp dying roll that was not undone
    keeps its own line (s1_dying_roll_*). These rolls may be pushed, so no line says otherwise."""
    if roll.campaign_id is None:
        return None
    name = roll.investigator_name or "?"
    rid = J.root_of(conn, roll)
    j = J.judged(conn, rid)
    if j is None:
        return None
    if j.undone_how is not None and (rid == roll.id or j.undone_by == roll.id):
        out = [render(undone_code(j.kind), lang, name=name, how=render(f"sw_w_how_{j.undone_how}", lang))]
        if j.partial:
            out.append(render("sw_w_undo_partial", lang, name=name))
        return out
    if rid != roll.id:                  # a push or a replacement that did not make it a success
        return [render("sw_w_push_failed", lang, name=name)] if j.failed and not outcome(roll).regular_passed else None
    if j.kind == J.PSYCHIC:             # its outcome is in the cost's lines (psychic_costs.roll_lines)
        return None
    tail: list = []
    if j.kind == J.DYING:
        if roll.rules.ruleset == PULP:
            return [render("s1_dying_roll_died", lang, name=name)] + tail if j.failed else None
        return [render("s1_dying_roll_held" if not j.failed else "sw_w_failed_dying", lang, name=name)] + tail
    return [render(f"sw_w_{'failed' if j.failed else 'held'}_{j.kind}", lang, name=name)] + tail


def _std_state_roll(roll, keys) -> bool:
    """A public CON check by a dying or stabilised 7e investigator in its campaign, which the bot reads as that
    state's roll (wound_views.after_check, or the state's own button): no "the Keeper's call" line on it."""
    return (roll.rules.ruleset != PULP and not roll.private and roll.luck_scope == "campaign"
            and roll.subject_kind == "characteristic" and (roll.subject_key or "").upper() == "CON"
            and bool({DYING, STABILISED} & set(keys)))


async def after_con(db_path: str, interaction: discord.Interaction, roll, lang: str) -> None:
    """A typed CON check that was read as the CON roll to stay conscious (cocbot.pulp.con_checks.
    judge_con_roll) and failed: its follow-up carries Stay conscious (Luck), as the wound's Roll CON does on a failure.
    Nothing otherwise; a failure here leaves the roll and the mark as they stand."""
    try:
        from cocbot.pulp.states import UNCONSCIOUS_CON, held
        with get_conn(db_path) as conn:
            j = J.judged(conn, roll.id) if roll.campaign_id is not None else None
            if j is None or j.kind != J.CON or not j.failed or j.undone_how is not None:
                return
            if UNCONSCIOUS_CON not in held(conn, roll.campaign_id, roll.investigator_id):
                return
        name = roll.investigator_name or "?"
        ctx = Ctx(db_path=db_path, owner_id=int(roll.user_id), guild_id=None, lang=lang)
        view = ConsciousView(ctx, f"nb_conscious:b16s:{roll.id}", roll.campaign_id, roll.investigator_id, name)
        hold(view, await interaction.followup.send(render("b16s_con_typed_failed", lang, name=name)
                                                   + "\n" + render("fx12c_conscious_or_luck", lang), view=view,
                                                   wait=True, allowed_mentions=discord.AllowedMentions.none()))
    except Exception:                                   # noqa: BLE001 - the roll and the mark stand
        log.warning("Could not post Stay conscious for a typed CON roll (roll %s)", getattr(roll, "id", None),
                    exc_info=True)


async def after_read(db_path: str, interaction: discord.Interaction, roll, lang: str) -> None:
    """The one follow-up of an ordinary check the bot read as a roll it judges (run_check, judge_dying):
    the CON roll to stay conscious (after_con) and the Sanity loss's INT roll (sanity_day_views.after_int). Called by
    every path that posts such a check: a typed /check (also a party prompt's player press), a Keeper's press on a party
    prompt, a Keeper's talent pick request. Nothing when the roll was not read."""
    if roll.campaign_id is not None and roll.subject_key == "CON" and roll.rules.ruleset == PULP:
        ctx = Ctx(db_path=db_path, owner_id=int(roll.user_id), guild_id=interaction.guild_id, lang=lang)
        await dying_followup(interaction, ctx, roll)
    await after_con(db_path, interaction, roll, lang)
    from apps.discord_bot.play.sanity.sanity_day_views import after_int
    await after_int(db_path, interaction, roll, lang)


async def after_augment(db_path: str, interaction: discord.Interaction, roll, lang: str) -> None:
    """The Sanity an augmented use cost (cocbot.pulp.augment.settle, written with the roll) read as any
    loss is (the day's total, an insanity it brings, sanity_day_views.follow), posted under the roll when there is
    news. Nothing otherwise; a failure here leaves the roll and the loss as they stand."""
    try:
        from cocbot.pulp.augment import san_line
        with get_conn(db_path) as conn:
            ev = san_line(conn, roll)
        if ev is None:
            return
        from apps.discord_bot.play.sanity.sanity_day_views import follow
        lines, view, _ = follow(db_path, interaction.user.id, roll.campaign_id, roll.investigator_id, ev, lang)
        if not lines:
            return
        kw = {"allowed_mentions": discord.AllowedMentions.none()}
        if view is not None:
            kw["view"] = view
        if getattr(roll, "opposed_of", None):
            from engine.discord import contests
            contests.check_destination(db_path, interaction.channel_id)
        from engine.discord import replies
        hold(view, await replies.addressed(interaction, interaction.followup.send, ("\n".join(lines)[:2000],),
                                            dict(kw, wait=True), ()))
    except Exception:                                   # noqa: BLE001 - the roll and the loss stand
        log.warning("Could not post an augmented use's Sanity (roll %s)", getattr(roll, "id", None), exc_info=True)
        if getattr(roll, "opposed_of", None):
            from engine.discord import replies
            await replies.delivery_problem(interaction, roll.id, partial=True, path=db_path)
