"""Fix then save: each kind of fix Review lists (cocbot/sheet/review.py, where its button goes), pressed from Review,
saved on the screen it opens, what is drawn next, and the way back to Review from there. Review, its Fix presses and
the way back go the live route (driver: live_press); so do some presses on the screens between. Others (talent
ticks, occupation skill picks, the points preview's Save) and every form use the ordinary route. AUTO_RETURN is
off (creation_views): what is recorded is what a player meets today."""


async def draft(g, *, numbers=True, occupation="picked"):
    """A draft on the free table: details, then (numbers) characteristics, then an occupation with its picks made
    ("picked"), without them ("open"), or none (None)."""
    r = g.r
    page = await g.submit(await r.new_sheet(g, "free"), **r.BIO)
    if numbers:
        page = await r.numbers(g, page, "manual")
    if occupation == "picked":
        page = await r.accountant(g, page)
    elif occupation == "open":
        page = await r.occupation(g, page)
    return page


async def checked(g):
    """Nothing stops Finish (Credit Rating in range), so Review also offers the optional parts."""
    await g.r.allocate(g, await draft(g), "occupation", {"Credit Rating": 40})


async def review(g):
    return await g.live_press(await g.edit(g.r.HERO), "finish_button")


def fix_keys(review_post):
    return [fix.key for fix in review_post.get("finish_btn")[0].fixes]


def fix_index(review_post, key):
    fixes = review_post.get("finish_btn")[0].fixes
    found = [i for i, fix in enumerate(fixes) if fix.key == key or fix.key.startswith(key + ":")]
    if len(found) != 1:
        raise LookupError(f"Review lists {[f.key for f in fixes]}, not one {key}")
    return found[0]


async def press_fix(g, review_post, key):
    return await g.live_press(review_post, f"fix_buttons.{fix_index(review_post, key)}")


async def back_to_review(g, posts, way="~Review"):
    """The way back to Review on the screen drawn after the save: `way` (its Review button), else the step menu's
    Review. A save that drew Review itself needs none."""
    if posts.has("finish_btn"):
        return posts
    if posts.has(way):
        return await g.live_press(posts, way)
    for view, _ in reversed(posts.views):
        for n, item in enumerate(view.children):
            values = [o.value for o in getattr(item, "options", ())]
            if "review" in values:
                return await g.live_press(posts, n, values.index("review"))
    raise LookupError("no way back to Review on the screen drawn after the save")


async def allocation(g, opened):
    return await g.r.allocate(g, opened, "occupation", {"Accounting": 40})


async def archetype_points(g, opened):
    return await g.r.allocate(g, opened, "archetype", {"Climb": 40})


async def age(g, opened):
    """The draft's age was applied when its occupation was taken: a new age in the same band is the save."""
    return await g.form(opened, "age_buttons.ag_btn_age", age_input="35")


async def key_connection(g, opened):
    page = await g.form(opened, 3, people="Aunt June")
    return await g.live_press(page, "key_select", 0)


async def backstory(g, opened):
    return await g.form(opened, 3, people="Aunt June")


async def package(g, opened):
    return await g.live_press(opened, "pick", 2)


async def weapons(g, opened):
    return await g.r.weapon(g, opened)


async def gear(g, opened):
    return await g.submit(opened, **{"#0": "Rope, lamp and chalk"})


SAVES = {"points:occ_unspent": allocation, "note:age": age, "story:key_connection": key_connection,
         "optional:package": package, "optional:backstory": backstory, "optional:weapons": weapons,
         "optional:gear": gear, "arch_points:unspent": archetype_points}


async def fixed(g, key):
    await checked(g)
    opened = await press_fix(g, await review(g), key)
    saved = await SAVES[key](g, opened)
    await back_to_review(g, saved, WAYS.get(key, "~Review"))


# The weapon list a Fix opened goes back with its Back button (weapon_list_views: REVIEW).
WAYS = {"optional:weapons": "~Back"}


