"""A field has the same shape and operation wherever the sheet opens it."""
from dataclasses import replace
from zlib import crc32

import discord

from engine.discord import announcer, form_drafts, screen_tags
from engine.table import contracts, typed_box
from engine.text import limits
from engine.text.i18n import localize, render


def add_field(modal, field, lang):
    default = field.initial
    hint = localize(field.placeholder, lang)
    if field.style == "signed":
        hint = hint or render("sheets_signed", lang, value=default if default is not None else "—")
        default = None
    paragraph = field.paragraph or field.style == "paragraph"
    return modal.add_text(
        limits.fit(localize(field.caption, lang), limits.FORM_LABEL, separators=()), default,
        max_length=min(field.maximum or limits.TEXT_INPUT, limits.TEXT_INPUT), required=field.required,
        style=discord.TextStyle.paragraph if paragraph else discord.TextStyle.short,
        placeholder=limits.fit(hint, limits.FORM_HINT, separators=()) or None,
        description=limits.fit(localize(field.what_blank_does, lang), limits.FORM_HINT, separators=()) or None)


def capture(form, interaction):
    """discord.py refreshes the same modal's fields on a second Submit, even during the first defer."""
    if not hasattr(interaction, "extras"):
        interaction.extras = {}
    interaction.extras["sheet_fields"] = {item.custom_id: item.value for item in form.walk_children()
                                         if isinstance(item, discord.ui.TextInput)}
    form_drafts.capture(form, interaction, interaction.extras["sheet_fields"].values())


def submitted(interaction, control):
    values = getattr(interaction, "extras", {}).get("sheet_fields")
    return control.value if values is None else values[control.custom_id]


def operation(field, entry, raw):
    """Only a signed field interprets relative changes. Games validate absolute values and ranges."""
    op = "set" if raw else "clear"
    if entry == "signed" and len(raw) > 1:
        if raw.startswith("="):
            raw = raw[1:]
        elif raw.startswith(("+", "-")):
            op, raw = ("add" if raw[0] == "+" else "subtract"), raw[1:]
    return contracts.Edit(field.key, op, raw, field.row)


def captions(rows, tag, limit=limits.FORM_LABEL):
    """Keep both the total and this pool's contribution when long field names have to give way."""
    tails = [f" = {'?' if total is None else total} · {tag} {current}" for _, total, current in rows]
    names = limits.apart([name for name, _, _ in rows], [max(1, limit - len(tail)) for tail in tails], separators=())
    return [limits.fit(name + tail, limit, separators=()) for name, tail in zip(names, tails)]


def box_marker(key):
    """A navigation hint in the existing hex suffix, never authority to save."""
    return f"f{crc32(key.encode()) & 0xffff:04x}"


def fresh_control(boxes, custom, lang):
    for control in boxes:
        if screen_tags.marked(custom, box_marker(control.key)):
            field, = control.fields
            return replace(control, fields=(replace(field, caption=render("box_fresh", lang),
                                                    what_blank_does=render("box_fresh", lang)),))


class Box:
    """The opening snapshot, retained separately from the text on a retry."""
    def __init__(self, modal, labels, values, lang, initial=None, *, fresh=False):
        self.labels, self.values = labels, values
        self.lang = lang
        if initial is None:
            initial = typed_box.lines(((name, values[key].stored)
                                       for key, name in typed_box.display(labels).items()), lang=lang)
        note = render("box_fresh", lang) if fresh else None
        self.input = modal.add_text(modal.title, initial, style=discord.TextStyle.paragraph,
                                    max_length=limits.TEXT_INPUT, description=note)

    def edits(self, text):
        bounds = {k: v.ops["set"] for k, v in self.values.items()}
        blank = {k for k, v in self.values.items() if "clear" in v.ops or v.stored is None}
        largest = max(abs(n) if n is not None else 2**63 - 1 for b in bounds.values() for n in (b.low, b.high))
        result = typed_box.read(text, self.labels, largest=largest, bounds=bounds, blank=blank)
        edits = [contracts.Edit(k, "clear" if v is None else "set", "" if v is None else str(v))
                 for k, v in result.entries.items() if v != self.values[k].stored]
        return edits, typed_box.problems(result, self.lang)


def field_menu(view, control, label, lang, open_form):
    """Select a subset for an immediate modal, without saving or staging ticks."""
    options = [(f.key, localize(f.caption, lang), str(f.initial or "")) for f in control.fields]
    menu = view.choose_keys(options, None, label, open_form, multiple=limits.FORM_FIELDS)
    menu.disabled = control.disabled


def subset(control, keys):
    fields = tuple(f for f in control.fields if f.key in keys)
    if 0 < len(keys) == len(fields) <= limits.FORM_FIELDS:
        return replace(control, fields=fields)


class Name(announcer.Modal):
    keep_draft = True
    capture_submission = capture

    def __init__(self, it, title, caption, variant, limit, key, *, share=False):
        super().__init__(title=title)
        self.owner, self.channel = it.user.id, it.channel_id
        self.variant, self.limit, self.form_key = variant, limit, key
        self.share = share
        self.caption = caption
        self.name = self.add_text(caption, required=True, max_length=70)
        screen_tags.tag(self, "jbegin", detail=str(it.user.id), ctx=it, marker=box_marker(key))

    async def interaction_check(self, interaction):
        from engine.discord import sheet_viewer
        capture(self, interaction)
        return await sheet_viewer.allowed(interaction, self.owner, self.channel)

    async def on_submit(self, interaction):
        from engine.discord import replies, sheets
        name = submitted(interaction, self.name)
        await replies.defer_private(interaction)
        await sheets.start(interaction, name, self.variant, limit=self.limit, form_id=self.custom_id,
                           data={"guided": True} if self.form_key == "guided" else None, share=self.share)

    def retry_view(self, it):
        from engine.discord import sheets
        return sheets.Controls(it)

    def tag_retry(self, it, view):
        screen_tags.tag(view, "jbegin", detail=str(self.owner), ctx=it)

    def current(self, it, previous):
        return render("steps_open"), None

    async def retry(self, it, draft):
        form = Name(it, self.title, self.caption, self.variant, self.limit, self.form_key, share=self.share)
        form.name.default = draft.values[0]
        await it.response.send_modal(form)
