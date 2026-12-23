"""Ask whether a bout has ended before applying a Sanity loss or a typed adjustment."""
from __future__ import annotations

import logging

import discord

from engine.discord import replies
from apps.discord_bot.posts.questions import QuestionView

from cocbot.campaigns import sanity_loss as SL
from cocbot.campaigns.sanity_bouts import end_bout, open_bout
from cocbot.campaigns.membership import KEEPER_ROLES
from cocbot.campaigns.service import CampaignService
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.text.i18n import Msg, label, render
from engine.storage.one_tx import one_tx
from cocbot.rolls.outcome import outcome

log = logging.getLogger(__name__)


def bout_running(db_path: str, keeper_id: object, roll_id: int, typed: object):
    """(campaign, bout event, what) of a bout rolled for the investigator this game day that
    may still be running, read before the loss is written; None: none, or a loss that can only be 0. The form's
    refusals (bad notation, not a Keeper, the loss in already) come first, as apply_loss's."""
    with get_conn(db_path) as conn:
        roll = SL.check_press(conn, keeper_id, roll_id)
        success, failure = SL.parse_loss(typed)
        side = failure if failure is not None and not outcome(roll).passed else success
        if side.maximum <= 0 or roll.campaign_id is None or roll.investigator_id is None:
            return None
        found = open_bout(conn, roll.campaign_id, roll.investigator_id)
    return None if found is None else (int(roll.campaign_id), found[0], found[1])


async def ask_bout(interaction: discord.Interaction, modal: "SanityLossModal", found) -> None:
    """The Keeper's private question (no Sanity is lost during a bout, Keeper Rulebook p. 156;
    the bot keeps no round clock), asked before anything is written."""
    name = modal.investigator_name
    try:
        # Claim the form and ask under the same write lock, before either Keeper can submit again.
        with modal.answering(interaction, "forward") as tx:
            SL.check_press(tx, interaction.user.id, modal.roll_id)
            view = BoutQuestionView(modal, found[0], found[1], name)
    except SL.AlreadyApplied as e:
        from apps.discord_bot.play.sanity.sanity_loss_views import _already
        await replies.private(interaction, _already(e.loss, modal.lang, modal.db_path))
        return
    except CharacterError as e:
        await replies.reply_error(interaction, e, modal.db_path)
        return
    await view.present(interaction,
        render("fx13z_bout_question", modal.lang, name=name, bout=found[2], typed=str(modal.loss.value).strip()),
        ephemeral=True)


class BoutQuestionView(QuestionView):
    """The private question, before the loss is written. "The bout is over" marks the bout over
    and enters the loss as the form would have (one post, all its buttons); "Still in the bout: no loss" writes nothing
    and says so in one line in the channel. An expired control reopens the same decision."""

    def __init__(self, modal: "SanityLossModal", campaign_id: int, bout_event: int, name: str, *, answer=None, details=None):
        from apps.discord_bot.play.sanity.sanity_loss_views import SanityLossModal
        super().__init__(timeout=min(SL.WINDOW_SECONDS, 14 * 60))
        self.modal, self.lang = modal, modal.lang
        self.answer = answer
        self.db_path, self.campaign_id, self.bout_event, self.name = modal.db_path, int(campaign_id), int(bout_event), name
        self.done = False
        self.over_button = discord.ui.Button(label=label("sw_s_btn_bout_over", self.lang, 80), emoji="✅",
                                             style=discord.ButtonStyle.secondary)
        self.still_button = discord.ui.Button(label=label("sw_s_btn_bout_still", self.lang, 80), emoji="🌀",
                                              style=discord.ButtonStyle.danger)
        self.over_button.callback = self._over  # type: ignore[assignment]
        self.still_button.callback = self._still  # type: ignore[assignment]
        self.add_item(self.over_button)
        self.add_item(self.still_button)
        with get_conn(self.db_path) as conn:
            iid = self._investigator(conn)
        data = details or getattr(modal, "bout_data", None)
        if isinstance(modal, SanityLossModal):
            data = dict(name=name, loss=modal.loss.value, creature=modal.creature.value)
        self.ask(self.db_path, "bout", "keeper", campaign=campaign_id, investigator=iid, bout=bout_event,
                 roll=getattr(modal, "roll_id", None), data=data,
                 premises={"reducible": data["luck"]} if data and "belief" in data and data.get("luck") else None,
                 amounts=data["values"] if data and "table" in data else None,
                 typed=(data["raw"], data["seen"]) if data and "raw" in data and "seen" in data else None,
                 channel=(data or {}).get("channel", getattr(getattr(modal, "ctx", modal), "channel_id", None)))

    def _keeper(self, interaction) -> bool:
        with get_conn(self.db_path) as conn:
            return CampaignService(conn).role_of(self.campaign_id, interaction.user.id) in KEEPER_ROLES

    async def _gate(self, interaction) -> bool:
        if self.done:
            await replies.private(interaction, f"⚠️ {render('nb_used', self.lang)}")
            return False
        if not self._keeper(interaction):
            await replies.private(interaction, f"⚠️ {render('nt_keeper_only', self.lang)}")
            return False
        return True

    async def _close(self, interaction, code: str) -> None:
        """The question answered: its buttons go, and it says which answer was given."""
        self.done = True
        self.stop()
        try:
            await interaction.response.edit_message(content=render(code, self.lang, name=self.name), view=None)
        except discord.HTTPException:
            # The answer is saved. A press that showed nothing gets the one note (replies.settle).
            log.exception("Could not close the answered bout question")

    async def _over(self, interaction: discord.Interaction) -> None:
        if not await self._gate(interaction):
            return
        if self.answer is not None:
            return await self.answer(interaction, self, True)
        if isinstance(self.modal, TypedLoss):           # a typed change, written with the answer
            await answer_typed(self, interaction, True)
            return
        await self.modal.enter(interaction, said=render("fx13z_bout_over_said", self.lang, name=self.name), bout=self)

    def _investigator(self, conn) -> int:
        r = conn.execute("SELECT investigator_id FROM campaign_events WHERE event_id=?", (self.bout_event,)).fetchone()
        return int(r[0])

    async def _still(self, interaction: discord.Interaction) -> None:
        if not await self._gate(interaction):
            return
        if self.answer is not None:
            return await self.answer(interaction, self, False)
        if isinstance(self.modal, TypedLoss):           # the rest of a typed change, written
            await answer_typed(self, interaction, False)
            return
        try:
            with self.answering(interaction, "still") as tx:
                self.modal.recheck(tx, interaction.user.id)
        except CharacterError as exc:
            await replies.reply_error(interaction, exc, self.db_path)
            return
        await self._close(interaction, "fx13z_bout_still_closed")
        try:
            await interaction.followup.send(render("fx13z_bout_still_said", self.lang, name=self.name)[:2000])
        except discord.HTTPException:
            log.warning("Could not say that no loss was entered during the bout")


