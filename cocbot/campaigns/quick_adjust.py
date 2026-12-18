"""Lane Rs1: the one writer behind `/adjust` (a player's own investigator) and `/keeper adjust` (the Keepers).

Both commands change a campaign investigator's HP, MP, Sanity or Luck with the grammar the Keeper Console's Adjust
form takes (`7` sets, `+2` / `-3` change, blank keeps; `cocbot.ui.keeper_text.parse_adjust`). Everything happens in
one transaction that takes the write lock before it reads (as the Pulp actions do): who may act is decided, the stored
values are read (capped as every reader caps them), each field's new value is worked out from the value read there,
checked, written, and logged as one ``resource`` campaign event per changed field, exactly as the Keeper's adjust logs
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
    RESOURCES,
    Campaign,
    CampaignService,
    resource_max,
    resource_value,
)
from cocbot.characters.models import Investigator
from cocbot.characters.service import InvalidState, NotFound, ValidationError
from cocbot.i18n import Msg
from cocbot.ui.keeper_text import parse_adjust


@dataclass(frozen=True)
class QuickChange:
    field: str
    old: int
    new: int
    maximum: int
    asked: Optional[int]        # the signed change asked for (a relative input), None for a set value

    @property
    def applied(self) -> int:
        return self.new - self.old

    @property
    def stopped(self) -> bool:
        """A relative change that stopped at 0 or the maximum."""
        return self.asked is not None and self.asked != self.applied


@dataclass(frozen=True)
class QuickResult:
    campaign: Campaign
    investigator: Investigator          # the campaign view, as read before the change
    changes: Tuple[QuickChange, ...]    # empty: nothing was written
    reason: Optional[str]
    # the campaign's ruleset, read under the lock from the rules every campaign reader uses (CampaignService
    # .channel_rules, as CampaignService.context does): /pulp wound answers for a participant exactly when it is Pulp
    ruleset: str = ""


# (campaign, the campaign view of the investigator) for the caller, decided inside the transaction
Resolver = Callable[[CampaignService], Tuple[Campaign, Investigator]]


def _relative(text: Optional[str]) -> bool:
    t = (text or "").strip().replace(" ", "")
    return bool(t) and t[0] in "+-"


def quick_adjust(conn: sqlite3.Connection, actor_id: object, resolve: Resolver,
                 raw: Mapping[str, Optional[str]], reason: Optional[str] = None) -> QuickResult:
    """The writer. ``raw`` maps hp/mp/san/luck to the text typed (None or blank: the field is left alone)."""
    svc = CampaignService(conn)
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        camp, inv = resolve(svc)
        ruleset = svc.channel_rules(camp.id)[1].ruleset
        clean = svc._clean_reason(reason)
        given = {f: raw.get(f) for f in RESOURCES if (raw.get(f) or "").strip()}
        current = {f: resource_value(inv, f) for f in RESOURCES}
        targets = parse_adjust(given, current)          # the grammar, against the values read under the lock
        changes: List[QuickChange] = []
        for field, target in targets.items():
            maximum = resource_max(inv, field)
            if maximum is None:
                raise InvalidState(Msg("resource_unknown_max", field=field.upper()))
            old = current[field]
            if old is None:
                raise InvalidState(Msg("resource_unknown_max", field=field.upper()))
            if _relative(given[field]):
                asked: Optional[int] = target - old
                new = max(0, min(maximum, target))
            else:
                if not 0 <= target <= maximum:
                    raise ValidationError(Msg("resource_out_of_range", field=field.upper(), max=maximum,
                                              value=target))
                asked, new = None, target
            if new != old:
                changes.append(QuickChange(field, old, new, maximum, asked))
        for c in changes:
            cur = conn.execute(f"UPDATE campaign_investigators SET {c.field}=?, "
                               f"updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                               f"WHERE campaign_id=? AND investigator_id=? AND status='active'",
                               (c.new, camp.id, inv.id))
            if cur.rowcount != 1:                         # cannot happen under the lock; never write half
                raise InvalidState(Msg("not_in_campaign"))
            svc._log(camp.id, actor_id, "resource", inv.id, c.field, c.old, c.new, clean)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return QuickResult(camp, inv, tuple(changes), clean, ruleset)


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
                  raw: Mapping[str, Optional[str]], reason: Optional[str] = None) -> QuickResult:
    """`/adjust`: the caller's own investigator in this channel's campaign, exactly the people
    CampaignService.context gives a campaign view to."""
    def resolve(svc: CampaignService) -> Tuple[Campaign, Investigator]:
        ctx = svc.context(user_id, channel_id)
        if ctx is None:
            raise InvalidState(player_refusal(svc, user_id, channel_id))
        return ctx.campaign, ctx.investigator
    return quick_adjust(conn, user_id, resolve, raw, reason)


def keeper_adjust(conn: sqlite3.Connection, actor_id: object, campaign_id: int, investigator_id: int,
                  raw: Mapping[str, Optional[str]], reason: Optional[str] = None) -> QuickResult:
    """`/keeper adjust`: one active participant of a campaign ``actor_id`` is a Keeper or assistant of."""
    def resolve(svc: CampaignService) -> Tuple[Campaign, Investigator]:
        entry = svc.entry(actor_id, campaign_id, investigator_id)      # Keeper roles; an active participant
        return svc.require_keeper(actor_id, campaign_id), entry.investigator
    return quick_adjust(conn, actor_id, resolve, raw, reason)


def find_investigator(svc: CampaignService, actor_id: object, campaign_id: int, text: object) -> int:
    """The investigator `/keeper adjust` names: a number is the investigator's id (an autocomplete pick sends it),
    else the name of exactly one active participant, in any letter case. The roster is the Keepers' (Keeper roles)."""
    value = " ".join(str(text or "").split())
    roster = svc.roster(actor_id, campaign_id)
    if value.isascii() and value.isdigit():
        return int(value)
    found = [e.investigator.id for e in roster if e.investigator.name.casefold() == value.casefold()]
    if len(found) != 1:
        raise NotFound(Msg("qa_no_such_investigator", name=value[:80]))
    return found[0]


def refuse_if_changed(svc: CampaignService, actor_id: object, campaign_id: int, investigator_id: int,
                      seen: Mapping[str, Optional[int]]) -> None:
    """R5: the Keeper Console's Adjust form refuses when a field it is about to change no longer has the value the
    form showed when it opened (a player's `/adjust` in between); nothing is saved."""
    inv = svc.entry(actor_id, campaign_id, investigator_id).investigator
    for field, value in seen.items():
        current = resource_value(inv, field)
        if current != value:
            raise InvalidState(Msg("changed_while_confirming", field=field.upper(), current=current,
                                   expected=value))


__all__ = ["QuickChange", "QuickResult", "find_investigator", "keeper_adjust", "player_adjust", "player_refusal",
           "quick_adjust", "refuse_if_changed"]
