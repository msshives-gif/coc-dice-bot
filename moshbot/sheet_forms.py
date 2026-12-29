"""Installed forms, private bindings and the operator's offline check."""
import argparse
import logging
from pathlib import Path
import sys

from engine import forms
from engine.errors import InvalidState
from moshbot.content import content, read_file
from moshbot.game import GAME

MAX_BYTES = 1024 * 1024
TIMEOUT = 4
BLANKS = {kind: forms.InstalledBlank("DATA_DIR", kind + ".pdf", "pdf_missing") for kind in ("character", "ship")}
slots = forms.Slots()
log = logging.getLogger(__name__)


def mapping(kind):
    from engine.text.i18n import Msg  # The operator check runs without a game.
    book = content()
    table = (book.sheet_forms or {}).get(kind)
    if not table:
        from engine.text.post_text import escape_typed  # No game in the operator check.
        source = Path(book.form_source) if book.form_source else BLANKS[kind].folder() / "mosh-content.json"
        key = "pdf_bad_map" if kind in book.invalid_forms else "pdf_uninstalled"
        log.warning("Cannot use sheet_forms.%s in %s (%s)", kind, source, key)
        raise InvalidState(Msg(key, file=escape_typed(source.name), folder=escape_typed(source.parent.name), kind=kind))
    return table


def limits(other=()):
    return forms.Limits(seconds=TIMEOUT, object_streams=8, other=tuple(other))


def installed(kind):
    table = mapping(kind)
    return BLANKS[kind].get(log, lambda data: forms.run("blank", data, table.kinds, limits=limits()),
                            identity=table.kinds)


def _run(kind, action, data, values=None, started=None):
    from engine.text.i18n import Msg  # The operator check runs without a game.
    table = mapping(kind)
    other = next((m.kinds for k, m in content().sheet_forms.items() if k != kind), ())
    try:
        with slots.job(action):
            if started:
                started()
            return forms.run(action, data, table.kinds, values, limits=limits(other))
    except forms.Failure as exc:
        log.warning("Form %s failed for %s (%s)", action, kind, exc.reason)
        if action == "read" and exc.reason == "value" and exc.field in table.kinds:
            from engine.text.post_text import escape_typed  # No game in the operator check.
            raise InvalidState(Msg("pdf_bad_value", box=escape_typed(exc.field), limit=limits().length)) from None
        if exc.reason == "other":
            key = "pdf_use_ship" if kind == "character" else "pdf_use_character"
        elif exc.reason == "busy":
            key = "pdf_busy"
        else:
            key = "pdf_wrong" if action == "read" else "pdf_failed"
        raise InvalidState(Msg(key)) from None


def read(kind, data):
    from engine.text.i18n import Msg  # The operator check runs without a game.
    if problem := forms.precheck(len(data), MAX_BYTES, data):
        raise InvalidState(Msg("pdf_size" if problem == "size" else "pdf_wrong"))
    return _run(kind, "read", data)


def fill(kind, blank, values, *, started=None):
    return _run(kind, "fill", blank, values, started)


def check(folder=None, content_file="mosh-content.json"):
    root = Path(__file__).resolve().parents[1]
    folder = root / (folder or GAME.data_dir)
    source = folder / content_file
    try:
        book = read_file(forms.operator_path(root, source.parent, source.name))
    except SystemExit as exc:
        print(exc)
        return 1
    except (OSError, RuntimeError, forms.Failure):
        print(f"Check {source} and its sheet_forms member.")
        return 1
    failed = False
    for kind, blank in BLANKS.items():
        if not (table := (book.sheet_forms or {}).get(kind)):
            print(f"Missing sheet_forms.{kind} in {source}")
            failed = True
            continue
        try:
            path = forms.operator_path(root, folder, blank.filename)
            forms.run("blank", path.read_bytes(), table.kinds, limits=limits())
        except (OSError, RuntimeError, forms.Failure) as exc:
            print(f"Check {folder / blank.filename} and sheet_forms.{kind} in {source} "
                  f"({exc if isinstance(exc, forms.Failure) else type(exc).__name__})")
            failed = True
        else:
            print(f"{path} installed and readable ({len(table.kinds)} fields)")
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Check both blanks against one private installation.")
    parser.add_argument("--folder", default=GAME.data_dir, help="Data directory relative to the checkout or absolute")
    parser.add_argument("--content", default="mosh-content.json", help="Content file relative to that folder or absolute")
    args = parser.parse_args()
    sys.exit(check(args.folder, args.content))
