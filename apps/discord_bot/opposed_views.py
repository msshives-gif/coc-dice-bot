"""Opposed rolls on Discord. /check opposed:True posts the first side with a "Roll against" button that anyone
but the roller can press for 30 minutes; the form takes the presser's subject (a skill or characteristic of their own
investigator, or a number for a non-player character) and bonus or penalty dice; the bot posts the comparison.
The decisions are in cocbot/rolls/opposed.py. The first roll is the durable invitation."""
from __future__ import annotations

import logging
import re
from datetime import timedelta
from typing import Dict
from weakref import WeakValueDictionary

from apps.discord_bot import announcer
import discord

from apps.discord_bot.questions import Question, QuestionView, QuestionModal, restoring
from apps.discord_bot.combat_views import damage_gate, opposed_damage

from apps.discord_bot.roll_views import CheckArgs, _err, _lang, _public_rolls, _reply, roll_embed
from cocbot import combat
from cocbot.campaigns.standing import may_roll_damage
from cocbot.rolls.outcome import outcome
from cocbot.characters.check_target import CheckTargetError
from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import label, localize, render
from apps.discord_bot.appearance import KeeperPicks, ask_appearance
from cocbot.mechanics.dice import MAX_BONUS_PENALTY_DICE
from cocbot.rolls.opposed import OPPOSED_WINDOW_SECONDS, Opposed, answer, answered, can_answer, start
from cocbot.rolls.service import Roll, RollService
from cocbot.ui.opposed_text import comparison

log = logging.getLogger(__name__)


def _plan(user_id, guild_id, channel_id, raw: str, lang: str):
    """The plan /check makes for this person here (their own investigator, or a typed number)."""
    from apps.discord_bot.main import specialization_title
    from cocbot.campaigns.checks import plan_check

    def make(conn):
        return specialization_title(conn, plan_check(conn, user_id, guild_id, channel_id, raw), lang)
    return make


