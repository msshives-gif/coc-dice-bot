"""Bring a database fully up to date: schema migrations, then the occupation catalogues."""
from __future__ import annotations

import os
import sqlite3
from typing import Callable, List, Optional

from cocbot.db.migrate import migrate
from cocbot.occupations.catalogue import (ENV_PATH, ENV_PULP_PATH, SCOPE_PULP, SCOPE_STANDARD,
                                          configured_catalogue_path, configured_pulp_catalogue_path,
                                          sync_all)


def bootstrap(conn: sqlite3.Connection, log: Optional[Callable[[str], None]] = None) -> List[str]:
    """Run pending migrations and sync the built-in occupations (standard and Pulp) in one pass.

    Each file retires only its own entries; a disabled or missing file retires nothing. Which
    files load: ``configured_catalogue_path`` and ``configured_pulp_catalogue_path``.
    Returns applied migrations.
    """
    applied = migrate(conn, log=log)
    sources = []
    for scope, env, path, what in ((SCOPE_STANDARD, ENV_PATH, configured_catalogue_path(), "built-in"),
                                   (SCOPE_PULP, ENV_PULP_PATH, configured_pulp_catalogue_path(), "Pulp")):
        if path is None:
            if log and scope == SCOPE_PULP and not (os.getenv(ENV_PULP_PATH) or "").strip():
                log(f"[catalogue] Pulp occupation catalogue not loaded: {ENV_PATH} is set "
                    f"(set {ENV_PULP_PATH}=bundled to load the shipped Pulp file)")
            elif log:
                log(f"[catalogue] {what} occupation catalogue disabled ({env}=none)")
        elif not path.exists():
            # Never retire existing entries because a file is missing; just report it.
            if log:
                log(f"[catalogue] WARNING: {path} not found; {what} occupations not updated")
        else:
            sources.append((scope, path))
    if sources:
        for (scope, n, retired), (_, path) in zip(sync_all(conn, sources), sources):
            if log:
                what = "built-in" if scope == SCOPE_STANDARD else "Pulp"
                log(f"[catalogue] {n} {what} occupations from {path.name}, {retired} retired")
    return applied
