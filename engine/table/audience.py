"""Who may press: one vocabulary for every game, resolved from the campaign's people and the channel.

A record (a stored decision, a screen, a post's control) names its audience and the people it is about. A press is
checked here and nowhere else; the game may refuse further in its own words afterwards (the subject changed, the
offer ended). Seeing and acting are separate: an audience says who may act, never who may see. Stored role and
audience names belong to the game, which maps them onto this vocabulary.
"""
from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass
from typing import NamedTuple

from engine import launch
from engine.storage import campaigns
from engine.storage.connection import get_conn

OWNER = "owner"              # the owner of the character the record is about
ACTOR = "actor"              # the person who started it, or was asked
GM = "gm"                    # a GM of the campaign (the game's gm_roles)
ACTOR_OR_GM = "actor_or_gm"
ACTOR_IF_GM = "actor_if_gm"  # the actor, while they hold a GM role
MEMBER = "member"            # any active person of the campaign
SIDES = "sides"              # either side of a contest (the people stored with the record)
OTHERS = "others"            # anyone but the actor
NAMED = "named"              # the people stored with the record (a named sheet's owner is resolved by the caller)
NAMED_OR_GM = "named_or_gm"  # the people stored with the record, or a GM (a defender no player holds, or absent)
ANYONE = "anyone"            # anyone in the channel
AUDIENCES = (OWNER, ACTOR, GM, ACTOR_OR_GM, ACTOR_IF_GM, MEMBER, SIDES, OTHERS, NAMED, NAMED_OR_GM, ANYONE)

# Typed reasons a check refuses with (engine/text/refusals.py words them). ``left`` and ``no_longer_gm`` go only to a
# person the record names: the actor, the owner or one of its people, whose seat or GM role is what fails.
NOT_YOURS, GM_ONLY, WRONG_CHANNEL = "not_yours", "gm_only", "wrong_channel"
LEFT, NO_LONGER_GM, STARTER = "left", "no_longer_gm", "starter"

ANYWHERE = object()          # a press from any channel (a private screen that is not bound to one)


@dataclass(frozen=True)
class About:
    """What a check needs from the record. Ids are compared as text, so a number stored where a writer meant its text
    compares equal to it. ``channel`` is where the record was posted (None for a direct message); ``campaign`` is whose
    GMs count; ``people`` are the sides of a contest or the people named with the record (for a named sheet, its owner
    as the caller resolves it under its own lock). ``in_play``: the actor, owner or named person must also still be an
    active person of the campaign (a stored decision of the campaign); otherwise leaving a campaign is the game's own
    refusal. ``name`` and ``private`` are for the words only: who can act, as the presser may already know it, and
    whether the record is a private control (then no name and no claim that it exists)."""
    channel: object = None
    campaign: object = None
    actor: object = None
    owner: object = None
    people: tuple = ()
    in_play: bool = False
    name: str | None = None
    private: bool = False


def private_copy(recipient):
    """Only the recipient may operate this copy, even if the source is shared."""
    return ACTOR, About(actor=recipient, private=True)


def gm_roles(game=None) -> tuple[str, ...]:
    """The stored roles that count as "gm": the game's gm_roles, else its campaign_gm_role (the chosen game unless a
    declaration is being checked before start-up)."""
    game = game or launch.current()
    return tuple(game.gm_roles) or ((game.campaign_gm_role,) if game.campaign_gm_role else ())


def _text(value) -> str | None:
    return None if value is None else str(value)


def _conn(db):
    """An open connection (or a game's wrapper of one) as it is; a path opened for the read."""
    return nullcontext(db) if callable(getattr(db, "execute", None)) else get_conn(db)


def role(db, campaign, user) -> str | None:
    """The user's active stored role in the campaign, or None (also outside a campaign)."""
    if campaign is None:
        return None
    with _conn(db) as tx:
        return campaigns.role(tx, campaign, user)


def is_gm(db, campaign, user) -> bool:
    return role(db, campaign, user) in gm_roles() if campaign is not None else False


def refusal(db, audience: str, about: About, presser, *, channel=ANYWHERE) -> str | None:
    """None when ``presser`` may press, else why not: ``wrong_channel``, ``gm_only``, ``not_yours``, ``starter`` (the
    actor, where someone else must answer), and for a person the record names, ``left`` (no longer an active person of
    its campaign) or ``no_longer_gm`` (opened it as a GM, holds no GM role now).

    The press must come from the record's channel (pass the press's channel, already resolved for threads; leave it
    out for a screen bound to no channel). ``db`` (a path or an open connection) is read only when the answer depends
    on a role."""
    if audience not in AUDIENCES:
        raise ValueError(f"unknown audience {audience!r}")
    if channel is not ANYWHERE and _text(about.channel) != _text(channel):
        return WRONG_CHANNEL
    if audience == ANYONE:
        return None
    who = _text(presser)
    in_campaign = about.campaign is not None
    needs_role = audience in (GM, ACTOR_IF_GM, ACTOR_OR_GM, MEMBER, NAMED_OR_GM) or about.in_play
    held = role(db, about.campaign, who) if in_campaign and needs_role else None
    gm = held in gm_roles() if held is not None else False
    seated = not (in_campaign and about.in_play) or held is not None
    actor = who == _text(about.actor)
    named = who in {_text(p) for p in about.people}
    if audience == GM:
        return None if gm else GM_ONLY
    if audience == MEMBER:
        return None if held is not None else NOT_YOURS
    if audience == ACTOR_IF_GM:
        if not actor:
            return NOT_YOURS
        if gm:
            return None
        return LEFT if in_campaign and held is None else NO_LONGER_GM if in_campaign else GM_ONLY
    if audience == OTHERS:
        if actor:
            return STARTER
        return None if seated else NOT_YOURS
    if audience in (ACTOR_OR_GM, NAMED_OR_GM) and gm:
        return None
    mine = {ACTOR: actor, ACTOR_OR_GM: actor, OWNER: who == _text(about.owner)}.get(audience, named)
    if not mine:
        return NOT_YOURS
    return None if seated else LEFT


