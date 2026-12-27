"""Discord command signatures and selections. The journal authorizes the writes."""
import time

from discord import app_commands
from discord.ext.commands import GroupCog

from apps.im_bot import corruption, standing
from apps.im_bot.campaigns import show_request
from engine.errors import CharacterError
from engine.discord import announcer, attacks, interactions, picker, replies, rolls, sheets
from engine.discord.channels import at_channel
from engine.discord.help import Help, Page, Start, Topic
from engine.storage.channel_links import linked_channel
from engine.storage.connection import get_conn
from engine.table import audience, results
from engine.table.contracts import Change
from engine.table.records import Action
from engine.text.i18n import render
from engine.text.limits import MESSAGE, fit
from engine.text.post_text import escape_markdown
from imbot.attack_changes import VOLLEYS, subject_key
from imbot.combatants import NUMBER_LIMIT, VARIANT
from imbot.content import content
from imbot.gear_sheet import recharges
from imbot.rolls import COUNT_LIMIT, KINDS, MODIFIER_LIMIT, SL_LIMIT
from imbot.subjects import VALUE_LIMIT, finished_sheets, split_selection
from imbot.wound_changes import AMOUNT_LIMIT, fumble
from imbot import combatants, creation, help_situation, xp_sheet


PositiveID = app_commands.Range[int, 1]
SourceCount = app_commands.Range[int, 0, COUNT_LIMIT]
RollValue = app_commands.Range[int, -VALUE_LIMIT, VALUE_LIMIT]
Modifier = app_commands.Range[int, -MODIFIER_LIMIT, MODIFIER_LIMIT]
Levels = app_commands.Range[int, -SL_LIMIT, SL_LIMIT]

SHEET_HINT = "Your sheet number. Omit when you have just one."


def _owned(it, sheet):
    with get_conn(it.client.db_path) as tx:
        return tx.execute("SELECT 1 FROM characters WHERE character_id=? AND owner=?",
                          (sheet, str(it.user.id))).fetchone() is not None


def _only_sheet(it):
    """The person's one sheet, when they have exactly one; a combatant card is never it."""
    with get_conn(it.client.db_path) as tx:
        rows = tx.execute("SELECT character_id FROM characters WHERE owner=? AND variant<>? LIMIT 2",
                          (str(it.user.id), VARIANT)).fetchall()
        return rows[0][0] if len(rows) == 1 else None


def _sheet_choices(rows, current):
    return [app_commands.Choice(name=_listed(n, name, variant), value=n)
            for n, name, *variant in rows if current.casefold() in f"{n} {name}".casefold()][:25]


def _listed(number, name, variant=()):
    """A record as a list names it: a card says it is one."""
    mark = f" · {render('variant_combatant')}" if variant and variant[0] == VARIANT else ""
    return f"#{number} · {name}{mark}"[:100]


async def _sheets(it, current: str):
    with get_conn(it.client.db_path) as tx:
        rows = tx.execute("SELECT character_id, name, variant FROM characters WHERE owner=? ORDER BY character_id",
                          (str(it.user.id),))
        return _sheet_choices(rows, current)


async def _roll_sheets(it, current: str):
    with get_conn(it.client.db_path) as tx:
        return _sheet_choices(finished_sheets(tx, str(it.user.id)), current)


async def _subjects(it, current: str):
    if it.namespace.value is not None:
        return []
    sheet = it.namespace.sheet if it.namespace.sheet is not None else _only_sheet(it)
    return await rolls.suggestions(it, current, sheet)


@at_channel(0)
async def _contests(it, current: str):
    with get_conn(it.client.db_path) as tx:
        rows = tx.execute("""
            SELECT contests.contest_id, label, campaign_id FROM contests JOIN tests ON test_id=first_test_id
            WHERE contests.channel=? AND starter<>? AND state='open' AND until>=?
              AND (campaign_id IS NULL OR contests.may='others')
            ORDER BY contests.contest_id DESC
        """, (str(it.channel_id), str(it.user.id), int(time.time())))
        return [app_commands.Choice(name=f"#{n} · {label}"[:100], value=n)
                for n, label, campaign in rows if current.casefold() in f"{n} {label}".casefold()
                and not results.invitation_refusal(tx, it.channel_id, campaign)][:25]


