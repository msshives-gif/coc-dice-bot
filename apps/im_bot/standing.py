"""Sheet-scoped suggestions for ordinary and secret social tests."""
from discord import app_commands

from engine.discord.channels import at_channel
from engine.storage.channel_links import linked_channel
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table import audience
from imbot import cast, standing
from imbot.standing_data import clean
from imbot.subjects import finished_sheets, split_selection


@at_channel(0)
async def choices(it, current: str):
    if getattr(it.namespace, "value", None) is not None:
        return []
    selected = split_selection(getattr(it.namespace, "subject", None) or "")[0]
    n = getattr(it.namespace, "sheet", None) or selected
    with get_conn(it.client.db_path) as tx, one_tx(tx, dry=True):
        owned = [r[0] for r in finished_sheets(tx, str(it.user.id))]
        if not n and len(owned) == 1:
            n = owned[0]
        if n not in owned:
            return []
        link = linked_channel(tx, it.channel_id)
        return _options(tx, n, current, bool(link and cast.eligible(tx, link[0], n)))


@at_channel(0)
async def secret(interaction, current: str):
    n = interaction.namespace.sheet
    with get_conn(interaction.client.db_path) as tx, one_tx(tx, dry=True):
        link = linked_channel(tx, interaction.channel_id)
        if not link or not audience.is_gm(tx, link[0], interaction.user.id) or not cast.eligible(tx, link[0], n):
            return []
        return _options(tx, n, current, False)


def _options(tx, n, current, proxy):
    query = clean(current).casefold()
    exact, partial = [], []
    for token, label, data in standing.choices(tx, n, proxy=proxy):
        names = (data["contact"].casefold(), data["faction"].casefold())
        if query not in label.casefold():
            continue
        # A faction lookup puts the faction itself ahead of contacts from that faction.
        group = exact if query and query == (names[0] or names[1]) else partial
        if len(label) > 100:
            label = label[:81] + "…" + label[-8:] + f" · {len(exact) + len(partial) + 1}"
        group.append(app_commands.Choice(name=label, value=token))
    return (exact + partial)[:25]
