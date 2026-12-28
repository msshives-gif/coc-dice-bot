"""Claim hits, apply damage and record the results for one target."""
from __future__ import annotations

import json
from typing import Optional, Sequence

from cocbot import combat as C
from engine.errors import InvalidState, NotFound
from cocbot.combat_damage import _name_of_conn
from engine.text.i18n import Msg, render, stored_time
from cocbot.rulesets import PULP
from cocbot.pulp import tough_guy as TG
from engine.storage.one_tx import one_tx
from cocbot.campaigns.questions import finish
from cocbot.campaigns.quick_adjust import quick_adjust
from cocbot.campaigns.service import CampaignService
from cocbot.characters.sheet_values import load
from cocbot.campaigns.standing import require            # an ended campaign, a hero gone
from cocbot.campaigns import hits as pipeline
from cocbot.pulp.amnesia import refusal as suspended
from cocbot.campaigns.hits import zero_stamp
from cocbot.pulp.tough_guy import mark

BLAST_RINGS = {1: "fx18x_full", 2: "fx18x_half", 4: "fx18x_quarter"}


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
    changed = conn.execute("UPDATE combat_damage SET applied_to=NULL, applied_by=NULL, applied_at=NULL, detail_json=? "
                           "WHERE damage_id=?", (json.dumps(d.detail, ensure_ascii=False, sort_keys=True), d.id))
    if changed.rowcount != 1:
        raise InvalidState(Msg("pts_cancelled"))
    return C.damage_by_id(conn, d.id)


class PendingHit(Exception):
    """Roll back the provisional claim. No hit or Tough Guy payment has been spent."""

    def __init__(self, inv, damage, chosen, amounts):
        self.inv, self.cid, self.chosen = inv, damage.campaign_id, chosen
        self.expect, self.amounts = menu_expect(damage, chosen), amounts


class ZeroHits(PendingHit):
    def __init__(self, inv, damage, chosen, amounts, hits, seen):
        super().__init__(inv, damage, chosen, amounts)
        self.hits, self.seen = hits, seen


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
    paid, hit = stored_time(p.created_at), stored_time(since)
    if not (TG.held_for(conn, p, investigator_id, d.id) or (p.fresh and paid and hit and paid >= hit)):
        return None
    return {"event": p.event, "allowance": p.allowance, "cost": p.cost, "key": p.key, "left": p.left, "payment": p}


def _hit_id(d: C.Damage, n: int):
    """What names hit n of a post (its shot or volley and its damage), None past the end."""
    if not 1 <= int(n) <= len(d.hits):
        return None
    h = d.hits[int(n) - 1]
    return [h.get("shot"), h.get("volley"), h.get("total")]


def remaining_shots(d):
    applied = d.detail.get("applied_hits") or {}
    return [] if d.applied_to is not None else [n for n in range(1, len(d.hits) + 1) if str(n) not in applied]


def menu_expect(d: C.Damage, hit_numbers: Sequence[int] = ()) -> dict:
    """What an Apply menu was drawn for: the set's Luck version and the hits it names."""
    return {"version": int(d.detail.get("luck_version") or 0), "hits": {int(n): _hit_id(d, n) for n in hit_numbers}}


def _save_claims(conn, d, applied):
    detail = json.dumps(dict(d.detail, applied_hits=applied), ensure_ascii=False, sort_keys=True)
    changed = conn.execute("UPDATE combat_damage SET detail_json=? WHERE damage_id=?", (detail, d.id))
    if changed.rowcount != 1:
        raise InvalidState(Msg("pts_cancelled"))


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
        _save_claims(conn, d, applied)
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
        _save_claims(conn, d, applied)
    if chosen == remaining and not C.claim_apply(conn, d.id, investigator_id, actor_id):
        raise InvalidState(Msg("cb_applied_already", name=_name_of_conn(conn, d.applied_to or investigator_id)))
    return chosen, d.hits


