"""Sweep W, W1: a roll the bot judges follows its final result (docs/PULP.md "Rolls the bot judges").

The bot judges these CON rolls the moment they are made, and writes what a failure sets: the dying roll (both rulesets:
Dead in place of Dying), the Pulp wound's CON roll to stay conscious and the 7e Major Wound's CON roll (Unconscious),
and the 7e stabilised investigator's hourly roll (the hit point lost, Dying in place of Stabilised). Each judgement is
recorded as one history line (JUDGED) naming the history lines it wrote. When Luck, a successful push or an after-roll
talent later turns a failed judged roll into a success, undo() takes those lines back (each with a revert line of its
own, as the Keeper's Revert would) and records UNDONE; the roll's own text and a public line say so. A line that
cannot be taken back because the sheet changed since (a mark held again, a mark that no longer fits, hit points
changed) is left, and the post asks the Keeper to look.

B14 L-3: the psychic cost's CON roll (cocbot.pulp.psychic.settle) is judged too (kind PSYCHIC, in a campaign): Luck
that makes its failure a success takes back the Unconscious it set, as above, and cocbot.pulp.psychic.luck_resettle
then takes the rest of the cost from hit points, as a success would have.

Batch 15 J-1: each of these rolls may be pushed (push_refusal says when not, under the conditions Luck is): a
successful push takes back what the failure set and applies the success, as Luck does, in the push's one transaction
(apps/discord_bot/roll_views.PushModal); a failed push stands. Push or Luck, never both on one roll.

Every writer here runs inside its caller's transaction, except undo_now.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Callable, Optional, Tuple

JUDGED = "judged_roll"      # ref_id: the roll; field: the kind; old_value: JSON list of the lines written; new_value: failed | held
UNDONE = "judged_undone"    # ref_id: the judged roll; field: the kind; old_value: how; new_value: the roll that succeeded
DYING, CON, MAJOR_CON, HOURLY = "dying", "con", "major_con", "hourly"
PSYCHIC = "psychic"         # B14 L-3: the psychic cost's CON roll (cocbot.pulp.psychic.settle; not in KINDS: no state of its own)
KINDS = (DYING, CON, MAJOR_CON, HOURLY)
LUCK, PUSH, TALENT = "luck", "push", "talent"
FAILED, HELD = "failed", "held"


@dataclass(frozen=True)
class Judged:
    roll_id: int
    kind: str
    failed: bool
    lines: Tuple[int, ...]
    undone_how: Optional[str] = None        # set once undone
    undone_by: Optional[int] = None         # the roll that made it a success
    partial: bool = False


@dataclass(frozen=True)
class Undone:
    kind: str
    roll_id: int                # the judged roll
    by_roll: int                # the roll whose success undid it
    how: str
    campaign_id: int
    investigator_id: int
    name: str
    user_id: str
    partial: bool


def _top(conn) -> int:
    r = conn.execute("SELECT COALESCE(MAX(event_id), 0) FROM campaign_events").fetchone()
    return int(r[0])


def waiting(conn, plan, typed, prompted=False) -> bool:
    """Decide before drawing dice, under the same lock as the CON or INT judgement."""
    from cocbot.campaigns.service import CampaignService
    from cocbot.pulp import states as S
    if not plan.context or plan.private or plan.target.kind != "characteristic":
        return False
    cid, iid = plan.context.campaign.id, plan.context.investigator.id
    if plan.target.key == "INT" and not prompted:
        from cocbot.campaigns.sanity_day import int_due, typed_as_int
        return typed_as_int(typed) and int_due(conn, cid, iid) is not None
    if plan.target.key != "CON":
        return False
    h = S.held(conn, cid, iid)
    if S.DYING in h or (S.STABILISED in h and plan.rules.ruleset != "pulp"):
        return not S.unfit(CampaignService(conn), cid, iid)[0]
    return S.con_roll_due(conn, cid, iid) is not None


def binary_roll(conn, roll) -> bool:
    """Only passing matters on these rolls. Higher levels buy no further consequence."""
    if roll.campaign_id is None or roll.subject_kind != "characteristic":
        return False
    if roll.subject_key == "CON":
        result = judged(conn, root_of(conn, roll))
        return result is not None and result.kind in KINDS
    if roll.subject_key == "INT":
        from cocbot.campaigns.sanity_day import int_record
        return int_record(conn, roll) is not None
    return False


def regular(roll) -> bool:
    """A waiting roll keeps the chosen percentile dice. Even the fumble boundary uses the full target."""
    from cocbot.rolls.rules import meets, roll_level
    if roll.difficulty == "regular":
        return roll.met
    return meets(roll_level(roll.effective, roll.target, "regular", roll.rules.to_check_rules()), "regular")


def judge(svc, roll, kind: str, campaign_id: int, investigator_id: int, fail: Optional[Callable[[], object]] = None):
    """Record the judgement of the roll: a success "held"; a failure runs fail (the state writer) and records the
    history lines it wrote. Returns what fail returned (None on a success). Inside the caller's transaction."""
    start = _top(svc.conn)
    out = fail() if (fail is not None and not regular(roll)) else None
    record(svc, roll, kind, campaign_id, investigator_id, start)
    return out


