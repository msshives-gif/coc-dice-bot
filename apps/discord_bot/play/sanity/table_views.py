"""Buttons and forms for applying a /pulp table result, including after a restart."""
from __future__ import annotations

import logging
from dataclasses import asdict
from typing import List, Optional, Sequence, Tuple

import discord

from apps.discord_bot.play.sanity.table_changes import PendingBout, apply_changes
from apps.discord_bot.play.sanity.table_targets import (
    Target, is_keeper, channel_linked, is_playing_in_campaign, amnesia_applies, no_pulp_talents, require_insane_offer,
)
from apps.discord_bot.posts import announcer, replies
from apps.discord_bot.posts.panels import PANEL_TIMEOUT
from apps.discord_bot.posts.questions import Decision, QuestionView, QuestionModal

from cocbot.campaigns.hits import plan, zero_stamp as stamp
from cocbot.campaigns.questions import finish, get
from cocbot.campaigns.sanity_bouts import PICK_TABLES, pick_name
from cocbot.campaigns.records import resource_value
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import InvestigatorService
from engine.errors import CharacterError, InvalidState
from cocbot.db import repo_investigators, repo_investigators as repo
from engine.storage.connection import get_conn
from engine.text.i18n import Msg, label, localized_names, render
from cocbot.pulp import data
from cocbot.pulp import rules as R
from cocbot.pulp import table_effects as TE
from cocbot.pulp.amnesia import BOUT_TABLES as _BOUTS, is_amnesia
from cocbot.pulp.service import PulpService
from cocbot.rolls.outcome import outcome
from cocbot.ui.table_text import table_text, dice_unit

log = logging.getLogger(__name__)

TALENT_SOURCE = {"pulp": "award", "insane": "insanity"}      # as /pulp talent_add (docs/PULP.md 2.19, 3.3)


def reopened_battered(conn, db_path, event_id, lang):
    row = conn.execute("SELECT e.investigator_id, e.campaign_id, b.condition_id, b.fallback_hp "
                       "FROM battered_applications b JOIN campaign_events e ON e.event_id=b.hp_event_id "
                       "WHERE e.event_id=? AND e.reverted_by_event_id IS NOT NULL "
                       "AND NOT EXISTS (SELECT 1 FROM battered_applications WHERE previous_event=e.event_id)",
                       (event_id,)).fetchone()
    if not row:
        return None
    target = Target(repo_investigators.get(conn, row[0]), row[1])
    table = "bout_summary" if target.inv.is_pulp else "bout_summary_7e"
    entry = next(e for e in data.tables()[table].entries if e.low == 3)
    view = TableResultView(db_path, lang, target, entry)
    view.previous_event, view.insanity_at_roll, view.halve_from = event_id, row[2], row[3]
    return view


class PickModal(QuestionModal):
    """The Keeper names the phobia or mania (one line); the condition is added on submit."""

    def __init__(self, parent: "TableResultView", button: discord.ui.Button, pick: str, room: int):
        super().__init__(title=label(f"nt_pick_{pick}", parent.lang, 45))
        self.parent, self.button = parent, button
        self.line = self.add_text(label(f"nt_pick_{pick}", parent.lang, 45), required=True, max_length=room)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.parent.add_condition(interaction, self.button, str(self.line.value))


