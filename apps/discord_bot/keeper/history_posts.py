"""The Keeper's History lines, revert consequences and hand-offs to play."""
from __future__ import annotations

import re
from functools import partial

import discord

from apps.discord_bot.keeper.campaign_hooks import LEGACY
from engine.table import shown_ids
from engine.discord.campaign_confirmations import ended
from apps.discord_bot.keeper import history_notes
from apps.discord_bot.keeper.console_panels import panel_text
from apps.discord_bot.play.combat.combat_views import show_revert
from apps.discord_bot.play.rolls.roll_views import roll_view
from apps.discord_bot.play.sanity.sanity_day_views import reopened_belief, revert_bouts
from apps.discord_bot.play.sanity.sanity_news import withdrawn_lines
from apps.discord_bot.play.sanity.table_views import reopened_battered
from apps.discord_bot.play.wounds.fatal_first_aid import reopened_choice
from apps.discord_bot.play.wounds.wound_followups import dying_view
from apps.discord_bot.posts.panels import Ctx
from apps.discord_bot.posts.questions import offers
from cocbot.campaigns import questions
from cocbot.campaigns.carried import names as mark_names
from cocbot.campaigns.service import CampaignService
from cocbot.db import question_records
from cocbot.pulp.insane_failures import reopened_roll
from cocbot.pulp.states import dying_added
from cocbot.pulp.tough_guy import revert_note
from cocbot.ui.keeper_text import event_line
from engine.discord import announcer, sheet_receipts, decisions, decision_types, delivery, history, notifications, replies
from engine.discord.post_views import join_views
from engine.errors import InvalidState
from engine.storage.connection import get_conn
from engine.storage.requests import typed
from engine.table import audience
from engine.text import limits
from engine.text.i18n import Msg, label, localized_names, render, timestamp


def browser():
    return history.Browser(_feed, _back, _ask, _warning, followups)


def _feed(tx, place, lang, limit, *, event=None):
    svc = CampaignService(tx)
    camp, _ = svc.get(place.viewer, place.campaign)
    if event is not None:
        svc.require_keeper(place.viewer, place.campaign)
    events = svc.history(place.viewer, place.campaign, place.character, limit=limit,
                         offset=0 if event else place.start, event=event)
    names = svc.history_names(place.viewer, place.campaign, events)
    skills = localized_names(tx)

    def line(e):
        body = event_line(e, lang, names, skills, time_style="R")
        if not e.revertible or camp.status != "active":
            return history.Line(e.id, body)
        return history.Line(e.id, body, event_line(e, lang, names, skills, time_style=None),
                            event_line(e, lang, names, skills))

    people = dict(tx.execute(
        "SELECT p.user_id,i.name FROM campaign_investigators p JOIN investigators i USING(investigator_id) "
        "WHERE p.campaign_id=? AND p.status='active'", (place.campaign,)))
    for user, role in tx.execute("SELECT user_id,role FROM campaign_people WHERE campaign_id=? AND status='active'",
                                 (place.campaign,)):
        if role in audience.gm_roles():
            people[user] = render("kp_role_keeper", lang)
    return history.Reading(names.get(place.character, camp.name), tuple(map(line, events)), names, people)


def _back(it, path, place, lang):
    from apps.discord_bot.keeper.roster_views import console  # the roster also opens History
    return console(Ctx(path, place.viewer, it.guild_id, lang, place.channel), place.campaign, place.character)


def render_history(ctx, campaign_id, investigator_id):
    place = history.Place(ctx.owner_id, ctx.channel_id, campaign_id, investigator_id)
    return history.panel(ctx.db_path, place, ctx.lang)


def _warning(tx, place, line, lang):
    svc = CampaignService(tx)
    event, heal = svc.revert_terms(place.campaign, line.number)
    if heal:
        return _heal_line(heal, lang), {"hp_event": heal.id}
    return "", {"hp_event": None} if svc.removal_source(place.campaign, event) else {}


def _heal_line(heal, lang):
    return render("fx12c_revert_heal", lang, new=heal.new_value, old=heal.old_value)


def _ask(tx, place, lang, line, names, previous, prompt, guild, terms):
    data = dict(event=line.number, names=names, guild=guild, start=place.start, prev=previous, **terms)
    snapshot = dict(data=data, prompt=prompt, premises=None, sets=None, amounts=None)
    return questions.ask(tx, "console", snapshot, "opener_keeper", user=place.viewer, channel=place.channel,
                         campaign=place.campaign, investigator=place.character, event=line.number)


def _accepts(ask):
    data = (ask.snapshot or {}).get("data")
    return bool(ask.campaign and ask.user and ask.event and isinstance(data, dict) and data.get("event") == ask.event)


