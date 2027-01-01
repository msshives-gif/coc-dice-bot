"""Private copies of submitted text. Only a live, admitted form can issue a retry."""
from __future__ import annotations

from dataclasses import dataclass

from engine import launch
from engine.discord import controls, delivery, replies, screen_tags
from engine.storage.connection import get_conn
from engine.table import receipts
from engine.text import limits
from engine.text.i18n import render
from engine.text.post_text import escape_lines


def incoming(it):
    """Both legacy rows and newer wrapped inputs, including empty answers."""
    return tuple(item["value"] for row in (it.data or {}).get("components", ())
                 for item in row.get("components", ()) or (row.get("component", {}),)
                 if isinstance(item.get("value"), str))


def capture(form, it, values):
    if getattr(form, "keep_draft", False):
        delivery.record(it).draft = Draft(form, tuple(values), it.user.id)


def returned(it):
    """Even before admission, only this presser's own input may be returned. Never recover a sheet here."""
    if draft := delivery.record(it).draft:
        return draft.values if draft.user == it.user.id else ()
    custom = (getattr(it, "data", None) or {}).get("custom_id")
    if isinstance(custom, str):
        key = controls.bare(custom)
        if (key.startswith(("screen:jstep:", "screen:jform:", "jbuild:"))
                and screen_tags.marked(key, "f") and not launch.current().sheet_editor):
            return incoming(it)
    return ()


def _already_saved(it):
    rec = delivery.record(it)
    if rec.status in (delivery.Status.SAVED, delivery.Status.PARTIAL, delivery.Status.DELIVERED):
        return True
    custom = rec.draft.form.custom_id if rec.draft else it.data["custom_id"]
    if controls.bare(custom).startswith("jbuild:"):
        return shared_saved(it, custom)
    with get_conn(it.client.db_path) as tx:
        return saved(tx, it, custom)


async def unavailable(it, reason):
    if (values := returned(it)) and not _already_saved(it):
        return await give_back(it, values, header=reason)
    return await replies.private(it, reason)


def shared_saved(it, custom=None):
    """A dead opaque address grants no sheet access. Only acknowledge this presser's own save."""
    key = controls.bare(custom or (it.data or {}).get("custom_id", ""))
    if not key.startswith("jbuild:"):
        return False
    with get_conn(it.client.db_path) as tx:
        row = tx.execute("""SELECT 1 FROM receipts r JOIN build_presses b ON b.request=r.request
                            WHERE r.confirmation IN (?, ?) AND b.presser=?
                              AND json_extract(r.outcome,'$.status')='done'""",
                         (key, controls.stamped(key), str(it.user.id))).fetchone()
    return bool(row)


def saved(tx, it, custom):
    """Sheet receipts use bare IDs. Step receipts use the form ID as dispatched."""
    bare = controls.bare(custom)
    prior = receipts.editor_saved(tx, it.id, bare)
    if not prior and bare.startswith("screen:jstep:"):
        prior = receipts.editor_saved(tx, it.id, controls.stamped(bare))
    return prior is not None and prior.status in ("done", "replayed")


async def give_back(it, values, *, header="", view=None, errors=(), screen="", previous=False, reopen=True, embed=None):
    """Keep the retry and the first reasons together. Never clip the player's input."""
    lang = replies.presser_language(None, it)
    title = "box_previous" if previous else "box_blocked" if errors else "box_return"
    lines = [] if header == render("sheets_unsaved", lang) else [render(title, lang)]
    if header:
        lines.append(limits.fit(header, 380))
    if view is None and reopen:
        lines.append(render("box_open", lang))
    full = False
    for i, problem in enumerate(errors):
        short = problem if len(problem) <= 390 else problem[:110] + "…" + problem[-240:]
        if sum(len(x) + 1 for x in lines) + len(short) > 1300:
            lines.append(render("box_more", lang, n=len(errors)-i))
            full = True
            break
        full |= short != problem
        lines.append(short)
    raw = "\n".join(values)
    quote = "> " + escape_lines(raw).replace("\n", "\n> ") if raw else ""
    body = "\n".join(lines)
    if len(body) + len(quote) + 1 <= limits.MESSAGE - (200 if screen else 0):
        body = "\n".join(filter(None, (body, quote)))
        upload = raw if any(v != v.strip() or escape_lines(v) != v for v in values if v) else None
    else:
        body += "\n" + render("box_file", lang)
        upload = raw
    if full:
        upload = raw + "\n\n" + "\n".join(errors)
    room = limits.MESSAGE - len(body) - 1
    if screen and room > 80:
        body += "\n" + limits.fit(screen, room)
    card = {"embed": embed} if embed is not None else {}
    return await replies.private(it, body, view, quote=upload, **card)


async def expired(it, screen="", view=None, *, saved_before=False):
    lang = replies.presser_language(None, it)
    return await give_back(it, incoming(it), header="" if saved_before else render("sheets_unsaved", lang),
                           screen=screen, view=view, previous=saved_before)


@dataclass(frozen=True)
class Draft:
    form: object
    values: tuple[str, ...]
    user: int

    async def consumed(self, it):
        with get_conn(it.client.db_path) as tx:
            if not saved(tx, it, self.form.custom_id):
                return False
        await self.current(it, previous=True)
        return True

    async def busy(self, it):
        await self.blocked(it, header=render("box_busy", replies.presser_language(None, it)))

    async def validate(self, it):
        if await self.consumed(it):
            return False
        field = self.form.parts[0][0]
        if field.ordered:
            _, errors = field.ordered.read(self.values[0], replies.presser_language(None, it))
            if errors:
                await self.blocked(it, errors)
                return False
        return True

    async def current(self, it, header="", *, previous=False):
        if getattr(self.form, "build_card", None):
            screen, view = "", None
        else:
            screen, view = self.form.current(it, previous)
        await give_back(it, self.values, header=header, screen=screen, view=view, previous=previous)

    async def blocked(self, it, errors=(), *, header=""):
        lang = replies.presser_language(None, it)
        view = self.form.retry_view(it)
        view.draft = self
        view.add(render("box_again", lang), self.retry)
        self.form.tag_retry(it, view)
        if card := getattr(self.form, "build_card", None):
            card.bind(view, retry=self.user)
        return await give_back(it, self.values, header=header, view=view, errors=errors)

    async def retry(self, it):
        if self.user != it.user.id:
            return await replies.refuse(it, "not_yours")
        delivery.record(it).draft = self
        await self.form.retry(it, self)
