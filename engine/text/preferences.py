"""Per-user preferences (currently: display language)."""
from __future__ import annotations

import sqlite3
from typing import Optional

from engine import launch
from engine.text.i18n import LANGS, default_lang

# Checking the schema resolves filesystem paths. Do that once per installation.
_AVAILABLE = {}


def _available() -> bool:
    game = launch.current()
    cached = _AVAILABLE.get(game.key)
    if cached and cached[0] is game:
        return cached[1]
    available = game.uses_journal
    _AVAILABLE[game.key] = game, available
    return available


if not launch._universal:
    _available()


def language_from_locale(locale: Optional[object]) -> str:
    """Match a Discord locale or fall back to the first catalogue column."""
    value = str(getattr(locale, "value", locale) or "").lower()
    texts = launch.current().texts
    if len(texts.languages) > 1:
        for prefix, lang in texts.locale_prefixes.items():
            if value.startswith(prefix):
                return lang
    return default_lang()


def get_language(conn: sqlite3.Connection, user_id: object, locale: Optional[object] = None) -> str:
    if not _available():
        return language_from_locale(locale)
    row = conn.execute("SELECT language FROM user_preferences WHERE user_id=?", (str(user_id),)).fetchone()
    if row and row[0] in LANGS:
        return row[0]
    return language_from_locale(locale)


def has_language(conn: sqlite3.Connection, user_id: object) -> bool:
    if not _available():
        return False
    return conn.execute("SELECT 1 FROM user_preferences WHERE user_id=?", (str(user_id),)).fetchone() is not None


def set_language(conn: sqlite3.Connection, user_id: object, language: str) -> str:
    if not _available():
        raise ValueError("Language preferences require the shared schema")
    language = str(language).lower()
    if language not in LANGS:
        raise ValueError(f"language must be one of {', '.join(LANGS)}")
    conn.execute(
        """
        INSERT INTO user_preferences (user_id, language) VALUES (?, ?)
        ON CONFLICT(user_id) DO UPDATE SET language=excluded.language,
                                           updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
        """,
        (str(user_id), language),
    )
    conn.commit()
    return language
