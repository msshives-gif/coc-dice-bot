"""Opposed rolls on Discord. /check opposed:True posts the first side with a "Roll against" button that anyone
but the roller can press for 30 minutes; the form takes the presser's subject (a skill or characteristic of their own
investigator, or a number for a non-player character) and bonus or penalty dice; the bot posts the comparison.
The decisions are in cocbot/rolls/opposed.py. The first roll is the durable invitation."""
from __future__ import annotations

import logging
from typing import Dict
from weakref import WeakValueDictionary
from functools import partial

from engine.discord.post_views import current_view, drop_buttons, hold
from engine.discord import announcer, delivery, replies
import discord

from apps.discord_bot.posts.questions import QuestionView, restoring
from apps.discord_bot.play.combat.damage_views import opposed_damage

from apps.discord_bot.play.rolls.roll_actions import sent_roll
from apps.discord_bot.play.rolls.check_post import roll_embed
from cocbot.campaigns.standing import refusal, roll_campaign
from cocbot.rolls.outcome import outcome
from cocbot.characters.check_target import CheckTargetError
from engine.errors import CharacterError, InvalidState
from cocbot.rolls.check_run import CheckArgs, PickNeeded, args_pick
from engine.storage.connection import get_conn
from cocbot.specializations import save_planned
from engine.text.i18n import label, localize, render, Msg
from apps.discord_bot.play.combat.appearance import ask_appearance
from cocbot.pulp.roll_talents import KeeperPicks
from cocbot.mechanics.check_dice import MAX_BONUS_PENALTY_DICE
from cocbot.rolls.opposed import (OPPOSED_WINDOW_SECONDS, Opposed, answer, answered, start, tie_luck,
                                  spend_tie_luck, choose_defence, swap_attacker)
from cocbot.rolls.service import Roll, RollService
from cocbot.ui.opposed_text import comparison
from cocbot.skill_names import specialization_title
from cocbot.campaigns.checks import plan_check
from cocbot.pulp.insane_failures import damage_due
from cocbot.pulp.runs import opposed_lines
from cocbot.campaigns.sanity_bouts import trigger_line
from engine.text.post_text import split_message
from cocbot.combat_attacks import defence_of
from engine.table import audience

log = logging.getLogger(__name__)


def opposed_check_plan(user_id, guild_id, channel_id, raw: str, lang: str, pending=None):
    """The plan /check makes for this person here (their own investigator, or a typed number)."""
    def make(conn):
        return specialization_title(conn, plan_check(conn, user_id, guild_id, channel_id, raw, pending=pending), lang, pending)
    return make


async def start_opposed(db_path: str, interaction: discord.Interaction, args: CheckArgs) -> None:
    """/check opposed:True: the first side, posted with "Roll against". No difficulty or hidden."""
    lang = replies.language(db_path, interaction)
    if args.difficulty != "regular" or args.hidden:     # a run talent may be declared (Dodge)
        await replies.private(interaction, f"⚠️ {render('b16t_po_options', lang)}")
        return
    channel_id = getattr(interaction, "channel_id", None)
    try:
        with get_conn(db_path) as conn:
            pending = []
            plan = opposed_check_plan(interaction.user.id, interaction.guild_id, channel_id, args.target_or_skill, lang, pending)(conn)
            from cocbot.rolls.opposed import refuse_shot
            refuse_shot(conn, plan)             # before the weapon question, nothing rolled
            if plan.target.kind == "numeric" and (args.weapon or args.pick):
                raise InvalidState(Msg("b15w_number_opposed"))     # a plain number roll
            pick = args_pick(conn, plan, args, lang)                # PickNeeded asks first
            roll = start(RollService(conn), plan, interaction.user.id, guild_id=interaction.guild_id,
                         channel_id=channel_id, bonus_penalty=args.bonus_penalty,
                         talents=getattr(args, "talents", True) is not False, pick=pick,   # talents:False
                         declare=args.declare, pending=pending)
    except KeeperPicks as k:
        await ask_appearance(db_path, interaction, args, lang, k)
        return
    except CheckTargetError as e:
        await replies.private(interaction, f"❌ {localize(e.args[0] if e.args else e, lang)}")
        return
    except CharacterError as e:
        from apps.discord_bot.play.combat.ammo_views import empty_reply
        # Offer Reload for an empty gun.
        if not await empty_reply(db_path, interaction, e, lang):
            await replies.reply_error(interaction, e, db_path)
        return

    async def publish():
        view = OpposedView(db_path, roll, interaction.user.display_name, lang)
        sent = await interaction.response.send_message(embed=view.embed(roll, started=True), view=view)
        await sent_roll(interaction, db_path, roll, view, sent)
        _watch_deletion(interaction, view)
        if args.declare:
            from apps.discord_bot.play.rolls.after_roll import after_augment
            await after_augment(db_path, interaction, roll, lang)

    await replies.committed(interaction, publish(), number=roll.id, path=db_path)


