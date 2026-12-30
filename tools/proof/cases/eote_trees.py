"""Drawings, eligibility, old entries, corrections and experience on invented sheets."""
from cases import _housekeeping
from cases.eote_advancement import buy, funds, purchase, section
from cases.eote_campaign import GM, cast
from cases.eote_controls import attempt, then
from cases.eote_table import edit, messages, private, ready, reopen, scalar, setup, train


async def details(g, names, career="Weaver"):
    return await edit(g, await reopen(g), "Details", "Pip", "Moth", career, names, "")


async def start(g, names="Spindle", career="Weaver"):
    await ready(g)
    await funds(g)
    return await details(g, names, career)


async def menu(g, label="Buy talent"):
    return await g.press(await section(g), label)


async def select(g, post, label):
    options = post.get(g.r.MENU)[2].options
    index, = [i for i, opt in enumerate(options) if opt.label.startswith(label)]
    return await g.option(post, g.r.MENU, index)


async def accept(g, prompt):
    assert prompt.has("Confirm"), messages(g)
    return await g.press(prompt, "Confirm")


async def box(g, number, name=None):
    post = await menu(g)
    if name:
        post = await select(g, post, name)
    r, c = divmod(number-1, 4)
    return await select(g, post, f"Row {r+1} · column {c+1}")


async def talent(g, index=0):
    return await g.option(await section(g, "Talents"), g.r.MENU, index)


async def drawing(g, index=0):
    return await g.option(await section(g, "Talent trees"), g.r.MENU, index)


async def path(g):
    await start(g)
    await accept(g, await box(g, 2))
    await accept(g, await box(g, 6))
    await accept(g, await box(g, 5))
    await accept(g, await box(g, 9))
    assert scalar(g, "SELECT experience FROM eote_sheets") == 277
    await talent(g, 2)
    leaf = await g.press(await talent(g, 3), "Remove talent")
    assert scalar(g, "SELECT count(*) FROM eote_talents") == 4
    await accept(g, leaf)
    warning = await g.press(await talent(g, 1), "Remove talent")
    assert "Row 2 · column 1" in messages(g), messages(g)
    await g.press(warning, "Cancel")
    assert scalar(g, "SELECT count(*) FROM eote_talents") == 3
    await accept(g, await g.press(await talent(g, 1), "Remove talent"))
    await talent(g, 1)
    await drawing(g)
    body = messages(g)
    assert all(mark in body for mark in ("!Ember", "#Cinder", "+Quill", ".Gale", "No path"))
    assert scalar(g, "SELECT experience FROM eote_sheets") == 277
    await accept(g, await g.option(await g.press(await drawing(g), "Buy talent here"), g.r.MENU))
    assert "#Moss" in messages(g)
    await talent(g, 2)
    setup(g, "correct_box")
    await drawing(g)
    assert "Saved Moss, now Fern" in messages(g)
    setup(g, "restore")
    await details(g, "Dapple")
    await section(g, "Talents")
    assert "missing from Details" in messages(g)
    await drawing(g)
    assert "outside your career" in messages(g)


async def shared(g):
    await start(g, "Loom, Spindle, Bobbin")
    for name in ("Spindle", "Bobbin"):
        for number in (1, 2):
            prompt = await box(g, number, name)
            if name == "Bobbin":
                assert ("rank 1 → 2" if number == 1 else "Free") in messages(g)
            await accept(g, prompt)
    assert scalar(g, "SELECT sum(paid) FROM eote_talents") == 6
    rows = await section(g, "Talents")
    options = rows.get(g.r.MENU)[2].options
    assert [o.description for o in options if "Moss" in o.label] == ["Spindle", "Bobbin"]
    form = await select(g, await menu(g), "Loom")
    await g.fill(form, "Hush", "Spindle", "1")
    assert "choose the box" in messages(g)
    for label in ("Moss", "Cinder", "Unknown"):
        form = await g.press(await drawing(g), "Buy talent here")
        await accept(g, await g.fill(form, label, "Loom", "1"))
    assert scalar(g, "SELECT sum(paid) FROM eote_talents") == 10
    await details(g, "Loom, Yarn")
    await purchase(g, "Buy talent", "Moss", "Bobbin", "1")
    assert "list it in Details first" in messages(g)
    await purchase(g, "Buy talent", "Unknown", "Yarn", "1")
    assert "Confirm another rank" in messages(g) and "Confirm unranked" in messages(g)