async def start_opposed(db_path: str, interaction: discord.Interaction, args: CheckArgs) -> None:
    """/check opposed:True: the first side, posted with "Roll against". No difficulty or hidden."""
    lang = _lang(db_path, interaction.user.id, getattr(interaction, "locale", None))
    if args.difficulty != "regular" or args.hidden:     # a run talent may be declared (Dodge)
        await _reply(interaction, f"⚠️ {render('b16t_po_options', lang)}")
        return
    channel_id = getattr(interaction, "channel_id", None)
    try:
        with get_conn(db_path) as conn:
            plan = _plan(interaction.user.id, interaction.guild_id, channel_id, args.target_or_skill, lang)(conn)
            from cocbot.rolls.opposed import refuse_shot
            refuse_shot(conn, plan)             # before the weapon question, nothing rolled
            if plan.target.kind == "numeric" and (args.weapon or args.pick):
                from cocbot.characters.service import InvalidState
                from cocbot.i18n import Msg
                raise InvalidState(Msg("b15w_number_opposed"))     # a plain number roll
            from apps.discord_bot.roll_views import args_pick
            pick = args_pick(conn, plan, args, lang)                # PickNeeded asks first
            roll = start(RollService(conn), plan, interaction.user.id, guild_id=interaction.guild_id,
                         channel_id=channel_id, bonus_penalty=args.bonus_penalty,
                         talents=getattr(args, "talents", True) is not False, pick=pick,   # talents:False
                         declare=args.declare)
    except KeeperPicks as k:
        await ask_appearance(db_path, interaction, args, lang, k)
        return
    except CheckTargetError as e:
        await _reply(interaction, f"❌ {localize(e.args[0] if e.args else e, lang)}")
        return
    except CharacterError as e:
        from apps.discord_bot.ammo_views import empty_reply      # an empty gun offers Reload
        if not await empty_reply(db_path, interaction, e, lang):
            await _reply(interaction, _err(e, lang))
        return
    view = OpposedView(db_path, roll, interaction.user.display_name, lang)
    from apps.discord_bot.pulp_next import after_augment, hold
    hold(view, await interaction.response.send_message(embed=view.embed(roll, started=True), view=view))
    _watch_deletion(interaction, view)
    if args.declare:
        await after_augment(db_path, interaction, roll, lang)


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
        if not roll.opposed_by and roll.opposed_of == roll.id:
            _public_rolls["opposed", db_path, roll.id] = self
        with get_conn(db_path) as conn:             # the starter's Luck, before the answer too
            luck = roll.investigator_id is not None and RollService(conn)._status(roll).eligible
            from apps.discord_bot.pulp_run_views import controls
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
        from apps.discord_bot.combat_luck_views import open_luck, side_after
        message = getattr(interaction, "message", None)
        after = side_after(self, self.roll_id, message)
        after.starter_message = message
        await open_luck(interaction, self.db_path, self.roll_id, after)

    def embed(self, roll: Roll, started: bool = False) -> discord.Embed:
        lines = [render("po_started", self.lang)] if started else []
        if self.luck_button and not roll.opposed_by:
            lines.append(render("tr3_opp_luck" if started else "tr1_luck_damage", self.lang))
        if roll.subject_kind == "characteristic" and roll.campaign_id and not outcome(roll).passed:
            from cocbot.pulp.insane_failures import damage_due
            from apps.discord_bot.pulp_table_next import offer_bout
            with get_conn(self.db_path) as conn:
                if damage_due(conn, roll) or offer_bout(conn, roll):
                    lines.append(render("fx18p_opposed_cost", self.lang, id=roll.id))
        return roll_embed(self.db_path, roll, self.names[roll.id], self.lang, lines)

    def text(self, out: Opposed, lang: str) -> str:
        names = dict(self.names)
        names.setdefault(out.second.id, f"<@{out.second.user_id}>")
        # the answer's weapon lines, as an attack roll's own post shows them (the weapon, the round
        # taken, a malfunction or a chainsaw's fumble and what it does)
        from apps.discord_bot.combat_views import result_lines
        with get_conn(self.db_path) as conn:
            extra = result_lines(conn, out.second, lang, runs=False)
            from cocbot.pulp.runs import opposed_lines          # Insanely hard to hit's failed Dodge
            after = opposed_lines(conn, out, lang)
            from apps.discord_bot.pulp_next import psychic_warnings
            after += psychic_warnings(conn, out.second, lang)
            from apps.discord_bot.improvement_views import missed_ticks
            from apps.discord_bot.pulp_failures import opposed_cost
            for side in (out.first, out.second):
                after.extend(opposed_cost(conn, side, lang))
                after.extend(f"{side.investigator_name or side.subject_label} · {why}"
                             for why in missed_ticks(conn, side, lang))
            from cocbot.campaigns.sanity_bouts import trigger_line
            text = comparison(out, names, lang, extra, after)
            reminder = trigger_line(conn, lang, out.first, out.second)
        return text + "\n" + reminder if reminder else text

    async def _press(self, interaction: discord.Interaction) -> None:
        lang = _lang(self.db_path, interaction.user.id, getattr(interaction, "locale", None))
        with get_conn(self.db_path) as conn:
            done = answered(RollService(conn), self.roll_id)
            from cocbot.campaigns.standing import refusal, roll_campaign
            first = RollService(conn)._get(self.roll_id)
            closed = None if done is not None or first is None else refusal(conn, roll_campaign(first),
                                                                             first.investigator_id)
        if done is not None:
            await _already(interaction, "po_already", lang, self.text(done, lang))
            return
        if closed is not None:
            await _reply(interaction, f"⚠️ {localize(closed, lang)}")
            return
        if str(interaction.user.id) == self.starter:
            await _reply(interaction, f"⚠️ {render('po_own', lang)}")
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


def legacy_weapon_hint(conn, channel, user, lang):
    """An old weapon select doesn't say whether it was a reply. List open contests as possibilities only."""
    svc = RollService(conn)
    rows = conn.execute(
        "SELECT roll_id FROM rolls WHERE channel_id=? AND opposed_of=roll_id "
        "AND created_at>=strftime('%Y-%m-%dT%H:%M:%fZ','now','-30 minutes') ORDER BY roll_id",
        (str(channel),))
    choices = [render("wl_roll", lang, n=row[0]) for row in rows if can_answer(svc, svc._get(row[0]), user)]
    if choices:
        return render("opposed_old_weapon", lang, rolls=", ".join(choices))


