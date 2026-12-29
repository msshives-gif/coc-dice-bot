"""RollService: record checks permanently and apply Luck spending atomically.

* A check is rolled and stored in one step (``roll_check``). The natural
  result, dice, target, required difficulty and rule profile never change
  afterwards (database triggers enforce it).
* Only the roller can read a roll here or act on it; anyone else gets "not
  found", the same as for a roll that does not exist.
* ``spend_luck`` runs in a single ``BEGIN IMMEDIATE`` transaction: the roll
  update, the Luck deduction and the event rows all commit together or not
  at all. A replayed interaction (same ``request_id``) returns the already
  applied result instead of charging again; a stale panel (``expected_version``)
  or a concurrent change is refused.
* Luck is always the investigator's own. On a campaign roll it is deducted through
  ``CampaignService.spend_luck_in_tx`` (logged in the campaign history, like the Keeper
  Console); on any other roll through a guarded update, refused while the investigator
  plays in a campaign (its Luck changes only in that campaign's channels).
"""
from __future__ import annotations

import dataclasses
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, List, Optional, Tuple

from cocbot.db.repo_investigators import write_resources
from cocbot import event_kinds as ek
from engine.table import recovery, shown_ids
from engine.table.test_sets import run_set
from cocbot.campaigns.checks import CheckPlan
from cocbot.campaigns.rules import CampaignRules, from_json
from cocbot.campaigns.service import CampaignService
from cocbot.characters.collection import check_current, playing_campaign, touch
from engine.errors import InvalidState, NotFound, ValidationError
from engine.storage.connection import busy, install_functions
from engine.storage.channel_links import thread_parent
from engine.storage.requests import current
from engine.text.i18n import Msg, age_seconds, render
from cocbot.mechanics.checks import SuccessLevel
from cocbot.mechanics.check_dice import D100BPCandidates, MAX_BONUS_PENALTY_DICE, roll_d100_bonus_penalty_candidates
from cocbot.rulesets import PULP
from cocbot.campaigns.sanity_int import int_later
from cocbot.rolls.outcome import Context, outcome, read_context
from cocbot.rolls.rules import (
    DIFFICULTIES,
    REGULAR,
    LuckOption,
    RollFacts,
    improvement_check_earned,
    level_from_name,
    luck_eligibility,
    roll_level,
    threshold,
)

Clock = Callable[[], datetime]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class Roll:
    id: int
    user_id: str
    investigator_id: Optional[int]
    investigator_name: Optional[str]
    campaign_id: Optional[int]
    channel_id: Optional[str]
    guild_id: Optional[str]
    luck_scope: str
    subject_kind: str
    subject_key: Optional[str]
    subject_label: str
    target: int
    base_value: Optional[int]
    difficulty: str
    bonus_penalty: int
    dice: dict
    natural: int
    natural_level: SuccessLevel
    rules: CampaignRules
    rules_version: Optional[int]
    visibility: str
    attempt: str
    parent_roll_id: Optional[int]
    luck_spent: int
    effective: int
    effective_level: SuccessLevel
    state_version: int
    created_at: str
    updated_at: str
    # From the talent rows (migration 105; cocbot/pulp/roll_talents.py), filled in when the roll is read:
    no_improvement_talent: Optional[str] = None     # a talent used on this roll (or the rolls it replaces) withholds it
    replaces: Optional[int] = None                  # the roll this one replaced (a talent applied after that roll)
    replaced_by: Optional[int] = None               # the roll that replaced this one
    pushed_by: Optional[int] = None                 # the pushed roll made from this one (cocbot/rolls/push.py)
    opposed_of: Optional[int] = None                # the opposed roll this belongs to (its own id: it started it)
    opposed_by: Optional[int] = None                # the roll that answered this opposed roll
    combined: Optional[object] = None               # a combined roll's second subject (cocbot.rolls.combined)

    context: Context = Context()
    thread_parent: Optional[str] = None
    shown_id: Optional[str] = None
    talent_ids: tuple[int, ...] = dataclasses.field(default=(), repr=False, compare=False)
    related: dict[int, str] = dataclasses.field(default_factory=dict, repr=False, compare=False)

    @property
    def shown(self) -> str:
        return self.shown_id or str(self.id)

    @property
    def met(self) -> bool:
        return outcome(self).passed

    @property
    def headline(self) -> SuccessLevel:
        return outcome(self).level

    @property
    def private(self) -> bool:
        return self.visibility == "private"

    @property
    def improvement_eligible(self) -> bool:
        """Each skill uses its own dice and forgoes the tick after Luck in either ruleset."""
        return improvement_check_earned(self.subject_kind, self.attempt, outcome(self).subjects[0].natural,
                                        self.difficulty, self.luck_spent, self.rules.ruleset,
                                        talent_withholds=bool(self.no_improvement_talent and
                                                              (not self.combined or self.combined.declared != 2)),
                                        replaced=self.replaced_by is not None,
                                        subject_key=self.subject_key, bonus_penalty=self.bonus_penalty,
                                        on=self.rules.improvement_on)

    def facts(self) -> RollFacts:
        return RollFacts(self.subject_kind, self.subject_key, self.investigator_id is not None, self.attempt,
                         self.natural, outcome(self).natural, self.target, self.difficulty, self.luck_spent,
                         self.rules.to_check_rules(), self.rules.luck_spending, self.luck_scope,
                         self.rules.luck_cap, pulp=self.rules.ruleset == PULP)


