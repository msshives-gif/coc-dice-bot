"""Old draft addresses carried between the two cross_version workers.

Random suffixes carry no verb. One example per distinct address and form
route, with a fixed destination or result, independent of the new renderer.
"""
import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from replay import replay as D
from proof import game_coc
from cocbot.characters import age
from cocbot.mechanics import generation
from engine.storage import questions
from engine.text import i18n
from engine.config import GAME
from cocbot.campaigns.waiting import PRIVATE_SOURCES


def fresh_rows(kind, raw):
    """How many sheet.step rows this tree asks when an old press reopens the screen (not a stored question)."""
    if raw.startswith("question:"):
        return 0
    if kind in ("age", "age apply"):
        return int("sheet.age" not in PRIVATE_SOURCES)      # before cut 29.7 every Age draw asked one
    if kind == "values" and raw.startswith("screen:jstep:"):
        return int(D.PHONE)
    return int(kind.startswith("package") and "sheet.package" not in PRIVATE_SOURCES)


def dice():
    return game_coc.randomness(SimpleNamespace(generation=generation, age=age, game_dice=D.game_dice,
                                              pulp_views=D.bot_module("pulp_creation_views")))


FINDER = not Path("apps/discord_bot/creation/archetype_points_views.py").exists()
ONE_PRESS = Path("apps/discord_bot/recovery/private_buttons.py").is_file()
# The worker imports the receiving checkout. A released reader ignores even a
# newer form's field captions and uses its original retry direction.
LABELLED = False
if ONE_PRESS:
    from engine.discord import form_drafts
    LABELLED = hasattr(form_drafts, "field_label")
LEAD = "This screen timed out or the bot restarted. Nothing was saved by this press."
OWNER = "Ask the owner to check /character edit. If archived, the owner can use /character restore."
OPENERS = {
    "talent form": "Mental talents… → Lore → Take", "search": "Search", "mixed": "Fill in choices",
    "group search": "Search", "interest search": "Search", "group name": "Type another…",
    "second family": "Type another…", "interest name": "Type another…", "age": "Change age",
    "edit one": "Edit one skill… → Accounting", "points edit": "Type occupation points", "box": "Type occupation points",
}
NAME_FORMS = {"group name": "Pilot", "second family": "Lore", "interest name": "Survival"}
RETURNED = {*OPENERS, "sheet.characteristics", "open form", "editor pages", "catalogue", "start"}
START = ("Morgan", "Surveyor", "30", "Boston", "Leeds")


# Address kind and detail, visible action (button or menu), then distinguishing text.
# The points inputs lose their preview and all return to the same saved overview.
OVERVIEW = ("allocation", "", "Edit one skill…", "Occupation skills", "0 of 300", "Accounting 5", "Credit Rating 0")
BROWSE = ("occupation", "", "Search", "Occupation", "Find an occupation")
BACK_VALUES = "Back to Characteristics" if D.PHONE else "Back to the sheet"
EDITOR = ("Bio", "Draft", "age 30", "from Leeds", "Characteristics")
SCREENS = {
    "archetype": ("archetype", "", "Choose an archetype…", "Archetype", "No archetype chosen yet"),
    "preview": ("archetype", "beefcake", "Take Beefcake (core STR)", "Beefcake", "Core characteristic", "STR"),
    "talents": ("talents", "", "Roll randomly (0 left)", "Talents", "2 talents at creation"),
    "talents second": ("talents", "", "Miscellaneous talents…", "Talents", "2 talents at creation"),
    "talent form": ("talents", "", "Roll randomly (1 left)", "Talents", "Lore", "2 talents at creation"),
    "campaign": ("campaign", "", "Make this investigator for…", "Campaign", "Now: no campaign"),
    "options": ("options", "", "Talents at creation: 2", "Pulp options", "double hit points", "24"),
    "occupation": BROWSE,
    "search": BROWSE,
    "list": BROWSE,         # the menu of a search's results itself
    "range": BROWSE,        # the letter-range menu
    "page": BROWSE,         # the ▶ of a long search's results
    "card": ("occupation", "1", "Take Accountant", "Accountant", "300 (EDU×4)", "Credit Rating 30–70"),
    "typed card": ("occupation", "Accountant", "Take Accountant", "Accountant", "300 (EDU×4)", "Credit Rating 30–70"),
    "choices": ("choices", "", "Choose: any 2 other skills", "Skill choices", "Accountant", "0/2 choices made"),
    "mixed": ("choices", "", "Fill in choices", "Skill choices", "Antiquarian", "0/4 choices made"),
    "group": ("choices", r"0\.", "All groups", "Accountant", "Group 1/1: any 2 other skills", "Choose a category below"),
    "group search": ("choices", r"0\.", "Search", "Accountant", "Group 1/1: any 2 other skills", "Choose a category below"),
    "other skill": OVERVIEW,
    "interest search": OVERVIEW,
    "group name": ("choices", r"0\.", "All groups", "Accountant", "Group 1/1: any 2 other skills", "Choose a category below"),
    "second family": ("choices", r"1\.(knowledge)?", "All groups", "Doctor", "Group 2/2: any 2 other skills"),
    "interest name": OVERVIEW,
    "category": ("choices", r"0\.social", "All categories", "Accountant", "Group 1/1", "Category: Social (7)"),
    "allocation": OVERVIEW,
    "edit one": OVERVIEW,
    "remove skill": ("allocation", "interest", "Add skill", "Your personal interest skills",
                     "Climb: 20 interest → 40", "20 of 160"),
    "points": OVERVIEW,
    "points command": OVERVIEW,
    "points edit": OVERVIEW,
    "box": OVERVIEW,
    "interest": ("allocation", "interest", "Add skill", "Your personal interest skills", "0 of 160"),
    "archetype points": ("allocation", "archetype", "Spend on this page", "Archetype skills, page 1/2",
                         "Beefcake", "Climb 20"),
    "review": ("review", "", "Finish creation", "Review", "Accountant", "0 of 300", "0 of 160"),
    "half": ("arrange", "", "Pick two characteristics to trade places", "Rearrange rolls", "DEX 70", "APP 50"),
    "swap": ("arrange", r"\d+\.6055655070705570", "Save", "Rearrange rolls", "DEX 50", "APP 70", "Not saved yet"),
    "revert": ("arrange", r"\d+\.6055507065705570", "As rolled", "Rearrange rolls", "SIZ 50", "APP 65"),
    "leave": ("arrange", "leave", *EDITOR),
    "undo": ("arrange", "undo", *EDITOR),
    "withdraw": ("arrange", r"w\d+", "Withdraw request", "Waiting for the Keeper", "STR 55, CON 60, SIZ 45"),
    "age": ("age", "", "Change age", "Age 30", "EDU", "75"),
    "package detail": ("allocation", "package", "Take an experience package…", "Experience package", "0 of 300"),
}
# Stored kind, step, visible action, claim and saved value.
QUESTIONS = {
    "split": ("sheet.age", "age", "Save these", "ag_saved", "char_str", 58),
    "roll now": ("sheet.step", "archetype", "Roll characteristics", "roll", "char_str", 85),
    "roll overwrite": ("sheet.step", "archetype", "Roll characteristics", None, "char_str", 85),
    "roll moved": ("sheet.step", "archetype", "Roll characteristics", None, "char_app", 75),
    "package": ("sheet.step", "allocation", "Take an experience package…", "medical", "experience_package", "medical"),
    "unspent": ("sheet.step", "review", "Confirm: finish and lose 145 points", "finish", "status", "ready"),
    "finish free": ("sheet.step", "review", "Finish creation", "finish", "status", "ready"),
    "finish cancel": ("sheet.step", "review", "Cancel", "cancel", "status", "draft"),
    "method": ("sheet.method", None, "Save these", "save", "char_str", 60),
    "method invalid": ("sheet.method", None, "Change them", None, None, None),
    "method leave": ("sheet.method", None, BACK_VALUES, None, None, None),
    "method replaced": ("sheet.method", None, "Save these", "save", "char_str", 60),
    "switch": ("sheet.ruleset", None, "Switch to Pulp Cthulhu", "switch", "ruleset", "pulp"),
    "switch back": ("sheet.ruleset", None, "Switch to Call of Cthulhu 7e", "switch", "ruleset", "coc7e"),
    "switch cancelled": ("sheet.ruleset", None, "Switch to Pulp Cthulhu", "switch", "ruleset", "pulp"),
    "bio undo": ("sheet.undo_age", None, "Undo and change the age", "age", "age", 25),
    # Cut 29.7: the Age step stores only pending terms (sheet.age); Keep on the Bio form closes its question.
    "undo confirm": ("sheet.age", "age", "Undo: confirm", "ag_undone", "char_str", 60),
    "age apply": ("sheet.step", "age", "Apply", "ag_saved", "char_edu", 78),
    "bio keep": ("sheet.undo_age", None, "Keep the age", "cancel", "age", 45),
}
# A decision a later version stores under its own kind: an older one is still answered under the earlier kind.
FAMILIES = {"sheet.age": ("sheet.step", "sheet.age")}
OLD = ("sheet.roll", "sheet.finish", "sheet.skill", "sheet.resources", "sheet.characteristics")
ROWS = {"row Gear": 3006, "row Treasured": 8059, "row Weapons": 4897, "row Talents": 5338}
# Update 30: Review on its second page of hand-entered values, and a step a Fix opened with its way back.
PLACES = ("review values", "fixing step", "points fixing")
PHONE_POSTS = ("picker", "values", "roll question")
OTHER = (*OLD, *ROWS, *PHONE_POSTS, "start", "open card", "open form", "approve", "refuse", "editor pages", "sections", "catalogue",
         "basic confirm", "basic cancel", "package spent", "package discard", "package name", "package naming", *PLACES)
