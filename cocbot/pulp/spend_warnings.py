"""Lane Wn: say so before Luck or a heal is spent for nothing (docs/PULP.md section 7, "Luck or a heal spent for
nothing").

The bot informs here; the two refusals (fumble_refusal, halving_refusal: B14 L-7) are raised by the actions themselves.
Each function reads only what the bot records and answers a list of Msg lines
(empty: nothing to say); where the bot does not record what a case needs, it says nothing rather than guess:

* ignoring a fumble: the hero's latest roll in the Luck window (30 minutes). No roll, a roll that is not a fumble, or a
  fumble already ignored is said; a Firearms roll that is not a fumble says nothing (the bot does not know which weapon
  was fired, so it cannot tell a malfunction).
* staying conscious (sweep W, W2; p. 61): in a campaign, the spend buys something while the hero holds an Unconscious
  mark (a failed CON roll to stay conscious, or being knocked out) or is kept awake by a round already paid
  (cocbot.pulp.conscious); a hero awake with no mark, or marked Dead, is said. The round the bot believes it is: one
  more than the last round paid since the mark was lifted, else 1. On the personal sheet the bot keeps no record of
  wounds, so only the round is said, when a round was paid in the window.
* halving a Sanity loss: the hero's latest Sanity roll in the window; none, a success (halving, not Resilient alone),
  a reduction already made since it, or (in a campaign) a loss the Keeper already took on it.
* talents with a Luck cost: Master of Disguise's die is bought on the roll (/check declare:), so a spend alone adds it
  to no roll (Heavy Hitter with no melee hit to go to is refused, not warned: cocbot.combat). The other talents'
  moments (a drink, a poison, a round's damage, a fight, an item found) are not recorded: nothing is said.
* /pulp heal, said on its result (it has no confirmation): First Aid or Medicine with no success of that skill in the
  window (the caller's own rolls outside a campaign, any participant's in it), or a success whose Heal button was used
  or is still there; natural healing a second time in one game day of the campaign, or after the Keeper's A day's rest
  that day. The personal sheet has no game days: nothing is said there.
"""
from __future__ import annotations

import json
import sqlite3
from typing import List, Optional

from cocbot.i18n import Msg
from cocbot.mechanics.checks import SuccessLevel
from cocbot.rolls.rules import LUCK_WINDOW_SECONDS

MINUTES = LUCK_WINDOW_SECONDS // 60
_SINCE = f"strftime('%Y-%m-%dT%H:%M:%fZ','now','-{MINUTES} minutes')"
_AGO = "CAST(ROUND((julianday('now') - julianday({col})) * 1440) AS INTEGER)"
MELEE, FIREARMS = "combat", "shooting"           # skill_defs categories (as apps/discord_bot/pulp_next.py reads them)
HEAL_EVENT = "pulp_heal"                          # a roll's campaign healing (apps/discord_bot/pulp_next.py HEAL_EVENT)
# B10 fix, T1: a roll the player may not see (a concealed check the Keeper rolled for them, or any private roll) is
# never looked at here, so no warning or heal note names, numbers or describes it; a concealed check once posted is
# seen by the table, and counts. Every query of rolls below carries this.
_SEEN = ("(rolls.visibility='public' OR EXISTS (SELECT 1 FROM campaign_events ce WHERE ce.kind='concealed_post' "
         "AND ce.ref_id=rolls.roll_id))")


def _get(conn: sqlite3.Connection, roll_id: int):
    from cocbot.rolls.service import RollService
    return RollService(conn)._get(int(roll_id))


def latest_roll(conn: sqlite3.Connection, investigator_id: int, campaign_id: Optional[int], *, subject: str = ""):
    """The hero's latest roll in the Luck window where it acts now (its campaign, or no campaign); 'subject': a
    characteristic key (SAN) to look for that roll only."""
    sql = f"SELECT roll_id FROM rolls WHERE investigator_id=? AND campaign_id IS ? AND created_at >= {_SINCE} AND {_SEEN}"
    args: list = [int(investigator_id), campaign_id]
    if subject:
        sql += " AND subject_kind='characteristic' AND subject_key=?"
        args.append(subject)
    r = conn.execute(sql + " ORDER BY roll_id DESC LIMIT 1", args).fetchone()
    return None if r is None else _get(conn, int(r[0]))


