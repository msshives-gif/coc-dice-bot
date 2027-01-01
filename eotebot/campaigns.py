"""Cast, archive access and the authority for linked actions."""
from dataclasses import dataclass, replace
import json
import time

from eotebot import cards
from engine.storage import campaigns, history
from engine.storage.channel_links import linked_channel
from engine.storage.one_tx import history_request
from engine.errors import ValidationError
from engine.text.i18n import Msg
from engine.table.campaign_rules import Check, Rules, Switch
from engine.table import audience, authority, campaign_actions, campaign_events, counts, lifecycle, results
from engine.table.outcomes import refuse
from engine.table.roster import cast_delete_refusal, FinishedRoster


@dataclass(frozen=True)
class Spending:
    responders: str
    answers: str = "side"  # Settings written before the answer limit was selectable.

    @property
    def individual_slots(self):
        return self.responders == "target" or self.answers == "player"

    def to_json(self):
        return json.dumps({"responders": self.responders, "answers": self.answers})


# Table policy. Completed flips and existing reservations remain readable if entry is disabled.
RESERVE_NEXT_CHECK = True
STORY_SPENDS = True
ORIGINAL = Spending("any", "side")
DEFAULT = ORIGINAL


def _decode(text):
    return Spending(**json.loads(text))


def _check(tx, cid, before, after):
    from eotebot.destiny import release_notice
    state = counts.current(tx, cid)
    if not state.holds or before == after:
        return Check()
    holders = tuple(dict.fromkeys(h.actor for h in state.holds))
    return Check((release_notice(tx, cid, preview=True),), True, notify=holders,
                 subjects=(state.revision, state.holds), public=Msg("dest_rules_released"))


def switches():
    return Rules((Switch("responders", "dest_only_target", "rolls", values=("any", "target")),
                  Switch("answers", "dest_each", "rolls", values=("side", "player"))), _check, _decode)


def setting(tx, cid):
    row = campaigns.latest_settings(tx, cid)
    return _decode(row[1]) if row else ORIGINAL


def affected(hold, user, sheet):
    return hold.actor == str(user) or (sheet is not None and hold.character == sheet)


def released_holds(tx, campaign):
    """Release entries store the surviving holds. Compare each to its immediate predecessor."""
    rows = tx.execute("""
        SELECT prior.holds, entry.holds FROM campaign_counts entry JOIN campaign_counts prior
          ON prior.campaign_id=entry.campaign_id AND prior.revision=entry.revision-1
        WHERE entry.campaign_id=? AND entry.request=? AND entry.operation='release'
        ORDER BY entry.revision""", (campaign, history_request(tx)))
    for before, after in rows:
        kept = json.loads(after)
        for hold in json.loads(before):
            if hold not in kept:
                yield counts.Hold(**hold)


class Roster(FinishedRoster):
    sheet_table = "eote_sheets"

    def log_event(self, campaign_id, actor_id, kind, *args, **kwargs):
        # Record exactly which open decisions the link or campaign took with it.
        if kind in (campaign_events.CHANNEL_UNLINK, lifecycle.END_EVENT):
            from eotebot import hits

            closing = hits.closing(self.conn, campaign_id, kwargs.get("old") if kind != lifecycle.END_EVENT else None)
        else:
            closing = {}
        if kind in (campaign_events.CHANNEL_UNLINK, lifecycle.END_EVENT):
            from eotebot import encounters, healing
            place = kwargs.get("old") if kind != lifecycle.END_EVENT else None
            if row := encounters.current(self.conn, campaign_id, place):
                self.conn.execute("UPDATE eote_encounters SET status='closed' WHERE encounter_id=?",
                                  (row["encounter_id"],))
            healing.close_cards(self.conn, campaign_id, place)
        event = super().log_event(campaign_id, actor_id, kind, *args, **kwargs)
        for number, mask in closing.items():
            history.note(self.conn, event, hits.closure_key(number), mask)
        return event

    def _available(self, character, *, owner=False):
        if not cards.campaign(self.conn, character.id):
            return super()._available(character, owner=owner)

    def choices(self, user, campaign):
        return [row for row in super().choices(user, campaign) if not cards.campaign(self.conn, row.id)]

    def _first_settings(self):
        return DEFAULT

    def _rules(self, cid):
        row = campaigns.latest_settings(self.conn, cid)
        return (row[0], _decode(row[1])) if row else (0, ORIGINAL)

    def _changed_rules(self, cid, current_rules, changes):
        if changes.keys() - vars(current_rules).keys():
            raise ValidationError(Msg("roll_option"))
        return replace(current_rules, **changes)

    def _after_rules(self, cid, actor, current, new):
        for holder in dict.fromkeys(h.actor for h in counts.current(self.conn, cid).holds):
            self._clear(cid, actor, holder)

    def _clear(self, cid, actor, user, sheet=None):
        before = counts.current(self.conn, cid)
        remaining = tuple(h for h in before.holds if not affected(h, user, sheet))
        if before.holds != remaining:
            counts.append(self.conn, cid, actor, int(time.time()), "release", str(user),
                          before, replace(before, holds=remaining), request=history_request(self.conn))

    def _before_leave(self, campaign_id, character_id, actor_id):
        self._clear(campaign_id, actor_id, self.player(campaign_id, character_id), character_id)

    def _leave(self, campaign_id, user_id, actor_id, kind, reason, expect_rev=None):
        if audience.is_gm(self.conn, campaign_id, user_id):
            self._clear(campaign_id, actor_id, user_id)
        super()._leave(campaign_id, user_id, actor_id, kind, reason, expect_rev)

    def set_assistant(self, actor_id, campaign_id, user_id, enabled):
        with self.transaction():
            changed = super().set_assistant(actor_id, campaign_id, user_id, enabled)
            if changed and not enabled:
                self._clear(campaign_id, actor_id, user_id)
            return changed


