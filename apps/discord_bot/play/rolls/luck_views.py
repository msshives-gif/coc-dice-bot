"""Confirm a Luck spend and show the result of an earlier spend."""
from __future__ import annotations

import logging
from typing import Optional, Sequence, Tuple

import discord
from engine.table.test_sets import run_set

from engine.discord.post_views import hold
from engine.discord import announcer, delivery, replies, roll_posts
from engine.discord.controls import bare
from apps.discord_bot.posts.questions import QuestionView, restoring
from apps.discord_bot.play.rolls.check_post import roll_embed
from apps.discord_bot.play.rolls.roll_views import roll_view, settle_change

from cocbot.rolls.outcome import outcome
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.text.i18n import label, render
from engine.table import audience
from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
from cocbot.rolls.service import LuckStatus, RollService
from cocbot.ui.roll_text import difficulty_name, actor_name
from cocbot.rolls.combined import shown_numbers, title
from cocbot.pulp import judged as J
from cocbot.campaigns.standing import roll_campaign
from apps.discord_bot.play.post_gate import gate

log = logging.getLogger(__name__)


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
    return render("fx14l_luck_settled", lang, id=roll.id, cost=roll.luck_spent, natural=shown_numbers(roll, True),
                  effective=shown_numbers(roll), level=render(f"lvl_{outcome(roll).rolled.name}", lang),
                  before=ev[0], after=ev[1])


async def settled_reply(interaction: discord.Interaction, db_path: str, roll_id: int, lang: str,
                        display_name: str, fallback: str) -> None:
    """The already-spent reply (settled_already) carries the buttons that follow from the settled
    result (Roll damage, ...), so a failed edit of the roll's post strands nothing; else the fallback words."""
    settled = settled_already(db_path, roll_id, interaction.user.id, lang)
    if settled is None:
        await replies.private(interaction, fallback)
        return
    with get_conn(db_path) as conn:
        roll = RollService(conn)._get(int(roll_id))
    view = roll_view(db_path, roll, display_name, lang) if roll is not None else None
    await replies.private(interaction, settled, view)


