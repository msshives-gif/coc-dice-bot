"""Batch 16, lane T: an insane talent whose bonus die lasts across rolls (Pulp Cthulhu pp. 77-78; docs/PULP.md "Insane
talents in a fight").

* Insane accuracy: declared on a Firearms roll (one shot, several shots, automatic fire), a bonus die on that roll and
  on each following Firearms roll of the hero, until a shot misses or the gun is empty. The missed shot hits something
  the hero did not want to hit, with damage as for an Extreme success: its damage is rolled from the missed roll's post
  ("stray", apps/discord_bot/combat_views.roll_damage) and applied by a Keeper like any other.
* Insanely hard to hit: declared on a Dodge (a lone check, or either side of an opposed roll), a bonus die on that Dodge
  and on each following Dodge of the hero, until a Dodge fails. When the failed Dodge answered an attack that hit, the
  attacker's damage is rolled as for an Extreme success (combat_views._damage_detail).

A run is a talent_runs row and the rolls it was used on (talent_run_rolls, migration 139). Whether and where it ended is
worked out from the rolls as they stand now (after Luck), except for explicit fight/day boundaries: a Luck spend that turns the miss into a hit
lets the run go on. Ours: a jammed shot is not a miss (the gun did not fire); a run also lapses QUIET_SECONDS after its
last roll (the bot does not know when a scene ends); declaring the talent while a run stands joins that run; a roll
with talents:False normally sits out. During a pending ruling every later shot or Dodge is recorded without a die.
A combined roll takes no die and ends none.
Fix FX16T, ZT-1: every shot or volley of a set after the first that was part of a run joins the run's record, with or
without the die, so that after Luck on the set the first shot that still misses (or the one that empties the gun)
ends it.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional, Tuple

from cocbot.campaigns.standing import roll_campaign
from cocbot.characters.service import InvalidState
from cocbot.i18n import Msg

ACCURACY, HARD_TO_HIT = "insane_accuracy", "insanely_hard_to_hit"
RUNS = (ACCURACY, HARD_TO_HIT)
PART = "die"
QUIET_SECONDS = 3 * 60 * 60
WAIT, HIT = "waiting", "hit"
MISS, EMPTY, FAILED, QUIET = "miss", "empty", "failed", "quiet"


@dataclass(frozen=True)
class Run:
    run_id: int
    talent_key: str
    investigator_id: int
    rolls: Tuple[Tuple[int, bool], ...]     # (roll id, die added), the declaring roll first
    end: Optional[str] = None               # WAIT suspends the die until the Keeper rules
    end_roll: Optional[int] = None          # the roll that ended it (None for QUIET)

    @property
    def active(self) -> bool:
        return self.end is None

    @property
    def first(self) -> Optional[int]:
        return self.rolls[0][0] if self.rolls else None


def _now() -> datetime:
    from cocbot.rolls.service import _utcnow
    return _utcnow()


def _latest(conn: sqlite3.Connection, roll_id: int) -> int:
    """The roll as it stands: the end of the chain of rolls that replaced it (a talent applied after it)."""
    from cocbot.pulp.roll_talents import replaced_by
    seen = {int(roll_id)}
    cur = int(roll_id)
    while True:
        nxt = replaced_by(conn, cur)
        if nxt is None or nxt in seen:
            return cur
        seen.add(nxt)
        cur = nxt


def _empty_at(conn: sqlite3.Connection, root: int) -> Optional[int]:
    """Which bullet emptied the gun, recorded on the first pick by a single shot or a later Add."""
    r = conn.execute("SELECT ammo_before FROM combat_picks WHERE roll_id=? AND ammo_after=0", (root,)).fetchone()
    return int(r[0]) if r and r[0] is not None else None


def augmented(conn, roll) -> Optional[str]:
    """Only an augmented member of a run needs a combat ruling. Luck can reach both
    thresholds even after the Keeper ruled on a partial result."""
    from cocbot.pulp.augment import reading
    if roll is None or roll.investigator_id is None or roll.subject_kind != "skill" or roll.rules.ruleset != "pulp":
        return None
    grade = reading(conn, roll)
    if grade is None:
        return None
    root = _root(conn, roll.id)
    if set_run_of(conn, root) is None:
        return None
    from cocbot.combat import roll_malfunction
    if roll_malfunction(conn, roll) is not None:
        return None
    choice = conn.execute("SELECT hit FROM talent_run_choices WHERE roll_id=?", (root,)).fetchone()
    if choice is not None and (grade.outcome == "partial" or not roll.luck_spent):
        return HIT if choice[0] else MISS
    if grade.outcome == "partial":
        return WAIT
    return HIT if grade.outcome == "full" else MISS


def combat_level(roll, verdict):
    """The level for a combat comparison or heading. The underlying skill roll stays intact."""
    from cocbot.mechanics.checks import SuccessLevel
    if verdict == MISS and roll.headline != SuccessLevel.FUMBLE:
        return SuccessLevel.FAIL
    if verdict == HIT and not roll.met:
        return SuccessLevel.SUCCESS
    return roll.headline


def history_grade(conn, roll, lang: str) -> str:
    """Alongside the ordinary roll in both views of /rolls."""
    from cocbot.i18n import render
    from cocbot.pulp.augment import reading
    grade = reading(conn, roll)
    if grade is None:
        return ""
    parts = [render(f"fx17z_grade_{grade.outcome}", lang, fifth=grade.fifth, mythos=grade.mythos)]
    verdict = augmented(conn, roll)
    if verdict == WAIT:
        parts.append(render("fx17b2_pending", lang))
    elif verdict:
        dodge = roll.subject_key == "dodge"

        def result_key(hit):
            key = ("dodged" if hit else "failed") if dodge else ("hit" if hit else "miss")
            return f"fx17b2_{key}"

        choice = conn.execute("SELECT hit FROM talent_run_choices WHERE roll_id=?", (_root(conn, roll.id),)).fetchone()
        if choice:
            parts.append(render("fx17z_keeper", lang, choice=Msg(result_key(choice[0]))))
        if not choice or bool(choice[0]) != (verdict == HIT):
            parts.append(render(result_key(verdict == HIT), lang))
    return " · " + " → ".join(parts)


def set_met(conn, roll, row, ordinary):
    verdict = augmented(conn, roll)
    if verdict is None:
        return ordinary
    row["waiting"] = verdict == WAIT
    row["combat_level"] = combat_level(roll, verdict).name
    from cocbot.pulp.augment import lines as aug_lines
    row["aug"] = {lang: aug_lines(conn, roll, lang) for lang in ("en", "zh")}
    return verdict == HIT


def _judge(conn: sqlite3.Connection, talent_key: str, roll_id: int, got=None) -> Optional[str]:
    """What this roll of a run did to it: MISS, EMPTY, FAILED or None (the run goes on). ``got``: (the set's damage
    row, the roll's row) as they are about to be stored (after Luck), else read."""
    from cocbot import combat as C
    from cocbot.combat_luck import set_of
    from cocbot.rolls.service import RollService
    got = got if got is not None else set_of(conn, int(roll_id))
    if talent_key == ACCURACY and got is not None:         # a shot or a volley of a set: its post judged it
        d, v = got
        if v.get("malfunction"):
            return None
        if v.get("waiting"):
            return WAIT
        if not v.get("hits"):
            return MISS
        ammo = d.detail.get("ammo")
        fired = [x for x in d.detail.get("volleys") or () if x.get("roll_id") is not None and not x.get("malfunction")]
        if isinstance(ammo, list) and len(ammo) == 2 and int(ammo[1]) <= 0:
            return EMPTY if fired and fired[-1]["roll_id"] == roll_id else None
        if ammo == "list" and fired:
            # Add can reveal that the attack crossed a magazine change before its final volley.
            left = _empty_at(conn, fired[0]["roll_id"])
            if left is not None:
                for row in fired:
                    left -= row.get("bullets", 1) + row.get("gap", 0)
                    if left <= 0:
                        return EMPTY if row["roll_id"] == roll_id else None
        return None
    roll = RollService(conn)._get(_latest(conn, roll_id))
    if roll is None:
        return None
    verdict = augmented(conn, roll)
    met = roll.met if verdict is None else verdict == HIT
    if talent_key == HARD_TO_HIT:
        return WAIT if verdict == WAIT else None if met else FAILED
    if C.roll_malfunction(conn, roll) is not None:         # ours: the gun did not fire, so it did not miss
        return None
    if verdict == WAIT:
        return WAIT
    if not met:
        return MISS
    return EMPTY if _empty_at(conn, _root(conn, roll.id)) is not None else None


def _walk(conn: sqlite3.Connection, run_row, now: Optional[datetime] = None) -> Run:
    from cocbot.rolls.service import _parse_ts
    run_id, inv_id, key, created = int(run_row[0]), int(run_row[1]), run_row[2], run_row[3]
    rows = [(int(r[0]), bool(r[1]), r[2]) for r in conn.execute(
        "SELECT roll_id, die_added, created_at FROM talent_run_rolls WHERE run_id=? ORDER BY roll_id", (run_id,))]
    kept: List[Tuple[int, bool]] = []
    closed = conn.execute("SELECT reason FROM talent_run_ends WHERE run_id=?", (run_id,)).fetchone()
    last = rows[-1][2] if rows else created
    boundary = closed[0] if closed else None
    if not boundary and ((now or _now()) - _parse_ts(last)).total_seconds() > QUIET_SECONDS:
        boundary = QUIET
    for rid, die, _ in rows:
        kept.append((rid, die))
        why = _judge(conn, key, rid)
        if why is not None:
            if why == WAIT and boundary:
                break
            return Run(run_id, key, inv_id, tuple(kept), why, rid)
    return Run(run_id, key, inv_id, tuple(kept), boundary)


_RUN_COLS = "run_id, investigator_id, talent_key, created_at"


def current(conn: sqlite3.Connection, investigator_id: int, talent_key: str, now=None, *, campaign_id=None) -> Optional[Run]:
    """The hero's newest run of the talent, as it stands now (None: never declared)."""
    r = conn.execute(f"SELECT {_RUN_COLS} FROM talent_runs WHERE investigator_id=? AND talent_key=? "
                     "AND campaign_id IS ? ORDER BY run_id DESC LIMIT 1",
                     (int(investigator_id), talent_key, campaign_id)).fetchone()
    return None if r is None else _walk(conn, r, now)


def of_roll(conn: sqlite3.Connection, roll_id: int) -> Optional[Run]:
    """The run this roll (or the roll it replaces) was part of, judged up to its end; None: none."""
    from cocbot.pulp.roll_talents import chain
    for rid in reversed(chain(conn, int(roll_id))):
        r = conn.execute(f"SELECT {_RUN_COLS} FROM talent_runs WHERE run_id=(SELECT run_id FROM talent_run_rolls "
                         "WHERE roll_id=?)", (int(rid),)).fetchone()
        if r is not None:
            return _walk(conn, r)
    return None


def _root(conn: sqlite3.Connection, roll_id: int) -> int:
    from cocbot.pulp.roll_talents import chain
    return int(chain(conn, int(roll_id))[0])


def ended_by(conn: sqlite3.Connection, roll_id: int) -> Optional[Tuple[Run, str]]:
    """(the run, why) when this roll (as it stands) is the one that ended its run; else None."""
    run = of_roll(conn, roll_id)
    if run is None or run.end_roll is None:
        return None
    return (run, run.end) if run.end_roll == _root(conn, roll_id) else None  # type: ignore[return-value]


def stray_roll(conn: sqlite3.Connection, roll_id: int) -> bool:
    """Insane accuracy's miss: this roll is the missed shot that ended a run (its stray damage can be rolled)."""
    got = ended_by(conn, roll_id)
    return got is not None and got[0].talent_key == ACCURACY and got[1] == MISS


def failed_dodge(conn: sqlite3.Connection, roll_id: int) -> bool:
    """Insanely hard to hit's failure: this Dodge ended its run."""
    got = ended_by(conn, roll_id)
    return got is not None and got[0].talent_key == HARD_TO_HIT and got[1] == FAILED


def _applies(talents, plan, key: str) -> bool:
    from cocbot.pulp import rules as R
    t = plan.target
    return any(h.talent == key and h.part.id == PART for h in R.check_parts(talents, t.kind, t.key, t.alias)[1])


@dataclass(frozen=True)
class Carry:
    run_id: int
    talent_key: str
    added: bool         # the talent's die is on this roll
    opened: bool        # declared on this roll (a run started or joined here)
    member: bool = False    # recorded without a die after a provisional end or while waiting


def _campaign(plan):
    """A channel can supply rules without the hero participating in its campaign."""
    if plan.campaign is not None and (plan.context is not None or plan.concealed):
        return plan.campaign.id
    return None


def _find(conn: sqlite3.Connection, plan, talents_on: bool, opening: Optional[str], set_run: Optional[int]):
    """The run a roll about to be made is part of: (talent key, run id or None for a new run, the run stands, declared
    on this roll), or None. set_run: the run the set's earlier rolls are part of (fix FX16T, ZT-1): every later roll
    of the set joins its record, standing or not."""
    from cocbot.pulp import rules as R
    from cocbot.rulesets import PULP
    inv = plan.target.investigator
    if inv is None or plan.rules.ruleset != PULP:
        return None
    if set_run is not None:
        r = conn.execute(f"SELECT {_RUN_COLS} FROM talent_runs WHERE run_id=?", (int(set_run),)).fetchone()
        if r is not None:
            return r[2], int(r[0]), _walk(conn, r).active, False
    from cocbot.pulp.amnesia import in_force
    talents = in_force(conn, inv.id, tuple(inv.talents or ()))
    for key in RUNS:
        if key not in talents or not _applies(talents, plan, key):
            continue
        if opening is not None and opening != key:
            continue
        run = current(conn, inv.id, key, campaign_id=_campaign(plan))
        if run and run.end == WAIT:
            if opening:
                raise InvalidState(Msg("fx17b2_wait", id=run.end_roll))
            return key, run.run_id, False, False
        if not talents_on and opening is None:
            return None
        if opening == key:
            return key, (run.run_id if run is not None and run.active else None), True, True
        if run is not None and run.active:
            return key, run.run_id, True, False
    return None


def ahead(conn: sqlite3.Connection, plan, talents_on: bool, *, opening: Optional[str] = None,
          set_run: Optional[int] = None) -> bool:
    """Fix FX16T, ZT-2: whether carry would put the run's die on the roll about to be made (nothing written), so that
    a volley's dice can be settled with it counted before the limit on penalty dice raises the difficulty."""
    got = _find(conn, plan, talents_on, opening, set_run)
    return got is not None and got[2]


def set_run_of(conn: sqlite3.Connection, roll_id: int) -> Optional[int]:
    """The run a roll joined (fix FX16T, ZT-1: the run a set's later rolls join), else None."""
    r = conn.execute("SELECT run_id FROM talent_run_rolls WHERE roll_id=?", (int(roll_id),)).fetchone()
    return None if r is None else int(r[0])


def carry(conn: sqlite3.Connection, plan, net: int, talents_on: bool, user_id: object, *,
          opening: Optional[str] = None, die: bool = True, set_run: Optional[int] = None,
          combined: bool = False) -> Tuple[int, Optional[Carry]]:
    """Inside the roll's transaction, before the dice: the run this roll is part of and its die (net dice, Carry or
    None). opening: the run talent declared on this roll (a run is started, or the one standing is joined); die
    False: the declaration itself put the die on (RollTalentService.check), so the run adds none. Only for a Pulp hero
    holding the talent (in force) on a subject its part names; talents:False leaves a roll out of any run, and so does
    a combined roll (combined; fix FX16T, ZT-4). Pending rulings still record shots and Dodges with talents off.
    set_run: a later roll of a set (_find)."""
    from cocbot.pulp import rules as R
    if combined:
        return net, None
    got = _find(conn, plan, talents_on, opening, set_run)
    if got is None:
        return net, None
    key, run_id, standing, opened = got
    if run_id is None:
        inv = plan.target.investigator
        camp = _campaign(plan)
        cur = conn.execute("INSERT INTO talent_runs (investigator_id, talent_key, campaign_id, actor_user_id) "
                           "VALUES (?, ?, ?, ?)", (int(inv.id), key, camp, str(user_id)))
        run_id = int(cur.lastrowid)
    if not standing:
        return net, Carry(run_id, key, False, False, member=True)
    if not die:
        return net, Carry(run_id, key, True, opened)
    added = net < R.MAX_DICE
    return (net + 1 if added else net), Carry(run_id, key, added, opened)


def record(conn: sqlite3.Connection, c: Optional[Carry], roll_id: int, user_id: object, *,
           talent_row: bool = True) -> None:
    """After the roll, in its transaction: the roll joins its run, and (``talent_row``) a roll_talents row says what
    the talent did to it: "declared" on the roll it was declared on, "auto" on a roll it carried on to."""
    if c is None:
        return
    conn.execute("INSERT INTO talent_run_rolls (run_id, roll_id, die_added) VALUES (?, ?, ?)",
                 (c.run_id, int(roll_id), 1 if c.added else 0))
    if talent_row and not c.member:
        conn.execute("INSERT INTO roll_talents (roll_id, talent_key, part_id, how, effect, luck_cost, actor_user_id) "
                     "VALUES (?, ?, ?, ?, ?, 0, ?)", (int(roll_id), c.talent_key, PART,
                                                       "declared" if c.opened else "auto",
                                                       "bonus_die" if c.added else None, str(user_id)))


def run_key(talent_key: str) -> bool:
    return talent_key in RUNS


# --- what a post says --------------------------------------------------------------------------------------------

def new_day(conn, campaign_id, actor) -> None:
    """Inside begin_day. Close even a miss Luck could still change."""
    conn.execute("INSERT OR IGNORE INTO talent_run_ends (run_id, reason, actor_user_id) "
                 "SELECT run_id, 'day', ? FROM talent_runs WHERE campaign_id=?", (str(actor), campaign_id))


def end_fight(conn, actor, run_id: int) -> str:
    """Close the hero's runs here, only from a post of a still current run."""
    from cocbot.campaigns.service import CampaignService
    row = conn.execute("SELECT investigator_id, campaign_id, talent_key FROM talent_runs WHERE run_id=?",
                       (run_id,)).fetchone()
    if not row:
        raise InvalidState(Msg("fx17b2_ended"))
    iid, cid, key = row
    owner = conn.execute("SELECT owner_user_id FROM investigators WHERE investigator_id=?", (iid,)).fetchone()
    if not owner or str(owner[0]) != str(actor):
        if cid is None:
            raise InvalidState(Msg("fx17b2_owner"))
        CampaignService(conn).require_keeper(actor, cid)
    run = current(conn, iid, key, campaign_id=cid)
    if not run or run.run_id != run_id or run.end not in (None, WAIT):
        raise InvalidState(Msg("fx17b2_ended"))
    conn.execute("INSERT OR IGNORE INTO talent_run_ends (run_id, reason, actor_user_id) "
                 "SELECT run_id, 'fight', ? FROM talent_runs WHERE investigator_id=? AND campaign_id IS ?",
                 (str(actor), iid, cid))
    return _hero(conn, iid)


def choose(conn, actor, roll_id: int, hit: bool):
    """Re-read under one_tx. A single insert wins, including across duplicate posts."""
    from cocbot.campaigns.service import CampaignService
    from cocbot.combat_luck import rejudge
    from cocbot.rolls.service import RollService
    roll = RollService(conn)._get(roll_id)
    if roll is None or roll.campaign_id is None:
        raise InvalidState(Msg("keeper_only"))
    CampaignService(conn).require_keeper(actor, roll.campaign_id)
    from cocbot.campaigns.standing import require_roll
    require_roll(conn, roll)
    root = _root(conn, roll.id)
    if roll.replaced_by is not None or augmented(conn, roll) != WAIT:
        raise InvalidState(Msg("fx17b2_decided"))
    conn.execute("INSERT INTO talent_run_choices (roll_id, hit, actor_user_id) VALUES (?,?,?)",
                 (root, int(hit), str(actor)))
    rejudge(conn, roll, ruling=True)
    return roll


def _hero(conn, investigator_id: int) -> str:
    r = conn.execute("SELECT name FROM investigators WHERE investigator_id=?", (int(investigator_id),)).fetchone()
    return r[0] if r else "?"


def ruling_status(conn, roll, lang: str) -> str:
    """After a ruling, report the first end in roll order, including other posts."""
    from cocbot.i18n import render
    run = of_roll(conn, roll.id)
    if run.active:
        return render("fx17z_continues", lang)
    if run.end_roll is None:
        return render("fx17b2_ended", lang)
    if run.end == WAIT:
        return render("fx17b2_wait", lang, id=run.end_roll)
    return render(f"fx17z_end_{run.end}", lang, id=run.end_roll)


def lines(conn: sqlite3.Connection, roll, lang: str) -> List[str]:
    """A roll's post (a lone check, a side of an opposed roll): the run it is part of, the die that came from it, and,
    on the roll that ended it, why and what follows. Nothing for a roll of a set (its post says it: set_lines)."""
    from cocbot.combat_luck import set_of
    from cocbot.i18n import render
    if roll is None or getattr(roll, "id", None) is None:
        return []
    if set_of(conn, _root(conn, roll.id)) is not None:
        return []
    run = of_roll(conn, roll.id)
    if run is None:                                     # fix FX16T, ZT-3/ZT-4: a run it took no part in goes on
        return [render("fx17b2_skipped", lang, id=r.end_roll) if why == WAIT else
                render(f"fx16t_{'acc' if r.talent_key == ACCURACY else 'htth'}_left_{why}", lang, id=r.first,
                       hero=_hero(conn, r.investigator_id)) for r, why in left_out(conn, roll)]
    root = _root(conn, roll.id)
    if run.end == WAIT and root > run.end_roll:
        return [render("fx17z_recorded", lang, id=run.end_roll)]
    if root not in [r for r, _ in run.rolls]:          # a roll past the run's end
        return []
    tag = "acc" if run.talent_key == ACCURACY else "htth"
    die = dict(run.rolls).get(root, False)
    hero = _hero(conn, run.investigator_id)
    first = root == run.first
    key = f"b16t_{tag}_start" if first else (f"b16t_{tag}_on" if die else f"b16t_{tag}_on_full")
    if not die and not conn.execute("SELECT 1 FROM roll_talents WHERE roll_id=? AND talent_key=?",
                                    (root, run.talent_key)).fetchone():
        key = "fx17z_no_die"
    out = [render(key, lang, id=run.first, hero=hero, minutes=QUIET_SECONDS // 60, most=_most())]
    if run.end == WAIT and run.end_roll == root:
        out.append(render("fx17b2_wait", lang, id=root))
    elif run.end_roll == root:
        key = f"b16t_{tag}_{run.end}"
        if run.end == MISS:
            from cocbot import combat_pick
            pick = combat_pick.of_roll(conn, root)
            if pick is None or not pick.armed:
                key = "fx17b_stray_manual"
        out.append(render(key, lang, hero=hero))
    return out


def _most() -> int:
    from cocbot.pulp import rules as R
    return R.MAX_DICE


def left_out(conn: sqlite3.Connection, roll) -> List[Tuple[Run, str]]:
    """Fix FX16T, ZT-3 and ZT-4: the runs this roll took no part in although they stood when it was made and their
    talent goes with its subject (either subject of a combined roll): (run, "combined" or "off", the roll made with
    talents:False). Empty for a roll in a run, or with no run standing."""
    from cocbot.pulp import rules as R
    from cocbot.rolls.service import _parse_ts
    from cocbot.rulesets import PULP
    if roll is None or getattr(roll, "investigator_id", None) is None or roll.rules.ruleset != PULP:
        return []
    root = _root(conn, roll.id)
    if of_roll(conn, root) is not None:
        return []
    campaign = roll_campaign(roll)
    if campaign is None and roll.private and roll.campaign_id is not None:
        from cocbot.campaigns.concealed import concealed_campaign
        campaign = concealed_campaign(conn, root)
    from cocbot.pulp.amnesia import in_force
    from cocbot.pulp.roll_talents import RollTalentService
    talents = in_force(conn, roll.investigator_id, RollTalentService(conn)._talents(roll.investigator_id))
    combined = getattr(roll, "combined", None)
    subjects = [(roll.subject_kind, roll.subject_key)] + ([(combined.kind, combined.key)] if combined else [])
    out: List[Tuple[Run, str]] = []
    for key in RUNS:
        if key not in talents or not any(h.talent == key and h.part.id == PART for kind, skey in subjects
                                         for h in R.check_parts(talents, kind, skey)[1]):
            continue
        r = conn.execute(f"SELECT {_RUN_COLS} FROM talent_runs WHERE investigator_id=? AND talent_key=? AND campaign_id IS ? AND run_id IN "
                         "(SELECT run_id FROM talent_run_rolls WHERE roll_id<?) ORDER BY run_id DESC LIMIT 1",
                         (int(roll.investigator_id), key, campaign, root)).fetchone()
        if r is None:
            continue
        run = _walk(conn, r, _parse_ts(roll.created_at))      # as it stood when this roll was made
        if run.end == WAIT and run.end_roll < root:
            out.append((run, WAIT))
        elif run.end is None or (run.end_roll is not None and run.end_roll > root):
            out.append((run, "combined" if combined is not None else "off"))
    return out


def set_summary(conn: sqlite3.Connection, d) -> Optional[dict]:
    """A set of shots or volleys and its run (stored in its detail "run", worked out again after Luck on the set:
    cocbot.combat_luck.rejudge): {"talent", "first", "dice" (the shots or volleys that took the talent's die), "end"
    ({"why", "n"} or None), "hero"}. The set's rows are judged from ``d`` as given (not as stored). None: no run."""
    det = d.detail
    rows = [v for v in det.get("volleys") or () if v.get("roll_id") is not None]
    if not rows:
        return None
    r = conn.execute(f"SELECT {_RUN_COLS} FROM talent_runs WHERE run_id=(SELECT run_id FROM talent_run_rolls "
                     "WHERE roll_id=?)", (int(rows[0]["roll_id"]),)).fetchone()
    if r is None:
        return None
    by_roll = {int(v["roll_id"]): v for v in rows}
    key = r[2]
    mine = [(int(x[0]), bool(x[1])) for x in conn.execute(
        "SELECT roll_id, die_added FROM talent_run_rolls WHERE run_id=? ORDER BY roll_id", (int(r[0]),))]
    end = None
    for rid, _ in mine:
        if rid in by_roll:
            why = _judge(conn, key, rid, (d, by_roll[rid]))
        else:
            why = _judge(conn, key, rid)
        if why is not None:
            end = {"why": why, "n": by_roll[rid]["n"] if rid in by_roll else None, "roll_id": rid}
            break
    got = dict(mine)
    return {"talent": key, "first": mine[0][0] if mine else None, "hero": _hero(conn, int(r[1])),
            "dice": [v["n"] for v in rows if got.get(int(v["roll_id"]))], "end": end}


def set_text(det: dict, lang: str, *, armed: bool = True) -> List[str]:
    """The lines a set's post shows for its run (set_summary, as stored in its detail)."""
    from cocbot.i18n import render
    run = det.get("run")
    if not run:
        return []
    what = "shots" if det.get("shots") else "volleys"
    out = [render(f"b16t_set_{what}", lang, id=run.get("first") or "?",
                  list=", ".join(str(n) for n in run.get("dice") or ()) or "-", minutes=QUIET_SECONDS // 60)]
    for v in det.get("volleys", ()):
        out.extend(v.get("aug", {}).get(lang, ()))
    end = run.get("end")
    if run.get("waiting"):
        return [render("fx17b2_skipped", lang, id=run["waiting"])]
    if run.get("left"):                                 # fix FX16T, ZT-3: the set was made with talents:False
        return [render(f"fx16t_set_left_{what}", lang, id=run.get("first") or "?", hero=run.get("hero") or "?")]
    if end and end["why"] == WAIT:
        if end["n"] is None:
            return [render("fx17z_recorded", lang, id=end["roll_id"])]
        out.append(render("fx17b2_wait", lang, id=end.get("roll_id", det["volleys"][0]["roll_id"])))
    elif end and end.get("n") is not None:
        key = "fx17b_stray_manual" if end["why"] == MISS and not armed else f"b16t_set_{end['why']}"
        out.append(render(key, lang, n=end["n"], what=render(f"b16t_what_{what}", lang), hero=run.get("hero") or "?"))
    return out


def set_stray(conn: sqlite3.Connection, d) -> Optional[int]:
    """The roll of a set whose miss ended Insane accuracy (its stray damage is rolled from the set's post), else None."""
    for v in d.detail.get("volleys") or ():
        if v.get("roll_id") is not None and stray_roll(conn, int(v["roll_id"])):
            return int(v["roll_id"])
    return None


def opposed_lines(conn: sqlite3.Connection, out, lang: str) -> List[str]:
    """An opposed roll's comparison, under its outcome: each side's run lines and, for an attack whose Dodge ended
    Insanely hard to hit and that hit, that its damage is as for an Extreme success, and who rolls it."""
    from cocbot.i18n import render
    lines_: List[str] = []
    for side in (out.first, out.second):
        lines_ += lines(conn, side, lang)
        from cocbot.pulp.augment import lines as aug_lines
        lines_ += aug_lines(conn, side, lang)
    if out.combat == "dodge" and out.by == "hit" and out.winner is not None:
        defender = out.second if out.winner.id == out.first.id else out.first
        if failed_dodge(conn, defender.id):
            key = "b16t_htth_hit" if out.winner.investigator_id is not None else "b16t_htth_hit_npc"
            lines_.append(render("fx17b_escape_extreme" if out.possible_escape else key,
                                 lang, hero=defender.investigator_name or "?"))
    return lines_


__all__ = ["ACCURACY", "Carry", "HARD_TO_HIT", "QUIET_SECONDS", "RUNS", "Run", "carry", "current", "ended_by",
           "failed_dodge", "lines", "of_roll", "opposed_lines", "record", "run_key", "set_summary", "set_stray", "set_text",
           "stray_roll"]
