"""Lane S1: the states a wound leaves on a Pulp hero in a campaign, held as campaign conditions the bot set.

Rules (docs/PULP.md 2.16, "States the bot holds"; Pulp Cthulhu pp. 66-67): a hit's outcome of dead, dying or
unconscious (cocbot.pulp.rules.wound_outcome) is stored on the participant as a condition with a state_key
(migration 117), so it is never confused with a Keeper's free-text condition:

* dead: one hit of at least the maximum (on a hero at 0 too: hit_at_zero); removed by the Keeper, by reverting the
  hit, or by Avoiding Certain Death (after_avoid_death);
* dying (with unconscious_zero): one hit of at least half the maximum that reaches 0, or lands on a hero at 0;
* unconscious_zero: 0 hit points from a smaller hit;
* unconscious_con: a failed CON roll to stay conscious above 0 (the wound's "Roll CON"); the Keeper removes it.

Any gain that takes hit points above 0 removes Dying and the Unconscious that came from reaching 0. Each state set or
removed is a condition_add / condition_remove line in the campaign history (the Keeper can revert it). Personal heroes
outside a campaign hold no states (docs/PULP.md section 7); in a standard 7e campaign every writer here hands the call to
cocbot.pulp.states_std (lane S3).

Every writer here runs inside its caller's transaction.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from cocbot.rolls.outcome import outcome
from cocbot.i18n import render
from cocbot.pulp import rules as R
from cocbot.rulesets import PULP

DYING, DEAD, UNCONSCIOUS_ZERO, UNCONSCIOUS_CON = "dying", "dead", "unconscious_zero", "unconscious_con"
MAJOR_WOUND, STABILISED = "major_wound", "stabilised"      # lane S3: standard 7e only (cocbot.pulp.states_std)
KEYS = (DEAD, DYING, UNCONSCIOUS_ZERO, UNCONSCIOUS_CON) + (STABILISED, MAJOR_WOUND)
# the label stored in campaign_conditions.label (shown as stored where a reader does not know the key)
LABELS = {DEAD: "Dead", DYING: "Dying", UNCONSCIOUS_ZERO: "Unconscious", UNCONSCIOUS_CON: "Unconscious"}
LABELS.update({MAJOR_WOUND: "Major Wound", STABILISED: "Stabilised"})         # lane S3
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
    lifted: bool = False        # sweep W, W2: lifted by a round of staying conscious (its post says so itself)


@dataclass(frozen=True)
class Held:
    key: str
    condition_id: int
    source: Optional[int]


def state_name(key: str, lang: str) -> str:
    if key in (MAJOR_WOUND, STABILISED):                # lane S3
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
    """The bot's state keys among a participant's conditions (cocbot.campaigns.service.Condition), worst first."""
    have = {getattr(c, "state_key", None) for c in conditions}
    return tuple(k for k in KEYS if k in have)


def hp_tag(keys: Sequence[str], lang: str) -> str:
    """What the sheets and the Console show beside hit points ("" when nothing is held)."""
    return f" 🩸 {render('s1_sheet_states', lang, states=names_text(keys, lang))}" if keys else ""


def mark_sheet(embed, keys: Sequence[str], lang: str) -> None:
    """The sheet's Status field with the states beside HP (before MP)."""
    tag = hp_tag(keys, lang)
    if not tag:
        return
    for n, f in enumerate(embed.fields):
        if f.name == "Status" and " · **MP**" in (f.value or ""):
            embed.set_field_at(n, name=f.name, value=f.value.replace(" · **MP**", tag + " · **MP**", 1)[:1024],
                               inline=f.inline)
            return


def names_text(keys: Sequence[str], lang: str) -> str:
    """"Dying, Unconscious": each state once (the two Unconscious keys read the same)."""
    out: List[str] = []
    for k in keys:
        n = state_name(k, lang)
        if n not in out:
            out.append(n)
    return ", ".join(out)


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
    svc._log(campaign_id, actor_id, "condition_add", investigator_id, "condition", None, LABELS[key], None,
             ref_id=int(cur.lastrowid))
    return StateChange(key, True, int(campaign_id), int(investigator_id), *who)


