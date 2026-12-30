"""Shared archive and transfer cases."""
from cases import _housekeeping


def register(add):
    _housekeeping.register(add, complete=True)
    add("panic", _housekeeping.roll_window)
