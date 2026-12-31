"""Tough Guy (Pulp Cthulhu p. 24: 10 Luck, up to 5 points of damage in one combat round). The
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

a payment is bound. A hit draws on one payment only (its use rows name it); paying on a post holds the
new payment for that post in the spend's own transaction, and the hold or the rewrite is written with the Luck or not
at all (draw, pay_in_tx). A use row keeps, per hit, the line the hit stands as and the points taken off it in all
("lines"); what a payment has used is read from the newest row of each hit whose line still stands, so a line the
Keeper reverts in the History gives its points back (used). A damage post keeps every hit-point line its Apply or a
redo wrote for the hero (detail "tough_lines"), the line of a hit at 0 too; those are its own, never "a later change".
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, replace
from typing import List, Optional, Sequence, Tuple

from cocbot import event_kinds as ek
from cocbot.db import history
from engine.errors import InvalidState, NotFound
from engine.text.i18n import Msg
from cocbot.pulp import data
from cocbot.rulesets import PULP
from engine.storage.one_tx import one_tx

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
    fresh: bool             # not held, used or ended anywhere yet (paid by the command and untouched)
    ended: bool


def receipt_payment(conn, cid, iid, event):
    """An old receipt cannot enter a new hit against a closed round."""
    current = payment(conn, cid, iid)
    if not current or current.event != int(event) or current.ended or current.left <= 0:
        raise InvalidState(Msg("b15t_receipt_used"))
    return current


def _standing(conn, event: Optional[int]) -> bool:
    if event is None:
        return True
    r = conn.execute("SELECT reverted_by_event_id FROM campaign_events WHERE event_id=?", (int(event),)).fetchone()
    return r is not None and r[0] is None


def used(conn, pulp_event_id: int) -> int:
    """The points a payment has taken off hits that still stand: per hit (its post or typed hit, its number),
    the newest use row's points, unless the line it stands as was reverted. Personal and legacy uses without
    History links count as written."""
    rows = conn.execute("SELECT amount, damage_id, hit_of, lines FROM tough_guy_uses WHERE pulp_event_id=? "
                        "AND kind='use' ORDER BY use_id", (int(pulp_event_id),)).fetchall()
    plain, latest = 0, {}
    for amount, damage_id, hit_of, lines in rows:
        if lines is None:
            plain += int(amount or 0)
            continue
        for n, event, off in json.loads(lines):
            latest[(damage_id, hit_of, int(n))] = (event, int(off))
    return plain + sum(off for event, off in latest.values() if off and _standing(conn, event))


def payment(conn, campaign_id: Optional[int], investigator_id: int, before: Optional[int] = None
            ) -> Optional[Payment]:
    """The hero's newest Tough Guy payment in the campaign (None: none ever), with what is left of it. before: the
    newest one older than that pulp event."""
    keys = reduction_keys()
    if not keys:
        return None
    rows = conn.execute("SELECT event_id, detail_json, luck_before, luck_after, created_at FROM pulp_events "
                        "WHERE kind='talent_spend' AND investigator_id=? AND campaign_id IS ? AND event_id < ? "
                        "ORDER BY event_id DESC",
                        (int(investigator_id), None if campaign_id is None else int(campaign_id),
                         int(before) if before is not None else 2 ** 62)).fetchall()
    for event_id, detail, before_luck, after, at in rows:
        d = json.loads(detail or "{}")
        key = d.get("talent_key")
        cost = int(before_luck or 0) - int(after or 0)
        if key not in keys or d.get("hh_back_of") is not None or cost <= 0:
            continue
        kinds = [k for (k,) in conn.execute("SELECT kind FROM tough_guy_uses WHERE pulp_event_id=?", (int(event_id),))]
        ended = END in kinds
        left = 0 if ended else max(0, keys[key] - used(conn, int(event_id)))
        return Payment(int(event_id), key, keys[key], cost, left, at or "", not kinds, ended)
    return None


def open_payment(conn, campaign_id: Optional[int], investigator_id: int) -> Optional[Payment]:
    p = payment(conn, campaign_id, investigator_id)
    return p if p is not None and p.left > 0 else None


def record(conn, kind: str, p: Payment, investigator_id: int, actor: object, amount: int = 0,
           damage_id: Optional[int] = None, hit_of: Optional[int] = None, hp_event_id: Optional[int] = None,
           lines: Optional[Sequence[Tuple[int, Optional[int], int]]] = None) -> int:
    """One tough_guy_uses row, inside the caller's transaction (its id). A use on an ended payment, or one that would
    take more than the payment gives, refuses (the caller rolls back). lines: per hit, (number, the line it stands as,
    the points taken off it in all)."""
    cur = conn.execute("INSERT INTO tough_guy_uses (pulp_event_id, investigator_id, kind, amount, damage_id, hit_of, "
                       "hp_event_id, actor_user_id, lines) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       (int(p.event), int(investigator_id), kind, int(amount), damage_id, hit_of, hp_event_id,
                        str(actor), None if lines is None else json.dumps([list(x) for x in lines])))
    if kind == USE:
        ended = conn.execute("SELECT 1 FROM tough_guy_uses WHERE pulp_event_id=? AND kind='end' LIMIT 1",
                             (int(p.event),)).fetchone()
        if ended is not None or used(conn, p.event) > p.allowance:
            raise InvalidState(Msg("b15t_used_meanwhile"))
    return int(cur.lastrowid)


def finish_use(conn, use_id: int, hits: Sequence["Hit"]) -> None:
    """An Apply's use row, once its hits are written: the points it really took and the lines they stand as."""
    conn.execute("UPDATE tough_guy_uses SET amount=?, lines=? WHERE use_id=?",
                 (sum(h.off for h in hits), json.dumps([[h.n, h.event, h.off] for h in hits if h.off]), int(use_id)))


