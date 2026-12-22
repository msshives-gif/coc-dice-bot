"""Shared text for table and console messages."""
from __future__ import annotations


def mention(user_id: object) -> str:
    return f"<@{user_id}>"
