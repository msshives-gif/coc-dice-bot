"""What a Sanity loss in a campaign brings, on the loss's post (cocbot.campaigns.sanity_day).

Every writer of a participant's Sanity (the Keeper's "Sanity loss" button, /pulp sanity, /adjust, /keeper adjust, the
Keeper Console's Adjust, a table's Apply, a bout's fixed loss) hands its SAN event to follow(): the day's total line,
indefinite or permanent insanity when the loss brings it (set by the bot), and the buttons:

* "Roll INT: <name>" (a loss of 5 or more; the loss's player): an ordinary INT check posted as /check posts it, its
  result read for them once per loss: a failure holds together, a success is temporarily insane for 1D10 hours (the
  condition set) and, in a Pulp campaign, the Keeper gets the bout-of-madness buttons.
* "The Mythos caused it" (where the bot has just set an insanity; Keepers): Cthulhu Mythos +5 the first time, +1
  after that, once per insanity.
* a loss while the participant holds an insanity the bot set says another bout follows (Keeper Rulebook
  pp. 156-158) and, in a Pulp campaign on a public post, carries the bout buttons, once per loss.

Buttons are held in memory and removed from a public message when their time is up (post_views.hold/drop_buttons).
"""
from __future__ import annotations

import logging
from weakref import WeakValueDictionary
from typing import List, Optional, Tuple

import discord

from apps.discord_bot import announcer

from apps.discord_bot.questions import Question, QuestionView, QuestionModal
from apps.discord_bot.pulp_table_next import Target, draw_insane_talent, legacy_award, onset_roll, talent_receipt

from apps.discord_bot.views import PANEL_TIMEOUT, Ctx, reply_error
from cocbot.rolls.outcome import outcome
from cocbot.campaigns import sanity_day as SD
from cocbot.campaigns.service import KEEPER_ROLES, CampaignService
from cocbot.characters.service import CharacterError
from cocbot.rolls.check_run import CheckArgs
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label, render
from cocbot.rulesets import PULP
from cocbot.ui.keeper_text import mention

log = logging.getLogger(__name__)

# A typed INT check can settle a live loss post too. Discord owns the views' lifetimes.
_int_posts = WeakValueDictionary()


async def _close_int_posts(db_path, loss, interaction, pressed=None):
    """Close live offers for the same shock, including a pre-conversion loss post."""
    with get_conn(db_path) as conn:
        first, last = SD.shock_events(conn, loss)
    if pressed:
        await pressed._spent(interaction, pressed.int_button)
    for event in {first, last}:
        live = _int_posts.get((db_path, event))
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


def _name(ins: SD.Insanity, lang: str):
    """An insanity's condition named by its key in the reader's language (each language its own, in both)."""
    from cocbot.pulp.states import condition_name
    return condition_name(None, ins.key, ins.label, lang)


def _int_prompt(news, lang):
    insane = news.insanity(SD.INDEFINITE) or news.insanity(SD.PERMANENT)
    if news.int_typed:
        code = "cs_s_int_line_insane" if insane else "s2_int_line"
    else:
        code = "fx16l_int_line_insane" if insane else "fx16l_int_line"
    return render(code, lang, loss=news.loss, name=news.name)


def _fallback(news, lang):
    return render("tr2_int_typed" if news.int_typed else "tr2_int_manual", lang, name=news.name)