def legacy_damage_hint(conn, db_path, message, channel, user, lang, item):
    """A separate damage follow-up predates roll IDs. Suggest matching rolls, never guess which one to roll."""
    # Only a comparison with a Tick sent damage separately, on the same 15-minute interaction token.
    earliest = discord.utils.snowflake_time(message.id) - timedelta(minutes=15)
    rows = conn.execute(
        "SELECT DISTINCT r.opposed_of FROM questions q JOIN rolls r ON r.roll_id=q.roll_id "
        "WHERE q.kind='tick' AND q.channel_id=? AND r.opposed_of IS NOT NULL "
        "AND CAST(q.message_id AS INTEGER) BETWEEN ? AND ?",
        (str(channel), discord.utils.time_snowflake(earliest), message.id - 1))
    choices = []
    for row in rows:
        out = answered(RollService(conn), row[0])
        if not out or not out.winner or out.winner.private or out.winner.channel_id != str(channel):
            continue
        for loc in ("en", "zh", "both"):
            note, view = opposed_damage(conn, db_path, out, loc)
            if view and note == message.content and view.damage_buttons[0].label == item.label:
                if recover_control(conn, db_path, out.winner, user, channel, lang, action="opposed_damage"):
                    choices.append(render("wl_roll", lang, n=out.winner.id))
                break
    if choices:
        return render("opposed_damage_resume", lang, rolls=", ".join(choices))


def legacy_control(conn, db_path, message, channel, item, footer):
    """Old IDs identify a component only on this post. Match its actual label, never infer it from the presser."""
    text = getattr(item, "label", None)
    if not text or getattr(getattr(message, "flags", None), "ephemeral", False):
        return None
    languages = ("en", "zh", "both")
    if footer:
        if len(footer) > 18 or not conn.execute(
                "SELECT 1 FROM rolls WHERE roll_id=? AND opposed_of=roll_id AND channel_id=?",
                (int(footer), str(channel))).fetchone():
            return None
        for action, code in (("against", "po_button"), ("opposed_luck", "luck_button")):
            if any(text == label(code, lang, 80) for lang in languages):
                return action, footer
        return None
    # A comparison with neither a tick nor a ruling has only its printed roll numbers.
    row = conn.execute(
        "SELECT r.opposed_of FROM questions q JOIN rolls r ON r.roll_id=q.roll_id "
        "WHERE q.message_id=? AND q.channel_id=? AND q.kind IN ('tick','swap','defence') "
        "AND r.opposed_of IS NOT NULL LIMIT 1", (message.id, str(channel))).fetchone()
    first = row[0] if row else None
    second = None
    if not first:
        for line in (getattr(message, "content", "") or "").splitlines():
            ids = re.findall(r"#([0-9]{1,18})", line)
            if len(ids) == 2 and any(line == render("po_header", loc, a=ids[0], b=ids[1]) for loc in languages):
                first, second = map(int, ids)
                break
    out = answered(RollService(conn), first) if first else None
    if not out or out.first.channel_id != str(channel) or (second and out.second.id != second):
        return None
    sides = [r for r in (out.first, out.second) if any(
        text == label("b15l_btn_side_luck", loc, 80, name=r.investigator_name or "?") for loc in languages)]
    if len(sides) == 1:
        return "opposed_luck", str(sides[0].id)
    if len(sides) == 2:
        # Equal names: side_buttons added the starter's button first when both were eligible.
        matching = [b for row in message.components for b in row.children if getattr(b, "label", None) == text]
        if len(matching) == 2:
            return "opposed_luck", str(sides[matching.index(item)].id)
    if out.winner and str(getattr(item, "emoji", "")) == "💥":
        for loc in languages:
            _, damage = opposed_damage(conn, db_path, out, loc)
            if damage and text == damage.damage_buttons[0].label:
                return "opposed_damage", str(out.winner.id)
    return None