def bound_payment(conn, investigator_id: int, damage_id: Optional[int] = None, hit_of: Optional[int] = None
                  ) -> Optional[int]:
    """The payment the hero's hit on this post (or this typed hit) has drawn on (None: none yet). A hit draws
    on one payment only."""
    if damage_id is None and hit_of is None:
        return None
    r = conn.execute("SELECT pulp_event_id FROM tough_guy_uses WHERE investigator_id=? AND kind='use' AND amount > 0 "
                     "AND (damage_id IS ? AND hit_of IS ?) ORDER BY use_id DESC LIMIT 1",
                     (int(investigator_id), damage_id, hit_of)).fetchone()
    return int(r[0]) if r else None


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
    svc = CampaignService(conn)
    p = svc.participant(campaign_id, investigator_id)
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


def own_lines(conn, damage_id: Optional[int], investigator_id: int, hits: Sequence[Hit]) -> List[int]:
    """The hit-point lines the post's Apply or redo wrote for the hero (a hit at 0's line too), with the lines
    its hits stand as."""
    out = {int(h.event) for h in hits if h.event is not None}
    if damage_id is None:
        for event in tuple(out):
            out.update(row[0] for row in conn.execute(
                f"SELECT event_id {history.BY_HIT}", (event,)))
    if damage_id is not None:
        r = conn.execute("SELECT detail_json FROM combat_damage WHERE damage_id=?", (int(damage_id),)).fetchone()
        detail = json.loads(r[0] or "{}") if r else {}
        out |= {int(e) for e in (detail.get("tough_lines") or {}).get(str(int(investigator_id)), [])}
    return sorted(out)


def _later(conn, campaign_id: int, investigator_id: int, hits: Sequence[Hit], own: Sequence[int] = ()) -> List[int]:
    from cocbot.pulp.states import later_lines
    mine = set(own) | {h.event for h in hits if h.event is not None}
    if not mine:
        return []
    return [e for e in later_lines(conn, campaign_id, investigator_id, min(mine)) if e not in mine]


def redo_refusal(conn, campaign_id: int, investigator_id: int, hits: Sequence[Hit], name: str,
                 own: Sequence[int] = ()) -> Optional[Msg]:
    """Why the hits cannot be taken again now (None: they can): one was reverted, or a later hit-point change of the
    hero stands (hit points are set back newest first, as the History's revert does). A reverted line says
    what the revert did: the points Tough Guy took off it count no more."""
    for h in hits:
        if h.event is None:
            continue
        if not _standing(conn, h.event):
            return Msg("fx15t_reverted", name=name)
    if _later(conn, campaign_id, investigator_id, hits, own):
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
    from cocbot.campaigns.membership import ROLE_PLAYER
    from cocbot.campaigns.service import CampaignService
    if player is None:
        return CampaignService(conn)

    class _Own(CampaignService):
        def require_role(self, campaign_id, actor_id, roles, read=False):
            if str(actor_id) == str(player):
                roles = tuple(roles) + (ROLE_PLAYER,)
            return super().require_role(campaign_id, actor_id, roles, read)
    return _Own(conn)


