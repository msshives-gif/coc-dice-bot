"""Lane X: the experience package on the sheet (the player's and the Keeper's; cocbot.characters.experience)."""
from __future__ import annotations

from typing import List, Tuple

from cocbot.characters import experience as xp
from cocbot.i18n import Msg, localize, render


def sheet_fields(conn, inv, lang: str) -> List[Tuple[str, str]]:
    """(name, value) of the package field; none without a package. The Keeper's Sanity tool does not apply the note:
    it is there to be read."""
    t = xp.taken(conn, inv)
    if t is None:
        return []
    lines = [localize(Msg("xp_name", package=t.label), lang)]
    if t.package.mythos:
        lines.append(render("xp_sheet_mythos_believer" if t.believer else "xp_sheet_mythos", lang, n=t.mythos))
    elif t.roll:
        lines.append(render("xp_sheet_san", lang, total=t.roll["total"], expr=t.roll["expr"]))
    if t.package.note:
        lines.append(render("xp_note_line", lang, note=t.package.note))
    return [(render("xp_sheet_title", lang)[:256], "\n".join(lines)[:1024])]


__all__ = ["sheet_fields"]
