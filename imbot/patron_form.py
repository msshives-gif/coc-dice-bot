"""Patron PDF field map and isolated helper protocol. Usable without loading bot settings."""
import json
from pathlib import Path
import subprocess
import sys

from imbot import patron_worker

BLANK = "patron.pdf"
TIMEOUT = 4
ROWS = 11
FIELDS = dict(name="PATRON NAME", faction="FACTION", duty="DUTY", motivation="MOTIVATION",
              demeanour="DEMEANOUR", payment="PAY GRADE", boons="BOONS", liabilities="LIABILITIES",
              background="NOTES 1", notes="NOTES 2")
COLUMNS = ("FACTION", "INFL", "CONTACTS", "INTEL")
GRID = tuple(tuple(f"{column} {n}" for column in COLUMNS) for n in range(1, ROWS + 1))
NAMES = (*FIELDS.values(), *(name for row in GRID for name in row))

HELPER = {
    "start": "PDF helper could not start",
    "limit": "PDF helper could not set its memory limit",
    "pypdf": "PDF helper could not load pypdf 7.4 or later in the 7.x series",
    "timeout": "PDF helper ran out of time",
    "memory": "PDF helper ran out of memory",
    "exit": "PDF helper stopped without a valid reply",
}


class Failure(Exception):
    """Only fixed protocol reasons and expected field names, never library diagnostics."""

    def __init__(self, reason, field=None):
        self.reason = reason
        self.field = field if field in NAMES else None
        message = HELPER.get(reason, f"Patron form error ({reason})")
        super().__init__(message + (f" · {self.field}" if self.field else ""))


def run(action, data, fields=None):
    # Pipe only. Font and parser warnings can contain private text.
    request = json.dumps([action, NAMES, fields]).encode() + b"\n" + data
    try:
        result = subprocess.run([sys.executable, "-I", patron_worker.__file__], input=request,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=TIMEOUT,
                                check=True)
        header, _, binary = result.stdout.partition(b"\n")
        error, value = json.loads(header)
    except subprocess.TimeoutExpired:
        raise Failure("timeout") from None
    except OSError:
        raise Failure("start") from None
    except (subprocess.SubprocessError, ValueError, TypeError):
        raise Failure("exit") from None
    if error:
        raise Failure(*error)
    return (binary, value) if action == "fill" else value


def check():
    from imbot.game import GAME  # operator command only, no game selection or settings
    root = Path(__file__).resolve().parents[1]
    folder = root / GAME.data_dir
    path = folder / BLANK
    try:
        if (folder.resolve().is_relative_to((root / "data").resolve()) or path.is_symlink()
                or not path.resolve().is_relative_to(folder.resolve()) or path.stat().st_nlink != 1):
            raise Failure("expected a separate file in the IM data directory")
        fields = run("blank", path.read_bytes())
    except (OSError, RuntimeError) as exc:
        print(f"Cannot read {GAME.data_dir}/{BLANK} ({type(exc).__name__})")
        return 1
    except Failure as exc:
        print(exc)
        return 1
    print(f"Patron sheet installed and readable ({len(fields)} fields)")
    return 0


if __name__ == "__main__":
    sys.exit(check())