async def passage(g):
    await start(g, "Spindle, Bobbin")
    await accept(g, await box(g, 2, "Spindle"))
    await drawing(g, 1)
    assert "=Cinder" in messages(g) and "+Thorn" in messages(g)
    await accept(g, await box(g, 6, "Bobbin"))
    assert scalar(g, "SELECT count(*) FROM eote_talents") == 2
    await g.press(await talent(g), "Remove talent")
    assert "Bobbin" in messages(g) and "Row 2 · column 2" in messages(g)


async def already_marked(g):
    await start(g, "Bobbin", "Cloud")
    await accept(g, await g.press(await section(g), "Mark career skills"))
    await details(g, "Spindle")
    await accept(g, await select(g, await menu(g, "Buy specialisation"), "Bobbin"))
    assert "already marked" in messages(g)
    assert not (await section(g)).get("Mark career skills")[2].disabled


async def blocked(g):
    await start(g)
    page = await section(g)
    setup(g, "bad_menu")
    forced = await g.press(page, "Buy talent")
    await select(g, forced, "Row 2 · column 1")
    private(g)
    assert "No linked neighbour" in messages(g) and "Quill" in messages(g)
    stale = await menu(g)
    await accept(g, await box(g, 1))
    await g.option(stale, g.r.MENU)
    assert "changed" in messages(g)
    page = await section(g)
    setup(g, "bad_menu")
    await select(g, await g.press(page, "Buy talent"), "Row 1 · column 1")
    assert "already held" in messages(g)
    post = await menu(g)
    setup(g, "correct_box")
    await g.option(post, g.r.MENU)
    assert "prices changed" in messages(g)
    setup(g, "restore")
    prompt = await box(g, 2)
    setup(g, "tree_price")
    await g.press(prompt, "Confirm")
    assert scalar(g, "SELECT count(*) FROM eote_talents") == 1
    setup(g, "restore")
    await funds(g, "0")
    await box(g, 3)
    assert "exceeds" in messages(g)


async def old(g):
    await start(g, "Spindle, Bobbin")
    setup(g, "without_trees")
    await purchase(g, "Buy specialisation", "Spindle", "1")
    await buy(g, "Buy talent", "cinder", "spindle", "1")
    await buy(g, "Buy talent", "Thorn", "Spindle", "2")
    await buy(g, "Buy talent", "Sky", "Spindle", "4")
    await buy(g, "Buy talent", "Moss", "Bobbin", "1")
    await g.press(await purchase(g, "Buy talent", "Moss", "Spindle", "1"), "Confirm unranked")
    setup(g, "restore")
    await drawing(g, 1)
    await drawing(g)
    assert "#Cinder" in messages(g) and "+Quill" in messages(g) and "no rank" in messages(g)
    unknown = await talent(g, 2)
    assert unknown.get("Place on tree")[2].disabled and "missing from the talent list" in messages(g)
    return await talent(g, 1)


async def place(g):
    row = await old(g)
    assert "Several boxes" in messages(g)
    for i in (0, 3, 4):
        await talent(g, i)
    before = scalar(g, "SELECT experience FROM eote_sheets")
    prompt = await g.option(await g.press(row, "Place on tree"), g.r.MENU, 1)
    await accept(g, prompt)
    assert scalar(g, "SELECT box FROM eote_talents WHERE name='Thorn'") == 8
    assert scalar(g, "SELECT experience FROM eote_sheets") == before
    await drawing(g)
    assert "!Thorn" in messages(g)


