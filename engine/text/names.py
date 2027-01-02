"""Unambiguous lookups for typed names and their aliases."""
from unicodedata import normalize


def fold(text):
    text = normalize("NFKC", text).casefold()
    return " ".join("".join(c if c.isalpha() or c.isdigit() else " " for c in text).split())


class Names:
    def __init__(self, rows):
        self._keys = {}
        for key, aliases in rows.items():
            for name in (key, *aliases):
                spelling = fold(name)
                if not spelling:
                    raise ValueError("Empty spelling")
                if self._keys.setdefault(spelling, key) != key:
                    raise ValueError("Ambiguous spelling")

    def get(self, text):
        return self._keys.get(fold(text)) if text else None
