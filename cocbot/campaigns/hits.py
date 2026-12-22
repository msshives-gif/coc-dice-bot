"""Plan and write investigator HP. The caller owns the transaction and the Discord question.

A preview can be discarded. Re-read under the write lock before committing a preview's
answer. Personal sheets have no campaign History or automatic wound conditions.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Optional
import json

from cocbot import event_kinds as ek
from cocbot.errors import InvalidState
from cocbot.db import repo_investigators as repo
from cocbot.i18n import Msg, render
from cocbot.pulp import rules, states
from cocbot.rulesets import PULP
from engine.storage.one_tx import Shared
from cocbot.characters.sheet_log import playing_campaign_id
from cocbot.characters.models import CHAR_COLUMNS
from cocbot.campaigns.adjust_parse import parse_adjust


@dataclass(frozen=True)
class Policy:
    armour: str = "none"
    tough: bool = False
    resist: bool = False
    zero: bool = False
    injury: bool = False
    wounds: bool = False


DAMAGE = Policy(resist=True, zero=True, injury=True, wounds=True)
TYPED = replace(DAMAGE, armour="note", tough=True)
SOURCES = {
    "attack": replace(TYPED, armour="subtract"),
    "typed": TYPED,
    "wound": TYPED,
    "injury": TYPED,
    "receipt": TYPED,
    "shortfall": DAMAGE,
    "psychic": DAMAGE,
    "table": DAMAGE,
    "resolved": replace(TYPED, resist=False),
    "redo": replace(DAMAGE, tough=True, resist=False),
    "redo_typed": replace(TYPED, resist=False),
    "redo_cost": replace(DAMAGE, resist=False),
    "battered": Policy(),
    "hourly": Policy(),
    "fatal": Policy(),
    "maximum": Policy(),
    "set": Policy(),
    "revert": Policy(),
    "heal": Policy(),
    "pulp": Policy(),
}


@dataclass(frozen=True)
class Receipt:
    source: str
    amount: int
    after_armour: int
    after_own: int
    after_tough: int
    damage: int
    old: Optional[int]
    new: Optional[int]
    question: Optional[str] = None
    event: Optional[int] = None
    marks: tuple = ()
    rolls: tuple = ()
    wound: Optional[rules.WoundOutcome] = None
    ignored: bool = False
    hit_roll: Optional[int] = None

    @property
    def policy(self):
        return SOURCES[self.source]


def loss(old, target, asked=None):
    """Relative damage keeps the whole request even where HP stops at zero."""
    return max(0, -asked if asked is not None else old - target)


def can_resist(conn, inv, cid):
    from cocbot.campaigns.standing import pulp_changed
    from cocbot.pulp.insane_failures import CON
    return inv.is_pulp and CON in inv.talents and not pulp_changed(conn, cid)


def dead(conn, cid, iid):
    if cid is not None:
        return states.DEAD in states.held(conn, cid, iid)
    return bool(conn.execute("SELECT 1 FROM carried_marks WHERE investigator_id=? AND state_key='dead'",
                             (iid,)).fetchone())


def plan(conn, cid, inv, source, amount, *, armour=0, own=0, tough=0, reduce=None,
         hp=None, continuation=False, hit_roll=None):
    """One hit, including a projected HP for the next hit in a group. No writes
    unless the caller supplies a resistance roll inside its transaction."""
    policy = SOURCES[source]
    old = inv.hp if hp is None else hp
    ignored = False
    if policy.wounds and (amount or source == "attack") and dead(conn, cid, inv.id):
        if not continuation:
            raise InvalidState(Msg("fx18f1_dead", name=inv.name))
        ignored = True
    after = full = amount
    if policy.armour == "subtract":
        from cocbot.combat import through
        after = through(amount, armour)
        full = through(after, own)
    left = max(0, full - tough) if policy.tough else full
    damage = left
    question = None
    if left and not ignored:
        if policy.resist and reduce is not None:
            damage = reduce(left)
        elif policy.resist and can_resist(conn, inv, cid):
            question = "resist"
        elif policy.zero and old == 0:
            from cocbot.campaigns.service import CampaignService
            pulp = CampaignService(conn).channel_rules(cid)[1].ruleset == PULP if cid else inv.is_pulp
            if not pulp:
                question = "zero"
    new = old if ignored or old is None else max(0, old - damage)
    return Receipt(source, amount, after, full, left, damage, old, new, question, ignored=ignored, hit_roll=hit_roll)


def attack_plans(conn, cid, inv, totals, armour, own, left):
    """Allocate a single payment over the chosen shots, in firing order."""
    from cocbot.campaigns.records import resource_max
    from cocbot.campaigns.service import CampaignService
    hp, maximum = inv.hp, resource_max(inv, "hp")
    standard = CampaignService(conn).channel_rules(cid)[1].ruleset != PULP
    killed = False
    for total in totals:
        r = plan(conn, cid, inv, "attack", total, armour=armour, own=own, tough=left, hp=hp)
        left -= r.after_own - r.after_tough
        yield replace(r, question=None) if killed else r
        if standard and hp and maximum and r.damage > maximum:
            killed = True
        hp = r.new


def skip_dead_damage(conn, cid, inv, raw):
    """A mixed adjustment can still change the other resources of a Dead hero."""
    return any((raw.get(k) or "").strip() for k in ("mp", "san", "luck")) and dead(conn, cid, inv.id)


def typed_questions(conn, cid, inv, raw, short):
    if inv.hp is None or skip_dead_damage(conn, cid, inv, raw):
        return [], 0, 0
    target = parse_adjust({"hp": raw.get("hp")}, {"hp": inv.hp}).get("hp", inv.hp)
    from cocbot.campaigns.records import resource_max
    zero, resist = [], {}
    hp = max(inv.hp, target)
    for source, amount in (("typed", loss(inv.hp, target)), ("shortfall", short)):
        if not amount:
            continue
        r = plan(conn, cid, inv, source, amount, hp=hp)
        if r.question == "zero":
            zero.append((None, amount))
        elif r.question == "resist":
            resist[source] = amount
        elif hp and resource_max(inv, "hp") and amount > resource_max(inv, "hp"):
            break
        hp = r.new
    return zero, resist.get("typed", 0), resist.get("shortfall", 0)


def seen(inv, raw):
    from cocbot.campaigns.records import resource_value
    return {k: resource_value(inv, k) for k, v in raw.items() if (v or "").strip()}


def _write(svc, cid, iid, value):
    n = svc.conn.execute(
        "UPDATE investigators SET hp_current=?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
        "WHERE investigator_id=? AND EXISTS (SELECT 1 FROM campaign_investigators ci JOIN campaigns c "
        "ON c.campaign_id=ci.campaign_id WHERE ci.campaign_id=? AND ci.investigator_id=? "
        "AND ci.status='active' AND c.status='active')", (value, iid, cid, iid)).rowcount
    if n != 1:
        raise InvalidState(Msg("not_in_campaign"))


def apply(svc, cid, inv, actor, source, amount, *, expected, reason=None, ref=None, target=None,
          reverts=None, continuation=False, planned=None, columns=None, touch=False, personal_answer=None,
          **reductions):
    """Write under the caller's lock. A positive amount is damage, target is an
    explicit total for non-hits. Only a continuation may ignore a dead target."""
    from cocbot.campaigns.quick_adjust import check_resources
    from cocbot.campaigns.records import NON_INJURY_REF, resource_max
    from cocbot.pulp import states_std
    conn = svc.conn
    if not conn.in_transaction and not isinstance(conn, Shared):
        raise RuntimeError("HP changes need a write transaction")
    live = repo.get(conn, inv.id)
    if live is None:
        raise InvalidState(Msg("pulp_changed"))
    check_resources(live, {"hp": inv.hp, **expected})
    iid = inv.id
    r = planned or plan(conn, cid, inv, source, amount, continuation=continuation, **reductions)
    if r.old != inv.hp or r.source != source or (planned and amount not in (r.amount, r.damage)):
        raise InvalidState(Msg("pulp_changed"))
    if not r.policy.wounds:
        r = replace(r, new=target)
    old, new = r.old, r.new
    maximum = resource_max(inv, "hp")
    pulp = svc.channel_rules(cid)[1].ruleset == PULP if cid else inv.is_pulp
    if r.policy.wounds and r.damage and pulp and maximum and not r.ignored:
        r = replace(r, wound=rules.wound_outcome(maximum, old, r.damage))
    if personal_answer is not None:
        if cid is not None or r.question != "zero":
            raise InvalidState(Msg("pulp_changed"))
        return _personal_zero(conn, actor, inv, r, *personal_answer)
    if r.question == "resist" or (r.question == "zero" and not getattr(conn, "zero_rulings", None)):
        return r
    r = replace(r, question=None)
    if cid is None:
        if old != new or columns is not None:
            if touch:
                from cocbot.characters.collection import touch as bump
                bump(conn, iid)
            repo.update(conn, iid, dict(columns or {}, hp_current=new))
        return replace(r, rolls=("con",) if r.wound and r.wound.outcome == "con_roll" else ())
    ev, marks = None, ()
    if source in ("table", "battered"):
        ref = states.TABLE_REF
    elif not r.policy.injury and source in ("maximum", "hourly", "fatal", "set"):
        ref = NON_INJURY_REF

    def receipt_reason():
        if r.hit_roll is None or not reason:
            return reason
        return (render("roll_footer", "en", id=r.hit_roll) + " · " + reason)[:200]

    if r.policy.wounds and not r.damage:
        # A spent attack still has a reversible receipt. Keep it out of HP
        # chronology and out of the zero-HP rulings shown on a blast.
        ev = svc._log(cid, actor, ek.HP_HIT, iid, "absorbed", "ignore", 0, receipt_reason(), ref_id=ref)
    elif r.ignored and not getattr(conn, "zero_rulings", None):
        ev = svc._log(cid, actor, ek.HP_HIT, iid, "hp", "ignore", r.damage, receipt_reason(), ref_id=ref)
    elif r.policy.wounds and old == 0 and r.damage:
        if pulp:
            if r.hit_roll and r.wound and not any(states._hit_plan(states.held(conn, cid, iid), r.wound.outcome)):
                reason = receipt_reason()
            ev = svc._log(cid, actor, ek.HP_HIT, iid, "hp", 0, r.damage, reason, ref_id=ref)
            if r.wound:
                marks = states.wound_marks(svc, cid, iid, actor, ev, r.wound)
        else:
            kill, keeper = states_std.take_ruling(svc, cid, iid, r.damage)
            ev = svc._log(cid, keeper, ek.HP_HIT, iid, "hp", "kill" if kill else "ignore",
                          r.damage, reason if kill else receipt_reason(), ref_id=ref)
            if kill:
                marks = states_std.death_marks(svc, cid, iid, keeper, ev)
            else:
                r = replace(r, ignored=True)
    elif old != new or reverts:
        kind = ek.REVERT if reverts else ek.PULP_HP if source == "pulp" else ek.RESOURCE
        ev = svc._log(cid, actor, kind, iid, "hp", old, new, reason, ref_id=ref, reverts=reverts)
        if columns is None:
            _write(svc, cid, iid, new)
        else:
            repo.update(conn, iid, columns)
        if r.wound:
            marks = states.wound_marks(svc, cid, iid, actor, ev, r.wound)
        elif r.policy.wounds and not pulp:
            marks = states_std.after_hp(svc, cid, iid, old, new, maximum, actor, ev, r.damage)
        elif source == "heal":
            marks = states.after_hp(svc, cid, iid, old, new, maximum, actor, ev)
        elif source == "fatal":
            marks = states_std.death_marks(svc, cid, iid, actor, ev)
    elif columns is not None:
        repo.update(conn, iid, columns)
    if source == "hourly":
        marks = states_std.hourly_marks(svc, cid, iid, actor, ev, new)
    rolls = ()
    if any(m.added and m.key == states.DYING for m in marks):
        rolls = ("dying",)
    elif new and r.policy.wounds and not r.ignored and (
            (pulp and r.wound and r.wound.outcome == "con_roll") or
            (not pulp and states_std.major_con_owed(conn, cid, iid) is not None)):
        rolls = ("con",)
    return replace(r, event=ev, marks=marks, rolls=rolls)


def injury_events(conn, cid, iid):
    """Read standing injury lines, including pre-classification hourly/fatal
    rulings and table results. Positive refs retain the original injury day."""
    from cocbot.campaigns.records import NON_INJURY_REF
    return conn.execute(
        "SELECT e.event_id, CASE WHEN e.ref_id>0 THEN e.ref_id ELSE e.event_id END "
        "FROM campaign_events e WHERE e.campaign_id=? AND e.investigator_id=? "
        "AND e.field='hp' AND e.reverted_by_event_id IS NULL AND e.ref_id IS NOT ? "
        f"AND ((e.kind='{ek.HP_HIT}' AND e.old_value!='ignore') OR "
        f"(e.kind='{ek.RESOURCE}' AND CAST(e.new_value AS INTEGER)<CAST(e.old_value AS INTEGER))) "
        "AND NOT EXISTS (SELECT 1 FROM battered_applications WHERE hp_event_id=e.event_id) "
        "AND NOT EXISTS (SELECT 1 FROM fatal_rulings WHERE temporary_hp=e.event_id) "
        "AND e.event_id NOT IN (SELECT item.value FROM campaign_events j, json_each(j.old_value) item "
        f"WHERE j.campaign_id=? AND j.investigator_id=? AND j.kind='{ek.JUDGED_ROLL}' AND j.field='hourly' "
        "AND item.type='integer')", (cid, iid, NON_INJURY_REF, cid, iid))


def zero_stamp(conn, cid, iid):
    """Identify the injury across a campaign exit and personal HP edits.

    A hit judged at zero has a History line but does not move HP. Personal
    changes have no History, so also keep the last actual HP write.
    """
    event = conn.execute(
        "SELECT MAX(event_id) FROM campaign_events WHERE investigator_id=? AND field='hp' "
        f"AND kind!='{ek.HP_HIT}' AND reverted_by_event_id IS NULL", (iid,)).fetchone()[0]
    change = conn.execute("SELECT MAX(id) FROM sheet_outbox WHERE investigator_id=? AND field='hp'",
                          (iid,)).fetchone()[0]
    if cid is None:
        marks = conn.execute("SELECT state_key,mark_id FROM carried_marks WHERE investigator_id=? "
                             "AND state_key IN ('dying','stabilised','dead','major_wound') ORDER BY mark_id",
                             (iid,))
    else:
        marks = conn.execute("SELECT state_key,condition_id FROM campaign_conditions WHERE campaign_id=? "
                             "AND investigator_id=? AND removed_at IS NULL AND state_key IN "
                             "('dying','stabilised','dead','major_wound') ORDER BY condition_id", (cid, iid))
    return dict(event=event, hp_change=change, marks=[list(row) for row in marks])


def _personal_zero(tx, actor, inv, r, request, kill):
    """A personal ruling is kept on the answer, since there is no campaign History."""
    from cocbot.characters.service import InvestigatorService
    from cocbot.characters.collection import refuse_if_playing, touch
    live = InvestigatorService(tx).get(actor, inv.id, include_archived=False)
    refuse_if_playing(tx, live)
    touch(tx, live.id, live.rev)
    if kill:
        rows = tx.execute("SELECT from_campaign_id,label,state_key,bot_key,detail FROM carried_marks "
                          "WHERE investigator_id=? AND state_key IN ('dying','stabilised','dead')", (inv.id,)).fetchall()
        tx.execute("DELETE FROM carried_marks WHERE investigator_id=? AND state_key IN ('dying','stabilised')",
                   (inv.id,))
        mark = tx.execute("INSERT INTO carried_marks(investigator_id,label,state_key) VALUES (?,?,'dead')",
                          (inv.id, states.LABELS[states.DEAD])).lastrowid
        tx.execute("UPDATE zero_hit_answers SET previous_marks=?,death_mark=? WHERE request_id=?",
                   (json.dumps([tuple(row) for row in rows]), mark, request))
    return replace(r, question=None, marks=(states.DEAD,) if kill else (), ignored=not kill)


def change(svc, cid, iid, actor, source, old, new, **kwargs):
    """For callers holding the before/after totals, including restoration to NULL."""
    inv = svc._view(svc._participant(cid, iid))
    return apply(svc, cid, inv, actor, source, 0, target=new,
                 expected={"hp": inv.hp if old is None else old}, **kwargs)


def sheet_update(conn, inv, changes, actor, reason):
    """Store a manual total or a clamp with the rest of a sheet edit.
    Drafts have no HP in play. A NULL total follows the derived maximum."""
    from cocbot.campaigns.service import CampaignService
    if inv.status != "ready":
        repo.update(conn, inv.id, changes)
        return None
    changed = {k: changes[col] for k, col in CHAR_COLUMNS.items()
               if col in changes and changes[col] != inv.characteristics.get(k)}
    target = changes.get("hp_current", inv.hp)
    cid = None
    if changed:
        cid = playing_campaign_id(conn, inv.id)
        if inv.hp_current is None:
            target = replace(inv, characteristics={**inv.characteristics, **changed}).hp
        if not reason:
            what = ", ".join(f"{k} {inv.characteristics.get(k)} → {v}" for k, v in changed.items())
            reason = render("cs_p_reason", "en", what=what)[:200]
    if "hp_current" not in changes:
        if not cid or target is None or inv.hp is None or target >= inv.hp:
            repo.update(conn, inv.id, changes)
            return None
        # A legacy sheet still following its maximum needs a concrete total
        # for History to compare when the Keeper reverts the clamp.
        changes = dict(changes, hp_current=target)
    return apply(CampaignService(conn), cid, inv, actor, "maximum" if changed else "set", 0,
                 target=target, expected={"hp": inv.hp}, columns=changes, reason=reason)
