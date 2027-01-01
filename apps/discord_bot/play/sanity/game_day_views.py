"""Begin a game day, offer rest and handle insanity recovery after rest or development."""
from __future__ import annotations

from dataclasses import asdict

import discord

from engine.discord.post_views import drop_buttons
from engine.discord import announcer, replies
from apps.discord_bot.posts.panels import PANEL_TIMEOUT
from apps.discord_bot.posts.questions import QuestionView

from cocbot import event_kinds as ek
from cocbot.campaigns import sanity_day as SD
from cocbot.campaigns.insanity_offers import can_recover, last_removal, recovery_open, recovery_period
from cocbot.campaigns.service import CampaignService
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from cocbot.campaigns import questions
from engine.text.i18n import Msg, label, render
from cocbot.rulesets import PULP
from engine.table.console_text import mention


class RecoveryOffers(QuestionView):
    """A separate row of offers so a full page of improvement buttons still fits."""

    def __init__(self, ctx, period, rows, *, tx=None):
        super().__init__(timeout=PANEL_TIMEOUT)
        self.message = None
        for name, mark, removed in rows:
            button = discord.ui.Button(label=label("fx18z_end", ctx.lang, 80, name=name, id=mark.id))
            from apps.discord_bot.posts.questions import Decision
            question = Decision(button).ask(ctx.db_path, "recovery", "keeper", tx=tx, campaign=mark.campaign_id,
                                            investigator=mark.investigator_id, channel=ctx.channel_id,
                                            data=dict(period=period, mark=asdict(mark), removed=removed, name=name))
            button.callback = self._end(ctx, period, mark, removed, question)
            self.add_item(button)

    async def on_timeout(self):
        await drop_buttons(self)

    def _end(self, ctx, period, mark, removed, question):
        async def press(interaction):
            actor, cid = interaction.user.id, mark.campaign_id
            try:
                with question.answering(interaction, "end") as conn:
                    svc = CampaignService(conn)
                    entry = svc.entry(actor, cid, mark.investigator_id)
                    # Treatment may have shortened this very mark since the post.
                    here = svc.campaign_for_channel(interaction.channel_id)
                    if (not here or here.id != cid or mark not in entry.conditions
                            or not recovery_open(conn, cid, entry.investigator, entry.conditions, mark.id,
                                                 mark.bot_key, period, removed)):
                        raise InvalidState(Msg("fx18z_stale"))
                    svc.remove_condition(actor, cid, mark.id)
                    remaining = [m.shown(ctx.lang) for m in entry.conditions
                                 if m.id != mark.id and m.bot_key in (SD.TEMPORARY, SD.INDEFINITE)]
            except CharacterError as e:
                await replies.reply_error(interaction, e, ctx.db_path)
                return
            text = render("fx18f2_remaining" if remaining else "fx18z_ended", ctx.lang,
                          name=entry.investigator.name, mark=mark.shown(ctx.lang), remaining=", ".join(remaining))
            await announcer.post(interaction, text if remaining else "")
        return press


def recovery_offers(conn, ctx, campaign_id, kind=SD.TEMPORARY):
    roster = CampaignService(conn).roster(ctx.owner_id, campaign_id)
    rows = [(e.investigator.name, m, last_removal(conn, campaign_id, m.id)) for e in roster
            if can_recover(e.investigator, e.conditions)
            for m in e.conditions if m.bot_key == kind]
    period = recovery_period(conn, campaign_id, kind)
    code = "fx18z_sleep" if kind == SD.TEMPORARY else "fx18z_phase"
    if kind == SD.INDEFINITE and CampaignService(conn).channel_rules(campaign_id)[1].ruleset == PULP:
        code = "tr2_phase_pulp"
    heading = render(code, ctx.lang)
    posts = []
    with one_tx(conn):
        # Day and Rest can offer the same mark. A new period or a mark
        # restored after removal needs a fresh decision instead.
        held = {m.id: (name, m, removed) for name, m, removed in rows}
        current = set()
        for key, in conn.execute(
                "SELECT question_id FROM questions WHERE campaign_id=? AND kind='recovery' AND status='open' "
                "ORDER BY question_id DESC", (campaign_id,)).fetchall():
            data = questions.get(conn, key)["snapshot"]["data"]
            number = (data.get("mark") or {}).get("id")
            if number not in held:
                continue
            name, mark, removed = held[number]
            if (number not in current and data["period"] == period and data["removed"] == removed
                    and data["mark"] == asdict(mark)):
                current.add(number)
            else:
                questions.finish(conn, key, "withdrawn", ctx.owner_id, "superseded")
        rows = [row for number, row in held.items() if number not in current]
        for i in range(0, len(rows), 25):
            group = rows[i:i + 25]
            lines = [f"• #{mark.id} **{name}** · {mark.shown(ctx.lang)}" for name, mark, _ in group]
            posts.append(("\n".join([heading, *lines]), RecoveryOffers(ctx, period, group, tx=conn)))
    return posts


async def post_recovery(interaction, posts):
    for text, view in posts:
        send = interaction.followup.send
        await replies.send_parts(send, send, text, view, ping_it=interaction, allowed_mentions=discord.AllowedMentions.none())


