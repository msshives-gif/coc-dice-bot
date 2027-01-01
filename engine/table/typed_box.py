"""One absolute value per named line. Hosts supply vocabulary and bounds."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from engine.text import limits, neutral

_NUMBER = re.compile(r"\d+$")
_SIGNS = "+-−＋－"
_SEPARATORS = ":=：＝"


def _fit(rows, notes, lang):
    # Count each row with its newline. The last one needs it only if an omission note follows.
    size = sum(len(row) + 1 for row in rows)
    if size - 1 > limits.TEXT_INPUT:
        total = len(rows)
        while rows:
            size -= len(rows.pop()) + 1
            count = total - len(rows)
            if lang is None:
                omitted = neutral.ENGLISH["box_omitted"].format(n=count)
            else:
                from engine.text.i18n import render
                omitted = render("box_omitted", lang, n=count)
            if size + 2 + len(omitted) <= limits.TEXT_INPUT:
                return "\n".join([*rows, "# " + omitted])
    text = "\n".join(rows)
    for note in notes:
        line = "# " + "\n# ".join(note.splitlines())
        if len(text) + bool(text) + len(line) > limits.TEXT_INPUT:
            break
        text = text + "\n" + line if text else line
    return text


def lines(entries, notes=(), *, lang=None):
    """Ordered (label, value) pairs. Never cut a value or a note mid-line."""
    rows = []
    for label, value in entries:
        if label.lstrip().startswith(("#", "＃")):
            raise ValueError("Use the key for a label starting with a comment marker")
        rows.append(f"{label}: {value if value is not None else ''}".rstrip())
    return _fit(rows, notes, lang)


def _parts(line):
    number = _NUMBER.search(line)
    prefix = line[:number.start()].rstrip() if number else line
    sign = prefix[-1:] if number and prefix and prefix[-1] in _SIGNS else ""
    if sign:
        prefix = prefix[:-1].rstrip()
    separated = bool(prefix and prefix[-1] in _SEPARATORS)
    if separated:
        prefix = prefix[:-1].rstrip()
    elif not number:
        return "", "", None, False
    return prefix, sign, number[0] if number else None, separated


def display(names):
    """Use the key for a caption that would disappear into a comment."""
    labels = {k: k if v.lstrip().startswith(("#", "＃")) else v for k, v in names.items()}
    if any(v.lstrip().startswith(("#", "＃")) or len(v.splitlines()) != 1 for v in labels.values()):
        raise ValueError("A box needs a single-line label or key outside the comment syntax")
    return labels


def _content(raw, suffix):
    line = raw.strip()
    if not line or line.startswith(("#", "＃")):
        return ""
    if suffix and (match := suffix.search(raw)):
        return raw[:match.start()].strip()
    return line


def _prefixes(line):
    """Try the longest plausible name first, including names containing colons."""
    for match in reversed(list(re.finditer(r"[\W_]+", line))):
        if match.start():
            yield line[:match.start()].strip()


def add(text, names, *, vocabulary=None, aliases=None, suffix=None):
    """Append absent identities. Pass a key-to-label mapping or selected labels and the full vocabulary."""
    if hasattr(names, "items"):
        requested = display(names)
        vocabulary = vocabulary or names
    else:
        requested = {word: word for word in names}
        vocabulary = vocabulary or requested
    resolve = _lookup(vocabulary, aliases or {})
    seen = set()
    for raw in text.splitlines():
        line = _content(raw, suffix)
        if not line:
            continue
        name, _, _, separated = _parts(line)
        key = None if separated else resolve(line)
        if key is None and name:
            key = resolve(name)
        if key is None and not name:
            key = next((k for word in _prefixes(line) if (k := resolve(word)) is not None), None)
        if key is not None:
            seen.add(key)
    for key, label in requested.items():
        canonical = resolve(key)
        if canonical is None:
            raise ValueError("Unknown box entry")
        if canonical not in seen:
            word = display({canonical: label})[canonical]
            text += ("" if not text or text.endswith(("\n", "\r")) else "\n") + word + ":"
            seen.add(canonical)
    if len(text) > limits.TEXT_INPUT:
        raise ValueError("Box full")
    return text


@dataclass
class Reading:
    entries: dict[str, int | None] = field(default_factory=dict)
    unread: list[tuple[int, str, str]] = field(default_factory=list)
    numbers: dict[str, int] = field(default_factory=dict)
    spellings: dict[int, str] = field(default_factory=dict)
    details: dict[int, dict] = field(default_factory=dict)
    skipped: set[str] = field(default_factory=set)


def _lookup(names, aliases):
    keys = {}

    def register(word, key):
        folded = word.strip().casefold()
        if keys.setdefault(folded, key) != key:
            raise ValueError("Conflicting box name or alias")

    if not callable(names):
        for key, label in names.items():
            register(key, key)
            register(label, key)
    for word, key in aliases.items():
        if callable(names):
            if names(word) not in (None, key):
                raise ValueError("Alias shadows a box name")
        elif key not in names:
            raise ValueError("Unknown box alias target")
        register(word, key)

    def resolve(word):
        if callable(names) and (key := names(word)) is not None:
            return key
        return keys.get(word.casefold())
    return resolve


def read(text, names, *, largest, signed=False, aliases=None, bounds=None, blank=(), suffix=None, accepts=None,
         inactive=()):
    """Names maps keys to labels or resolves a name. Aliases map spellings to keys.
    Blank values need an explicit separator and an eligible key. A host with non-contiguous
    limits can check the whole set before the generic magnitude and sign diagnostics.
    """
    result = Reading()
    resolve = _lookup(names, aliases or {})

    def reject(reason, **params):
        result.unread.append((n, raw, reason))
        result.details[n] = params

    for n, raw in enumerate((text or "").splitlines(), 1):
        line = _content(raw, suffix)
        if not line:
            continue
        name, sign, digits, separated = _parts(line)
        if inactive:
            # A previously offered field can disappear while its value still needs correction.
            key = resolve(name) or resolve(line)
            if key is None:
                key = next((found for word in _prefixes(line) if (found := resolve(word)) is not None), None)
            if key in inactive:
                result.skipped.add(key)
                continue
        if not name or digits is None and not blank:
            reject("no_number")
            continue
        if not separated and not callable(names) and resolve(line) is not None:
            reject("separator")
            continue
        result.spellings[n] = name
        key = resolve(name)
        limit = bounds.get(key) if bounds else None
        negative = sign in ("-", "−", "－")
        value = int(digits) if digits else None
        if negative:
            value = -value
        if accepts and key is not None and value is not None and not accepts(key, value):
            reject("not_available", key=key)
            continue
        if sign and not negative and not signed:
            reject("signed")
            continue
        # A known field's range explains both ends, even beyond the box-wide magnitude cap.
        if limit and value is not None and ((limit.low is not None and value < limit.low)
                                            or (limit.high is not None and value > limit.high)):
            reject("range", low=limit.low if limit.low is not None else "−∞",
                   high=limit.high if limit.high is not None else "∞")
            continue
        if sign and not signed and not (negative and limit and (limit.low is None or limit.low < 0)):
            reject("signed")
            continue
        if value is not None and abs(value) > largest:
            reject("too_big", largest=largest)
            continue
        if key is None:
            reject("no_number" if any(resolve(prefix) is not None for prefix in _prefixes(name)) else "unknown")
        elif key in result.numbers:
            reject("twice", first=result.numbers[key])
        elif value is None and key not in blank:
            reject("no_number")
        else:
            result.entries[key] = value
            result.numbers[key] = n
    return result


def problems(result, lang):
    if not result.unread:
        return []
    from engine.text.i18n import render
    from engine.text.post_text import escape_typed
    return [render("box_line", lang, n=n, text=escape_typed(line),
                   reason=render("box_" + code, lang, **result.details[n]))
            for n, line, code in result.unread]


@dataclass(frozen=True)
class Ordered:
    """A complete assignment in declaration order, also accepting an older positional entry."""
    names: dict[str, str]
    largest: int

    available: tuple[int, ...] = ()

    def parse(self, text):
        """Preserve player order for explanations. An old single-line list has one source line."""
        if re.fullmatch(r"[0-9]{1,3}(?:[ ,]+[0-9]{1,3})*", text.strip()):
            values = list(map(int, re.split(r"[ ,]+", text.strip())))
            if len(values) == len(self.names):
                return Reading(dict(zip(self.names, values)), numbers=dict.fromkeys(self.names, 1))
        return read(text, self.names, largest=self.largest)

    def read(self, text, lang):
        from engine.text.i18n import render
        result = self.parse(text)
        errors = problems(result, lang)
        remaining = Counter(self.available)
        for k, value in result.entries.items():
            if value > self.largest:
                reason = render("box_too_big", lang, largest=self.largest)
            elif self.available and not remaining[value]:
                reason = render("box_not_available", lang)
            else:
                remaining[value] -= 1
                continue
            errors.append(render("box_line", lang, n=result.numbers[k], text=f"{self.names[k]}: {value}",
                                 reason=reason))
        missing = [name for key, name in self.names.items() if key not in result.entries]
        if missing:
            errors.append(render("box_missing", lang, labels=", ".join(missing)))
        return [result.entries[k] for k in self.names if k in result.entries], errors
