"""Prepare storage for the selected game before registering commands."""
from __future__ import annotations

import sqlite3
from typing import Callable, List, Optional

from engine.config import GAME, settings_for
from engine.launch import current
from engine.storage.generation import install_without_journal
from engine.storage.migrate import migrate, reconcile_posts
from engine.game import resolve


def bootstrap(conn: sqlite3.Connection, log: Optional[Callable[[str], None]] = None) -> List[str]:
    """Apply pending migrations, then load the game's content on every start."""
    applied = migrate(conn, log=log)
    if GAME.uses_journal:
        reconcile_posts(conn)
    else:
        install_without_journal(conn)
    if GAME.load_content:
        resolve(GAME.load_content)(conn, settings_for(current()), log)
    return applied