def _remove(svc, campaign_id: int, investigator_id: int, h: Held, actor_id: object,
            who: Tuple[str, str], reverted: bool = False, avoided: bool = False,
            by: Optional[int] = None) -> StateChange:
    """by: the change (its campaign event) that removes the mark, as the removal line's new_value (removed_by)."""
    svc.conn.execute("UPDATE campaign_conditions SET removed_by=?, removed_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                     "WHERE condition_id=? AND removed_at IS NULL", (str(actor_id), h.condition_id))
    svc._log(campaign_id, actor_id, "condition_remove", investigator_id, "condition", LABELS[h.key], by, None,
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
             maximum: Optional[int], actor_id: object, source: Optional[int] = None,
             loss: Optional[int] = None) -> Tuple[StateChange, ...]:
    """The states one written HP change sets or removes (in a Pulp campaign only). A loss is one hit of "loss"
    (default old - new, as /pulp wound reads it); a gain that leaves hit points above 0 removes Dying and the
    Unconscious from reaching 0. "source": the campaign event of the change. A hit on a hero already at 0 writes
    no hit points: hit_at_zero judges it. Inside not_a_hit (sweep W, W6) a loss sets nothing."""
    if is_not_a_hit() and old is not None and new is not None and new < old:
        return ()
    if not _pulp(svc, campaign_id):                     # lane S3: a standard 7e campaign's own states
        from cocbot.pulp import states_std
        return states_std.after_hp(svc, campaign_id, investigator_id, old, new, maximum, actor_id, source, loss)
    if old is None or new is None or new == old or not _pulp(svc, campaign_id):
        return ()
    h = held(svc.conn, campaign_id, investigator_id)
    who = _who(svc.conn, campaign_id, investigator_id)
    out: List[StateChange] = []
    if new < old:
        if maximum is None or maximum < 1:
            return ()
        w = R.wound_outcome(maximum, old, max(0, loss if loss is not None else old - new))
        out += _apply_plan(svc, campaign_id, investigator_id, h, _hit_plan(h, w.outcome), actor_id, source, who)
    elif new > 0:
        for key in CLEARED_BY_GAIN:
            if key in h:
                out.append(_remove(svc, campaign_id, investigator_id, h[key], actor_id, who, by=source))
        if DEAD in h:
            out.append(StateChange(DEAD, False, int(campaign_id), int(investigator_id), *who, kept=True))
    return tuple(out)


HIT_AT_ZERO = "hp_hit"         # the history line of a hit on a hero at 0 (old_value "0", new_value: the hit)

_NOT_A_HIT = ContextVar("sw_w_not_a_hit", default=False)


@contextmanager
def not_a_hit():
    """Sweep W, W6 (Pulp Cthulhu p. 76): a loss of hit points written inside this block is not a hit (the Battered
    bout's halving): no wound outcome is judged, no CON roll asked and no mark set (after_hp, and the result's wound
    line, cocbot.ui.quick_adjust_text.wound)."""
    token = _NOT_A_HIT.set(True)
    try:
        yield
    finally:
        _NOT_A_HIT.reset(token)


def is_not_a_hit() -> bool:
    return _NOT_A_HIT.get()


# fix FX16C, FC-2: ref_id of a hit point line a Pulp table result wrote (its Apply; the Battered bout's halving among
# them): not a hit a typed CON check is read for (con_owed). No real event id is negative.
TABLE_REF = -1
_TABLE = ContextVar("fx16c_table_result", default=False)


@contextmanager
def table_result():
    """Fix FX16C, FC-2: hit point lines written inside this block are a table result's (TABLE_REF)."""
    token = _TABLE.set(True)
    try:
        yield
    finally:
        _TABLE.reset(token)


def is_table_result() -> bool:
    return _TABLE.get() or _NOT_A_HIT.get()


def hit_at_zero(svc, campaign_id: int, investigator_id: int, maximum: Optional[int], loss: int, actor_id: object,
                reason: Optional[str] = None, ref_id: Optional[int] = None
                ) -> Tuple[Tuple[StateChange, ...], Optional[int]]:
    """A hit of "loss" on a hero already at 0 hit points (nothing to write on hit points), in a Pulp campaign: one of
    at least the maximum marks Dead in place of Dying; one of at least half the maximum marks Dying (with the
    Unconscious from 0); a smaller one changes nothing. A change is logged first as a history line of its own
    (HIT_AT_ZERO), which the states are keyed to, so reverting it takes them away; a hit that changes nothing is
    logged too (fix run FX12A). Returns (the changes, that line's event; None when nothing changed)."""
    if not _pulp(svc, campaign_id) or maximum is None or maximum < 1 or loss < 1:
        return (), None
    h = held(svc.conn, campaign_id, investigator_id)
    plan = _hit_plan(h, R.wound_outcome(maximum, 0, int(loss)).outcome)
    if not plan[0] and not plan[1]:
        # fix run FX12A, A-1: a hit that changes nothing (a hero already Dead, or a small one) still leaves its line, so
        # a judged roll's Luck or push sees that something later stands
        svc._log(campaign_id, actor_id, HIT_AT_ZERO, investigator_id, "hp", "0", str(int(loss)), reason, ref_id=ref_id)
        return (), None
    ev = svc._log(campaign_id, actor_id, HIT_AT_ZERO, investigator_id, "hp", "0", str(int(loss)), reason,
                  ref_id=ref_id)
    who = _who(svc.conn, campaign_id, investigator_id)
    return tuple(_apply_plan(svc, campaign_id, investigator_id, h, plan, actor_id, ev, who)), ev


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
                 for k in (DEAD, DYING, UNCONSCIOUS_ZERO) if k in h)       # by: tied to its HP line (fix FX2)


