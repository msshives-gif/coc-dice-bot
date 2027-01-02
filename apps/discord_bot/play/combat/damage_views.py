"""Roll damage from a check or a stray shot and build the damage post's controls."""
from __future__ import annotations

from contextlib import nullcontext
from typing import Optional, Sequence, Tuple
from types import SimpleNamespace

import discord

from engine.discord.post_views import drop_buttons
from engine.discord import contests, delivery, replies
from apps.discord_bot.posts.questions import QuestionView, QuestionModal
from apps.discord_bot.play.combat.combat_result import heavy_hitter_line
from apps.discord_bot.play.combat.combat_views import DAMAGE_WINDOW, DamageView, luck_on
from apps.discord_bot.play.combat.damage_text import weapon_label, damage_text, per_lang
from cocbot import combat as C
from cocbot.combat_damage import NPC_KEY, STRAY_KEY, _check_npc, _number_roll, _pick, damage_choices, roll_damage
from cocbot.rolls.outcome import outcome
from engine.errors import CharacterError, InvalidState, NotFound
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.text.i18n import Msg, label, render
from cocbot.pulp.runs import set_stray
from cocbot.rolls.service import RollService
from cocbot.rolls.improvement import offer


def add_damage_buttons(view, roll, lang: str, choices: Sequence[Tuple[str, str]]) -> None:
    """The roll's one damage button, for the weapon picked before the roll, on its view (roll_views'
    RollActionsView, OpposedDamageView). Insane accuracy's stray shot (STRAY_KEY) has its own label."""
    for key, name in list(choices)[:1]:
        title = {STRAY_KEY: "b16t_btn_stray", NPC_KEY: "fx18x_npc_button"}.get(key, "cb_btn_damage")
        text = label(title, lang, 80, weapon=weapon_label(name, lang)[:60])
        if key == NPC_KEY and roll.campaign_id:
            from apps.discord_bot.play.rolls.comparisons import judge_button
            text = judge_button(title, lang, True)
        b = discord.ui.Button(label=text,
                              emoji="🎯" if key == STRAY_KEY else "💥", style=discord.ButtonStyle.danger)
        b.callback = _press(view, key)  # type: ignore[assignment]
        view.add_item(b)
        view.damage_buttons.append(b)


def _press(parent, key: str):
    async def cb(interaction: discord.Interaction) -> None:
        if key == NPC_KEY:
            await press_damage(parent, interaction, key)
            return
        with get_conn(parent.db_path) as conn:
            roll = RollService(conn)._get(parent.roll_id)
        if roll is not None and _number_roll(roll) and str(interaction.user.id) == str(roll.user_id):
            # a Keeper's number roll: the attacker's damage bonus first (blank: none)
            await interaction.response.send_modal(BonusModal(parent, key, replies.language(parent.db_path, interaction)))
            return
        await press_damage(parent, interaction, key)
    return cb


def damage_form(form, parent, kind, key=None):
    with get_conn(parent.db_path) as conn:
        roll = RollService(conn)._get(parent.roll_id)
    form.ask(parent.db_path, kind, "keeper" if kind == "npc" else "either", roll=roll.id,
             campaign=roll.campaign_id, investigator=roll.investigator_id, user=roll.user_id,
             data=dict(key=key, opposed=getattr(parent, "opposed", False), version=roll.state_version))


class NpcDamageModal(QuestionModal):
    LABELS = True  # holds checkboxes, which only a Label can carry
    def __init__(self, parent, lang):
        super().__init__(title=label("fx18x_npc_button", lang, 45))
        self.parent = parent
        damage_form(self, parent, "npc")
        self.formula = self.add_text(label("fx18x_dice", lang, 45), required=True, max_length=200,
                                     placeholder=label("fx18x_example", lang, 100),
                                     description=label("hint_npc_damage_formula", lang, 100))
        if not hasattr(discord.ui, "Checkbox"):  # discord.py 2.6
            self.impales, self.last_bonus = [
                self.add_text(label(key, lang, 45), max_length=1, placeholder=label("fx18x_mark", lang, 100))
                for key in ("fx18x_impales", "fx18x_bonus")]
            return
        self.impales = discord.ui.Checkbox()
        self.last_bonus = discord.ui.Checkbox()
        for key, item in (("fx18x_impales", self.impales), ("fx18x_bonus", self.last_bonus)):
            self.add_item(discord.ui.Label(text=label(key, lang, 45), component=item))

    async def on_submit(self, interaction):
        flags = (self.impales.value, self.last_bonus.value)
        if any(v not in (True, False, "x", "X", "✓", None, "") for v in flags):
            await replies.private(interaction, render("fx18x_mark", replies.language(self.parent.db_path, interaction)))
            return
        await press_damage(self.parent, interaction, NPC_KEY,
                           question=self, npc=(self.formula.value.strip(), bool(self.impales.value), bool(self.last_bonus.value)))


