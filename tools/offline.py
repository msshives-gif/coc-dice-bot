"""Isolated child interpreters shared by the command and catalogue checks."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def child(script, root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("COC_", "DISCORD_"))}
    with tempfile.TemporaryDirectory() as tmp:
        env.update(COC_DB_PATH=str(Path(tmp, "bot.sqlite3")), COC_SHEETS_DIR=tmp)
        return subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(Path(script).resolve()),
                               "--child", *args], cwd=root, env=env, encoding="utf-8",
                              capture_output=True, timeout=120)


def isolate(*, read_settings=False):
    sys.path.insert(0, str(Path.cwd()))
    if not read_settings:
        sys.modules["dotenv"] = None

    def offline(event, args):
        if event in {"socket.connect", "socket.sendto", "socket.getaddrinfo", "socket.gethostbyname"}:
            raise RuntimeError(f"{event} disabled during offline inspection")
        if event == "open" and isinstance(args[0], str):
            name = Path(args[0]).name.lower()
            if name.startswith(".env") or name.endswith(".settings"):
                raise RuntimeError("configuration file access disabled")

    sys.addaudithook(offline)
