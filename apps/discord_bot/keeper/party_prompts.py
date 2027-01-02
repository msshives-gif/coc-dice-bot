"""Public party rolls, awards and the Keeper's choice of who rolls.

A player's button runs /check through plain_check. A Keeper rolling for a player
uses keeper_roll_for_player. Prompted Sanity losses use sanity_loss_views.write_loss.
Prompts with a loss or award store one question per player for restart recovery."""
from __future__ import annotations

import logging
import time
from contextlib import nullcontext
from dataclasses import asdict
from types import SimpleNamespace
from typing import Dict, List, Optional
from uuid import uuid4

import discord

from engine.table import shown_ids
from engine.discord.post_views import drop_current
from engine.discord import announcer, sheet_receipts, delivery, replies
from apps.discord_bot.posts.panels import PANEL_TIMEOUT
from apps.discord_bot.posts.questions import QuestionView
from engine.discord.screen_tags import tag
from apps.discord_bot.keeper import party_status

from cocbot.campaigns import questions as store, sanity_loss as SL
from cocbot.campaigns.party import Award, Readout, Row, award, readout
from cocbot.campaigns.service import CampaignService
from cocbot.characters.check_target import CheckTargetError
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.storage import requests
from engine.text.i18n import label, localize, render
from engine.text.preferences import get_language
from engine.storage.one_tx import one_tx
from cocbot.rolls.check_run import CheckArgs
from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
from engine.table.console_text import mention
from engine.text.post_text import split_message
from engine.table import audience, results
from engine.text import refusals

log = logging.getLogger(__name__)
SELECT_MAX = 25                 # Discord: options in one select menu


async def _still_here(db_path, interaction, ro, lang) -> bool:
    with get_conn(db_path) as conn:
        active = results.active(conn, ro.campaign_id)
        here = CampaignService(conn).campaign_for_channel(getattr(interaction, "channel_id", None))
    if not active:
        await replies.private(interaction, render("fxcc_ended", lang))
        return False
    if here is not None and here.id == ro.campaign_id:
        return True
    await replies.private(interaction, render("fx17c_party_moved", lang, campaign=ro.campaign_name))
    return False


def _names(rows, lang: str, marks: bool = False) -> str:
    out = []
    for r in rows:
        shown = f"**{r.name}**"
        if marks and r.marks:
            shown += f" ({r.marks_text(lang)})"
        out.append(shown)
    return ", ".join(out)


def _dice_code(bp: int) -> str:
    code = "b15r_bp_none" if bp == 0 else "b15r_bonus" if bp > 0 else "b15r_penalty"
    return code + "1" if abs(bp) == 1 else code


def _how(lang: str, difficulty: str, bp: int) -> str:
    parts = []
    if difficulty != "regular":
        parts.append(render(f"diff_{difficulty}", lang))
    if bp:
        parts.append(render(_dice_code(bp), lang, n=abs(bp)))
    return f" ({', '.join(parts)})" if parts else ""