@dataclass(frozen=True)
class RollEvent:
    id: int
    roll_id: int
    actor_user_id: str
    kind: str
    old_effective: Optional[int]
    new_effective: Optional[int]
    old_level: Optional[str]
    new_level: Optional[str]
    luck_before: Optional[int]
    luck_after: Optional[int]
    created_at: str


@dataclass(frozen=True)
class LuckStatus:
    roll: Roll
    reason: Optional[str]            # i18n code when Luck cannot be spent
    options: Tuple[LuckOption, ...]
    current_luck: Optional[int]
    versus: Optional[int] = None     # the number Luck is priced against when not the target
    augmented: Optional[Tuple[int, int]] = None     # (a fifth of the skill, Cthulhu Mythos) priced against
    combined: Optional[object] = None

    @property
    def eligible(self) -> bool:
        return self.reason is None


@dataclass(frozen=True)
class SpendResult:
    roll: Roll
    option: LuckOption
    luck_before: int
    luck_after: int
    replayed: bool = False           # the same request had already been applied
    tick_withdrawn: Optional[str] = None     # the skill whose tick this roll had set, taken back


def luck_scope(plan: CheckPlan, investigator: Optional[object] = None) -> str:
    """Whose Luck a roll planned here can take (the one decision, for the roll row and for what /check
    offers to declare): "campaign" for a participant, "personal" for a hero outside any active campaign channel,
    "none" for a number or a non-participant (a Keeper's or an outsider's own hero) in a campaign channel."""
    if plan.context is not None:
        return "campaign"
    inv = investigator if investigator is not None else plan.target.investigator
    if inv is not None and plan.campaign is None:
        return "personal"
    return "none"


_COLUMNS = ("roll_id, user_id, investigator_id, investigator_name, campaign_id, channel_id, guild_id, luck_scope, "
            "subject_kind, subject_key, subject_label, target, base_value, difficulty, bonus_penalty, dice_json, "
            "natural, natural_level, rules_json, rules_version, visibility, attempt, parent_roll_id, luck_spent, "
            "effective, effective_level, state_version, created_at, updated_at, opposed_of, shown_id")


