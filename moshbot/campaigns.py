"""Authority at the table, checked again under the same lock as the write."""
from engine.errors import InvalidState, NotFound
from engine.storage import questions
from engine.storage.channel_links import linked_to_campaign
from engine.table import audience, authority, campaign_actions, campaign_events, contracts, results
from engine.table.outcomes import refuse
from engine.table.roster import cast_delete_refusal, CampaignRoster
from engine.text import refusals
from engine.text.i18n import Msg
from moshbot.content import content


class Roster(CampaignRoster):
    membership_changes_sheet = False

    def _available(self, character, *, owner=False):
        if self.conn.execute("SELECT 1 FROM mosh_sheets WHERE character_id=? AND finished=1",
                             (character.id,)).fetchone():
            return character

    def find(self, user, ref):
        number = str(ref).strip().removeprefix("#")
        if number.isascii() and number.isdecimal() and len(number) <= 19 and int(number) < 2**63:
            sheet = self._character(int(number))
            if sheet and sheet.owner_user_id == str(user):
                if not self._available(sheet):
                    raise InvalidState(refusals.message("join_needs_ready"))
                return sheet
        raise NotFound(Msg("camp_sheet_denied"))

    def choices(self, user, campaign):
        if campaign and self.role_of(campaign, user):
            return []
        return [self._character(n) for n, in self.conn.execute(
            "SELECT character_id FROM live_characters JOIN mosh_sheets USING(character_id) WHERE owner=? AND finished=1 "
            "AND character_id NOT IN (SELECT character_id FROM campaign_cast WHERE status='active') "
            "ORDER BY name, character_id", (str(user),))]

    def _before_leave(self, campaign_id, character_id, actor_id):
        # Keep the injury event as provenance. A rolled save stays sealed to its original table.
        self.conn.execute("UPDATE mosh_deaths SET campaign_id=NULL WHERE character_id=? "
                          "AND campaign_id=? AND test_id IS NULL", (character_id, campaign_id))
        self.conn.execute("DELETE FROM mosh_ship_crew WHERE character_id=? AND ship_id IN "
                          "(SELECT character_id FROM mosh_ships WHERE campaign_id=?)", (character_id, campaign_id))
        self.conn.execute("DELETE FROM mosh_survivors WHERE character_id=? AND event_id IN "
                          "(SELECT event_id FROM events WHERE campaign_id=?)", (character_id, campaign_id))
        self.conn.execute("UPDATE mosh_offers SET status='left' WHERE status='open' AND "
                          "(character_id=? OR test_id IN (SELECT test_id FROM tests WHERE character_id=?)) "
                          "AND test_id IN (SELECT test_id FROM tests WHERE campaign_id=?)",
                          (character_id, character_id, campaign_id))
        self.conn.execute("UPDATE mosh_care SET stage='left' WHERE campaign_id=? AND stage!='done' "
                          "AND (source_id=? OR character_id=?)", (campaign_id, character_id, character_id))
        for key, in pending(self.conn, campaign_id, character_id):
            questions.finish(self.conn, key, "stale", str(actor_id), "left")


def pending(tx, campaign, character=None):
    return tx.execute("SELECT question_id FROM question_records WHERE campaign_id=? AND kind='crew_check' "
                      "AND status='open' AND (? IS NULL OR character_id=?) ORDER BY question_id",
                      (campaign, character, character)).fetchall()


def delete_refusal(tx, character):
    from moshbot import enemies, engagements, ships
    if why := engagements.removal(tx, character):
        return why
    if row := enemies.card(tx, character):
        if results.active(tx, row["campaign_id"]) and row["status"] == "active":
            return Msg("enemy_keep")
    if row := ships.card(tx, character):
        if results.active(tx, row["campaign_id"]) and not ships.state(row):
            if not content().ships:
                return Msg("ship_off")
            return Msg("ship_keep", ship=character)
    row = tx.execute("SELECT campaign_id,owner FROM mosh_contractors k JOIN campaign_records r USING(campaign_id) "
                     "JOIN characters USING(character_id) WHERE character_id=? AND r.status='active' "
                     "AND k.status='serving' AND wounds<max_wounds", (character,)).fetchone()
    if row:
        if not content().contractors:
            return Msg("contract_off")
        return Msg("contract_keep", card=character) if audience.role(tx, *row) else Msg("contract_left_keep")
    if tx.execute("SELECT 1 FROM mosh_horrors JOIN campaign_records USING(campaign_id) "
                  "WHERE character_id=? AND status='active'", (character,)).fetchone():
        return Msg("horror_keep")
    return cast_delete_refusal(tx, character, key="camp_delete")


def seat_for(tx, cid, user):
    return next((p for p in Roster(tx).active_participants(cid) if p.user_id == str(user)), None)


