"""The states a wound leaves on a standard 7e investigator in a campaign (Keeper Rulebook pp. 119-121;
docs/CAMPAIGNS.md "Conditions the bot sets", docs/ROLLS.md section 10).

cocbot.pulp.states hands every call here when the campaign's ruleset is not Pulp (after_hp, con_failed, dying_failed,
change_lines; a revert's marks are states.after_revert's, for both rulesets), so every writer that changes hit points serves both rulesets through its one call. The
states are held as Pulp's are (campaign_conditions.state_key / state_source), with two keys of 7e's own:

* major_wound: one hit of half the maximum or more (rounded up; ours) and not more than the maximum;
* dead: one hit of more than the maximum, or a dying investigator's CON roll failing;
* dying (with unconscious_zero): 0 hit points with a Major Wound marked (this hit's or an earlier one);
* unconscious_zero: 0 hit points with no Major Wound (regular damage never kills);
* unconscious_con: a Major Wound's CON roll failing above 0 (the Keeper's to remove);
* stabilised: First Aid on a dying investigator (1 hit point), in place of Dying; Medicine ends it (and Unconscious).

At zero the Keeper rules on the hit. Either answer has its own history line. A gain that brings hit points to half the maximum
or more removes the Major Wound. The heal kind of a gain (First Aid or Medicine) comes from healing(), held for the
one write it wraps. Every writer here runs inside its caller's transaction.
"""
from __future__ import annotations

import contextlib
import contextvars
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from cocbot.campaigns.service import CampaignService
from cocbot.i18n import render
from cocbot.pulp import states as S
from cocbot.pulp import states_std as S7
from cocbot.pulp.states import (DEAD, DYING, MAJOR_WOUND, STABILISED, UNCONSCIOUS_CON, UNCONSCIOUS_ZERO, Held,
                                StateChange, held, names_text)

FIRST_AID, MEDICINE = "first_aid", "medicine"
_HEAL: contextvars.ContextVar = contextvars.ContextVar("s3_heal", default=None)


@contextlib.contextmanager
def healing(kind: Optional[str]):
    """The HP gain written inside this block is that skill's healing (FIRST_AID or MEDICINE; None: an ordinary gain)."""
    token = _HEAL.set(kind)
    try:
        yield
    finally:
        _HEAL.reset(token)


@dataclass(frozen=True)
class StdChange(StateChange):
    """A state set or removed in a standard 7e campaign (its own words in change_lines)."""
    std: bool = True
    half: Optional[int] = None  # a Major Wound's half of the maximum (the least hit that is one)


def half_of(maximum: int) -> int:
    """Half the maximum as a whole number of hit points: the least hit that is a Major Wound, and the least total
    that removes one (damage x 2 >= maximum; ours for an odd maximum: 13 gives 7)."""
    return (int(maximum) + 1) // 2


def _max_hp(svc, campaign_id: int, investigator_id: int) -> Optional[int]:
    from cocbot.campaigns.service import resource_max
    p = svc._participant(campaign_id, investigator_id)
    return None if p is None else resource_max(svc._view(p), "hp")


def _add(svc, campaign_id: int, investigator_id: int, key: str, actor_id: object, source: Optional[int],
         who: Tuple[str, str], **kw) -> StdChange:
    cur = svc.conn.execute("INSERT INTO campaign_conditions (campaign_id, investigator_id, label, added_by, state_key, "
                           "state_source) VALUES (?, ?, ?, ?, ?, ?)",
                           (int(campaign_id), int(investigator_id), S.LABELS[key], str(actor_id), key, source))
    svc._log(campaign_id, actor_id, "condition_add", investigator_id, "condition", None, S.LABELS[key], None,
             ref_id=int(cur.lastrowid))
    return StdChange(key, True, int(campaign_id), int(investigator_id), *who, **kw)


