"""Wound marks for Pulp and standard 7e campaigns, including reconciliation and reversals.

Rules (docs/PULP.md 2.16, "States the bot holds"; Pulp Cthulhu pp. 66-67): a hit's outcome of dead, dying or
unconscious (cocbot.pulp.rules.wound_outcome) is stored on the participant as a condition with a state_key
(migration 117), so it is never confused with a Keeper's free-text condition:

* dead: one hit of at least the maximum (including a hit at zero); removed by the Keeper, by reverting the
  hit, or by Avoiding Certain Death (after_avoid_death);
* dying (with unconscious_zero): one hit of at least half the maximum that reaches 0, or lands on a hero at 0;
* unconscious_zero: 0 hit points from a smaller hit;
* unconscious_con: a failed CON roll to stay conscious above 0 (the wound's "Roll CON"); the Keeper removes it.

Any gain that takes hit points above 0 removes Dying and the Unconscious that came from reaching 0. Each state set or
removed is a condition_add / condition_remove line in campaign History. See states_std for standard
7e writes, con_checks for the Pulp CON rolls and condition_text for sheet and post wording.

Every writer here runs inside its caller's transaction.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from cocbot.db import history
from cocbot import event_kinds as ek
from engine.text.i18n import render, Msg
from cocbot.rulesets import PULP

DYING, DEAD, UNCONSCIOUS_ZERO, UNCONSCIOUS_CON = "dying", "dead", "unconscious_zero", "unconscious_con"
MAJOR_WOUND, STABILISED = "major_wound", "stabilised"      # standard 7e only (cocbot.pulp.states_std)
KEYS = (DEAD, DYING, UNCONSCIOUS_ZERO, UNCONSCIOUS_CON) + (STABILISED, MAJOR_WOUND)
# the label stored in campaign_conditions.label (shown as stored where a reader does not know the key)
LABELS = {DEAD: "Dead", DYING: "Dying", UNCONSCIOUS_ZERO: "Unconscious", UNCONSCIOUS_CON: "Unconscious"}
LABELS.update({MAJOR_WOUND: "Major Wound", STABILISED: "Stabilised"})
CLEARED_BY_GAIN = (DYING, UNCONSCIOUS_ZERO)


@dataclass(frozen=True)
class StateChange:
    """One state the bot set (added) or removed on one participant."""
    key: str
    added: bool
    campaign_id: int
    investigator_id: int
    name: str
    user_id: str
    kept: bool = False          # Dead held through a gain (said, not changed)
    reverted: bool = False      # removed because the hit that set it was reverted
    avoided: bool = False       # removed by Avoiding Certain Death
    restored: bool = False      # put back: the change that removed it was reverted (after_revert)
    lifted: bool = False        # lifted by a round of staying conscious (its post says so itself)


@dataclass(frozen=True)
class Held:
    key: str
    condition_id: int
    source: Optional[int]


def state_name(key: str, lang: str) -> str:
    if key in (MAJOR_WOUND, STABILISED):
        return render(f"s3_state_{key}", lang)
    return render(f"s1_state_{'unconscious' if key.startswith('unconscious') else key}", lang)


def held(conn, campaign_id: int, investigator_id: int) -> Dict[str, Held]:
    """The bot's states the participant holds now, by key."""
    rows = conn.execute("SELECT state_key, condition_id, state_source FROM campaign_conditions WHERE campaign_id=? "
                        "AND investigator_id=? AND removed_at IS NULL AND state_key IS NOT NULL ORDER BY condition_id",
                        (int(campaign_id), int(investigator_id))).fetchall()
    return {r[0]: Held(r[0], int(r[1]), None if r[2] is None else int(r[2])) for r in rows}


def held_keys(conn, campaign_id: Optional[int], investigator_id: Optional[int]) -> Tuple[str, ...]:
    """The keys held, worst first (dead, dying, unconscious); () outside a campaign."""
    if campaign_id is None or investigator_id is None:
        return ()
    h = held(conn, campaign_id, investigator_id)
    return tuple(k for k in KEYS if k in h)


def keys_of(conditions) -> Tuple[str, ...]:
    """The bot's state keys among a participant's conditions (cocbot.campaigns.roster.Condition), worst first."""
    have = {getattr(c, "state_key", None) for c in conditions}
    return tuple(k for k in KEYS if k in have)