def player(tx, cid, character):
    seat = tx.execute("SELECT user_id FROM campaign_cast JOIN characters USING(character_id) "
                      "JOIN mosh_sheets USING(character_id) WHERE campaign_id=? AND character_id=? "
                      "AND status='active' AND user_id=owner AND finished=1", (cid, character)).fetchone()
    return seat[0] if seat else None


def departure(tx, event):
    """Does this receipt belong to a previous stay at the table? Solo events stay local."""
    origin, n = tx.execute("SELECT campaign_id,character_id FROM events WHERE event_id=?", (event,)).fetchone()
    if not origin:
        return
    if not results.active(tx, origin):
        return "ended"
    if not player(tx, origin, n):
        return "left"
    if tx.execute("SELECT 1 FROM events WHERE campaign_id=? AND character_id=? AND event_id>? AND kind IN (?,?)",
                  (origin, n, event, campaign_events.LEAVE, campaign_events.REMOVE)).fetchone():
        return "returned"


def deny(key, **params):
    raise authority.Cancel(refuse(key, **params))


def event_scope(tx, request):
    action, cid = request.action, request.campaign
    if action.kind == "enemy" or action.kind == "start_test" and tx.execute(
            "SELECT 1 FROM mosh_enemy_ships WHERE character_id=?", (action.character,)).fetchone():
        from moshbot import enemies
        return enemies.scope(tx, request)
    ship_change = action.kind == "ship" or (action.kind == "manifest" and action.character is not None)
    if ship_change or action.kind == "start_test" and tx.execute(
            "SELECT 1 FROM mosh_ships WHERE character_id=?", (action.character,)).fetchone():
        from moshbot import ships
        return ships.scope(tx, request)
    attack = action.kind == "start_test" and "attack_id" in action.data.get("options", {})
    if action.kind == "contractor" or attack and tx.execute(
            "SELECT 1 FROM mosh_contractors WHERE character_id=?", (action.character,)).fetchone():
        from moshbot import contractors  # cards use campaign checks
        return contractors.scope(tx, request)
    if action.kind == "horror" or attack:
        from moshbot import horrors  # cards use campaign checks
        return horrors.scope(tx, request)
    if action.kind == "vitals":
        from moshbot import death  # checks campaign membership here
        return death.scope(tx, request)
    if action.kind.startswith("campaign."):
        return campaign_actions.membership_scope(tx, request)
    secret = action.kind == "start_test" and "concealed" in action.data.get("options", {})
    if not secret and action.kind not in ("gm", "crew"):
        return None
    if not cid or request.in_place or not results.active(tx, cid):
        deny("camp_inactive")
    data = action.data.get("data", {})
    gm = audience.is_gm(tx, cid, request.actor)
    if not gm and action.kind != "crew":
        deny("refuse_gm")
    linked = linked_to_campaign(tx, request.channel, cid)
    if secret:
        if not linked or action.data["options"]["concealed"] is not True or action.contest or action.test:
            deny("secret_place")
        event = "secret_test"
    else:
        event = data.get("operation")
        if event not in ("adjust", "condition", "session", "call", "withdraw", "crew", "fight", "care", "oxygen",
                          "pay", "debt", "score", "graduate", "close", "ruling") or (event == "crew") != (action.kind == "crew"):
            deny("cast_target")
        if linked != data.get("linked") or (not linked and event in ("call", "crew", "ruling")):
            deny("cast_place")
    if event == "crew" and data.get("everyone"):
        from moshbot import crew
        if not gm or action.character is not None:
            deny("refuse_gm")
        targets, excess = crew.group_targets(tx, cid, request.channel, data["test"], data["slot"])
        if not targets:
            if excess:
                deny("ship_choices", button=crew.take_button(tx, data["test"], data["slot"]))
            deny("crew_closed")
        return contracts.EventScope("anyone", tuple(contracts.EventPermit(event, n) for n in targets),
                                    may=audience.GM, record_campaign=True)
    if event == "pay" and action.character is None:
        from moshbot import accounts
        targets = accounts.cast(tx, cid)
        if not targets or not all(player(tx, cid, target) for target in targets):
            deny("cast_target")
        return contracts.EventScope("anyone", tuple(contracts.EventPermit(event, n) for n in targets),
                                    may=audience.GM, record_campaign=True)
    if event in ("session", "oxygen"):
        if action.character is not None:
            deny("cast_target")
    else:
        owner = player(tx, cid, action.character)
        if not owner or not gm and owner != request.actor:
            deny("cast_target" if gm else "crew_only")
    permit = contracts.EventPermit(event, action.character)
    return contracts.EventScope("anyone", (permit,), may=audience.GM if gm else audience.OWNER,
                                versions=(contracts.TestPermit(),) if secret else (), record_campaign=True)
