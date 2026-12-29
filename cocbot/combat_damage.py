"""Damage choices, permission checks and damage rolls for a single attack."""
from __future__ import annotations

from typing import List, Optional, Tuple

from cocbot import combat_attacks, combat_hits
from cocbot import combat as C
from cocbot import weapon_list as WL
from cocbot.campaigns.standing import (may_roll_damage, opposed_number as _opposed_number, require_active,
                                       require_roll, roll_campaign)
from engine.errors import InvalidState, NotFound
from engine.text.i18n import Msg, render
from cocbot.rolls.outcome import outcome
from cocbot.combat_pick import of_roll, live_weapon
from cocbot.pulp.runs import (stray_roll,       # Insane accuracy's missed shot (P p. 77)
                              failed_dodge)
from cocbot.rolls.opposed import answered
from cocbot.rolls.service import RollService
from cocbot.db import repo_investigators
from engine.storage.one_tx import one_tx
from engine.rolling import expression
from cocbot.pulp.roll_talents import chain
from engine.table import audience, recovery

PICK_KEY = "pick"               # the damage key of the weapon picked before the roll
NPC_KEY = "npc"                 # opposed combat only, damage supplied after the comparison
STRAY_KEY = "stray"             # Insane accuracy's missed shot (cocbot.pulp.runs)


# --- what a roll offers -----------------------------------------------------------------------------------------

def _pick(conn, roll):
    """The weapon picked before the roll (cocbot.combat_pick), None when none was asked."""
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
    if roll is not None and recovery.forfeited(conn, roll.id):
        return []
    if roll is not None and not opposed and roll.investigator_id is not None and roll.replaced_by is None:
        if stray_roll(conn, roll.id):
            pick = _pick(conn, roll)
            return [(STRAY_KEY, pick.name)] if pick is not None and pick.armed and pick.source != "unarmed" else []
    if roll is None:
        return []
    if opposed and _opposed_number(roll):
        out = answered(RollService(conn), roll.opposed_of)
        if (not roll.replaced_by and outcome(roll).passed and out and out.by in ("hit", "fought")
                and out.winner and out.winner.id == roll.id):
            return [(NPC_KEY, "")]
        return []
    if (opposed or not _number_roll(roll)) and _combat_roll(conn, roll, opposed) is None:
        return []
    pick = combat_attacks.damage_pick(conn, roll)
    if pick is None:
        return []
    return [(PICK_KEY, "" if pick.source == "unarmed" else pick.name)]


def _check_npc(conn, roll, actor):
    if roll is None or not _opposed_number(roll) or not may_roll_damage(conn, roll, actor):
        raise InvalidState(Msg("fx18x_npc_keeper"))
    damage_gate(conn, roll)
    if not damage_choices(conn, roll, opposed=True):
        raise InvalidState(_not_winner(conn, roll))


# --- rolling damage -----------------------------------------------------------------------------------------------

def _investigator(conn, investigator_id: int):
    return repo_investigators.get(conn, investigator_id)


def _name_of_conn(conn, investigator_id: int) -> str:
    inv = _investigator(conn, investigator_id)
    return inv.name if inv is not None else f"#{investigator_id}"


def roll_damage(conn, user_id: object, roll_id: int, key: str, opposed: bool = False,
                bonus: Optional[str] = None, npc=None) -> Tuple[C.Damage, bool]:
    """Return the damage row and whether this call rolled it, once per attack.

    Use the weapon saved at the attack or the Keeper's dice for an opposed NPC hit.
    The attack already spent its round. A numeric attack uses the typed bonus, if any,
    and belongs to the channel's campaign when the roller is its Keeper.
    """
    with one_tx(conn) as conn:
        roll = RollService(conn)._get(int(roll_id))
        if roll and str(roll.user_id) == str(user_id) and recovery.forfeited(conn, roll.id):
            raise InvalidState(Msg("archive_ended"))
        if key == NPC_KEY:
            _check_npc(conn, roll, user_id)
        elif roll is None or not may_roll_damage(conn, roll, user_id):
            from engine.table.results import previous_holder
            if roll and previous_holder(conn, roll.id, user_id):
                raise InvalidState(Msg("give_no_longer"))
            raise NotFound(Msg("cb_not_roller"))
        else:
            damage_gate(conn, roll)
        owner = roll.user_id                    # the damage stays the player's (Luck on it is theirs)
        rkey = f"dmg:{roll.id}:{key}"
        done = C.damage_by_key(conn, rkey)
        if done is not None:
            return done, False
        if opposed and key != NPC_KEY:                   # the side that wins now (after a Keeper's swap)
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
            if opposed and not combat_attacks.side_wins(conn, roll):  # the tie was broken with Luck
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
    if _opposed_number(roll):
        return roll.campaign_id
    camp = roll_campaign(roll)
    if camp is None and _number_roll(roll) and roll.campaign_id is not None:
        if audience.is_gm(conn, roll.campaign_id, user_id):
            camp = int(roll.campaign_id)
    return camp