def _roll(r: sqlite3.Row, conn: Optional[sqlite3.Connection] = None) -> Roll:
    if conn is not None:
        from cocbot.pulp.roll_talents import talent_facts      # the talent rows on and around this roll
        pushed = conn.execute("SELECT min(roll_id) FROM rolls WHERE parent_roll_id=?", (int(r[0]),)).fetchone()[0]
        opposed = None
        if r[29] is not None and int(r[29]) == int(r[0]):          # the answer to an opposed roll started here
            opposed = conn.execute("SELECT roll_id FROM rolls WHERE opposed_of=? AND roll_id<>?",
                                   (int(r[0]), int(r[0]))).fetchone()
        from cocbot.rolls import combined as CR
        roll = dataclasses.replace(_roll(r), **talent_facts(conn, int(r[0])),
                                   pushed_by=None if pushed is None else int(pushed),
                                   opposed_by=None if opposed is None else int(opposed[0]),
                                   combined=CR.read(conn, int(r[0]), r[21], r[22]))
        if roll.combined:
            roll = CR.on_read(roll)
        return dataclasses.replace(roll, context=read_context(conn, roll))
    dice = json.loads(r[15])
    parent = dice.pop("thread_parent", None)
    return Roll(int(r[0]), r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9], r[10], int(r[11]), r[12], r[13],
                int(r[14]), dice, int(r[16]), level_from_name(r[17]), from_json(r[18]), r[19], r[20],
                r[21], r[22], int(r[23]), int(r[24]), level_from_name(r[25]), int(r[26]), r[27], r[28],
                opposed_of=None if r[29] is None else int(r[29]), thread_parent=parent, shown_id=r[30])


def _stored_dice(dice, readings, capped=False, raw_bp=None, other_bp=None, *, parent=None):
    data = {"candidates": dice.candidates, "tens": dice.tens_candidates, "ones": dice.ones}
    # A SAN roll has no question until the Keeper opens the form. Its immutable
    # snapshot must suffice to check the link from another channel after restart.
    if parent is not None:
        data["thread_parent"] = parent
    for key, count in (("raw_bp", raw_bp), ("other_bp", other_bp)):
        if count is not None and abs(count) > MAX_BONUS_PENALTY_DICE:
            data[key] = count
            capped = True
    if capped:
        data["capped"] = True
    natural = dice.chosen
    if readings:
        data["combined"] = readings
        natural = max(natural, readings["second"])  # migration 014, see combined.on_read
    return json.dumps(data, sort_keys=True), natural


def check_typed_dice(target, asked) -> None:
    """Check the options before cancelling or adding any dice awarded by the rules."""
    if asked and target.kind == "characteristic" and target.key == "LUCK":
        raise InvalidState(Msg("fx18w_luck_dice"))
    if asked and target.kind == "characteristic" and target.key == "SAN":
        raise InvalidState(Msg("fx17d_san_dice"))


@dataclass
class Change:
    service: object
    kind: str
    args: tuple = ()
    status: Optional[LuckStatus] = None


def may_change(roll, how):
    """Run the game's gate with the write lock held, before spending."""
    if how.kind == "luck":
        how.status = how.service._status(roll)
        return Msg(how.status.reason) if how.status.reason is not None else None
    if how.kind == "push":
        from cocbot.rolls.push import refusal
        return refusal(how.service, roll)
    if how.kind == "talent":
        return how.service.refusal(roll, *how.args)
    if how.kind == "tie":
        # The writer checked the deadline under this lock before checking the actor.
        return None if how.args[0].roll.id == roll.id else Msg("sw_d_tie_gone")
    raise ValueError(how.kind)


def read_result(tx, item, now, sides):
    from engine.table.records import Test, Result, Verdict
    svc = RollService(tx)
    if isinstance(item, Test):
        verdict = outcome(svc._get(item.id))
        return Result(item.id, item.version, verdict.passed, verdict.level.name, not verdict.passed, (), verdict)
    from cocbot.rolls.opposed import answered
    result = answered(svc, item.first)
    winner = None
    if result and result.winner:
        winner = "first" if result.winner.id == item.first else "second"
    by = result.by if result else None
    if by == "impasse":
        winner, by = "gm", "tie"
    return Verdict(item.id, item.state, item.version, item.until, sides, (), winner, by, None, result)


