"""A day's rest and weekly wound recovery, including the choice of dice and follow-up Luck posts."""
from __future__ import annotations

import logging
from typing import List, Optional

import discord

from engine.discord.post_views import drop_buttons, hold, join_views
from engine.text.post_text import split_message
from engine.discord import announcer, notifications, sheet_receipts, delivery, replies
from apps.discord_bot.posts.panels import Ctx, PANEL_TIMEOUT
from apps.discord_bot.play.wounds.wake_views import wake_view
from apps.discord_bot.posts.questions import Decision, QuestionView

from cocbot import event_kinds as ek
from cocbot.campaigns import wounds as WD
from cocbot.campaigns.service import CampaignService
from cocbot.characters.check_target import CheckTargetError
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.text.i18n import label, render, timestamp
from cocbot.pulp import states as S
from cocbot.rolls.check_run import CheckArgs, RequestGone, run_check
from engine.table.console_text import mention
from cocbot.ui.wound_text import state_lines
from engine.table import audience

log = logging.getLogger(__name__)


def _held(db_path: str, campaign_id: int, investigator_id: int):
    with get_conn(db_path) as conn:
        return S.held(conn, campaign_id, investigator_id)


# --- a day's rest ---------------------------------------------------------------------------------------------

def rest_text(res: WD.RestResult, keeper_id: object, lang: str, *, brief=False, low_mp=False) -> str:
    if brief:
        lines = [render("tr2_rest", lang, day=res.day)]
        if res.rows and all(r.outcome == "full" for r in res.rows):
            lines.append(render("tr2_rest_none", lang))
    else:
        lines = [render("s3_rest_head", lang, day=res.day, keeper=mention(keeper_id)),
                 render("s3_rest_pulp_note" if res.pulp else "s3_rest_std_note", lang)]
    if low_mp:
        lines.append(render("tr2_mp", lang))
    for r in res.rows:
        if r.old == r.new and not (brief and r.outcome == "full"):
            lines.append("• " + render(f"s3_rest_row_{r.outcome}", lang, name=r.name, old=r.old, new=r.new, max=r.maximum))
        if getattr(r, "quick_off", False):          # Quick Healer not counted (Amnesia)
            lines.append(render("am_rest_quick_off", lang, name=r.name))
    if not res.rows:
        lines.append(render("s2_day_empty", lang))
    return "\n".join(lines) + state_lines(res.states, lang)


async def give_rest(db_path: str, interaction: discord.Interaction, lang: str, campaign_id: int,
                    day_event: Optional[int], question=None) -> bool:
    """The day's rest, for a Keeper of the campaign (the button's and /keeper rest's one path; day_event None: the
    latest day). Posted as the answer, split at a line when long. False: refused (said)."""
    ctx = Ctx(db_path=db_path, owner_id=interaction.user.id, guild_id=interaction.guild_id, lang=lang,
              channel_id=getattr(interaction, "channel_id", None))
    with get_conn(db_path) as conn:
        keeper = audience.is_gm(conn, campaign_id, interaction.user.id)
    if not keeper:
        await replies.refuse(interaction, "gm_only", db_path)
        return False
    try:
        with (question.answering(interaction, "rest") if question else get_conn(db_path)) as conn:
            res = WD.day_rest(conn, interaction.user.id, campaign_id, day_event, replies.language(db_path, interaction))
        with get_conn(db_path) as conn:
            from apps.discord_bot.play.sanity.game_day_views import (
                previous_rest, post_recovery, recovery_offers,
            )
            offers = recovery_offers(conn, ctx, campaign_id)
            since = previous_rest(conn, campaign_id, res.day)
            brief = since is not None
            remind = not brief or conn.execute(
                "SELECT 1 FROM campaign_events WHERE campaign_id=? AND event_id>? "
                f"AND (kind='{ek.JOIN}' OR field='mp') LIMIT 1", (campaign_id, since)).fetchone()
            roster = CampaignService(conn).roster(interaction.user.id, campaign_id)
            low_mp = remind and any(e.investigator.mp is not None and
                                    e.investigator.mp < (e.investigator.derived().mp_max or 0) for e in roster)
            patients = [e.investigator for e in roster if (e.investigator.hp or 0) > 0
                        and any(c.state_key == S.UNCONSCIOUS_CON for c in e.conditions)
                        and not any(c.state_key in (S.DEAD, S.DYING, S.STABILISED) for c in e.conditions)]
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return False
    text = rest_text(res, interaction.user.id, lang, brief=brief, low_mp=low_mp)
    wakes = []
    for inv in patients:
        view = wake_view(db_path, campaign_id, inv.id, inv.name, lang, rest_channel=ctx.channel_id)
        if view:
            view.wake_button.row = len(wakes) % PER_MESSAGE // 5
            wakes.append(view)
    await announcer.post(interaction, text, join_views(*wakes[:PER_MESSAGE]))
    for start in range(PER_MESSAGE, len(wakes), PER_MESSAGE):
        more = join_views(*wakes[start:start + PER_MESSAGE])
        hold(more, await replies.addressed(interaction, interaction.followup.send, (), dict(view=more, wait=True), ()))
    await post_recovery(interaction, offers)
    return True


