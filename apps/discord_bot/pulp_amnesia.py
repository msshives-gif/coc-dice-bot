"""Lane Am: the post of a bout's Amnesia in a campaign, and its buttons (cocbot.pulp.amnesia; docs/PULP.md "Talents
suspended").

A bout rolled about a participant (the Keeper's "Roll the bout" on a roll or on an INT roll's success, or /pulp table
about a participant) whose result is Amnesia sets the bot's own condition on the hero, and the post says what it means
and how it ends:

* real time (p. 75): for the rolled number of rounds; **Talents return** for a Keeper or the hero's player (the bot
  keeps no round clock);
* summary (p. 76): until a crisis; **Crisis: Luck roll** for the hero's player: an ordinary Luck check, read once; a
  success removes the condition, a failure says to try again after 1D10 rounds (rolled and shown) and leaves the
  button.

The buttons live until the bot restarts (no timeout: a crisis can come hours later); after that the Keeper removes the
condition by hand (the Console's Remove condition), as at any time.
"""
from __future__ import annotations

import logging
from typing import List, Optional, Sequence, Tuple

import discord

from apps.discord_bot.questions import Question, QuestionView, QuestionModal

from apps.discord_bot.views import Ctx, reply_error
from cocbot.rolls.outcome import outcome
from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import label, render
from cocbot.pulp import amnesia as A

log = logging.getLogger(__name__)


async def _say(interaction: discord.Interaction, text: str) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(text, ephemeral=True)
    else:
        await interaction.response.send_message(text, ephemeral=True)


def _keeper(db_path: str, campaign_id: int, user_id: object) -> bool:
    from cocbot.campaigns.service import KEEPER_ROLES, CampaignService
    with get_conn(db_path) as conn:
        return CampaignService(conn).role_of(campaign_id, user_id) in KEEPER_ROLES


def _active(db_path: str, condition_id: int) -> bool:
    with get_conn(db_path) as conn:
        return conn.execute("SELECT 1 FROM campaign_conditions WHERE condition_id=? AND removed_at IS NULL",
                            (int(condition_id),)).fetchone() is not None