async def _test(it, subject, sheet, value, contest, **options):
    selected, subject = split_selection(subject)
    if selected is not None and sheet is not None and selected != sheet:
        return await replies.private(it, render("sheet_conflict", selected=selected, sheet=sheet))
    if value is None and sheet is None:
        sheet = selected or _only_sheet(it)
        if sheet is None:
            return await replies.private(it, render("select_test"))
    if options.get("influence") is None:
        options.pop("influence", None)
    return await rolls.start(it, subject, options, character=sheet, number=value, contest=contest)


def _choices(names):
    return [app_commands.Choice(name=name, value=name) for name in names]


def register(bot):
    # Construct choices only after the private file has passed validation.
    data = content()

    options = {
        "influence": render("standing_option"),
        "subject": "Characteristic, skill, specialisation or a name for a roll without a sheet.",
        "sheet": SHEET_HINT,
        "value": "Supply a score instead of using a sheet.",
        "kind": "Without a sheet, select which double reminder to show.",
        "difficulty": f"Difficulty. Defaults to {data.default}.",
        "modifier": "Other change to the target, positive or negative.",
        "advantage": "Number of Advantage sources before any purchases.",
        "disadvantage": "Number of Disadvantage sources.",
        "added": "Total SL adjustment before Fate purchases.",
        "buy": "Ordinary Fate to spend on Advantage.",
        "buy_extra": "Extra Fate to spend on Advantage.",
        "choose": "Burn one Fate to pick a number from 1 to 100.",
        "no_spend": "Block Fate spending on this test. Burning remains available.",
    }

    def test_options(callback):
        kinds = [app_commands.Choice(name=render("kind_"+k), value=k) for k in KINDS]
        app_commands.describe(**options)(callback)
        app_commands.choices(difficulty=_choices(data.difficulties), kind=kinds)(callback)
        return app_commands.autocomplete(subject=_subjects, sheet=_roll_sheets, influence=standing.choices)(callback)

    @bot.tree.command(name="sheet", description="List or view sheets. Add a name to create or copy one.")
    @app_commands.describe(sheet="View this sheet, or copy it if you also supply a name.",
                           name="Name for a new sheet or a copy.",
                           guided="True for guided creation. Otherwise enter a finished sheet.")
    @app_commands.autocomplete(sheet=_sheets)
    async def sheet_command(interaction, sheet: PositiveID = None, name: str = None, guided: bool = False):
        if guided:
            if sheet is not None or not name:
                return await replies.private(interaction, render("build_start"))
            await replies.defer_private(interaction)
            return await sheets.start(interaction, name, "im", limit=100, data={"guided": True})
        if sheet is not None and not _owned(interaction, sheet):
            return await replies.private(interaction, render("jr_sheet_denied"))
        if name is not None:
            if sheet is None:
                return await sheets.start(interaction, name, "im", limit=100)
            return await sheets.copy(interaction, sheet, name, limit=100)
        if sheet is None:
            return await sheets.collection(interaction)
        return await sheets.show(interaction, sheet)

    @bot.tree.command(name="test", description="Make a test or invite another player to oppose it.")
    @app_commands.describe(opposed="Open a contest in this channel.")
    @test_options
    async def test(interaction, subject: str, sheet: PositiveID = None, value: RollValue = None, kind: str = None,
                   difficulty: str = data.default, modifier: Modifier = 0, advantage: SourceCount = 0, disadvantage: SourceCount = 0,
                   added: Levels = 0, buy: SourceCount = 0, buy_extra: SourceCount = 0, choose: app_commands.Range[int, 1, 100] = None,
                   no_spend: bool = False, opposed: bool = False, influence: str = None):
        await _test(interaction, subject, sheet, value, "open" if opposed else None, kind=kind,
                    difficulty=difficulty, modifier=modifier, advantage=advantage, disadvantage=disadvantage,
                    added=added, buy=buy, buy_extra=buy_extra, choose=choose, no_spend=no_spend, influence=influence)

    @bot.tree.command(name="answer", description="Answer an open contest here with your own test settings.")
    @app_commands.describe(contest="Open contest number shown on the invitation.")
    @app_commands.autocomplete(contest=_contests)
    @test_options
    async def answer(interaction, contest: PositiveID, subject: str, sheet: PositiveID = None, value: RollValue = None, kind: str = None,
                     difficulty: str = data.default, modifier: Modifier = 0, advantage: SourceCount = 0, disadvantage: SourceCount = 0,
                     added: Levels = 0, buy: SourceCount = 0, buy_extra: SourceCount = 0, choose: app_commands.Range[int, 1, 100] = None,
                     no_spend: bool = False, influence: str = None):
        with get_conn(interaction.client.db_path) as tx:
            here = tx.execute("SELECT 1 FROM contests WHERE contest_id=? AND channel=?",
                              (contest, str(interaction.channel_id))).fetchone()
        if not here:
            return await replies.private(interaction, render("jr_invitation_missing"))
        await _test(interaction, subject, sheet, value, contest, kind=kind, difficulty=difficulty,
                    modifier=modifier, advantage=advantage, disadvantage=disadvantage, added=added,
                    buy=buy, buy_extra=buy_extra, choose=choose, no_spend=no_spend, influence=influence)

    rolls.register_history(bot, "Privately review a roll or your recent rolls in this channel.",
                           "Roll number. Either side opens the comparison.")

    @bot.tree.command(name="fumble", description="Roll the Fumble table and post the result here.")
    @app_commands.describe(sheet="Whose Fumble it is. Leave it out for none.")
    @app_commands.autocomplete(sheet=_sheets)
    async def fumble_command(interaction, sheet: PositiveID = None):
        if sheet is not None and not _owned(interaction, sheet):
            return await replies.private(interaction, render("jr_sheet_denied"))
        await interactions.perform(interaction, Action("fumble", sheet), fumble, public=True)

    attack_options = {
        "weapon": "The weapon number on your sheet.",
        "target": "A sheet that tested here or a combatant card made here.",
        "sheet": SHEET_HINT,
        "distance": "How far the target is, for a ranged weapon: beyond its range gives Disadvantage.",
        "aim": "You took the Aim Action: one more range step, and a chosen location without Disadvantage.",
        "cover": "The cover the target is behind, against a ranged attack.",
        "exposed": "With a chosen location and cover: the GM rules that location exposed, so the cover gives none.",
        "charge": "You charged into melee: Advantage, then Disadvantage on your own defence until your next turn.",
        "location": "The hit location you aim for (Disadvantage unless you aimed).",
        "burst": "Fire a burst: +1 SL, one more round.",
        "volley": "Fire a volley: Advantage and more Damage, or the spread.",
        "overcharge": "Overcharge the weapon: more Damage, twice the rounds.",
        "unaware": "The target hasn't noticed you: it makes no answer, and a success is a Critical Hit.",
        "pull": "Pull your blow: no Critical Wound (ask the GM whether this weapon can).",
        "difficulty": options["difficulty"], "modifier": options["modifier"],
        "advantage": options["advantage"], "disadvantage": options["disadvantage"], "added": options["added"],
    }

    @bot.tree.command(name="attack",
                      description="Attack a sheet or combatant card with a weapon; its player answers and applies it.")
    @app_commands.describe(**attack_options)
    @app_commands.choices(distance=_choices(content().armoury["ranges"]), cover=_choices(content().combat["cover"]),
                          location=_choices(data.hit_locations), difficulty=_choices(data.difficulties),
                          volley=[app_commands.Choice(name=render("attack_volley_" + v), value=v) for v in VOLLEYS])
    @app_commands.autocomplete(weapon=_attack_weapons, target=_targets, sheet=_roll_sheets)
    async def attack(interaction, weapon: PositiveID, target: PositiveID, sheet: PositiveID = None, distance: str = None,
                     aim: bool = False, cover: str = None, exposed: bool = False, charge: bool = False,
                     location: str = None,
                     burst: bool = False, volley: str = None, overcharge: bool = False, unaware: bool = False,
                     pull: bool = False, difficulty: str = data.default, modifier: Modifier = 0,
                     advantage: SourceCount = 0, disadvantage: SourceCount = 0, added: Levels = 0):
        sheet = sheet if sheet is not None else _weapon_sheet(interaction, weapon)
        if sheet is None or not _owned(interaction, sheet):
            return await replies.private(interaction, render("attack_weapon"))
        with get_conn(interaction.client.db_path) as tx:
            why = creation.busy(tx, sheet)
            subject = None if why else subject_key(tx, sheet, weapon)
        if why:
            return await replies.private(interaction, str(why))
        if subject is None:
            return await replies.private(interaction, render("attack_weapon"))
        await attacks.start(interaction, subject, dict(
            weapon=weapon, distance=distance, aim=aim, cover=cover, exposed=exposed, charge=charge, location=location,
            burst=burst,
            volley=volley, overcharge=overcharge, unaware=unaware, pull=pull, difficulty=difficulty,
            modifier=modifier, advantage=advantage, disadvantage=disadvantage, added=added), character=sheet,
            target=target)

    @bot.tree.command(name="reload", description="Reload a weapon from its spare magazines, or mark one that recharges.")
    @app_commands.describe(weapon="The weapon number on your sheet.", sheet=SHEET_HINT)
    @app_commands.autocomplete(weapon=_weapons, sheet=_sheets)
    async def reload_command(interaction, weapon: PositiveID, sheet: PositiveID = None):
        await _public(interaction, sheet if sheet is not None else _weapon_sheet(interaction, weapon),
                      "reload", section="weapons", row=weapon)


