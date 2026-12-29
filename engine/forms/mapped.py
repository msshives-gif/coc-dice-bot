"""Installed form sets with private bindings. The game supplies the catalogue and refusal texts."""
import argparse
from dataclasses import replace
from pathlib import Path

from engine.errors import InvalidState
from engine.forms import kit


def load_maps(raw, kinds, check, source, log, *, fields, keep_known=False):
    """Read a present sheet_forms member. Strict checks raise, runtime checks isolate bad kinds.

    A single form reports failure for the whole member. With several forms,
    keep_known permits valid bindings alongside an unrecognised member.
    """
    def invalid_member(exc):
        log.warning("Cannot use sheet_forms in %s (%s)", source, exc)
        return None, kinds

    try:
        fields(raw, kinds, "root.sheet_forms", indexed=True)
    except ValueError as exc:
        if log is None:
            raise
        if len(kinds) == 1:
            return invalid_member(exc)
        log.warning("Invalid sheet_forms in %s", source)
        if not keep_known or not isinstance(raw, dict):
            return {}, kinds

    tables, invalid = {}, []
    for kind in kinds if keep_known else raw:
        if kind not in raw:
            continue
        try:
            tables[kind] = check(kind, raw[kind])
        except ValueError as exc:
            if log is None:
                raise
            if len(kinds) == 1:
                return invalid_member(exc)
            log.warning("Cannot use sheet_forms.%s in %s (%s)", kind, source, exc)
            invalid.append(kind)
    return tables, tuple(invalid)


def positions(table, centres):
    rows = []
    for page, y, x, key in sorted((centres[f][0], centres[f][2], centres[f][1], k) for k, f in table.names.items()):
        if not rows or page != rows[-1][0] or y - rows[-1][1] > 5:
            rows.append((page, y, []))
        rows[-1][2].append((x, key))
    for page, y, cells in rows:
        print(f"Page {page}  y={y:.1f}  " + " | ".join(f"x={x:.1f} {key}" for x, key in sorted(cells)))


def report(notes, message, *, labels=("field", "reason"), trim=False):
    """Render private omissions with the game's template and argument names."""
    from engine.text.i18n import render
    from engine.text.post_text import escape_lines

    field, reason = labels
    lines = []
    for note in notes:
        params = {field: escape_lines(note.field), reason: render(note.reason)}
        line = render(message, value=escape_lines(note.value), **params)
        lines.append(line.rstrip() if trim else line)
    return "\n".join(lines)


