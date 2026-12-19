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

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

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
    restored: bool = False      # Dying put back: the hit at 0 that put Dead in its place was reverted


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
    no hit points: hit_at_zero judges it."""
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


def hit_at_zero(svc, campaign_id: int, investigator_id: int, maximum: Optional[int], loss: int, actor_id: object,
                reason: Optional[str] = None, ref_id: Optional[int] = None
                ) -> Tuple[Tuple[StateChange, ...], Optional[int]]:
    """A hit of "loss" on a hero already at 0 hit points (nothing to write on hit points), in a Pulp campaign: one of
    at least the maximum marks Dead in place of Dying; one of at least half the maximum marks Dying (with the
    Unconscious from 0); a smaller one changes nothing. A change is logged first as a history line of its own
    (HIT_AT_ZERO), which the states are keyed to, so reverting it takes them away. Returns (the changes, that line's
    event; None when nothing changed)."""
    if not _pulp(svc, campaign_id) or maximum is None or maximum < 1 or loss < 1:
        return (), None
    h = held(svc.conn, campaign_id, investigator_id)
    plan = _hit_plan(h, R.wound_outcome(maximum, 0, int(loss)).outcome)
    if not plan[0] and not plan[1]:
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
    return tuple(_remove(svc, campaign_id, investigator_id, h[k], actor_id, who, avoided=True)
                 for k in (DEAD, DYING, UNCONSCIOUS_ZERO) if k in h)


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
    Dead, Dying and Unconscious carry over either way. Returns the names of those who lost one."""
    if ruleset != PULP:
        return ()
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


def after_revert(svc, campaign_id: int, investigator_id: int, reverted_event: int, old: Optional[int],
                 new: Optional[int], actor_id: object) -> Tuple[StateChange, ...]:
    """Reverting an HP change: every state that change set goes (Dead included), then the gain rule applies to the
    value set back. A revert that lowers hit points sets nothing (it undoes a gain; the Keeper reverts the removed
    conditions' own lines if they should come back). Reverting a hit at 0 that put Dead in place of Dying puts that
    Dying back (the hero is at 0 as they were)."""
    if not _pulp(svc, campaign_id):                     # lane S3
        from cocbot.pulp import states_std
        return states_std.after_revert(svc, campaign_id, investigator_id, reverted_event, old, new, actor_id)
    who = _who(svc.conn, campaign_id, investigator_id)
    out = [_remove(svc, campaign_id, investigator_id, h, actor_id, who, reverted=True)
           for h in held(svc.conn, campaign_id, investigator_id).values() if h.source == int(reverted_event)]
    if old is not None and new is not None and new > old:
        out += after_hp(svc, campaign_id, investigator_id, old, new, None, actor_id)
    if any(c.key == DEAD for c in out):
        out += _dying_back(svc, campaign_id, investigator_id, int(reverted_event), actor_id, who)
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


def _dying_back(svc, campaign_id: int, investigator_id: int, hit: int, actor_id: object,
                who: Tuple[str, str]) -> List[StateChange]:
    """The Dying a hit at 0 removed when it marked Dead, restored (its removal line marked reverted), while the hero is
    at 0 hit points and holds neither Dying nor Dead now."""
    conn = svc.conn
    r = conn.execute("SELECT kind FROM campaign_events WHERE event_id=?", (int(hit),)).fetchone()
    if r is None or r[0] != HIT_AT_ZERO:
        return []
    p = svc._participant(campaign_id, investigator_id)
    h = held(conn, campaign_id, investigator_id)
    if p is None or p.hp is None or int(p.hp) != 0 or DYING in h or DEAD in h:
        return []
    rm = next((x for x in removed_by(conn, campaign_id, investigator_id, hit)
               if conn.execute("SELECT state_key FROM campaign_conditions WHERE condition_id=?",
                               (x[1],)).fetchone()[0] == DYING), None)
    if rm is None:
        return []
    conn.execute("UPDATE campaign_conditions SET removed_by=NULL, removed_at=NULL WHERE condition_id=?", (int(rm[1]),))
    back = svc._log(campaign_id, actor_id, "revert", investigator_id, "condition", None, LABELS[DYING], None,
                    ref_id=int(rm[1]), reverts=int(rm[0]))
    conn.execute("UPDATE campaign_events SET reverted_by_event_id=? WHERE event_id=?", (back, int(rm[0])))
    return [StateChange(DYING, True, int(campaign_id), int(investigator_id), *who, restored=True)]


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
    out.append(_remove(svc, campaign_id, investigator_id, h[DYING], actor_id, who))
    return tuple(out)


