"""Installed forms, private bindings and the operator's offline check."""
import logging
import sys

from engine import forms
from engine.forms.mapped import FormSet
from moshbot.content import content, read_file
from moshbot.game import GAME

MAX_BYTES = 1024 * 1024
TIMEOUT = 4
BLANKS = {kind: forms.InstalledBlank("DATA_DIR", kind + ".pdf", "pdf_missing") for kind in ("character", "ship")}
log = logging.getLogger(__name__)


def limits(other=()):
    return forms.Limits(seconds=TIMEOUT, object_streams=8, other=tuple(other))


FORMS = FormSet(content, read_file, GAME.data_dir, "mosh-content.json", BLANKS, limits, MAX_BYTES, log,
                prefix="pdf_", other_refusals={"character": "pdf_use_ship", "ship": "pdf_use_character"})
slots = FORMS.slots
mapping = FORMS.mapping
installed = FORMS.installed
read = FORMS.read
fill = FORMS.fill
check = FORMS.check


if __name__ == "__main__":
    sys.exit(FORMS.main())
