"""Reduce a posted Sanity loss with Luck or Resilient and update the remaining decisions."""
from __future__ import annotations

import logging
from dataclasses import asdict
from typing import Optional

import discord

from apps.discord_bot.play.sanity.insane_talent_draw import talent_receipt
from apps.discord_bot.play.sanity.sanity_day_views import SanityButtons, original_post
from apps.discord_bot.play.sanity.sanity_news import onset_event
from apps.discord_bot.posts import announcer, replies
from apps.discord_bot.posts.panels import ConfirmView, Ctx
from apps.discord_bot.posts.questions import Decision, QuestionView

from cocbot.campaigns import event_kinds as ek, questions, sanity_day as SD, sanity_loss as SL
from cocbot.campaigns.concealed import concealed_campaign
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import CharacterError, InvalidState
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label, localize, render
from cocbot.pulp import rules as R
from cocbot.rulesets import PULP
from cocbot.ui.pulp_text import confirm_text, split_message
from cocbot.ui.sanity_loss_text import loss_text

log = logging.getLogger(__name__)


def _ctx(db_path: str, interaction, lang: str) -> Ctx:
    return Ctx(db_path, interaction.user.id, interaction.guild_id, lang, getattr(interaction, "channel_id", None))


def recover_reduction(conn, db_path, user, channel, lang, roll_id, event=None):
    """The loss on the roll is the offer. Only confirming a price needs a question of its own."""
    rec = SL.stored(conn, roll_id)
    if not rec or rec.player_id != str(user) or (event is not None and event != rec.event_id):
        return None, None
    roll = SL._roll(conn, roll_id)
    if (not SL.is_sanity_roll(roll) or str(roll.channel_id) != str(channel)
            or concealed_campaign(conn, roll_id) is not None
            or CampaignService(conn).channel_rules(rec.campaign_id)[1].ruleset != PULP
            or not SL.offers_reduce(conn, rec)):
        return None, None
    try:
        SL.check_reduce(conn, user, roll_id)
    except CharacterError as exc:
        return None, localize(exc.args[0], lang) if event is not None else None
    if SL.reduction(conn, roll_id):
        return None, render("rs3_reduce_done_already", lang) if event is not None else None
    view = ReduceView(db_path, rec, lang)
    view.sanity_post_id = loss_message_id(conn, rec, channel)
    return view, None


def loss_message_id(conn, rec, channel):
    # The original public post is shared by all the decisions on this loss.
    row = conn.execute("SELECT message_id FROM questions WHERE event_id=? AND channel_id=? "
                       "AND kind IN ('int','belief.first','san.bout','reduce') AND message_id IS NOT NULL "
                       "ORDER BY question_id LIMIT 1", (rec.event_id, str(channel))).fetchone()
    return row[0] if row else None


