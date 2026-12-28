"""Private combatant editors and the maker or campaign GM who may open them."""
from functools import partial

import discord
from discord import app_commands
from discord.ext.commands import GroupCog

from engine.discord import announcer, decisions, interactions, replies, sheets
from engine.discord.channels import at_channel
from engine.storage.channel_links import linked_channel, linked_to_campaign
from engine.storage.connection import get_conn
from engine.table import audience
from engine.table.contracts import Change, make_change
from engine.text.i18n import render
from engine.text.limits import MESSAGE, OPTIONS, fit
from engine.text.post_text import escape_markdown

from imbot import card_profiles, combatants, gear_sheet
from imbot.catalogue_attacks import PROFILE_COMMAND
from imbot.combatants import NUMBER_LIMIT, VARIANT
from imbot.content import content

PositiveID = app_commands.Range[int, 1]


@at_channel(0)
async def _cards(it, current: str):
    from apps.im_bot.commands import _sheet_choices  # commands imports the card readers
    with get_conn(it.client.db_path) as tx:
        return _sheet_choices([(n, name) for n, name, *_ in _managed(tx, it)], current)


def _managed(tx, it):
    here = linked_channel(tx, it.channel_id)
    cid = here[0] if here and audience.is_gm(tx, here[0], it.user.id) else None
    # Bound the provenance checks to this campaign's places, including inherited links.
    for n, name, wounds, maximum, owner in tx.execute(
            "SELECT c.character_id,c.name,s.wounds,k.maximum,c.owner FROM characters c "
            "JOIN im_sheets s USING(character_id) JOIN im_combatants k USING(character_id) "
            "WHERE c.owner=? OR k.channel IN (SELECT channel_id FROM campaign_links WHERE campaign_id=?) "
            "OR k.character_id IN (SELECT character_id FROM events WHERE campaign_id=? AND kind='card_place') "
            "ORDER BY c.character_id", (str(it.user.id), cid, cid)):
        if owner == str(it.user.id) or here and combatants.manager(tx, n, it.user.id) == here[0]:
            yield n, name, wounds, maximum, owner


def _announce(tx, it, card):
    return linked_to_campaign(tx, it.channel_id, combatants.campaign(tx, card))


class Profile(announcer.Modal):
    PREFIX = "profile:"

    def __init__(self, card, campaign, values):
        super().__init__(title=render("card_profile"), timeout=900)
        self.custom_id = self.PREFIX + self.custom_id
        self.card, self.opened, self.campaign = card, values, campaign
        self.scores = self.add_text(render("npc_profile_label"), card_profiles.profile_text(values),
                                    max_length=4000, style=discord.TextStyle.paragraph,
                                    placeholder=render("npc_placeholder"))

    @staticmethod
    async def expired(it):
        text = f"{render('sheets_unsaved')} {PROFILE_COMMAND}"
        typed = next(iter(decisions.form_values(it.data).values()), None)
        if typed:
            # Keep the player's lines copyable without letting them end the code block.
            text += "\n```\n"
            end = "\n```"
            text += fit(typed.replace("`", "`\u200b"), MESSAGE - len(text) - len(end), separators=()) + end
        return await replies.private(it, text, allowed_mentions=discord.AllowedMentions.none())

    async def on_submit(self, interaction):
        with get_conn(interaction.client.db_path) as tx:
            announce = _announce(tx, interaction, self.card)
        await sheets.change(interaction, Change("card", self.card, (), "", dict(
            profile=self.scores.value, opened=self.opened)), campaign=self.campaign,
            command=bool(self.campaign), announce=announce)


async def _payloads(it, current: str):
    from imbot.gear import launches
    data = content().armoury
    source = data["weapons"].get(it.namespace.entry)
    return [app_commands.Choice(name=row["name"][:100], value=key)
            for key, row in data["weapons"].items()
            if launches(source, row, data) and current.casefold() in row["name"].casefold()][:25]


async def _entries(it, current: str):
    return [app_commands.Choice(name=row["name"][:100], value=key)
            for key, row in content().armoury["weapons"].items() if current.casefold() in row["name"].casefold()][:25]


def _access(tx, it, card):
    for n, _, _, _, owner in _managed(tx, it):
        if card == n:
            return None if owner == str(it.user.id) else combatants.manager(tx, n, it.user.id)
    return False