def recover_control(conn, db_path, roll, user, channel, lang, *, action=None, message=None):
    """Private copy of just the requested action, never the other roller's detail."""
    from cocbot.campaigns.standing import refusal, roll_campaign
    from apps.discord_bot.combat_luck_views import open_luck, recovered_after
    if (not roll or not roll.opposed_of or roll.private or channel is None
            or roll.channel_id != str(channel) or refusal(conn, roll_campaign(roll), roll.investigator_id)):
        return None
    if getattr(getattr(message, "flags", None), "ephemeral", False):
        message = None
    svc = RollService(conn)
    if action == "opposed_damage":
        if not may_roll_damage(conn, roll, user) or combat.damage_rolled(conn, roll.id):
            return None
        out = answered(svc, roll.opposed_of)
        if not out or not out.winner or out.winner.id != roll.id or combat.before_picks(conn, roll):
            return None
        try:
            damage_gate(conn, roll)
        except CharacterError:
            return None
        return opposed_damage(conn, db_path, out, lang)[1]
    live = _public_rolls.get(("opposed", db_path, roll.opposed_of))
    if live is not None:
        if action is None and roll.user_id == str(user) and not live.is_finished():
            return None  # Spend from the starter or comparison while its buttons are live.
        if message is None or isinstance(live, OpposedView) and roll.luck_spent:
            message = getattr(live, "message", None) or message
    if action in (None, "against") and can_answer(svc, roll, user):
        view = OpposedView(db_path, roll, f"<@{roll.user_id}>", lang, recovery=True)
        view.original = message
        return view
    if (action not in (None, "opposed_luck") or roll.user_id != str(user) or not roll.investigator_id
            or not svc.luck_status(user, roll.id).eligible):
        return None
    out = answered(svc, roll.opposed_of)
    if out and out.by == "firearm":
        return None
    view = _Holder()
    button = discord.ui.Button(label=label("luck_button", lang, 80), emoji="🍀")
    button.custom_id = f"opposed_luck:{roll.id}:{button.custom_id}"
    after = recovered_after(svc, db_path, roll, lang, message)
    if not out:
        after.starter_message = message

    async def spend(interaction):
        await open_luck(interaction, db_path, roll.id, after)

    button.callback = spend
    view.luck_button = button
    view.add_item(button)
    return view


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
            await _reply(interaction, f"⚠️ {render('fx18w_dice', lang)}")
            return
        # fighting back with a weapon skill asks the weapon first (never Dodge)
        from apps.discord_bot.weapon_pick_views import picking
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
                plan = _plan(interaction.user.id, interaction.guild_id, channel_id, args.target_or_skill, lang)
                pick = args.pick
                if pick is None:
                    try:
                        from cocbot import combat_pick as CP
                        first_plan = plan(conn)
                        from cocbot.rolls.opposed import refuse_shot
                        refuse_shot(conn, first_plan)   # answer() below says it, no question
                        if CP.needs(conn, first_plan) and str(interaction.user.id) != p.starter \
                                and answered(RollService(conn), p.roll_id) is None:
                            from apps.discord_bot.roll_views import PickNeeded
                            raise PickNeeded(first_plan)
                    except (CharacterError, CheckTargetError):
                        pass                        # the answer below refuses it in its own words
                out = answer(RollService(conn), p.roll_id, interaction.user.id, plan,
                             guild_id=interaction.guild_id, channel_id=channel_id, bonus_penalty=bp, pick=pick,
                             declare=args.declare)
        except KeeperPicks as k:
            await ask_appearance(p.db_path, interaction, args, lang, k, modal=self)
            return
        except CheckTargetError as e:
            await _reply(interaction, f"❌ {localize(e.args[0] if e.args else e, lang)}")
            return
        except CharacterError as e:
            from apps.discord_bot.ammo_views import empty_reply  # an empty gun offers Reload
            if not await empty_reply(p.db_path, interaction, e, lang):
                await _reply(interaction, _err(e, lang))
            return
        if out.already:
            await _already(interaction, "po_already", lang, p.text(out, lang))
            return
        await self.post_answer(interaction, args, out, interaction.response.send_message)

    async def post_answer(self, interaction, args, out, send):
        p, lang = self.parent, self.lang
        p.names[out.second.id] = interaction.user.display_name
        await post_outcome(p, interaction, out, send)
        if args.declare:
            from apps.discord_bot.pulp_next import after_augment
            await after_augment(p.db_path, interaction, out.second, lang)
        p.stop()
        if self.roll_message is not None:
            try:                                    # the first side's message: no button; names its answer
                await self.roll_message.edit(embed=p.embed(out.first), view=None)
            except discord.HTTPException:           # pragma: no cover - message gone
                log.warning("Could not update opposed roll %s after it was answered", out.first.id)


async def _already(interaction, key, lang, text):
    from apps.discord_bot.sanity_day_views import send_post
    await send_post(interaction, f"{render(key, lang)}\n{text}", None, ephemeral=True,
                    allowed_mentions=discord.AllowedMentions.none())


