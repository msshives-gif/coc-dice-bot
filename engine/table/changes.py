"""Parse individual sheet edits. Cross-field checks and writes belong to the game."""
from engine.table.contracts import Bounds, Edit, Value


class InvalidEdit(ValueError):
    """The field key lets the writer choose the appropriate refusal."""


def valid_name(name):
    return isinstance(name, str) and name.strip() and name.isprintable() and len(name) <= 70


def copy_name(tx, target):
    """Check the name as stored on the newly allocated copy."""
    name, = tx.execute("SELECT name FROM characters WHERE character_id=?", (target,)).fetchone()
    return name if valid_name(name) else None


def text_edit(edit: Edit, limit: int, *, verbatim=False):
    """Verbatim fields retain whitespace, line breaks and the form's submitted clear value."""
    if edit.op == "clear" and not verbatim:
        return ""
    if edit.op not in ("set", "clear") or not isinstance(edit.value, str):
        raise InvalidEdit(edit.key)
    value = edit.value if verbatim else edit.value.strip()
    if len(value) > limit or (not verbatim and not value.isprintable()):
        raise InvalidEdit(edit.key)
    return value


def counter_edit(edit: Edit, bounds: Bounds, old=None, blank=0, *, absolute=False, warnings=None, label=None):
    """An absolute entry parses the submitted integer itself, including a possible sign.
    Relative forms use unsigned magnitudes and a separate operation, with a value for blanks.
    """
    if absolute:
        if edit.op not in ("set", "clear"):
            raise InvalidEdit(edit.key)
        try:
            value = int(edit.value)
        except (TypeError, ValueError):
            raise InvalidEdit(edit.key) from None
    else:
        if edit.op == "clear" or (edit.op == "set" and edit.value == ""):
            return blank
        raw = str(edit.value).strip()
        if not raw.isdecimal() or len(raw) > 19 or edit.op not in ("set", "add", "subtract"):
            raise InvalidEdit(edit.key)
        value = int(raw)
        if edit.op != "set":
            if old is None:
                raise InvalidEdit(edit.key)
            value = old + (value if edit.op == "add" else -value)
    if (bounds.low is not None and value < bounds.low) or (bounds.high is not None and value > bounds.high):
        raise InvalidEdit(edit.key)
    if bounds.usual and warnings is not None and value != old:
        low, high, page = bounds.usual
        if not low <= value <= high:
            from engine import launch
            from engine.text.i18n import render
            from engine.table.exceptions_log import Flag
            text = render(launch.current().texts.exceptions.number, field=label or edit.key,
                          value=value, low=low, high=high, page=page)
            warnings.append(Flag(text, edit.key, value))
    return value


def edit_value(edit: Edit, item: Value, **options):
    """Read a counter's allowed operation, limits and blank from the same value the editor uses."""
    if edit.op not in item.ops:
        raise InvalidEdit(edit.key)
    return counter_edit(edit, item.ops[edit.op], item.now, item.blank.value if item.blank else None, **options)
