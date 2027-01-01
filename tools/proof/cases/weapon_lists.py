"""The weapons lists on the shared picker (update 12): the weapons page's "Pick from list" and the weapon question's
"From the full list…" before a weapon-skill roll.

Each new control is attempted the five ways of plan 2.8 (`five`): by someone it was not shown to, from another
channel, once answered, after it expired, and after a restart on a freshly drawn copy. The weapons
page's picker comes back from its ID after a restart; the weapon question is held in memory (docs/PULP.md section 7),
so its controls get the restart reply. A control of the weapons list drawn before the shared picker (its
screen:catalogue: ID) is pressed after a restart as such a post carries it: the picker opens at its start."""

ENTRIES, CATEGORIES, SEARCH = 0, 1, 2      # the weapons page's picker: its two menus, then Search (any language)


async def weapons_page(g):
    return await g.press(await g.press(await g.press(await g.edit(), "story_button"), 2), "edit_select", value="weapons")


async def catalogue(g):
    return await g.press(await weapons_page(g), 2)


async def second_page(g):
    return await g.press(await catalogue(g), "~Next")


async def searched(g):
    return await g.form(await catalogue(g), SEARCH, words="pistol")


async def card(g):
    listing = await catalogue(g)
    return await g.option(listing, ENTRIES, 11)


async def question(g):
    """The weapon question's list for a Handgun roll, searched across the whole list."""
    menu = await g.check("Handgun", 45)
    listing = await g.option(menu, "select", -2)
    return await g.form(listing, "~Search", words="a")


async def question_list(g):
    menu = await g.check("Handgun", 45)
    return await g.option(menu, "select", -2)


def first_value(key):
    """The first option a menu offers on the copy pressed, read from that copy."""
    def value(posts):
        return posts.get(key)[2].options[1].value
    return value


async def elsewhere(g, act):
    """`act` made from another channel than the one the screen was drawn in."""
    here, g.ch = g.ch, g.r.rs.LOUNGE
    try:
        return await act()
    finally:
        g.ch = here


async def five(g, reach, key, value=None, owner="hero"):
    """Plan 2.8's five ways, each made for real: by someone it was not shown to, by its person from another channel,
    by its person, by its person again once answered, after it expired (a dispatch with no restart), and after a
    restart on a freshly drawn copy. Save the original control before the question redraws in place.
    Expire a separate live copy before anyone presses it."""
    posts = await reach(g)
    saved = posts.get(key)
    chosen = value(posts) if value else None
    await g.press(posts, key, who="peer", value=chosen)
    await elsewhere(g, lambda: g.press(posts, key, who=owner, value=chosen))
    result = await g.press(posts, key, who=owner, value=chosen)
    await g.click(saved, key, owner, chosen)
    if key == "~Type it":
        await g.submit(result, owner, **{"#0": "Oak", "#1": "Brawl", "#2": "1D6"})
    expiring = await reach(g)
    await g.dead(expiring, key, owner, False, value=value(expiring) if value else None)
    fresh = await reach(g)
    chosen = value(fresh) if value else None
    await g.restart()
    await g.dead(fresh, key, owner, True, value=chosen)
    if key in ("~Confirm", "~Cancel"):
        # Also retry the first, already answered removal after the restart.
        before, = g.db.execute("SELECT count(*) FROM events").fetchone()
        await g.dead(posts, key, owner, True, components=True)
        receipt = "already saved" if key == "~Confirm" else "already cancelled"
        messages = [m for m in g.line["messages"] if m["kind"] != "defer"]
        assert messages and all(m["private"] for m in messages), messages
        assert any(receipt in (m.get("content") or "") for m in messages), messages
        assert g.db.execute("SELECT count(*) FROM events").fetchone()[0] == before


async def five_forms(g, reach, key, words, owner="hero"):
    """The search form, opened from `key` on the screen `reach` draws, submitted the five ways."""
    async def form(g):
        return await g.press(await reach(g), key)
    opened = await form(g)
    await g.submit(opened, "peer", words=words)
    await elsewhere(g, lambda: g.submit(opened, owner, words=words))
    await g.submit(opened, owner, words=words)
    await g.submit(opened, owner, words=words)
    await g.dead(await form(g), "form", owner, False, fields={"#0": words})
    fresh = await form(g)
    await g.restart()
    await g.dead(fresh, "form", owner, True, fields={"#0": words})