class TableResultView(QuestionView):
    """Offer actions on a rolled table result, including applying it or marking a condition."""

    def __init__(self, db_path: str, lang: str, target: Target, entry: "data.TableEntry",
                 rolled: Sequence[TE.RolledDice] = (), talents: Sequence[Tuple[str, str]] = (), *, mark_question=None):
        super().__init__(timeout=PANEL_TIMEOUT)
        self.db_path, self.lang, self.target, self.entry, self.rolled = db_path, lang, target, entry, tuple(rolled)
        self.used: set = set()
        self.apply_button = self.condition_button = None
        self.talent_buttons: List[discord.ui.Button] = []
        self.message = None
        self.changes = TE.changes(entry, rolled)
        # The bout's HP are the fallback if History cannot reconstruct the onset.
        self.halve_from: Optional[int] = None
        self.insanity_at_roll: Optional[int] = None
        self.previous_event = None
        if any(c.halve and c.field == "hp" for c in self.changes):
            self.halve_from = resource_value(target.inv, "hp")
            if target.campaign_id is not None:
                with get_conn(db_path) as conn:
                    self.insanity_at_roll = TE.bout_condition(conn, target.campaign_id, target.inv.id,
                                                              target.insanity_event, target.repeat_loss)
        # a participant's numbers change only in the campaign's channels: elsewhere nothing is offered for it
        elsewhere = target.campaign_id is None and is_playing_in_campaign(db_path, target.inv.id)
        if self.changes and not elsewhere:
            code = "tr2_keeper_apply" if target.campaign_id else "nt_btn_apply"
            self.apply_button = self._button(label(code, lang, 80, name=target.name, fit_field="name"), "📝",
                                             self._apply, discord.ButtonStyle.danger)
        # The bot sets amnesia itself when it suspends talents.
        amnesia = any(is_amnesia(k, entry) for k in _BOUTS) and amnesia_applies(db_path, target)
        if entry.condition is not None and target.campaign_id is not None and not amnesia:
            self.condition_button = self._button(label("nt_btn_condition", lang, 80), "📌", self._condition,
                                                 discord.ButtonStyle.secondary)
        self.robbed_button = None               # (P p. 76, K p. 160): Robbed's Luck roll, for the player
        if entry.luck_roll and not elsewhere:
            self.robbed_button = self._button(label("b16s_btn_robbed", lang, 80), "🍀", self._robbed,
                                              discord.ButtonStyle.primary)
        self.pick_button = None                 # roll the new phobia or mania on its list
        if self.condition_button is not None and entry.condition.pick:
            self.pick_button = self._button(label(f"sw_s_btn_roll_{entry.condition.pick}", lang, 80), "🎲",
                                            self._roll_pick, discord.ButtonStyle.secondary)
        if target.inv.is_pulp and not elsewhere:
            for key, kind in talents:
                if key in target.inv.talents:
                    continue
                name = (data.talent(key).name if kind == "pulp" and data.talent(key)
                        else R.insane_talents()[key].name if key in R.insane_talents() else key)
                b = self._button(label("nt_btn_talent", lang, 80, talent=name, name=target.name), "✨",
                                 self._talent(key, kind), discord.ButtonStyle.success)
                self.talent_buttons.append(b)

        self.bout_data = dict(table=entry.name, low=entry.low, rolled=[asdict(r) for r in rolled],
                              insanity=target.insanity_event, repeat=target.repeat_loss,
                              hp=self.halve_from, mark=self.insanity_at_roll, values=self._hit_values())
        for item, kind in ((self.apply_button, "table"), (self.condition_button, "table.mark")):
            if item:
                Decision(item).ask(db_path, kind, "keeper" if target.campaign_id else "opener",
                                   campaign=target.campaign_id, investigator=target.inv.id,
                                   user=target.inv.owner_user_id, data=self.bout_data,
                                   amounts=self._hit_values() if kind == "table" else None,
                                   existing=mark_question if kind == "table.mark" else None)
        # Rolling a table effect and adding the condition are independent decisions.
        if self.robbed_button:
            Decision(self.robbed_button).ask(db_path, "table", "opener", campaign=target.campaign_id,
                    investigator=target.inv.id, user=target.inv.owner_user_id, data=dict(self.bout_data, action="robbed"))
        if self.pick_button and hasattr(self.condition_button, "question"):
            condition = self.condition_button.question.question_id
            Decision(self.pick_button).ask(db_path, "table", "keeper", campaign=target.campaign_id,
                    investigator=target.inv.id, data=dict(self.bout_data, action="pick", condition=condition))

    @property
    def offers(self) -> bool:
        return bool(self.children)

    async def on_timeout(self) -> None:
        from apps.discord_bot.posts.post_views import drop_buttons
        await drop_buttons(self)

    def _button(self, text: str, emoji: str, cb, style) -> discord.ui.Button:
        b = discord.ui.Button(label=text, emoji=emoji, style=style)

        async def run(interaction: discord.Interaction) -> None:
            if id(b) in self.used:
                await replies.private(interaction, f"⚠️ {render('nb_used', self.lang)}")
                return
            if self.message is None:
                self.message = getattr(interaction, "message", None)
            await cb(interaction, b)
        b.callback = run  # type: ignore[assignment]
        self.add_item(b)
        return b

    async def _done(self, interaction: discord.Interaction, b: discord.ui.Button) -> None:
        """The button is spent: shown disabled on the result."""
        self.used.add(id(b))
        b.disabled = True
        message = getattr(interaction, "message", None)
        if message is not None:
            try:
                await message.edit(view=self)
            except discord.HTTPException:
                log.warning("Could not disable a table next-step button")

    # --- who may press --------------------------------------------------------------------------------------------
    async def _keeper_only(self, interaction: discord.Interaction) -> bool:
        if not (self.target.campaign_id is not None and is_keeper(self.db_path, self.target.campaign_id,
                                                                   interaction.user.id)):
            await replies.private(interaction, f"⚠️ {render('nt_keeper_only', self.lang)}")
            return False
        if not channel_linked(self.db_path, self.target.campaign_id, getattr(interaction, "channel_id", None)):
            await replies.private(interaction, f"⚠️ {render('nt_unlinked', self.lang)}")
            return False
        return True

    async def _owner_only(self, interaction: discord.Interaction) -> bool:
        if str(interaction.user.id) != str(self.target.inv.owner_user_id):
            await replies.private(interaction, f"⚠️ {render('nt_owner_only', self.lang, name=self.target.name)}")
            return False
        if self.target.campaign_id is None and is_playing_in_campaign(self.db_path, self.target.inv.id):
            await replies.private(interaction, f"⚠️ {render('nt_in_campaign', self.lang, name=self.target.name)}")
            return False
        return True

    async def _answer_bout(self, interaction, question, over):
        await self._apply(interaction, self.apply_button, question, over)

    def _hit_values(self):
        return {c.field: resource_value(self.target.inv, c.field) for c in self.changes
                if c.field in ("hp", "mp", "san", "luck")}

    def hit_offer(self, interaction, button, damage):
        """Ask before writing the table result. Keep the original Keeper as actor."""
        from apps.discord_bot.play.wounds.hit_resistance import HitChoice
        from apps.discord_bot.play.wounds.zero_hit import ZeroChoice
        from apps.discord_bot.posts.post_views import join_views
        cid, iid, actor = self.target.campaign_id, self.target.inv.id, interaction.user.id
        views = []

        def write(tx, live=None, reduce=None):
            if id(button) in self.used:
                raise InvalidState(Msg("nb_used"))
            finish(tx, button.question.question_id, "answered", tx.presser, "apply")
            return apply_changes(self.db_path, actor, self.target, self.changes, self.entry.name, self.lang,
                                 views, channel=interaction.channel_id, tx=tx, reduce=reduce)

        async def post(it, finish, note):
            self.used.add(id(button))
            if finish is None:
                await self._done(interaction, button)
                return
            text = "\n".join(filter(None, (note, finish())))
            await announcer.post(it, text, join_views(*views))
            await self._done(interaction, button)

        with get_conn(self.db_path) as conn:
            inv = (CampaignService(conn).entry(actor, cid, iid).investigator if cid else repo.get(conn, iid))
            if not inv or inv.owner_user_id != self.target.inv.owner_user_id:
                raise InvalidState(Msg("pulp_changed"))
            seen = self.bout_data["values"]
            receipt = plan(conn, cid, inv, "table", damage)
            if receipt.question == "resist":
                view = HitChoice(self.db_path, self.lang, inv, cid, interaction.id, write, post)
                text = view.prompt(damage)
            elif receipt.question == "zero":
                view = ZeroChoice(self.db_path, self.lang, inv, cid, interaction.id, [(None, damage)],
                                  stamp(conn, cid, iid), write, post, source="table")
                text = view.prompt()
            else:
                return False
        view.ask(self.db_path, "table.hit", "either" if receipt.question == "resist" else "keeper" if cid else "opener",
                 user=inv.owner_user_id, campaign=cid, investigator=iid, channel=interaction.channel_id,
                 premises={"hp": 0} if receipt.question == "zero" else None, amounts=seen,
                 data=dict(damage=damage, actor=actor, request=interaction.id,
                 parent=button.question.question_id, stamp=getattr(view, "seen", None)), prompt=text)
        return view, text

    async def _apply(self, interaction: discord.Interaction, b: discord.ui.Button, question=None, over=None) -> None:
        from apps.discord_bot.play.sanity.bout_gate import BoutQuestionView
        if not await (self._keeper_only(interaction) if self.target.campaign_id is not None
                      else self._owner_only(interaction)):
            return
        cid = self.target.campaign_id
        views: list = []
        try:
            if id(b) in self.used:
                raise InvalidState(Msg("nb_used"))
            damage = next((-c.delta for c in self.changes if c.field == "hp" and not c.halve and c.delta < 0), 0)
            offer = self.hit_offer(interaction, b, damage) if damage else None
            if offer:
                view, prompt = offer
                await interaction.response.send_message(prompt, view=view, ephemeral=cid is None)
                return
            decision = question or b.question
            with decision.answering(interaction, "apply" if not question else "over" if over else "still") as tx:
                text = apply_changes(self.db_path, interaction.user.id, self.target, self.changes, self.entry.name,
                                     self.lang, views, halve_from=self.halve_from, insanity=self.insanity_at_roll,
                                     previous_event=self.previous_event, channel=interaction.channel_id,
                                     bout=question.bout_event if question else None, over=over, tx=tx)
            if callable(text):
                text = text()
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.db_path)
            return
        if isinstance(text, PendingBout):
            view = BoutQuestionView(self, cid, text.event, self.target.name, answer=self._answer_bout)
            view.source_press = interaction
            await view.present(interaction,
                render("fx18f4_table", self.lang, name=self.target.name, bout=text.label, loss=text.loss),
                ephemeral=True)
            return
        self.used.add(id(b))  # all questions on this result share its one Apply
        from apps.discord_bot.posts.post_views import join_views
        first = interaction.response.send_message
        if question:
            await question._close(interaction, "fx14l_bout_over_closed" if over else "fx14l_bout_still_closed_rest")
            said = render("fx13z_bout_over_said" if over else "fx18f4_still", self.lang, name=self.target.name)
            text = said + "\n" + text
            first = interaction.followup.send
        await announcer.post(interaction, text, join_views(*views))
        await self._done(getattr(question, "source_press", None) if question else interaction, b)

    # --- Robbed's Luck roll ------------------------------------------------------------------------
    async def _robbed(self, interaction: discord.Interaction, b: discord.ui.Button) -> None:
        """The hero's player makes the Luck roll Robbed names (an ordinary Luck check, as Amnesia's crisis roll): a
        success, the Treasured Possession was not taken; a failure, it was (the bot's reading of the roll's sense)."""
        from apps.discord_bot.play.rolls.followup_checks import post_check_roll
        if str(interaction.user.id) != str(self.target.inv.owner_user_id):
            await replies.private(interaction, f"⚠️ {render('b16s_robbed_who', self.lang, name=self.target.name)}")
            return
        channel = getattr(interaction, "channel_id", None)
        with get_conn(self.db_path) as conn:
            if self.target.campaign_id is not None:
                ctx = CampaignService(conn).context(interaction.user.id, channel)
                now = ctx.investigator.id if ctx is not None and ctx.campaign.id == self.target.campaign_id else None
            else:
                act = InvestigatorService(conn).active(interaction.user.id, interaction.guild_id)
                now = act.id if act is not None else None
        if now != self.target.inv.id:
            await replies.private(interaction, f"⚠️ {render('nb_switched', self.lang, name=self.target.name)}")
            return
        self.used.add(id(b))                     # taken now: a second press while this one rolls is refused
        roll = await post_check_roll(interaction, self.db_path, "LUCK", self.lang, dying_roll=False, question=b.question)
        if roll is None:
            self.used.discard(id(b))
            return
        text = render("b16s_robbed_kept" if outcome(roll).passed else "b16s_robbed_taken", self.lang, name=self.target.name,
                      roll=roll.id)
        try:
            await interaction.followup.send(text[:2000], allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            log.warning("Could not post the Robbed Luck roll's reading")
        await self._done(interaction, b)

    def _length(self) -> Optional[str]:
        d = TE.duration(self.entry, self.rolled)
        lang = "en" if self.lang == "both" else self.lang
        return dice_unit(d.unit, d.total, lang) if d is not None else None

    async def _condition(self, interaction: discord.Interaction, b: discord.ui.Button) -> None:
        if not await self._keeper_only(interaction):
            return
        cond = self.entry.condition
        if cond.pick:
            # a phobia or mania outlasts the bout: named without the bout's length
            await interaction.response.send_modal(PickModal(self, b, cond.pick, TE.pick_room(cond.label, None)))
            return
        await self.add_condition(interaction, b, None)

    async def _roll_pick(self, interaction: discord.Interaction, b: discord.ui.Button) -> None:
        """1D100 on the phobia or mania list (Keeper Rulebook pp. 160-161), posted with its own "Add as
        condition", which adds this result's condition named with it (the free-text way stays on this post)."""
        if not await self._keeper_only(interaction):
            return
        from apps.discord_bot.play.luck.pulp_views import rng
        pick = self.entry.condition.pick
        try:
            with b.question.answering(interaction, "roll") as conn:
                tr = R.roll_table(PICK_TABLES[pick], rng())
                mark = get(conn, self.condition_button.question.question_id)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.db_path)
            return
        self.used.add(id(b))
        name = pick_name(pick, tr.entry, "en" if self.lang == "both" else self.lang)
        text = table_text(tr, self.lang, about=self.target.name)
        view = None
        if mark and mark["status"] == "open":
            text += "\n" + render("fx13s_pick_rolled", self.lang, name=self.target.name)
            view = announcer.View(timeout=PANEL_TIMEOUT)
            add = discord.ui.Button(label=label("nt_btn_condition", self.lang, 80), emoji="📌",
                                    style=discord.ButtonStyle.secondary, custom_id=f"question:{mark['question_id']}:picked")

            async def press(it: discord.Interaction) -> None:
                if not await self._keeper_only(it):
                    return
                await self.add_condition(it, self.condition_button, name)
                add.disabled = True
                try:
                    await it.message.edit(view=view) if getattr(it, "message", None) is not None else None
                except discord.HTTPException:
                    log.warning("Could not disable a rolled phobia's button")
            add.callback = press  # type: ignore[assignment]
            view.add_item(add)
        await announcer.post(interaction, text, view)
        await self._done(interaction, b)

    async def add_condition(self, interaction: discord.Interaction, b: discord.ui.Button, picked: Optional[str]) -> None:
        if id(b) in self.used:
            await replies.private(interaction, f"⚠️ {render('nb_used', self.lang)}")
            return
        base = self.entry.condition.label
        if any(is_amnesia(k, self.entry) for k in _BOUTS) and no_pulp_talents(self.db_path, self.target):
            base = self.entry.name              # no pulp talents to lose, none named
        # a phobia or mania (an entry with a pick) outlasts the bout, so its condition carries no bout length
        text = TE.condition_label(base, picked, None if self.entry.condition.pick else self._length())
        self.used.add(id(b))
        try:
            with b.question.answering(interaction, "condition") as conn:
                condition = CampaignService(conn).add_condition(interaction.user.id, self.target.campaign_id,
                                                                self.target.inv.id, text)
        except CharacterError as e:
            self.used.discard(id(b))
            await replies.reply_error(interaction, e, self.db_path)
            return
        added = ""
        if self.entry.condition.pick in ("phobia", "mania"):     # its effect while insane
            added += "\n" + render(f"cs_s_{self.entry.condition.pick}_note", self.lang, name=self.target.name)
        await announcer.post(interaction, added)
        await self._done(interaction, b)

    def _talent(self, key: str, kind: str):
        async def cb(interaction: discord.Interaction, b: discord.ui.Button) -> None:
            if not await self._owner_only(interaction):
                return
            self.used.add(id(b))
            try:
                from engine.storage.one_tx import one_tx
                decision = getattr(b, "question", None)
                with get_conn(self.db_path) as raw, (decision.answering(interaction, key) if decision
                                                     else one_tx(raw)) as conn:
                    if kind == "insane" and self.target.campaign_id is not None:
                        require_insane_offer(conn, self.target.campaign_id, self.target.inv.id,
                                             interaction.channel_id, self.target.insanity_event)
                    change = PulpService(conn).add_talent(interaction.user.id, self.target.inv.id, key, kind,
                                                          TALENT_SOURCE[kind],
                                                          channel_id=getattr(interaction, "channel_id", None))
                    names = localized_names(conn)
            except CharacterError as e:
                self.used.discard(id(b))
                await replies.reply_error(interaction, e, self.db_path)
                return
            await announcer.post(interaction)
            await self._done(interaction, b)
            if hasattr(self, "sanity_post_id"):
                from apps.discord_bot.play.sanity.sanity_day_views import original_post
                message = original_post(self, interaction)
                if message:
                    try:
                        await message.edit(view=self)
                    except discord.HTTPException:
                        log.warning("Could not disable the original Add button")
            from apps.discord_bot.creation.pulp_talent_choice import ask_choice
            await ask_choice(interaction, self.db_path, self.lang, self.target.inv.id, change.talent_key,
                             public=self.target.campaign_id is not None)
        return cb


