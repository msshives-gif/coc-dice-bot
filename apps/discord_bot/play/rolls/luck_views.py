"""Luck on a side of a comparison, shot or volley. The enclosing post owns the redraw."""
from __future__ import annotations

from typing import Optional, Sequence, Tuple

import discord
from engine.table.test_sets import run_set

from engine.discord import replies
from apps.discord_bot.posts.questions import QuestionView, restoring
from apps.discord_bot.play.rolls.roll_views import settle_change

from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.text.i18n import label, render
from engine.table import audience
from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
from cocbot.rolls.service import LuckStatus, RollService
from cocbot.ui.roll_text import difficulty_name
from cocbot.pulp import judged as J
from cocbot.campaigns.standing import roll_campaign
from apps.discord_bot.play.post_gate import gate
from apps.discord_bot.play.rolls.luck_offers import settled_already, show, cancel


class LuckConfirmView(QuestionView):
    """Private confirmation: one button per reachable difficulty, plus Cancel."""

    def __init__(self, db_path: str, status: LuckStatus, display_name: str, lang: str,
                 public_message: Optional[discord.Message] = None, extra_lines: Sequence[str] = (), *, after):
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
                return await replies.committed(interaction, show(self, interaction, written, note, difficulty),
                                               number=self.roll.id, path=self.db_path)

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
                prior = settled_already(self.db_path, self.roll.id, user, self.lang)
                await replies.private(interaction, prior or replies.error_text(e, self.lang, self.db_path))
                return
        return cb

    async def _cancel(self, interaction):
        await cancel(self, interaction)