CASES = tuple("draft " + k for k in (*SCREENS, *QUESTIONS, *OTHER))


def sequences():
    for case in CASES:
        yield case, case[6:] not in ("archetype", "preview", "roll now", "roll overwrite", "roll moved", "switch back",
                                    "talents", "talents second", "talent form", "options", "archetype points",
                                    "package", *OLD, *ROWS, "sections", "catalogue", "editor pages"), False


async def lore_form(g, page):
    # Replace the fixture's previous physical picks. Take needs a changed selection.
    cleared = await g.press(page, 0, value=())
    lore = await g.press(cleared, 1, value=D.ticked(cleared, 1, "Lore"))
    g.pending_talent = lore.has("take_button")
    if g.pending_talent:
        lore = await g.press(lore, "take_button")
    return await g.press(lore, D.emoji(lore, "✏️"))


async def prepare(g, kind):
    kind = kind[6:]
    if kind in OLD:
        g.r = SimpleNamespace(i18n=i18n)
        post = await g.act(D.P, "legacy", lambda it: game_coc.Mixin.legacy_prompt(g, it, kind, False))
        return g.mark(post, 0 if kind in game_coc.OLD_EDITOR_QUESTIONS else "form")
    if kind in PHONE_POSTS:
        await g.cmd("character unselect")
        await g.cmd("character unselect", True)
        page = await g.submit(await D.new_sheet(g, "free"), **D.BIO)
        if kind == "picker":
            await g.submit(await D.new_sheet(g, "free"), **dict(D.BIO, name_input="Robin"))
            return g.mark(await g.cmd("character edit"), "pick" if D.PHONE else "bio_button")
        key = "edit_select" if D.PHONE else "chars1_button"
        return g.mark(await D.characteristics(g, page), "roll_button" if kind == "roll question" else key)
    if kind == "row Treasured" and D.PHONE:
        page = await D.rest_page(g, await g.edit(), "people")
        assert any(o.value == "backstory:possessions" for o in page.get("edit_select")[2].options)
        return g.mark(page, "edit_select")
    if kind in ROWS:
        kind = kind[4:]
        story = await g.press(await g.cmd("character view", g.name[D.P], False), 2)
        key = action(story, "Gear") if kind == "Gear" else "~" + kind
        g.mark(story, key)
        if kind == "Gear":
            g.targets["~Gear"] = g.targets.pop(key)
        section = await g.press(story, key)
        return g.mark(section, "~Back")
    if kind == "editor pages":
        for n, stage in enumerate(("", "people", "portrait")):
            page = await D.rest_page(g, await g.edit(), stage) if n else await g.edit()
            key = ("edit_select" if D.PHONE else 3) if n else "bio_button"
            value = (None, "backstory:people", "look")[n] if D.PHONE else None
            g.mark(page, key)
            g.targets[f"tab{n}"] = g.targets.pop(key)
            g.mark(await g.press(page, key, value=value), "form")
            g.targets[f"form{n}"] = g.targets.pop("form")
        return
    if kind == "sections":
        chosen = await g.option(await D.rest_page(g, await g.edit(), "add"), 0)
        g.mark(chosen, "~Edit")
        return g.mark(await g.press(chosen, "~Edit"), "form")
    if kind == "catalogue":
        listing = await D.rest_page(g, await g.edit(), "list")
        g.mark(listing, "~Search")
        g.mark(await g.press(listing, "~Search"), "form")
        return g.mark(await g.option(listing, 0, 11), "~Add to sheet")
    if kind in ("approve", "refuse", "withdraw"):
        D.CampaignService(g.db).set_rules(D.K, g.cid, skill_cap=0)  # same fixture on either side of the upgrade
        form = await g.cmd("character create", D.play.choice("coc7e"), str(g.cid))
        page = await g.submit(form, **D.BIO)
        rolls = (3, 3, 3, 4, 4, 4, 2, 3, 6, 5, 5, 2, 2, 2, 4, 4, 3, 3, 4, 3, 4, 3, 3, 3)
        page = await g.press(await D.characteristics(g, page), "roll_button", feed=rolls)
        card = await g.press(page, "arrange_button")
        tried = await g.press(card, "pick", value=("STR", "SIZ"))
        asked = await g.press(tried, "approval_button")
        return g.mark(asked, kind+"_button", D.P if kind == "withdraw" else D.K)
    if kind.startswith("open "):
        g.ch = D.rs.LOUNGE
        form = await g.cmd("character create", D.play.choice("coc7e"), "none", True)
        card = await g.submit(form, **D.BIO)
        if kind == "open card":
            return g.mark(card, "bio_button", D.E)
        return g.mark(await g.press(card, "bio_button"), "form")
    if kind in ("unspent", "finish free", "finish cancel"):
        method, occurrence = ("manual", 1) if kind == "finish free" else ("point_buy", 2)
        page, key, *_ = await D.pause_sheet(g, D.wizard, ("free", method, "review"), "finish_btn", occurrence)
        if kind == "finish cancel" and page.has("~Cancel"):
            key = action(page, "Cancel")
        return g.mark(page, key)
    form = await D.new_sheet(g, "free")
    if kind == "start":
        return g.mark(form, "form")
    page = await g.submit(form, **D.BIO)
    if kind == "archetype":
        return g.mark(page, "arch_select")
    if kind in ("preview", "roll now", "roll overwrite", "roll moved"):
        page = await g.press(page, action(page, "Choose an archetype…"), value="beefcake")
        if kind == "preview":
            return g.mark(page, "core_buttons.0")
        page = await g.press(page, "~Take Beefcake (core STR)")
        if kind in ("roll overwrite", "roll moved"):
            sheet = await g.press(page, action(page, "Go to another step…"), value="sheet")
            values = dict(STR="80", APP="50") if kind == "roll moved" else dict(CON="35")
            sheet = await g.submit(await D.edit_form(g, sheet, "chars1"), **values)
            if D.PHONE:
                sheet = await g.press(sheet, "step_menu", value="sheet")
            page = await g.press(sheet, "~Archetype")
            if kind == "roll moved":
                card = await g.press(page, action(page, "Choose an archetype…"), value="adventurer")
                page = await g.press(card, "~Adventurer with core DEX")
        return g.mark(page, "~Roll characteristics")
    if kind.startswith("switch"):
        if kind == "switch back":
            sheet = await D.numbers(g, page, "manual")
            options = await g.press(sheet, "~Pulp options")
            warning = await g.press(options, "~Switch to Call of Cthulhu 7e")
            # Both choices on the same quote, exercised on separate copies of the database.
            g.mark(warning, "~Cancel")
            return g.mark(warning, "~Switch to Call of Cthulhu 7e")
        warning = await g.press(page, "~Rules")
        g.mark(warning, "~Switch to Pulp Cthulhu")
        if kind == "switch cancelled":
            before = state(g)
            mid, cid, _ = g.targets["~Switch to Pulp Cthulhu"]
            # Queue the switch as the client saw it, before Cancel edits this card in place.
            g.queued[mid] = g.messages[mid].save()
            other = await g.dead(warning, "~Cancel", D.P, True)
            if ONE_PRESS:
                cancelled(g, kind, mid, D.bare_id(cid), other, before)
            else:
                await g.press(other, "~Cancel")
            assert draft(g)["ruleset"] == "coc7e"
        return warning
    if kind.startswith("method"):
        text = D.BUY[:-2] + "90" if kind == "method invalid" else D.BUY
        preview = await g.form(await D.characteristics(g, page), "point_buy_button", box=text)
        if kind == "method replaced":
            save = action(preview, "Save these")
            g.mark(preview, save)
            copy = await g.dead(preview, save, D.P, True)
            edit = await g.press(copy, action(copy, "Change them"))
            replacement = await g.submit(edit, box="55 60 65 50 40 70 50 70")
            leave = await g.press(replacement, action(replacement, BACK_VALUES))
            return await g.press(leave, action(leave, "Discard changes"))
        if kind == "method leave":
            leave = await g.press(preview, action(preview, BACK_VALUES))
            return g.mark(leave, action(leave, "Discard changes"))
        return g.mark(preview, action(preview, "Change them" if kind == "method invalid" else "Save these"))
    if kind in ("half", "swap", "undo", "leave", "revert"):
        rolled = await g.press(await D.characteristics(g, page), "roll_button", feed=D.ROLLS)
        card = await g.press(rolled, "arrange_button")
        if kind == "half":
            return g.mark(await g.press(card, "pick", value="DEX"), "pick")
        swap = await g.press(card, "pick", value=("SIZ" if kind == "revert" else "DEX", "APP"))
        if kind == "leave":
            return g.mark(await g.press(swap, "back_button"), "discard_button")
        if kind == "undo":
            reset = await g.press(swap, "reset_button")
            return g.mark(reset, "pick" if FINDER else "undo_button")
        if kind == "revert":
            return g.mark(swap, "reset_button" if FINDER else "revert_button")
        return g.mark(swap, "save_button")
    page = await D.numbers(g, page, "manual")
    if kind == "review values":
        # More than twelve values typed before the occupation: the game's own skills, as its data lists them.
        from cocbot.db.repo_skill_defs import skill_names
        from cocbot.occupations.choices import load_manual_values
        names = skill_names(g.db, "en")
        for key in sorted(names):
            if key not in ("credit_rating", "cthulhu_mythos") and "(" not in names[key] and names[key].isascii():
                await g.cmd("character skill", names[key], 71, D.HERO)
                if len(load_manual_values(g.db, draft(g)["investigator_id"])) == 13:
                    break
        assert len(load_manual_values(g.db, draft(g)["investigator_id"])) == 13
        await D.occupation(g, page)
        review = await g.press(await g.edit(D.HERO), "finish_button")
        if ">" in [o.value for o in review.get("reconcile_select")[2].options]:     # a version with pages
            review = await g.press(review, "reconcile_select", value=">")
        return g.mark(review, "step_menu" if D.PHONE else "~Sheet")
    if kind == "fixing step":
        await D.occupation(g, page)
        review = await g.press(await g.edit(D.HERO), "finish_button")
        return g.mark(await g.press(review, "fix_buttons.0"), "picker_buttons.0")
    if kind == "points fixing":         # a points preview on the Skill points a Review Fix opened
        await D.accountant(g, page)
        review = await g.press(await g.edit(D.HERO), "finish_button")
        points = await g.press(review, "fix_buttons.0")
        preview = await g.submit(await g.press(points, "box_buttons.occupation"), box="Credit Rating: 35")
        return g.mark(preview, action(preview, "Save"))
    if kind.startswith("basic "):
        return g.mark(await g.press(page, "finish_button"), int(kind == "basic cancel"))
    if kind == "options":
        return g.mark(await g.press(page, "pulp_options_button"), "switch_button")
    if kind == "campaign":
        return g.mark(await g.press(page, "campaign_button"), "campaign_select")
    if kind == "talents":
        return g.mark(await g.press(page, "talents_button"), 0)
    if kind == "talents second":
        first = await g.press(page, "talents_button")
        return g.mark(await g.press(first, "later_button"), "earlier_button")
    if kind == "talent form":
        return g.mark(await lore_form(g, await g.press(page, "talents_button")), "form")
    if kind == "typed card":
        return g.mark(await g.cmd("character occupation", "Accountant", D.HERO), "take_button")
    if kind in ("age", "split", "bio undo", "bio keep", "undo confirm", "age apply", "occupation", "search", "list",
                "card", "range", "page"):
        age_page = await g.press(page, "creation_button")
        if kind == "age":
            return g.mark(await g.press(age_page, "age_buttons.ag_btn_age"), "form")
        if kind == "age apply":
            return g.mark(age_page, "age_buttons.ag_btn_apply")
        if kind in ("split", "bio undo", "bio keep", "undo confirm"):
            age_page = await g.form(age_page, "age_buttons.ag_btn_age", age_input="45")
            split = await g.form(age_page, "age_buttons.ag_btn_split", STR="2", CON="2", DEX="1")
            if kind == "split":
                return g.mark(split, "age_buttons.ag_btn_save")
            applied = await g.press(split, "age_buttons.ag_btn_save", feed=(99, 3, 10))
            if kind == "undo confirm":
                return g.mark(await g.press(applied, "age_buttons.ag_btn_undo"), "age_buttons.ag_btn_undo_confirm")
            return g.mark(await g.form(await g.edit(D.HERO), "bio_button", age_input="25"), int(kind == "bio keep"))
        aged = await g.press(age_page, "age_buttons.ag_btn_apply", feed=(10,))
        jobs = await g.press(aged, "age_buttons.ag_btn_next")
        if kind == "occupation":
            return g.mark(jobs, "search_button")
        if kind == "range":
            return g.mark(jobs, "browse_select")
        search = await g.press(jobs, "search_button")
        if kind == "search":
            return g.mark(search, "form")
        if kind == "list":
            return g.mark(await g.submit(search, query_input="a"), "sel")
        if kind == "page":
            return g.mark(await g.submit(search, query_input="a"), "~\u25b6")
        return g.mark(await g.submit(search, query_input="Accountant"), "take_button")
    if kind == "second family":
        choices = await D.occupation(g, page, "Doctor")
        first = await g.press(choices, "panels_button")
        group = await g.press(first, "~Group ▶")
        knowledge = await g.press(group, "category_select", value="knowledge")
        language = await g.press(knowledge, "skill_select", value=("language_foreign", "lore"))
        lore = await g.form(language, "type_button", name_input="Arabic")
        return g.mark(await g.press(lore, "type_button"), "form")
    if kind in ("choices", "group", "group search", "group name", "category", "mixed"):
        choices = await D.occupation(g, page, "Antiquarian" if kind == "mixed" else "Accountant")
        if kind == "choices":
            return g.mark(choices, "picker_buttons.0")
        if kind == "mixed":
            return g.mark(await g.press(choices, "form_buttons.0"), "form")
        group = await g.press(choices, "picker_buttons.0")
        if kind == "group name":
            found = await g.form(group, D.emoji(group, "🔎"), query_input="Pilot")
            naming = await g.press(found, "skill_select", value="pilot")
            return g.mark(await g.press(naming, "type_button"), "form")
        if kind == "group search":
            return g.mark(await g.press(group, D.emoji(group, "🔎")), "form")
        if kind == "group":
            return g.mark(group, "category_select")
        return g.mark(await g.press(group, "category_select", value="social"), "skill_select")
    points = await D.accountant(g, page)
    if kind == "other skill":
        return g.mark(points, D.emoji(points, "🎯" if FINDER else "➕"))
    if kind in ("interest search", "interest name"):
        picker = await g.press(points, D.emoji(points, "🎯"))
        if not FINDER:
            picker = await g.press(picker, "add_button")
        if kind == "interest name":
            found = await g.form(picker, D.emoji(picker, "🔎"), query_input="Survival")
            naming = await g.press(found, "skill_select", value="survival")
            return g.mark(await g.press(naming, "type_button"), "form")
        return g.mark(await g.press(picker, D.emoji(picker, "🔎")), "form")
    if kind == "allocation":
        return g.mark(points, "edit_select")
    if kind == "edit one":
        return g.mark(await g.press(points, "edit_select", value="accounting"), "form")
    if kind == "remove skill":
        if FINDER:
            points = await D.allocate(g, points, "interest", {"Climb": 20})
            return g.mark(await g.press(points, D.emoji(points, "🎯")), "box_button")
        panel = await g.press(points, D.emoji(points, "🎯"))
        picker = await g.press(panel, "add_button")
        found = await g.form(picker, D.emoji(picker, "🔎"), query_input="Climb")
        panel = await g.submit(await g.press(found, "skill_select", value="climb"), points_input="20")
        return g.mark(await g.press(panel, "remove_button"), "remove_button")
    if kind == "review":
        return g.mark(await g.press(await g.edit(D.HERO), "finish_button"), "step_menu" if D.PHONE else "~Sheet")
    if kind == "points command":
        preview = await g.cmd("character allocate", "Accounting", 10, 5, investigator=D.HERO)
        return g.mark(preview, action(preview, "Cancel"))
    if kind in ("points", "points edit", "box"):
        form = await g.press(points, "box_buttons.occupation")
        if kind == "box":
            return g.mark(form, "form")
        preview = await g.submit(form, box="Credit Rating: 35")
        if kind == "points edit":
            return g.mark(await g.press(preview, action(preview, "Edit again")), "form")
        return g.mark(preview, action(preview, "Save"))
    if kind in ("package spent", "package discard", "package name", "package naming"):
        menu = await g.press(points, D.emoji(points, "🎖️"))
        if kind in ("package name", "package naming"):
            war = await g.press(menu, "pick", value="war:rank_and_file", feed=(1,))
            named = await g.form(await g.press(war, "add_buttons.0"), "type_button", name_input="Coastal")
            if kind == "package naming":
                return g.mark(await g.press(named, "add_buttons.0"), "back_button")
            return g.mark(named, "box_button" if FINDER else "edit_button")
        taken = await g.press(menu, "pick", value="medical", feed=(1,))
        if FINDER:
            form = await g.press(taken, "box_button")
            preview = await g.submit(form, box=D.first_skill(form, 10))
            points = await g.press(preview, "save_button")
            spent = await g.press(points, D.emoji(points, "🎖️"))
        else:
            form = await g.press(taken, "edit_button")
            spent = await g.submit(form, **{next(iter(form.form()[0].inputs)): "10"})
        return g.mark(spent, "pick") if kind == "package spent" else g.mark(await g.press(spent, "pick", value="none"), 0)
    if kind == "package detail":
        package = await g.press(points, D.emoji(points, "🎖️"))
        return g.mark(await g.press(package, "pick", value="mythos"), "form")
    if FINDER and kind in ("interest", "archetype points"):
        return g.mark(await g.press(points, D.emoji(points, "🎯" if kind == "interest" else "🔎")), "box_button")
    symbol = {"interest": "🎯", "archetype points": "🦸", "package": "🎖️"}[kind]
    target = {"package": "pick", "interest": "add_button", "archetype points": "edit_button"}[kind]
    return g.mark(await g.press(points, D.emoji(points, symbol)), target)