async def specs(g):
    await start(g)
    await train(g, 0, 1)
    for name, balance in (("Bobbin", 284), ("Dapple", 256)):
        await accept(g, await select(g, await menu(g, "Buy specialisation"), name))
        assert scalar(g, "SELECT experience FROM eote_sheets") == balance
    assert scalar(g, "SELECT count(*) FROM eote_skills WHERE career_skill=1") == 7
    assert scalar(g, "SELECT sum(rank) FROM eote_skills") == 1
    form = await select(g, await menu(g, "Buy specialisation"), "Other")
    await accept(g, await g.fill(form, "Loom", "0"))
    assert scalar(g, "SELECT experience FROM eote_sheets") == 220
    await details(g, "Spindle", "Cloud")
    await accept(g, await g.press(await section(g), "Mark career skills"))
    assert scalar(g, "SELECT count(*) FROM eote_skills") == 10
    prompt = await select(g, await menu(g, "Buy specialisation"), "Bobbin")
    assert "Career not recognised" in messages(g) and "Weaver" in messages(g)
    await accept(g, prompt)
    assert scalar(g, "SELECT experience FROM eote_sheets") == 200
    await details(g, "")
    await menu(g, "Buy specialisation")
    assert "free first" in messages(g)
    for names, text in (("X"*99, "Shorten"), ("Spindle", "exceeds")):
        await details(g, names)
        await funds(g, "0")
        await select(g, await menu(g, "Buy specialisation"), "Glaze")
        assert text in messages(g)
    for name, text in (("Spindle", "Already listed"), ("Glaze", "installed")):
        form = await select(g, await menu(g, "Buy specialisation"), "Other")
        await g.fill(form, name, "1")
        assert text in messages(g)


async def mark(g):
    await start(g, "Spindle, Bobbin")
    await accept(g, await g.press(await section(g), "Mark career skills"))
    assert scalar(g, "SELECT sum(career_skill) FROM eote_skills") == 14
    assert scalar(g, "SELECT sum(rank) FROM eote_skills") == 0
    assert (await section(g)).get("Mark career skills")[2].disabled
    await details(g, "Loom", "Veil")
    assert (await section(g)).get("Mark career skills")[2].disabled


async def audience(g):
    n = await cast(g)
    await details(g, "Spindle, Loom")
    await drawing(g)
    page = await g.cmd("gm sheet", sheet=n, who=GM)
    rows = await g.press(page, "Talent trees", who=GM)
    view = await g.option(rows, g.r.MENU, who=GM)
    assert not view.has("Buy talent here") and "~Moss" in messages(g)
    compact = await g.press(view, "List view", who=GM)
    check_list(g)
    assert not compact.has("Buy talent here") and "Only you" in messages(g)
    compact = await g.restart(compact, "Grid view", who=GM)
    check_list(g)
    assert not compact.has("Buy talent here") and "Only you" in messages(g)
    grid = await g.press(compact, "Grid view", who=GM)
    assert not grid.has("Buy talent here") and "~Moss" in messages(g)
    await details(g, "Spindle, Bobbin, Dapple, Glaze, Bud, Mist, Quilt, Fern, " + "X"*44)
    post = await section(g, "Talent trees")
    for index in range(9):
        await g.option(post, g.r.MENU, index)
    await drawing(g)
    assert "~Moss" in messages(g)
    assert max(len(m.get("content", "")) for m in g.line["messages"]) < 2000


async def carry(g):
    await start(g)
    await accept(g, await box(g, 1))
    n = _housekeeping.sheet(g)
    await g.cmd("sheet", sheet=n, name="Birch")
    await g.press(await _housekeeping.card(g, n), "Archive")
    await g.press(await _housekeeping.card(g, n), "Restore")
    setup(g, "move_progress")
    await g.cmd("sheet", sheet=n, who="peer")
    assert scalar(g, "SELECT count(*) FROM eote_talents WHERE code='moss' AND spec='spindle' AND box=1") == 2


async def choices(g):
    """Try all positions on each new menu, including alternative routes to the same prompt."""
    await start(g)
    for names in ("Loom", "Spindle", "Spindle, Bobbin", "Spindle, Bobbin, Dapple"):
        await details(g, names)
        post = await menu(g, "Buy specialisation")
        for i in range(len(post.get(g.r.MENU)[2].options)):
            await g.option(post, g.r.MENU, i)
    await details(g, "Spindle, Loom")
    await g.option(await menu(g), g.r.MENU, 1)
    await details(g, "Loom, Spindle, Bobbin")
    await drawing(g, 1)
    await drawing(g, 2)
    await details(g, "Spindle")
    await funds(g, "999")
    for number in (2, 6, 5, 9, 1, 3, 4, 7, 8, *range(10, 21)):
        page = await menu(g)
        for i in range(len(page.get(g.r.MENU)[2].options)):
            await g.option(page, g.r.MENU, i)
        await accept(g, await box(g, number))
    await menu(g)
    assert "Every reachable box" in messages(g)
    compact = await g.press(await drawing(g), "List view")
    await g.press(compact, "Buy talent here")
    check_list(g)
    assert "Every reachable box" in messages(g)


