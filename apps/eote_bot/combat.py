"""Public attack entry and the campaign's eligible records."""
from discord import app_commands

from engine.discord import replies, rolls, sheet_command as entry, waiting
from engine.errors import InvalidState
from engine.discord.channels import at_channel
from engine.storage.connection import get_conn
from engine.table import audience
from engine.text.i18n import render
from eotebot import cards, healing, hits, sheet_rows
from eotebot.campaigns import Roster, check_table
from eotebot.content import content
from eotebot.dice import short_name


Sheet = app_commands.Range[int, 1]
Short = app_commands.Range[str, 1, 60]


def word(row):
    return f"{row['label']} ({row.get('short') or short_name(row['label'])})"


def words():
    book = content().combat
    if not book:
        return dict(skills="—", bands="—", qualities="—")
    return dict(skills=", ".join(map(word, book.skills.values())), bands=", ".join(map(word, book.bands.values())),
                qualities=", ".join(word(r) + (render("fight_rank") if r["ranked"] else "") +
                                    (render("fight_active", cost=r["cost"]) if r["active"] else "")
                                    for r in book.qualities.values()))


def play():
    data = content()
    if not data.combat:
        return dict(stat="—", band="—", stun="—", short="—")
    bands = list(data.combat.bands.values())
    stun = next((word(q) for q in data.combat.qualities.values() if q["role"] == "stun_damage"), "—")
    return dict(stat=data.characteristics[data.combat.damage], band=word(bands[0]), short=word(bands[1]), stun=stun)


async def pending(it, conflict):
    if conflict:
        return await replies.private(it, render("fight_filter_conflict"))
    if not content().combat and not content().recovery:
        return await replies.private(it, render("fight_missing"))
    with get_conn(it.client.db_path) as tx:
        table = check_table(tx, it.channel_id, it.user.id)
        if not table.get("role"):
            return await replies.private(it, render("dest_member"))
    embed, view = waiting_host(it, table["cid"], None, 0)
    return await replies.private(it, "", view, embed=embed)


def waiting_host(it, campaign, character, start, *, change=None):
    def feed(tx, cid, character, viewer, lang):
        table = check_table(tx, it.channel_id, viewer)
        if not table.get("role") or table["cid"] != cid:
            raise InvalidState(render("dest_member"))
        from engine.table.exceptions_log import waiting as exceptions
        yield from exceptions(tx, cid, viewer)
        yield from hits.waiting(tx, cid, viewer)
        yield from healing.pending_list(tx, cid, viewer)

    return waiting.listing(it, campaign, start, feed, change=change,
                           title="fight_pending_title", empty="fight_nothing")


async def actor(it, n, missing):
    if n:
        with get_conn(it.client.db_path) as tx:
            if cards.manager(tx, n, it.user.id):
                return n
    return await entry.owned_sheet(it, n, missing=missing, denied="sheet_owner")


@at_channel(0)
async def actors(it, current: str):
    with get_conn(it.client.db_path) as tx:
        table = check_table(tx, it.channel_id, it.user.id)
        return entry.sheet_choices(cards.actors(tx, table, it.user.id), current)


def armed(tx, table, user, selected):
    for n, name in cards.actors(tx, table, user):
        if not selected or selected == n:
            for i, row in sheet_rows.rows(tx, n, "weapons").items():
                yield i, f"{row['name']} · {name} #{n}", row


@at_channel(0)
async def arsenal(it, current: str):
    if not content().combat:
        return []
    with get_conn(it.client.db_path) as tx:
        table = check_table(tx, it.channel_id, it.user.id)
        rows = armed(tx, table, it.user.id, getattr(it.namespace, "sheet", None))
        return entry.sheet_choices(((i, label) for i, label, _ in rows), current)


@at_channel(0)
async def targets(it, current: str):
    if not content().combat:
        return []
    with get_conn(it.client.db_path) as tx:
        table = check_table(tx, it.channel_id, it.user.id)
        if not table.get("role"):
            return []
        cid = table["cid"]
        roster = Roster(tx)
        own = getattr(it.namespace, "sheet", None) or table["sheet"]
        rows = [(p.character_id, roster.sheet_name(p.character_id)) for p in roster.active_participants(cid)]
        rows.extend(cards.listed(tx, cid, names_only=table["role"] not in audience.gm_roles()))
        return entry.sheet_choices(((n, name) for n, name in rows if str(n) != str(own)), str(current or ""))


async def distances(it, current: str):
    book = content().combat
    if not book:
        return []
    return [app_commands.Choice(name=word(row), value=key) for key, row in book.bands.items()
            if current.casefold() in f"{word(row)} {key}".casefold()]


def register(bot):
    @bot.tree.command(name="attack", description=render("fight_cmd"))
    @app_commands.autocomplete(sheet=actors, weapon=arsenal, target=targets, distance=distances)
    @app_commands.describe(sheet=render("opt_sheet"), weapon=render("fight_opt_weapon"),
                           target=render("fight_opt_target"), distance=render("fight_opt_distance"),
                           adjustments=render("opt_adjustments"), destiny=render("opt_destiny"), reason=render("opt_reason"))
    async def attack(interaction, weapon: Sheet, sheet: Sheet = None, target: Sheet = None,
                     distance: str = None, adjustments: str = None, destiny: bool = False, reason: Short = None):
        if not content().combat:
            return await replies.private(interaction, render("fight_missing"))
        with get_conn(interaction.client.db_path) as tx:
            user = interaction.user.id
            table = check_table(tx, interaction.channel_id, user)
            found = next((r for i, _, r in armed(tx, table, user, sheet) if i == weapon), None)
        if not found:
            return await replies.private(interaction, render("fight_choose"))
        options = dict(table, weapon=weapon, distance=distance, target=target, adjustments=adjustments,
                       destiny=destiny, reason=reason)
        return await rolls.start(interaction, found["skill"], options, character=found["character_id"])