def news_lines(news: SD.News, lang: str, button: bool,
               bouts: Optional[bool] = None, earlier: bool = False, part_of_bout: bool = False) -> List[str]:
    """The lines a loss's post carries. button: the post carries Roll INT. earlier: the loss was of an earlier
    game day, so no insanity is announced for it (withdrawn_lines says what stands). part_of_bout: the loss
    is part of a bout just rolled (Insane recall's point, Pulp Cthulhu p. 77), so it brings no other bout."""
    st = news.state
    pre = "fx3_" if earlier else ""             # an earlier day's loss is "that day", not "today"
    lines = [render(pre + "s2_day_line", lang, day=st.day, lost=st.lost, at=st.threshold, start=st.start_san)
             if st.threshold is not None else render(pre + "s2_day_line_none", lang, day=st.day, lost=st.lost)]
    if news.int_roll:
        if news.int_rolled:
            if news.restored:
                lines.append(render("fx18q_restored", lang, loss=news.loss, label=_name(news.restored, lang)))
            else:
                lines.append(render("s2_int_line_done", lang, loss=news.loss))
        elif news.san <= 0:                     # at Sanity 0 no INT roll is offered
            lines.append(render("cs_s_int_at_zero", lang, loss=news.loss, name=news.name))
        elif button:                            # beside an insanity, a failure avoids only this
            lines.insert(0, _int_prompt(news, lang))
        else:
            lines.append(render("qa_san_insanity", lang, loss=news.loss))
    if earlier:
        return lines
    ind = news.insanity(SD.INDEFINITE)
    if ind is not None and ind.held:
        lines.append(render("s2_indefinite_held", lang, name=news.name, lost=st.lost, start=st.start_san,
                            at=st.threshold, label=_name(ind, lang)))
    elif ind is not None:
        lines.append(render("s2_indefinite", lang, name=news.name, lost=st.lost, start=st.start_san, at=st.threshold,
                            label=_name(ind, lang)))
    perm = news.insanity(SD.PERMANENT)
    if perm is not None:
        lines.append(render("s2_permanent", lang, name=news.name, label=_name(perm, lang)))
        if news.ruleset == PULP:
            lines.append(render("fx18z_blaze", lang))
    if part_of_bout:
        if news.loss > 0 and (news.again is not None or onset_event(news) is not None):
            lines.append(render("fx13s_recall_no_bout", lang, name=news.name))
    elif news.again is not None and news.loss > 0:      # already insane, another bout (pp. 156-158)
        from cocbot.pulp.states import condition_name
        held = condition_name(None, news.again[0], news.again[1], lang)
        lines.append(render("in_again", lang, name=news.name, label=held))
        here = news.again_first if bouts is None else bouts        # bouts: the post carries the buttons
        if news.ruleset == PULP:
            lines.append(render("in_again_buttons" if here else "in_again_offered", lang))
        else:                                       # a standard 7e campaign rolls the 7e tables
            lines.append(render("sw_s_bout_buttons_7e" if here else "sw_s_bout_offered_7e", lang))
    elif news.bout_rolled:
        lines.append(render("fx13s_bout_rolled_line", lang, name=news.name))
    elif news.restored:
        lines.append(render("s2_bout_offer" if news.ruleset == PULP else "sw_s_bout_offer_7e", lang))
    elif onset_event(news) is not None:             # becoming indefinitely insane begins with a bout
        here = True if bouts is None else bouts
        lines.append(render(("s2_bout_offer" if news.ruleset == PULP else "sw_s_bout_offer_7e") if here else
                            ("in_again_offered" if news.ruleset == PULP else "sw_s_bout_offered_7e"), lang))
    if news.new_insanity or news.restored:
        lines.append(render("s2_mythos_offer", lang))
    if button and news.int_roll and not news.int_rolled and news.san > 0:
        lines.append(_fallback(news, lang))
    return lines


def onset_event(news: SD.News) -> Optional[int]:
    """The indefinite insanity this loss set (not one held already): its event, for its bout; None."""
    ind = news.insanity(SD.INDEFINITE)
    return ind.event_id if ind is not None and not ind.held and news.loss > 0 else None


def withdrawn_lines(settled: Optional[SD.Settled], lang: str) -> List[str]:
    """What a revert or a reduction did to the bot's insanities (sanity_day.settle_in_tx): each one withdrawn and why,
    the Mythos gain made for it (given back, or left to the Keeper), an insanity a revert set, and one line for those
    the hero still holds."""
    from cocbot.pulp.states import condition_name, condition_text
    if settled is None:
        return []
    st, name = settled.state, settled.name
    out: List[str] = []
    for w in settled.withdrawn:
        why = (Msg("s2_why_reverted") if w.key == SD.TEMPORARY else
               Msg("s2_why_under", lost=st.lost, at=st.threshold) if w.key == SD.INDEFINITE and
               st.threshold is not None else
               Msg("s2_why_no_day") if w.key == SD.INDEFINITE else Msg("s2_why_above_zero"))
        out.append(render("s2_withdrawn", lang, name=w.name, label=condition_name(None, w.key, w.label, lang), why=why))
        if w.mythos is not None:
            cm_old, cm_new, max_old, max_new = w.mythos
            out.append(render("s2_mythos_back", lang, name=w.name, old=cm_old, new=cm_new, max_old=max_old,
                              max_new=max_new))
            if w.hardened_withdrawn:
                out.append(render("fx17c_hardened_back", lang, name=w.name))
        elif w.mythos_by_hand is not None:
            out.append(render("s2_mythos_by_hand", lang, name=w.name, then=w.mythos_by_hand[0],
                              now=w.mythos_by_hand[1]))
    for ins in settled.set_now:
        if ins.key == SD.INDEFINITE:
            out.append(render("s2_indefinite", lang, name=name, lost=st.lost, start=st.start_san, at=st.threshold,
                              label=_name(ins, lang)))
        elif ins.key == SD.PERMANENT:
            out.append(render("s2_permanent", lang, name=name, label=_name(ins, lang)))
            if settled.pulp:
                out.append(render("fx18z_blaze", lang))
    if settled.held:
        def items(c: str) -> str:
            return ", ".join(render("s2_still_item", c, label=condition_text(None, h.key, h.label, c), day=h.day)
                             for h in settled.held)
        labels = {c: items(c) for c in ("en", "zh")} if lang == "both" else items(lang)
        if st.threshold is not None:
            out.append(render("s2_still_held", lang, name=name, day=st.day, lost=st.lost, at=st.threshold,
                              labels=labels))
        else:
            out.append(render("s2_still_held_none", lang, name=name, day=st.day, lost=st.lost, labels=labels))
    if settled.earlier is not None:                 # an earlier day's marks are the Keeper's
        code = ("fx2_earlier_day_zero" if getattr(settled, "san_zero", False) else
                "fx_y_earlier_day" if settled.held else "fx_y_earlier_day_none")
        out.append(render(code, lang, then=settled.earlier, day=st.day, name=name))
    return out