def con_zero_dead(svc, campaign_id: int, investigator_id: int, actor_id: object) -> Tuple[StateChange, ...]:
    """Fix run FXCLP, P-1 (Keeper Rulebook p. 37): CON brought to 0 is death. Dead is set, in place of the marks a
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
    """Fix run FXCLP, P-1: the one question every writer that raises a participant's hit points or removes Dead asks.
    While CON is 0 the investigator is dead (Keeper Rulebook p. 37), read from the sheet now: no revert, heal, gain or
    removal brings them back. A Msg naming the way out (set CON back first), or None."""
    if investigator_id is None:
        return None
    p = svc._participant(campaign_id, investigator_id)
    if p is None:
        return None
    inv = svc._view(p)
    con = inv.characteristics.get("CON")
    if con is None or int(con) > 0:
        return None
    from cocbot.i18n import Msg
    return Msg("fxclp_con_zero", name=inv.name)


def reconcile(svc, campaign_id: int, investigator_id: int, hp: Optional[int], actor_id: object
              ) -> Tuple[StateChange, ...]:
    """Hit points that arrived other than through the campaign's writers (a hero returning to the campaign after
    healing elsewhere): above 0, Dying and the Unconscious from reaching 0 go, as a gain removes them (in a standard
    7e campaign also Stabilised, and the Major Wound at half the maximum or more: states_std.reconcile)."""
    if hp is None or int(hp) < 1:
        return ()
    if not _pulp(svc, campaign_id):                     # lane S3
        from cocbot.pulp import states_std
        return states_std.reconcile(svc, campaign_id, investigator_id, hp, actor_id)
    h = held(svc.conn, campaign_id, investigator_id)
    if not any(k in h for k in CLEARED_BY_GAIN):
        return ()
    who = _who(svc.conn, campaign_id, investigator_id)
    return tuple(_remove(svc, campaign_id, investigator_id, h[k], actor_id, who) for k in CLEARED_BY_GAIN if k in h)


STD_ONLY = (MAJOR_WOUND, STABILISED)        # marks Pulp has no rules for


def ruleset_changed(svc, campaign_id: int, ruleset: str, actor_id: object) -> Tuple[str, ...]:
    """A campaign's ruleset changed (CampaignService.set_rules, inside its transaction): under Pulp, the marks only
    standard 7e has (Major Wound, Stabilised) are removed from every participant (each a condition_remove line);
    Dead, Dying and Unconscious carry over either way. Returns the names of those who lost one. Sweep W, W10: under
    standard 7e, the names of those marked Dying with no Major Wound (Keeper Rulebook p. 120: 7e has no Dying without
    one), kept as they are for the Keeper to correct."""
    if ruleset != PULP:
        rows = svc.conn.execute("SELECT DISTINCT c.investigator_id FROM campaign_conditions c WHERE c.campaign_id=? "
                                "AND c.removed_at IS NULL AND c.state_key=? AND NOT EXISTS (SELECT 1 FROM "
                                "campaign_conditions m WHERE m.campaign_id=c.campaign_id AND m.investigator_id="
                                "c.investigator_id AND m.removed_at IS NULL AND m.state_key=?) ORDER BY c.investigator_id",
                                (int(campaign_id), DYING, MAJOR_WOUND)).fetchall()
        return tuple(_who(svc.conn, campaign_id, int(r[0]))[0] for r in rows)
    rows = svc.conn.execute("SELECT condition_id, investigator_id, state_key, state_source FROM campaign_conditions "
                            "WHERE campaign_id=? AND removed_at IS NULL AND state_key IN (?, ?) ORDER BY condition_id",
                            (int(campaign_id), *STD_ONLY)).fetchall()
    names: List[str] = []
    for cond, iid, key, source in rows:
        who = _who(svc.conn, campaign_id, int(iid))
        _remove(svc, campaign_id, int(iid), Held(key, int(cond), source), actor_id, who)
        if who[0] not in names:
            names.append(who[0])
    return tuple(names)


def drop_unfit_all(svc, campaign_id: int, actor_id: object) -> List[Tuple[str, Optional[int], Tuple[str, ...]]]:
    """Fix FX2: after a ruleset change, every active participant's wound marks that no longer fit the sheet under the
    new ruleset (drop_unfit; an Unconscious from 0 that only Stabilised kept, say). (name, hit points, keys) of each."""
    out = []
    for (iid,) in svc.conn.execute("SELECT investigator_id FROM campaign_investigators WHERE campaign_id=? AND "
                                   "status='active' ORDER BY joined_at, investigator_id", (int(campaign_id),)).fetchall():
        keys, hp, name = drop_unfit(svc, campaign_id, int(iid), actor_id)
        if keys:
            out.append((name, hp, keys))
    return out


def after_revert(svc, campaign_id: int, investigator_id: int, reverted_event: int, old: Optional[int],
                 new: Optional[int], actor_id: object) -> Tuple[StateChange, ...]:
    """Reverting a hit-point change (a resource line on HP or a hit at 0), in either ruleset: every mark that change set
    goes (Dead and the Major Wound included), and every mark it removed comes back (its removal line marked reverted).
    CampaignService.revert reverts such a change only while nothing later has changed the investigator's hit points or
    wound marks (fix run X, newest first), so the hit points set back are the ones the change found and so are these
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
        back = svc._log(campaign_id, actor_id, "revert", investigator_id, "condition", None, LABELS[key], None,
                        ref_id=cond, reverts=ev_id)
        conn.execute("UPDATE campaign_events SET reverted_by_event_id=? WHERE event_id=?", (back, ev_id))
        out.append(make(key, True, int(campaign_id), int(investigator_id), *who, restored=True))
    return tuple(out)