def may(db, audience: str, about: About, presser, *, channel=ANYWHERE) -> bool:
    return refusal(db, audience, about, presser, channel=channel) is None


# What a viewer may do with a sheet: its owner edits it; a GM of the campaign it was opened for views it, read-only.
EDIT, VIEW = "edit", "view"


class Access(NamedTuple):
    mode: str                    # EDIT or VIEW
    campaign: int | None = None  # for VIEW, the campaign whose GM the viewer is


def _made_here(tx, character, campaign, variant):
    game = launch.current()
    if variant not in game.made_variants or not game.made_campaign:
        return False
    lookup = game.resolve_target("made_campaign", game.made_campaign)
    return lookup(tx, character) == int(campaign)


def previous_holder(tx, test, user):
    """A delegated roll alone is not proof of a handover."""
    return tx.execute("""
        SELECT 1 FROM tests t JOIN characters c USING(character_id)
        JOIN events e ON e.character_id=c.character_id AND e.kind='sheet.transfer'
        WHERE t.test_id=? AND t.roller<>c.owner AND ? IN (t.roller,c.owner)
          AND json_extract(e.lines,'$[0].old')=t.roller LIMIT 1
    """, (test, str(user))).fetchone() is not None


def seated(tx, campaign, user):
    """A current GM role or a player with an active character at a live table."""
    held = role(tx, campaign, user)
    if not held or campaigns.record(tx, campaign)[2] != "active":
        return False
    return held in gm_roles() or tx.execute(
        "SELECT 1 FROM campaign_cast WHERE campaign_id=? AND user_id=? AND status='active'",
        (campaign, str(user))).fetchone() is not None


def sheet_access(db, user, character, campaign=None, *, gm_page=False) -> Access | None:
    """The owner edits. A GM may read the named campaign's active cast and the records made there.
    Only a GM page can use the made-record grant, including in an archive. It stays read-only
    even for a GM who made the record."""
    from engine.table.roster import roster  # the roster uses this module for role checks

    with _conn(db) as tx:
        row = tx.execute("SELECT owner, variant FROM characters WHERE character_id=?", (character,)).fetchone()
        if row is None:
            return None
        own = may(tx, OWNER, About(owner=row[0]), user)
        if own and not gm_page:
            game = launch.current()
            if game.made_owner_access and row[1] in game.made_variants:
                allowed = game.resolve_target("made_owner_access", game.made_owner_access)
                if not allowed(tx, character, user):
                    return None
            if game.made_requires_gm and row[1] in game.made_variants:
                origin = game.resolve_target("made_campaign", game.made_campaign)(tx, character)
                if not is_gm(tx, origin, user):
                    return None
            return Access(EDIT)
        if campaign is None or not is_gm(tx, campaign, user):
            return None
        if row[1] in launch.current().made_variants:
            if gm_page and _made_here(tx, character, campaign, row[1]):
                return Access(VIEW, int(campaign))
            return None
        seat = tx.execute("SELECT c.user_id FROM campaign_cast c JOIN campaign_records r USING(campaign_id) "
                          "WHERE c.campaign_id=? AND c.character_id=? AND c.status='active' "
                          "AND r.status='active'", (int(campaign), character)).fetchone()
        if not own and seat and (not gm_page or seat[0] == row[0] and roster(tx).available_to_play(character)):
            return Access(VIEW, int(campaign))
        return None


def sheet_lost(db, user, character, campaign, *, held=False) -> tuple[str, dict] | None:
    """Why a GM who had a sheet's page for ``campaign`` may no longer see it: ("ended", {"campaign": its name}),
    ("no_longer_gm", {}) or ("not_playing", {}), told only to someone who held a GM role there while the character
    played there or to the opener of a record made there. None for anyone else, so nothing tells a sheet from a
    number that names none."""
    if campaign is None:
        return None
    with _conn(db) as tx:
        if held:
            row = tx.execute("SELECT variant FROM characters WHERE character_id=?", (character,)).fetchone()
            if row and _made_here(tx, character, campaign, row[0]):
                return None if is_gm(tx, campaign, user) else ("no_longer_gm", {})
        cast = tx.execute("SELECT status FROM campaign_cast WHERE campaign_id=? AND character_id=?",
                          (int(campaign), character)).fetchone()
        if cast is None:
            return None
        # A live page knows its opener. Two unrelated membership rows on a restart prove no overlap.
        if not held:
            game = launch.current()
            if not game.held_sheet or not game.resolve_target("held_sheet", game.held_sheet)(
                    tx, user, character, campaign):
                return None
        record = campaigns.record(tx, campaign)
        if record[2] != "active":
            return "ended", {"campaign": record[1]}
        if not is_gm(tx, campaign, user):
            return "no_longer_gm", {}
        if cast[0] != "active":
            return "not_playing", {}
    return None