def revert_bouts(db_path: str, settled: Optional[SD.Settled], lang: str) -> Tuple[List[str], Optional[discord.ui.View]]:
    """A revert that set an insanity again (withdrawn_lines says it is back) brings its bout on the same post:
    the onset line and the bout buttons for the change it was set for, or a line saying that change's bout was rolled
    already. ([], None): it set none."""
    if settled is None:
        return [], None
    ins = next((i for i in settled.set_now if i.key in (SD.INDEFINITE, SD.PERMANENT)), None)
    if ins is None:
        return [], None
    from cocbot.campaigns.sanity_bouts import bout_rolled
    try:
        with get_conn(db_path) as conn:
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
    if rolled:
        return [render("fx13s_bout_rolled_line", lang, name=settled.name)], None
    buttons = SanityButtons(db_path, lang, cid, iid, settled.name, None, bouts=True, insanity_event=ins.event_id,
                            loss_event=ref, ruleset=ruleset)
    lines = [render("sw_s_onset_bout" if ruleset == PULP else "fx13s_onset_bout_7e", lang, name=settled.name),
             render("s2_bout_offer" if ruleset == PULP else "sw_s_bout_offer_7e", lang)]
    return lines, SanityView(buttons)


def _mythos_key(news: SD.News) -> Optional[int]:
    """The insanity "The Mythos caused it" counts for (one button per post): the first one the loss set (one Mythos
    gain per loss, docs/PULP.md "Sanity over a day")."""
    found = [i for i in news.set_now if i.key in (SD.INDEFINITE, SD.PERMANENT) and not i.held]
    return found[0].event_id if found else None


async def _say(interaction: discord.Interaction, text: str) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(text[:2000], ephemeral=True)
    else:
        await interaction.response.send_message(text[:2000], ephemeral=True)


def original_post(view, interaction):
    """A recovered control is private. Edit only its original public post."""
    message = getattr(view, "sanity_post", None)
    if message is None and view.sanity_post_id:
        partial = getattr(getattr(interaction, "channel", None), "get_partial_message", None)
        if partial:
            message = partial(int(view.sanity_post_id))
    return message


async def spent_controls(message, button):
    """Disable just this button. The other original IDs still go through normal restart recovery."""
    if isinstance(message, discord.PartialMessage) and not hasattr(message, "components"):
        message = await message.fetch()
    if not getattr(message, "components", None):
        return {}
    view = discord.ui.View.from_message(message)

    async def recover(it):
        from apps.discord_bot.dead_buttons import reply
        await reply(it.client, it)

    for item in view.children:
        if item.custom_id == getattr(button, "original_custom_id", button.custom_id):
            item.disabled = True
        else:
            item.callback = recover
    return dict(view=view)


def legacy_talent(conn, db_path, interaction, lang):
    message, channel = interaction.message, interaction.channel_id
    row = conn.execute("SELECT event_id FROM questions WHERE kind='mythos' AND channel_id=? AND message_id=?",
                       (str(channel), message.id)).fetchone()
    if not row:
        return None, None
    event = row[0]
    view, line = recover_talent(conn, db_path, interaction.user.id, channel, lang, event, onset_roll(conn, event))
    if view:
        if held := legacy_award(conn, event):
            return None, render("talent_already_held", lang, key=held)
        view.buttons.talent_button.original_custom_id = interaction.data["custom_id"]
    return view, line


