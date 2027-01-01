"""Attach Sanity decisions to a loss post and follow up INT checks, bouts and Mythos gains.

Live INT offers share int_posts. Stored questions can reopen after a restart.
See sanity_news for the wording and game_day_views for a new day and recovery."""
from __future__ import annotations

import logging
from dataclasses import asdict, replace
from typing import List, Optional, Tuple
from weakref import WeakValueDictionary

import discord

from engine.table import shown_ids
from engine.discord.post_views import drop_buttons, join_views, shown_view
from apps.discord_bot.play.sanity.insane_talent_draw import draw_insane_talent, legacy_award, talent_receipt
from apps.discord_bot.play.sanity.sanity_news import (
    _fallback, _int_prompt, mythos_text, news_lines, onset_event,
)
from apps.discord_bot.play.sanity.table_targets import Target, no_pulp_talents
from engine.discord import announcer, sheet_receipts, delivery, replies
from apps.discord_bot.posts.panels import PANEL_TIMEOUT, ctx_for
from apps.discord_bot.posts.questions import Decision, QuestionView
from apps.discord_bot.posts.waiting import settled_sanity

from cocbot import event_kinds as ek
from cocbot.campaigns import sanity_day as SD, sanity_int, sanity_mythos
from cocbot.campaigns.sanity_revert import Settled
from cocbot.campaigns.questions import get, revise
from cocbot.campaigns.sanity_bouts import bout_rolled, bout_tables, button_code, claim_bout, loss_bout_refusal
from cocbot.campaigns.service import CampaignService
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.text.i18n import Msg, label, render
from cocbot.pulp import rules as R, table_effects as TE
from cocbot.pulp.condition_text import condition_name
from cocbot.rolls.check_run import CheckArgs
from cocbot.rolls.outcome import outcome
from cocbot.rulesets import PULP
from cocbot.ui.table_text import displayed_unit, table_text
from engine.table import audience

log = logging.getLogger(__name__)


# A typed INT check can settle a live loss post too. Discord owns the views' lifetimes.
int_posts = WeakValueDictionary()


async def _close_int_posts(db_path, loss, interaction, pressed=None):
    """Close live offers for the same shock, including a pre-conversion loss post."""
    with get_conn(db_path) as conn:
        first, last = SD.shock_events(conn, loss)
    if pressed:
        await pressed._spent(interaction, pressed.int_button)
    for event in {first, last}:
        live = int_posts.get((db_path, event))
        if live and getattr(live.host, "message", None) and not live.host.is_finished():
            await live._spent(interaction, live.int_button, message=live.host.message, combined=event != last)


def news_for(db_path: str, actor_id: object, campaign_id: Optional[int], investigator_id: Optional[int],
             event_id: Optional[int], lang: str, part_of_bout: bool = False) -> Optional[SD.News]:
    """sanity_day.assess for a change already made; None when it is no loss (or the reading failed: the change
    stands and its post goes out without these lines)."""
    if campaign_id is None or investigator_id is None or event_id is None:
        return None
    try:
        with get_conn(db_path) as conn:
            return SD.assess(conn, actor_id, campaign_id, investigator_id, event_id, lang, part_of_bout)
    except Exception:                                   # noqa: BLE001 - the loss stands whatever happens here
        log.warning("Could not read the day's Sanity for event %s", event_id, exc_info=True)
        return None