def visible(line):
    assert any(m["kind"] != "defer" and (m.get("content") or m.get("embeds") or m.get("controls"))
               for m in line["messages"]), line


def state(g):
    # A repeat must also leave questions, receipts and the other player's sheet alone.
    return {table: list(map(tuple, g.db.execute("SELECT * FROM " + table)))
            for table in ("characters", "investigators", "investigator_skill_points", "investigator_skills",
                          "investigator_occupation_picks", "investigator_weapons", "investigator_talents",
                          "open_builds", "build_presses", "question_records", "receipts", "sheet_outbox")}


def question(g, qid):
    return g.db.execute("SELECT * FROM question_records WHERE question_id=?", (qid,)).fetchone()


def draft(g):
    row, = g.db.execute("SELECT * FROM investigators WHERE name='Morgan'")
    assert row["owner_user_id"] == str(g.uid(D.P))
    return row


def action(page, label):
    """Find the unique visible action without depending on a view class or its attribute names."""
    items = page.views[-1][0].children
    hits = [i for i, item in enumerate(items)
            if label in (getattr(item, "label", None), getattr(item, "placeholder", None))]
    assert len(hits) == 1, (label, hits)
    return hits[0]


def cancelled(g, kind, mid, raw, page, before):
    """Only the original pending question changes, exactly as on a live Cancel."""
    finish = kind == "finish cancel"
    qid = int(raw.split(":")[1])
    q = question(g, qid)
    assert q["kind"] == ("sheet.finish" if finish else "sheet.ruleset")
    assert q["character_id"] == draft(g)["investigator_id"] and q["user_id"] == str(g.uid(D.P))
    assert (q["status"], q["answer"], q["answered_by"]) == ("withdrawn", "cancel", q["user_id"])
    assert q["ended_at"] and not g.line["dice"]
    rows = list(before["question_records"])
    index, = [i for i, row in enumerate(rows) if row[0] == qid]
    original = dict(zip(q.keys(), rows[index]))
    assert original["status"] == "open" and original["answer"] is None
    assert dict(q) == dict(original, status="withdrawn", answer="cancel", answered_by=q["user_id"], ended_at=q["ended_at"])
    rows[index] = tuple(q)
    assert state(g) == dict(before, question_records=rows)
    msg, = g.line["messages"]
    assert msg["private"] and msg["kind"] == "edit_message" and msg["message"] == mid
    assert msg["content"] == ("Cancelled." if finish else "Cancelled. Nothing changed.")
    assert "Morgan" in shown(msg) and not page.has("~Cancel")
    if finish:
        assert "Review" in shown(msg) and "Accountant" in shown(msg)
        action(page, "Finish (145 points unspent)…")
    else:
        action(page, "Bio")
        action(page, "Pulp options" if kind == "switch back" else "Rules")


