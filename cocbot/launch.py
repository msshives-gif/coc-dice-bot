"""Checks shared by launchers. Safe to import before settings or Discord."""
from __future__ import annotations

import base64
import os
import re
from pathlib import Path


def os_path(path: Path) -> Path:
    """The file the operating system will open: Windows drops the trailing dots and spaces of each name
    ("coc_bot.sqlite3." is "coc_bot.sqlite3")."""
    if os.name != "nt":
        return path
    return Path(*(p if p in (".", "..") or not p.rstrip(" .") else p.rstrip(" .") for p in path.parts))


def same_file(path: Path, live: Path) -> bool:
    """Also catch links and a default database that hasn't been created yet."""
    path, live = os_path(path), os_path(live)
    if path.resolve() == live.resolve():
        return True
    try:
        return path.samefile(live)
    except FileNotFoundError:
        return False


def names_original(path: Path, original: Path) -> bool:
    path = os_path(path)
    return (path.name.casefold() == original.name.casefold()
            or path.resolve().name.casefold() == original.name.casefold())


def valid_id(value: str) -> bool:
    return bool(re.fullmatch(r"[1-9][0-9]{0,19}", value))


def token_bot_id(token: str) -> str | None:
    """The bot's user ID a token's first part encodes (the decimal ID in base64); None for a token not of that shape,
    which the bot's own check after logging in still covers. Neither the token nor any part of it is kept or shown."""
    head = token.strip().split(".")[0].replace("-", "+").replace("_", "/")
    try:
        decoded = base64.b64decode(head + "=" * (-len(head) % 4), validate=True).decode("ascii")
    except (ValueError, UnicodeDecodeError):
        return None
    return decoded if valid_id(decoded) else None