def revert_bouts(db_path: str, settled: Optional[Settled], lang: str, channel=None
                 ) -> Tuple[List[str], Optional[discord.ui.View]]:
    """Restore the loss's decisions from the revert's own judgement. Belief stays on the loss post."""
    if settled is None or settled.earlier is not None:
        return [], None
    news = settled.restored_loss
    ins = next((i for i in settled.set_now if i.key in (SD.INDEFINITE, SD.PERMANENT)), None)
    offer_int = bool(news and news.int_roll and not news.int_rolled and news.san > 0 and not settled.san_zero)
    if not offer_int and ins is None:
        return [], None
    saved = {}
    mythos = talent = None
    try:
        with get_conn(db_path) as conn:
            if news:
                cid, iid, ref, ruleset = news.campaign_id, news.investigator_id, news.event_id, news.ruleset
                # A reduction leaving five points can have kept the original INT button live.
                if offer_int:
                    copies = conn.execute("SELECT question_id, channel_id FROM questions WHERE kind='int' "
                                          "AND event_id=? AND status='open' ORDER BY damage_id, question_id", (ref,)).fetchall()
                    for key, place in copies:
                        revise(conn, key, **asdict(news))
                        if place == str(channel):
                            saved["int"] = get(conn, key)
                onset = _mythos_key(news)
                if onset and conn.execute("SELECT 1 FROM campaign_events WHERE event_id=? AND ref_id=? "
                                          "AND kind=? AND campaign_id=? AND investigator_id=?",
                                          (onset, ref, ek.SANITY_INSANITY, cid, iid)).fetchone():
                    if not sanity_mythos.same_loss_gain(conn, onset):
                        mythos = onset
                    if onset_event(news) == onset and talent_due(db_path, news) and not talent_receipt(conn, onset):
                        first = conn.execute("SELECT MIN(event_id) FROM campaign_events WHERE kind=? "
                                             "AND field=? AND ref_id=?", (ek.SANITY_INSANITY, SD.INDEFINITE, ref)).fetchone()[0]
                        if first and not legacy_award(conn, first):
                            talent = onset
            else:
                r = conn.execute("SELECT campaign_id, investigator_id, ref_id FROM campaign_events WHERE event_id=?",
                                 (int(ins.event_id),)).fetchone()
                if r is None or r[2] is None:
                    return [], None
                cid, iid, ref = int(r[0]), int(r[1]), int(r[2])
                ruleset = CampaignService(conn).channel_rules(cid)[1].ruleset
            rolled = bout_rolled(conn, ref)
    except Exception:                                   # noqa: BLE001 - the revert stands whatever happens here
        log.warning("Could not offer the bout after a revert", exc_info=True)
        return [], None
    lines = [_int_prompt(news, lang), _fallback(news, lang)] if offer_int else []
    if ins and rolled:
        lines.append(render("fx13s_bout_rolled_line", lang, name=settled.name))
    elif ins:
        lines.extend([render("sw_s_onset_bout" if ruleset == PULP else "fx13s_onset_bout_7e", lang, name=settled.name),
                      render("s2_bout_offer" if ruleset == PULP else "sw_s_bout_offer_7e", lang)])
    if mythos:
        lines.append(render("s2_mythos_offer", lang))
    if talent:
        lines.append(render("b16s_talent_offer", lang, name=settled.name))
    buttons = SanityButtons(db_path, lang, cid, iid, settled.name, news, int_button=offer_int,
                            mythos_event=mythos, bouts=bool(ins and not rolled), insanity_event=ins.event_id if ins else None,
                            loss_event=ref, ruleset=ruleset, talent_event=talent, saved=saved)
    view = SanityView(buttons) if buttons.items else None
    if talent and not mythos:
        # Normally Mythos records the channel for san.talent recovery. A settled gain
        # must not create another Mythos decision just to remember this post.
        view.shared_questions = [Decision().ask(db_path, "san.talent", "keeper", campaign=cid,
                                 investigator=iid, event=talent, channel=channel, data=dict(name=settled.name))]
    return lines, view


def _mythos_key(news: SD.News) -> Optional[int]:
    """The insanity "The Mythos caused it" counts for (one button per post): the first one the loss set (one Mythos
    gain per loss, docs/PULP.md "Sanity over a day")."""
    found = [i for i in news.set_now if i.key in (SD.INDEFINITE, SD.PERMANENT) and not i.held]
    return found[0].event_id if found else None


def original_post(view, interaction):
    """A recovered control is private. Edit only its original public post."""
    message = getattr(view, "sanity_post", None)
    if message is None and view.sanity_post_id:
        partial = getattr(getattr(interaction, "channel", None), "get_partial_message", None)
        if partial:
            message = partial(int(view.sanity_post_id))
    return message