def _draw(ask, viewer, lang):
    # Earlier questions saved a UTC minute. Change just the timestamp of the event, never the reason.
    prompt = ask.snapshot.get("prompt") or ""
    prefix = f"#{ask.event} · "
    prompt = re.sub(r"(?m)^([^#\n]*" + re.escape(prefix) + r")(\d{4}-\d\d-\d\d \d\d:\d\d)(?= · <@)",
                    lambda match: match[1] + timestamp(match[2]), prompt)
    return decision_types.Drawn(prompt, decision_types.confirmation(
        label("tr3_keeper_confirm", lang, limits.BUTTON_LABEL), label("action_cancel", lang, limits.BUTTON_LABEL),
        danger=True, emoji="✔️"))


def _still(tx, ask, presser):
    svc = CampaignService(tx)
    svc.require_keeper(presser, ask.campaign)
    try:
        sheet_receipts.guard_link(tx, ask.channel, campaign=ask.campaign)
    except sheet_receipts.DestinationChanged as exc:
        raise InvalidState(Msg("history_wrong_table")) from exc
    ev, heal = svc.revert_terms(ask.campaign, ask.event)
    data = ask.snapshot["data"]
    shown = data.get("hp_event")
    if "hp_event" not in data and (source := svc.removal_source(ask.campaign, ev)):
        # Legacy prompts alone recorded the terms. A bilingual question can itself span several lines.
        prompt = ask.snapshot.get("prompt") or ""
        names = {int(k): v for k, v in data["names"].items()}
        for lang in ("en", "zh", "both"):
            if prompt.endswith("\n" + _heal_line(source, lang)):
                shown = source.id
                break
            line = event_line(ev, lang, names)
            minute = str(ev.created_at)[:16].replace("T", " ")
            earlier = line.replace(timestamp(ev.created_at), minute, 1)
            if prompt in (render("history_confirm", lang, line=line), render("history_confirm", lang, line=earlier)):
                break
        else:
            raise InvalidState(Msg("history_new_pick"))
    if shown != (heal.id if heal else None):
        raise InvalidState(Msg("history_new_pick"))
    if ask.character and ev.investigator_id != ask.character:
        raise InvalidState(Msg("action_changed"))


async def _complete(it, path, ask, lang, done, host):
    data = ask.snapshot["data"]
    await history.complete(it, path, ask, lang, done, start=data["start"], previous=data["prev"])


def decision_kinds():
    return (decision_types.Kind("console", audience.ACTOR_IF_GM, _draw, _still, _answer,
                           waiting_label=lambda ask, viewer, lang: None, old=LEGACY, accepts=_accepts,
                           action=lambda ask: dict(event=ask.event), complete=_complete, ended=ended,
                           summary=history_notes.summary,
                           expired=lambda tx, ask: question_records.expired(tx, ask.key)),)


def _answer(call):
    ask, lang = call.ask, call.lang
    data, event_id = ask.snapshot["data"], ask.event
    ctx = Ctx(call.path, int(call.presser), data["guild"], lang, int(call.channel) if call.channel else None)
    names = {int(k): v for k, v in data["names"].items()}
    svc = CampaignService(call.tx)
    quiet = svc.quiet_revert(ask.campaign, event_id)
    typed(render("con1d_revert", lang, event=event_id), quiet=quiet)
    ev = svc.revert(call.presser, ask.campaign, event_id)
    text, view = _consequences(svc, ctx, ev, event_id, names)
    if view:
        # Keep only the identities of the questions this answer opened, including a reused INT check.
        keys = sorted({offer.question_id for offer in offers(view)})
        if keys:
            controls = getattr(view, "all_controls", view.children)
            shared = any((item.custom_id or "").startswith("san.talent:") for item in controls)
            questions.revise(call.tx, ask.key, reopened=keys, **({"talent": True} if shared else {}))
    return decision_types.Outcome(render("history_reverted", lang), result=(text, view, quiet))


