"""Patient choices reuse the roll confirmation. A week starts from the selected injury."""
from functools import partial

import discord

from engine.discord import confirm, replies, rolls, sheet_command
from engine.discord.channels import at_channel
from engine.storage.connection import get_conn
from engine.table import audience, prompts
from engine.text.i18n import render
from eotebot import cards, checks, healing, sheet, sheet_rows
from eotebot.campaigns import check_table, Roster
from eotebot.content import content


def words():
    from apps.eote_bot.combat import word
    data = content()
    return {k: word(data.skills[data.recovery[k]]) if data.recovery else render("recovery_missing")
            for k in ("ready", "unsure", "compose", "focus", "care", "repair", "rest")}


@at_channel(0)
async def patients(it, current: str):
    skill = checks.skill_key(getattr(it.namespace, "subject", None))
    with get_conn(it.client.db_path) as tx:
        table = check_table(tx, it.channel_id, it.user.id)
        gm = table.get("role") in audience.gm_roles()
        care = healing.medical(skill)
        if not gm and not care:
            return []
        if not table.get("role"):
            return sheet_command.sheet_choices(cards.actors(tx, {}, it.user.id), str(current or ""))
        cid = table["cid"]
        roster = Roster(tx)
        rows = [(p.character_id, roster.sheet_name(p.character_id)) for p in roster.active_participants(cid)]
        if gm:
            rows.extend((n, name) for n, name in cards.listed(tx, cid)
                        if not care or sheet.sheet(tx, n)["variant"] != "minion")
    return sheet_command.sheet_choices(rows, str(current or ""))


async def weekly(it, *, character, place, revision, row):
    if not content().recovery:
        return await replies.private(it, render("recovery_missing"))
    with get_conn(it.client.db_path) as tx:
        table = check_table(tx, it.channel_id, it.user.id)
        current = sheet.sheet(tx, character)
    if current["revision"] != revision or current["owner"] != str(it.user.id):
        return await replies.private(it, render("rest_choose"))
    options = dict(table, purpose="week", treat=row.id)
    await rolls.start(it, content().recovery["rest"], options, character=character)


def preview(it, view, saved, parts):
    options = saved["options"]
    week = options.get("purpose") == "week"
    if not week and not options.get("care"):
        return
    n = saved["character"] if week else options["target"]
    with get_conn(it.client.db_path) as tx:
        items = sheet_rows.rows(tx, n, "injuries")
    key = "bonus_injury" if week else "treat"
    rows = [(i, item) for i, item in items.items() if item["severity"] and (not week or i != options["treat"])]
    if week and not rows:
        return

    async def revise(interaction, **values):
        button = view.button
        if not await confirm.prompt_answers(interaction, button):
            return
        asked = prompts.recall(interaction.client.db_path, button)
        if not asked or asked.status != "open":
            return await confirm.report_end(interaction, button)
        await rolls.start(interaction, saved["subject"], dict(options, **values), character=saved["character"],
                          replacing=button)

    if not week:
        bare = options.get("bare", False)
        toggle = discord.ui.Button(label=render("care_equipped" if bare else "care_bare"))
        toggle.callback = partial(revise, bare=not bare)
        view.add_item(toggle)

    page = min(options.get("care_page", 0), max(0, len(rows) - 1) // 24)
    selected = options.get(key)
    menu = discord.ui.Select(placeholder=render("rest_bonus" if week else "care_treat"), row=1)
    menu.add_option(label=render("rest_skip" if week else "care_tracks"), value="0", default=not selected)
    for index, (i, item) in enumerate(rows[24*page:24*page+24], 1 + 24*page):
        label = f'{index}. {item["label"]} · {item["severity"] or "—"}'
        menu.add_option(label=label[:100], value=str(i), default=i == selected)

    async def pick(interaction):
        await revise(interaction, **{key: int(menu.values[0]) or None})

    menu.callback = pick
    view.add_item(menu)
    for delta, caption in ((-1, "sheets_previous"), (1, "sheets_next")):
        if 0 <= (page + delta) * 24 < len(rows):
            button = discord.ui.Button(label=render(caption), row=2)
            button.callback = partial(revise, care_page=page + delta)
            view.add_item(button)