def recover_talent(conn, db_path, user, channel, lang, event, roll):
    """The optional roll shares the insanity's audience and channel, independently of the Mythos answer."""
    from apps.discord_bot.pulp_table_next import require_insane_offer
    from cocbot.campaigns import questions
    from cocbot.i18n import localize
    row = conn.execute("SELECT question_id FROM questions WHERE kind='mythos' AND event_id=? AND channel_id=?",
                       (event, str(channel))).fetchone()
    if not row:
        return None, None
    q = questions.get(conn, row[0])
    if not questions.allowed(conn, q, user, channel):
        return None, None
    if roll:
        from cocbot.rolls.service import RollService
        source = RollService(conn)._get(roll)
        reading = SD.int_reading(conn, source)
        if (not reading or not reading[1].insanity or reading[1].insanity.event_id != event
                or str(source.channel_id) != str(channel)):
            return None, None
    if talent_receipt(conn, event):
        return None, render("nb_used", lang)
    # A post made before draws were stored: the talent may already have been rolled and added.
    if held := legacy_award(conn, event):
        return None, render("talent_already_held", lang, key=held)
    cid, iid = q["campaign_id"], q["investigator_id"]
    try:
        require_insane_offer(conn, cid, iid, channel, event)
    except CharacterError as exc:
        return None, localize(exc.args[0], lang)
    view = SanityView(SanityButtons(db_path, lang, cid, iid, q["snapshot"]["data"]["name"],
                                    talent_event=event, talent_roll=roll))
    view.sanity_post_id = q["message_id"]
    return view, None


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
            from dataclasses import asdict
            from apps.discord_bot.questions import Decision
            Decision(self.int_button).ask(db_path, "int", "either", user=news.user_id, campaign=campaign_id,
                                          investigator=investigator_id, event=news.event_id, data=asdict(news),
                                          existing=saved.get("int"))
        if mythos_event is not None:
            self.mythos_button = self._button(label("s2_btn_mythos", lang, 80), "🐙", self._mythos,
                                              discord.ButtonStyle.secondary)
            from apps.discord_bot.questions import Decision
            Decision(self.mythos_button).ask(db_path, "mythos", "keeper", amounts=("san",), campaign=campaign_id,
                                             investigator=investigator_id, event=mythos_event, data=dict(name=name),
                                             existing=saved.get("mythos"))
        if bouts:                       # the tables of the campaign's ruleset
            from cocbot.campaigns.sanity_bouts import bout_tables, button_code
            for key in bout_tables(ruleset or (news.ruleset if news is not None else PULP)):
                self.bout_buttons.append(self._button(label(button_code(key), lang, 80), "🌀", self._bout(key),
                                                      discord.ButtonStyle.danger))
        if self.bout_buttons:
            from apps.discord_bot.questions import Decision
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

        self.belief_button = None
        self.private_loss = private_loss
        if belief:
            self.belief_button = self._button(label("fx17c3_firsthand", lang, 80), "📖", self._belief,
                                              discord.ButtonStyle.danger)

            from apps.discord_bot.questions import Decision
            from dataclasses import asdict
            Decision(self.belief_button).ask(db_path, "belief.first", "either", amounts=("san",), campaign=campaign_id,
                  investigator=investigator_id, user=news.user_id, event=news.event_id,
                  data=dict(news=asdict(news), private=private_loss), existing=saved.get("belief.first"))

    async def _belief(self, interaction, button):
        from apps.discord_bot.belief_views import convert
        # History can undo belief while this post lives. Check its standing lines on every press.
        await convert(interaction, self._ctx(interaction), self.investigator_id, encounter=self.news,
                      private_loss=self.private_loss, decision=button.question)

    def _button(self, text: str, emoji: str, cb, style) -> discord.ui.Button:
        b = discord.ui.Button(label=text, emoji=emoji, style=style)

        async def run(interaction: discord.Interaction) -> None:
            if id(b) in self.used:
                await _say(interaction, f"⚠️ {render('nb_used', self.lang)}")
                return
            await cb(interaction, b)
        b.callback = run  # type: ignore[assignment]
        self.items.append(b)
        return b

    def attach(self, view: discord.ui.View) -> discord.ui.View:
        self.host = view
        if self.int_button:
            _int_posts[self.db_path, self.loss_event] = self
        for b in self.items:
            view.add_item(b)
        return view

    async def _spent(self, interaction: discord.Interaction, *buttons: discord.ui.Button,
                     message=None, combined=False) -> None:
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
            _int_posts.pop((self.db_path, self.loss_event), None)
        if message is not None and self.host is not None:
            from apps.discord_bot.post_views import shown_view
            try:
                changes = {}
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
                await message.edit(view=shown_view(self.host), **changes)
            except discord.HTTPException:
                log.warning("Could not disable a Sanity next-step button")

    def _ctx(self, interaction: discord.Interaction) -> Ctx:
        return Ctx(db_path=self.db_path, owner_id=interaction.user.id, guild_id=interaction.guild_id, lang=self.lang,
                   channel_id=getattr(interaction, "channel_id", None))

    def _keeper(self, interaction: discord.Interaction) -> bool:
        with get_conn(self.db_path) as conn:
            return CampaignService(conn).role_of(self.campaign_id, interaction.user.id) in KEEPER_ROLES

    # --- Roll INT ----------------------------------------------------------------------------------------------
    async def _int(self, interaction: discord.Interaction, b: discord.ui.Button) -> None:
        from apps.discord_bot.pulp_next import post_check_roll
        from apps.discord_bot.post_views import hold
        news = self.news
        # a Keeper or assistant may press it for the player (as the CON buttons), not the player's hero
        keeper = str(interaction.user.id) != str(news.user_id) and self._keeper(interaction)
        try:
            with get_conn(self.db_path) as conn:
                SD.check_int(conn, interaction.user.id, news, keeper)
        except CharacterError as e:
            await reply_error(interaction, e, self._ctx(interaction))
            return
        self.used.add(id(b))                    # taken now: a second press while this one rolls is refused
        box: dict = {}

        def validate(tx, row):
            SD.check_int(tx, interaction.user.id, news, keeper)

        b.question.validate_press = validate
        def judge(roll):
            with get_conn(self.db_path) as conn:
                box["res"] = SD.int_result(conn, interaction.user.id, news, roll.id, outcome(roll).regular_passed,
                                           self.lang, keeper)

        if keeper:
            from apps.discord_bot.pulp_next import keeper_con_roll
            roll = await keeper_con_roll(interaction, self.db_path, news.campaign_id, news.investigator_id, self.lang,
                                         judge, args=CheckArgs("INT"), line_code="b16s_keeper_rolled_int", question=b.question)
        else:
            roll = await post_check_roll(interaction, self.db_path, "INT", self.lang, dying_roll=False, judge=judge, question=b.question)
        if roll is None:
            self.used.discard(id(b))
            return
        res = box["res"]
        await _close_int_posts(self.db_path, news.event_id, interaction, self)
        text, view = int_text(self.db_path, news, res, self.lang)
        try:
            await announcer.post(interaction, text, view)
        except discord.HTTPException:
            log.warning("Could not post the INT roll's reading")

    # --- The Mythos caused it -------------------------------------------------------------------------------------
    async def _mythos(self, interaction: discord.Interaction, b: discord.ui.Button) -> None:
        try:
            with b.question.answering(interaction, "mythos") as conn:
                res = SD.mythos(conn, interaction.user.id, self.campaign_id, self.mythos_event)
        except CharacterError as e:
            await reply_error(interaction, e, self._ctx(interaction))
            return
        await announcer.post(interaction, mythos_text(res, interaction.user.id, self.lang))
        await self._spent(interaction, b)

    # --- an insane talent (Pulp) ----------------------------------------------------------------------------------
    async def _insane_talent(self, interaction: discord.Interaction, b: discord.ui.Button) -> None:
        """(Pulp Cthulhu p. 75): a Keeper rolls the insane talent the insanity may bring, as `/pulp table
        insane_talents` does about this hero (its Add press is the player's). Refused once the insanity is gone."""
        from apps.discord_bot.pulp_views import rng
        if not self._keeper(interaction):
            await _say(interaction, f"⚠️ {render('nt_keeper_only', self.lang)}")
            return
        try:
            with get_conn(self.db_path) as conn:
                inv = CampaignService(conn).entry(
                    interaction.user.id, self.campaign_id, self.investigator_id).investigator
            target = Target(inv, self.campaign_id, self.talent_event)
            text, view = draw_insane_talent(self.db_path, self.lang, target, interaction.user.id,
                                            interaction.channel_id, rng(), self.talent_roll)
        except CharacterError as e:
            await reply_error(interaction, e, self._ctx(interaction))
            return
        self.used.add(id(b))
        await announcer.post(interaction, text, view)
        if hasattr(self.host, "sanity_post_id"):
            message = original_post(self.host, interaction)
            try:
                if message and (controls := await spent_controls(message, b)):
                    await message.edit(**controls)
            except discord.HTTPException:
                log.warning("Could not disable the original insane talent button")
        await self._spent(interaction, b)

    # --- the bout of madness (Pulp) -------------------------------------------------------------------------------
    def _bout(self, key: str):
        async def cb(interaction: discord.Interaction, b: discord.ui.Button) -> None:
            from apps.discord_bot.post_views import hold
            from apps.discord_bot.pulp_table_next import Target, table_view
            from apps.discord_bot.pulp_views import rng
            from cocbot.pulp import rules as R
            from cocbot.pulp import table_effects as TE
            from cocbot.ui.pulp_text import table_text
            if not self._keeper(interaction):
                await _say(interaction, f"⚠️ {render('nt_keeper_only', self.lang)}")
                return
            from apps.discord_bot.pulp_amnesia import post as amnesia_post
            from apps.discord_bot.pulp_table_next import no_pulp_talents
            from cocbot.pulp.one_tx import one_tx
            from cocbot.campaigns.sanity_bouts import bout_tables, claim_bout
            from cocbot.characters.service import InvalidState
            try:
                with self.bout_buttons[0].question.answering(interaction, key) as conn:
                    svc = CampaignService(conn)
                    inv = svc.entry(interaction.user.id, self.campaign_id, self.investigator_id).investigator
                    target = Target(inv, self.campaign_id, self.insanity_event,
                                    self.loss_event if self.news and self.news.again else None)
                    if self.loss_event is not None:
                        why = SD.loss_bout_refusal(conn, self.campaign_id, self.investigator_id, self.loss_event,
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
                        why = SD.loss_bout_refusal(conn, self.campaign_id, self.investigator_id, self.loss_event,
                                                   self.name, self.insanity_event)
                    if why:
                        e = InvalidState(why)
                await reply_error(interaction, e, self._ctx(interaction))
                return
            if not claimed:                     # the loss's other post rolled it first
                await _say(interaction, f"⚠️ {render('fx13s_bout_rolled', self.lang, name=self.name)}")
                return
            self.used.update(id(x) for x in self.bout_buttons)
            text = table_text(tr, self.lang, campaign=True, rolled=extras, about=inv.name,
                              standard=no_pulp_talents(self.db_path, target))
            view = table_view(self.db_path, self.lang, target, tr.entry, extras)
            text = "\n".join([text] + am_lines)        # also the line for one with no pulp talents
            if am_view is not None:
                from apps.discord_bot.post_views import join_views
                view = join_views(view, am_view)
            await announcer.post(interaction, text, view)
            await self._spent(interaction, *self.bout_buttons)
        return cb


def reopened_belief(db_path, event_id, lang):
    """A reverted conversion can be offered afresh for the original loss."""
    from apps.discord_bot.questions import _news
    from cocbot.campaigns.questions import get
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT q.question_id FROM questions q JOIN campaign_events e "
                           "ON e.belief_source=q.event_id WHERE q.kind='belief.first' AND e.event_id=? "
                           "AND e.reverted_by_event_id IS NOT NULL ORDER BY q.question_id DESC LIMIT 1",
                           (event_id,)).fetchone()
        if not row:
            return None
        saved = get(conn, row[0])["snapshot"]["data"]
    news = _news(saved["news"])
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
        from apps.discord_bot.post_views import drop_buttons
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
        host.sanity_buttons = buttons           # the host may change them later (sanity_loss_views.ReduceView)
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


