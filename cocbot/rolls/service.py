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

from cocbot.campaigns.checks import CheckPlan
from cocbot.campaigns.rules import CampaignRules, from_json
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import InvalidState, NotFound, ValidationError, check_current, playing_campaign, touch
from cocbot.i18n import Msg
from cocbot.mechanics.checks import SuccessLevel
from cocbot.mechanics.dice import D100BPCandidates, roll_d100_bonus_penalty_candidates
from cocbot.rulesets import PULP
from cocbot.rolls.rules import (
    DIFFICULTIES,
    REGULAR,
    LuckOption,
    RollFacts,
    headline_level,
    improvement_check_earned,
    level_from_name,
    luck_adjusted_level,
    luck_eligibility,
    meets,
    roll_level,
    threshold,
)

Clock = Callable[[], datetime]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _parse_ts(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)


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
    opposed_of: Optional[int] = None                # lane Po: the opposed roll this belongs to (its own id: it started it)
    opposed_by: Optional[int] = None                # lane Po: the roll that answered this opposed roll
    combined: Optional[object] = None               # batch 16 R: a combined roll's second subject (cocbot.rolls.combined)

    @property
    def met(self) -> bool:
        if self.combined is not None:               # batch 16 R: a combined roll follows its verdict
            from cocbot.rolls.combined import verdict_level
            return meets(verdict_level(self), self.difficulty)
        return meets(self.effective_level, self.difficulty)

    @property
    def headline(self) -> SuccessLevel:
        """The level the result is headed with (``headline_level``): a failure when the required level was missed."""
        if self.combined is not None:               # batch 16 R: a combined roll is headed by its verdict
            from cocbot.rolls.combined import verdict_level
            return headline_level(verdict_level(self), self.difficulty)
        return headline_level(self.effective_level, self.difficulty)

    @property
    def natural_met(self) -> bool:
        return meets(self.natural_level, self.difficulty)

    @property
    def private(self) -> bool:
        return self.visibility == "private"

    @property
    def improvement_eligible(self) -> bool:
        """Skill rolls whose *natural* result met the required difficulty; under Pulp, only
        without Luck spent (see ``improvement_check_earned``)."""
        return improvement_check_earned(self.subject_kind, self.attempt, self.natural_level, self.difficulty,
                                        self.luck_spent, self.rules.ruleset,
                                        talent_withholds=bool(self.no_improvement_talent and
                                                              (not self.combined or self.combined.declared != 2)),
                                        replaced=self.replaced_by is not None,
                                        subject_key=self.subject_key, bonus_penalty=self.bonus_penalty,
                                        on=self.rules.improvement_on)       # lane B3: the campaign's tick rule

    def facts(self) -> RollFacts:
        return RollFacts(self.subject_kind, self.subject_key, self.investigator_id is not None, self.attempt,
                         self.natural, self.natural_level, self.target, self.difficulty, self.luck_spent,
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
    versus: Optional[int] = None     # fix run FX14L, FL-7: the number Luck is priced against when not the target
    augmented: Optional[Tuple[int, int]] = None     # fix FX15C, C-5: (a fifth of the skill, Cthulhu Mythos) priced against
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
    tick_withdrawn: Optional[str] = None     # lane B3: the skill whose tick this roll had set, taken back


def luck_scope(plan: CheckPlan, investigator: Optional[object] = None) -> str:
    """Whose Luck a roll planned here can take (lane T4, W5: the one decision, for the roll row and for what /check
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
            "effective, effective_level, state_version, created_at, updated_at, opposed_of")


def _roll(r: sqlite3.Row, conn: Optional[sqlite3.Connection] = None) -> Roll:
    if conn is not None:
        from cocbot.pulp.roll_talents import talent_facts      # the talent rows on and around this roll
        pushed = conn.execute("SELECT min(roll_id) FROM rolls WHERE parent_roll_id=?", (int(r[0]),)).fetchone()[0]
        opposed = None
        if r[29] is not None and int(r[29]) == int(r[0]):          # lane Po: the answer to an opposed roll started here
            opposed = conn.execute("SELECT roll_id FROM rolls WHERE opposed_of=? AND roll_id<>?",
                                   (int(r[0]), int(r[0]))).fetchone()
        from cocbot.rolls import combined as CR
        roll = dataclasses.replace(_roll(r), **talent_facts(conn, int(r[0])),
                                   pushed_by=None if pushed is None else int(pushed),
                                   opposed_by=None if opposed is None else int(opposed[0]),
                                   combined=CR.read(conn, int(r[0]), r[21], r[22]))
        return CR.on_read(roll) if roll.combined else roll
    return Roll(int(r[0]), r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9], r[10], int(r[11]), r[12], r[13],
                int(r[14]), json.loads(r[15]), int(r[16]), level_from_name(r[17]), from_json(r[18]), r[19], r[20],
                r[21], r[22], int(r[23]), int(r[24]), level_from_name(r[25]), int(r[26]), r[27], r[28],
                opposed_of=None if r[29] is None else int(r[29]))


def _stored_dice(dice, readings, capped=False, raw_bp=None, other_bp=None):
    data = {"candidates": dice.candidates, "tens": dice.tens_candidates, "ones": dice.ones}
    from cocbot.mechanics.dice import MAX_BONUS_PENALTY_DICE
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


class RollService:
    def __init__(self, conn: sqlite3.Connection, clock: Clock = _utcnow) -> None:
        self.conn = conn
        self.clock = clock
        self.campaigns = CampaignService(conn)

    # --- recording -------------------------------------------------------------------------
    def roll_check(self, plan: CheckPlan, user_id: object, *, guild_id: Optional[object] = None,
                   channel_id: Optional[object] = None, bonus_penalty: int = 0,
                   difficulty: str = REGULAR, commit: bool = True, pick=None, rounds: bool = True,
                   also=None, capped=False, raw_bp=None, other_bp=None) -> Roll:
        """Roll the dice for ``plan`` and store the result permanently. ``commit=False``: the caller owns the
        transaction (a talent declared with the roll is paid and recorded in the same one, lane T2). Batch 15, lane W:
        ``pick`` is the weapon picked before the roll (cocbot.combat_pick), stored with it. Lane A: with ``rounds`` (a
        single attack) its round comes off a sheet gun's count here (cocbot.combat_ammo.take_round; 0 refuses). Batch 16
        R: ``also``, a combined roll's second subject (cocbot.rolls.combined.Combined), stored with the roll."""
        if difficulty not in DIFFICULTIES:
            raise ValidationError(Msg("difficulty_invalid", modes=", ".join(DIFFICULTIES)))
        target = plan.target
        check_typed_dice(target, bonus_penalty)
        if also is not None:
            from cocbot.rolls import combined as CR
            dice, readings = CR.draw(bonus_penalty, also)
        else:
            dice, readings = roll_d100_bonus_penalty_candidates(bp=bonus_penalty), None
        check_rules = plan.rules.to_check_rules()
        level = roll_level(dice.chosen, target.value, difficulty, check_rules)
        inv = target.investigator
        from cocbot.combat import chainsaw_level        # closing sweep C, C-9: a chainsaw's doubled fumble range
        level = chainsaw_level(pick, dice.chosen, threshold(int(target.value), difficulty), check_rules, level)
        scope = luck_scope(plan)
        dice_json, natural = _stored_dice(dice, readings, capped, raw_bp, other_bp)
        values = (str(user_id), inv.id if inv else None, inv.name if inv else None,
                  plan.campaign.id if plan.campaign else None,
                  None if channel_id is None else str(channel_id), None if guild_id is None else str(guild_id),
                  scope, target.kind, target.key,
                  target.label if not target.detail else f"{target.label} ({target.detail})", int(target.value),
                  target.base_value if target.detail == "trained" else None, difficulty,
                  int(bonus_penalty), dice_json, natural, level.name, plan.rules.to_json(),
                  plan.rules_version, "private" if plan.private else "public", natural, level.name)
        try:
            cur = self.conn.execute(
                "INSERT INTO rolls (user_id, investigator_id, investigator_name, campaign_id, channel_id, guild_id, "
                "luck_scope, subject_kind, subject_key, subject_label, target, base_value, difficulty, "
                "bonus_penalty, dice_json, natural, natural_level, rules_json, rules_version, visibility, "
                "effective, effective_level) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", values)
            roll_id = int(cur.lastrowid)
            if also is not None:                        # batch 16 R: the second subject, with the roll
                CR.store(self.conn, roll_id, also)
            if pick is not None:                        # batch 15, lane W: the weapon, with the roll
                from cocbot.combat_pick import check_live, store
                check_live(self.conn, inv.id if inv else None, pick)    # fix run FX15W, W-2: edited or gone: refused
                store(self.conn, roll_id, pick)
                if rounds:                              # batch 15, lane A: the round, hit or miss, at the roll
                    from cocbot.combat_ammo import take_round
                    take_round(self.conn, roll_id, inv.id if inv else None, pick, target.key, dice.chosen)
            if plan.private and plan.context is not None:
                summary = (CR.history(self._get(roll_id)) if also else
                           f"#{roll_id} {target.label} {target.value} ({difficulty}): {dice.chosen:02d} {level.name.lower()}")
                self.campaigns.record_roll(plan.context, summary, roll_id=roll_id, commit=False)
            if commit:
                self.conn.commit()
        except Exception:
            if commit:
                self.conn.rollback()
            raise
        return self._get(roll_id)  # type: ignore[return-value]

    def insert_replacement(self, old: Roll, dice: D100BPCandidates, bonus_penalty: int, difficulty: str, *,
                           pushed_from: Optional[int] = None, readings=None, raw_bp=None, other_bp=None) -> int:
        """A NEW roll row copied from ``old`` (same roller, hero, subject, target, rules snapshot, visibility,
        campaign and Luck scope) with other dice or another required difficulty: a talent applied after the
        roll (lane T2, U4; the roll row itself never changes). Result and level follow from the dice as for a
        fresh roll. A private campaign roll gets the Keeper record a fresh one gets. The caller owns the
        transaction and records the talent row naming ``old``. Lane Pp: a replacement of a pushed roll is pushed
        from the same first roll; ``pushed_from`` writes the pushed roll itself (cocbot/rolls/push.py)."""
        if difficulty not in DIFFICULTIES:
            raise ValidationError(Msg("difficulty_invalid", modes=", ".join(DIFFICULTIES)))
        level = roll_level(dice.chosen, old.target, difficulty, old.rules.to_check_rules())
        from cocbot.combat import chainsaw_level        # closing sweep C, C-9
        from cocbot.combat_pick import of_roll          # batch 15, lane W: the chain's weapon
        if pushed_from is None:                         # fix run FX15Y, Y-2: the pick's weapon edited or gone
            from cocbot.combat_pick import check_replaced
            check_replaced(self.conn, old.investigator_id, of_roll(self.conn, old.id))
        level = chainsaw_level(of_roll(self.conn, old.id), dice.chosen, threshold(int(old.target), difficulty),
                               old.rules.to_check_rules(), level)
        parent = pushed_from if pushed_from is not None else old.parent_roll_id
        dice_json, natural = _stored_dice(dice, readings, raw_bp=raw_bp, other_bp=other_bp)
        cur = self.conn.execute(
            "INSERT INTO rolls (user_id, investigator_id, investigator_name, campaign_id, channel_id, guild_id, "
            "luck_scope, subject_kind, subject_key, subject_label, target, base_value, difficulty, "
            "bonus_penalty, dice_json, natural, natural_level, rules_json, rules_version, visibility, "
            "effective, effective_level, attempt, parent_roll_id) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (old.user_id, old.investigator_id, old.investigator_name, old.campaign_id, old.channel_id,
             old.guild_id, old.luck_scope, old.subject_kind, old.subject_key, old.subject_label, old.target,
             old.base_value, difficulty, int(bonus_penalty), dice_json, natural, level.name, old.rules.to_json(),
             old.rules_version, old.visibility, natural, level.name, "original" if parent is None else "pushed",
             parent))
        roll_id = int(cur.lastrowid)
        from cocbot.combat_ammo import replaced_round   # fix run FX15W, W-3: a malfunction replaced by a shot fired
        replaced_round(self.conn, old, dice.chosen)
        if old.private and old.luck_scope == "campaign" and old.campaign_id is not None:
            # lane T4, W10: the same subject label as the record of the roll it replaces (the talent part and the
            # roll it replaces are shown from roll_talents when the Keeper reads the history)
            from cocbot.rolls.combined import history
            summary = (history(self._get(roll_id)) if old.combined else
                       f"#{roll_id} {self._keeper_label(old)} {old.target} ({difficulty}): {dice.chosen:02d} {level.name.lower()}")
            self.campaigns._log(old.campaign_id, old.user_id, "roll", old.investigator_id, "roll", None,
                                summary[:200], ref_id=roll_id)
        return roll_id

    def _keeper_label(self, old: Roll) -> str:
        """The subject label the Keeper's record of ``old`` used (a fresh roll records the label without its detail,
        e.g. "Stealth", where the roll row says "Stealth (trained)"); the roll row's label when there is no record."""
        r = self.conn.execute("SELECT new_value FROM campaign_events WHERE kind='roll' AND ref_id=? "
                              "ORDER BY event_id LIMIT 1", (int(old.id),)).fetchone()
        prefix, tail = f"#{old.id} ", f" {old.target} ("
        text = str(r[0]) if r and r[0] else ""
        if text.startswith(prefix) and tail in text:
            return text[len(prefix):text.rindex(tail)]
        return old.subject_label

    # --- reading (roller only) -------------------------------------------------------------
    def _get(self, roll_id: int) -> Optional[Roll]:
        r = self.conn.execute(f"SELECT {_COLUMNS} FROM rolls WHERE roll_id=?", (int(roll_id),)).fetchone()
        return _roll(r, self.conn) if r else None

    def get(self, user_id: object, roll_id: int) -> Roll:
        roll = self._get(roll_id)
        if roll is None or roll.user_id != str(user_id):
            raise NotFound(Msg("roll_not_found"))
        return roll

    def recent(self, user_id: object, limit: int = 10) -> List[Roll]:
        rows = self.conn.execute(f"SELECT {_COLUMNS} FROM rolls WHERE user_id=? ORDER BY roll_id DESC LIMIT ?",
                                 (str(user_id), int(limit))).fetchall()
        return [_roll(r, self.conn) for r in rows]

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
        camp = self.campaigns._campaign(roll.campaign_id) if roll.campaign_id else None
        if camp is None or camp.status != "active":
            return False
        return self.campaigns.channel_rules(roll.campaign_id)[1].luck_spending

    def _is_latest(self, roll: Roll) -> bool:
        r = self.conn.execute("SELECT 1 FROM rolls WHERE user_id=? AND investigator_id IS ? AND roll_id > ? LIMIT 1",
                              (roll.user_id, roll.investigator_id, roll.id)).fetchone()
        if r is None:
            return True
        from cocbot.combat_luck import in_newest_set     # batch 15, lane L: every roll of the newest set of shots
        return in_newest_set(self.conn, roll)

    def _status(self, roll: Roll) -> LuckStatus:
        luck = self._current_luck(roll)
        from cocbot.rolls.improvement import developed
        if developed(self.conn, roll.id):
            return LuckStatus(roll, "fx17c_developed", (), luck)
        from cocbot.pulp.insane_failures import luck_refusal as failure_refusal
        settled = failure_refusal(self.conn, roll)
        if settled:
            return LuckStatus(roll, settled, (), luck)
        age = (self.clock() - _parse_ts(roll.created_at)).total_seconds()
        facts = roll.facts()
        from cocbot.pulp.roll_talents import luck_versus     # B14 L-6: a declared part's own number (Insane language)
        versus = luck_versus(self.conn, roll.id)
        if versus is not None:
            from cocbot.rolls.rules import roll_level
            facts = dataclasses.replace(facts, target=versus,
                                        natural_level=roll_level(roll.natural, versus, roll.difficulty, facts.rules))
        from cocbot.pulp.augment import luck_numbers    # fix FX15C, C-5: an augmented use prices against its two numbers
        augmented = luck_numbers(self.conn, roll)
        if roll.combined is not None:
            from cocbot.rolls.combined import natural_verdict
            facts = dataclasses.replace(facts, natural_level=natural_verdict(roll))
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
        if reason is None:                                   # lane CB: damage rolled from it, or a volley
            from cocbot.combat import luck_refusal
            why = luck_refusal(self.conn, roll.id)
            if why is None and roll.subject_key == "psychoanalysis":
                from cocbot.pulp.psychoanalysis import luck_refusal as therapy_refusal
                why = therapy_refusal(self.conn, roll)
            if why is None:                                  # sweep W, W7: its Heal was given from this result
                from cocbot.pulp.judged import heal_refusal
                why = heal_refusal(self.conn, roll)
            if why is None:                                  # fix run FX12A, A-1: a judged roll, something later stands
                from cocbot.pulp.judged import later_change
                why = later_change(self.conn, roll)
            if why is None and roll.campaign_id is not None:     # B14 L-2: a week's recovery roll, something later stands
                from cocbot.campaigns.wounds import luck_refusal as recovery_refusal
                why = recovery_refusal(self.conn, roll)
            if why is None:                                  # fix run FX14L, FL-5: a psychic cost's MP changed since
                from cocbot.pulp.psychic import luck_refusal as psychic_refusal
                why = psychic_refusal(self.conn, roll)
            if why is None and roll.campaign_id is not None:     # batch 16 S-10: the loss's INT roll, something later
                from cocbot.campaigns.sanity_day import int_later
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
        if self.conn.in_transaction:
            self.conn.commit()
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            result = self._spend(user_id, roll_id, difficulty, request_id, expected_version, expect_rev)
        except Exception:
            self.conn.rollback()
            raise
        self.conn.commit()
        return result

    def _spend(self, user_id, roll_id, difficulty, request_id, expected_version, expect_rev=None) -> SpendResult:
        roll = self.get(user_id, roll_id)
        from cocbot.campaigns.standing import require_roll  # fix run FX13X, X-1: an ended campaign, a hero gone
        require_roll(self.conn, roll)
        if request_id is not None:
            prior = self.conn.execute("SELECT roll_id, luck_before, luck_after FROM roll_events WHERE request_id=?",
                                      (str(request_id),)).fetchone()
            if prior is not None:
                if int(prior[0]) != roll.id:
                    raise InvalidState(Msg("roll_changed"))
                from cocbot.rolls.combined import shown_level
                option = LuckOption(roll.difficulty, roll.luck_spent, roll.effective, shown_level(roll))
                return SpendResult(roll, option, int(prior[1]), int(prior[2]), replayed=True)
        if roll.luck_scope != "campaign":     # the personal sheet: an out-of-date screen is told so first
            check_current(self.conn, roll.investigator_id, expect_rev)
        if expected_version is not None and roll.state_version != int(expected_version):
            raise InvalidState(Msg("roll_changed"))
        status = self._status(roll)
        if status.reason is not None:
            raise InvalidState(Msg(status.reason))
        option = next((o for o in status.options if o.difficulty == difficulty), None)
        if option is None:
            raise InvalidState(Msg("luck_not_enough"))
        before = int(status.current_luck)  # type: ignore[arg-type]
        shown, reason = (roll.effective_level.name, option.level.name), None
        stored, first_level = option.effective, option.level
        if roll.combined is not None:       # fix FX16 B-4: the change is recorded, and told the History, as the verdict
            from cocbot.rolls.combined import levels, natural_numbers, summary, verdict_level
            from cocbot.i18n import render
            stored = max(natural_numbers(roll)) - option.cost
            first_level = levels(roll, option.cost)[0]
            now = dataclasses.replace(roll, luck_spent=option.cost, effective=option.effective,
                                      effective_level=first_level)
            shown = (verdict_level(roll).name, verdict_level(now).name)
            reason = render("fx16b_luck_reason", "en", id=roll.id, subject=summary(now),
                            level=render(f"lvl_{shown[1]}", "en"))[:200]
        if roll.luck_scope != "campaign":
            touch(self.conn, roll.investigator_id, expect_rev)    # the personal sheet's Luck changes
        cur = self.conn.execute(
            "UPDATE rolls SET luck_spent=?, effective=?, effective_level=?, state_version=state_version+1, "
            "updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE roll_id=? AND state_version=? AND luck_spent=0",
            (option.cost, stored, first_level.name, roll.id, roll.state_version))
        if cur.rowcount != 1:
            raise InvalidState(Msg("roll_changed"))
        if roll.luck_scope == "campaign":
            after = self.campaigns.spend_luck_in_tx(user_id, roll.campaign_id, roll.investigator_id, option.cost,
                                                    before, roll.id, reason=reason)
        else:
            cur = self.conn.execute(
                "UPDATE investigators SET luck=luck-?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                "WHERE investigator_id=? AND owner_user_id=? AND luck=? AND luck>=? AND status <> 'archived'",
                (option.cost, roll.investigator_id, str(user_id), before, option.cost))
            if cur.rowcount != 1:
                raise InvalidState(Msg("luck_changed"))
            after = before - option.cost
        self.conn.execute(
            "INSERT INTO roll_events (roll_id, actor_user_id, kind, old_effective, new_effective, old_level, "
            "new_level, luck_before, luck_after, request_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (roll.id, str(user_id), "luck_spent", roll.effective, option.effective, shown[0],
             shown[1], before, after, None if request_id is None else str(request_id)))
        from cocbot.rolls.improvement import withdraw_unearned      # lane B3: Luck can cost the roll its tick
        withdrawn = withdraw_unearned(self.conn, roll.id)
        return SpendResult(self._get(roll.id), option, before, after, tick_withdrawn=withdrawn)  # type: ignore[arg-type]


__all__ = ["LuckStatus", "Roll", "RollEvent", "RollService", "SpendResult", "check_typed_dice", "luck_adjusted_level", "luck_scope",
           "threshold"]