class BonusModal(QuestionModal):
    """The damage bonus of the non-player character a Keeper's number roll attacked with (blank:
    none), then the damage is rolled."""

    def __init__(self, parent, key: str, lang: str):
        super().__init__(title=label("b15w_db_title", lang, 45))
        self.parent, self.key, self.lang = parent, key, lang
        self.bonus = self.add_text(label("b15w_db_field", lang, 45), max_length=8,
                                   placeholder=label("b15w_db_ph", lang, 100))
        damage_form(self, parent, "bonus", key)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        text = str(self.bonus.value or "").strip()
        if text and C.db_terms(text, "full") is None:
            await replies.reply_error(interaction, InvalidState(Msg("b15w_db_bad", text=text[:20])), self.parent.db_path)
            return
        await press_damage(self.parent, interaction, self.key, bonus=text, question=self)


# --- pressing Roll damage -----------------------------------------------------------------------------------------

def _check_comparison(tx, roll, interaction):
    from apps.discord_bot.play.rolls.comparisons import current_control, guard
    if roll and roll.opposed_of:
        first = RollService(tx)._get(roll.opposed_of)
        if not current_control(tx, first, getattr(interaction, "message", None), damage=True):
            raise InvalidState(Msg("opposed_closed"))
        guard(tx, first)


def already_rolled(path, dmg, lang):
    return render("cb_already", lang) + "\n" + damage_text(dmg, lang, luck=False, db_path=path)


def damage_receipt(tx, path, roll, lang):
    """The caller has checked the actor, channel and roll. Look up only this attack's weapon."""
    from cocbot.combat_damage import PICK_KEY
    for key in (PICK_KEY, NPC_KEY):
        if dmg := C.damage_by_key(tx, f"dmg:{roll.id}:{key}"):
            return already_rolled(path, dmg, lang)


async def press_damage(parent, interaction: discord.Interaction, key: str, bonus: Optional[str] = None, npc=None, question=None) -> None:
    lang = replies.language(parent.db_path, interaction)
    try:
        opposed = getattr(parent, "opposed", False)
        if key == NPC_KEY and npc is None:
            with get_conn(parent.db_path) as conn:
                roll = RollService(conn)._get(parent.roll_id)
                _check_npc(conn, roll, interaction.user.id)
                if opposed:
                    _check_comparison(conn, roll, interaction)
                rolled = C.damage_rolled(conn, parent.roll_id)
            if not rolled:
                await interaction.response.send_modal(NpcDamageModal(parent, lang))
                return
        source = question.answering(interaction, key) if question else get_conn(parent.db_path)
        with source as conn, (one_tx(conn) if opposed and not question else nullcontext(conn)) as tx:
            if opposed:
                side = RollService(tx)._get(parent.roll_id)
                if key == NPC_KEY:
                    # A held form can lose its winner. Give the Keeper the specific reason first.
                    _check_npc(tx, side, interaction.user.id)
                _check_comparison(tx, side, interaction)
            dmg, new = roll_damage(tx, interaction.user.id, parent.roll_id, key, opposed, bonus, npc)
            attack = RollService(tx)._get(parent.roll_id)
            private = attack.private
    except NotFound:
        await replies.private(interaction, f"⚠️ {render('cb_not_roller', lang)}")
        return
    except CharacterError as e:
        await replies.reply_error(interaction, e, parent.db_path)
        return
    if not new:
        await replies.private(interaction, already_rolled(parent.db_path, dmg, lang))
        return
    if dmg.hits:
        totals = ", ".join(str(hit["total"]) for hit in dmg.hits)
        delivery.record(interaction).outcome = Msg("recovery_damage", total=totals)

    async def post():
        view = damage_view(parent.db_path, dmg, lang, private)
        text = damage_text(dmg, lang, luck=luck_on(view), db_path=parent.db_path)
        kw = {"allowed_mentions": discord.AllowedMentions.none()}
        if private:
            await replies.private(interaction, text, view, track=True, **kw)
        else:
            async def send(part, **options):
                if opposed:
                    contests.check_destination(parent.db_path, interaction.channel_id)
                return await replies.sender(interaction)(part, **options)

            from engine.table import pings
            owners = (attack.user_id,) if attack.investigator_id and not dmg.detail.get("npc") else ()
            await replies.send_parts(send, send, text, view, ephemeral=False, ping_it=interaction,
                                     notify=pings.recipients(interaction.user.id, waiting=owners), **kw)
    await replies.committed(interaction, post(), number=parent.roll_id, path=parent.db_path)


# --- the damage post's buttons ------------------------------------------------------------------------------------