async def send_parts(first, rest, text: str, view: Optional[discord.ui.View], **kw):
    """The one way a writer's post goes out: a text past Discord's 2,000 characters goes as more than
    one message, split at a line end (cocbot.ui.pulp_text.split_message: nothing cut), the buttons on the last, which
    holds them. ``first`` sends the first message, ``rest`` each later one (both: (text, **kw) -> what was sent).
    Returns what the last send returned."""
    from apps.discord_bot.post_views import hold
    from cocbot.ui.pulp_text import split_message
    parts = split_message(text) or [""]
    sent = None
    earlier: list = []
    for n, part in enumerate(parts):
        extra = dict(kw)
        if view is not None and n == len(parts) - 1:
            extra["view"] = view
        sent = await (first if n == 0 else rest)(part, **extra)
        if "view" in extra:
            hold(view, sent)
        elif view is not None:
            earlier.append(_editable(sent))
    if view is not None:
        view.earlier_messages = earlier     # the post's messages before the one holding the view (None: not editable)
    return sent


def _editable(sent):
    """A sent message that can be edited later with the bot's own token (None: it cannot, e.g. a private one)."""
    msg = getattr(sent, "resource", sent)
    if msg is None or not hasattr(msg, "edit") or not hasattr(msg, "id"):
        return None
    if getattr(getattr(msg, "flags", None), "ephemeral", False):
        return None
    partial = getattr(getattr(msg, "channel", None), "get_partial_message", None)
    return partial(msg.id) if partial is not None else msg


