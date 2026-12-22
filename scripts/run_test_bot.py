"""Start the separate Discord test application. See docs/TEST_BOT.md."""
from __future__ import annotations

import os
import runpy
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

import cocbot  # Offer this game before loading engine settings or texts.
from engine.text.i18n import render  # noqa: E402
from engine.launch import RESERVED, names_original, os_path, same_file, token_bot_id, valid_id  # noqa: E402

TEST_DATABASE_ID = 0x434F4354  # "COCT" in SQLite's application_id header field


def check_file(path: Path) -> None:
    path = os_path(path)
    try:
        live = ROOT / RESERVED.env_file
        if names_original(path, live) or same_file(path, live):
            raise SystemExit(render("kit_live_file"))
        if path.is_file():
            return
    except (OSError, RuntimeError):
        pass
    raise SystemExit(render("kit_missing"))


def check_settings(settings) -> None:
    if not settings.has_discord_token:
        raise SystemExit(render("kit_token"))
    expected = os.getenv("COC_TEST_BOT_ID", "")
    if not valid_id(expected):
        raise SystemExit(render("kit_id"))
    actual = token_bot_id(settings.DISCORD_TOKEN)
    if actual is not None and actual != expected:     # the live token by mistake: refused before logging in
        raise SystemExit(render("sfc_token_other_bot", actual=actual, expected=expected))
    path = settings.DB_PATH
    if not os.getenv("COC_DB_PATH", "").strip() or str(path).lower().startswith(("file:", ":memory:")):
        raise SystemExit(render("kit_db"))
    try:
        if any(same_file(path, ROOT / RESERVED.data_dir / name)
               for name in ("coc_bot.sqlite3", "coc_journal.sqlite3")):
            raise SystemExit(render("kit_db"))
        prepare_database(path)
    except (OSError, RuntimeError, sqlite3.Error):
        raise SystemExit(render("kit_db")) from None


def prepare_database(path: Path) -> None:
    """A live DB can have a custom name in .env, which we never load. Only tag files we create."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.touch(mode=0o600, exist_ok=False)
    except FileExistsError:
        # No journal recovery or side files, even if this is an active production database.
        uri = path.resolve().as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            if db.execute("PRAGMA application_id").fetchone()[0] != TEST_DATABASE_ID:
                raise SystemExit(render("kit_unmarked"))
    else:
        with closing(sqlite3.connect(path)) as db:
            db.execute(f"PRAGMA application_id = {TEST_DATABASE_ID}")


def main() -> None:
    path = Path(os.getenv("COC_ENV_FILE") or ROOT / ".env.test")
    check_file(path)
    # An inherited path would win over the test file and also be used by a normal launch.
    if "COC_DB_PATH" in os.environ:
        raise SystemExit(render("kit_inherited_db"))
    os.environ["COC_ENV_FILE"] = str(path.resolve())
    os.chdir(ROOT)
    # Config loads the file at import. Nothing importing config may run before the checks above.
    from engine.config import settings
    check_settings(settings)
    os.environ["COC_NEW_DATABASE"] = str(settings.DB_PATH.resolve())

    runpy.run_module("apps.discord_bot.main", run_name="__main__")


if __name__ == "__main__":
    main()
