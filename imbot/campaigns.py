"""The sheets that may play, the starting profile and the terms of a join review."""
from dataclasses import asdict
import json
from typing import NamedTuple

from engine.table import shown_ids
from engine.errors import InvalidState, NotFound
from engine.storage.channel_links import linked_to_campaign
from engine.table import audience, campaign_actions, results
from engine.table.contracts import EventPermit, EventScope, TestPermit
from engine.table.records import Rules
from engine.table.roster import CampaignRoster
from engine.text import refusals
from engine.text.i18n import Msg, render
from imbot import attack_records, cast, combatants, extended, influence, superiority, talent_requests
from imbot.subjects import finished_sheets, rules_in_force


class Choice(NamedTuple):
    id: int
    name: str


class Profile(Rules):
    def to_json(self):
        return json.dumps(asdict(self), sort_keys=True)


class Roster(CampaignRoster):
    # Membership has its own revision. It changes no sheet values and must not
    # invalidate a roll's outstanding form or payment confirmation.
    membership_changes_sheet = False

    def _before_leave(self, campaign_id, character_id, actor_id):
        influence.cancel(self.conn, campaign_id, character_id, actor_id)
        talent_requests.cancel(self.conn, campaign_id, character_id, actor_id)

    def _rules(self, campaign_id):
        from engine.storage.campaigns import latest_settings
        row = latest_settings(self.conn, campaign_id)
        return (row[0] if row else 0), rules_in_force(self.conn, campaign_id, None).values

    def _first_settings(self):
        rules = rules_in_force(self.conn, None, None)
        return Profile(rules.values, rules.version)

    def _available(self, character, *, owner=False):
        if self.conn.execute(
                "SELECT 1 FROM live_characters JOIN im_sheets USING(character_id) "
                "WHERE character_id=? AND variant='im' AND finished=1", (character.id,)).fetchone():
            return character
        return None

    def choices(self, user, campaign=None):
        if campaign is not None and self.role_of(campaign, user):
            return []
        playing = {n for n, in self.conn.execute(
            "SELECT p.character_id FROM campaign_cast p JOIN campaign_records c USING(campaign_id) "
            "WHERE p.user_id=? AND p.status='active' AND c.status='active'", (str(user),))}
        return [Choice(n, name) for n, name in finished_sheets(self.conn, str(user)) if n not in playing]

    def find(self, user, ref):
        number = str(ref).strip().removeprefix("#")
        if not number.isascii() or not number.isdecimal() or len(number) > 19 or int(number) >= 2**63:
            raise NotFound(Msg("camp_sheet_denied"))
        sheet = self._character(int(number))
        if not sheet or sheet.owner_user_id != str(user):
            raise NotFound(Msg("camp_sheet_denied"))
        if not self._available(sheet, owner=True):
            raise InvalidState(refusals.message("join_needs_ready"))
        return sheet


def unanswered_by(tx, match):
    """After expiry the target can also close an unanswered attack from a card."""
    attack = attack_records.of_contest(tx, match.id)
    if not attack:
        return None
    if not attack.record.get("card"):
        if match.state != "expired":
            return None  # During defence there is no No answer decision to assign.
        subject, _ = results.test_subject(tx, attack.first)
        # Delegation is a consequence of a move, never of opening at a table.
        # Receipt order distinguishes a round trip from a move before the attack,
        # including commands recorded in the same second.
        if not subject.owner or not tx.execute("""
                SELECT 1 FROM tests t JOIN receipts opened ON opened.request=t.request
                JOIN events e ON e.character_id=t.character_id AND e.kind='sheet.transfer'
                JOIN receipts moved ON moved.request=e.request
                WHERE t.test_id=? AND moved.rowid>opened.rowid LIMIT 1
                """, (attack.first,)).fetchone():
            return None
        cid = subject.campaign
        if cid and not (results.active(tx, cid) and linked_to_campaign(tx, match.channel, cid)):
            cid = None
        rule = Msg("give_attack_closer" if cid else "give_attack_owner", who=f"<@{subject.owner}>")
        return audience.About(match.channel, cid, people=(subject.owner,)), rule
    maker, _ = results.holder(tx, attack.attacker)
    target, _ = results.holder(tx, attack.target)
    cid = named_campaign(tx, attack.attacker, attack.first, key="unanswered")
    people = maker + tuple(user for user in target if user != match.starter)
    roles = []
    if maker:
        roles.append(render("npc_attacking_maker"))
    if cid:
        roles.append(render("npc_current_gm"))
    if any(user != match.starter for user in target):
        roles.append(render("npc_target_maker" if combatants.card(tx, attack.target) else "npc_target_player"))
    message = Msg("npc_close", who=render("npc_or").join(roles)) if roles else Msg("npc_no_closer")
    if not target and roles:
        message = Msg("npc_target_gone", until=match.until, id=shown_ids.shown(tx, attack.first), rule=message)
    return audience.About(match.channel, cid, people=people), message