def removed_by(conn, campaign_id: int, investigator_id: int, event: int) -> List[Tuple[int, int]]:
    """(removal line, condition) of each mark the change "event" removed and that is still off: the condition_remove
    lines naming that change (their new_value, written by _remove's by), not yet reverted. A Keeper's own removal names
    none. Lines written before removals named their change name none either (those marks are the Keeper's to put back)."""
    return [(int(e), int(c)) for e, c in conn.execute(
        "SELECT e.event_id, e.ref_id FROM campaign_events e JOIN campaign_conditions c ON c.condition_id = e.ref_id "
        "WHERE e.kind='condition_remove' AND e.campaign_id=? AND e.investigator_id=? AND e.new_value=? "
        "AND e.reverted_by_event_id IS NULL AND c.removed_at IS NOT NULL ORDER BY e.event_id",
        (int(campaign_id), int(investigator_id), str(int(event))))]


def later_lines(conn, campaign_id: int, investigator_id: int, event: int) -> List[int]:
    """Fix run X, newest first: the history lines after the change "event" that still stand (not reverted, not
    themselves reverts) and change the investigator's hit points (any kind of line on HP: a resource line, a hit at 0,
    Pulp healing) or set or remove a wound mark (a condition line whose condition has a state_key), newest first. A mark
    line tied to a hit-point change does not count on its own: the marks a change set (state_source) and the removals
    that name it (removed_by, its revert's included) go and come back with that change. So the change's own lines never
    count, a later standing hit-point line is listed in place of its marks, and a later one already reverted took its
    marks with it."""
    rows = conn.execute(
        "SELECT e.event_id, e.field, e.kind, c.state_source, e.new_value, e.reverted_by_event_id FROM campaign_events e "
        "LEFT JOIN campaign_conditions c ON c.condition_id = e.ref_id AND e.kind IN ('condition_add', 'condition_remove') "
        "WHERE e.campaign_id=? AND e.investigator_id=? AND e.event_id > ? AND e.kind != 'revert' "
        "AND (e.field = 'hp' OR c.state_key IS NOT NULL) ORDER BY e.event_id DESC",
        (int(campaign_id), int(investigator_id), int(event))).fetchall()
    tied = {str(int(event))} | {str(int(r[0])) for r in rows if r[1] == "hp"}
    out: List[int] = []
    for ev_id, field, kind, source, named, reverted in rows:
        if reverted is not None:
            continue
        if field != "hp":
            tie = source if kind == "condition_add" else named
            if tie is not None and str(tie) in tied:
                continue
        out.append(int(ev_id))
    return out