class TypedLoss:
    """A Sanity loss typed with `/adjust`, `/keeper adjust` or the Keeper Console's Adjust form, held
    behind the Sanity loss form's own question (BoutQuestionView) while a bout may still be running: nothing is written
    until a Keeper answers.

    the question keeps the campaign, the investigator and that investigator's player it was asked for;
    at either answer recheck() refuses in words, writing nothing, unless that investigator is still that
    player's active participant there. write(conn, with_san) writes the entry in the answer's own transaction (with
    the bout's end on "The bout is over"), so the whole entry is checked before the question closes or anything is
    said; "Still in the bout: no loss" writes the other values typed (hit points, Luck, magic points) without
    the Sanity loss, and None when there are none. post(interaction, result, said) says it where the command would
    have (a quiet Keeper's change stays private)."""

    def __init__(self, db_path: str, lang: str, name: str, write, post, *, campaign_id: int, investigator_id: int,
                 player_id: object, san: str = "", expected_bout=None, details=None):
        self.bout_data = details
        self.db_path, self.lang, self.investigator_name = db_path, lang, name
        self.campaign_id, self.investigator_id, self.player_id = int(campaign_id), int(investigator_id), str(player_id)
        self.write, self.post, self.san = write, post, san
        self.expected_bout = expected_bout

    def recheck(self, conn, user_id: object) -> None:
        p = CampaignService(conn)._participant(self.campaign_id, self.investigator_id)
        if p is None or p.status != "active" or str(p.user_id) != self.player_id:
            raise InvalidState(Msg("fx14l_bout_moved", name=self.investigator_name))
        if self.expected_bout is not None:
            CampaignService(conn).require_keeper(user_id, self.campaign_id)
            current = open_bout(conn, self.campaign_id, self.investigator_id)
            if not current or current[0] != self.expected_bout:
                raise InvalidState(Msg("fx18r_bout_stale"))


async def ask_typed_bout(interaction: discord.Interaction, entry: TypedLoss, campaign_id: int, found, typed: str,
                         public: bool = False, rest: str = "") -> None:
    """The question of ask_bout for a typed loss. A Keeper's is private, as the form's; a player's
    `/adjust` asks in the channel, where a Keeper can answer it (the bot's own reading). rest,
    the other values typed, which "Still in the bout" enters without the Sanity loss."""
    view = BoutQuestionView(entry, campaign_id, found[0], entry.investigator_name)
    code = "fx14l_bout_question_rest" if rest else "fx13z_bout_question"
    text = render(code, entry.lang, name=entry.investigator_name, bout=found[1], typed=typed, rest=rest)
    await view.present(interaction, text[:2000] if public else text, ephemeral=not public)


async def answer_typed(view: "BoutQuestionView", interaction: discord.Interaction, over: bool) -> None:
    """A Keeper's answer to a typed loss's bout question (TypedLoss): checked and written in one
    transaction (the bout's end, then the entry: all of it, or all but the Sanity loss), then the question closes and
    the result is said."""
    entry: TypedLoss = view.modal
    try:
        with view.answering(interaction, "over" if over else "still") as conn:
            with one_tx(conn) as tx:
                entry.recheck(tx, interaction.user.id)
                if over:
                    end_bout(tx, interaction.user.id, view.campaign_id, entry.investigator_id, view.bout_event)
                res = entry.write(tx, over)
    except CharacterError as e:
        await replies.reply_error(interaction, e, view.db_path)
        return
    name = view.name
    if over:
        await view._close(interaction, "fx14l_bout_over_closed")
        said = render("fx13z_bout_over_said", view.lang, name=name)
    elif res is None:
        await view._close(interaction, "fx13z_bout_still_closed")
        said = render("fx13z_bout_still_said", view.lang, name=name)
    else:
        await view._close(interaction, "fx14l_bout_still_closed_rest")
        said = render("fx14l_bout_still_rest", view.lang, name=name, san=entry.san)
    await entry.post(interaction, res, said)
