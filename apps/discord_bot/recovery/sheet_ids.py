"""Sheet pages posted before the sheet moved onto the shared sheet: their tabs answer through it after a restart.

Two old ID shapes (docs/code/restart.md, "Older sheet pages"):
- ``screen:view:<channel>:<investigator>:<page shown>:<random>``: the owner's sheet, private or posted in the channel;
  only the owner turned it.
- ``screen:keeper_sheet:0:<investigator>:<campaign>:<random>``: a Keeper's or assistant's read-only view.

Neither says which tab was pressed: the button's own label on the message does, in either language, when it is one
tab's and no other button reads the same; failing that, the presser is told privately how to reopen the sheet and
the post is left as it is. The shared sheet then checks who may see the sheet, as for its own tabs: the owner's page
only for its owner (anyone else, and a sheet that is gone, get the same answer), a Keeper's only on a private
message and only for the campaign it names. Removed by the clean-up rule for old IDs (60 days, and no open post an
old ID could address).
"""
from __future__ import annotations

from engine.discord import replies, sheet_open
from engine.table import audience
from engine.discord.controls import stamped
from engine.storage.connection import get_conn
from engine.text.i18n import label, render
from apps.discord_bot.sheet.sheet_view import LABEL_MAX, TABS

OLD = ("view", "keeper_sheet")


def _pressed(interaction, raw: str):
    """The page the pressed tab named, read from its label on the message: only when the label is one tab's, in some
    language, and no other button on the message reads the same. None otherwise (a cut, renamed or repeated label, or
    a button no longer on the message)."""
    rows = getattr(getattr(interaction, "message", None), "components", ()) or ()
    items = [child for row in rows for child in getattr(row, "children", ())]
    expected = stamped(raw)
    pressed = [item for item in items if getattr(item, "custom_id", None) == expected]
    text = getattr(pressed[0], "label", None) if len(pressed) == 1 else None
    if not text or sum(getattr(item, "label", None) == text for item in items) != 1:
        return None
    keys = {key for key, code, _ in TABS for lang in ("en", "zh", "both") if text == label(code, lang, LABEL_MAX)}
    return keys.pop() if len(keys) == 1 else None


def _say(interaction, db_path, code, **params):
    """A private answer in the presser's language; the post stays as it is."""
    with get_conn(db_path) as conn:
        lang = replies.language(conn, interaction)
    return replies.private(interaction, render(code, lang, **params))


async def answer(client, interaction, custom) -> bool:
    """Answer an old sheet page's press through the shared sheet; False: not one of these IDs."""
    if len(custom) != 6 or custom[1] not in OLD or not custom[3].isdecimal() or len(custom[3]) > 18:
        return False
    _, screen, here, number, detail, _ = custom
    raw, iid = ":".join(custom), int(number)
    page = _pressed(interaction, raw)
    if screen == "keeper_sheet":
        if not detail.isdecimal() or len(detail) > 18:
            return False
        campaign = int(detail)
        private = getattr(getattr(getattr(interaction, "message", None), "flags", None), "ephemeral", None) is True
        if (private and page is None and audience.sheet_access(client.db_path, interaction.user.id, iid, campaign)
                == audience.Access(audience.VIEW, campaign)):
            await _say(interaction, client.db_path, "screen_keeper_sheet", id=iid)     # how to reopen it
        else:       # only ever a private page; who may no longer see it is told so (sheet_open.reopen)
            await sheet_open.reopen(interaction, iid, page or "sheet", campaign=campaign)
        return True
    if here != "0" and here != str(getattr(interaction, "channel_id", None)):
        await replies.refuse(interaction, "wrong_channel", client.db_path)
        return True
    with get_conn(client.db_path) as conn:
        row = conn.execute("SELECT owner FROM characters WHERE character_id=?", (iid,)).fetchone()
    if row is None or str(row[0]) != str(interaction.user.id):
        # Only its owner turned this page. Anyone else, and a sheet that is gone, get the same answer.
        await _say(interaction, client.db_path, "action_gone")
    elif page is None:
        await _say(interaction, client.db_path, "screen_view", id=iid)
    else:
        await sheet_open.reopen(interaction, iid, page)
    return True
