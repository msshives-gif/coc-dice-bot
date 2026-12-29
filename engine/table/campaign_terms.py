"""The locked cast and pending requests shown on a campaign confirmation."""

from engine.launch import current
from engine.table import campaign_events as ek
from engine.table.campaigns import Membership
from engine.table.roster import roster as campaign_roster


def roster(conn, cid, target):
    rows = conn.execute("SELECT character_id,user_id,joined_at FROM campaign_cast "
                        "WHERE campaign_id=? AND status='active' AND (? IS NULL OR user_id=?) "
                        "ORDER BY character_id", (cid, target, target))
    snapshot = [list(r) for r in rows]
    if target is not None:
        svc = Membership(conn)
        member = svc.member(cid, target)
        if member and member.status == "requested":
            revision = svc.membership_revision(cid, target, request=True)
            if revision is not None:
                snapshot.append(["request", revision])
        revision = svc.membership_revision(cid, target)
        if revision is not None:
            snapshot.append(["membership", revision])
    return snapshot


def campaign_terms(conn, camp, target, character_key, extra):
    """One locked reading for the prompt and its comparison, including a return by the same player.
    Keep the older roster for readers of existing snapshots. All ids here are plain data."""
    def membership(user, state):
        event, = conn.execute(
            "SELECT max(event_id) FROM events WHERE campaign_id=? AND "
            "((kind=? AND actor=?) OR (kind IN (?,?,?,?,'sheet.transfer') AND CAST(json_extract(lines,'$[0].new') AS TEXT)=?) "
            "OR (kind IN (?,?,?,'sheet.transfer') AND CAST(json_extract(lines,'$[0].old') AS TEXT)=?))",
            (camp.id, ek.REQUEST, user, ek.INVITE, ek.JOIN, ek.DENY, ek.ASSISTANT_ADD, user,
             ek.LEAVE, ek.REMOVE, ek.ASSISTANT_REMOVE, user)).fetchone()
        return dict(user=user, state="member" if state == "active" else state, event=event)

    svc = campaign_roster(conn)
    cast = conn.execute(
        "SELECT user_id, character_id FROM campaign_cast WHERE campaign_id=? AND status='active' "
        "AND (? IS NULL OR user_id=?) ORDER BY utc_epoch(joined_at) NULLS LAST, user_id",
        (camp.id, target, target))
    participants = [(user, iid, name) for user, iid in cast if (name := svc.sheet_name(iid)) is not None]
    if target is not None and not participants:
        participants = [(str(target), None, None)]
    members = []
    for user, iid, name in participants:
        member = svc.member(camp.id, user)
        state = member.status if member and member.status != "removed" else "none"
        pending = None
        if member and member.pending_character_id:
            character = member.pending_character_id
            pending = {character_key: character, "name": svc.sheet_name(character)}
        members.append({**membership(user, state), character_key: iid, "name": name, "pending": pending})
    terms = dict(cid=camp.id, name=camp.name, members=members, **extra(conn, target, participants))
    if target is None:
        terms["pending"] = [membership(user, state) for user, state in conn.execute(
            "SELECT user_id, status FROM campaign_people WHERE campaign_id=? AND role=? "
            "AND status IN ('invited', 'requested') ORDER BY user_id", (camp.id, current().campaign_player_role))]
    return dict(terms=terms, roster=roster(conn, camp.id, target))
