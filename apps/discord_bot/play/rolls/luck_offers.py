"""The roller's private price menu and post-commit delivery for a changed check."""
from __future__ import annotations

import logging
from functools import partial
from typing import Optional

import discord
from engine.table.records import About, Viewer
from engine.table.journal import JournalError
from engine.text import limits, refusals
from engine.discord import action_groups

from engine.discord.post_views import hold
from engine.discord import announcer, sheet_receipts, delivery, replies, roll_address
from engine.discord.controls import bare
from apps.discord_bot.posts.questions import QuestionView, restoring
from apps.discord_bot.play.rolls.check_post import campaign_name, roll_embed
from apps.discord_bot.play.rolls.roll_views import roll_view, public_post

from cocbot.rolls.outcome import outcome
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.text.i18n import Msg, label, render
from engine.table import audience, results
from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
from cocbot.rolls.service import RollService
from cocbot.ui.roll_text import actor_name, luck_prompt
from cocbot.rolls.combined import shown_numbers, title
from cocbot.rolls import offers
from cocbot.combat_luck import on_a_post
from cocbot.combat_damage import damage_choices
from cocbot.campaigns.standing import roll_campaign
from apps.discord_bot.play.post_gate import gate, refused as standing_refusal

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
    return render("fx14l_luck_settled", lang, id=roll.shown, cost=roll.luck_spent, natural=shown_numbers(roll, True),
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
    view = roll_view(db_path, roll, display_name, lang) if roll is not None and not roll.opposed_of else None
    await replies.private(interaction, settled, view)


async def tell_luck_unseen(interaction: discord.Interaction, roll, who: str, lang: str, view=None) -> None:
    """The public roll message could not be edited after Luck changed the roll: a short correction in the channel;
    when that fails too, the player is told the table did not get it."""
    result = outcome(roll)
    code = "luck_extreme_correction" if not result.waiting and result.level.name == "EXTREME" else "nb_luck_correction"
    text = render(code, lang, who=who, id=roll.shown,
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
    # The correction can arrive even if its acknowledgement is lost. Leave
    # the sheet lines to the outbox, independently of that one send.
    status = await announcer.post(interaction, text, view, receipt=sheet_receipts.Receipt(fields=()), fallback=False)
    if status is delivery.Status.SAVED and not delivery.record(interaction).noted:
        await replies.private(interaction, render("nb_luck_correction_failed", lang))
    return status


async def open_menu(host, it, children):
    parent, lang = host.parent, host.lang
    with get_conn(host.path) as tx:
        status = RollService(tx).luck_status(it.user.id, host.roll.id)
        roll = status.roll
        prompt = luck_prompt(status, lang, campaign_name(tx, roll))
        if not roll.opposed_of and damage_choices(tx, roll):
            prompt += "\n" + render("cb_luck_before_damage", lang)
    source = getattr(it, "message", None)
    private_source = replies.on_private_control(it)
    if roll.private and not private_source:
        return await replies.refuse(it, "gone", host.path)
    if roll.opposed_of:
        from apps.discord_bot.play.rolls.comparisons import after_luck, current_control
        with get_conn(host.path) as tx:
            first = RollService(tx)._get(roll.opposed_of)
            current = current_control(tx, first, source)
        if not current:
            return await replies.private(it, render("opposed_closed", lang))
        original = parent.original if parent.recovery else public_post(roll, source)
        menu = LuckMenu(host.path, status, it.user.display_name, lang, children, (),
                        message=original if not roll.opposed_by and roll.id == roll.opposed_of else None)
        menu.after = after_luck(parent, original, recovered=parent.recovery,
                                invitation=roll.id == roll.opposed_of and not roll.opposed_by)
    else:
        detail = private_source and not roll.private
        menu = LuckMenu(host.path, status, parent.display_name, lang, children, parent.extra_lines,
                        message=None if detail else public_post(roll, source), detail=detail)
    embed = discord.Embed(description=limits.fit(prompt, limits.DESCRIPTION), color=discord.Color.green())
    if private_source and not roll.opposed_of:
        async with delivery.card_edit(it, host.path, roll.channel_id) as edit:
            await edit(content=None, embed=embed, view=menu)
    else:
        await it.response.send_message(embed=embed, view=menu, ephemeral=True)


class LuckMenu(QuestionView):
    """The question preserves cancellation, the displayed prices and any pending resistance choice."""
    after = None

    def __init__(self, path, status, display, lang, children, extra, *, message=None, detail=False, existing=None):
        super().__init__(timeout=LUCK_WINDOW_SECONDS)
        self.db_path, self.roll, self.lang = path, status.roll, lang
        self.extra_lines, self.display_name = tuple(extra), display
        self.roll_id, self.public_message, self.detail = self.roll.id, message, detail
        self.original_id = (existing["message_id"] if existing and not detail and not self.roll.private
                            and existing["roll_id"] == self.roll_id
                            and str(existing["channel_id"]) == str(self.roll.channel_id) else None)
        self.option_buttons = action_groups.menu_items(
            self, children, About("test", self.roll_id), lang, lambda b: action_groups.PREFIX + "p:" + b.encode(),
            self._press)
        self.options = dict(zip((offers.PRICES[o.key] for o in children), self.option_buttons))
        if self.roll.opposed_of:
            # Bind the stored menu to a difficulty, even when the other side's version changes.
            for key, item in self.options.items():
                item.custom_id = "buy_" + key
        campaign = roll_campaign(self.roll)
        gate(self, path, lambda: (campaign, self.roll.investigator_id))
        self.cancel_button = discord.ui.Button(label=label("kp_btn_cancel", lang, limits.BUTTON_LABEL))
        if self.roll.opposed_of:
            self.cancel_button.custom_id = "cancel"
        self.cancel_button.callback = partial(cancel, self)
        self.add_item(self.cancel_button)
        self.ask(path, "luck", "opener", roll=self.roll_id, campaign=campaign, investigator=self.roll.investigator_id,
                 user=self.roll.user_id, amounts={"luck": status.current_luck}, existing=existing,
                 data=dict(version=self.roll.state_version, display=display, extra=list(extra),
                           options=[(offers.PRICES[o.key], -o.price[0]["luck"]) for o in children],
                           **({"detail": True} if detail else {})), message=getattr(message, "id", None))

    async def _press(self, it, custom):
        message = getattr(it, "message", None)
        if getattr(getattr(message, "flags", None), "ephemeral", None) is False:
            return await replies.refuse(it, "gone", self.db_path)
        if self.roll.opposed_of:
            # Only the other side may have changed. Keep the exact stored version, key and cost.
            from engine.table.confirmation import OfferButton
            button = OfferButton.decode(custom.split(":", 2)[2])
            difficulty = offers.PRICES[button.key]
            quotes = [cost for key, cost in self.question_data["options"] if key == difficulty]
            with get_conn(self.db_path) as tx:
                fresh = action_groups.choices(tx, self.roll_id, Viewer(str(it.user.id), self.roll.investigator_id),
                                              "private", self.roll.channel_id).get(button.key)
            if fresh and quotes == [-fresh.price[0]["luck"]]:
                updated = OfferButton.shown(button.about, fresh)
                if updated.version == button.version == self.question_data["version"] + 1:
                    custom = action_groups.PREFIX + "p:" + updated.encode()
        pending = restoring("psychic.hit")
        original = pending["snapshot"]["data"]["request"] if pending else None
        await action_groups.press(it, custom, parent=self, request_id=original)

    async def interaction_check(self, interaction):
        return await replies.admit(interaction, audience.ACTOR, audience.About(actor=self.roll.user_id, private=True),
                                   self.db_path)


def restore(tx, path, q, lang, roll):
    data = q["snapshot"]["data"]
    children = action_groups.choices(tx, roll.id, Viewer(roll.user_id, roll.investigator_id), "private", roll.channel_id)
    prices = [children["luck_" + key] for key, cost in data["options"]
              if "luck_" + key in children and children["luck_" + key].price == ({"luck": -cost},)]
    menu = LuckMenu(path, RollService(tx).luck_status(roll.user_id, roll.id), data["display"], lang,
                    prices, data["extra"], detail=data.get("detail", False), existing=q)
    if roll.opposed_of:
        from apps.discord_bot.play.rolls.contest import Contest
        from apps.discord_bot.play.rolls.comparisons import after_luck
        first = RollService(tx)._get(roll.opposed_of)
        if not first or first.private or roll.private:
            return None
        parent = Contest(path, first, f"<@{first.user_id}>", lang, recovery=True)
        menu.after = after_luck(parent, None, recovered=True)
    elif on_a_post(tx, roll):
        from apps.discord_bot.play.combat.combat_luck_views import recover_set_luck, set_after
        picker = recover_set_luck(tx, path, q["user_id"], q["channel_id"], lang, roll.id)
        if not picker:
            return None
        menu.after = set_after(picker)
    return menu


async def refused(host, it, result):
    receipt = None
    with get_conn(host.path) as tx:
        status = RollService(tx).luck_status(it.user.id, host.roll.id)
        reason = status.reason
        if not reason and host.shown.key not in offers.PRICES and on_a_post(tx, status.roll):
            reason = "fx15l_luck_from_post"
        if host.shown.key in offers.PRICES and result.status == "replayed" and tx.execute(
                "SELECT 1 FROM roll_events WHERE roll_id=? AND request_id=? AND actor_user_id=?",
                (host.roll.id, str(it.id), str(it.user.id))).fetchone():
            receipt = RollService(tx).spend_luck(it.user.id, host.roll.id, offers.PRICES[host.shown.key],
                                                request_id=it.id)
    if receipt is not None:
        return await replies.private(it, done_line(receipt, host.lang))
    if not status.roll.luck_spent:
        why = standing_refusal(host.path, it, lambda: (roll_campaign(status.roll), status.roll.investigator_id))
        if why:
            return await replies.private(it, why)
    if not reason and result.why == "already_answered":
        reason = "nb_used"
    if not reason and host.shown.key in offers.PRICES:
        quote = dict(host.parent.question_data["options"]).get(offers.PRICES[host.shown.key])
        if quote is not None and status.current_luck is not None and status.current_luck < quote:
            reason = "luck_not_enough"
    if reason and host.shown.key in offers.PRICES:
        # The runner can see a stale price before entering the writer. Let the
        # stored question record its own refusal, as on a race inside the writer.
        try:
            with host.parent.answering(it, offers.PRICES[host.shown.key]):
                raise InvalidState(Msg(reason))  # still valid as a question: roll back
        except CharacterError as error:
            return await settled_reply(it, host.path, host.roll.id, host.lang, host.parent.display_name,
                                       replies.error_text(error, host.lang, host.path))
    fallback = ("⚠️ " + render(reason, host.lang) if reason else
                render(refusals.runner_key(result.why, roll=True), host.lang))
    await settled_reply(it, host.path, host.roll.id, host.lang, getattr(host.parent, "display_name", None), fallback)


async def answer(host, it, submit):
    from apps.discord_bot.play.rolls.psychic_costs import with_cost
    menu, difficulty = host.parent, offers.PRICES[host.shown.key]
    resumed = restoring("psychic.hit") is not None

    def write(tx, reduce):
        if host.roll.opposed_of:
            from apps.discord_bot.play.rolls.comparisons import guard
            guard(tx, host.roll)
        typed = offers.RollAnswer(options={"resist": getattr(reduce, "resistance", None)},
                                  lang=menu.lang, caller=host.lang, guild=it.guild_id, reduce=reduce)
        try:
            result = submit(typed, inside=tx)
        except JournalError as error:
            log.exception("Rolled back invalid payment")
            raise InvalidState(Msg("roll_rolled_back")) from error
        if result.status != "done":
            raise InvalidState(Msg(refusals.runner_key(result.why, roll=True)))
        return result

    async def post(interaction, result, note, *, private_roll=None):
        return await action_groups.deliver(interaction, result, host.path, host.shown.about,
            lambda out: [partial(show, menu, interaction, out.detail, note, difficulty,
                                 source=None if resumed else it, resumed=resumed, private_roll=private_roll)],
            stage="luck_update" if host.roll.opposed_of else "send")

    try:
        await with_cost(host.path, it, menu.lang, host.roll.id, write, post, retry=True,
                        question=menu, answer=difficulty, private_receipt=True)
    except CharacterError as error:
        await settled_reply(it, host.path, host.roll.id, host.lang, menu.display_name,
                            replies.error_text(error, host.lang, host.path))


def detail_card(menu):
    from apps.discord_bot.play.rolls.roll_actions import current_card
    return current_card(menu.db_path, menu.roll.id, menu.display_name, menu.lang, menu.extra_lines)


def done_line(result, lang):
    r = result.roll
    return render("luck_spent_done", lang, cost=r.luck_spent, natural=shown_numbers(r, True),
                  effective=shown_numbers(r), level=render(f"lvl_{outcome(r).rolled.name}", lang),
                  before=result.luck_before, after=result.luck_after)


async def public_target(menu, it, roll):
    """Prefer the journal address. An old question may also know the original
    public message. Verify that fallback before treating it as a roll post.
    """
    if str(getattr(it, "channel_id", None)) != str(roll.channel_id):
        return None
    source = menu.public_message
    with get_conn(menu.db_path) as tx:
        saved = results.post_id(tx, roll.id, str(it.channel_id))
        if saved:
            if roll_address.public_address(it.channel_id, source) == (str(it.channel_id), str(saved)):
                return source
            return roll_address.original(it, tx, roll.id)
    if source is not None:
        if str(getattr(getattr(source, "channel", None), "id", it.channel_id)) != str(roll.channel_id):
            return None
        return public_post(roll, source)
    original = getattr(menu, "original_id", None)
    channel = getattr(it, "channel", None)
    if not original or str(getattr(channel, "id", None)) != str(roll.channel_id):
        return None
    message = channel.get_partial_message(int(original))
    if hasattr(message, "fetch"):
        message = await message.fetch()
    if roll_address.public_address(it.channel_id, message) != (str(it.channel_id), str(original)):
        return None
    from apps.discord_bot.play.rolls.roll_actions import roll_number
    if getattr(getattr(message, "flags", None), "ephemeral", None) is False and roll_number(message) == roll.shown:
        return message


async def show(self, interaction, written, note, difficulty, *, source=None, resumed=False,
               private_roll=None):
    result, (undone, int_now, rec, psy, follow) = written
    r = result.roll
    done = done_line(result, self.lang)
    shown = dict(self.question_data["options"]).get(difficulty)
    if shown is not None and shown != r.luck_spent:
        done += "\n" + render("con1c_price", self.lang, old=shown, new=r.luck_spent)
    if result.tick_withdrawn:            # the Luck cost this roll the tick it had set
        from apps.discord_bot.play.rolls.improvement_views import withdrawn_line
        done += "\n" + withdrawn_line(self.db_path, result.tick_withdrawn, self.lang)
    if note:
        done += "\n" + note
    from apps.discord_bot.play.rolls.judged_undo import post_undone
    from apps.discord_bot.play.rolls.psychic_costs import post_psychic_luck
    from apps.discord_bot.play.wounds.rest_recovery_views import post_recovery_luck
    private = r.private and self.after is None
    # Resist is its own private question. The deferred price interaction
    # owns the menu, even when it was opened from a newly redrawn detail.
    target = source or interaction
    later = target is not interaction
    if later and getattr(target, "is_expired", lambda: False)():
        target = interaction
    elif (later or resumed) and replies.on_private_control(interaction):
        try:
            async with delivery.card_edit(interaction, self.db_path, r.channel_id) as edit:
                await edit(content=render("fx14l_choice_recorded", self.lang), embed=None, view=None)
        except (OSError, discord.HTTPException):
            log.warning("Could not dismiss the resistance question on roll %s", r.id)
    if target is not interaction and not interaction.response.is_done():
        await interaction.response.defer()

    def card():
        if private:
            return (roll_embed(self.db_path, r, self.display_name, self.lang, self.extra_lines),
                    roll_view(self.db_path, r, self.display_name, self.lang))
        if getattr(self, "detail", False) or resumed:
            return detail_card(self)
        return None, None

    if not resumed:
        try:
            if replies.on_private_control(target):
                async with delivery.card_edit(target, self.db_path, r.channel_id) as edit:
                    embed, controls = card()
                    await edit(content=done, embed=embed, view=controls)
            else:
                embed, controls = card()
                if await replies.private(interaction, done, controls, embed=embed) is None:
                    raise OSError("Private Luck receipt refused")
        except Exception:
            log.warning("Could not confirm the Luck spent on roll %s", r.id)
            await replies.delivery_problem(interaction, private_roll or r.id, stage="private", path=self.db_path,
                                           partial=private_roll is not None)

    await post_undone(interaction, self.db_path, undone, self.lang, private=private)
    await post_recovery_luck(interaction, rec, self.lang)          # a week's recovery roll
    await post_psychic_luck(interaction, self.db_path, psy, r, self.lang)   # a psychic cost's CON
    from apps.discord_bot.play.sanity.sanity_day_views import post_int_after
    await post_int_after(interaction, self.db_path, int_now, r, self.lang)
    if self.after is not None:
        await self.after(interaction, r, follow)
        return
    if not private:
        await update_public(self, interaction, r, rec)
    if resumed:
        embed, controls = card()
        if not delivery.record(interaction).noted:
            done += "\n" + render("tr3_dead_roll", self.lang, id=r.shown)
        if await replies.private(interaction, done, controls, embed=embed) is None:
            await replies.delivery_problem(interaction, private_roll or r.id, stage="private", path=self.db_path,
                                           partial=True)


async def update_public(self, interaction, r, rec):
    view = None
    stage = "update"
    try:
        message = await public_target(self, interaction, r)
        if message is not None:
            async with delivery.edit_lock(self.db_path, r.channel_id, getattr(message, "id", None)):
                from apps.discord_bot.play.rolls.roll_actions import current_card
                embed, view = current_card(self.db_path, r.id, self.display_name, self.lang, self.extra_lines, original=True)
                content = None
                if rec is not None:
                    from apps.discord_bot.play.wounds.rest_recovery_views import recovery_change
                    content = recovery_change(rec, self.lang)
                changes = sheet_receipts.Receipt(message=message)
                changes.attach(embed)
                try:
                    sent = await message.edit(content=content, embed=embed, view=view,
                                              allowed_mentions=discord.AllowedMentions.none())
                except (OSError, discord.HTTPException) as error:
                    if isinstance(error, OSError) or error.status >= 500:
                        stage = "luck_update"
                    raise
                delivery.shown(interaction)
                changes.claim()
                hold(view, sent)
                return
    except Exception:
        log.exception("Could not update public roll message for roll %s", r.id)
    await replies.delivery_problem(interaction, r.id, partial=True, path=self.db_path, stage=stage)
    if view is None:
        view = roll_view(self.db_path, r, self.display_name, self.lang)
    await tell_luck_unseen(interaction, r, actor_name(r, self.display_name), self.lang, view)


async def cancel(self, interaction: discord.Interaction) -> None:
    if not replies.on_private_control(interaction):
        return await replies.refuse(interaction, "gone", self.db_path)
    try:
        with self.answering(interaction, "cancel", withdrawn=True):
            pass
    except CharacterError as e:
        await replies.reply_error(interaction, e, self.db_path)
        return
    cancelled = render("kp_cancelled", self.lang)
    async with delivery.card_edit(interaction, self.db_path, self.roll.channel_id) as edit:
        embed = view = None
        if getattr(self, "detail", False):
            embed, view = detail_card(self)
        elif self.roll.private and self.after is None:
            with get_conn(self.db_path) as conn:
                roll = RollService(conn).get(interaction.user.id, self.roll.id)
            embed = roll_embed(self.db_path, roll, self.display_name, self.lang, self.extra_lines)
            view = roll_view(self.db_path, roll, self.display_name, self.lang)
        await edit(content=cancelled, embed=embed, view=view)
