"""Weapon damage, armour, range and automatic fire at the table (cocbot.combat; docs/ROLLS.md "Combat").

* the weapon is picked before the roll (apps/discord_bot/weapon_pick_views.py, cocbot.combat_pick). A
  successful Fighting, Firearms, Bow or Throw check made with a weapon (or unarmed) carries one "Roll damage: <weapon>"
  for the roller, as long as the roll's other buttons live; none after "No weapon". A Keeper's number roll made with
  a weapon (/check <number> weapon:) carries it too, asking the attacker's damage bonus first.
* The damage post: every die, the damage bonus where it applies, the total; in a campaign channel "Armour" (a Keeper
  types the armour points, the post is drawn again with what gets through) and "Apply to..." (a Keeper picks a
  participant: each hit, less the armour typed and the participant's own, goes through the campaign's hit-point writer
  as a hit of its own, with the wound states and their buttons).
* /check bullets: automatic fire (auto_fire): each volley a recorded roll, one summary with the damage of every
  bullet that hit, the Armour and Apply buttons acting on each bullet, and the weapon's ammo taken off.

Presentation and the Discord flow only: the rules are in cocbot.combat.
"""
from __future__ import annotations

import json
import logging
from weakref import WeakValueDictionary
from typing import List, Optional, Sequence, Tuple

import discord

from apps.discord_bot import announcer

from apps.discord_bot.questions import Question, QuestionView, QuestionModal

from cocbot import combat as C
from cocbot import weapon_list as WL
from cocbot.campaigns.standing import may_roll_damage, opposed_number as _opposed_number
from apps.discord_bot.appearance import KeeperPicks, ask_appearance
from cocbot.rolls.outcome import outcome
from cocbot.characters.service import CharacterError, InvalidState, NotFound
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label, localize, render
from cocbot.rulesets import PULP
from cocbot.ui.pulp_text import split_message
from cocbot.ui.quick_adjust_text import armour_note

log = logging.getLogger(__name__)

DAMAGE_WINDOW = 30 * 60         # the Armour and Apply buttons, as long as a roll's own buttons
PICK_KEY = "pick"               # the damage key of the weapon picked before the roll
NPC_KEY = "npc"                 # opposed combat only, damage supplied after the comparison
STRAY_KEY = "stray"             # Insane accuracy's missed shot (cocbot.pulp.runs)


def _lang(db_path: str, interaction) -> str:
    from cocbot.preferences import get_language
    with get_conn(db_path) as conn:
        return get_language(conn, interaction.user.id, getattr(interaction, "locale", None))


async def _say(interaction, text: str) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(text[:2000], ephemeral=True)
    else:
        await interaction.response.send_message(text[:2000], ephemeral=True)


def per_lang(lang: str, build) -> List[str]:
    """The lines build(l) makes, in one language, or for "both" each English line followed by its Chinese one when
    they differ (each fragment is rendered in one language, so no line carries both twice)."""
    if lang != "both":
        return build(lang)
    out: List[str] = []
    for en, zh in zip(build("en"), build("zh")):
        out.append(en)
        if zh != en:
            out.append(zh)
    return out


def _err(e: Exception, lang: str) -> str:
    payload = e.args[0] if e.args else str(e)
    return f"⚠️ {localize(payload, lang)}"


# --- what a roll offers -----------------------------------------------------------------------------------------

def _pick(conn, roll):
    """The weapon picked before the roll (cocbot.combat_pick), None when none was asked."""
    from cocbot.combat_pick import of_roll
    return of_roll(conn, roll.id) if roll is not None else None


def _combat_roll(conn, roll, opposed: bool = False) -> Optional[str]:
    """The roll's combat family when it is an investigator's own combat check that damage can follow, else None.
    opposed: the winning side of an opposed roll, whose comparison offers its damage."""
    if roll.subject_kind != "skill" or roll.investigator_id is None or roll.replaced_by is not None \
            or (roll.opposed_of is not None) != opposed:
        return None
    if roll.subject_key in ("artillery", "demolitions") and _pick(conn, roll):
        return roll.subject_key
    return C.family(conn, roll.subject_key)


def _number_roll(roll) -> bool:
    """A plain number roll with no investigator (a Keeper's non-player character), not a side of an opposed roll."""
    return roll.subject_kind == "numeric" and roll.investigator_id is None and roll.opposed_of is None \
        and roll.replaced_by is None


def damage_choices(conn, roll, opposed: bool = False) -> List[Tuple[str, str]]:
    """Damage choices for a weapon hit, an opposed NPC or an Insane Accuracy stray."""
    if roll is not None and not opposed and roll.investigator_id is not None and roll.replaced_by is None:
        from cocbot.pulp.runs import stray_roll       # Insane accuracy's missed shot (P p. 77)
        if stray_roll(conn, roll.id):
            pick = _pick(conn, roll)
            return [(STRAY_KEY, pick.name)] if pick is not None and pick.armed and pick.source != "unarmed" else []
    if roll is None:
        return []
    if opposed and _opposed_number(roll):
        from cocbot.rolls.opposed import answered
        from cocbot.rolls.service import RollService
        out = answered(RollService(conn), roll.opposed_of)
        if (not roll.replaced_by and outcome(roll).passed and out and out.by in ("hit", "fought")
                and out.winner and out.winner.id == roll.id):
            return [(NPC_KEY, "")]
        return []
    if (opposed or not _number_roll(roll)) and _combat_roll(conn, roll, opposed) is None:
        return []
    pick = C.damage_pick(conn, roll)
    if pick is None:
        return []
    return [(PICK_KEY, "" if pick.source == "unarmed" else pick.name)]


def _weapon_label(name: str, lang: str) -> str:
    return name or render("cb_unarmed", lang)


def range_line(conn, roll, lang: str) -> Optional[str]:
    lines = per_lang(lang, lambda l: [_range_line(conn, roll, l)])
    return "\n".join(x for x in lines if x) or None


def _range_line(conn, roll, lang: str) -> Optional[str]:
    """The range a ranged check was asked at, and the base range of the weapon picked."""
    band = C.range_of(conn, roll.id) if roll.subject_kind == "skill" else None
    if band is None:
        return None
    pick = _pick(conn, roll)
    if roll.subject_key == C.THROW_SKILL:               # a Throw by its own entry
        inv = _investigator(conn, int(roll.investigator_id)) if roll.investigator_id is not None else None
        return throw_range_line(band, (inv.characteristics or {}).get("STR") if inv is not None else None,
                                inv.name if inv is not None else "?", lang, weapon=C.thrown_weapon(pick))
    shot = pick is not None and C.spreading_shot(pick.skill or roll.subject_key, pick.damage)
    return _fire_range(band, shot, pick and pick.name, pick and pick.range, bool(pick and pick.long_weapon), lang)


def _fire_range(band: str, shot: bool, weapon: Optional[str], base_range: Optional[str],
                long_weapon: bool, lang: str) -> str:
    """The range decision saved at the roll, shared by single shots, volleys and multiple shots."""
    where = render("cb_base_range_one", lang, weapon=weapon, range=base_range) \
        if weapon and base_range else render("cb_base_range_none", lang)
    line = render("cb_range_line", lang, band=band_label(band, shot, lang), where=where)
    if band != "point_blank":
        return line
    code = "fx18k_point_long" if long_weapon else "fx18k_point_bonus" if weapon else "fx18k_point_unknown"
    return line + "\n" + render(code, lang)


def throw_range_line(band: str, strength, name: str, lang: str, weapon: bool = False) -> str:
    """(Keeper Rulebook p. 77): a Throw's range line: the band as the entry has it, and the distances
    for the thrower's STR (yards; feet for an object over STR/10 pounds). ``weapon``, a thrown
    weapon's attack: the firearm's bands from the base range STR/5 yards (p. 108), and the line says why."""
    got = C.throw_distances(strength)
    if weapon:
        where = render("fx16t_throw_wwhere", lang, name=name, str=strength, base=got[0], far=2 * got[0],
                       vfar=4 * got[0]) if got is not None else render("fx16t_throw_wwhere_none", lang)
        return render("cb_range_line", lang, band=render(f"fx16t_throw_wband_{band}", lang), where=where)
    where = render("b16d_throw_where", lang, name=name, str=strength, base=got[0], far=got[1], heavy=got[2]) \
        if got is not None else render("b16d_throw_where_none", lang)
    return render("cb_range_line", lang, band=render(f"b16d_throw_band_{band}", lang), where=where)


def band_label(band: str, shot: bool, lang: str) -> str:
    """The range band as a post names it; a shotgun's shot at long or very long range keeps its
    difficulty, and says so."""
    if shot and band in ("long", "very_long"):
        return render(f"b16c2_band_shot_{band}", lang)
    return render(f"cb_band_{band}", lang)


def _det_shot(det: dict) -> bool:
    return bool(det.get("spread"))                       # written with the damage


def weapon_line(conn, roll, lang: str) -> Optional[str]:
    """The roll's post names the weapon picked before it (None: none was asked)."""
    pick = _pick(conn, roll)
    if pick is None:
        return None
    if pick.source == "none":
        return render("b15w_post_none", lang)
    if pick.source == "unarmed":
        return render("b15w_post_unarmed", lang)
    line = render("b15w_post_list" if pick.source == "list" else "b15w_post_sheet", lang, weapon=pick.name)
    entry = WL.get(pick.list_id) if pick.list_id else WL.matching(pick.skill, pick.name)
    return "\n".join([line, *WL.conditions(entry, lang)])


def result_lines(conn, roll, lang: str, runs: bool = True) -> List[str]:
    """Lines on the roll's post: the weapon picked, its range, a malfunction or a chainsaw's fumble, Heavy Hitter.
    ``runs``, a talent's die across rolls (an opposed comparison shows it below its outcome)."""
    out: List[str] = []
    for line in (weapon_line(conn, roll, lang), range_line(conn, roll, lang)):
        if line:
            out.append(line)
    from cocbot.combat_ammo import lines as ammo_lines  # the round taken at the roll
    out += ammo_lines(conn, roll, lang)
    choices = damage_choices(conn, roll)
    if choices and C.range_of(conn, roll.id) is None:
        pick = _pick(conn, roll)
        if pick and C.spreading_shot(pick.skill or roll.subject_key, pick.damage):
            out.append(render("tr1_shot_band", lang))
    malf = outcome(roll).malfunction
    saw = chainsaw_line(conn, roll, lang)
    if malf is not None:                                 # a malfunction, said once on the roll
        pick = _pick(conn, roll)
        key = "fx17z_dud" if pick and pick.skill in (C.THROW_SKILL, "demolitions") else "sw_c_malf_roll"
        line = render(key, lang, natural=f"{roll.natural:02d}", weapon=malf[0], number=malf[1])
        if pick and C.family(conn, pick.skill or roll.subject_key) == C.FIREARM:
            # The pick is a snapshot. A later reload must not change this receipt.
            ammo = C.plain_ammo(pick.ammo) if pick.source == "sheet" else None
            if ammo is not None:
                line += " " + render("tr1_malf_ammo_one" if ammo == 1 else "tr1_malf_ammo", lang, ammo=ammo)
            from apps.discord_bot.pulp_next import offer_fumble
            if offer_fumble(conn, roll):
                out.append(render("tr1_malf_luck", lang))
        out.insert(0, line)
        clear = jam_line(C.family(conn, pick.skill or roll.subject_key) if pick is not None else None,
                         pick.name if pick is not None else "", lang)
        if clear:                                        # what clearing it takes
            out.append(clear)
    elif saw is not None:
        out.append(saw)
    from cocbot.combat_skill import why_line            # the skill a fire mode uses, and why
    why = why_line(conn, roll, lang)
    if why:
        out.append(why)
    from cocbot.combat_dual import line as dual_line    # the option's die and fumble band
    dual = dual_line(conn, roll, lang)
    if dual:
        out.append(dual)
    hh = heavy_hitter_line(conn, roll, lang) if choices else None
    if hh:
        out.append(hh)
    if runs:
        from cocbot.pulp.runs import lines as run_lines     # a talent's die across rolls, and its end
        out += run_lines(conn, roll, lang)
    return out


def jam_line(fam: Optional[str], name: str, lang: str) -> Optional[str]:
    """The line a malfunction's post adds, in our words: for a firearm what clearing it takes (Keeper
    Rulebook p. 118: a dud round on some guns, a jam on others), for a chainsaw its stall (p. 406); None for any other
    weapon. Nothing is tracked: the next attack fires as the player rolls it."""
    if fam == C.FIREARM:
        return render("b16c2_jam_clear", lang)
    if C.is_chainsaw(name):
        return render("b16c2_saw_stall", lang)
    return None


def chainsaw_line(conn, roll, lang: str) -> Optional[str]:
    """(Keeper Rulebook p. 406, Pulp Cthulhu p. 262): a roll made with a chainsaw
    (the weapon picked before it) that fumbled in the doubled range: what the fumble does, for the Keeper to apply. None
    otherwise."""
    if roll is None or roll.replaced_by is not None:
        return None
    pick = _pick(conn, roll)
    if pick is None or not C.is_chainsaw(pick.name):
        return None
    from cocbot.rolls.rules import threshold
    rules = roll.rules.to_check_rules()
    basis = threshold(int(roll.target), roll.difficulty)
    if not outcome(roll).fumble:
        return None
    return render("cs_c_saw_fumble", lang, name=roll.investigator_name or "?", weapon=pick.name,
                  low=C.chainsaw_fumble_min(basis, rules))


def heavy_hitter_line(conn, roll, lang: str) -> Optional[str]:
    """(Pulp Cthulhu p. 25): a melee hit by a hero who holds Heavy Hitter, the talent acting on
    the roll: the line saying it is paid before Roll damage (with its command), while it is not paid yet. None else."""
    if roll is None or roll.investigator_id is None or C.family(conn, roll.subject_key) != C.MELEE:
        return None
    inv = _investigator(conn, int(roll.investigator_id))
    if inv is None or C.HH_KEY not in tuple(inv.talents or ()):
        return None
    if C.talent_off(conn, inv, roll.rules.ruleset, C.HH_KEY, roll.created_at) is not None:
        return None
    if _heavy_hitter_paid(conn, roll) is not None:
        return None
    from cocbot.pulp import data
    t = data.talent(C.HH_KEY)
    return render("cs_c_hh_hint", lang, name=roll.investigator_name or "?", cost=getattr(t, "luck_cost", 10) or 10)


def add_damage_buttons(view, db_path: str, roll, lang: str, choices: Sequence[Tuple[str, str]]) -> None:
    """The roll's one damage button, for the weapon picked before the roll, on its view (roll_views'
    LuckButtonView, OpposedDamageView). Insane accuracy's stray shot (STRAY_KEY) has its own label."""
    for key, name in list(choices)[:1]:
        title = {STRAY_KEY: "b16t_btn_stray", NPC_KEY: "fx18x_npc_button"}.get(key, "cb_btn_damage")
        text = label(title, lang, 80, weapon=_weapon_label(name, lang)[:60])
        if key == NPC_KEY and roll.campaign_id:
            from apps.discord_bot.opposed_views import judge_button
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
            from cocbot.rolls.service import RollService
            roll = RollService(conn)._get(parent.roll_id)
        if roll is not None and _number_roll(roll) and str(interaction.user.id) == str(roll.user_id):
            # a Keeper's number roll: the attacker's damage bonus first (blank: none)
            await interaction.response.send_modal(BonusModal(parent, key, _lang(parent.db_path, interaction)))
            return
        await press_damage(parent, interaction, key)
    return cb


def _check_npc(conn, roll, actor):
    if roll is None or not _opposed_number(roll) or not may_roll_damage(conn, roll, actor):
        raise InvalidState(Msg("fx18x_npc_keeper"))
    damage_gate(conn, roll)
    if not damage_choices(conn, roll, opposed=True):
        raise InvalidState(_not_winner(conn, roll))


def damage_form(form, parent, kind, key=None):
    from cocbot.rolls.service import RollService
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
            await _say(interaction, render("fx18x_mark", _lang(self.parent.db_path, interaction)))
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
            await _say(interaction, f"⚠️ {render('b15w_db_bad', self.lang, text=text[:20])}")
            return
        await press_damage(self.parent, interaction, self.key, bonus=text, question=self)


# --- rolling damage -----------------------------------------------------------------------------------------------

def _investigator(conn, investigator_id: int):
    from cocbot.db import repo_investigators
    return repo_investigators.get(conn, investigator_id)


def roll_damage(conn, user_id: object, roll_id: int, key: str, opposed: bool = False,
                bonus: Optional[str] = None, npc=None) -> Tuple[C.Damage, bool]:
    """Return the damage row and whether this call rolled it, once per attack.

    Use the weapon saved at the attack or the Keeper's dice for an opposed NPC hit.
    The attack already spent its round. A numeric attack uses the typed bonus, if any,
    and belongs to the channel's campaign when the roller is its Keeper.
    """
    from cocbot.pulp.one_tx import one_tx
    from cocbot.rolls.service import RollService
    with one_tx(conn) as conn:
        roll = RollService(conn)._get(int(roll_id))
        if key == NPC_KEY:
            _check_npc(conn, roll, user_id)
        elif roll is None or not may_roll_damage(conn, roll, user_id):
            raise NotFound(Msg("cb_not_roller"))
        else:
            damage_gate(conn, roll)
        owner = roll.user_id                    # the damage stays the player's (Luck on it is theirs)
        rkey = f"dmg:{roll.id}:{key}"
        done = C.damage_by_key(conn, rkey)
        if done is not None:
            return done, False
        if opposed and key != NPC_KEY:                   # the side that wins now (after a Keeper's swap)
            from cocbot.rolls.opposed import answered
            now = answered(RollService(conn), int(roll.opposed_of))
            if now is None or now.winner is None or int(now.winner.id) != int(roll.id):
                raise InvalidState(_not_winner(conn, roll, now))
        if C.before_picks(conn, roll):                  # posted before weapons were picked
            raise InvalidState(Msg("fx15w_old_roll"))
        if key == NPC_KEY:
            if npc is None:
                raise InvalidState(Msg("b15w_damage_gone"))
            detail = _npc_detail(conn, roll, *npc)
            name = render("fx18x_attack", "en")
        elif key not in dict(damage_choices(conn, roll, opposed)):
            if opposed and not C.side_wins(conn, roll):  # the tie was broken with Luck
                raise InvalidState(_not_winner(conn, roll))
            raise InvalidState(Msg("b15w_damage_gone"))
        else:
            detail, name, _ = _damage_detail(conn, roll, opposed, bonus, stray=key == STRAY_KEY)
        # the round came off at the roll (cocbot.combat_ammo); the damage takes nothing more
        return C.store_damage(conn, rkey, roll.id, owner, _damage_campaign(conn, roll, owner),
                              roll.investigator_id, name, detail, commit=False)


