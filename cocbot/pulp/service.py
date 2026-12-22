"""Pulp action transactions, spending, healing, wounds and Luck recovery.

HeroCreation and HeroTalents manage the sheet. LuckPreview resolves the acting
hero and the terms used both for confirmation and for the write. Actions use
request IDs to replay the recorded result from pulp_events."""
from __future__ import annotations

import dataclasses
import json
import sqlite3
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

from cocbot import event_kinds as ek
from cocbot.campaigns.carried import in_force
from cocbot.campaigns.membership import Forbidden
from cocbot.campaigns.roster import CampaignContext
from cocbot.campaigns.rules import CampaignRules
from cocbot.characters.collection import check_current, refuse_if_playing, touch
from cocbot.characters.models import Investigator
from engine.errors import InvalidState, ValidationError
from engine.text.i18n import Msg
from cocbot.pulp import rules as R
from cocbot.pulp.luck_preview import LuckPreview, PulpExpectation, _Hero, refuse_heal_marks
from cocbot.pulp.states import DEAD, held
from cocbot.rulesets import PULP


CAMPAIGN_REQUEST_SEP = "#"     # recover_luck_campaign stores request_id + "#" + investigator id per row
CAMPAIGN_RECOVERY_KIND = "recover_luck_campaign"   # the campaign-level row of one recovery request
RECOVERY_REPEAT_HOURS = 12      # a recovery this recent asks before it runs again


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
    sanity_loss_after: Optional[int] = None   # the loss that remains (the bot subtracts it from SAN)
    san_before: Optional[int] = None          # halve_sanity: SAN before and after; None on older events
    san_after: Optional[int] = None
    halved: bool = False
    resilient_points: int = 0
    round_number: Optional[int] = None
    next_round_cost: Optional[int] = None     # stay_conscious: Luck for the next round (1, 2, 4...)
    heal_kind: Optional[str] = None           # heal: first_aid, medicine or natural (2.15)
    heal_amount: int = 0                      # heal: hit points the healing gives (before the maximum)
    quick_healer: bool = False                # heal: the hero's Quick Healer talent counted
    talents_suspended: bool = False           # Quick Healer (heal) or Lucky (recovery) held, not counted
    medicine_success: bool = False            # heal: natural healing with a successful daily Medicine roll
    medicine_already_given: bool = False
    medicine_treated_today: bool = False
    applied: Optional[bool] = None            # heal: True when the HP were written (False only on older events)
    talent_key: Optional[str] = None
    talent_roll: Optional[int] = None         # Heavy Hitter: the attack roll the payment belongs to
    recovery_roll: Optional[int] = None       # recover_luck: the 1D100
    recovery_beat_luck: Optional[bool] = None
    recovery_dice: Tuple[int, ...] = ()
    lucky_die: Optional[int] = None
    luck_gain: int = 0                        # rolled gain (before the 99 limit)
    recovery_rule: Optional[str] = None       # recover_luck: "coc7e" for the standard 7e roll; None: Pulp
    private: bool = False                     # stored in detail_json; True only on older actions
    event_id: int = 0
    replayed: bool = False
    states: Tuple = ()                        # states the HP change removed (not stored; empty on a replay)
    hardened_half: Optional[int] = None       # loss after Mythos Hardened, before Resilient


@dataclass(frozen=True)
class CampaignRecovery:
    campaign_id: int
    results: Tuple[PulpActionResult, ...]
    skipped: Tuple[int, ...]                  # active participants with no Luck value
    replayed: bool = False
    dead: Tuple[str, ...] = ()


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