def record(svc, roll, kind: str, campaign_id: int, investigator_id: int, start: int) -> None:
    """The JUDGED line for the roll: the investigator's history lines written after event "start" that change a mark
    or hit points (what the failure set). Once per roll."""
    if judged(svc.conn, roll.id) is not None:
        return
    rows = svc.conn.execute(
        "SELECT event_id FROM campaign_events WHERE event_id > ? AND campaign_id=? AND investigator_id=? AND "
        "(kind IN ('condition_add', 'condition_remove') OR (kind='resource' AND field='hp')) ORDER BY event_id",
        (int(start), int(campaign_id), int(investigator_id))).fetchall()
    passed = regular(roll)
    lines = [] if passed else [int(r[0]) for r in rows]
    svc._log(campaign_id, roll.user_id, JUDGED, investigator_id, kind, json.dumps(lines), HELD if passed else FAILED,
             ref_id=int(roll.id))


def judged(conn, roll_id: Optional[int]) -> Optional[Judged]:
    if roll_id is None:
        return None
    r = conn.execute("SELECT field, old_value, new_value FROM campaign_events WHERE kind=? AND ref_id=? "
                     "ORDER BY event_id LIMIT 1", (JUDGED, int(roll_id))).fetchone()
    if r is None:
        return None
    try:
        lines = tuple(int(x) for x in json.loads(r[1] or "[]"))
    except (TypeError, ValueError):
        lines = ()
    u = conn.execute("SELECT old_value, new_value, reason FROM campaign_events WHERE kind=? AND ref_id=? "
                     "ORDER BY event_id LIMIT 1", (UNDONE, int(roll_id))).fetchone()
    return Judged(int(roll_id), str(r[0]), r[2] == FAILED, lines,
                  None if u is None else str(u[0]), None if u is None or u[1] is None else int(u[1]),
                  u is not None and u[2] == "partial")


def root_of(conn, roll) -> Optional[int]:
    """The judged roll this roll stands for: itself, the roll it pushes, or the first roll of its chain of after-roll
    talent replacements (None: no judged roll)."""
    from cocbot.pulp.roll_talents import replaces
    rid, seen = int(roll.id), set()
    while rid not in seen:
        seen.add(rid)
        if judged(conn, rid) is not None:
            return rid
        r = conn.execute("SELECT attempt, parent_roll_id FROM rolls WHERE roll_id=?", (rid,)).fetchone()
        prev = replaces(conn, rid)
        if prev is None and r is not None and r[0] == "pushed" and r[1] is not None:
            prev = int(r[1])
        if prev is None:
            return None
        rid = int(prev)
    return None


