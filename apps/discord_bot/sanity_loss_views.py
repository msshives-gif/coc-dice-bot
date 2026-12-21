"""The "Sanity loss" button of a participant's Sanity check, its form, and the Pulp "Reduce with Luck" button.

Presentation only: cocbot.campaigns.sanity_loss decides and writes (once, in the transaction that writes), and
cocbot.ui.sanity_loss_text words the post. The button sits on the roll's own view (apps.discord_bot.roll_views
.LuckButtonView), which anyone may press; refusals are private. Both buttons work for 30 minutes.
"""
from __future__ import annotations

import logging
from dataclasses import asdict
from typing import Optional

from apps.discord_bot import announcer
import discord

from apps.discord_bot.questions import Decision, Question, QuestionView, QuestionModal
from apps.discord_bot.sanity_day_views import SanityButtons, onset_event, original_post, send_parts
from apps.discord_bot.pulp_table_next import talent_receipt

from apps.discord_bot.keeper_views import ConfirmView
from apps.discord_bot.views import Ctx, reply_error
from cocbot.rolls.outcome import outcome
from cocbot.campaigns import sanity_loss as SL
from cocbot.campaigns import questions, sanity_day as SD
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import label, render
from cocbot.pulp import rules as R
from cocbot.rulesets import PULP
from cocbot.ui.sanity_loss_text import loss_text
from cocbot.ui.pulp_text import split_message

log = logging.getLogger(__name__)


def _lang(db_path: str, interaction) -> str:
    from cocbot.preferences import get_language
    with get_conn(db_path) as conn:
        return get_language(conn, interaction.user.id, getattr(interaction, "locale", None))


def _ctx(db_path: str, interaction, lang: str) -> Ctx:
    return Ctx(db_path, interaction.user.id, interaction.guild_id, lang, getattr(interaction, "channel_id", None))


async def _private(interaction: discord.Interaction, text: str) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(text[:2000], ephemeral=True)
    else:
        await interaction.response.send_message(text[:2000], ephemeral=True)


def _already(rec: SL.SanityLoss, lang: str, db_path: Optional[str] = None) -> str:
    """The press on a roll whose loss stands: the loss as it stands now, and (one that can be reverted) how to enter it
    again. One reduced with Luck is shown reduced, and the route named is /keeper adjust (the button
    cannot take a reduced loss again)."""
    done, given_back_reverted, san_now = None, False, None
    if db_path is not None:
        with get_conn(db_path) as conn:
            done = SL.reduction(conn, rec.roll_id)
            if done is not None and rec.event_id is not None:     # its give-back reverted: the full loss
                from cocbot.campaigns.sanity_day import reduced_to
                from cocbot.campaigns.service import CampaignService
                given_back_reverted = reduced_to(conn, rec.event_id) is None
                p = CampaignService(conn)._participant(rec.campaign_id, rec.investigator_id)
                san_now = None if p is None else p.san
    if given_back_reverted:
        hint = (f"\n{render('fx2_reduce_reverted', lang, loss=rec.loss, san='—' if san_now is None else san_now)}"
                f"\n{render('fx_y_reopen_reduced_hint', lang)}")
        return f"{render('rs3_already', lang)}\n{loss_text(rec, lang, None)}{hint}"
    if done is not None:
        hint = f"\n{render('fx_y_reopen_reduced_hint', lang)}"
    else:
        hint = f"\n{render('rs3_reopen_hint', lang)}" if rec.event_id is not None else ""
    return f"{render('rs3_already', lang)}\n{loss_text(rec, lang, done)}{hint}"


async def press_loss(interaction: discord.Interaction, db_path: str, roll_id: int, refresh=None) -> None:
    """The roll's "Sanity loss" button: Keeper roles only; opens the form. ``refresh`` rebuilds the roll message's
    view once the loss is in (the button leaves it)."""
    lang = _lang(db_path, interaction)
    try:
        with get_conn(db_path) as conn:
            roll = SL.check_press(conn, interaction.user.id, roll_id)
            from cocbot.campaigns.sanity_used import known_names      # the box suggests them
            known = known_names(conn, roll.campaign_id)
            spared = package_reminder(conn, roll.investigator_id, lang)     # what the package spares
    except SL.AlreadyApplied as e:
        await _private(interaction, _already(e.loss, lang, db_path))
        return
    except CharacterError as e:
        await reply_error(interaction, e, _ctx(db_path, interaction, lang))
        return
    await interaction.response.send_modal(SanityLossModal(db_path, roll_id, roll.investigator_name or "?", lang,
                                                          getattr(interaction, "message", None), refresh, known,
                                                          spared))


