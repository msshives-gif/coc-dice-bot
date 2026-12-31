"""Address one step, one bounded detail and one return to Review. No user input."""
from __future__ import annotations

from base64 import urlsafe_b64decode, urlsafe_b64encode
import re
from struct import Struct
from typing import NamedTuple

from engine import launch
from engine.discord import delivery, form_drafts, replies, screen_tags
from engine.storage import builds
from engine.storage.connection import get_conn
from engine.table import audience
from engine.text.i18n import render
from engine.table import steps

# 21 bytes leave room for the largest channel and sheet plus a 13-digit random suffix.
_ADDRESS = Struct(">QHBHHHHH")
_QUESTION = Struct(">QHQH")


class Place(NamedTuple):
    character: int
    revision: int = -1
    step: str = ""
    detail: str | steps.Subpage | steps.Question = ""
    fixing: bool = False
    page: int = 0
    window: int = 0
    code: int | None = None
    review_page: int | None = None
    editor: steps.Target | None = None  # transient handoff, the tag records the way back
    live: bool = False  # expiration marker only, never the proposal

    def route(self, target):
        if target.step == "stay":
            return self
        if target.step == "editor":
            return self._replace(editor=target)
        if target.step == "review":
            return Place(self.character, step="review", page=target.page if self.review_page is None else self.review_page)
        fixing = self.step == "review" and self.code is not None
        return Place(self.character, step=target.step, detail=target.detail, page=target.page,
                     fixing=self.fixing or fixing, review_page=self.page if fixing else self.review_page)


def _owner(tx, character):
    return tx.execute("SELECT owner,name,revision FROM live_characters WHERE character_id=?", (character,)).fetchone()


async def _admit(it, place, channel):
    if builds.current.get():
        _checked(it, place)
        return True
    with get_conn(it.client.db_path) as tx:
        row = _owner(tx, place.character)
    if not row:
        lang = replies.language(it.client.db_path, it)
        await form_drafts.unavailable(it, render("action_gone", lang)+" "+render("steps_open", lang))
        return False
    about = audience.About(channel=channel, owner=row[0], private=True)
    if not await replies.admit(it, audience.OWNER, about, channel=True):
        return False
    delivery.record(it).sheet = delivery.SheetPress(str(it.user.id), str(channel), place.character, place.revision)
    return True


def _checked(it, at):
    subject = delivery.record(it).sheet
    if subject is None:
        raise builds.Expired
    return subject.check(it, at.character, at.revision)


def _fresh(it, at):
    subject = _checked(it, at)
    with get_conn(it.client.db_path) as tx:
        row = _owner(tx, subject.character)
    return row and row[2] == subject.revision


def address(at):
    def bound(field, value, maximum, low=0):
        if type(value) is not int or not low <= value <= maximum:
            raise ValueError(f"Step address {field} must be in {low}..{maximum}")

    bound("character", at.character, 2**63-1, 1)
    bound("revision", at.revision, 2**63-1)
    bound("page", at.page, 65535)
    bound("window", at.window, 65535)
    if type(at.live) is not bool or type(at.fixing) is not bool:
        raise ValueError("Step address live and fixing must be flags")
    if at.code is None:
        if (at.live or at.review_page is not None or not re.fullmatch(r"\w+", at.step)
                or at.step == "review" and (at.detail or at.fixing)):
            raise ValueError("Invalid legacy step address")
        if not isinstance(at.detail, str) or not re.fullmatch(r"\w*", at.detail):
            raise ValueError("Use a coded step for a subpage")
        text = f"{at.step}.{at.detail}.{at.revision}.{int(at.fixing)}.{at.page}"
        return text + (f".{at.window}" if at.window else "")
    bound("code", at.code, 65535)
    if (not at.code and (at.detail != "" or at.fixing or at.live or at.step != "review")
            or at.code and at.step == "review" or at.review_page is not None and not at.fixing):
        raise ValueError("Invalid step address code, detail or return page")
    if at.review_page is not None:
        bound("review_page", at.review_page, 65534)
    part = at.detail
    back = (at.review_page or 0)+1 if at.fixing else 0
    if isinstance(part, steps.Question):
        if at.page or at.window or at.live:
            raise ValueError("A question replaces the detail and indices")
        raw = _QUESTION.pack(at.revision, at.code, part.number, back)
        return "@"+urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    if part != "" and not isinstance(part, steps.Subpage):
        raise ValueError("A coded step takes only a Subpage")
    indices = (part.key, part.first, part.second) if part else (0, 0, 0)
    revision = at.revision | (int(at.live) << 63)
    raw = _ADDRESS.pack(revision, at.code, *indices, at.page, at.window, back)
    return "~"+urlsafe_b64encode(raw).decode("ascii")


def tag(view, it, at, *, marker=""):
    text = address(at)
    if not screen_tags.fits("jstep", it.channel_id, at.character, text):
        raise ValueError("Step address too long")
    return screen_tags.tag(view, "jstep", at.character, text, ctx=it, marker=marker)


