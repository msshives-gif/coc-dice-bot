"""Sweep P: low-pulp hit points for a hero already finished (Pulp Cthulhu p. 42; docs/PULP.md "Low-pulp hit points").

A campaign's rule (CampaignRules.pulp_low_hp) decides it for the Pulp drafts made for that campaign, at Finish
(cocbot.characters.service, cocbot.campaigns.creation.low_hp_in_force). A hero finished before, or elsewhere, keeps
its own setting until a Keeper of a campaign it plays in applies the setting to it here: one participant at a time,
logged in the campaign history (kind "sw_p_low_hp": old and new maximum, the hit points before and after in the
reason) and posted by the command. Fix run FX13P (ours): the damage taken is kept across the change (20 of 24
becomes 8 of 12, and back again 20 of 24), never below 1 by this command (a hero at 0 stays at 0); the post says
when it stopped at 1. The new current hit points are also logged as an ordinary hit-point change ("resource", field
"hp"), so History and the rules that look for later hit-point changes see it.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, replace
from typing import Optional

from cocbot.campaigns.service import NON_INJURY_REF, CampaignService
from cocbot.characters.models import STATUS_READY
from cocbot.characters.service import InvalidState, touch
from cocbot.db import repo_investigators as repo
from cocbot.i18n import Msg

KIND = "sw_p_low_hp"


@dataclass(frozen=True)
class LowHpResult:
    campaign_name: str
    name: str
    on: bool
    max_before: int
    max_after: int
    hp_before: int
    hp_after: int
    event_id: int
    clamped: Optional[int] = None     # fx13p: the value keeping the damage would have given, when it was below 1


def keeper_set_low_hp(conn: sqlite3.Connection, actor_id: object, campaign_id: int, investigator_id: int,
                      on: bool) -> LowHpResult:
    """Apply (on) or take off low-pulp hit points for one active participant, as a Keeper of the campaign."""
    svc = CampaignService(conn)
    entry = svc.entry(actor_id, campaign_id, investigator_id)      # Keeper roles; an active participant
    camp = svc.require_keeper(actor_id, campaign_id)
    inv = entry.investigator
    if not inv.is_pulp:
        raise InvalidState(Msg("sw_p_low_hp_not_pulp", name=inv.name))
    if inv.status != STATUS_READY:
        raise InvalidState(Msg("sw_p_low_hp_draft", name=inv.name))
    if bool(inv.low_pulp_hp) == bool(on):
        raise InvalidState(Msg("sw_p_low_hp_same_on" if on else "sw_p_low_hp_same_off", name=inv.name))
    before_max = int(inv.derived().hp_max or 0)
    after_max = int(replace(inv, low_pulp_hp=bool(on)).derived().hp_max or 0)
    hp_before = int(inv.hp or 0)
    kept = after_max - max(0, before_max - hp_before)          # fx13p: the damage taken stays taken
    clamped = None
    if hp_before <= 0:                                          # ours: a hero at 0 stays at 0 (its state stands)
        hp_after = hp_before
    elif kept >= 1:
        hp_after = min(kept, after_max)
    else:
        hp_after, clamped = 1, kept                             # never below 1 by this command
    with svc._tx():
        touch(conn, inv.id, None)
        repo.update(conn, inv.id, {"low_pulp_hp": 1 if on else 0, "hp_current": hp_after})
        ev = svc._log(campaign_id, actor_id, KIND, investigator_id=inv.id, field="hp_max", old=before_max,
                      new=after_max, reason=f"HP {hp_before} → {hp_after}")
        if hp_after != hp_before:                               # fx13p: an ordinary logged hit-point change
            svc._log(campaign_id, actor_id, "resource", inv.id, "hp", hp_before, hp_after, ref_id=NON_INJURY_REF)
        from cocbot.pulp.states import reconcile
        reconcile(svc, campaign_id, inv.id, hp_after, actor_id)
    return LowHpResult(camp.name, inv.name, bool(on), before_max, after_max, hp_before, hp_after, int(ev), clamped)


__all__ = ["KIND", "LowHpResult", "keeper_set_low_hp"]
