"""Batch 15, lane L: Luck on one roll of a set of several shots in a round or of a volley of automatic fire (docs/ROLLS.md
"Luck in combat"). The Luck itself is spent as on any roll (RollService.spend_luck); what follows from the roll's new
result is settled here, in the spend's own transaction (apps/discord_bot/roll_views.LuckConfirmView, one_tx):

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

from cocbot import combat as C
from cocbot.characters.service import InvalidState
from cocbot.i18n import Msg
from cocbot.mechanics.checks import SuccessLevel

EXTREME = (SuccessLevel.EXTREME, SuccessLevel.CRITICAL)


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
    return C.band_formula(alts, det.get("band") or None)[0] if alts else None


def _bonus(conn: sqlite3.Connection, d, det: dict):
    from cocbot.db import repo_investigators
    inv = repo_investigators.get(conn, int(d.investigator_id)) if d.investigator_id is not None else None
    return C.db_terms(inv.derived().damage_bonus if inv is not None else None, det.get("share") or "")


def _shot(conn, d, v: dict, roll) -> bool:
    """A shot's row and its hit settled again from the roll's new result; whether its damage was rolled now."""
    det = d.detail
    if not roll.met:
        return False
    extreme = roll.effective_level in EXTREME
    if extreme and det.get("band") == "very_long" and roll.natural != 1:
        extreme, v["vl"] = False, True
    kind = (C.IMPALE if det.get("impales") else C.MAXIMUM) if extreme else C.NORMAL
    if v.get("hits") and v.get("kind") == kind:
        return False
    v["hits"], v["kind"] = 1, kind
    terms = _terms(det)
    if terms is None or det.get("unreadable"):
        return False
    hit = C.roll_hit(terms, _bonus(conn, d, det), kind)
    hit["shot"] = v["n"]
    hits = [h for h in det.get("hits") or () if h.get("shot") != v["n"]] + [hit]
    det["hits"] = sorted(hits, key=lambda h: int(h.get("shot") or 0))
    return True


def _volley(conn, d, v: dict, roll) -> bool:
    """A volley's hits and impales settled again (Keeper Rulebook p. 116) and its own bullets' damage rolled again."""
    det = d.detail
    n_hit, n_imp = C.volley_hits(int(v["bullets"]), roll.met, roll.effective_level in EXTREME, v.get("difficulty"),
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
        hit = C.roll_hit(terms, [], C.IMPALE if i < n_imp else C.NORMAL)
        hit["volley"] = v["n"]
        new.append(hit)
    hits = det.get("hits") or []
    det["hits"] = [h for h in hits if h["volley"] < v["n"]] + new + [h for h in hits if h["volley"] > v["n"]]
    det["extreme_any"] = any(x.get("hits") and x.get("level") in ("EXTREME", "CRITICAL") for x in det["volleys"])
    return True


def rejudge(conn: sqlite3.Connection, roll) -> Optional[dict]:
    """After Luck on a roll of a set, inside the spend's transaction: its row and its damage settled again and the post
    stored. None for a roll of no set. Returns {"damage_id", "n" (shot or volley), "rolled": damage rolled now}."""
    got = set_of(conn, roll.id)
    if got is None:
        return None
    d, v = got
    if refusal(conn, roll.id) is not None:           # checked again here: the spend's own refusal read it first
        raise InvalidState(Msg("b15l_luck_applied"))
    rolled = (_shot if d.detail.get("shots") else _volley)(conn, d, v, roll)
    v["level"] = roll.effective_level.name
    v["luck"] = {"cost": int(roll.luck_spent), "effective": int(roll.effective)}
    d.detail["hit_count"] = sum(int(x.get("hits") or 0) for x in d.detail.get("volleys") or ())
    cur = conn.execute("UPDATE combat_damage SET detail_json=? WHERE damage_id=? AND applied_to IS NULL",
                       (json.dumps(d.detail), d.id))
    if cur.rowcount != 1:
        raise InvalidState(Msg("b15l_luck_applied"))
    return {"damage_id": d.id, "n": v["n"], "rolled": rolled}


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


__all__ = ["after_spend", "in_newest_set", "refusal", "rejudge", "set_of"]