async def _attack_weapons(it, current: str):
    """The weapons an attack may use: the options of the chosen sheet, or of each of the player's sheets
    (engine/discord/rolls.py::options, which offers a character's own weapons), named."""
    sheet = it.namespace.sheet
    with get_conn(it.client.db_path) as tx:
        sheets_shown = [sheet] if sheet is not None else [n for n, _ in finished_sheets(tx, str(it.user.id))]
        names = dict(tx.execute("SELECT w.weapon_id, w.name || ' · ' || c.name FROM im_weapons w JOIN characters c "
                                "USING(character_id) WHERE c.owner=?", (str(it.user.id),)).fetchall())
    found = []
    for number in sheets_shown:
        if not _owned(it, number):
            continue
        weapon = next((o for o in rolls.options(number, db=it.client.db_path) if o.key == "weapon"), None)
        found += [n for n in (weapon.choices if weapon else ()) if n in names]
    return [app_commands.Choice(name=f"#{n} · {names[n]}"[:100], value=n)
            for n in found if current.casefold() in f"{n} {names[n]}".casefold()][:25]


async def _targets(it, current: str):
    """Sheets that rolled here, then the combatant cards made in this channel."""
    with get_conn(it.client.db_path) as tx:
        cards = tx.execute("SELECT c.character_id, c.name FROM characters c JOIN im_combatants USING(character_id) "
                           "WHERE im_combatants.channel=? ORDER BY c.character_id", (str(it.channel_id),)).fetchall()
    return attacks.targets(it, current, tuple(map(tuple, cards)))


