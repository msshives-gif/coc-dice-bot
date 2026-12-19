"""Lane Nb: the next step the rules attach to a result, offered on the result as a button that works once.

* A fumbled melee or firearms check of a Pulp hero: "Ignore the fumble", the /pulp shrug_fumble action keyed to the roll
  (request id ``nb_fumble:<roll>``), after which the roll's message says it was ignored.
* A successful First Aid or Medicine check of a Pulp hero: "Heal", the /pulp heal healing for that kind with Extreme
  taken from the roll (request id ``nb_heal:<roll>``), for the roller's own investigator.
* An applied /pulp wound that calls for a CON roll: "Roll CON" (an ordinary check) and "Stay conscious (Luck)".
* Avoiding Certain Death: "Roll Sanity" (an ordinary check; in a campaign the Keeper's "Sanity loss" button follows).
* Lane Np: a psychic-skill check of a hero with Psychic Power: "Pay the cost" (cocbot.pulp.psychic), the power's magic
  points rolled and taken once, posted with MP old -> new; a cost that varies asks for the amount in a one-line form.

Presentation only: every rule and number comes from PulpService and the roll services. Rules: docs/PULP.md.
"""
from __future__ import annotations

import logging
from typing import Optional

import discord

from apps.discord_bot.views import Ctx, OwnedView, reply_error
from cocbot.characters.check_target import CheckTargetError
from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import label, localize, render
from cocbot.mechanics.checks import SuccessLevel
from cocbot.pulp import rules as R
from cocbot.rulesets import PULP

log = logging.getLogger(__name__)

HEAL_SKILLS = ("first_aid", "medicine")


def fumble_key(roll_id: int) -> str:
    return f"nb_fumble:{roll_id}"


def heal_key(roll_id: int) -> str:
    return f"nb_heal:{roll_id}"


def _done(conn, key: str) -> bool:
    return conn.execute("SELECT 1 FROM pulp_events WHERE request_id=?", (key,)).fetchone() is not None


def _melee_or_firearm(conn, roll) -> bool:
    """A Fighting or Firearms skill (their categories); Dodge is neither."""
    if roll.subject_kind != "skill" or not roll.subject_key:
        return False
    r = conn.execute("SELECT category_key FROM skill_defs WHERE key=?", (roll.subject_key,)).fetchone()
    return r is not None and r[0] in ("combat", "shooting")


def _ours(roll) -> bool:
    """A Pulp hero's own roll whose Luck is the hero's (not a Keeper's or an outsider's roll in a campaign channel)."""
    return (roll.rules.ruleset == PULP and roll.investigator_id is not None and roll.luck_scope != "none"
            and roll.replaced_by is None and roll.opposed_of is None)


def fumble_cost(roll) -> int:
    """What ignoring this roll's fumble costs where it was rolled (0: not allowed), as the action decides it."""
    return int(roll.rules.pulp_fumble_cost or 0) if roll.luck_scope == "campaign" else R.FUMBLE_COST


def offer_fumble(conn, roll) -> bool:
    return (_ours(roll) and roll.natural_level == SuccessLevel.FUMBLE and fumble_cost(roll) > 0
            and _melee_or_firearm(conn, roll) and not _done(conn, fumble_key(roll.id)))


def offer_heal(conn, roll) -> bool:
    return (_ours(roll) and roll.subject_kind == "skill" and roll.subject_key in HEAL_SKILLS and roll.met
            and not _done(conn, heal_key(roll.id)))


def result_lines(conn, roll, lang: str):
    """Lines the roll's message adds once a next step was taken on it."""
    from cocbot.pulp.psychic import stored
    out = [render("nb_fumble_ignored", lang)] if _done(conn, fumble_key(roll.id)) else []
    p = stored(conn, roll.id)
    if p is not None:           # lane Np: the cost paid on this roll
        out.append(render("np_line_paid", lang, cost=p.cost, old=p.old, new=p.new))
    return out


def offer_psychic(conn, roll) -> Optional[str]:
    """Lane Np: what the roll's "Pay the cost" button charges now ("1D6+1", "5", "varies"), or None."""
    from cocbot.pulp.psychic import offer
    return offer(conn, roll)