def shown(message):
    parts = [message.get("content") or ""]
    for embed in message["embeds"]:
        parts.extend((embed.get("title", ""), embed.get("description", "")))
        for field in embed.get("fields", ()):
            parts.extend((field["name"], field["value"]))
    return "\n".join(parts).replace("**", "")


def fields(form):
    for row in form["components"]:
        yield row.get("component") or row["components"][0]


def returned_form(form, body):
    """Compare the submitted fields, including empty-on-open inputs, with the private answer."""
    from engine.text.post_text import escape_lines
    assert body.startswith(LEAD + "\n") and body.count(LEAD) == 1, body
    expected = []
    for field in fields(form):
        if field["type"] == 4:
            value = field["value"]
        else:
            assert field["type"] == 21
            value = field["options"][0]["label"]
        assert value
        caption = D.bare_id(field["custom_id"]).partition("|")[2] if LABELLED else ""
        expected.append((caption + " · " if caption else "") + value)
    # Preserve order and multiplicity, including both zeros in Edit one skill.
    quoted = [line for line in body.splitlines() if line.startswith("> ")]
    assert quoted == ["> " + line for line in escape_lines("\n".join(expected)).splitlines()], body


def tagged(form):
    return any(D.bare_id(f["custom_id"]).startswith("again:") for f in fields(form))


def retry_direction(path):
    if LABELLED:
        return f"Open **{path}** and enter the values again."
    return f"Open **{path}** and enter your text again."


def retry_path(page, body, path):
    assert body.splitlines()[:2] == [LEAD, retry_direction(path)], body
    opener, *steps = path.split(" → ")
    item = page.get(action(page, opener))[2]
    assert not item.disabled
    if steps:
        assert steps[0] in [o.label for o in item.options]
        if len(steps) == 2:
            action(page, steps[1])


def resume(g, reason, destination="Occupation & skills"):
    return (LEAD + "\n" + reason + "\nResume the draft with "
            f"`/character edit investigator:{draft(g)['investigator_id']}` → **{destination}**.")