def _who(conn, campaign_id: int, investigator_id: int) -> Tuple[str, str]:
    r = conn.execute("SELECT i.name, ci.user_id FROM campaign_investigators ci JOIN investigators i "
                     "ON i.investigator_id = ci.investigator_id WHERE ci.campaign_id=? AND ci.investigator_id=?",
                     (int(campaign_id), int(investigator_id))).fetchone()
    return (r[0], str(r[1])) if r else ("?", "")


def _pulp(svc, campaign_id: int) -> bool:
    return svc.channel_rules(campaign_id)[1].ruleset == PULP


def _add(svc, campaign_id: int, investigator_id: int, key: str, actor_id: object, source: Optional[int],
         who: Tuple[str, str]) -> StateChange:
    cur = svc.conn.execute("INSERT INTO campaign_conditions (campaign_id, investigator_id, label, added_by, state_key, "
                           "state_source) VALUES (?, ?, ?, ?, ?, ?)",
                           (int(campaign_id), int(investigator_id), LABELS[key], str(actor_id), key, source))
    svc.log_event(campaign_id, actor_id, ek.CONDITION_ADD, investigator_id, "condition", None, LABELS[key], None,
             ref_id=int(cur.lastrowid))
    if key == DEAD:
        from cocbot.pulp.psychic import close_pending
        close_pending(svc.conn, campaign_id, investigator_id, actor_id)
    return StateChange(key, True, int(campaign_id), int(investigator_id), *who)


