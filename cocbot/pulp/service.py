"""Pulp hero creation (archetype, talents) and the Pulp Luck actions at the table.

No Discord code: every method takes plain values and returns a dataclass; user-facing
errors are ``CharacterError`` subclasses carrying ``Msg`` codes. Rules basis: docs/PULP.md
(items cited per method); the pure rules are in ``cocbot.pulp.rules``.

Actions resolve the hero exactly as /check does (``CampaignService.context``): a campaign
participant acts on its investigator's Luck and hit points under the campaign's rule profile,
logged in the campaign history; anyone else acts on their active investigator under that hero's
own ruleset, but not from a campaign channel (refused there), and not while that investigator
plays in a campaign (refused outside its channels). Each
action is one transaction, writes one ``pulp_events`` row (and, in a campaign, audited
``campaign_events`` rows), and is idempotent on ``request_id``.
"""
from __future__ import annotations

import dataclasses
import json
import sqlite3
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from cocbot.campaigns.rules import CampaignRules, standalone_profile
from cocbot.campaigns.service import CampaignContext, CampaignService, Forbidden
from cocbot.characters.models import STATUS_DRAFT, Investigator
from cocbot.characters.service import (InvalidState, InvestigatorService, NotFound, ValidationError, check_current,
                                       refuse_if_playing, touch)
from cocbot.db import repo_investigators as repo
from cocbot.i18n import Msg
from cocbot.db.repo_skill_defs import skill_display_names
from cocbot.occupations.service import (CreationService, archetype_skill_keys, load_archetype_points,
                                       sync_allocated_skills)
from cocbot.pulp import data
from cocbot.pulp import rules as R
from cocbot.rulesets import PULP

TALENT_KINDS = ("pulp", "insane")
# Which sources each kind of talent may come from (investigator_talents CHECK lists the values).
_SOURCES = {"pulp": ("creation", "award"), "insane": ("insanity",)}
CAMPAIGN_REQUEST_SEP = "#"     # recover_luck_campaign stores request_id + "#" + investigator id per row
CAMPAIGN_RECOVERY_KIND = "recover_luck_campaign"   # the campaign-level row of one recovery request
RECOVERY_REPEAT_HOURS = 12      # lane Lk: a recovery this recent asks before it runs again
CHOICE_TEXT_MAX = 60           # lane Hc: a talent's free-text choice (Gadget, Animal Companion)


# --- results -------------------------------------------------------------------------------------

@dataclass(frozen=True)
class ArchetypeResult:
    investigator: Investigator
    archetype_key: Optional[str]
    core: Optional[str]
    dropped: Tuple[Tuple[str, int], ...]      # (skill, archetype points) removed by the change
    # FX1: the core value present is not a core roll (the core was set or moved over filled
    # characteristics); core_reroll lists what InvestigatorService.reroll_core would roll (the new
    # core, then the old core when it moved and has a value), previous_core is the old core when it moved.
    core_unrolled: bool = False
    core_reroll: Tuple[str, ...] = ()
    previous_core: Optional[str] = None


@dataclass(frozen=True)
class TalentsResult:
    investigator: Investigator
    talents: Tuple[str, ...]                  # the hero's creation talents now, in order
    problems: Tuple[Msg, ...]                 # block finishing (too few, a required talent missing)
    warnings: Tuple[Msg, ...]


@dataclass(frozen=True)
class TalentChange:
    investigator: Investigator
    talent_key: str
    kind: str
    source: str
    added: bool
    skill_changes: Tuple[Tuple[str, int, int], ...]   # (skill, before, after) from a starting_skill effect
    campaigns: Tuple[int, ...] = ()           # CX6: campaigns whose history got an event for the change
    san_before: Optional[int] = None          # T2e: the sheet's current SAN before and after the change, as the
    san_after: Optional[int] = None           # sheet shows it (Investigator.san: capped, POW when never edited;
    san_max: Optional[int] = None             # adding Mythos Knowledge may lower it to the new maximum; lane T3, V1)
    hardened: bool = False


@dataclass(frozen=True)
class PulpActionResult:
    """Every number the UI shows for one action (2.2-2.6, 2.9)."""
    kind: str
    investigator_id: int
    investigator_name: str
    campaign_id: Optional[int]
    luck_before: int
    luck_after: int
    luck_cost: int                            # Luck spent (0 for a recovery)
    hp_before: Optional[int] = None
    hp_after: Optional[int] = None
    hp_max: Optional[int] = None
    dice: Tuple[int, ...] = ()                # healing dice (scratch 1D6, avoid_death 1D6)
    heal: int = 0                             # hit points actually regained (after the maximum)
    sanity_loss: Optional[int] = None         # halve_sanity: the loss as stated
    sanity_loss_after: Optional[int] = None   # the loss that remains (lane Rs2: the bot subtracts it from SAN)
    san_before: Optional[int] = None          # halve_sanity (lane Rs2): SAN before and after; None on older events
    san_after: Optional[int] = None
    halved: bool = False
    resilient_points: int = 0
    round_number: Optional[int] = None
    next_round_cost: Optional[int] = None     # stay_conscious: Luck for the next round (1, 2, 4...; FX7)
    heal_kind: Optional[str] = None           # heal: first_aid, medicine or natural (2.15)
    heal_amount: int = 0                      # heal: hit points the healing gives (before the maximum)
    quick_healer: bool = False                # heal: the hero's Quick Healer talent counted
    talents_suspended: bool = False           # lane Am: Quick Healer (heal) or Lucky (recovery) held, not counted
    medicine_success: bool = False            # heal: natural healing with a successful daily Medicine roll
    medicine_already_given: bool = False
    medicine_treated_today: bool = False
    applied: Optional[bool] = None            # heal: True when the HP were written (False only on events before lane Rs2)
    talent_key: Optional[str] = None
    talent_roll: Optional[int] = None         # fx13c: Heavy Hitter: the attack roll the payment belongs to
    recovery_roll: Optional[int] = None       # recover_luck: the 1D100
    recovery_beat_luck: Optional[bool] = None
    recovery_dice: Tuple[int, ...] = ()
    lucky_die: Optional[int] = None
    luck_gain: int = 0                        # rolled gain (before the 99 limit)
    recovery_rule: Optional[str] = None       # recover_luck (lane Lk): "coc7e" for the standard 7e roll; None: Pulp
    private: bool = False                     # stored in detail_json; True only on actions made before lane Kv (CX7)
    event_id: int = 0
    replayed: bool = False
    states: Tuple = ()                        # lane S1: states the HP change removed (not stored; empty on a replay)
    hardened_half: Optional[int] = None       # loss after Mythos Hardened, before Resilient


@dataclass(frozen=True)
class CampaignRecovery:
    campaign_id: int
    results: Tuple[PulpActionResult, ...]
    skipped: Tuple[int, ...]                  # active participants with no Luck value
    replayed: bool = False


@dataclass(frozen=True)
class PulpExpectation:
    """DX1: what a confirmation showed (from its ``PulpPreview``): the hero, the campaign or None, the
    Luck before and the Luck cost. An action given one refuses (``pulp_changed``), before writing
    anything, when what it resolves differs in any of them."""
    investigator_id: int
    campaign_id: Optional[int]
    luck: int
    cost: int
    target_roll: Optional[int] = None         # fx13c: Heavy Hitter: the attack the prompt named
    hardened_half: Optional[int] = None


@dataclass(frozen=True)
class ActingHero:
    """Which hero a table action acts on here (``PulpService.acting_hero``)."""
    inv: Investigator                         # campaign view inside a campaign
    ctx: Optional[CampaignContext]
    rules: CampaignRules


_Hero = ActingHero


@dataclass(frozen=True)
class PulpPreview:
    """What a Luck action would do, computed by the same terms the action uses, without rolling
    dice or writing anything (``PulpService.preview``). The action decides again when it runs."""
    kind: str
    investigator_id: int
    investigator_name: str
    campaign_id: Optional[int]
    campaign_name: Optional[str]
    luck: int
    cost: int                                 # Luck the action takes (avoid_death: all of it)
    luck_after: int
    hp: Optional[int] = None                  # scratch, avoid_death: hit points now and maximum
    hp_max: Optional[int] = None
    luck_min: Optional[int] = None            # avoid_death: Luck needed
    heal_bonus: Optional[int] = None          # avoid_death: the +1 on 1D6+1
    sanity_loss: Optional[int] = None         # halve_sanity: the loss as stated
    halve_cost: int = 0                       # halve_sanity: Luck for halving (0 when halving is off)
    sanity_half: Optional[int] = None         # halve_sanity: the loss after halving (before Resilient)
    sanity_loss_after: Optional[int] = None   # halve_sanity: the loss the Keeper applies
    halved: bool = False
    halve_allowed: bool = True                # halve_sanity: False when the campaign turns halving off
    resilient_points: int = 0
    round_number: Optional[int] = None        # stay_conscious
    round_costs: Tuple[int, ...] = ()         # stay_conscious: costs of rounds 1..max(round, 3)
    next_round_cost: Optional[int] = None
    talent_key: Optional[str] = None          # talent_spend
    talent_roll: Optional[int] = None         # fx13c: Heavy Hitter: the attack it goes to, its skill and its roll
    talent_roll_subject: Optional[str] = None
    talent_roll_natural: Optional[int] = None
    san_before: Optional[int] = None          # halve_sanity (lane Rs2): SAN now and after the remaining loss
    san_after: Optional[int] = None
    held_states: Optional[Tuple[str, ...]] = None   # avoid_death in a campaign (lane S1): the bot's states held now
    warnings: Tuple[Msg, ...] = ()            # lane Wn: what the spend buys nothing for, as far as the bot knows
    hardened_half: Optional[int] = None

    def expected(self) -> PulpExpectation:
        """DX1: the expectation a confirmation of this preview carries to its action."""
        return PulpExpectation(self.investigator_id, self.campaign_id, self.luck, self.cost, self.talent_roll,
                               self.hardened_half)


