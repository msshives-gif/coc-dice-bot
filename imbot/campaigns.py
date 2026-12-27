"""The sheets that may play, the starting profile and the terms of a join review."""
from contextlib import contextmanager
from dataclasses import asdict
import json
from typing import NamedTuple

from engine.errors import InvalidState, NotFound
from engine.storage import campaigns, questions
from engine.table import audience, results
from engine.table.contracts import EventPermit, EventScope, TestPermit
from engine.table.records import Rules
from engine.table.roster import CampaignRoster
from engine.text import refusals
from engine.text.i18n import Msg, render
from imbot import attack_records, cast, combatants, extended, superiority, talent_requests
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
        talent_requests.cancel(self.conn, campaign_id, character_id, actor_id)

    def _first_settings(self):
        rules = rules_in_force(self.conn, None, None)
        return Profile(rules.values, rules.version)

    def _available(self, character, *, owner=False):
        if self.conn.execute(
                "SELECT 1 FROM characters JOIN im_sheets USING(character_id) "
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
    if not attack or not attack.record.get("card"):
        return None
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
        message = Msg("npc_target_gone", until=match.until, id=attack.first, rule=message)
    return audience.About(match.channel, cid, people=people), message


def named_campaign(tx, sheet, test=None, contest=None, key=""):
    """Use the opening table, or the target's recorded table for a standalone opener."""
    if key == "start_test":
        return combatants.campaign(tx, sheet)
    if test and (key.startswith("effect_") or key in ("correct", "reverse", "keep", "fumble", "unanswered")):
        row = tx.execute("SELECT campaign_id, channel FROM tests WHERE test_id=? AND character_id=?",
                         (test, sheet)).fetchone()
        cid = combatants.campaign(tx, sheet)
        if cid and row and row[0] in (None, cid) and cast.here(tx, row[1], cid):
            return cid
    if test and key.startswith("effect_"):
        row = tx.execute("SELECT campaign_id, channel FROM tests WHERE test_id=? AND character_id=? "
                         "AND visibility='concealed'", (test, sheet)).fetchone()
        return row[0] if row and cast.here(tx, row[1], row[0]) and cast.eligible(tx, row[0], sheet) else None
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
    if card and cid in (None, card) and cast.here(tx, channel, card):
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
        if cast.here(tx, channel, cid):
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
        if combatants.manager(tx, a.character, request.actor) != cid or not cast.here(tx, request.channel, cid):
            cast._refuse("cast_card")
        return EventScope("anyone", (EventPermit("card", a.character),), may=audience.GM, record_campaign=True)
    if (a.kind == "start_test" and request.in_place and not a.offer and not a.test
            and cast.here(tx, request.channel, cid) and combatants.manager(tx, a.character, request.actor) == cid
            and not {"due", "care"}.intersection(a.data.get("options", {}))):
        fired = (EventPermit("attack_fired", a.character),) if "weapon" in a.data.get("options", {}) else ()
        return EventScope("anyone", (), optional=fired, may=audience.GM, versions=(TestPermit(),))
    if (not request.in_place or not a.offer or not cast.here(tx, request.channel, cid)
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
        if (not audience.is_gm(tx, cid, request.actor) or not cast.here(tx, request.channel, cid)
                or not cast.eligible(tx, cid, character) or set(data["options"]) != {"corruption"}):
            cast._refuse("corr_denied")
        return EventScope("anyone", (EventPermit("corruption", character),), may=audience.GM,
                          versions=(TestPermit(),), record_campaign=True)
    due = kind == "start_test" and "due" in data.get("options", {})
    if (due or kind in ("recover", "ongoing")) and cid and not request.in_place:
        character = request.action.character
        if not (audience.is_gm(tx, cid, request.actor) and cast.here(tx, request.channel, cid)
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
            if not source[1] or not cast.here(tx, request.channel, source[1]):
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
    if kind in ("campaign.join", "campaign.invite", "campaign.approve"):
        character = data["character"]
        if kind == "campaign.join":
            # The initial lookup preceded the lock. A deleted sheet must be refused
            # before the journal tries to read its opening values.
            Roster(tx).find(request.actor, character)
        else:
            person = campaigns.person(tx, cid, data["target"])
            character = person[5] if person and person[3] == "requested" else None
        ids = () if character is None else (character,)
    elif kind in ("campaign.leave", "campaign.remove", "campaign.end"):
        target = data["target"]
        ids = tuple(n for n, in tx.execute(
            "SELECT character_id FROM campaign_cast WHERE campaign_id=? AND status='active' "
            "AND (? IS NULL OR user_id=?) ORDER BY character_id", (cid, target, target)))
        if kind == "campaign.end" and (tasks := extended.active(tx, cid)):
            permits = tuple(EventPermit("extended", task.character) for task in tasks)
            return EventScope("anyone", permits, characters=ids, question=data["question"], record_campaign=True)
    else:
        return None
    return EventScope("anyone", (), characters=ids, question=data["question"])


def _read(tx, key):
    return tx.execute("SELECT * FROM question_records WHERE question_id=?", (key,)).fetchone()


def _closed(tx, row):
    if row and row["status"] == "withdrawn":
        return InvalidState(Msg("action_already_cancelled"))
    if row and row["answer"] == "campaign.end":
        return InvalidState(Msg("camp_closed"))
    if row and row["status"] == "stale":
        return InvalidState(Msg("camp_replaced"))
    return InvalidState(refusals.message("used"))


def _admit(tx, row, actor, channel):
    if row["kind"] not in ("join", "console") or row["audience"] != audience.ACTOR_IF_GM:
        raise InvalidState(refusals.message("gone"))
    about = audience.About(row["channel_id"], row["campaign_id"], row["user_id"], private=True)
    if why := audience.refusal(tx, row["audience"], about, actor, channel=channel):
        raise InvalidState(refusals.message(why, row["audience"], private=True))


def _current(tx, row, selected=None):
    data = json.loads(row["snapshot"])["data"]
    user = data.get("user" if row["kind"] == "join" else "deny")
    cid = row["campaign_id"]
    member = campaigns.person(tx, cid, user)
    if (not user or not member or member[3] != "requested" or member[5] != row["character_id"]
            or selected is not None and selected != row["character_id"]
            or Roster(tx).membership_revision(cid, user, request=True) != data.get("request_event")):
        raise InvalidState(Msg("camp_replaced"))
    return data


def review(tx, key, actor, channel):
    row = _read(tx, key)
    if not row:
        raise NotFound(refusals.message("used"))
    _admit(tx, row, actor, channel)
    if row["status"] != "open":
        raise _closed(tx, row)
    return row, _current(tx, row)


@contextmanager
def answering(conn, key, actor, channel, answer, *, withdrawn=False, selected=None,
              defer_stale=False, public=None):
    """An unauthorized press never retires a GM's question. A replaced application does."""
    with questions.answering(conn, key, actor, answer, read=_read, closed=_closed,
                             withdrawn=withdrawn, defer_stale=defer_stale) as (tx, row):
        _admit(tx, row, actor, channel)
        expected = "cancel" if withdrawn else "approve" if row["kind"] == "join" else "confirm"
        if answer != expected:
            raise InvalidState(refusals.message("gone"))
        if not withdrawn:
            try:
                _current(tx, row, selected)
            except InvalidState as exc:
                raise questions.StaleAnswer(exc) from exc
        yield tx