async def late_form(g):
    """A search form opened, the weapon then picked and the roll made, the form submitted last: refused privately,
    the roll's answer left on screen."""
    listing = await question_list(g)
    opened = await g.press(listing, "~Search")
    await g.option(listing, "list_select", 1)
    await g.submit(opened, words="colt")


async def other_skill(g):
    """Searching the whole list from a Handgun question, a weapon for another skill is listed with the skill it
    needs, and choosing it is refused in words naming that skill: nothing is rolled."""
    found = await question(g)
    await g.option(found, "list_select", 20)
    await g.option(found, "list_select", 0)


async def modern_miss(g):
    """In a game without modern weapons, a search for one finds nothing and says why, on both lists."""
    await g.form(await question_list(g), 1, words="glock")     # its Search, after the entries (any language)
    await g.form(await catalogue(g), SEARCH, words="minigun")


async def bilingual(g):
    """English and Chinese together, modern weapons on: a search's every page opens, Next to the end and back."""
    await g.cmd("language", g.r.play.choice("both"))
    await g.r.campaign_options(g, modern_game=True)
    found = await g.form(await question_list(g), 1, words="r")
    while not found.get("~Next")[2].disabled:
        found = await g.press(found, "~Next")
    await g.press(found, "~Previous")


async def question_second(g):
    return await g.press(await question(g), "~Next")


async def browse(g):
    """Pages both ways, a kind, a card, Back to the list, and back to the weapons page."""
    listing = await g.press(await catalogue(g), "~Next")
    listing = await g.press(listing, "~Previous")
    handguns = await g.option(listing, CATEGORIES, 2)
    shown = await g.option(handguns, ENTRIES, 3)
    handguns = await g.press(shown, "~Back to the list")
    await g.press(handguns, "~Back to the weapons page")


async def search_other_names(g):
    """In Chinese, a search by the English name finds the weapon under its Chinese name; Add to sheet writes it."""
    found = await g.form(await catalogue(g), SEARCH, words="revolver")
    shown = await g.option(found, ENTRIES, 0)
    await g.press(shown, 0)
    await g.pages()


async def changed(g):
    """A weapon typed by hand on another copy of the weapons page after the card was drawn: Add to sheet writes
    nothing and draws the card again; pressed again, it adds the weapon."""
    shown = await card(g)
    other = await weapons_page(g)
    await g.form(other, 1, **{"#0": "Cane", "#1": "Brawl", "#2": "1D6+DB"})
    again = await g.press(shown, "~Add to sheet")
    await g.press(again, "~Add to sheet")


async def after_restart(g):
    """A searched second page and a card, pressed after a restart: the picker where it was, the search gone, and
    Add to sheet writes nothing until pressed on the redrawn card."""
    found = await g.press(await g.form(await catalogue(g), SEARCH, words="a"), "~Next")
    shown = await card(g)
    await g.restart(found, "~Previous")
    redrawn = await g.restart(shown, "~Add to sheet")
    await g.press(redrawn, "~Add to sheet")


async def legacy(g, key, menu):
    """A control of the weapons list drawn before the shared picker, pressed after a restart: the picker at its
    start."""
    listing = await catalogue(g)
    await g.restart()
    await g.dead(listing, key, "hero", True, legacy="catalogue",
                 value=listing.get(key)[2].options[1].value if menu else None)


async def legacy_form(g):
    opened = await g.press(await catalogue(g), SEARCH)
    await g.restart()
    await g.dead(opened, "form", "hero", True, legacy="catalogue", fields={"#0": "knife"})


CATALOGUE = (
    ("next", catalogue, "~Next", None), ("previous", second_page, "~Previous", None),
    ("search", catalogue, SEARCH, None), ("clear", searched, "~Clear search", None),
    ("back", catalogue, "~Back to the weapons page", None), ("type-it", catalogue, "~Type it", None),
    ("entries", catalogue, ENTRIES, first_value(ENTRIES)),
    ("kinds", catalogue, CATEGORIES, first_value(CATEGORIES)), ("take", card, "~Add to sheet", None),
    ("back-to-list", card, "~Back to the list", None), ("card-back", card, "~Back to the weapons page", None),
)
QUESTION = (
    ("next", question, "~Next", None), ("clear", question, "~Clear search", None),
    ("previous", question_second, "~Previous", None),
    ("search", question_list, "~Search", None), ("back", question_list, "~Back", None),
    ("entries", question_list, "list_select", first_value("list_select")),
)