def undo(svc, roll, actor_id: object, how: str) -> Optional[Undone]:
    """The roll (the judged roll itself after Luck, its push, or a talent's replacement) is now a success: take back
    what the failure of the judged roll it stands for set. None: nothing to undo (no judged roll, it held, already
    undone, or the roll is not a success). Inside the caller's transaction."""
    from cocbot.pulp import states as S
    conn = svc.conn
    if not regular(roll):
        return None
    rid = root_of(conn, roll)
    j = judged(conn, rid)
    if j is None or not j.failed or j.undone_how is not None:
        return None
    ev = conn.execute("SELECT campaign_id, investigator_id FROM campaign_events WHERE kind=? AND ref_id=?",
                      (JUDGED, int(rid))).fetchone()
    cid, iid = int(ev[0]), int(ev[1])
    partial = False
    pulp = S._pulp(svc, cid)
    rows = {}
    for line in j.lines:
        rows[line] = conn.execute("SELECT kind, field, old_value, new_value, ref_id, reverted_by_event_id FROM "
                                  "campaign_events WHERE event_id=?", (int(line),)).fetchone()
    # the marks it set go first, then the hit points come back, then the marks it removed (so a Dying comes back
    # once the Dead beside it has gone, and a Stabilised once its hit point is back)
    order = {"condition_add": 0, "resource": 1, "condition_remove": 2}
    for line in sorted((x for x in j.lines if rows[x] is not None), key=lambda x: (order.get(rows[x][0], 3), -x)):
        e = rows[line]
        if e[5] is not None:                        # reverted already (the Keeper's Revert): nothing left to take back
            continue
        kind, field, old, new, ref, _ = e
        if kind == "condition_add":
            n = conn.execute("UPDATE campaign_conditions SET removed_by=?, removed_at=strftime('%Y-%m-%dT%H:%M:%fZ',"
                             "'now') WHERE condition_id=? AND removed_at IS NULL", (str(actor_id), int(ref))).rowcount
            if not n:                               # removed since: nothing to take back; a round of staying
                from cocbot.pulp.conscious import FALL  # conscious that lifted it no longer puts it back
                svc._log(cid, actor_id, FALL, iid, None, None, "gone", ref_id=int(ref))
                continue
            back = svc._log(cid, actor_id, "revert", iid, "condition", new, None, None, ref_id=int(ref), reverts=line)
        elif kind == "condition_remove":
            k = conn.execute("SELECT state_key FROM campaign_conditions WHERE condition_id=? AND removed_at IS NOT NULL",
                             (int(ref),)).fetchone()
            h = S.held(conn, cid, iid)
            key = None if k is None else k[0]
            if (key is None or key in h or S.DEAD in h
                    or (key in (S.UNCONSCIOUS_ZERO, S.UNCONSCIOUS_CON) and {S.UNCONSCIOUS_ZERO, S.UNCONSCIOUS_CON} & set(h))
                    or not S.fits(svc, cid, iid, key, S._hp(svc, cid, iid), h, pulp)):
                partial = True
                continue
            conn.execute("UPDATE campaign_conditions SET removed_by=NULL, removed_at=NULL WHERE condition_id=?",
                         (int(ref),))
            back = svc._log(cid, actor_id, "revert", iid, "condition", None, old, None, ref_id=int(ref), reverts=line)
        elif kind == "resource" and field == "hp":
            p = svc._participant(cid, iid)
            if p is None or str(p.hp) != str(new) or old in (None, "None"):
                partial = True
                continue
            svc._set_value(cid, iid, "hp", int(old))
            back = svc._log(cid, actor_id, "revert", iid, "hp", new, old, None, reverts=line)
        else:
            continue
        conn.execute("UPDATE campaign_events SET reverted_by_event_id=? WHERE event_id=?", (back, int(line)))
    svc._log(cid, actor_id, UNDONE, iid, j.kind, how, str(int(roll.id)), "partial" if partial else None,
             ref_id=int(rid))
    name, user = S._who(conn, cid, iid)
    return Undone(j.kind, int(rid), int(roll.id), how, cid, iid, name, user, partial)


def undo_now(conn, roll, actor_id: object, how: str) -> Optional[Undone]:
    """undo() in a transaction of its own (the Luck spend, the push and the talent replacement are written first)."""
    from cocbot.campaigns.service import CampaignService
    if roll is None or not regular(roll):
        return None
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        out = undo(CampaignService(conn), roll, actor_id, how)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return out


