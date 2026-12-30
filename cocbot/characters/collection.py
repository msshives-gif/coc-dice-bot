"""Ownership, revision checks, copying, archiving and active investigator selection.

InvestigatorService supplies _write for status changes. Missing and unowned
investigators produce the same error."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Dict, Iterator, List, Optional, Tuple

from engine.storage.one_tx import one_tx
from cocbot.characters import approval
from cocbot.characters.models import STATUS_ARCHIVED, STATUS_DRAFT, STATUS_READY, Investigator
from cocbot.db import repo_investigators as repo
from engine.errors import InvalidState, NotFound, StaleScreen, ValidationError
from cocbot.characters.errors import Conflict
from engine.text.i18n import Msg
from cocbot.specializations import drop_unused

MAX_LIVE_INVESTIGATORS = 25   # Discord select menus hold at most 25 options
NAME_MAX = 64
TEXT_MAX = 100

GLOBAL_SCOPE = "global"
AS_CREATED_SUFFIX = " (as created)"   # the copy saved at Finish
COPY_SUFFIX = " (copy)"               # /character copy's default name


def _matches_number(inv, current):
    return (current or "").strip().removeprefix("#") == str(inv.id)


def suggestion_name(inv, current):
    """Show why a number matched in lists that normally show just the name."""
    return f"{inv.name} (#{inv.id})" if _matches_number(inv, current) else inv.name


def suggestions(visible, current, *, investigator=lambda inv: inv, fold=str.lower):
    """Search only the caller's visible rows. Put an exact number before even a full menu of name matches."""
    query = fold((current or "").strip())
    found = []
    for row in visible:
        inv = investigator(row)
        if _matches_number(inv, current):
            found.insert(0, row)
        elif query in fold(inv.name):
            found.append(row)
    return found


def touch(conn: sqlite3.Connection, investigator_id: int, expect: Optional[int] = None, *,
          write: bool = True) -> None:
    """The one place that decides whether a write to one investigator's own rows may go ahead.

    Adds one to ``investigators.rev`` in a single UPDATE (with ``AND rev = expect`` when ``expect`` is
    given). Writers compare first after reading whose investigator it is (InvestigatorService.writing).
    Sheet edits compare under the write lock and increment only for a change (see _editing).
    The comparison and the write that follows are one transaction. When
    ``expect`` is given and the stored revision is another one, the transaction is rolled back and
    StaleScreen is raised; ``expect`` None (a command typed fresh, or play) always goes ahead. An
    investigator that does not exist is NotFound.

    ``write=False`` is the same decision read-only (``check_current``): nothing is written and nothing
    is rolled back; a screen's callback that checks the investigator's state itself before it calls a
    writer compares first through it, so the player hears that the screen is out of date before any
    other refusal."""
    iid = int(investigator_id)
    if write and repo.advance_screen(conn, iid, expect) == 1:
        return
    row = conn.execute("SELECT rev FROM investigators WHERE investigator_id = ?", (iid,)).fetchone()
    if not write and row is not None and (expect is None or int(row[0]) == int(expect)):
        return
    if row is None or expect is None:
        raise NotFound("Investigator not found in your collection.")
    raise StaleScreen(iid, int(expect), int(row[0]))


def playing_campaign(conn: sqlite3.Connection, investigator_id: Optional[int]) -> Optional[str]:
    """The name of the active campaign the investigator is an active participant of (the most recently joined or
    changed one), or None. While it plays, its HP, MP, Sanity and Luck change only through that campaign's
    channels (docs/CAMPAIGNS.md)."""
    if investigator_id is None:
        return None
    r = conn.execute(
        "SELECT c.name FROM campaign_investigators ci JOIN campaigns c ON c.campaign_id = ci.campaign_id "
        "WHERE ci.investigator_id=? AND ci.status='active' AND c.status='active' "
        "ORDER BY utc_epoch(ci.updated_at) DESC, c.campaign_id LIMIT 1", (int(investigator_id),)).fetchone()
    return None if r is None else str(r[0])


def at_capacity(conn, owner):
    return repo.count_live(conn, owner) >= MAX_LIVE_INVESTIGATORS


def restore_reason(conn, inv):
    if at_capacity(conn, inv.owner_user_id):
        return Msg("restore_limit", n=MAX_LIVE_INVESTIGATORS)
    if repo.name_taken(conn, inv.owner_user_id, inv.name, exclude_id=inv.id):
        return Msg("restore_namesake", name=inv.name)


def archive_reason(conn, inv):
    rows = conn.execute(
        "SELECT c.name FROM campaign_investigators ci JOIN campaigns c ON c.campaign_id = ci.campaign_id "
        "WHERE ci.investigator_id=? AND ci.status='active' AND c.status='active' ORDER BY c.name, c.campaign_id",
        (inv.id,)).fetchall()
    if rows:
        return Msg("in_campaign", name=inv.name, campaigns=", ".join(r[0] for r in rows))