class SanityBout(InvalidState):
    """A confirmed /pulp sanity spend needs the Keeper's answer before either resource changes."""
    def __init__(self, hero, bout, loss):
        super().__init__(Msg("fx13z_bout_question", name=hero.inv.name, bout=bout[1], typed=loss))
        self.campaign_id, self.investigator_id = hero.ctx.campaign.id, hero.inv.id
        self.name, self.bout, self.loss = hero.inv.name, bout, loss


_DETAIL_FIELDS = [f.name for f in dataclasses.fields(PulpActionResult)
                  if f.name not in ("event_id", "replayed", "states")]


def _result_from_row(row: sqlite3.Row, replayed: bool) -> PulpActionResult:
    detail = json.loads(row["detail_json"])
    for k in ("dice", "recovery_dice"):
        detail[k] = tuple(detail.get(k, ()))
    return PulpActionResult(**{k: detail[k] for k in _DETAIL_FIELDS if k in detail},
                            event_id=int(row["event_id"]), replayed=replayed)


def refuse_heal_marks(conn, hero, kind: str) -> None:
    """Sweep W, W3 (Pulp Cthulhu pp. 66-67): in a Pulp campaign, healing a hero marked Dead is refused (Avoiding
    Certain Death is the only way back), and so are Medicine and natural healing for a hero marked Dying: only a First
    Aid success stabilises them, and the rest follows it. It's Only a Scratch on a dying hero is the Keeper's call
    (p. 61): its confirmation says so (cocbot.pulp.spend_warnings), it is not refused."""
    if hero.ctx is None or hero.rules.ruleset != PULP:
        return
    from cocbot.pulp.states import DEAD, DYING, held
    h = held(conn, hero.ctx.campaign.id, hero.inv.id)
    if DEAD in h:
        raise InvalidState(Msg("sw_w_heal_dead", name=hero.inv.name))
    if DYING in h and kind in ("medicine", "natural"):
        raise InvalidState(Msg(f"sw_w_heal_dying_{kind}", name=hero.inv.name))
    if kind == "medicine":      # fix run FXCLS, S-2: the treatment is once until the next hit (one count with Heal)
        from cocbot.pulp.judged import medicine_heals
        heals = medicine_heals(conn, hero.ctx.campaign.id, hero.inv.id)
        if heals:
            first = heals[0]
            raise InvalidState(Msg("fxcls_med_pulp_heal_treated", name=hero.inv.name, source=first.source))


