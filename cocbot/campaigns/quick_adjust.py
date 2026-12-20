"""The shared resource writer behind `/adjust` (a player's own investigator) and `/keeper adjust` (the Keepers).

Both commands change a participating investigator's own HP, MP, Sanity or Luck with the grammar the Keeper Console's Adjust
form takes (`7` sets, `+2` / `-3` change, blank keeps; `cocbot.ui.keeper_text.parse_adjust`). Everything happens in
one transaction that takes the write lock before it reads (as the Pulp actions do): who may act is decided, the stored
values are read (capped as every reader caps them), each field's new value is worked out from the value read there,
checked, logged and written as one ``resource`` campaign event per changed field, exactly as the Keeper's adjust logs
it, so the Keeper's History and Revert work on it unchanged. A refusal writes nothing.

A relative change that would pass 0 or the maximum stops there; the result keeps how much was asked and how much was
applied. A value set outside 0..maximum is refused, as the Keeper's adjust refuses it.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Callable, List, Mapping, Optional, Tuple

from cocbot.campaigns.service import (
    KEEPER_ROLES,
    MP_CEILING,
    QUIET_REF,
    RESOURCES,
    Campaign,
    CampaignService,
    resource_max,
    resource_value,
)
from cocbot.characters.models import Investigator
from cocbot.characters.service import InvalidState, NotFound, ValidationError
from cocbot.i18n import Msg
from cocbot.campaigns.hits import Receipt
from cocbot.ui.keeper_text import parse_adjust


@dataclass(frozen=True)
class QuickChange:
    field: str
    old: int
    new: int
    maximum: int
    asked: Optional[int]        # the signed change asked for (a relative input), None for a set value
    refused_dead: bool = False

    @property
    def applied(self) -> int:
        return self.new - self.old

    @property
    def stopped(self) -> bool:
        """A relative change that stopped at 0 or the maximum."""
        return self.asked is not None and self.asked != self.applied

    @property
    def loss(self) -> int:
        from cocbot.campaigns.hits import loss
        return loss(self.old, self.new, self.asked)


@dataclass(frozen=True)
class QuickResult:
    campaign: Campaign
    investigator: Investigator          # the investigator, as read before the change
    changes: Tuple[QuickChange, ...]    # lane Un-c: also a relative change fully stopped at a bound (applied 0)
    reason: Optional[str]
    # the campaign's ruleset, read under the lock from the rules every campaign reader uses (CampaignService
    # .channel_rules, as CampaignService.context does): /pulp wound answers for a participant exactly when it is Pulp
    ruleset: str = ""
    states: Tuple = ()                  # lane S1: cocbot.pulp.states.StateChange, the states the change set or removed
    hp_event_id: Optional[int] = None   # lane S1: the campaign event of the HP change (the hit), when one was written
    san_event: Optional[int] = None     # lane S2: the SAN change's campaign event (cocbot.campaigns.sanity_day)
    zero_hit: Optional[int] = None      # a hit on someone already at 0 hit points: its size (judged, not written)
    # batch 16 N-4 (cocbot.campaigns.hardened): the hero held Mythos Hardened when a Sanity loss was written as typed,
    # and the loss written now set the mark
    hardened: bool = False
    hardened_set: bool = False
    # fix FX16N, N-2: a loss the bot rolled (rolled=True) that Mythos Hardened halved: (as rolled, as written)
    halved: Optional[Tuple[int, int]] = None
    luck_event: Optional[int] = None
    prior_hp: Optional["QuickResult"] = None
    receipt: Optional[Receipt] = None

    @property
    def written(self) -> bool:
        """Whether anything was written (a change fully stopped at a bound writes nothing)."""
        return any(c.applied for c in self.changes)

    @property
    def posted(self) -> bool:
        """Whether the change is a table event: something written, or a hit on a hero at 0 that was judged (it may
        set a state, or say that it changes nothing)."""
        return self.written or self.zero_hit is not None


# (campaign, the campaign view of the investigator) for the caller, decided inside the transaction
Resolver = Callable[[CampaignService], Tuple[Campaign, Investigator]]
After = Callable[[CampaignService, Campaign, Investigator, Tuple["QuickChange", ...]], None]


def _relative(text: Optional[str]) -> bool:
    t = (text or "").strip().replace(" ", "")
    return bool(t) and t[0] in "+-"


def quick_adjust(conn: sqlite3.Connection, actor_id: object, resolve: Resolver,
                 raw: Mapping[str, Optional[str]], reason: Optional[str] = None, quiet: bool = False,
                 after: Optional[After] = None, mp_over: bool = False, rolled: bool = False,
                 magic_hit: bool = False, prior_hp: Optional[QuickResult] = None,
                 hp_ref: Optional[int] = None, *, source="typed", expected=None, planned=None,
                 continuation=False, reduce=None) -> QuickResult:
    """The writer. ``raw`` maps hp/mp/san/luck to the text typed (None or blank: the field is left alone).
    ``after`` runs last inside the same transaction, with what was read and the changes written.
    ``mp_over`` (a Keeper's change): magic points may go above the maximum, up to MP_CEILING (Keeper
    Rulebook p. 176); otherwise a gain stops at the maximum, or at the points held when they are above it already.
    ``rolled``: the Sanity loss in raw is one the bot rolled (a table result, a Psychoanalysis
    fumble), so Mythos Hardened halves it here, under the lock (cocbot.campaigns.hardened.halved_loss); a typed loss
    is written as typed. For HP, hp_ref identifies the original hit on recalculation so the
    treatment period still starts on that day."""
    svc = CampaignService(conn)
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        camp, inv = resolve(svc)
        if expected:
            check_resources(inv, expected)
        ruleset = svc.channel_rules(camp.id)[1].ruleset
        clean = svc._clean_reason(reason)
        if quiet:
            from cocbot.db.sheet_outbox import typed
            typed(clean, quiet=True)
        given = {f: raw.get(f) for f in RESOURCES if (raw.get(f) or "").strip()}
        from cocbot.campaigns import hardened as H
        halved: Optional[Tuple[int, int]] = None
        lost_text = (given.get("san") or "").replace(" ", "")
        if rolled and lost_text.startswith("-") and lost_text[1:].isdigit():
            half, was = H.halved_loss(conn, camp.id, inv.id, int(lost_text[1:]))
            if was:
                halved, given["san"] = (int(lost_text[1:]), half), f"-{half}"
        current = {f: resource_value(inv, f) for f in RESOURCES}
        targets = parse_adjust(given, current)
        from cocbot.campaigns import hits
        skip_hit = (source == "typed" and not magic_hit and "hp" in targets
                    and hits.skip_dead_damage(conn, camp.id, inv, given))
        if reduce and not skip_hit and "hp" in targets and current["hp"] is not None:
            damage = hits.loss(current["hp"], targets["hp"])
            if damage:
                planned = hits.plan(conn, camp.id, inv, source, damage, reduce=reduce)
                targets["hp"] = current["hp"] - planned.damage
                given["hp"] = f"-{planned.damage}"
        changes: List[QuickChange] = []
        states: tuple = ()
        hp_event: Optional[int] = None
        san_event: Optional[int] = None
        luck_event: Optional[int] = None
        for field, target in targets.items():
            maximum = resource_max(inv, field)
            if maximum is None:
                raise InvalidState(Msg("resource_unknown_max", field=field.upper()))
            old = current[field]
            if old is None:
                raise InvalidState(Msg("resource_unknown_max", field=field.upper()))
            top = maximum
            if field == "mp":           # points above the maximum (Keeper Rulebook p. 176)
                top = MP_CEILING if mp_over else max(maximum, old)
            if _relative(given[field]):
                asked: Optional[int] = target - old
                new = max(0, min(top, target))
            else:
                if not 0 <= target <= top:
                    raise ValidationError(Msg("resource_out_of_range", field=field.upper(), max=top,
                                              value=target))
                asked, new = None, target
            if field == "hp" and skip_hit and target < old:
                changes.append(QuickChange(field, old, old, maximum, target - old, refused_dead=True))
            elif new != old or asked:             # a change fully stopped at a bound is listed too
                changes.append(QuickChange(field, old, new, maximum, asked))
        if any(c.field == "hp" and c.new > c.old for c in changes):
            from cocbot.pulp.states import con_zero_refusal     # CON 0 is death
            why = con_zero_refusal(svc, camp.id, inv.id)
            if why is not None:
                raise InvalidState(why)
        if any(c.field == "san" and c.new > c.old for c in changes):
            from cocbot.campaigns.sanity_day import gain_refusal     # no gain while Permanently insane
            why = gain_refusal(conn, camp.id, inv.id, inv.name)
            if why is not None:
                raise InvalidState(why)
        zero_hit: Optional[int] = None
        if magic_hit and not (any(c.field == "hp" and c.loss for c in changes)
                              and any(c.field == "mp" and c.new == 0 and c.stopped for c in changes)):
            raise InvalidState(Msg("fx17c3_magic_changed"))
        receipt = planned
        if planned and not planned.damage and planned.policy.wounds:
            receipt = hits.apply(svc, camp.id, inv, actor_id, planned.source, planned.amount,
                                 expected=expected or {"hp": inv.hp}, planned=planned,
                                 reason=clean, ref=QUIET_REF if quiet else hp_ref)
            hp_event = receipt.event
        for c in changes:
            ref = QUIET_REF if quiet else None
            if c.field == "hp":
                if c.refused_dead or (not c.applied and not c.loss):
                    continue
                kind = source if c.loss else "heal"
                if magic_hit:
                    kind = "redo_cost" if hp_ref else "shortfall"
                receipt = hits.apply(svc, camp.id, inv, actor_id, kind, c.loss, expected=expected or {"hp": c.old},
                                     reason=clean, ref=ref if quiet else hp_ref, target=c.new, planned=planned,
                                     continuation=continuation or bool(prior_hp and prior_hp.hp_event_id))
                if receipt.question:
                    raise InvalidState(Msg("fx18w_need_answer" if receipt.question == "zero" else "pulp_changed"))
                states, hp_event = receipt.marks, receipt.event
                if c.old == 0 and c.loss:
                    zero_hit = c.loss
                continue
            if magic_hit and c.field == "mp":
                damage = next(x.loss for x in changes if x.field == "hp")
                conn.execute("UPDATE campaign_events SET mp_before=?, magic_after=?, magic_damage=? WHERE event_id=?",
                             (c.old, prior_hp.hp_event_id if prior_hp else None, damage, hp_event))
                if c.applied:
                    svc._set_value(camp.id, inv.id, "mp", c.new, actor_id, source=hp_event)
                continue
            if not c.applied:
                continue
            ev = svc._log(camp.id, actor_id, "resource", inv.id, c.field, c.old, c.new, clean, ref_id=ref)
            svc._set_value(camp.id, inv.id, c.field, c.new, actor_id, source=ev)
            if c.field == "san":
                san_event = ev
            elif c.field == "luck":
                luck_event = ev
        lost = any(c.field == "san" and c.applied < 0 for c in changes)
        was_hardened = lost and not rolled and H.applies(conn, camp.id, inv.id)     # a typed loss
        if after is not None:
            after(svc, camp, inv, tuple(changes))
        hardened_set = lost and H.check(svc, camp.id, inv.id, actor_id)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    if prior_hp:
        changes = [*prior_hp.changes, *changes]
        states = prior_hp.states + states
    return QuickResult(camp, inv, tuple(changes), clean, ruleset, states, hp_event, san_event, zero_hit,
                       was_hardened, hardened_set, halved, luck_event, prior_hp, receipt)


# --- who may act --------------------------------------------------------------------------------------------------

def player_refusal(svc: CampaignService, user_id: object, channel_id: Optional[object]) -> Msg:
    """Why ``user_id`` has no investigator to change here (called only when CampaignService.context gave none)."""
    camp = svc.campaign_for_channel(channel_id)
    if camp is None:
        return Msg("qa_no_campaign")
    if svc.role_of(camp.id, user_id) in KEEPER_ROLES:
        return Msg("qa_use_keeper")
    return Msg("qa_not_participant")


def player_adjust(conn: sqlite3.Connection, user_id: object, channel_id: Optional[object],
                  raw: Mapping[str, Optional[str]], reason: Optional[str] = None, **hit) -> QuickResult:
    """`/adjust`: the caller's own investigator in this channel's campaign, exactly the people
    CampaignService.context gives a campaign view to."""
    def resolve(svc: CampaignService) -> Tuple[Campaign, Investigator]:
        ctx = svc.context(user_id, channel_id)
        if ctx is None:
            raise InvalidState(player_refusal(svc, user_id, channel_id))
        return ctx.campaign, ctx.investigator
    from cocbot.db.sheet_outbox import typed
    typed(reason)
    return quick_adjust(conn, user_id, resolve, raw, reason, **hit)


def keeper_adjust(conn: sqlite3.Connection, actor_id: object, campaign_id: int, investigator_id: int,
                  raw: Mapping[str, Optional[str]], reason: Optional[str] = None, quiet: bool = False,
                  rolled: bool = False, **hit) -> QuickResult:
    """`/keeper adjust`: one active participant of a campaign ``actor_id`` is a Keeper or assistant of."""
    def resolve(svc: CampaignService) -> Tuple[Campaign, Investigator]:
        entry = svc.entry(actor_id, campaign_id, investigator_id)      # Keeper roles; an active participant
        return svc.require_keeper(actor_id, campaign_id), entry.investigator
    from cocbot.db.sheet_outbox import typed
    if not rolled and hit.get("source", "typed") == "typed":
        typed(reason, quiet)
    return quick_adjust(conn, actor_id, resolve, raw, reason, quiet, mp_over=True, rolled=rolled, **hit)


def find_investigator(svc: CampaignService, actor_id: object, campaign_id: int, text: object) -> int:
    """The investigator `/keeper adjust` names: a number is the investigator's id (an autocomplete pick sends it),
    else the name of exactly one active participant, in any letter case. The roster is the Keepers' (Keeper roles)."""
    value = " ".join(str(text or "").split())
    svc.require_keeper(actor_id, campaign_id)           # fix run FX13K, K-1: an ended campaign says so
    roster = svc.roster(actor_id, campaign_id)
    if value.isascii() and value.isdigit():
        if int(value) >= 2 ** 63:                       # lane Un-c: more than the database holds: not found
            raise NotFound(Msg("qa_no_such_investigator", name=value[:80]))
        return int(value)
    found = [e for e in roster if e.investigator.name.casefold() == value.casefold()]
    if len(found) > 1:                                  # lane Un-c: a name two participants share
        listed = ", ".join(f"#{e.investigator.id} <@{e.participant.user_id}>" for e in found)
        raise NotFound(Msg("un_name_shared", name=value[:80], list=listed))
    if not found:
        raise NotFound(Msg("qa_no_such_investigator", name=value[:80]))
    return found[0].investigator.id


def refuse_if_changed(svc: CampaignService, actor_id: object, campaign_id: int, investigator_id: int,
                      seen: Mapping[str, Optional[int]]) -> None:
    """R5: the Keeper Console's Adjust form refuses when a field it is about to change no longer has the value the
    form showed when it opened (a player's `/adjust` in between); nothing is saved."""
    inv = svc.entry(actor_id, campaign_id, investigator_id).investigator
    check_resources(inv, seen)


def check_resources(inv: Investigator, seen: Mapping[str, Optional[int]]) -> None:
    """Compare only the resources this answer would write, on the freshly resolved sheet."""
    for field, value in seen.items():
        current = resource_value(inv, field)
        if current != value:
            raise InvalidState(Msg("changed_while_confirming", field=Msg(f"res_{field}"), current=current,
                                   expected=value))


__all__ = ["QuickChange", "QuickResult", "check_resources", "find_investigator", "keeper_adjust", "player_adjust", "player_refusal",
           "quick_adjust", "refuse_if_changed"]