class OpposedView(QuestionView):
    """The first side's one button, "Roll against", for anyone but the roller."""

    def __init__(self, db_path: str, roll: Roll, display_name: str, lang: str, *, recovery=False):
        super().__init__(timeout=OPPOSED_WINDOW_SECONDS)
        self.db_path, self.roll_id, self.starter, self.lang = db_path, roll.id, roll.user_id, lang
        self.names: Dict[int, str] = {roll.id: display_name}
        self.allow_declare = roll.campaign_id is None or roll.rules.ruleset == "pulp"
        self.against_button = discord.ui.Button(label=label("po_button", lang, 80), emoji="⚔️",
                                                style=discord.ButtonStyle.primary)
        self.against_button.custom_id = f"against:{roll.id}:{self.against_button.custom_id}"
        self.against_button.callback = self._press  # type: ignore[assignment]
        self.add_item(self.against_button)
        self.luck_button = None
        self.recovery = recovery
        self.original = None
        if recovery:  # Do not register fresh talent questions just to resume one control.
            return
        with get_conn(db_path) as conn:             # the starter's Luck, before the answer too
            luck = roll.investigator_id is not None and RollService(conn)._status(roll).eligible
            from apps.discord_bot.play.combat.talent_run_controls import controls
            draw = controls(conn, roll, db_path, lang, self)
            if draw:
                draw(self)
        if luck:
            self.luck_button = discord.ui.Button(label=label("luck_button", lang, 80), emoji="🍀",
                                                 style=discord.ButtonStyle.secondary)
            self.luck_button.custom_id = f"opposed_luck:{roll.id}:{self.luck_button.custom_id}"
            self.luck_button.callback = self._luck  # type: ignore[assignment]
            self.add_item(self.luck_button)

    def drop_luck(self) -> None:
        if self.luck_button is not None:
            self.remove_item(self.luck_button)
            self.luck_button = None

    async def _luck(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.play.combat.combat_luck_views import open_luck, side_after
        message = getattr(interaction, "message", None)
        after = side_after(self, self.roll_id, message)
        after.starter_message = message
        await open_luck(interaction, self.db_path, self.roll_id, after)

    def embed(self, roll: Roll, started: bool = False) -> discord.Embed:
        lines = [render("po_started", self.lang)] if started else []
        if self.luck_button and not roll.opposed_by:
            lines.append(render("tr3_opp_luck" if started else "tr1_luck_damage", self.lang))
        if roll.subject_kind == "characteristic" and roll.campaign_id and not outcome(roll).passed:
            from apps.discord_bot.play.sanity.bout_roll import offer_bout
            with get_conn(self.db_path) as conn:
                if damage_due(conn, roll) or offer_bout(conn, roll):
                    lines.append(render("fx18p_opposed_cost", self.lang, id=roll.id))
        return roll_embed(self.db_path, roll, self.names[roll.id], self.lang, lines)

    def text(self, out: Opposed, lang: str) -> str:
        names = dict(self.names)
        names.setdefault(out.second.id, f"<@{out.second.user_id}>")
        # the answer's weapon lines, as an attack roll's own post shows them (the weapon, the round
        # taken, a malfunction or a chainsaw's fumble and what it does)
        from apps.discord_bot.play.combat.combat_result import result_lines
        with get_conn(self.db_path) as conn:
            extra = result_lines(conn, out.second, lang, runs=False)
            # A failed Dodge can end Insanely Hard to Hit.
            after = opposed_lines(conn, out, lang)
            from apps.discord_bot.play.rolls.psychic_costs import psychic_warnings
            after += psychic_warnings(conn, out.second, lang)
            from apps.discord_bot.play.rolls.improvement_views import missed_ticks
            from apps.discord_bot.play.wounds.hit_resistance import opposed_cost
            for side in (out.first, out.second):
                after.extend(opposed_cost(conn, side, lang))
                after.extend(f"{side.investigator_name or side.subject_label} · {why}"
                             for why in missed_ticks(conn, side, lang))
            text = comparison(out, names, lang, extra, after)
            reminder = trigger_line(conn, lang, out.first, out.second)
        return text + "\n" + reminder if reminder else text

    async def _press(self, interaction: discord.Interaction) -> None:
        lang = replies.language(self.db_path, interaction)
        with get_conn(self.db_path) as conn:
            done = answered(RollService(conn), self.roll_id)
            first = RollService(conn)._get(self.roll_id)
            closed = None if done is not None or first is None else refusal(conn, roll_campaign(first),
                                                                             first.investigator_id)
        if done is not None:
            await _already(interaction, "po_already", lang, self.text(done, lang))
            return
        if closed is not None:
            await replies.private(interaction, f"⚠️ {localize(closed, lang)}")
            return
        if not await replies.admit(interaction, audience.OTHERS, audience.About(actor=self.starter),
                                   self.db_path):
            return
        message = self.original if self.recovery else getattr(interaction, "message", None)
        await interaction.response.send_modal(OpposedModal(self, lang, message))


def _watch_deletion(interaction, view):
    """Only watch delete events, including deletes of messages outside discord.py's cache."""
    client = getattr(interaction, "client", None)
    message = getattr(view, "message", None)
    if message is None or not hasattr(client, "add_listener"):
        return
    posts = getattr(client, "_opposed_posts", None)
    if posts is None:
        posts = client._opposed_posts = WeakValueDictionary()

        async def deleted(event):
            for mid in event.message_ids if hasattr(event, "message_ids") else (event.message_id,):
                removed = posts.pop(mid, None)
                if removed is not None:
                    removed.stop()

        client.add_listener(deleted, "on_raw_message_delete")
        client.add_listener(deleted, "on_raw_bulk_message_delete")
    posts[message.id] = view


class OpposedModal(announcer.Modal):
    """The other side: the subject and the bonus or penalty dice. On submit one comparison message is posted and the
    first side's message loses its button."""

    def __init__(self, parent: OpposedView, lang: str, roll_message=None):
        super().__init__(title=label("po_modal_title", lang, 45, id=parent.roll_id))
        self.custom_id = f"against:{parent.roll_id}:{self.custom_id}"
        self.parent, self.lang, self.roll_message = parent, lang, roll_message
        self.subject = self.add_text(label("po_field_subject", lang, 45), required=True)
        self.dice = self.add_text(label("po_field_dice", lang, 45), default="0", max_length=3)
        # a Pulp talent declared on this side (Insanely hard to hit on a Dodge; typed by its name)
        self.declare = None
        if parent.allow_declare:
            self.declare = self.add_text(label("b16t_po_field", lang, 45),
                                         placeholder=label("b16t_po_field_ph", lang, 100))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        p, lang = self.parent, self.lang
        try:
            bp = int(str(self.dice.value or "0").strip() or "0")
        except ValueError:
            bp = None
        if bp is None or abs(bp) > MAX_BONUS_PENALTY_DICE:
            await replies.private(interaction, f"⚠️ {render('fx18w_dice', lang)}")
            return
        # fighting back with a weapon skill asks the weapon first (never Dodge)
        from apps.discord_bot.play.combat.weapon_pick_views import picking
        declare = self.declare.value.strip() if self.declare is not None else ""
        await picking(p.db_path, interaction, CheckArgs(str(self.subject.value), bp, declare=declare or None),
                      lang, self._answer, contest=p.roll_id)

    async def _answer(self, interaction: discord.Interaction, args: CheckArgs) -> None:
        """The answering side rolled (with the weapon picked, when its skill is a weapon skill) and the comparison
        posted; PickNeeded (raised before anything is rolled) goes back to picking."""
        p, lang, bp = self.parent, self.lang, args.bonus_penalty
        channel_id = getattr(interaction, "channel_id", None)
        try:
            with get_conn(p.db_path) as conn:
                pending = [] if args.pick is None else None
                plan = opposed_check_plan(interaction.user.id, interaction.guild_id, channel_id, args.target_or_skill, lang, pending)
                pick = args.pick
                if pick is None:
                    try:
                        from cocbot import combat_pick as CP
                        first_plan = plan(conn)
                        from cocbot.rolls.opposed import refuse_shot
                        refuse_shot(conn, first_plan)   # answer() below says it, no question
                        if CP.needs(conn, first_plan) and str(interaction.user.id) != p.starter \
                                and answered(RollService(conn), p.roll_id) is None:
                            raise PickNeeded(first_plan)
                    except (CharacterError, CheckTargetError):
                        pass                        # the answer below refuses it in its own words
                save_planned(conn, pending)
                out = answer(RollService(conn), p.roll_id, interaction.user.id, plan,
                             guild_id=interaction.guild_id, channel_id=channel_id, bonus_penalty=bp, pick=pick,
                             declare=args.declare)
        except KeeperPicks as k:
            await ask_appearance(p.db_path, interaction, args, lang, k, modal=self)
            return
        except CheckTargetError as e:
            await replies.private(interaction, f"❌ {localize(e.args[0] if e.args else e, lang)}")
            return
        except CharacterError as e:
            from apps.discord_bot.play.combat.ammo_views import empty_reply
            # Offer Reload for an empty gun.
            if not await empty_reply(p.db_path, interaction, e, lang):
                await replies.reply_error(interaction, e, p.db_path)
            return
        if out.already:
            await _already(interaction, "po_already", lang, p.text(out, lang))
            return
        await self.post_answer(interaction, args, out, interaction.response.send_message)

    async def post_answer(self, interaction, args, out, send):
        await replies.committed(interaction, self._show_answer(interaction, args, out, send),
                                number=out.second.id, path=self.parent.db_path)

    async def _show_answer(self, interaction, args, out, send):
        p = self.parent
        p.names[out.second.id] = interaction.user.display_name
        await post_outcome(p, interaction, out, send)
        if args.declare:
            from apps.discord_bot.play.rolls.after_roll import after_augment
            await after_augment(p.db_path, interaction, out.second, self.lang)
        p.stop()
        if self.roll_message is not None:
            async with delivery.edit_lock(p.db_path, out.first.channel_id, getattr(self.roll_message, "id", None)):
                with get_conn(p.db_path) as conn:
                    first = RollService(conn)._get(out.first.id)
                try:
                    await self.roll_message.edit(embed=p.embed(first), view=None)
                    delivery.shown(interaction)
                    hold(None, self.roll_message)
                except Exception:
                    log.exception("Could not close the invitation on roll %s", first.id)
                    await replies.delivery_problem(interaction, first.id, partial=True, path=p.db_path)


async def _already(interaction, key, lang, text):
    await replies.private(interaction, f"{render(key, lang)}\n{text}",
                          allowed_mentions=discord.AllowedMentions.none())


async def _comparison_parts(interaction, send, text, view, tick=None):

    # The first part carries the change. A resumed comparison may edit the original reply.
    destination = None

    async def first(part, **kw):
        nonlocal destination
        destination = await send(content=part, **kw)
        return destination

    async def more(part, **kw):
        return await interaction.followup.send(content=part, wait=True, **kw)

    changes = announcer.Receipt()
    text = changes.with_text(text)
    parts = split_message(text)
    if not parts:
        return
    if tick is not None:
        tick.receipt = changes.text if len(parts) == 1 else ""
    sent = await replies.send_parts(first, more, text, view, parts=parts, allowed_mentions=discord.AllowedMentions.none())
    changes.claim(message=destination)
    return sent


def _comparison_body(p, out, view, lead, tail):
    """Rebuild the result, keeping the notices specific to this posting."""
    lines = [lead, p.text(out, p.lang), *tail]
    if getattr(view, "side_luck_buttons", None):
        lines.append(render("tr1_luck_damage" if out.by == "ask" or out.combat else "tr1_luck", p.lang))
    return "\n".join(filter(None, lines))


async def post_outcome(p: OpposedView, interaction: discord.Interaction, out: Opposed, send, lead: str = "") -> None:
    """The comparison message with what follows it: the side that earns a tick, the winner's damage buttons,
    or the Keeper's Dodged / Fought back buttons for an attack against a typed value.
    Each side's Spend Luck and fumble or jam offer (combat_luck_views.side_buttons); lead: the line saying whose
    Luck changed what, above the comparison posted again."""
    from apps.discord_bot.play.combat.combat_luck_views import side_buttons
    from apps.discord_bot.play.rolls.improvement_views import opposed_tick_view, withdrawn_line
    tail = [withdrawn_line(p.db_path, key, p.lang) for key in out.ticks_back]
    for b in getattr(out, "hh_back", ()):
        tail.append(render("fx13y_hh_back_failed" if b.get("failed") else "fx13y_hh_back", p.lang, **b))
    if out.by == "ask":
        view = side_buttons(DefenceView(p, out), p, out)
        text = _comparison_body(p, out, view, lead, tail)
        sent = await _comparison_parts(interaction, send, text, view)
        await sent_roll(interaction, p.db_path, out.second, None, sent)
        _watch_deletion(interaction, view)
        _shown(p, out, view)
        return
    with get_conn(p.db_path) as conn:
        extra, damage = opposed_damage(conn, p.db_path, out, p.lang)
    if damage is not None:                      # a swap of the attacker takes these buttons away
        p.__dict__.setdefault("damage_views", {})[out.first.id] = damage
        first_id = out.first.id

        async def again(interaction: discord.Interaction) -> None:
            from apps.discord_bot.play.combat.combat_luck_views import resync
            await resync(p, interaction, first_id)
        damage.resync = again                   # a refused press posts a comparison never posted
    tick = opposed_tick_view(p.db_path, out, p.lang)     # the side that earns a tick
    below = damage is not None and tick is not None             # one view a message: the damage goes just below
    if extra and not below:
        tail.append(extra)
    view = side_buttons(tick if tick is not None else damage, p, out)
    text = _comparison_body(p, out, view, lead, tail)
    from apps.discord_bot.play.combat.talent_run_controls import controls
    with get_conn(p.db_path) as conn:
        for side in (out.first, out.second):
            draw = controls(conn, side, p.db_path, p.lang, p)
            if draw:
                view = view or ComparisonView()
                draw(view)
    if out.assumed == "started":                # a Keeper can say the other side attacked, once
        view = view if view is not None else ComparisonView()
        add_swap_button(view, p, out)
    if tick is not None:
        tick.comparison_parent = p
        tick.lead, tick.tail = lead, tail
    sent = await _comparison_parts(interaction, send, text, view, tick)
    await sent_roll(interaction, p.db_path, out.second, None, sent)
    if below:
        await _comparison_parts(interaction, partial(interaction.followup.send, wait=True), extra, damage)
    _watch_deletion(interaction, view)
    _shown(p, out, view)
    await _offer_tie_luck(p, interaction, out)


async def refresh_tick(view, interaction, roll, edit):
    """Rebuild the comparison under the message lock. The previous winners may have changed."""
    from engine.table import results
    from apps.discord_bot.play.combat.combat_luck_views import shown_sig
    p = getattr(view, "comparison_parent", None)
    message = getattr(interaction, "message", None)
    with get_conn(view.db_path) as conn:
        out = answered(RollService(conn), roll.opposed_of)
        target = results.post_id(conn, out.second.id, roll.channel_id) if out else None
    if (not p or not out or (target and str(getattr(message, "id", None)) != target)
            or p.shown.get(out.first.id) != shown_sig(out)):
        await replies.private(interaction, render("b3_ticked_line", view.lang, skill=roll.subject_label))
        return
    view.remove_item(view.buttons.pop(roll.id))
    body = _comparison_body(p, out, view, view.lead, view.tail)
    text = "\n".join(filter(None, (view.receipt, body)))
    changes = announcer.Receipt(message=message)
    parts = split_message(text)
    body = "\n".join(filter(None, (parts[-1], changes.text)))
    parts = split_message(body)
    await edit(content=parts[0], view=view if view.children else None)
    for part in parts[1:]:
        await interaction.followup.send(part, allowed_mentions=discord.AllowedMentions.none())
    changes.claim()
    if not view.children:
        view.stop()


async def retire(view, interaction, path, number, **fields):
    message = getattr(interaction, "message", None)
    if message is None:
        return
    async with delivery.edit_lock(path, interaction.channel_id, getattr(message, "id", None)):
        if not current_view(view, message):
            return
        try:
            await message.edit(view=None, **fields)
            delivery.shown(interaction)
            hold(None, message)
        except Exception:
            log.exception("Could not retire the controls for roll %s", number)
            await replies.delivery_problem(interaction, number, partial=delivery.seen(interaction), path=path)


def _shown(p: OpposedView, out: Opposed, view) -> None:
    """The comparison as last posted (combat_luck_views.resync posts it again when it differs)."""
    from apps.discord_bot.play.combat.combat_luck_views import shown_sig
    p.__dict__.setdefault("shown", {})[out.first.id] = shown_sig(out)


async def _offer_tie_luck(p: OpposedView, interaction: discord.Interaction, out: Opposed) -> None:
    """(Pulp Cthulhu p. 62): both sides of an attack hold an Extreme success: the side the tie goes against may
    spend Luck to lower the roll to 01 and win it; offered just below, to that side's roller."""
    with get_conn(p.db_path) as conn:
        offer = tie_luck(RollService(conn), out)
    if offer is None:
        return
    view = TieLuckView(p, out.first.id, offer, p.lang)
    text = render("sw_d_tie_offer", p.lang, name=offer.roll.investigator_name or "?", cost=offer.cost,
                  natural=f"{offer.roll.natural:02d}", luck=offer.luck)
    sent = await interaction.followup.send(content=text[:2000], view=view, wait=True,
                                           allowed_mentions=discord.AllowedMentions.none())
    hold(view, sent)


class TieLuckView(QuestionView):
    """One button, "Spend N Luck: 01 wins the tie", for the roller of the side it helps; once. The result is
    judged again and posted below (with the new winner's damage buttons); the old winner's buttons no longer roll."""

    def __init__(self, parent: OpposedView, first_id: int, offer, lang: str):
        super().__init__(timeout=OPPOSED_WINDOW_SECONDS)
        self.parent, self.first_id, self.user_id, self.message = parent, first_id, str(offer.roll.user_id), None
        # the side's hero, named to anyone else who presses on a public post (never for a hidden roll)
        self.hero_name = offer.roll.investigator_name if offer.roll.visibility == "public" else None
        self.luck_button = discord.ui.Button(label=label("sw_d_btn_tie", lang, 80, cost=offer.cost), emoji="🍀",
                                             style=discord.ButtonStyle.success)
        self.luck_button.callback = self._press  # type: ignore[assignment]
        self.add_item(self.luck_button)
        self.ask(parent.db_path, "tie", "opener", roll=first_id, campaign=offer.roll.campaign_id,
                 investigator=offer.roll.investigator_id, user=self.user_id, amounts={"luck": offer.luck},
                 data=dict(cost=offer.cost, side=offer.roll.id, version=offer.roll.state_version))

    async def _press(self, interaction: discord.Interaction) -> None:
        lang = replies.language(self.parent.db_path, interaction)
        if not await replies.admit(interaction, audience.ACTOR, audience.About(actor=self.user_id, name=self.hero_name),
                                   self.parent.db_path):
            return
        from apps.discord_bot.play.combat.combat_luck_views import repost, resync
        try:
            with self.answering(interaction, "tie") as conn:
                out = spend_tie_luck(RollService(conn), self.first_id, interaction.user.id,
                                     request_id=f"tie:{getattr(interaction, 'id', '')}")
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.parent.db_path)
            await resync(self.parent, interaction, self.first_id)
            return
        # the judged result first; this button goes only once it is up
        if not await repost(self.parent, interaction, out, interaction.response.send_message):
            await replies.private(interaction, f"⚠️ {render('fx15l_post_failed', lang)}")
            return
        self.stop()
        await retire(self, interaction, self.parent.db_path, self.first_id)

    async def on_timeout(self) -> None:
        await drop_buttons(self)