class PulpService:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.investigators = InvestigatorService(conn)
        self.campaigns = CampaignService(conn)

    # =============================================================================================
    # creation
    # =============================================================================================
    def _pulp(self, actor_id: object, investigator_id: int, draft: bool) -> Investigator:
        inv = self.investigators.get(actor_id, investigator_id, include_archived=False)
        if draft and inv.status != STATUS_DRAFT:
            raise InvalidState(Msg("not_draft"))
        if not inv.is_pulp:
            raise InvalidState(Msg("pulp_only"))
        return inv

    def _finish(self, actor_id: object, inv: Investigator, *, commit=True) -> Investigator:
        """Re-sync allocation-backed skills, lower stored SAN above the new maximum, commit."""
        fresh = self.investigators.get(actor_id, inv.id)
        sync_allocated_skills(self.conn, fresh)
        fresh = self.investigators.get(actor_id, inv.id)
        san_max = fresh.derived().san_max
        if fresh.san_current is not None and san_max is not None and fresh.san_current > san_max:
            repo.update(self.conn, inv.id, {"san_current": san_max})
        from cocbot.specializations import drop_unused
        drop_unused(self.conn)                 # a specialization whose last points went (docs/PULP.md)
        if commit:
            self.conn.commit()
        return self.investigators.get(actor_id, inv.id)

    def _drop_archetype_points(self, inv: Investigator, keep: Sequence[str]) -> Tuple[Tuple[str, int], ...]:
        dropped = tuple((k, v) for k, v in sorted(load_archetype_points(self.conn, inv.id).items()) if k not in keep)
        for k, _ in dropped:
            self.conn.execute("UPDATE investigator_skill_points SET archetype_points=0 WHERE investigator_id=? "
                              "AND skill_key=?", (inv.id, k))
        self.conn.execute("DELETE FROM investigator_skill_points WHERE investigator_id=? AND occupation_points=0 "
                          "AND interest_points=0 AND archetype_points=0 AND package_points=0", (inv.id,))
        return dropped

    def set_archetype(self, actor_id: object, investigator_id: int, archetype_key: str,
                      core: Optional[str] = None, expect_rev: Optional[int] = None) -> ArchetypeResult:
        """docs/PULP.md 1.2, 1.3: choose the archetype and its core characteristic (draft Pulp heroes).

        ``core`` must be one of the archetype's options and may be left out only when there is
        exactly one. Archetype points on skills the new archetype does not list are removed and
        reported in ``dropped``. The core characteristic is used when characteristics are rolled.
        """
        self.investigators.check_current(actor_id, investigator_id, expect_rev)    # first: out of date before anything
        inv = self._pulp(actor_id, investigator_id, draft=True)
        arch = data.archetype(str(archetype_key or "").strip().lower())
        if arch is None:
            raise ValidationError(Msg("archetype_unknown", key=str(archetype_key)))
        options = " / ".join(arch.core)
        if core is None or not str(core).strip():
            if len(arch.core) != 1:
                raise ValidationError(Msg("archetype_core_required", options=options))
            chosen = arch.core[0]
        else:
            chosen = str(core).strip().upper()
            if chosen not in arch.core:
                raise ValidationError(Msg("archetype_core_invalid", core=chosen, options=options))
        old_core = inv.core_characteristic
        moved = chosen != old_core
        reroll = tuple(k for k in (chosen, old_core) if moved and k and inv.characteristics.get(k) is not None)
        changes: Dict[str, object] = {"archetype_key": arch.key, "core_characteristic": chosen}
        if moved:
            # CX12: a core chosen or moved over a filled value was not rolled as the core (docs/PULP.md 1.3);
            # the same core keeps its flag.
            changes["core_pending"] = 1 if inv.characteristics.get(chosen) is not None else 0
        try:
            touch(self.conn, inv.id, expect_rev)
            # the skills the new archetype allows, by the one definition (its specializations included)
            keep = archetype_skill_keys(self.conn, dataclasses.replace(inv, archetype_key=arch.key))
            dropped = self._drop_archetype_points(inv, keep)
            repo.update(self.conn, inv.id, changes)
            fresh = self._finish(actor_id, inv)
        except Exception:                     # the revision too: nothing is kept (touch)
            self.conn.rollback()
            raise
        return ArchetypeResult(fresh, arch.key, chosen, dropped,
                               core_unrolled=moved and inv.characteristics.get(chosen) is not None,
                               core_reroll=reroll, previous_core=old_core if moved else None)

    def clear_archetype(self, actor_id: object, investigator_id: int,
                        expect_rev: Optional[int] = None) -> ArchetypeResult:
        """Remove the archetype and core characteristic; all archetype points go with them."""
        self.investigators.check_current(actor_id, investigator_id, expect_rev)    # first: out of date before anything
        inv = self._pulp(actor_id, investigator_id, draft=True)
        try:
            touch(self.conn, inv.id, expect_rev)
            dropped = self._drop_archetype_points(inv, ())
            repo.update(self.conn, inv.id, {"archetype_key": None, "core_characteristic": None, "core_pending": 0})
            fresh = self._finish(actor_id, inv)
        except Exception:                     # the revision too: nothing is kept (touch)
            self.conn.rollback()
            raise
        return ArchetypeResult(fresh, None, None, dropped)

    # --- talents ---------------------------------------------------------------------------------
    def set_creation_talents(self, actor_id: object, investigator_id: int, talent_keys: Sequence[str],
                             allowed: Optional[int] = None, expect_rev: Optional[int] = None) -> TalentsResult:
        """docs/PULP.md 1.8, 1.9, 1.20: the hero's creation talents become exactly ``talent_keys``.
        ``allowed`` None (the default) is the hero's own setting (``Investigator.creation_talents``,
        set with ``InvestigatorService.set_talents_allowed``); a number overrides it for this call.
        A newly chosen talent with a starting skill (Mythos Knowledge) is refused while that skill
        has an unreconciled hand-entered value (``reconcile_first``).

        Rejects (nothing saved) more than ``allowed`` (lane Ha2: unless the set adds nothing to the creation
        talents held, a pure removal, which is always accepted), unknown keys, duplicates and a talent the
        hero already has from another source. Fewer than ``allowed`` and a missing required
        talent are returned as ``problems`` (they block finishing, not saving).
        """
        self.investigators.check_current(actor_id, investigator_id, expect_rev)    # first: out of date before anything
        inv = self._pulp(actor_id, investigator_id, draft=True)
        bound = False
        if allowed is None:          # lane Ha: the campaign's number when it decides it, else the hero's own setting
            from cocbot.campaigns.creation import talents_bound, talents_in_force
            allowed = talents_in_force(self.conn, inv)
            bound = talents_bound(self.conn, inv)          # sweep O
        allowed = int(allowed)
        keys = [str(k).strip().lower() for k in talent_keys]
        known = data.talents()
        for k in keys:
            if k not in known:
                raise ValidationError(Msg("talent_unknown", key=k))
        for k in keys:
            if keys.count(k) > 1:
                raise ValidationError(Msg("talent_duplicate", key=known[k].name))
        held = repo.load_talents(self.conn, inv.id)
        # lane Ha2: a set that adds nothing to the creation talents held (a pure removal) is always accepted, so a
        # hero whose campaign lowered its number can come down to it; a set that adds anything is judged as before
        creation_held = {k for k, kind, source, _ in held if kind == "pulp" and source == "creation"}
        removal = set(keys) <= creation_held
        if len(keys) > int(allowed) and not removal:
            if len(creation_held) > int(allowed):      # lane Ha3: the refusal says what to do (take talents away)
                raise ValidationError(Msg("ha_talent_take_away_first", n=int(allowed)))
            raise ValidationError(Msg("ha_talent_too_many_1" if allowed == 1 else "talent_too_many", n=int(allowed)))
        others = {k for k, kind, source, _ in held if not (kind == "pulp" and source == "creation")}
        for k in keys:
            if k in others:
                raise ValidationError(Msg("talent_already_held", key=known[k].name))
        starts = self._start_gate(inv, [k for k in keys if k not in inv.talents])
        try:
            touch(self.conn, inv.id, expect_rev)
            self._clear_base_values(inv, starts)
            notes = {k: n for k, _, _, n in held}           # lane Hc: a talent kept keeps its choice
            self.conn.execute("DELETE FROM investigator_talents WHERE investigator_id=? AND kind='pulp' "
                              "AND source='creation'", (inv.id,))
            for k in keys:
                repo.add_talent(self.conn, inv.id, k, "pulp", "creation", notes.get(k))
            fresh = self._finish(actor_id, inv)
        except Exception:                     # the revision too: nothing is kept (touch)
            self.conn.rollback()
            raise
        arch = data.archetype(fresh.archetype_key) if fresh.archetype_key else None
        problems, warnings = R.talent_problems(keys, arch, allowed, bound)
        return TalentsResult(fresh, tuple(keys), tuple(problems), tuple(warnings))

    def _after_creation(self, actor_id: object, investigator_id: int) -> Investigator:
        """CX6: talents change after creation only; a draft's talents belong to the Talents step."""
        inv = self._pulp(actor_id, investigator_id, draft=False)
        if inv.status == STATUS_DRAFT:
            raise InvalidState(Msg("pulp_talent_draft"))
        return inv

    def _log_talent_change(self, actor_id: object, inv: Investigator, name: str, added: bool,
                           award=None) -> Tuple[Tuple[int, ...], bool]:
        """CX6: one audited event per active campaign the hero plays in, inside the caller's transaction
        (the Keepers see it in the campaign history). Returns the campaign ids and whether the gain set a mark."""
        from cocbot.campaigns import hardened
        marked = False
        out = []
        for camp in self.campaigns.participations(inv.id):
            if camp is None or camp.status != "active":
                continue
            event = self.campaigns._log(camp.id, actor_id, "pulp_talent_add" if added else "pulp_talent_remove",
                                        inv.id, "talent", None if added else name, name if added else None)
            if award:
                from cocbot.campaigns.keeper_talents import record_effects
                row, changes = award
                record_effects(self.conn, event, row, changes)
                if {"cthulhu_mythos", "SAN"} & changes.keys():
                    marked |= hardened.check(self.campaigns, camp.id, inv.id, actor_id, event)
            out.append(camp.id)
        return tuple(out), marked

    def add_talent(self, actor_id: object, investigator_id: int, talent_key: str, kind: str,
                   source: str, channel_id: Optional[object] = None, *,
                   expect_rev: Optional[int] = None) -> TalentChange:
        """docs/PULP.md 2.19, 3.3: a talent awarded later (kind 'pulp', source 'award') or an insane
        talent (kind 'insane', source 'insanity'; keys from ``rules.insane_talents``). Finished, non-archived
        Pulp heroes only: a draft is refused (CX6; the Talents step owns creation talents). A
        starting_skill effect (Mythos Knowledge) raises that skill to its value if it is lower. Each
        active campaign the hero plays in gets an audited event (CX6). Lane T3, V1: the change reports current SAN
        as the sheet shows it (``Investigator.san``), the one value in every channel (migration 108); a stored value
        above the new maximum is lowered to it (_finish)."""
        self.investigators.check_current(actor_id, investigator_id, expect_rev)    # first: out of date before anything
        inv = self._after_creation(actor_id, investigator_id)
        key = str(talent_key or "").strip().lower()
        if kind not in TALENT_KINDS or source not in _SOURCES[kind] or (
                source == "creation" and inv.status != STATUS_DRAFT):
            raise ValidationError(Msg("talent_source_invalid", kind=str(kind), source=str(source)))
        catalogue = data.talents() if kind == "pulp" else R.insane_talents()
        key = R.talent_key_for(key, catalogue) or key                # lane T4, W7: by key or by name
        if key not in catalogue:
            raise ValidationError(Msg("talent_unknown", key=key))
        if key in inv.talents:
            raise ValidationError(Msg("talent_already_held", key=catalogue[key].name))
        starts = self._start_gate(inv, [key])
        try:
            touch(self.conn, inv.id, expect_rev)
            self._clear_base_values(inv, starts)
            repo.add_talent(self.conn, inv.id, key, kind, source)
            changes = self._apply_start(actor_id, inv, key)
            fresh = self._finish(actor_id, inv, commit=False)
            # A player award isn't revertible, but its scores belong to the same
            # timeline as a Keeper award. Skill pairs carry [value, source].
            effects = {k: [[a, None], [b, None]] for k, a, b in changes}
            if fresh.san != inv.san:
                effects["SAN"] = [inv.san, fresh.san]
            award = ((key, kind, source, None), effects) if effects else None
            campaigns, marked = self._log_talent_change(actor_id, inv, catalogue[key].name, True, award)
            self.conn.commit()
        except Exception:                     # the revision too: nothing is kept (touch)
            self.conn.rollback()
            raise
        return TalentChange(fresh, key, kind, source, True, changes, campaigns, san_before=inv.san, san_after=fresh.san,
                            san_max=fresh.derived().san_max, hardened=marked)

    def remove_talent(self, actor_id: object, investigator_id: int, talent_key: str,
                      expect_rev: Optional[int] = None) -> TalentChange:
        """Remove a talent from a finished, non-archived Pulp hero (a draft is refused, CX6). The hero's
        skills are not changed (progression is manual). Each active campaign the hero plays in gets an
        audited event (CX6)."""
        self.investigators.check_current(actor_id, investigator_id, expect_rev)    # first: out of date before anything
        inv = self._after_creation(actor_id, investigator_id)
        key = str(talent_key or "").strip().lower()
        held_rows = repo.load_talents(self.conn, inv.id)
        key = R.talent_key_for(key, [r[0] for r in held_rows]) or key   # lane T4, W7: by key or by name
        row = next((r for r in held_rows if r[0] == key), None)
        if row is None:
            raise NotFound(Msg("talent_not_held", key=key))
        before = dict(inv.skills)
        try:
            touch(self.conn, inv.id, expect_rev)
            if key == R.PSYCHIC_TALENT:
                from cocbot.pulp.psychic_points import leaving_power
                why = leaving_power(self.investigators.get(actor_id, inv.id), None)
                if why:
                    raise InvalidState(why)
            repo.remove_talent(self.conn, inv.id, key)
            name = (data.talent(key).name if data.talent(key) else
                    R.insane_talents()[key].name if key in R.insane_talents() else key)
            campaigns, _ = self._log_talent_change(actor_id, inv, name, False)
            fresh = self._finish(actor_id, inv)
        except Exception:                     # the revision too: nothing is kept (touch)
            self.conn.rollback()
            raise
        changes = tuple((k, before.get(k, 0), fresh.skills.get(k, 0)) for k in sorted(set(before) | set(fresh.skills))
                        if before.get(k, 0) != fresh.skills.get(k, 0))
        return TalentChange(fresh, key, row[1], row[2], False, changes, campaigns)

    # --- lane Hc: the choice a talent is taken with (talents.json "choice") ---------------------------
    def choice_options(self, talent_key: str, investigator_id: Optional[int] = None) -> List[str]:
        """The skill keys a "skill" choice offers, in order ([] for any other talent). Where the list holds every
        fixed member of a family (Fast Load: all the Firearms), the investigator's own specializations of that
        family follow (cocbot.specializations; a new one is named where points or a value are given)."""
        from cocbot import specializations as specs
        t = data.talent(talent_key)
        if t is None or not t.choice or t.choice.get("kind") != "skill":
            return []
        keys = data.expand_skills(t.choice.get("from", ()), self.conn)
        families = specs.families_listed(keys, specs.slot_families(self.conn))
        if families and investigator_id is not None:
            keys += [k for k in specs.held(self.conn, investigator_id) if specs.family_of(k) in families]
        return [k for k in dict.fromkeys(keys) if not specs.is_family(k)]

    def validate_choice(self, inv, t, value):
        """Validate a catalogue choice for either a player edit or a Keeper award."""
        kind, text = t.choice["kind"], " ".join(str(value or "").split())
        if kind == "skill":
            options = self.choice_options(t.key, inv.id)
            if text not in options:
                raise ValidationError(Msg("hc_choice_not_offered", talent=t.name))
        elif kind == "lore":
            from cocbot.specializations import prepare
            _, text, _ = prepare(self.conn, "lore", text)
        elif not text or len(text) > CHOICE_TEXT_MAX or "`" in text:
            raise ValidationError(Msg("hc_choice_text_bad", n=CHOICE_TEXT_MAX))
        return text

    def set_talent_choice(self, actor_id: object, investigator_id: int, talent_key: str, value: object,
                          expect_rev: Optional[int] = None) -> Tuple[Investigator, str, Optional[str], str]:
        """Make or change the choice of a held talent, a draft's or a finished hero's: (hero, talent key, the choice
        shown before or None, the choice shown now). A "skill" choice is one of ``choice_options``; a "lore" choice
        a Lore specialization's name (checked as the naming screen checks it, nothing defined); a "text" choice up to
        CHOICE_TEXT_MAX characters on one line. A finished hero's change is logged in each active campaign it plays
        in, as talent changes are (CX6)."""
        self.investigators.check_current(actor_id, investigator_id, expect_rev)    # first: out of date before anything
        inv = self._pulp(actor_id, investigator_id, draft=False)
        held = {str(k): k for k in inv.talents}
        key = R.talent_key_for(str(talent_key or ""), held) or str(talent_key or "").strip().lower()
        t = data.talent(key)
        if key not in held:
            raise NotFound(Msg("talent_not_held", key=t.name if t else key))
        if t is None or not t.choice:
            raise ValidationError(Msg("hc_no_choice", talent=t.name if t else key))
        text = self.validate_choice(inv, t, value)
        before = getattr(held[key], "shown", None)
        try:
            touch(self.conn, inv.id, expect_rev)
            if key == R.PSYCHIC_TALENT:
                from cocbot.pulp.psychic_points import leaving_power
                why = leaving_power(self.investigators.get(actor_id, inv.id), text)
                if why:
                    raise InvalidState(why)
            repo.set_talent_note(self.conn, inv.id, key, text)
            fresh = self.investigators.get(actor_id, inv.id)
            now = next(k for k in fresh.talents if k == key)
            from cocbot.ui.pulp_text import talent_display
            if inv.status != STATUS_DRAFT:
                for camp in self.campaigns.participations(inv.id):
                    if camp is not None and camp.status == "active":
                        self.campaigns._log(camp.id, actor_id, "pulp_talent_choice", inv.id, "talent",
                                            talent_display(held[key]) if before else t.name, talent_display(now))
            self.conn.commit()
        except Exception:                     # the revision too: nothing is kept (touch)
            self.conn.rollback()
            raise
        return fresh, key, before, now.shown or text

    def _start_gate(self, inv: Investigator, keys: Sequence[str]) -> List[str]:
        """FX4: during creation a talent's starting skill never replaces a hand-entered value. Returns
        the starting skills of ``keys`` (drafts only); raises ``reconcile_first`` when one of them has an
        unreconciled hand-entered value. A finished hero keeps the higher value (``_apply_start``)."""
        if inv.status != STATUS_DRAFT:
            return []
        skills = []
        for key in keys:
            t = data.talent(key)
            start = t.effects.get("starting_skill") if t else None
            if start:
                skills.append(start["skill"])
        if not skills:
            return []
        manual = CreationService(self.conn).unreconciled(inv)
        for skill in skills:
            if skill in manual:
                raise InvalidState(Msg("reconcile_first", skill_display_names(self.conn, [skill]), skill=skill,
                                       value=manual[skill]))
        return skills

    def _clear_base_values(self, inv: Investigator, skills: Sequence[str]) -> None:
        """Remove hand-entered values equal to base on ``skills`` (they carry no information; the
        unreconciled ones were refused by ``_start_gate``), so the starting value can be written."""
        for skill in skills:
            self.conn.execute("DELETE FROM investigator_skills WHERE investigator_id=? AND skill_key=? "
                              "AND source='manual' AND specialization=''", (inv.id, skill))

    def _apply_start(self, actor_id: object, inv: Investigator, key: str) -> Tuple[Tuple[str, int, int], ...]:
        t = data.talent(key)
        start = t.effects.get("starting_skill") if t else None
        if not start:
            return ()
        skill, value = start["skill"], int(start["value"])
        before = int(inv.skills.get(skill, 0))
        if inv.status == STATUS_DRAFT:
            return ((skill, before, max(before, value)),) if value > before else ()   # applied by the sync
        if value > before:
            repo.set_skill(self.conn, inv.id, skill, value)
            return ((skill, before, value),)
        return ()

    # =============================================================================================
    # actions at the table
    # =============================================================================================
    def acting_hero(self, actor_id: object, guild_id: Optional[object] = None,
                    channel_id: Optional[object] = None) -> ActingHero:
        """Which hero a table action by ``actor_id`` acts on in this guild and channel, resolved exactly as
        the actions resolve it: a campaign participant's campaign view under the campaign's rule profile,
        otherwise the actor's active personal hero under its own ruleset. Raises the actions' refusals
        (``pulp_campaign_channel`` for a Keeper or non-member in a campaign channel, ``pulp_no_hero``)."""
        return self._resolve(actor_id, guild_id, channel_id)

    def _resolve(self, actor_id: object, guild_id: Optional[object], channel_id: Optional[object]) -> _Hero:
        ctx = self.campaigns.context(actor_id, channel_id)
        if ctx is not None:
            return _Hero(ctx.investigator, ctx, ctx.rules)
        if self.campaigns.campaign_for_channel(channel_id) is not None:
            # Keepers and non-members in a campaign channel: campaign tables never touch personal
            # sheets from there (as /check gives such a roll no Luck scope). Dispatcher decision.
            raise InvalidState(Msg("pulp_campaign_channel"))
        inv = self.investigators.active(actor_id, guild_id)
        if inv is None:
            raise NotFound(Msg("pulp_no_hero"))
        return _Hero(inv, None, standalone_profile(inv.ruleset))

    def _replay(self, request_id: Optional[object], actor_id: object, kind: str) -> Optional[PulpActionResult]:
        if request_id is None:
            return None
        row = self.conn.execute("SELECT * FROM pulp_events WHERE request_id=?", (str(request_id),)).fetchone()
        if row is None:
            return None
        if row["user_id"] != str(actor_id) or row["kind"] != kind:
            raise InvalidState(Msg("pulp_request_reused"))
        return _result_from_row(row, replayed=True)

    def _run(self, actor_id: object, guild_id: Optional[object], channel_id: Optional[object], kind: str,
             request_id: Optional[object], plan: Callable[[_Hero, int], Dict[str, object]],
             expect: Optional[PulpExpectation] = None, expect_rev: Optional[int] = None,
             still: Optional[Callable[[sqlite3.Connection], object]] = None,
             any_ruleset: bool = False, in_tx: Optional[Callable[[object, int], None]] = None) -> PulpActionResult:
        """One action: resolve the hero, check the Pulp ruleset is in force, let ``plan`` compute
        the outcome (raising before anything is written), compare it with the confirmation's
        ``expect`` (DX1), then write and apply it atomically. A replay answers before any of this.
        ``any_ruleset``: the action also runs under standard 7e rules (Luck recovery, lane Lk)."""
        if self.conn.in_transaction:
            self.conn.commit()
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            prior = self._replay(request_id, actor_id, kind)
            if prior is not None:
                self.conn.rollback()
                return prior
            hero = self._resolve(actor_id, guild_id, channel_id)
            why = still(self.conn) if still is not None else None     # a button's reason, read again here
            if why is not None:
                raise InvalidState(why)
            if hero.ctx is None:              # the personal sheet: an out-of-date screen is told so first
                check_current(self.conn, hero.inv.id, expect_rev)
                refuse_if_playing(self.conn, hero.inv)    # a participant's values change in its campaign only
            if hero.rules.ruleset != PULP and not any_ruleset:
                raise InvalidState(Msg("pulp_rules_off"))
            if hero.inv.luck is None:
                raise InvalidState(Msg("pulp_luck_unknown"))
            outcome = plan(hero, int(hero.inv.luck))
            self._check_expected(expect, hero, outcome)
            result = self._apply(actor_id, hero, kind, request_id, outcome, expect_rev=expect_rev)
            if in_tx is not None:         # fix run FX15T: what the spend pays for, in this transaction or not at all
                from cocbot.pulp.one_tx import Shared
                in_tx(Shared(self.conn), result.event_id)
        except Exception:
            self.conn.rollback()
            raise
        self.conn.commit()
        return result

    @staticmethod
    def _check_expected(expect: Optional[PulpExpectation], hero: _Hero, outcome: Dict[str, object]) -> None:
        """DX1, the one decision point: a confirmed action executes what its prompt displayed, or nothing.
        The hero, the campaign (or none), the Luck before and the cost the plan charges must all equal
        the expectation; otherwise one refusal, raised before anything is written."""
        if expect is None:
            return
        luck = int(hero.inv.luck)  # type: ignore[arg-type]
        actual = PulpExpectation(hero.inv.id, hero.ctx.campaign.id if hero.ctx else None, luck,
                                 luck - int(outcome["luck_after"]),  # type: ignore[call-overload]
                                 outcome.get("talent_roll"), outcome.get("hardened_half"))  # type: ignore[arg-type]
        if actual != expect:
            raise InvalidState(Msg("pulp_changed"))

    def _apply(self, actor_id: object, hero: _Hero, kind: str, request_id: Optional[object],
               outcome: Dict[str, object], request_key: Optional[str] = None,
               expect_rev: Optional[int] = None) -> PulpActionResult:
        inv = hero.inv
        luck_before = int(inv.luck)  # type: ignore[arg-type]
        luck_after = int(outcome["luck_after"])  # type: ignore[arg-type]
        hp_before = outcome.get("hp_before")
        hp_after = outcome.get("hp_after")
        campaign_id = hero.ctx.campaign.id if hero.ctx else None
        fields = {"kind": kind, "investigator_id": inv.id, "investigator_name": inv.name, "campaign_id": campaign_id,
                  "luck_before": luck_before, "luck_after": luck_after,
                  "luck_cost": max(0, luck_before - luck_after) if kind != "recover_luck" else 0, **outcome}
        provisional = PulpActionResult(**{k: v for k, v in fields.items() if k in _DETAIL_FIELDS})
        detail = {k: getattr(provisional, k) for k in _DETAIL_FIELDS}
        san_before, san_after = outcome.get("san_before"), outcome.get("san_after")
        san_changes = san_before is not None and san_after is not None and san_after != san_before
        if hero.ctx is None and provisional.applied is not False:
            touch(self.conn, inv.id, expect_rev)  # the sheet changes outside a campaign (campaign writes move no revision)
        cur = self.conn.execute(
            "INSERT INTO pulp_events (user_id, investigator_id, campaign_id, kind, luck_before, luck_after, hp_before, "
            "hp_after, detail_json, request_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (str(actor_id), inv.id, campaign_id, kind, luck_before, luck_after, hp_before,
             hp_before if provisional.applied is False else hp_after,      # the sheet's value after the event
             json.dumps(detail, ensure_ascii=False, sort_keys=True),
             request_key if request_key is not None else (None if request_id is None else str(request_id))))
        event_id = int(cur.lastrowid)
        states: tuple = ()
        if provisional.applied is False:
            pass                                  # heal in a campaign: recorded only; the Keeper applies it
        elif hero.ctx is not None:
            self.campaigns.last_states = ()
            self.campaigns.pulp_change_in_tx(actor_id, campaign_id, inv.id, kind, luck_before, luck_after,  # type: ignore[arg-type]
                                             hp_before, hp_after, event_id)  # type: ignore[arg-type]
            states = self.campaigns.last_states
            if kind == "stay_conscious":      # sweep W, W2: the round paid lifts the Unconscious mark held
                from cocbot.pulp.conscious import lift
                states = tuple(states) + tuple(lift(self.campaigns, campaign_id, inv.id, actor_id,  # type: ignore[arg-type]
                                                    int(outcome.get("round_number") or 1)))
            if san_changes:       # lane Rs2: the event /adjust writes (player as actor), so the Keeper can revert it
                ev = self.campaigns._log(campaign_id, actor_id, "resource", inv.id, "san", san_before, san_after,
                                         None, ref_id=event_id)
                self.campaigns._set_value(campaign_id, inv.id, "san", san_after, actor_id, source=ev)
        else:
            sets, args = ["luck=?"], [luck_after]
            if hp_after is not None and hp_after != hp_before:
                from cocbot.campaigns.hits import apply
                apply(self.campaigns, None, inv, actor_id, "pulp", 0, expected={"hp": hp_before}, target=hp_after)
            if san_changes:
                sets.append("san_current=?")
                args.append(san_after)
            cur = self.conn.execute(
                f"UPDATE investigators SET {', '.join(sets)}, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                f"WHERE investigator_id=? AND owner_user_id=? AND luck=? AND status <> 'archived'",
                (*args, inv.id, str(actor_id), luck_before))
            if cur.rowcount != 1:
                raise InvalidState(Msg("luck_changed"))
        return dataclasses.replace(provisional, event_id=event_id, states=states)

    @staticmethod
    def _need(luck: int, cost: int) -> None:
        if luck < cost:
            raise InvalidState(Msg("pulp_luck_short", need=cost, have=luck))

    @staticmethod
    def hit_points(inv: Investigator) -> Tuple[int, int]:
        """(hit points, maximum) for Pulp hit-point arithmetic (scratch, avoid_death, heal, /pulp wound).
        Refused when either is unknown, or when the maximum is 0 (CON and SIZ so low that (CON+SIZ)/5,
        or /10 for low pulp, rounds to 0; DX7): no wound or healing can be worked out against it."""
        hp, hp_max = inv.hp, inv.derived().hp_max
        if hp is None or hp_max is None:
            raise InvalidState(Msg("pulp_hp_unknown"))
        if int(hp_max) < 1:
            raise InvalidState(Msg("pulp_hp_max_zero", name=inv.name))
        return int(hp), int(hp_max)

    @staticmethod
    def _positive(value: object, field: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValidationError(Msg("pulp_number_invalid", field=field))
        return value

    # --- the terms of each Luck action: refusals, cost and the numbers shown, no dice ------------------
    # Shared by the actions (inside their transaction) and by ``preview`` (read only), so a confirmation
    # can never show a cost or a refusal the action would not apply.
    def _scratch_terms(self, hero: _Hero, luck: int) -> Dict[str, object]:
        hp, hp_max = self.hit_points(hero.inv)
        refuse_heal_marks(self.conn, hero, "scratch")         # sweep W, W3: a hero marked Dead heals nothing
        if hp >= hp_max:
            raise InvalidState(Msg("pulp_scratch_full", hp=hp))
        self._need(luck, R.SCRATCH_COST)
        return {"cost": R.SCRATCH_COST, "luck_after": luck - R.SCRATCH_COST, "hp_before": hp, "hp_max": hp_max}

    def _avoid_death_terms(self, hero: _Hero, luck: int) -> Dict[str, object]:
        if not hero.rules.pulp_avoid_death:
            raise InvalidState(Msg("pulp_avoid_death_off"))
        if not R.avoid_death_eligible(luck):
            raise InvalidState(Msg("pulp_avoid_death_min", min=R.AVOID_DEATH_MIN, have=luck))
        if hero.ctx is not None:            # fix run FXCLP, P-1: CON 0 is death; asked before the dice
            from cocbot.pulp.states import con_zero_refusal
            why = con_zero_refusal(self.campaigns, hero.ctx.campaign.id, hero.inv.id)
            if why is not None:
                raise InvalidState(why)
        hp, hp_max = self.hit_points(hero.inv)
        return {"cost": luck, "luck_after": 0, "hp_before": hp, "hp_max": hp_max}

    def _ignore_fumble_terms(self, hero: _Hero, luck: int) -> Dict[str, object]:
        cost = hero.rules.pulp_fumble_cost if hero.ctx is not None else R.FUMBLE_COST
        if not cost:
            raise InvalidState(Msg("pulp_fumble_off"))
        from cocbot.pulp.spend_warnings import fumble_refusal      # B14 L-7(a), pp. 61-62: a weapon's fumble only
        why = fumble_refusal(self.conn, hero)
        if why is not None:
            raise InvalidState(why)
        self._need(luck, cost)
        return {"cost": cost, "luck_after": luck - cost}

    def _halve_sanity_terms(self, hero: _Hero, luck: int, loss: int, use_resilient: int,
                            halve: bool = True, already_lost: Optional[int] = None) -> Dict[str, object]:
        # ``halve`` False: the player uses the Resilient talent alone (its own text, book p. 25, asks for
        # no halving first); halving also stays off where the campaign turns it off.
        allowed = bool(hero.rules.pulp_halve_san)
        hardened_half = None
        if hero.ctx is not None and already_lost is None:    # a loss post already accounts for Mythos Hardened
            from cocbot.campaigns import hardened as H
            if H.applies(self.conn, hero.ctx.campaign.id, hero.inv.id):
                hardened_half = H.halve(loss)
                if not use_resilient:
                    raise InvalidState(Msg("b16n_pulp_hardened", name=hero.inv.name, loss=loss, half=hardened_half))
                halve = False                              # Luck never halves the loss twice
        halved = allowed and bool(halve)
        if not halved and not use_resilient:
            raise InvalidState(Msg("pulp_halve_off")) if not allowed else ValidationError(Msg("pulp_sanity_nothing"))
        if halved and already_lost is None:     # B14 L-7(b), p. 61: halving answers a failed Sanity roll only
            from cocbot.pulp.spend_warnings import halving_refusal
            why = halving_refusal(self.conn, hero)
            if why is not None:
                raise InvalidState(why)
        halve_cost, half = R.halve_sanity_loss(loss) if halved else (0, loss)
        if hardened_half is not None:
            half = hardened_half
        cost, after = halve_cost, half
        if use_resilient:
            if "resilient" not in hero.inv.talents:
                raise InvalidState(Msg("pulp_no_resilient"))
            from cocbot.pulp.amnesia import refusal as suspended     # lane Am: talents suspended by Amnesia
            why = suspended(self.conn, hero.inv.id, "resilient")
            if why is not None:
                raise InvalidState(why)
            if use_resilient > after:
                raise ValidationError(Msg("pulp_resilient_range", max=after))
            extra, after = R.resilient(after, use_resilient)
            cost += extra
        self._need(luck, cost)
        san = hero.inv.san
        if san is None:
            raise InvalidState(Msg("pulp_san_unknown"))
        san_after = max(0, int(san) - after)
        if already_lost is not None:
            # lane Rs3: the loss was subtracted already (the Keeper's "Sanity loss" button); give back what the
            # reduction removes: SAN as if only the remaining loss had been taken, never lower than now nor above
            # the maximum
            back = max(0, int(san) + int(already_lost) - after)
            top = hero.inv.derived().san_max
            san_after = max(int(san), min(int(top), back) if top is not None else back)
        return {"cost": cost, "luck_after": luck - cost, "sanity_loss": loss, "sanity_loss_after": after,
                "san_before": int(san), "san_after": san_after,
                "halved": halved, "halve_allowed": allowed, "resilient_points": use_resilient,
                "halve_cost": halve_cost, "sanity_half": half, "hardened_half": hardened_half}

    def _stay_conscious_terms(self, hero: _Hero, luck: int, n: int) -> Dict[str, object]:
        cost = R.stay_conscious_cost(n)
        self._need(luck, cost)
        return {"cost": cost, "luck_after": luck - cost, "round_number": n,
                "next_round_cost": R.stay_conscious_cost(n + 1),
                "round_costs": tuple(R.stay_conscious_cost(i) for i in range(1, max(n, 3) + 1))}

    def _talent_spend_terms(self, hero: _Hero, luck: int, key: str) -> Dict[str, object]:
        key = R.talent_key_for(key, hero.inv.talents) or key      # lane T4, W7: by key or by name, before deciding
        t = data.talent(key)
        if key not in hero.inv.talents:
            raise InvalidState(Msg("talent_not_held", key=t.name if t else key))
        if t is None:                    # lane T3, V8: held, but not a pulp talent (an insane talent has no Luck cost)
            entry = R.insane_talents().get(key)
            raise InvalidState(Msg("pulp_talent_no_cost", key=entry.name if entry is not None else key))
        if isinstance(t.luck_cost, bool) or not isinstance(t.luck_cost, int):
            commands = R.auto_commands(key)     # T2b: where the bot does use it (Resilient: /pulp sanity)
            if commands:
                raise InvalidState(Msg("pulp_talent_no_cost_use", key=t.name,
                                       commands=", ".join(f"`{c}`" for c in commands)))
            raise InvalidState(Msg("pulp_talent_no_cost", key=t.name))
        from cocbot.pulp.amnesia import refusal as suspended         # lane Am: talents suspended by Amnesia
        why = suspended(self.conn, hero.inv.id, key)
        if why is not None:
            raise InvalidState(why)
        self._need(luck, t.luck_cost)
        out: Dict[str, object] = {"cost": t.luck_cost, "luck_after": luck - t.luck_cost, "talent_key": key}
        from cocbot.combat import HH_KEY, heavy_hitter_target
        if key == HH_KEY:               # fx13c: the payment belongs to one melee hit, or is refused before any Luck
            roll = heavy_hitter_target(self.conn, hero.inv, hero.ctx.campaign.id if hero.ctx is not None else None,
                                       hero.inv.owner_user_id)
            out.update(talent_roll=roll.id, talent_roll_subject=roll.subject_label,
                       talent_roll_natural=int(roll.natural))
        return out

    @staticmethod
    def _outcome(terms: Dict[str, object], *keys: str) -> Dict[str, object]:
        """The action's outcome fields out of its terms (the preview-only numbers stay out)."""
        return {k: terms[k] for k in ("luck_after", *keys) if k in terms}

    # --- previews (the confirmation before a Luck action) ---------------------------------------------
    PREVIEW_KINDS = ("scratch", "avoid_death", "ignore_fumble", "halve_sanity", "stay_conscious", "talent_spend")

    def preview(self, actor_id: object, kind: str, guild_id: Optional[object] = None,
                channel_id: Optional[object] = None, *, loss: int = 0, use_resilient: int = 0,
                round_number: int = 0, talent_key: str = "", halve: bool = True,
                already_lost: Optional[int] = None, warn: bool = True) -> PulpPreview:
        """The plan ``kind`` would execute for this actor here: the cost, what it buys and the refusal if
        any (raised as the action would raise it), from the same terms the action uses. Changes nothing
        and rolls no dice; the action resolves the hero and decides again when it runs. Lane Wn: ``warnings``, the
        lines saying the spend buys nothing the bot can see (cocbot.pulp.spend_warnings); never a refusal. ``warn``
        False, or a reduction of a loss already taken (``already_lost``): a button opened at its moment, none."""
        if kind not in self.PREVIEW_KINDS:
            raise ValueError(kind)
        if kind == "halve_sanity":
            loss = self._positive(loss, "Sanity loss")
            use_resilient = self._resilient_points(use_resilient)
        if kind == "stay_conscious":
            round_number = self._positive(round_number, "Round")
        key = str(talent_key or "").strip().lower()
        hero = self._resolve(actor_id, guild_id, channel_id)
        if hero.ctx is None:
            refuse_if_playing(self.conn, hero.inv)
        if kind == "stay_conscious":
            self._conscious_allowed(hero)           # B14 L-1: standard 7e too, with Luck spending on
        elif hero.rules.ruleset != PULP:
            raise InvalidState(Msg("pulp_rules_off"))
        if hero.inv.luck is None:
            raise InvalidState(Msg("pulp_luck_unknown"))
        luck = int(hero.inv.luck)
        terms: Dict[str, object]
        extra: Dict[str, object] = {}
        if kind == "scratch":
            terms = self._scratch_terms(hero, luck)
        elif kind == "avoid_death":
            terms = self._avoid_death_terms(hero, luck)
            extra = {"luck_min": R.AVOID_DEATH_MIN, "heal_bonus": R.AVOID_DEATH_HEAL_BONUS}
            if hero.ctx is not None:            # lane S1, H5: the states the bot holds (none tracked outside a campaign)
                from cocbot.pulp.states import held_keys
                extra["held_states"] = held_keys(self.conn, hero.ctx.campaign.id, hero.inv.id)
        elif kind == "ignore_fumble":
            terms = self._ignore_fumble_terms(hero, luck)
        elif kind == "halve_sanity":
            terms = self._halve_sanity_terms(hero, luck, loss, use_resilient, halve, already_lost)
        elif kind == "stay_conscious":
            terms = self._stay_conscious_terms(hero, luck, round_number)
        else:
            terms = self._talent_spend_terms(hero, luck, key)
        if warn and already_lost is None:
            from cocbot.pulp.spend_warnings import for_preview
            extra["warnings"] = tuple(for_preview(self.conn, hero, kind, terms, round_number=round_number))
        names = {f.name for f in dataclasses.fields(PulpPreview)}
        fields = {k: v for k, v in terms.items() if k in names}
        if "hp_before" in terms:
            fields["hp"] = terms["hp_before"]
        return PulpPreview(kind=kind, investigator_id=hero.inv.id, investigator_name=hero.inv.name,
                           campaign_id=hero.ctx.campaign.id if hero.ctx else None,
                           campaign_name=hero.ctx.campaign.name if hero.ctx else None, luck=luck,
                           **fields, **extra)

    @staticmethod
    def _resilient_points(value: object) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValidationError(Msg("pulp_number_invalid", field="Resilient"))
        return value

    # --- 2.2 It's Only a Scratch ------------------------------------------------------------------
    def scratch(self, actor_id: object, rng, guild_id: Optional[object] = None, channel_id: Optional[object] = None,
                request_id: Optional[object] = None,
                expect: Optional[PulpExpectation] = None, expect_rev: Optional[int] = None) -> PulpActionResult:
        """20 Luck for 1D6 hit points at once, never above the maximum. Refused at maximum hit
        points, where it would heal nothing (book p. 61: it answers damage taken; FX7)."""
        def plan(hero: _Hero, luck: int) -> Dict[str, object]:
            t = self._scratch_terms(hero, luck)
            hp, hp_max = int(t["hp_before"]), int(t["hp_max"])  # type: ignore[call-overload]
            d = int(rng.randint(1, 6))
            after = min(hp_max, hp + d)
            return {**self._outcome(t, "hp_before", "hp_max"), "hp_after": after, "dice": (d,), "heal": after - hp}
        return self._run(actor_id, guild_id, channel_id, "scratch", request_id, plan, expect, expect_rev)

    # --- 2.3 Avoiding Certain Death ---------------------------------------------------------------
    def avoid_death(self, actor_id: object, rng, guild_id: Optional[object] = None,
                    channel_id: Optional[object] = None, request_id: Optional[object] = None,
                    expect: Optional[PulpExpectation] = None, expect_rev: Optional[int] = None,
                    still: Optional[Callable[[sqlite3.Connection], object]] = None) -> PulpActionResult:
        """All Luck (at least 30) for 1D6+1 hit points; refused when the campaign turns it off. ``still``: a button's
        reason read again inside the transaction (a Msg refuses)."""
        def plan(hero: _Hero, luck: int) -> Dict[str, object]:
            t = self._avoid_death_terms(hero, luck)
            hp, hp_max = int(t["hp_before"]), int(t["hp_max"])  # type: ignore[call-overload]
            d = int(rng.randint(1, 6))
            after = min(hp_max, hp + d + R.AVOID_DEATH_HEAL_BONUS)
            return {**self._outcome(t, "hp_before", "hp_max"), "hp_after": after, "dice": (d,), "heal": after - hp}
        return self._run(actor_id, guild_id, channel_id, "avoid_death", request_id, plan, expect, expect_rev, still)

    # --- 2.4 ignore a fumble or malfunction -------------------------------------------------------
    def ignore_fumble(self, actor_id: object, guild_id: Optional[object] = None, channel_id: Optional[object] = None,
                      request_id: Optional[object] = None,
                      expect: Optional[PulpExpectation] = None, expect_rev: Optional[int] = None,
                      still: Optional[Callable[[sqlite3.Connection], object]] = None) -> PulpActionResult:
        """The campaign's pulp_fumble_cost (10 or 25; 0 = not allowed); 10 outside campaigns.
        The roll itself is not changed and still fails. ``still`` (fix run FX15L, L-4): a combat post's button's limits,
        read again inside the transaction (a Msg refuses)."""
        def plan(hero: _Hero, luck: int) -> Dict[str, object]:
            return self._outcome(self._ignore_fumble_terms(hero, luck))
        return self._run(actor_id, guild_id, channel_id, "ignore_fumble", request_id, plan, expect, expect_rev, still)

    # --- 2.5 halving Sanity loss ------------------------------------------------------------------
    def halve_sanity(self, actor_id: object, loss: int, use_resilient: int = 0, guild_id: Optional[object] = None,
                     channel_id: Optional[object] = None, request_id: Optional[object] = None,
                     expect: Optional[PulpExpectation] = None, halve: bool = True,
                     expect_rev: Optional[int] = None, already_lost: Optional[int] = None) -> PulpActionResult:
        """Spend twice the stated loss to halve it; then, with the Resilient talent,
        ``use_resilient`` more Luck removes that many points. With ``halve`` False, or when the campaign
        turns halving off, Resilient works alone on the full loss. Lane Rs2: the remaining loss is subtracted
        from SAN (never below 0) in the same transaction; in a campaign it is logged as a ``resource`` event,
        as /adjust logs it, so the Keeper can revert the Sanity part. Lane Rs3: ``already_lost``, the Sanity the
        Keeper's "Sanity loss" button took for this loss, makes it give back what the reduction removes instead."""
        loss = self._positive(loss, "Sanity loss")
        use_resilient = self._resilient_points(use_resilient)

        def plan(hero: _Hero, luck: int) -> Dict[str, object]:
            t = self._halve_sanity_terms(hero, luck, loss, use_resilient, halve, already_lost)
            if hero.ctx is not None and already_lost is None:
                from cocbot.campaigns.sanity_bouts import open_bout
                bout = open_bout(self.conn, hero.ctx.campaign.id, hero.inv.id)
                if bout:
                    self._check_expected(expect, hero, t)
                    raise SanityBout(hero, bout, loss)
            return self._outcome(t, "sanity_loss", "sanity_loss_after", "halved", "resilient_points", "hardened_half",
                                 "san_before", "san_after")
        return self._run(actor_id, guild_id, channel_id, "halve_sanity", request_id, plan, expect, expect_rev)

    # --- 2.6 staying conscious --------------------------------------------------------------------
    def stay_conscious(self, actor_id: object, round_number: int, guild_id: Optional[object] = None,
                       channel_id: Optional[object] = None, request_id: Optional[object] = None,
                       expect: Optional[PulpExpectation] = None, expect_rev: Optional[int] = None,
                       still: Optional[Callable[[sqlite3.Connection], object]] = None) -> PulpActionResult:
        """1 Luck for this round, doubling each further round (round 1: 1, round 2: 2, round 3: 4...)."""
        n = self._positive(round_number, "Round")

        def plan(hero: _Hero, luck: int) -> Dict[str, object]:
            self._conscious_allowed(hero)
            return self._outcome(self._stay_conscious_terms(hero, luck, n), "round_number", "next_round_cost")
        return self._run(actor_id, guild_id, channel_id, "stay_conscious", request_id, plan, expect, expect_rev, still,
                         any_ruleset=True)

    @staticmethod
    def _conscious_allowed(hero: _Hero) -> None:
        """B14 L-1: staying conscious with Luck is a Pulp rule (p. 61) and an optional standard 7e rule that comes with
        the optional rule for spending Luck (Keeper Rulebook p. 125), so in 7e it follows the Luck spending switch (a
        personal sheet's is always on)."""
        if hero.rules.ruleset != PULP and not hero.rules.luck_spending:
            raise InvalidState(Msg("b14l_conscious_off", campaign=hero.ctx.campaign.name if hero.ctx else ""))

    # --- talents with a fixed Luck cost (1.8) -----------------------------------------------------
    def talent_spend(self, actor_id: object, talent_key: str, guild_id: Optional[object] = None,
                     channel_id: Optional[object] = None, request_id: Optional[object] = None,
                     expect: Optional[PulpExpectation] = None, expect_rev: Optional[int] = None,
                     in_tx: Optional[Callable[[object, int], None]] = None) -> PulpActionResult:
        """Spend a talent's fixed Luck cost (e.g. Tough Guy 10); the hero must have the talent. Fix run FX15T: in_tx
        (connection, the payment's event) runs inside the spend's transaction; its refusal undoes the Luck too."""
        key = str(talent_key or "").strip().lower()

        def plan(hero: _Hero, luck: int) -> Dict[str, object]:
            return self._outcome(self._talent_spend_terms(hero, luck, key), "talent_key", "talent_roll")
        return self._run(actor_id, guild_id, channel_id, "talent_spend", request_id, plan, expect, expect_rev,
                         in_tx=in_tx)

    # --- 2.15 healing --------------------------------------------------------------------------
    def heal(self, actor_id: object, kind: str, rng=None, extreme: bool = False, medicine_success: bool = False,
             guild_id: Optional[object] = None, channel_id: Optional[object] = None,
             request_id: Optional[object] = None, expect_rev: Optional[int] = None) -> PulpActionResult:
        """First Aid, Medicine (1D4; 4 on an Extreme success) or a day of natural healing (2, 3 with Quick
        Healer, +1 after a successful Medicine roll), never above the maximum (docs/PULP.md 2.15). Outside a
        campaign the personal sheet gets the new hit points; inside one nothing changes and the result
        lane Rs2: inside one the campaign's investigator gets them too, logged in the campaign history. One pulp_events row, idempotent on
        ``request_id``; no Luck is spent (the hero's Luck must be known, as for every action)."""
        if kind not in R.HEAL_KINDS:
            raise ValidationError(Msg("pulp_number_invalid", field="kind"))

        def plan(hero: _Hero, luck: int) -> Dict[str, object]:
            hp, hp_max = self.hit_points(hero.inv)
            refuse_heal_marks(self.conn, hero, kind)          # sweep W, W3: dying needs First Aid; Dead heals nothing
            if hero.ctx is not None and kind in ("medicine", "first_aid"):
                from cocbot.campaigns.wounds import treatment_day
                treatment_day(self.conn, hero.ctx.campaign.id, hero.inv.id, kind, extreme=extreme)
            quick = "quick_healer" in hero.inv.talents
            from cocbot.pulp.amnesia import held as suspension      # lane Am: not applied while suspended
            off = quick and kind == "natural" and suspension(self.conn, hero.inv.id) is not None
            quick = quick and not off
            from cocbot.pulp.judged import medicine_status
            daily = bool(medicine_success) and kind == "natural"
            treated = given = False
            if daily and hero.ctx is not None:
                _, treated, given = medicine_status(self.conn, hero.ctx.campaign.id, hero.inv.id)
            bonus = daily and not treated and not given
            h = R.healing(kind, rng, extreme=bool(extreme), quick_healer=quick, medicine_success=bonus)
            after = max(hp, min(hp_max, hp + h.amount))     # CX2: a gain is never negative, never past the maximum
            return {"luck_after": luck, "hp_before": hp, "hp_after": after, "hp_max": hp_max, "dice": h.dice,
                    "heal": after - hp, "heal_kind": kind, "heal_amount": h.amount, "quick_healer": quick,
                    "talents_suspended": off,
                    "medicine_success": bonus, "medicine_already_given": given, "medicine_treated_today": treated,
                    "applied": True}
        return self._run(actor_id, guild_id, channel_id, "heal", request_id, plan, expect_rev=expect_rev)

    # --- 2.16 a wound on the personal sheet (lane Rs2) ----------------------------------------------
    def wound_personal(self, actor_id: object, damage: int, guild_id: Optional[object] = None,
                       channel_id: Optional[object] = None, *, planned=None, expected=None,
                       source="wound") -> Tuple[R.WoundOutcome, int]:
        """`/pulp wound` with apply, outside any campaign: the outcome of one hit (worked out on the HP read under
        the lock) and the HP now, lowered by ``damage`` (never below 0). Damage 0 writes nothing. A campaign
        participant's wound goes through /adjust's writer instead (apps/discord_bot/pulp_cog.py)."""
        if self.conn.in_transaction:
            self.conn.commit()
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            hero = self._resolve(actor_id, guild_id, channel_id)
            if hero.ctx is not None:                    # pragma: no cover - the cog sends participants to /adjust's writer
                raise InvalidState(Msg("pulp_campaign_channel"))
            refuse_if_playing(self.conn, hero.inv)
            if hero.rules.ruleset != PULP:
                raise InvalidState(Msg("pulp_rules_off"))
            from cocbot.campaigns.hits import apply
            self.hit_points(hero.inv)
            r = apply(self.campaigns, None, hero.inv, actor_id, planned.source if planned else source,
                      damage, expected=expected or {"hp": hero.inv.hp}, planned=planned, touch=True)
            if r.question:
                raise InvalidState(Msg("pulp_changed"))
            w, new = r.wound or R.wound_outcome(hero.inv.derived().hp_max, hero.inv.hp, 0), r.new
        except Exception:
            self.conn.rollback()
            raise
        self.conn.commit()
        return w, new

    # --- 2.9 Luck recovery ------------------------------------------------------------------------
    @staticmethod
    def _recovery_outcome(inv: Investigator, luck: int, rng, rules: CampaignRules,
                          suspended: bool = False) -> Dict[str, object]:
        """The Pulp roll (2.9) under Pulp rules; the standard 7e roll (Keeper Rulebook p. 99, lane Lk) otherwise.
        suspended (B10 fix, T6): the hero's talents are suspended by Amnesia, so Lucky's die is not added (said)."""
        if rules.ruleset != PULP:
            rec = R.luck_recovery_7e(luck, rng)
            return {"luck_after": rec.luck_after, "recovery_roll": rec.roll, "recovery_beat_luck": rec.beat_luck,
                    "recovery_dice": rec.dice, "lucky_die": None, "luck_gain": rec.gain, "recovery_rule": "coc7e"}
        off = "lucky" in inv.talents and bool(suspended)
        rec = R.luck_recovery(luck, rng, lucky="lucky" in inv.talents and not off)
        return {"luck_after": rec.luck_after, "recovery_roll": rec.roll, "recovery_beat_luck": rec.beat_luck,
                "recovery_dice": rec.dice, "lucky_die": rec.lucky_die, "luck_gain": rec.gain, "talents_suspended": off}

    def _suspended(self, investigator_id: int) -> bool:
        from cocbot.pulp.amnesia import held
        return held(self.conn, investigator_id) is not None

    @staticmethod
    def _recovery_allowed(rules: CampaignRules) -> None:
        """Lane Lk: standard 7e recovery belongs to the optional rule for spending Luck (Keeper Rulebook p. 99), so
        it follows the campaign's Luck spending switch. Pulp recovery is a core rule and always runs."""
        if rules.ruleset != PULP and not rules.luck_spending:
            raise InvalidState(Msg("lk_recover_off"))

    def last_recovery(self, *, investigator_id: Optional[int] = None,
                      campaign_id: Optional[int] = None) -> Optional[Tuple[str, str]]:
        """Lane Lk: (created_at, user_id) of the latest Luck recovery made in the last twelve hours, for one
        investigator (any recovery of it, the Keeper's included) or for a whole campaign (the Keeper's run);
        None when there is none. The bot knows no sessions: twelve hours stands in for one."""
        if campaign_id is not None:
            where, args = "kind=? AND campaign_id=?", (CAMPAIGN_RECOVERY_KIND, int(campaign_id))
        else:
            where, args = "kind='recover_luck' AND investigator_id=?", (int(investigator_id),)  # type: ignore[arg-type]
        row = self.conn.execute(
            f"SELECT created_at, user_id FROM pulp_events WHERE {where} AND created_at >= "
            f"strftime('%Y-%m-%dT%H:%M:%fZ','now','-{RECOVERY_REPEAT_HOURS} hours') ORDER BY event_id DESC LIMIT 1",
            args).fetchone()
        return None if row is None else (str(row[0]), str(row[1]))

    def recover_luck(self, actor_id: object, rng, guild_id: Optional[object] = None,
                     channel_id: Optional[object] = None, request_id: Optional[object] = None,
                     expect_rev: Optional[int] = None, investigator: Optional[Tuple[int, str]] = None
                     ) -> PulpActionResult:
        """Outside a campaign the owner rolls for their own hero. A campaign participant cannot:
        the Keeper runs ``recover_luck_campaign`` for everyone, so a player cannot re-roll it. ``investigator``
        (id, name): the hero a prompt named ("Run it again"); another hero acted with now is refused, nothing rolled."""
        def plan(hero: _Hero, luck: int) -> Dict[str, object]:
            if investigator is not None and hero.inv.id != investigator[0]:
                raise InvalidState(Msg("lk_again_other", name=investigator[1], other=hero.inv.name))
            if hero.ctx is not None:
                raise Forbidden(Msg("pulp_recover_keeper"))
            self._recovery_allowed(hero.rules)
            return self._recovery_outcome(hero.inv, luck, rng, hero.rules, self._suspended(hero.inv.id))
        return self._run(actor_id, guild_id, channel_id, "recover_luck", request_id, plan, expect_rev=expect_rev,
                         any_ruleset=True)

    def recover_luck_campaign(self, actor_id: object, campaign_id: int, rng,
                              request_id: Optional[object] = None) -> CampaignRecovery:
        """A Keeper or assistant rolls Luck recovery for every active participant at once, in join
        order (one transaction), in an active campaign only. Participants with no Luck value are
        skipped and listed. The request is recorded once at campaign level (a
        'recover_luck_campaign' row holding the participants' event ids and the skipped ids), so a
        replay of ``request_id`` returns the first result, including when everyone was skipped."""
        if self.conn.in_transaction:
            self.conn.commit()
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            camp = self.campaigns.require_keeper(actor_id, campaign_id)
            if request_id is not None:
                row = self.conn.execute("SELECT * FROM pulp_events WHERE request_id = ?",
                                        (str(request_id),)).fetchone()
                if row is not None:
                    if row["kind"] != CAMPAIGN_RECOVERY_KIND or row["user_id"] != str(actor_id) \
                            or row["campaign_id"] != camp.id:
                        raise InvalidState(Msg("pulp_request_reused"))
                    detail = json.loads(row["detail_json"])
                    ids = [int(i) for i in detail.get("event_ids", [])]
                    marks = ",".join("?" for _ in ids) or "NULL"
                    rows = self.conn.execute(f"SELECT * FROM pulp_events WHERE event_id IN ({marks}) "
                                             f"ORDER BY event_id", ids).fetchall()
                    self.conn.rollback()
                    return CampaignRecovery(camp.id, tuple(_result_from_row(r, True) for r in rows),
                                            tuple(int(i) for i in detail.get("skipped", [])), replayed=True)
            if camp.status != "active":
                raise InvalidState(Msg("pulp_campaign_inactive"))
            prefix = None if request_id is None else f"{request_id}{CAMPAIGN_REQUEST_SEP}"
            version, rules = self.campaigns.channel_rules(camp.id)
            self._recovery_allowed(rules)       # lane Lk: a standard 7e campaign rolls the 7e recovery
            results: List[PulpActionResult] = []
            skipped: List[int] = []
            for p in self.campaigns.active_participants(camp.id):
                inv = self.campaigns._view(p)
                if inv.luck is None:
                    skipped.append(p.investigator_id)
                    continue
                ctx = CampaignContext(camp, inv, p, rules, version)
                hero = _Hero(inv, ctx, rules)
                outcome = self._recovery_outcome(inv, int(inv.luck), rng, rules, self._suspended(inv.id))
                key = None if prefix is None else f"{prefix}{p.investigator_id}"
                results.append(self._apply(actor_id, hero, "recover_luck", None, outcome, request_key=key))
            self.conn.execute(
                "INSERT INTO pulp_events (user_id, investigator_id, campaign_id, kind, luck_before, luck_after, "
                "detail_json, request_id) VALUES (?, NULL, ?, ?, NULL, NULL, ?, ?)",
                (str(actor_id), camp.id, CAMPAIGN_RECOVERY_KIND,
                 json.dumps({"event_ids": [r.event_id for r in results], "skipped": skipped}, sort_keys=True),
                 None if request_id is None else str(request_id)))
        except Exception:
            self.conn.rollback()
            raise
        self.conn.commit()
        return CampaignRecovery(camp.id, tuple(results), tuple(skipped))

def random_talents(n: int, rng, exclude: Sequence[str] = ()) -> List[R.RolledTalent]:
    """docs/PULP.md 1.8 (see ``rules.random_talents``): talents in ``exclude`` are never rolled."""
    return R.random_talents(n, rng, exclude=exclude)


__all__ = ["ActingHero", "ArchetypeResult", "CampaignRecovery", "PulpActionResult", "PulpExpectation", "PulpPreview",
           "PulpService", "TalentChange", "TalentsResult", "random_talents"]