def fate_commands(bot, db_path):
    """Create the cog after bootstrap so its choices use this installation's data."""
    sheets.register_change(bot, "session")
    data = content()

    async def change(it, sheet, kind, **values):
        target = _only_sheet(it) if sheet is None else sheet
        if target is None:
            return await replies.private(it, render("select_sheet"))
        if not _owned(it, target):
            return await replies.private(it, render("jr_sheet_denied"))
        await sheets.change(it, Change(kind, target, (), "", values))

    class Fate(GroupCog, group_name="fate", group_description="Refresh Fate or record a use outside a test."):
        @announcer.command(name="session", description="Confirm a new session for one of your sheets.")
        @app_commands.describe(sheet=SHEET_HINT)
        @app_commands.autocomplete(sheet=_sheets)
        async def session(self, interaction, sheet: PositiveID = None):
            await change(interaction, sheet, "session")

        @announcer.command(name="other", description="Pay one point for an effect you apply at the table.")
        @app_commands.describe(sheet=SHEET_HINT, use="Choose the effect.", source="For spending, choose the point pool.")
        @app_commands.choices(use=_choices(data.uses), source=[app_commands.Choice(name="Ordinary", value="now"),
                                                            app_commands.Choice(name="Extra", value="extra")])
        @app_commands.autocomplete(sheet=_sheets)
        async def other(self, interaction, use: str, source: str = None, sheet: PositiveID = None):
            await change(interaction, sheet, "fate_other", use=use, source=source)

    return Fate()