def judge_button(key, lang, campaign):
    if not campaign:
        return label(key, lang, 80)
    return label("tr1_keeper_button", lang, 80, action={l: render(key, l) for l in ("en", "zh")})


class DefenceView(QuestionView):
    """An attack with Fighting or Throw answered with a typed value: the bot cannot tell whether the
    non-player character dodged or fought back, so a Keeper of the campaign (outside a campaign, either side's
    roller) says, once; the judged outcome is then posted below."""

    def __init__(self, parent: OpposedView, out: Opposed):
        super().__init__(timeout=OPPOSED_WINDOW_SECONDS)
        self.parent, self.first_id, self.message = parent, out.first.id, None
        self.campaign_id = out.first.campaign_id
        self.users = {str(out.first.user_id), str(out.second.user_id)}
        for key, emoji, defence in (("sw_c_btn_dodged", "🌀", "dodge"), ("sw_c_btn_fought", "⚔️", "fight_back")):
            b = discord.ui.Button(label=judge_button(key, parent.lang, self.campaign_id), emoji=emoji,
                                  style=discord.ButtonStyle.primary)
            b.callback = self._press(defence)  # type: ignore[assignment]
            self.add_item(b)
        self.ask(parent.db_path, "defence", "keeper" if self.campaign_id else "rollers",
                 campaign=self.campaign_id, roll=self.first_id, data=dict(users=sorted(self.users)))
        if out.assumed == "started" and not restoring("defence"):
            add_swap_button(self, parent, out)

    def _press(self, defence: str):
        async def cb(interaction: discord.Interaction) -> None:
            lang = replies.language(self.parent.db_path, interaction)
            try:
                with self.answering(interaction, defence) as tx:     # its stored audience: keeper, or rollers
                    before = defence_of(tx, self.first_id)
                    out = choose_defence(RollService(tx), self.first_id, defence, interaction.user.id)
            except CharacterError as e:
                await replies.reply_error(interaction, e, self.parent.db_path)
                return
            if before is not None:
                await _already(interaction, "sw_c_ask_done", lang, self.parent.text(out, lang))
                return
            self.stop()
            await retire(self, interaction, self.parent.db_path, self.first_id)
            await replies.committed(interaction, post_outcome(self.parent, interaction, out,
                                                               interaction.response.send_message),
                                    number=out.second.id, path=self.parent.db_path)
        return cb

    async def on_timeout(self) -> None:
        await drop_buttons(self)