def _hp(svc, campaign_id: int, investigator_id: int) -> Optional[int]:
    p = svc._participant(campaign_id, investigator_id)
    return None if p is None or p.hp is None else int(p.hp)


def fits(svc, campaign_id: int, investigator_id: int, key: str, hp: Optional[int], h, pulp: bool) -> bool:
    """Fix run X: whether the wound mark "key" fits an investigator with "hp" hit points holding the marks "h" now.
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
        from cocbot.campaigns.service import resource_max
        from cocbot.pulp.states_std import half_of
        p = svc._participant(campaign_id, investigator_id)
        top = None if p is None else resource_max(svc._view(p), "hp")
        return top is None or top < 1 or hp < half_of(top)
    return True


def mark_back_refusal(svc, campaign_id: int, investigator_id: int, key: Optional[str]):
    """Fix run X: why reverting the removal of the wound mark "key" by hand is refused (a Msg; None: it is not): the
    mark would not fit now (fits): a mark of standard 7e only in a Pulp campaign, or Dying (or the Unconscious from 0)
    on an investigator above 0 hit points."""
    from cocbot.i18n import Msg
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


def unfit(svc, campaign_id: int, investigator_id: int) -> Tuple[Tuple[str, ...], Optional[int]]:
    """Fix run X, never judged stale: the wound marks held now that do not fit the sheet now (fits), and the hit points
    now. Stabilised is judged first, so an Unconscious that only fitted beside it goes with it."""
    hp = _hp(svc, campaign_id, investigator_id)
    if hp is None:
        return (), None
    pulp = _pulp(svc, campaign_id)
    h = dict(held(svc.conn, campaign_id, investigator_id))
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
    if not keys:
        return (), hp, who[0]
    h = held(svc.conn, campaign_id, investigator_id)
    for k in keys:
        _remove(svc, campaign_id, investigator_id, h[k], actor_id, who)
    return keys, hp, who[0]


def unfit_line(name: str, hp: Optional[int], keys: Sequence[str], lang: str) -> str:
    """The one public line for marks removed because they no longer fit (nothing rolled, spent or killed for them)."""
    if lang == "both":
        return render("fx_x_unfit", "en", name=name, hp=hp, states=names_text(keys, "en")) + "\n" + \
            render("fx_x_unfit", "zh", name=name, hp=hp, states=names_text(keys, "zh"))
    return render("fx_x_unfit", lang, name=name, hp=hp, states=names_text(keys, lang))


def con_failed(svc, campaign_id: int, investigator_id: int, actor_id: object,
               source: Optional[int]) -> Tuple[StateChange, ...]:
    """The wound's "Roll CON" failed above 0 hit points: Unconscious (the Keeper's to remove)."""
    if not _pulp(svc, campaign_id):                     # lane S3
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
                     (ruling, events["condition_add"], events["condition_remove"], events.get("resource")))
    return changes


def dying_failed(svc, campaign_id: int, investigator_id: int, actor_id: object) -> Tuple[StateChange, ...]:
    """A dying hero's CON roll failed: Dead in place of Dying (keyed to the hit that caused Dying)."""
    if not _pulp(svc, campaign_id):                     # lane S3
        from cocbot.pulp import states_std
        return states_std.dying_failed(svc, campaign_id, investigator_id, actor_id)
    h = held(svc.conn, campaign_id, investigator_id)
    if DYING not in h:
        return ()
    who = _who(svc.conn, campaign_id, investigator_id)
    out = [] if DEAD in h else [_add(svc, campaign_id, investigator_id, DEAD, actor_id, h[DYING].source, who)]
    # fix run X: the removal names that hit too, so the death goes with the hit's revert and counts as its own line
    out.append(_remove(svc, campaign_id, investigator_id, h[DYING], actor_id, who, by=h[DYING].source))
    return tuple(out)