Amount = app_commands.Range[int, 0, AMOUNT_LIMIT]


async def _target(it, sheet):
    target = _only_sheet(it) if sheet is None else sheet
    if target is None:
        await replies.private(it, render("select_sheet"))
    elif not _owned(it, target):
        await replies.private(it, render("jr_sheet_denied"))
    else:
        return target
    return None


async def _public(it, sheet, kind, **values):
    target = await _target(it, sheet)
    if target is not None:
        await sheets.change(it, Change(kind, target, (), "", values), command=True)


async def _criticals(it, current: str):
    """Untreated wounds of the chosen sheet; with none chosen, of every sheet the player has, named."""
    sheet = it.namespace.sheet
    with get_conn(it.client.db_path) as tx:
        rows = tx.execute("SELECT w.critical_id, w.location, w.entry, c.name FROM im_critical_wounds w "
                          "JOIN characters c USING(character_id) WHERE c.owner=? AND (? IS NULL OR w.character_id=?) "
                          "AND w.treated=0 ORDER BY w.critical_id", (str(it.user.id), sheet, sheet)).fetchall()
    table = content().critical_wounds
    sheets_shown = len({name for *_, name in rows}) > 1 and sheet is None
    return [app_commands.Choice(name=(f"#{n} · " + (f"{who} · " if sheets_shown else "") +
                                      f"{location} · {table[entry]['name']}")[:100], value=n)
            for n, location, entry, who in rows
            if table[entry]["needs_treatment"]
            and current.casefold() in f"{n} {who} {location} {table[entry]['name']}".casefold()][:25]


def _wound_sheet(it, critical):
    """The player's sheet that holds this Critical Wound, so treat needs no sheet when the number says it."""
    with get_conn(it.client.db_path) as tx:
        row = tx.execute("SELECT w.character_id FROM im_critical_wounds w JOIN characters c USING(character_id) "
                         "WHERE w.critical_id=? AND c.owner=?", (critical, str(it.user.id))).fetchone()
    return row[0] if row else None


async def _weapons(it, current: str):
    """Weapons with a magazine, for /reload (W31): of the chosen sheet, or with none chosen of every sheet the
    player has, named. Weapon numbers count across sheets, so the number alone finds the sheet (_weapon_sheet)."""
    sheet = it.namespace.sheet
    with get_conn(it.client.db_path) as tx:
        rows = tx.execute("SELECT w.weapon_id, w.name, w.loaded, w.spares, c.name, w.entry FROM im_weapons w "
                          "JOIN characters c USING(character_id) WHERE c.owner=? AND (? IS NULL OR w.character_id=?) "
                          "AND w.magazine IS NOT NULL ORDER BY w.weapon_id", (str(it.user.id), sheet, sheet)).fetchall()
    named = len({row[4] for row in rows}) > 1 and sheet is None
    return [app_commands.Choice(name=(f"#{n} · " + (f"{who} · " if named else "") +
                                      f"{name} · {'—' if loaded is None else loaded} loaded" +
                                      ("" if recharges({"entry": entry}) else f" · {spares} spare"))[:100], value=n)
            for n, name, loaded, spares, who, entry in rows if current.casefold() in f"{n} {who} {name}".casefold()][:25]


def _weapon_sheet(it, weapon):
    """The player's sheet that holds this weapon, so /reload needs no sheet when the number says it."""
    with get_conn(it.client.db_path) as tx:
        row = tx.execute("SELECT w.character_id FROM im_weapons w JOIN characters c USING(character_id) "
                         "WHERE w.weapon_id=? AND c.owner=?", (weapon, str(it.user.id))).fetchone()
    return row[0] if row else None