async def pending(g, kind, raw, page, before):
    family, step, label, answer, field, expected = QUESTIONS[kind]
    if kind == "method leave" and raw.startswith("screen:"):
        iid = draft(g)["investigator_id"]
        assert re.fullmatch(fr"screen:arrange:{g.ch}:{iid}:leave:[a-f0-9]+", raw), raw
        assert all(t in shown(g.line["messages"][-1]) for t in ("Morgan", *EDITOR[1:]))
        action(page, "Bio")
        return
    assert re.fullmatch(r"question:\d+:[a-f0-9]+", raw), raw
    qid = int(raw.split(":")[1])
    q = question(g, qid)
    if step == "review" and q["kind"] == "sheet.finish":
        family = "sheet.finish"
        from engine.discord import confirm
        if not hasattr(confirm, "guarded"):
            # This reader knows only the editor fallback for sheet.finish. It cannot spend the new quote.
            text = shown(g.line["messages"][-1])
            assert all(t in text for t in ("Morgan", "Draft", "Accountant")), text
            action(page, "Review & finish")
            assert state(g) == before
            return
    if kind == "method replaced":
        assert q["kind"] == family and q["character_id"] == draft(g)["investigator_id"]
        assert json.loads(q["snapshot"])["data"]["text"] == D.BUY
        text = shown(g.line["messages"][-1])
        if q["status"] == "withdrawn":
            from cocbot.campaigns import questions as store
            if "creation_proposal_changed" in i18n.CATALOG:
                assert "This proposal was changed." in text and "Answer that one" not in text
            else:
                status = "replaced by a newer one" if hasattr(store, "method_withdrawal") else "already cancelled"
                assert status in text
            assert text.count("saved nothing") == 1
            assert not g.line["messages"][-1]["controls"] and draft(g)["char_str"] is None
            return
        # The earlier emitter left no link. The reader must still recognize that open question.
        assert "STR 60, CON 55" in text
    assert q["kind"] in FAMILIES.get(family, (family,)), (kind, q["kind"])
    assert (q["status"], q["character_id"]) == ("open", draft(g)["investigator_id"])
    data = json.loads(q["snapshot"])["data"]
    assert q["user_id"] == str(g.uid(D.P)) and data.get("step") == step
    if q["kind"] not in PRIVATE_SOURCES:
        # A newer version stored it: this one points to the saved sheet privately and acts on nothing.
        assert not any(m.get("controls") for m in g.line["messages"]) and state(g) == before
        return
    key = action(page, label)
    assert D.bare_id(page.get(key)[2].custom_id).startswith(f"question:{qid}:")
    if kind == "method invalid":
        assert "20 over" in shown(g.line["messages"][-1])
        assert page.get(action(page, "Save these"))[2].disabled
        form = await g.press(page, key)
        assert form.form()[0].children[0].default == "60 55 65 50 40 70 50 90"
        fresh = await g.submit(form, box=D.BUY)
        assert not g.line["dice"] and draft(g)["char_str"] is None
        await g.press(fresh, action(fresh, "Save these"))
        assert draft(g)["char_str"] == 60 and draft(g)["char_edu"] == 70
        return
    if kind == "method leave":
        assert "STR 60, CON 55" in shown(g.line["messages"][-1])
        leave = await g.press(page, key)
        await g.press(leave, action(leave, "Discard changes"))
        assert question(g, qid)["status"] == "withdrawn" and draft(g)["char_str"] is None
        return
    if q["kind"] in ("sheet.step", "sheet.age", "sheet.finish") and getattr(GAME.commands, "step_restore", None):
        terms = shown(g.line["messages"][-1])
        title = {"split": "Age", "roll now": "Archetype", "package": "Experience package", "unspent": "Review",
                 "undo confirm": "Age", "age apply": "Age"}
        name = "roll now" if step == "archetype" else "unspent" if step == "review" else kind
        if D.PHONE and step == "archetype":
            assert "Pending decision" not in terms and "Morgan" in terms and "Archetype" in terms, terms
            assert "Next: roll here or enter values under Characteristics." in terms, terms
            action(page, "Roll characteristics")
        else:
            assert "Pending decision · " + title[name] in terms and "Morgan" in terms
        if step == "review":
            assert "HP 12/12" in terms and "Accountant" in terms, terms
            if kind == "finish cancel":
                await g.press(page, key)
                closed = question(g, qid)
                assert (closed["status"], closed["answer"]) == ("withdrawn", "cancel")
                assert state(g)["investigators"] == before["investigators"] and not g.line["dice"]
                return
        if kind == "split":
            assert all(x in terms for x in ("STR 60 → 58", "CON 55 → 53", "DEX 70 → 69"))
        if kind == "roll moved":
            assert "Adventurer" in terms and "DEX" in terms
        elif step == "archetype":
            assert "Beefcake" in terms and "STR" in terms
    if kind == "split":
        assert dict(data["state"]["ag_split"]) == {"STR": 2, "CON": 2, "DEX": 1}
    elif kind == "roll moved":
        assert data["state"] == {"previous_core": "STR", "reroll": ["STR"]}, data
        row = draft(g)
        assert (row["core_characteristic"], row["char_str"], row["char_app"], row["char_dex"]) == ("DEX", 80, 50, None)
        warning = await g.press(page, key)
        assert "replaces every characteristic and Luck" in shown(g.line["messages"][-1])
        assert not g.line["dice"] and state(g)["investigators"] == before["investigators"]
        other = await g.press(await g.edit("Morgan"), "~Archetype")
        card = await g.press(other, action(other, "Choose an archetype…"), value="adventurer")
        await g.press(card, "~Adventurer with core APP")
        back = await g.press(warning, action(warning, "Cancel"))
        assert not g.line["dice"] and draft(g)["core_characteristic"] == "APP"
        await g.press(back, action(back, "Re-roll APP and STR"), feed=(2, 3, 3, 3))
        visible(g.line)
        assert tuple(face for _, _, face in g.line["dice"]) == (2, 3, 3, 3)
        assert (draft(g)[field], draft(g)["char_str"], draft(g)["char_dex"]) == (expected, 45, None)
        return
    elif step == "archetype":
        assert (draft(g)["archetype_key"], draft(g)["core_characteristic"]) == ("beefcake", "STR")
        assert data["state"] in ({}, {"previous_core": None, "reroll": []})
        if kind == "roll overwrite":
            warning = await g.press(page, key)
            terms = shown(g.line["messages"][-1])
            assert "CON 35" in terms and "replaces every characteristic and Luck" in terms
            assert not g.line["dice"] and state(g)["investigators"] == before["investigators"]
            await g.press(warning, action(warning, "Confirm"), feed=D.ROLLS[:21])
            visible(g.line)
            assert tuple(face for _, _, face in g.line["dice"]) == D.ROLLS[:21]
            assert (draft(g)[field], draft(g)["char_con"]) == (expected, 55)
            return
    elif kind == "package":
        assert data["state"]["screen"] == "package"
        assert ("medical", "Medical experience") in [(o.value, o.label) for o in page.get(key)[2].options]
    elif kind == "unspent":
        terms = shown(g.line["messages"][-1])
        assert "Accountant" in terms and "85 occupation points" in terms and "60 personal interest points" in terms
    elif family == "sheet.ruleset":
        assert data["target"] == expected and data["rev"] == draft(g)["rev"]
        loss = "clears: characteristics, Luck" if kind == "switch back" else "clears nothing"
        assert loss in shown(g.line["messages"][-1])
        if kind == "switch back":
            assert draft(g)["char_str"] == 85 and draft(g)["archetype_key"] == "beefcake"
    elif kind in ("bio undo", "bio keep"):
        assert data["bio"]["age"] == "25" and data["bio"]["name"] == "Morgan"
    elif kind == "undo confirm":
        assert data["state"]["ag_undo"] is True and draft(g)["char_str"] == 58
    if kind == "method":
        assert "STR 60, CON 55, SIZ 65, DEX 50, APP 40, INT 70, POW 50, EDU 70" in shown(g.line["messages"][-1])
        # Fail the claim after the writer ran. The same proposal must still work.
        with patch.object(questions, "finish", return_value=False) as fail:
            await g.press(page, key)
        assert fail.called and state(g) == before and not g.line["dice"]
        visible(g.line)
    feed = {"roll now": D.ROLLS[:21], "split": (99, 3, 10), "package": (1,), "age apply": (99, 3)}.get(kind, ())
    await g.press(page, key, value="medical" if kind == "package" else None, feed=feed)
    visible(g.line)
    assert tuple(face for _, _, face in g.line["dice"]) == feed, g.line["dice"]
    assert draft(g)[field] == expected, dict(draft(g))
    q = question(g, qid)
    if kind == "bio keep":
        # Keep closes the question from cut 29.7 on; before, it left the question open.
        closes = "sheet.age" in PRIVATE_SOURCES
        assert (q["status"], q["answer"]) == (("withdrawn", answer) if closes else ("open", None)), dict(q)
        return
    assert (q["status"], q["answer"]) == ("answered", answer), dict(q)
    if family in ("sheet.step", "sheet.age", "sheet.finish", "sheet.ruleset"):
        assert q["answered_by"] == str(g.uid(D.P))
    if kind == "switch back":
        assert draft(g)["char_str"] is None and draft(g)["archetype_key"] is None


async def moved(g, kind, raw, page, before):
    """An old press of a decision the issuing version no longer stores (a navigation address): the receiving
    version reopens the step with its current card, writes nothing, and a fresh press saves once."""
    family, step, label, answer, field, expected = QUESTIONS[kind]
    assert raw.startswith("screen:") and "Morgan" in shown(g.line["messages"][-1]), raw
    assert not g.line["dice"]
    feed = {"age apply": (99, 3), "package": (1,)}[kind]
    await g.press(page, action(page, label), feed=feed, value="medical" if kind == "package" else None)
    visible(g.line)
    assert tuple(face for _, _, face in g.line["dice"]) == feed and draft(g)[field] == expected


async def package_copy(g, kind, raw, page, body):
    stored = raw.startswith("question:")
    q = question(g, int(raw.split(":")[1])) if stored else None
    if stored and q["kind"] not in PRIVATE_SOURCES:
        assert "character" in body and not page.views
        return
    text = shown(g.line["messages"][-1])
    assert "Morgan" in text and "Experience package" in text
    if kind == "package detail":
        action(page, "Take an experience package…")
    elif kind in ("package name", "package naming"):
        if stored:
            from cocbot.occupations.choices import load_package_points

            assert "Coastal" in text
            rev = json.loads(q["snapshot"])["data"]["rev"]
            iid = q["character_id"]
            if FINDER:
                form = await g.press(page, action(page, "Type package points"))
                assert "Survival (Coastal)" in form.form()[0].box.default
                preview = await g.submit(form, box="Survival (Coastal): 10")
                assert question(g, q["question_id"])["status"] == "open"
                assert draft(g)["rev"] == rev and not load_package_points(g.db, iid)
                await g.press(preview, "save_button")
            else:
                form = await g.press(page, action(page, "Spend on this page"))
                await g.submit(form, survival__coastal="10")
            assert draft(g)["rev"] == rev + 1
            assert load_package_points(g.db, iid) == {"survival__coastal": 10}
            answered = question(g, q["question_id"])
            assert (answered["status"], answered["answer"]) == ("answered", "spent"), (kind, dict(answered))
        else:
            assert "Coastal" not in text and "saved nothing" in text
    else:
        if not stored or kind == "package spent":
            page = await g.press(page, action(page, "Change or drop the package…"), value="none")
        assert "discards the 10 package points" in shown(g.line["messages"][-1])
        await g.press(page, action(page, "Discard them and go on"))
        assert draft(g)["experience_package"] is None and not g.line["dice"]
        if stored:
            assert question(g, q["question_id"])["status"] == "answered", kind