class SanityButtons:
    """The buttons of one post, put on a view of their own or on the post's view (host)."""

    def __init__(self, db_path: str, lang: str, campaign_id: int, investigator_id: int, name: str,
                 news: Optional[SD.News] = None, int_button: bool = False, mythos_event: Optional[int] = None,
                 bouts: bool = False, insanity_event: Optional[int] = None, loss_event: Optional[int] = None,
                 ruleset: Optional[str] = None, talent_event: Optional[int] = None, belief: bool = False,
                 private_loss: bool = False, talent_roll: Optional[int] = None, saved=None):
        self.db_path, self.lang = db_path, lang
        saved = saved or {}
        # the loss the bouts are for (news's own, or the change a revert set an insanity again for)
        self.loss_event = loss_event if loss_event is not None else (news.event_id if news is not None else None)
        self.insanity_event = insanity_event        # the insanity the bouts are for (an INT roll's)
        self.campaign_id, self.investigator_id, self.name = campaign_id, investigator_id, name
        self.news = news
        self.mythos_event = mythos_event
        self.used: set = set()
        self.host: Optional[discord.ui.View] = None
        self.int_button = self.mythos_button = None
        self.bout_buttons: List[discord.ui.Button] = []
        self.items: List[discord.ui.Button] = []
        if int_button and news is not None:
            self.int_button = self._button(label("s2_btn_int", lang, 80, name=name), "🎲", self._int,
                                           discord.ButtonStyle.primary)
            Decision(self.int_button).ask(db_path, "int", "either", user=news.user_id, campaign=campaign_id,
                                          investigator=investigator_id, event=news.event_id, data=asdict(news),
                                          existing=saved.get("int"))
        if mythos_event is not None:
            self.mythos_button = self._button(label("s2_btn_mythos", lang, 80), "🐙", self._mythos,
                                              discord.ButtonStyle.secondary)
            Decision(self.mythos_button).ask(db_path, "mythos", "keeper", amounts=("san",), campaign=campaign_id,
                                             investigator=investigator_id, event=mythos_event, data=dict(name=name),
                                             existing=saved.get("mythos"))
        if bouts:                       # the tables of the campaign's ruleset
            for key in bout_tables(ruleset or (news.ruleset if news is not None else PULP)):
                self.bout_buttons.append(self._button(label(button_code(key), lang, 80), "🌀", self._bout(key),
                                                      discord.ButtonStyle.danger))
        if self.bout_buttons:
            Decision(*self.bout_buttons).ask(db_path, "san.bout", "keeper", campaign=campaign_id,
                     investigator=investigator_id, event=self.loss_event, existing=saved.get("san.bout"),
                     data=dict(name=name, insanity=insanity_event, ruleset=ruleset or (news.ruleset if news else None),
                               repeat=bool(news and news.again)))
        self.talent_event = talent_event    # (Pulp Cthulhu p. 75): the insanity an insane talent may follow
        self.talent_roll = talent_roll
        self.talent_button = None
        if talent_event is not None:
            self.talent_button = self._button(label("b16s_btn_talent", lang, 80), "✨", self._insane_talent,
                                              discord.ButtonStyle.secondary)
            self.talent_button.custom_id = f"san.talent:{talent_event}:{talent_roll or 0}"
            self.talent_button.keep_on_timeout = self._talent_open

        self.belief_button = None
        self.private_loss = private_loss
        if belief:
            self.belief_button = self._button(label("fx17c3_firsthand", lang, 80), "📖", self._belief,
                                              discord.ButtonStyle.danger)

            Decision(self.belief_button).ask(db_path, "belief.first", "either", amounts=("san",), campaign=campaign_id,
                  investigator=investigator_id, user=news.user_id, event=news.event_id,
                  data=dict(news=asdict(news), private=private_loss), existing=saved.get("belief.first"))

    def _talent_open(self):
        with get_conn(self.db_path) as conn:
            return not talent_receipt(conn, self.talent_event)

    async def _belief(self, interaction, button):
        from apps.discord_bot.play.sanity.belief_views import convert
        # History can undo belief while this post lives. Check its standing lines on every press.
        await convert(interaction, ctx_for(self.db_path, interaction, self.lang), self.investigator_id, encounter=self.news,
                      private_loss=self.private_loss, decision=button.question)

    def _button(self, text: str, emoji: str, cb, style) -> discord.ui.Button:
        b = discord.ui.Button(label=text, emoji=emoji, style=style)

        async def run(interaction: discord.Interaction) -> None:
            if id(b) in self.used:
                await replies.refuse(interaction, "used", self.db_path)
                return
            await cb(interaction, b)
        b.callback = run  # type: ignore[assignment]
        self.items.append(b)
        return b

    def attach(self, view: discord.ui.View) -> discord.ui.View:
        self.host = view
        if self.int_button:
            int_posts[self.db_path, self.loss_event] = self
        for b in self.items:
            view.add_item(b)
        return view

    async def _spent(self, interaction: discord.Interaction, *buttons: discord.ui.Button,
                     message=None, combined=False, check=None) -> None:
        for b in buttons:
            self.used.add(id(b))
            b.disabled = True
        if message is None:
            message = getattr(interaction, "message", None)
        reduce = getattr(self.host, "reduce_button", None)
        if self.int_button in buttons:
            if reduce is not None:
                reduce.disabled = True
            if combined and self.belief_button:
                self.belief_button.label = label("tr2_converted", self.lang, 80)
            int_posts.pop((self.db_path, self.loss_event), None)
        if message is not None and self.host is not None:
            try:
                changes = {}
                if self.mythos_button in buttons or any(b in buttons for b in self.bout_buttons):
                    changes = settled_sanity(message, self.lang, bout=any(id(b) in self.used for b in self.bout_buttons),
                                             mythos=id(self.mythos_button) in self.used)
                    if changes:
                        changes["allowed_mentions"] = discord.AllowedMentions.none()
                if self.int_button in buttons:
                    if isinstance(message, discord.PartialMessage) and not hasattr(message, "content"):
                        message = await message.fetch()
                    content = getattr(message, "content", "")
                    hint = getattr(self.host, "luck_hint", "")
                    if hint and hint in content:
                        content = content.replace(hint + "\n", "", 1)
                    if content:
                        updated = getattr(self.host, "reduced_news", None) or self.news
                        code = "tr2_int_combined" if combined else "s2_int_line_done"
                        content = content.replace("\n" + _fallback(updated, self.lang), "", 1)
                        changes["content"] = content.replace(_int_prompt(updated, self.lang),
                                                            render(code, self.lang, loss=updated.loss), 1)
                        changes["allowed_mentions"] = discord.AllowedMentions.none()
                if check:
                    async with delivery.edit_lock(self.db_path, interaction.channel_id, getattr(message, "id", None)):
                        check()
                        await message.edit(view=shown_view(self.host), **changes)
                else:
                    await message.edit(view=shown_view(self.host), **changes)
            except sheet_receipts.DestinationChanged:
                return
            except discord.HTTPException:
                log.warning("Could not disable a Sanity next-step button")

    def _keeper(self, interaction: discord.Interaction) -> bool:
        with get_conn(self.db_path) as conn:
            return audience.is_gm(conn, self.campaign_id, interaction.user.id)

    # --- Roll INT ----------------------------------------------------------------------------------------------
    async def _int(self, interaction: discord.Interaction, b: discord.ui.Button) -> None:
        from apps.discord_bot.play.rolls.followup_checks import post_check_roll
        news = replace(self.news, user_id=b.question.current_player(self.news.user_id))
        # a Keeper or assistant may press it for the player (as the CON buttons), not the player's hero
        keeper = str(interaction.user.id) != str(news.user_id) and self._keeper(interaction)
        try:
            with get_conn(self.db_path) as conn:
                sanity_int.check_int(conn, interaction.user.id, news, keeper)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.db_path)
            return
        self.used.add(id(b))                    # taken now: a second press while this one rolls is refused
        box: dict = {}

        def validate(tx, row):
            sanity_int.check_int(tx, interaction.user.id, news, keeper)

        b.question.validate_press = validate
        def judge(roll):
            with get_conn(self.db_path) as conn:
                box["res"] = sanity_int.int_result(conn, interaction.user.id, news, roll.id, outcome(roll).regular_passed,
                                           self.lang, keeper)

        if keeper:
            from apps.discord_bot.play.rolls.followup_checks import keeper_roll_for_player
            roll = await keeper_roll_for_player(
                interaction, self.db_path, news.campaign_id, news.investigator_id, self.lang,
                judge, args=CheckArgs("INT"), line_code="b16s_keeper_rolled_int", question=b.question)
        else:
            roll = await post_check_roll(interaction, self.db_path, "INT", self.lang, dying_roll=False, judge=judge, question=b.question)
        if roll is None:
            self.used.discard(id(b))
            return
        res = box["res"]
        await _close_int_posts(self.db_path, news.event_id, interaction, self)
        text, view = int_text(self.db_path, news, res, self.lang)
        await announcer.post(interaction, text, view)

    # --- The Mythos caused it -------------------------------------------------------------------------------------
    async def _mythos(self, interaction: discord.Interaction, b: discord.ui.Button) -> None:
        try:
            with b.question.answering(interaction, "mythos") as conn:
                res = sanity_mythos.mythos(conn, interaction.user.id, self.campaign_id, self.mythos_event)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.db_path)
            return
        await announcer.post(interaction, mythos_text(res, interaction.user.id, self.lang))
        await self._spent(interaction, b)

    # --- an insane talent (Pulp) ----------------------------------------------------------------------------------
    async def _insane_talent(self, interaction: discord.Interaction, b: discord.ui.Button) -> None:
        """(Pulp Cthulhu p. 75): a Keeper rolls the insane talent the insanity may bring, as `/pulp table
        insane_talents` does about this hero (its Add press is the player's). Refused once the insanity is gone."""
        from apps.discord_bot.play.luck.pulp_views import rng
        from apps.discord_bot.play.sanity.table_views import post_draw
        if not self._keeper(interaction):
            await replies.refuse(interaction, "gm_only", self.db_path)
            return
        try:
            with get_conn(self.db_path) as conn:
                sheet_receipts.guard_link(conn, interaction.channel_id)
                inv = CampaignService(conn).entry(
                    interaction.user.id, self.campaign_id, self.investigator_id).investigator
            target = Target(inv, self.campaign_id, self.talent_event)
            text, view = draw_insane_talent(self.db_path, self.lang, target, interaction.user.id,
                                            interaction.channel_id, rng(), self.talent_roll)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.db_path)
            return
        self.used.add(id(b))
        check = await post_draw(interaction, self.db_path, self.lang, target, text, view)
        if hasattr(self.host, "sanity_post_id"):
            # Recovery supplies the callback on both talent and reduced-loss posts.
            message = original_post(self.host, interaction)
            try:
                if message and (controls := await self.host.spent_controls(message, b)):
                    async with delivery.edit_lock(self.db_path, interaction.channel_id, getattr(message, "id", None)):
                        check()
                        await message.edit(**controls)
            except (discord.HTTPException, sheet_receipts.DestinationChanged):
                log.warning("Could not disable the original insane talent button")
        await self._spent(interaction, b, check=check)

    # --- the bout of madness (Pulp) -------------------------------------------------------------------------------
    def _bout(self, key: str):
        async def cb(interaction: discord.Interaction, b: discord.ui.Button) -> None:
            from apps.discord_bot.play.sanity.table_views import post_draw, table_view
            from apps.discord_bot.play.luck.pulp_views import rng
            if not self._keeper(interaction):
                await replies.refuse(interaction, "gm_only", self.db_path)
                return
            from apps.discord_bot.play.sanity.pulp_amnesia import post as amnesia_post
            try:
                with self.bout_buttons[0].question.answering(interaction, key) as conn:
                    sheet_receipts.guard_link(conn, interaction.channel_id)
                    svc = CampaignService(conn)
                    inv = svc.entry(interaction.user.id, self.campaign_id, self.investigator_id).investigator
                    target = Target(inv, self.campaign_id, self.insanity_event,
                                    self.loss_event if self.news and self.news.again else None)
                    if self.loss_event is not None:
                        why = loss_bout_refusal(conn, self.campaign_id, self.investigator_id, self.loss_event,
                                                  self.name, self.insanity_event)
                        if why is not None:
                            raise InvalidState(why)
                    if key not in bout_tables(svc.channel_rules(self.campaign_id)[1].ruleset):
                        raise InvalidState(Msg("fx17c_bout_rules"))
                    tr = R.roll_table(key, rng())
                    claimed = claim_bout(conn, interaction.user.id, self.campaign_id, self.investigator_id, key,
                                         tr.entry.name, self.loss_event)
                    if claimed:
                        extras = TE.roll_extras(tr, rng())
                        am_lines, am_view = amnesia_post(self.db_path, interaction.user.id, target, key,
                                                        tr.entry, extras, self.lang, tx=conn)
            except CharacterError as e:
                # A stale copy of a withdrawn onset may now have a bout from the same shock's INT roll.
                if self.loss_event and self.host and b not in self.host.children:
                    with get_conn(self.db_path) as conn:
                        why = loss_bout_refusal(conn, self.campaign_id, self.investigator_id, self.loss_event,
                                                   self.name, self.insanity_event)
                    if why:
                        e = InvalidState(why)
                await replies.reply_error(interaction, e, self.db_path)
                return
            if not claimed:                     # the loss's other post rolled it first
                await replies.reply_error(interaction, InvalidState(Msg("fx13s_bout_rolled", name=self.name)), self.db_path)
                return
            self.used.update(id(x) for x in self.bout_buttons)
            text = table_text(tr, self.lang, campaign=True, rolled=extras, about=inv.name,
                              standard=no_pulp_talents(self.db_path, target))
            view = table_view(self.db_path, self.lang, target, tr.entry, extras)
            original = text
            text = "\n".join([text] + am_lines)        # also the line for one with no pulp talents
            if am_view is not None:
                view = join_views(view, am_view)
            check = await post_draw(interaction, self.db_path, self.lang, target, text, view, original=original)
            await self._spent(interaction, *self.bout_buttons, check=check)
        return cb


