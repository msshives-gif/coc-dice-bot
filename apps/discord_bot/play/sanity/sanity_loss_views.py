"""Open the Keeper's Sanity loss form, check for a bout and write the loss with its follow-up controls."""
from __future__ import annotations

import logging
from typing import Optional

import discord

from engine.discord.post_views import hold
from apps.discord_bot.play.sanity.bout_gate import ask_bout, bout_running
from apps.discord_bot.play.sanity.sanity_reduce_views import ReduceView
from engine.discord import announcer, decision_posts, delivery, post_views, replies, roll_address, sheet_receipts
from engine.text import limits
from apps.discord_bot.posts.questions import QuestionModal, Receipt

from cocbot.campaigns import sanity_loss as SL
from cocbot.campaigns.sanity_bouts import end_bout
from cocbot.campaigns.sanity_day import INDEFINITE, assess, reduced_to
from cocbot.campaigns.sanity_used import MAX_CREATURE_TEXT, near_names
from cocbot.campaigns.service import CampaignService
from cocbot.characters import experience
from engine.errors import CharacterError
from cocbot.db import question_records
from cocbot.db import repo_investigators as repo
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.text.i18n import Msg, label, localize, render
from cocbot.pulp.rules import halve_sanity_loss
from cocbot.rolls.service import RollService
from cocbot.rulesets import PULP
from cocbot.ui.sanity_loss_text import loss_text

log = logging.getLogger(__name__)


def _already(rec: SL.SanityLoss, lang: str, db_path: Optional[str] = None) -> str:
    """The press on a roll whose loss stands: the loss as it stands now, and (one that can be reverted) how to enter it
    again. One reduced with Luck is shown reduced, and the route named is /keeper adjust (the button
    cannot take a reduced loss again)."""
    done, given_back_reverted, san_now = None, False, None
    reopen = rec.event_id is not None
    if db_path is not None:
        with get_conn(db_path) as conn:
            done = SL.reduction(conn, rec.roll_id)
            if reopen and done is None:
                reopen = not SL.entry_expired(RollService(conn)._get(rec.roll_id))
            if done is not None and rec.event_id is not None:     # its give-back reverted: the full loss
                given_back_reverted = reduced_to(conn, rec.event_id) is None
                p = CampaignService(conn).participant(rec.campaign_id, rec.investigator_id)
                san_now = None if p is None else p.san
    if given_back_reverted:
        hint = (f"\n{render('fx2_reduce_reverted', lang, loss=rec.loss, san='—' if san_now is None else san_now)}"
                f"\n{render('fx_y_reopen_reduced_hint', lang)}")
        return f"{render('rs3_already', lang)}\n{loss_text(rec, lang, None)}{hint}"
    if done is not None:
        hint = f"\n{render('fx_y_reopen_reduced_hint', lang)}"
    else:
        hint = f"\n{render('rs3_reopen_hint', lang)}" if reopen else ""
    return f"{render('rs3_already', lang)}\n{loss_text(rec, lang, done)}{hint}"


def loss_notice(conn, db_path, keeper_id, roll_id, lang):
    """Answer a dead control with the same ruling or receipt as the live loss button."""
    try:
        SL.check_press(conn, keeper_id, roll_id)
    except SL.AlreadyApplied as exc:
        return Receipt(_already(exc.loss, lang, db_path))
    except CharacterError as exc:
        if getattr(exc.args[0], "code", None) in ("rs3_expired", "sanity_window_away", "fx13z_bout_still_closed"):
            return localize(exc.args[0], lang)
    return None


async def press_loss(interaction: discord.Interaction, db_path: str, roll_id: int, refresh=None) -> None:
    """The roll's "Sanity loss" button: Keeper roles only; opens the form. ``refresh`` rebuilds the roll message's
    view once the loss is in (the button leaves it)."""
    lang = replies.language(db_path, interaction)
    try:
        with get_conn(db_path) as conn:
            roll = SL.check_press(conn, interaction.user.id, roll_id)
            from cocbot.campaigns.sanity_used import known_names
            # Suggest known horrors in the form.
            known = known_names(conn, roll.campaign_id)
            spared = package_reminder(conn, roll.investigator_id, lang)     # what the package spares
    except SL.AlreadyApplied as e:
        await replies.private(interaction, _already(e.loss, lang, db_path))
        return
    except CharacterError as e:
        await replies.reply_error(interaction, e, db_path)
        return
    await interaction.response.send_modal(SanityLossModal(db_path, roll_id, roll.investigator_name or "?", lang,
                                                          getattr(interaction, "message", None), refresh, known,
                                                          spared))


