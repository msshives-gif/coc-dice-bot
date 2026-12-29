"""Shared archive and transfer cases and all five control paths."""
from cases import _housekeeping


def register(add):
    _housekeeping.register(add, complete=True)
    add("fate", _housekeeping.roll_window)