async def tell_luck_unseen(interaction: discord.Interaction, roll, who: str, lang: str, view=None) -> None:
    """The public roll message could not be edited after Luck changed the roll: a short correction in the channel;
    when that fails too, the player is told the table did not get it."""
    result = outcome(roll)
    code = "luck_extreme_correction" if not result.waiting and result.level.name == "EXTREME" else "nb_luck_correction"
    text = render(code, lang, who=who, id=roll.id,
                  subject=title(roll) if roll.combined else roll.subject_label,
                  natural=shown_numbers(roll, True), effective=shown_numbers(roll),
                  level=render("fx17b2_pending" if result.waiting else f"lvl_{result.level.name}", lang))
    # A text correction has no roll footer. Leave a hint for a later restart
    # on plain buttons, preserving the ids of persisted questions.
    if view:
        for item in view.children:
            if (isinstance(item, discord.ui.Button) and item.custom_id and ":" not in item.custom_id
                    and not getattr(item, "question", None)):
                item.custom_id = f"roll:{roll.id}:{bare(item.custom_id)}"
    status = await announcer.post(interaction, text, view, fallback=False)
    if status is delivery.Status.SAVED:
        await replies.private(interaction, render("nb_luck_correction_failed", lang))
    return status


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
        about = (roll_campaign(status.roll), status.roll.investigator_id)
        gate(self, db_path, lambda: about)     # the options, not Cancel
        self.cancel_button = discord.ui.Button(label=label("kp_btn_cancel", lang, 80))
        self.cancel_button.callback = self._cancel  # type: ignore[assignment]
        self.add_item(self.cancel_button)

        self.ask(db_path, "luck", "opener", roll=self.roll.id, campaign=about[0], investigator=about[1],
                 user=self.owner, amounts={"luck": status.current_luck},
                 data=dict(version=self.version, display=display_name, extra=list(extra_lines),
                           options=[(o.difficulty, o.cost) for o in status.options]),
                 message=getattr(public_message, "id", None))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await replies.admit(interaction, audience.ACTOR, audience.About(actor=self.owner), self.db_path)

    def _spend(self, difficulty: str):
        async def cb(interaction: discord.Interaction) -> None:
            from apps.discord_bot.play.rolls.psychic_costs import with_cost
            user = interaction.user.id

            def write(tx, reduce):
                with run_set(tx):
                    result = RollService(tx).spend_luck(user, self.roll.id, difficulty, request_id=interaction.id,
                                                        expected_version=self.version)
                    return result, settle_change(tx, interaction, self.db_path, result.roll, J.LUCK, self.lang, reduce)

            async def post(interaction, written, note):
                return await replies.committed(interaction, show(interaction, written, note),
                                               number=self.roll.id, path=self.db_path)

            async def show(interaction, written, note):
                result, (undone, int_now, rec, psy, follow) = written
                r = result.roll
                done = render("luck_spent_done", self.lang, cost=r.luck_spent, natural=shown_numbers(r, True),
                              effective=shown_numbers(r), level=render(f"lvl_{outcome(r).rolled.name}", self.lang),
                              before=result.luck_before, after=result.luck_after)
                shown = dict(self.question_data["options"]).get(difficulty)
                if shown is not None and shown != r.luck_spent:
                    done += "\n" + render("con1c_price", self.lang, old=shown, new=r.luck_spent)
                if result.tick_withdrawn:            # the Luck cost this roll the tick it had set
                    from apps.discord_bot.play.rolls.improvement_views import withdrawn_line
                    done += "\n" + withdrawn_line(self.db_path, result.tick_withdrawn, self.lang)
                if note:
                    done += "\n" + note
                view = None
                from apps.discord_bot.play.rolls.judged_undo import post_undone
                from apps.discord_bot.play.rolls.psychic_costs import post_psychic_luck
                from apps.discord_bot.play.wounds.rest_recovery_views import post_recovery_luck
                private = r.private and self.after is None
                try:
                    if private:
                        embed = roll_embed(self.db_path, r, self.display_name, self.lang, self.extra_lines)
                        view = roll_view(self.db_path, r, self.display_name, self.lang)
                        await interaction.response.edit_message(content=done, embed=embed, view=view)
                    else:
                        await interaction.response.edit_message(content=done, embed=None, view=None)
                except Exception:       # what was settled stands; pressing again shows it
                    log.warning("Could not confirm the Luck spent on roll %s", r.id)
                    await replies.delivery_problem(interaction, r.id, stage="private", path=self.db_path)
                await post_undone(interaction, self.db_path, undone, self.lang, private=private)
                await post_recovery_luck(interaction, rec, self.lang)          # a week's recovery roll
                await post_psychic_luck(interaction, self.db_path, psy, r, self.lang)   # a psychic cost's CON
                from apps.discord_bot.play.sanity.sanity_day_views import post_int_after
                await post_int_after(interaction, self.db_path, int_now, r, self.lang)
                if self.after is not None:
                    partial = getattr(getattr(interaction, "channel", None), "get_partial_message", None)
                    if self.starter_id and partial and not r.opposed_by:
                        from apps.discord_bot.play.combat.combat_luck_views import recovered_after
                        with get_conn(self.db_path) as conn:
                            after = recovered_after(RollService(conn), self.db_path, r, self.lang,
                                                    partial(int(self.starter_id)))
                    else:
                        after = self.after
                    await after(interaction, r, follow)
                    return
                if private:
                    return
                try:
                    message = self.public_message
                    if message is None:
                        with get_conn(self.db_path) as conn:
                            message = roll_posts.original(interaction, conn, r.id)
                    if message is not None:
                        async with delivery.edit_lock(self.db_path, r.channel_id, getattr(message, "id", None)):
                            from apps.discord_bot.play.rolls.roll_actions import current_card
                            embed, view = current_card(self.db_path, r.id, self.display_name, self.lang, self.extra_lines, original=True)
                            content = None
                            if rec is not None:
                                from apps.discord_bot.play.wounds.rest_recovery_views import recovery_change
                                content = recovery_change(rec, self.lang)
                            changes = announcer.Receipt(message=message)
                            changes.attach(embed)
                            await message.edit(content=content, embed=embed, view=view,
                                               allowed_mentions=discord.AllowedMentions.none())
                            delivery.shown(interaction)
                            changes.claim()
                            hold(view, message)
                            return
                except Exception:
                    log.exception("Could not update public roll message for roll %s", r.id)
                    await replies.delivery_problem(interaction, r.id, partial=True, path=self.db_path)
                if view is None:
                    view = roll_view(self.db_path, r, self.display_name, self.lang)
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
                        await replies.private(interaction, settled_already(self.db_path, self.roll.id, user, self.lang)
                                     or render("luck_already_spent", self.lang))
                        return
                    await post(interaction, (receipt, (None, None, None, None, {})), "")
                    return
                await with_cost(self.db_path, interaction, self.lang, self.roll.id, write, post, retry=True,
                                question=self, answer=difficulty)
            except CharacterError as e:
                if self.after is None:                  # with the buttons the result earns
                    await settled_reply(interaction, self.db_path, self.roll.id, self.lang, self.display_name,
                                        replies.error_text(e, self.lang, self.db_path))
                    return
                prior = settled_already(self.db_path, self.roll.id, user, self.lang)
                await replies.private(interaction, prior or replies.error_text(e, self.lang, self.db_path))
                return
        return cb

    async def _cancel(self, interaction: discord.Interaction) -> None:
        try:
            with self.answering(interaction, "cancel", withdrawn=True):
                pass
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.db_path)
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