DYING_ROLL = "dying_roll"       # a dying hero's CON check, read (ref_id: the roll; new_value: held / died / stale)
STALE = "stale"                 # fix run X: the Dying mark no longer fitted (old_value: the hit points then); removed


def dying_roll_outcome(conn, roll_id: int) -> Optional[str]:
    r = conn.execute("SELECT new_value FROM campaign_events WHERE kind=? AND ref_id=?",
                     (DYING_ROLL, int(roll_id))).fetchone()
    return None if r is None else r[0]


def judge_dying_roll(conn, roll, force: bool = False) -> Optional[str]:
    """An ordinary CON check made by a hero marked Dying in that campaign (Pulp) is the dying roll, read once when it
    is made: a failure marks Dead in place of Dying ("died"), a success holds on ("held"). A hero above 0 hit points
    loses the Dying mark that no longer fits instead, and nothing is judged (STALE; fix run X). None: not a dying
    roll. force (sweep W, W4): the Keeper's open roll for the hero (the dying button pressed for them) is read too."""
    from cocbot.campaigns.service import CampaignService
    if (getattr(roll, "subject_kind", None) != "characteristic" or getattr(roll, "subject_key", None) != "CON"
            or (getattr(roll, "luck_scope", None) != "campaign" and not force) or roll.campaign_id is None
            or roll.investigator_id is None or getattr(roll, "combined", None) is not None):   # fix FX16C, FC-1
        return None
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        svc = CampaignService(conn)
        p = svc._participant(roll.campaign_id, roll.investigator_id)
        done = dying_roll_outcome(conn, roll.id)
        if (done is not None or p is None or p.status != "active" or not _pulp(svc, roll.campaign_id)
                or DYING not in held(conn, roll.campaign_id, roll.investigator_id)):
            conn.rollback()
            return done
        keys, hp, _name = drop_unfit(svc, roll.campaign_id, roll.investigator_id, roll.user_id)
        if DYING in keys:               # fix run X: Dying above 0 hit points no longer fits; nothing is judged
            svc._log(roll.campaign_id, roll.user_id, DYING_ROLL, roll.investigator_id, "con", hp, STALE,
                     ref_id=int(roll.id))
            conn.commit()
            return STALE
        from cocbot.pulp import judged
        status = "held" if outcome(roll).regular_passed else "died"
        svc._log(roll.campaign_id, roll.user_id, DYING_ROLL, roll.investigator_id, "con", None, status,
                 ref_id=int(roll.id))
        judged.judge(svc, roll, judged.DYING, roll.campaign_id, roll.investigator_id,
                     lambda: dying_failed(svc, roll.campaign_id, roll.investigator_id, roll.user_id))
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return status


def con_owed(conn, campaign_id: int, investigator_id: int) -> Optional[int]:
    """Batch 16 S-2 (Pulp Cthulhu p. 66): the hit (its campaign event) whose CON roll to stay conscious is still owed:
    a hit point loss in the campaign, not reverted, of at least half the maximum that left the hero above 0, with no
    such CON roll judged for the hero since. Fix FX16C, FC-2 (ours: the book says nothing of later checks): that hit is
    in the hero's newest adjustment (a linked MP shortfall is part of it), it is a hit (not a
    table result's line, TABLE_REF: the Battered halving among them), and it was written on the campaign's current game
    day. None: none owed (whether the hero can make it now, the caller reads: above 0, and not marked Unconscious,
    Dying or Dead)."""
    from cocbot.campaigns.service import CampaignService, resource_max
    from cocbot.pulp import judged as J
    from cocbot.pulp import rules as R
    svc = CampaignService(conn)
    p = svc._participant(campaign_id, investigator_id)
    if p is None:
        return None
    top = resource_max(svc._view(p), "hp")
    if top is None or int(top) < 1:
        return None
    last = conn.execute("SELECT COALESCE(MAX(event_id), 0) FROM campaign_events WHERE kind=? AND field=? AND "
                        "campaign_id=? AND investigator_id=?",
                        (J.JUDGED, J.CON, int(campaign_id), int(investigator_id))).fetchone()[0]
    from cocbot.campaigns.sanity_day import current_day
    rows = conn.execute("SELECT event_id, kind, old_value, new_value, reverted_by_event_id, ref_id, magic_after "
                        "FROM campaign_events WHERE field='hp' AND campaign_id=? AND investigator_id=? "
                        "ORDER BY event_id DESC LIMIT 2", (campaign_id, investigator_id)).fetchall()
    for ev, kind, old, new, reverted, ref, prior in rows:
        if (kind != "resource" or reverted is not None or ref == TABLE_REF or ev <= last
                or ev <= current_day(conn, campaign_id)[0]):
            return None
        try:
            old, new = int(old), int(new)
        except (TypeError, ValueError):
            return None
        if 1 <= new < old and R.wound_outcome(int(top), old, old - new).outcome == "con_roll":
            return int(ev)
        if not prior or new <= 0 or prior != rows[-1][0]:
            break
    return None