def _category(conn: sqlite3.Connection, roll) -> Optional[str]:
    if roll.subject_kind != "skill" or not roll.subject_key:
        return None
    r = conn.execute("SELECT category_key FROM skill_defs WHERE key=?", (roll.subject_key,)).fetchone()
    return None if r is None else r[0]


def _first_of_chain(conn: sqlite3.Connection, roll_id: int) -> int:
    from cocbot.pulp.roll_talents import replaces
    rid, seen = int(roll_id), {int(roll_id)}
    while True:
        prev = replaces(conn, rid)
        if prev is None or prev in seen:
            return rid
        seen.add(prev)
        rid = prev


def _ago(minutes: int) -> Msg:
    return Msg("wn_ago_now") if int(minutes) < 1 else Msg("wn_ago", n=int(minutes))


def _level(roll) -> Msg:
    from cocbot.rolls.combined import shown_level       # fix FX16 B-4: a combined roll's verdict
    return Msg(f"lvl_{shown_level(roll).name}")


# --- 2.4 ignoring a fumble ----------------------------------------------------------------------------------------

def _fumbled_subject(roll):
    """A non-weapon fumble stands even when the other side of an Either roll succeeded."""
    if roll.combined:
        from cocbot.rolls.combined import first_name, natural_levels, natural_numbers
        for name, number, level in zip((first_name(roll), roll.combined.label), natural_numbers(roll), natural_levels(roll)):
            if level == SuccessLevel.FUMBLE:
                return name, number
    elif roll.natural_level == SuccessLevel.FUMBLE:
        return roll.subject_label, roll.natural
    return None


def ignore_fumble(conn: sqlite3.Connection, hero, cost: int) -> List[Msg]:
    inv, cid = hero.inv, hero.ctx.campaign.id if hero.ctx is not None else None
    roll = latest_roll(conn, inv.id, cid)
    if roll is None:
        return [Msg("wn_fumble_no_roll", name=inv.name, minutes=MINUTES, cost=cost)]
    fumble = _fumbled_subject(roll)
    if fumble:
        key = f"nb_fumble:{_first_of_chain(conn, roll.id)}"          # the roll's own button (pulp_next.fumble_key)
        typed = conn.execute("SELECT 1 FROM pulp_events WHERE kind='ignore_fumble' AND investigator_id=? AND "
                             "campaign_id IS ? AND created_at >= ? LIMIT 1", (inv.id, cid, roll.created_at)).fetchone()
        if typed is not None or conn.execute("SELECT 1 FROM pulp_events WHERE request_id=?", (key,)).fetchone():
            return [Msg("wn_fumble_done", name=inv.name, id=roll.id, subject=fumble[0], cost=cost)]
        return []
    if _category(conn, roll) == FIREARMS:            # a malfunction the bot cannot see: say nothing
        return []
    from cocbot.rolls.combined import shown_numbers, title
    return [Msg("wn_fumble_not", name=inv.name, id=roll.id, subject=title(roll) if roll.combined else roll.subject_label,
                natural=shown_numbers(roll, True), level=_level(roll), cost=cost)]


def fumble_refusal(conn: sqlite3.Connection, hero) -> Optional[Msg]:
    """B14 L-7(a) (Pulp Cthulhu pp. 61-62): the 10 Luck buys off a melee weapon's fumble or a firearm's malfunction; a
    natural fumble of any other roll cannot be avoided. The hero's latest roll in the window is such a fumble: refused
    in words (the rule reads the present state: a weapon's fumble rolled before it is not looked for). None: allowed
    (the warnings above say the rest)."""
    inv, cid = hero.inv, hero.ctx.campaign.id if hero.ctx is not None else None
    roll = latest_roll(conn, inv.id, cid)
    fumble = _fumbled_subject(roll) if roll else None
    if not fumble or _category(conn, roll) in (MELEE, FIREARMS):
        return None
    return Msg("b14l_fumble_not_weapon", name=inv.name, id=roll.id, subject=fumble[0], natural=f"{fumble[1]:02d}")