def previous_rest(conn, campaign_id, day):
    """Start of yesterday if the Keeper gave that day's rest, including across restarts."""
    previous = conn.execute(f"SELECT ref_id FROM campaign_events WHERE campaign_id=? AND kind='{ek.REST_DAY}' "
                            "AND new_value=? ORDER BY event_id DESC LIMIT 1",
                            (campaign_id, str(day - 1))).fetchone()
    return previous[0] if previous else None


def day_text(conn, campaign_id: int, keeper_id: object, number: int, rows, lang: str) -> str:
    """/keeper day's post."""
    camp = CampaignService(conn).campaign(campaign_id)
    since = previous_rest(conn, campaign_id, number)
    if since is None:
        lines = [render("s2_day_begin", lang, day=number, campaign=camp.name if camp else "?", keeper=mention(keeper_id))]
    else:
        lines = [render("tr2_day", lang, day=number, campaign=camp.name)]
        changed = {str(uid) for uid, in conn.execute(
            "SELECT p.user_id FROM campaign_events e JOIN campaign_investigators p "
            "ON p.investigator_id=e.investigator_id AND p.campaign_id=e.campaign_id "
            f"WHERE e.campaign_id=? AND e.event_id>? AND (e.kind='{ek.JOIN}' OR e.field IN ('san','cthulhu_mythos'))",
            (campaign_id, since))}
    for r in rows:
        if since is not None and str(r.user_id) not in changed:
            continue
        at = (int(r.san) + 4) // 5 if r.san else None
        code = "s2_day_row" if at else "s2_day_row_none"
        if since is not None:
            code = "tr2_day_row" if at else "tr2_day_row_none"
        lines.append(render(code, lang, name=r.name, user=mention(r.user_id), san="—" if r.san is None else r.san,
                            max="—" if r.maximum is None else r.maximum, at=at))
    if not rows:
        lines.append(render("s2_day_empty", lang))
    return "\n".join(lines)


async def confirm_advance(interaction, ctx, code, items, proceed):
    from apps.discord_bot.posts.panels import ConfirmView

    async def finish(it, go):
        if view.is_finished():
            return await replies.private(it, render("phase_changed", ctx.lang))
        view.stop()
        await it.response.edit_message(content=render("phase_continue" if go else "kp_cancelled", ctx.lang),
                                       embed=None, view=None)
        if go:
            await proceed(it)

    view = ConfirmView(ctx, lambda it: finish(it, True), lambda it: finish(it, False))
    await replies.private(interaction, render(code, ctx.lang, items=", ".join(items)), view=view,
                          allowed_mentions=discord.AllowedMentions.none())


def open_losses(tx, actor, cid):
    from cocbot.campaigns import sanity_loss as loss
    from cocbot.rolls.service import RollService
    svc = RollService(tx)
    rows = tx.execute("SELECT roll_id FROM rolls WHERE campaign_id=? AND subject_key='SAN' "
                      "AND visibility='public' AND (utc_epoch(created_at)>=unixepoch()-? OR roll_id IN "
                      "(SELECT roll_id FROM questions WHERE kind='bout' AND status='open')) ORDER BY roll_id",
                      (cid, loss.WINDOW_SECONDS))
    return [f"#{svc._get(n).shown}" for n, in rows
            if not loss.continued_bout(tx, n) and loss.can_enter(tx, actor, n, decision=loss.pending_bout(tx, n))]


async def day_command(db_path: str, interaction: discord.Interaction, confirmed=None) -> None:
    """/keeper day: in a campaign channel, a Keeper or assistant begins a new game day, posted there."""
    from apps.discord_bot.campaigns.campaign_context import campaign_command_context
    ctx = campaign_command_context(db_path, interaction)
    channel = getattr(interaction, "channel_id", None)
    try:
        with get_conn(db_path) as conn:
            camp = CampaignService(conn).campaign_for_channel(channel)
            if camp is None:
                await replies.private(interaction, render("s2_day_need_channel", ctx.lang))
                return
            with one_tx(conn) as tx:
                CampaignService(tx).require_keeper(interaction.user.id, camp.id)
                state = (camp.id, SD.current_day(tx, camp.id)[0])
                if confirmed and confirmed[0] != state:
                    raise InvalidState(Msg("phase_changed"))
                items = open_losses(tx, interaction.user.id, camp.id)
                warn = items and (not confirmed or not set(items) <= set(confirmed[1]))
                if not warn:
                    number, rows = SD.begin_day(tx, interaction.user.id, camp.id)
                    text = day_text(tx, camp.id, interaction.user.id, number, rows, ctx.lang)
                    day_event = SD.current_day(tx, camp.id)[0]
                    offers = recovery_offers(tx, ctx, camp.id)
        if warn:
            return await confirm_advance(interaction, ctx, "day_pending_losses", items,
                                         lambda it: day_command(db_path, it, (state, items)))
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    from apps.discord_bot.play.wounds.rest_recovery_views import RestDayView
    await announcer.post(interaction, text, RestDayView(db_path, ctx.lang, camp.id, day_event))
    await post_recovery(interaction, offers)