async def legacy(g):
    await start(g)
    setup(g, "without_trees")
    await g.option(await g.cmd("help"), g.r.MENU, 10)
    await buy(g, "Buy talent", "Cinder", "Spindle", "1")
    await buy(g, "Buy talent", "Cinder", "Spindle", "1")
    await buy(g, "Buy talent", "Windchime", "Spindle", "5")
    await details(g, "Spindle, SPINDLE")
    await purchase(g, "Buy talent", "Moss", "spindle", "1")
    assert "SPINDLE row 1" in messages(g)
    await details(g, "Spindle")
    setup(g, "restore")
    for i in range(3):
        await talent(g, i)
    assert "Another entry" in messages(g) and "No such box" in messages(g) and "No vacant" in messages(g)
    await g.option(await g.cmd("help"), g.r.MENU, 10)
    assert all(word in messages(g) for word in ("Place on tree", "Talent trees", "Buy talent here"))


def check_list(g):
    parts = [m["content"] for m in g.line["messages"] if m.get("content")]
    text = "\n".join(parts)
    assert "```" not in text and "Pip" in text and all(len(part) <= 2000 for part in parts)
    lines = [line for line in text.splitlines() if line.startswith("**") and " XP · " in line]
    assert [line[2:4] for line in lines] == [f"{r}{c}" for r in range(1, 6) for c in "ABCD"]
    return text


async def phone(g):
    await start(g, "Spindle, Bobbin, Dapple, Glaze, Loom")
    view = await g.press(await drawing(g), "List view")
    check_list(g)
    for i, name in enumerate(("Bobbin", "Dapple", "Glaze"), 1):
        view = await g.option(view, g.r.MENU, i)
        assert name in check_list(g) and view.has("Grid view")
    typed = await g.option(view, g.r.MENU, 4)
    assert not typed.has("List view") and not typed.has("Grid view")
    view = await g.option(typed, g.r.MENU, 0)
    assert "Spindle" in check_list(g)
    await g.press(view, "View sheet")
    await funds(g, "2")
    picker = await select(g, await menu(g), "Bobbin")
    assert "**1B +** Cinder · 2 XP · top" in check_list(g)
    narrow = await accept(g, await select(g, picker, "Row 1 · column 2"))
    text = check_list(g)
    assert narrow.has("Grid view") and "**1B #** Cinder" in text
    assert "reachable 4 · affordable 0" in text and "**2B ~** Thorn · 6 XP · via 1B" in text
    narrow = await g.restart(narrow, "Buy talent here")
    check_list(g)
    assert narrow.has("Grid view") and "Bobbin" in messages(g)
    typed = await g.option(narrow, g.r.MENU, 4)
    assert not typed.has("List view") and not typed.has("Grid view") and "Loom" in messages(g)
    narrow = await g.option(typed, g.r.MENU, 1)
    assert narrow.has("Grid view") and "**1B #** Cinder" in check_list(g)
    options = await g.press(narrow, "Buy talent here")
    check_list(g)
    choice = options.get(g.r.MENU)[2].options[-1]
    assert "rank 1" in choice.description and "Cinder" in choice.description
    await select(g, options, "Row 2 · column 2")
    assert "exceeds" in messages(g)
    await g.press(narrow, "Grid view")
    assert (await drawing(g, 1)).has("List view") and "#Cinder" in messages(g)


