"""Menu entries that open a form, picked as a live client picks them (driver: live_press, the gateway route).

Every menu of the first game that answers a pick with a form (menu_reset redraws it with a fresh ID, which the
client model takes to clear the pick): an entry, its form, the form dismissed (no event reaches the bot), the same
entry again at once (its form must open again), then a different entry. A repeat on a menu that was not redrawn
with a new ID fails here (again: the posted ID must change) and in the driver's client model, which assumes the
client would send nothing then; that is the model's assumption, not a fact about every Discord client (README).
The `_again` cases pick an entry again after the screen was drawn again without a form (Back, Cancel, a prompt sent
as a new message): each draw must publish the menu with an ID the post has not shown (unseen).
"""


def entry(posts, key, value):
    """The index of the entry with this value on the newest copy of a menu."""
    return next(i for i, o in enumerate(posts.get(key)[2].options) if o.value == value)


def labelled(posts, label):
    """(menu key, entry index) of the entry with this label on the latest screen's menus."""
    for view, _ in reversed(posts.views):
        for n, item in enumerate(view.children):
            labels = [o.label for o in getattr(item, "options", ())]
            if label in labels:
                return n, labels.index(label)
    raise LookupError(f"no menu entry {label}")


def newest(key, *posts):
    """The newest of these screens that shows the menu: the redraw after a form, else the screen picked from."""
    return next(p for p in posts if hasattr((p.get(key, False) or (None, None, None))[2], "options"))


def posted(g, posts, key):
    """The ID the newest copy of this menu was published with."""
    at = g.address(*posts.get(key))
    return g.posted_ids[at["post"], at["edition"], at["index"]]


async def again(g, posts, key, first, other):
    """Pick entry `first` (its form opens), dismiss the form, pick `first` again, then entry `other`. The menu the
    repeat is picked on must have been published with a new ID (menu_reset), whatever a client would send."""
    before = posted(g, posts, key)
    opened = await g.live_press(posts, key, first)
    opened.form()
    shown = newest(key, opened, posts)
    assert posted(g, shown, key) != before, "the menu was not drawn again with a new ID after its form"
    repeat = await g.live_press(shown, key, first)
    repeat.form()
    return await g.live_press(newest(key, repeat, opened, posts), key, other)


async def points(g):
    r = g.r
    page = await g.submit(await r.new_sheet(g, "free"), **r.BIO)
    return await r.accountant(g, await r.numbers(g, page, "manual"))


async def package(g):
    """Points step, Experience package: Mythos opens its form; then Police experience is taken."""
    r = g.r
    shown = await points(g)
    menu = await g.press(shown, r.emoji(shown, "\U0001f396\ufe0f"))
    await again(g, menu, "pick", entry(menu, "pick", "mythos"), entry(menu, "pick", "police"))


async def shared_package(g):
    """The same on a draft shared as an open build: the menu is on a public card, redrawn by editing the card."""
    r = g.r
    g.ch = r.rs.LOUNGE
    form = await g.cmd("character create", r.play.choice("coc7e" if g.standard else "pulp"), "none", True)
    shown = await r.accountant(g, await r.numbers(g, await g.submit(form, **r.BIO), "manual"))
    menu = await g.press(shown, r.emoji(shown, "\U0001f396\ufe0f"))
    await again(g, menu, "pick", entry(menu, "pick", "mythos"), entry(menu, "pick", "police"))


async def edit_skill(g):
    """Points step, Edit one skill: each skill opens its form; Credit Rating twice, then Accounting."""
    shown = await points(g)
    await again(g, shown, "edit_select", entry(shown, "edit_select", "credit_rating"),
                entry(shown, "edit_select", "accounting"))


async def interest_skill(g):
    """Points step, Interest skills, a search: each ordinary skill found opens the interest points form;
    the first found twice, then the second."""
    r = g.r
    shown = await points(g)
    picker = await g.press(shown, r.emoji(shown, "\U0001f3af"))
    found = await g.form(picker, r.emoji(picker, "\U0001f50e"), query_input="a")
    await again(g, found, "skill_select", 0, 1)


