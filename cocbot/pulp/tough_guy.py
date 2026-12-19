"""Tough Guy (Pulp Cthulhu p. 24: 10 Luck, up to 5 points of damage in one combat round). Batch 15, lane T: the
payment is made, drawn on and ended from the hit's own post.

A payment is a pulp_events talent_spend row of a damage-reducing talent. Its points are spread over the hero's hits
until they are used up or the player ends the round (the owner's rule: no round clock, no automatic end). Every use
is a tough_guy_uses row (migration 132): "use" (points taken off a hit: a damage post's Apply or redo, a typed hit's
redo, the receipt's Enter the damage), "hold" (Apply Tough Guy pressed on a damage post before the Keeper applied it),
"end" (End of Tough Guy round). Ours: only the hero's newest payment in the campaign is ever open; an older one is
not drawn on again.

A hit already applied is taken again by redo(): its own hit-point lines are reverted newest first by the History's
revert (the wound marks it set or removed follow) and the hit is written again, less the points, through the
campaign's hit-point writer, all in one transaction. Refused in words when a later hit-point change of the hero
stands or the hit was reverted. A player's press may do this for the hit of their own hero only (the owner's call).
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, replace
from typing import List, Optional, Sequence, Tuple

from cocbot.characters.service import InvalidState, NotFound
from cocbot.i18n import Msg

USE, HOLD, END = "use", "hold", "end"


def latest_is_loss(conn: sqlite3.Connection, campaign_id: Optional[int], investigator_id: Optional[int]) -> bool:
    """The hero's latest hit-point line of any kind in the campaign (a typed change, an applied hit, a Pulp healing)
    is a loss that is not reverted (and is not itself a revert)."""
    if campaign_id is None or investigator_id is None:
        return False
    r = conn.execute("SELECT old_value, new_value, reverted_by_event_id, reverts_event_id FROM campaign_events "
                     "WHERE campaign_id=? AND investigator_id=? AND field='hp' "     # every kind: a later healing too
                     "ORDER BY event_id DESC LIMIT 1", (int(campaign_id), int(investigator_id))).fetchone()
    if r is None or r[2] is not None or r[3] is not None:
        return False
    try:
        return int(r[1]) < int(r[0])
    except (TypeError, ValueError):
        return False


def reduction_keys() -> dict:
    """The talents a Luck spend of which takes damage off (Tough Guy: its data's damage_reduction), by key."""
    from cocbot.pulp import data
    return {k: int(t.effects.get("damage_reduction")) for k, t in data.talents().items()
            if t.effects.get("damage_reduction")}


@dataclass(frozen=True)
class Payment:
    event: int
    key: str
    allowance: int
    cost: int
    left: int               # 0 once ended or used up
    created_at: str
    fresh: bool             # nothing taken off any hit yet
    ended: bool


def payment(conn, campaign_id: Optional[int], investigator_id: int) -> Optional[Payment]:
    """The hero's newest Tough Guy payment in the campaign (None: none ever), with what is left of it."""
    keys = reduction_keys()
    if not keys:
        return None
    rows = conn.execute("SELECT event_id, detail_json, luck_before, luck_after, created_at FROM pulp_events "
                        "WHERE kind='talent_spend' AND investigator_id=? AND campaign_id IS ? ORDER BY event_id DESC",
                        (int(investigator_id), None if campaign_id is None else int(campaign_id))).fetchall()
    for event_id, detail, before, after, at in rows:
        d = json.loads(detail or "{}")
        key = d.get("talent_key")
        cost = int(before or 0) - int(after or 0)
        if key not in keys or d.get("hh_back_of") is not None or cost <= 0:
            continue
        uses = conn.execute("SELECT kind, amount FROM tough_guy_uses WHERE pulp_event_id=?",
                            (int(event_id),)).fetchall()
        ended = any(k == END for k, _ in uses)
        used = sum(int(a) for k, a in uses if k == USE)
        left = 0 if ended else max(0, keys[key] - used)
        return Payment(int(event_id), key, keys[key], cost, left, at or "", not any(k == USE for k, _ in uses), ended)
    return None


def open_payment(conn, campaign_id: Optional[int], investigator_id: int) -> Optional[Payment]:
    p = payment(conn, campaign_id, investigator_id)
    return p if p is not None and p.left > 0 else None


def record(conn, kind: str, p: Payment, investigator_id: int, actor: object, amount: int = 0,
           damage_id: Optional[int] = None, hit_of: Optional[int] = None, hp_event_id: Optional[int] = None) -> None:
    """One tough_guy_uses row, inside the caller's transaction. A use that would take more than is left refuses."""
    if kind == USE:
        used = conn.execute("SELECT COALESCE(SUM(CASE WHEN kind='use' THEN amount END), 0), "
                            "COALESCE(SUM(kind='end'), 0) FROM tough_guy_uses WHERE pulp_event_id=?",
                            (int(p.event),)).fetchone()
        if int(used[1]) or int(used[0]) + int(amount) > p.allowance:
            raise InvalidState(Msg("b15t_used_meanwhile"))
    conn.execute("INSERT INTO tough_guy_uses (pulp_event_id, investigator_id, kind, amount, damage_id, hit_of, "
                 "hp_event_id, actor_user_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                 (int(p.event), int(investigator_id), kind, int(amount), damage_id, hit_of, hp_event_id, str(actor)))


def held_for(conn, p: Payment, investigator_id: int, damage_id: int) -> bool:
    """Whether this payment was held for, or already taken off, the damage post (so its Apply draws on it)."""
    return conn.execute("SELECT 1 FROM tough_guy_uses WHERE pulp_event_id=? AND investigator_id=? AND damage_id=? "
                        "AND kind IN ('use', 'hold') LIMIT 1",
                        (int(p.event), int(investigator_id), int(damage_id))).fetchone() is not None


def in_force(conn, campaign_id: int, investigator_id: int) -> Tuple[Optional[str], Optional[Msg]]:
    """(talent key, None) when the hero may use Tough Guy here: an active participant of a Pulp campaign holding a
    damage-reducing talent, talents not suspended; else (None, why) (why None: no such talent at all)."""
    from cocbot.campaigns.service import CampaignService
    from cocbot.pulp.amnesia import refusal as suspended
    from cocbot.rulesets import PULP
    svc = CampaignService(conn)
    p = svc._participant(campaign_id, investigator_id)
    if p is None or p.status != "active":
        return None, None
    inv = svc._view(p)
    key = next((k for k in (inv.talents or ()) if k in reduction_keys()), None)
    if key is None:
        return None, None
    if svc.channel_rules(campaign_id)[1].ruleset != PULP:
        return None, Msg("cs_c_soak_no_talents", name=inv.name)
    why = suspended(conn, investigator_id, key)
    return (None, why) if why is not None else (key, None)


# --- taking an applied hit again --------------------------------------------------------------------------------

@dataclass(frozen=True)
class Hit:
    """One hit of a post on the hero: n (its number on the post), event (the hit-point line it stands as now, None
    when nothing was written), full (what got through the armour, before Tough Guy), off (Tough Guy taken off it so
    far), reason (its history line's reason)."""
    n: int
    event: Optional[int]
    full: int
    off: int
    reason: str


def _later(conn, campaign_id: int, investigator_id: int, hits: Sequence[Hit]) -> List[int]:
    from cocbot.pulp.states import later_lines
    own = {h.event for h in hits if h.event is not None}
    if not own:
        return []
    return [e for e in later_lines(conn, campaign_id, investigator_id, min(own)) if e not in own]


def redo_refusal(conn, campaign_id: int, investigator_id: int, hits: Sequence[Hit], name: str) -> Optional[Msg]:
    """Why the hits cannot be taken again now (None: they can): one was reverted, or a later hit-point change of the
    hero stands (hit points are set back newest first, as the History's revert does)."""
    for h in hits:
        if h.event is None:
            continue
        r = conn.execute("SELECT reverted_by_event_id FROM campaign_events WHERE event_id=?", (int(h.event),)).fetchone()
        if r is None or r[0] is not None:
            return Msg("b15t_reverted", name=name)
    if _later(conn, campaign_id, investigator_id, hits):
        return Msg("b15t_later", name=name)
    return None


def spread(hits: Sequence[Hit], left: int) -> List[Hit]:
    """The hits with up to "left" more points taken off, in order, never more than got through."""
    out = []
    for h in hits:
        add = max(0, min(left, h.full - h.off))
        left -= add
        out.append(replace(h, off=h.off + add))
    return out


def _owner_service(conn, player: Optional[object]):
    """The History's own revert, for one press: a Keeper's as it is; the hero's player's allowed the revert of their
    own hero's hit lines only (the caller passes no other line)."""
    from cocbot.campaigns.service import ROLE_PLAYER, CampaignService
    if player is None:
        return CampaignService(conn)

    class _Own(CampaignService):
        def _require(self, campaign_id, actor_id, roles, read=False):
            if str(actor_id) == str(player):
                roles = tuple(roles) + (ROLE_PLAYER,)
            return super()._require(campaign_id, actor_id, roles, read)
    return _Own(conn)


def redo(conn, actor_id: object, campaign_id: int, investigator_id: int, hits: Sequence[Hit], *, player: bool,
         damage_id: Optional[int] = None, hit_of: Optional[int] = None):
    """Take the hits again with what is left of the open payment off (one transaction). player: the presser is the
    hero's player (else a Keeper). Returns (payment before, [(Hit as now, QuickResult or None)], points taken)."""
    from cocbot.campaigns.quick_adjust import quick_adjust
    from cocbot.pulp.one_tx import one_tx
    with one_tx(conn) as tx:
        name = _name(tx, investigator_id)
        p = open_payment(tx, campaign_id, investigator_id)
        if p is None:
            raise InvalidState(Msg("b15t_none_open", name=name))
        why = redo_refusal(tx, campaign_id, investigator_id, hits, name)
        if why is not None:
            raise InvalidState(why)
        new = spread(hits, p.left)
        taken = sum(h.off for h in new) - sum(h.off for h in hits)
        if taken <= 0:
            raise InvalidState(Msg("b15t_nothing", name=name))
        svc = _owner_service(tx, actor_id if player else None)
        for h in sorted((h for h in hits if h.event is not None), key=lambda h: -int(h.event)):
            svc.revert(actor_id, campaign_id, int(h.event), reason="Tough Guy")

        def resolve(s):
            camp = s._campaign(campaign_id)
            part = s._participant(campaign_id, investigator_id)
            if camp is None or part is None or part.status != "active":
                raise NotFound(Msg("not_in_campaign"))
            return camp, s._view(part)
        out = []
        last = None
        for h in new:
            amount = h.full - h.off
            res = None
            if amount > 0:
                reason = (f"{h.reason} (Tough Guy -{h.off})" if h.reason else f"Tough Guy -{h.off}")[:200]
                res = quick_adjust(tx, actor_id, resolve, {"hp": f"-{amount}"}, reason=reason)
                last = res.hp_event_id
            h = replace(h, event=res.hp_event_id if res is not None else None)
            out.append((h, res))
        record(tx, USE, p, investigator_id, actor_id, taken, damage_id=damage_id, hit_of=hit_of, hp_event_id=last)
        if damage_id is not None:
            _store_hits(tx, damage_id, investigator_id, [h for h, _ in out])
    return p, out, taken


def _name(conn, investigator_id: int) -> str:
    r = conn.execute("SELECT name FROM investigators WHERE investigator_id=?", (int(investigator_id),)).fetchone()
    return r[0] if r else "?"


# --- a damage post's hits ---------------------------------------------------------------------------------------

def post_hits(detail: dict, investigator_id: int) -> List[Hit]:
    """The damage post's applied hits on the hero (detail "tough": {n: [event, full, off, investigator]}, written by
    the Apply), in order."""
    out = []
    for n, v in sorted((detail.get("tough") or {}).items(), key=lambda kv: int(kv[0])):
        if int(v[3]) == int(investigator_id) and int(v[1]) > 0:
            out.append(Hit(int(n), None if v[0] is None else int(v[0]), int(v[1]), int(v[2]), str(v[4] if len(v) > 4 else "")))
    return out


def _store_hits(conn, damage_id: int, investigator_id: int, hits: Sequence[Hit]) -> None:
    r = conn.execute("SELECT detail_json FROM combat_damage WHERE damage_id=?", (int(damage_id),)).fetchone()
    detail = json.loads(r[0] or "{}") if r else {}
    tough = dict(detail.get("tough") or {})
    for h in hits:
        tough[str(h.n)] = [h.event, h.full, h.off, int(investigator_id), h.reason]
    conn.execute("UPDATE combat_damage SET detail_json=? WHERE damage_id=?",
                 (json.dumps(dict(detail, tough=tough), ensure_ascii=False, sort_keys=True), int(damage_id)))


def store_hits(conn, damage_id: int, investigator_id: int, hits: Sequence[Hit]) -> None:
    """The Apply's record of the hits it wrote on the hero (committed by the caller)."""
    _store_hits(conn, damage_id, investigator_id, hits)


# --- a typed hit ------------------------------------------------------------------------------------------------

def typed_hit(conn, hit_of: int, full: int) -> Hit:
    """A typed hit (its first hit-point line hit_of; full: the loss typed) as it stands now: the line its latest use
    wrote, and the points taken off it so far."""
    rows = conn.execute("SELECT hp_event_id, amount FROM tough_guy_uses WHERE hit_of=? AND kind='use' ORDER BY use_id",
                        (int(hit_of),)).fetchall()
    r = conn.execute("SELECT reason FROM campaign_events WHERE event_id=?", (int(hit_of),)).fetchone()
    reason = r[0] if r and r[0] else ""
    event = int(rows[-1][0]) if rows and rows[-1][0] is not None else (None if rows else int(hit_of))
    return Hit(1, event, int(full), sum(int(a) for _, a in rows), reason)


__all__ = ["END", "HOLD", "Hit", "Payment", "USE", "held_for", "in_force", "latest_is_loss", "open_payment",
           "payment", "post_hits", "record", "redo", "redo_refusal", "reduction_keys", "spread", "store_hits",
           "typed_hit"]
