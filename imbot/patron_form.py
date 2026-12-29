"""Patron PDF field map and isolated helper protocol. Usable without loading bot settings."""
from pathlib import Path
import sys

from engine import forms
from engine.forms import HELPER

BLANK = "patron.pdf"
TIMEOUT = 4
ROWS = 11
FIELDS = dict(name="PATRON NAME", faction="FACTION", duty="DUTY", motivation="MOTIVATION",
              demeanour="DEMEANOUR", payment="PAY GRADE", boons="BOONS", liabilities="LIABILITIES",
              background="NOTES 1", notes="NOTES 2")
COLUMNS = ("FACTION", "INFL", "CONTACTS", "INTEL")
GRID = tuple(tuple(f"{column} {n}" for column in COLUMNS) for n in range(1, ROWS + 1))
NAMES = (*FIELDS.values(), *(name for row in GRID for name in row))


class Failure(forms.Failure):
    def __init__(self, reason, field=None):
        super().__init__(reason, field if field in NAMES else None)
        message = HELPER.get(reason, f"Patron form error ({reason})")
        self.args = (message + (f" · {self.field}" if self.field else ""),)


def run(action, data, fields=None):
    limits = forms.Limits(seconds=TIMEOUT, exact=False, extra=r"(?:" + "|".join(COLUMNS) + r") [0-9]+")
    try:
        return forms.run(action, data, dict.fromkeys(NAMES, "text"), fields, limits=limits)
    except forms.Failure as exc:
        raise Failure(exc.reason, exc.field) from None


def check():
    from imbot.game import GAME  # operator command only, no game selection or settings
    root = Path(__file__).resolve().parents[1]
    folder = root / GAME.data_dir
    try:
        try:
            path = forms.operator_path(root, folder, BLANK)
        except forms.Failure:
            raise Failure("expected a separate file in the IM data directory") from None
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