def wound_commands(bot, db_path):
    """Damage after Armour, Critical Wounds, healing and treatment. Results are posted for the table."""
    data = content()
    locations = _choices(data.hit_locations)

    class Wound(GroupCog, group_name="wound", group_description="Record damage, Critical Wounds and healing."):
        @announcer.command(name="damage", description="Apply damage that has already been through Armour.")
        @app_commands.describe(amount="Damage left after Armour and any force field: roll the field first.",
                               sheet=SHEET_HINT,
                               location="Where it struck. Left out, the bot rolls it if a Critical Wound follows.",
                               critical_hit="The attack was a Critical Hit: one Critical Wound even below the maximum.")
        @app_commands.choices(location=locations)
        @app_commands.autocomplete(sheet=_sheets)
        async def damage(self, interaction, amount: Amount, location: str = None, critical_hit: bool = False,
                         sheet: PositiveID = None):
            await _public(interaction, sheet, "damage", amount=amount, location=location, critical=critical_hit)

        @announcer.command(name="critical", description="Roll a Critical Wound directly, as from a fall.")
        @app_commands.describe(location="Where it struck. Left out, the bot rolls it.",
                               add="Added to the severity roll, such as the excess.", sheet=SHEET_HINT)
        @app_commands.choices(location=locations)
        @app_commands.autocomplete(sheet=_sheets)
        async def critical(self, interaction, location: str = None, add: Amount = 0, sheet: PositiveID = None):
            await _public(interaction, sheet, "critical", location=location, add=add)

        if data.care:
            @announcer.command(name="aid", description=render("care_command"))
            @app_commands.autocomplete(sheet=_sheets)
            async def aid(self, interaction, patient: PositiveID, sheet: PositiveID = None,
                          combat: bool = False, critical: PositiveID = None, speciality: str = None):
                healer = await _target(interaction, sheet)
                if healer is not None:
                    subject = speciality or "skill:" + data.care["skill"]
                    await rolls.start(interaction, subject, {"care": dict(patient=patient, wound=critical,
                                                                          combat=combat)}, character=healer)

        @announcer.command(name="heal", description="Heal Wounds, worked out at the table.")
        @app_commands.describe(amount="Wounds healed.", sheet=SHEET_HINT)
        @app_commands.autocomplete(sheet=_sheets)
        async def heal(self, interaction, amount: app_commands.Range[int, 1, AMOUNT_LIMIT], sheet: PositiveID = None):
            await _public(interaction, sheet, "heal", amount=amount)

        @announcer.command(name="treat", description="Mark a Critical Wound treated after its treatment succeeds.")
        @app_commands.describe(critical="The Critical Wound number on your sheet.", sheet=SHEET_HINT)
        @app_commands.autocomplete(critical=_criticals, sheet=_sheets)
        async def treat(self, interaction, critical: PositiveID, sheet: PositiveID = None):
            await _public(interaction, sheet if sheet is not None else _wound_sheet(interaction, critical) or None,
                          "treat", row=critical)

        @announcer.command(name="corruption", description=corruption.description)
        @app_commands.describe(sheet=SHEET_HINT, **corruption.describe)
        @app_commands.autocomplete(sheet=_sheets)
        async def exposure(self, interaction, amount: corruption.Amount = None, sheet: PositiveID = None,
                           modifier: Modifier = 0, correction: bool = False):
            target = await _target(interaction, sheet)
            if target is not None:
                await corruption.post(interaction, target, amount, modifier, correction=correction)

    return Wound()


def condition_commands(bot, db_path):
    data = content()

    class Condition(GroupCog, group_name="condition", group_description="Add or remove a condition on a sheet."):
        @announcer.command(name="add", description="Gain a condition. Gaining it again moves it one step up.")
        @app_commands.describe(name="The condition.", step="Set this step instead of gaining it again.",
                               source="What caused it.", until="When it ends, if not the usual duration.",
                               sheet=SHEET_HINT)
        @app_commands.choices(name=_choices(data.conditions), step=_choices(data.grades))
        @app_commands.autocomplete(sheet=_sheets)
        async def add(self, interaction, name: str, step: str = None, source: str = None, until: str = None,
                      sheet: PositiveID = None):
            await _public(interaction, sheet, "condition", name=name, grade=step, source=source, until=until)

        @announcer.command(name="remove", description="Remove a condition from a sheet.")
        @app_commands.describe(name="The condition.", sheet=SHEET_HINT)
        @app_commands.choices(name=_choices(data.conditions))
        @app_commands.autocomplete(sheet=_sheets)
        async def remove(self, interaction, name: str, sheet: PositiveID = None):
            await _public(interaction, sheet, "uncondition", name=name)

    return Condition()