class RestDayView(QuestionView):
    """/keeper day's post: "A day's rest", for the campaign's Keepers, once (/keeper rest gives the same rest)."""

    def __init__(self, db_path: str, lang: str, campaign_id: int, day_event: int):
        super().__init__(timeout=PANEL_TIMEOUT)
        self.db_path, self.lang, self.campaign_id, self.day_event = db_path, lang, campaign_id, day_event
        self.message = None
        self.rest_button = discord.ui.Button(label=label("s3_btn_rest", lang, 80), emoji="🛏️",
                                             style=discord.ButtonStyle.primary, row=0)
        self.rest_button.callback = self._rest  # type: ignore[assignment]
        self.add_item(self.rest_button)
        self.ask(db_path, "rest", "keeper", amounts=("hp",), campaign=campaign_id, event=day_event)

    async def on_timeout(self) -> None:
        await drop_buttons(self)

    async def _rest(self, interaction: discord.Interaction) -> None:
        if not await give_rest(self.db_path, interaction, self.lang, self.campaign_id, self.day_event, self):
            return
        self.rest_button.disabled = True
        self.stop()
        message = getattr(interaction, "message", None)
        if message is not None:
            try:
                await message.edit(view=self)
            except discord.HTTPException:
                log.warning("Could not disable A day's rest")


async def rest_command(db_path: str, interaction: discord.Interaction) -> None:
    """/keeper rest: in a campaign channel, a Keeper gives the latest game day's rest (as the button on /keeper day's
    post does, once per day)."""
    from apps.discord_bot.campaigns.campaign_context import campaign_command_context
    ctx = campaign_command_context(db_path, interaction)
    with get_conn(db_path) as conn:
        camp = CampaignService(conn).campaign_for_channel(getattr(interaction, "channel_id", None))
    if camp is None:
        await replies.private(interaction, render("s3_rest_need_channel", ctx.lang))
        return
    await give_rest(db_path, interaction, ctx.lang, camp.id, None)


# --- a week's recovery ----------------------------------------------------------------------------------------

PER_MESSAGE = 25            # buttons one message holds (5 rows of 5)


def recovery_lines(campaign_name: str, keeper_id: object, rows, pulp: bool, lang: str, left_out=()):
    """The post: each investigator due the week's roll, the rules, those left out and why, and (past one message's
    buttons) where the rest of the buttons are."""
    lines = [render("s3_rec_head", lang, campaign=campaign_name, keeper=mention(keeper_id))]
    for w in rows:
        lines.append("• " + render("s3_rec_row", lang, name=w.name, user=mention(w.user_id),
                                   hp="—" if w.hp is None else w.hp, max="—" if w.maximum is None else w.maximum))
    if not rows:
        lines.append(render("s3_rec_none_due" if left_out else "s3_rec_none_pulp" if pulp else "s3_rec_none", lang))
    else:
        lines.append(render("s3_rec_rules", lang))
    if left_out:
        if lang == "both":
            lines += [_left_line(left_out, c) for c in ("en", "zh")]
        else:
            lines.append(_left_line(left_out, lang))
    if len(rows) > PER_MESSAGE:
        lines.append(render("s3_rec_more", lang, n=len(rows) - PER_MESSAGE))
    return lines


def _left_line(left_out, lang: str) -> str:
    who = ", ".join(render("s3_rec_left_one", lang, name=name, why=render(f"s3_rec_why_{why}", lang))
                    for name, why in left_out)
    return render("s3_rec_left_out", lang, who=who)


async def post_recovery_luck(interaction: discord.Interaction, rec, lang: str, pushed: bool = False) -> None:
    """After Luck on a roll, a week's recovery roll it was settles again from its final result (the dice the
    better result earns beyond the first); the public line says what changed. rec is what
    WD.luck_resettle wrote, in the Luck spend's own transaction (luck_offers.LuckMenu); None: nothing to say."""
    if rec is None:
        return
    await announcer.post(interaction, recovery_change(rec, lang, pushed),
                         receipt=sheet_receipts.Receipt(interaction, fields={"hp", "condition"}))