def refuse_if_playing(conn: sqlite3.Connection, inv: Investigator) -> None:
    """InvalidState (use the campaign's channel) when ``inv`` plays in an active campaign: for the writers of its
    HP, MP, Sanity and Luck that are not the campaign's own."""
    name = playing_campaign(conn, inv.id)
    if name is not None:
        raise InvalidState(Msg("un_use_campaign", name=inv.name, campaign=name))


def check_current(conn: sqlite3.Connection, investigator_id: int, expect: Optional[int]) -> None:
    """The read-only entry point of ``touch`` (the same decision, nothing written): StaleScreen when a
    revision is given and the stored one is another. No revision: nothing to compare."""
    if expect is not None:
        touch(conn, investigator_id, expect, write=False)


# --- scopes ------------------------------------------------------------------

def guild_scope(guild_id: Optional[object]) -> str:
    return f"guild:{guild_id}" if guild_id else GLOBAL_SCOPE


def resolution_scopes(guild_id: Optional[object]) -> List[str]:
    """Most specific first. Campaign scopes slot in ahead of the guild later."""
    return [guild_scope(guild_id), GLOBAL_SCOPE] if guild_id else [GLOBAL_SCOPE]


# --- validation helpers ------------------------------------------------------

def _clean_text(value: Optional[object], field: str, max_len: int = TEXT_MAX) -> Optional[str]:
    if value is None:
        return None
    s = " ".join(str(value).split())  # collapse whitespace/newlines
    if not s:
        return None
    if len(s) > max_len:
        raise ValidationError(f"{field} must be at most {max_len} characters.")
    return s


def _clean_name(value: Optional[object]) -> str:
    name = _clean_text(value, "Name", NAME_MAX)
    if not name:
        raise ValidationError("Name cannot be empty.")
    if name.isdigit():
        raise ValidationError("Name cannot be only digits (digits are used to refer to investigator IDs).")
    return name