def named_campaign(tx, sheet, test=None, contest=None, key=""):
    """Use the opening table, or the target's recorded table for a standalone opener."""
    if key == "start_test":
        return combatants.campaign(tx, sheet)
    if test and (key.startswith("effect_") or key in ("correct", "reverse", "keep", "fumble", "unanswered")):
        row = tx.execute("SELECT campaign_id, channel FROM tests WHERE test_id=? AND character_id=?",
                         (test, sheet)).fetchone()
        cid = combatants.campaign(tx, sheet)
        if cid and row and row[0] in (None, cid) and linked_to_campaign(tx, row[1], cid):
            return cid
    if test and key.startswith("effect_"):
        row = tx.execute("SELECT campaign_id, channel FROM tests WHERE test_id=? AND character_id=? "
                         "AND visibility='concealed'", (test, sheet)).fetchone()
        return row[0] if row and linked_to_campaign(tx, row[1], row[0]) and cast.eligible(tx, row[0], sheet) else None
    if isinstance(contest, int):
        attack = attack_records.of_contest(tx, contest)
        if not attack or attack.target != sheet:
            return None
    elif test and key.startswith(("apply", "decline", "manual")):
        attack = attack_records.of_test(tx, test)
        if not attack or sheet not in (attack.target, attack.attacker):
            return None
    else:
        return None
    cid, channel = tx.execute("SELECT campaign_id,channel FROM tests WHERE test_id=?", (attack.first,)).fetchone()
    card = combatants.campaign(tx, sheet)
    if card and cid in (None, card) and linked_to_campaign(tx, channel, card):
        return card
    if not contest:
        if cid is None and sheet == attack.target:
            cid = attack.record.get("target_campaign")
            if "target_campaign" not in attack.record and attack.second:
                # Earlier attacks may have only the target's own answer as evidence.
                answer = tx.execute("SELECT campaign_id FROM tests WHERE test_id=? AND character_id=?",
                                    (attack.second, sheet)).fetchone()
                cid = answer and answer[0]
        if not cid:
            return None
        if linked_to_campaign(tx, channel, cid):
            if any(n == sheet and owner == player and finished and variant == "im"
                   for n, _, owner, player, finished, variant in cast.sheets(tx, cid)):
                return cid
        # Only a settled part keeps its audience for an explanation after leave or unlink.
        back = key.endswith("_back") or key.startswith("apply_bw")
        part, owner = ("back", attack.attacker) if back else ("target", attack.target)
        if sheet == owner and attack_records.closings(tx, attack)[part]:
            return cid


