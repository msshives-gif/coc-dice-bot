"""The sheets that may play, the starting profile and the terms of a join review."""
from contextlib import contextmanager
from dataclasses import asdict
import json
from typing import NamedTuple

from engine.errors import InvalidState, NotFound
from engine.storage import campaigns, questions
from engine.table import audience
from engine.table.contracts import EventScope
from engine.table.records import Rules
from engine.table.roster import CampaignRoster
from engine.text import refusals
from engine.text.i18n import Msg
from imbot import cast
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


def event_scope(tx, request):
    """Bind the affected sheets and the very question being answered. The roster checks rights."""
    kind, data, cid = request.action.kind, request.action.data, request.campaign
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