class AmnesiaView(QuestionView):
    """The bout's Amnesia post: Talents return (real time) or Crisis: Luck roll (summary)."""

    def __init__(self, db_path: str, lang: str, s: A.Suspension, name: str, player_id: object, tx=None):
        super().__init__(timeout=None)
        self.db_path, self.lang, self.s, self.name, self.player_id = db_path, lang, s, name, str(player_id)
        self.message = None
        self.return_button = self.crisis_button = None
        if s.summary:
            self.crisis_button = discord.ui.Button(label=label("am_btn_crisis", lang, 80), emoji="🍀",
                                                   style=discord.ButtonStyle.primary, row=0)
            self.crisis_button.callback = self._crisis  # type: ignore[assignment]
            self.add_item(self.crisis_button)
        else:
            self.return_button = discord.ui.Button(label=label("am_btn_return", lang, 80), emoji="✨",
                                                   style=discord.ButtonStyle.success, row=0)
            self.return_button.callback = self._return  # type: ignore[assignment]
            self.add_item(self.return_button)
        from dataclasses import asdict
        self.ask(db_path, "amnesia", "opener" if s.summary else "either", campaign=s.campaign_id,
                 investigator=s.investigator_id, user=player_id, condition=s.condition_id,
                 data=dict(name=name, mark=asdict(s)), tx=tx)

    def _ctx(self, interaction: discord.Interaction) -> Ctx:
        return Ctx(db_path=self.db_path, owner_id=interaction.user.id, guild_id=interaction.guild_id, lang=self.lang,
                   channel_id=getattr(interaction, "channel_id", None))

    def _gone(self) -> str:
        """This post's suspension is no longer held: replaced by a later bout's (B10 fix, T6: still held, say how it
        ends), or removed."""
        from cocbot.i18n import Msg, localize
        with get_conn(self.db_path) as conn:
            now = A.held_in(conn, self.s.campaign_id, self.s.investigator_id)
        if now is not None and now.condition_id != self.s.condition_id:
            return localize(Msg("am_replaced", name=self.name, ends=A.ends(now)), self.lang)
        return render("am_gone", self.lang, name=self.name)

    async def _close(self, interaction: discord.Interaction) -> None:
        for item in self.children:
            item.disabled = True        # type: ignore[attr-defined]
        self.stop()
        message = getattr(interaction, "message", None) or self.message
        if message is not None:
            from apps.discord_bot.pulp_next import shown_view
            try:                        # B10 fix, T6: on a joined post the other buttons stay as they are
                await message.edit(view=shown_view(self))
            except discord.HTTPException:
                log.warning("Could not disable the Amnesia buttons")

    async def _return(self, interaction: discord.Interaction) -> None:
        if str(interaction.user.id) != self.player_id and not _keeper(self.db_path, self.s.campaign_id,
                                                                     interaction.user.id):
            await _say(interaction, f"⚠️ {render('am_return_who', self.lang, name=self.name)}")
            return
        try:
            with self.answering(interaction, "return") as conn:
                done = A.end(conn, interaction.user.id, self.s.condition_id)
        except CharacterError as e:
            await reply_error(interaction, e, self._ctx(interaction))
            return
        if not done:
            await _say(interaction, f"⚠️ {self._gone()}")
            await self._close(interaction)
            return
        await interaction.response.send_message(render("am_returned", self.lang, name=self.name),
                                                allowed_mentions=discord.AllowedMentions.none())
        await self._close(interaction)

    async def _crisis(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.pulp_next import post_check_roll
        from apps.discord_bot.pulp_views import rng
        from cocbot.pulp.service import PulpService
        if str(interaction.user.id) != self.player_id:
            await _say(interaction, f"⚠️ {render('am_crisis_who', self.lang, name=self.name)}")
            return
        if not _active(self.db_path, self.s.condition_id):
            await _say(interaction, f"⚠️ {self._gone()}")
            await self._close(interaction)
            return
        try:
            with get_conn(self.db_path) as conn:
                hero = PulpService(conn).acting_hero(interaction.user.id, interaction.guild_id,
                                                      getattr(interaction, "channel_id", None))
        except CharacterError as e:
            await reply_error(interaction, e, self._ctx(interaction))
            return
        if hero.inv.id != self.s.investigator_id:
            await _say(interaction, f"⚠️ {render('nb_switched', self.lang, name=self.name)}")
            return
        from apps.discord_bot.pulp_next import post_stored_check
        from apps.discord_bot.roll_views import CheckArgs, run_check
        from cocbot.characters.check_target import CheckTargetError
        try:
            with self.answering(interaction, "crisis") as conn:
                _, out = run_check(self.db_path, interaction.user.id, interaction.guild_id, interaction.channel_id,
                                   CheckArgs("LUCK"), self.lang, None, judge_dying=False, tx=conn)
                roll = out.roll
                if roll.investigator_id != self.s.investigator_id:
                    from cocbot.characters.service import InvalidState
                    from cocbot.i18n import Msg
                    raise InvalidState(Msg("nb_switched", name=self.name))
                removed = A.crisis_roll(conn, interaction.user.id, self.s.condition_id, roll.id, outcome(roll).passed)
        except (CharacterError, CheckTargetError) as e:
            await reply_error(interaction, e, self._ctx(interaction))
            return
        await post_stored_check(interaction, self.db_path, roll, self.lang)
        if removed is None:
            text = self._gone()
        elif removed:
            text = render("am_crisis_success", self.lang, name=self.name, roll=roll.id)
        else:
            text = render("am_crisis_fail", self.lang, name=self.name, roll=roll.id, rounds=int(rng().randint(1, 10)))
        try:
            retry = AmnesiaView(self.db_path, self.lang, self.s, self.name, self.player_id) if removed is False else None
            await interaction.followup.send(text[:2000], view=retry, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            log.warning("Could not post the crisis Luck roll's reading")
        if removed is not False:
            await self._close(interaction)


def post(db_path: str, actor_id: object, target, table_key: str, entry, rolled: Sequence, lang: str, *, tx=None
         ) -> Tuple[List[str], Optional[AmnesiaView]]:
    """After a bout's result is posted about ``target`` (pulp_table_next.Target): when it is Amnesia and the hero plays in
    the campaign, the condition set, and (the lines to add to the post, its view). For an investigator who is not a Pulp
    hero in a Pulp campaign, a line saying the bot sets nothing (no view). Otherwise ([], None)."""
    if target is None or target.campaign_id is None or not A.is_amnesia(table_key, entry):
        return [], None
    from contextlib import nullcontext
    from cocbot.pulp import table_effects as TE
    rounds = None
    if table_key == "bout_real_time":
        d = TE.duration(entry, rolled)
        rounds = d.total if d is not None else None
        if rounds is None:
            return [], None
    with get_conn(db_path) if tx is None else nullcontext(tx) as conn:
        if not A.applies(conn, target.campaign_id, target.inv):
            return [render("am_not_pulp", lang, name=target.name)], None
        r = conn.execute("SELECT user_id FROM campaign_investigators WHERE campaign_id=? AND investigator_id=? AND "
                         "status='active'", (int(target.campaign_id), int(target.inv.id))).fetchone()
        if r is None:
            return [], None
        s = A.set_from_bout(conn, actor_id, target.campaign_id, target.inv.id, rounds)
    code = "am_set_crisis" if s.summary else "am_set_rounds"
    lines = [render(code, lang, name=target.name, rounds=rounds or 0)]
    return lines, AmnesiaView(db_path, lang, s, target.name, r[0], tx=tx)


__all__ = ["AmnesiaView", "post"]