def _magazine_screen(it, card, weapon, loads):
    mag = loads[weapon]
    view = sheets.Controls(it)
    if len(loads) > 1:
        options = [(str(n), f"#{n} · {row['name']}", card_profiles.magazine_text(row))
                   for n, row in loads.items()]

        async def choose(interaction, value):
            await show_magazine(interaction, card, int(value))

        for start in range(0, len(options), OPTIONS):
            view.choose_keys(options[start:start + OPTIONS], str(weapon), render("npc_choose"), choose,
                             row=start // OPTIONS)
    change = partial(manage_magazine, card=card, weapon=weapon)
    if mag["manual"]:
        note = "npc_paused"
        view.add(render("npc_count_on"), partial(change, action="count"))
    else:
        recharge = gear_sheet.recharges(mag)
        note = "npc_wait_charge" if recharge else "npc_supply"
        view.add(render("gear_recharged" if recharge else "gear_reload"), partial(change, action="reload"),
                 disabled=bool(card_profiles.reload_problem(mag)))
        view.add(render("npc_manual_on"), partial(change, action="manual"))
    return render("npc_manage", id=weapon, name=escape_markdown(mag["name"]),
                  ammo=card_profiles.magazine_text(mag), note=render(note)), view


def _read_magazine(it, card, weapon):
    with get_conn(it.client.db_path) as tx:
        if _access(tx, it, card) is False:
            return render("npc_access"), None
        loads = card_profiles.magazines(tx, card)
    if weapon not in loads:
        return render("npc_no_load"), None
    return _magazine_screen(it, card, weapon, loads)


async def show_magazine(it, card, weapon):
    text, view = _read_magazine(it, card, weapon)
    await replies.private(it, text, view)


async def manage_magazine(it, card, weapon, action):
    with get_conn(it.client.db_path) as tx:
        campaign = _access(tx, it, card)
    if campaign is False:
        return await replies.private(it, render("npc_access"))
    change = Change("card", card, (), "", dict(armament=True, manage=action, weapon=weapon))
    await interactions.perform(it, change.action(), partial(make_change, change=change),
                               campaign=campaign,
                               redraw=lambda interaction, result: _read_magazine(interaction, card, weapon))


def combatant_commands(bot, db_path):
    """Combatant cards (W13): opponents the GM makes with a few typed numbers, to attack and to answer for."""
    from apps.im_bot.commands import _choices, _owned  # commands imports the card readers
    roles = _choices(content().combat["npc_roles"])
    Number = app_commands.Range[int, 0, NUMBER_LIMIT]
    Target = app_commands.Range[int, 1, NUMBER_LIMIT]
    described = dict(wounds="Maximum Wounds.", role="Its role: how many Critical Wounds defeat it.",
                     armour="Armour: one number everywhere, or by location, such as \"Head 2; Body 4\".",
                     toughness="Its Toughness Bonus.", melee="The target it opposes melee attacks with.",
                     dodge="The target it dodges with.", weapon="Its weapon's name.",
                     damage="Its weapon's Damage, Strength Bonus included.",
                     allowance="Critical Wounds it takes before it is defeated, if not its role's.")

    class Combatant(GroupCog, group_name="combatant", group_description="Make and list cards for opponents."):
        @announcer.command(name="new", description="Make a combatant card: an opponent to attack and answer for.")
        @app_commands.describe(name="The card's name.", **described)
        @app_commands.choices(role=roles)
        async def new(self, interaction, name: str, wounds: Target, role: str, armour: str = "0", toughness: Number = 0,
                      melee: Target = None, dodge: Target = None, weapon: str = None, damage: Number = None,
                      allowance: Number = None):
            await sheets.start(interaction, name, VARIANT, limit=100, data=dict(
                maximum=wounds, role=role, armour=armour, toughness=toughness, melee=melee, dodge=dodge,
                weapon=weapon or "", damage=damage, allowance=allowance))

        @announcer.command(name="edit", description="Change a combatant card's numbers. Leave out what stays.")
        @app_commands.describe(card="The card's number.", **described)
        @app_commands.choices(role=roles)
        @app_commands.autocomplete(card=_cards)
        async def edit(self, interaction, card: PositiveID, wounds: Target = None, role: str = None,
                       armour: str = None, toughness: Number = None, melee: Target = None, dodge: Target = None,
                       weapon: str = None, damage: Number = None, allowance: Number = None):
            campaign = None
            if not _owned(interaction, card):
                with get_conn(db_path) as tx:
                    link = linked_channel(tx, interaction.channel_id)
                    campaign = combatants.manager(tx, card, interaction.user.id)
                if not campaign or not link or link[0] != campaign:
                    return await replies.private(interaction, render("cast_card" if link else "card_not_yours"))
            await sheets.change(interaction, Change("card", card, (), "", dict(
                maximum=wounds, role=role, armour=armour, toughness=toughness, melee=melee, dodge=dodge,
                weapon=weapon, damage=damage, allowance=allowance)), campaign=campaign, command=bool(campaign))

        @announcer.command(name="profile", description=render("npc_profile_command"))
        @app_commands.describe(card=render("npc_card_hint"))
        @app_commands.autocomplete(card=_cards)
        async def profile(self, interaction, card: PositiveID):
            with get_conn(db_path) as tx:
                campaign = _access(tx, interaction, card)
                if campaign is False:
                    return await replies.private(interaction, render("npc_access"))
                form = Profile(card, campaign, card_profiles.scores(tx, card))
            await interaction.response.send_modal(form)

        async def _arm(self, interaction, card, **values):
            with get_conn(db_path) as tx:
                campaign = _access(tx, interaction, card)
                announce = _announce(tx, interaction, card)
            if campaign is False:
                return await replies.private(interaction, render("npc_access"))
            await sheets.change(interaction, Change("card", card, (), "", dict(armament=True, **values)),
                                campaign=campaign, command=bool(campaign), announce=announce)

        @announcer.command(name="weapon", description=render("npc_weapon_command"))
        @app_commands.describe(card=render("npc_card_hint"), score=render("npc_score_hint"),
                               name=render("npc_name_hint"), skill=render("npc_skill_hint"),
                               traits=render("npc_traits_hint"),
                               entry=render("npc_entry_hint"), distance=render("npc_distance_hint"),
                               damage=render("npc_damage_hint"), payload=render("npc_payload_hint"),
                               weapon=render("npc_replace_hint"), capacity=render("npc_capacity_hint"))
        @app_commands.autocomplete(card=_cards, entry=_entries, payload=_payloads)
        @app_commands.choices(distance=_choices(content().armoury["ranges"]))
        async def weapon(self, interaction, card: PositiveID, score: Number, entry: str = None, name: str = None,
                         skill: str = None, damage: Number = None, distance: str = None, traits: str = None,
                         weapon: PositiveID = None, payload: str = None, capacity: Target = None):
            await self._arm(interaction, card, score=score, entry=entry, name=name, skill=skill,
                            damage=damage, distance=distance, traits=traits, weapon=weapon, payload=payload,
                            capacity=capacity)

        @announcer.command(name="disarm", description=render("npc_remove_command"))
        @app_commands.autocomplete(card=_cards)
        async def disarm(self, interaction, card: PositiveID, weapon: PositiveID):
            await self._arm(interaction, card, weapon=weapon, remove=True)

        @announcer.command(name="list", description="List combatant cards or read one card’s numbers privately.")
        @app_commands.describe(card="Your card or a card in a campaign you run here.")
        @app_commands.autocomplete(card=_cards)
        async def list_cards(self, interaction, card: PositiveID = None):
            with get_conn(interaction.client.db_path) as tx:
                rows = list(_managed(tx, interaction))
                if card is not None:
                    if not any(n == card for n, *_ in rows):
                        return await replies.private(interaction, render("cast_card"))
                    row = next(r for r in rows if r[0] == card)
                    fields = combatants.fields(combatants.card(tx, card), row[2])
                    body = [render("cast_sheet", name=escape_markdown(row[1]), sheet=card)]
                    body.extend(render("cast_value", field=k, value=v) for k, v in fields)
                    loads = card_profiles.magazines(tx, card)
                    body.extend(card_profiles.lines(tx, card, loads))
                    view = None
                    if loads:
                        text, view = _magazine_screen(interaction, card, next(iter(loads)), loads)
                        body.append(text)
                    return await replies.private(interaction, "\n".join(body), view)
            if not rows:
                return await replies.private(interaction, render("card_none"))
            shared = any(r[-1] != str(interaction.user.id) for r in rows)
            lines = [render("cast_cards" if shared else "card_list_title")] + [render("card_list_line", id=n, name=escape_markdown(name),
                                                          wounds=w, maximum=m) for n, name, w, m, _ in rows]
            shown = fit("\n".join(lines), MESSAGE, lines_only=True)
            if shown != "\n".join(lines):
                while len(lines) > 1:
                    lines.pop()
                    shown = "\n".join([*lines, render("card_cut", count=len(rows) + 1 - len(lines))])
                    if len(shown) <= MESSAGE:
                        break
            await replies.private(interaction, shown)

    return Combatant()
