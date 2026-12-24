"""The weapons lists on the shared picker (update 12): the weapons page's "Pick from list" and the weapon question's
"From the full list…" before a weapon-skill roll.

Each new control is attempted the five ways of plan 2.8 (`five`): by someone it was not shown to, from another
channel, once answered, after it expired, and after a restart on a freshly drawn copy. The weapons
page's picker comes back from its ID after a restart; the weapon question is held in memory (docs/PULP.md section 7),
so its controls get the restart reply. A control of the weapons list drawn before the shared picker (its
screen:catalogue: ID) is pressed after a restart as such a post carries it: the picker opens at its start."""

ENTRIES, CATEGORIES, SEARCH = 0, 1, 2      # the weapons page's picker: its two menus, then Search (any language)


async def weapons_page(g):
    return await g.press(await g.press(await g.press(await g.edit(), "story_button"), 2), 7)


async def catalogue(g):
    return await g.press(await weapons_page(g), "list_button")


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
        await g.submit(result, owner, name_input="Oak", skill_input="Brawl", damage_input="1D6")
    expiring = await reach(g)
    await g.dead(expiring, key, owner, False, value=value(expiring) if value else None)
    fresh = await reach(g)
    chosen = value(fresh) if value else None
    await g.restart()
    await g.dead(fresh, key, owner, True, value=chosen)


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
    await g.keep("rules", modern=True)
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
    await g.form(other, "add_button", name_input="Cane", skill_input="Brawl", damage_input="1D6+DB")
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