def labelled(posts, label):
    """(menu key, entry index) of the entry with this label on the latest screen's menus."""
    for view, _ in reversed(posts.views):
        for n, item in enumerate(view.children):
            labels = [o.label for o in getattr(item, "options", ())]
            if label in labels:
                return n, labels.index(label)
    raise LookupError(f"no menu entry {label}")


async def pulp_numbers(g, page, talents=("Keen Vision", "Quick Healer")):
    """Archetype, characteristics and (talents) two talents, as replay.numbers does for a Pulp draft."""
    r = g.r
    arch = await g.live_press(page, "arch_select", labelled(page, "Beefcake")[1])
    page = await g.live_press(arch, "core_buttons.0")
    page = await g.press(page, "pulp_nav", value="sheet")
    page = await g.form(page, "chars1_button", STR="85", CON="55", SIZ="65", DEX="70", APP="50")
    page = await g.form(page, "chars2_button", INT="80", POW="45", EDU="75", LUCK="50")
    if talents:
        step = await g.press(page, "talents_button")
        for talent in talents:          # each on its table's own menu
            key, _ = labelled(step, talent)
            step = await g.press(step, key, value=r.ticked(step, key, talent))
        page = await g.edit(r.HERO)
    return page


async def credit(g):
    """Credit Rating outside the occupation's range stops Finish: the Fix opens Skill points; 40 in Credit Rating
    saved clears it, and Review (no longer stopped) offers the optional parts."""
    await draft(g)
    shown = await review(g)
    opened = await press_fix(g, shown, "credit")
    saved = await g.r.allocate(g, opened, "occupation", {"Credit Rating": 40})
    after = await back_to_review(g, saved)
    keys = fix_keys(after)
    assert not any(k.startswith("credit:") for k in keys) and "optional:gear" in keys, keys


async def con_zero(g):
    """CON typed as 0 on a checked draft (a characteristic still missing greys Review out entirely). The Fix opens
    the sheet editor (standard rules) or the Archetype step (Pulp), which has no characteristic forms: from there
    the step menu's Sheet. CON typed again is the save."""
    await checked(g)
    await g.form(await g.edit(g.r.HERO), "chars1_button", CON="0")
    opened = await press_fix(g, await review(g), "chars:con_zero")
    if not g.standard:      # the Archetype step types no characteristic: the step menu's Sheet does
        key, index = labelled(opened, "Sheet")
        opened = await g.live_press(opened, key, index)
    saved = await g.form(opened, "chars1_button", CON="55")
    await back_to_review(g, saved)


async def talents(g):
    """Pulp: three talents allowed (Pulp options) on a checked draft holding two. The Fix opens the Talents step;
    a third talent ticked on the menu of the two is the save."""
    r = g.r
    await checked(g)
    options = await g.live_press(await g.edit(r.HERO), "pulp_options_button")
    await g.live_press(options, "talents_select", 3)
    opened = await press_fix(g, await review(g), "talents:count")
    held = ("Keen Vision", "Quick Healer")
    third = next(o.label for o in opened.get(0)[2].options if o.label not in held)
    saved = await g.press(opened, 0, value=r.ticked(opened, 0, *held, third))
    await back_to_review(g, saved)


async def choices(g):
    """An occupation taken with its skill picks still to make. The Fix opens the Choices step; two picks made."""
    await draft(g, occupation="open")
    opened = await press_fix(g, await review(g), "pick")
    page = await g.live_press(opened, "picker_buttons.0")
    page = await g.press(page, "category_select", value="social")
    saved = await g.press(page, "skill_select", value=("charm", "fast_talk"))
    await back_to_review(g, saved)


async def talent_choice(g):
    """Pulp: Fast Load held with its firearm not chosen. The Fix sends the talent's choice prompt; the pick saved
    draws Review again (review_views: _redrawer)."""
    r = g.r
    await r.accountant(g, await pulp_numbers(g, await draft(g, numbers=False, occupation=None),
                                             talents=("Keen Vision", "Fast Load")))
    opened = await press_fix(g, await review(g), "choice")
    key, index = labelled(opened, "Handgun")
    await g.live_press(opened, key, index)