def _delegate(tx, request):
    a, cid = request.action, request.campaign
    if not (cid and a.character and audience.is_gm(tx, cid, request.actor)):
        return None
    if a.kind == "card":
        if (combatants.manager(tx, a.character, request.actor) != cid
                or not linked_to_campaign(tx, request.channel, cid)):
            cast._refuse("cast_card")
        return EventScope("anyone", (EventPermit("card", a.character),), may=audience.GM, record_campaign=True)
    if (a.kind == "start_test" and request.in_place and not a.offer and not a.test
            and linked_to_campaign(tx, request.channel, cid)
            and combatants.manager(tx, a.character, request.actor) == cid
            and not {"due", "care"}.intersection(a.data.get("options", {}))):
        fired = (EventPermit("attack_fired", a.character),) if "weapon" in a.data.get("options", {}) else ()
        return EventScope("anyone", (), optional=fired, may=audience.GM, versions=(TestPermit(),))
    if (not request.in_place or not a.offer or not linked_to_campaign(tx, request.channel, cid)
            or named_campaign(tx, a.character, a.test, a.contest, a.offer) != cid):
        return None
    if tx.execute("SELECT 1 FROM characters WHERE character_id=? AND owner=?",
                  (a.character, request.actor)).fetchone():
        return None
    if isinstance(a.contest, int):
        return EventScope("anyone", (EventPermit("card_answer", a.character),), may=audience.GM,
                          versions=(TestPermit(),))
    if a.test and a.offer == "fumble":
        return EventScope("anyone", (EventPermit("attack_fumble", a.character),), may=audience.GM)
    if a.test and (a.offer.startswith("effect_") or a.offer in ("correct", "reverse", "keep")):
        version, = tx.execute("SELECT MAX(version) FROM test_versions WHERE test_id=?", (a.test,)).fetchone()
        return EventScope("anyone", (), may=audience.GM, versions=(TestPermit(a.test, version+1),))
    kind = ("attack_declined" if a.offer.startswith("decline") else "attack_manual" if a.offer.startswith("manual")
            else "attack_back" if a.offer.startswith(("apply_back", "apply_bw")) else "attack")
    return EventScope("anyone", (EventPermit(kind, a.character),), may=audience.GM)


def event_scope(tx, request):
    """Bind the affected sheets and the very question being answered. The roster checks rights."""
    kind, data, cid = request.action.kind, request.action.data, request.campaign
    if kind == "start_test" and "corruption" in data.get("options", {}) and cid and not request.in_place:
        character = request.action.character
        if (not audience.is_gm(tx, cid, request.actor) or not linked_to_campaign(tx, request.channel, cid)
                or not cast.eligible(tx, cid, character) or set(data["options"]) != {"corruption"}):
            cast._refuse("corr_denied")
        return EventScope("anyone", (EventPermit("corruption", character),), may=audience.GM,
                          versions=(TestPermit(),), record_campaign=True)
    due = kind == "start_test" and "due" in data.get("options", {})
    if (due or kind in ("recover", "ongoing")) and cid and not request.in_place:
        character = request.action.character
        if not (audience.is_gm(tx, cid, request.actor) and linked_to_campaign(tx, request.channel, cid)
                and (cast.eligible(tx, cid, character) or combatants.manager(tx, character, request.actor) == cid)):
            cast._refuse("state_denied")
        choices = ("condition",) if due else ("heal", "treated") if kind == "recover" else ("damage", "condition")
        return EventScope("anyone", (), optional=tuple(EventPermit(k, character) for k in choices),
                          versions=(TestPermit(),) if due else (), may=audience.GM, record_campaign=True)
    if request.action.offer == "superiority":
        source = tx.execute("SELECT roller,campaign_id FROM tests WHERE test_id=? AND visibility='public'",
                            (request.action.test,)).fetchone()
        if source:
            if source[0] != request.actor:
                cast._refuse("sup_roller")
            if not source[1] or not linked_to_campaign(tx, request.channel, source[1]):
                cast._refuse("sup_outside")
            test = results.recorded_test(tx, request.action.test)
            if why := superiority.encounter_issue(test, superiority.current(tx, source[1])):
                cast._refuse(why)
    if kind == talent_requests.KIND:
        return talent_requests.scope(tx, request)
    if kind == "start_test" and "concealed" in data.get("options", {}):
        return cast.test_scope(tx, request)
    if kind in ("card", "inspect", "answer", "answer_p", "start_test"):
        return _delegate(tx, request)
    if kind == "gm":
        return cast.scope(tx, request)
    if kind == "campaign.end" and (tasks := extended.active(tx, cid)):
        permits = tuple(EventPermit("extended", task.character) for task in tasks)
        return campaign_actions.membership_scope(tx, request, permits)
    return campaign_actions.membership_scope(tx, request)