def package_reminder(conn, investigator_id: Optional[int], lang: str) -> Optional[str]:
    """The one line the Sanity-loss form shows when the investigator's experience package spares some
    Sanity losses (Investigator Handbook pp. 61-62); None without one. The Keeper decides whether it applies."""
    if investigator_id is None:
        return None
    from cocbot.characters import experience
    from cocbot.db import repo_investigators as repo
    inv = repo.get(conn, int(investigator_id))
    t = experience.taken(conn, inv) if inv is not None else None
    if t is None or not t.package.note:
        return None
    if lang == "both":                          # each language its own package name and note, once
        return render("sw_k_loss_protection", lang, package={c: t.label[c] for c in ("en", "zh")},
                      note={c: t.package.note[c] for c in ("en", "zh")})
    code = "zh" if lang == "zh" else "en"
    return render("sw_k_loss_protection", lang, package=t.label[code], note=t.package.note[code])


class SanityLossModal(QuestionModal):
    def __init__(self, db_path: str, roll_id: int, name: str, lang: str, roll_message=None, refresh=None,
                 known=(), spared: Optional[str] = None):
        super().__init__(title=label("rs3_modal_title", lang, 45, name=name))
        self.db_path, self.roll_id, self.lang, self.investigator_name = db_path, int(roll_id), lang, name
        self.roll_message, self.refresh = roll_message, refresh
        if spared:                                  # a line of text above the boxes
            self.add_item(discord.ui.TextDisplay(spared[:4000]))
        self.loss = self.add_text(label("rs3_field", lang, 45), required=True, placeholder="0/1D6",
                                  max_length=SL.MAX_LOSS_TEXT, description=label("hint_sanity_loss", lang, 100))
        # optional; blank, everything as before. A modal box cannot offer a list: the names already used in
        # the campaign are its placeholder, and the post names them on a typo-looking near match.
        from cocbot.campaigns.sanity_used import MAX_CREATURE_TEXT
        hint = ", ".join(known) if known else label("in_field_creature_hint", lang, 100)
        self.creature = self.add_text(label("in_field_creature", lang, 45), max_length=MAX_CREATURE_TEXT,
                                      placeholder=hint if len(hint) <= 100 else hint[:99] + "…")
        with get_conn(db_path) as conn:
            roll = SL._roll(conn, roll_id)
        if roll:
            self.ask(db_path, "loss", "keeper", amounts=("san",), campaign=roll.campaign_id, roll=roll_id,
                     investigator=roll.investigator_id, data=dict(name=name, known=known, spared=spared))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        """While a bout rolled for the investigator may still be running, nothing is written yet: the Keeper is
        asked privately first (BoutQuestionView); else the loss is entered at once (enter)."""
        try:
            found = bout_running(self.db_path, interaction.user.id, self.roll_id, self.loss.value)
        except SL.AlreadyApplied as e:
            await _private(interaction, _already(e.loss, self.lang, self.db_path))
            return
        except CharacterError as e:
            await reply_error(interaction, e, _ctx(self.db_path, interaction, self.lang))
            return
        if found is not None:
            await ask_bout(interaction, self, found)
            return
        await self.enter(interaction)

    def recheck(self, conn, user_id: object) -> None:
        """The bout question's "The bout is over" (BoutQuestionView): the roll still open, its loss still not entered."""
        SL.check_press(conn, user_id, self.roll_id)

    async def enter(self, interaction: discord.Interaction, said: Optional[str] = None,
                    actor: Optional[object] = None, bout=None) -> None:
        """The loss written and posted, with all its buttons. said: the Keeper's answer to the bout
        question, its first line; the post then goes out as a follow-up (the answer itself closed the question).
        actor: the Keeper who set the loss on a party roll prompt, when the press is the player's roll;
        the post then goes out as a follow-up to it."""
        lang = self.lang
        who = interaction.user.id if actor is None else actor
        try:
            loss, creature = getattr(self, "submitted", (self.loss.value, getattr(self.creature, "value", None)))
            text, view = write_loss(self.db_path, who, self.roll_id, loss,
                                    creature or None, lang, bout=bout,
                                    question=bout or self, interaction=interaction)
        except SL.AlreadyApplied as e:
            await _private(interaction, _already(e.loss, lang, self.db_path))
            return
        except CharacterError as e:
            await reply_error(interaction, e, _ctx(self.db_path, interaction, lang))
            return
        if bout is not None:
            await bout._close(interaction, "fx13z_bout_over_closed")
        await announcer.post(interaction, "\n".join(filter(None, (said, text))), view)
        if self.roll_message is not None and self.refresh is not None:
            try:                                    # the roll's message loses its "Sanity loss" button
                view = self.refresh()
                await self.roll_message.edit(view=view)
                from apps.discord_bot.post_views import hold
                hold(view, self.roll_message)
            except discord.HTTPException:           # pragma: no cover - message gone
                log.warning("Could not update the roll message after its Sanity loss")