def damage_view(db_path: str, d: C.Damage, lang: str, private: bool = False) -> Optional["DamageView"]:
    """Armour and Apply to... for a campaign's Keepers (a roll in a campaign, with damage to act on); on automatic
    fire also the improvement tick of the first volley that earns one. None when there is nothing to press."""
    tick = None
    if d.detail.get("auto") or d.detail.get("shots"):     # several shots, as a volley
        tick = _tick_roll(db_path, d)
    pending = any(v.get("waiting") for v in d.detail.get("volleys", ()))
    keeper = d.campaign_id is not None and bool(d.hits) and not private and not pending
    more = None                 # Luck on a shot or a volley, the Pulp jam offer (public posts)
    if (d.detail.get("auto") or d.detail.get("shots")) and not private:
        from apps.discord_bot.play.combat.combat_luck_views import set_buttons
        more = set_buttons(db_path, d, lang)
    stray = None                # Insane accuracy's missed shot in the set
    run_buttons = None
    if d.detail.get("run") and not d.detail["run"].get("left"):
        from apps.discord_bot.play.combat.talent_run_controls import controls
        with get_conn(db_path) as conn:
            run_buttons = controls(conn, RollService(conn)._get(d.roll_id), db_path, lang)
    if d.detail.get("run") and d.weapon_name:
        with get_conn(db_path) as conn:
            stray = set_stray(conn, d)
    if not keeper and tick is None and more is None and stray is None and not run_buttons:
        return None
    view = DamageView(db_path, d.id, lang, keeper=keeper, tick_roll=tick)
    view.drawn_version = int(d.detail.get("luck_version") or 0)     # the set as drawn here
    if more is not None:
        more(view)
    if stray is not None:
        add_stray_button(view, db_path, stray, d.weapon_name, lang)
    if run_buttons:
        run_buttons(view)
    return view


def add_stray_button(view, db_path: str, roll_id: int, weapon: str, lang: str) -> None:
    """A set's post: Roll the stray shot's damage, for the missed roll (roll_damage, STRAY_KEY: who may
    press, the miss as it stands now and once only are decided there, at the press)."""
    holder = SimpleNamespace(db_path=db_path, roll_id=int(roll_id), opposed=False)
    b = discord.ui.Button(label=label("b16t_btn_stray", lang, 80, weapon=weapon_label(weapon, lang)[:60]),
                          emoji="🎯", style=discord.ButtonStyle.danger)

    async def cb(interaction: discord.Interaction) -> None:
        await press_damage(holder, interaction, STRAY_KEY)
    b.callback = cb  # type: ignore[assignment]
    view.add_item(b)
    b.custom_id = f"roll:{roll_id}:{b.custom_id}"
    view.stray_button = b


def _tick_roll(db_path: str, d: C.Damage) -> Optional[int]:
    with get_conn(db_path) as conn:
        svc = RollService(conn)
        for v in d.detail.get("volleys") or ():
            if v.get("roll_id") is None:
                continue
            r = svc._get(v["roll_id"])
            if r is not None and not outcome(r).critical_miss and offer(conn, r):
                return r.id
    return None


# --- an opposed roll with a combat skill ---------------------------------------------------------------------------

def opposed_damage_line(conn, winner, lang: str) -> Optional[str]:
    """The line on an opposed roll's comparison when its winner rolled a combat skill of their own
    investigator with "No weapon" picked: no damage is offered. None otherwise."""
    if winner is None or winner.subject_kind != "skill" or winner.investigator_id is None or not outcome(winner).passed \
            or C.family(conn, winner.subject_key) is None:
        return None
    pick = _pick(conn, winner)
    if pick is None or pick.armed:
        return None
    return "\n".join(per_lang(lang, lambda l: [render("b15w_opp_no_weapon", l, name=winner.investigator_name or "?")]))


class OpposedDamageView(QuestionView):
    """The winner's Roll damage button on an opposed roll's comparison (or just below it), as an ordinary combat
    success has it, or the Keeper's damage form for a typed attack."""

    def __init__(self, db_path: str, roll, lang: str, choices: Sequence[Tuple[str, str]]):
        super().__init__(timeout=DAMAGE_WINDOW)
        self.db_path, self.roll_id, self.opposed, self.message = db_path, roll.id, True, None
        self.damage_buttons: list = []
        add_damage_buttons(self, roll, lang, choices)
        self.damage_buttons[0].custom_id = f"opposed_damage:{roll.id}:{self.damage_buttons[0].custom_id}"

    async def on_timeout(self) -> None:
        await drop_buttons(self)


def opposed_damage(conn, db_path: str, out, lang: str) -> Tuple[Optional[str], Optional[OpposedDamageView]]:
    """The winner's attack button (picked weapon or typed NPC damage), or a note when no weapon was picked."""
    winner = out.winner
    choices = damage_choices(conn, winner, opposed=True)
    if not choices:
        return opposed_damage_line(conn, winner, lang), None
    key = "fx17b_escape_damage" if out.possible_escape else "fx_z_opp_damage"
    line = "\n".join(per_lang(lang, lambda l: [render(key, l, name=winner.investigator_name or render("b15w_npc", l))]))
    if choices[0][0] == NPC_KEY and not out.possible_escape:
        line = render("tr1_npc_damage" if winner.campaign_id else "tr1_npc_roller", lang)
    hh = heavy_hitter_line(conn, winner, lang)
    if hh:
        line += "\n" + hh
    return line, OpposedDamageView(db_path, winner, lang, choices)