async def _comparison_parts(interaction, send, text, view):
    from apps.discord_bot.sanity_day_views import send_parts

    # The first part carries the change. A resumed comparison may edit the original reply.
    destination = None

    async def first(part, **kw):
        nonlocal destination
        destination = await send(content=part, **kw)
        return destination

    async def more(part, **kw):
        return await interaction.followup.send(content=part, wait=True, **kw)

    changes = announcer.Receipt()
    await send_parts(first, more, changes.with_text(text), view, allowed_mentions=discord.AllowedMentions.none())
    changes.claim(message=destination)


async def post_outcome(p: OpposedView, interaction: discord.Interaction, out: Opposed, send, lead: str = "") -> None:
    """The comparison message with what follows it: the side that earns a tick, the winner's damage buttons,
    or the Keeper's Dodged / Fought back buttons for an attack against a typed value.
    Each side's Spend Luck and fumble or jam offer (combat_luck_views.side_buttons); lead: the line saying whose
    Luck changed what, above the comparison posted again."""
    from apps.discord_bot.combat_luck_views import side_buttons
    from apps.discord_bot.improvement_views import opposed_tick_view, withdrawn_line
    text = (f"{lead}\n" if lead else "") + p.text(out, p.lang)
    for key in out.ticks_back:                  # the tie's Luck changed who succeeded: the old tick goes
        text += "\n" + withdrawn_line(p.db_path, key, p.lang)
    for b in getattr(out, "hh_back", ()):       # a Heavy Hitter payment whose hit was taken away
        text += "\n" + render("fx13y_hh_back_failed" if b.get("failed") else "fx13y_hh_back", p.lang, **b)
    if out.by == "ask":
        view = side_buttons(DefenceView(p, out), p, out)
        if getattr(view, "side_luck_buttons", None):
            text += "\n" + render("tr1_luck_damage", p.lang)
        await _comparison_parts(interaction, send, text, view)
        _watch_deletion(interaction, view)
        _shown(p, out, view)
        return
    with get_conn(p.db_path) as conn:
        extra, damage = opposed_damage(conn, p.db_path, out, p.lang)
    if damage is not None:                      # a swap of the attacker takes these buttons away
        p.__dict__.setdefault("damage_views", {})[out.first.id] = damage
        first_id = out.first.id

        async def again(interaction: discord.Interaction) -> None:
            from apps.discord_bot.combat_luck_views import resync
            await resync(p, interaction, first_id)
        damage.resync = again                   # a refused press posts a comparison never posted
    tick = opposed_tick_view(p.db_path, out, text, p.lang)     # the side that earns a tick
    below = damage is not None and tick is not None             # one view a message: the damage goes just below
    if extra and not below:
        text = f"{text}\n{extra}"
    view = side_buttons(tick if tick is not None else damage, p, out)
    if getattr(view, "side_luck_buttons", None):
        text += "\n" + render("tr1_luck_damage" if out.combat else "tr1_luck", p.lang)
    if tick is not None:
        from cocbot.ui.pulp_text import split_message
        tick.text = split_message(text)[-1]  # Tick edits only the message holding its button.
    from apps.discord_bot.pulp_run_views import controls
    with get_conn(p.db_path) as conn:
        for side in (out.first, out.second):
            draw = controls(conn, side, p.db_path, p.lang, p)
            if draw:
                view = view or _Holder()
                draw(view)
    if out.assumed == "started":                # a Keeper can say the other side attacked, once
        view = view if view is not None else _Holder()
        add_swap_button(view, p, out)
    await _comparison_parts(interaction, send, text, view)
    if below:
        from functools import partial
        await _comparison_parts(interaction, partial(interaction.followup.send, wait=True), extra, damage)
    _watch_deletion(interaction, view)
    _shown(p, out, view)
    await _offer_tie_luck(p, interaction, out)


def _shown(p: OpposedView, out: Opposed, view) -> None:
    """The comparison as last posted (combat_luck_views.resync posts it again when it differs)."""
    from apps.discord_bot.combat_luck_views import shown_sig
    key = ("opposed", p.db_path, out.first.id)
    if getattr(view, "side_luck_buttons", None) and getattr(view, "message", None) is not None:
        _public_rolls[key] = view
    else:
        _public_rolls.pop(key, None)
    p.__dict__.setdefault("shown", {})[out.first.id] = shown_sig(out)