def register(add):
    add("catalogue.browse", browse)
    add("catalogue.search.zh", search_other_names, zh=True)
    add("catalogue.search.std", search_other_names, std=True)
    add("catalogue.changed", changed)
    add("catalogue.restart", after_restart)
    add("catalogue.legacy.button", legacy, SEARCH, False)
    add("catalogue.legacy.menu", legacy, ENTRIES, True)
    add("catalogue.legacy.form", legacy_form)
    for name, reach, key, value in CATALOGUE:
        add(f"catalogue.five.{name}", five, reach, key, value)
    add("catalogue.five.form", five_forms, catalogue, SEARCH, "knife")
    for name, reach, key, value in QUESTION:
        add(f"question.five.{name}", five, reach, key, value)
    add("question.five.form", five_forms, question_list, "~Search", "colt")
    add("question.late-form", late_form)
    add("question.other-skill", other_skill)
    add("modern-miss", modern_miss)
    add("modern-miss.zh", modern_miss, zh=True)
    add("bilingual.pages", bilingual, zh=True)

    add("sections.deadline", removal_deadline)
    for section in ROWS:
        add("sections." + section + ".open", five, story, "=" + section)
        add("sections." + section + ".keeper", gm_section, section)
        for button in ("Confirm", "Cancel"):
            add("sections." + section + "." + button, row_control, section, "~" + button)
        add("sections." + section + ".stale", stale, section)
        for action in ("Add", "Edit", "Remove", "select", "View sheet", "Back"):
            key = 0 if action == "select" else "~" + action
            add("sections." + section + "." + action.replace(" ", "-"), row_control, section, key)
        for action in ("Add", "Edit"):
            add("sections." + section + "." + action + "-form", row_form, section, action)
    for action in ("Armour", "Reload", "Pick from list"):
        add("sections.weapons." + action.split()[0], row_control, "Weapons", "~" + action)
    add("sections.weapons.armour-form", row_form, "Weapons", "Armour")
    add("sections.gear.pages", many_rows)
    for key in ("Full", "+1", "+2", "Back"):
        add("sections.reload." + key.replace("+", "plus"), reload_offer, "~" + key)
    add("sections.reload.size", reload_size)
    for shape in ("blank", "selected", "menu", "form"):
        add("sections.legacy." + shape, old_weapon, shape)


ROWS = {"Weapons": "Club", "Gear": "Rope", "Talents": "Gadget"}


async def story(g):
    return await g.press(await g.cmd("character view", g.name["hero"], False), 2)


async def seed_rows(g, section):
    if section == "Talents":
        g.talent("gadget")
    elif section == "Gear":
        await g.form(await g.press(await story(g), "=" + section), "~Add", **{"#0": ROWS[section]})


async def selected(g, section, *, label=None):
    page = await g.press(await story(g), "=" + section)
    options = page.get(0)[2].options
    which = (next(i for i, o in enumerate(options) if o.label == label) if label else
             next((i for i, o in enumerate(options) if ROWS[section] in o.label), 0))
    return await g.option(page, 0, which)


async def removal_deadline(g):
    """Leave each question unswept past its stored deadline. Try each button first, then the other."""
    await seed_rows(g, "Gear")
    for first, second in (("~Confirm", "~Cancel"), ("~Cancel", "~Confirm")):
        question = await g.press(await selected(g, "Gear"), "~Remove")
        other = question.get(second)
        await g.click(question.get(first), first, "hero", elapsed=1801)
        await g.click(other, second, "hero")


async def row_control(g, section, key):
    """The section control on live, wrong-user, wrong-channel, spent, expired and restarted copies."""
    await seed_rows(g, section)

    async def reach(g):
        if key == "~Confirm":
            # Draw the next copy with a row even after the first removal.
            page = await g.press(await story(g), "=" + section)
            if not any(ROWS[section] in o.label for o in getattr(page.get(0)[2], "options", ())):
                if section == "Weapons":
                    await g.form(page, "~Add", **{"#0": "Club", "#1": "Brawl"})
                else:
                    await seed_rows(g, section)
        page = await selected(g, section, label=".38 revolver" if key == "~Reload" else None)
        return await g.press(page, "~Remove") if key in ("~Confirm", "~Cancel") else page

    await five(g, reach, key, (lambda posts: posts.get(0)[2].options[0].value) if key == 0 else None)


