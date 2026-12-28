"""Campaign History, reverts and the service used during play.

CampaignChanges supplies adjustments and Luck writers. CampaignRoster manages
channels, participants and rules. Membership checks roles on the same connection.
The campaign writers change the investigator’s own resources (migration 108)."""
from __future__ import annotations

import dataclasses
import json
from itertools import islice
from typing import List, Optional, Sequence

from engine.table import shown_ids
from engine.storage.history import entries
from cocbot.db import history
from cocbot import event_kinds as ek
from cocbot.db.repo_investigators import undo_belief
from cocbot.campaigns.changes import CampaignChanges
from cocbot.campaigns.membership import KEEPER_ROLES, roll_access
from cocbot.campaigns.records import Event, resource_max
from cocbot.characters.collection import touch
from engine.storage.one_tx import one_tx
from engine.errors import InvalidState, NotFound
from cocbot.event_kinds import PULP_RECOVER_LUCK as RECOVERY_EVENT, SAN_OUTSIDE_DAY
from engine.text import limits
from engine.text.i18n import Msg, localize, render


# A zero-HP ruling may still own an MP payment or have set or removed marks.
# Only receipts with no sheet effects are independent of later changes.
RECEIPT_ONLY = f"""e.kind='{ek.HP_HIT}' AND COALESCE(e.mp_before, 0)=0 AND
    (e.old_value='ignore' OR (e.old_value='0' AND
        NOT EXISTS (SELECT 1 FROM campaign_conditions c WHERE c.state_source=e.event_id
                    AND c.campaign_id=e.campaign_id AND c.investigator_id=e.investigator_id) AND
        NOT EXISTS (SELECT 1 FROM campaign_events m WHERE m.kind='{ek.CONDITION_REMOVE}'
                    AND m.campaign_id=e.campaign_id AND m.investigator_id=e.investigator_id
                    AND m.new_value=CAST(e.event_id AS TEXT))))"""