def write_loss(db_path: str, actor: object, roll_id: int, typed: object, creature: Optional[str], lang: str, *, bout=None, question=None, interaction=None):
    """The form's writer without its post: the loss written once, and what it brings (the day's total, an
    insanity: sanity_day_views.follow) judged and written too, before any Discord call. (the post's text, its view).
    Raises SL.AlreadyApplied or the refusal (CharacterError); nothing is written then."""
    from cocbot.campaigns.sanity_used import near_names
    from cocbot.campaigns.sanity_day import assess
    from cocbot.pulp.one_tx import one_tx
    with get_conn(db_path) as db, (question.answering(interaction, "over" if bout else "loss")
                                    if question else one_tx(db)) as conn:
        roll = SL._roll(conn, roll_id)
        near = near_names(conn, roll.campaign_id, creature) if creature and roll is not None and roll.campaign_id else []
        if bout is not None:
            from cocbot.campaigns.sanity_bouts import end_bout
            bout.modal.recheck(conn, actor)
            end_bout(conn, actor, bout.campaign_id, bout._investigator(conn), bout.bout_event)
        rec = SL.apply_loss(conn, actor, roll_id, typed, creature=creature)
        assessed = assess(conn, actor, rec.campaign_id, rec.investigator_id, rec.event_id, lang)
        pulp = CampaignService(conn).channel_rules(rec.campaign_id)[1].ruleset == PULP
        reducible = pulp and SL.offers_reduce(conn, rec)        # not after a success
        halve = reducible and rec.failed and SL._halving_on(conn, rec)
        if halve:
            luck = CampaignService(conn)._participant(rec.campaign_id, rec.investigator_id).luck
    view = ReduceView(db_path, rec, lang) if reducible else None
    # the day's total, any insanity, and Roll INT for the player (sanity_day_views)
    from apps.discord_bot.sanity_day_views import follow, with_lines
    lines, view, news = follow(db_path, actor, rec.campaign_id, rec.investigator_id,
                               rec.event_id, lang, host=view, assessed=assessed)
    if near:                                    # a new creature name close to one already used
        lines = [render("in_near" if rec.event_id is not None else "in_near_zero", lang, typed=rec.creature,
                        known=", ".join(near)), *lines]     # a loss of 0 has nothing to revert
    text = with_lines(loss_text(rec, lang, insanity_line=news is None), lines)
    if reducible and news:
        from cocbot.campaigns.sanity_day import INDEFINITE
        from cocbot.pulp.rules import halve_sanity_loss
        sb = getattr(view, "sanity_buttons", None)
        affordable = True
        if halve:
            cost, half = halve_sanity_loss(rec.loss)
            mark = news.insanity(INDEFINITE)
            prevents = (mark and not mark.held and news.state.threshold is not None
                        and news.state.lost - rec.lost + half < news.state.threshold)
            affordable = (luck or 0) >= cost
            if not affordable:
                hint = render("sfb_san_short", lang, name=news.name)
            else:
                hint = render("tr2_prevent" if prevents else "tr2_halve", lang, name=news.name, cost=cost, half=half)
        else:
            hint = render("tr2_resilient", lang, name=news.name)
        if affordable and sb and sb.int_button:
            hint += " " + render("s2_int_line_reduce", lang)
        if affordable and sb and sb.belief_button:
            hint += "\n" + render("fx18q_reduce", lang, name=news.name)
        view.luck_hint = hint
        text = hint + "\n" + text
    return text, view