async def _offer_tie_luck(p: OpposedView, interaction: discord.Interaction, out: Opposed) -> None:
    """(Pulp Cthulhu p. 62): both sides of an attack hold an Extreme success: the side the tie goes against may
    spend Luck to lower the roll to 01 and win it; offered just below, to that side's roller."""
    from cocbot.rolls.opposed import tie_luck
    with get_conn(p.db_path) as conn:
        offer = tie_luck(RollService(conn), out)
    if offer is None:
        return
    view = TieLuckView(p, out.first.id, offer, p.lang)
    text = render("sw_d_tie_offer", p.lang, name=offer.roll.investigator_name or "?", cost=offer.cost,
                  natural=f"{offer.roll.natural:02d}", luck=offer.luck)
    sent = await interaction.followup.send(content=text[:2000], view=view, wait=True,
                                           allowed_mentions=discord.AllowedMentions.none())
    from apps.discord_bot.pulp_next import hold
    hold(view, sent)


class TieLuckView(QuestionView):
    """One button, "Spend N Luck: 01 wins the tie", for the roller of the side it helps; once. The result is
    judged again and posted below (with the new winner's damage buttons); the old winner's buttons no longer roll."""

    def __init__(self, parent: OpposedView, first_id: int, offer, lang: str):
        super().__init__(timeout=OPPOSED_WINDOW_SECONDS)
        self.parent, self.first_id, self.user_id, self.message = parent, first_id, str(offer.roll.user_id), None
        self.luck_button = discord.ui.Button(label=label("sw_d_btn_tie", lang, 80, cost=offer.cost), emoji="🍀",
                                             style=discord.ButtonStyle.success)
        self.luck_button.callback = self._press  # type: ignore[assignment]
        self.add_item(self.luck_button)
        self.ask(parent.db_path, "tie", "opener", roll=first_id, campaign=offer.roll.campaign_id,
                 investigator=offer.roll.investigator_id, user=self.user_id, amounts={"luck": offer.luck},
                 data=dict(cost=offer.cost, side=offer.roll.id, version=offer.roll.state_version))

    async def _press(self, interaction: discord.Interaction) -> None:
        from cocbot.rolls.opposed import spend_tie_luck
        lang = _lang(self.parent.db_path, interaction.user.id, getattr(interaction, "locale", None))
        if str(interaction.user.id) != self.user_id:
            await _reply(interaction, f"⚠️ {render('sw_d_tie_not_yours', lang)}")
            return
        from apps.discord_bot.combat_luck_views import repost, resync
        try:
            with self.answering(interaction, "tie") as conn:
                out = spend_tie_luck(RollService(conn), self.first_id, interaction.user.id,
                                     request_id=f"tie:{getattr(interaction, 'id', '')}")
        except CharacterError as e:
            await _reply(interaction, _err(e, lang))
            await resync(self.parent, interaction, self.first_id)
            return
        # the judged result first; this button goes only once it is up
        if not await repost(self.parent, interaction, out, interaction.response.send_message):
            try:
                await _reply(interaction, f"⚠️ {render('fx15l_post_failed', lang)}")
            except discord.HTTPException:           # pragma: no cover - Discord down
                log.warning("Could not say the tie Luck post of opposed roll %s failed", self.first_id)
            return
        self.stop()
        message = getattr(interaction, "message", None)
        if message is not None:
            try:
                await message.edit(view=None)
            except discord.HTTPException:           # pragma: no cover - message gone
                log.warning("Could not remove the tie Luck button of opposed roll %s", self.first_id)

    async def on_timeout(self) -> None:
        from apps.discord_bot.pulp_next import drop_buttons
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

    def _may(self, conn, user_id) -> bool:
        if self.campaign_id is None:
            return str(user_id) in self.users
        from cocbot.campaigns.service import KEEPER_ROLES, CampaignService
        return CampaignService(conn).role_of(self.campaign_id, user_id) in KEEPER_ROLES

    def _press(self, defence: str):
        async def cb(interaction: discord.Interaction) -> None:
            lang = _lang(self.parent.db_path, interaction.user.id, getattr(interaction, "locale", None))
            from cocbot.characters.service import InvalidState
            from cocbot.combat import defence_of
            from cocbot.i18n import Msg
            from cocbot.pulp.one_tx import one_tx
            from cocbot.rolls.opposed import choose_defence
            try:
                with self.answering(interaction, defence) as tx:
                    if not self._may(tx, interaction.user.id):
                        raise InvalidState(Msg("sw_c_ask_keeper"))
                    before = defence_of(tx, self.first_id)
                    out = choose_defence(RollService(tx), self.first_id, defence, interaction.user.id)
            except CharacterError as e:
                await _reply(interaction, _err(e, lang))
                return
            if before is not None:
                await _already(interaction, "sw_c_ask_done", lang, self.parent.text(out, lang))
                return
            self.stop()
            message = getattr(interaction, "message", None)
            if message is not None:
                try:
                    await message.edit(view=None)
                except discord.HTTPException:       # pragma: no cover - message gone
                    log.warning("Could not remove the defence buttons of opposed roll %s", self.first_id)
            await post_outcome(self.parent, interaction, out, interaction.response.send_message)
        return cb

    async def on_timeout(self) -> None:
        from apps.discord_bot.pulp_next import drop_buttons
        await drop_buttons(self)