def lines_since(conn, campaign_id: int, investigator_id: int, mark: int) -> List[int]:
    """The hero's hit-point lines written after event "mark" (a hit at 0's line too; no revert lines)."""
    return [int(r[0]) for r in conn.execute(
        "SELECT event_id FROM campaign_events WHERE campaign_id=? AND investigator_id=? AND field='hp' "
        f"AND kind != '{ek.REVERT}' AND event_id > ? ORDER BY event_id", (int(campaign_id), int(investigator_id), int(mark)))]


def mark(conn) -> int:
    return int(conn.execute("SELECT COALESCE(MAX(event_id), 0) FROM campaign_events").fetchone()[0])


def target_hits(conn, investigator_id: int, damage_id: Optional[int] = None, hit_of: Optional[int] = None,
                full: int = 0) -> Optional[List[Hit]]:
    """Read at the press: the hero's hits on the post as they stand now (None: none applied to the hero yet), or
    the typed hit."""
    if damage_id is None:
        return [typed_hit(conn, int(hit_of), int(full))]
    from cocbot import combat as C
    d = C.damage_by_id(conn, damage_id)
    if d is None or int(investigator_id) not in applied_heroes(d):
        return None
    return post_hits(d.detail, investigator_id)


def applied_heroes(d) -> List[int]:
    """The heroes a damage post's hits went to, from each hit's own assignment (a post applied whole: its
    target)."""
    hits = d.detail.get("applied_hits") or {}
    if hits:
        return sorted({int(v[0]) for v in hits.values()})
    return [int(d.applied_to)] if d.applied_to is not None else []


def draw(conn, actor_id: object, campaign_id: int, investigator_id: int, *, player: bool, payment_event: int,
         damage_id: Optional[int] = None, hit_of: Optional[int] = None, full: int = 0):
    """One press (Apply Tough Guy, or a payment just written by the same transaction): everything read again
    here. The payment the button was drawn for must be the one open; the hit must not have drawn on another. A hit not
    applied yet: the payment is held for this post (its Apply takes the points). An applied one: taken again with the
    points off (redo). Returns (payment, [(Hit, QuickResult or None)] or None for a hold, points taken)."""
    with one_tx(conn) as tx:
        name = _name(tx, investigator_id)
        p = open_payment(tx, campaign_id, investigator_id)
        if p is None or p.event != int(payment_event):
            raise InvalidState(Msg("fx15t_changed", name=name))
        bound = bound_payment(tx, investigator_id, damage_id, hit_of)
        if bound is not None and bound != p.event:
            raise InvalidState(Msg("fx15t_other_payment", name=name))
        hits = target_hits(tx, investigator_id, damage_id, hit_of, full)
        if hits is None:
            if damage_id is None:
                raise InvalidState(Msg("fx15t_changed", name=name))
            from cocbot import combat as C
            d = C.damage_by_id(tx, damage_id)
            if d is None or d.applied_to is not None:   # applied, none of it to this hero
                raise InvalidState(Msg("fx15y_went_elsewhere", name=name))
            if not held_for(tx, p, investigator_id, damage_id):
                record(tx, HOLD, p, investigator_id, actor_id, damage_id=damage_id)
            return p, None, 0
        out, taken = _redo(tx, actor_id, campaign_id, investigator_id, hits, p, name, player=player,
                           damage_id=damage_id, hit_of=hit_of)
    return p, out, taken