def heal_refusal(conn, roll) -> Optional[str]:
    """Sweep W, W7: why Luck cannot change a First Aid or Medicine roll now (a message code; None: nothing here stops
    it): its Heal was already given from this result, as Luck after a roll's damage is refused."""
    if roll is None or roll.subject_kind != "skill" or roll.subject_key not in ("first_aid", "medicine"):
        return None
    done = conn.execute("SELECT 1 FROM campaign_events WHERE kind='pulp_heal' AND ref_id=? LIMIT 1",
                        (int(roll.id),)).fetchone() or conn.execute(
        "SELECT 1 FROM pulp_events WHERE request_id=? LIMIT 1", (f"nb_heal:{int(roll.id)}",)).fetchone()
    return "sw_w_luck_after_heal" if done else None


def first_aid_before(conn, campaign_id: int, investigator_id: int, skill: str = "first_aid") -> Optional[Tuple[int, str]]:
    """Sweep W, W7 (Keeper Rulebook p. 120): (roll, healer) of the First Aid heal the investigator was given since the
    last hit that still stands, or None: a second First Aid on the same injuries is warned before it is given.
    Closing sweep S, S-2: skill "medicine" finds the Medicine heal the same way (Keeper Rulebook p. 65). Fix run FXCLS,
    S-2: a heal whose hit points the Keeper reverted is not counted."""
    from cocbot.campaigns.wounds import last_injury
    from cocbot.pulp.states import DYING, held
    if skill == "first_aid" and DYING in held(conn, campaign_id, investigator_id):
        return None  # A relapse needs stabilisation again, without pushing (K p. 65).
    hit = last_injury(conn, campaign_id, investigator_id)
    for ev, rid, healer in conn.execute(
            "SELECT e.event_id, e.ref_id, r.investigator_name FROM campaign_events e JOIN rolls r "
            "ON r.roll_id = e.ref_id WHERE e.kind='pulp_heal' AND e.campaign_id=? AND e.investigator_id=? "
            "AND r.subject_key=? ORDER BY e.event_id DESC", (int(campaign_id), int(investigator_id), str(skill))):
        if hit > ev:
            return None
        if _button_heal_stands(conn, int(ev), int(investigator_id)):
            return int(rid), str(healer or "?")
    return None


def _button_heal_stands(conn, heal_event: int, investigator_id: int) -> bool:
    """Fix run FXCLS, S-2: whether a Heal button's healing still stands: the hit-point gain written with it (the
    investigator's latest 'resource' gain before its pulp_heal line, in the same transaction) is not reverted."""
    r = conn.execute("SELECT reverted_by_event_id FROM campaign_events WHERE investigator_id=? AND event_id < ? AND "
                     "kind='resource' AND field='hp' AND CAST(new_value AS INTEGER) > CAST(old_value AS INTEGER) "
                     "ORDER BY event_id DESC LIMIT 1", (int(investigator_id), int(heal_event))).fetchone()
    return r is not None and r[0] is None


@dataclass(frozen=True)
class MedicineHeal:
    event_id: int               # its line in the campaign history
    roll_id: Optional[int]      # the roll whose Heal gave it (None: `/pulp heal medicine`)
    healer: str

    @property
    def source(self) -> str:
        """How it is named in a message: the roll and its roller, or the command."""
        return f"#{self.roll_id}, {self.healer}" if self.roll_id is not None else "`/pulp heal medicine`"


def medicine_heals(conn, campaign_id: int, investigator_id: int) -> Tuple[MedicineHeal, ...]:
    """Fix run FXCLS, S-2: the Medicine healings the investigator was given since the last hit that stands, oldest
    first, from both ways in: a Medicine success's Heal button and `/pulp heal medicine` in the campaign. A healing whose
    hit points were reverted does not count."""
    cid, iid = int(campaign_id), int(investigator_id)
    out = []
    for ev, rid, healer in conn.execute(
            "SELECT e.event_id, e.ref_id, r.investigator_name FROM campaign_events e JOIN rolls r ON r.roll_id = e.ref_id "
            "WHERE e.kind='pulp_heal' AND e.campaign_id=? AND e.investigator_id=? AND r.subject_key='medicine'",
            (cid, iid)):
        if _button_heal_stands(conn, int(ev), iid):
            out.append(MedicineHeal(int(ev), int(rid), str(healer or "?")))
    for ev, detail in conn.execute(
            "SELECT e.event_id, p.detail_json FROM campaign_events e JOIN pulp_events p ON p.event_id = e.ref_id "
            "WHERE e.kind='pulp_hp' AND e.campaign_id=? AND e.investigator_id=? AND p.kind='heal' AND "
            "e.reverted_by_event_id IS NULL AND CAST(e.new_value AS INTEGER) > CAST(e.old_value AS INTEGER)",
            (cid, iid)):
        try:
            kind = json.loads(detail or "{}").get("heal_kind")
        except ValueError:
            kind = None
        if kind == "medicine":
            out.append(MedicineHeal(int(ev), None, "/pulp heal"))
    from cocbot.campaigns.wounds import last_injury
    hit = last_injury(conn, cid, iid)
    return tuple(h for h in sorted(out, key=lambda h: h.event_id) if h.event_id > hit)