DYING_ROLL = "dying_roll"       # a dying hero's CON check, read (ref_id: the roll; new_value: held / died)


def dying_roll_outcome(conn, roll_id: int) -> Optional[str]:
    r = conn.execute("SELECT new_value FROM campaign_events WHERE kind=? AND ref_id=?",
                     (DYING_ROLL, int(roll_id))).fetchone()
    return None if r is None else r[0]


def judge_dying_roll(conn, roll) -> Optional[str]:
    """An ordinary CON check made by a hero marked Dying in that campaign (Pulp) is the dying roll, read once when it
    is made: a failure marks Dead in place of Dying ("died"), a success holds on ("held"). None: not a dying roll."""
    from cocbot.campaigns.service import CampaignService
    if (getattr(roll, "subject_kind", None) != "characteristic" or getattr(roll, "subject_key", None) != "CON"
            or getattr(roll, "luck_scope", None) != "campaign" or roll.campaign_id is None
            or roll.investigator_id is None):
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
        outcome = "held" if roll.met else "died"
        svc._log(roll.campaign_id, roll.user_id, DYING_ROLL, roll.investigator_id, "con", None, outcome,
                 ref_id=int(roll.id))
        if outcome == "died":
            dying_failed(svc, roll.campaign_id, roll.investigator_id, roll.user_id)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return outcome


def condition_name(state_key: Optional[str], bot_key: Optional[str], label: str, lang: str) -> object:
    """A condition the bot set, named by its key in the reader's language (a dict of both languages for "both", so
    each language's line uses its own name); a Keeper's own condition as it was typed."""
    if state_key in KEYS:
        return {c: state_name(state_key, c) for c in ("en", "zh")} if lang == "both" else state_name(state_key, lang)
    if bot_key in ("indefinite", "permanent", "temporary"):
        import re
        m = re.search(r"\d+", label or "")
        params = {"hours": m.group(0) if m else "?"}
        if lang == "both":
            return {c: render(f"s2_cond_{bot_key}", c, **params) for c in ("en", "zh")}
        return render(f"s2_cond_{bot_key}", lang, **params)
    from cocbot.pulp import amnesia             # lane Am: talents suspended by Amnesia
    if bot_key == amnesia.KEY:
        rounds = amnesia.rounds_of(label)
        code, params = ("am_cond_crisis", {}) if rounds is None else ("am_cond_rounds", {"rounds": rounds})
        if lang == "both":
            return {c: render(code, c, **params) for c in ("en", "zh")}
        return render(code, lang, **params)
    return label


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
        removed = [c.key for c in group if not c.added and not c.kept and not c.reverted and not c.avoided]
        undone = [c.key for c in group if c.reverted]
        avoided = [c.key for c in group if c.avoided]
        if added:
            lines.append(render("s1_marked", lang, name=name, states=names_text(added, lang)))
            if DYING in added:
                lines.append(render("s1_dying_hint", lang, name=name))
            if DEAD in added:
                lines.append(render("s1_dead_hint", lang))
            if UNCONSCIOUS_CON in added:
                lines.append(render("s1_con_keeper", lang))
        if removed and not (DEAD in added and removed == [DYING]):
            lines.append(render("s1_cleared", lang, name=name, states=names_text(removed, lang)))
        if undone:
            lines.append(render("s1_cleared_revert", lang, name=name, states=names_text(undone, lang)))
        if avoided:
            lines.append(render("s1_cleared_avoid", lang, name=name, states=names_text(avoided, lang)))
        if restored:
            lines.append(render("s1_restored", lang, name=name, states=names_text(restored, lang)))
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
           "DYING_ROLL", "HIT_AT_ZERO", "after_avoid_death", "condition_name", "condition_text", "dying_roll_outcome",
           "hit_at_zero", "judge_dying_roll", "reconcile", "ruleset_changed", "dead_added",
           "dying_failed", "dying_removed", "held", "held_keys", "hp_tag", "keys_of", "mark_sheet", "names_text",
           "state_name"]