def _not_winner(conn, roll, now=None) -> Msg:
    """Why this side of an opposed roll no longer wins, as it is true: the other side spent Luck and won a tie
    of two Extreme successes (sw_d_not_winner), or a Keeper said the other side attacked (fx12c_not_winner)."""
    if now is None and roll.opposed_of is not None:
        now = answered(RollService(conn), int(roll.opposed_of))
    if now is not None and now.winner is not None and outcome(now.winner).lowered_to_one \
            and outcome(now.first).level == outcome(now.second).level:
        return Msg("sw_d_not_winner")                   # the tie of two Extremes bought down to 01
    spent = [r for r in (now.first, now.second) if r.luck_spent] if now is not None else []
    if spent:                                           # an ordinary spend judged it again
        return Msg("fx15l_not_winner_luck", ids=", ".join(f"#{r.shown}" for r in spent),
                   who=", ".join(r.investigator_name or "?" for r in spent))
    if now is not None and combat_attacks.attacker_swapped(conn, now.first.id):
        return Msg("fx12c_not_winner")
    return Msg("fx13c_not_winner")


def _npc_detail(conn, roll, formula, impales, last_bonus):
    """Use /roll's grammar and limits. The Keeper identifies the bonus so an impale repeats only weapon terms."""
    try:
        parsed = expression.parse(formula, expression.named_terms())
    except expression.ExpressionError as e:
        if e.msg.code == "rd_invalid":
            raise InvalidState(Msg("fx18x_invalid")) from e
        raise InvalidState(e.msg) from e
    if expression.needs_character(parsed) or (last_bonus and len(parsed) < 2):
        raise InvalidState(Msg("fx18x_bonus_error"))
    terms = [C.Term(t.sign, "num" if t.kind == "number" else t.kind, t.count, t.sides, t.value) for t in parsed]
    bonus = [terms.pop()] if last_bonus else []
    detail = {"npc": True, "typed_attack": True, "formula": formula, "impales": impales, "notes": []}
    extreme = _opposed_extreme(conn, roll, outcome(roll).extreme, detail)
    kind = (C.IMPALE if impales else C.MAXIMUM) if extreme else C.NORMAL
    detail["hits"] = [combat_hits.roll_hit(terms, bonus, kind)]
    return detail


def _opposed_extreme(conn, roll, extreme, detail):
    """K p. 103 and P p. 78. The same judgement for a sheet weapon and a typed NPC attack."""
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
    imp, imp_src, imp_row = combat_hits.impales_why(fam, pick.skill or roll.subject_key, name, setting, formula,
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
    terms, idx = combat_hits.band_formula(alts, band)
    if len(alts) > 1:
        detail["notes"].append(f"alt:{idx}")
    inv = _investigator(conn, roll.investigator_id) if roll.investigator_id is not None else None
    share, share_src = combat_hits.share_why(fam, terms, name, weapon.db_share if weapon is not None else None,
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
    detail["used"] = combat_hits.formula_text(terms)
    extra, brutal = None, False
    if fam == C.MELEE and inv is not None:               # Heavy Hitter and Insane brutality (P pp. 25, 78)
        held = tuple(inv.talents or ())
        paid = _heavy_hitter_paid(conn, roll) if C.HH_KEY in held else None
        hh_off = C.talent_off(conn, inv, roll.rules.ruleset, C.HH_KEY, roll.created_at)
        if paid is not None and hh_off is None:
            extra = combat_hits.heavy_hitter_die(terms)
            detail["hh_event"] = paid
            detail["hh_die"] = combat_hits.term_text(extra) if extra is not None else None
        elif C.HH_KEY in held:                           # the post says whether Heavy Hitter was used
            detail["hh_unused"] = hh_off or "unpaid"
        brutal = "insane_brutality" in held
        why = C.talent_off(conn, inv, roll.rules.ruleset, "insane_brutality", roll.created_at)
        if brutal and why is not None:                   # left out, and said why
            brutal, detail["brutal_off"] = False, why
    if brutal:
        kept, other = combat_hits.brutal_hit(terms, bonus, kind, extra)
        detail["hits"] = [kept]
        detail["brutal"] = other
    else:
        detail["hits"] = [combat_hits.roll_hit(terms, bonus, kind, extra)]
    return detail, name, live


def _heavy_hitter_paid(conn, roll) -> Optional[int]:
    """(Pulp Cthulhu p. 25): the hero's Heavy Hitter payment (`/pulp talent_luck`) tied to this attack
    (to it or to a roll of its chain: cocbot.combat_attacks.heavy_hitter_target chose it at the payment): its pulp_events id,
    else None."""
    paid = combat_attacks.hh_paid_rolls(conn, int(roll.investigator_id))
    return next((paid[r] for r in chain(conn, int(roll.id)) if r in paid), None)