class FormSet:
    def __init__(self, content, reader, folder, filename, blanks, limits, maximum, log, *, prefix,
                 other_refusals=None, label=None):
        self.label = label
        self.prefix = prefix
        self.content = content
        self.reader = reader
        self.folder = folder
        self.filename = filename
        self.blanks = blanks
        self.limits = limits
        self.maximum = maximum
        self.log = log
        self.other_refusals = other_refusals or {}
        self.slots = kit.Slots()

    def key(self, suffix):
        """The game owns the transfer messages in its catalogue."""
        return self.prefix + suffix

    def mapping(self, kind):
        from engine.text.i18n import Msg  # The operator check runs without a game.
        book = self.content()
        table = (book.sheet_forms or {}).get(kind)
        if not table:
            from engine.text.post_text import escape_typed  # No game in the operator check.
            source = Path(book.form_source) if book.form_source else self.blanks[kind].folder() / self.filename
            key = self.key("bad_map") if kind in book.invalid_forms else self.key("uninstalled")
            self.log.warning("Cannot use sheet_forms.%s in %s (%s)", kind, source, key)
            raise InvalidState(Msg(key, file=escape_typed(source.name), folder=escape_typed(source.parent.name), kind=kind))
        return table

    def box(self, kind, field):
        return self.label(self.mapping(kind), field) if self.label else field

    def _limits(self, table, other=()):
        return replace(self.limits(other), **getattr(table, "options", {}))

    def installed(self, kind):
        table = self.mapping(kind)
        limits = self._limits(table)
        return self.blanks[kind].get(self.log, lambda data: kit.run("blank", data, table.kinds, limits=limits),
                                    identity=(table.kinds, limits))

    def _transfer(self, kind, action, data, values=None, started=None):
        from engine.text.i18n import Msg  # The operator check runs without a game.
        table = self.mapping(kind)
        other = next((m.kinds for k, m in self.content().sheet_forms.items() if k != kind), ())
        try:
            with self.slots.job(action):
                if started:
                    started()
                return kit.run(action, data, table.kinds, values, limits=self._limits(table, other))
        except kit.Failure as exc:
            self.log.warning("Form %s failed for %s (%s)", action, kind, exc.reason)
            if action == "read" and exc.reason == "value" and exc.field in table.kinds:
                from engine.text.post_text import escape_typed  # No game in the operator check.
                box = escape_typed(self.box(kind, exc.field))
                if table.kinds[exc.field] == "radio":
                    raise InvalidState(Msg(self.key("bad_radio"), box=box)) from None
                raise InvalidState(Msg(self.key("bad_value"), box=box, limit=self.limits().length)) from None
            if exc.reason == "other":
                key = self.other_refusals[kind]
            elif exc.reason == "busy":
                key = self.key("busy")
            else:
                key = self.key("wrong") if action == "read" else self.key("failed")
            raise InvalidState(Msg(key)) from None

    def read(self, kind, data):
        from engine.text.i18n import Msg  # The operator check runs without a game.
        if problem := kit.precheck(len(data), self.maximum, data):
            raise InvalidState(Msg(self.key("size" if problem == "size" else "not_pdf")))
        return self._transfer(kind, "read", data)

    def fill(self, kind, blank, values, *, started=None):
        return self._transfer(kind, "fill", blank, values, started)

    def check(self, folder=None, content_file=None, *, positions=None):
        root = Path(__file__).resolve().parents[2]
        folder = root / (folder or self.folder)
        source = folder / (content_file or self.filename)
        try:
            book = self.reader(kit.operator_path(root, source.parent, source.name))
        except SystemExit as exc:
            print(exc)
            return 1
        except (OSError, RuntimeError, kit.Failure):
            print(f"Check {source} and its sheet_forms member.")
            return 1
        failed = False
        for kind, blank in self.blanks.items():
            if not (table := (book.sheet_forms or {}).get(kind)):
                print(f"Missing sheet_forms.{kind} in {source}")
                failed = True
                continue
            try:
                path = kit.operator_path(root, folder, blank.filename)
                action = "positions" if positions else "blank"
                data, limits = path.read_bytes(), self._limits(table)
                result = kit.run(action, data, table.kinds, limits=limits)
                if limits.presets or limits.radios:
                    # Rehearse clearing every sample without writing a copy to disk.
                    clear = {name: False if k == "check" else "" for name, k in table.kinds.items()
                             if k in ("check", "text", "radio")}
                    kit.run("fill", data, table.kinds, clear, limits=limits)
            except (OSError, RuntimeError, kit.Failure) as exc:
                print(f"Check {folder / blank.filename} and sheet_forms.{kind} in {source} "
                      f"({exc if isinstance(exc, kit.Failure) else type(exc).__name__})")
                failed = True
            else:
                print(f"{path} installed and readable ({len(table.kinds)} fields)")
                if limits.presets or limits.radios:
                    print(f"Radio groups {len(limits.radios)} · Presets {len(limits.presets)} · Cleared OK")
                if positions:
                    positions(table, result)
        return int(failed)

    def main(self, *, positions=None):
        parser = argparse.ArgumentParser(description="Check the blanks against one private installation.")
        parser.add_argument("--folder", default=self.folder, help="Data directory relative to the checkout or absolute")
        parser.add_argument("--content", default=self.filename, help="Content file relative to that folder or absolute")
        if positions:
            parser.add_argument("--positions", action="store_true", help="Print bindings in physical page order")
        args = parser.parse_args()
        return self.check(args.folder, args.content, positions=positions if positions and args.positions else None)