def restore_table(conn, db_path, lang, q):
    saved = q["snapshot"]["data"]
    entry = next((e for table in data.tables().values() for e in table.entries
                  if e.name == saved["table"] and e.low == saved["low"]), None)
    inv = repo.get(conn, q["investigator_id"])
    if not entry or not inv:
        return None
    target = Target(inv, q["campaign_id"], saved["insanity"], saved["repeat"])
    mark = get(conn, saved["condition"]) if saved.get("action") == "pick" else None
    view = TableResultView(db_path, lang, target, entry, [TE.RolledDice(**r) for r in saved["rolled"]],
                           mark_question=mark)
    view.halve_from, view.insanity_at_roll, view.bout_data = saved["hp"], saved["mark"], saved
    if q["kind"] == "bout":
        from apps.discord_bot.play.sanity.bout_gate import BoutQuestionView
        return BoutQuestionView(view, q["campaign_id"], q["bout_id"], inv.name, answer=view._answer_bout)
    offer = view.apply_button if q["kind"] == "table" else view.condition_button
    if saved.get("action") == "robbed":
        offer = view.robbed_button
    elif saved.get("action") == "pick":
        offer = view.pick_button if mark else None
    for item in list(view.children):
        if item is not offer:
            view.remove_item(item)
    return view


def table_view(db_path: str, lang: str, target: Optional[Target], entry: Optional["data.TableEntry"],
               rolled: Sequence[TE.RolledDice] = (), talents: Sequence[Tuple[str, str]] = ()) -> Optional[TableResultView]:
    if target is None or entry is None:
        return None
    view = TableResultView(db_path, lang, target, entry, rolled, talents)
    return view if view.offers else None


__all__ = ["PickModal", "TableResultView", "table_view", "reopened_battered", "restore_table"]