def recovery_change(rec, lang, pushed=False):
    text = render("b15j_rec_push" if pushed else "b14l_rec_luck", lang, name=rec.name, level=render(f"lvl_{rec.after.name}", lang),
                  dice=" + ".join(str(d) for d in rec.dice) or "0", gain=sum(rec.dice), old=rec.old, new=rec.new,
                  max=rec.maximum) + state_lines(rec.states, lang)
    return text


def result_text(res: WD.Recovery, lang: str) -> str:
    dice_ = render(f"s3_rec_dice_{dict((b, k) for k, b in WD.RECOVERY_DICE)[res.bp]}", lang)
    if res.candidates:
        dice_ += f" ({', '.join(f'{c:02d}' for c in res.candidates)})"
    head = render("s3_rec_roll", lang, name=res.name, roll=f"{res.roll:02d}", con=res.con, dice=dice_,
                  level=render(f"lvl_{res.level.name}", lang))
    lines = [head]
    if res.fumble:
        lines.append(render("s3_rec_fumble", lang, name=res.name))
    elif not res.success:
        lines.append(render("s3_rec_fail", lang, name=res.name))
    else:
        code = "s3_rec_extreme" if res.extreme else "s3_rec_success"
        lines.append(render(code, lang, name=res.name, dice=" + ".join(str(d) for d in res.dice),
                            gain=sum(res.dice), old=res.old, new=res.new, max=res.maximum))
    return "\n".join(lines) + state_lines(res.states, lang)


class RecoveryDiceView(QuestionView):
    """The dice of one week's roll (private to the presser): one select."""

    def __init__(self, parent: "RecoveryView", investigator_id: int, owner_id: int):
        super().__init__(timeout=PANEL_TIMEOUT)
        self.parent, self.investigator_id, self.owner_id = parent, investigator_id, owner_id
        lang = parent.lang
        options = [discord.SelectOption(label=label(f"s3_rec_dice_{k}", lang, 100),
                                        description=label(f"s3_rec_dice_{k}_why", lang, 100), value=k)
                   for k, _ in WD.RECOVERY_DICE]
        self.select = discord.ui.Select(placeholder=label("s3_rec_pick", lang, 150), options=options, row=0)
        self.select.callback = self._picked  # type: ignore[assignment]
        self.add_item(self.select)
        offer = parent.buttons.get(investigator_id)
        if offer is not None:
            self.question_db = parent.db_path
            self.question_id = offer.question.question_id
            self.tag()
        else:
            self.ask(parent.db_path, "week", "opener", user=owner_id, amounts=("hp",), campaign=parent.campaign_id,
                     investigator=investigator_id, event=parent.post_event)

    async def _picked(self, interaction: discord.Interaction) -> None:
        values = getattr(self.select, "values", None) or []
        if not values:
            return await replies.refuse(interaction, "gone", self.parent.db_path)
        bp = dict(WD.RECOVERY_DICE)[values[0]]
        p = self.parent
        ctx = Ctx(db_path=p.db_path, owner_id=interaction.user.id, guild_id=interaction.guild_id, lang=p.lang,
                  channel_id=getattr(interaction, "channel_id", None))
        # (Keeper Rulebook p. 121): the week's CON roll is the investigator's own CON check, stored and posted
        # with its Luck button (for its player, even when a Keeper pressed); what it heals follows its final result
        from apps.discord_bot.play.rolls.check_post import roll_embed
        from apps.discord_bot.play.rolls.roll_views import roll_view
        try:
            with self.answering(interaction, bp) as conn:
                WD.check_recovery(conn, interaction.user.id, p.campaign_id, p.post_event, self.investigator_id)
                player = CampaignService(conn).participant(p.campaign_id, self.investigator_id).user_id
                _, out = run_check(p.db_path, player, interaction.guild_id, getattr(interaction, "channel_id", None),
                                   CheckArgs("CON", bonus_penalty=bp, talents=False), p.lang, None,
                                   pin=(p.campaign_id, self.investigator_id), judge_dying=False, tx=conn)
                res = WD.roll_recovery(conn, interaction.user.id, p.campaign_id, p.post_event, self.investigator_id,
                                       bp, replies.language(p.db_path, interaction), roll=out.roll)
        except (CharacterError, CheckTargetError, RequestGone) as e:
            if isinstance(e, CharacterError):
                await replies.reply_error(interaction, e, ctx.db_path)
            else:
                await replies.private(interaction, render("b14l_rec_channel", p.lang))
            return
        self.stop()
        roll = out.roll

        async def publish():
            from apps.discord_bot.play.rolls.roll_actions import sent_roll
            await interaction.response.edit_message(content=render("pp_posting_recovery", p.lang), view=None)
            name = interaction.user.display_name
            view = roll_view(p.db_path, roll, name, p.lang)
            kwargs = {"embed": roll_embed(p.db_path, roll, name, p.lang), "allowed_mentions": discord.AllowedMentions.none()}
            if view is not None:
                kwargs["view"] = view
            changes = sheet_receipts.Receipt(interaction)
            kwargs["content"] = changes.with_text(result_text(res, p.lang))
            sent = await changes.followup(interaction, notify=(roll.user_id,), **kwargs)
            await sent_roll(interaction, p.db_path, roll, view, sent, context=dict(name=name))
            changes.claim()

        try:
            status = await replies.committed(interaction, publish(), number=roll.id, path=p.db_path, stage="player")
        finally:
            try:
                await p.spent(self.investigator_id, res)
            except Exception:
                log.exception("Could not refresh recovery panel for roll %s", roll.id)
        if status is delivery.Status.DELIVERED:
            done = render("pp_posted", p.lang)
            try:
                await interaction.edit_original_response(content=done, view=None)
            except (AttributeError, discord.HTTPException, OSError):
                await replies.private(interaction, done)