async def send_post(interaction: discord.Interaction, text: str, view: Optional[discord.ui.View], **kw) -> None:
    """The post as the answer to the interaction (send_parts: split at a line when it is long, the view on the last
    message, held so its buttons are removed when their time is up)."""
    await send_parts(interaction.response.send_message, interaction.followup.send, text, view, **kw)


def _held_insanity(db_path: str, campaign_id: int, investigator_id: int) -> Optional[Tuple[str, str]]:
    """(key, label) of an insanity the bot set that the participant holds now (the gravest), or None."""
    with get_conn(db_path) as conn:
        r = conn.execute("SELECT bot_key, label FROM campaign_conditions WHERE campaign_id=? AND investigator_id=? AND "
                         "bot_key IN ('indefinite', 'temporary', 'permanent') AND removed_at IS NULL ORDER BY CASE "
                         "bot_key WHEN 'permanent' THEN 0 WHEN 'indefinite' THEN 1 ELSE 2 END, condition_id LIMIT 1",
                         (int(campaign_id), int(investigator_id))).fetchone()
    return None if r is None else (str(r[0]), str(r[1]))


def int_text(db_path: str, news: SD.News, res: SD.IntResult, lang: str) -> Tuple[str, Optional[discord.ui.View]]:
    """The INT roll's reading, with the Keeper's buttons after a success (the Mythos; the bout in a Pulp campaign)."""
    if not res.success:
        held = _held_insanity(db_path, news.campaign_id, news.investigator_id)
        if held is not None:                    # no temporary insanity, but the one held stands
            from cocbot.pulp.states import condition_name
            return render("fx13s_int_fail_held", lang, name=news.name, roll=res.roll_id,
                          label=condition_name(None, held[0], held[1], lang)), None
        return render("s2_int_fail", lang, name=news.name, roll=res.roll_id), None
    from cocbot.ui.pulp_text import displayed_unit
    hours = {c: displayed_unit("hours", res.hours, c) for c in ("en", "zh")}
    lines = [render("s2_int_success", lang, name=news.name, hours=hours, roll=res.roll_id)]
    # the post that says the insanity begins carries its bout, read from the present state: one bout per
    # loss (whichever post's buttons roll it), so none once the loss's bout was rolled; a standard 7e campaign rolls
    # the 7e tables
    from cocbot.campaigns.sanity_bouts import bout_rolled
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
    """Luck or a push made the loss's INT roll a success (SD.int_resettle, written with the spend): its
    reading posted in public with the Keeper's buttons, as the first success's. Nothing when there is none."""
    if settled is None:
        return
    try:
        from apps.discord_bot.post_views import hold
        loss, res = settled
        news = news_for(db_path, roll.user_id, roll.campaign_id, roll.investigator_id, loss, lang)
        if news is None:
            return
        text, view = int_text(db_path, news, res, lang)
        await announcer.post(interaction, text, view)
    except Exception:                                   # noqa: BLE001 - the spend and the insanity stand
        log.warning("Could not post the INT roll's new reading (roll %s)", getattr(roll, "id", None), exc_info=True)