class CampaignService(CampaignChanges):
    # --- history and reverts -----------------------------------------------------------------
    def _event(self, campaign_id: int, event_id: int, *, links=True) -> Optional[Event]:
        r = self.conn.execute(
            "SELECT ce.event_id, ce.campaign_id, ce.investigator_id, ce.actor_user_id, ce.kind, ce.field, ce.old_value, "
            "ce.new_value, ce.reason, ce.ref_id, ce.reverts_event_id, ce.reverted_by_event_id, ce.created_at, "
            "pe.detail_json, ce.mp_before, ce.belief_source FROM campaign_events ce "
            # a Pulp event's line shows its outcome, read from the pulp_events row it refers to
            f"LEFT JOIN pulp_events pe ON pe.event_id = ce.ref_id AND substr(ce.kind, 1, {len(ek.PULP_PREFIX)}) = '{ek.PULP_PREFIX}' "
            "WHERE ce.campaign_id=? AND ce.event_id=?", (int(campaign_id), int(event_id))).fetchone()
        if not r:
            return None
        ev = Event(*r[:-2], mp_before=r[-2], belief_source=r[-1])
        if ev.ref_id is not None and (ev.kind in (ek.CONDITION_ADD, ek.CONDITION_REMOVE)
                                      or (ev.kind == ek.REVERT and ev.field == "condition")):
            k = self.conn.execute("SELECT state_key, bot_key FROM campaign_conditions WHERE condition_id=?",
                                  (int(ev.ref_id),)).fetchone()
            if k is not None and (k[0] or k[1]):
                ev = dataclasses.replace(ev, cond_keys=(k[0], k[1]))
        if ev.kind == ek.ROLL and ev.ref_id is not None:     # what talents did to the roll
            from cocbot.pulp.roll_talents import keeper_record
            ev = dataclasses.replace(ev, roll_detail=keeper_record(self.conn, ev.ref_id))
        return self._references([ev])[0] if links else ev

    def _references(self, events):
        # Luck and pushes store the shown reference followed by the outcome.
        refs = {ev.id: shown_ids.normalise(ev.new_value.partition(" ")[0]) for ev in events
                if ev and ev.kind == ek.SANITY_INT_AFTER and ev.new_value}
        ids = shown_ids.resolve_many(self.conn, (ref for ref in refs.values() if ref is not None))
        if ids:
            marks = ",".join("?" for _ in ids)
            attempts = dict(self.conn.execute(f"SELECT roll_id, attempt FROM rolls WHERE roll_id IN ({marks})",
                                              tuple(ids.values())))
            events = [dataclasses.replace(ev, int_attempt=attempts[key])
                      if ev and (key := ids.get(refs.get(ev.id))) in attempts else ev for ev in events]
        numbers = []
        for event in events:
            if event and event.roll_detail:
                data = json.loads(event.roll_detail)
                if later := data.get("replaced_by"):
                    numbers.append(later)
                numbers.extend(row["replaces"] for row in data["rows"] if row.get("replaces"))
        shown = shown_ids.shown_many(self.conn, numbers)
        return [dataclasses.replace(ev, roll_references=shown) if ev and ev.roll_detail else ev for ev in events]

    def history(self, actor_id: object, campaign_id: int, investigator_id: Optional[int] = None,
                limit: int = 15, offset: int = 0, *, recent=False, event=None) -> List[Event]:
        """Newest first; ``offset``: how many newer lines to skip (the History screen's pages)."""
        self.require_role(campaign_id, actor_id, KEEPER_ROLES, read=True)
        return self._history(campaign_id, investigator_id, limit, offset, viewer=actor_id, recent=recent, event=event)

    def _history(self, campaign_id, investigator_id=None, limit=15, offset=0, *, viewer=None, recent=False, event=None):
        """Only the operator's local report reads without a viewer. Filter before offset and limit."""
        def visible():
            for number, kind, actor, ref in entries(self.conn, campaign_id, investigator_id, event=event):
                if (viewer is not None and kind == ek.CONCEALED_ROLL
                        and roll_access(self.conn, campaign_id, ref, actor, viewer) is None):
                    continue
                if recent and kind == ek.HP_HIT and self.conn.execute(
                        f"SELECT 1 FROM campaign_events e WHERE e.event_id=? AND {RECEIPT_ONLY}", (number,)).fetchone():
                    continue
                yield number

        start = max(0, int(offset))
        ids = islice(islice(visible(), start, None), limit if limit >= 0 else None)
        return self._references([self._event(campaign_id, number, links=False) for number in ids])

    def _revertible(self, campaign, event):
        ev = self._event(campaign, event)
        if ev is None:
            raise NotFound(Msg("event_not_found"))
        if ev.reverted_by_event_id is not None:
            raise InvalidState(Msg("already_reverted"))
        if not ev.revertible:
            raise InvalidState(self._mythos_way(Msg("not_revertible"), ev))
        return ev

    def revert_terms(self, campaign, event):
        """The linked heal, if any, is part of the terms shown before reverting a removal."""
        ev = self._revertible(campaign, event)
        cause = self._unfit_removal_cause(campaign, ev)
        return ev, self._event(campaign, cause) if cause is not None else None

    def quiet_revert(self, campaign, event):
        original = self._event(campaign, event)
        return bool(original.quiet or self.conn.execute(
            "SELECT 1 FROM sheet_quiet_events WHERE event_id=?", (event,)).fetchone())

    def history_names(self, viewer, campaign, events):
        names = {e.investigator.id: e.investigator.name for e in self.roster(viewer, campaign)}
        for iid in {e.investigator_id for e in events if e.investigator_id is not None} - names.keys():
            row = self.conn.execute("SELECT name FROM investigators WHERE investigator_id=?", (iid,)).fetchone()
            if row:
                names[iid] = row[0]
        return names

    last_withdrawn = None       # what the last revert of a SAN change did to the insanities (sanity_revert.Settled)
    last_hardened_withdrawn = False
    last_belief_restored = False
    last_linked_belief = None
    last_permanent_set = False  # the last revert set Permanently insane (Sanity 0)
    last_arrived_kept: tuple = ()   # a revert of a line from before the hero's last join: the marks that
                                    # arrived with that join, which it leaves (carried.Mark)

    def later_belief(self, investigator_id: int, event_id: int) -> bool:
        """A conversion or Keeper correction that still stands on this sheet."""
        return self.conn.execute("SELECT 1 FROM campaign_events WHERE investigator_id=? AND event_id>? "
                                 f"AND reverted_by_event_id IS NULL AND (kind='{ek.BELIEF}' OR belief_source IS NOT NULL)",
                                 (investigator_id, event_id)).fetchone() is not None

    last_fatal_roll: Optional[int] = None

    def _undo_fatal(self, actor, cid, entry, group, reason):
        from cocbot.pulp.states import after_revert, later_lines, held, DEAD, STABILISED, DYING
        ruling, death, removal, hp = group
        iid = entry.investigator.id
        with one_tx(self.conn) as tx:
            svc = CampaignService(tx)
            svc.require_keeper(actor, cid)
            receipt = svc._event(cid, ruling)
            if receipt.reverted_by_event_id is not None:
                raise InvalidState(Msg("already_reverted"))
            later = [e for e in later_lines(tx, cid, iid, ruling) if e not in group]
            if later:
                raise InvalidState(self._newest_first(cid, entry.investigator.name, later))
            current = held(tx, cid, iid).get(DEAD)
            if (not current or current.source != (hp or ruling) or svc.participant(cid, iid).hp != 0
                    or current.condition_id != svc._event(cid, death).ref_id):
                raise InvalidState(Msg("fx17c2_patient_changed"))
            # Undo Dead explicitly. A fresh condition_remove would block a later undo of the original hit.
            tx.execute("UPDATE campaign_conditions SET removed_by=?, removed_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                       "WHERE condition_id=?", (str(actor), current.condition_id))
            back = svc.log_event(cid, actor, ek.REVERT, iid, "condition", svc._event(cid, death).new_value, None,
                            reason, ref_id=current.condition_id, reverts=death)
            history.reverse(tx, back, ruling, death)
            if hp:
                from cocbot.campaigns.hits import change
                back = change(svc, cid, iid, actor, "revert", 0, 1, reason=reason, reverts=hp).event
                history.reverse(tx, back, hp)
            self.last_states = after_revert(svc, cid, iid, hp or ruling, 0, int(bool(hp)), actor)
            if (STABILISED if hp else DYING) not in held(tx, cid, iid):
                raise InvalidState(Msg("fx17c2_patient_changed"))
            self.last_fatal_roll = receipt.ref_id
            return svc._event(cid, back)

    def revert(self, actor_id: object, campaign_id: int, event_id: int, reason: Optional[str] = None) -> Event:
        """Undo a resource change, condition change or conversion by recording a new, opposite event.

        Refused if the value changed again since (so a later change is never
        silently overwritten), if the event was already reverted, or if it is
        itself a revert. A change to hit points is reverted newest first (refused while a later line
        changing that investigator's hit points or wound marks stands: states.later_lines); a wound mark's removal is
        not reverted when the mark would not fit (states.mark_back_refusal).
        """
        self.require_role(campaign_id, actor_id, KEEPER_ROLES)
        reason = self.clean_reason(reason)
        self.last_states, self.last_withdrawn = (), None
        self.last_fatal_roll = None
        self.last_hardened_withdrawn = False
        self.last_belief_restored = False
        self.last_linked_belief = None
        self.last_arrived_kept = ()
        self.last_permanent_set = False     # this revert set Permanently insane (Sanity 0)
        ev = self._revertible(campaign_id, event_id)
        entry = self.entry(actor_id, campaign_id, ev.investigator_id)  # participant must still be active
        group = self.conn.execute("SELECT ruling, death, removal, temporary_hp FROM fatal_rulings "
                                  "WHERE death=? OR removal=? OR temporary_hp=?", (ev.id, ev.id, ev.id)).fetchone()
        if group:
            return self._undo_fatal(actor_id, campaign_id, entry, group, reason)
        receipt_only = ev.kind == ek.HP_HIT and self.conn.execute(
            f"SELECT 1 FROM campaign_events e WHERE e.event_id=? AND {RECEIPT_ONLY}", (ev.id,)).fetchone() is not None
        if (ev.kind == ek.HP_HIT and not receipt_only) or (ev.kind in (ek.RESOURCE, RECOVERY_EVENT) and ev.field == "hp"):
            from cocbot.pulp.states import later_lines      # hit points are reverted newest first
            later = later_lines(self.conn, campaign_id, ev.investigator_id, ev.id)
            if later:
                raise InvalidState(self._newest_first(campaign_id, entry.investigator.name, later))
        self._con_zero_revert(campaign_id, ev)
        cause = self._unfit_removal_cause(campaign_id, ev)
        if cause is not None:       # the hit points go back first, and the mark with them
            return self.revert(actor_id, campaign_id, cause, reason)
        san_change = None
        capped_out = False
        with self.transaction():
            expected = ev.new_value
            linked = refund = None
            if (ev.field == "san" and ev.kind == ek.RESOURCE) or ev.belief_source is not None:
                if self._event(campaign_id, ev.id).reverted_by_event_id is not None:
                    raise InvalidState(Msg("already_reverted"))
                if ev.belief_source is None:
                    from cocbot.campaigns.belief import linked_changes
                    linked, refund, expected = linked_changes(self, campaign_id, ev)
                    self.last_linked_belief = linked
            if ev.mp_before:
                current_mp = self.participant(campaign_id, ev.investigator_id).mp
                if current_mp != 0:
                    raise InvalidState(Msg("changed_since", field="MP", current=current_mp, expected=0))
                self._set_value(campaign_id, ev.investigator_id, "mp", ev.mp_before, actor_id)
            if ev.belief_source is not None or linked:
                # Do not undo a subsequent correction of belief.
                if not self.later_belief(ev.investigator_id, linked or ev.id):
                    touch(self.conn, ev.investigator_id)
                    undo_belief(self.conn, ev.investigator_id)
                    self.last_belief_restored = True
            if ev.kind == ek.KEEPER_TALENT:
                from cocbot.campaigns.keeper_talents import revert
                new_id = revert(self, actor_id, ev, reason)
            elif ev.kind == ek.UNDERSTANDING_USED:
                from cocbot.pulp.understanding import restore
                new_id = restore(self, actor_id, ev, reason)
            elif ev.kind == ek.LUCK_POW_GAIN:
                from cocbot.rolls.luck_pow import revert
                new_id = revert(self, actor_id, ev, reason)
            elif ev.kind == ek.BELIEF:
                if not self.last_belief_restored:
                    raise InvalidState(Msg("fx17c3_stale"))
                new_id = self.log_event(campaign_id, actor_id, ek.REVERT, ev.investigator_id, "believer", 1, 0,
                                   reason, reverts=ev.id)
            elif ev.kind in (ek.RESOURCE, RECOVERY_EVENT, SAN_OUTSIDE_DAY):      # a Luck recovery's gain too
                p = self.participant(campaign_id, ev.investigator_id)
                current = getattr(p, ev.field)
                if str(current) != expected:
                    raise InvalidState(self._mythos_way(Msg("changed_since", field=ev.field.upper(), current=current,
                                                            expected=expected), ev))
                old = None if ev.old_value in (None, "None") else int(ev.old_value)
                maximum = resource_max(self._view(p), ev.field)
                if old is not None and maximum is not None and ev.field != "mp":     # never above a
                    if ev.field == "san" and ev.kind == ek.RESOURCE and old > maximum:
                        maximum = self._san_max_after_revert(actor_id, ev, current, old, linked, refund)
                    capped_out = old > maximum and maximum == current
                    old = min(old, maximum)     # lowered maximum; magic points may stand above it
                source = None
                if ev.field == "san" and ev.kind == ek.RESOURCE and ev.ref_id:
                    # Undoing a Luck refund restores the original loss as the cause of hardening.
                    from cocbot.campaigns.sanity_revert import _loss_of_give_back
                    source = _loss_of_give_back(self.conn, ev.ref_id)
                if ev.field == "hp":
                    from cocbot.campaigns.hits import change
                    new_id = change(self, campaign_id, ev.investigator_id, actor_id, "revert",
                                    current, old, reason=reason, reverts=ev.id).event
                else:
                    self._set_value(campaign_id, ev.investigator_id, ev.field, old, actor_id, source=source)
                    new_id = self.log_event(campaign_id, actor_id, ek.REVERT, ev.investigator_id, ev.field, current, old,
                                       reason, reverts=ev.id)
                if ev.field == "san" and ev.kind != ek.RESOURCE and old is not None:
                    # Sanity 0 holds Permanently insane (p. 156), once (a resource line's revert
                    # is settled by sanity_revert.settle_in_tx below). Set only when not held (no
                    # second line); Sanity above 0 again takes back the mark the bot set for the reverted line
                    self.last_withdrawn = self._permanent_after_revert(actor_id, campaign_id, ev, new_id, old,
                                                                       entry.investigator.name)
                if ev.field == "hp":                    # the states the reverted change set go with it
                    from cocbot.pulp.states import after_revert
                    self.last_states = after_revert(self, campaign_id, ev.investigator_id, ev.id, current, old,
                                                    actor_id)
                elif ev.field == "san" and ev.kind == ek.RESOURCE and ev.old_value not in (None, "None") \
                        and current is not None \
                        and int(current) != int(ev.old_value):     # the change as made, whatever the maximum allows now
                    san_change = int(current) > int(ev.old_value)  # settled once it is marked reverted (below)
            elif ev.kind == ek.HP_HIT:
                from cocbot.pulp.states import after_revert
                new_id = self.log_event(campaign_id, actor_id, ek.REVERT, ev.investigator_id, "hit", ev.new_value, None,
                                   reason, reverts=ev.id)
                if not receipt_only:
                    self.last_states = after_revert(self, campaign_id, ev.investigator_id, ev.id, None, None, actor_id)
            elif ev.kind == ek.CONDITION_ADD:
                n = self.conn.execute("UPDATE campaign_conditions SET removed_by=?, "
                                      "removed_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                                      "WHERE condition_id=? AND removed_at IS NULL", (str(actor_id), ev.ref_id)).rowcount
                if not n:
                    raise InvalidState(Msg("changed_since_condition"))
                new_id = self.log_event(campaign_id, actor_id, ek.REVERT, ev.investigator_id, "condition", ev.new_value,
                                   None, reason, ref_id=ev.ref_id, reverts=ev.id)
            else:  # condition_remove
                from cocbot.campaigns import sanity_day as SD, sanity_revert
                ev = self._event(campaign_id, ev.id)
                if ev.reverted_by_event_id is not None:
                    raise InvalidState(Msg("already_reverted"))
                active = self.entry(actor_id, campaign_id, ev.investigator_id).conditions
                k = self.conn.execute("SELECT state_key, bot_key FROM campaign_conditions WHERE condition_id=? "
                                      "AND campaign_id=? AND investigator_id=? AND removed_at IS NOT NULL",
                                      (ev.ref_id, campaign_id, ev.investigator_id)).fetchone()
                if k is None:
                    raise InvalidState(Msg("changed_since_condition"))
                if k[1] in (SD.TEMPORARY, SD.INDEFINITE, SD.PERMANENT):
                    if not sanity_revert.can_restore(self.conn, campaign_id, ev.investigator_id, ev.ref_id):
                        raise InvalidState(Msg("fx18f4_cause_gone"))
                    if k[1] != SD.TEMPORARY and any(c.bot_key == k[1] for c in active):
                        raise InvalidState(Msg("changed_since_condition"))
                elif any(c.label.lower() == (ev.old_value or "").lower() for c in active):
                    raise InvalidState(Msg("changed_since_condition"))
                if k[0] == "dying" and any(c.state_key == "dead" for c in active):
                    raise InvalidState(Msg("s1_revert_dying_dead"))     # Dying never comes back beside Dead
                if k[0] == "dead" and any(c.state_key == "dying" for c in active):
                    raise InvalidState(Msg("s1_revert_dead_dying"))     # nor Dead beside Dying
                from cocbot.pulp.states import mark_back_refusal        # nor a mark that does not fit
                why = mark_back_refusal(self, campaign_id, ev.investigator_id, k[0])
                if why is not None:
                    raise InvalidState(why)
                self.conn.execute("UPDATE campaign_conditions SET removed_by=NULL, removed_at=NULL "
                                  "WHERE condition_id=?", (ev.ref_id,))
                if k[0] == "dead":
                    from cocbot.pulp.psychic import close_pending
                    close_pending(self.conn, campaign_id, ev.investigator_id, actor_id)
                new_id = self.log_event(campaign_id, actor_id, ek.REVERT, ev.investigator_id, "condition", None,
                                   ev.old_value, reason, ref_id=ev.ref_id, reverts=ev.id)
            history.reverse(self.conn, new_id, ev.id, linked, refund)
            if ev.mp_before is not None:
                history.annotate(self.conn, new_id, mp_before=ev.mp_before)
            if san_change is not None:  # the day's insanities after the revert (raised: a gain undone)
                from cocbot.campaigns.sanity_revert import settle_in_tx
                self.last_withdrawn = settle_in_tx(self, actor_id, campaign_id, ev.investigator_id, ev.id,
                                                   raised=san_change)
            if ev.field == "san":
                from cocbot.campaigns.hardened import undo_source
                self.last_hardened_withdrawn = undo_source(self, campaign_id, ev.investigator_id, actor_id, ev.id)
                if linked and undo_source(self, campaign_id, ev.investigator_id, actor_id, linked):
                    self.last_hardened_withdrawn = True
            # An unchanged number can still undo a wound, a day's SAN loss or a linked change.
            # Decide after settlement so refusing rolls back only a truly empty restoration.
            settled = self.last_withdrawn
            san_restored = settled and (settled.earlier is None or settled.withdrawn or settled.set_now)
            if capped_out and not (self.last_states or san_restored or self.last_hardened_withdrawn
                                   or self.last_belief_restored or linked or refund or ev.mp_before):
                raise InvalidState(Msg("revert_restore_maximum", field=ev.field.upper()))
        self.last_arrived_kept = self._arrived_kept(campaign_id, ev)
        return self._event(campaign_id, new_id)  # type: ignore[return-value]

    def _san_max_after_revert(self, actor_id, ev, current, old, linked, refund):
        """Preview settlement only when the current cap would cut the refund.

        Settlement reads the reversal from History and can return Mythos for any
        withdrawal that day. Roll the preview back so only the final amount is logged.
        """
        from cocbot.campaigns.sanity_revert import settle_in_tx
        cid, iid = ev.campaign_id, ev.investigator_id
        with one_tx(self.conn, dry=True):
            self._set_value(cid, iid, "san", old, actor_id)
            preview = self.log_event(cid, actor_id, ek.REVERT, iid, "san", current, old, reverts=ev.id)
            history.reverse(self.conn, preview, ev.id, linked, refund)
            settle_in_tx(self, actor_id, cid, iid, ev.id)
            return resource_max(self._view(self.participant(cid, iid)), "san")

    def _arrived_kept(self, campaign_id: int, ev: Event) -> tuple:
        """A reverted line from before the investigator's latest join leaves the marks that arrived with
        that join (they are not this campaign's history's to undo): those held now, for the reply to name."""
        if ev.investigator_id is None:
            return ()
        r = self.conn.execute("SELECT MAX(event_id) FROM campaign_events WHERE campaign_id=? AND investigator_id=? AND "
                              f"kind='{ek.JOIN}'", (int(campaign_id), int(ev.investigator_id))).fetchone()
        if r is None or r[0] is None or int(ev.id) > int(r[0]):
            return ()
        from cocbot.campaigns.carried import arrived_held
        return tuple(arrived_held(self.conn, campaign_id, ev.investigator_id))

    def _con_zero_revert(self, campaign_id: int, ev: Event) -> None:
        """While the investigator's CON is 0 (dead, Keeper Rulebook p. 37), a revert that would raise
        their hit points or remove Dead (the hit that set it, or the mark's own line) is refused in words
        (states.con_zero_refusal): set CON back first."""
        from cocbot.pulp.states import DEAD, con_zero_refusal, held
        why = con_zero_refusal(self, campaign_id, ev.investigator_id)
        if why is None:
            return
        raises = False
        if ev.field == "hp" and ev.kind in (ek.RESOURCE, RECOVERY_EVENT):
            try:
                raises = int(ev.old_value) > int(ev.new_value)
            except (TypeError, ValueError):
                raises = False
        dead = held(self.conn, campaign_id, ev.investigator_id).get(DEAD)
        removes = dead is not None and (dead.source == ev.id or (ev.kind == ek.CONDITION_ADD and ev.ref_id is not None
                                                                 and int(ev.ref_id) == dead.condition_id))
        if raises or removes:
            raise InvalidState(why)

    def _permanent_after_revert(self, actor_id: object, campaign_id: int, ev: Event, new_id: int, san: int,
                                name: str):
        """After reverting a SAN line other than a game day's (self-help, a Keeper's change): at
        Sanity 0, Permanently insane is set unless it is held already; above 0, the Permanently insane the bot set for
        that line (its event's ref_id) and still held is withdrawn, any other stays. The revert's post reads what was
        done from the Settled returned (sanity_news.withdrawn_lines; set_now is not used for this, so no bout is
        offered for a downtime line). None when nothing changed."""
        from cocbot.campaigns import sanity_day as SD, sanity_revert
        iid = int(ev.investigator_id)       # type: ignore[arg-type]
        withdrawn, set_now = [], []
        if san <= 0:
            held = self.conn.execute("SELECT 1 FROM campaign_conditions WHERE campaign_id=? AND investigator_id=? AND "
                                     "bot_key=? AND removed_at IS NULL", (int(campaign_id), iid, SD.PERMANENT)).fetchone()
            if held is None:
                set_now.append(SD._set(self, actor_id, campaign_id, iid, SD.PERMANENT, render("s2_cond_permanent", "en"),
                                       new_id, True))
        else:
            for ins, label, cond in self.conn.execute(
                    "SELECT e.event_id, e.new_value, c.condition_id FROM campaign_events e JOIN campaign_conditions c ON "
                    "CAST(c.condition_id AS TEXT) = e.old_value WHERE e.campaign_id=? AND e.investigator_id=? AND "
                    "e.kind=? AND e.field=? AND e.ref_id=? AND c.removed_at IS NULL",
                    (int(campaign_id), iid, ek.SANITY_INSANITY, SD.PERMANENT, int(ev.id))).fetchall():
                withdrawn.append(sanity_revert._withdraw(self, actor_id, campaign_id, iid, int(ins), SD.PERMANENT, label, int(cond)))
        if not withdrawn and not set_now:
            return None
        self.last_permanent_set = bool(set_now)
        return sanity_revert.Settled(name, tuple(withdrawn), (), (), SD.day_state(self.conn, campaign_id, iid))

    def removal_source(self, campaign, ev):
        """The immutable link on the original removal, even when a later change rules out undoing it."""
        if ev.kind == ek.CONDITION_REMOVE and ev.ref_id is not None and str(ev.new_value or "").isdigit():
            source = self._event(campaign, int(ev.new_value))
            if (source and source.investigator_id == ev.investigator_id and source.kind == ek.RESOURCE
                    and source.field == "hp"):
                return source
        return None

    def _unfit_removal_cause(self, campaign_id: int, ev: Event) -> Optional[int]:
        """A wound mark's removal that cannot be reverted alone because the mark would not fit the
        hit points now (a 7e First Aid's Dying removed at 1 hit point), written by a hit-point change that still stands
        and could be reverted now: that change's line (reverting it sets the hit points back and puts the mark back
        with it). None otherwise (the removal is reverted, or refused, as before)."""
        if ev.kind != ek.CONDITION_REMOVE or ev.ref_id is None or not str(ev.new_value or "").isdigit():
            return None
        from cocbot.pulp.states import later_lines, mark_back_refusal
        k = self.conn.execute("SELECT state_key FROM campaign_conditions WHERE condition_id=?", (ev.ref_id,)).fetchone()
        if k is None or k[0] is None or mark_back_refusal(self, campaign_id, ev.investigator_id, k[0]) is None:
            return None
        cause = self.removal_source(campaign_id, ev)
        if cause is None or cause.reverted_by_event_id is not None or not cause.revertible:
            return None
        if later_lines(self.conn, campaign_id, ev.investigator_id, cause.id):
            return None
        return int(cause.id)

    def _mythos_way(self, refusal: Msg, ev: Event) -> Msg:
        """A refusal on a line before (or of) a Mythos gain that set Permanently insane says the way out."""
        from cocbot.campaigns.sanity_mythos import mythos_zero
        if ev.investigator_id is None or not mythos_zero(self.conn, ev.investigator_id, ev.id):
            return refusal
        return Msg("fx3_refused_way", refusal={c: localize(refusal, c) for c in ("en", "zh")},
                   way={c: render("fx3_mythos_way", c) for c in ("en", "zh")})

    NEWEST_FIRST_SHOWN = 3      # the later lines a refused revert names, at most (3, so one
    NEWEST_LINE_MAX = 160       # message holds the refusal in every language setting); each line cut to this

    def _stuck_line(self, campaign_id: int, ev: Event) -> Optional[str]:
        """Why a later line standing in the way cannot itself be reverted through History (None: it can):
        "avoid_death" for Avoiding Certain Death's hit points, "fixed" for any other line no revert undoes (Pulp
        healing). A line refused only now (a mark's removal that does not fit yet) is not one of them."""
        if ev.kind == ek.PULP_HP:
            r = self.conn.execute("SELECT kind FROM pulp_events WHERE event_id=?", (ev.ref_id,)).fetchone() \
                if ev.ref_id is not None else None
            return "avoid_death" if r is not None and r[0] == "avoid_death" else "fixed"
        if not ev.revertible:
            return "fixed"
        return None

    def _newest_first(self, campaign_id: int, name: str, later: Sequence[int]) -> Msg:
        """The refusal of a hit-point revert while later lines stand: the line to revert next and a few more as History
        shows them (newest first, at most NEWEST_FIRST_SHOWN, each cut to NEWEST_LINE_MAX, then how many more), and what
        to do. When one of them cannot be reverted, it is named alone and the way round is /keeper adjust."""
        from cocbot.ui.keeper_text import event_line
        events = [e for e in (self._event(campaign_id, i) for i in later) if e is not None]
        stuck = [(e, why) for e, why in ((e, self._stuck_line(campaign_id, e)) for e in events) if why]
        if stuck and stuck[0][0] is not events[0]:     # only the newest line decides; it is reverted next
            stuck = []

        def cut(text: str) -> str:
            if len(text) <= self.NEWEST_LINE_MAX:
                return text
            text = limits.fit(text, self.NEWEST_LINE_MAX, separators=())
            return text + ("_" if text.count("_") % 2 else "")      # an italic reason cut short is still closed
        if stuck:
            e, _ = stuck[0]
            luck = any(why == "avoid_death" for _, why in stuck)
            return Msg("fx2_newest_stuck", name=name, line={c: cut(event_line(e, c)) for c in ("en", "zh")},
                       luck={c: ("\n" + render("fx2_newest_stuck_luck", c)) if luck else "" for c in ("en", "zh")})
        shown = events[:self.NEWEST_FIRST_SHOWN]
        lines = {}
        for c in ("en", "zh"):
            text = "\n".join(f"- {cut(event_line(e, c))}" for e in shown)
            if len(later) > len(shown):
                text += "\n" + render("fx_x_newest_more", c, n=len(later) - len(shown))
            lines[c] = text
        return Msg("fx_x_newest_first", name=name, lines=lines)


__all__ = ["CampaignService"]