class ComparisonView(QuestionView):
    """A view for the swap button alone (a comparison message with no tick and no damage buttons)."""

    def __init__(self):
        super().__init__(timeout=OPPOSED_WINDOW_SECONDS)
        self.message = None

    async def on_timeout(self) -> None:
        await drop_buttons(self)


def judges(out: Opposed) -> tuple[str, audience.About]:
    """Who judges a comparison: a Keeper or assistant of the roll's campaign; outside one, either side's roller (the
    stored audiences keeper and rollers of defence and swap)."""
    sides = (str(out.first.user_id), str(out.second.user_id))
    if out.first.campaign_id is None:
        return audience.SIDES, audience.About(people=sides)
    return audience.GM, audience.About(campaign=out.first.campaign_id)


def add_swap_button(view: discord.ui.View, p: OpposedView, out: Opposed) -> None:
    """"The other side attacked" on an attack whose attacker was taken as the side that started."""
    b = discord.ui.Button(label=judge_button("fx12b_btn_swap", p.lang, out.first.campaign_id),
                          emoji="🔁", style=discord.ButtonStyle.secondary)
    first_id = out.first.id
    from apps.discord_bot.posts.questions import Decision
    question = Decision(b).ask(p.db_path, "swap", "keeper" if out.first.campaign_id else "rollers",
                               campaign=out.first.campaign_id, roll=first_id,
                               data=dict(users=[str(out.first.user_id), str(out.second.user_id)]))

    async def cb(interaction: discord.Interaction) -> None:
        lang = replies.language(p.db_path, interaction)
        if not await replies.admit(interaction, *judges(out), p.db_path):     # before the stored check, as before
            return
        try:
            with question.answering(interaction, "swap") as conn:
                new, stored = swap_attacker(RollService(conn), first_id, interaction.user.id)
        except CharacterError as e:
            await replies.reply_error(interaction, e, p.db_path)
            return
        if not stored:
            await _already(interaction, "fx12b_swap_done", lang, p.text(new, lang))
            return
        view.stop()
        old = getattr(p, "damage_views", {}).pop(first_id, None)
        if old is not None and old is not view:   # the old winner's damage buttons posted below the comparison
            old.stop()
            await drop_buttons(old)
        await retire(view, interaction, p.db_path, first_id, content=render("fx12b_swap_old", p.lang),
                     allowed_mentions=discord.AllowedMentions.none())
        await replies.committed(interaction, post_outcome(p, interaction, new, interaction.response.send_message),
                                number=new.second.id, path=p.db_path)
    b.callback = cb  # type: ignore[assignment]
    view.add_item(b)
    view.swap_button = b  # type: ignore[attr-defined]


__all__ = ["add_swap_button", "DefenceView", "OpposedModal", "OpposedView", "post_outcome", "start_opposed",
           "TieLuckView", "ComparisonView", "judge_button", "opposed_check_plan"]
