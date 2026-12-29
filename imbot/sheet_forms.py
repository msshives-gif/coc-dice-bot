"""Operator check and bounded transfers for the two private text forms."""
import logging
import sys

from engine.forms import InstalledBlank, Limits
from engine.forms.mapped import FormSet, positions
from imbot.content import content, read_file
from imbot.game import GAME

MAX_BYTES = 8 * 1024 * 1024
TIMEOUT = 15


def limits(other=()):
    return Limits(seconds=TIMEOUT, memory=384 * 1024 * 1024, objects=8192, entries=1024,
                  streams=2048, object_streams=32, nested=True, other=tuple(other))


def label(key):
    from engine.text.i18n import render  # The operator check runs before game selection.
    group, _, part = key.partition(":")
    if group in ("start", "paid", "stat", "base", "steps", "skill", "ref", "area"):
        return f"{part} · {render('sheetpdf_box_' + group)}"
    words = [render("sheetpdf_box_" + group)]
    for bit in part.split(":") if part else ():
        words.append(bit if bit.isdecimal() else render("sheetpdf_box_" + bit))
    return " ".join(words)


def box(table, field):
    return label(next(key for key, value in table.names.items() if field == value))


FORMS = FormSet(content, read_file, GAME.data_dir, "im-content.json",
                {k: InstalledBlank("DATA_DIR", k + ".pdf", "sheetpdf_missing") for k in ("character", "party")},
                limits, MAX_BYTES, logging.getLogger(__name__), prefix="sheetpdf_", label=box,
                other_refusals={"character": "sheetpdf_party_upload"})


if __name__ == "__main__":
    sys.exit(FORMS.main(positions=positions))