def inputs(section, action):
    if action == "Armour":
        return {"#0": "3"}
    if section == "Weapons":
        return {"#0": "Cane", "#1": "Brawl"}
    if section == "Talents" and action == "Add":
        return {"#0": "keen_vision"}
    return {"#0": "Compass"}


async def row_form(g, section, action):
    """Submit the same bound or unbound form from every context, including two submissions."""
    await seed_rows(g, section)

    async def opened():
        return await g.press(await selected(g, section), "~" + action)

    fields = inputs(section, action)
    form = await opened()
    await g.submit(form, "peer", **fields)
    await elsewhere(g, lambda: g.submit(form, **fields))
    await g.submit(form, **fields)
    await g.submit(form, **fields)
    await g.dead(await opened(), "form", "hero", False, fields=fields)
    fresh = await opened()
    await g.restart()
    await g.dead(fresh, "form", "hero", True, fields=fields)


async def stale(g, section):
    """A second form saves a different field after Edit opens. The late submission must not overwrite it."""
    await seed_rows(g, section)
    form = await g.press(await selected(g, section), "~Edit")
    await g.form(await weapons_page(g), "~Armour", **{"#0": "2"})
    await g.submit(form, **inputs(section, "Edit"))


async def gm_section(g, section):
    """Select on the Keeper's copy before and after restart. It has no writers."""
    await seed_rows(g, section)
    who = g.r.K
    page = await g.press(await g.keep("sheet", g.name["hero"]), 2, who)
    section_page = await g.press(page, "=" + section, who)
    picked = await g.option(section_page, 0, 0, who)
    await g.restart(picked, "~View sheet", who=who)


async def reload_offer(g, key):
    """Exercise the question after Reload, including a stale question on the original sheet."""
    await g.form(await weapons_page(g), "~Add", **{"#0": "Ruby", "#1": "Handgun", "#4": "1;2;99;;6"})

    async def reach(g):
        page = await weapons_page(g)
        ruby = next(i for i, o in enumerate(page.get(0)[2].options) if o.label == "Ruby")
        selected_gun = await g.option(page, 0, ruby)
        if key == "~Full" and selected_gun.get("~Reload")[2].disabled:
            # The successful Full press filled this gun. Leave room for the expiry and restart probes.
            selected_gun = await g.form(selected_gun, "~Edit", **{"#4": "1;2;99;;6"})
        return await g.press(selected_gun, "~Reload")

    if key != "~Back":
        stale = await reach(g)
        await seed_rows(g, "Gear")
        await g.press(stale, key)
    await five(g, reach, key)


async def reload_size(g):
    await g.form(await weapons_page(g), "~Add", **{"#0": "Darts", "#1": "Throw"})

    async def reach():
        return await g.press(await selected(g, "Weapons", label="Darts"), "~Reload")

    size = {"#0": "3"}
    stale = await reach()
    await seed_rows(g, "Gear")
    await g.submit(stale, **size)
    await g.dead(await reach(), "form", "hero", False, fields=size)
    expired = await reach()
    await g.restart()
    await g.dead(expired, "form", "hero", True, fields=size)
    form = await reach()
    await g.submit(form, "peer", **size)
    await elsewhere(g, lambda: g.submit(form, **size))
    await g.submit(form, **size)
    await g.submit(form, **size)


async def many_rows(g):
    """A full window with a second page. Try both arrows on new copies."""
    await g.form(await g.press(await story(g), "=Gear"), "~Add",
                 **{"#0": "\n".join(f"Item {i}" for i in range(27))})

    async def first(g):
        return await g.press(await story(g), "=Gear")

    async def second(g):
        return await g.press(await first(g), "~Next")

    await five(g, first, "~Next")
    await five(g, second, "~Previous")


async def old_weapon(g, shape):
    """A pre-section weapon ID after restart, with and without a selection. A form cannot repeat a write."""
    page = await weapons_page(g)
    key, kw = "~Add", {}
    if shape == "selected":
        page = await g.option(page, 0, 1)
        key = "~Remove"
    elif shape == "form":
        page = await g.press(page, "~Add")
        key, kw = "form", dict(fields={"#0": "Cane", "#1": "Brawl"})
    elif shape == "menu":
        key, kw = 0, dict(value=page.get(0)[2].options[1].value)
    await g.restart()
    await g.dead(page, key, "hero", True, legacy="weapons", **kw)
