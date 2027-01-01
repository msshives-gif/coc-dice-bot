"""The game content of a public contest and the two /check plans that write it."""
from __future__ import annotations

import discord

from apps.discord_bot.posts import waiting as notices

from engine.table import shown_ids
from engine.discord import announcer, sheet_receipts, contests, delivery, replies, roll_address
from engine.discord.decision_types import Field, Form
from engine.discord.post_views import hold
from engine.table import results
from engine.text import limits
from cocbot.rolls.history import pending_damage
from apps.discord_bot.play.rolls.comparisons import post_outcome
from apps.discord_bot.play.rolls.roll_actions import sent_roll
from apps.discord_bot.play.rolls.check_post import roll_embed
from cocbot.campaigns.standing import may_roll_damage, refusal, roll_campaign
from cocbot.rolls.outcome import outcome
from cocbot.characters.check_target import CheckTargetError
from engine.errors import CharacterError
from cocbot.rolls.check_run import CheckArgs
from engine.storage.connection import get_conn
from engine.text.i18n import utc_epoch, label, localize, render
from apps.discord_bot.play.combat.appearance import ask_appearance
from cocbot.pulp.roll_talents import KeeperPicks
from cocbot.mechanics.check_dice import MAX_BONUS_PENALTY_DICE
from cocbot.rolls.opposed import OPPOSED_WINDOW_SECONDS, Opposed, answer_check, can_answer, invitation_refusal, open_check
from cocbot.rolls.service import Roll, RollService
from cocbot.ui.opposed_text import comparison
from cocbot.pulp.insane_failures import damage_due
from cocbot.pulp.runs import opposed_lines
from cocbot.campaigns.sanity_bouts import trigger_line


async def start_opposed(db_path: str, interaction: discord.Interaction, args: CheckArgs) -> None:
    """/check opposed:True: the first side, posted with "Roll against". No difficulty or hidden."""
    lang = replies.language(db_path, interaction)
    channel_id = getattr(interaction, "channel_id", None)
    try:
        with get_conn(db_path) as conn:
            sheet_receipts.guard_link(conn, channel_id)
            roll = open_check(conn, interaction.user.id, interaction.guild_id, channel_id, args, lang)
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
        view = Contest(db_path, roll, interaction.user.display_name, lang)
        contests.check_destination(db_path, channel_id)
        sent = await replies.addressed(interaction, interaction.response.send_message, (),
                                       dict(embed=view.embed(roll, started=True), view=view, gm_subject=roll), ())
        await sent_roll(interaction, db_path, roll, view, sent)
        contests.watch(interaction, view)
        if args.declare:
            from apps.discord_bot.play.rolls.after_roll import after_augment
            await after_augment(db_path, interaction, roll, lang)
        await announcer.deliver(db_path, it=interaction)

    await replies.committed(interaction, publish(), number=roll.id, path=db_path)