def _medicine_given(conn, campaign_id: int, investigator_id: int, heals) -> bool:
    """One daily bonus per patient, shared by Heal and natural healing.

    The first treatment is separate. A new wound permits another treatment
    without erasing a daily point already given for the previous wound.
    """
    from cocbot.campaigns.sanity_day import current_day, days_kept
    if not days_kept(conn, campaign_id):
        return False
    start, _ = current_day(conn, campaign_id)
    for ev, kind, detail in conn.execute(
            "SELECT e.event_id, e.kind, p.detail_json FROM campaign_events e "
            "LEFT JOIN pulp_events p ON e.kind='pulp_hp' AND p.event_id=e.ref_id AND p.kind='heal' "
            "WHERE e.campaign_id=? AND e.investigator_id=? AND e.event_id>? AND e.reverted_by_event_id IS NULL "
            "AND ((e.kind='pulp_heal' AND e.old_value='medicine_point') OR p.event_id IS NOT NULL)",
            (campaign_id, investigator_id, start)):
        if kind == "pulp_heal":
            if _button_heal_stands(conn, ev, investigator_id):
                return True
        else:
            saved = json.loads(detail)
            if saved.get("heal_kind") == "natural" and saved.get("medicine_success"):
                return True
    # Earlier Heal posts did not distinguish a daily point from a treatment.
    return any(h.event_id > start for h in heals[1:])


def medicine_status(conn, campaign_id: int, investigator_id: int):
    """Standing treatment, whether it was today, and whether today's daily point was already given."""
    from cocbot.campaigns.sanity_day import current_day
    heals = medicine_heals(conn, campaign_id, investigator_id)
    first = heals[0] if heals else None
    today = first is not None and first.event_id > current_day(conn, campaign_id)[0]
    return first, today, _medicine_given(conn, campaign_id, investigator_id, heals)


def medicine_point(conn, campaign_id: int, investigator_id: int, name: str) -> Optional[MedicineHeal]:
    """Fix run FXCLS, S-2 (Pulp Cthulhu pp. 66-67): what a Pulp Medicine success gives now. None: the treatment, 1D4
    (no Medicine healing since the last hit). Otherwise the treatment that stands, and the success is that game day's
    Medicine point (+1 to the day's natural healing). Refused in words (InvalidState): on the treatment's own game
    day (the bot's reading: the book's daily point follows in the days after the treatment), and a second point in
    one game day (the campaign's `/keeper day`)."""
    from cocbot.characters.service import InvalidState
    from cocbot.i18n import Msg
    first, today, given = medicine_status(conn, campaign_id, investigator_id)
    if first is None:
        return None
    if today:
        raise InvalidState(Msg("fxcls_med_treated_today", name=name, source=first.source))
    if given:
        raise InvalidState(Msg("fxcls_med_point_had", name=name))
    return first


# fix run FX12C, R1: the condition lines that can change a wound mark the bot holds (a condition with a state_key)
_MARK_KINDS = ("condition_add", "condition_remove", "conscious_lift", "conscious_fall")