def apply_damage(conn, actor_id, damage_id, investigator_id, *args, **kwargs):
    """Claim, payment, hits and their receipts stand or fall together."""
    with one_tx(conn) as tx:
        result = _apply_damage(tx, actor_id, damage_id, investigator_id, *args, **kwargs)
        if C.damage_complete(tx, C.damage_by_id(tx, damage_id)):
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
    d = C.damage_by_id(conn, damage_id)
    if d is None or d.campaign_id is None:
        raise NotFound(Msg("cb_damage_gone"))
    require(conn, d.campaign_id, investigator_id)            # the TARGET in it, not the attacker
    svc = CampaignService(conn)
    def resolve(s):
        if resistance:
            p = s.participant(d.campaign_id, investigator_id)
            if p and p.status == "active" and str(p.user_id) == str(actor_id):
                return s.campaign(d.campaign_id), s._view(p)
        return s.require_keeper(actor_id, d.campaign_id), s.entry(actor_id, d.campaign_id, investigator_id).investigator

    _, target = resolve(svc)
    changed = None
    own = load(conn, investigator_id).armour
    d = free_reverted(conn, d.id) or d                # read as it stands, reverted hits free
    if expect is not None and (int(d.detail.get("luck_version") or 0) != int(expect.get("version") or 0) or any(
            _hit_id(d, n) != want for n, want in (expect.get("hits") or {}).items())):
        raise InvalidState(Msg("fx18f1_changed" if amounts is not None else "fx15l_hits_changed"))
    if expect is not None and "remaining" in expect:
        left = C.remaining_blast(conn, d) if d.detail.get("blast_yards") else remaining_shots(d)
        independent = d.detail.get("shots") and not d.detail.get("barrels")
        if left != expect["remaining"] or (independent and not hit_numbers and len(left) > 1):
            raise InvalidState(Msg("fx18f1_changed"))
    chosen, hits = _claim_hits(conn, d, actor_id, investigator_id, target.name, hit_numbers, ring, split)
    soak = _paid_soak(conn, d, investigator_id)       # a paid Tough Guy, drawn on here
    left = 0
    reserved = None
    if soak is not None:                              # the receipt's own question
        if svc.channel_rules(d.campaign_id)[1].ruleset != PULP:
            soak = dict(soak, left_out=Msg("cs_c_soak_no_talents", name=target.name))
        else:
            why = suspended(conn, investigator_id, soak["key"])
            if why is not None:
                soak = dict(soak, left_out=why)
    if soak is not None and soak.get("left_out") is not None:
        pass                                          # left out: not taken off, not used up
    elif soak is not None:                            # the points this Apply takes, written now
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
        questions = [(n, r.damage) for n, r in zip(chosen, plans) if r.question == "zero"]
        if questions:
            raise ZeroHits(target, d, chosen, pending, questions,
                           zero_stamp(conn, d.campaign_id, investigator_id))
        if any(r.question == "resist" for r in plans):
            raise PendingHit(target, d, chosen, pending)
    since = mark(conn)                                    # every line this Apply writes is the post's
    rows = []

    refs = d.references(conn)

    def hit_reason(n):
        if d.detail.get("typed_attack"):
            return render("fx18x_npc_reason", "en", id=refs[d.roll_id])
        weapon = d.weapon_name or "unarmed"
        return (f"{weapon}: hit {n} of {len(hits)}" if len(hits) > 1 else f"{weapon}: damage")[:200]

    taken = 0
    tough = []
    for n, preview in zip(chosen, plans):
        inv = resolve(svc)[1]
        hit = d.hit_roll(n)
        receipt = pipeline.plan(conn, d.campaign_id, inv, "attack", preview.amount, armour=d.armour,
                                own=own, tough=left, reduce=reduce, continuation=bool(rows),
                                hit_roll=hit, hit_shown=refs.get(hit))
        off = receipt.after_own - receipt.after_tough
        amount = receipt.damage
        left -= off
        taken += off
        res = quick_adjust(conn, actor_id, resolve, {"hp": f"-{amount}"}, reason=hit_reason(n),
                           source="attack", planned=receipt, expected={"hp": inv.hp})
        rows.append((n, receipt.amount, receipt.after_armour, amount, res if amount else None))
        tough.append((n, res.hp_event_id, amount + off, off))
    if tough:                                             # the post learns the lines it wrote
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
