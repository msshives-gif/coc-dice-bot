"""Database identity and the namespace for posted controls."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import sqlite3

MARKER = "!"
STAMP_WIDTH = 3
BARE_LIMIT = 100 - STAMP_WIDTH
_DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"


def valid_marker(value: str) -> bool:
    """Reserve ASCII punctuation outside the bare route alphabet and the legacy stamp."""
    return (isinstance(value, str) and len(value) == 1 and "!" <= value <= "~"
            and not value.isalnum() and value not in (MARKER, ":", ".", "_", "-"))


@dataclass(frozen=True)
class Generation:
    lineage: str
    number: int
    started_at: datetime
    marker: str = MARKER

    @property
    def stamp(self) -> str:
        high, low = divmod(self.number, 36)
        return self.marker + _DIGITS[high] + _DIGITS[low]


def install_without_journal(conn: sqlite3.Connection) -> None:
    """Games without the shared migrations still need the same Discord namespace."""
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='control_generation'").fetchone():
        script = Path(__file__).parents[1] / "schema" / "011_control_generation.sql"
        with conn:
            conn.executescript(script.read_text(encoding="utf8"))


def read_generation(conn: sqlite3.Connection) -> Generation:
    row = conn.execute("SELECT lineage, generation, started_at FROM control_generation WHERE singleton=1").fetchone()
    if row is None:
        raise RuntimeError("Missing control generation")
    return Generation(row[0], row[1], datetime.fromisoformat(row[2].replace("Z", "+00:00")))


def raise_generation(conn: sqlite3.Connection, *, abandoned: int = 0) -> Generation:
    """Advance in the caller's transaction. On restore pass the abandoned file's high-water mark."""
    if type(abandoned) is not int or abandoned < 0:
        raise ValueError("Invalid abandoned generation")
    result = conn.execute(
        "UPDATE control_generation SET generation=max(generation, ?)+1, "
        "started_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
        "WHERE singleton=1 AND max(generation, ?) < 1295", (abandoned, abandoned))
    if result.rowcount != 1:
        raise RuntimeError("Missing or exhausted control generation (maximum 1295)")
    return read_generation(conn)