def _consequences(svc, ctx, ev, event_id, names):
    states = svc.last_states
    withdrawn = svc.last_withdrawn
    reopened = reopened_roll(svc.conn, ev.reverts_event_id)
    battered = reopened_battered(svc.conn, ctx.db_path, event_id, ctx.lang)
    # the revert left Sanity at 0 and set Permanently insane
    permanent = ("\n" + panel_text(ctx, "fx13x_permanent_set", name=names.get(ev.investigator_id, "?"))
                 if svc.last_permanent_set else "")
    if svc.last_permanent_set and svc.channel_rules(ev.campaign_id)[1].ruleset == "pulp":
        permanent += "\n" + panel_text(ctx, "fx18z_blaze")
    if svc.last_hardened_withdrawn:
        permanent += "\n" + panel_text(ctx, "fx17c_hardened_back", name=names.get(ev.investigator_id, "?"))
    if svc.last_linked_belief:
        code = "fx18q_linked" if svc.last_belief_restored else "fx18q_corrected"
        permanent += "\n" + panel_text(ctx, code, id=svc.last_linked_belief)
    elif svc.last_belief_restored and ev.field == "san":
        permanent += "\n" + panel_text(ctx, "fx17y_restored")
    if svc.last_arrived_kept:       # the marks that arrived with a later join stay
        permanent += "\n" + panel_text(ctx, "fx14m_revert_arrived_kept",
                              name=names.get(ev.investigator_id, "?"),
                              marks=mark_names(svc.last_arrived_kept, ctx.lang))
    # Reverting the hit restores Tough Guy points.
    tough = revert_note(svc.conn, event_id)
    if tough is not None:
        permanent += "\n" + panel_text(ctx, "fx15t_revert_back", name=names.get(tough[0], "?"),
                              off=tough[1], left=tough[2])
    dying = dying_added(states or ())
    post = ""
    if dying:
        hint = "s3_dying_hint" if getattr(dying, "std", False) else "s1_dying_hint"
        post = panel_text(ctx, hint, name=dying.name)
    post += "".join("\n" + line for line in withdrawn_lines(withdrawn, ctx.lang)) + permanent
    # a mark put back carries its buttons (Roll CON (dying), Roll CON (hourly))
    view = dying_view(ctx.db_path, states, ctx.lang, f"rv:{event_id}")
    if battered:
        post += "\n" + panel_text(ctx, "fx18p_battered")
        view = join_views(view, battered)
    if reopened is not None:
        post += "\n" + panel_text(ctx, "fx17x_reopened", id=reopened.shown)
        view = join_views(view, roll_view(ctx.db_path, reopened, reopened.investigator_name, ctx.lang))
    if svc.last_belief_restored:
        view = join_views(view, reopened_belief(ctx.db_path, event_id, ctx.lang))
    if svc.last_fatal_roll:
        choice = reopened_choice(ctx, svc.last_fatal_roll, ev.investigator_id)
        if choice:
            post += "\n" + panel_text(ctx, "fx17w_reopened", name=names[ev.investigator_id],
                               id=shown_ids.shown(svc.conn, svc.last_fatal_roll))
            view = join_views(view, choice)
    bout_lines, bout_view = revert_bouts(ctx.db_path, withdrawn, ctx.lang,
                                         ctx.channel_id)
    post += "".join("\n" + line for line in bout_lines)
    if bout_view is not None:
        view = join_views(view, bout_view)
    return post, view


async def _post(it, path, ask, lang, text, view, quiet):
    receipt = sheet_receipts.Receipt(signed=True)
    if not receipt.text:
        text = history_notes.signed(ask, lang) + text
    mentions = discord.AllowedMentions.none()
    if quiet:
        return await replies.private(it, receipt.with_text(text), view, allowed_mentions=mentions)

    def check(message=None):
        channel = getattr(message, "channel", None) or getattr(it, "channel", None)
        with get_conn(path) as tx:
            sheet_receipts.guard_link(tx, getattr(channel, "id", it.channel_id), campaign=ask.campaign, require_link=True)
            if not audience.is_gm(tx, ask.campaign, it.user.id):
                raise sheet_receipts.DestinationChanged

    async def fallback(body, controls, error):
        # Never send a player's controls or button instructions to the Keeper as a fallback.
        saved = decisions.read(path, ask.key)
        with get_conn(path) as tx:
            note = history_notes.summary(tx, saved, lang, repeat=False)
        text = notifications.failure(it, lang, note or render("history_reverted", lang))
        await replies.private(it, text, allowed_mentions=mentions)
        return delivery.Status.SAVED

    from apps.discord_bot.posts.waiting import RevertedLoss
    from cocbot.campaigns.sanity_loss import roll_of_loss
    subject = None
    if ask.character:
        with get_conn(path) as tx:
            roll = roll_of_loss(tx, ask.campaign, ask.character, ask.event)
            if roll:
                subject = RevertedLoss(ask.campaign, roll)
    status = await announcer.post(it, text, view, receipt=receipt, check=check, fallback=fallback, gm_subject=subject)
    if status is delivery.Status.DELIVERED:
        if subject:
            from apps.discord_bot.play.sanity.sanity_loss_views import refresh_loss
            await refresh_loss(it, path, subject.roll, check)
        await show_revert(path, ask.event, it, check=check)
    return status


def followups(it, path, ask, lang, detail):
    yield partial(_post, it, path, ask, lang, *detail)
