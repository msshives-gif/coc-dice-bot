"""Links from a sheet to its campaign and to outstanding Corruption decisions."""
from functools import partial

from engine.storage.connection import get_conn
from imbot import patrons
from apps.im_bot import corruption
from imbot.patrons import label, require
from apps.im_bot.patrons import Address, guarded, show


def sheet_links(tx, it, viewer, key, view):
    if key in ("wounds", "talents"):
        corruption.sheet_link(tx, viewer, view)
    if key:
        return
    link = patrons.sheet_link(tx, viewer.character, viewer.channel, public=viewer.place != "private")
    if link:
        campaign, here, _ = link
        view.add(label("link"), partial(_from_sheet, campaign=campaign, character=viewer.character),
                 disabled=not here)


@guarded
async def _from_sheet(it, *, campaign, character):
    with get_conn(it.client.db_path) as tx:
        patrons.access(tx, it.channel_id, it.user.id, campaign)
        link = patrons.sheet_link(tx, character, it.channel_id)
        require(link and link[0] == campaign, "left")
    await show(it, Address(campaign, str(it.channel_id), 0, reader=True))