def con_roll_due(conn, campaign_id: int, investigator_id: int) -> Optional[int]:
    """Batch 16 S-2: con_owed, while the hero can still make the roll now: an active participant of a Pulp campaign,
    above 0 hit points, not marked Unconscious, Dying or Dead. None otherwise."""
    from cocbot.campaigns.service import CampaignService
    svc = CampaignService(conn)
    p = svc._participant(campaign_id, investigator_id)
    if p is None or p.status != "active" or not _pulp(svc, campaign_id) or p.hp is None or int(p.hp) <= 0:
        return None
    if {DYING, DEAD, UNCONSCIOUS_CON, UNCONSCIOUS_ZERO} & set(held(conn, campaign_id, investigator_id)):
        return None
    return con_owed(conn, campaign_id, investigator_id)


def judge_con_roll(conn, roll) -> Optional[str]:
    """Batch 16 S-2 (Pulp Cthulhu p. 66): an ordinary CON check made by a Pulp hero whose CON roll to stay conscious is
    due (con_roll_due) is that roll, read once when it is made, as the wound's Roll CON button reads it (cocbot.pulp.
    judged, kind CON): a failure marks Unconscious ("failed"), a success "held". None: not such a roll."""
    from cocbot.campaigns.service import CampaignService
    from cocbot.pulp import judged as J
    if (getattr(roll, "subject_kind", None) != "characteristic" or getattr(roll, "subject_key", None) != "CON"
            or getattr(roll, "luck_scope", None) != "campaign" or roll.campaign_id is None
            or roll.investigator_id is None or roll.replaced_by is not None
            or getattr(roll, "combined", None) is not None):     # fix FX16C, FC-1: never a combined roll
        return None
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        svc = CampaignService(conn)
        cid, iid = int(roll.campaign_id), int(roll.investigator_id)
        hit = None if J.judged(conn, roll.id) is not None else con_roll_due(conn, cid, iid)
        if hit is None:
            conn.rollback()
            return None
        J.judge(svc, roll, J.CON, cid, iid, lambda: con_failed(svc, cid, iid, roll.user_id, hit))
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return "held" if outcome(roll).regular_passed else "failed"


def condition_name(state_key: Optional[str], bot_key: Optional[str], label: str, lang: str) -> object:
    """A condition the bot set, named by its key in the reader's language (a dict of both languages for "both", so
    each language's line uses its own name). A recognized phobia or mania also shows its meaning."""
    if state_key in KEYS:
        return {c: state_name(state_key, c) for c in ("en", "zh")} if lang == "both" else state_name(state_key, lang)
    if bot_key in ("indefinite", "permanent", "temporary"):
        import re
        m = re.search(r"\d+", label or "")
        # A PDF status box gives no hours.
        code = "fx18k_temporary" if bot_key == "temporary" and not m else f"s2_cond_{bot_key}"
        params = {"hours": m.group(0)} if m else {}
        if lang == "both":
            return {c: render(code, c, **params) for c in ("en", "zh")}
        return render(code, lang, **params)
    if bot_key == "mythos_hardened":            # batch 16 N-4 (cocbot.campaigns.hardened)
        return {c: render("b16n_cond_hardened", c) for c in ("en", "zh")} if lang == "both" else \
            render("b16n_cond_hardened", lang)
    from cocbot.pulp import amnesia             # lane Am: talents suspended by Amnesia
    if bot_key == amnesia.KEY:
        rounds = amnesia.rounds_of(label)
        code, params = ("am_cond_crisis", {}) if rounds is None else ("am_cond_rounds", {"rounds": rounds})
        if lang == "both":
            return {c: render(code, c, **params) for c in ("en", "zh")}
        return render(code, lang, **params)
    from cocbot.campaigns.sanity_bouts import explained_condition
    return explained_condition(label, lang)