@at_channel(0)
async def _cards(it, current: str):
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


def combatant_commands(bot, db_path):
    """Combatant cards (W13): opponents the GM makes with a few typed numbers, to attack and to answer for."""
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
                    return await replies.private(interaction, "\n".join(body))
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


async def _xp_sheets(it, current: str):
    with get_conn(it.client.db_path) as tx:
        rows = tx.execute("SELECT character_id,name FROM characters WHERE owner=? AND variant='im' ORDER BY character_id",
                          (str(it.user.id),))
        return _sheet_choices(rows, current)


async def _xp_target(it, sheet):
    target = _only_sheet(it) if sheet is None else sheet
    if target is None:
        await replies.private(it, render("select_sheet"))
        return None
    with get_conn(it.client.db_path) as tx:
        found = tx.execute("SELECT variant FROM characters WHERE owner=? AND character_id=?",
                           (str(it.user.id), target)).fetchone()
    if found and found[0] == "im":
        return target
    await replies.private(it, render("xp_card" if found else "xp_owner"))
    return None


def xp_commands(bot, db_path):
    place = sheets.Place(xp_sheet.PAGE, xp_sheet.SECTION, defer_private=True)

    class Experience(GroupCog, group_name="xp", group_description="Record and spend experience on your sheet."):
        @announcer.command(name="award", description="Record the XP the GM awarded you.", defer_private=True)
        @app_commands.describe(amount="XP to add.", reason="What you earned it for.", sheet=SHEET_HINT)
        @app_commands.autocomplete(sheet=_xp_sheets)
        async def award(self, interaction, amount: app_commands.Range[int, 1, xp_sheet.AWARD_LIMIT],
                        reason: app_commands.Range[str, 1, 100] = None, sheet: PositiveID = None):
            target = await _xp_target(interaction, sheet)
            if target is None:
                return
            change = Change("xp_award", target, (), reason or "", {"amount": amount})
            await sheets.change(interaction, change, screen=place)

        @announcer.command(name="manual", description="Record an agreed XP expense without changing any other value.",
                           defer_private=True)
        @app_commands.describe(amount="XP spent.", reason="What you paid for.", sheet=SHEET_HINT)
        @app_commands.autocomplete(sheet=_xp_sheets)
        async def manual(self, interaction, amount: app_commands.Range[int, 1, xp_sheet.AWARD_LIMIT],
                         reason: app_commands.Range[str, 1, 100], sheet: PositiveID = None):
            target = await _xp_target(interaction, sheet)
            if target is None:
                return
            change = Change("xp_manual", target, (), reason, {"amount": amount})
            await sheets.change(interaction, change, screen=place)

        @announcer.command(name="spend", description="Check the XP price of one advance or talent before buying it.")
        @app_commands.describe(sheet=SHEET_HINT, talent="Choose a talent from the list instead of typing an advance.")
        @app_commands.autocomplete(sheet=_xp_sheets)
        async def spend(self, interaction, sheet: PositiveID = None, talent: bool = False):
            target = await _xp_target(interaction, sheet)
            if target is None:
                return
            with get_conn(interaction.client.db_path) as tx:
                why = creation.busy(tx, target)
            if why:
                return await replies.private(interaction, str(why))
            if talent:  # the XP log's own Talent list (a form cannot carry a button)
                return await picker.show(interaction, target, spot=picker.Spot(place))
            await sheets.edit(interaction, target, xp_sheet.FORM, place=place)

        @announcer.command(name="requests", description="Review or withdraw your oldest waiting talent request or choose one.")
        @app_commands.describe(request="Request number from your receipt.")
        async def requests_waiting(self, interaction, request: PositiveID = None):
            try:
                await show_request(interaction, request)
            except CharacterError as exc:
                await replies.reply_error(interaction, exc, db_path)

    return Experience()