async def withdraw(g, recovery, raw, page, key, before):
    # Use the Keeper's original public post as the independent source of the request id.
    (mid, cid), = [(mid, cid) for mid, cid in recovery.items if re.fullmatch(r"jd:\d+:approve", D.bare_id(cid))]
    qid = int(D.bare_id(cid).split(":")[1])
    q = question(g, qid)
    owner = str(g.uid(D.P))
    assert (q["kind"], q["status"], q["user_id"], q["message_id"], q["character_id"]) == (
        "creation.arrange", "open", owner, str(mid), draft(g)["investigator_id"])
    assert f":w{qid}:" in raw and f":w{qid}:" in D.bare_id(page.get(key)[2].custom_id)
    await g.press(page, key)
    visible(g.line)
    q = question(g, qid)
    assert (q["status"], q["answer"], q["answered_by"]) == ("withdrawn", "withdraw", owner), tuple(q)[-4:]
    saved = state(g)
    assert not g.line["dice"] and all(saved[k] == before[k] for k in before if k != "question_records")
    await recovery.press(mid, cid, D.K)
    assert not g.line["dice"] and state(g) == saved
    assert any(m["private"] and "withdrawn" in (m.get("content") or "") for m in g.line["messages"])


def issued(g, kind):
    """Freeze both generations independently of the receiving renderer, including child forms."""
    kind = kind[6:]
    if kind in RETURNED:
        for form in g.forms.values():
            if kind == "start":
                assert len(list(fields(form))) == len(START)
            for i, field in enumerate(fields(form)):
                if kind == "start":
                    field["value"] = START[i]
                elif field["type"] == 4 and not field.get("value"):
                    field["value"] = f"Ink{i}"[:field.get("max_length") or 4]
                if field["type"] == 21:
                    field["values"] = [field["options"][0]["value"]]
    if kind in ("unspent", "finish free", "finish cancel"):
        from engine.discord import confirm
        _, cid, _ = next(iter(g.targets.values()))
        raw = D.bare_id(cid)
        q = question(g, int(raw.split(":")[1]))
        data = json.loads(q["snapshot"])["data"]
        assert data["step"] == "review" and data["rev"] == draft(g)["rev"]
        assert data["state"] == ({} if kind == "finish free" else {"confirm": True})
        assert q["character_id"] == draft(g)["investigator_id"] and q["status"] == "open"
        if hasattr(confirm, "guarded"):
            assert q["kind"] == "sheet.finish" and re.fullmatch("[a-f0-9]{24}", data["digest"])
            prefix = "" if kind == "finish cancel" else data["digest"]
            assert re.fullmatch(r"question:\d+:" + prefix + r"[a-f0-9]{32}", raw)
        else:
            assert q["kind"] == "sheet.step" and "digest" not in data
    if kind in PLACES:
        return issued_place(g, kind)
    if kind.startswith("switch"):
        from cocbot.sheet import editor
        ids = [int(D.bare_id(cid).split(":")[1]) for _, cid, _ in g.targets.values()]
        assert len(set(ids)) == 1 and len(ids) == (2 if kind == "switch back" else 1)
        # Earlier Cancel only left the screen. Its still-open row must remain answerable on upgrade.
        current = hasattr(editor, "switch_terms")
        closed = current and kind == "switch cancelled"
        row = question(g, ids[0])
        assert (json.loads(row["snapshot"])["prompt"] is not None) == current
        assert (row["status"], row["answer"]) == (("withdrawn", "cancel") if closed else ("open", None))
    if kind == "method replaced":
        from cocbot.campaigns import questions as store
        _, cid, _ = next(iter(g.targets.values()))
        first = question(g, int(D.bare_id(cid).split(":")[1]))
        second, = g.db.execute("SELECT * FROM question_records WHERE kind='sheet.method' AND question_id<>?",
                               (first["question_id"],))
        assert json.loads(second["snapshot"])["data"]["text"] == "55 60 65 50 40 70 50 70"
        assert (second["status"], second["answer"]) == ("withdrawn", "discard")
        expected = ("withdrawn", f"next:{second['question_id']}") if hasattr(store, "method_withdrawal") else ("open", None)
        assert (first["status"], first["answer"]) == expected
    if kind == "method leave":
        _, cid, _ = next(iter(g.targets.values()))
        prefix = "question:" if Path("engine/discord/step_preview.py").is_file() else "screen:arrange:"
        assert D.bare_id(cid).startswith(prefix)
    if kind.startswith("package"):
        _, cid, _ = next(iter(g.targets.values()))
        raw = D.bare_id(cid)
        if raw.startswith("question:"):
            q = question(g, int(raw.split(":")[1]))
            data = json.loads(q["snapshot"])["data"]
            assert q["character_id"] == draft(g)["investigator_id"] and data["state"]["screen"] == "package"
            if kind in ("package name", "package naming"):
                assert data["state"]["named"] == ["survival__coastal"]
            elif kind in ("package detail", "package discard"):
                assert data["state"]["target"] == ("none" if kind == "package discard" else "mythos")
            return
    if kind not in SCREENS:
        return
    screen, detail, *_ = SCREENS[kind]
    if FINDER and kind == "undo":
        detail = r"\d+\.6055657050705570"
    codes = ("review", "age", "occupation", "choices", "allocation", "archetype", "talents")
    row = draft(g)
    channel = 0 if kind == "talent form" and not g.pending_talent else g.ch
    iid = row["investigator_id"]
    for _, cid, _ in g.targets.values():
        raw = D.bare_id(cid)
        if screen not in codes or not getattr(GAME.commands, "step_restore", None):
            assert re.fullmatch(fr"screen:{screen}:{channel}:{iid}:{detail}:[a-f0-9]+", raw), raw
            continue
        from engine.discord.step_place import parse
        from engine.table.steps import Subpage
        part = {"preview": Subpage(2), "card": Subpage(1, 1), "typed card": Subpage(1, 1), "group": Subpage(1),
                "group search": Subpage(1), "group name": Subpage(1), "remove skill": Subpage(1),
                "category": Subpage(1, 0, 1), "interest": Subpage(1), "archetype points": Subpage(2),
                "package detail": Subpage(3)}.get(kind, "")
        if FINDER and kind in ("interest search", "interest name"):
            part = Subpage(1)
        if kind == "second family":
            # Before the shared picker the second name lost the category of the first.
            part = Subpage(1, 1, 3) if Path("engine/discord/pick_controls.py").is_file() else Subpage(1, 1)
        here, at = parse(raw, unbound=True)
        assert (here, at.character, at.revision, at.code, at.detail) == (
            channel, iid, row["rev"], codes.index(screen), part), raw
        assert at.window == (1 if kind == "talents second" else 0)
        assert not (at.fixing or at.page or at.live)
        if kind in ("points", "points command", "points edit"):
            from engine.discord.screen_tags import marked
            assert marked(raw, "d") == (kind != "points edit" and Path("engine/discord/step_preview.py").is_file())