async def after_int(db_path: str, interaction: discord.Interaction, roll, lang: str) -> None:
    """A typed INT check that was read as the loss's INT roll (SD.judge_typed_int, in run_check): its
    reading posted as Roll INT's is, so both end the same way."""
    try:
        from apps.discord_bot.post_views import hold
        with get_conn(db_path) as conn:
            got = SD.int_reading(conn, roll) if (roll.subject_key or "").upper() == "INT" else None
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


def mythos_text(res: SD.MythosResult, keeper_id: object, lang: str) -> str:
    text = render("s2_mythos_post", lang, keeper=mention(keeper_id), name=res.name, old=res.cm_old, new=res.cm_new,
                  gain=res.gain, why={c: render("s2_mythos_why_first" if res.first else "s2_mythos_why_later", c)
                                      for c in ("en", "zh")},
                  max_old=res.max_old, max_new=res.max_new)
    if getattr(res, "permanent", False):                  # the lowered maximum brought Sanity to 0
        text += "\n" + render("s2_permanent", lang, name=res.name,
                              label={c: render("s2_cond_permanent", c) for c in ("en", "zh")})
        if res.pulp:
            text += "\n" + render("fx18z_blaze", lang)
        text += "\n" + render("fx3_mythos_way", lang)      # the way out is by hand
    return text


def _period(conn, campaign_id, kind):
    from cocbot.campaigns.self_help import phase_event
    return (phase_event(conn, campaign_id) if kind == SD.INDEFINITE
            else SD.current_day(conn, campaign_id)[0])


def _last_removal(conn, mark):
    # Revert restores the same condition id. A button drawn before the removal stays spent.
    return conn.execute("SELECT MAX(event_id) FROM campaign_events WHERE campaign_id=? "
                        "AND kind='condition_remove' AND ref_id=?", (mark.campaign_id, mark.id)).fetchone()[0]


def _can_recover(entry):
    return entry.investigator.san != 0 and not any(m.bot_key == SD.PERMANENT for m in entry.conditions)


class RecoveryOffers(QuestionView):
    """A separate row of offers so a full page of improvement buttons still fits."""

    def __init__(self, ctx, period, rows):
        super().__init__(timeout=PANEL_TIMEOUT)
        self.message = None
        for name, mark, removed in rows:
            button = discord.ui.Button(label=label("fx18z_end", ctx.lang, 80, name=name, id=mark.id))
            from dataclasses import asdict
            from apps.discord_bot.questions import Decision
            question = Decision(button).ask(ctx.db_path, "recovery", "keeper", campaign=mark.campaign_id,
                                            investigator=mark.investigator_id, channel=ctx.channel_id,
                                            data=dict(period=period, mark=asdict(mark), removed=removed, name=name))
            button.callback = self._end(ctx, period, mark, removed, question)
            self.add_item(button)

    async def on_timeout(self):
        from apps.discord_bot.post_views import drop_buttons
        await drop_buttons(self)

    def _end(self, ctx, period, mark, removed, question):
        async def press(interaction):
            from cocbot.characters.service import InvalidState
            from cocbot.pulp.one_tx import one_tx
            actor, cid = interaction.user.id, mark.campaign_id
            try:
                with question.answering(interaction, "end") as conn:
                    svc = CampaignService(conn)
                    entry = svc.entry(actor, cid, mark.investigator_id)
                    # Treatment may have shortened this very mark since the post.
                    here = svc.campaign_for_channel(interaction.channel_id)
                    if (not here or here.id != cid or not _can_recover(entry) or mark not in entry.conditions
                            or removed != _last_removal(conn, mark)
                            or period != _period(conn, cid, mark.bot_key)):
                        raise InvalidState(Msg("fx18z_stale"))
                    svc.remove_condition(actor, cid, mark.id)
                    remaining = [m.shown(ctx.lang) for m in entry.conditions
                                 if m.id != mark.id and m.bot_key in (SD.TEMPORARY, SD.INDEFINITE)]
            except CharacterError as e:
                await reply_error(interaction, e, ctx)
                return
            text = render("fx18f2_remaining" if remaining else "fx18z_ended", ctx.lang,
                          name=entry.investigator.name, mark=mark.shown(ctx.lang), remaining=", ".join(remaining))
            await announcer.post(interaction, text if remaining else "")
        return press