def halving_refusal(conn: sqlite3.Connection, hero) -> Optional[Msg]:
    """B14 L-7(b) (Pulp Cthulhu p. 61): halving a Sanity loss answers a failed Sanity roll. The hero's latest Sanity roll
    in the window succeeded: halving is refused in words (Resilient alone stays open). None: allowed (no Sanity roll in
    the window is warned about, not refused)."""
    inv, cid = hero.inv, hero.ctx.campaign.id if hero.ctx is not None else None
    roll = latest_roll(conn, inv.id, cid, subject="SAN")
    if roll is None or not roll.met:
        return None
    return Msg("b14l_san_passed", name=inv.name, id=roll.id, natural=f"{roll.natural:02d}")


# --- 2.6 staying conscious ----------------------------------------------------------------------------------------

def _last_round(conn: sqlite3.Connection, investigator_id: int, campaign_id: Optional[int], after: str):
    """(round, minutes ago) of the latest stay_conscious spend made at or after 'after' (a timestamp), or None."""
    r = conn.execute(f"SELECT detail_json, {_AGO.format(col='created_at')} FROM pulp_events WHERE kind='stay_conscious' "
                     "AND investigator_id=? AND campaign_id IS ? AND created_at >= ? ORDER BY event_id DESC LIMIT 1",
                     (int(investigator_id), campaign_id, after)).fetchone()
    if r is None:
        return None
    n = json.loads(r[0] or "{}").get("round_number")
    return None if n is None else (int(n), int(r[1]))


def stay_conscious(conn: sqlite3.Connection, hero, round_number: int, cost: int) -> List[Msg]:
    inv = hero.inv
    if hero.ctx is None:                              # the personal sheet keeps no wounds: the round only
        since = str(conn.execute(f"SELECT {_SINCE}").fetchone()[0])
        last = _last_round(conn, inv.id, None, since)
        out = [Msg("sw_w_wn_conscious_personal", name=inv.name)]    # sweep W review: said before Confirm
        if last is None or last[0] + 1 == round_number:
            return out
        return [Msg("wn_conscious_round", name=inv.name, typed=round_number, round=last[0] + 1, cost=cost,
                    why=Msg("wn_why_paid", last=last[0], ago=_ago(last[1])))] + out
    cid = hero.ctx.campaign.id
    # sweep W, W2 (p. 61): the spend answers a failed CON roll or being knocked out: it lifts an Unconscious mark, or
    # keeps going a round already paid; anything else buys nothing the bot can see
    from cocbot.pulp.conscious import live_lift, why_not
    from cocbot.rulesets import PULP
    why = why_not(conn, cid, inv.id)
    if why is not None:
        std = why == "awake" and hero.rules.ruleset != PULP      # B14 L-1: the 7e rule's own page
        return [Msg("b14l_wn_conscious_awake" if std else f"sw_w_wn_conscious_{why}", name=inv.name, cost=cost)]
    lifted = live_lift(conn, cid, inv.id)
    last = _last_round(conn, inv.id, cid, lifted[3]) if lifted is not None else None
    believed = 1 if last is None else last[0] + 1
    if believed == round_number:
        return []
    why_msg = Msg("wn_why_paid", last=last[0], ago=_ago(last[1])) if last is not None else Msg("sw_w_why_new")
    return [Msg("wn_conscious_round", name=inv.name, typed=round_number, round=believed, cost=cost, why=why_msg)]


# --- 2.5 halving a Sanity loss ------------------------------------------------------------------------------------

def halve_sanity(conn: sqlite3.Connection, hero, cost: int, halved: bool) -> List[Msg]:
    inv, cid = hero.inv, hero.ctx.campaign.id if hero.ctx is not None else None
    roll = latest_roll(conn, inv.id, cid, subject="SAN")
    if roll is None:
        return [Msg("wn_san_no_roll", name=inv.name, minutes=MINUTES, cost=cost)]
    out: List[Msg] = []
    if cid is not None:                               # B10 fix, T2: a loss the Keeper's form already took, any result
        from cocbot.campaigns.sanity_loss import standing_loss
        taken = standing_loss(conn, roll.id)
        if taken is not None:
            out.append(Msg("wn_san_taken", name=inv.name, id=taken.roll_id, loss=taken.lost) if taken.lost > 0 else
                       Msg("wn_san_taken_none", name=inv.name, id=taken.roll_id))
    if roll.met:
        # halving answers a failed roll (after a success it is refused: halving_refusal, B14 L-7(b)); Resilient
        # alone cancels any loss, a success's too
        return out
    done = conn.execute("SELECT 1 FROM pulp_events WHERE kind='halve_sanity' AND investigator_id=? AND campaign_id IS ? "
                        "AND created_at >= ? LIMIT 1", (inv.id, cid, roll.created_at)).fetchone()
    if done is not None:
        out.insert(0, Msg("wn_san_done", name=inv.name, id=roll.id, cost=cost))
    return out