def _remove(svc, campaign_id: int, investigator_id: int, h: Held, actor_id: object,
            who: Tuple[str, str], reverted: bool = False, avoided: bool = False,
            by: Optional[int] = None) -> StateChange:
    """by: the change (its campaign event) that removes the mark, as the removal line's new_value (removed_by)."""
    svc.conn.execute("UPDATE campaign_conditions SET removed_by=?, removed_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                     "WHERE condition_id=? AND removed_at IS NULL", (str(actor_id), h.condition_id))
    svc.log_event(campaign_id, actor_id, ek.CONDITION_REMOVE, investigator_id, "condition", LABELS[h.key], by, None,
             ref_id=h.condition_id)
    return StateChange(h.key, False, int(campaign_id), int(investigator_id), *who, reverted=reverted, avoided=avoided)


def _hit_plan(h: Dict[str, Held], outcome: str) -> Tuple[Tuple[str, ...], Tuple[str, ...]]:
    """(keys to add, keys to remove) for one hit's outcome against the states held. A hero marked Dead gains nothing
    from a hit short of the maximum (no Unconscious beside Dead)."""
    if outcome == "dead":
        return tuple(k for k in (DEAD,) if k not in h), tuple(k for k in (DYING,) if k in h)
    if DEAD in h:
        return (), ()
    if outcome in ("dying", "unconscious"):
        wanted = (DYING, UNCONSCIOUS_ZERO) if outcome == "dying" and DEAD not in h else (UNCONSCIOUS_ZERO,)
        if UNCONSCIOUS_CON in h:        # one Unconscious mark is held, not two
            wanted = tuple(k for k in wanted if k != UNCONSCIOUS_ZERO)
        return tuple(k for k in wanted if k not in h), ()
    return (), ()


def _apply_plan(svc, campaign_id: int, investigator_id: int, h: Dict[str, Held], plan, actor_id: object,
                source: Optional[int], who: Tuple[str, str]) -> List[StateChange]:
    add, remove = plan
    out = [_add(svc, campaign_id, investigator_id, k, actor_id, source, who) for k in add]
    out += [_remove(svc, campaign_id, investigator_id, h[k], actor_id, who, by=source)      # dead in place of dying
            for k in remove]
    return out


def after_hp(svc, campaign_id: int, investigator_id: int, old: Optional[int], new: Optional[int],
             maximum: Optional[int], actor_id: object, source: Optional[int] = None) -> Tuple[StateChange, ...]:
    """Marks removed by a gain. Damage uses the outcome on the receipt."""
    if old is None or new is None or new <= old:
        return ()
    if not _pulp(svc, campaign_id):
        from cocbot.pulp import states_std
        return states_std.after_hp(svc, campaign_id, investigator_id, old, new, maximum, actor_id, source)
    h = held(svc.conn, campaign_id, investigator_id)
    who = _who(svc.conn, campaign_id, investigator_id)
    out: List[StateChange] = []
    if new > 0:
        for key in CLEARED_BY_GAIN:
            if key in h:
                out.append(_remove(svc, campaign_id, investigator_id, h[key], actor_id, who, by=source))
        if DEAD in h:
            out.append(StateChange(DEAD, False, int(campaign_id), int(investigator_id), *who, kept=True))
    return tuple(out)


TABLE_REF = -1


def wound_marks(svc, cid, iid, actor, event, wound):
    """Apply the marks of one Pulp hit, including a hit at zero."""
    h = held(svc.conn, cid, iid)
    return tuple(_apply_plan(svc, cid, iid, h, _hit_plan(h, wound.outcome), actor, event, _who(svc.conn, cid, iid)))


def after_avoid_death(svc, campaign_id: int, investigator_id: int, hp_before: Optional[int],
                      hp_after: Optional[int], actor_id: object, source: Optional[int] = None
                      ) -> Tuple[StateChange, ...]:
    """Avoiding Certain Death (all Luck): it ends Dead as it ends Dying (and the Unconscious from 0), whatever hit
    points it gave back (docs/PULP.md "States the bot holds"). Used in place of after_hp for that action."""
    if not _pulp(svc, campaign_id) or hp_after is None or int(hp_after) < 1:
        return ()
    h = held(svc.conn, campaign_id, investigator_id)
    who = _who(svc.conn, campaign_id, investigator_id)
    return tuple(_remove(svc, campaign_id, investigator_id, h[k], actor_id, who, avoided=True, by=source)
                 for k in (DEAD, DYING, UNCONSCIOUS_ZERO) if k in h)       # by: tied to its HP line


def con_zero_dead(svc, campaign_id: int, investigator_id: int, actor_id: object) -> Tuple[StateChange, ...]:
    """(Keeper Rulebook p. 37): CON brought to 0 is death. Dead is set, in place of the marks a
    killing hit replaces, by the killing hit's own writer (Pulp: _hit_plan "dead", Dying goes; standard 7e:
    states_std, Dying and Stabilised go), once. Tied to no history line: while CON is 0 nothing removes it
    (con_zero_refusal); once CON is back above 0, a Keeper removes it on the Console."""
    if not _pulp(svc, campaign_id):
        from cocbot.pulp import states_std
        return states_std.con_zero_dead(svc, campaign_id, investigator_id, actor_id)
    h = held(svc.conn, campaign_id, investigator_id)
    return tuple(_apply_plan(svc, campaign_id, investigator_id, h, _hit_plan(h, "dead"), actor_id, None,
                             _who(svc.conn, campaign_id, investigator_id)))


def con_zero_refusal(svc, campaign_id: int, investigator_id: Optional[int]):
    """The one question every writer that raises a participant's hit points or removes Dead asks.
    While CON is 0 the investigator is dead (Keeper Rulebook p. 37), read from the sheet now: no revert, heal, gain or
    removal brings them back. A Msg naming the way out (set CON back first), or None."""
    if investigator_id is None:
        return None
    p = svc.participant(campaign_id, investigator_id)
    if p is None:
        return None
    inv = svc._view(p)
    con = inv.characteristics.get("CON")
    if con is None or int(con) > 0:
        return None
    return Msg("fxclp_con_zero", name=inv.name)


def reconcile(svc, campaign_id: int, investigator_id: int, hp: Optional[int], actor_id: object
              ) -> Tuple[StateChange, ...]:
    """Hit points that arrived other than through the campaign's writers (a hero returning to the campaign after
    healing elsewhere): above 0, Dying and the Unconscious from reaching 0 go, as a gain removes them (in a standard
    7e campaign also Stabilised, and the Major Wound at half the maximum or more: states_std.reconcile)."""
    if hp is None or int(hp) < 1:
        return ()
    if not _pulp(svc, campaign_id):
        from cocbot.pulp import states_std
        return states_std.reconcile(svc, campaign_id, investigator_id, hp, actor_id)
    h = held(svc.conn, campaign_id, investigator_id)
    if not any(k in h for k in CLEARED_BY_GAIN):
        return ()
    who = _who(svc.conn, campaign_id, investigator_id)
    return tuple(_remove(svc, campaign_id, investigator_id, h[k], actor_id, who) for k in CLEARED_BY_GAIN if k in h)


STD_ONLY = (MAJOR_WOUND, STABILISED)        # marks Pulp has no rules for


def ruleset_marks(svc, campaign_id, ruleset):
    """A missing mark means Dying needs review in standard play, with no automatic removal."""
    if ruleset != PULP:
        rows = svc.conn.execute("SELECT DISTINCT c.investigator_id FROM campaign_conditions c WHERE c.campaign_id=? "
                                "AND c.removed_at IS NULL AND c.state_key=? AND NOT EXISTS (SELECT 1 FROM "
                                "campaign_conditions m WHERE m.campaign_id=c.campaign_id AND m.investigator_id="
                                "c.investigator_id AND m.removed_at IS NULL AND m.state_key=?) ORDER BY c.investigator_id",
                                (int(campaign_id), DYING, MAJOR_WOUND)).fetchall()
        for iid, in rows:
            yield iid, _who(svc.conn, campaign_id, iid), None
        return
    rows = svc.conn.execute("SELECT condition_id, investigator_id, state_key, state_source FROM campaign_conditions "
                            "WHERE campaign_id=? AND removed_at IS NULL AND state_key IN (?, ?) ORDER BY condition_id",
                            (int(campaign_id), *STD_ONLY)).fetchall()
    for cond, iid, key, source in rows:
        yield iid, _who(svc.conn, campaign_id, iid), Held(key, int(cond), source)


def ruleset_changed(svc, campaign_id: int, ruleset: str, actor_id: object) -> Tuple[str, ...]:
    names = []
    for iid, who, mark in ruleset_marks(svc, campaign_id, ruleset):
        if mark:
            _remove(svc, campaign_id, iid, mark, actor_id, who)
        if not mark or who[0] not in names:
            names.append(who[0])
    return tuple(names)


def unfit_all(svc, campaign_id, *, pulp=None):
    for (iid,) in svc.conn.execute("SELECT investigator_id FROM campaign_investigators WHERE campaign_id=? AND "
                                   "status='active' ORDER BY utc_epoch(joined_at) NULLS LAST, investigator_id",
                                   (int(campaign_id),)).fetchall():
        keys, hp = unfit(svc, campaign_id, iid, pulp=pulp)
        if keys:
            yield iid, _who(svc.conn, campaign_id, iid), hp, keys


def drop_unfit_all(svc, campaign_id: int, actor_id: object) -> List[Tuple[str, Optional[int], Tuple[str, ...]]]:
    out = []
    for iid, who, hp, keys in unfit_all(svc, campaign_id):
        _drop(svc, campaign_id, iid, actor_id, who, keys)
        out.append((who[0], hp, keys))
    return out


def after_revert(svc, campaign_id: int, investigator_id: int, reverted_event: int, old: Optional[int],
                 new: Optional[int], actor_id: object) -> Tuple[StateChange, ...]:
    """Reverting a hit-point change (a resource line on HP or a hit at 0), in either ruleset: every mark that change set
    goes (Dead and the Major Wound included), and every mark it removed comes back (its removal line marked reverted).
    CampaignService.revert reverts such a change only while nothing later has changed the investigator's hit points or
    wound marks (newest first), so the hit points set back are the ones the change found and so are these
    marks. A mark held again now is not doubled, nothing comes back beside Dead, one Unconscious mark at most is held,
    Dying and the Unconscious from 0 never come back above 0 hit points, and Major Wound and Stabilised never in a Pulp
    campaign."""
    pulp = _pulp(svc, campaign_id)
    if pulp:
        make = StateChange
    else:
        from cocbot.pulp.states_std import StdChange as make     # its own words in change_lines
    conn = svc.conn
    who = _who(conn, campaign_id, investigator_id)
    out: List[StateChange] = []
    for h in held(conn, campaign_id, investigator_id).values():
        if h.source == int(reverted_event):
            _remove(svc, campaign_id, investigator_id, h, actor_id, who, by=int(reverted_event))
            out.append(make(h.key, False, int(campaign_id), int(investigator_id), *who, reverted=True))
    hp = _hp(svc, campaign_id, investigator_id)
    for ev_id, cond in removed_by(conn, campaign_id, investigator_id, int(reverted_event)):
        r = conn.execute("SELECT state_key, state_source FROM campaign_conditions WHERE condition_id=? AND "
                         "investigator_id=?", (cond, int(investigator_id))).fetchone()
        if r is None or (r[1] is not None and int(r[1]) == int(reverted_event)):
            continue                    # a mark the change set itself (then removed by a dying roll) stays off
        key = r[0]
        h = held(conn, campaign_id, investigator_id)
        if (key is None or key in h or DEAD in h
                or (key in (UNCONSCIOUS_ZERO, UNCONSCIOUS_CON) and {UNCONSCIOUS_ZERO, UNCONSCIOUS_CON} & set(h))
                or not fits(svc, campaign_id, investigator_id, key, hp, h, pulp)):
            continue
        conn.execute("UPDATE campaign_conditions SET removed_by=NULL, removed_at=NULL WHERE condition_id=?", (cond,))
        back = svc.log_event(campaign_id, actor_id, ek.REVERT, investigator_id, "condition", None, LABELS[key], None,
                        ref_id=cond, reverts=ev_id)
        history.reverse(conn, back, ev_id)
        out.append(make(key, True, int(campaign_id), int(investigator_id), *who, restored=True))
    return tuple(out)


def removed_by(conn, campaign_id: int, investigator_id: int, event: int) -> List[Tuple[int, int]]:
    """(removal line, condition) of each mark the change "event" removed and that is still off: the condition_remove
    lines naming that change (their new_value, written by _remove's by), not yet reverted. A Keeper's own removal names
    none. Lines written before removals named their change name none either (those marks are the Keeper's to put back)."""
    return [(int(e), int(c)) for e, c in conn.execute(
        "SELECT e.event_id, e.ref_id FROM campaign_events e JOIN campaign_conditions c ON c.condition_id = e.ref_id "
        f"WHERE e.kind='{ek.CONDITION_REMOVE}' AND e.campaign_id=? AND e.investigator_id=? AND e.new_value=? "
        "AND e.reverted_by_event_id IS NULL AND c.removed_at IS NOT NULL ORDER BY e.event_id",
        (int(campaign_id), int(investigator_id), str(int(event))))]


def later_lines(conn, campaign_id: int, investigator_id: int, event: int) -> List[int]:
    """Newest first: the history lines after the change "event" that still stand (not reverted, not
    themselves reverts) and change the investigator's hit points (any kind of line on HP: a resource line, a hit at 0,
    Pulp healing) or set or remove a wound mark (a condition line whose condition has a state_key), newest first. A mark
    line tied to a hit-point change does not count on its own: the marks a change set (state_source) and the removals
    that name it (removed_by, its revert's included) go and come back with that change. So the change's own lines never
    count, a later standing hit-point line is listed in place of its marks, and a later one already reverted took its
    marks with it."""
    rows = conn.execute(
        "SELECT e.event_id, e.field, e.kind, c.state_source, e.new_value, e.reverted_by_event_id FROM campaign_events e "
        f"LEFT JOIN campaign_conditions c ON c.condition_id = e.ref_id AND e.kind IN ('{ek.CONDITION_ADD}', '{ek.CONDITION_REMOVE}') "
        f"WHERE e.campaign_id=? AND e.investigator_id=? AND e.event_id > ? AND e.kind != '{ek.REVERT}' "
        "AND (e.field = 'hp' OR c.state_key IS NOT NULL) ORDER BY e.event_id DESC",
        (int(campaign_id), int(investigator_id), int(event))).fetchall()
    tied = {str(int(event))} | {str(int(r[0])) for r in rows if r[1] == "hp"}
    out: List[int] = []
    for ev_id, field, kind, source, named, reverted in rows:
        if reverted is not None:
            continue
        if field != "hp":
            tie = source if kind == ek.CONDITION_ADD else named
            if tie is not None and str(tie) in tied:
                continue
        out.append(int(ev_id))
    return out


def _hp(svc, campaign_id: int, investigator_id: int) -> Optional[int]:
    p = svc.participant(campaign_id, investigator_id)
    return None if p is None or p.hp is None else int(p.hp)


def avoid_offered(conn, campaign_id: int, investigator_id: int) -> bool:
    """Avoid death is offered: the campaign allows it and the hero has the Luck for it (Pulp Cthulhu p. 66)."""
    from cocbot.campaigns.service import CampaignService
    from cocbot.pulp import rules
    svc = CampaignService(conn)
    p = svc.participant(campaign_id, investigator_id)
    return p is not None and rules.avoid_death_eligible(p.luck) and svc.channel_rules(campaign_id)[1].pulp_avoid_death


def fits(svc, campaign_id: int, investigator_id: int, key: str, hp: Optional[int], h, pulp: bool) -> bool:
    """Whether the wound mark "key" fits an investigator with "hp" hit points holding the marks "h" now.
    Both rulesets: Dying means 0 hit points. The Unconscious from reaching 0 means 0 hit points too, except in standard
    7e beside Stabilised (First Aid leaves it, Medicine ends both). Stabilised (7e only) means below half the maximum
    (ours: First Aid leaves 1 hit point and every other gain ends it). A mark of standard 7e only (Major Wound,
    Stabilised) never fits under Pulp. Dead, the Unconscious of a failed CON roll and the Major Wound have no hit-point
    condition. Unknown hit points: it fits."""
    if pulp and key in STD_ONLY:
        return False
    if hp is None:
        return True
    if key == DYING:
        return hp == 0
    if key == UNCONSCIOUS_ZERO:
        return hp == 0 or (not pulp and STABILISED in h and fits(svc, campaign_id, investigator_id, STABILISED, hp,
                                                                  h, pulp))
    if key == STABILISED:
        from cocbot.campaigns.records import resource_max
        from cocbot.pulp.states_std import half_of
        p = svc.participant(campaign_id, investigator_id)
        top = None if p is None else resource_max(svc._view(p), "hp")
        return top is None or top < 1 or hp < half_of(top)
    return True


def mark_back_refusal(svc, campaign_id: int, investigator_id: int, key: Optional[str]):
    """Why reverting the removal of the wound mark "key" by hand is refused (a Msg; None: it is not): the
    mark would not fit now (fits): a mark of standard 7e only in a Pulp campaign, or Dying (or the Unconscious from 0)
    on an investigator above 0 hit points."""
    if key is None or key not in KEYS:
        return None
    pulp = _pulp(svc, campaign_id)
    hp = _hp(svc, campaign_id, investigator_id)
    h = held(svc.conn, campaign_id, investigator_id)
    if fits(svc, campaign_id, investigator_id, key, hp, h, pulp):
        return None
    mark = {c: state_name(key, c) for c in ("en", "zh")}
    if pulp and key in STD_ONLY:
        return Msg("fx_x_mark_back_pulp", mark=mark)
    return Msg("fx_x_mark_back_above_zero", mark=mark, hp=hp)


def unfit(svc, campaign_id: int, investigator_id: int, *, pulp=None) -> Tuple[Tuple[str, ...], Optional[int]]:
    """Never judged stale: the wound marks held now that do not fit the sheet now (fits), and the hit points
    now. Stabilised is judged first, so an Unconscious that only fitted beside it goes with it."""
    hp = _hp(svc, campaign_id, investigator_id)
    if hp is None:
        return (), None
    h = dict(held(svc.conn, campaign_id, investigator_id))
    if pulp is None:
        pulp = _pulp(svc, campaign_id)
    elif pulp:  # Preview the second pass after removing the standard-only marks.
        for key in STD_ONLY:
            h.pop(key, None)
    out: List[str] = []
    for k in (STABILISED, DYING, UNCONSCIOUS_ZERO, MAJOR_WOUND):
        if k in h and not fits(svc, campaign_id, investigator_id, k, hp, h, pulp):
            out.append(k)
            del h[k]
    return tuple(out), hp


def drop_unfit(svc, campaign_id: int, investigator_id: int, actor_id: object
               ) -> Tuple[Tuple[str, ...], Optional[int], str]:
    """The marks that no longer fit (unfit) removed, each with its condition_remove line. Returns (their keys, the hit
    points now, the investigator's name); () when every mark fits."""
    keys, hp = unfit(svc, campaign_id, investigator_id)
    who = _who(svc.conn, campaign_id, investigator_id)
    if keys:
        _drop(svc, campaign_id, investigator_id, actor_id, who, keys)
    return keys, hp, who[0]


def _drop(svc, campaign_id, investigator_id, actor_id, who, keys):
    h = held(svc.conn, campaign_id, investigator_id)
    for k in keys:
        _remove(svc, campaign_id, investigator_id, h[k], actor_id, who)


def con_failed(svc, campaign_id: int, investigator_id: int, actor_id: object,
               source: Optional[int]) -> Tuple[StateChange, ...]:
    """The wound's "Roll CON" failed above 0 hit points: Unconscious (the Keeper's to remove)."""
    if not _pulp(svc, campaign_id):
        from cocbot.pulp import states_std
        return states_std.con_failed(svc, campaign_id, investigator_id, actor_id, source)
    h = held(svc.conn, campaign_id, investigator_id)
    if UNCONSCIOUS_CON in h or UNCONSCIOUS_ZERO in h or not _pulp(svc, campaign_id):
        return ()
    return (_add(svc, campaign_id, investigator_id, UNCONSCIOUS_CON, actor_id, source,
                 _who(svc.conn, campaign_id, investigator_id)),)


def fatal_ruling(svc, cid, iid, actor, ruling, mark):
    """A Keeper's decision is a separate cause from the wound that left the patient dying."""
    from cocbot.pulp import states_std
    if mark.key == STABILISED:
        changes = states_std.fatal_stabilised(svc, cid, iid, actor)
    elif _pulp(svc, cid):
        who = _who(svc.conn, cid, iid)
        changes = (_add(svc, cid, iid, DEAD, actor, ruling, who),
                   _remove(svc, cid, iid, mark, actor, who, by=ruling))
    else:
        changes = states_std._Writer(svc, cid, iid, actor, ruling).die()
    events = {kind: ev for ev, kind in svc.conn.execute(
        "SELECT event_id, kind FROM campaign_events WHERE campaign_id=? AND investigator_id=? AND event_id>?",
        (cid, iid, ruling))}
    svc.conn.execute("INSERT INTO fatal_rulings(ruling, death, removal, temporary_hp) VALUES (?,?,?,?)",
                     (ruling, events[ek.CONDITION_ADD], events[ek.CONDITION_REMOVE], events.get(ek.RESOURCE)))
    return changes


def dying_failed(svc, campaign_id: int, investigator_id: int, actor_id: object) -> Tuple[StateChange, ...]:
    """A dying hero's CON roll failed: Dead in place of Dying (keyed to the hit that caused Dying)."""
    if not _pulp(svc, campaign_id):
        from cocbot.pulp import states_std
        return states_std.dying_failed(svc, campaign_id, investigator_id, actor_id)
    h = held(svc.conn, campaign_id, investigator_id)
    if DYING not in h:
        return ()
    who = _who(svc.conn, campaign_id, investigator_id)
    out = [] if DEAD in h else [_add(svc, campaign_id, investigator_id, DEAD, actor_id, h[DYING].source, who)]
    # the removal names that hit too, so the death goes with the hit's revert and counts as its own line
    out.append(_remove(svc, campaign_id, investigator_id, h[DYING], actor_id, who, by=h[DYING].source))
    return tuple(out)


def dying_added(changes: Sequence[StateChange]) -> Optional[StateChange]:
    return next((c for c in changes if c.added and c.key == DYING), None)


def dead_added(changes: Sequence[StateChange]) -> Optional[StateChange]:
    return next((c for c in changes if c.added and c.key == DEAD), None)


def dying_removed(changes: Sequence[StateChange]) -> List[StateChange]:
    return [c for c in changes if not c.added and not c.kept and c.key == DYING]


__all__ = [
    "CLEARED_BY_GAIN", "DEAD", "DYING", "Held", "KEYS", "LABELS", "StateChange", "UNCONSCIOUS_CON",
    "UNCONSCIOUS_ZERO", "after_hp", "after_revert", "con_failed", "dying_added", "con_zero_dead",
    "con_zero_refusal", "after_avoid_death", "wound_marks", "reconcile",
    "ruleset_changed", "dead_added", "drop_unfit", "later_lines", "mark_back_refusal", "removed_by", "unfit",
    "dying_failed", "dying_removed", "held", "held_keys", "keys_of", "state_name",
]