class Contest(contests.Invitation):
    def __init__(self, db_path, roll, display_name, lang, *, recovery=False):
        self.names = {roll.id: display_name}
        self.allow_declare = roll.campaign_id is None or roll.rules.ruleset == "pulp"
        self.luck_button = None
        super().__init__(db_path, roll.id, lang, timeout=OPPOSED_WINDOW_SECONDS, recovery=recovery,
                         address=lambda shown: f"against:{roll.id}:{shown.digest}")
        if not recovery and hasattr(self, "against_button"):
            group = self.parts[0]
            group.deadline = utc_epoch(roll.created_at) + OPPOSED_WINDOW_SECONDS + 0.05
            group.timeout = OPPOSED_WINDOW_SECONDS + 2
            self.timeout = group.timeout
        if recovery or roll.opposed_by:
            return
        from apps.discord_bot.play.combat.talent_run_controls import controls
        from apps.discord_bot.play.rolls.comparisons import side_luck
        with get_conn(db_path) as tx:
            draw = controls(tx, roll, db_path, lang, self)
            if draw:
                group = announcer.View(timeout=OPPOSED_WINDOW_SECONDS)
                draw(group)
                self.include(group)
            self.luck_button = side_luck(tx, self, roll)
            if self.luck_button:
                self.add_group(OPPOSED_WINDOW_SECONDS, self.luck_button)

    def expired_published(self, message):
        from apps.discord_bot.play.rolls.deadlines import remember
        remember(self.db_path, self.roll_id, message.id)

    def expired_edit(self, part):
        if getattr(self, "against_button", None) in part.children:
            with get_conn(self.db_path) as tx:
                roll = RollService(tx)._get(self.roll_id)
            if roll and not roll.opposed_by:
                return dict(embed=roll_embed(self.db_path, roll, self.names[roll.id], self.lang))
        return {}

    def embed(self, roll: Roll, started: bool = False) -> discord.Embed:
        lines = [render("po_started", self.lang)] if started else []
        if self.luck_button and not roll.opposed_by:
            lines.append(render("tr3_opp_luck" if started else "tr1_luck_damage", self.lang))
        if roll.subject_kind == "characteristic" and roll.campaign_id and not outcome(roll).passed:
            from apps.discord_bot.play.sanity.bout_roll import offer_bout
            with get_conn(self.db_path) as conn:
                if damage_due(conn, roll) or offer_bout(conn, roll):
                    lines.append(render("fx18p_opposed_cost", self.lang, id=roll.shown))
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

    async def closed(self, it, verdict, lang):
        if verdict.detail:
            await replies.private(it, render("po_already", lang) + "\n" + self.text(verdict.detail, lang),
                                  allowed_mentions=discord.AllowedMentions.none())
        else:
            await replies.private(it, render("po_expired", lang))

    async def eligible(self, it, lang):
        with get_conn(self.db_path) as tx:
            first = RollService(tx)._get(self.roll_id)
            why = refusal(tx, roll_campaign(first), first.investigator_id) or invitation_refusal(tx, first, it.user.id)
        if why:
            await replies.private(it, "⚠️ " + localize(why, lang))
            return False
        return True

    async def present(self, it, lang, source):
        await it.response.send_modal(Response(self, lang, source).form(it.user.id))


class Response:
    """The same continuation accepts a form, a weapon choice or a stored Keeper request."""
    def __init__(self, parent, lang, source=None):
        self.parent, self.lang, self.roll_message = parent, lang, source

    def form(self, user):
        lang, p = self.lang, self.parent
        fields = [Field("subject", label("po_field_subject", lang, limits.FORM_LABEL)),
                  Field("dice", label("po_field_dice", lang, limits.FORM_LABEL), False, max_length=3, default="0")]
        if p.allow_declare:
            fields.append(Field("declare", label("b16t_po_field", lang, limits.FORM_LABEL), False))
        with get_conn(p.db_path) as conn:
            shown = shown_ids.shown(conn, p.roll_id)
        spec = Form(label("po_modal_title", lang, limits.FORM_TITLE, id=shown), tuple(fields))
        modal = contests.AnswerForm(p, user, lang, spec, lambda key: f"against:{p.roll_id}:{user}.{key}",
                                    self.submit, self.roll_message)
        modal.subject.placeholder = label("picker_search_example", "zh" if lang == "zh" else "en", limits.FORM_HINT)
        if p.allow_declare:
            modal.declare.placeholder = label("b16t_po_field_ph", lang, limits.FORM_HINT)
        return modal

    async def submit(self, interaction, values):
        p, lang = self.parent, self.lang
        try:
            bp = int(str(values["dice"] or "0").strip() or "0")
        except ValueError:
            bp = None
        if bp is None or abs(bp) > MAX_BONUS_PENALTY_DICE:
            await replies.private(interaction, f"⚠️ {render('fx18w_dice', lang)}")
            return
        # fighting back with a weapon skill asks the weapon first (never Dodge)
        from apps.discord_bot.play.combat.weapon_pick_views import picking
        declare = values.get("declare", "").strip()
        from apps.discord_bot.play.draft_pick import before
        if await before(p.db_path, interaction, "against", dict(roll_id=p.roll_id, target_or_skill=str(values["subject"]),
                                                                 bonus_penalty=bp, declare=declare)):
            return
        await picking(p.db_path, interaction, CheckArgs(str(values["subject"]), bp, declare=declare or None),
                      lang, self._answer, contest=p.roll_id)

    async def _answer(self, interaction: discord.Interaction, args: CheckArgs) -> None:
        """The answering side rolled (with the weapon picked, when its skill is a weapon skill) and the comparison
        posted; PickNeeded (raised before anything is rolled) goes back to picking."""
        p, lang = self.parent, self.lang
        channel_id = getattr(interaction, "channel_id", None)
        try:
            with get_conn(p.db_path) as conn:
                sheet_receipts.guard_link(conn, channel_id)
                out = answer_check(conn, p.roll_id, interaction.user.id, interaction.guild_id, channel_id, args, lang)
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
            await replies.private(interaction, render("po_already", lang) + "\n" + p.text(out, lang),
                                  allowed_mentions=discord.AllowedMentions.none())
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
        try:
            target = self.roll_message
            if target is None or getattr(getattr(target, "flags", None), "ephemeral", False):
                with get_conn(p.db_path) as conn:
                    target = roll_address.original(interaction, conn, out.first.id)
            if target is None:
                return
            async with delivery.edit_lock(p.db_path, out.first.channel_id, getattr(target, "id", None)):
                post = await roll_address.read_for_edit(target, out.first.channel_id)
                with get_conn(p.db_path) as conn:
                    first = RollService(conn)._get(out.first.id)
                contests.check_destination(p.db_path, out.first.channel_id)
                await target.edit(embed=p.embed(first), view=None, allowed_mentions=discord.AllowedMentions.none(),
                                  **notices.finished_roll(post, "notice_opposed"))
                delivery.shown(interaction)
                hold(None, target)
                p.stop()
        except discord.NotFound:
            p.stop()
        except (OSError, discord.HTTPException, LookupError):
            await replies.delivery_problem(interaction, out.first.id, partial=True, path=p.db_path)


