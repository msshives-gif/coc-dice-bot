"""Start the separate Discord test application. See docs/TEST_BOT.md."""
from __future__ import annotations

import base64
import os
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from cocbot.i18n import render  # noqa: E402

TEST_DATABASE_ID = 0x434F4354  # "COCT" in SQLite's application_id header field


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


def check_file(path: Path) -> None:
    path = os_path(path)
    try:
        if (path.name.casefold() == ".env" or path.resolve().name.casefold() == ".env"
                or same_file(path, ROOT / ".env")):
            raise SystemExit(render("kit_live_file"))
        if path.is_file():
            return
    except (OSError, RuntimeError):
        pass
    raise SystemExit(render("kit_missing"))


def token_bot_id(token: str) -> Optional[str]:
    """The bot's user ID a token's first part encodes (the decimal ID in base64); None for a token not of that shape,
    which the bot's own check after logging in still covers. Neither the token nor any part of it is kept or shown."""
    head = token.strip().split(".")[0].replace("-", "+").replace("_", "/")
    try:
        decoded = base64.b64decode(head + "=" * (-len(head) % 4), validate=True).decode("ascii")
    except (ValueError, UnicodeDecodeError):
        return None
    return decoded if re.fullmatch(r"[1-9][0-9]{0,19}", decoded) else None


def check_settings(settings) -> None:
    if not settings.has_discord_token:
        raise SystemExit(render("kit_token"))
    expected = os.getenv("COC_TEST_BOT_ID", "")
    if not re.fullmatch(r"[1-9][0-9]{0,19}", expected):
        raise SystemExit(render("kit_id"))
    actual = token_bot_id(settings.DISCORD_TOKEN)
    if actual is not None and actual != expected:     # the live token by mistake: refused before logging in
        raise SystemExit(render("sfc_token_other_bot", actual=actual, expected=expected))
    path = settings.DB_PATH
    if not os.getenv("COC_DB_PATH", "").strip() or str(path).lower().startswith(("file:", ":memory:")):
        raise SystemExit(render("kit_db"))
    try:
        if same_file(path, ROOT / "data" / "coc_bot.sqlite3"):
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
    from cocbot.config import settings
    check_settings(settings)

    from apps.discord_bot.main import main as run_bot
    run_bot()


if __name__ == "__main__":
    main()