async def text_choice(g):
    """Pulp: Gadget held with its gadget not named. The Fix sends the talent's choice prompt; its Type it button
    opens a form, and the name saved is said and Review drawn again."""
    r = g.r
    await r.accountant(g, await pulp_numbers(g, await draft(g, numbers=False, occupation=None),
                                             talents=("Keen Vision", "Gadget")))
    opened = await press_fix(g, await review(g), "choice")
    saved = await g.form(opened, "~Type it", **{"#0": "Pocket radio"})
    assert not any(k.startswith("choice:") for k in fix_keys(saved)), fix_keys(saved)


async def with_package(g):
    """Police experience taken on a checked draft, through Review's optional package Fix: its backstory entry is
    still owed."""
    await checked(g)
    package = await press_fix(g, await review(g), "optional:package")
    return await g.live_press(package, "pick", labelled(package, "Police experience")[1])


async def package_story(g):
    """The package's backstory entry: the Fix opens its form from Review; the form saved is drawn next."""
    await with_package(g)
    opened = await press_fix(g, await review(g), "package:story")
    saved = await g.submit(opened, **{"#0": "A desk sergeant in Arkham"})
    await back_to_review(g, saved)


async def package_age(g):
    """The package's minimum age: the age typed lower after taking it. The Fix opens the details form."""
    await with_package(g)
    await g.form(await g.edit(g.r.HERO), "bio_button", age_input="22")
    opened = await press_fix(g, await review(g), "package:age")
    saved = await g.submit(opened, age_input="30")
    await back_to_review(g, saved)


async def dismissed(g):
    """A Fix that opens a form from Review, the form dismissed (nothing reaches the bot), the same Fix again, then
    saved."""
    await checked(g)
    shown = await review(g)
    await press_fix(g, shown, "optional:gear")
    opened = await press_fix(g, shown, "optional:gear")
    await g.submit(opened, **{"#0": "Rope, lamp and chalk"})


async def meanwhile(g):
    """A Fix opened from Review, another change made elsewhere before its save (the details form on a second
    editor), then the save on the screen the Fix opened: refused as out of date and the screen drawn again, then
    the same save on the new screen."""
    r = g.r
    await checked(g)
    opened = await press_fix(g, await review(g), "points:occ_unspent")
    await g.form(await g.edit(r.HERO), "bio_button", residence_input="Salem")
    refused = await g.form(opened, "box_buttons.occupation", box="Accounting: 40")    # out of date: redrawn
    saved = await allocation(g, refused)
    await back_to_review(g, saved)


async def imported(g, *, occupation=False, **sheet):
    """Rita, imported from the fixture investigator's sheet as the PDF exchange case does, with these sheet fields
    changed (no occupation key: the sheet names it, if anything); (occupation) Accountant then given by command.
    Her Review: from the editor when she has an occupation, else through the creation steps."""
    r = g.r
    await g.leave()
    fields = r.as_fields(g.db, r.InvestigatorService(g.db).get(g.uid(r.P), g.iid[r.P]))
    fields.update(investigator_name="Rita", skill_spot_hidden_check="/Yes", **sheet)
    fields.pop(r.sheet_pdf.OCCUPATION_META, None)
    await g.cmd("character import", r.Attachment("review", r._pdf(dict(sorted(fields.items())))))
    if occupation:
        await g.press(await g.cmd("character occupation", "Accountant", "Rita"), "take_button")
    if occupation or sheet.get("investigator_occupation"):
        return await g.live_press(await g.edit("Rita"), "finish_button")
    # Without an occupation the editor offers Finish unchecked, not Review: the creation steps' Review.
    steps = await g.live_press(await g.edit("Rita"), "creation_button")
    return await g.live_press(steps, "~Review")


async def take_accountant(g, shown):
    results = await g.form(shown, "search_button", query_input="Accountant")
    card = results if results.has("take_button") else await g.option(results, "sel")
    return await g.live_press(card, "take_button")