def psychic_label(charge: str, lang: str) -> str:
    from cocbot.pulp.psychic import VARIES
    if charge == VARIES:
        return label("np_btn_pay_varies", lang, 80)
    return label("np_btn_pay", lang, 80, cost=charge)


def payment_text(p, lang: str) -> str:
    """The post: who paid what for which power, the dice, MP old -> new; what is still owed, if any."""
    from cocbot.pulp.psychic import VARIES
    if p.expr == VARIES:
        how = render("np_how_entered", lang)
    elif p.dice:
        how = f"{p.expr}: " + " + ".join(str(d) for d in p.dice) + (f" + {p.mod}" if p.mod else "")
    else:
        how = render("np_how_push", lang)
    lines = [render("np_paid", lang, name=p.investigator_name, skill=p.skill, how=how, cost=p.cost, old=p.old,
                    new=p.new)]
    if p.owed:
        lines.append(render("np_owed", lang, spent=p.spent, owed=p.owed))
    return "\n".join(lines)


def ctx_for(db_path: str, interaction: discord.Interaction, lang: str) -> Ctx:
    return Ctx(db_path=db_path, owner_id=interaction.user.id, guild_id=interaction.guild_id, lang=lang,
               channel_id=getattr(interaction, "channel_id", None))


def _same_hero(db_path: str, interaction: discord.Interaction, roll) -> Optional[str]:
    """None when the presser is the roller and still acts here with the roll's investigator, else the refusal code."""
    from cocbot.pulp.service import PulpService
    if roll is None or str(interaction.user.id) != str(roll.user_id):
        return "nb_not_yours"
    try:
        with get_conn(db_path) as conn:
            hero = PulpService(conn).acting_hero(interaction.user.id, interaction.guild_id,
                                                  getattr(interaction, "channel_id", None))
    except CharacterError:
        return "nb_other_hero"
    return None if hero.inv.id == roll.investigator_id else "nb_other_hero"


async def _say(interaction: discord.Interaction, text: str) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(text, ephemeral=True)
    else:
        await interaction.response.send_message(text, ephemeral=True)


async def _redraw_roll(parent, message) -> None:
    """The roll's message drawn again (its line and buttons as they now stand)."""
    if message is None:
        return
    from apps.discord_bot.roll_views import roll_embed, roll_view
    from cocbot.rolls.service import RollService
    with get_conn(parent.db_path) as conn:
        roll = RollService(conn)._get(parent.roll_id)
    if roll is None:
        return
    try:
        await message.edit(embed=roll_embed(parent.db_path, roll, parent.display_name, parent.lang, parent.extra_lines),
                           view=roll_view(parent.db_path, roll, parent.display_name, parent.lang))
    except discord.HTTPException:
        log.warning("Could not redraw roll %s after its next step", parent.roll_id)


async def press_fumble(parent, interaction: discord.Interaction, lang: str) -> None:
    """N1: the roller's /pulp shrug_fumble for this roll: the usual private confirmation, keyed to the roll so it is
    charged once; once confirmed the roll's message says the fumble was ignored."""
    from apps.discord_bot.pulp_views import start_spend
    from cocbot.rolls.service import RollService
    with get_conn(parent.db_path) as conn:
        roll = RollService(conn)._get(parent.roll_id)
    why = _same_hero(parent.db_path, interaction, roll)
    if why is not None:
        await _say(interaction, f"⚠️ {render(why, lang)}")
        return
    message = getattr(interaction, "message", None)

    async def then(_result) -> None:
        await _redraw_roll(parent, message)
    await start_spend(interaction, ctx_for(parent.db_path, interaction, lang), "ignore_fumble",
                      request_key=fumble_key(roll.id), then=then)