class PromptView(QuestionView):
    """The public roll prompt: Roll, once per prompted player, runs that player's own /check."""

    def __init__(self, bot, db_path: str, ro: Readout, keeper_id: object, rows: List[Row], difficulty: str, bp: int,
                 loss: Optional[str], group: bool, down: List[Row], cannot: List[Row], lang: str,
                 creature: Optional[str] = None, among: Optional[List[int]] = None, *, channel=None, saved=None):
        super().__init__(timeout=LUCK_WINDOW_SECONDS)
        # a group Luck roll's group (the investigators picked; None: everyone), read again at the press,
        # and the one the post first named when the lowest Luck has changed since (who rolls instead is said)
        self.among = None if among is None else set(int(i) for i in among)
        self.instead_of: Optional[Row] = None
        self.bot, self.db_path, self.ro, self.keeper_id = bot, db_path, ro, keeper_id
        self.creature = creature                        # the loss is to this creature (or None)
        self.difficulty, self.bp, self.loss, self.group, self.lang = difficulty, bp, loss, group, lang
        self.prompted: Dict[str, Row] = {r.user_id: r for r in rows}
        self.down, self.cannot = down, cannot
        self.rolled: Dict[str, Optional[int]] = {}      # user id -> the roll (None: being rolled now)
        self.rolled_by: Dict[str, str] = {}
        self.asking: Dict[str, discord.ui.View] = {}    # user id -> the weapon question open for their roll
        self.message = None
        self.earlier_messages: list = []                # the post's parts before the one with Roll
        self.later_messages: list = []                  # and the parts sent after it when the post grew
        self._channel = channel
        self.post_key = uuid4().hex
        self._regrouped = False
        self.roll_button = discord.ui.Button(label=label("b15r_btn_roll", lang, 80), emoji="🎲",
                                             style=discord.ButtonStyle.primary)
        self.roll_button.callback = self._roll  # type: ignore[assignment]
        self.add_item(self.roll_button)
        self.departed = {}
        self.questions = {}
        if type(self) is PromptView and loss:
            self.prepare(channel, saved)
        elif type(self) is PromptView:
            tag(self, "prompt")

    def prepare(self, channel, saved, award=None):
        from apps.discord_bot.posts.questions import Decision
        group = None
        if saved:
            for uid, q in saved.items():
                offer = Decision()
                offer.question_db, offer.question_id = self.db_path, q["question_id"]
                self.questions[uid] = offer
            self._sync_answers(saved)
        else:
            field = "luck" if self.ro.luck else "san"
            readout = asdict(self.ro)
            with get_conn(self.db_path) as db, one_tx(db) as conn:
                svc = CampaignService(conn)
                for uid, row in self.prompted.items():
                    inv = svc._view(svc.participant(self.ro.campaign_id, row.investigator_id))
                    data = dict(readout=readout, keeper=self.keeper_id, award=award, loss=self.loss,
                                creature=self.creature, group=group, difficulty=self.difficulty, bp=self.bp)
                    offer = Decision().ask(self.db_path, "party", "either", campaign=self.ro.campaign_id,
                                user=uid, investigator=inv.id, amounts={field: getattr(inv, field)}, data=data,
                                channel=channel, tx=conn)
                    self.questions[uid] = offer
                    group = group or offer.question_id
        self.shared_questions = self.questions.values()
        first = next(iter(self.shared_questions))
        first.children = (self.roll_button,)
        first.tag()

    def on_held(self):
        party_status.posted(self)

    def _sync_answers(self, saved=None):
        """Another copy of the prompt may have recorded rolls since this one was shown."""
        if not self.questions:
            return
        if saved is None:
            with get_conn(self.db_path) as conn:
                saved = {uid: store.get(conn, offer.question_id) for uid, offer in self.questions.items()}
        for uid, q in saved.items():
            if q["answer"] == "party.left":
                self.departed[uid] = self.prompted[uid]
            if q["status"] == "answered":
                data = q["snapshot"]["data"]
                self.rolled[uid] = data.get("result", 0)
                self.rolled_by[uid] = q["answered_by"]
                if data.get("given"):
                    by = None if uid == q["answered_by"] else mention(q["answered_by"])
                    self.results[uid] = award_line(Award(**data["given"]), self.lang, by)
            elif self.rolled.get(uid) is not None:
                del self.rolled[uid]

    async def on_timeout(self) -> None:
        if self.message is not None:
            async with delivery.edit_lock(self.db_path, self._channel, getattr(self.message, "id", None)):
                try:
                    self.guard_destination()
                except sheet_receipts.DestinationChanged:
                    return
                await drop_current(self, self.message)

    def text(self, *, receipt=False) -> str:
        lang, ro = self.lang, self.ro
        who = ", ".join(f"<@{r.user_id}> (**{r.name}**{', ' + r.label if ro.mixed else ''})"
                        for r in self.prompted.values())
        if receipt:
            lines = []
        elif self.group:
            code = "fx15p_prompt_group_picked" if self.group == "picked" else "b15r_prompt_group"
            lines = [render(code, lang, keeper=mention(self.keeper_id), who=who)]
        else:
            lines = [render("b15r_prompt", lang, keeper=mention(self.keeper_id), what=ro.label,
                            how=_how(lang, self.difficulty, self.bp), who=who)]
        if self.loss:
            lines.append(render("b15r_prompt_loss", lang, loss=self.loss))
            if self.creature:
                lines.append(render("b16p1_prompt_creature", lang, creature=self.creature))
        if self.instead_of is not None:
            now = next(iter(self.prompted.values()))
            lines.append(render("b16p1_group_instead", lang, old=self.instead_of.name, new=now.name,
                                who=f"<@{now.user_id}>"))
        if self.down:
            lines.append(render("b15r_left_out", lang, people=_names(self.down, lang, marks=True)))
        if self.cannot:
            lines.append(render("b15r_not_prompted_cannot", lang, people=_names(self.cannot, lang)))
        with get_conn(self.db_path) as conn:
            shown = shown_ids.shown_many(conn, (n for n in self.rolled.values() if n))
        done = [f"**{self.prompted[u].name}** (#{shown[r]})" for u, r in self.rolled.items() if r]
        if done:
            lines.append(render("b15r_rolled", lang, list=", ".join(done)))
        party_status.progress(self, lines, done, "b15r_all_rolled")
        return "\n".join(lines)          # never cut; posted and redrawn in parts (_redraw)

    def _refusal(self, uid: str, lang: Optional[str] = None) -> Optional[str]:
        """Why this press (or this weapon answer) rolls nothing for prompted player uid (in the presser's language), or
        None: already rolled or being rolled, the weapon question for that roll open, or that player's investigator no
        longer the one the prompt named (read again when the weapon question is answered)."""
        with get_conn(self.db_path) as conn:
            lang = lang or get_language(conn, uid, None)
            svc = CampaignService(conn)
            if uid not in self.prompted:
                return render("b15r_not_prompted", lang, people=_names(self.prompted.values(), lang))
            row = self.prompted[uid]
            if uid in self.rolled:
                return party_status.receipt(self, uid, lang)
            if self._asking(uid):
                return render("fx15p_pick_open", lang, name=row.name)
            here = svc.campaign_for_channel(self._channel)
            ctx = svc.context(uid, self._channel) if here is not None and here.id == self.ro.campaign_id else None
            if ctx is None or ctx.participant.investigator_id != row.investigator_id:
                return render("b15r_not_playing", lang, name=row.name)
        return render("screen_party_closed", lang) if uid in self.departed else None

    def _sync_slots(self):
        """A private answer may have been handled by recovery or another copy of the post."""
        if self.asking:
            with get_conn(self.db_path) as tx:
                for uid, view in self.asking.items():
                    row = tx.execute("SELECT test_id FROM question_records WHERE question_id=?",
                                     (view.prompt.ask.snapshot["group"],)).fetchone()
                    if row and row[0]:
                        self.rolled[uid] = row[0]
                        self.rolled_by[uid] = view.prompt.ask.user

    def _asking(self, uid: str) -> bool:
        """A weapon question for uid's roll on this prompt is open (asked at their press or a Keeper's)."""
        q = self.asking.get(uid)
        if not q:
            return False
        with get_conn(self.db_path) as db, one_tx(db) as tx:
            from engine.discord.decision_types import read_in
            from engine.storage import questions
            ask = read_in(tx, q.prompt.ask.key)
            if ask and ask.status == "open":
                expired = time.time() >= ask.snapshot["until"]
                seat = CampaignService(tx).context(uid, self._channel)
                if (not expired and seat and seat.campaign.id == ask.campaign
                        and seat.participant.investigator_id == ask.character
                        and (ask.user == uid or audience.is_gm(tx, ask.campaign, ask.user))):
                    return True
                questions.finish(tx, ask.key, "stale", None, "expired" if expired else "withdrawn")
        q.stop()
        self.asking.pop(uid, None)
        return False

    def _is_keeper(self, uid: str) -> bool:
        return audience.is_gm(self.db_path, self.ro.campaign_id, uid)

    def _stored(self, uid: str, row: Row, roll, interaction, notes: list) -> None:
        """The prompt's roll is written: counted as uid's one roll, and the loss set on the prompt entered
        for it with what it brings, all before any Discord call (what to post is kept in notes)."""
        if roll is None or int(roll.investigator_id or 0) != int(row.investigator_id):
            return
        self.rolled[uid] = int(roll.id)
        self.rolled_by[uid] = str(interaction.user.id)
        if self.loss:
            with get_conn(self.db_path) as conn:
                store.revise(conn, self.questions[uid].question_id, result=int(roll.id))
            notes.append(self._write_loss(interaction, int(roll.id), row))
        if self._int_unread(roll):                  # said under the roll, never read
            notes.append((render("fx16c_prompt_int", self.lang, name=row.name), None))

    def _int_unread(self, roll) -> bool:
        """A prompt's INT (or Idea) roll is never read as a Sanity loss's INT roll (the prompt cannot
        say the Keeper asked for that one). True when such a roll is due for the hero now (sanity_day.int_due), so the
        post says it was not read and how it is made."""
        if (roll is None or roll.campaign_id is None or roll.investigator_id is None
                or roll.subject_kind != "characteristic" or (roll.subject_key or "").upper() != "INT"):
            return False
        try:
            from cocbot.campaigns.sanity_day import int_due
            with get_conn(self.db_path) as conn:
                return int_due(conn, roll.campaign_id, roll.investigator_id) is not None
        except Exception:                                   # noqa: BLE001 - the roll stands; only the line is lost
            log.warning("campaign %s: could not read whether an INT roll is due", self.ro.campaign_id, exc_info=True)
            return False

    def _regroup(self, interaction, lang: str) -> Optional[str]:
        """A group Luck roll not yet rolled: its group read again now (Keeper Rulebook p. 90: the lowest
        Luck rolls). When someone else now has the lowest, they are the one prompted, and the post says so. A refusal
        in words when the group cannot be read again (nothing is rolled), else None."""
        if not self.group or self.rolled:
            return None
        try:
            with get_conn(self.db_path) as conn:
                ro = readout(conn, self.keeper_id, self.ro.campaign_id, self.ro.what,
                             getattr(interaction, "guild_id", None))
        except (CharacterError, CheckTargetError):
            return render("b16p1_group_unread", lang)
        among = [r for r in ro.rows if r.user_id not in self.departed
                 and (self.among is None or r.investigator_id in self.among)]
        named = next(iter(self.prompted.values()))
        now = ro.lowest(among)
        if now is None:
            return render("b15r_none_able", lang, people=_names([r for r in among if r.down], lang, marks=True) or "—")
        same = next((r for r in among if r.investigator_id == named.investigator_id and not r.down
                     and r.value is not None and r.value <= now.value), None)    # a tie keeps the one named
        self.ro, self.down = ro, [r for r in among if r.down]
        if same is not None:
            self.prompted = {same.user_id: same}
            return None
        self.instead_of = self.instead_of or named
        self.prompted = {now.user_id: now}
        self._regrouped = True
        return None

    async def _roll(self, interaction: discord.Interaction) -> None:
        uid = str(interaction.user.id)
        self._regrouped = False
        lang = replies.language(self.db_path, interaction)
        if not await _still_here(self.db_path, interaction, self.ro, lang):
            return
        if self._channel is None:
            self._channel = interaction.channel_id
        if str(self._channel) != str(interaction.channel_id):
            return await replies.refuse(interaction, "wrong_channel", self.db_path)
        self._sync_slots()
        self._sync_answers()
        why = self._regroup(interaction, lang)
        if why is not None:
            await replies.private(interaction, f"⚠️ {why}")
            return
        if self._regrouped:                             # the post names who rolls now
            # Regrouping can redraw other parts of the post before anyone rolls.
            if not interaction.response.is_done():
                await interaction.response.defer()
            if not await self._redraw(interaction, interaction):
                return
            if uid not in self.prompted and not self._is_keeper(uid):
                now = next(iter(self.prompted.values()))
                await replies.private(interaction, "⚠️ " + render("b16p1_group_instead", lang, old=self.instead_of.name,
                                                            new=now.name, who=f"<@{now.user_id}>"))
                return
        if uid not in self.prompted and self._is_keeper(uid):      # the roll of a player not here
            await self._keeper_press(interaction)
            return
        why = self._refusal(uid, replies.language(self.db_path, interaction))
        if why is not None:
            await replies.reply_error(interaction, InvalidState(why), self.db_path)
            return
        from apps.discord_bot.play.combat.weapon_pick_views import picking
        row = self.prompted[uid]
        plain = (self.bot or interaction.client).tree.get_command("check").extras["plain_check"]
        lang = replies.language(self.db_path, interaction)
        notes: list = []

        async def go(it, a) -> None:
            """The player's own /check (plain_check in check_command.py), at the press or at the weapon question's answer."""
            again = None if a.pick else self._refusal(uid, replies.language(self.db_path, it))
            if again is not None:
                await replies.reply_error(it, InvalidState(again), self.db_path)
                return
            self.rolled[uid] = None                     # a second press while this one runs is refused
            try:
                await plain(it, a, stored=lambda roll: self._stored(uid, row, roll, it, notes),
                            **({"question": self.questions[uid]} if uid in self.questions else {}))
            finally:
                if self.rolled.get(uid, 0) is None:     # /check refused it and said why: the player may press again
                    del self.rolled[uid]
            if self.rolled.get(uid) is None:
                return
            if await self._redraw(it, interaction, it.followup.send):
                await self._say_loss(it, notes)
        args = CheckArgs(self.ro.what, self.bp, self.difficulty, prompted=True)
        await picking(self.db_path, interaction, args, lang, go,
                      party=(self, uid, getattr(interaction, "message", None) or self.message))

    # --- a Keeper's press rolls for an absent player ---
    async def _keeper_press(self, interaction: discord.Interaction) -> None:
        """A Keeper chooses a target on any multi-person prompt, even if only one player remains.
        It is the investigator's own roll, made at the Keeper's press as a Keeper-pressed CON roll is
        (followup_checks.keeper_roll_for_player: posted in the open naming the Keeper, Luck and Push the player's), and counts as
        that player's one roll for the prompt."""
        lang = replies.language(self.db_path, interaction)
        self._sync_answers()
        waiting = [u for u in party_status.seated(self) if u not in self.rolled]
        if not waiting:
            if type(self) is PromptView and self.rolled:
                text = "\n".join(party_status.receipt(self, u, lang) for u in self.rolled)
                return await replies.private(interaction, text, allowed_mentions=discord.AllowedMentions.none())
            await replies.private(interaction, f"⚠️ {render('b15j_k_none_left', lang)}")
            return
        prompt = SimpleNamespace(message=getattr(interaction, "message", None) or self.message)
        if len(self.prompted) == 1:
            await self._keeper_roll(interaction, waiting[0], prompt, lang)
            return
        await replies.private(interaction, render("b15j_k_which", lang),
                              view=KeeperWhichView(self, waiting, prompt, lang, interaction.user.id))

    def _keeper_refusal(self, keeper: object, uid: str, lang: str) -> Optional[str]:
        """Why a Keeper's roll for uid is not made now: the presser no longer a Keeper of the campaign
        (read at each step: the press, the choice of whose roll, the weapon answer), or the player's own refusal."""
        if not self._is_keeper(str(keeper)):
            return refusals.text("gm_only", lang)
        row = self.prompted[uid]
        if uid in self.rolled:                          # rolled (or being rolled) since the Keeper pressed
            return party_status.receipt(self, uid, lang)
        if self._asking(uid):
            return render("fx15p_pick_open", lang, name=row.name)
        with get_conn(self.db_path) as conn:            # the player's investigator still plays here, as for their press
            svc = CampaignService(conn)
            here = svc.campaign_for_channel(self._channel)
            ctx = svc.context(uid, self._channel) if here is not None and here.id == self.ro.campaign_id else None
        if ctx is None or ctx.participant.investigator_id != row.investigator_id:
            return render("b15r_not_playing", lang, name=row.name)
        return render("screen_party_closed", lang) if uid in self.departed else None

    async def _keeper_roll(self, interaction, uid: str, prompt, lang: str) -> None:
        """The roll for prompted player uid, at a Keeper's press (a weapon skill: the weapon question goes to that
        Keeper, weapon_pick_views.picking)."""
        from apps.discord_bot.play.rolls.followup_checks import roll_for
        from apps.discord_bot.play.combat.weapon_pick_views import picking
        row = self.prompted[uid]
        why = self._keeper_refusal(interaction.user.id, uid, replies.language(self.db_path, interaction))
        if why is not None:
            await replies.reply_error(interaction, InvalidState(why), self.db_path)
            return
        args = CheckArgs(self.ro.what, self.bp, self.difficulty, prompted=True)
        notes: list = []

        async def go(it, a) -> None:
            again = None if a.pick else self._keeper_refusal(it.user.id, uid, replies.language(self.db_path, it))
            if again is not None:
                await replies.reply_error(it, InvalidState(again), self.db_path)
                return
            self.rolled[uid] = None
            try:
                roll = await roll_for(it, a, path=self.db_path, campaign=self.ro.campaign_id,
                                      character=row.investigator_id, lang=lang, question=self.questions.get(uid),
                                      stored=lambda rl: self._stored(uid, row, rl, it, notes))
            finally:
                if self.rolled.get(uid, 0) is None:
                    del self.rolled[uid]
            if roll is None:
                return
            if await self._redraw(it, prompt, it.followup.send):
                await self._say_loss(it, notes)
        await picking(self.db_path, interaction, args, lang, go, party=(self, uid, prompt.message))

    def guard_destination(self):
        with get_conn(self.db_path) as tx:
            sheet_receipts.guard_link(tx, self._channel, campaign=self.ro.campaign_id, require_link=True)

    async def _redraw(self, interaction, post, send=None) -> bool:
        target = getattr(post, "message", None) or self.message
        lock = delivery.edit_lock(self.db_path, self._channel, getattr(target, "id", None))
        if lock.locked() and not interaction.response.is_done():
            await interaction.response.defer()
        async with lock:
            try:
                self.guard_destination()
                await self._parts(post, send, reader=str(interaction.user.id))
                original = getattr(self, "original_post", None)
                if (original and original[1] and original[1] != str(getattr(target, "id", ""))
                        and len(party_status.seated(self)) < len(self.prompted)):
                    await party_status._refresh(interaction, self.db_path, *original)
                return True
            except sheet_receipts.DestinationChanged:
                req = requests.current.get()
                if req and req.roll_id:
                    await replies.delivery_problem(interaction, req.roll_id, path=self.db_path)
                else:
                    await replies.refuse(interaction, "changed", self.db_path)
                return False

    async def _parts(self, interaction, send, *, reader=None):
        """The post redrawn. Its text split at line ends over the post's messages in order (the parts
        before the Roll button's message, that message, the parts sent after it); a part more than the post has is sent
        with send (the pressing interaction's follow-up), so no line is dropped."""
        target = getattr(interaction, "message", None) or self.message
        done = party_status.answered(self, target, reader)
        if target is None:
            return
        private = getattr(getattr(target, "flags", None), "ephemeral", False) is True
        parts = split_message(self.text(receipt=done and private))
        if not parts:
            return
        earlier = list(getattr(self, "earlier_messages", None) or [])
        slots = [*earlier, target, *self.later_messages]
        none = discord.AllowedMentions.none()
        for n, msg in enumerate(slots):
            if msg is None:                             # a part that cannot be edited stays as it was
                continue
            try:
                kw = {"content": parts[n] if n < len(parts) else "—", "allowed_mentions": none}
                if done and n == len(earlier):
                    kw["view"] = None
                lock = (nullcontext() if msg is target else
                        delivery.edit_lock(self.db_path, self._channel, msg.id))
                async with lock:
                    self.guard_destination()
                    await msg.edit(**kw)
                if hasattr(interaction, "response"):   # a press, not a prompt: its post shows the result
                    delivery.shown(interaction)
            except discord.HTTPException:
                log.warning("campaign %s: could not update the roll prompt", self.ro.campaign_id)
        for part in parts[len(slots):]:
            if send is None:
                log.warning("campaign %s: a part of the roll prompt had nowhere to go", self.ro.campaign_id)
                break
            try:
                self.guard_destination()
                self.later_messages.append(replies.editable(await send(part, allowed_mentions=none, wait=True)))
            except discord.HTTPException:
                log.warning("campaign %s: could not post a part of the roll prompt", self.ro.campaign_id)

    def _write_loss(self, interaction, roll_id: int, row: Row):
        """The loss set on the prompt, entered for this roll by the Sanity loss form's writer (write_loss), the Keeper
        as actor, before the roll is posted. A bout that may still be running, or a refusal, leaves it to
        the roll's own Sanity loss button. (text, view) to post, or None."""
        from apps.discord_bot.play.sanity.bout_gate import bout_running
        from apps.discord_bot.play.sanity.sanity_loss_views import write_loss
        lang = self.lang
        try:
            if bout_running(self.db_path, self.keeper_id, roll_id, self.loss) is not None:
                return render("b15r_loss_bout", lang, name=row.name), None
            return write_loss(self.db_path, self.keeper_id, roll_id, self.loss, self.creature, lang)
        except SL.AlreadyApplied:
            return None
        except CharacterError as e:
            return render("b15r_loss_refused", lang, name=row.name, reason=replies.error_text(e, lang, self.db_path)), None

    async def _say_loss(self, interaction, notes: list) -> None:
        """The loss entered for the roll, posted under it (send_parts: the Sanity loss form's post). The loss is
        written already: a failed send loses only this message."""
        for note in notes:
            if note is None:
                continue
            text, view = note
            await announcer.post(interaction, text, view, check=self.guard_destination)