def _topic(key, heading, body, when=""):
    return Topic(key, heading, (Page(body),), when)


# /help's topics in menu order (engine/discord/help.py): a campaign table (this place has a campaign, or the asker plays
# in one) reads the campaign's Fate, cards, talents and XP; GM tools are for GMs and assistants of any active campaign.
# The table reminders come from the private content file, read when a page is drawn: start-up checks help before the
# content is loaded.
TOPICS = (
    *(_topic(key, f"help_{key}", f"help_{key}_text") for key in ("sheets", "creation", "tests", "opposed")),
    _topic("fate", "help_fate", "help_fate_text", "!campaign"),
    _topic("fatec", "help_fate", "camp_fate_text", "campaign"),
    Topic("wounds", "help_wounds", (Page("help_wounds_text"), Page("help_wounds_more_text", params=lambda: {
        "care": "\n" + render("care_help") if content().care else ""}))),
    _topic("gear", "help_gear", "help_gear_text"),
    _topic("attacks", "help_attacks", "help_attacks_text"),
    Topic("byhand", "help_byhand", (Page("help_byhand_text"), Page("help_byhand_more_text")), "!campaign"),
    Topic("byhandc", "help_byhand", (Page("help_byhand_text"), Page("camp_byhand_text")), "campaign"),
    _topic("talents", "help_talents", "help_talents_text", "!campaign"),
    _topic("talentsc", "help_talents", "camp_talents_text", "campaign"),
    Topic("xp", "help_xp", (Page("help_xp_text", params=help_situation.rewards), Page("help_xp_more_text")), "!campaign"),
    Topic("xpc", "help_xp", (Page("camp_xp_text", params=help_situation.rewards), Page("camp_xp_more_text")), "campaign"),
    _topic("players", "camp_players", "camp_players_text"),
    Topic("gm", "camp_help", (Page("camp_help_text"), Page("camp_help_more_text")), "gm"),
    _topic("standing", "help_standing", "help_standing_text"),
    _topic("standinggm", "help_standing_gm", "help_standing_gm_text", "gm"),
    Topic("reminders", "help_reminders", (Page("help_reminders_text", params=help_situation.reminders, lines="reminders"),)),
    _topic("corruption", "help_corr", "help_corr_text"),
)


def _start(tx, asker) -> Start:
    """The starting card for this asker here, the most useful first, and one line for the next one (if any)."""
    s = help_situation.read(tx, asker.user, asker.channel)
    names = {k: escape_markdown(v) for k, v in (("campaign", s.campaign), ("playing", s.playing),
                                                 ("draft", s.draft), ("ready", s.ready)) if v}
    gm = s.runs_here or (s.campaign is None and s.runs_any)
    cards = [*((("im_start_gm", {}),) if gm else ()),
             *((("im_start_play", {"name": names["playing"], "campaign": names["campaign"],
                                   "number": s.playing_id}),) if s.playing else ()),
             *((("im_start_draft", {"name": names["draft"], "number": s.draft_id}),) if s.draft else ())]
    if not s.playing and not s.runs_here:
        if s.ready:
            params = {"name": names["ready"], "number": s.ready_id}
            cards.append(("im_start_join", dict(params, campaign=names["campaign"])) if s.campaign
                         else ("im_start_ready", params))
        elif s.blocked:
            cards.append(("im_start_blocked", {"campaign": names["campaign"]}))
    also = [("im_also" + key[len("im_start"):], params) for key, params in cards[1:]]
    if s.runs_any and not gm:
        also.append(("im_also_gm", {}))
    card, params = cards[0] if cards else ("im_start_new", {})
    if s.influence:
        also.insert(0, ("infl_gm_help" if s.runs_here else "infl_player_help", {}))
    flags = frozenset({"gm"} if s.runs_any else ()) | frozenset({"campaign"} if s.in_campaigns else ())
    return Start(card, params, *(also[0] if also else ("", {})), flags=flags)


def guide():
    """/help (engine/discord/help.py): a starting card for the asker's situation here, and the topics."""
    return Help("help_command", "im_title", 0x936C32, _start, TOPICS)