async def imported_no_occupation(g):
    """An imported draft without an occupation: Review is not drawn (the Occupation step is, saying to choose an
    occupation first). Accountant taken there, then Review."""
    await back_to_review(g, await take_accountant(g, await imported(g)))


async def imported_occupation(g):
    """Photographer named on the sheet with no occupation key: the import takes one entry of that name and flags the
    choice (import_draft: fx17a3_*), so Review's first Fix is the Occupation one. It opens the Occupation step;
    Accountant taken there, then Review, which lists that Fix no more."""
    shown = await imported(g, investigator_occupation="Photographer")
    assert fix_keys(shown)[0].startswith("import:occupation:"), fix_keys(shown)
    opened = await press_fix(g, shown, "import:occupation")
    after = await back_to_review(g, await take_accountant(g, opened))
    assert not any(k.startswith("import:occupation") for k in fix_keys(after)), fix_keys(after)


async def imported_points(g):
    """An imported draft's points warning (import:alloc): the Fix opens Skill points listing the values typed on the
    sheet; points saved there."""
    opened = await press_fix(g, await imported(g, occupation=True), "import:alloc")
    saved = await g.r.allocate(g, opened, "occupation", {"Accounting": 40})
    await back_to_review(g, saved)


async def imported_credit(g):
    """Credit Rating typed 15 on the sheet: its Fix first holds the typed 15 as points (Review's Convert) and opens
    Skill points saying so; Credit Rating saved at 40 clears the warning."""
    opened = await press_fix(g, await imported(g, occupation=True, skill_credit_rating="15"), "import:credit")
    saved = await g.r.allocate(g, opened, "occupation", {"Credit Rating": 40})
    said = " ".join(m.get("content") or "" for m in g.line["messages"])
    assert "Credit Rating 15 → 40" in said, said         # the typed 15 was held as points before the save
    after = await back_to_review(g, saved)
    assert not any(k.startswith(("import:credit", "credit:")) for k in fix_keys(after)), fix_keys(after)


async def imported_archetype(g):
    """Pulp: an Accountant imported with an archetype the bot does not know. Review lists the import's archetype
    warning and the missing archetype; the import's Fix opens the Archetype step, Beefcake taken asks its core
    decision, the core kept is drawn next, and Review lists neither."""
    shown = await imported(g, investigator_occupation="Accountant", investigator_archetype="Unknown",
                           skill_credit_rating="40")
    keys = fix_keys(shown)
    assert any(k.startswith("import:archetype") for k in keys) and "archetype:missing" in keys, keys
    opened = await press_fix(g, shown, "import:archetype")
    arch = await g.live_press(opened, "arch_select", labelled(opened, "Beefcake")[1])
    core = await g.live_press(arch, "core_buttons.0")           # Take Beefcake: the core decision is asked
    saved = await g.live_press(core, "~Keep STR")
    after = await back_to_review(g, saved)
    assert not any(k.startswith(("import:archetype", "archetype:")) for k in fix_keys(after)), fix_keys(after)


def register(add):
    for key in ("points:occ_unspent", "note:age", "story:key_connection", "optional:package", "optional:backstory",
                "optional:weapons", "optional:gear"):
        add("std." + key.replace(":", "-"), fixed, key, std=True)
    add("pulp.arch_points-unspent", fixed, "arch_points:unspent")
    add("std.con-zero", con_zero, std=True)
    add("pulp.con-zero", con_zero)
    add("pulp.talents-count", talents)
    add("std.pick-missing", choices, std=True)
    add("pulp.choice", talent_choice)
    add("std.package-story", package_story, std=True)
    add("std.package-age", package_age, std=True)
    add("std.dismissed-gear", dismissed, std=True)
    add("std.meanwhile", meanwhile, std=True)
    add("std.import-no-occupation", imported_no_occupation, std=True)
    add("std.import-occupation", imported_occupation, std=True)
    add("std.import-alloc", imported_points, std=True)
    add("std.import-credit", imported_credit, std=True)
    add("pulp.import-archetype", imported_archetype)
    add("std.credit", credit, std=True)
    add("pulp.choice-text", text_choice)