def recover_control(conn, db_path, roll, user, channel, lang, *, action=None, message=None, bot=None):
    """Private copy of just the requested action, never the other roller's detail."""
    from apps.discord_bot.play.combat.damage_views import opposed_damage
    from apps.discord_bot.play.rolls.comparisons import current_control, side_luck
    if (not roll or not roll.opposed_of or roll.visibility != "public" or channel is None
            or roll.channel_id != str(channel) or refusal(conn, roll_campaign(roll), roll.investigator_id)):
        return None
    if getattr(getattr(message, "flags", None), "ephemeral", False):
        message = None
    svc = RollService(conn)
    first = svc._get(roll.opposed_of)
    post = results.post_id(conn, first.opposed_by or first.id, str(channel))
    if action in ("opposed_damage", "opposed_luck") and not current_control(
            conn, first, message, damage=action == "opposed_damage"):
        return None
    if action == "opposed_damage":
        if may_roll_damage(conn, roll, user):
            try:
                _, out, _ = pending_damage(conn, roll, channel, lang)
            except CharacterError:
                return None
            if out:
                return opposed_damage(conn, db_path, out, lang)[1]
        return None
    live = contests.live(bot, post)
    if first.opposed_by and not getattr(live, "side_luck_buttons", None):
        live = None
    if live is not None:
        if action is None and roll.user_id == str(user) and not live.is_finished():
            return None  # Spend from the starter or comparison while its buttons are live.
        if message is None or isinstance(live, Contest) and roll.luck_spent:
            message = getattr(live, "message", None) or message
    if action in (None, "against") and can_answer(svc, roll, user):
        view = Contest(db_path, roll, f"<@{roll.user_id}>", lang, recovery=True)
        view.original = message
        return view
    if action not in (None, "opposed_luck") or roll.user_id != str(user):
        return None
    parent = Contest(db_path, first, f"<@{first.user_id}>", lang, recovery=True)
    parent.original = message
    button = side_luck(conn, parent, roll, private=True)
    if button:
        view = announcer.View(timeout=OPPOSED_WINDOW_SECONDS)
        view.add_item(button)
        view.luck_button = button
        return view


async def resume_against(ctx, it, roll_id, target_or_skill, bonus_penalty, declare):
    with get_conn(ctx.db_path) as tx:
        first = RollService(tx)._get(roll_id)
    if not first or first.private or first.channel_id != str(it.channel_id):
        return await replies.private(it, render("po_not_found", ctx.lang))
    parent = Contest(ctx.db_path, first, first.investigator_name or "?", ctx.lang, recovery=True)
    if await parent.eligible(it, ctx.lang):
        await Response(parent, ctx.lang).submit(it, dict(subject=target_or_skill, dice=bonus_penalty, declare=declare))