def bout_running(db_path: str, keeper_id: object, roll_id: int, typed: object):
    """(campaign, bout event, what) of a bout rolled for the investigator this game day that
    may still be running, read before the loss is written; None: none, or a loss that can only be 0. The form's
    refusals (bad notation, not a Keeper, the loss in already) come first, as apply_loss's."""
    from cocbot.campaigns.sanity_bouts import open_bout
    success, failure = SL.parse_loss(typed)
    with get_conn(db_path) as conn:
        roll = SL.check_press(conn, keeper_id, roll_id)
        side = failure if failure is not None and not outcome(roll).passed else success
        if side.maximum <= 0 or roll.campaign_id is None or roll.investigator_id is None:
            return None
        found = open_bout(conn, roll.campaign_id, roll.investigator_id)
    return None if found is None else (int(roll.campaign_id), found[0], found[1])


async def ask_bout(interaction: discord.Interaction, modal: "SanityLossModal", found) -> None:
    """The Keeper's private question (no Sanity is lost during a bout, Keeper Rulebook p. 156;
    the bot keeps no round clock), asked before anything is written."""
    name = modal.investigator_name
    view = BoutQuestionView(modal, found[0], found[1], name)
    await view.present(interaction,
        render("fx13z_bout_question", modal.lang, name=name, bout=found[2], typed=str(modal.loss.value).strip())[:2000],
        ephemeral=True)


class BoutQuestionView(QuestionView):
    """The private question, before the loss is written. "The bout is over" marks the bout over
    and enters the loss as the form would have (one post, all its buttons); "Still in the bout: no loss" writes nothing
    and says so in one line in the channel. An expired control reopens the same decision."""

    def __init__(self, modal: "SanityLossModal", campaign_id: int, bout_event: int, name: str, *, answer=None, details=None):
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
        from cocbot.campaigns.service import KEEPER_ROLES
        with get_conn(self.db_path) as conn:
            return CampaignService(conn).role_of(self.campaign_id, interaction.user.id) in KEEPER_ROLES

    async def _gate(self, interaction) -> bool:
        if self.done:
            await _private(interaction, f"⚠️ {render('nb_used', self.lang)}")
            return False
        if not self._keeper(interaction):
            await _private(interaction, f"⚠️ {render('nt_keeper_only', self.lang)}")
            return False
        return True

    async def _close(self, interaction, code: str) -> None:
        """The question answered: its buttons go, and it says which answer was given."""
        self.done = True
        self.stop()
        await interaction.response.edit_message(content=render(code, self.lang, name=self.name), view=None)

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
            await reply_error(interaction, exc, _ctx(self.db_path, interaction, self.lang))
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
                 player_id: object, san: str = "", ready=None, expected_bout=None, details=None):
        self.bout_data = details
        self.db_path, self.lang, self.investigator_name = db_path, lang, name
        self.campaign_id, self.investigator_id, self.player_id = int(campaign_id), int(investigator_id), str(player_id)
        self.write, self.post, self.san = write, post, san
        self.expected_bout = expected_bout
        self.ready = ready      # what the write returned, read again once it is committed (the Console's post text)

    def recheck(self, conn, user_id: object) -> None:
        from cocbot.characters.service import InvalidState
        from cocbot.i18n import Msg
        p = CampaignService(conn)._participant(self.campaign_id, self.investigator_id)
        if p is None or p.status != "active" or str(p.user_id) != self.player_id:
            raise InvalidState(Msg("fx14l_bout_moved", name=self.investigator_name))
        if self.expected_bout is not None:
            from cocbot.campaigns.sanity_bouts import open_bout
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
    await view.present(interaction,
        render(code, entry.lang, name=entry.investigator_name, bout=found[1], typed=typed, rest=rest)[:2000],
        ephemeral=not public)