# --- talents with a Luck cost (1.8) -------------------------------------------------------------------------------

DECLARED_ON_ROLL = ("master_of_disguise",)       # its Luck part is declared with /check: a spend alone adds no die
ON_MELEE_HIT = ("heavy_hitter",)                  # its Luck part answers a melee hit


def talent_spend(conn: sqlite3.Connection, hero, key: str, cost: int) -> List[Msg]:
    from cocbot.ui.pulp_text import talent_display
    if key in DECLARED_ON_ROLL:
        return [Msg("wn_talent_declare", talent=talent_display(key), cost=cost)]
    # fx13c: Heavy Hitter (ON_MELEE_HIT) is no longer warned about here: a payment with no melee hit to go to is
    # refused before any Luck is taken (cocbot.combat.heavy_hitter_target)
    return []


def scratch(conn: sqlite3.Connection, hero) -> List[Msg]:
    """Sweep W, W3 (p. 61): It's Only a Scratch on a hero marked Dying can still save them, where the
    Keeper allows it; the confirmation says to ask first (the spend is not refused)."""
    if hero.ctx is None:
        return []
    from cocbot.pulp.states import DYING, held
    if DYING in held(conn, hero.ctx.campaign.id, hero.inv.id):
        return [Msg("sw_w_wn_scratch_dying", name=hero.inv.name)]
    return []


def for_preview(conn: sqlite3.Connection, hero, kind: str, terms: dict, *, round_number: int = 0) -> List[Msg]:
    """The lines a confirmation shows first for 'kind' (PulpService.preview), from the action's own terms."""
    cost = int(terms.get("cost") or 0)          # type: ignore[call-overload]
    if kind == "scratch":
        return scratch(conn, hero)
    if kind == "ignore_fumble":
        return ignore_fumble(conn, hero, cost)
    if kind == "stay_conscious":
        return stay_conscious(conn, hero, int(round_number), cost)
    if kind == "halve_sanity":
        return halve_sanity(conn, hero, cost, bool(terms.get("halved")))
    if kind == "talent_spend":
        return talent_spend(conn, hero, str(terms.get("talent_key") or ""), cost)
    return []


# --- 2.15 /pulp heal (lines on its result) ------------------------------------------------------------------------

