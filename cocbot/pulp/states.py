"""Lane S1: the states a wound leaves on a Pulp hero in a campaign, held as campaign conditions the bot set.

Rules (docs/PULP.md 2.16, "States the bot holds"; Pulp Cthulhu pp. 66-67): a hit's outcome of dead, dying or
unconscious (cocbot.pulp.rules.wound_outcome) is stored on the participant as a condition with a state_key
(migration 117), so it is never confused with a Keeper's free-text condition:

* dead: one hit of at least the maximum; removed only by the Keeper or by reverting the hit;
* dying (with unconscious_zero): one hit of at least half the maximum that reaches 0;
* unconscious_zero: 0 hit points from a smaller hit;
* unconscious_con: a failed CON roll to stay conscious above 0 (the wound's "Roll CON"); the Keeper removes it.

Any gain that takes hit points above 0 removes Dying and the Unconscious that came from reaching 0. Each state set or
removed is a condition_add / condition_remove line in the campaign history (the Keeper can revert it). Standard 7e
investigators and personal heroes outside a campaign hold no states (docs/PULP.md section 7).

Every writer here runs inside its caller's transaction.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from cocbot.i18n import render
from cocbot.pulp import rules as R
from cocbot.rulesets import PULP

DYING, DEAD, UNCONSCIOUS_ZERO, UNCONSCIOUS_CON = "dying", "dead", "unconscious_zero", "unconscious_con"
KEYS = (DEAD, DYING, UNCONSCIOUS_ZERO, UNCONSCIOUS_CON)
# the label stored in campaign_conditions.label (shown as stored where a reader does not know the key)
LABELS = {DEAD: "Dead", DYING: "Dying", UNCONSCIOUS_ZERO: "Unconscious", UNCONSCIOUS_CON: "Unconscious"}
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


@dataclass(frozen=True)
class Held:
    key: str
    condition_id: int
    source: Optional[int]


def state_name(key: str, lang: str) -> str:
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
            who: Tuple[str, str], reverted: bool = False) -> StateChange:
    svc.conn.execute("UPDATE campaign_conditions SET removed_by=?, removed_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                     "WHERE condition_id=? AND removed_at IS NULL", (str(actor_id), h.condition_id))
    svc._log(campaign_id, actor_id, "condition_remove", investigator_id, "condition", LABELS[h.key], None, None,
             ref_id=h.condition_id)
    return StateChange(h.key, False, int(campaign_id), int(investigator_id), *who, reverted=reverted)


def after_hp(svc, campaign_id: int, investigator_id: int, old: Optional[int], new: Optional[int],
             maximum: Optional[int], actor_id: object, source: Optional[int] = None,
             loss: Optional[int] = None) -> Tuple[StateChange, ...]:
    """The states one written HP change sets or removes (in a Pulp campaign only). A loss is one hit of "loss"
    (default old - new, as /pulp wound reads it); a gain that leaves hit points above 0 removes Dying and the
    Unconscious from reaching 0. "source": the campaign event of the change."""
    if old is None or new is None or new == old or not _pulp(svc, campaign_id):
        return ()
    h = held(svc.conn, campaign_id, investigator_id)
    who = _who(svc.conn, campaign_id, investigator_id)
    out: List[StateChange] = []
    if new < old:
        if maximum is None or maximum < 1:
            return ()
        w = R.wound_outcome(maximum, old, max(0, loss if loss is not None else old - new))
        if w.outcome == "dead":
            if DEAD not in h:
                out.append(_add(svc, campaign_id, investigator_id, DEAD, actor_id, source, who))
            if DYING in h:                      # dead in place of dying
                out.append(_remove(svc, campaign_id, investigator_id, h[DYING], actor_id, who))
        elif w.outcome in ("dying", "unconscious"):
            wanted = (DYING, UNCONSCIOUS_ZERO) if w.outcome == "dying" and DEAD not in h else (UNCONSCIOUS_ZERO,)
            for key in wanted:
                if key not in h:
                    out.append(_add(svc, campaign_id, investigator_id, key, actor_id, source, who))
    elif new > 0:
        for key in CLEARED_BY_GAIN:
            if key in h:
                out.append(_remove(svc, campaign_id, investigator_id, h[key], actor_id, who))
        if DEAD in h:
            out.append(StateChange(DEAD, False, int(campaign_id), int(investigator_id), *who, kept=True))
    return tuple(out)


def after_revert(svc, campaign_id: int, investigator_id: int, reverted_event: int, old: Optional[int],
                 new: Optional[int], actor_id: object) -> Tuple[StateChange, ...]:
    """Reverting an HP change: every state that change set goes (Dead included), then the gain rule applies to the
    value set back. A revert that lowers hit points sets nothing (it undoes a gain; the Keeper reverts the removed
    conditions' own lines if they should come back)."""
    if not _pulp(svc, campaign_id):
        return ()
    who = _who(svc.conn, campaign_id, investigator_id)
    out = [_remove(svc, campaign_id, investigator_id, h, actor_id, who, reverted=True)
           for h in held(svc.conn, campaign_id, investigator_id).values() if h.source == int(reverted_event)]
    if old is not None and new is not None and new > old:
        out += after_hp(svc, campaign_id, investigator_id, old, new, None, actor_id)
    return tuple(out)


def con_failed(svc, campaign_id: int, investigator_id: int, actor_id: object,
               source: Optional[int]) -> Tuple[StateChange, ...]:
    """The wound's "Roll CON" failed above 0 hit points: Unconscious (the Keeper's to remove)."""
    h = held(svc.conn, campaign_id, investigator_id)
    if UNCONSCIOUS_CON in h or UNCONSCIOUS_ZERO in h or not _pulp(svc, campaign_id):
        return ()
    return (_add(svc, campaign_id, investigator_id, UNCONSCIOUS_CON, actor_id, source,
                 _who(svc.conn, campaign_id, investigator_id)),)


def dying_failed(svc, campaign_id: int, investigator_id: int, actor_id: object) -> Tuple[StateChange, ...]:
    """A dying hero's CON roll failed: Dead in place of Dying (keyed to the hit that caused Dying)."""
    h = held(svc.conn, campaign_id, investigator_id)
    if DYING not in h:
        return ()
    who = _who(svc.conn, campaign_id, investigator_id)
    out = [] if DEAD in h else [_add(svc, campaign_id, investigator_id, DEAD, actor_id, h[DYING].source, who)]
    out.append(_remove(svc, campaign_id, investigator_id, h[DYING], actor_id, who))
    return tuple(out)


# --- words -----------------------------------------------------------------------------------------------------------

def change_lines(changes: Sequence[StateChange], lang: str) -> List[str]:
    """What a post says about the states its change set or removed, one participant at a time (both languages: the
    English lines, then the Chinese)."""
    if lang == "both":
        return change_lines(changes, "en") + change_lines(changes, "zh")
    lines: List[str] = []
    by_inv: Dict[int, List[StateChange]] = {}
    for c in changes:
        by_inv.setdefault(c.investigator_id, []).append(c)
    for group in by_inv.values():
        name = group[0].name
        added = [c.key for c in group if c.added]
        removed = [c.key for c in group if not c.added and not c.kept and not c.reverted]
        undone = [c.key for c in group if c.reverted]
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
        if any(c.kept for c in group):
            lines.append(render("s1_dead_stays", lang, name=name))
    return lines


def dying_added(changes: Sequence[StateChange]) -> Optional[StateChange]:
    return next((c for c in changes if c.added and c.key == DYING), None)


def dying_removed(changes: Sequence[StateChange]) -> List[StateChange]:
    return [c for c in changes if not c.added and not c.kept and c.key == DYING]


__all__ = ["CLEARED_BY_GAIN", "DEAD", "DYING", "Held", "KEYS", "LABELS", "StateChange", "UNCONSCIOUS_CON",
           "UNCONSCIOUS_ZERO", "after_hp", "after_revert", "change_lines", "con_failed", "dying_added",
           "dying_failed", "dying_removed", "held", "held_keys", "hp_tag", "keys_of", "mark_sheet", "names_text",
           "state_name"]