async def check(g, kind, recovery):
    kind = kind[6:]
    for label, target in recovery.saved["targets"].items():
        mid, cid, who = target
        raw = D.bare_id(cid)
        modal = cid in recovery.saved["forms"]
        before = state(g)
        if (kind in ("split", "roll now", "roll overwrite", "roll moved", "package", "unspent",
                     "finish free", "finish cancel", "undo confirm", "age apply")
                or kind.startswith("switch")) and raw.startswith("question:"):
            # A stored decision refuses a stranger privately and acts on nothing. A screen address (the issuing
            # version stores no decision there) takes the screen route checked below.
            await recovery.press(mid, cid, D.E)
            assert state(g) == before and not g.line["dice"]
            nonempty = [m for m in g.line["messages"] if m["kind"] != "defer"]
            assert nonempty and all(m["private"] and not m.get("controls") and not m.get("embeds")
                                    for m in nonempty)
        page = await recovery.press(*target)
        messages = [m for m in g.line["messages"] if m["kind"] != "defer"]
        body = messages[-1].get("content") or ""
        assert not g.line["dice"]
        if raw.startswith("screen:jstep:") and not getattr(GAME.commands, "step_restore", None):
            # A rollback cannot render the hosted frame. It must direct the owner back without acting.
            assert len(messages) == 1 and messages[0]["private"] and not messages[0].get("controls")
            assert body == i18n.render("control_newer", "en") and state(g) == before
            await recovery.press(*target)
            visible(g.line)
            assert state(g) == before and not g.line["dice"]
            continue
        if kind in ("approve", "refuse"):
            assert re.fullmatch(r"jd:\d+:" + kind, raw)
            q = question(g, int(raw.split(":")[1]))
            assert (q["kind"], q["status"], q["answer"], q["answered_by"]) == (
                "creation.arrange", "answered", kind, str(g.uid(D.K)))
            assert draft(g)["char_str"] == (55 if kind == "approve" else 45)
            assert any(m["kind"] == "edit" and m["message"] == mid and not m["private"]
                       and kind in m["content"] for m in messages), messages
        else:
            assert all(m["private"] for m in messages)
            if ONE_PRESS and modal and kind in RETURNED:
                returned_form(recovery.saved["forms"][cid], body)
            if ONE_PRESS and kind in ("list", "range", "page", "values", "points", "points command", "points fixing"):
                edit, reply = messages
                assert edit["kind"] == "edit_message" and edit["message"] == mid and reply["kind"] == "followup"
                assert edit["controls"] == [dict(type="button", disabled=True, label="Out of date. Continue below.")]
            if ONE_PRESS and (kind == "finish cancel" or kind == "switch back" and label == "~Cancel"):
                cancelled(g, kind, mid, raw, page, before)
            elif kind.startswith("basic "):
                confirm = kind == "basic confirm"
                assert raw.startswith("c:editor:" if confirm else "x:editor:")
                assert draft(g)["status"] == "draft"
                assert page.has("~Confirm") if confirm else "Cancelled" in body
            else:
                after = state(g)
                for _ in range(fresh_rows(kind, raw)):
                    # A navigation-only tag into a view that asks on every draw issues a fresh question.
                    assert len(after["question_records"]) == len(before["question_records"]) + 1
                    assert after["question_records"].pop()[1] == "sheet.step"
                assert before == after, [k for k in before if before[k] != after[k]]
                if kind == "switch back" and label == "~Cancel":
                    assert "Pending decision" in body and "clears: characteristics, Luck" in shown(messages[-1])
                    back = await g.press(page, action(page, "Cancel"))
                    cancelled(g, kind, messages[-1]["message"], raw, back, before)
                elif kind == "switch cancelled" and question(g, int(raw.split(":")[1]))["status"] == "withdrawn":
                    assert "character edit" in body and not messages[-1].get("controls")
                    assert draft(g)["ruleset"] == "coc7e"
                elif kind in QUESTIONS and not raw.startswith("question:"):
                    await moved(g, kind, raw, page, before)
                elif kind in QUESTIONS:
                    await pending(g, kind, raw, page, before)
                elif kind.startswith("package"):
                    await package_copy(g, kind, raw, page, body)
                elif kind in SCREENS:
                    _, _, caption, *identity = SCREENS[kind]
                    if kind == "talent form" and raw.startswith("screen:jstep:"):
                        from engine.discord.step_place import parse
                        if parse(raw, unbound=True)[0]:  # the channel-bound prompt precedes the write
                            caption, *identity = SCREENS["talents"][2:]
                    if kind == "undo" and (FINDER or ":undo:" not in raw):
                        caption, *identity = SCREENS["half"][2:]
                    if FINDER and kind == "swap":
                        identity[-1] = "Allowed"
                    if kind in ("interest search", "interest name"):
                        from engine.discord.step_place import parse
                        if parse(raw, unbound=True)[1].detail:
                            caption, *identity = SCREENS["interest"][2:]
                    if FINDER and caption == "Add skill":
                        caption, identity = "Type interest points", ["Pick skills", "20 of 160" if kind == "remove skill" else "0 of 160"]
                    if FINDER and kind == "archetype points":
                        caption, identity = "Type archetype points", ["Pick skills", "0 of 100"]
                    text = shown(messages[-1])
                    marked_form = ONE_PRESS and modal and tagged(recovery.saved["forms"][cid])
                    if marked_form and kind in NAME_FORMS:
                        # A tagged name form returns directly to that family instead of category selection.
                        caption = "Type another…"
                        identity = [part for part in identity if part not in ("Choose a category below", "Pick skills")]
                        identity.append(NAME_FORMS[kind])
                    for part in ("Morgan", *identity):
                        assert part in text, (kind, part)
                    if kind == "second family":
                        from engine.discord.step_place import parse
                        part = parse(raw, unbound=True)[1].detail
                        if not marked_form:
                            assert ("Category: Knowledge" if part.second else "Choose a category below") in text
                        assert "Arabic" not in text
                    button = action(page, caption)
                    if modal:
                        from apps.discord_bot.recovery import screen_recovery
                        if ONE_PRESS:
                            if marked_form:
                                retry_path(page, body, OPENERS[kind])
                                if kind == "talent form":
                                    assert "Start again on Talents." in body.splitlines()
                                    opened = await lore_form(g, page)
                                    assert opened.form()[0].title == "Lore" and state(g) == before
                                    assert not g.line["dice"]
                            else:
                                assert body.startswith(LEAD + "\nEnter it again.\n")
                                assert f"/character edit investigator:{draft(g)['investigator_id']}" in body
                                if kind == "talent form":
                                    menu = page.get(action(page, "Mental talents…"))[2]
                                    assert not menu.disabled and "Lore" in [o.label for o in menu.options]
                                    assert "Start again on Talents." in body
                                else:
                                    assert not page.get(button)[2].disabled
                                if kind in ("group name", "second family", "group search"):
                                    hint = "☑️ Skill choices"
                                    if kind != "group search":
                                        hint += " · Name of the specialization"
                                    assert hint in body.splitlines()
                        elif hasattr(screen_recovery, "return_entries"):
                            from engine.text.post_text import escape_lines
                            assert body.startswith("Nothing was saved. Copy your changes into the current form.")
                            for row in recovery.saved["forms"][cid]["components"]:
                                part = row.get("component") or row["components"][0]
                                if part.get("type") == 4 and part.get("value"):
                                    assert escape_lines(part["value"]).replace("\n", "\n> ") in body
                        else:
                            assert "expired form saved nothing" in body
                    if kind in ("points", "points command"):
                        from engine.discord.screen_tags import marked
                        loss = marked(raw, "d") and Path("engine/discord/step_preview.py").is_file()
                        assert ("Unsaved changes were lost" in body) == loss
                        if ONE_PRESS:
                            assert body == resume(g, "Unsaved changes were lost." if loss else "Enter any missing choices again.")
                        else:
                            assert "This press saved nothing" in body
                        assert "Credit Rating 35" not in text and "Accounting 20" not in text
                    if kind in ("list", "range", "page"):      # an old list control applies nothing, and says so
                        if ONE_PRESS:
                            assert body == resume(g, "Enter any missing choices again."), body
                        else:
                            assert "This screen expired. This press saved nothing." in body, body
                    if kind == "swap":
                        assert "Check the arrangement" in body and not page.get(button)[2].disabled
                    if kind == "withdraw":
                        await withdraw(g, recovery, raw, page, button, before)
                    if kind in ("card", "typed card"):
                        await g.press(page, button)
                        visible(g.line)
                        assert not g.line["dice"] and draft(g)["occupation_id"] == 1
                    if kind in ("search", "list", "range", "page"):
                        fresh = await g.form(page, button, query_input="Accountant")
                        await g.press(fresh, action(fresh, "Take Accountant"))
                        assert draft(g)["occupation_id"] == 1
                elif kind in OLD:
                    assert re.fullmatch(r"question:\d+:[a-f0-9]+", raw)
                    assert question(g, raw.split(":")[1])["kind"] == kind and page.has("~Bio")
                    if D.PHONE and kind in ("sheet.roll", "sheet.characteristics"):
                        assert page.has("characteristics_button")
                        if ONE_PRESS:
                            if modal:
                                retry_path(page, body, "Characteristics")
                            else:
                                assert body.startswith(LEAD + "\nPlease start again.\nOpen **Characteristics**.")
                            assert "**Edit**" not in body
                        else:
                            assert "**Edit** → **Characteristics**" in body
                    if modal:
                        assert "Nothing was saved" in body
                elif kind == "row Treasured" and raw.startswith("screen:jedit:"):
                    editor(g, "editor pages", "tab1", raw, page, False, body)
                elif kind in ROWS:
                    tag = "jsec" if label == "~Back" else "jopen"
                    head = f"screen:{tag}:{g.ch}:{g.iid[D.P]}:{g.uid(D.P)}.{ROWS[kind]}.0.0"
                    assert raw.startswith(head), raw
                    if D.PHONE and kind == "row Treasured":
                        assert body == i18n.render("action_gone", "en") + "\nOpen **Edit** → **Backstory** → **Treasured possessions**." and not page.views, messages
                    else:
                        assert page.has("~Back") and kind[4:] in str(messages[-1]["embeds"]), messages
                    if tag == "jsec":
                        old = cid.replace("jsec:", "jrows:").rsplit(":", 1)[0] + ":abcd1234"
                        recovery.items[mid, old] = recovery.items[mid, cid]
                        legacy_page = await recovery.press(mid, old, who)
                        if D.PHONE and kind == "row Treasured":
                            assert not legacy_page.views and i18n.render("action_gone", "en") in str(g.line["messages"])
                            assert "**Edit** → **Backstory** → **Treasured possessions**" in str(g.line["messages"])
                        else:
                            assert legacy_page.has("~Back")
                        assert state(g) == before and not g.line["dice"]
                elif kind in PHONE_POSTS:
                    phone_post(g, kind, raw, page, body)
                elif kind in PLACES:
                    place(g, kind, raw, page, body, before)
                elif kind.startswith("open "):
                    assert re.fullmatch(r"jbuild:[0-9a-f]{32}", raw) and not page.views
                    if ONE_PRESS:
                        assert body.splitlines()[:2] == [LEAD, OWNER] and len(messages) == 1
                    else:
                        assert "expired. Ask the owner" in body
                elif kind == "start":
                    assert raw.startswith(f"screen:create:{g.ch}:0::")
                    if ONE_PRESS and tagged(recovery.saved["forms"][cid]):
                        retry_path(page, body, "Create privately")
                        opened = await g.press(page, action(page, "Create privately"))
                        form, _ = opened.form()
                        assert (form.title, form.ruleset, form.campaign_id) == ("New investigator", "coc7e", None)
                        assert not form.sharing and not g.line["dice"] and state(g) == before
                    else:
                        assert "/character create" in body
                else:
                    editor(g, kind, label, raw, page, modal, body)
                    if ONE_PRESS and modal and kind == "editor pages":
                        if tagged(recovery.saved["forms"][cid]):
                            paths = ("Bio", "Edit… → Significant people", "Edit… → Portrait & pronouns")
                            retry_path(page, body, paths[int(label[-1])])
                        else:
                            assert body.startswith(LEAD + "\nEnter it again.\n")
                    # Pre-shared tabs, weapon selection and search form on the same subject.
                    old = {"editor pages": "editor", "sections": "weapons", "catalogue": "catalogue"}[kind]
                    legacy = game_coc.LEGACY[old](cid, None)
                    recovery.items[mid, legacy] = recovery.items[mid, cid]
                    if modal:
                        recovery.saved["forms"][legacy] = recovery.saved["forms"][cid]
                    previous = await recovery.press(mid, legacy, who)
                    expected = (editor_action(previous, int(label[-1])) if old == "editor"
                                else "~Edit" if old == "weapons" else "~Search")
                    assert previous.has(expected) and state(g) == before and not g.line["dice"]
                    assert all(m["private"] for m in g.line["messages"] if m["kind"] != "defer")

        saved = state(g)
        await recovery.press(*target)
        assert not g.line["dice"]
        again = state(g)
        if ONE_PRESS and (kind in ("finish cancel", "switch cancelled") or kind == "switch back" and label == "~Cancel"):
            receipt, = g.line["messages"]
            assert receipt["content"].startswith("This was already cancelled.\n") and not receipt["controls"]
            assert f"/character edit investigator:{draft(g)['investigator_id']}" in receipt["content"]
        for _ in range(fresh_rows(kind, raw)):
            assert again["question_records"].pop()[1] == "sheet.step"
        assert again == saved, [k for k in saved if saved[k] != again[k]]
        assert all(m["private"] for m in g.line["messages"] if m["kind"] != "defer")


