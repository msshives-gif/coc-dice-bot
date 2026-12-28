"""Prevent a premature start from creating a second campaign history."""
from contextlib import closing
import logging
import os
from pathlib import Path
import sqlite3

from engine.launch import RETIRED_MIGRATION
from engine.storage.connection import check_neighbour, connect_for_recovery, inspect_read_only

log = logging.getLogger(__name__)
OLD_DEFAULT = "coc_bot.sqlite3"


def _inspect(path, *, chosen=False):
    """Only inspect existing SQLite files, including archives with custom names."""
    if not path.is_file():
        return None, None
    if not chosen and path.name.lower() != OLD_DEFAULT:
        with check_neighbour(path).open("rb") as source:
            if source.read(16) != b"SQLite format 3\x00":
                return None, None
    opener = connect_for_recovery if chosen else inspect_read_only
    with closing(opener(path)) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "schema_migrations" not in tables:
            return None, None
        first = db.execute("SELECT name FROM schema_migrations ORDER BY version LIMIT 1").fetchone()
        if not first:
            return None, None
        generation = None
        if "control_generation" in tables:
            row = db.execute("SELECT generation FROM control_generation WHERE singleton=1").fetchone()
            if row:
                generation = row[0]
        return first[0], generation


def check_destination(path, data_dir):
    if str(path) == ":memory:":
        return
    target = Path(path).resolve()
    intended = os.getenv("COC_NEW_DATABASE")
    if intended and Path(intended).resolve() == target:
        return
    first, generation = _inspect(target, chosen=True)
    if first == RETIRED_MIGRATION or generation:
        return  # Normal migration checks still reject the archive and other games.
    for folder in dict.fromkeys((Path(data_dir).resolve(), target.parent)):
        if not folder.is_dir():
            continue
        for other in folder.iterdir():
            if other == target or other.name.lower().startswith(".env") or other.name.lower().endswith(".settings"):
                continue
            try:
                first, _ = _inspect(other)
            except (sqlite3.Error, OSError) as exc:
                if other.name.lower() == OLD_DEFAULT:
                    raise SystemExit(f'Cannot read the original database "{other}" — keep the bot stopped '
                                     'and check that file before starting again.') from exc
                log.warning('Skipping unreadable file "%s" during the database check: %s', other, str(exc))
                continue
            if first == RETIRED_MIGRATION:
                move = ""
                if target.exists():
                    move = "move the existing destination aside first and check it for play, then "
                raise SystemExit(
                    f'Found the old database "{other}" beside an unconfirmed destination "{target}" — '
                    f'keep the bot stopped and {move}run python scripts/copy_coc.py BACKUP "{target}" '
                    'from a final backup of the old database.'
                )