def delete_refusal(tx, character):
    from eotebot import hits

    if why := hits.delete_refusal(tx, character, int(time.time())):
        return why
    return cast_delete_refusal(tx, character, key="camp_delete")


def can_read(tx, cid, user):
    if audience.role(tx, cid, user):
        return True
    # Only seats released by the archive itself retain access.
    return tx.execute("SELECT 1 FROM events e JOIN events a USING(request,campaign_id) "
                      "WHERE e.campaign_id=? AND e.kind=? AND a.kind=? AND json_extract(e.lines,'$[0].old')=?",
                      (cid, campaign_events.REMOVE, lifecycle.END_EVENT, str(user))).fetchone() is not None


def check_table(tx, channel, actor):
    """Bind the effective place even for an outsider and a check without a sheet."""
    link = linked_channel(tx, channel)
    if not link:
        return {}
    cid, place, _ = link
    role = audience.role(tx, cid, actor)
    roster = Roster(tx)
    seat = roster.seat(cid, actor) if role else None
    return dict(cid=cid, linked=place, role=role, sheet=seat.character_id if seat else None,
                seat=roster.membership_revision(cid, actor) if role else None)


def verify_table(tx, request, options):
    old = options.get("cid")
    if old and not results.active(tx, old):
        raise authority.Cancel(refuse("camp_inactive"))
    now = check_table(tx, request.channel, request.actor)
    if options.get("role") and not audience.role(tx, old, request.actor):
        raise authority.Cancel(refuse("dest_left"))
    if old != now.get("cid") or any(options.get(k) != v for k, v in now.items()):
        raise authority.Cancel(refuse("dest_changed"))
    if request.action.character is None:
        expected = now.get("cid") if now.get("role") else None
        if request.campaign != expected:
            raise authority.Cancel(refuse("dest_changed"))


def event_scope(tx, request):
    action, cid = request.action, request.campaign
    if action.kind == "spend":
        from eotebot import spending
        return spending.scope(tx, request)
    if action.kind == "encounter":
        from eotebot import encounters
        return encounters.scope(tx, request)
    if action.kind.startswith("campaign."):
        return campaign_actions.membership_scope(tx, request)
    if scope := cards.scope(tx, request):
        return scope
    if action.kind == "start_test":
        options = action.data.get("options", {})
        if "concealed" in options or "session" in options:
            secret = options.get("concealed") is True
            if not secret and (options != {"session": True} or action.character is not None):
                raise authority.Cancel(refuse("roll_option"))
            scope = campaign_actions.linked_scope(tx, request, event="secret_test" if secret else None, test=True)
            if secret and "cid" in options:
                verify_table(tx, request, options)
            return scope
        verify_table(tx, request, options)
        if cid and not request.in_place:
            if action.character is not None or not audience.role(tx, cid, request.actor):
                raise authority.Cancel(refuse("dest_member"))
            return campaign_actions.linked_scope(tx, request, gm=False, test=True, place="dest_link")
    if action.kind == "award":
        from eotebot import advancement
        return advancement.scope(tx, request)
    if action.kind == "gm":
        if action.character is None:
            raise authority.Cancel(refuse("cast_target"))
        return campaign_actions.linked_scope(tx, request, event="adjust", place="dest_link")
    if action.kind == "counts":
        if not results.active(tx, cid):
            raise authority.Cancel(refuse("camp_inactive"))
        member = Roster(tx).member(cid, request.actor) if cid else None
        if member and member.status == "removed":
            raise authority.Cancel(refuse("dest_left"))
        if action.character is not None or not member or member.status != "active":
            raise authority.Cancel(refuse("dest_member"))
        gm = action.data["data"]["operation"] in ("set", "rule")  # Includes pre-Console confirmations.
        return campaign_actions.linked_scope(tx, request, event="counts", gm=gm, place="dest_link")


def has_draft(tx, user):
    return tx.execute("SELECT 1 FROM live_characters JOIN eote_sheets USING(character_id) "
                      "WHERE owner=? AND finished=0", (str(user),)).fetchone()