async def interest_specialization(g):
    """A new terrain gets a recoverable picker. Repeating it opens the box, then add a second terrain."""
    r = g.r
    shown = await points(g)
    picker = await g.press(shown, r.emoji(shown, "\U0001f3af"))
    found = await g.form(picker, r.emoji(picker, "\U0001f50e"), query_input="Survival")
    key, index = labelled(found, "Survival")
    naming = await g.live_press(found, key, index)
    seen = {posted(g, naming, "spec_select")}
    ready = await g.live_press(naming, "spec_select", 0)
    opened = await g.live_press(ready, "box_button", None)
    assert "Survival (Desert): 0" in opened.form()[0].box.default
    key, index = labelled(ready, "Survival")
    naming = await g.live_press(ready, key, index)
    unseen(g, naming, "spec_select", seen, "terrain menu")
    both = await again(g, naming, "spec_select", 0, 1)
    text = (await g.live_press(both, "box_button", None)).form()[0].box.default
    assert text.count("Survival (Desert): 0") == 1 and "Survival (Sea): 0" in text


async def talent_choice(g):
    """Pulp Talents step, Talent choices: Gadget opens its form (text); Fast Load (a skill) sends its prompt."""
    r = g.r
    page = await g.submit(await r.new_sheet(g, "free"), **r.BIO)
    arch = await g.press(page, "arch_select", value="beefcake")
    page = await g.press(arch, "core_buttons.0")
    page = await g.press(page, "step_menu", value="characteristics")
    page = await g.r.fill_box(g, page, "chars1", STR="85", CON="55", SIZ="65", DEX="70", APP="50")
    page = await g.r.fill_box(g, page, "chars2", INT="80", POW="45", EDU="75", LUCK="50")
    page = await g.press(page, "step_menu", value="sheet")
    step = await g.press(page, "talents_button")
    for talent in ("Fast Load", "Gadget"):          # each on its table's own menu
        if talent == "Gadget":
            step = await g.press(step, "later_button")
        key, _ = labelled(step, talent)
        step = await g.press(step, key, value=r.ticked(step, key, talent))
    detail = await g.option(await g.press(step, "take_button"), 0)
    await g.form(detail, "~Type it", value_input="Pocket radio")
    step = await g.press(await g.edit(r.HERO), "talents_button")
    menu = await g.press(step, "~Talent choices")
    key, gadget = labelled(menu, "Gadget")
    await again(g, menu, key, gadget, labelled(menu, "Fast Load")[1])


def unseen(g, posts, key, seen, name):
    """The newest copy of this menu was published with an ID the post has not shown (kept in `seen`): a client keeps
    a menu's pick while its ID is unchanged, so the client model would send nothing for a repeat on it."""
    now = posted(g, newest(key, posts), key)
    assert now not in seen, f"the {name} was drawn again with an ID the post already showed"
    seen.add(now)


async def help_topic_again(g, who, topic, menu, back, ahead):
    """/help as a live client: topic `topic` (of several pages), Back, the same topic again; then a page turn and the
    topic's first page again from the menu. Each draw must publish the menu with an ID the post has not shown
    (engine/discord/help.py), or the client model sends nothing for the repeat. The second game's case uses it too."""
    shown = await g.cmd("help", who=who)
    index = entry(shown, menu, topic)
    seen = {posted(g, shown, menu)}
    shown = await g.live_press(shown, menu, index, who)
    unseen(g, shown, menu, seen, "help menu")
    for step in (back, ahead):
        shown = await g.live_press(shown, step, None, who)
        unseen(g, shown, menu, seen, "help menu")
        shown = await g.live_press(shown, menu, index, who)
        unseen(g, shown, menu, seen, "help menu")


async def history_again(g):
    """Campaign history: a row picked, its question Cancelled (the panel drawn again), the same row again, twice
    (engine/discord/history.py)."""
    k = g.r.K
    await g.cmd("adjust", hp="-3")
    page = await g.panel(True)
    seen = {posted(g, page, "revert_select")}
    for _ in range(2):
        ask = await g.live_press(page, "revert_select", 0, k)
        page = await g.live_press(ask, "cancel_button", None, k)
        unseen(g, page, "revert_select", seen, "history menu")
    await g.live_press(page, "revert_select", 0, k)


