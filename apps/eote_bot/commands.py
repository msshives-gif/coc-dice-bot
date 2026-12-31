"""Discord supplies slash options. Shared screens handle edits, questions and history."""
from discord import app_commands

from apps.eote_bot import advancement, checks, combat, recovery
from engine.discord import replies, roll_options, rolls, sheet_command as entry
from engine.discord.help import Help, Page, Topic, campaign_start
from engine.storage.connection import get_conn
from engine.text.i18n import render
from eotebot.campaigns import check_table, has_draft
from eotebot.content import content
from eotebot import cards, fear
from eotebot.dice import LIMIT, adjustment_list, die_list


Sheet = app_commands.Range[int, 1]
Short = app_commands.Range[str, 1, 60]


def guide():
    def start(tx, asker):
        return campaign_start(tx, asker, gm="help_gm_start", player="help_player_start", draft="help_draft",
                              default="help_start", has_draft=has_draft)

    def kinds():
        labels = content().labels
        return dict(kinds=die_list(labels), example=labels[content().roles["force"]], limit=LIMIT)

    return Help("help_command", "eote_title", 0x254963, start,
                (Topic("checks", "help_checks", (Page("help_options", params=lambda: dict(words=adjustment_list(), limit=LIMIT)), Page("help_pool", params=kinds))),
                 Topic("manual", "help_manual", (Page("help_table"),)),
                 Topic("players", "help_players", (Page("help_play"),), pings=True, giving=True),
                 Topic("gm", "help_gm", (Page("help_manage"),), pings=True),
                 Topic("destiny", "dest_title", (Page("help_spending"),)),
                 Topic("together", "help_together", (Page("help_checks_together", params=fear.words),)),
                 Topic("pdf", "pdf_title", (Page("pdf_help"), Page("pdf_import_help"))),
                 Topic("utilities", "utility_title", (Page("numbered_help"),)),
                 Topic("fights", "fight_help", (Page("fight_play", params=combat.play),
                                                 Page("fight_prepare", params=combat.play),
                                                 Page("fight_words", params=combat.words))),
                 Topic("recovery", "care_help", (Page("care_guide", params=recovery.words),)),
                 Topic("progress", "progress_title", (Page("progress_help", params=advancement.tips),))))


async def subjects(it, current: str):
    if getattr(it.namespace, "pool", None):
        return []
    if (choices := checks.fear_skills(it, current)) is not None:
        return choices
    sheet = entry.selected_sheet(it, getattr(it.namespace, "sheet", None) or None)
    if sheet:
        with get_conn(it.client.db_path) as tx:
            if cid := cards.campaign(tx, sheet):
                table = check_table(tx, it.channel_id, it.user.id)
                if table.get("cid") != cid or not cards.manager(tx, sheet, it.user.id):
                    return []
                from eotebot import rolls as game_rolls
                items = game_rolls.suggest_subjects(tx, current, None, "private", sheet, None, "check")
                return [app_commands.Choice(name=f"{r.label} · {r.shown}", value=r.key) for r in items[:25]]
    return (await roll_options.suggestions(it, current, sheet))[:25]


async def sheets(it, current: str):
    return await entry.owned_choices(it, current)


def step_editor(it, link):
    from engine.discord import sheets, sheet_viewer
    from eotebot.creation_later import SECTIONS

    key = SECTIONS[link.target.detail.key]
    return sheets.draw(it, link.at.character, "rows", place=sheet_viewer.Place("", key))