def _redo(tx, actor_id, campaign_id: int, investigator_id: int, hits: Sequence[Hit], p: Payment, name: str, *,
          player: bool, damage_id: Optional[int], hit_of: Optional[int]):
    from cocbot.campaigns.quick_adjust import quick_adjust
    own = own_lines(tx, damage_id, investigator_id, hits)
    why = redo_refusal(tx, campaign_id, investigator_id, hits, name, own)
    if why is not None:
        raise InvalidState(why)
    new = spread(hits, p.left)
    taken = sum(h.off for h in new) - sum(h.off for h in hits)
    if taken <= 0:
        raise InvalidState(Msg("b15t_nothing", name=name))
    svc = _owner_service(tx, actor_id if player else None)
    magic = None
    if hit_of is not None and hits[0].event:
        magic = tx.execute("SELECT mp_before, magic_damage, reason, CASE WHEN ref_id>0 THEN ref_id ELSE event_id END "
                           f"{history.BY_HIT} ORDER BY event_id LIMIT 1", (hits[0].event,)).fetchone()
    for event in sorted((e for e in own if _standing(tx, e)), reverse=True):
        svc.revert(actor_id, campaign_id, int(event), reason="Tough Guy")
    since = mark(tx)

    def resolve(s):
        camp = s.campaign(campaign_id)
        part = s.participant(campaign_id, investigator_id)
        if camp is None or part is None or part.status != "active":
            raise NotFound(Msg("not_in_campaign"))
        return camp, s._view(part)
    out = []
    last = None
    from cocbot.campaigns.hits import plan
    from cocbot.combat import damage_by_id
    post = damage_by_id(tx, damage_id) if damage_id else None
    refs = post.references(tx) if post else {}
    for h in new:
        reason = (f"{h.reason} (Tough Guy -{h.off})" if h.reason else f"Tough Guy -{h.off}")[:200]
        # Recalculation preserves the original day and the resistance already rolled.
        source = tx.execute("SELECT ref_id FROM campaign_events WHERE event_id=?", (h.event,)).fetchone()
        original = source[0] if source and source[0] else hit_of or h.event
        kind = "redo" if damage_id else "redo_typed"
        inv = resolve(svc)[1]
        hit = post.hit_roll(h.n) if post else None
        receipt = plan(tx, campaign_id, inv, kind, h.full, tough=h.off, continuation=bool(out),
                       hit_roll=hit, hit_shown=refs.get(hit))
        res = quick_adjust(tx, actor_id, resolve, {"hp": f"-{receipt.damage}"}, reason=reason, hp_ref=original,
                           source=kind, planned=receipt, expected={"hp": inv.hp})
        last = res.hp_event_id
        h = replace(h, event=last)
        if not receipt.damage:
            res = None
        if magic:
            # Tough Guy reduces the typed hit only. Replay the full shortfall from the restored MP.
            mp, damage, reason, original_cost = magic
            res = quick_adjust(tx, actor_id, resolve, {"hp": f"-{damage}", "mp": f"-{mp + damage}"},
                               reason=reason, mp_over=True, magic_hit=True, prior_hp=res, hp_ref=original_cost)
        out.append((h, res))
    written = [h for h, _ in out]
    record(tx, USE, p, investigator_id, actor_id, taken, damage_id=damage_id, hit_of=hit_of, hp_event_id=last,
           lines=[(h.n, h.event, h.off) for h in written])
    if damage_id is not None:
        _store_hits(tx, damage_id, investigator_id, written, lines_since(tx, campaign_id, investigator_id, since))
    elif hit_of is not None:
        # Reducing a talent injury replaces its HP line. Only a History revert
        # of the replacement reopens it. A fully absorbed hit stays settled.
        tx.execute("UPDATE insane_injuries SET hp_event_id=? WHERE hp_event_id=?", (last, hits[0].event))
    return out, taken


def pay_in_tx(conn, actor_id: object, campaign_id: int, investigator_id: int, payment_event: int, last: int, *,
              player: bool, damage_id: Optional[int] = None, hit_of: Optional[int] = None, full: int = 0):
    """Run inside the Luck spend's own transaction once its payment row is written: the payment before it must
    still be the one the button was drawn after (last; 0: none) and closed, and the hit must not have drawn on a
    payment; then draw() binds the new payment to this hit. Any refusal undoes the Luck too."""
    name = _name(conn, investigator_id)
    before = payment(conn, campaign_id, investigator_id, before=payment_event)
    if (before.event if before is not None else 0) != int(last) or (before is not None and before.left > 0):
        raise InvalidState(Msg("fx15t_changed", name=name))
    if bound_payment(conn, investigator_id, damage_id, hit_of) is not None:
        raise InvalidState(Msg("fx15t_other_payment", name=name))
    return draw(conn, actor_id, campaign_id, investigator_id, player=player, payment_event=payment_event,
                damage_id=damage_id, hit_of=hit_of, full=full)


def end(conn, actor_id: object, campaign_id: int, investigator_id: int, payment_event: int) -> Payment:
    """End of Tough Guy round for the payment the button was drawn for, only while that one is open."""
    with one_tx(conn) as tx:
        p = open_payment(tx, campaign_id, investigator_id)
        if p is None or p.event != int(payment_event):
            raise InvalidState(Msg("fx15t_changed", name=_name(tx, investigator_id)))
        record(tx, END, p, investigator_id, actor_id)
    return p


