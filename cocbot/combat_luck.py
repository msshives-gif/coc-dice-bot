"""Luck on one roll of a set of several shots in a round or of a volley of automatic fire (docs/ROLLS.md
"Luck in combat"). The Luck itself is spent as on any roll (RollService.spend_luck); what follows from the roll's new
result is settled here, in the spend's own transaction (apps.discord_bot.play.rolls.luck_views.LuckConfirmView, one_tx):

* a shot: a miss bought to a hit has its damage rolled now, for that shot only; a hit raised to an Extreme success has
  its damage rolled again at its new kind (impale or maximum; very long range keeps the plain hit, as at the roll);
* a volley: how many of its bullets hit and how many impale are settled again (Keeper Rulebook pp. 114-116), its own
  bullets' damage rolled again; the other volleys stay as rolled.

The rounds fired, a jam and where it stopped the set never change. Refused once any hit of the set was applied.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Optional

from cocbot import combat_fire, combat_hits
from cocbot import combat as C
from cocbot.rolls.outcome import outcome
from engine.errors import InvalidState
from engine.text.i18n import Msg, age_seconds


def set_of(conn: sqlite3.Connection, roll_id: int):
    """(the shots or automatic-fire post this roll was rolled for, its row of the roll) or None."""
    r = conn.execute("SELECT damage_id FROM combat_damage WHERE (request_key LIKE 'shots:%' OR request_key LIKE 'auto:%') "
                     "AND roll_id<=? ORDER BY roll_id DESC LIMIT 1", (int(roll_id),)).fetchone()
    if not r:
        return None
    d = C.damage_by_id(conn, int(r[0]))
    v = next((v for v in d.detail.get("volleys") or () if v.get("roll_id") == int(roll_id)), None) if d else None
    return (d, v) if v is not None else None


def in_newest_set(conn: sqlite3.Connection, roll) -> bool:
    """The "latest roll" rule for a set: the roll is one of a set, and every roll its roller made with that
    investigator after it belongs to the same set."""
    got = set_of(conn, roll.id)
    if got is None:
        return False
    ids = {int(v["roll_id"]) for v in got[0].detail.get("volleys") or () if v.get("roll_id") is not None}
    later = conn.execute("SELECT roll_id FROM rolls WHERE user_id=? AND investigator_id IS ? AND roll_id>?",
                         (roll.user_id, roll.investigator_id, roll.id)).fetchall()
    return all(int(r[0]) in ids for r in later)


def refusal(conn: sqlite3.Connection, roll_id: int) -> Optional[str]:
    """Why Luck cannot change this roll of a set (a message code), else None: a hit of the set was applied; a volley
    that needed a critical (Luck buys none); a volley of a post stored before its bullets were tagged by volley."""
    got = set_of(conn, roll_id)
    if got is None:
        return None
    d, v = got
    if d.applied_to is not None or d.detail.get("applied_hits"):
        return "b15l_luck_applied"
    if d.detail.get("auto"):
        if v.get("difficulty") == "critical":
            return "b15l_luck_critical"
        if any("volley" not in h for h in d.hits):
            return "b15l_luck_old_post"
    return None


def _terms(det: dict):
    alts = C.parse_formula(det.get("formula") or "")
    return combat_hits.band_formula(alts, det.get("band") or None)[0] if alts else None


def _bonus(conn: sqlite3.Connection, d, det: dict):
    from cocbot.db import repo_investigators
    inv = repo_investigators.get(conn, int(d.investigator_id)) if d.investigator_id is not None else None
    return C.db_terms(inv.derived().damage_bonus if inv is not None else None, det.get("share") or "")


def _shot(conn, d, v: dict, roll, result) -> bool:
    """A shot's row and its hit settled again from the roll's new result; whether its damage was rolled now."""
    det = d.detail
    if not result.passed:
        return False
    extreme = result.extreme
    if extreme and det.get("band") == "very_long" and roll.natural != 1 \
            and not det.get("spread"):          # a shotgun's shot (written with the set)
        extreme, v["vl"] = False, True
    kind = (C.IMPALE if det.get("impales") else C.MAXIMUM) if extreme else C.NORMAL
    if v.get("hits") and v.get("kind") == kind:
        return False
    v["hits"], v["kind"] = 1, kind
    terms = _terms(det)
    if terms is None or det.get("unreadable"):
        return False
    hit = combat_hits.roll_hit(terms, _bonus(conn, d, det), kind)
    hit["shot"] = v["n"]
    hits = [h for h in det.get("hits") or () if h.get("shot") != v["n"]] + [hit]
    det["hits"] = sorted(hits, key=lambda h: int(h.get("shot") or 0))
    return True


def _volley(conn, d, v: dict, roll, result) -> bool:
    """A volley's hits and impales settled again (Keeper Rulebook p. 116) and its own bullets' damage rolled again."""
    det = d.detail
    n_hit, n_imp = combat_fire.volley_hits(int(v["bullets"]), result.passed, result.extreme, v.get("difficulty"),
                                 roll.natural)
    if not det.get("impales"):
        n_imp = 0
    if (n_hit, n_imp) == (v.get("hits"), v.get("impales")):
        return False
    v["hits"], v["impales"] = n_hit, n_imp
    terms = _terms(det)
    if terms is None or det.get("unreadable"):
        return False
    new = []
    for i in range(n_hit):
        hit = combat_hits.roll_hit(terms, [], C.IMPALE if i < n_imp else C.NORMAL)
        hit["volley"] = v["n"]
        new.append(hit)
    hits = det.get("hits") or []
    det["hits"] = [h for h in hits if h["volley"] < v["n"]] + new + [h for h in hits if h["volley"] > v["n"]]
    # Preserve the saved post's summary of the previous grades. Only the result above decides damage.
    det["extreme_any"] = any(x.get("hits") and x.get("level") in ("EXTREME", "CRITICAL") for x in det["volleys"])
    return True


def rejudge(conn: sqlite3.Connection, roll, *, ruling=False) -> Optional[dict]:
    """After Luck on a roll of a set, inside the spend's transaction: its row and its damage settled again and the post
    stored. None for a roll of no set. Returns {"damage_id", "n" (shot or volley), "rolled": damage rolled now}."""
    got = set_of(conn, roll.id)
    if got is None:
        return None
    d, v = got
    if refusal(conn, roll.id) is not None:           # checked again here: the spend's own refusal read it first
        raise InvalidState(Msg("b15l_luck_applied"))
    from cocbot.pulp.runs import describe_set_roll
    result = outcome(roll)
    describe_set_roll(conn, roll, v, result)
    rolled = (_shot if d.detail.get("shots") else _volley)(conn, d, v, roll, result)
    # an Apply menu opened before this names hits that may have moved; it checks this at its press
    d.detail["luck_version"] = int(d.detail.get("luck_version") or 0) + 1
    v["level"] = result.rolled.name
    if not ruling:
        v["luck"] = {"cost": int(roll.luck_spent), "effective": int(roll.effective)}
    d.detail["hit_count"] = sum(int(x.get("hits") or 0) for x in d.detail.get("volleys") or ())
    if d.detail.get("run") and not d.detail["run"].get("left"):     # the set's run judged again
        from cocbot.pulp.runs import set_summary
        d.detail["run"] = set_summary(conn, d)
    cur = conn.execute("UPDATE combat_damage SET detail_json=? WHERE damage_id=? AND applied_to IS NULL",
                       (json.dumps(d.detail), d.id))
    if cur.rowcount != 1:
        raise InvalidState(Msg("b15l_luck_applied"))
    return {"damage_id": d.id, "n": v["n"], "rolled": rolled}


def on_a_post(conn: sqlite3.Connection, roll) -> bool:
    """A side of an opposed roll or a roll of a set of shots or volleys: its Luck is spent from the
    post it is in (that post judged or settled again), and its damage comes from that post only."""
    return roll is not None and (roll.opposed_of is not None or set_of(conn, roll.id) is not None)


def special_refusal(conn: sqlite3.Connection, roll) -> Optional[str]:
    """Why a Pulp Luck spend of its own on a combat roll (the tie of two Extremes bought down to 01,
    the 10 Luck to ignore a fumble or a jam) is refused now, by the limits ordinary Luck has (a message code; None: it
    may go ahead): the roll is the hero's latest (or of the newest set), within the window, no hit of its set applied
    and no damage rolled from its comparison."""
    from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
    from cocbot.rolls.service import RollService
    from cocbot.pulp.insane_failures import luck_refusal
    settled = luck_refusal(conn, roll)
    if settled:
        return settled
    svc = RollService(conn)
    if not svc._is_latest(roll):
        return "luck_not_latest"
    if age_seconds(roll.created_at, svc.clock()) > LUCK_WINDOW_SECONDS:
        return "luck_expired"
    got = set_of(conn, roll.id)
    if got is not None and (got[0].applied_to is not None or got[0].detail.get("applied_hits")):
        return "b15l_luck_applied"
    if roll.opposed_of is not None:
        sides = [int(r[0]) for r in conn.execute("SELECT roll_id FROM rolls WHERE opposed_of=?", (int(roll.opposed_of),))]
        if any(C.damage_rolled(conn, rid) for rid in sides):
            return "cb_luck_after_damage"
    return None


def after_spend(conn: sqlite3.Connection, roll, user_id: object) -> dict:
    """What follows Luck spent on a combat roll, in the spend's transaction: an opposed roll's comparison judged again
    (cocbot.rolls.opposed.after_side_luck) and a set's roll settled again (rejudge). {} for any other roll."""
    out: dict = {}
    if roll.opposed_of is not None:
        from cocbot.rolls.opposed import after_side_luck
        out["opposed"] = after_side_luck(conn, roll, user_id)
    got = rejudge(conn, roll)
    if got is not None:
        out["set"] = got
    return out


__all__ = ["after_spend", "in_newest_set", "on_a_post", "refusal", "rejudge", "set_of", "special_refusal"]