def later_change(conn, roll) -> Optional[str]:
    """Fix run FX12A, A-1: why Luck, a push or an after-roll talent can no longer change the failed judged roll this
    roll stands for (a message code; None: nothing stops it). Like History's newest first: once anything
    later stands on that investigator's hit points or wound marks, or a line the failure wrote is gone, the failure
    stands. Fix run FX12C, R1: only a line not reverted counts, on hit points or a mark with a state_key (a revert counts
    by the line it reverts); a typed condition, Sanity, Luck or magic points do not. Asked before anything is spent."""
    if roll is None:
        return None
    rid = root_of(conn, roll)
    j = judged(conn, rid)
    if j is None or not j.failed or j.undone_how is not None:
        return None
    ev = conn.execute("SELECT event_id, campaign_id, investigator_id FROM campaign_events WHERE kind=? AND ref_id=? "
                      "ORDER BY event_id LIMIT 1", (JUDGED, int(rid))).fetchone()
    if ev is None:
        return None
    for line in j.lines:
        r = conn.execute("SELECT reverted_by_event_id FROM campaign_events WHERE event_id=?", (int(line),)).fetchone()
        if r is None or r[0] is not None:
            return "fx12a_judged_gone"
    return "fx12a_judged_later" if stands_after(conn, int(ev[0]), int(ev[1]), int(ev[2])) else None


def stands_after(conn, after: int, campaign_id: int, investigator_id: int) -> bool:
    """Whether a line after event "after" that is not itself reverted changes the investigator's hit points or a wound
    mark the bot holds (a revert counts by the line it reverts): later_change's test, shared with the week's recovery
    roll (B14 L-2)."""
    marks = ",".join("?" * len(_MARK_KINDS))
    later = conn.execute(
        "SELECT 1 FROM campaign_events e LEFT JOIN campaign_events o ON o.event_id = e.reverts_event_id "
        f"LEFT JOIN campaign_conditions c ON c.condition_id = COALESCE(o.ref_id, e.ref_id) AND COALESCE(o.kind, e.kind) "
        f"IN ({marks}) WHERE e.event_id > ? AND e.campaign_id=? AND e.investigator_id=? AND e.reverted_by_event_id IS "
        "NULL AND NOT (COALESCE(o.kind, e.kind)='hp_hit' AND COALESCE(o.old_value, e.old_value, '')='ignore') "
        "AND (COALESCE(o.field, e.field) = 'hp' OR COALESCE(o.kind, e.kind) = 'hp_hit' OR c.state_key IS NOT NULL) "
        "LIMIT 1", (*_MARK_KINDS, int(after), int(campaign_id), int(investigator_id))).fetchone()
    return later is not None


def first_of(roll) -> int:
    """Batch 15 J-1: the roll a pushed roll pushes; any other roll: itself. The week's recovery roll and the psychic
    cost's CON roll are found by their first roll, so a successful push settles them as Luck does."""
    parent = getattr(roll, "parent_roll_id", None)
    return int(parent) if getattr(roll, "attempt", None) == "pushed" and parent is not None else int(roll.id)


def push_refusal(conn, roll) -> Optional[str]:
    """Batch 15 J-1 (Keeper Rulebook pp. 84-85: a CON roll is a characteristic roll, which may be pushed): why Push is
    not offered on a failed roll the bot judges or settles (a message code; None: nothing here stops it), under the
    conditions Luck is: a later change to the hit points or wound marks stands (later_change; a week's recovery roll,
    stands_after), or a psychic cost's magic points changed since. Asked before anything is written."""
    if roll is None:
        return None
    why = later_change(conn, roll)
    if why is None and getattr(roll, "campaign_id", None) is not None:
        from cocbot.campaigns.wounds import luck_refusal as recovery_refusal
        if recovery_refusal(conn, roll) is not None:
            why = "b15j_push_rec_later"
    if why is None:
        from cocbot.pulp.psychic import luck_refusal as psychic_refusal
        if psychic_refusal(conn, roll) is not None:
            why = "b15j_push_ps_changed"
    return why


__all__ = ["CON", "DYING", "HOURLY", "JUDGED", "PSYCHIC", "Judged", "KINDS", "LUCK", "MAJOR_CON", "MedicineHeal", "PUSH", "TALENT",
           "UNDONE", "medicine_heals", "medicine_point", "medicine_status", "regular",
           "Undone", "first_of", "judge", "judged", "later_change", "push_refusal", "record", "root_of", "stands_after", "undo",
           "undo_now"]