async def press_heal(parent, interaction: discord.Interaction, lang: str) -> None:
    """N2: the roller's investigator is healed as /pulp heal heals for this roll's skill, Extreme from the roll; in a
    campaign posted in the channel (and in its history), otherwise shown to the roller. Once per roll."""
    from apps.discord_bot.pulp_views import rng
    from cocbot.pulp.service import PulpService
    from cocbot.rolls.service import RollService
    from cocbot.ui.pulp_text import heal_text, split_message
    with get_conn(parent.db_path) as conn:
        roll = RollService(conn)._get(parent.roll_id)
    why = _same_hero(parent.db_path, interaction, roll)
    if why is not None:
        await _say(interaction, f"⚠️ {render(why, lang)}")
        return
    extreme = roll.effective_level in (SuccessLevel.EXTREME, SuccessLevel.CRITICAL)
    try:
        with get_conn(parent.db_path) as conn:
            res = PulpService(conn).heal(interaction.user.id, roll.subject_key, rng(), extreme=extreme,
                                         guild_id=interaction.guild_id,
                                         channel_id=getattr(interaction, "channel_id", None),
                                         request_id=heal_key(roll.id))
    except CharacterError as e:
        await reply_error(interaction, e, ctx_for(parent.db_path, interaction, lang))
        return
    text = heal_text(res, lang)
    if res.replayed:
        await _say(interaction, f"{render('pp_replayed', lang)}\n{text}")
        return
    public = res.campaign_id is not None
    parts = split_message(text)
    await interaction.response.send_message(parts[0], ephemeral=not public)
    for part in parts[1:]:
        await interaction.followup.send(part, ephemeral=not public)
    await _redraw_roll(parent, getattr(interaction, "message", None))


async def _psychic_pay(parent, interaction: discord.Interaction, lang: str, amount: object = None) -> None:
    from cocbot.pulp.psychic import AlreadyPaid, pay
    from cocbot.rolls.service import RollService
    try:
        with get_conn(parent.db_path) as conn:
            roll = RollService(conn)._get(parent.roll_id)
            p = pay(conn, interaction.user.id, interaction.guild_id, getattr(interaction, "channel_id", None),
                    parent.roll_id, amount, reason=render("np_reason", lang, skill=roll.subject_label if roll else "?",
                                                          id=parent.roll_id))
    except AlreadyPaid as e:
        await _say(interaction, f"{render('np_already', lang)}\n{payment_text(e.payment, lang)}")
        return
    except CharacterError as e:
        await reply_error(interaction, e, ctx_for(parent.db_path, interaction, lang))
        return
    await interaction.response.send_message(payment_text(p, lang)[:2000], ephemeral=bool(roll.private),
                                            allowed_mentions=discord.AllowedMentions.none())
    await _redraw_roll(parent, parent_message(parent, interaction))


def parent_message(parent, interaction: discord.Interaction):
    """The roll's message: the one pressed, or, from the amount form, the one its button was on."""
    return getattr(parent, "psychic_message", None) or getattr(interaction, "message", None)


class PsychicAmountModal(discord.ui.Modal):
    """Lane Np: the amount of a cost that varies (Telekinesis), in one line."""

    def __init__(self, parent, lang: str):
        from cocbot.pulp.psychic import AMOUNT_MAX
        super().__init__(title=label("np_modal_title", lang, 45))
        self.parent, self.lang = parent, lang
        self.amount = discord.ui.TextInput(label=label("np_modal_field", lang, 45, max=AMOUNT_MAX), required=True,
                                           max_length=2)
        self.add_item(self.amount)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await _psychic_pay(self.parent, interaction, self.lang, str(self.amount.value))


async def press_psychic(parent, interaction: discord.Interaction, lang: str) -> None:
    """Lane Np: the roller pays the power's cost: rolled now, or, for a cost that varies, the amount the form asks."""
    from cocbot.pulp.psychic import AlreadyPaid, needs_amount
    try:
        with get_conn(parent.db_path) as conn:
            ask = needs_amount(conn, interaction.user.id, parent.roll_id)
    except AlreadyPaid as e:
        await _say(interaction, f"{render('np_already', lang)}\n{payment_text(e.payment, lang)}")
        return
    except CharacterError as e:
        await reply_error(interaction, e, ctx_for(parent.db_path, interaction, lang))
        return
    if ask:
        parent.psychic_message = getattr(interaction, "message", None)
        await interaction.response.send_modal(PsychicAmountModal(parent, lang))
        return
    await _psychic_pay(parent, interaction, lang)