class AwardPromptView(PromptView):
    """The public award prompt (Keeper Rulebook p. 167). No Sanity roll: each prompted player's press rolls
    their own award and adds it through /adjust's writer (cocbot.campaigns.party.award: the cap at that hero's maximum,
    the refusal while Permanently insane, the History line); a Keeper's press makes it for an absent player (the
    post names the Keeper). Once per player, as the roll prompt."""

    def __init__(self, bot, db_path: str, ro: Readout, keeper_id: object, rows: List[Row], award_text: str,
                 down: List[Row], cannot: List[Row], lang: str, *, channel=None, saved=None):
        super().__init__(bot, db_path, ro, keeper_id, rows, "regular", 0, None, False, down, cannot, lang,
                         channel=channel)
        self.award = award_text
        self.results: Dict[str, str] = {}               # user id -> the hero's line on the post (in the post's language)
        self.prepare(channel, saved, award_text)
        self.roll_button.label = label("b16n_btn_roll_award", lang, 80)
        self.roll_button.emoji = "🎁"

    def text(self, *, receipt=False) -> str:
        lang = self.lang
        who = ", ".join(f"<@{r.user_id}> (**{r.name}**)" for r in self.prompted.values())
        lines = [] if receipt else [render("fx17c3_luck_prompt" if self.ro.luck else "b16n_prompt", lang,
                                        keeper=mention(self.keeper_id), award=self.award, who=who)]
        if self.down:
            lines.append(render("b15r_left_out", lang, people=_names(self.down, lang, marks=True)))
        if self.cannot:
            lines.append(render("b15r_not_prompted_cannot", lang, people=_names(self.cannot, lang)))
        lines += [self.results[u] for u in self.prompted if u in self.results]
        party_status.progress(self, lines, self.results, "b16n_all_awarded")
        return "\n".join(lines)

    def _done(self, uid: str, lang: str) -> Optional[str]:
        """The award of prompted player uid already rolled (said with what it gave), else None."""
        if self.rolled.get(uid) is None or uid not in self.results:
            return None
        return render("b16n_award_already", lang, name=self.prompted[uid].name)

    def _refusal(self, uid: str, lang: Optional[str] = None) -> Optional[str]:
        if uid in self.prompted:
            with get_conn(self.db_path) as conn:
                done = self._done(uid, lang or get_language(conn, uid, None))
            if done is not None:
                return done
        return super()._refusal(uid, lang)

    def _keeper_refusal(self, keeper: object, uid: str, lang: str) -> Optional[str]:
        if self._is_keeper(str(keeper)) and self._done(uid, lang) is not None:
            return self._done(uid, lang)
        return super()._keeper_refusal(keeper, uid, lang)

    async def _roll(self, interaction: discord.Interaction) -> None:
        uid = str(interaction.user.id)
        lang = replies.language(self.db_path, interaction)
        if not await _still_here(self.db_path, interaction, self.ro, lang):
            return
        if self._channel is None:
            self._channel = interaction.channel_id
        if str(self._channel) != str(interaction.channel_id):
            return await replies.refuse(interaction, "wrong_channel", self.db_path)
        self._sync_slots()
        if uid not in self.prompted and self._is_keeper(uid):      # a Keeper's press: for a player not here
            await self._keeper_press(interaction)
            return
        why = self._refusal(uid, lang)
        if why is not None:
            await replies.reply_error(interaction, InvalidState(why), self.db_path)
            return
        prompt = SimpleNamespace(message=getattr(interaction, "message", None) or self.message)
        await self._give(interaction, uid, interaction.user.id, prompt, lang)

    async def _keeper_roll(self, interaction, uid: str, prompt, lang: str) -> None:
        why = self._keeper_refusal(interaction.user.id, uid, lang)
        if why is not None:
            await replies.reply_error(interaction, InvalidState(why), self.db_path)
            return
        await self._give(interaction, uid, interaction.user.id, prompt, lang)

    async def _give(self, interaction, uid: str, actor: object, prompt, lang: str) -> None:
        """The award written (one transaction, before any Discord call), then said in the open and on the post."""
        row = self.prompted[uid]
        self.rolled[uid] = None                         # a second press while this one runs is refused
        try:
            with self.questions[uid].answering(interaction, "award") as conn:
                sheet_receipts.guard_link(conn, self._channel, campaign=self.ro.campaign_id, require_link=True)
                got = award(conn, actor, int(self.ro.campaign_id), int(row.investigator_id), uid, self.award,
                            luck=self.ro.luck)
                store.revise(conn, self.questions[uid].question_id, result=got.event_id or 0, given=asdict(got))
        except CharacterError as e:
            del self.rolled[uid]
            reason = localize(e.args[0] if e.args else e, lang)
            await replies.private(interaction, f"⚠️ {render('b16n_award_refused', lang, name=row.name, reason=reason)}")
            return
        self.rolled[uid] = got.event_id or 0
        by = None if str(actor) == uid else mention(actor)
        self.results[uid] = award_line(got, self.lang, by)
        text = award_line(got, lang, by)
        status = await announcer.post(interaction, text, check=self.guard_destination)
        if status is not delivery.Status.DELIVERED:
            return
        await self._redraw(interaction, prompt, interaction.followup.send)     # a part past the post is sent too


