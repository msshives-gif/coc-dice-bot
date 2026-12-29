"""Character form for the selected installation and its offline operator check."""
import logging
import sys

from engine.forms import InstalledBlank, Limits
from engine.forms.mapped import FormSet
from eotebot.content import content, read_file
from eotebot.game import GAME

MAX_BYTES = 8 * 1024 * 1024
TIMEOUT = 15


def limits(other=()):
    return Limits(seconds=TIMEOUT, memory=384 * 1024 * 1024, objects=8192, entries=1024,
                  streams=2048, object_streams=32, report_groups=True)


def label(table, field):
    from eotebot import sheet  # The offline position check runs before game selection.
    from engine.text.i18n import render
    key = next((k for k, name in table.names.items() if name == field), None)
    if not key:
        return field
    if key == "soak":
        return render("pdf_soak_label")
    if key.startswith(("rank:", "career_skill:")):
        kind, code, *index = key.split(":")
        return " ".join((content().skills[code]["label"], sheet.label(kind), *index))
    return sheet.label(key)


def positions(table, centres):
    """Group by physical line, independently of the binding order or catalogue order."""
    items = [(*centres[field], key) for key, field in table.names.items()]
    lines = []
    for page, x, y, key in sorted(items, key=lambda item: (item[0], item[2], item[1])):
        if not lines or page != lines[-1][0] or y - lines[-1][1] > 5:
            lines.append((page, y, []))
        lines[-1][2].append((x, key))
    for page, y, cells in lines:
        print(f"Page {page}  y={y:.1f}  " + " | ".join(f"x={x:.1f} {key}" for x, key in sorted(cells)))


FORMS = FormSet(content, read_file, GAME.data_dir, "eote-content.json",
                {"character": InstalledBlank("DATA_DIR", "character.pdf", "pdf_missing")},
                limits, MAX_BYTES, logging.getLogger(__name__), prefix="pdf_", label=label)


if __name__ == "__main__":
    sys.exit(FORMS.main(positions=positions))