def parse(custom, *, unbound=False):
    if len(custom) > screen_tags.BARE_LIMIT:
        return None
    found = re.fullmatch(r"screen:jstep:(\d{1,20}):(\d{1,19}):([^:]+):[a-f0-9]+", custom)
    if not found or not 0 < (character := int(found[2])) < 2**63 or not int(found[1]) < 2**64:
        return None
    if not unbound and not int(found[1]):
        return None
    channel, text = int(found[1]), found[3]
    if re.fullmatch(r"@[A-Za-z0-9_-]{27}", text):
        rev, code, question, back = _QUESTION.unpack(urlsafe_b64decode(text[1:]+"="))
        if rev >= 2**63 or not code or not 0 < question < 2**63:
            return None
        return channel, Place(character, rev, detail=steps.Question(question), fixing=bool(back),
                              code=code, review_page=back-1 if back else None)
    if re.fullmatch(r"~[A-Za-z0-9_-]{28}", text):
        rev, code, key, a, b, page, window, back = _ADDRESS.unpack(urlsafe_b64decode(text[1:]))
        live, rev = divmod(rev, 2**63)
        if (not key and (a or b)) or (not code and (key or back or live)):
            return None
        part = steps.Subpage(key, a, b) if key else ""
        return channel, Place(character, rev, "" if code else "review", part, bool(back), page,
                              window, code, back-1 if back else None, live=bool(live))
    old = re.fullmatch(r"(\w+)\.(\w*)\.(\d{1,19})\.([01])\.(\d+)(?:\.(\d+))?", text)
    if (old and not (old[1] == "review" and (old[2] or old[4] == "1"))
            and int(old[3]) < 2**63 and max(int(old[5]), int(old[6] or 0)) <= 65535):
        return channel, Place(character, int(old[3]), old[1], old[2], old[4] == "1", int(old[5]), int(old[6] or 0))


def problem(tx, character, order, target):
    """A game may return a localized refusal instead of False, e.g. for a settled question."""
    if not order:
        return "action_gone"
    if target.step == "editor" and not launch.current().commands.step_editor:
        return "action_gone"
    if target.step not in ("review", "editor") and not any(s.key == target.step and s.available for s in order):
        return "action_gone"
    if order[0].code is None:
        return ""
    if target.detail != "" and not isinstance(target.detail, (steps.Subpage, steps.Question)):
        return "action_gone"
    result = steps.valid(tx, character, target.step, target.detail, target.page)
    return "" if result is True else result if hasattr(result, "code") else "action_gone"


def locate(tx, at, order, display, revision, saved, after):
    """Re-evaluate a link or the result of a save against the current snapshot."""
    by_key = {s.key: s for s in order}
    codes = {s.code: s.key for s in order}
    coded = None not in codes
    if (coded or len(codes) > 1) and (not coded or len(codes) != len(order)):
        raise ValueError("Supply distinct codes for the entire step order")
    if coded and not launch.current().step_valid:
        raise ValueError("Coded steps require Game.step_valid")
    here = next((s.key for s in order if (s.resume or s.missing) and s.available), "review")
    stale = at.revision not in (-1, revision) and not saved
    if stale:
        at = Place(at.character)
    requested = bool(at.step or at.code is not None)
    if at.code and not at.step:
        at = at._replace(step=codes.get(at.code, ""))
    elif at.code is not None and not coded:
        at = Place(at.character)
    if saved:
        if after:
            at = at.route(after)
        else:
            target = "review" if at.step == "review" else here
            page = at.page if target == at.step else 0
            if at.fixing and at.step in by_key:
                step = by_key[at.step]
                target = at.step if step.missing else "review"
                page = at.page if step.missing else display.index(step)//10
                if at.review_page is not None and not step.missing:
                    page = at.review_page
            if not (coded and at.fixing and target == at.step):
                at = Place(at.character, step=target, fixing=at.fixing and target != "review", page=page)
    notice = "steps_stale" if stale else ""
    editor = at.editor
    if editor:
        notice = problem(tx, at.character, order, editor)
        if notice:
            editor = None
    issue = "action_gone" if not at.step or at.step == "review" and at.detail else problem(
        tx, at.character, order, steps.Target(at.step, at.detail, at.page))
    if issue:
        if coded and requested and not editor:
            notice = notice or issue
        if coded:
            if at.fixing:
                at = Place(at.character, step="review", page=at.review_page or 0)
            else:
                if problem(tx, at.character, order, steps.Target(here)):
                    here = "review"
                at = Place(at.character, step=here)
        else:
            at = at._replace(step=here, detail="", page=0)
    code = (0 if at.step == "review" else by_key[at.step].code) if coded else None
    return at._replace(revision=revision, code=code, editor=editor), notice


def reopened(at, custom, modal):
    if at.live:
        return "preview_lost"
    if screen_tags.marked(custom, "d"):
        return "ticks_reopen"
    if screen_tags.marked(custom, "b") or screen_tags.marked(custom, "a"):
        return "ticks_return"
    if at.code is not None and screen_tags.marked(custom, "c"):
        return "browse_lost"
    if at.code is not None and screen_tags.marked(custom, "e"):
        return "action_again"
    return "sheets_unsaved" if modal else "sheets_again"