def restore_sanity_news(saved):
    values = dict(saved)
    values["state"] = SD.DayState(**values["state"])
    values["set_now"] = tuple(SD.Insanity(**m) for m in values["set_now"])
    if values["restored"]:
        values["restored"] = SD.Insanity(**values["restored"])
    return SD.News(**values)


def reopened_belief(db_path, event_id, lang):
    """A reverted conversion can be offered afresh for the original loss."""
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT q.question_id FROM questions q JOIN campaign_events e "
                           "ON e.belief_source=q.event_id WHERE q.kind='belief.first' AND e.event_id=? "
                           "AND e.reverted_by_event_id IS NOT NULL ORDER BY q.question_id DESC LIMIT 1",
                           (event_id,)).fetchone()
        if not row:
            return None
        saved = get(conn, row[0])["snapshot"]["data"]
    news = restore_sanity_news(saved["news"])
    return SanityView(SanityButtons(db_path, lang, news.campaign_id, news.investigator_id, news.name, news=news,
                                    belief=True, private_loss=saved["private"]))


class SanityView(QuestionView):
    """A post's Sanity buttons on a view of their own."""

    def __init__(self, buttons: SanityButtons):
        super().__init__(timeout=PANEL_TIMEOUT)
        self.message = None
        self.buttons = buttons
        buttons.attach(self)

    async def on_timeout(self) -> None:
        await drop_buttons(self)


