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


def components(it):
    """Both legacy rows and newer wrapped inputs, including empty answers."""
    for row in (getattr(it, "data", None) or {}).get("components", ()):
        yield from row.get("components", ()) or (row.get("component", {}),)


def _submitted(it):
    return (item for item in components(it) if isinstance(item.get("value"), str))


def incoming(it):
    return tuple(item["value"] for item in _submitted(it))


def mark_inputs(inputs, opener):
    """Keep the route on every field. A submission can omit unanswered fields."""
    for index, field in enumerate(inputs):
        field.custom_id = f"again:{opener}#{index}"


def _caption(row):
    data = row.to_component_dict()
    return data.get("label") or data.get("placeholder") or ""


def mark_labels(form):
    """Discord sends field IDs and values back, without their displayed captions."""
    fields = [(row, getattr(row, "component", row)) for row in form.children]
    if not getattr(form, "keep_draft", False) and not any(
            controls.bare(getattr(item, "custom_id", "") or "").startswith("again:") for _, item in fields):
        return
    for index, (row, item) in enumerate(fields):
        custom = controls.bare(getattr(item, "custom_id", "") or "")
        if not custom or "|" in custom:
            continue
        caption = _caption(row)
        prefix = custom if custom.startswith("again:") else f"field:{index}"
        if prefix.startswith("again:") and "#" not in prefix:
            prefix += f"#{index}"  # older readers also stop at the field number
        if caption and len(prefix) + 1 + len(caption) <= controls.BARE_LIMIT:
            item.custom_id = prefix + "|" + caption


def field_label(item):
    key = controls.bare(item.get("custom_id") or "")
    return key.partition("|")[2] if key.startswith(("again:", "field:")) else ""


def retry_key(it):
    """A field can name its opener on the redrawn screen. Never use this hint to load or save data."""
    for item in components(it):
        key = controls.bare(item.get("custom_id") or "")
        if key.startswith("again:"):
            return key[6:].partition("|")[0].partition("#")[0]
    return ""


def direction(lang, item, option=""):
    if item is None or item.disabled:
        return ""
    title = getattr(item, "label", None) or item.placeholder
    if option:
        title += " → " + option
    return render("form_again", lang, control=title)


def capture(form, it, values):
    if getattr(form, "keep_draft", False):
        delivery.record(it).draft = Draft(form, tuple(values), it.user.id)


def returned(it):
    """Even before admission, only this presser's own input may be returned. Never recover a sheet here."""
    if draft := delivery.record(it).draft:
        opener = getattr(draft.form, "draft_user", draft.user)
        return draft.values if opener == draft.user == it.user.id else ()
    custom = (getattr(it, "data", None) or {}).get("custom_id")
    if isinstance(custom, str):
        key = controls.bare(custom)
        if (key.startswith(("screen:jstep:", "screen:jform:", "screen:jbegin:", "screen:jrows:", "screen:jsec:", "jbuild:"))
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
        return await give_back(it, values, header=reason, recovery=delivery.record(it).draft is None)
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
    if not prior and bare.startswith(("screen:jstep:", "screen:jbegin:")):
        prior = receipts.editor_saved(tx, it.id, controls.stamped(bare))
    return prior is not None and prior.status in ("done", "replayed")


async def give_back(it, values, *, header="", view=None, errors=(), screen="", previous=False, reopen=True, embed=None,
                    recovery=False, lang=None, labels=None):
    """Keep the retry and the first reasons together. Never clip the player's input."""
    lang = lang or replies.presser_language(None, it)
    if previous:
        title = "box_previous"
    elif recovery:
        title = "sheets_unsaved" if not header and (view is not None or not screen and reopen) else "old_screen"
    elif errors:
        title = "box_blocked"
    elif getattr(view, "draft", None) and header:
        title = "box_refused"
    else:
        title = "box_return"
    covered = title == "box_refused" and header.endswith(render("box_form_unsaved", lang))
    lines = [] if covered else [render(title, lang)]
    if header:
        lines.append(limits.fit(header, 380))
    elif recovery and not previous:
        if view is not None:
            menu = getattr(view, "edit_select", None)
            lines.append(render("form_menu", lang, menu=menu.placeholder) if menu and not menu.disabled
                         else render("form_here", lang))
        elif screen:
            lines.append(render("form_route", lang))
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
    # The live draft has the displayed fields in capture order. A restart has only the wire copy.
    if labels is None:
        draft = delivery.record(it).draft
        if draft and draft.user == it.user.id:
            labels = [_caption(row) for row in draft.form.children]
        else:
            labels = [field_label(item) for item in _submitted(it)]
    preserve = any(v != v.strip() or escape_lines(v) != v for v in values if v)
    if len(labels) == len(values):
        values = [f"{label} · {value}" if label and value else value for label, value in zip(labels, values)]
    raw = "\n".join(filter(None, values))
    quote = "> " + escape_lines(raw).replace("\n", "\n> ") if raw else ""
    body = "\n".join(lines)
    if len(body) + len(quote) + 1 <= limits.MESSAGE - (200 if screen else 0):
        body = "\n".join(filter(None, (body, quote)))
        upload = raw if preserve else None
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


def _opener(it, view, lang):
    """Name only a unique, visible control on the admitted redraw."""
    from engine.discord.sheet_fields import box_marker

    custom = controls.bare(it.data.get("custom_id", ""))
    matches = [button for key, button in getattr(view, "form_buttons", {}).items()
               if button in view.children and not button.disabled and screen_tags.marked(custom, box_marker(key))]
    if len(matches) == 1:
        return direction(lang, matches[0])
    # The draft may have moved to a different step since the form opened.
    if custom.startswith("screen:jstep:") and view is not None:
        jump = render("steps_jump", lang)
        if any(getattr(item, "placeholder", None) == jump and not item.disabled for item in view.children):
            return render("form_step", lang, menu=jump)
        return render("steps_open", lang)
    return ""


async def reopen_form(it, text, view, lang):
    hint = _opener(it, view, lang) or render("form_here" if view else "steps_open", lang)
    return await replies.private(it, "\n".join(filter(None, (render("old_screen", lang), hint, text))), view)


async def expired(it, screen="", view=None, *, saved_before=False):
    lang = replies.presser_language(None, it)
    header = "" if saved_before else _opener(it, view, lang)
    return await give_back(it, incoming(it), screen=screen, view=view, header=header, previous=saved_before,
                           recovery=True, lang=lang)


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