def heal_notes(conn: sqlite3.Connection, res, user_id: object) -> List[Msg]:
    """What the result of a typed /pulp heal adds (nothing for a replayed result)."""
    if getattr(res, "replayed", False):
        return []
    cid, kind = res.campaign_id, res.heal_kind
    if kind in ("first_aid", "medicine"):
        skill = Msg(f"wn_skill_{kind}")
        if cid is not None:
            where, args = "campaign_id=?", [int(cid)]
        else:
            where, args = "campaign_id IS NULL AND user_id=?", [str(user_id)]
        rows = conn.execute(f"SELECT roll_id FROM rolls WHERE {where} AND subject_kind='skill' AND subject_key=? AND "
                            f"created_at >= {_SINCE} AND {_SEEN} ORDER BY roll_id DESC", (*args, kind)).fetchall()
        rolls = [r for r in (_get(conn, int(x[0])) for x in rows) if r is not None and r.met and r.replaced_by is None]
        if not rolls:
            return [Msg("wn_heal_no_roll", skill=skill, minutes=MINUTES)]
        roll = rolls[0]
        concealed = conn.execute("SELECT visibility FROM rolls WHERE roll_id=?", (roll.id,)).fetchone()
        used = conn.execute("SELECT 1 FROM pulp_events WHERE request_id=? UNION ALL SELECT 1 FROM campaign_events "
                            "WHERE kind=? AND ref_id=?", (f"nb_heal:{roll.id}", HEAL_EVENT, roll.id)).fetchone()
        if not used and concealed is not None and concealed[0] != "public":
            return []                   # fix run Y, Y7: a concealed roll revealed carries no Heal button: nothing to say
        return [Msg("wn_heal_roll_used" if used else "wn_heal_roll_open", skill=skill, id=roll.id)]
    if kind != "natural" or cid is None:
        return []
    from cocbot.campaigns.sanity_day import _start_point, current_day, days_kept
    from cocbot.campaigns.wounds import REST_DAY
    day_event, day = current_day(conn, cid)
    start = _start_point(conn, cid, res.investigator_id)
    r = conn.execute("SELECT created_at FROM campaign_events WHERE event_id=?", (start,)).fetchone()
    out: List[Msg] = []
    if res.medicine_already_given:
        out.append(Msg("fx17c_med_given", name=res.investigator_name))
    elif res.medicine_success and not days_kept(conn, cid):
        out.append(Msg("fx17c_med_untracked", name=res.investigator_name))
    if r is not None:
        prior = conn.execute(f"SELECT {_AGO.format(col='created_at')} FROM pulp_events WHERE kind='heal' AND "
                             "investigator_id=? AND campaign_id=? AND event_id<? AND created_at >= ? AND "
                             "json_extract(detail_json, '$.heal_kind')='natural' ORDER BY event_id DESC LIMIT 1",
                             (res.investigator_id, cid, res.event_id, r[0])).fetchone()
        if prior is not None:
            out.append(Msg("wn_heal_second_day", name=res.investigator_name, day=day, ago=_ago(int(prior[0]))))
    rest = conn.execute("SELECT event_id, actor_user_id FROM campaign_events WHERE campaign_id=? AND kind=? AND ref_id=?",
                        (cid, REST_DAY, day_event)).fetchone() if day_event else None
    if rest is not None and _rest_healed(conn, cid, res.investigator_id, int(day_event), int(rest[0]), day):
        out.append(Msg("fx_y_heal_rest_given", name=res.investigator_name, day=day))     # fix run Y, Y7: a route that works
    return out


def _rest_healed(conn: sqlite3.Connection, campaign_id: int, investigator_id: int, day_event: int, rest_event: int,
                 day: int) -> bool:
    """B10 fix, T7: whether that day's rest healed this hero (its hit-point line, still standing, written with the rest:
    after the game day began and before the rest's own line, with the rest's reason in any reader's language). A hero
    the rest skipped (full health, a wound it does not heal) was not healed by it."""
    from cocbot.i18n import render
    reasons = {render("s3_rest_reason", lang, day=day)[:200] for lang in ("en", "zh", "both")}
    rows = conn.execute("SELECT reason FROM campaign_events WHERE campaign_id=? AND investigator_id=? AND kind='resource' "
                        "AND field='hp' AND event_id > ? AND event_id < ? AND reverted_by_event_id IS NULL",
                        (int(campaign_id), int(investigator_id), int(day_event), int(rest_event))).fetchall()
    return any(r[0] in reasons for r in rows)


# --- W4: things the Keeper should see -----------------------------------------------------------------------------

PSYCHIC_EVENT = "pulp_psychic_untalented"        # a campaign roll of a psychic skill by a hero without the talent


def psychic_untalented(conn: sqlite3.Connection, roll) -> bool:
    """A Pulp hero's roll of a psychic skill (one with a cost beside Psychic Power) while not holding the talent."""
    from cocbot.db import repo_investigators as repo
    from cocbot.pulp.psychic import TALENT, costs
    from cocbot.rulesets import PULP
    if roll is None or roll.investigator_id is None or roll.subject_kind != "skill" or roll.rules.ruleset != PULP:
        return False
    if roll.subject_key not in costs():
        return False
    from cocbot.pulp.psychic import other_power     # sweep S, S11: the talent names another power
    return (TALENT not in repo._talent_keys(conn, int(roll.investigator_id))
            or other_power(conn, roll.investigator_id, roll.subject_key) is not None)


__all__ = ["DECLARED_ON_ROLL", "MINUTES", "ON_MELEE_HIT", "PSYCHIC_EVENT", "for_preview", "halve_sanity", "heal_notes",
           "ignore_fumble", "latest_roll", "psychic_untalented", "stay_conscious", "talent_spend"]
