"""Campaign adjustments and the Luck and Pulp writers used inside play transactions."""
from __future__ import annotations

from typing import Dict, List, Optional

from cocbot import event_kinds as ek
from cocbot.campaigns.records import COLUMNS, MP_CEILING, RESOURCES, ResourceChange, resource_max, resource_value
from cocbot.campaigns.roster import CampaignContext, CampaignRoster
from engine.storage.one_tx import one_tx
from engine.errors import InvalidState, ValidationError
from engine.text.i18n import Msg


class CampaignChanges(CampaignRoster):
    """Write changes on the roster connection. No subclass methods are needed."""

    def _set_value(self, campaign_id: int, investigator_id: int, field: str, value: Optional[int],
                   actor_id: object = None, *, source: Optional[int] = None) -> int:
        """Write one of the investigator's current values for a campaign writer, only while it is an active
        participant of an active campaign there; returns 1, else refuses (nothing written). No revision moves
        (docs/PULP.md). Every Sanity write here then reads Mythos Hardened's condition (the mark is
        set by actor_id; cocbot.campaigns.hardened.after_change)."""
        if field == "hp":
            raise ValueError("Use campaigns.hits for HP")
        n = self.conn.execute(
            f"UPDATE investigators SET {COLUMNS[field]}=?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
            f"WHERE investigator_id=? AND EXISTS (SELECT 1 FROM campaign_investigators ci JOIN campaigns c "
            f"ON c.campaign_id = ci.campaign_id WHERE ci.campaign_id=? AND ci.investigator_id=? "
            f"AND ci.status='active' AND c.status='active')",
            (value, int(investigator_id), int(campaign_id), int(investigator_id))).rowcount
        if n != 1:                                  # an archived campaign writes nothing
            raise InvalidState(Msg("not_in_campaign"))
        if field == "san":
            from cocbot.campaigns import hardened
            if actor_id is None:
                p = self._participant(campaign_id, investigator_id)
                actor_id = p.user_id if p is not None else None
            hardened.after_change(self, campaign_id, investigator_id, actor_id, source)
        return n

    def preview_adjust(self, actor_id: object, campaign_id: int, investigator_id: int,
                       values: Dict[str, int]) -> List[ResourceChange]:
        """Validate new absolute values; nothing is saved."""
        entry = self.entry(actor_id, campaign_id, investigator_id)
        inv = entry.investigator
        changes = []
        for field, new in values.items():
            if field not in RESOURCES:
                raise ValidationError(Msg("unknown_resource", field=field))
            maximum = resource_max(inv, field)
            if maximum is None:
                raise InvalidState(Msg("resource_unknown_max", field=field.upper()))
            top = MP_CEILING if field == "mp" else maximum      # a Keeper's change, above the maximum
            if not isinstance(new, int) or not 0 <= new <= top:
                raise ValidationError(Msg("resource_out_of_range", field=field.upper(), max=top,
                                          value=new))
            old = resource_value(inv, field)
            if old != new:
                changes.append(ResourceChange(field, old, new, maximum))
        return changes

    def adjust(self, actor_id: object, campaign_id: int, investigator_id: int, values: Dict[str, int],
               reason: Optional[str] = None, confirmed: bool = False,
               expected: Optional[Dict[str, Optional[int]]] = None,
               losses: Optional[Dict[str, int]] = None) -> List[ResourceChange]:
        """Set the investigator's values from the campaign (absolute). Decreases and reaching 0 require ``confirmed``.

        ``expected`` holds the values the Keeper saw when previewing; if any has
        changed since (another Keeper, a revert), nothing is saved. ``losses`` (the Console's relative input): the
        drop typed for a field, which is the hit for HP (all of it, where it stopped at 0); a hit on a Pulp hero
        already at 0 is judged by campaigns.hits in either ruleset.
        """
        reason = self._clean_reason(reason)
        from cocbot.campaigns.quick_adjust import keeper_adjust
        with one_tx(self.conn) as tx:
            if expected:
                from cocbot.campaigns.quick_adjust import refuse_if_changed
                refuse_if_changed(self, actor_id, campaign_id, investigator_id, expected)
            changes = self.preview_adjust(actor_id, campaign_id, investigator_id, values)
            zero = self.zero_hit(actor_id, campaign_id, investigator_id, values, losses)
            if (any(c.consequential for c in changes) or zero) and not confirmed:
                raise InvalidState(Msg("confirm_needed"))
            raw = {k: str(v) for k, v in values.items()}
            if (losses or {}).get("hp") and "hp" in raw:
                raw["hp"] = f"-{losses['hp']}"
            result = keeper_adjust(tx, actor_id, campaign_id, investigator_id,
                                   raw, reason, expected=expected)
            self.last_states, self.last_zero_hit = result.states, result.zero_hit
            self.last_adjust_hardened = result.hardened_set
        return changes

    def zero_hit(self, actor_id: object, campaign_id: int, investigator_id: int, values: Dict[str, int],
                 losses: Optional[Dict[str, int]]) -> Optional[int]:
        """The size of a hit typed for an investigator already at 0 hit points (nothing to write; it is judged in
        either ruleset), else None."""
        loss = (losses or {}).get("hp")
        if not loss or values.get("hp") != 0:
            return None
        inv = self.entry(actor_id, campaign_id, investigator_id).investigator
        return int(loss) if resource_value(inv, "hp") == 0 else None

    last_zero_hit: Optional[int] = None
    last_adjust_hardened: bool = False          # the Console's change set Mythos Hardened

    def record_roll(self, ctx: CampaignContext, summary: str, roll_id: Optional[int] = None,
                    commit: bool = True) -> int:
        """Private rolls are logged (with their roll ID) so the Keepers can see them in the history."""
        if not commit:
            return self._log(ctx.campaign.id, ctx.participant.user_id, ek.ROLL, ctx.participant.investigator_id,
                             "roll", None, summary[:200], ref_id=roll_id)
        with self._tx():
            return self._log(ctx.campaign.id, ctx.participant.user_id, ek.ROLL, ctx.participant.investigator_id,
                             "roll", None, summary[:200], ref_id=roll_id)

    def participant_luck(self, campaign_id: int, investigator_id: int, user_id: object) -> Optional[int]:
        """The investigator's Luck while it is ``user_id``'s own active participant here (None if not participating)."""
        r = self.conn.execute("SELECT i.luck FROM campaign_investigators ci JOIN investigators i "
                              "ON i.investigator_id = ci.investigator_id WHERE ci.campaign_id=? "
                              "AND ci.investigator_id=? AND ci.user_id=? AND ci.status='active'",
                              (int(campaign_id), int(investigator_id), str(user_id))).fetchone()
        return None if r is None else r[0]

    def spend_luck_in_tx(self, user_id: object, campaign_id: int, investigator_id: int, amount: int,
                         expected_luck: int, roll_id: int, reason: Optional[str] = None) -> int:
        """Deduct the investigator's Luck for a Luck spend on a campaign roll. Runs inside the caller's transaction.

        The update only applies if Luck still equals ``expected_luck``; otherwise
        nothing changes and the caller rolls back. Logged as ``luck_spend``,
        which is not Keeper-revertible because the roll result depends on it.
        """
        cur = self.conn.execute(
            "UPDATE investigators SET luck=luck-?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
            "WHERE investigator_id=? AND luck=? AND luck>=? AND EXISTS (SELECT 1 FROM campaign_investigators "
            "WHERE campaign_id=? AND investigator_id=? AND user_id=? AND status='active')",
            (int(amount), int(investigator_id), int(expected_luck), int(amount), int(campaign_id),
             int(investigator_id), str(user_id)))
        if cur.rowcount != 1:
            raise InvalidState(Msg("luck_changed"))
        new = int(expected_luck) - int(amount)
        self._log(campaign_id, user_id, ek.LUCK_SPEND, investigator_id, "luck", expected_luck, new, reason,
                  ref_id=int(roll_id))      # a combined roll's verdict after it, as its post says
        return new

    def pulp_change_in_tx(self, actor_id: object, campaign_id: int, investigator_id: int, kind: str,
                          luck_before: int, luck_after: int, hp_before: Optional[int] = None,
                          hp_after: Optional[int] = None, pulp_event_id: Optional[int] = None) -> None:
        """Apply a Pulp action's Luck and hit points to the participating investigator (docs/PULP.md 2.2-2.6, 2.9). Runs
        inside the caller's transaction, like ``spend_luck_in_tx``.

        Applies only while the participant is active and its Luck still equals
        ``luck_before``; otherwise nothing changes and the caller rolls back. Logged as
        ``pulp_<kind>`` (Luck) and ``pulp_hp`` (hit points, when they change), with the
        ``pulp_events`` row as ref_id; not Keeper-revertible (the action has been applied at the table), except a
        Luck recovery's gain (``RECOVERY_EVENT``): no roll depends on it, so a mistaken run can be set back.
        """
        if kind == "avoid_death" or (hp_after is not None and hp_before is not None and hp_after > hp_before):
            from cocbot.pulp.states import con_zero_refusal     # CON 0 is death
            why = con_zero_refusal(self, campaign_id, investigator_id)
            if why is not None:
                raise InvalidState(why)
        sets, args = ["luck=?"], [int(luck_after)]
        cur = self.conn.execute(
            f"UPDATE investigators SET {', '.join(sets)}, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
            f"WHERE investigator_id=? AND luck=? AND EXISTS (SELECT 1 FROM campaign_investigators "
            f"WHERE campaign_id=? AND investigator_id=? AND status='active')",
            (*args, int(investigator_id), int(luck_before), int(campaign_id), int(investigator_id)))
        if cur.rowcount != 1:
            raise InvalidState(Msg("luck_changed"))
        if luck_after != luck_before:
            self._log(campaign_id, actor_id, ek.PULP_LUCK[kind], investigator_id, "luck", luck_before, luck_after, None,
                      ref_id=pulp_event_id)
        ev = None
        if hp_after is not None and hp_after != hp_before:
            from cocbot.campaigns.hits import change
            ev = change(self, campaign_id, investigator_id, actor_id, "pulp", hp_before, hp_after,
                        ref=pulp_event_id).event
        if kind == "avoid_death":                       # Avoiding Certain Death ends Dead too
            from cocbot.pulp.states import after_avoid_death
            self.last_states = after_avoid_death(self, campaign_id, investigator_id, hp_before,
                                                 hp_after if hp_after is not None else hp_before, actor_id, ev)
        elif ev is not None:
            from cocbot.pulp.states import after_hp     # a gain above 0 ends Dying
            self.last_states = after_hp(self, campaign_id, investigator_id, hp_before, hp_after, None, actor_id, ev)