async def choices_again(g):
    """Occupation skill choices: Language (a family) ticked opens its naming; Back sends the same screen again
    (creation_views.py show, reuse), whose menu must be new; Language ticked again."""
    r = g.r
    page = await r.numbers(g, await g.submit(await r.new_sheet(g, "free"), **r.BIO), "manual")
    pick = await g.press(await r.occupation(g, page), "picker_buttons.0")
    found = await g.form(pick, r.emoji(pick, "\U0001f50e"), query_input="Language")
    index = entry(found, "skill_select", "language_foreign")
    seen = {posted(g, found, "skill_select")}
    naming = await g.live_press(found, "skill_select", index)
    found = await g.live_press(naming, "~Back", None)
    unseen(g, found, "skill_select", seen, "choices menu")
    await g.live_press(found, "skill_select", index)


async def talent_again(g):
    """Pulp Talents step, Talent choices: Fast Load (a skill) sends its prompt and draws the menu again; the prompt
    answered; Fast Load again to change it (pulp_talent_choice.py ChooseTalentView)."""
    r = g.r
    page = await g.submit(await r.new_sheet(g, "free"), **r.BIO)
    arch = await g.press(page, "arch_select", value="beefcake")
    page = await g.press(arch, "core_buttons.0")
    page = await g.press(page, "step_menu", value="characteristics")
    page = await g.r.fill_box(g, page, "chars1", STR="85", CON="55", SIZ="65", DEX="70", APP="50")
    page = await g.r.fill_box(g, page, "chars2", INT="80", POW="45", EDU="75", LUCK="50")
    page = await g.press(page, "step_menu", value="sheet")
    step = await g.press(page, "talents_button")
    key, _ = labelled(step, "Fast Load")
    step = await g.press(step, key, value=r.ticked(step, key, "Fast Load"))
    await g.option(await g.press(step, "take_button"), 0)
    step = await g.press(await g.edit(r.HERO), "talents_button")
    await fast_load_twice(g, await g.press(step, "~Talent choices"))


async def fast_load_twice(g, menu):
    """Fast Load picked on a Talent choices menu, its prompt answered, then Fast Load again with another answer."""
    key, fast = labelled(menu, "Fast Load")
    seen = {posted(g, menu, key)}
    for answer in (0, 1):       # the menu's message is edited in place: `menu` shows its newest copy
        prompt = await g.live_press(menu, key, fast)
        unseen(g, menu, key, seen, "talent choice menu")
        await g.option(prompt, 0, answer)


async def campaign_talents_again(g):
    """/pulp talents at a campaign's table: a private message too (its view is built with public=True, which only
    leaves out the creation step's tags), so its menu is drawn again the same way."""
    await g.cmd("pulp talent_add", "fast_load", g.r.play.choice("pulp"))
    menu = await g.cmd("pulp talents")
    view, msg, _ = menu.get(labelled(menu, "Fast Load")[0])
    assert view.public and msg.flags.ephemeral, "expected the campaign's private copy of /pulp talents"
    await fast_load_twice(g, menu)


async def help_again(g):
    """The Keeper's guide: Keeper tools, Back, Keeper tools again; Next, then Keeper tools' first page again."""
    await help_topic_again(g, g.r.K, "keeper", "menu", "back_button", "next_button")


async def editor_forms(g, tab, first, other):
    from cases.sheet_editor import draft, reach
    await draft(g)
    page = await reach(g, tab)
    await again(g, page, "edit_select", entry(page, "edit_select", first), entry(page, "edit_select", other))


def register(add):
    add("values", editor_forms, "chars", "chars1", "chars2", std=True)
    add("boxes", editor_forms, "backstory", "backstory:people", "story")
    add("story", editor_forms, "story", "money", "look")
    add("help_again", help_again)
    add("history_again", history_again)
    add("choices_again", choices_again, std=True)
    add("talent_again", talent_again)
    add("campaign_talents_again", campaign_talents_again)
    add("package.pulp", package)
    add("package.shared", shared_package)
    add("package.7e", package, std=True)
    add("edit_skill", edit_skill, std=True)
    add("interest_skill", interest_skill, std=True)
    add("interest_specialization", interest_specialization, std=True)
    add("talent_choice", talent_choice)