class PulpService(LuckPreview):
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
        ``expect``, then write and apply it atomically. A replay answers before any of this.
        ``any_ruleset``: the action also runs under standard 7e rules (Luck recovery)."""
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
            self._check_expected(expect, hero, outcome, all_luck=kind == "avoid_death")
            result = self._apply(actor_id, hero, kind, request_id, outcome, expect_rev=expect_rev)
            if in_tx is not None:         # what the spend pays for, in this transaction or not at all
                from engine.storage.one_tx import Shared
                in_tx(Shared(self.conn), result.event_id)
        except Exception:
            self.conn.rollback()
            raise
        self.conn.commit()
        return result

    @staticmethod
    def _check_expected(expect: Optional[PulpExpectation], hero: _Hero, outcome: Dict[str, object],
                        *, all_luck=False) -> None:
        """A fixed campaign price is part of the offer. An all-Luck payment varies with the balance."""
        if expect is None:
            return
        campaign = hero.ctx.campaign.id if hero.ctx else None
        if (hero.inv.id != expect.investigator_id or campaign != expect.campaign_id
                or outcome.get("talent_roll") != expect.target_roll
                or outcome.get("hardened_half") != expect.hardened_half):
            raise InvalidState(Msg("pulp_changed"))
        if not all_luck and hero.inv.luck - outcome["luck_after"] != expect.cost:
            raise InvalidState(Msg("con1c_fixed_price"))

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
            if kind == "stay_conscious":      # the round paid lifts the Unconscious mark held
                from cocbot.pulp.conscious import lift
                states = tuple(states) + tuple(lift(self.campaigns, campaign_id, inv.id, actor_id,  # type: ignore[arg-type]
                                                    int(outcome.get("round_number") or 1)))
            if san_changes:       # the event /adjust writes (player as actor), so the Keeper can revert it
                ev = self.campaigns._log(campaign_id, actor_id, ek.RESOURCE, inv.id, "san", san_before, san_after,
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
    def _outcome(terms: Dict[str, object], *keys: str) -> Dict[str, object]:
        """The action's outcome fields out of its terms (the preview-only numbers stay out)."""
        return {k: terms[k] for k in ("luck_after", *keys) if k in terms}

    # --- 2.2 It's Only a Scratch ------------------------------------------------------------------
    def scratch(self, actor_id: object, rng, guild_id: Optional[object] = None, channel_id: Optional[object] = None,
                request_id: Optional[object] = None,
                expect: Optional[PulpExpectation] = None, expect_rev: Optional[int] = None) -> PulpActionResult:
        """20 Luck for 1D6 hit points at once, never above the maximum. Refused at maximum hit
        points, where it would heal nothing (book p. 61: it answers damage taken)."""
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
        The roll itself is not changed and still fails. ``still``: a combat post's button's limits,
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
        turns halving off, Resilient works alone on the full loss. The remaining loss is subtracted
        from SAN (never below 0) in the same transaction; in a campaign it is logged as a ``resource`` event,
        as /adjust logs it, so the Keeper can revert the Sanity part. ``already_lost``, the Sanity the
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

    # --- talents with a fixed Luck cost (1.8) -----------------------------------------------------
    def talent_spend(self, actor_id: object, talent_key: str, guild_id: Optional[object] = None,
                     channel_id: Optional[object] = None, request_id: Optional[object] = None,
                     expect: Optional[PulpExpectation] = None, expect_rev: Optional[int] = None,
                     in_tx: Optional[Callable[[object, int], None]] = None) -> PulpActionResult:
        """Spend a talent's fixed Luck cost (e.g. Tough Guy 10); the hero must have the talent. in_tx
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
        inside one the campaign's investigator gets them too, logged in the campaign history. One pulp_events row, idempotent on
        ``request_id``; no Luck is spent (the hero's Luck must be known, as for every action)."""
        if kind not in R.HEAL_KINDS:
            raise ValidationError(Msg("pulp_number_invalid", field="kind"))

        def plan(hero: _Hero, luck: int) -> Dict[str, object]:
            hp, hp_max = self.hit_points(hero.inv)
            refuse_heal_marks(self.conn, hero, kind)          # dying needs First Aid; Dead heals nothing
            if hero.ctx is not None and kind in ("medicine", "first_aid"):
                from cocbot.campaigns.wounds import treatment_day
                treatment_day(self.conn, hero.ctx.campaign.id, hero.inv.id, kind, extreme=extreme)
            quick = "quick_healer" in hero.inv.talents
            from cocbot.pulp.amnesia import held as suspension      # not applied while suspended
            off = quick and kind == "natural" and suspension(self.conn, hero.inv.id) is not None
            quick = quick and not off
            from cocbot.pulp.judged import medicine_status
            daily = bool(medicine_success) and kind == "natural"
            treated = given = False
            if daily and hero.ctx is not None:
                _, treated, given = medicine_status(self.conn, hero.ctx.campaign.id, hero.inv.id)
            bonus = daily and not treated and not given
            h = R.healing(kind, rng, extreme=bool(extreme), quick_healer=quick, medicine_success=bonus)
            after = max(hp, min(hp_max, hp + h.amount))     # a gain is never negative, never past the maximum
            return {"luck_after": luck, "hp_before": hp, "hp_after": after, "hp_max": hp_max, "dice": h.dice,
                    "heal": after - hp, "heal_kind": kind, "heal_amount": h.amount, "quick_healer": quick,
                    "talents_suspended": off,
                    "medicine_success": bonus, "medicine_already_given": given, "medicine_treated_today": treated,
                    "applied": True}
        return self._run(actor_id, guild_id, channel_id, "heal", request_id, plan, expect_rev=expect_rev)

    # --- 2.16 a wound on the personal sheet ----------------------------------------------
    def wound_personal(self, actor_id: object, damage: int, guild_id: Optional[object] = None,
                       channel_id: Optional[object] = None, *, planned=None, expected=None,
                       source="wound") -> Tuple[R.WoundOutcome, int]:
        """`/pulp wound` with apply, outside any campaign: the outcome of one hit (worked out on the HP read under
        the lock) and the HP now, lowered by ``damage`` (never below 0). Damage 0 writes nothing. A campaign
        participant's wound goes through /adjust's writer instead (apps/discord_bot/play/luck/pulp_cog.py)."""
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
        """The Pulp roll (2.9) under Pulp rules; the standard 7e roll (Keeper Rulebook p. 99) otherwise.
        suspended: the hero's talents are suspended by Amnesia, so Lucky's die is not added (said)."""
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
        """Standard 7e recovery belongs to the optional rule for spending Luck (Keeper Rulebook p. 99), so
        it follows the campaign's Luck spending switch. Pulp recovery is a core rule and always runs."""
        if rules.ruleset != PULP and not rules.luck_spending:
            raise InvalidState(Msg("lk_recover_off"))

    def last_recovery(self, *, investigator_id: Optional[int] = None,
                      campaign_id: Optional[int] = None) -> Optional[Tuple[str, str]]:
        """(created_at, user_id) of the latest Luck recovery made in the last twelve hours, for one
        investigator (any recovery of it, the Keeper's included) or for a whole campaign (the Keeper's run);
        None when there is none. The bot knows no sessions: twelve hours stands in for one."""
        event = self.recent_recovery_event(investigator_id=investigator_id, campaign_id=campaign_id)
        return event[:2] if event else None

    def recent_recovery_event(self, *, investigator_id=None, campaign_id=None):
        """Include the event id so two recoveries by one Keeper in the same second stay distinct."""
        if campaign_id is not None:
            where, args = "kind=? AND campaign_id=?", (CAMPAIGN_RECOVERY_KIND, int(campaign_id))
        else:
            where, args = "kind='recover_luck' AND investigator_id=?", (int(investigator_id),)  # type: ignore[arg-type]
        row = self.conn.execute(
            f"SELECT created_at, user_id, event_id FROM pulp_events WHERE {where} AND utc_epoch(created_at) >= "
            f"utc_epoch(strftime('%Y-%m-%dT%H:%M:%fZ','now','-{RECOVERY_REPEAT_HOURS} hours')) ORDER BY event_id DESC LIMIT 1",
            args).fetchone()
        return None if row is None else (str(row[0]), str(row[1]), row[2])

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
            if any(mark.state_key == DEAD for mark in in_force(self.conn, hero.inv.id)[1]):
                raise InvalidState(Msg("s3_rec_refused_dead"))
            self._recovery_allowed(hero.rules)
            return self._recovery_outcome(hero.inv, luck, rng, hero.rules, self._suspended(hero.inv.id))
        return self._run(actor_id, guild_id, channel_id, "recover_luck", request_id, plan, expect_rev=expect_rev,
                         any_ruleset=True)

    def recover_luck_campaign(self, actor_id: object, campaign_id: int, rng,
                              request_id: Optional[object] = None) -> CampaignRecovery:
        """A Keeper or assistant rolls Luck recovery for every active participant at once, in join
        order (one transaction), in an active campaign only. Dead participants and those with no Luck value are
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
                                            tuple(int(i) for i in detail.get("skipped", [])), replayed=True,
                                            dead=tuple(detail.get("dead", ())))
            if camp.status != "active":
                raise InvalidState(Msg("pulp_campaign_inactive"))
            prefix = None if request_id is None else f"{request_id}{CAMPAIGN_REQUEST_SEP}"
            version, rules = self.campaigns.channel_rules(camp.id)
            self._recovery_allowed(rules)       # a standard 7e campaign rolls the 7e recovery
            results: List[PulpActionResult] = []
            skipped: List[int] = []
            dead = []
            for p in self.campaigns.active_participants(camp.id):
                inv = self.campaigns._view(p)
                if DEAD in held(self.conn, camp.id, inv.id):
                    dead.append(inv.name)
                    continue
                if inv.luck is None:
                    skipped.append(p.investigator_id)
                    continue
                ctx = CampaignContext(camp, inv, p, rules, version)
                hero = _Hero(inv, ctx, rules)
                outcome = self._recovery_outcome(inv, int(inv.luck), rng, rules, self._suspended(inv.id))
                key = None if prefix is None else f"{prefix}{p.investigator_id}"
                results.append(self._apply(actor_id, hero, "recover_luck", None, outcome, request_key=key))
            detail = {"event_ids": [r.event_id for r in results], "skipped": skipped}
            if dead:
                detail["dead"] = dead
            self.conn.execute(
                "INSERT INTO pulp_events (user_id, investigator_id, campaign_id, kind, luck_before, luck_after, "
                "detail_json, request_id) VALUES (?, NULL, ?, ?, NULL, NULL, ?, ?)",
                (str(actor_id), camp.id, CAMPAIGN_RECOVERY_KIND,
                 json.dumps(detail, sort_keys=True),
                 None if request_id is None else str(request_id)))
        except Exception:
            self.conn.rollback()
            raise
        self.conn.commit()
        return CampaignRecovery(camp.id, tuple(results), tuple(skipped), dead=tuple(dead))


__all__ = ["CampaignRecovery", "PulpActionResult", "PulpService"]
