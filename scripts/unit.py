"""Render a systemd user unit. Older than systemd 254, retries stay five seconds apart."""
import argparse
from pathlib import Path
import re
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine import instance


def render(checkout, test):
    root = checkout.resolve()
    # Restrict unit expansion, including specifiers, line continuations and ExecStart variables.
    if not re.fullmatch(r"[a-zA-Z0-9_./:-]+", root.as_posix()):
        raise ValueError("Choose a plain checkout path without spaces or unit substitutions.")
    template = Path(__file__).with_name("units") / "tabletop.service"
    return template.read_text(encoding="utf8").format(
        checkout=root.as_posix(), interpreter=(root / ".venv/bin/python").as_posix(),
        command="scripts/run_test_bot.py --universal" if test else "-m apps.universal.main",
        second=instance.SECOND_COPY, configuration=instance.CONFIGURATION)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("checkout", type=Path)
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--install", action="store_true")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", args.name):
        parser.error("Choose a plain unit name without a suffix.")
    try:
        text = render(args.checkout, args.test)
    except ValueError as error:
        parser.error(str(error))
    if args.install:
        folder = Path.home() / ".config/systemd/user"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / (args.name + ".service")
        if path.is_symlink() or (path.exists() and path.stat().st_nlink != 1):
            parser.error("Choose an unlinked unit file.")
        path.write_text(text, encoding="utf8")
        print(f"Installed {path.name}. Run systemctl --user daemon-reload.")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