async def answer_typed(view: "BoutQuestionView", interaction: discord.Interaction, over: bool) -> None:
    """A Keeper's answer to a typed loss's bout question (TypedLoss): checked and written in one
    transaction (the bout's end, then the entry: all of it, or all but the Sanity loss), then the question closes and
    the result is said."""
    from cocbot.campaigns.sanity_bouts import end_bout
    from cocbot.pulp.one_tx import one_tx
    entry: TypedLoss = view.modal
    try:
        with view.answering(interaction, "over" if over else "still") as conn:
            with one_tx(conn) as tx:
                entry.recheck(tx, interaction.user.id)
                if over:
                    end_bout(tx, interaction.user.id, view.campaign_id, entry.investigator_id, view.bout_event)
                res = entry.write(tx, over)
            if res is not None and entry.ready is not None:
                res = entry.ready(res)
    except CharacterError as e:
        await reply_error(interaction, e, _ctx(view.db_path, interaction, view.lang))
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


def recover_reduction(conn, db_path, user, channel, lang, roll_id, event=None):
    """The loss on the roll is the offer. Only confirming a price needs a question of its own."""
    from cocbot.campaigns.concealed import concealed_campaign
    from cocbot.i18n import localize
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
        from apps.discord_bot.post_views import drop_buttons
        await drop_buttons(self)

    async def _press(self, interaction: discord.Interaction) -> None:
        lang = _lang(self.db_path, interaction)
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
            await reply_error(interaction, e, _ctx(self.db_path, interaction, lang))
            return
        if done is not None:
            await _private(interaction, f"{render('rs3_reduce_done_already', lang)}\n{loss_text(rec, lang, done)}")
            return
        if not rec.failed:                       # after a success only Resilient reduces (p. 25)
            if "resilient" not in hero.inv.talents:
                await _private(interaction, f"⚠️ {render('sw_s_halve_success', lang, name=rec.investigator_name)}")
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
        from apps.discord_bot.pulp_views import _close
        from cocbot.ui.pulp_text import confirm_text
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
            await reply_error(interaction, e, ctx)
            return
        expect = plan.expected()
        view: ConfirmView

        async def confirm(it: discord.Interaction) -> None:
            _close(view)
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
                await reply_error(it, e, ctx)
                return
            if res.replayed:
                await it.response.edit_message(content=f"{render('rs3_reduce_done_already', lang)}\n{text}"[:2000],
                                               embed=None, view=None)
                return
            changes = announcer.Receipt(message=message)
            text = changes.with_text(text)
            recovered = hasattr(self, "sanity_post_id")
            if not recovered:
                await it.response.edit_message(content=render("rs3_reduce_done", lang), embed=None, view=None)
            parts = split_message(text)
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
                    sent = await send_parts(it.followup.send, it.followup.send, "\n".join(parts[1:]), keep,
                                            allowed_mentions=discord.AllowedMentions.none())
                    if keep and getattr(sent, "id", None):
                        self._move_questions(sent.id)
                await self._strike_earlier(it)
            else:
                if not it.response.is_done():
                    await it.response.defer()
                correction = render("sanity_loss_correction", lang, id=self.roll_id) + "\n" + text
                sent = await send_parts(it.followup.send, it.followup.send, correction, keep,
                                        allowed_mentions=discord.AllowedMentions.none())
                if keep and getattr(sent, "id", None):
                    self._move_questions(sent.id)
                await it.edit_original_response(content=render("sanity_reduction_correction", lang, id=self.roll_id),
                                                embed=None, view=None)
            changes.claim()

        async def cancel(it: discord.Interaction) -> None:
            _close(view)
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
            from cocbot.characters.service import InvalidState
            from cocbot.i18n import Msg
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
        from apps.discord_bot.sanity_day_views import news_lines, withdrawn_lines
        from cocbot.campaigns import sanity_day as SD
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
            (self.event_id, SD.INSANITY, self.event_id)).fetchall()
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
            await _private(interaction, f"⚠️ {render('rs3_resilient_invalid', self.lang, max=top)}")
            return
        await self.parent.prompt(interaction, self.rec, self.lang, int(text), self.message, halve)


__all__ = ["BoutQuestionView", "ReduceView", "ResilientModal", "SanityLossModal", "ask_bout", "press_loss", "write_loss"]
