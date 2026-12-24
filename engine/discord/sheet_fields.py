"""A field has the same shape and operation wherever the sheet opens it."""
import discord

from engine.table import contracts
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


def save_button(title, valid, *, emoji=None, row=None):
    """An incomplete or invalid preview keeps its Save in place."""
    return discord.ui.Button(label=limits.fit(title, limits.BUTTON_LABEL, separators=()), row=row, emoji=emoji,
                             style=discord.ButtonStyle.success, disabled=not valid)