class Collection:
    """Archive and restore use _write from InvestigatorService in service.py."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        # set by finalize: the as-created copy it saved, False when saving it failed, None otherwise
        self.finish_copy: object = None
        # what followed the last set_characteristics / set_skill in a campaign (a
        # keeper_sheet.SheetFollow), None otherwise
        self.sheet_follow: object = None
        self.sheet_changed = False

    # --- reads -----------------------------------------------------------
    def get(self, actor_id: object, investigator_id: int, include_archived: bool = True) -> Investigator:
        too_big = not -2 ** 63 <= int(investigator_id) < 2 ** 63     # sqlite cannot hold it: not found
        inv = None if too_big else repo.get(self.conn, int(investigator_id))
        if inv is None or inv.owner_user_id != str(actor_id):
            raise NotFound("Investigator not found in your collection.")
        if inv.is_archived and not include_archived:
            raise NotFound("That investigator is archived.")
        return inv

    def list(self, actor_id: object, include_archived: bool = False) -> List[Investigator]:
        return repo.list_for_owner(self.conn, str(actor_id), include_archived)

    def find(self, actor_id: object, ref: object, include_archived: bool = False) -> Investigator:
        """Look up by ID (digits, e.g. from autocomplete) or by case-insensitive name."""
        s = str(ref).strip().lstrip("#")
        if s.isdigit():
            return self.get(actor_id, int(s), include_archived=include_archived)
        matches = [i for i in self.list(actor_id, include_archived) if i.name.lower() == s.lower()]
        if not matches:
            raise NotFound(Msg("un_no_investigator_named", name=s[:80]))
        # live investigators first (names are unique among live ones)
        matches.sort(key=lambda i: i.is_archived)
        return matches[0]

    def active_with_scope(
        self, actor_id: object, guild_id: Optional[object] = None
    ) -> Tuple[Optional[Investigator], Optional[str]]:
        """The investigator /check uses here, and the scope that provided it.

        A server-specific selection (``guild:<id>``) always wins over the
        global default; the default only applies where no server selection exists.
        """
        scopes = resolution_scopes(guild_id)
        ids = repo.active_ids(self.conn, str(actor_id), scopes)
        for scope in scopes:
            if scope in ids:
                inv = repo.get(self.conn, ids[scope])
                # triggers keep this consistent, but never trust it blindly
                if inv and inv.owner_user_id == str(actor_id) and not inv.is_archived:
                    return inv, scope
        return None, None

    def active(self, actor_id: object, guild_id: Optional[object] = None) -> Optional[Investigator]:
        return self.active_with_scope(actor_id, guild_id)[0]

    def selections(self, actor_id: object, guild_id: Optional[object] = None) -> Dict[str, Optional[Investigator]]:
        """Both layers for display: {'server': ..., 'default': ...} (server only in a guild)."""
        out: Dict[str, Optional[Investigator]] = {}
        ids = repo.active_ids(self.conn, str(actor_id), resolution_scopes(guild_id))
        for label, scope in (("server", guild_scope(guild_id) if guild_id else None), ("default", GLOBAL_SCOPE)):
            if scope is None:
                continue
            inv = repo.get(self.conn, ids[scope]) if scope in ids else None
            out[label] = inv if inv and inv.owner_user_id == str(actor_id) and not inv.is_archived else None
        return out

    def active_scopes(self, actor_id: object, investigator_id: int) -> List[str]:
        return repo.active_scopes_for(self.conn, str(actor_id), investigator_id)

    # --- the start of every writer ------------------------------------------------
    def check_current(self, actor_id: object, investigator_id: int, expect_rev: Optional[int]) -> None:
        """Whose investigator it is, then the revision compared read-only (``check_current``): for a writer
        that checks before the transaction that touches opens (and the comparison is made again there)."""
        self.get(actor_id, investigator_id)
        check_current(self.conn, investigator_id, expect_rev)

    @contextmanager
    def writing(self, actor_id: object, investigator_id: int, expect_rev: Optional[int] = None,
                include_archived: bool = False) -> Iterator[Investigator]:
        """The first statement of every writer (docs/PULP.md "Out-of-date screens"): whose investigator it is
        (ownership only), then the revision (``touch``), before any check of its present state, so an
        out-of-date screen is told so before anything else. Whatever is refused inside rolls the revision
        back with everything else."""
        with self.write_attempt(actor_id, investigator_id, expect_rev, include_archived) as (inv, _):
            yield inv

    @contextmanager
    def write_attempt(self, actor_id, investigator_id, expect_rev=None, include_archived=False):
        """Like writing, with a handle to discard the revision on a no-op."""
        with one_tx(self.conn) as tx:
            inv = self.get(actor_id, investigator_id)
            touch(self.conn, inv.id, expect_rev)
            if inv.is_archived and not include_archived:
                raise NotFound("That investigator is archived.")
            yield inv, tx

    def _save_created_copy(self, inv: Investigator) -> Investigator:
        name = copy_name(inv.name, AS_CREATED_SUFFIX)
        with one_tx(self.conn):
            new_id = repo.copy_investigator(self.conn, inv.id, {
                "name": name, "status": STATUS_ARCHIVED, "status_before_archive": STATUS_READY,
                "archived_at": _now(self.conn)})
        return self.get(inv.owner_user_id, new_id)

    def copy(self, actor_id: object, investigator_id: int, name: Optional[object] = None) -> Investigator:
        """/character copy: a separate live investigator with everything on the source's sheet, in
        the state the source is in (an archived source: the state it had before archiving), in no campaign
        and not active. The source is only read. Default name: "<name> (copy)"."""
        src = self.get(actor_id, investigator_id)
        clean = _clean_name(name) if name is not None and str(name).strip() else copy_name(src.name, COPY_SUFFIX)
        if src.is_archived:
            status = src.status_before_archive if src.status_before_archive in (STATUS_DRAFT, STATUS_READY) \
                else STATUS_DRAFT
        else:
            status = src.status
        if at_capacity(self.conn, src.owner_user_id):
            raise Conflict(Msg("un_copy_limit", max=MAX_LIVE_INVESTIGATORS))
        if repo.name_taken(self.conn, src.owner_user_id, clean):
            raise Conflict(Msg("un_copy_name_taken", name=clean))
        try:
            with one_tx(self.conn):
                fields = {"name": clean, "status": status, "creation_campaign_id": None}
                fields["creation_notes"] = approval.retained(src.creation_notes, fields)
                new_id = repo.copy_investigator(self.conn, src.id, fields)
        except sqlite3.IntegrityError:
            raise Conflict(Msg("un_copy_name_taken", name=clean)) from None
        return self.get(actor_id, new_id)

    # --- lifecycle ---------------------------------------------------------------
    def _ensure_not_in_campaign(self, inv: Investigator) -> None:
        """Investigators playing in a campaign cannot be archived or deleted until they leave."""
        if reason := archive_reason(self.conn, inv):
            raise InvalidState(reason)

    def archive(self, actor_id: object, investigator_id: int, expect_rev: Optional[int] = None, *, notices=None, posts=None, lang="en", review=False) -> Investigator:
        with self.write_attempt(actor_id, investigator_id, expect_rev, include_archived=True) as (inv, tx):
            if inv.is_archived:
                tx.discard()
                return inv
            self._ensure_not_in_campaign(inv)
            import time
            from engine.table import housekeeping

            actor = str(actor_id)
            work = housekeeping.retirement(self.conn, inv.id, actor, int(time.time()))
            if work.blocks:
                raise InvalidState(work.blocks[0])
            if review and (work.shared or work.requests):
                tx.discard()
                return inv
            announcements = housekeeping.settle_archive(self.conn, inv.id, actor, work, lang=lang)
            if posts is not None:
                posts.extend(announcements)
            if notices is not None:
                notices.extend(Msg("editor_withdrawn", campaign=name) for _, name, _ in work.requests)
            if notices is not None and (notice := work.notice()):
                notices.append(notice)
            # trigger trg_investigators_archive_clears_active removes active slots
            self._write(
                inv,
                {"status": STATUS_ARCHIVED, "status_before_archive": inv.status, "archived_at": _now(self.conn)},
            )
        return self.get(actor_id, inv.id)

    def restore(self, actor_id: object, investigator_id: int, expect_rev: Optional[int] = None) -> Investigator:
        with self.write_attempt(actor_id, investigator_id, expect_rev, include_archived=True) as (inv, tx):
            if not inv.is_archived:
                tx.discard()
                return inv
            if reason := restore_reason(self.conn, inv):
                raise Conflict(reason)
            # Restore exactly the status it had; never infer "ready" from completeness.
            status = inv.status_before_archive if inv.status_before_archive in (STATUS_DRAFT, STATUS_READY) \
                else STATUS_DRAFT
            self._write(inv, {"status": status, "status_before_archive": None, "archived_at": None})
        return self.get(actor_id, inv.id)

    def delete(self, actor_id: object, investigator_id: int, expect_rev: Optional[int] = None, *, posts=None, lang="en") -> None:
        """Permanent deletion. Only archived investigators can be deleted."""
        with self.writing(actor_id, investigator_id, expect_rev, include_archived=True) as inv:
            if not inv.is_archived:
                raise InvalidState("Archive the investigator first; only archived investigators can be deleted.")
            self._ensure_not_in_campaign(inv)
            import time
            from engine.table import housekeeping
            actor = str(actor_id)
            work = housekeeping.retirement(self.conn, inv.id, actor, int(time.time()), deleting=True)
            if work.blocks:
                raise InvalidState(work.blocks[0])
            announcements = housekeeping.settle_archive(self.conn, inv.id, actor, work, deleting=True, lang=lang)
            if posts is not None:
                posts.extend(announcements)
            repo.delete(self.conn, inv.id, actor_id)
            drop_unused(self.conn)            # specializations only this investigator used

    # --- active selection --------------------------------------------------------
    def select(self, actor_id: object, investigator_id: int, guild_id: Optional[object] = None,
               everywhere: bool = False, expect_rev: Optional[int] = None) -> Investigator:
        """Make an investigator active in this server (default) or everywhere. The investigator it displaces
        in that scope changes too (its sheet says whether it is active), so its revision moves as well."""
        scope = GLOBAL_SCOPE if everywhere or not guild_id else guild_scope(guild_id)
        with self.writing(actor_id, investigator_id, expect_rev) as inv:
            displaced = repo.active_ids(self.conn, inv.owner_user_id, [scope]).get(scope)
            if displaced is not None and displaced != inv.id:
                touch(self.conn, displaced)
            repo.set_active(self.conn, inv.owner_user_id, scope, inv.id)
        return self.get(actor_id, inv.id)

    def clear_selection(self, actor_id: object, guild_id: Optional[object] = None,
                        everywhere: bool = False, expect_rev: Optional[int] = None) -> bool:
        """Remove this server's selection (default) or the global default.

        Returns whether a selection existed. Clearing a server selection makes
        the global default apply here again. The investigator that was selected is the one whose
        revision moves (``expect_rev`` is compared with it).
        """
        scope = GLOBAL_SCOPE if everywhere or not guild_id else guild_scope(guild_id)
        ids = repo.active_ids(self.conn, str(actor_id), [scope])
        existed = scope in ids
        if not existed:
            return False                      # nothing selected there: nothing to write
        with one_tx(self.conn):
            touch(self.conn, ids[scope], expect_rev)
            repo.clear_active(self.conn, str(actor_id), scope)
        return existed


def copy_name(name: str, suffix: str) -> str:
    """A copy's default name: the source's name, shortened so the suffix fits the name's limit."""
    return name[:NAME_MAX - len(suffix)].rstrip() + suffix


def _now(conn: sqlite3.Connection) -> str:
    return conn.execute("SELECT strftime('%Y-%m-%dT%H:%M:%fZ','now')").fetchone()[0]