def buttons_for(db_path: str, news: Optional[SD.News], lang: str, public: bool = True,
                part_of_bout: bool = False) -> Optional[SanityButtons]:
    """The loss's buttons: Roll INT on a public post of a loss of 5 or more not rolled yet, the Mythos where the bot
    has just set an insanity, the bout where it begins one (not for a loss that is part of a bout, part_of_bout).
    None: none."""
    if news is None:
        return None
    int_button = public and news.int_roll and not news.int_rolled and news.san > 0
    key = _mythos_key(news)
    onset = onset_event(news) if news.again is None else None
    if news.restored:
        key = key or news.restored.event_id
        onset = onset or news.restored.event_id
    # once per loss; also the bout that begins an indefinite insanity, in either ruleset
    bouts = (public and not part_of_bout and not news.bout_rolled and news.loss > 0
             and (news.again_first or onset is not None))
    talent = onset if public and onset is not None and talent_due(db_path, news) else None
    belief = False
    if news.loss > 0 and not part_of_bout:
        with get_conn(db_path) as conn:
            belief = bool(conn.execute("SELECT 1 FROM investigators WHERE investigator_id=? AND believer=0",
                                       (news.investigator_id,)).fetchone())
    if not int_button and key is None and not bouts and talent is None and not belief:
        return None
    return SanityButtons(db_path, lang, news.campaign_id, news.investigator_id, news.name, news, int_button, key,
                         bouts=bouts, insanity_event=onset, talent_event=talent, belief=belief, private_loss=not public)