def _remove(svc, campaign_id: int, investigator_id: int, h: Held, actor_id: object, who: Tuple[str, str],
            by: Optional[int] = None, **kw) -> StdChange:
    """by: the change (its campaign event) that removes the mark, written as the removal line's new_value so that
    reverting that change puts back only what it removed (S.removed_by)."""
    svc.conn.execute("UPDATE campaign_conditions SET removed_by=?, removed_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                     "WHERE condition_id=? AND removed_at IS NULL", (str(actor_id), h.condition_id))
    svc._log(campaign_id, actor_id, "condition_remove", investigator_id, "condition", S.LABELS[h.key], by, None,
             ref_id=h.condition_id)
    return StdChange(h.key, False, int(campaign_id), int(investigator_id), *who, **kw)


class _Writer:
    """The states of one participant, read once, with the changes made to them."""

    def __init__(self, svc, campaign_id: int, investigator_id: int, actor_id: object, source: Optional[int]):
        self.svc, self.cid, self.iid, self.actor, self.source = svc, campaign_id, investigator_id, actor_id, source
        self.by = source                # the change the marks it removes are tied to (_remove's by)
        self.h = held(svc.conn, campaign_id, investigator_id)
        self.who = S._who(svc.conn, campaign_id, investigator_id)
        self.out: List[StdChange] = []

    def add(self, key: str, source: Optional[int] = None, **kw) -> None:
        if key in (UNCONSCIOUS_ZERO, UNCONSCIOUS_CON) and {UNCONSCIOUS_ZERO, UNCONSCIOUS_CON} & set(self.h):
            return                                  # one Unconscious mark is held, never two
        if key not in self.h:
            self.out.append(_add(self.svc, self.cid, self.iid, key, self.actor,
                                 self.source if source is None else source, self.who, **kw))

    def drop(self, key: str, **kw) -> None:
        if key in self.h:
            self.out.append(_remove(self.svc, self.cid, self.iid, self.h[key], self.actor, self.who, self.by, **kw))

    def die(self) -> Tuple[StdChange, ...]:
        """Dead in place of Dying and Stabilised (a killing hit; CON brought to 0 too)."""
        self.add(DEAD)
        self.drop(DYING)
        self.drop(STABILISED)
        return tuple(self.out)

    def hit(self, hit: int, new: int, maximum: int) -> Tuple[StdChange, ...]:
        if hit > maximum:
            return self.die()
        if DEAD in self.h:              # a hit short of the maximum adds nothing beside Dead
            return ()
        major = hit * 2 >= maximum
        if major:
            self.add(MAJOR_WOUND, half=half_of(maximum))
        if new == 0:
            if major or {MAJOR_WOUND, STABILISED, DYING} & set(self.h):
                if DEAD not in self.h:
                    self.add(DYING)
                self.drop(STABILISED)
            self.add(UNCONSCIOUS_ZERO)                 # not beside the Unconscious of a failed CON roll (add)
        return tuple(self.out)


def after_hp(svc, campaign_id: int, investigator_id: int, old: Optional[int], new: Optional[int],
             maximum: Optional[int], actor_id: object, source: Optional[int] = None,
             loss: Optional[int] = None) -> Tuple[StdChange, ...]:
    """The 7e states one written HP change sets or removes (states.after_hp in a standard 7e campaign). A loss is one
    hit of "loss" (default old - new). A gain: First Aid on the dying sets Stabilised in place of Dying (Unconscious
    stays); Medicine on the stabilised ends Stabilised and Unconscious; any other gain above 0 ends Dying, Stabilised
    and the Unconscious from reaching 0 (ours: a Keeper's adjust is the table's call); a gain to half the maximum or
    more removes the Major Wound. Dead stays through any gain (said)."""
    if old is None or new is None:
        return ()
    hit = max(0, loss if loss is not None else old - new)
    if new == old:
        return ()
    if maximum is None:
        maximum = _max_hp(svc, campaign_id, investigator_id)
    if maximum is None or maximum < 1:
        return ()
    w = _Writer(svc, campaign_id, investigator_id, actor_id, source)
    if new <= old:
        return w.hit(hit, new, maximum)
    heal = _HEAL.get()
    if heal == FIRST_AID and DYING in w.h:
        w.drop(DYING)
        w.add(STABILISED)
    elif heal == MEDICINE and STABILISED in w.h:
        w.drop(STABILISED)
        w.drop(UNCONSCIOUS_ZERO)
    elif new > 0:
        for key in (DYING, STABILISED, UNCONSCIOUS_ZERO):
            w.drop(key)
    if MAJOR_WOUND in w.h and new * 2 >= maximum:
        w.drop(MAJOR_WOUND, half=half_of(maximum))
    if DEAD in w.h:
        w.out.append(StdChange(DEAD, False, int(campaign_id), int(investigator_id), *w.who, kept=True))
    return tuple(w.out)


def con_zero_dead(svc, campaign_id: int, investigator_id: int, actor_id: object) -> Tuple[StdChange, ...]:
    """CON brought to 0 in a standard 7e campaign (states.con_zero_dead): as a killing hit."""
    return _Writer(svc, campaign_id, investigator_id, actor_id, None).die()


@contextlib.contextmanager
def rulings(conn, campaign_id, investigator_id, answers):
    """Only this transaction can consume the answers, in the order and amounts shown."""
    from cocbot.characters.service import InvalidState
    from cocbot.i18n import Msg
    conn.zero_rulings = (campaign_id, investigator_id, list(answers))
    try:
        yield
        if conn.zero_rulings[2]:
            raise InvalidState(Msg("pulp_changed"))
    finally:
        del conn.zero_rulings


def take_ruling(svc, campaign_id, investigator_id, loss):
    """Consume the Keeper's answer for exactly this hit."""
    from cocbot.characters.service import InvalidState
    from cocbot.i18n import Msg
    pending = getattr(svc.conn, "zero_rulings", None)
    if not pending or pending[:2] != (campaign_id, investigator_id) or not pending[2]:
        raise InvalidState(Msg("fx18w_need_answer"))
    amount, kill, keeper = pending[2].pop(0)
    if amount != loss or S._pulp(svc, campaign_id):
        raise InvalidState(Msg("pulp_changed"))
    svc.require_keeper(keeper, campaign_id)
    return kill, keeper


def death_marks(svc, cid, iid, actor, event):
    return _Writer(svc, cid, iid, actor, event).die()


def reconcile(svc, campaign_id: int, investigator_id: int, hp: Optional[int], actor_id: object
              ) -> Tuple[StdChange, ...]:
    """A returning investigator's hit points (states.reconcile in a standard 7e campaign): above 0, Dying, Stabilised
    and the Unconscious from reaching 0 go, as a gain removes them; at half the maximum or more, the Major Wound too."""
    if hp is None or int(hp) < 1:
        return ()
    maximum = _max_hp(svc, campaign_id, investigator_id)
    w = _Writer(svc, campaign_id, investigator_id, actor_id, None)
    for key in (DYING, STABILISED, UNCONSCIOUS_ZERO):
        w.drop(key)
    if maximum is not None and maximum > 0 and int(hp) * 2 >= maximum:
        w.drop(MAJOR_WOUND, half=half_of(maximum))
    return tuple(w.out)


def major_con_owed(conn, campaign_id: int, investigator_id: int) -> Optional[int]:
    """(Keeper Rulebook p. 120): the hit (its campaign event; 0 when unknown) whose Major Wound's CON roll is
    still owed: the Major Wound is held and no CON roll has been judged for it since it was marked. None: none owed.
    a Major Wound that arrived with a join (campaign_conditions.carried) whose roll was made in the
    campaign it came from owes none (the mark arrives as it was)."""
    import json
    from cocbot.pulp import judged as J
    mw = held(conn, campaign_id, investigator_id).get(MAJOR_WOUND)
    if mw is None:
        return None
    c = conn.execute("SELECT carried FROM campaign_conditions WHERE condition_id=?", (mw.condition_id,)).fetchone()
    if c is not None and c[0] and json.loads(c[0]).get("con_made"):
        return None
    added = conn.execute("SELECT MAX(event_id) FROM campaign_events WHERE kind IN ('condition_add', 'revert') AND "
                         "ref_id=? AND field='condition'", (mw.condition_id,)).fetchone()
    since = int(added[0]) if added and added[0] is not None else 0
    rolled = conn.execute("SELECT 1 FROM campaign_events WHERE kind=? AND field=? AND campaign_id=? AND "
                          "investigator_id=? AND event_id > ? LIMIT 1",
                          (J.JUDGED, J.MAJOR_CON, int(campaign_id), int(investigator_id), since)).fetchone()
    return None if rolled is not None else (mw.source if mw.source is not None else 0)


def _plain_con(roll) -> bool:
    return not (roll is None or roll.private or roll.campaign_id is None or roll.investigator_id is None
                or roll.rules.ruleset == "pulp" or roll.luck_scope != "campaign"
                or roll.subject_kind != "characteristic" or (roll.subject_key or "").upper() != "CON"
                or getattr(roll, "combined", None) is not None)     # never a combined roll


def judge_standard_dying(conn, roll):
    """As in Pulp, the roll and any death it causes commit together."""
    if not _plain_con(roll):
        return
    from cocbot.pulp import judged
    cid, iid = roll.campaign_id, roll.investigator_id
    svc = CampaignService(conn)
    if S.DYING in S.held(conn, cid, iid) and not S.unfit(svc, cid, iid)[0] and not judged.judged(conn, roll.id):
        judged.judge(svc, roll, judged.DYING, cid, iid, lambda: S.dying_failed(svc, cid, iid, roll.user_id))


def judge_standard_check(conn, roll, actor_id, lang):
    """Settle a typed CON check before releasing the lock that guarded its difficulty."""
    if not _plain_con(roll):
        return None
    from cocbot.pulp import judged
    cid, iid = roll.campaign_id, roll.investigator_id
    svc = CampaignService(conn)
    h = S.held(conn, cid, iid)
    if S.DYING not in h and S.STABILISED not in h:
        return None
    keys, hp, name = S.drop_unfit(svc, cid, iid, actor_id)
    if keys:
        return "stale", S.unfit_line(name, hp, keys, lang)
    if S.DYING in h:
        judged.judge(svc, roll, judged.DYING, cid, iid, lambda: S.dying_failed(svc, cid, iid, actor_id))
        return "dying", None
    from cocbot.preferences import get_language
    reason = render("s3_hourly_reason", get_language(conn, actor_id, None))[:200]
    return "hourly", judged.judge(svc, roll, judged.HOURLY, cid, iid,
                                  lambda: S7.stabilised_failed(svc, cid, iid, actor_id, reason))


def con_failed(svc, campaign_id: int, investigator_id: int, actor_id: object,
               source: Optional[int]) -> Tuple[StdChange, ...]:
    """A Major Wound's CON roll failed above 0: Unconscious (the Keeper's to remove)."""
    w = _Writer(svc, campaign_id, investigator_id, actor_id, source)
    if UNCONSCIOUS_CON in w.h or UNCONSCIOUS_ZERO in w.h:
        return ()
    w.add(UNCONSCIOUS_CON)
    return tuple(w.out)


def dying_failed(svc, campaign_id: int, investigator_id: int, actor_id: object) -> Tuple[StdChange, ...]:
    """A dying investigator's CON roll failed: Dead in place of Dying (keyed to the hit that caused Dying)."""
    w = _Writer(svc, campaign_id, investigator_id, actor_id, None)
    if DYING not in w.h:
        return ()
    w.by = w.h[DYING].source            # the removal names that hit, so the death goes with its revert
    w.add(DEAD, source=w.h[DYING].source)
    w.drop(DYING)
    return tuple(w.out)


def fatal_stabilised(svc, campaign_id: int, investigator_id: int, actor_id: object) -> Tuple[StdChange, ...]:
    """The Keeper ruled death after a failed push. Remove the temporary HP and Stabilised together."""
    from cocbot.characters.service import InvalidState
    from cocbot.i18n import Msg
    marks = held(svc.conn, campaign_id, investigator_id)
    if STABILISED not in marks or DEAD in marks or S._hp(svc, campaign_id, investigator_id) != 1:
        raise InvalidState(Msg("fx17c2_patient_changed"))
    from cocbot.campaigns.hits import change
    return change(svc, campaign_id, investigator_id, actor_id, "fatal", 1, 0).marks


def stabilised_failed(svc, campaign_id: int, investigator_id: int, actor_id: object,
                      reason: Optional[str] = None) -> Tuple[Tuple[StdChange, ...], Optional[int], Optional[int]]:
    """A stabilised investigator's hourly CON roll failed: the hit point First Aid gave is lost (a resource line the
    Keeper can revert) and they are dying again, Dying in place of Stabilised. Returns (changes, HP before, after);
    nothing when they are not stabilised now."""
    from cocbot.campaigns.service import resource_value
    if STABILISED not in held(svc.conn, campaign_id, investigator_id):
        return (), None, None
    p = svc._participant(campaign_id, investigator_id)
    old = (resource_value(svc._view(p), "hp") if p is not None else None) or 0
    from cocbot.campaigns.hits import change
    receipt = change(svc, campaign_id, investigator_id, actor_id, "hourly", old, max(0, old - 1), reason=reason)
    return receipt.marks, receipt.old, receipt.new


def hourly_marks(svc, campaign_id, investigator_id, actor_id, ev, new):
    w = _Writer(svc, campaign_id, investigator_id, actor_id, ev if ev is not None else
                held(svc.conn, campaign_id, investigator_id)[STABILISED].source)
    w.by = ev                           # a removal is tied to this roll's own lost hit point only
    if new == 0:
        w.drop(STABILISED)
        if DEAD not in w.h:
            w.add(DYING)
        w.add(UNCONSCIOUS_ZERO)
    return tuple(w.out)


def recovery_extreme(svc, campaign_id: int, investigator_id: int, actor_id: object,
                     by: Optional[int] = None) -> Tuple[StdChange, ...]:
    """The week's recovery roll was an Extreme success: the Major Wound is gone. "by": the recovery's hit-point line, so
    reverting it puts the Major Wound back (states.after_revert)."""
    w = _Writer(svc, campaign_id, investigator_id, actor_id, by)
    w.drop(MAJOR_WOUND)
    return tuple(w.out)


# --- words -----------------------------------------------------------------------------------------------------------

def change_lines(changes: Sequence[StateChange], lang: str, *, announced=False) -> List[str]:
    """What a post says about the 7e states its change set or removed, one participant at a time."""
    lines: List[str] = []
    by_inv: Dict[int, List[StateChange]] = {}
    for c in changes:
        by_inv.setdefault(c.investigator_id, []).append(c)
    for group in by_inv.values():
        lines += _lines(group, group[0].name, lang, announced)
    return lines


def _lines(group: Sequence[StateChange], name: str, lang: str, announced: bool) -> List[str]:
    lines: List[str] = []
    added = [c.key for c in group if c.added and not c.restored]
    restored = [c.key for c in group if c.restored]
    removed = [c.key for c in group if not c.added and not c.kept and not c.reverted]
    undone = [c.key for c in group if c.reverted]
    if added:
        if not announced:
            lines.append(render("s1_marked", lang, name=name, states=names_text(added, lang)))
        mw = next((c for c in group if c.added and c.key == MAJOR_WOUND), None)
        if mw is not None:
            fallen = DEAD in added or DYING in added or UNCONSCIOUS_ZERO in added or UNCONSCIOUS_CON in added
            lines.append(render("s3_major_zero" if fallen else "s3_major", lang, name=name,
                                half=getattr(mw, "half", None)))
        if DYING in added:
            lines.append(render("s3_dying_hint", lang, name=name))
        if STABILISED in added:
            lines.append(render("s3_stabilised_hint", lang, name=name))
        if DEAD in added:
            lines.append(render("s3_dead_hint", lang))
        if UNCONSCIOUS_CON in added:
            lines.append(render("s3_con_keeper", lang))
        if UNCONSCIOUS_ZERO in added and DYING not in added and DEAD not in added:
            lines.append(render("s3_unconscious_zero", lang, name=name))
    # Dying in place of Stabilised (the hourly roll failed) and the reverse are said by the lines above
    plain = [k for k in removed if k != MAJOR_WOUND and not (k == DYING and (STABILISED in added or DEAD in added))
             and not (k == STABILISED and (DYING in added or DEAD in added))]
    if plain and (not announced or STABILISED in plain):
        code = "s3_cleared_medicine" if STABILISED in plain else "s1_cleared"
        lines.append(render(code, lang, name=name, states=names_text(plain, lang)))
    gone = next((c for c in group if not c.added and not c.kept and not c.reverted and c.key == MAJOR_WOUND), None)
    if gone is not None:
        half = getattr(gone, "half", None)
        lines.append(render("s3_major_gone" if half is not None else "s3_major_gone_roll", lang, name=name, half=half))
    if undone:
        lines.append(render("s3_cleared_revert", lang, name=name, states=names_text(undone, lang)))
    if restored:
        lines.append(render("s3_restored", lang, name=name, states=names_text(restored, lang)))
        if DYING in restored:
            lines.append(render("s3_dying_hint", lang, name=name))
        if STABILISED in restored:
            lines.append(render("s3_stabilised_hint", lang, name=name))
    if any(c.kept for c in group):
        lines.append(render("s3_dead_stays", lang, name=name))
    return lines


def state_added(changes: Sequence[StateChange], key: str) -> Optional[StateChange]:
    """The change that set the state key, if any."""
    return next((c for c in changes or () if c.added and c.key == key), None)


def is_std(changes: Sequence[StateChange]) -> bool:
    return any(getattr(c, "std", False) for c in changes or ())


__all__ = ["FIRST_AID", "MEDICINE", "StdChange", "after_hp", "rulings", "change_lines", "con_failed",
           "dying_failed", "fatal_stabilised", "half_of", "healing", "take_ruling", "is_std", "reconcile", "recovery_extreme",
           "stabilised_failed", "state_added"]
