"""Sheet access checks and page lookups determine what the current viewer can open."""
from __future__ import annotations

from typing import NamedTuple
from zlib import crc32

from engine import launch
from engine.storage import builds
from engine.discord import replies, sheet_page
from engine.storage.connection import get_conn
from engine.table import audience, contracts
from engine.text.i18n import localize, render


class Place(NamedTuple):
    """Where a section screen is. Keys, not positions: a sheet can gain or lose a page meanwhile."""
    page: str
    section: str
    window: int = 0
    row: int = 0
    editor: int = 0
    origin: str = ""
    defer_private: bool = False

    @property
    def code(self):
        """Up to four digits that find the same page and section in a restored ID."""
        return crc32(f"{self.page}\n{self.section}".encode()) % 10**4


def _access(tx, user, character, campaign=None):
    access = audience.sheet_access(tx, user, character, campaign)
    if campaign is not None and access != audience.Access(audience.VIEW, campaign):
        return None
    return access


def _viewing(tx, it, character, lang=None, *, campaign=None, public=False):
    """The presser as the viewer of a sheet (contracts.Viewing), or None when they may not see it. ``campaign``: the
    one a GM's page was opened for; ``public``: the page is (or goes) on a post in the channel."""
    access = _access(tx, builds.owner(it.user.id, character), character, campaign) if character is not None else audience.Access(audience.EDIT)
    if access is None:
        return None
    return contracts.Viewing(str(builds.owner(it.user.id)), character, lang or replies.language(tx, it),
                             getattr(it, "channel_id", None), getattr(it, "guild_id", None), access.mode,
                             access.campaign, "channel" if public else "private")


def _owned(tx, viewer):
    """The sheet's name, for its owner only (who alone may change it)."""
    access = _access(tx, viewer.user, viewer.character)
    if access is None or access.mode != audience.EDIT:
        return None
    return tx.execute("SELECT name FROM characters WHERE character_id=?", (viewer.character,)).fetchone()


async def _may_see(it, character, campaign=None, *, answer=None, held=False):
    """Whether the presser may see the sheet now. If not, privately: to a GM who had this page, the true reason (the
    campaign ended, their role ended, the character left it); to anyone else "no longer available", the same for a
    sheet that is gone as for one they never had, so nothing tells the two apart (``answer`` sends it: a new
    private message unless the caller's screen says it in place)."""
    with get_conn(it.client.db_path) as tx:
        if _access(tx, builds.owner(it.user.id, character), character, campaign) is not None:
            return True
        lost = audience.sheet_lost(tx, builds.owner(it.user.id), character, campaign, held=held)
        lang = replies.language(tx, it)
    if lost:
        await replies.refuse(it, lost[0], it.client.db_path, **lost[1])
    else:
        await (answer or replies.private)(it, render("action_gone", lang))
    return False


def _name(tx, viewer, kind, key, lang):
    name = contracts.name_of(tx, kind, key, viewer.character, viewer, "private")
    return localize(name, lang) if name else render("sheets_value", lang)


def _uses(screen):
    return launch.current().uses(screen)


async def _allowed(it, user, channel, *, public=False):
    if builds.current.get():
        return str(user) == builds.current.get().build.owner and str(channel) == builds.current.get().build.channel
    return await replies.admit(it, audience.ACTOR, audience.About(channel=channel, actor=user, private=not public),
                               channel=True)


def _forms(state, *, section=False):
    if state is None:
        return [f for f in contracts.sheet_forms() if section and f.fields and f.when == "section"]
    phase = "draft" if state.next is not None else "ready"
    allowed = ("always", phase, state.next) + (("section",) if section else ())
    return [form for form in contracts.sheet_forms() if form.fields and form.when in allowed
            and (state.forms is None or form.key in state.forms)]


def _place(viewer):
    """Where the viewer reads the page: "channel" for a post everyone sees, else "private"."""
    return getattr(viewer, "place", "private")


def _view_page(tx, viewer, index):
    page = sheet_page.checked(contracts.sheet_view(tx, viewer.character, "", viewer, _place(viewer)))[0]
    index = min(index, max(0, len(page.pages) - 1))
    if index:
        page = sheet_page.checked(contracts.sheet_view(tx, viewer.character, page.pages[index], viewer, _place(viewer)))[0]
    return page, index


def _pages(tx, viewer):
    return sheet_page.checked(contracts.sheet_view(tx, viewer.character, "", viewer, _place(viewer)))[0].pages or ("",)


def _find(tx, viewer, code, window, row, editor=False, origin=""):
    """The place a restored ID names, wherever its page is now. An ambiguous code finds nothing."""
    found = []
    for index, key in enumerate(_pages(tx, viewer)):
        for section in _view_page(tx, viewer, index)[0].sections:
            place = Place(key, section.key, window, row, origin=origin if origin in dict(section.hosts) else "",
                          defer_private=section.defer_private)
            if place.code == code:
                found.append(place._replace(editor=index) if editor else place)
    return found[0] if len(found) == 1 else None