def talent_due(db_path: str, news: SD.News) -> bool:
    """(Pulp Cthulhu p. 75): a Pulp hero in a Pulp campaign who goes temporarily or indefinitely insane
    may gain an insane talent, at the Keeper's discretion: the post offers the Keeper the roll."""
    if news.ruleset != PULP:
        return False
    with get_conn(db_path) as conn:
        r = conn.execute("SELECT ruleset FROM investigators WHERE investigator_id=?", (int(news.investigator_id),)
                         ).fetchone()
    return r is not None and r[0] == PULP


def follow(db_path: str, actor_id: object, campaign_id: Optional[int], investigator_id: Optional[int],
           event_id: Optional[int], lang: str, public: bool = True, host: Optional[discord.ui.View] = None,
           part_of_bout: bool = False, assessed: Optional[SD.News] = None
           ) -> Tuple[List[str], Optional[discord.ui.View], Optional[SD.News]]:
    """(lines to add to the post, the view to send it with, the news). host: the post's own view, which gets the
    buttons (returned as the view); else a SanityView when there are buttons. With no news: ([], host, None).
    part_of_bout: the loss is part of a bout just rolled (no other)."""
    news = assessed or news_for(db_path, actor_id, campaign_id, investigator_id, event_id, lang, part_of_bout)
    if news is None:
        return [], host, None
    buttons = buttons_for(db_path, news, lang, public, part_of_bout)
    lines = news_lines(news, lang, button=buttons is not None and buttons.int_button is not None,
                       bouts=buttons is not None and bool(buttons.bout_buttons), part_of_bout=part_of_bout)
    if buttons is None:
        return lines, host, news
    if host is not None:
        host.sanity_buttons = buttons           # the host may change them later (sanity_reduce_views.ReduceView)
        return lines, buttons.attach(host), news
    return lines, SanityView(buttons), news