class ReduceView(QuestionView):
    """Pulp: on the posted loss, the roller's "Reduce with Luck" (anyone else is told privately)."""

    def __init__(self, db_path: str, rec: SL.SanityLoss, lang: str):
        super().__init__(timeout=SL.WINDOW_SECONDS)
        self.db_path, self.roll_id, self.lang = db_path, rec.roll_id, lang
        self.event_id, self.loss = rec.event_id, rec.lost     # this post's own loss, never a newer one
        self.reduce_button = discord.ui.Button(label=label("rs3_btn_reduce", lang, 80), emoji="🍀",
                                               custom_id=f"san.reduce:{rec.roll_id}:{rec.event_id}",
                                               style=discord.ButtonStyle.success)
        self.reduce_button.callback = self._press  # type: ignore[assignment]
        self.add_item(self.reduce_button)
        self.message = None

    async def on_timeout(self) -> None:
        """The Sanity buttons it may carry (and its own, expired too) leave the post when time is up."""
        from apps.discord_bot.posts.post_views import drop_buttons
        await drop_buttons(self)

    async def _press(self, interaction: discord.Interaction) -> None:
        lang = replies.language(self.db_path, interaction)
        message = getattr(interaction, "message", None)
        if hasattr(self, "sanity_post_id"):
            message = original_post(self, interaction)
        try:
            with get_conn(self.db_path) as conn:
                rec = SL.check_reduce(conn, interaction.user.id, self.roll_id)
                self._own(rec)
                done = SL.reduction(conn, self.roll_id)
                from cocbot.pulp.service import PulpService
                hero = PulpService(conn).acting_hero(interaction.user.id, interaction.guild_id,
                                                     getattr(interaction, "channel_id", None))
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.db_path)
            return
        if done is not None:
            await replies.private(interaction, f"{render('rs3_reduce_done_already', lang)}\n{loss_text(rec, lang, done)}")
            return
        if not rec.failed:                       # after a success only Resilient reduces (p. 25)
            if "resilient" not in hero.inv.talents:
                await replies.private(interaction, f"⚠️ {render('sw_s_halve_success', lang, name=rec.investigator_name)}")
                return
            await interaction.response.send_modal(ResilientModal(self, rec, lang, message, False))
            return
        if "resilient" in hero.inv.talents:
            await interaction.response.send_modal(ResilientModal(self, rec, lang, message,
                                                                 bool(hero.rules.pulp_halve_san)
                                                                 and rec.halved_from is None))
            return
        await self.prompt(interaction, rec, lang, 0, message)

    async def prompt(self, interaction: discord.Interaction, rec: SL.SanityLoss, lang: str, resilient: int,
                     message, halve: bool = True) -> None:
        """The private confirmation, worded as /pulp sanity's; Confirm reduces and edits the posted loss."""
        from apps.discord_bot.play.luck.pulp_views import close_confirmation
        ctx = _ctx(self.db_path, interaction, lang)
        guild, channel = interaction.guild_id, getattr(interaction, "channel_id", None)
        try:
            with get_conn(self.db_path) as conn:
                rec, plan, held = SL.preview_reduce(conn, interaction.user.id, self.roll_id, guild, channel, resilient,
                                                    halve=halve)
                if message is None and hasattr(self, "sanity_post_id"):
                    message = original_post(self, interaction)
                # Losses with no sibling decision need their own post pointer on Confirm.
                post_id = None if loss_message_id(conn, rec, channel) else getattr(message, "id", None)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        expect = plan.expected()
        view: ConfirmView

        async def confirm(it: discord.Interaction) -> None:
            close_confirmation(view)
            try:
                with view.answering(it, "reduce") as conn:
                    current = SL.stored(conn, self.roll_id)
                    self._own(current)
                    res = SL.reduce(conn, it.user.id, self.roll_id, guild, channel, resilient, expect=expect,
                                    halve=halve)
                    if res.replayed:
                        text = loss_text(current, self.lang, res)
                    else:
                        text, news = self._rejudged(conn, it.user.id, current, res)
                        keep = self._after_reduce(conn, it.user.id, news)
            except CharacterError as e:
                await replies.reply_error(it, e, ctx.db_path)
                return
            if res.replayed:
                await it.response.edit_message(content=f"{render('rs3_reduce_done_already', lang)}\n{text}"[:2000],
                                               embed=None, view=None)
                return
            changes = announcer.Receipt(message=message)
            text = changes.with_text(text)
            recovered = hasattr(self, "sanity_post_id")
            parts = split_message(text)
            if not parts:
                await it.response.edit_message(view=None)
                return
            if not recovered:
                await it.response.edit_message(content=render("rs3_reduce_done", lang), embed=None, view=None)
            updated = False
            if message is not None:
                try:
                    await message.edit(content=parts[0], view=keep if len(parts) == 1 else None,
                                       allowed_mentions=discord.AllowedMentions.none())
                    updated = True
                except discord.HTTPException:
                    log.warning("Could not edit the Sanity loss message after a reduction")
            if updated:
                if recovered:
                    await it.response.edit_message(content=render("rs3_reduce_done", lang), embed=None, view=None)
                if len(parts) > 1:
                    sent = await replies.send_parts(it.followup.send, it.followup.send, "\n".join(parts[1:]), keep,
                                            allowed_mentions=discord.AllowedMentions.none())
                    if keep and getattr(sent, "id", None):
                        self._move_questions(sent.id)
                await self._strike_earlier(it)
            else:
                if not it.response.is_done():
                    await it.response.defer()
                correction = render("sanity_loss_correction", lang, id=self.roll_id) + "\n" + text
                sent = await replies.send_parts(it.followup.send, it.followup.send, correction, keep,
                                        allowed_mentions=discord.AllowedMentions.none())
                if keep and getattr(sent, "id", None):
                    self._move_questions(sent.id)
                await it.edit_original_response(content=render("sanity_reduction_correction", lang, id=self.roll_id),
                                                embed=None, view=None)
            changes.claim()

        async def cancel(it: discord.Interaction) -> None:
            close_confirmation(view)
            await it.response.edit_message(content=render("kp_cancelled", lang), embed=None, view=None)

        view = ConfirmView(ctx, confirm, cancel)
        view.ask(ctx.db_path, "reduce", "opener", user=ctx.owner_id, campaign=rec.campaign_id,
                 investigator=rec.investigator_id, roll=rec.roll_id, event=rec.event_id,
                 data=dict(resilient=resilient, halve=halve), amounts={"luck": expect.luck}, message=post_id)
        embed = discord.Embed(description=confirm_text(plan, lang, held), color=discord.Color.gold())
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    def _own(self, rec: Optional[SL.SanityLoss]) -> None:
        """The roll's stored loss is this post's (a loss reverted and entered again is on its own post,
        with its own button): else refused, nothing spent."""
        if rec is None or rec.event_id != self.event_id:
            raise InvalidState(Msg("fx_y_reduce_stale", loss=self.loss))

    async def _strike_earlier(self, it: discord.Interaction) -> None:
        """A loss posted as more than one message: each earlier message, which still states the old loss, is
        replaced by a line saying it was reduced; one that cannot be edited is said in the channel instead."""
        earlier = getattr(self, "earlier_messages", None) or []
        failed = False
        for msg in earlier:
            if msg is None:
                failed = True
                continue
            try:
                await msg.edit(content=render("s2_reduced_part", self.lang))
            except discord.HTTPException:
                failed = True
        if failed:
            try:
                await it.followup.send(render("s2_reduced_part_stale", self.lang)[:2000])
            except discord.HTTPException:       # pragma: no cover - channel gone
                log.warning("Could not say that the first part of a reduced loss's post is out of date")

    def _rejudged(self, conn, actor_id: object, rec: SL.SanityLoss, res):
        """The loss judged again on what is left of it (sanity_day.rejudge): an insanity only the full loss
        brought is withdrawn (and a Mythos gain made for it), and the edited post shows the reduction, the day's line
        on the day the loss was made, what still stands, and what was withdrawn. (text, the fresh news or None)"""
        from apps.discord_bot.play.sanity.sanity_news import news_lines, withdrawn_lines
        news, withdrawn = None, None
        if rec.event_id is not None:
            withdrawn, news = SD.rejudge(conn, actor_id, rec.campaign_id, rec.investigator_id, rec.event_id, self.lang)
            if rec.hardened_set:
                rec = SL.stored(conn, self.roll_id)
        sb = getattr(self, "sanity_buttons", None)
        int_live = ((sb is not None and sb.int_button is not None or hasattr(self, "sanity_post_id"))
                    and news is not None and news.int_roll
                    and news.san > 0)                   # none at Sanity 0
        earlier = withdrawn is not None and withdrawn.earlier is not None       # nothing announced for it
        lines = news_lines(news, self.lang, button=int_live, earlier=earlier) if news is not None else []
        lines += withdrawn_lines(withdrawn, self.lang)
        text = loss_text(rec, self.lang, res, insanity_line=news is None)
        return "\n".join([text, *lines]), news

    def _move_questions(self, message_id):
        with get_conn(self.db_path) as conn:
            for button in self.children:
                if hasattr(button, "question"):
                    conn.execute("UPDATE questions SET message_id=? WHERE question_id=? AND status='open'",
                                 (message_id, button.question.question_id))
            conn.commit()

    def _after_reduce(self, conn, actor, news) -> Optional[discord.ui.View]:
        """After the reduction, the post keeps its Sanity buttons (sanity_day_views) that still apply: Roll INT
        while what is left of the loss is still 5 or more, the Mythos while the insanity it counts for stands; the
        spent Reduce button shown disabled. None: nothing left to press."""
        self.reduce_button.disabled = True
        self.reduced_news = news
        # A bout and INT name the loss. Mythos and Add name an insanity it caused.
        rows = conn.execute(
            "SELECT question_id, kind, event_id FROM questions WHERE status='open' AND "
            "((event_id=? AND kind IN ('int','belief.first','belief.luck','san.bout','reduce')) OR "
            "(kind IN ('mythos','san.add') AND event_id IN "
            "(SELECT event_id FROM campaign_events WHERE kind=? AND ref_id=?)))",
            (self.event_id, ek.SANITY_INSANITY, self.event_id)).fetchall()
        onset = onset_event(news) if news else None
        standing = {i.event_id for i in news.set_now} if news else set()
        saved = {}
        for key, kind, event in rows:
            if kind == "reduce":
                if key != conn.answering_id:
                    questions.finish(conn, key, "withdrawn", actor, "reduced")
                continue
            if kind == "belief.luck":
                # Opening Convert now used up First-hand. Its private confirmation required an
                # unreduced loss. Replace it with the public decision on what is left.
                questions.finish(conn, key, "stale", actor, "reduced")
                if news and news.loss > 0:
                    prior = questions.get(conn, key)
                    button = getattr(getattr(self, "sanity_buttons", None), "belief_button", None)
                    offer = Decision(button) if button else Decision()
                    channel = prior["channel_id"]
                    offer.ask(self.db_path, "belief.first", "either", tx=conn, user=news.user_id,
                              campaign=news.campaign_id, investigator=news.investigator_id, event=event,
                              channel=channel, message=loss_message_id(conn, news, channel), amounts=("san",),
                              data=dict(news=asdict(news), private=False))
                    saved["belief.first"] = questions.get(conn, offer.question_id)
                continue
            if (not news or news.loss <= 0
                    or kind == "int" and (not news.int_roll or news.int_rolled or news.san <= 0)
                    or kind == "san.bout" and (news.bout_rolled or not (news.again or onset))
                    or kind in ("mythos", "san.add") and event not in standing):
                questions.finish(conn, key, "withdrawn", actor, "reduced")
            else:
                saved[kind] = questions.get(conn, key)
        talent = onset if onset and not talent_receipt(conn, onset) else None
        if hasattr(self, "sanity_post_id") and news:
            self.sanity_buttons = SanityButtons(
                self.db_path, self.lang, news.campaign_id, news.investigator_id, news.name, news,
                int_button="int" in saved, mythos_event=saved.get("mythos", {}).get("event_id"),
                bouts="san.bout" in saved, insanity_event=onset, talent_event=talent,
                belief="belief.first" in saved, saved=saved)
            self.sanity_buttons.attach(self)
        else:
            ids = {q["question_id"] for q in saved.values()}
            for button in self.children:
                if button is self.reduce_button:
                    continue
                decision = getattr(button, "question", None)
                if (decision and decision.question_id not in ids) or (not decision and not talent):
                    self.remove_item(button)
        if any(not b.disabled for b in self.children):
            return self
        self.stop()
        return None