def register(bot):
    from engine.discord import sections
    from apps.eote_bot import encounters, spending  # register the stored confirmations before a restart press
    sections.link("raise_stat", advancement.raise_stat)
    sections.link("specialise", advancement.specialise)
    sections.link("talent", advancement.talent)
    sections.link("tree_buy", advancement.tree_buy)
    sections.link("owned", advancement.owned)
    sections.link("place", advancement.placement)
    sections.link("weekly", recovery.weekly)
    combat.register(bot)
    rolls.register_history(bot, render("cmd_history"), render("opt_number"),
                           pending=(render("fight_filter"), combat.pending))

    @app_commands.autocomplete(sheet=sheets)
    @app_commands.describe(sheet=render("opt_sheet"), name=render("opt_name"))
    async def typed(interaction, sheet: Sheet = None, name: str = None):
        if sheet is not None and name is not None and entry.owned(interaction, sheet):
            with get_conn(interaction.client.db_path) as tx:
                card = cards.campaign(tx, sheet)
            if card:
                # As on /cast card, no collection cap for made records.
                from engine.discord import sheets as editor
                return await editor.copy(interaction, sheet, name, limit=None)
        return await entry.typed_sheet(interaction, sheet, name, "eote")

    @app_commands.autocomplete(sheet=sheets)
    @app_commands.describe(sheet=render("opt_sheet"), name=render("opt_name"), guided=render("build_option"),
                           open_build=render("build_open"))
    async def sheet_command(interaction, sheet: Sheet = None, name: str = None, guided: bool = False,
                            open_build: bool = False):
        if not guided and not open_build:
            return await typed(interaction, sheet, name)
        return await entry.guided_sheet(interaction, sheet, name, guided, "eote", usage="build_usage",
                                        open_build=open_build)

    bot.tree.command(name="sheet", description=render("cmd_sheet"))(sheet_command if content().creation else typed)

    @bot.tree.command(name="test", description=render("cmd_test"))
    @app_commands.describe(subject=render("opt_subject"), sheet=render("opt_sheet"),
                           against=render("opt_against"), helper=render("opt_helper"),
                           **{item.key: item.label for item in rolls.options()})
    @app_commands.autocomplete(sheet=combat.actors, subject=subjects, against=checks.against_choices, helper=checks.helpers)
    @app_commands.autocomplete(difficulty=checks.levels, target=recovery.patients)
    @app_commands.describe(target=render("care_target"))
    async def test(interaction, subject: Short, sheet: Sheet = None, difficulty: str = None,
                   adjustments: str = None, reason: Short = None, pool: str = None, destiny: bool = False, target: Sheet = None,
                   against: str = None, helper: Sheet = None):
        from eotebot import checks as subjects_rules, healing
        patient = target and pool is None and healing.medical(subjects_rules.skill_key(subject))
        if patient and difficulty is not None:
            return await replies.private(interaction, render("care_level"))
        if patient and against is not None:
            return await replies.private(interaction, render("care_against"))
        selected = await checks.selection(interaction, against, difficulty, pool, target, helper)
        if selected is None:
            return
        contest, terms = selected
        if pool is not None:
            if sheet is not None:
                return await replies.private(interaction, render("roll_conflict"))
        else:
            missing = "roll_sheet" if difficulty is not None or against is not None else "roll_missing"
            sheet = await combat.actor(interaction, sheet, missing)
            if sheet is None:
                return
        options = dict(difficulty=difficulty, adjustments=adjustments,
                       reason=reason, pool=pool)
        if destiny:
            options["destiny"] = True
        if target:
            options["target"] = target
            if patient:
                options["care"] = True
        with get_conn(interaction.client.db_path) as tx:
            table = check_table(tx, interaction.channel_id, interaction.user.id)
        options.update(table, **terms)
        campaign = table["cid"] if pool is not None and table.get("role") else None
        return await rolls.start(interaction, subject, options, character=sheet, campaign=campaign, contest=contest)

    @bot.tree.command(name="answer", description=render("cmd_answer"))
    @app_commands.describe(contest=render("opt_contest"), subject=render("opt_subject"), sheet=render("opt_sheet"),
                           adjustments=render("opt_adjustments"), reason=render("opt_reason"),
                           destiny=render("opt_destiny"), helper=render("opt_helper"))
    @app_commands.autocomplete(contest=checks.invitations, sheet=sheets, subject=subjects, helper=checks.helpers)
    async def answer(interaction, contest: Sheet, subject: Short, sheet: Sheet = None, adjustments: str = None,
                     reason: Short = None, destiny: bool = False, helper: Sheet = None):
        return await checks.answer(interaction, contest, subject, sheet, adjustments, reason, destiny, helper)