async def post_check(interaction: discord.Interaction, db_path: str, subject: str, lang: str) -> None:
    """An ordinary /check of ``subject`` for the presser, posted as /check posts it (with its usual buttons)."""
    from apps.discord_bot.roll_views import CheckArgs, roll_embed, roll_view, run_check
    try:
        _, out = run_check(db_path, interaction.user.id, interaction.guild_id, getattr(interaction, "channel_id", None),
                           CheckArgs(subject), lang, None)
    except CheckTargetError as e:
        await _say(interaction, f"❌ {localize(e.args[0] if e.args else e, lang)}")
        return
    except CharacterError as e:
        await reply_error(interaction, e, ctx_for(db_path, interaction, lang))
        return
    roll = out.roll
    kwargs = {"embed": roll_embed(db_path, roll, interaction.user.display_name, lang)}
    view = roll_view(db_path, roll, interaction.user.display_name, lang)
    if view is not None:
        kwargs["view"] = view
    if roll.private:
        kwargs["ephemeral"] = True
    await interaction.response.send_message(**kwargs)


class _OnceView(OwnedView):
    """The owner's buttons on a posted result; the first press of any of them closes them all."""

    def __init__(self, ctx: Ctx):
        super().__init__(ctx)
        self.used = False

    def button(self, code: str, emoji: str, cb, **params) -> discord.ui.Button:
        b = discord.ui.Button(label=label(code, self.ctx.lang, 80, **params), emoji=emoji,
                              style=discord.ButtonStyle.primary)

        async def run(interaction: discord.Interaction) -> None:
            if self.used:
                await _say(interaction, f"⚠️ {render('nb_used', self.ctx.lang)}")
                return
            self.used = True
            for item in self.children:
                if hasattr(item, "disabled"):
                    item.disabled = True        # type: ignore[attr-defined]
            self.stop()
            await cb(interaction)
            message = getattr(interaction, "message", None)
            if message is not None:
                try:
                    await message.edit(view=self)
                except discord.HTTPException:
                    log.warning("Could not disable a next-step button")
        b.callback = run  # type: ignore[assignment]
        self.add_item(b)
        return b


class WoundNextView(_OnceView):
    """N3: after an applied /pulp wound that calls for a CON roll: "Roll CON" and "Stay conscious (Luck)" (the
    /pulp conscious action for round 1, keyed to the wound so it is charged once)."""

    def __init__(self, ctx: Ctx, key: str):
        super().__init__(ctx)
        self.key = key
        self.con_button = self.button("nb_btn_con", "🎲", self._con)
        self.conscious_button = self.button("nb_btn_conscious", "💪", self._conscious)

    async def _con(self, interaction: discord.Interaction) -> None:
        await post_check(interaction, self.ctx.db_path, "CON", self.ctx.lang)

    async def _conscious(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.pulp_views import start_spend
        await start_spend(interaction, self.ctx, "stay_conscious", round_number=1,
                          request_key=f"nb_conscious:{self.key}")


class SanityRollView(_OnceView):
    """N4: after Avoiding Certain Death, "Roll Sanity" for that player (an ordinary SAN check)."""

    def __init__(self, ctx: Ctx):
        super().__init__(ctx)
        self.san_button = self.button("nb_btn_san", "🧠", self._san)

    async def _san(self, interaction: discord.Interaction) -> None:
        await post_check(interaction, self.ctx.db_path, "SAN", self.ctx.lang)


async def tell_luck_unseen(interaction: discord.Interaction, roll, who: str, lang: str) -> None:
    """N6: the public roll message could not be edited after Luck changed the roll: a short correction in the channel;
    when that fails too, the player is told the table did not get it."""
    text = render("nb_luck_correction", lang, who=who, id=roll.id, subject=roll.subject_label,
                  natural=f"{roll.natural:02d}", effective=f"{roll.effective:02d}",
                  level=render(f"lvl_{roll.effective_level.name}", lang))
    try:
        await interaction.followup.send(text[:2000], allowed_mentions=discord.AllowedMentions.none())
        return
    except discord.HTTPException:
        log.warning("Could not post the Luck correction for roll %s", roll.id)
    try:
        await interaction.followup.send(f"{render('nb_luck_correction_failed', lang)}", ephemeral=True)
    except discord.HTTPException:
        log.warning("Could not tell the player the Luck correction was not posted")


__all__ = ["PsychicAmountModal", "SanityRollView", "WoundNextView", "fumble_cost", "offer_fumble", "offer_heal",
           "offer_psychic", "payment_text", "post_check", "press_fumble", "press_heal", "press_psychic",
           "psychic_label", "result_lines", "tell_luck_unseen"]
