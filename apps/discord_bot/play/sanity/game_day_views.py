"""Begin a game day, offer rest and handle insanity recovery after rest or development."""
from __future__ import annotations

from dataclasses import asdict

import discord

from apps.discord_bot.posts import announcer, replies
from apps.discord_bot.posts.panels import PANEL_TIMEOUT
from apps.discord_bot.posts.questions import QuestionView

from cocbot import event_kinds as ek
from cocbot.campaigns import sanity_day as SD
from cocbot.campaigns.self_help import phase_event
from cocbot.campaigns.service import CampaignService
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.storage.channel_links import in_thread
from engine.text.i18n import Msg, label, render
from cocbot.rulesets import PULP
from engine.table.console_text import mention


def _period(conn, campaign_id, kind):
    return (phase_event(conn, campaign_id) if kind == SD.INDEFINITE
            else SD.current_day(conn, campaign_id)[0])


def _last_removal(conn, mark):
    # Revert restores the same condition id. A button drawn before the removal stays spent.
    return conn.execute("SELECT MAX(event_id) FROM campaign_events WHERE campaign_id=? "
                        f"AND kind='{ek.CONDITION_REMOVE}' AND ref_id=?", (mark.campaign_id, mark.id)).fetchone()[0]


def _can_recover(entry):
    return entry.investigator.san != 0 and not any(m.bot_key == SD.PERMANENT for m in entry.conditions)


class RecoveryOffers(QuestionView):
    """A separate row of offers so a full page of improvement buttons still fits."""

    def __init__(self, ctx, period, rows):
        super().__init__(timeout=PANEL_TIMEOUT)
        self.message = None
        for name, mark, removed in rows:
            button = discord.ui.Button(label=label("fx18z_end", ctx.lang, 80, name=name, id=mark.id))
            from apps.discord_bot.posts.questions import Decision
            question = Decision(button).ask(ctx.db_path, "recovery", "keeper", campaign=mark.campaign_id,
                                            investigator=mark.investigator_id, channel=ctx.channel_id,
                                            data=dict(period=period, mark=asdict(mark), removed=removed, name=name))
            button.callback = self._end(ctx, period, mark, removed, question)
            self.add_item(button)

    async def on_timeout(self):
        from apps.discord_bot.posts.post_views import drop_buttons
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
                    if (not here or here.id != cid or not _can_recover(entry) or mark not in entry.conditions
                            or removed != _last_removal(conn, mark)
                            or period != _period(conn, cid, mark.bot_key)):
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
    rows = [(e.investigator.name, m, _last_removal(conn, m)) for e in roster if _can_recover(e)
            for m in e.conditions if m.bot_key == kind]
    period = _period(conn, campaign_id, kind)
    code = "fx18z_sleep" if kind == SD.TEMPORARY else "fx18z_phase"
    if kind == SD.INDEFINITE and CampaignService(conn).channel_rules(campaign_id)[1].ruleset == PULP:
        code = "tr2_phase_pulp"
    heading = render(code, ctx.lang)
    posts = []
    for i in range(0, len(rows), 25):
        group = rows[i:i + 25]
        lines = [f"• #{mark.id} **{name}** · {mark.shown(ctx.lang)}" for name, mark, _ in group]
        posts.append(("\n".join([heading, *lines]), RecoveryOffers(ctx, period, group)))
    return posts


async def post_recovery(interaction, posts):
    for text, view in posts:
        send = interaction.followup.send
        await replies.send_parts(send, send, text, view, allowed_mentions=discord.AllowedMentions.none())


def previous_rest(conn, campaign_id, day):
    """Start of yesterday if the Keeper gave that day's rest, including across restarts."""
    previous = conn.execute(f"SELECT ref_id FROM campaign_events WHERE campaign_id=? AND kind='{ek.REST_DAY}' "
                            "AND new_value=? ORDER BY event_id DESC LIMIT 1",
                            (campaign_id, str(day - 1))).fetchone()
    return previous[0] if previous else None


def day_text(conn, campaign_id: int, keeper_id: object, number: int, rows, lang: str) -> str:
    """/keeper day's post."""
    camp = CampaignService(conn)._campaign(campaign_id)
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


async def day_command(db_path: str, interaction: discord.Interaction) -> None:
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
            number, rows = SD.begin_day(conn, interaction.user.id, camp.id)
            text = day_text(conn, camp.id, interaction.user.id, number, rows, ctx.lang)
            day_event = SD.current_day(conn, camp.id)[0]
            offers = recovery_offers(conn, ctx, camp.id)
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    from apps.discord_bot.play.wounds.rest_recovery_views import RestDayView
    try:
        await announcer.post(interaction, text, RestDayView(db_path, ctx.lang, camp.id, day_event))
    except (discord.HTTPException, PermissionError):
        if not in_thread():
            raise
        await replies.private(interaction, render("pp_post_failed", ctx.lang) + "\n" + text)
        return
    await post_recovery(interaction, offers)