class _Holder(QuestionView):
    """A view for the swap button alone (a comparison message with no tick and no damage buttons)."""

    def __init__(self):
        super().__init__(timeout=OPPOSED_WINDOW_SECONDS)
        self.message = None

    async def on_timeout(self) -> None:
        from apps.discord_bot.pulp_next import drop_buttons
        await drop_buttons(self)


def _may_judge(db_path: str, out: Opposed, user_id) -> bool:
    """A Keeper or assistant of the roll's campaign; outside a campaign, either side's roller (as DefenceView)."""
    if out.first.campaign_id is None:
        return str(user_id) in {str(out.first.user_id), str(out.second.user_id)}
    from cocbot.campaigns.service import KEEPER_ROLES, CampaignService
    with get_conn(db_path) as conn:
        return CampaignService(conn).role_of(out.first.campaign_id, user_id) in KEEPER_ROLES


def add_swap_button(view: discord.ui.View, p: OpposedView, out: Opposed) -> None:
    """"The other side attacked" on an attack whose attacker was taken as the side that started."""
    b = discord.ui.Button(label=judge_button("fx12b_btn_swap", p.lang, out.first.campaign_id),
                          emoji="🔁", style=discord.ButtonStyle.secondary)
    first_id = out.first.id
    from apps.discord_bot.questions import Decision
    question = Decision(b).ask(p.db_path, "swap", "keeper" if out.first.campaign_id else "rollers",
                               campaign=out.first.campaign_id, roll=first_id,
                               data=dict(users=[str(out.first.user_id), str(out.second.user_id)]))

    async def cb(interaction: discord.Interaction) -> None:
        lang = _lang(p.db_path, interaction.user.id, getattr(interaction, "locale", None))
        if not _may_judge(p.db_path, out, interaction.user.id):
            await _reply(interaction, f"⚠️ {render('sw_c_ask_keeper', lang)}")
            return
        from cocbot.rolls.opposed import swap_attacker
        try:
            with question.answering(interaction, "swap") as conn:
                new, stored = swap_attacker(RollService(conn), first_id, interaction.user.id)
        except CharacterError as e:
            await _reply(interaction, _err(e, lang))
            return
        if not stored:
            await _already(interaction, "fx12b_swap_done", lang, p.text(new, lang))
            return
        view.stop()
        old = getattr(p, "damage_views", {}).pop(first_id, None)
        if old is not None and old is not view:   # the old winner's damage buttons posted below the comparison
            old.stop()
            from apps.discord_bot.pulp_next import drop_buttons
            await drop_buttons(old)
        message = getattr(interaction, "message", None)
        lead = ""
        if message is not None:                 # the old judgement's buttons go: its damage and tick no longer stand
            try:
                tail = render("fx12b_swap_old", p.lang)
                await message.edit(content=tail, view=None, allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException:       # pragma: no cover - message gone
                log.warning("Could not update opposed roll %s after its attacker was swapped", first_id)
        await post_outcome(p, interaction, new, interaction.response.send_message, lead=lead)
    b.callback = cb  # type: ignore[assignment]
    view.add_item(b)
    view.swap_button = b  # type: ignore[attr-defined]


__all__ = ["add_swap_button", "DefenceView", "OpposedModal", "OpposedView", "post_outcome", "start_opposed",
           "TieLuckView"]