def condition_text(state_key: Optional[str], bot_key: Optional[str], label: str, lang: str) -> str:
    """condition_name as one string ("both": "Dying / 濒死")."""
    n = condition_name(state_key, bot_key, label, lang)
    if isinstance(n, dict):
        return n["en"] if n["en"] == n["zh"] else f"{n['en']} / {n['zh']}"
    return n


# --- words -----------------------------------------------------------------------------------------------------------

def change_lines(changes: Sequence[StateChange], lang: str) -> List[str]:
    """What a post says about the states its change set or removed, one participant at a time (both languages: the
    English lines, then the Chinese)."""
    if lang == "both":
        return change_lines(changes, "en") + change_lines(changes, "zh")
    if any(getattr(c, "std", False) for c in changes):          # lane S3
        from cocbot.pulp import states_std
        return states_std.change_lines(changes, lang)
    lines: List[str] = []
    by_inv: Dict[int, List[StateChange]] = {}
    for c in changes:
        by_inv.setdefault(c.investigator_id, []).append(c)
    for group in by_inv.values():
        name = group[0].name
        added = [c.key for c in group if c.added and not c.restored]
        restored = [c.key for c in group if c.restored]
        removed = [c.key for c in group if not c.added and not c.kept and not c.reverted and not c.avoided
                   and not c.lifted]
        undone = [c.key for c in group if c.reverted]
        avoided = [c.key for c in group if c.avoided]
        if added:
            lines.append(render("s1_marked", lang, name=name, states=names_text(added, lang)))
            if DYING in added:
                lines.append(render("s1_dying_hint", lang, name=name))
            if DEAD in added:
                lines.append(render("s1_dead_hint", lang))
                lines.append(render("sw_w_blaze", lang))        # sweep W, W8: the free final action (p. 69)
            if UNCONSCIOUS_CON in added:
                lines.append(render("s1_con_keeper", lang))
        if removed and not (DEAD in added and removed == [DYING]):
            lines.append(render("s1_cleared", lang, name=name, states=names_text(removed, lang)))
        if undone:
            lines.append(render("s1_cleared_revert", lang, name=name, states=names_text(undone, lang)))
        if avoided:
            lines.append(render("s1_cleared_avoid", lang, name=name, states=names_text(avoided, lang)))
        if restored:
            lines.append(render("s3_restored", lang, name=name, states=names_text(restored, lang)))
            if DYING in restored:
                lines.append(render("s1_dying_hint", lang, name=name))
        if any(c.kept for c in group):
            lines.append(render("s1_dead_stays", lang, name=name))
    return lines


def dying_added(changes: Sequence[StateChange]) -> Optional[StateChange]:
    return next((c for c in changes if c.added and c.key == DYING), None)


def dead_added(changes: Sequence[StateChange]) -> Optional[StateChange]:
    return next((c for c in changes if c.added and c.key == DEAD), None)


def dying_removed(changes: Sequence[StateChange]) -> List[StateChange]:
    return [c for c in changes if not c.added and not c.kept and c.key == DYING]


__all__ = ["CLEARED_BY_GAIN", "DEAD", "DYING", "Held", "KEYS", "LABELS", "StateChange", "UNCONSCIOUS_CON",
           "UNCONSCIOUS_ZERO", "after_hp", "after_revert", "change_lines", "con_failed", "dying_added",
           "con_zero_dead", "con_zero_refusal",
           "DYING_ROLL", "HIT_AT_ZERO", "after_avoid_death", "condition_name", "condition_text", "dying_roll_outcome",
           "hit_at_zero", "judge_dying_roll", "con_owed", "con_roll_due", "judge_con_roll", "reconcile", "ruleset_changed", "dead_added", "STALE", "drop_unfit",
           "later_lines", "mark_back_refusal", "removed_by", "unfit", "unfit_line",
           "dying_failed", "dying_removed", "held", "held_keys", "hp_tag", "keys_of", "mark_sheet", "names_text",
           "state_name"]
