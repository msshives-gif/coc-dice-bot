"""A table's knowledge of one number. Keep this snapshot separate from the live record.

Each action returns the only number to include in a public notice and its history
entry, or None for no disclosure. Save the snapshot with the entry in the caller's
transaction. A switch never copies earlier private changes into public history.
"""
from dataclasses import dataclass


@dataclass
class Disclosure:
    shown: int | None = None
    date: str = ""
    following: bool = False

    def reveal(self, value: int, date: str) -> int | None:
        if self.shown == value:
            return None
        self.shown, self.date = value, date
        return value

    def observe(self, value: int, date: str) -> int | None:
        if self.following:
            return self.reveal(value, date)
        return None

    def follow(self, enabled: bool, value: int, date: str) -> int | None:
        self.following = enabled
        return self.observe(value, date)