async def path_changed(g, compact=False):
    await start(g)
    await accept(g, await box(g, 2))
    tree = await drawing(g)
    if compact:
        tree = await g.press(tree, "List view")
    menu = await g.press(tree, "Buy talent here")
    prompt = await select(g, menu, "Row 2 · column 2")
    await accept(g, await g.press(await talent(g), "Remove talent"))
    if compact:
        await details(g, "Bobbin, Spindle")
    rows = await g.restart(prompt, "Confirm") if compact else await accept(g, prompt)
    assert rows.has("Buy talent here") and "No talent bought. No XP spent." in messages(g)
    assert "This list changed" not in messages(g)
    if compact:
        assert "Spindle" in check_list(g) and "**2B .** Quill" in messages(g)
    else:
        assert rows.has("List view") and ".Quill" in messages(g)
    assert "path" in messages(g) and "Quill" in messages(g)
    assert scalar(g, "SELECT count(*) FROM eote_talents") == 0
    assert scalar(g, "SELECT experience FROM eote_sheets") == 298


async def reordered(g):
    await start(g, "Spindle, Bobbin")
    prompt = await box(g, 1, "Bobbin")
    await details(g, "Bobbin, Spindle")
    await accept(g, await accept(g, prompt))
    assert "▸ #1 Bobbin" in messages(g) and "#Moss" in messages(g)
    compact = await g.press(await drawing(g), "List view")
    prompt = await select(g, await g.press(compact, "Buy talent here"), "Row 1 · column 2")
    await details(g, "Spindle, Bobbin")
    saved = await g.restart(await accept(g, prompt), "Confirm")
    assert saved.has("Grid view") and "Bobbin" in check_list(g) and "**1B #** Cinder" in messages(g)
    assert scalar(g, "SELECT count(*) FROM eote_talents WHERE spec='bobbin'") == 2
    await details(g, "Spindle, Loom")
    prompt = await g.fill(await select(g, await menu(g), "Loom"), "Wisp", "loom", "1")
    await details(g, "LOOM, Spindle")
    await accept(g, await accept(g, prompt))
    assert "▸ #1 LOOM" in messages(g)
    prompt = await box(g, 1, "Spindle")
    await details(g, "Loom")
    await accept(g, prompt)
    assert "tree is no longer on the sheet" in messages(g)
    assert scalar(g, "SELECT experience FROM eote_sheets") == 294


async def many(g):
    return await start(g, "Spindle, Loom")


async def cut(g):
    await start(g)
    for number in (2, 6):
        await accept(g, await box(g, number))
    return await g.press(await talent(g), "Remove talent")


async def typed_here(g):
    await many(g)
    return await drawing(g, 1)


async def typed_prompt(g):
    return await g.fill(await g.press(await typed_here(g), "Buy talent here"), "Cinder", "Loom", "1")


async def manual_prompt(g):
    await start(g, "Loom")
    return await purchase(g, "Buy talent", "Wisp", "Loom", "1")


def register(add):
    for case in (path, shared, passage, already_marked, blocked, place, specs, mark, audience, carry, choices, legacy):
        add(case.__name__, case)

    def control(key, reach, caption, fields=None):
        for fresh in (True, False):
            add(key + (".fresh" if fresh else ".used"), attempt(reach, caption, "hero", fresh, fields))

    rows = then(start, "Talent trees")
    selected = then(rows, None)
    add("phone", phone)
    add("path_changed", path_changed)
    add("path_changed_list", path_changed, True)
    add("reordered", reordered)
    control("narrow", selected, "List view")
    control("grid", then(selected, "List view"), "Grid view")
    control("manual", manual_prompt, "Confirm")
    advance = then(start, "Advancement")
    boxes = then(advance, "Buy talent")
    here = then(selected, "Buy talent here")
    placement = then(old, "Place on tree")
    control("open", start, "Talent trees")
    control("drawing", rows, None)
    control("back", selected, "View sheet")
    control("here", selected, "Buy talent here")
    control("here.form", typed_here, "Buy talent here", ("Cinder", "Loom", "1"))
    control("list", then(then(many, "Advancement"), "Buy talent"), None)
    control("boxes", boxes, None)
    control("here.boxes", here, None)
    control("marks", advance, "Mark career skills")
    control("placing", old, "Place on tree")
    control("positions", placement, None)
    control("special", then(advance, "Buy specialisation"), None)
    for key, reach in (("mark", then(advance, "Mark career skills")), ("box", then(boxes, None)),
                       ("here", then(here, None)), ("place", then(placement, None)),
                       ("typed", typed_prompt), ("remove", cut)):
        for button in ("Confirm", "Cancel"):
            control(key + "." + button, reach, button)
