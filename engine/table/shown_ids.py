"""The permanent reference a person sees. Links between rows always use test_id."""
from collections.abc import Callable, Iterable
import re
import secrets


def _random_code() -> str:
    return secrets.token_hex(3)


_source = _random_code


def set_code_source(source: Callable[[], str] | None = None):
    global _source
    _source = source or _random_code


def normalise(typed: str | int) -> str | int | None:
    text = str(typed).strip().removeprefix("#").lower()
    if text.isascii() and text.isdecimal():
        digits = text.lstrip("0") or "0"
        if len(digits) <= 19 and int(digits) < 2**63:
            return int(digits)
    elif re.fullmatch("[a-f0-9]{6}", text):
        return text
    return None


def allocate(tx, visibility: str) -> str | None:
    """Call immediately before INSERT, under the same write lock and savepoint.

    A previous build can still insert rows. If it advanced the sequence, all
    those rows already use their own IDs, so resume numbering above them.
    """
    number, last, highest = tx.execute("""
        SELECT public_number, last_test,
               max(coalesce((SELECT seq FROM sqlite_sequence WHERE name='tests'), 0),
                   coalesce((SELECT max(test_id) FROM tests), 0))
        FROM roll_counter
    """).fetchone()
    if highest > last:
        number = highest
    public = visibility == "public"
    number += int(public)
    tx.execute("UPDATE roll_counter SET public_number=?, last_test=?", (number, highest + 1))
    if public:
        return None if number == highest + 1 else str(number)
    while True:
        code = normalise(_source())
        if isinstance(code, str) and not tx.execute(
                "SELECT 1 FROM tests WHERE shown_id=?", (code,)).fetchone():
            return code


def shown_many(tx, ids: Iterable[int]) -> dict[int, str]:
    keys = tuple(dict.fromkeys(ids))
    if not keys:
        return {}
    marks = ",".join("?" for _ in keys)
    rows = tx.execute(f"SELECT test_id, shown_id FROM tests WHERE test_id IN ({marks})", keys)
    return {key: value or str(key) for key, value in rows}


def shown(tx, test_id: int) -> str:
    return shown_many(tx, (test_id,))[test_id]


def lookup(tx, number, code, *, eligible=None) -> tuple[int | None, str | None]:
    """Typed command options. Omission is distinct from a supplied but unavailable reference."""
    if number is not None and code is not None:
        return None, "jr_choose_one"
    if number is None and code is None:
        return None, None
    found = resolve(tx, code if code is not None else number, eligible=eligible)
    return (found, None) if found is not None else (None, "jr_missing")


def resolve(tx, typed: str | int, *, eligible=None) -> int | None:
    value = normalise(typed)
    if value is None:
        return None
    if eligible is not None:
        matches = [key for key, shown_id in shown_many(tx, eligible).items() if shown_id == str(value)]
        if not matches:
            return None
        only, = matches
        return only
    return resolve_many(tx, (value,)).get(value)


def resolve_many(tx, values: Iterable[str | int]) -> dict[str | int, int]:
    """Resolve a page of normalised references. Only integers can name a row directly."""
    keys = set(values)
    if not keys:
        return {}
    numbers = [key for key in keys if isinstance(key, int)]
    where = "shown_id IN (" + ",".join("?" for _ in keys) + ")"
    if numbers:
        where += " OR (shown_id IS NULL AND test_id IN (" + ",".join("?" for _ in numbers) + "))"
    rows = tx.execute("SELECT test_id, shown_id FROM tests WHERE " + where, (*map(str, keys), *numbers))
    found = {}
    for number, shown_id in rows:
        key = normalise(shown_id) if shown_id else number
        if key in found:
            raise ValueError("Ambiguous roll reference")
        found[key] = number
    return found