def package_reminder(conn, investigator_id: Optional[int], lang: str) -> Optional[str]:
    """The one line the Sanity-loss form shows when the investigator's experience package spares some
    Sanity losses (Investigator Handbook pp. 61-62); None without one. The Keeper decides whether it applies."""
    if investigator_id is None:
        return None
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
        hint = ", ".join(known) if known else label("in_field_creature_hint", lang, 100)
        self.creature = self.add_text(label("in_field_creature", lang, 45), max_length=MAX_CREATURE_TEXT,
                                      placeholder=limits.fit(hint, limits.FORM_HINT))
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
            await replies.private(interaction, _already(e.loss, self.lang, self.db_path))
            return
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.db_path)
            return
        if found is not None:
            await ask_bout(interaction, self, found)
            return
        await self.enter(interaction)

    def recheck(self, conn, user_id: object) -> None:
        """The bout question's "The bout is over" (BoutQuestionView): the roll still open, its loss still not entered."""
        SL.check_press(conn, user_id, self.roll_id)
        # Also retire forms opened before the decision and competing pre-upgrade copies.
        question_records.withdraw_losses(conn, self.roll_id)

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
            await replies.private(interaction, _already(e.loss, lang, self.db_path))
            return
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.db_path)
            return
        if bout is not None:
            await bout._close(interaction, "fx13z_bout_over_closed")
        await announcer.post(interaction, "\n".join(filter(None, (said, text))), view)
        if self.refresh is None:
            await refresh_loss(interaction, self.db_path, self.roll_id)
        elif self.roll_message is not None:
            async with delivery.edit_lock(self.db_path, interaction.channel_id, getattr(self.roll_message, "id", None)):
                try:
                    view = self.refresh()
                    from apps.discord_bot.posts.waiting import finished_roll
                    await self.roll_message.edit(view=view, **finished_roll(self.roll_message, "wl_loss"))
                    delivery.shown(interaction)
                    hold(view, self.roll_message)
                except Exception:
                    log.exception("Could not update the roll message after its Sanity loss")
                    await replies.delivery_problem(interaction, self.roll_id, partial=True, path=self.db_path)


async def refresh_loss(it, path, number, check=None):
    """A History change or a live re-entry changes only the original roll's loss caption."""
    try:
        with get_conn(path) as tx:
            post = roll_address.original(it, tx, number)
        if not post:
            return
        async with delivery.edit_lock(path, it.channel_id, post.id):
            message = await roll_address.read_for_edit(post, it.channel_id)
            if not message:
                return
            if check:
                check(message)
            with get_conn(path) as tx:
                roll = SL._roll(tx, number)
                if not roll or not SL.can_offer(tx, roll):
                    return
                current = roll_address.original(it, tx, number)
                if not current or current.id != post.id:
                    return
                code = "san_loss_check" if SL.standing_loss(tx, number) else "san_loss_enter"
            view = post_views.held(post.id)
            if not view or view.is_finished():
                view = decision_posts.serialized(message)
            if view:
                for button in view.children:
                    for lang in ("en", "zh", "both"):
                        if getattr(button, "label", None) in (label(key, lang, 80) for key in
                                                             ("san_loss_check", "san_loss_enter", "rs3_btn_loss")):
                            button.label = label(code, lang, 80)
                            await message.edit(view=view)
                            return
    except (discord.HTTPException, OSError, LookupError, sheet_receipts.DestinationChanged):
        log.warning("Could not refresh loss control on roll %s", number)


def write_loss(db_path: str, actor: object, roll_id: int, typed: object, creature: Optional[str], lang: str, *, bout=None, question=None, interaction=None):
    """The form's writer without its post: the loss written once, and what it brings (the day's total, an
    insanity: sanity_day_views.follow) judged and written too, before any Discord call. (the post's text, its view).
    Raises SL.AlreadyApplied or the refusal (CharacterError); nothing is written then."""
    with get_conn(db_path) as db, (question.answering(interaction, "over" if bout else "loss")
                                    if question else one_tx(db)) as conn:
        roll = SL._roll(conn, roll_id)
        near = near_names(conn, roll.campaign_id, creature) if creature and roll is not None and roll.campaign_id else []
        if bout is not None:
            bout.modal.recheck(conn, actor)
            end_bout(conn, actor, bout.campaign_id, bout._investigator(conn), bout.bout_event)
        rec = SL.apply_loss(conn, actor, roll_id, typed, creature=creature)
        assessed = assess(conn, actor, rec.campaign_id, rec.investigator_id, rec.event_id, lang)
        pulp = CampaignService(conn).channel_rules(rec.campaign_id)[1].ruleset == PULP
        reducible = pulp and SL.offers_reduce(conn, rec)
        blocked = None
        if pulp and rec.lost and not reducible and rec.halved_from is None:
            blocked = "san_pass_no_reduce" if SL._halving_on(conn, rec) else "san_off_no_reduce"
        halve = reducible and rec.failed and SL._halving_on(conn, rec)
        if halve:
            luck = CampaignService(conn).participant(rec.campaign_id, rec.investigator_id).luck
    if interaction is not None:
        delivery.record(interaction).outcome = Msg("recovery_sanity", total=rec.lost)
    view = ReduceView(db_path, rec, lang) if reducible else None
    # the day's total, any insanity, and Roll INT for the player (sanity_day_views)
    from apps.discord_bot.play.sanity.sanity_day_views import follow, with_lines
    lines, view, news = follow(db_path, actor, rec.campaign_id, rec.investigator_id,
                               rec.event_id, lang, host=view, assessed=assessed)
    if near:                                    # a new creature name close to one already used
        lines = [render("in_near" if rec.event_id is not None else "in_near_zero", lang, typed=rec.creature,
                        known=", ".join(near)), *lines]     # a loss of 0 has nothing to revert
    if blocked:
        lines = [*lines, render(blocked, lang)]
    text = with_lines(loss_text(rec, lang, insanity_line=news is None), lines)
    if reducible and news:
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


__all__ = ["SanityLossModal", "press_loss", "write_loss"]