def recovery_offers(conn, ctx, campaign_id, kind=SD.TEMPORARY):
    roster = CampaignService(conn).roster(ctx.owner_id, campaign_id)
    rows = [(e.investigator.name, m, _last_removal(conn, m)) for e in roster if _can_recover(e)
            for m in e.conditions if m.bot_key == kind]
    period = _period(conn, campaign_id, kind)
    code = "fx18z_sleep" if kind == SD.TEMPORARY else "fx18z_phase"
    if kind == SD.INDEFINITE and CampaignService(conn).channel_rules(campaign_id)[1].ruleset == PULP:
        code = "tr2_phase_pulp"
    heading = render(code, ctx.lang)
    posts = []
    for i in range(0, len(rows), 25):
        group = rows[i:i + 25]
        lines = [f"• #{mark.id} **{name}** · {mark.shown(ctx.lang)}" for name, mark, _ in group]
        posts.append(("\n".join([heading, *lines]), RecoveryOffers(ctx, period, group)))
    return posts


async def post_recovery(interaction, posts):
    for text, view in posts:
        send = interaction.followup.send
        await send_parts(send, send, text, view, allowed_mentions=discord.AllowedMentions.none())


def previous_rest(conn, campaign_id, day):
    """Start of yesterday if the Keeper gave that day's rest, including across restarts."""
    previous = conn.execute("SELECT ref_id FROM campaign_events WHERE campaign_id=? AND kind='rest_day' "
                            "AND new_value=? ORDER BY event_id DESC LIMIT 1",
                            (campaign_id, str(day - 1))).fetchone()
    return previous[0] if previous else None


def day_text(conn, campaign_id: int, keeper_id: object, number: int, rows, lang: str) -> str:
    """/keeper day's post."""
    camp = CampaignService(conn)._campaign(campaign_id)
    since = previous_rest(conn, campaign_id, number)
    if since is None:
        lines = [render("s2_day_begin", lang, day=number, campaign=camp.name if camp else "?", keeper=mention(keeper_id))]
    else:
        lines = [render("tr2_day", lang, day=number, campaign=camp.name)]
        changed = {str(uid) for uid, in conn.execute(
            "SELECT p.user_id FROM campaign_events e JOIN campaign_investigators p "
            "ON p.investigator_id=e.investigator_id AND p.campaign_id=e.campaign_id "
            "WHERE e.campaign_id=? AND e.event_id>? AND (e.kind='join' OR e.field IN ('san','cthulhu_mythos'))",
            (campaign_id, since))}
    for r in rows:
        if since is not None and str(r.user_id) not in changed:
            continue
        at = (int(r.san) + 4) // 5 if r.san else None
        code = "s2_day_row" if at else "s2_day_row_none"
        if since is not None:
            code = "tr2_day_row" if at else "tr2_day_row_none"
        lines.append(render(code, lang, name=r.name, user=mention(r.user_id), san="—" if r.san is None else r.san,
                            max="—" if r.maximum is None else r.maximum, at=at))
    if not rows:
        lines.append(render("s2_day_empty", lang))
    return "\n".join(lines)


async def day_command(db_path: str, interaction: discord.Interaction) -> None:
    """/keeper day: in a campaign channel, a Keeper or assistant begins a new game day, posted there."""
    from apps.discord_bot.campaign_cog import _ctx
    ctx = _ctx(db_path, interaction)
    channel = getattr(interaction, "channel_id", None)
    try:
        with get_conn(db_path) as conn:
            camp = CampaignService(conn).campaign_for_channel(channel)
            if camp is None:
                await interaction.response.send_message(render("s2_day_need_channel", ctx.lang), ephemeral=True)
                return
            number, rows = SD.begin_day(conn, interaction.user.id, camp.id)
            text = day_text(conn, camp.id, interaction.user.id, number, rows, ctx.lang)
            day_event = SD.current_day(conn, camp.id)[0]
            offers = recovery_offers(conn, ctx, camp.id)
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    from apps.discord_bot.wound_views import RestDayView
    await announcer.post(interaction, text, RestDayView(db_path, ctx.lang, camp.id, day_event))
    await post_recovery(interaction, offers)


__all__ = ["SanityButtons", "SanityView", "buttons_for", "day_command", "day_text", "follow", "int_text", "onset_event",
           "mythos_text", "news_for", "news_lines", "revert_bouts", "send_parts", "send_post", "withdrawn_lines"]
