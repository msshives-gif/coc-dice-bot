"""Warden entry and rolls in the linked campaign."""
from discord import app_commands
from discord.ext.commands import GroupCog

from engine.discord import announcer, replies, rolls, sheets
from engine.discord.channels import at_channel
from engine.storage.connection import get_conn
from engine.table.contracts import Change
from engine.table.records import Subject
from engine.text.i18n import render
from apps.mosh_bot import combat
from moshbot import cards as profiles, horrors


Number = combat.Number
Score = app_commands.Range[int, 0, 100]
Track = app_commands.Range[int, 1, 99999999]


def managed(tx, it):
    if cid := horrors.manager(tx, it.channel_id, it.user.id):
        yield from tx.execute("SELECT character_id,name FROM characters JOIN mosh_horrors USING(character_id) "
                              "WHERE campaign_id=? ORDER BY character_id", (cid,))


@at_channel(0)
async def cards(it, current: str):
    with get_conn(it.client.db_path) as tx:
        return combat.choices(((f"#{n} {name}", n) for n, name in managed(tx, it)), current)


@at_channel(0)
async def attacks(it, current: str):
    n = getattr(it.namespace, "card", None)
    with get_conn(it.client.db_path) as tx:
        if not n or not horrors.manager(tx, it.channel_id, it.user.id, n):
            return []
        return combat.choices(((profiles.weapon_line(w), w["attack_id"]) for w in profiles.weapons(tx, n)), current)


def campaign(it, n=None):
    with get_conn(it.client.db_path) as tx:
        return horrors.manager(tx, it.channel_id, it.user.id, n)


async def change(it, card, **data):
    if cid := campaign(it, card):
        return await sheets.change(it, Change("horror", card, (), "", data), campaign=cid, command=True,
                                   announce=False)
    await replies.private(it, render("horror_only"))


async def roll(it, card, attack, secret, advantage, disadvantage, damage_plus=False, damage_minus=False, combat=False):
    if not (cid := campaign(it, card)):
        return await replies.private(it, render("horror_only"))
    options = dict(attack_id=attack, secret=secret, advantage=advantage, disadvantage=disadvantage,
                   damage_plus=damage_plus, damage_minus=damage_minus)
    if combat:
        options["combat"] = True
    subject = Subject("horror", "horror", render("horror_title"), 0, {})
    await rolls.start(it, subject, options, character=card, campaign=cid)


class Horror(GroupCog, group_name="horror", group_description="Warden cards in this campaign."):
    def __init__(self, bot, db_path):
        self.path = db_path

    @announcer.command(name="new", description="Make a private opponent for the campaign linked here.")
    @app_commands.describe(wounds="Maximum Wounds.", health="Health per Wound. Omit for one Wound per damaging hit.",
                           combat="Defaults to Instinct.", notes="Private reminder, up to 160 characters.")
    async def new(self, interaction, name: str, instinct: Score, wounds: Track, combat: Score = None,
                  ap: combat.Amount = 0, health: Track = None, notes: str = ""):
        if not (cid := campaign(interaction)):
            return await replies.private(interaction, render("horror_only"))
        await sheets.start(interaction, name, "horror", limit=100, data=dict(
            campaign=cid, instinct=instinct, wounds=wounds, combat=combat, ap=ap, health=health, notes=notes))

    @announcer.command(name="weapon", description="Add or replace an attack on a horror card.")
    @app_commands.autocomplete(card=cards, attack=attacks)
    @app_commands.describe(attack="Only to replace that attack.", damage="Fixed amount or dice such as 2d10+3.",
                           special="Private effect or Wound reminder. Resolve it by hand.")
    async def weapon(self, interaction, card: Number, name: str, damage: str, special: str = "", attack: Number = None):
        await change(interaction, card, move="arm", name=name, damage=damage, special=special, attack_id=attack)

    @announcer.command(name="list", description="See this campaign’s cards or read one privately.")
    @app_commands.autocomplete(card=cards)
    async def listing(self, interaction, card: Number = None):
        it = interaction
        with get_conn(self.path) as tx:
            if not horrors.manager(tx, it.channel_id, it.user.id, card):
                text = render("horror_only")
            elif card:
                page = horrors.page(tx, horrors.card(tx, card), it.user.id, "private")
                text = "\n".join((page.title, *page.lines, page.footer))
            else:
                text = "\n".join(horrors.summary(horrors.card(tx, n)) for n, _ in managed(tx, it))
        await replies.private(it, text or render("horror_none"))

    @announcer.command(name="attack", description="Roll Combat and damage. Set secret for Wardens only.")
    @app_commands.autocomplete(card=cards, attack=attacks)
    async def attack(self, interaction, card: Number, attack: Number, secret: bool = False, advantage: bool = False,
                     disadvantage: bool = False, damage_plus: bool = False, damage_minus: bool = False):
        await roll(interaction, card, attack, secret, advantage, disadvantage, damage_plus, damage_minus)

    @announcer.command(name="instinct", description="Check an unlisted ability. Set secret for Wardens only.")
    @app_commands.autocomplete(card=cards)
    @app_commands.describe(combat="Use Combat instead of Instinct for this check. Missing Combat uses Instinct.")
    async def instinct(self, interaction, card: Number, secret: bool = False, advantage: bool = False,
                       disadvantage: bool = False, combat: bool = False):
        await roll(interaction, card, None, secret, advantage, disadvantage, combat=combat)

    @announcer.command(name="damage", description="Preview damage to an opponent. Confirm once per hit.")
    @app_commands.autocomplete(card=cards, cover=combat.covers)
    async def damage(self, interaction, card: Number, amount: combat.Amount = None, cover: str = None,
                     aa: bool = False, direct: bool = False, breaks: combat.Breaks = None):
        await change(interaction, card, move="damage", amount=amount, cover=cover, aa=aa, direct=direct, breaks=breaks)