class ResilientModal(announcer.Modal):
    """A hero with the Resilient talent says how many extra points of Luck to spend and, where the campaign allows
    halving, whether to halve first (default yes), as /pulp sanity's resilient: and halve: options."""

    YES, NO = ("yes", "y", "1", "是"), ("no", "n", "0", "否")

    def __init__(self, parent: ReduceView, rec: SL.SanityLoss, lang: str, message, halve_allowed: bool = True):
        super().__init__(title=label("rs3_resilient_title", lang, 45))
        self.custom_id = f"san.resilient:{rec.roll_id}:{rec.event_id}:{self.custom_id}"
        self.parent, self.rec, self.lang, self.message = parent, rec, lang, message
        self.half = R.halve_sanity_loss(rec.loss)[1] if halve_allowed else None
        field = (label("rs3_resilient_field_halve", lang, 45, half=self.half, max=rec.loss) if halve_allowed
                 else label("rs3_resilient_field", lang, 45, max=rec.loss))
        self.points = self.add_text(field, default="0", max_length=3)
        self.halve = None
        if halve_allowed:
            self.halve = self.add_text(label("rs3_halve_field", lang, 45),
                                       default=render("rs3_halve_yes", "en" if lang == "both" else lang), max_length=3)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        text = (self.points.value or "0").strip()
        answer = ((self.halve.value or "yes") if self.halve is not None else "no").strip().lower()
        halve = answer in self.YES
        top = self.half if halve else self.rec.loss
        if not (text.isascii() and text.isdigit()) or int(text) > top or not (halve or answer in self.NO):
            await replies.private(interaction, f"⚠️ {render('rs3_resilient_invalid', self.lang, max=top)}")
            return
        await self.parent.prompt(interaction, self.rec, self.lang, int(text), self.message, halve)