def award_line(got, lang: str, by: Optional[str] = None) -> str:
    """Show the roll and how much Sanity or Luck the hero gained after the cap."""
    rolled = "+".join(str(d) for d in got.dice) if len(got.dice) > 1 else ""
    shown = f"{got.total}" + (f" ({rolled})" if rolled else "")
    line = render("fx17c3_luck_line" if got.luck else "b16n_award_line", lang,
                  name=got.name, award=got.typed, rolled=shown, old=got.old, new=got.new,
                  max=got.maximum, gained=got.gained)
    if got.total > 0 and got.cut:
        line += " " + render("fx17c3_luck_cut" if got.luck else "b16n_award_cut", lang, gained=got.gained, max=got.maximum)
    if by:
        line += " " + render("b16n_award_by", lang, keeper=by)
    return line


class KeeperWhichView(QuestionView):
    """Which prompted player a Keeper's press rolls for (those not yet rolled); answered once."""

    def __init__(self, prompt_view: PromptView, waiting: List[str], prompt, lang: str, owner):
        super().__init__(timeout=PANEL_TIMEOUT)
        self.prompt_view, self.prompt, self.lang, self.owner = prompt_view, prompt, lang, owner
        rows = [prompt_view.prompted[u] for u in waiting][:SELECT_MAX]
        self.select = discord.ui.Select(placeholder=label("b15j_k_which_ph", lang, 150), options=[
            discord.SelectOption(label=r.name[:100], value=r.user_id) for r in rows])
        self.select.callback = self._picked  # type: ignore[assignment]
        self.add_item(self.select)
        self.select.custom_id = prompt_view.roll_button.custom_id
        self.used = False

    async def _picked(self, interaction: discord.Interaction) -> None:
        path = self.prompt_view.db_path
        about = audience.About(actor=self.owner, campaign=self.prompt_view.ro.campaign_id, private=True)
        if not await replies.admit(interaction, audience.ACTOR_IF_GM, about, path):
            return
        values = getattr(self.select, "values", None) or []
        if not values or values[0] not in {option.value for option in self.select.options}:
            return await replies.refuse(interaction, "gone", self.prompt_view.db_path)
        uid = str(values[0])
        self.prompt_view._sync_slots()
        self.prompt_view._sync_answers()
        if self.used:
            if uid in self.prompt_view.rolled:
                why = self.prompt_view._keeper_refusal(interaction.user.id, uid, self.lang)
                return await replies.private(interaction, why, allowed_mentions=discord.AllowedMentions.none())
            await replies.refuse(interaction, "used", self.prompt_view.db_path)
            return
        self.used = True
        self.stop()
        await self.prompt_view._keeper_roll(interaction, uid, self.prompt, replies.language(path, interaction))