def damage_gate(conn, roll) -> None:
    """The campaign gate of a damage press, refused in words (InvalidState). A
    Keeper's number roll whose damage is its campaign's (_damage_campaign) is refused once that campaign has ended, as
    every other damage press is."""
    from cocbot.campaigns.standing import require_active, require_roll
    require_roll(conn, roll)
    if _opposed_number(roll):
        require_active(conn, roll.campaign_id)
    if _number_roll(roll) and roll.campaign_id is not None:
        camp = _damage_campaign(conn, roll, roll.user_id)
        if camp is not None:
            require_active(conn, camp)


def _damage_campaign(conn, roll, user_id: object) -> Optional[int]:
    """The campaign a damage post acts in: the roll's campaign roll; a Keeper's number roll
    in the channel of a campaign the roller keeps."""
    from cocbot.campaigns.standing import roll_campaign
    if _opposed_number(roll):
        return roll.campaign_id
    camp = roll_campaign(roll)
    if camp is None and _number_roll(roll) and roll.campaign_id is not None:
        from cocbot.campaigns.service import KEEPER_ROLES, CampaignService
        if CampaignService(conn).role_of(roll.campaign_id, user_id) in KEEPER_ROLES:
            camp = int(roll.campaign_id)
    return camp


def _not_winner(conn, roll, now=None) -> Msg:
    """Why this side of an opposed roll no longer wins, as it is true: the other side spent Luck and won a tie
    of two Extreme successes (sw_d_not_winner), or a Keeper said the other side attacked (fx12c_not_winner)."""
    if now is None and roll.opposed_of is not None:
        from cocbot.rolls.opposed import answered
        from cocbot.rolls.service import RollService
        now = answered(RollService(conn), int(roll.opposed_of))
    if now is not None and now.winner is not None and outcome(now.winner).lowered_to_one \
            and outcome(now.first).level == outcome(now.second).level:
        return Msg("sw_d_not_winner")                   # the tie of two Extremes bought down to 01
    spent = [r for r in (now.first, now.second) if r.luck_spent] if now is not None else []
    if spent:                                           # an ordinary spend judged it again
        return Msg("fx15l_not_winner_luck", ids=", ".join(f"#{r.id}" for r in spent),
                   who=", ".join(r.investigator_name or "?" for r in spent))
    if now is not None and C.attacker_swapped(conn, now.first.id):
        return Msg("fx12c_not_winner")
    return Msg("fx13c_not_winner")


def _npc_detail(conn, roll, formula, impales, last_bonus):
    """Use /roll's grammar and limits. The Keeper identifies the bonus so an impale repeats only weapon terms."""
    from cocbot.rolls import expression
    try:
        parsed = expression.parse(formula)
    except expression.ExpressionError as e:
        if e.msg.code == "rd_invalid":
            raise InvalidState(Msg("fx18x_invalid")) from e
        raise InvalidState(e.msg) from e
    if expression.needs_damage_bonus(parsed) or (last_bonus and len(parsed) < 2):
        raise InvalidState(Msg("fx18x_bonus_error"))
    terms = [C.Term(t.sign, "num" if t.kind == "number" else t.kind, t.count, t.sides, t.value) for t in parsed]
    bonus = [terms.pop()] if last_bonus else []
    detail = {"npc": True, "typed_attack": True, "formula": formula, "impales": impales, "notes": []}
    extreme = _opposed_extreme(conn, roll, outcome(roll).extreme, detail)
    kind = (C.IMPALE if impales else C.MAXIMUM) if extreme else C.NORMAL
    detail["hits"] = [C.roll_hit(terms, bonus, kind)]
    return detail


def _opposed_extreme(conn, roll, extreme, detail):
    """K p. 103 and P p. 78. The same judgement for a sheet weapon and a typed NPC attack."""
    from cocbot.pulp.runs import failed_dodge
    from cocbot.rolls.opposed import answered
    from cocbot.rolls.service import RollService
    out = answered(RollService(conn), roll.opposed_of)
    if out is None or out.combat not in ("dodge", "fight_back"):
        return extreme
    if out.attacker_id == roll.id:
        detail["opposed_attack"] = True
        defender = out.second if out.first.id == roll.id else out.first
        if out.combat == "dodge" and failed_dodge(conn, defender.id):
            detail["notes"].append("htth")
            return True
    elif extreme and out.combat == "fight_back":
        detail["notes"].append("fought_back")
        return False
    return extreme


def _damage_detail(conn, roll, opposed: bool, bonus_text: Optional[str] = None, stray: bool = False):
    """(the damage row's detail, the weapon's name, the sheet weapon as the sheet holds it now or None) for the weapon
    picked before the roll. Pulp Cthulhu pp. 77-78: ``stray``, Insane accuracy's
    missed shot, and an attack whose Dodge ended Insanely hard to hit, deal damage as for an Extreme success."""
    from cocbot.combat_pick import live_weapon
    pick = _pick(conn, roll)
    fam = C.family(conn, pick.skill or roll.subject_key)
    weapon = pick.weapon()
    if weapon is None:                                   # unarmed
        name, formula, setting = "", C.UNARMED, 0
    else:
        name, formula, setting = weapon.name, weapon.damage or "", weapon.impales
    band = C.range_of(conn, roll.id)
    extreme = outcome(roll).extreme
    npc = _number_roll(roll)
    detail = {"formula": formula, "family": fam, "band": band, "extreme": extreme, "skill": roll.subject_label,
              "hero": roll.investigator_name or "", "notes": [], "pick": pick.source}
    radius = WL.blast_radius(WL.get(pick.list_id) if pick.list_id else WL.matching(pick.skill, name))
    if radius:
        detail["blast_yards"] = radius
    elif WL.unknown_blast(pick.skill, name):
        detail["unknown_blast"] = True
    if npc:
        detail["npc"] = True
    if opposed:
        extreme = _opposed_extreme(conn, roll, extreme, detail)
    if C.spreading_shot(pick.skill or roll.subject_key, formula):
        detail["spread"] = True                          # a shotgun's shot (no Extreme was needed)
    elif extreme and band == "very_long" and roll.natural != 1:
        extreme = False
        detail["notes"].append("very_long")
    if stray:                                            # the missed shot hits something unwanted
        extreme = True
        detail["notes"].append("stray")
    imp, imp_src, imp_row = C.impales_why(fam, pick.skill or roll.subject_key, name, setting, formula,
                                         ruleset=roll.rules.ruleset)
    if weapon is None:
        imp_src = "unarmed"
    detail["impales"] = imp
    detail["imp_src"] = imp_src
    if imp_row is not None:
        detail["imp_name"] = [imp_row["match"], imp_row["match_zh"]]
    live = live_weapon(conn, roll.investigator_id, pick)
    alts = C.parse_formula(formula)
    if alts is None:
        detail["unreadable"] = True
        detail["hits"] = []
        return detail, name, live
    terms, idx = C.band_formula(alts, band)
    if len(alts) > 1:
        detail["notes"].append(f"alt:{idx}")
    inv = _investigator(conn, roll.investigator_id) if roll.investigator_id is not None else None
    share, share_src = C.share_why(fam, terms, name, weapon.db_share if weapon is not None else None,
                                    skill=pick.skill or roll.subject_key)
    if npc:                                              # the damage bonus the Keeper typed (blank: none)
        typed = (bonus_text or "").strip()
        bonus = C.db_terms(typed, share) if typed else []
        detail["npc_db"] = typed
    else:
        bonus = C.db_terms(inv.derived().damage_bonus if inv is not None else None, share)
    detail["share"] = share
    detail["share_src"] = share_src
    row = C.weapon_default(name) if share_src == "name" else None
    if row is not None:
        detail["share_name"] = [row["match"], row["match_zh"]]
    if share == "none" and fam == C.FIREARM and any(t.kind in ("db", "hdb") for t in terms):
        detail["notes"].append("firearm_db")
    kind = (C.IMPALE if imp else C.MAXIMUM) if extreme else C.NORMAL
    if stray:                                            # p. 77 names the impale for the stray shot
        kind = C.IMPALE
        detail["impales"] = True
        detail.pop("imp_src", None)                      # its note says why (b16t_note_stray), not the weapon's row
        detail.pop("imp_name", None)
    detail["used"] = C.formula_text(terms)
    extra, brutal = None, False
    if fam == C.MELEE and inv is not None:               # Heavy Hitter and Insane brutality (P pp. 25, 78)
        held = tuple(inv.talents or ())
        paid = _heavy_hitter_paid(conn, roll) if C.HH_KEY in held else None
        hh_off = C.talent_off(conn, inv, roll.rules.ruleset, C.HH_KEY, roll.created_at)
        if paid is not None and hh_off is None:
            extra = C.heavy_hitter_die(terms)
            detail["hh_event"] = paid
            detail["hh_die"] = C.term_text(extra) if extra is not None else None
        elif C.HH_KEY in held:                           # the post says whether Heavy Hitter was used
            detail["hh_unused"] = hh_off or "unpaid"
        brutal = "insane_brutality" in held
        why = C.talent_off(conn, inv, roll.rules.ruleset, "insane_brutality", roll.created_at)
        if brutal and why is not None:                   # left out, and said why
            brutal, detail["brutal_off"] = False, why
    if brutal:
        kept, other = C.brutal_hit(terms, bonus, kind, extra)
        detail["hits"] = [kept]
        detail["brutal"] = other
    else:
        detail["hits"] = [C.roll_hit(terms, bonus, kind, extra)]
    return detail, name, live


def _heavy_hitter_paid(conn, roll) -> Optional[int]:
    """(Pulp Cthulhu p. 25): the hero's Heavy Hitter payment (`/pulp talent_luck`) tied to this attack
    (to it or to a roll of its chain: cocbot.combat.heavy_hitter_target chose it at the payment): its pulp_events id,
    else None."""
    from cocbot.pulp.roll_talents import chain
    paid = C.hh_paid_rolls(conn, int(roll.investigator_id))
    return next((paid[r] for r in chain(conn, int(roll.id)) if r in paid), None)


# --- the text of a damage post ------------------------------------------------------------------------------------

def _part_text(p: dict, lang: str) -> str:
    if p["how"] == "num":
        body = str(abs(p["v"]))
    elif p["how"] == "max":
        body = render("cb_part_max", lang, expr=p["expr"], v=abs(p["v"]))
    elif p["how"] == "min":
        body = render("cb_part_least", lang, expr=p["expr"], v=abs(p["v"]))
    else:
        body = f"{p['expr']} [{', '.join(map(str, p['dice']))}]"
    if p["k"] == "hh":                                   # Heavy Hitter's die
        return f"{render('sw_d_hh_part', lang)} {body}"
    return f"{render('cb_db', lang)} {body}" if p["k"] == "db" else body


def hit_text(hit: dict, lang: str) -> str:
    out = ""
    for i, p in enumerate(hit["parts"]):
        t = _part_text(p, lang)
        if i == 0:
            out = ("-" if p["neg"] else "") + t
        else:
            out += (" - " if p["neg"] else " + ") + t
    return render("cb_hit_sum", lang, parts=out, total=hit["total"])


def _armour_tail(total: int, armour: Optional[int], lang: str, own: bool = False) -> str:
    """What gets through the typed armour; own: said to be before the target's own armour (a campaign's post, whose
    Apply takes a participant's sheet armour off too)."""
    if armour is None:
        return ""
    return " " + render("cb_through_own" if own else "cb_through", lang, armour=armour, left=C.through(total, armour))


def _tough_line(d, hits, name, lang):
    """Use each target's own hits and blast share. The receipt includes any sheet armour or resistance."""
    applied = d.detail.get("applied_hits") or {}
    total = armour = before = off = 0
    for key, receipt in hits:
        claim = applied.get(key)
        raw = (d.hits[0]["total"] // claim[3] if d.detail.get("blast_yards")
               else d.hits[int(key) - 1]["total"])
        total += raw
        armour += raw - C.through(raw, claim[2] if claim else d.armour)
        before += receipt[1]
        off += receipt[2]
    code = "sfb_armour" if total - before == armour else "sfb_defences"
    step = render(code, lang, n=total - before) if total != before else ""
    return render("tr1_settled", lang, name=name, total=total, armour=step, off=off, amount=before - off)


def damage_text(d: C.Damage, lang: str, luck: bool = True, *, db_path=None, reverted=None) -> str:
    """The damage post (one weapon's hit, or automatic fire's summary). luck: False when the post
    carries no Spend Luck button (luck_on), so no line sends anyone to one."""
    receipts = d.detail.get("tough") or {}
    names = {}
    if db_path and (receipts or d.applied_to):
        with get_conn(db_path) as conn:
            if reverted is None:  # Receipts have no live view to read History for them.
                d, gone = C.standing_damage(conn, d)
                reverted = gone.values()
                receipts = d.detail.get("tough") or {}
            ids = {v[3] for v in receipts.values()}
            if d.applied_to:
                ids.add(d.applied_to)
            names = {iid: _name_of_conn(conn, iid) for iid in ids}

    def lines(l: str) -> List[str]:
        out = (_auto_lines if d.detail.get("auto") else _shots_lines if d.detail.get("shots") else _damage_lines)(d, l)
        if d.detail.get("weapon_skill") and d.weapon_name:
            out[1:1] = WL.conditions(WL.matching(d.detail["weapon_skill"], d.weapon_name), l)
        if d.detail.get("unknown_blast") or WL.unknown_blast(d.detail.get("weapon_skill"), d.weapon_name or ""):
            out.insert(1, render("fx18f1_unknown_blast", l))
        if d.detail.get("loaded_one"):
            out.append(render("fx17b3_load_fire", l))
        if not luck:
            foot = (render("b15l_auto_foot", l), render("b15l_shots_foot", l))
            out = [x for x in out if x not in foot]
        if (d.investigator_id and d.hits and not d.detail.get("npc")
                and not d.applied_to and not d.detail.get("applied_hits")):
            out.append(render("tr1_foe", l))
        marks = [render("tr1_reverted", l, name=name) for name in reverted or ()]
        if d.applied_to and not d.detail.get("applied_hits"):
            marks.append(render("cb_applied_mark", l, name=names.get(d.applied_to, f"#{d.applied_to}")))
        if marks:
            out.append("_" + " · ".join(marks) + "_")
        for iid, name in names.items():
            hits = [(k, v) for k, v in receipts.items() if v[3] == iid]
            if any(v[2] for _, v in hits):
                out.insert(0, _tough_line(d, hits, name, l))
        return out
    out = per_lang(lang, lines)
    if db_path and d.detail.get("volleys"):
        from apps.discord_bot.improvement_views import missed_ticks
        from cocbot.rolls.service import RollService
        reasons = {}
        with get_conn(db_path) as conn:
            svc = RollService(conn)
            for shot in d.detail["volleys"]:
                if shot.get("roll_id"):
                    roll = svc._get(shot["roll_id"])
                    if roll and not (outcome(roll).malfunction or outcome(roll).waiting):
                        for why in missed_ticks(conn, roll, lang):
                            reasons.setdefault(why, []).append(f"#{roll.id}")
        out.extend(f"{', '.join(ids)} · {why}" for why, ids in reasons.items())
    if d.triggers:
        from cocbot.campaigns.sanity_bouts import trigger_names
        dl = "en" if lang == "both" else lang
        out.append(render("fx17d2_trigger", dl, held=trigger_names(d.triggers, dl)))
    return "\n".join(out)


def luck_on(view) -> bool:
    """The damage post's view carries the Spend Luck button of a set of shots or volleys."""
    b = getattr(view, "set_luck_button", None)
    return view is not None and b is not None and b in view.children


def _damage_weapon(d, lang):
    return render("fx18x_attack", lang) if d.detail.get("typed_attack") else _weapon_label(d.weapon_name, lang)


BLAST_RINGS = {1: "fx18x_full", 2: "fx18x_half", 4: "fx18x_quarter"}