def phone_post(g, kind, raw, page, body):
    if raw.startswith("screen:jedit:"):
        route = "\nFor characteristic values, open **Edit** → **Characteristics**." if D.PHONE else ""
        assert body == i18n.render("action_again", "en") + route
        action(page, "Characteristics" if D.PHONE else "Roll")
    elif kind == "picker":
        assert raw.startswith("question:") and question(g, int(raw.split(":")[1]))["kind"] == "draft.pick"
        if D.PHONE:
            assert "/character edit" in body and len(page.get("pick")[2].options) == 2
        else:
            assert not page.views and "this button no longer works" in body
    else:
        if kind == "values":
            from engine.discord.step_place import parse
            assert parse(raw, unbound=True)[1].code == 7
            if ONE_PRESS:
                assert body == resume(g, "Enter any missing choices again.", "Characteristics")
            else:
                assert "This press saved nothing" in body
        else:
            assert raw.startswith("question:")
            q = question(g, int(raw.split(":")[1]))
            assert q["kind"] == "sheet.step" and json.loads(q["snapshot"])["data"]["step"] == "characteristics"
        assert f"/character edit investigator:{draft(g)['investigator_id']}" in body
        if D.PHONE:
            assert "**Characteristics**" in body and page.has("edit_select") and page.has("roll_button")
        else:
            assert "**STR-APP**" in body and "**INT-Luck**" in body
            assert bool(page.views) == (kind == "values")


def editor_action(page, n):
    if not D.PHONE or n == 0:
        return ("~Bio", "~Who they are", "~My story")[n]
    key = action(page, "Edit…")
    values = [o.value for o in page.get(key)[2].options]
    assert ("backstory:people" if n == 1 else "look") in values and ("story" in values) == (n == 1)
    return key


def editor(g, kind, label, raw, page, modal, body):
    user = g.uid(D.P)
    if kind == "editor pages":
        n = int(label[-1])
        tag, hint = ("jform" if modal else "jedit"), fr"{user}\.{n}"
        button = editor_action(page, n)
        if ONE_PRESS:
            assert "**Characteristics**" not in body and body.startswith(LEAD + "\n")
            if not modal:
                assert body == LEAD + "\nPlease start again."
        elif n == 0 and D.PHONE:
            assert "**Edit** → **Characteristics**" in body
    elif kind == "sections":
        tag, hint = "jsec", fr"{user}\.4897\.0\.1" + (r"\.r\d+" if modal else "")
        button = "~Edit"
    else:
        assert kind == "catalogue"
        card = label == "~Add to sheet"
        tag, hint = "jpick", fr"{user}\.27250\.0\.0\." + (r"[1-9]\d*" if card else "0")
        button = "~Add to sheet" if card else "~Search"
    assert re.fullmatch(fr"screen:{tag}:{g.ch}:{g.iid[D.P]}:{hint}:[a-f0-9]+", raw), raw
    assert page.has(button), (label, body)
    if modal and ONE_PRESS and kind == "catalogue":
        retry_path(page, body, "Search")
    elif modal:
        assert "not applied" in body if kind == "catalogue" else "Nothing was saved" in body


def _paged():
    """Whether this checkout pages Review and returns a Fix to it (update 30)."""
    from engine.discord import step_layout
    return hasattr(step_layout, "findings_window")


def issued_place(g, kind):
    """Freeze what each generation issues: Review's values page in the window, a fix's way back in the fixing bit."""
    from engine.discord.step_place import parse
    row = draft(g)
    newer = _paged()
    for _, cid, _ in g.targets.values():
        here, at = parse(D.bare_id(cid), unbound=True)
        assert (here, at.character, at.revision) == (g.ch, row["investigator_id"], row["rev"]), cid
        if kind == "review values":
            assert (at.code, at.page, at.window, at.fixing) == (0, 0, int(newer), False), at
        else:
            code = 4 if kind == "points fixing" else 3
            assert (at.code, at.fixing, at.review_page) == (code, newer, 0 if newer else None), at


def place(g, kind, raw, page, body, before):
    """Upgrade: the older place opens Review or the step as it is now. Same version: Review's second values page,
    or the step with ◀️ on Review. Rollback: a newer place is answered privately with the editor, nothing done."""
    from engine.discord.step_place import parse
    at = parse(raw, unbound=True)[1]
    newer = bool(at.window if kind == "review values" else at.fixing)
    assert state(g) == before and not g.line["dice"]
    if newer and not _paged():
        assert "This is no longer available." in body and page.has("~Bio"), body
        return
    text = shown([m for m in g.line["messages"] if m["kind"] != "defer"][-1])
    assert "Morgan" in text
    items = page.views[-1][0].children
    if kind == "review values":
        menu = page.get(action(page, next(getattr(i, "placeholder", "") for i in items
                                          if getattr(i, "placeholder", "").startswith("Reconcile"))))[2]
        values = [o.value for o in menu.options]
        assert "Review" in text and page.has("~Finish creation")
        # thirteen values, eleven a page: the second page holds two, each to convert or discard, and a turn back
        assert (values[-1] == "<" and len(values) == 5) if newer else (values[-1] == ">" and len(values) == 23)
    elif kind == "points fixing":       # an expired preview says so, fixing or not; its press saved nothing
        if ONE_PRESS:
            assert body == resume(g, "Unsaved changes were lost."), body
        else:
            assert "This preview expired. Unsaved changes were lost." in body and "This press saved nothing" in body
        assert "Occupation skills" in text and "Credit Rating 35" not in text
    else:
        assert "Skill choices" in text and "Accountant" in text
        icon = {getattr(i, "label", None): str(getattr(i, "emoji", None)) for i in items}
        assert (icon.get("Review") == "◀️") == newer, icon