def _new(batch, values, *, parent=None, replaces=None, concealed=False, typed_number=None):
    (user, hero, name, campaign, channel, guild, scope, subject, key, label, target, base, difficulty,
     bp, dice, natural, level, rules, version, visibility) = values
    record = dict(investigator_name=name, guild_id=guild, luck_scope=scope, subject_key=key,
                  subject_label=label, target=target, base_value=base, difficulty=difficulty,
                  bonus_penalty=bp, dice_json=dice, natural=natural, natural_level=level, rules_json=rules,
                  visibility=visibility, effective=natural, effective_level=level,
                  local_rules=version is None)
    typed = typed_number or str(target) if subject == "numeric" else name or label
    return batch.new_test(user, hero, None if hero is not None else typed, subject, label,
                          channel, version or 0, record, campaign=campaign, parent=parent,
                          replaces=replaces, visibility="concealed" if concealed else visibility)


class RollService:
    def __init__(self, conn: sqlite3.Connection, clock: Clock = _utcnow) -> None:
        self.conn = conn
        self.clock = clock
        # Standalone callers can supply a plain SQLite connection.
        try:
            conn.execute("SELECT sheet_event(NULL,NULL,NULL,NULL) WHERE 0")
        except sqlite3.OperationalError as exc:
            if busy(exc):
                raise
            install_functions(conn)
        self.campaigns = CampaignService(conn)

    # --- recording -------------------------------------------------------------------------
    def roll_check(self, plan: CheckPlan, user_id: object, *, guild_id: Optional[object] = None,
                   channel_id: Optional[object] = None, bonus_penalty: int = 0,
                   difficulty: str = REGULAR, commit: bool = True, pick=None, rounds: bool = True,
                   also=None, capped=False, raw_bp=None, other_bp=None) -> Roll:
        """Roll the dice for ``plan`` and store the result permanently. ``commit=False``: the caller owns the
        transaction (a talent declared with the roll is paid and recorded in the same one).
        ``pick`` is the weapon picked before the roll (cocbot.combat_pick), stored with it. With ``rounds`` (a
        single attack) its round comes off a sheet gun's count here (cocbot.combat_ammo.take_round; 0 refuses).
        ``also``, a combined roll's second subject (cocbot.rolls.combined.Combined), stored with the roll."""
        if difficulty not in DIFFICULTIES:
            raise ValidationError(Msg("difficulty_invalid", modes=", ".join(DIFFICULTIES)))
        target = plan.target
        check_typed_dice(target, bonus_penalty)
        with run_set(self.conn, commit=commit) as batch:
            batch.begin()
            if also is not None:
                from cocbot.rolls import combined as CR
                dice, readings = CR.draw(bonus_penalty, also)
            else:
                dice, readings = roll_d100_bonus_penalty_candidates(bp=bonus_penalty), None
            check_rules = plan.rules.to_check_rules()
            level = roll_level(dice.chosen, target.value, difficulty, check_rules)
            inv = target.investigator
            from cocbot.combat import chainsaw_level        # a chainsaw's doubled fumble range
            level = chainsaw_level(pick, dice.chosen, threshold(int(target.value), difficulty), check_rules, level)
            scope = luck_scope(plan)
            dice_json, natural = _stored_dice(dice, readings, capped, raw_bp, other_bp, parent=thread_parent(channel_id))
            values = (str(user_id), inv.id if inv else None, inv.name if inv else None,
                      plan.campaign.id if plan.campaign else None,
                      None if channel_id is None else str(channel_id), None if guild_id is None else str(guild_id),
                      scope, target.kind, target.key,
                      target.label if not target.detail else f"{target.label} ({target.detail})", int(target.value),
                      target.base_value if target.detail == "trained" else None, difficulty,
                      int(bonus_penalty), dice_json, natural, level.name, plan.rules.to_json(),
                      plan.rules_version, "private" if plan.private else "public")
            roll_id = _new(batch, values, concealed=plan.concealed, typed_number=target.typed_number)
            if also is not None:                        # the second subject, with the roll
                CR.store(self.conn, roll_id, also)
            if pick is not None:                        # the weapon, with the roll
                from cocbot.combat_pick import check_live, store
                check_live(self.conn, inv.id if inv else None, pick)    # edited or gone: refused
                store(self.conn, roll_id, pick)
                if rounds:                              # the round, hit or miss, at the roll
                    from cocbot.combat_ammo import take_round
                    take_round(self.conn, roll_id, inv.id if inv else None, pick, target.key, dice.chosen)
            if plan.private and plan.context is not None:
                summary = (CR.history(self._get(roll_id)) if also else
                           f"#{shown_ids.shown(self.conn, roll_id)} {target.label} {target.value} ({difficulty}): {dice.chosen:02d} {level.name.lower()}")
                self.campaigns.record_roll(plan.context, summary, roll_id=roll_id, commit=False)
        if req := current.get():
            req.roll_id = roll_id
        return self._get(roll_id)  # type: ignore[return-value]

    def insert_replacement(self, batch, old: Roll, dice: D100BPCandidates, bonus_penalty: int, difficulty: str, *,
                           pushed_from: Optional[int] = None, readings=None, raw_bp=None, other_bp=None) -> int:
        """A NEW roll row copied from ``old`` (same roller, hero, subject, target, rules snapshot, visibility,
        campaign and Luck scope) with other dice or another required difficulty: a talent applied after the
        roll (the roll row itself never changes). Result and level follow from the dice as for a
        fresh roll. A private campaign roll gets the Keeper record a fresh one gets. The caller owns the
        transaction and records the talent row naming ``old``. A replacement of a pushed roll is pushed
        from the same first roll; ``pushed_from`` writes the pushed roll itself (cocbot/rolls/push.py)."""
        if difficulty not in DIFFICULTIES:
            raise ValidationError(Msg("difficulty_invalid", modes=", ".join(DIFFICULTIES)))
        level = roll_level(dice.chosen, old.target, difficulty, old.rules.to_check_rules())
        from cocbot.combat import chainsaw_level
        from cocbot.combat_pick import of_roll          # the chain's weapon
        if pushed_from is None:                         # the pick's weapon edited or gone
            from cocbot.combat_pick import check_replaced
            check_replaced(self.conn, old.investigator_id, of_roll(self.conn, old.id))
        level = chainsaw_level(of_roll(self.conn, old.id), dice.chosen, threshold(int(old.target), difficulty),
                               old.rules.to_check_rules(), level)
        parent = pushed_from if pushed_from is not None else old.parent_roll_id
        dice_json, natural = _stored_dice(dice, readings, raw_bp=raw_bp, other_bp=other_bp, parent=old.thread_parent)
        values = (old.user_id, old.investigator_id, old.investigator_name, old.campaign_id, old.channel_id,
                  old.guild_id, old.luck_scope, old.subject_kind, old.subject_key, old.subject_label, old.target,
                  old.base_value, difficulty, int(bonus_penalty), dice_json, natural, level.name,
                  old.rules.to_json(), old.rules_version, old.visibility)
        roll_id = _new(batch, values, parent=parent, replaces=old.id if pushed_from is None else None)
        from cocbot.combat_ammo import replaced_round   # a malfunction replaced by a shot fired
        replaced_round(self.conn, old, dice.chosen)
        if old.private and old.luck_scope == "campaign" and old.campaign_id is not None:
            # the same subject label as the record of the roll it replaces (the talent part and the
            # roll it replaces are shown from roll_talents when the Keeper reads the history)
            from cocbot.rolls.combined import history
            summary = (history(self._get(roll_id)) if old.combined else
                       f"#{shown_ids.shown(self.conn, roll_id)} {self._keeper_label(old)} {old.target} ({difficulty}): {dice.chosen:02d} {level.name.lower()}")
            self.campaigns.log_event(old.campaign_id, old.user_id, ek.ROLL, old.investigator_id, "roll", None,
                                summary[:200], ref_id=roll_id)
        if req := current.get():
            req.roll_id = roll_id
        return roll_id

    def _keeper_label(self, old: Roll) -> str:
        """The subject label the Keeper's record of ``old`` used (a fresh roll records the label without its detail,
        e.g. "Stealth", where the roll row says "Stealth (trained)"); the roll row's label when there is no record."""
        r = self.conn.execute(f"SELECT new_value FROM campaign_events WHERE kind='{ek.ROLL}' AND ref_id=? "
                              "ORDER BY event_id LIMIT 1", (int(old.id),)).fetchone()
        prefix, tail = f"#{old.shown} ", f" {old.target} ("
        text = str(r[0]) if r and r[0] else ""
        if text.startswith(prefix) and tail in text:
            return text[len(prefix):text.rindex(tail)]
        return old.subject_label

    # --- reading (roller only) -------------------------------------------------------------
    def with_references(self, rolls):
        """Resolve all the push, replacement and contest links on this screen in one read."""
        related = shown_ids.shown_many(self.conn, (n for r in rolls for n in (
            r.parent_roll_id, r.pushed_by, r.replaced_by, r.replaces, r.opposed_of, r.opposed_by, *r.talent_ids)
            if n is not None))
        return [dataclasses.replace(r, related=related) for r in rolls]

    def _get(self, roll_id: int, *, links=True) -> Optional[Roll]:
        r = self.conn.execute(f"SELECT {_COLUMNS} FROM rolls WHERE roll_id=?", (int(roll_id),)).fetchone()
        if not r:
            return None
        roll = _roll(r, self.conn)
        return self.with_references([roll])[0] if links else roll

    @staticmethod
    def missing():
        return NotFound(Msg("roll_not_found"))

    def get(self, user_id: object, roll_id: int, *, links=True) -> Roll:
        roll = self._get(roll_id, links=links)
        if roll is None or roll.user_id != str(user_id):
            raise self.missing()
        return roll

    def recent(self, user_id: object, limit: int = 10) -> List[Roll]:
        return self._recent(user_id, limit)

    def _recent(self, value: object, limit: int, *, by_channel=False) -> List[Roll]:
        """Internal reader. Channel-wide results belong only in local diagnostic data."""
        column = "channel_id" if by_channel else "user_id"
        rows = self.conn.execute(f"SELECT {_COLUMNS} FROM rolls WHERE {column}=? ORDER BY roll_id DESC LIMIT ?",
                                 (str(value), int(limit))).fetchall()
        return self.with_references([_roll(r, self.conn) for r in rows])

    def events(self, user_id: object, roll_id: int) -> List[RollEvent]:
        self.get(user_id, roll_id)
        rows = self.conn.execute(
            "SELECT event_id, roll_id, actor_user_id, kind, old_effective, new_effective, old_level, new_level, "
            "luck_before, luck_after, created_at FROM roll_events WHERE roll_id=? ORDER BY event_id",
            (int(roll_id),)).fetchall()
        return [RollEvent(*tuple(r)) for r in rows]

    # --- Luck --------------------------------------------------------------------------------
    def _current_luck(self, roll: Roll) -> Optional[int]:
        if roll.investigator_id is None:
            return None
        if roll.luck_scope == "campaign":
            if roll.campaign_id is None:
                return None
            return self.campaigns.participant_luck(roll.campaign_id, roll.investigator_id, roll.user_id)
        if roll.luck_scope == "personal":
            r = self.conn.execute("SELECT luck FROM investigators WHERE investigator_id=? AND owner_user_id=? "
                                  "AND status <> 'archived'", (roll.investigator_id, roll.user_id)).fetchone()
            return None if r is None else r[0]
        return None

    def _spending_allowed_now(self, roll: Roll) -> bool:
        if roll.luck_scope != "campaign":
            return roll.rules.luck_spending
        camp = self.campaigns.campaign(roll.campaign_id) if roll.campaign_id else None
        if camp is None or camp.status != "active":
            return False
        return self.campaigns.channel_rules(roll.campaign_id)[1].luck_spending

    def _is_latest(self, roll: Roll) -> bool:
        r = self.conn.execute("SELECT 1 FROM rolls WHERE user_id=? AND investigator_id IS ? AND roll_id > ? LIMIT 1",
                              (roll.user_id, roll.investigator_id, roll.id)).fetchone()
        if r is None:
            return True
        from cocbot.combat_luck import in_newest_set     # every roll of the newest set of shots
        return in_newest_set(self.conn, roll)

    def _status(self, roll: Roll) -> LuckStatus:
        luck = self._current_luck(roll)
        if recovery.forfeited(self.conn, roll.id):
            return LuckStatus(roll, "archive_ended", (), luck)
        from cocbot.rolls.improvement import developed
        if developed(self.conn, roll.id):
            return LuckStatus(roll, "fx17c_developed", (), luck)
        from cocbot.pulp.insane_failures import luck_refusal as failure_refusal
        settled = failure_refusal(self.conn, roll)
        if settled:
            return LuckStatus(roll, settled, (), luck)
        age = age_seconds(roll.created_at, self.clock())
        facts = roll.facts()
        from cocbot.pulp.roll_talents import luck_versus     # a declared part's own number (Insane language)
        versus = luck_versus(self.conn, roll.id)
        if versus is not None:
            facts = dataclasses.replace(facts, target=versus,
                                        natural_level=roll_level(roll.natural, versus, roll.difficulty, facts.rules))
        from cocbot.pulp.augment import luck_numbers    # an augmented use prices against its two numbers
        augmented = luck_numbers(self.conn, roll)
        if augmented is not None:
            from cocbot.rolls.rules import augmented_luck
            versus = None
            reason, options = augmented_luck(roll.facts(), augmented, current_luck=luck,
                                             spending_allowed_now=self._spending_allowed_now(roll),
                                             is_latest=self._is_latest(roll), age_seconds=age)
        else:
            reason, options = luck_eligibility(facts, current_luck=luck,
                                               combined=roll if roll.combined else None,
                                               spending_allowed_now=self._spending_allowed_now(roll),
                                               is_latest=self._is_latest(roll), age_seconds=age)
        if reason is None and roll.luck_scope == "personal" and playing_campaign(self.conn, roll.investigator_id):
            reason, options = "un_luck_in_campaign", []     # its Luck changes in the campaign's channels only
        if reason is None:                                   # damage rolled from it, or a volley
            from cocbot.combat import luck_refusal
            why = luck_refusal(self.conn, roll.id)
            if why is None and (roll.subject_key == "psychoanalysis" or
                                (roll.combined and roll.combined.key == "psychoanalysis")):
                from cocbot.pulp.psychoanalysis import luck_refusal as therapy_refusal
                why = therapy_refusal(self.conn, roll)
            if why is None:                                  # its Heal was given from this result
                from cocbot.pulp.judged import heal_refusal
                why = heal_refusal(self.conn, roll)
            if why is None:                                  # a judged roll, something later stands
                from cocbot.pulp.judged import later_change
                why = later_change(self.conn, roll)
            if why is None and roll.campaign_id is not None:     # a week's recovery roll, something later stands
                from cocbot.campaigns.wounds import luck_refusal as recovery_refusal
                why = recovery_refusal(self.conn, roll)
            if why is None:                                  # a psychic cost's MP changed since
                from cocbot.pulp.psychic import luck_refusal as psychic_refusal
                why = psychic_refusal(self.conn, roll)
            if why is None and roll.campaign_id is not None:     # the loss's INT roll, something later
                why = int_later(self.conn, roll)
            if why is not None:
                reason, options = why, []
        from cocbot.pulp.judged import binary_roll
        if options and binary_roll(self.conn, roll):
            # At target 1, Pulp merges all three prices into one Extreme option.
            options = [dataclasses.replace(o, difficulty="regular") for o in options if o.effective == roll.target]
            if not options:
                reason = "fx18f1_plain_luck"
        return LuckStatus(roll, reason, tuple(options), luck, versus, augmented, roll.combined)

    def luck_status(self, user_id: object, roll_id: int) -> LuckStatus:
        return self._status(self.get(user_id, roll_id))

    def spend_luck(self, user_id: object, roll_id: int, difficulty: str, *, request_id: Optional[object] = None,
                   expected_version: Optional[int] = None, expect_rev: Optional[int] = None) -> SpendResult:
        """Spend the Luck needed to reach ``difficulty`` on the caller's own roll. All or nothing."""
        with run_set(self.conn) as batch:
            result = self._spend(batch, user_id, roll_id, difficulty, request_id, expected_version, expect_rev)
        return result

    def _spend(self, batch, user_id, roll_id, difficulty, request_id, expected_version, expect_rev=None) -> SpendResult:
        roll = self.get(user_id, roll_id)
        from cocbot.campaigns.standing import require_player_roll
        require_player_roll(self.conn, roll)
        if request_id is not None:
            prior = self.conn.execute("SELECT roll_id, luck_before, luck_after FROM roll_events WHERE request_id=?",
                                      (str(request_id),)).fetchone()
            if prior is not None:
                if int(prior[0]) != roll.id:
                    raise InvalidState(Msg("roll_changed"))
                option = LuckOption(roll.difficulty, roll.luck_spent, roll.effective, outcome(roll).rolled)
                return SpendResult(roll, option, int(prior[1]), int(prior[2]), replayed=True)
        if roll.luck_scope != "campaign":     # the personal sheet: an out-of-date screen is told so first
            check_current(self.conn, roll.investigator_id, expect_rev)
        if expected_version is not None and roll.state_version != int(expected_version):
            raise InvalidState(Msg("roll_changed"))
        change = Change(self, "luck")
        why = batch.allow(roll, change, single_revision=roll.opposed_of is not None)
        if why is not None:
            raise InvalidState(why)
        status = change.status
        option = next((o for o in status.options if o.difficulty == difficulty), None)
        if option is None:
            raise InvalidState(Msg("luck_not_enough"))
        before = int(status.current_luck)  # type: ignore[arg-type]
        shown, reason = (roll.effective_level.name, option.level.name), None
        stored, first_level = option.effective, option.level
        if roll.combined is not None:       # the change is recorded, and told the History, as the verdict
            from cocbot.rolls.combined import levels, natural_numbers, summary
            stored = max(natural_numbers(roll)) - option.cost
            first_level = levels(roll, option.cost)[0]
            now = dataclasses.replace(roll, luck_spent=option.cost, effective=option.effective,
                                      effective_level=first_level)
            shown = (outcome(roll).rolled.name, outcome(now).rolled.name)
            reason = render("fx16b_luck_reason", "en", id=roll.shown, subject=summary(now),
                            level=render(f"lvl_{shown[1]}", "en"))[:200]
        after = self.adjust(batch, roll, user_id, request_id, option.cost, before, stored, first_level.name,
                            option.effective, shown, expect_rev, reason)
        from cocbot.rolls.improvement import withdraw_unearned      # Luck can cost the roll its tick
        withdrawn = withdraw_unearned(self.conn, roll.id)
        return SpendResult(self._get(roll.id), option, before, after, tick_withdrawn=withdrawn)  # type: ignore[arg-type]

    def adjust(self, batch, roll, user_id, request_id, cost, before, stored, level, effective, shown,
               expect_rev=None, reason=None):
        if roll.state_version or roll.luck_spent:
            raise InvalidState(Msg("roll_changed"))
        event = None
        if roll.luck_scope == "campaign":
            after = self.campaigns.spend_luck_in_tx(user_id, roll.campaign_id, roll.investigator_id, cost,
                                                    before, roll.id, reason=reason)
            event = self.conn.execute("SELECT event_id FROM events WHERE campaign_id=? AND kind=? AND ref=? "
                                      "ORDER BY event_id DESC LIMIT 1", (roll.campaign_id, ek.LUCK_SPEND, roll.id)
                                      ).fetchone()[0]
        else:
            touch(self.conn, roll.investigator_id, expect_rev)
            after = before - cost
            if write_resources(self.conn, roll.investigator_id, {"luck": after},
                               owner=user_id, expected_luck=before, spend=cost) != 1:
                raise InvalidState(Msg("luck_changed"))
        record = dict(luck_spent=cost, effective=stored, effective_level=level)
        payment = dict(old_effective=roll.effective, new_effective=effective, old_level=shown[0],
                       new_level=shown[1], luck_before=before, luck_after=after)
        batch.adjust(roll.id, roll.state_version + 2, record, str(user_id), "luck_spent", payment,
                     None if request_id is None else str(request_id), {"luck": (before, after)}, event=event)
        return after


__all__ = ["LuckStatus", "Roll", "RollEvent", "RollService", "SpendResult", "check_typed_dice", "luck_scope"]
