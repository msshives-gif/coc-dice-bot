"""Lane Po: opposed rolls on Discord. /check opposed:True posts the first side with a "Roll against" button that anyone
but the roller can press for 30 minutes; the form takes the presser's subject (a skill or characteristic of their own
investigator, or a number for a non-player character) and bonus or penalty dice; the bot posts one comparison message.
The decisions are in cocbot/rolls/opposed.py. In memory only: after a restart the button no longer answers."""
from __future__ import annotations

import logging
from typing import Dict

import discord

from apps.discord_bot.roll_views import CheckArgs, _err, _lang, _reply, roll_embed
from cocbot.characters.check_target import CheckTargetError
from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import label, localize, render
from cocbot.mechanics.dice import MAX_BONUS_PENALTY_DICE
from cocbot.rolls.opposed import OPPOSED_WINDOW_SECONDS, Opposed, answer, answered, start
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
    """/check opposed:True: the first side, posted with "Roll against". No difficulty, hidden or declare."""
    lang = _lang(db_path, interaction.user.id, getattr(interaction, "locale", None))
    if args.difficulty != "regular" or args.hidden or (args.declare and str(args.declare).strip()):
        await _reply(interaction, f"⚠️ {render('po_options', lang)}")
        return
    channel_id = getattr(interaction, "channel_id", None)
    try:
        with get_conn(db_path) as conn:
            plan = _plan(interaction.user.id, interaction.guild_id, channel_id, args.target_or_skill, lang)(conn)
            roll = start(RollService(conn), plan, interaction.user.id, guild_id=interaction.guild_id,
                         channel_id=channel_id, bonus_penalty=args.bonus_penalty)
    except CheckTargetError as e:
        await _reply(interaction, f"❌ {localize(e.args[0] if e.args else e, lang)}")
        return
    except CharacterError as e:
        await _reply(interaction, _err(e, lang))
        return
    view = OpposedView(db_path, roll, interaction.user.display_name, lang)
    await interaction.response.send_message(embed=view.embed(roll, started=True), view=view)


class OpposedView(discord.ui.View):
    """The first side's one button, "Roll against", for anyone but the roller."""

    def __init__(self, db_path: str, roll: Roll, display_name: str, lang: str):
        super().__init__(timeout=OPPOSED_WINDOW_SECONDS)
        self.db_path, self.roll_id, self.starter, self.lang = db_path, roll.id, roll.user_id, lang
        self.names: Dict[int, str] = {roll.id: display_name}
        self.against_button = discord.ui.Button(label=label("po_button", lang, 80), emoji="⚔️",
                                                style=discord.ButtonStyle.primary)
        self.against_button.callback = self._press  # type: ignore[assignment]
        self.add_item(self.against_button)

    def embed(self, roll: Roll, started: bool = False) -> discord.Embed:
        lines = ([render("po_started", self.lang)] if started else []) + [render("po_no_luck_line", self.lang)]
        return roll_embed(self.db_path, roll, self.names[roll.id], self.lang, lines)

    def text(self, out: Opposed, lang: str) -> str:
        names = dict(self.names)
        names.setdefault(out.second.id, f"<@{out.second.user_id}>")
        return comparison(out, names, lang)

    async def _press(self, interaction: discord.Interaction) -> None:
        lang = _lang(self.db_path, interaction.user.id, getattr(interaction, "locale", None))
        with get_conn(self.db_path) as conn:
            done = answered(RollService(conn), self.roll_id)
        if done is not None:
            await _reply(interaction, f"{render('po_already', lang)}\n{self.text(done, lang)}")
            return
        if str(interaction.user.id) == self.starter:
            await _reply(interaction, f"⚠️ {render('po_own', lang)}")
            return
        await interaction.response.send_modal(OpposedModal(self, lang, getattr(interaction, "message", None)))


class OpposedModal(discord.ui.Modal):
    """The other side: the subject and the bonus or penalty dice. On submit one comparison message is posted and the
    first side's message loses its button."""

    def __init__(self, parent: OpposedView, lang: str, roll_message=None):
        super().__init__(title=label("po_modal_title", lang, 45, id=parent.roll_id))
        self.parent, self.lang, self.roll_message = parent, lang, roll_message
        self.subject = discord.ui.TextInput(label=label("po_field_subject", lang, 45), required=True, max_length=100)
        self.dice = discord.ui.TextInput(label=label("po_field_dice", lang, 45), required=False, default="0",
                                         max_length=3)
        self.add_item(self.subject)
        self.add_item(self.dice)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        p, lang = self.parent, self.lang
        try:
            bp = int(str(self.dice.value or "0").strip() or "0")
        except ValueError:
            bp = None
        if bp is None or abs(bp) > MAX_BONUS_PENALTY_DICE:
            await _reply(interaction, f"⚠️ {render('po_bp_invalid', lang, n=MAX_BONUS_PENALTY_DICE)}")
            return
        channel_id = getattr(interaction, "channel_id", None)
        try:
            with get_conn(p.db_path) as conn:
                out = answer(RollService(conn), p.roll_id, interaction.user.id,
                             _plan(interaction.user.id, interaction.guild_id, channel_id, str(self.subject.value), lang),
                             guild_id=interaction.guild_id, channel_id=channel_id, bonus_penalty=bp)
        except CheckTargetError as e:
            await _reply(interaction, f"❌ {localize(e.args[0] if e.args else e, lang)}")
            return
        except CharacterError as e:
            await _reply(interaction, _err(e, lang))
            return
        if out.already:
            await _reply(interaction, f"{render('po_already', lang)}\n{p.text(out, lang)}")
            return
        p.names[out.second.id] = interaction.user.display_name
        from apps.discord_bot.improvement_views import opposed_tick_view
        text = p.text(out, p.lang)
        from apps.discord_bot.combat_views import opposed_damage
        with get_conn(p.db_path) as conn:
            extra, damage = opposed_damage(conn, p.db_path, out.winner, p.lang)   # fix Z: the winner's damage buttons
        tick = opposed_tick_view(p.db_path, out, text, p.lang)     # lane B3: the side that earns a tick
        below = damage is not None and tick is not None             # one view a message: the damage goes just below
        if extra and not below:
            text = f"{text}\n{extra}"
            if tick is not None:
                tick.text = text[:2000]
        text = text[:2000]
        view = tick if tick is not None else damage
        sent = await interaction.response.send_message(content=text, allowed_mentions=discord.AllowedMentions.none(),
                                                       **({"view": view} if view is not None else {}))
        from apps.discord_bot.pulp_next import hold
        hold(view, sent)                            # the buttons are removed when their time is up
        if below:
            more = await interaction.followup.send(content=extra[:2000], view=damage, wait=True,
                                                   allowed_mentions=discord.AllowedMentions.none())
            hold(damage, more)
        p.stop()
        if self.roll_message is not None:
            try:                                    # the first side's message: no button; names its answer
                await self.roll_message.edit(embed=p.embed(out.first), view=None)
            except discord.HTTPException:           # pragma: no cover - message gone
                log.warning("Could not update opposed roll %s after it was answered", out.first.id)


__all__ = ["OpposedModal", "OpposedView", "start_opposed"]