def _blast_lines(d, lang):
    radius, total = d.detail["blast_yards"], d.hits[0]["total"]
    lines = [render("fx18x_rings", lang, near=radius, mid=2 * radius, far=3 * radius,
                    full=total, half=total // 2, quarter=total // 4)]
    receipts = d.detail.get("tough", {})
    for key, (_, name, _, divisor) in d.detail.get("applied_hits", {}).items():
        # Tough Guy may have replaced this hero's hit since Apply. No receipt means nothing got through.
        hit = receipts.get(key)
        code = {"ignore": "fx18f1_ignored", "kill": "fx18g_killed"}.get(d.zero_shares.get(key), "fx18x_taken")
        lines.append(render(code, lang, name=name, share=render(BLAST_RINGS[divisor], lang),
                            raw=total // divisor, amount=hit[1] - hit[2] if hit else 0))
    return lines


def _damage_lines(d: C.Damage, lang: str) -> List[str]:
    det = d.detail
    weapon = _damage_weapon(d, lang)
    hero = render("b15w_npc", lang) if det.get("npc") else (det.get("hero") or "?")
    lines = [render("cb_damage_head", lang, hero=hero, weapon=weapon, formula=det.get("formula") or "—")]
    if det.get("typed_attack"):
        lines[0] = render("tr1_npc_head", lang, formula=det["formula"])
    if det.get("npc") and not det.get("typed_attack"):   # the damage bonus the Keeper typed
        lines.append(render("b15w_npc_db", lang, db=det.get("npc_db") or "—"))
    if det.get("unreadable"):
        lines.append(render("cb_unreadable", lang, formula=det.get("formula") or "—"))
        lines += _ammo_lines(det, d.weapon_name, lang)
        return lines
    hit = d.hits[0]
    if hit["kind"] == C.IMPALE:
        lines.append(render("cb_extreme_impale", lang))
    elif hit["kind"] == C.MAXIMUM:
        lines.append(render("cb_extreme_blunt", lang))
    if d.applied_to and any(v[2] for v in det.get("tough", {}).values()):
        lines.append(hit_text(hit, lang).replace("**", ""))
    else:
        lines.append(hit_text(hit, lang) + _armour_tail(hit["total"], d.armour, lang, own=d.campaign_id is not None))
    if det.get("blast_yards"):
        lines += _blast_lines(d, lang)
    if "hh_event" in det:                                # Heavy Hitter's die, paid with Luck
        lines.append(render("sw_d_hh_line", lang, die=det["hh_die"]) if det.get("hh_die") else
                     render("sw_d_hh_no_die", lang))
    elif det.get("hh_unused") == "unpaid":               # said either way
        lines.append(render("fx13c_hh_unpaid", lang))
    elif det.get("hh_unused"):
        lines.append(render("fx13c_left_out", lang, talent=render("sw_d_hh_part", lang),
                            why=render(f"fx13c_off_{det['hh_unused']}", lang)))
    if det.get("brutal_off"):
        lines.append(render("fx13c_left_out", lang, talent=render("fx13c_brutal_name", lang),
                            why=render(f"fx13c_off_{det['brutal_off']}", lang)))
    if det.get("brutal"):                                # Insane brutality, the higher of two kept
        lines.append(render("sw_d_brutal_line", lang, kept=hit["total"], other=det["brutal"]["total"],
                            sum=hit_text(det["brutal"], lang)))
    lines += _notes(det, lang)
    lines += _ammo_lines(det, d.weapon_name, lang)
    return lines


def _ammo_lines(det: dict, weapon: str, lang: str) -> List[str]:
    """A single shot's round taken off the sheet's count, or the count already at 0."""
    ammo = det.get("ammo")
    if ammo == "taken":                                  # the round went with the roll this one replaced
        return [render("fx12b_ammo_taken", lang, id=det.get("ammo_roll"), weapon=det.get("ammo_weapon") or weapon)]
    if ammo == "empty":
        return [render("sw_c_ammo_empty", lang, weapon=weapon)]
    if isinstance(ammo, list):
        return [render("sw_c_ammo_shot", lang, before=ammo[0], after=ammo[1])]
    return []


def assumed_line(det: dict, lang: str) -> Optional[str]:
    """What the damage assumed, in a few words: "impales: no (shotgun shot) · damage bonus: none (a firearm)"
    (None for a row stored before this line existed)."""
    src = det.get("imp_src")
    if src is None:
        return None
    zh = lang == "zh"
    imp_name = (det.get("imp_name") or ["", ""])[1 if zh else 0]
    gap = "" if zh else " "
    imp = render("sw_c_imp_" + ("yes" if det.get("impales") else "no"), lang) + gap + \
        render("fx18f1_catalogue" if src == "catalogue" else f"sw_c_src_imp_{src}", lang, name=imp_name)
    parts = [imp]
    share = det.get("share")
    if share:
        sname = (det.get("share_name") or ["", ""])[1 if zh else 0]
        src_db = det.get('share_src') or 'family'
        origin = {"sheet": "sw_d_src_db_sheet", "catalogue": "fx18f1_catalogue"}.get(src_db, f"sw_c_src_db_{src_db}")
        parts.append(render(f"sw_c_db_{share}", lang) + gap +
                     render(origin, lang, name=sname,
                            family=render(f"sw_c_fam_{det.get('family') or 'melee'}", lang)))
    return render("sw_c_assumed", lang, parts=" · ".join(parts))


def _notes(det: dict, lang: str) -> List[str]:
    out = []
    share = det.get("share")
    assumed = assumed_line(det, lang)
    if assumed is not None:
        out.append(assumed)
    elif share:
        out.append(render(f"cb_share_{share}", lang))
    if det.get("hits") and det["hits"][0].get("db_unknown"):
        out.append(render("cb_db_unknown", lang))
    extras = C.formula_extras(det.get("formula"))
    if extras and det.get("hits"):                       # "+burn", "+stun": not dice, the Keeper's
        out.append(render("sw_d_note_extras", lang, words=" + ".join(extras)))
    for n in det.get("notes") or ():
        if n == "very_long":
            out.append(render("cb_note_very_long", lang))
        elif n == "fought_back":
            out.append(render("sw_c_note_fought_back", lang))
        elif n in ("stray", "htth"):
            out.append(render(f"b16t_note_{n}", lang))
        elif n == "firearm_db":
            out.append(render("cb_note_firearm_db", lang))
        elif n.startswith("alt:"):
            out.append(render("cb_note_alt", lang, formula=det.get("formula") or "", used=det.get("used") or "",
                              band=band_label(det.get('band') or 'normal', _det_shot(det), lang)))
    if det.get("hits") and det["hits"][0].get("kind") in (C.MAXIMUM, C.IMPALE) and not det.get("opposed_attack") \
            and det.get("family") not in (C.FIREARM, C.BOW):      # a shot is never fought back (K p. 113)
        out.append(render("cb_note_fight_back", lang))
    return out


# --- automatic fire ------------------------------------------------------------------------------------------------

def _crit_range(v: dict) -> str:
    """The critical range a volley that needs a critical was judged by: the campaign's (01, or 01-05)."""
    n = int(v.get("crit") or 1)
    return "01" if n <= 1 else f"01–{n:02d}"


def _luck_tail(v: dict, lang: str) -> str:
    """A shot's or a volley's Luck, after its roll."""
    luck = v.get("luck")
    return " " + render("b15l_row_luck", lang, cost=luck["cost"], effective=f"{luck['effective']:02d}") if luck else ""


def _volley_line(v: dict, lang: str) -> str:
    dice_ = render("cb_volley_penalty", lang, n=-v["bp"]) if v["bp"] < 0 else \
        render("cb_volley_bonus", lang, n=v["bp"]) if v["bp"] > 0 else ""
    head = render("cb_volley_head", lang, n=v["n"], bullets=v["bullets"], dice=dice_,
                  diff=(render("fx12b_diff_critical", lang, range=_crit_range(v)) if v.get("difficulty") == "critical" else
                        render(f"diff_{v['difficulty']}", lang)) if v.get("difficulty") else render("cb_diff_past", lang))
    if v.get("limit"):
        head += " " + render(v["limit"], lang)
    if v.get("not_rolled"):
        return head + " " + render("cb_volley_cannot", lang)
    cands = v.get("candidates") or []
    shown = f"[{', '.join(f'{c:02d}' for c in cands)}] " if len(cands) > 1 else ""
    roll = render("cb_volley_roll", lang, id=v["roll_id"], shown=shown, natural=f"{v['natural']:02d}{_luck_tail(v, lang)}",
                  level=render(f"lvl_{v.get('combat_level', v['level'])}", lang) if not v.get("waiting") else "")
    if v.get("malfunction"):
        return f"{head} {roll} {render('cb_volley_malf', lang)}"
    if v.get("waiting"):
        return f"{head} {roll} {render('fx17b2_pending', lang)}"
    if not v["hits"]:
        if v.get("fumble"):
            return f"{head} {roll} {render('sw_c_volley_fumble', lang)}"
        return f"{head} {roll} {render('cb_volley_miss', lang)}"
    what = render("cb_volley_hits_imp", lang, hits=v["hits"], imp=v["impales"]) if v["impales"] else \
        render("cb_volley_hits", lang, hits=v["hits"])
    return f"{head} {roll} {what}"


def _target_hits(d: C.Damage, numbers: Sequence[int]) -> dict:
    """Keep the declared target of each volley even if Luck changed its hits or their positions."""
    if d.detail.get("targets", 1) == 1:
        return {1: numbers}  # Older single-target posts may predate volley tags on hits.
    targets = {v["n"]: v["target"] for v in d.detail["volleys"]}
    hits, groups = d.hits, {}
    for n in numbers:
        groups.setdefault(targets[hits[n - 1]["volley"]], []).append(n)
    return groups


def _looks_lines(det, lang):
    if not det.get("appearance"):
        return []
    lines = [render("fx18w_looks_set", lang)]
    if det["appearance"] == "personal":
        lines.append(render("fx18w_looks", lang))
    for row in det["volleys"]:
        if row.get("roll_id") and not row.get("hits"):
            lines.append(render("fx18w_looks_cost", lang, id=row["roll_id"]))
    return lines


def _auto_lines(d: C.Damage, lang: str) -> List[str]:
    det = d.detail
    skill = (det.get("skill_names") or {}).get(lang) or det.get("skill") or ""
    multi = det.get("targets", 1) > 1
    lines = [render("fx18a_head" if multi else "cb_auto_head", lang,
                    hero=det.get("hero") or "?", weapon=_weapon_label(d.weapon_name, lang) if
                    d.weapon_name else render("cb_no_weapon_name", lang), bullets=det["bullets"],
                    skill=skill, value=det.get("value") or 0, size=det.get("size") or 0)]
    if multi:
        lines.append(render("fx18a_gaps", lang, targets=det["targets"], yards=det["yards"], wasted=det["wasted"]))
    band = det.get("band")
    if band:                    # as an ordinary ranged check's post: the band and the weapon's base range
        lines.append(_fire_range(band, False, d.weapon_name, det.get("base_range"), det.get("long_weapon", False), lang))
    if det.get("skill_from"):                            # assault rifle or machine pistol
        lines.append(render("b16d_skill_auto", lang, weapon=d.weapon_name, used=skill,
                            own=(det.get("skill_from_names") or {}).get(lang) or det["skill_from"]))
    for v in det["volleys"]:
        prefix = render("fx18a_target", lang, n=v["target"]) + " " if multi else ""
        lines.append(prefix + _volley_line(v, lang))
    lines += _looks_lines(det, lang)

    from cocbot.pulp.runs import set_text
    lines += set_text(det, lang, armed=bool(d.weapon_name))
    lines += _ignored_lines(d, lang)
    if det.get("stopped"):
        lines.append(render("cb_auto_stopped", lang, left=det["stopped"]))
    lines += _jam_lines(d, lang)
    hits = d.hits
    n_hit = det.get("hit_count", len(hits))
    if not n_hit:
        if not any(v.get("waiting") for v in det["volleys"]):
            lines.append(render("cb_auto_no_hits", lang))
    elif det.get("unreadable") or not hits:
        lines.append(render("cb_auto_by_hand", lang, n=n_hit, formula=det.get("formula") or "—"))
    else:
        lines.append(render("cb_auto_damage_head", lang, n=len(hits), formula=det.get("used") or ""))
        armours = hit_armours(d)
        for target, numbers in _target_hits(d, range(1, len(hits) + 1)).items():
            if multi:
                lines.append(render("fx18a_target", lang, n=target))
            for i in numbers:
                h = hits[i - 1]
                tag = render("cb_bullet_impale", lang) if h["kind"] == C.IMPALE else ""
                line = render("cb_bullet", lang, n=i, tag=tag, sum=hit_text(h, lang))
                line += _armour_tail(h["total"], armours[i - 1], lang)
                who = (det.get("applied_hits") or {}).get(str(i))
                if who:
                    line += " · " + render("fx18a_received", lang, name=who[1])
                lines.append(line)
            total = sum(hits[i - 1]["total"] for i in numbers)
            left = sum(C.through(hits[i - 1]["total"], armours[i - 1]) for i in numbers)
            armour = armours[numbers[0] - 1]
            if any(armours[i - 1] != armour for i in numbers):
                lines.append(render("cs_c_total_mixed", lang, total=total, left=left))
            elif armour is None:
                lines.append(render("cb_auto_total", lang, total=total))
            else:
                lines.append(render("cb_auto_total_armour_own" if d.campaign_id is not None else "cb_auto_total_armour",
                                    lang, total=total, armour=armour, left=left))
    imp_line = assumed_line(det, lang)
    if imp_line is not None and n_hit:
        lines.append(imp_line)
    ammo = det.get("ammo")
    if ammo == "hand":
        lines.append(render("cb_ammo_hand", lang, used=det.get("fired", 0)))
    elif ammo == "list":
        lines.append(render("b15a_list_no_count", lang, weapon=d.weapon_name))

    lines.append(render("b15l_auto_foot", lang))
    return lines


def auto_fire_roll(conn, user_id: object, guild_id, channel_id, args, lang: str, request_id: object, *, keeper_picked=False):
    """The volleys of /check bullets as recorded rolls, the damage of every bullet that hit and the ammo taken off, in
    one transaction keyed to the request (a replay returns what it stored). Returns (Damage, plan, new)."""
    from apps.discord_bot.main import specialization_title
    from cocbot.campaigns.checks import plan_check
    from cocbot.pulp.roll_talents import RollTalentService
    import dataclasses
    from cocbot.pulp import runs as RUNS
    key = f"auto:{request_id}"
    done = C.damage_by_key(conn, key) if request_id is not None else None
    plan = plan_check(conn, user_id, guild_id, channel_id, args.target_or_skill, hidden=args.hidden)
    plan = specialization_title(conn, plan, lang)
    if done is not None:
        return done, plan, False
    target = plan.target
    inv = target.investigator
    fam = C.family(conn, target.key) if target.kind == "skill" else None
    if inv is None or fam != C.FIREARM:
        raise InvalidState(Msg("cb_auto_not_firearm"))
    from apps.discord_bot.roll_views import args_pick
    pick = args_pick(conn, plan, args, lang)             # the weapon picked before the volleys
    weapon = pick.weapon() if pick is not None else None
    if (weapon is None and target.key not in C.AUTO_SKILLS) or \
            (weapon is not None and not C.automatic(weapon.skill_key, weapon.attacks)):
        from cocbot.i18n import skill_names                   # the skill named in each language
        zh = skill_names(conn, "zh").get(target.key) if target.key else None
        raise InvalidState(Msg("cb_auto_not_auto", skill={"en": target.label, "zh": zh or target.label}))
    from cocbot.combat_skill import AUTO, switched
    plan = switched(conn, plan, pick, AUTO, user_id, guild_id, channel_id, lang, args.hidden)
    target = plan.target
    run_open = _run_declared(conn, plan, args, "b16t_auto_no_declare", keeper_picked)
    bullets = int(args.bullets)
    mode = C.auto_fire_mode(bullets, target.value, weapon.attacks if weapon else None,
                            weapon.skill_key if weapon else target.key, picked=weapon is not None)
    if mode is None:                                     # a burst's size, a volley's 3 at least
        raise InvalidState(auto_refusal(conn, target, weapon, bullets))
    targets, yards, size = args.targets, args.yards, args.volley
    if yards < 0 or (yards and targets < 2):
        raise InvalidState(Msg("fx18a_options"))
    if mode == "burst" and (targets != 1 or size is not None):
        raise InvalidState(Msg("fx18a_burst"))
    if size is not None and not C.MIN_VOLLEY <= size <= C.volley_size(target.value):
        raise InvalidState(Msg("fx18a_size", size=C.volley_size(target.value)))
    bp, difficulty = band_dice(args.range, args.bonus_penalty, args.difficulty, pick=pick)
    try:
        plan_v = C.volleys(bullets, target.value, bp, difficulty, burst=mode == "burst", targets=targets, size=size)
    except ValueError:
        raise InvalidState(Msg("fx18a_split", bullets=bullets, targets=targets, size=size or C.volley_size(target.value)))
    from cocbot.combat_ammo import EmptyGun, counted, spend_ammo
    got = counted(conn, inv.id, pick, target.key)        # a count kept on the sheet
    live, ammo = got if got is not None else (None, None)
    if ammo is not None and ammo <= 0:                   # refused before anything is rolled, with Reload
        raise EmptyGun(inv.id, live.id, live.name, live.ammo_capacity, getattr(pick, "listed", False))
    if ammo is not None and bullets + yards > ammo:
        raise InvalidState(Msg("cb_ammo_short", weapon=weapon.name, ammo=ammo, bullets=bullets + yards))
    alts = C.parse_formula(weapon.damage) if weapon is not None else None
    terms = C.band_formula(alts, args.range or None)[0] if alts else None
    imp, imp_src, imp_row = C.impales_why(fam, pick.skill if weapon else target.key, weapon.name if weapon else "",
                                          weapon.impales if weapon else None, weapon.damage if weapon else None,
                                          ruleset=plan.rules.ruleset)
    svc = RollTalentService(conn)
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        volleys_out, hits, fired, stopped, extreme_any, hit_count = [], [], 0, 0, False, 0
        wasted = 0
        if targets > 1:
            per_gap, extra_yards = divmod(yards, targets - 1)
        first_roll, set_run = None, None
        talents_on = args.talents is not False          # talents:False holds for automatic fire too
        for v in plan_v:
            # (Keeper Rulebook p. 116): the bonus dice the roll will get (a talent's, a run's) cancel
            # this volley's penalty dice before what is left past two raises the difficulty
            opening = run_open if first_roll is None or run_open == "insane_appearance" else None
            extra = svc.extra_dice(plan, talents_on, opening, set_run)
            net, diff = C.volley_dice(v.number - 1, bp + extra, difficulty)
            v = dataclasses.replace(v, bonus_penalty=net, difficulty=diff)
            row = {"n": v.number, "bullets": v.bullets, "bp": v.bonus_penalty, "difficulty": v.difficulty}
            if targets > 1:
                row["target"] = v.target
                # Only the total gap is known. Share it evenly, extra yards first. A jam stops later crossings.
                crossed = (v.target - 1) * per_gap + min(v.target - 1, extra_yards)
                row["gap"] = crossed - wasted
                fired += row["gap"]
                wasted = crossed
            raw_net = bp + extra - (v.number - 1)
            if raw_net != net:
                row["limit"] = "fx18w_volley" if raw_net < 0 else "fx18w_cap"
            if v.difficulty is None:            # fired, but past Extreme it cannot hit
                row["not_rolled"] = True
                fired += v.bullets
                volleys_out.append(row)
                continue
            # a Critical volley is rolled as Extreme and hits only on a critical (p. 116)
            roll = svc.roll_auto(plan, user_id, guild_id=guild_id, channel_id=channel_id,
                                 bonus_penalty=v.bonus_penalty - extra, talents_on=talents_on,
                                 difficulty="extreme" if v.difficulty == "critical" else v.difficulty, pick=pick,
                                 rounds=False,        # the volleys' rounds come off below, together
                                 open_run=opening, set_run=set_run)
            set_run = set_run if set_run is not None else RUNS.set_run_of(conn, roll.id)
            if args.range:
                conn.execute("INSERT OR IGNORE INTO combat_ranges (roll_id, band) VALUES (?, ?)", (roll.id, args.range))
            first_roll = first_roll if first_roll is not None else roll.id
            result = outcome(roll, critical_required=v.difficulty == "critical")
            row.update(roll_id=roll.id, natural=roll.natural, level=result.rolled.name,
                       candidates=roll.dice.get("candidates") or [], bp=roll.bonus_penalty)
            if v.difficulty == "critical":      # a critical by the campaign's range (Keeper Rulebook p. 116)
                row["crit"] = int(roll.rules.critical_max)
            if result.malfunction:
                row["malfunction"] = True
                row["hits"], row["impales"] = 0, 0
                volleys_out.append(row)
                stopped = sum(x.bullets for x in plan_v if x.number >= v.number)     # the jammed volley's too
                break
            fired += v.bullets
            extreme = result.extreme
            if result.fumble:
                row["fumble"] = True
            RUNS.describe_set_roll(conn, roll, row, result)
            n_hit, n_imp = C.volley_hits(v.bullets, result.passed, extreme, v.difficulty, roll.natural)
            if not imp:
                n_imp = 0
            row["hits"], row["impales"] = n_hit, n_imp
            extreme_any = extreme_any or (n_hit and extreme)
            hit_count += n_hit
            if terms is not None:
                for i in range(n_hit):          # tagged by volley, so Luck re-settles one volley
                    hits.append(dict(C.roll_hit(terms, [], C.IMPALE if i < n_imp else C.NORMAL), volley=v.number))
            volleys_out.append(row)
        from apps.discord_bot.improvement_views import skill_name
        detail = {"auto": True, "hero": inv.name, "bullets": bullets, "skill": target.label, "value": target.value,
                  "weapon_skill": pick.skill if pick else None,
                  "long_weapon": bool(pick and pick.long_weapon),
                  "skill_names": {code: skill_name(conn, target.key, code) for code in ("en", "zh")},
                  "base_range": (weapon.range or "") if weapon is not None else "",
                  "size": bullets if mode == "burst" else size or C.volley_size(target.value), "band": args.range or None,
                  **({"targets": targets, "yards": yards, "wasted": wasted} if targets > 1 else {}),
                  "volleys": volleys_out, "hits": hits, "hit_count": hit_count, "fired": fired,
                  "stopped": stopped, "formula": weapon.damage if weapon else "", "extreme_any": bool(extreme_any),
                  "used": C.formula_text(terms) if terms else "", "unreadable": weapon is not None and terms is None,
                  "impales": imp, "family": fam, "imp_src": imp_src,
                  **({"imp_name": [imp_row["match"], imp_row["match_zh"]]} if imp_row else {}),
                  **({"skill_from": pick.skill, "skill_from_names": {code: skill_name(conn, pick.skill, code)
                                                                     for code in ("en", "zh")}}
                     if pick is not None and pick.skill and pick.skill != target.key else {})}
        if weapon is None:
            detail["ammo"] = "hand"
        elif ammo is not None:
            if spend_ammo(conn, live, ammo, fired):
                detail["loaded_one"] = True
            detail["ammo"] = [ammo, ammo - fired]
        else:
            detail["ammo"] = "list" if pick.source == "list" else "hand"    # a list gun keeps no count
        if run_open == "insane_appearance":
            detail["appearance"] = "campaign" if plan.context else "personal"
        _with_run(conn, detail)                          # the run the volleys were part of
        dmg, new = C.store_damage(conn, key, first_roll, user_id, _plan_campaign(plan), inv.id,
                                  weapon.name if weapon else "", detail, commit=False)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return dmg, plan, new


def _run_declared(conn, plan, args, refusal: str, keeper_picked=False) -> Optional[str]:
    """Declare Accuracy or augment the first shot or volley in a run."""
    if not (args.declare and str(args.declare).strip()):
        return None
    from cocbot.pulp import runs as RUNS
    from cocbot.pulp.roll_talents import RollTalentService
    held, _ = RollTalentService(conn).resolve_declare(plan, args.declare, keeper_picked=keeper_picked)
    if not RUNS.run_key(held.talent) and held.talent not in ("insane_skill_augmentation", "insane_appearance"):
        raise InvalidState(Msg(refusal))
    return held.talent


def _with_run(conn, detail: dict) -> None:
    """The set's run, as its post shows it (cocbot.pulp.runs.set_summary), in its detail."""
    from types import SimpleNamespace
    from cocbot.pulp.runs import set_summary
    run = set_summary(conn, SimpleNamespace(detail=detail))
    if run is not None:
        detail["run"] = run
        return
    from cocbot.pulp.runs import left_out           # talents:False on a set while a run stands
    from cocbot.rolls.service import RollService
    first = next((v["roll_id"] for v in detail.get("volleys") or () if v.get("roll_id") is not None), None)
    got = left_out(conn, RollService(conn)._get(int(first))) if first is not None else []
    if got:
        detail["run"] = {"talent": got[0][0].talent_key, "first": got[0][0].first, "left": True,
                         "hero": detail.get("hero") or "?", "dice": [], "end": None}
        if got[0][1] == "waiting":
            detail["run"]["waiting"] = got[0][0].end_roll


def _jam_lines(d: C.Damage, lang: str) -> List[str]:
    """A set of shots or volleys with a jam that stands (not ignored with Luck): what clearing it
    takes (jam_line)."""
    if not any(v.get("malfunction") and v.get("roll_id") not in d.ignored for v in d.detail.get("volleys") or ()):
        return []
    line = jam_line(d.detail.get("family") or C.FIREARM, d.weapon_name, lang)
    return [line] if line else []


def auto_refusal(conn, target, weapon, bullets: int) -> Msg:
    """Why these bullets cannot be fired, naming what can: the weapon's burst, full-auto volleys of 3
    up to the skill's tens digit and the nearest counts they allow (Keeper Rulebook pp. 115, 410)."""
    from cocbot.i18n import skill_names
    bursts, full = C.auto_modes(weapon.skill_key, weapon.attacks) if weapon is not None else ((2, 3), True)
    size = C.volley_size(target.value)
    near = C.nearest_full_auto(bullets, target.value) if full else []

    def allowed(lang: str) -> str:
        parts = []
        if bursts:
            parts.append(render("b16c2_auto_burst", lang, sizes=render("b16c2_or", lang).join(str(b) for b in bursts)))
        if full:
            parts.append(render("b16c2_auto_full" if size > 3 else "b16c2_auto_full_3", lang, size=size, near=render("b16c2_or", lang).join(
                str(b) for b in near) or "—"))
        else:
            parts.append(render("b16c2_auto_no_full", lang))
        return " · ".join(parts)
    zh = skill_names(conn, "zh").get(target.key) if target.key else None
    return Msg("b16c2_auto_refused", bullets=bullets, weapon=weapon.name if weapon is not None else target.label,
               skill={"en": target.label, "zh": zh or target.label}, value=target.value,
               allowed={"en": allowed("en"), "zh": allowed("zh")})


def _plan_campaign(plan) -> Optional[int]:
    """The campaign of a roll planned here, as cocbot.campaigns.standing.roll_campaign reads a stored
    one: None when the roll took no campaign scope (an outsider's roll in a campaign channel is a personal roll)."""
    from cocbot.rolls.service import luck_scope
    return plan.campaign.id if plan.campaign is not None and luck_scope(plan) == "campaign" else None


# --- several shots in a round (Keeper Rulebook p. 113) ----------------------------------------------------

def _shot_line(v: dict, lang: str) -> str:
    cands = v.get("candidates") or []
    shown = f"[{', '.join(f'{c:02d}' for c in cands)}] " if len(cands) > 1 else ""
    roll = render("cb_volley_roll", lang, id=v["roll_id"], shown=shown, natural=f"{v['natural']:02d}{_luck_tail(v, lang)}",
                  level=render(f"lvl_{v.get('combat_level', v['level'])}", lang) if not v.get("waiting") else "")
    if v.get("malfunction"):
        what = render("fx17z_throw_dud" if v.get("thrown") else "sw_d_shot_malf", lang)
    elif v.get("waiting"):
        what = render("fx17b2_pending", lang)
    elif not v.get("hits"):
        what = render("sw_d_shot_fumble" if v.get("fumble") else "sw_d_shot_miss", lang)
    elif v.get("kind") == C.IMPALE:
        what = render("sw_d_shot_impale", lang)
    elif v.get("kind") == C.MAXIMUM:
        what = render("sw_d_shot_max", lang)
    else:
        what = render("sw_d_shot_hit", lang)
    if v.get("vl"):
        what += " " + render("sw_d_shot_very_long", lang)
    if v.get("capped"):
        what += " " + render("fx18w_cap", lang)
    return render("sw_d_shot_line", lang, n=v["n"], roll=roll, what=what)


def _shots_lines(d: C.Damage, lang: str) -> List[str]:
    det = d.detail
    skill = (det.get("skill_names") or {}).get(lang) or det.get("skill") or ""
    dice_ = render("b16d_shots_dual" if det.get("dual") else
                   "b15a_shots_same" if det.get("same_target") else
                   "b15a_shots_two" if det.get("same_target") is False else
                   "sw_d_shots_rapid" if det.get("rapid_fire") else
                   "sw_d_shots_penalty" if det.get("penalty") else
                   "fx13c_shots_barrels" if det.get("barrels") else
                   "fx18a_plain" if det["n"] > 1 else "fx13c_shots_no_penalty", lang)
    lines = [render("sw_d_shots_head", lang, hero=det.get("hero") or "?", weapon=d.weapon_name, n=det["n"],
                    skill=skill, value=det.get("value") or 0, dice=dice_)]
    band = det.get("band")
    if band and det.get("throw"):                        # a Throw by its own entry
        lines.append(throw_range_line(band, det.get("throw_str"), det.get("hero") or "?", lang,
                                      weapon=bool(det.get("throw_weapon"))))
        band = None
    if band:
        lines.append(_fire_range(band, _det_shot(det), d.weapon_name, det.get("base_range"),
                                 det.get("long_weapon", False), lang))
    if det.get("skill_from"):                            # a machine gun's single shots
        lines.append(render("b16d_skill_single", lang, weapon=d.weapon_name, used=skill,
                            own=(det.get("skill_from_names") or {}).get(lang) or det["skill_from"]))
    if det.get("dual"):                                  # the option's die and fumble band
        lines.append(render("b16d_dual_shots_band", lang, need=det["dual_need"], low=C.dual_fumble_min(det["dual_need"])))
    if det.get("rapid_off"):                             # Rapid Fire held, left out, and why
        lines.append(render("fx13c_left_out", lang, talent=render("fx13c_rapid_name", lang),
                            why=render(f"fx13c_off_{det['rapid_off']}", lang)))
    lines += [_shot_line(v, lang) for v in det["volleys"]]
    lines += _looks_lines(det, lang)
    from cocbot.pulp.runs import set_text
    lines += set_text(det, lang)                         # Insane accuracy's die and its end
    lines += _ignored_lines(d, lang)
    if det.get("stopped"):
        lines.append(render("fx17z_not_thrown" if det.get("throw") else "sw_d_shots_stopped", lang, left=det["stopped"]))
    lines += _jam_lines(d, lang)
    hits = d.hits
    n_hit = det.get("hit_count", len(hits))
    if not n_hit:
        if not any(v.get("waiting") for v in det["volleys"]):
            lines.append(render("sw_d_shots_no_hits", lang))
    elif det.get("unreadable") or not hits:
        lines.append(render("sw_d_shots_by_hand", lang, n=n_hit, formula=det.get("formula") or "—"))
    else:
        lines.append(render("sw_d_shots_damage_head", lang, n=len(hits), formula=det.get("used") or ""))
        armours = hit_armours(d)        # an applied hit keeps the armour it was applied with
        for h, a in zip(hits, armours):
            tag = render("cb_bullet_impale", lang) if h["kind"] == C.IMPALE else ""
            lines.append(render("sw_d_shot_damage", lang, n=h.get("shot", 0), tag=tag, sum=hit_text(h, lang))
                         + _armour_tail(h["total"], a, lang))
        total = sum(h["total"] for h in hits)
        if any(a != d.armour for a in armours):
            lines.append(render("cs_c_total_mixed", lang, total=total,
                                left=sum(C.through(h["total"], a) for h, a in zip(hits, armours))))
        elif len(hits) > 1 and d.armour is None:
            lines.append(render("cb_auto_total", lang, total=total))
        elif d.armour is not None:
            lines.append(render("cb_auto_total_armour_own" if d.campaign_id is not None else "cb_auto_total_armour",
                                lang, total=total, armour=d.armour,
                                left=sum(C.through(h["total"], d.armour) for h in hits)))
        if any(h["kind"] in (C.MAXIMUM, C.IMPALE) for h in hits) and det.get("family") != C.FIREARM:
            lines.append(render("cb_note_fight_back", lang))
    imp_line = assumed_line(det, lang)
    if imp_line is not None and n_hit:
        lines.append(imp_line)
    ammo = det.get("ammo")
    if ammo == "uncounted":
        lines.append(render("fx18p_uncounted", lang))
    elif ammo == "hand":
        lines.append(render("sw_d_shots_ammo_hand", lang, used=det.get("fired", 0)))
    elif ammo == "list":
        lines.append(render("b15a_list_no_count", lang, weapon=d.weapon_name))

    lines.append(render("b15l_shots_foot", lang))       # Luck on each shot, from the button
    lines += _applied_hit_lines(det, lang)
    return lines


def _ignored_lines(d: C.Damage, lang: str) -> List[str]:
    """(Pulp Cthulhu p. 61): a shot's or a volley's fumble or jam ignored with Luck: the roll still
    misses; a jam no longer stops the set, but what it stopped was not fired and took no rounds (ours: the bot fires
    nothing afterwards; the player fires them with a new /check while the round allows)."""
    out = []
    for v in d.detail.get("volleys") or ():
        if v.get("roll_id") not in d.ignored:
            continue
        auto, left = bool(d.detail.get("auto")), 0
        if v.get("malfunction") and d.detail.get("stopped"):
            left = int(d.detail["stopped"]) - (int(v.get("bullets") or 0) if auto else 1)
            key = ("b15l_ignored_jam_auto" if auto else "b15l_ignored_jam_shots") if left > 0 else "b15l_ignored_jam"
        else:
            key = "b15l_ignored_jam" if v.get("malfunction") else "b15l_ignored_fumble"
        what = render("b15l_what_volley" if auto else "b15l_what_shot", lang, n=v["n"])
        out.append(render(key, lang, n=v["n"], left=left, what=what))
    return out


def hit_armours(d: C.Damage) -> list:
    """The typed armour of each hit: the armour it was applied with (stored at its Apply), else
    the post's armour now."""
    applied = d.detail.get("applied_hits") or {}
    out = []
    for n in range(1, len(d.hits) + 1):
        v = applied.get(str(n))
        out.append(v[2] if isinstance(v, list) and len(v) > 2 else d.armour)
    return out


def _applied_hit_lines(det: dict, lang: str) -> List[str]:
    """On a several-shots post applied hit by hit, which shot went to whom so far."""
    applied = det.get("applied_hits") or {}
    if not applied:
        return []
    hits = det.get("hits") or []
    parts = [render("fx13c_applied_one", lang, shot=hits[int(n) - 1].get("shot", n) if int(n) <= len(hits) else n,
                    name=v[1]) for n, v in sorted(applied.items(), key=lambda kv: int(kv[0]))]
    return [render("fx13c_applied_hits", lang, list=" · ".join(parts))]


def shots_roll(conn, user_id: object, guild_id, channel_id, args, lang: str, request_id: object, *, keeper_picked=False):
    """/check shots: several shots in one round with one weapon (Keeper Rulebook p. 113; the attacks value,
    pp. 405-406): each a recorded roll at the dice and difficulty asked (range first), with one penalty die each when
    the weapon's attacks give one (a number in brackets) and the hero has no Rapid Fire for a handgun; a malfunction
    stops the rest; each hit's damage rolled as a single shot's (its own level, impale, the very-long-range rule); the
    rounds fired off a numeric ammo count. One transaction keyed to the request. Returns (Damage, plan, new)."""
    from apps.discord_bot.main import specialization_title
    from cocbot.campaigns.checks import plan_check
    from cocbot.combat_pick import live_weapon
    from cocbot.pulp.roll_talents import RollTalentService
    from cocbot.pulp import runs as RUNS
    key = f"shots:{request_id}"
    done = C.damage_by_key(conn, key) if request_id is not None else None
    plan = plan_check(conn, user_id, guild_id, channel_id, args.target_or_skill, hidden=args.hidden)
    plan = specialization_title(conn, plan, lang)
    if done is not None:
        return done, plan, False
    target = plan.target
    inv = target.investigator
    fam = C.family(conn, target.key) if target.kind == "skill" else None
    if inv is None or fam not in C.RANGED:
        raise InvalidState(Msg("sw_d_shots_not_ranged"))
    n = int(args.shots)
    from apps.discord_bot.roll_views import args_pick
    pick = args_pick(conn, plan, args, lang)             # the weapon picked before the shots
    from cocbot.combat_skill import SINGLE, switched     # a machine gun's single shots: Rifle
    plan = switched(conn, plan, pick, SINGLE, user_id, guild_id, channel_id, lang, args.hidden)
    target = plan.target
    weapon = pick.weapon() if pick is not None else None
    if weapon is None:
        raise InvalidState(Msg("b15w_shots_weapon"))
    most, penalty = C.max_shots(weapon.attacks, weapon.skill_key)
    if most < n:
        raise InvalidState(Msg("sw_d_shots_too_many", weapon=weapon.name, attacks=weapon.attacks or "1",
                               most=most, n=n))
    from cocbot.combat_ammo import EmptyGun, ShortGun, counted, spend_ammo
    got = counted(conn, inv.id, pick, target.key)        # a count kept on the sheet
    live, ammo = got if got is not None else (None, None)
    if ammo is not None and ammo <= 0:                   # refused before anything is rolled, with Reload
        raise EmptyGun(inv.id, live.id, live.name, live.ammo_capacity, pick.listed,
                       uses=pick.skill in (C.THROW_SKILL, "demolitions"))
    if ammo is not None and n > ammo:                    # refused with Reload and what can be fired
        raise ShortGun(inv.id, live.id, live.name, live.ammo_capacity, ammo, n, pick.listed)
    penalty = penalty and n > 1                          # one shot alone takes none (K p. 405)
    two_barrels = C.barrels(weapon.attacks, weapon.skill_key) and n > 1
    # (Keeper Rulebook p. 405, Pulp Cthulhu p. 261): a shotgun's two shots, asked whether at
    # one target (no penalty die, both hits to one participant) or at two (the second shot with a penalty die)
    same_target = getattr(args, "same_target", None)
    two_shot = n == 2 and C.shotgun(weapon.skill_key, weapon.attacks, weapon.damage, weapon.name)   # by name
    if two_shot and same_target is None:
        raise TargetsNeeded()
    run_open = _run_declared(conn, plan, args, "b16t_shots_no_declare", keeper_picked)
    second_penalty = False
    if two_shot:
        penalty, two_barrels, second_penalty = False, bool(same_target), not same_target
    rapid, rapid_off = False, None
    if penalty and target.key == "handgun" and "rapid_fire" in tuple(inv.talents or ()):
        # the question every talent use asks (cocbot.combat.talent_off), and /check talents:False
        rapid_off = "switch" if args.talents is False else C.talent_off(conn, inv, plan.rules.ruleset, "rapid_fire")
        rapid = rapid_off is None
    dual = bool(getattr(args, "dual", False))
    if dual:                    # (Pulp Cthulhu p. 71): the option's one die (in args) on every shot
        penalty, second_penalty, rapid, rapid_off = False, False, False, None
    spread = C.spreading_shot(weapon.skill_key or target.key, weapon.damage)
    bp, difficulty = band_dice(args.range, args.bonus_penalty, args.difficulty, spread, pick=pick,
                               throw=target.key == C.THROW_SKILL,
                               thrown_weapon=C.thrown_weapon(pick))   # shots have a weapon
    if penalty and not rapid:                            # held to the limit at the roll (roll_auto)
        bp = bp - 1
    alts = C.parse_formula(weapon.damage)
    terms = C.band_formula(alts, args.range or None)[0] if alts else None
    imp, imp_src, imp_row = C.impales_why(fam, pick.skill, weapon.name, weapon.impales, weapon.damage,
                                          ruleset=plan.rules.ruleset)
    share, share_src = C.share_why(fam, terms or [], weapon.name, weapon.db_share, skill=pick.skill)
    bonus = C.db_terms(inv.derived().damage_bonus, share)
    svc = RollTalentService(conn)
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        rows, hits, fired, stopped, first_roll, set_run = [], [], 0, 0, None, None
        for i in range(1, n + 1):
            shot_bp = bp                                 # held to the limit after the talents' dice
            if second_penalty and i == 2:                # the second target's shot
                shot_bp = bp - 1
            roll = svc.roll_auto(plan, user_id, guild_id=guild_id, channel_id=channel_id, bonus_penalty=shot_bp,
                                 difficulty=difficulty, talents_on=args.talents is not False, pick=pick,
                                 rounds=False,        # the shots' rounds come off below, together
                                 open_run=run_open if i == 1 or run_open == "insane_appearance" else None, set_run=set_run)
            set_run = set_run if set_run is not None else RUNS.set_run_of(conn, roll.id)
            if args.range:
                conn.execute("INSERT OR IGNORE INTO combat_ranges (roll_id, band) VALUES (?, ?)", (roll.id, args.range))
            first_roll = first_roll if first_roll is not None else roll.id
            result = outcome(roll)
            row = {"n": i, "roll_id": roll.id, "natural": roll.natural, "level": result.rolled.name,
                   "candidates": roll.dice.get("candidates") or [], "bp": roll.bonus_penalty, "hits": 0}
            if roll.dice.get("capped"):
                row["capped"] = True
            if result.malfunction:
                row["malfunction"] = True
                rows.append(row)
                if fam == C.THROWN:
                    row["thrown"] = True
                    fired += 1
                    stopped = n - i
                else:
                    stopped = n - i + 1                 # the jammed shot does not fire, nor the rest
                break
            fired += 1
            if result.fumble:
                row["fumble"] = True
            RUNS.describe_set_roll(conn, roll, row, result)
            if result.passed:
                extreme = result.extreme
                if extreme and args.range == "very_long" and roll.natural != 1 and not spread:
                    extreme, row["vl"] = False, True
                kind = (C.IMPALE if imp else C.MAXIMUM) if extreme else C.NORMAL
                row["hits"], row["kind"] = 1, kind
                if terms is not None:
                    hit = C.roll_hit(terms, bonus, kind)
                    hit["shot"] = i
                    hits.append(hit)
            rows.append(row)
        from apps.discord_bot.improvement_views import skill_name
        detail = {"shots": True, "hero": inv.name, "n": n, "skill": target.label, "value": target.value,
                  "weapon_skill": pick.skill,
                  "long_weapon": pick.long_weapon,
                  "skill_names": {code: skill_name(conn, target.key, code) for code in ("en", "zh")},
                  "base_range": weapon.range or "", "band": args.range or None, "penalty": penalty,
                  "rapid_fire": bool(rapid), "volleys": rows, "hits": hits,
                  "barrels": two_barrels, "rapid_off": rapid_off, "malfunction_at": weapon.malfunction,
                  "hit_count": sum(r["hits"] for r in rows), "fired": fired, "stopped": stopped,
                  "formula": weapon.damage or "", "used": C.formula_text(terms) if terms else "",
                  "unreadable": terms is None, "impales": imp, "family": fam, "imp_src": imp_src,
                  "share": share, "share_src": share_src,
                  **({"imp_name": [imp_row["match"], imp_row["match_zh"]]} if imp_row else {}),
                  **({"same_target": bool(same_target)} if two_shot else {}),
                  **({"spread": True} if spread else {}),
                  **({"skill_from": pick.skill, "skill_from_names": {code: skill_name(conn, pick.skill, code)
                                                                     for code in ("en", "zh")}}
                     if pick.skill and pick.skill != target.key else {}),
                  **({"throw": True, "throw_str": (inv.characteristics or {}).get("STR"),
                      "throw_weapon": C.thrown_weapon(pick)}
                     if target.key == C.THROW_SKILL else {}),
                  **({"dual": True, "dual_need": int(target.value) if difficulty == "regular" else
                      int(target.value) // (2 if difficulty == "hard" else 5)} if dual else {})}
        if ammo is not None:
            if spend_ammo(conn, live, ammo, fired):
                detail["loaded_one"] = True
            detail["ammo"] = [ammo, ammo - fired]
        elif pick.skill in (C.THROW_SKILL, "demolitions"):
            detail["ammo"] = "uncounted"
        elif fam in (C.FIREARM, C.BOW):
            lw = live_weapon(conn, inv.id, pick)
            if pick.source == "list":                    # a list gun keeps no count
                detail["ammo"] = "list"
            elif lw is None or lw.ammo_capacity != 1:    # a magazine of 1 keeps none
                detail["ammo"] = "hand"
        if run_open == "insane_appearance":
            detail["appearance"] = "campaign" if plan.context else "personal"
        _with_run(conn, detail)                          # the run the shots were part of
        dmg, new = C.store_damage(conn, key, first_roll, user_id, _plan_campaign(plan), inv.id,
                                  weapon.name, detail, commit=False)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return dmg, plan, new


class TargetsNeeded(Exception):
    """A shotgun's two shots, not yet said to go at one target or at two: nothing is rolled; the
    roller is asked (apps/discord_bot/ammo_views.TargetView) and the shots are made with CheckArgs.same_target set."""


async def _post_set(db_path, interaction, dmg, plan, new, lang):
    from apps.discord_bot.sanity_day_views import send_post
    if not new:
        await _say(interaction, f"{render('cb_replayed', lang)}\n{damage_text(dmg, lang, db_path=db_path, luck=False)}")
        return
    view = damage_view(db_path, dmg, lang, plan.private)
    text = damage_text(dmg, lang, db_path=db_path, luck=luck_on(view))
    if plan.private:
        await send_post(interaction, text, view, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
    else:
        await announcer.post(interaction, text, view, attack=f"damage:{dmg.id}")
    if any(v.get("aug") for v in dmg.detail["volleys"]):
        from apps.discord_bot.pulp_next import after_augment
        from cocbot.rolls.service import RollService
        with get_conn(db_path) as conn:
            first = RollService(conn)._get(dmg.roll_id)
        await after_augment(db_path, interaction, first, lang)


async def several_shots(db_path: str, interaction: discord.Interaction, args, lang: str) -> None:
    """/check shots: the shots, then one post (split when long) with Armour and Apply, as automatic fire."""
    from apps.discord_bot.ammo_views import ask_targets, empty_reply
    from cocbot.characters.check_target import CheckTargetError
    channel = getattr(interaction, "channel_id", None)
    try:
        with get_conn(db_path) as conn:
            dmg, plan, new = shots_roll(conn, interaction.user.id, interaction.guild_id, channel, args, lang,
                                        getattr(interaction, "id", None))
    except KeeperPicks as k:
        await ask_appearance(db_path, interaction, args, lang, k)
        return
    except TargetsNeeded:                                # one target or two, asked first
        await ask_targets(db_path, interaction, args, lang)
        return
    except CheckTargetError as e:
        await _say(interaction, f"❌ {localize(e.args[0] if e.args else e, lang)}")
        return
    except CharacterError as e:
        if not await empty_reply(db_path, interaction, e, lang):     # an empty gun offers Reload
            await _say(interaction, _err(e, lang))
        return
    await _post_set(db_path, interaction, dmg, plan, new, lang)


def band_dice(band: Optional[str], bonus_penalty: int, difficulty: str, shot: bool = False,
              throw: bool = False, thrown_weapon: bool = False, *, pick=None) -> Tuple[int, str]:
    """The dice and the required difficulty a range band gives a check (Keeper Rulebook p. 112): long range Hard, very
    long Extreme (never lower than asked), point-blank a bonus die except for long weapons (p. 127).
    ``shot``, a shotgun firing shot
    (cocbot.combat.spreading_shot; Keeper Rulebook p. 65): no rise at long or very long range, the damage band falls.
    ``throw``, a Throw roll, by its own entry (Keeper Rulebook p. 77; cocbot.combat.throw_band_dice);
    ``thrown_weapon``, a Throw with a weapon, as an attack (p. 108)."""
    if throw:
        return C.throw_band_dice(band, bonus_penalty, difficulty, weapon=thrown_weapon)
    order = ("regular", "hard", "extreme")
    bp = int(bonus_penalty)
    if shot and band in ("long", "very_long"):
        return bp, difficulty
    if band == "long":
        difficulty = order[max(order.index(difficulty), 1)]
    elif band == "very_long":
        difficulty = "extreme"
    elif band == "point_blank" and not (pick and pick.long_weapon):
        bp = bp + 1
    return bp, difficulty


async def auto_fire(db_path: str, interaction: discord.Interaction, args, lang: str) -> None:
    """/check bullets: the volleys, then one summary post (split when long) with Armour and Apply."""
    from apps.discord_bot.ammo_views import empty_reply
    from cocbot.characters.check_target import CheckTargetError
    from cocbot.pulp.one_tx import one_tx
    channel = getattr(interaction, "channel_id", None)
    try:
        with get_conn(db_path) as db, one_tx(db) as conn:
            dmg, plan, new = auto_fire_roll(conn, interaction.user.id, interaction.guild_id, channel, args, lang,
                                            getattr(interaction, "id", None))
    except KeeperPicks as k:
        await ask_appearance(db_path, interaction, args, lang, k)
        return
    except CheckTargetError as e:
        await _say(interaction, f"❌ {localize(e.args[0] if e.args else e, lang)}")
        return
    except CharacterError as e:
        if not await empty_reply(db_path, interaction, e, lang):     # an empty gun offers Reload
            await _say(interaction, _err(e, lang))
        return
    await _post_set(db_path, interaction, dmg, plan, new, lang)


# --- pressing Roll damage -----------------------------------------------------------------------------------------

async def press_damage(parent, interaction: discord.Interaction, key: str, bonus: Optional[str] = None, npc=None, question=None) -> None:
    from apps.discord_bot.sanity_day_views import send_parts
    from cocbot.rolls.service import RollService
    lang = _lang(parent.db_path, interaction)
    try:
        if key == NPC_KEY and npc is None:
            with get_conn(parent.db_path) as conn:
                _check_npc(conn, RollService(conn)._get(parent.roll_id), interaction.user.id)
                rolled = C.damage_rolled(conn, parent.roll_id)
            if not rolled:
                await interaction.response.send_modal(NpcDamageModal(parent, lang))
                return
        with (question.answering(interaction, key) if question else get_conn(parent.db_path)) as conn:
            dmg, new = roll_damage(conn, interaction.user.id, parent.roll_id, key, getattr(parent, "opposed", False),
                                   bonus, npc)
            private = RollService(conn)._get(parent.roll_id).private
    except NotFound:
        await _say(interaction, f"⚠️ {render('cb_not_roller', lang)}")
        return
    except CharacterError as e:
        await _say(interaction, _err(e, lang))
        again = getattr(parent, "resync", None)         # an opposed roll's old winner's button
        if again is not None:
            await again(interaction)
        return
    if not new:
        await _say(interaction, f"{render('cb_already', lang)}\n{damage_text(dmg, lang, luck=False, db_path=parent.db_path)}")
        return
    view = damage_view(parent.db_path, dmg, lang, private)
    text = damage_text(dmg, lang, luck=luck_on(view), db_path=parent.db_path)
    kw = {"allowed_mentions": discord.AllowedMentions.none()}
    await send_parts(interaction.response.send_message, interaction.followup.send, text, view, ephemeral=private, **kw)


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
        from apps.discord_bot.combat_luck_views import set_buttons
        more = set_buttons(db_path, d, lang)
    stray = None                # Insane accuracy's missed shot in the set
    run_buttons = None
    if d.detail.get("run") and not d.detail["run"].get("left"):
        from apps.discord_bot.pulp_run_views import controls
        from cocbot.rolls.service import RollService
        with get_conn(db_path) as conn:
            run_buttons = controls(conn, RollService(conn)._get(d.roll_id), db_path, lang)
    if d.detail.get("run") and d.weapon_name:
        from cocbot.pulp.runs import set_stray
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
    from types import SimpleNamespace
    holder = SimpleNamespace(db_path=db_path, roll_id=int(roll_id), opposed=False)
    b = discord.ui.Button(label=label("b16t_btn_stray", lang, 80, weapon=_weapon_label(weapon, lang)[:60]),
                          emoji="🎯", style=discord.ButtonStyle.danger)

    async def cb(interaction: discord.Interaction) -> None:
        await press_damage(holder, interaction, STRAY_KEY)
    b.callback = cb  # type: ignore[assignment]
    view.add_item(b)
    view.stray_button = b


def _tick_roll(db_path: str, d: C.Damage) -> Optional[int]:
    from cocbot.rolls.improvement import offer
    from cocbot.rolls.service import RollService
    with get_conn(db_path) as conn:
        svc = RollService(conn)
        for v in d.detail.get("volleys") or ():
            if v.get("roll_id") is None:
                continue
            r = svc._get(v["roll_id"])
            if r is not None and not outcome(r).critical_miss and offer(conn, r):
                return r.id
    return None


def ended_refusal(db_path: str, interaction, campaign_id: Optional[int]) -> Optional[str]:
    """What stops the damage post's Keeper buttons (Armour, Apply) before the Keeper check: only the
    campaign having ended. The attacker having left the campaign does not: applying is the
    Keeper's act on a target still in it (apply_damage checks the target)."""
    if campaign_id is None:
        return None
    from cocbot.preferences import get_language
    with get_conn(db_path) as conn:
        camp = conn.execute("SELECT name, status FROM campaigns WHERE campaign_id=?", (int(campaign_id),)).fetchone()
        if camp is None or camp[1] == "active":
            return None
        lang = get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
    return f"⚠️ {render('fx13x_ended', lang, campaign=camp[0])}"


def _is_keeper(db_path: str, campaign_id: Optional[int], user_id: object) -> bool:
    from cocbot.campaigns.service import KEEPER_ROLES, CampaignService
    if campaign_id is None:
        return False
    with get_conn(db_path) as conn:
        return CampaignService(conn).role_of(campaign_id, user_id) in KEEPER_ROLES


def damage_question(view, parent, d, kind, *, iid=None, data=None, prompt=None):
    if d and d.campaign_id:
        view.ask(parent.db_path, "damage." + kind, "keeper", amounts=("hp",), campaign=d.campaign_id, damage=d.id,
                 roll=d.roll_id, investigator=iid, message=getattr(parent.message, "id", None),
                 data=data, prompt=prompt)
    return view


def armour_snapshot(d):
    return dict(armour=d.armour, applied=d.applied_to, claims=d.detail.get("applied_hits"),
                version=d.detail.get("luck_version"), hits=d.hits)


def _shared_damage(d):
    return d.detail.get("blast_yards") or d.detail.get("shots") or d.detail.get("targets", 1) > 1


def finished_damage(db_path, user, channel, lang, *, roll=None, question=None):
    """A Keeper can still see the final distribution when no picker remains."""
    from cocbot.campaigns import questions
    with get_conn(db_path) as conn:
        if question is None:
            row = conn.execute("SELECT question_id FROM questions WHERE roll_id=? AND channel_id=? "
                               "AND kind='damage.post' ORDER BY question_id DESC LIMIT 1",
                               (roll, str(channel))).fetchone()
            question = questions.get(conn, row[0]) if row else None
        if not question or not questions.allowed(conn, question, user, channel):
            return None
        try:
            questions.check_subject(conn, question)
        except CharacterError:
            return None
        d = C.damage_by_id(conn, question["damage_id"])
        if not d or d.campaign_id != question["campaign_id"] or not _shared_damage(d):
            return None
        d, _ = C.standing_damage(conn, d)
        if C.damage_complete(conn, d):
            return damage_text(d, lang, luck=False, db_path=db_path)
    return None


def damage_message_id(conn, damage_id, channel):
    row = conn.execute("SELECT message_id FROM questions WHERE kind='damage.post' AND damage_id=? "
                       "AND channel_id=? AND message_id IS NOT NULL ORDER BY question_id DESC LIMIT 1",
                       (damage_id, str(channel))).fetchone()
    return row[0] if row else None


def restore_damage(conn, db_path, q, lang):
    d = C.damage_by_id(conn, q["damage_id"])
    if not d or d.campaign_id != q["campaign_id"]:
        return None
    data, iid = q["snapshot"]["data"], q["investigator_id"]
    kind = q["kind"].split(".")[1]
    d, reverted = C.standing_damage(conn, d)
    if C.damage_complete(conn, d):
        return None
    parent = DamageView(db_path, d.id, lang, recovery=True)
    parent.reverted.update(reverted)
    parent.original_id = damage_message_id(conn, d.id, q["channel_id"])
    if kind == "post":
        return parent
    if kind == "armour":
        return ArmourModal(parent, lang, data["armour"])
    if kind in ("zero", "resist"):
        from cocbot.campaigns.service import CampaignService
        svc = CampaignService(conn)
        p = svc._participant(d.campaign_id, iid)
        if not p or p.status != "active":
            return None
        inv = svc._view(p)
        args = inv, d, data["chosen"], data["amounts"]
        pending = ZeroHits(*args, data["hits"], data["seen"]) if kind == "zero" else PendingHit(*args)
        pending.expect = data["expect"]
        return pending_choice(parent, lang, data["request"], pending, data["ring"])[0]
    if d.detail.get("luck_version") != data["version"] or d.hits != data["hits"]:
        return None
    people = data["people"]
    if d.detail.get("blast_yards"):
        people = [p for p in people if str(p[0]) not in d.detail.get("applied_hits", {})]
        if not people or kind == "ring" and not any(p[0] == iid for p in people):
            return None
    picker = ApplyPickView(parent, people, lang, data.get("offset", 0))
    if kind == "target":
        return picker
    if kind == "ring":
        return BlastPickView(picker, d, iid)
    if kind == "auto":
        groups = _target_hits(d, _hits_left(d))
        return AutoTargetPickView(picker, d, iid, groups) if groups else None
    if kind == "hits":
        left = [n for n in _hits_left(d) if n in data["left"]]
        return HitPickView(parent, d, left, iid, lang, people) if left else None


def menu_data(d, people, **kwargs):
    return dict(people=people, hits=d.hits, version=d.detail.get("luck_version"), **kwargs)


# History can edit a live post without changing the damage or freeing its hit.
# Only Apply frees reverted hits. Keep their names on the view across that step.
_damage_posts = WeakValueDictionary()


async def show_revert(db_path, event_id):
    view = _damage_posts.get((db_path, event_id))
    if view and view.message and not view.is_finished():
        await view.redraw(view.message, history=True)


class DamageView(QuestionView):
    """The damage post's buttons: anyone sees them; each press decides who may act."""

    def __init__(self, db_path: str, damage_id: int, lang: str, keeper: bool = True, tick_roll: Optional[int] = None,
                 *, recovery=False):
        super().__init__(timeout=DAMAGE_WINDOW)
        self.db_path, self.damage_id, self.lang = db_path, damage_id, lang
        self.tick_roll = tick_roll
        self.message = None
        self.earlier_messages: list = []
        self.reverted = {}
        self.armour_button = self.apply_button = self.tick_button = None
        if keeper:
            self.armour_button = discord.ui.Button(label=label("cb_btn_armour", lang, 80), emoji="🛡️",
                                                   style=discord.ButtonStyle.secondary, row=0)
            self.armour_button.callback = self._armour  # type: ignore[assignment]
            self.add_item(self.armour_button)
            self.apply_button = discord.ui.Button(label=label("cb_btn_apply", lang, 80), emoji="🩸",
                                                  style=discord.ButtonStyle.danger, row=0)
            self.apply_button.callback = self._apply  # type: ignore[assignment]
            self.add_item(self.apply_button)
        self.tough = None                   # Tough Guy on the hit's own post (row 1)
        if keeper:
            from apps.discord_bot.pulp_tough_guy import About, ToughGuyButtons
            d = self._damage()
            if d:
                damage_question(self, self, d, "post", prompt=_blast_lines(d, lang)[0]
                                if d.detail.get("blast_yards") else None)
            if recovery:
                return
            if d is not None and d.campaign_id is not None:
                self.tough = ToughGuyButtons(db_path, lang, About(d.campaign_id, damage_id=damage_id), self.redraw,
                                             row=1)
                self.tough.place(self)
                self.tough.show_target(d)
        if tick_roll is not None:
            from apps.discord_bot.improvement_views import tick_button
            from cocbot.rolls.service import RollService
            with get_conn(db_path) as conn:
                roll = RollService(conn)._get(tick_roll)
            self.tick_button = tick_button(db_path, roll, lang)
            self.tick_button.row = 0
            self.tick_button.callback = self._tick  # type: ignore[assignment]
            self.add_item(self.tick_button)

    async def on_timeout(self) -> None:
        from apps.discord_bot.pulp_next import drop_buttons
        await drop_buttons(self)

    def _damage(self) -> Optional[C.Damage]:
        with get_conn(self.db_path) as conn:
            d = C.damage_by_id(conn, self.damage_id)
            if d and d.detail.get("run") and not d.detail["run"].get("left"):
                _with_run(conn, d.detail)  # another post's Keeper ruling may have settled this set
            return d

    async def _keeper_only(self, interaction) -> Optional[C.Damage]:
        d = self._damage()
        closed = None if d is None else ended_refusal(self.db_path, interaction, d.campaign_id)
        if closed is not None:
            await _say(interaction, closed)
            return None
        if d is None or not _is_keeper(self.db_path, d.campaign_id, interaction.user.id):
            await _say(interaction, f"⚠️ {render('cb_keeper_only', _lang(self.db_path, interaction))}")
            return None
        return d

    async def _armour(self, interaction: discord.Interaction) -> None:
        d = await self._keeper_only(interaction)
        if d is None:
            return
        await interaction.response.send_modal(ArmourModal(self, _lang(self.db_path, interaction), d.armour,
                                                          getattr(interaction, "message", None)))

    async def _apply(self, interaction: discord.Interaction, offset: int = 0) -> None:
        d = await self._keeper_only(interaction)
        if d is None:
            return
        plang = _lang(self.db_path, interaction)
        from cocbot.pulp.one_tx import one_tx             # a hit whose line was reverted is free again
        with get_conn(self.db_path) as conn:
            with one_tx(conn) as tx:
                d = free_reverted(tx, d.id) or d
        if d.applied_to is not None:
            await _say(interaction, f"⚠️ {render('cb_applied_already', plang, name=_name_of(self.db_path, d.applied_to))}")
            return
        from cocbot.campaigns.service import CampaignService
        try:
            with get_conn(self.db_path) as conn:
                roster = CampaignService(conn).roster(interaction.user.id, d.campaign_id)
                from cocbot.characters.sheet_rest import load
                people = [(e.investigator.id, e.investigator.name, load(conn, e.investigator.id).armour) for e in roster]
                if d.detail.get("blast_yards"):
                    people = [p for p in people if str(p[0]) not in d.detail.get("applied_hits", {})]
        except CharacterError as e:
            await _say(interaction, _err(e, plang))
            return
        if not people:
            code = "fx18f1_complete" if d.detail.get("blast_yards") else "cb_apply_nobody"
            await _say(interaction, f"⚠️ {render(code, plang)}")
            return
        view = ApplyPickView(self, people, plang, offset)
        if offset:
            await interaction.response.edit_message(content=render("cb_apply_pick", plang), view=view)
        else:
            await interaction.response.send_message(render("cb_apply_pick", plang), ephemeral=True, view=view)

    async def _tick(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.improvement_views import _tick, skill_name
        roll = await _tick(self.db_path, interaction, self.tick_roll, self.tick_button.question)
        if roll is None:
            return
        plang = _lang(self.db_path, interaction)
        with get_conn(self.db_path) as conn:
            name = skill_name(conn, roll.subject_key or "", plang)
        await interaction.response.send_message(render("b3_ticked_line", plang, skill=name), ephemeral=True)
        self.remove_item(self.tick_button)
        await self.redraw(getattr(interaction, "message", None), interaction.followup.send)

    def _display_damage(self, d, conn):
        d, reverted = C.standing_damage(conn, d)
        self.reverted.update(reverted)
        for event, *_ in (d.detail.get("tough") or {}).values():
            if event is not None:
                _damage_posts[self.db_path, event] = self
        return d

    def public_message(self, interaction):
        if not hasattr(self, "original_id"):
            return self.message
        original = getattr(self, "original_post", None)
        partial = getattr(getattr(interaction, "channel", None), "get_partial_message", None)
        if original is None and partial and self.original_id:
            return partial(int(self.original_id))
        return original

    async def refresh_distribution(self, interaction, message=None):
        """A recovered Keeper view is private. Preserve the public Tick and shooter controls."""
        original = self.public_message(interaction)
        if not hasattr(self, "original_id"):
            await self.redraw(message or original, interaction.followup.send)
            return
        if original is None:
            return
        with get_conn(self.db_path) as conn:
            ammo = announcer.earlier_ammo(conn, f"damage:{self.damage_id}")
            damage = self._display_damage(C.damage_by_id(conn, self.damage_id), conn)
        body = damage_text(damage, self.lang, luck=False, db_path=self.db_path, reverted=self.reverted.values())
        text = "\n".join(filter(None, (ammo, body)))
        try:
            # The controls and the distribution are on the last part of a long post.
            await original.edit(content=split_message(text)[-1])
        except discord.HTTPException:
            log.warning("Could not update recovered damage post %s", self.damage_id)

    async def redraw(self, message, send=None, *, history=False) -> bool:
        """The post drawn again (armour typed, damage applied, a button gone) through redraw_post: every line kept,
        the parts past the messages it has sent as further messages with ``send`` (the buttons on the last)."""
        if message is None:
            return False
        if self.is_finished():              # a stopped view is never put back on the post: a live
            from apps.discord_bot.combat_luck_views import redraw_fresh     # one is built from the post as it stands
            await redraw_fresh(self, message, send)
            return True
        d = self._damage()
        if d is None:
            return False
        if self.tough is not None and not history:  # a History edit only updates the text
            self.tough.place(self)
        try:
            changes = None if history else announcer.Receipt(fields={"luck", "tick"}, message=message)
            with get_conn(self.db_path) as conn:
                ammo = announcer.earlier_ammo(conn, f"damage:{d.id}")
                d = self._display_damage(d, conn)
            if self.tough is not None:
                self.tough.show_target(d)
            body = damage_text(d, self.lang, db_path=self.db_path, luck=luck_on(self),
                               reverted=self.reverted.values())
            if history:
                # A private Console interaction must never move the post to a different channel.
                send = getattr(getattr(message, "channel", None), "send", None)
            text = "\n".join(filter(None, (ammo, body)))
            self.message, self.earlier_messages = await redraw_post(
                message, self.earlier_messages, changes.with_text(text) if changes else text,
                self if self.children else None, send,
                self.lang)
            if changes:
                changes.claim()
        except discord.HTTPException:
            log.warning("Could not redraw damage post %s", self.damage_id)
            return False
        return True


async def redraw_post(message, earlier: Sequence, text: str, view, send, lang: str):
    """The one redraw of a post that may be in several messages (``earlier``: the ones before ``message``, which holds
    the buttons; None: one that cannot be edited). The text is split at line ends (split_message: nothing cut) and
    laid over the messages in order; parts past them go out with ``send`` (text, **kw) as further messages, the
    buttons moving to the last; a shorter text leaves its spare first messages saying the post goes on below.
    Returns (the message holding the buttons now, the messages before it)."""
    from apps.discord_bot.pulp_next import hold
    from apps.discord_bot.sanity_day_views import _editable
    from cocbot.ui.pulp_text import split_message
    held = [*earlier, message]
    parts = split_message(text) or [""]
    if len(parts) < len(held):
        parts = [render("cb_part_moved", lang)] * (len(held) - len(parts)) + parts
    for m, part in zip(held[:-1], parts):
        if m is not None:
            await m.edit(content=part)
    rest = parts[len(held):]
    await message.edit(content=parts[len(held) - 1], view=None if rest else view)
    if not rest:
        return message, list(earlier)
    out_earlier = [*earlier, message]
    last = message
    none = discord.AllowedMentions.none()
    for n, part in enumerate(rest):
        if n < len(rest) - 1:
            out_earlier.append(_editable(await send(part, allowed_mentions=none)))
            continue
        sent = await send(part, allowed_mentions=none, **({"view": view} if view is not None else {}))
        hold(view, sent)
        last = _editable(sent)
    return last, out_earlier


def _name_of(db_path: str, investigator_id: int) -> str:
    inv = None
    with get_conn(db_path) as conn:
        inv = _investigator(conn, investigator_id)
    return inv.name if inv is not None else f"#{investigator_id}"


class ArmourModal(QuestionModal):
    """The armour points a Keeper types for the damage post (0-99; blank: none)."""

    def __init__(self, parent: DamageView, lang: str, current: Optional[int], message=None):
        super().__init__(title=label("cb_armour_title", lang, 45))
        self.parent, self.lang, self.message = parent, lang, message
        self.points = self.add_text(label("cb_armour_field", lang, 45), max_length=2,
                                    placeholder=label("cb_armour_ph", lang, 100),
                                    description=label("hint_damage_armour", lang, 100),
                                    default=None if current is None else str(current))
        d = parent._damage()
        if d:
            damage_question(self, parent, d, "armour", data=armour_snapshot(d))

    def validate(self, conn, q):
        d = C.damage_by_id(conn, q["damage_id"])
        if not d or armour_snapshot(d) != q["snapshot"]["data"]:
            raise InvalidState(Msg("con1c_armour"))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        d = self.parent._damage()
        closed = None if d is None else ended_refusal(self.parent.db_path, interaction, d.campaign_id)
        if closed is not None:
            await _say(interaction, closed)
            return
        if d is None or not _is_keeper(self.parent.db_path, d.campaign_id, interaction.user.id):
            await _say(interaction, f"⚠️ {render('cb_keeper_only', self.lang)}")
            return
        if d.applied_to is not None:
            await _say(interaction, f"⚠️ {render('cb_armour_after_apply', self.lang)}")
            return
        try:
            n = C.clean_armour(self.points.value)
        except ValueError:
            await _say(interaction, f"⚠️ {render('cb_armour_bad', self.lang, text=str(self.points.value)[:20])}")
            return
        try:
            with self.answering(interaction, n, validate=self.validate) as conn:
                C.set_armour(conn, d.id, n, interaction.user.id)
        except CharacterError as exc:
            await _say(interaction, _err(exc, self.lang))
            return
        await interaction.response.send_message(render("cb_armour_set", self.lang, armour="—" if n is None else n),
                                                ephemeral=True)
        await self.parent.refresh_distribution(interaction, self.message)


def _armour_option(name: str, armour, lang: str, limit: int = 100) -> str:
    """The chooser's line for a participant with armour on the sheet, within an option's 100 characters: a long
    name is shortened, never the sentence (in both languages each keeps its own)."""
    short = name
    while True:
        text = render("cb_apply_option_armour", lang, name=short, armour=armour)
        if len(text) <= limit or len(short) <= 2:
            return text[:limit]
        short = short[:max(1, len(short) - max(1, (len(text) - limit + 1) // (2 if lang == "both" else 1)) - 1)] + "…"


class ApplyPickView(QuestionView):
    """A Keeper picks the participant the damage goes to (private)."""

    def __init__(self, parent: DamageView, people, lang: str, offset: int = 0):
        super().__init__(timeout=DAMAGE_WINDOW)
        self.parent, self.lang, self.used, self.people = parent, lang, False, list(people)
        d = parent._damage()                            # the set as this menu was opened on
        self.expect = menu_expect(d) if d is not None else None
        attacker = d.investigator_id if d is not None else None
        others = [p for p in self.people if p[0] != attacker]
        own = [p for p in self.people if p[0] == attacker]
        size = 25 - len(own)
        if offset >= len(others):
            offset = 0
        opts = [discord.SelectOption(label=_armour_option(name, a, lang) if a else name[:100], value=str(iid),
                                     description=label("fx18t_attacker", lang, 100) if iid == attacker else None)
                for iid, name, a in others[offset:offset + size] + own]
        self.select = discord.ui.Select(placeholder=label("cb_apply_pick", lang, 150), options=opts, row=0)
        self.select.callback = self._picked  # type: ignore[assignment]
        self.add_item(self.select)
        if len(others) > size:
            async def more(interaction):
                await parent._apply(interaction, offset + size)
            button = discord.ui.Button(label=label("fx18t_more_targets", lang, 80), row=1)
            button.callback = more
            self.add_item(button)
        if d:
            damage_question(self, parent, d, "target", data=menu_data(d, self.people, offset=offset))

    async def _picked(self, interaction: discord.Interaction) -> None:
        values = getattr(self.select, "values", None) or []
        if not values or self.used:
            if self.used:
                await _say(interaction, f"⚠️ {render('nb_used', self.lang)}")
            return
        d = self.parent._damage()
        if d is not None and d.detail.get("blast_yards"):
            iid = int(values[0])
            name = next((n for i, n, _ in self.people if i == iid), "?")
            self.stop()
            await interaction.response.edit_message(content=render("fx18x_pick", self.lang, name=name),
                                                    view=BlastPickView(self, d, iid))
            return
        if d is not None and d.detail.get("targets", 1) > 1:
            iid = int(values[0])
            if self.expect != menu_expect(d):
                await _menu_again(self, interaction, iid, render("fx15l_hits_changed", self.lang))
                return
            groups = _target_hits(d, _hits_left(d))
            if not groups:
                await _say(interaction, render("fx13c_hits_taken", self.lang))
                return
            name = next((n for i, n, _ in self.people if i == iid), "?")
            await interaction.response.edit_message(content=render("fx18a_pick", self.lang, name=name),
                                                    view=AutoTargetPickView(self, d, iid, groups))
            return
        left = _hits_left(d) if d is not None and d.detail.get("shots") and not d.detail.get("barrels") else []
        if len(left) > 1:                                # both barrels went at one target: all to one                                # several shots: which hits go to this participant
            name = next((n for i, n, _ in self.people if str(i) == str(values[0])), "?")
            if self.expect is not None and menu_expect(d) != self.expect:
                await _menu_again(self, interaction, int(values[0]), f"⚠️ {render('fx15l_hits_changed', self.lang)}")
                return
            await interaction.response.edit_message(content=render("fx13c_pick_hits", self.lang, name=name),
                                                    view=HitPickView(self.parent, d, left, int(values[0]), self.lang,
                                                                     self.people))
            return
        await apply_and_post(self, interaction, int(values[0]), expect=self.expect)


def free_reverted(conn, damage_id: int) -> Optional[C.Damage]:
    """The post as it stands, with every applied hit whose hit-point line (the Apply's record, detail
    "tough") a Keeper reverted in the History free to be applied again, that hit alone; the others stay applied to whom
    they went. Legacy hits without a receipt stay applied. Two barrels go to one target, so they come
    free only when every line they wrote is reverted, then together. Written inside the caller's transaction."""
    d = C.damage_by_id(conn, damage_id)
    if d is None:
        return None
    d, reverted = C.standing_damage(conn, d)
    if not reverted:
        return d
    conn.execute("UPDATE combat_damage SET applied_to=NULL, applied_by=NULL, applied_at=NULL, detail_json=? "
                 "WHERE damage_id=?", (json.dumps(d.detail, ensure_ascii=False, sort_keys=True), d.id))
    return C.damage_by_id(conn, d.id)


def _hits_left(d: C.Damage) -> List[int]:
    applied = d.detail.get("applied_hits") or {}
    return [] if d.applied_to is not None else [n for n in range(1, len(d.hits) + 1) if str(n) not in applied]


class PendingHit(Exception):
    """Roll back the provisional claim. No hit or Tough Guy payment has been spent."""

    def __init__(self, inv, damage, chosen, amounts):
        self.inv, self.cid, self.chosen = inv, damage.campaign_id, chosen
        self.expect, self.amounts = menu_expect(damage, chosen), amounts


class ZeroHits(PendingHit):
    def __init__(self, inv, damage, chosen, amounts, hits, seen):
        super().__init__(inv, damage, chosen, amounts)
        self.hits, self.seen = hits, seen


def pending_choice(parent, lang, request, pending, ring):
    from apps.discord_bot.sanity_day_views import send_parts
    from apps.discord_bot.pulp_failures import HitChoice
    investigator_id = pending.inv.id
    def write(tx, inv, reduce, hit=pending):
        try:
            return apply_damage(tx, tx.presser, parent.damage_id, inv.id, hit.chosen, hit.expect,
                                resistance=True, reduce=reduce, amounts=hit.amounts, ring=ring)
        except InvalidState as exc:
            why = exc.args[0]
            if getattr(why, "code", None) in ("fx13y_hits_taken", "fx18x_already", "fx13y_barrels_one_target"):
                raise InvalidState(Msg("fx18f1_retry", why=why)) from exc
            if getattr(why, "code", None) == "fx15l_hits_changed":
                raise InvalidState(Msg("fx18f1_changed")) from exc
            raise

    async def post(it, result, note):
        text, view = applied_post(parent.db_path, result, lang, str(it.id))
        if len(result.rows) == 1:
            res = result.rows[0][4]
            if res and res.zero_hit and (res.receipt.ignored or res.ruleset != PULP and not res.states):
                note = ""  # already in the hit line
        if result.changed:
            old, new = result.changed
            note = "\n".join(filter(None, (render("fx18f1_amount", lang, old=old, new=new), note)))
        await announcer.post(it, "\n".join(filter(None, (note, text))), view)
        await parent.refresh_distribution(it)

    if isinstance(pending, ZeroHits):
        from apps.discord_bot.zero_hit import ZeroChoice
        hits = [(render("fx18w_hit_id", lang, post=parent.damage_id, hit=n), loss)
                for n, loss in pending.hits]

        def apply(tx, hit=pending):
            return apply_damage(tx, tx.presser, parent.damage_id, investigator_id, hit.chosen, hit.expect,
                                amounts=hit.amounts, ring=ring)

        choice = ZeroChoice(parent.db_path, lang, pending.inv, pending.cid, request, hits, pending.seen,
                            apply, post)
        text = choice.prompt()
    else:
        choice = HitChoice(parent.db_path, lang, pending.inv, pending.cid, request, write, post)
        text = choice.prompt(" + ".join(map(str, pending.amounts)))
        if len(pending.amounts) > 1:
            text += "\n" + render("fx18p_many", lang)
    d = parent._damage()
    zero = isinstance(pending, ZeroHits)
    data = dict(chosen=pending.chosen, amounts=pending.amounts, expect=pending.expect, request=request, ring=ring,
                hits=getattr(pending, "hits", None), seen=getattr(pending, "seen", None))
    choice.ask(parent.db_path, "damage.zero" if zero else "damage.resist", "keeper" if zero else "either",
               campaign=pending.cid, user=pending.inv.owner_user_id, investigator=investigator_id, damage=d.id,
               roll=d.roll_id, data=data, premises={"hp": 0} if zero else None,
               amounts={"hp": pending.inv.hp}, prompt=text)
    return choice, text


async def apply_and_post(picker, interaction: discord.Interaction, investigator_id: int,
                         hit_numbers: Optional[Sequence[int]] = None, expect: Optional[dict] = None, *, ring=None) -> None:
    """The Keeper's Apply: the hits applied (all, or hit_numbers), the applied post, the damage post drawn again."""
    from apps.discord_bot.sanity_day_views import send_parts
    from cocbot.pulp.one_tx import one_tx
    parent, lang = picker.parent, picker.lang
    picker.used = True
    actor = interaction.user.id
    prefix = question = None
    try:
        with picker.answering(interaction, (investigator_id, hit_numbers, ring), selected=investigator_id) as conn:
            try:
                outcome = apply_damage(conn, actor, parent.damage_id, investigator_id, hit_numbers, expect,
                                       offer=True, ring=ring)
            except ZeroHits as zero:
                # The provisional claim rolled back. Write through the hit that reached zero now.
                first = zero.chosen.index(zero.hits[0][0])
                question = zero
                if first:
                    from apps.discord_bot.zero_hit import stamp
                    from cocbot.campaigns.service import CampaignService
                    prefix = apply_damage(conn, actor, parent.damage_id, investigator_id, zero.chosen[:first],
                                          zero.expect, split=True)
                    live = CampaignService(conn).entry(actor, zero.cid, investigator_id).investigator
                    question = ZeroHits(live, prefix.damage, zero.chosen[first:], zero.amounts[first:], zero.hits,
                                        stamp(conn, zero.cid, investigator_id))
            except PendingHit as hit:
                question = hit
            if question:
                from cocbot.db.connection import using_connection
                with using_connection(parent.db_path, conn):
                    choice, text = pending_choice(parent, lang, interaction.id, question, ring)
        if question:
            raise question
    except PendingHit as pending:
        picker.stop()
        await interaction.response.edit_message(content=render("pp_posted", lang), view=None)
        if prefix:
            text_so_far, view = applied_post(parent.db_path, prefix, lang, str(interaction.id))
            await announcer.post(interaction, text_so_far, view)
            await parent.refresh_distribution(interaction)
        await choice.present(interaction, text, followup=True, allowed_mentions=discord.AllowedMentions.none())
        return
    except CharacterError as e:
        picker.used = False
        if getattr(e.args[0] if e.args else None, "code", None) == "fx15l_hits_changed":
            await _menu_again(picker, interaction, investigator_id, _err(e, lang))
            return
        await _say(interaction, _err(e, lang))
        return
    picker.stop()
    text, view = applied_post(parent.db_path, outcome, lang, str(interaction.id))
    await interaction.response.edit_message(content=render("pp_posted", lang), view=None)
    try:
        await announcer.post(interaction, text, view)
    except discord.HTTPException:
        log.warning("Could not post applied damage %s", parent.damage_id)
        await interaction.followup.send(f"{render('pp_post_failed', lang)}\n{text}"[:2000], ephemeral=True)
    # Apply stays on the post once every hit is applied: a hit whose hit-point line the History
    # reverts can be applied again from it (a press while nothing is free is refused in words)
    await parent.refresh_distribution(interaction)


async def _menu_again(picker, interaction: discord.Interaction, investigator_id: int, refusal: str) -> None:
    """Luck changed the set after this menu was drawn: nothing was applied; the menu is drawn again
    from the post as it now stands, with the refusal above it."""
    parent, lang = picker.parent, picker.lang
    d = parent._damage()
    people = list(getattr(picker, "people", ()))
    left = _hits_left(d) if d is not None and d.detail.get("shots") and not d.detail.get("barrels") else []
    picker.stop()
    if d is not None and len(left) > 1:
        name = next((n for i, n, _ in people if str(i) == str(investigator_id)), "?")
        content, view = f"{refusal}\n{render('fx13c_pick_hits', lang, name=name)}", \
            HitPickView(parent, d, left, investigator_id, lang, people)
    elif d is not None and people:
        content, view = f"{refusal}\n{render('cb_apply_pick', lang)}", ApplyPickView(parent, people, lang)
    else:
        content, view = refusal, None
    await interaction.response.edit_message(content=content[:2000], view=view)


class BlastPickView(QuestionView):
    """The hero is fixed here. Apply reads the post again and claims only this hero's share."""

    def __init__(self, picker, d, iid):
        super().__init__(timeout=DAMAGE_WINDOW)
        self.parent, self.lang, self.people = picker.parent, picker.lang, picker.people
        self.used = False
        expect = menu_expect(d, [1])
        for divisor, key in BLAST_RINGS.items():
            title = label("fx18x_ring", self.lang, 80, share=Msg(key), amount=d.hits[0]["total"] // divisor)
            button = discord.ui.Button(label=title, style=discord.ButtonStyle.danger)

            async def pick(interaction, ring=divisor):
                if self.used:
                    await _say(interaction, render("nb_used", self.lang))
                    return
                await apply_and_post(self, interaction, iid, expect=expect, ring=ring)

            button.callback = pick
            self.add_item(button)
        damage_question(self, self.parent, d, "ring", iid=iid, data=menu_data(d, self.people))


class AutoTargetPickView(QuestionView):
    """Choose a whole target, even when only one target still has hits. The participant picker alone
    never accepts damage from a target the Keeper hasn't identified."""

    def __init__(self, picker: ApplyPickView, d: C.Damage, investigator_id: int, groups: dict):
        super().__init__(timeout=DAMAGE_WINDOW)
        self.parent, self.lang, self.people = picker.parent, picker.lang, picker.people
        self.used, self.investigator_id = False, investigator_id
        self.groups, self.damage = groups, d
        hits = d.hits
        # Past Critical no more volleys can hit, so the targets with hits fit a single select.
        opts = [discord.SelectOption(value=str(target), label=label(
            "fx18a_choice", self.lang, 100, n=target, hits=len(numbers),
            total=sum(hits[n - 1]["total"] for n in numbers))) for target, numbers in groups.items()]
        self.select = discord.ui.Select(options=opts)
        self.select.callback = self._picked
        self.add_item(self.select)
        damage_question(self, self.parent, d, "auto", iid=investigator_id, data=menu_data(d, self.people, groups=groups))

    async def _picked(self, interaction: discord.Interaction) -> None:
        if self.used or not self.select.values:
            await _say(interaction, render("nb_used", self.lang))
            return
        chosen = self.groups[int(self.select.values[0])]
        # apply_and_post reads this damage id again inside one_tx and checks every selected hit.
        await apply_and_post(self, interaction, self.investigator_id, chosen, menu_expect(self.damage, chosen))


class HitPickView(QuestionView):
    """Several shots, several hits: the Keeper picks which go to the participant chosen (private); the rest
    stay on the post for another Apply. Each choice names its hit (its shot and its damage), read
    again at the press."""

    def __init__(self, parent: DamageView, d: C.Damage, left: Sequence[int], investigator_id: int, lang: str,
                 people: Sequence = ()):
        super().__init__(timeout=DAMAGE_WINDOW)
        self.parent, self.lang, self.used, self.investigator_id = parent, lang, False, investigator_id
        self.people, self.d = list(people), d
        opts = [discord.SelectOption(label=label("fx13c_hit_option", lang, 100, shot=d.hits[n - 1].get("shot", n),
                                                 total=d.hits[n - 1]["total"]), value=str(n), default=True)
                for n in left[:25]]
        self.select = discord.ui.Select(placeholder=label("fx13c_pick_hits_ph", lang, 150), options=opts, row=0,
                                        min_values=1, max_values=len(opts))
        self.select.callback = self._picked  # type: ignore[assignment]
        self.add_item(self.select)
        damage_question(self, parent, d, "hits", iid=investigator_id, data=menu_data(d, self.people, left=left))

    async def _picked(self, interaction: discord.Interaction) -> None:
        values = getattr(self.select, "values", None) or []
        if not values or self.used:
            if self.used:
                await _say(interaction, f"⚠️ {render('nb_used', self.lang)}")
            return
        chosen = [int(v) for v in values]
        await apply_and_post(self, interaction, self.investigator_id, chosen, menu_expect(self.d, chosen))


# --- applying the damage --------------------------------------------------------------------------------------------

class Applied:
    def __init__(self, damage: C.Damage, name: str, own: Optional[int], rows, campaign_id: int, investigator_id: int,
                 soak: Optional[dict] = None, changed=None, adjusted_answers=None):
        self.adjusted_answers = adjusted_answers
        self.changed = changed
        self.damage, self.name, self.own, self.rows = damage, name, own, rows
        self.campaign_id, self.investigator_id = campaign_id, investigator_id
        self.soak = soak            # {"taken": n, "cost": Luck} a paid Tough Guy took off


def _paid_soak(conn, d: C.Damage, investigator_id: int) -> Optional[dict]:
    """(Pulp Cthulhu p. 24): the target's open Tough Guy payment this Apply draws on: one paid at or
    after the attack roll and not drawn on yet (paying first), or one held for this post (Apply Tough Guy pressed
    before the Apply) or already drawn on by another of its hits. A leftover from an earlier hit is not taken here on
    its own: the player chooses on the post (ours). "not drawn on yet" means not held or used anywhere
    (paid by the command): a payment made on another post is held for that post and is not taken here. {"event", "allowance", "cost", "key", "left", "payment"}; None."""
    from cocbot.pulp import tough_guy as TG
    p = TG.open_payment(conn, d.campaign_id, investigator_id)
    if p is None:
        return None
    bound = TG.bound_payment(conn, investigator_id, damage_id=d.id)  # a hit draws on one payment
    if bound is not None and bound != p.event:
        return None
    since = None
    if d.roll_id is not None:
        r = conn.execute("SELECT created_at FROM rolls WHERE roll_id=?", (int(d.roll_id),)).fetchone()
        since = r[0] if r else None
    if since is None:
        r = conn.execute("SELECT created_at FROM combat_damage WHERE damage_id=?", (d.id,)).fetchone()
        since = r[0] if r else None
    if not (TG.held_for(conn, p, investigator_id, d.id) or (p.fresh and p.created_at >= (since or ""))):
        return None
    return {"event": p.event, "allowance": p.allowance, "cost": p.cost, "key": p.key, "left": p.left, "payment": p}


def _hit_id(d: C.Damage, n: int):
    """What names hit n of a post (its shot or volley and its damage), None past the end."""
    if not 1 <= int(n) <= len(d.hits):
        return None
    h = d.hits[int(n) - 1]
    return [h.get("shot"), h.get("volley"), h.get("total")]


def menu_expect(d: C.Damage, hit_numbers: Sequence[int] = ()) -> dict:
    """What an Apply menu was drawn for: the set's Luck version and the hits it names."""
    return {"version": int(d.detail.get("luck_version") or 0), "hits": {int(n): _hit_id(d, n) for n in hit_numbers}}


def _claim_hits(conn, d, actor_id, investigator_id, name, hit_numbers, ring, split=False):
    """Return hit numbers and totals for this Apply. A blast has one roll and one receipt per hero.
    Its applied_hits and tough keys are investigator ids, so History can free each independently."""
    applied = dict(d.detail.get("applied_hits") or {})
    if d.detail.get("blast_yards"):
        if ring not in BLAST_RINGS or len(d.hits) != 1:
            raise InvalidState(Msg("fx15l_hits_changed"))
        if str(investigator_id) in applied:
            raise InvalidState(Msg("fx18x_already", name=name))
        applied[str(investigator_id)] = [int(investigator_id), name, d.armour, ring]
        conn.execute("UPDATE combat_damage SET detail_json=? WHERE damage_id=?",
                     (json.dumps(dict(d.detail, applied_hits=applied), ensure_ascii=False, sort_keys=True), d.id))
        return [1], [dict(d.hits[0], total=d.hits[0]["total"] // ring)]
    if ring is not None:
        raise InvalidState(Msg("fx15l_hits_changed"))
    remaining = [n for n in range(1, len(d.hits) + 1) if str(n) not in applied]
    chosen = sorted({int(n) for n in hit_numbers}) if hit_numbers else remaining
    if hit_numbers and d.applied_to is not None:     # a chooser opened before the post was done
        whole = [int(d.applied_to), _name_of_conn(conn, int(d.applied_to))]
        gone = [n for n in chosen if 1 <= n <= len(d.hits)]
        raise InvalidState(Msg("fx13y_hits_taken", hits=", ".join(str(n) for n in gone) or "?",
                               who=", ".join(dict.fromkeys((applied.get(str(n)) or whole)[1] for n in gone))
                               or whole[1]))
    if hit_numbers and any(str(n) in applied for n in chosen):   # each hit is checked at the press
        gone = [n for n in chosen if str(n) in applied]
        raise InvalidState(Msg("fx13y_hits_taken", hits=", ".join(str(n) for n in gone),
                               who=", ".join(dict.fromkeys(applied[str(n)][1] for n in gone))))
    if d.detail.get("barrels") and ((chosen != remaining and not split)
                                    or any(v[0] != investigator_id for v in applied.values())):
        raise InvalidState(Msg("fx13y_barrels_one_target"))
    if d.applied_to is None and (not chosen or any(n not in remaining for n in chosen)):
        raise InvalidState(Msg("fx13c_hits_taken"))
    if chosen != remaining or applied:               # hit by hit; the post is done with its last hit
        for n in chosen:        # with the armour typed at this Apply, kept for the hit
            applied[str(n)] = [int(investigator_id), name, d.armour]
        conn.execute("UPDATE combat_damage SET detail_json=? WHERE damage_id=?",
                     (json.dumps(dict(d.detail, applied_hits=applied), ensure_ascii=False, sort_keys=True), d.id))
    if chosen == remaining and not C.claim_apply(conn, d.id, investigator_id, actor_id):
        raise InvalidState(Msg("cb_applied_already", name=_name_of_conn(conn, d.applied_to or investigator_id)))
    return chosen, d.hits


def apply_damage(conn, actor_id, damage_id, investigator_id, *args, **kwargs):
    """Claim, payment, hits and their receipts stand or fall together."""
    from cocbot.pulp.one_tx import Shared, one_tx
    with one_tx(conn) as tx:
        result = _apply_damage(Shared(tx), actor_id, damage_id, investigator_id, *args, **kwargs)
        if C.damage_complete(tx, C.damage_by_id(tx, damage_id)):
            from cocbot.campaigns.questions import finish
            for row in tx.execute("SELECT question_id FROM questions WHERE damage_id=? AND kind='damage.post' "
                                  "AND status='open'", (damage_id,)).fetchall():
                finish(tx, row[0], "answered", actor_id, "applied")
        return result


def _apply_damage(conn, actor_id: object, damage_id: int, investigator_id: int,
                 hit_numbers: Optional[Sequence[int]] = None, expect: Optional[dict] = None, *,
                 offer=False, reduce=None, amounts=None, ring=None, split=False, resistance=False) -> Applied:
    """The damage of a post applied to one active participant by a Keeper of its campaign: each hit, less the armour
    typed on the post and the participant's own armour, one call of the campaign's hit-point writer (quick_adjust, as
    /keeper adjust), in order, so the wound rules judge each hit. Once per damage post; hit_numbers (1-based)
    applies only those hits (several shots at several targets), each hit once, the post done when every hit is. Rows:
    (hit number, total, after armour, after own armour, QuickResult or None for nothing that got through)."""
    from cocbot.campaigns.quick_adjust import quick_adjust
    from cocbot.campaigns.service import CampaignService
    from cocbot.characters.sheet_rest import load
    d = C.damage_by_id(conn, damage_id)
    if d is None or d.campaign_id is None:
        raise NotFound(Msg("cb_damage_gone"))
    from cocbot.campaigns.standing import require            # an ended campaign, a hero gone
    require(conn, d.campaign_id, investigator_id)            # the TARGET in it, not the attacker
    svc = CampaignService(conn)
    def resolve(s):
        if resistance:
            p = s._participant(d.campaign_id, investigator_id)
            if p and p.status == "active" and str(p.user_id) == str(actor_id):
                return s._campaign(d.campaign_id), s._view(p)
        return s.require_keeper(actor_id, d.campaign_id), s.entry(actor_id, d.campaign_id, investigator_id).investigator

    _, target = resolve(svc)
    from cocbot.campaigns import hits as pipeline
    changed = None
    own = load(conn, investigator_id).armour
    d = free_reverted(conn, d.id) or d                # read as it stands, reverted hits free
    if expect is not None and (int(d.detail.get("luck_version") or 0) != int(expect.get("version") or 0) or any(
            _hit_id(d, n) != want for n, want in (expect.get("hits") or {}).items())):
        raise InvalidState(Msg("fx18f1_changed" if amounts is not None else "fx15l_hits_changed"))
    chosen, hits = _claim_hits(conn, d, actor_id, investigator_id, target.name, hit_numbers, ring, split)
    soak = _paid_soak(conn, d, investigator_id)       # a paid Tough Guy, drawn on here
    left = 0
    reserved = None
    if soak is not None:                              # the receipt's own question
        from cocbot.pulp.amnesia import refusal as suspended
        if svc.channel_rules(d.campaign_id)[1].ruleset != PULP:
            soak = dict(soak, left_out=Msg("cs_c_soak_no_talents", name=target.name))
        else:
            why = suspended(conn, investigator_id, soak["key"])
            if why is not None:
                soak = dict(soak, left_out=why)
    if soak is not None and soak.get("left_out") is not None:
        pass                                          # left out: not taken off, not used up
    elif soak is not None:                            # the points this Apply takes, written now
        from cocbot.pulp import tough_guy as TG
        left = soak["left"]
    plans = list(pipeline.attack_plans(conn, d.campaign_id, target,
                                       (hits[n - 1]["total"] for n in chosen), d.armour, own, left))
    planned = sum(r.after_own - r.after_tough for r in plans)
    if planned:
        reserved = TG.record(conn, TG.USE, soak["payment"], investigator_id, actor_id, planned, damage_id=d.id)
    pending = [r.damage for r in plans]
    if amounts is not None and amounts != pending:
        changed = (" + ".join(map(str, amounts)), " + ".join(map(str, pending)))
    adjusted_answers = None
    rulings = getattr(conn, "zero_rulings", None)
    if amounts is not None and rulings and rulings[:2] == (d.campaign_id, investigator_id):
        # The ruling follows the first hit still getting through the current defences.
        kill, keeper = rulings[2][0][1:]
        rulings[2][:] = [(n, kill and i == 0, keeper) for i, n in enumerate(n for n in pending if n)]
        adjusted_answers = list(rulings[2])
    if offer:
        from apps.discord_bot.zero_hit import stamp
        questions = [(n, r.damage) for n, r in zip(chosen, plans) if r.question == "zero"]
        if questions:
            raise ZeroHits(target, d, chosen, pending, questions,
                           stamp(conn, d.campaign_id, investigator_id))
        if any(r.question == "resist" for r in plans):
            raise PendingHit(target, d, chosen, pending)
    from cocbot.pulp.tough_guy import mark
    since = mark(conn)                                    # every line this Apply writes is the post's
    rows = []

    def hit_reason(n):
        if d.detail.get("typed_attack"):
            return render("fx18x_npc_reason", "en", id=d.roll_id)
        weapon = d.weapon_name or "unarmed"
        return (f"{weapon}: hit {n} of {len(hits)}" if len(hits) > 1 else f"{weapon}: damage")[:200]

    taken = 0
    tough = []
    for n, preview in zip(chosen, plans):
        inv = resolve(svc)[1]
        receipt = pipeline.plan(conn, d.campaign_id, inv, "attack", preview.amount, armour=d.armour,
                                own=own, tough=left, reduce=reduce, continuation=bool(rows), hit_roll=d.hit_roll(n))
        off = receipt.after_own - receipt.after_tough
        amount = receipt.damage
        left -= off
        taken += off
        res = quick_adjust(conn, actor_id, resolve, {"hp": f"-{amount}"}, reason=hit_reason(n),
                           source="attack", planned=receipt, expected={"hp": inv.hp})
        rows.append((n, receipt.amount, receipt.after_armour, amount, res if amount else None))
        tough.append((n, res.hp_event_id, amount + off, off))
    if tough:                                             # the post learns the lines it wrote
        from cocbot.pulp import tough_guy as TG
        written = [TG.Hit(investigator_id if ring else n, ev, f, off, hit_reason(n))
                   for n, ev, f, off in tough]
        TG.store_hits(conn, d.id, investigator_id, written,
                      TG.lines_since(conn, d.campaign_id, investigator_id, since))   # a hit at 0's line too
        if reserved is not None:                          # the use row says what each hit really took
            TG.finish_use(conn, reserved, written)
    if soak is not None and soak.get("left_out") is None:
        soak = dict(soak, taken=taken)
    return Applied(C.damage_by_id(conn, d.id), target.name, own, rows, d.campaign_id, investigator_id,
                   soak, changed, adjusted_answers)


def _name_of_conn(conn, investigator_id: int) -> str:
    inv = _investigator(conn, investigator_id)
    return inv.name if inv is not None else f"#{investigator_id}"


def applied_post(db_path: str, a: Applied, lang: str, key: str):
    """(text, view) of the applied damage: one block per hit with the writer's own result lines and the states it
    set, and the buttons of the states held after the last hit only (a Dying a later Dead replaced brings none; a
    big hit's Roll CON only while nobody has fallen and no later hit has come since). With several hits, a hit's own
    line pointing to a button below is left out and the buttons on the post are said once, at the end."""
    from apps.discord_bot.pulp_next import con_view, dying_view, join_views
    from cocbot.pulp.states import DEAD, DYING, UNCONSCIOUS_CON, UNCONSCIOUS_ZERO, held
    written = [r for r in a.rows if r[4] is not None]
    states = [c for r in written for c in r[4].states]
    with get_conn(db_path) as conn:
        final = held(conn, a.campaign_id, a.investigator_id)
    kept = tuple(c for c in states if c.added and c.key in final and (DEAD not in final or c.key == DEAD))
    dying = dying_view(db_path, kept, lang, key) if kept else None
    if dying is not None and type(dying).__name__ == "MajorConView":
        from apps.discord_bot.wound_views import hit_gone
        if hit_gone(db_path, a.campaign_id, a.investigator_id, dying.hit_event, final) is not None:
            dying = None                                                 # a later hit came after the Major Wound
    con = None
    if not ({DYING, DEAD, UNCONSCIOUS_ZERO, UNCONSCIOUS_CON} & set(final)) and type(dying).__name__ != "MajorConView":
        for n, total, after, amount, res in reversed(written):
            if res.hp_event_id is not None:
                con = con_view(db_path, a.campaign_id, a.investigator_id, res.hp_event_id, lang, f"{key}:{n}")
                if con is not None:
                    break
    try:
        view = join_views(dying, con)
    except ValueError:
        view = dying or con
    tail = _button_kind(dying, con)
    return "\n".join(per_lang(lang, lambda l: _applied_lines(a, l, kept, tail, final))), view


def _button_kind(dying, con) -> Optional[str]:
    """Which wound button the applied post carries, for its closing line (None: none that a hit's line names)."""
    name = type(dying).__name__ if dying is not None else ""
    if name == "MajorConView":
        return "major"
    if name == "StabilisedView":
        return "stabilised"
    if name == "StdDyingView" or (name == "DyingView" and getattr(dying, "con_button", None) is not None):
        return "dying"
    return None


def _below_hints(changes, lang: str) -> dict:
    """The lines a hit's result says that point to a button below (a line: its stand-in, or None to leave it out)."""
    from cocbot.pulp.states import DYING, MAJOR_WOUND, STABILISED
    out: dict = {}
    for c in changes or ():
        if not (c.added or c.restored):
            continue
        std = getattr(c, "std", False)
        if c.key == DYING:
            out[render("s3_dying_hint" if std else "s1_dying_hint", lang, name=c.name)] = None
        elif c.key == STABILISED:
            out[render("s3_stabilised_hint", lang, name=c.name)] = None
        elif c.key == MAJOR_WOUND and std:
            half = getattr(c, "half", None)
            line = render("s3_major", lang, name=c.name, half=half)
            out[line] = render("cb_major_line", lang, name=c.name, half=half)
    return out


def _applied_lines(a: "Applied", lang: str, kept=(), tail: Optional[str] = None, final=None) -> List[str]:
    from cocbot.ui.quick_adjust_text import result_text
    d = a.damage
    many = len(a.rows) > 1
    head = render("cb_applied_head" if many else "cb_applied_head_one", lang,
                  weapon=_damage_weapon(d, lang), name=a.name, hits=len(a.rows))
    lines = [head]
    from cocbot.ui.quick_adjust_text import format_hit
    protection = format_hit(lang, source="attack", name=a.name, armour=d.armour, own=a.own)
    if protection.armour:
        lines.append(protection.armour)
    if a.soak is not None and a.soak.get("left_out") is not None:
        lines.append(render("cs_c_soak_left_out", lang, name=a.name, cost=a.soak["cost"],
                            why=localize(a.soak["left_out"], lang)))
    elif a.soak is not None:                              # Tough Guy, paid and taken off here
        lines.append(render("sw_c_soak_taken", lang, name=a.name, cost=a.soak["cost"], taken=a.soak.get("taken", 0),
                            most=a.soak["allowance"]))
    for n, total, after, amount, res in a.rows:
        if res and res.zero_hit and (res.receipt.ignored or res.ruleset != PULP and not res.states):
            lines.append(render("fx18w_ignore", lang, n=amount))
            continue
        prefix = render("cb_applied_hit", lang, n=n, total=total, amount=amount) if many else \
            render("cb_applied_one", lang, total=total, amount=amount)
        if res is None:
            lines.append(prefix + " " + render("cb_applied_nothing", lang))
            continue
        lines.append(prefix)
        text = result_text(res, lang, insanity_line=False, final=final)
        if many:                                                  # the buttons are said once, below
            hints = _below_hints(res.states, lang)
            text = "\n".join(hints[x] if x in hints else x for x in text.split("\n") if hints.get(x, x) is not None)
        if text:
            lines.append(text)
    if many:
        lines.append(_tail_line(tail, kept, a.name, lang))
    return lines


def _tail_line(tail: Optional[str], kept, name: str, lang: str) -> str:
    """The applied post's closing line with several hits: the buttons it carries, for the states held after the last
    hit."""
    std = any(getattr(c, "std", False) for c in kept)
    if tail == "dying":
        return render("s3_dying_hint" if std else "s1_dying_hint", lang, name=name)
    if tail == "stabilised":
        return render("s3_stabilised_hint", lang, name=name)
    if tail == "major":
        return render("cb_major_con_below", lang, name=name)
    return render("cb_applied_end", lang)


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
        add_damage_buttons(self, db_path, roll, lang, choices)
        self.damage_buttons[0].custom_id = f"opposed_damage:{roll.id}:{self.damage_buttons[0].custom_id}"

    async def on_timeout(self) -> None:
        from apps.discord_bot.pulp_next import drop_buttons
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


# --- the armour note on the Keeper's other ways of hitting ----------------------------------------------------------

__all__ = ["DamageView", "OpposedDamageView", "add_damage_buttons", "apply_damage", "applied_post", "armour_note", "auto_fire", "damage_gate",
           "auto_fire_roll", "band_dice", "damage_choices", "damage_text", "opposed_damage", "opposed_damage_line", "press_damage",
           "range_line", "redraw_post", "result_lines", "roll_damage"]