def revert_note(conn, event_id: int) -> Optional[Tuple[int, int, int]]:
    """When the History's revert of a line Tough Guy wrote: (hero, the points it had taken off that hit, what
    is left of the payment now); None for any other line."""
    r = conn.execute("SELECT investigator_id FROM campaign_events WHERE event_id=?", (int(event_id),)).fetchone()
    if r is None or r[0] is None:
        return None
    latest = {}
    for pe, damage_id, hit_of, lines in conn.execute(
            "SELECT pulp_event_id, damage_id, hit_of, lines FROM tough_guy_uses WHERE investigator_id=? AND kind='use' "
            "AND lines IS NOT NULL ORDER BY use_id", (int(r[0]),)):
        for n, event, off in json.loads(lines):
            latest[(pe, damage_id, hit_of, int(n))] = (event, int(off))
    hit = next(((pe, off) for (pe, _, _, _), (event, off) in latest.items() if event == int(event_id) and off), None)
    if hit is None:
        return None
    c = conn.execute("SELECT campaign_id FROM pulp_events WHERE event_id=?", (int(hit[0]),)).fetchone()
    p = payment(conn, c[0] if c else None, int(r[0]))
    return int(r[0]), hit[1], (p.left if p is not None and p.event == hit[0] else 0)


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


def _store_hits(conn, damage_id: int, investigator_id: int, hits: Sequence[Hit],
                lines: Optional[Sequence[int]] = None) -> None:
    r = conn.execute("SELECT detail_json FROM combat_damage WHERE damage_id=?", (int(damage_id),)).fetchone()
    detail = json.loads(r[0] or "{}") if r else {}
    tough = dict(detail.get("tough") or {})
    for h in hits:
        tough[str(h.n)] = [h.event, h.full, h.off, int(investigator_id), h.reason]
    detail = dict(detail, tough=tough)
    if lines is not None:
        own = dict(detail.get("tough_lines") or {})
        own[str(int(investigator_id))] = [int(e) for e in lines]
        detail["tough_lines"] = own
    conn.execute("UPDATE combat_damage SET detail_json=? WHERE damage_id=?",
                 (json.dumps(detail, ensure_ascii=False, sort_keys=True), int(damage_id)))


def store_hits(conn, damage_id: int, investigator_id: int, hits: Sequence[Hit],
               lines: Optional[Sequence[int]] = None) -> None:
    """The Apply's record of the hits it wrote on the hero (committed by the caller); lines, the hit-point
    lines that Apply wrote for the hero, added to the post's own."""
    if lines is not None:
        r = conn.execute("SELECT detail_json FROM combat_damage WHERE damage_id=?", (int(damage_id),)).fetchone()
        detail = json.loads(r[0] or "{}") if r else {}
        lines = list((detail.get("tough_lines") or {}).get(str(int(investigator_id)), [])) + list(lines)
    _store_hits(conn, damage_id, investigator_id, hits, lines)


# --- a typed hit ------------------------------------------------------------------------------------------------

def typed_hit(conn, hit_of: int, full: int) -> Hit:
    """A typed hit (its first hit-point line hit_of; full: the loss typed) as it stands now: the line its newest use
    wrote, and the points taken off it in all."""
    rows = conn.execute("SELECT hp_event_id, amount, lines FROM tough_guy_uses WHERE hit_of=? AND kind='use' "
                        "ORDER BY use_id", (int(hit_of),)).fetchall()
    r = conn.execute("SELECT reason FROM campaign_events WHERE event_id=?", (int(hit_of),)).fetchone()
    reason = r[0] if r and r[0] else ""
    if not rows:
        return Hit(1, int(hit_of), int(full), 0, reason)
    event, amount, lines = rows[-1]
    if lines:
        n, event, off = json.loads(lines)[0]
        return Hit(1, None if event is None else int(event), int(full), int(off), reason)
    return Hit(1, None if event is None else int(event), int(full), sum(int(x[1]) for x in rows), reason)


__all__ = ["END", "HOLD", "Hit", "Payment", "USE", "applied_heroes", "bound_payment", "draw", "end", "finish_use",
           "held_for", "in_force", "latest_is_loss", "lines_since", "mark", "open_payment", "pay_in_tx", "payment",
           "post_hits", "record", "redo_refusal", "reduction_keys", "revert_note", "spread", "store_hits", "target_hits",
           "typed_hit", "used"]