class RecoveryView(QuestionView):
    """/keeper recovery's post: "Roll recovery: <name>" per investigator due the roll (at most 25 on one message)."""

    def __init__(self, db_path: str, lang: str, campaign_id: int, post_event: int, rows: List[WD.Wounded]):
        super().__init__(timeout=PANEL_TIMEOUT)
        self.db_path, self.lang, self.campaign_id, self.post_event = db_path, lang, campaign_id, post_event
        self.rows = {w.investigator_id: w for w in rows}
        self.content = None
        self.message = None
        self.buttons = {}
        for n, w in enumerate(rows[:PER_MESSAGE]):
            b = discord.ui.Button(label=label("s3_btn_rec", lang, 80, name=w.name), emoji="🩹",
                                  style=discord.ButtonStyle.primary, row=n // 5)
            b.callback = self._press(w)  # type: ignore[assignment]
            mark = _held(db_path, campaign_id, w.investigator_id).get(S.MAJOR_WOUND)
            Decision(b).ask(db_path, "week", "either", user=w.user_id, campaign=campaign_id,
                            investigator=w.investigator_id, event=post_event,
                            condition=mark.condition_id if mark else None, amounts={"hp": w.hp},
                            prompt=render("s3_rec_ask", lang, name=w.name))
            self.buttons[w.investigator_id] = b
            self.add_item(b)

    async def on_timeout(self) -> None:
        await drop_buttons(self)

    def _press(self, w: WD.Wounded):
        async def cb(interaction: discord.Interaction) -> None:
            ctx = Ctx(db_path=self.db_path, owner_id=interaction.user.id, guild_id=interaction.guild_id,
                      lang=self.lang, channel_id=getattr(interaction, "channel_id", None))
            if self.content is None and getattr(interaction, "message", None) is not None:
                self.message = interaction.message
                self.content = getattr(self.message, "content", "")
            try:
                with get_conn(self.db_path) as conn:
                    WD.check_recovery(conn, interaction.user.id, self.campaign_id, self.post_event, w.investigator_id)
            except CharacterError as e:
                await replies.reply_error(interaction, e, ctx.db_path)
                return
            await replies.private(interaction, render("s3_rec_ask", self.lang, name=w.name),
                                  view=RecoveryDiceView(self, w.investigator_id,
                                                                          interaction.user.id))
        return cb

    async def spent(self, investigator_id: int, res: WD.Recovery) -> None:
        b = self.buttons.get(investigator_id)
        if b is None:
            return
        b.disabled = True
        if self.message is not None:
            w = self.rows[investigator_id]
            before = render("s3_rec_row", self.lang, name=w.name, user=mention(w.user_id), hp=w.hp, max=w.maximum)
            cleared = any(c.key == S.MAJOR_WOUND and not c.added for c in res.states)
            code = "tr2_major_cleared" if cleared else "tr2_major_stays"
            status = {c: render(code, c) for c in ("en", "zh")}
            after = render("tr2_week_done", self.lang, name=res.name, hp=res.new, max=res.maximum, status=status)
            if len(self.rows) == 1 and self.content and before in self.content:
                self.content = after
            elif self.content and before in self.content:
                self.content = self.content.replace(before, after, 1)
            else:
                b.label = after[:80]
            try:
                await self.message.edit(view=self, allowed_mentions=discord.AllowedMentions.none(),
                                        **({"content": self.content} if self.content else {}))
            except discord.HTTPException:
                log.warning("Could not disable a Roll recovery button")


async def _post_recovery(db_path: str, first, rest, keeper_id: object, lang: str, camp, *, initial=False,
                         interaction=None, previous=None) -> None:
    """Make the post (WD.post_recovery) and send it: the text split at a line when long, the first 25 buttons on its
    last message, each further 25 on a message of their own."""
    with get_conn(db_path) as conn:
        post = WD.post_recovery(conn, keeper_id, camp.id, previous=previous)
    if previous is not None:
        await interaction.response.edit_message(content=render("pp_posted", lang), embed=None, view=None)
    rows = list(post.rows)
    lines = recovery_lines(camp.name, keeper_id, rows, post.pulp, lang, post.left_out)
    parts = split_message("\n".join(lines))
    view = RecoveryView(db_path, lang, camp.id, post.event, rows) if rows else None
    none = discord.AllowedMentions.none()
    from engine.table import pings
    users = pings.recipients(keeper_id, waiting=(w.user_id for w in rows))
    owners = [None] + [w.user_id if str(w.user_id) in users else None for w in rows]
    notify = notifications.row_owners(lines, owners, parts) if initial else None
    check = notifications.link_guard(interaction, path=db_path) if interaction else None
    await replies.send_parts(first, rest, None, view, parts=parts, allowed_mentions=none, notify_parts=notify,
                             ping_it=interaction, check=check)
    chunks = [rows[i:i + PER_MESSAGE] for i in range(PER_MESSAGE, len(rows), PER_MESSAGE)]
    for n, chunk in enumerate(chunks, start=2):
        more = RecoveryView(db_path, lang, camp.id, post.event, chunk)
        await replies.send_parts(rest, rest, render("s3_rec_part", lang, i=n, n=len(chunks) + 1), more,
                                 check=check, allowed_mentions=none)


async def recovery_command(db_path: str, interaction: discord.Interaction) -> None:
    """/keeper recovery: in a campaign channel, a Keeper posts the week's recovery rolls there. Posted again within
    twelve hours, it names the last post (when, by whom) and asks "Post it again" first."""
    from apps.discord_bot.campaigns.campaign_context import campaign_command_context
    ctx = campaign_command_context(db_path, interaction)
    channel = getattr(interaction, "channel_id", None)
    try:
        with get_conn(db_path) as conn:
            svc = CampaignService(conn)
            camp = svc.campaign_for_channel(channel)
            if camp is None:
                await replies.private(interaction, render("s3_rec_need_channel", ctx.lang))
                return
            svc.require_keeper(interaction.user.id, camp.id)
            last = WD.last_recovery_post(conn, camp.id)
            previous = WD.latest_post(conn, camp.id)
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    if last is None:
        try:
            await _post_recovery(db_path, None, interaction.followup.send,
                                 interaction.user.id, ctx.lang, camp, initial=True, interaction=interaction)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
        return
    from apps.discord_bot.posts.panels import ConfirmView
    from apps.discord_bot.play.luck.pulp_views import close_confirmation
    view: ConfirmView

    async def again(it: discord.Interaction) -> None:
        if view.is_finished():
            return await replies.refuse(it, "used", db_path)
        close_confirmation(view)
        try:
            await _post_recovery(db_path, it.followup.send, it.followup.send, it.user.id, ctx.lang, camp,
                                 interaction=it, previous=previous)
        except CharacterError as e:
            await replies.reply_error(it, e, db_path)

    async def cancel(it: discord.Interaction) -> None:
        if view.is_finished():
            return await replies.refuse(it, "used", db_path)
        close_confirmation(view)
        await it.response.edit_message(content=render("kp_cancelled", ctx.lang), embed=None, view=None)

    view = ConfirmView(ctx, again, cancel)
    view.confirm_button.custom_id = f"week:{ctx.owner_id}:{previous}"
    view.confirm_button.label = label("s3_btn_rec_again", ctx.lang, 80)
    await replies.private(interaction, recent_text(last, camp.name, ctx.lang), view=view,
                          allowed_mentions=discord.AllowedMentions.none())


def recent_text(last, campaign: str, lang: str) -> str:
    """The question before a second recovery post within twelve hours: when (in the reader's own zone) and by whom."""
    at, who = last
    when, at_text = timestamp(at, "R"), timestamp(at)
    return render("s3_rec_recent", lang, campaign=campaign, when=when, at=at_text, who=f"<@{who}>")