def with_lines(text: str, lines: List[str], reason: Optional[str] = None) -> str:
    """The post's text with the lines added, before its last line when that is the reason (/adjust shows it last)."""
    if not lines:
        return text
    if reason:
        head, _, last = text.rpartition("\n")
        return "\n".join([head, *lines, last]) if head else "\n".join([*lines, last])
    return "\n".join([text, *lines])


def _held_insanity(db_path: str, campaign_id: int, investigator_id: int) -> Optional[Tuple[str, str]]:
    """(key, label) of an insanity the bot set that the participant holds now (the gravest), or None."""
    with get_conn(db_path) as conn:
        r = conn.execute("SELECT bot_key, label FROM campaign_conditions WHERE campaign_id=? AND investigator_id=? AND "
                         "bot_key IN ('indefinite', 'temporary', 'permanent') AND removed_at IS NULL ORDER BY CASE "
                         "bot_key WHEN 'permanent' THEN 0 WHEN 'indefinite' THEN 1 ELSE 2 END, condition_id LIMIT 1",
                         (int(campaign_id), int(investigator_id))).fetchone()
    return None if r is None else (str(r[0]), str(r[1]))


def int_text(db_path: str, news: SD.News, res: sanity_int.IntResult, lang: str) -> Tuple[str, Optional[discord.ui.View]]:
    """The INT roll's reading, with the Keeper's buttons after a success (the Mythos; the bout in a Pulp campaign)."""
    with get_conn(db_path) as conn:
        shown = shown_ids.shown(conn, res.roll_id)
    if not res.success:
        held = _held_insanity(db_path, news.campaign_id, news.investigator_id)
        if held is not None:                    # no temporary insanity, but the one held stands
            return render("fx13s_int_fail_held", lang, name=news.name, roll=shown,
                          label=condition_name(None, held[0], held[1], lang)), None
        return render("s2_int_fail", lang, name=news.name, roll=shown), None
    hours = {c: displayed_unit("hours", res.hours, c) for c in ("en", "zh")}
    lines = [render("s2_int_success", lang, name=news.name, hours=hours, roll=shown)]
    # the post that says the insanity begins carries its bout, read from the present state: one bout per
    # loss (whichever post's buttons roll it), so none once the loss's bout was rolled; a standard 7e campaign rolls
    # the 7e tables
    with get_conn(db_path) as conn:
        bout = not bout_rolled(conn, news.event_id)
    if bout:
        lines.append(render("s2_bout_offer" if news.ruleset == PULP else "sw_s_bout_offer_7e", lang))
    else:
        lines.append(render("fx13s_bout_rolled_line", lang, name=news.name))
    lines.append(render("s2_mythos_offer", lang))
    talent = res.insanity.event_id if res.insanity and talent_due(db_path, news) else None
    if talent is not None:
        lines.append(render("b16s_talent_offer", lang, name=news.name))
    buttons = SanityButtons(db_path, lang, news.campaign_id, news.investigator_id, news.name, news,
                            mythos_event=res.insanity.event_id if res.insanity else None, bouts=bout,
                            insanity_event=res.insanity.event_id if res.insanity else None, talent_event=talent,
                            talent_roll=res.roll_id)
    return "\n".join(lines), (SanityView(buttons) if buttons.items else None)


async def post_int_after(interaction: discord.Interaction, db_path: str, settled, roll, lang: str) -> None:
    """Luck or a push made the loss's INT roll a success (sanity_int.int_resettle, written with the spend): its
    reading posted in public with the Keeper's buttons, as the first success's. Nothing when there is none."""
    if settled is None:
        return
    try:
        loss, res = settled
        news = news_for(db_path, roll.user_id, roll.campaign_id, roll.investigator_id, loss, lang)
        if news is None:
            return
        text, view = int_text(db_path, news, res, lang)
        await announcer.post(interaction, text, view)
    except Exception:                                   # noqa: BLE001 - the spend and the insanity stand
        log.warning("Could not post the INT roll's new reading (roll %s)", getattr(roll, "id", None), exc_info=True)


async def after_int(db_path: str, interaction: discord.Interaction, roll, lang: str) -> None:
    """A typed INT check that was read as the loss's INT roll (sanity_int.judge_typed_int, in run_check): its
    reading posted as Roll INT's is, so both end the same way."""
    try:
        with get_conn(db_path) as conn:
            got = sanity_int.int_reading(conn, roll) if (roll.subject_key or "").upper() == "INT" else None
        if got is None:
            return
        loss, res = got
        await _close_int_posts(db_path, loss, interaction)
        news = news_for(db_path, roll.user_id, roll.campaign_id, roll.investigator_id, loss, lang)
        if news is None:
            return
        text, view = int_text(db_path, news, res, lang)
        await announcer.post(interaction, text, view)
    except Exception:                                   # noqa: BLE001 - the roll and its reading stand
        log.warning("Could not post a typed INT roll's reading (roll %s)", getattr(roll, "id", None), exc_info=True)


__all__ = ["SanityButtons", "SanityView", "buttons_for", "follow", "int_text", "news_for", "revert_bouts",
           "after_int", "int_posts", "original_post", "post_int_after",
           "reopened_belief", "restore_sanity_news", "with_lines"]
