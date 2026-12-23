"""Sheets, from tests/im_screens.py (make_sheet, several_sheets, the copy and the delete in outside)."""

ADD = "+1 SL · 1 ordinary Fate"
FACES = (8, 6)


async def make_sheet(g):
    """A new sheet through its forms: a score, the Fate points, Finish and its confirmation."""
    page = await g.cmd("sheet", name="Hazel")
    menu = await g.press(page, "Edit")
    form = await g.press(menu, "Characteristics 1 · Spark")
    await g.fill(form, "44", "", "", "", "")
    page = await g.cmd("sheet", sheet=g.number("Hazel"))
    menu = await g.press(page, "Edit")
    form = await g.press(menu, "Fate")
    await g.fill(form, "9", "9", "6")
    page = await g.cmd("sheet", sheet=g.number("Hazel"))
    prompt = await g.press(page, "Finish")
    await g.press(prompt, "Confirm")
    await g.cmd("sheet", sheet=g.number("Hazel"))


async def details(g):
    """The editor's other forms (details, advances, wounds) and each page of the sheet."""
    page = await g.cmd("sheet", sheet=g.number("Amber"))
    menu = await g.press(page, "Edit")
    form = await g.press(menu, "Character details")
    await g.fill(form, "Amber", "left", "Quick hands", "A note")
    form = await g.press(menu, "Advances 1 · Whistling")
    await g.fill(form, "2", "", "", "", "")
    form = await g.press(menu, "Wounds")
    await g.fill(form, "3")
    view = await g.press(menu, "View sheet")
    while view.has("Next"):
        view = await g.press(view, "Next")
    await g.press(view, "Previous")


async def specialisations(g):
    """The Specialisations section (tests/im_gear.py::specialisations): add a row, a refused edit (a subject this
    one cannot take), a valid edit of the same row, a second row and its edit, and the removal of the first."""
    n = g.number("Amber")
    section = await g.section(n, "Specialisations")
    added = await g.fill(await g.press(section, "Add a specialisation"), "Whistling", "Lilt", "", "1")
    first = g.last("im_specialisations", "specialisation_id", character_id=n)
    await g.fill(await g.press(added, "Edit"), "Whistling", "Lilt", "tin", "2")        # refused: no subject here
    edited = await g.fill(await g.press(added, "Edit"), "Whistling", "Lilt", "", "2")
    second = await g.fill(await g.press(edited, "Add a specialisation"), "Kiting", "Tails", "", "1")
    await g.fill(await g.press(second, "Edit"), "Kiting", "Tails", "", "3")
    chosen = await g.press(second, g.r.MENU, value=first)
    await g.press(await g.press(chosen, "Remove"), "Confirm")            # the removal asks first (f0b86bb)
    await g.cmd("test", subject="Kiting (Tails)", sheet=n, feed=(8, 6))


async def several_sheets(g):
    """Suggestions across sheets: names that share a word, an unfinished sheet, twins, long rows."""
    await g.cmd("sheet", sheet=g.number("Amber"), name="Cedar")
    current = "Cedar"
    for sheet, typed in (("Parkside", "park"), ("Spark", "spark"), ("Cedar", "spa")):
        g.fixture("rename", current, sheet)
        current = sheet
        await g.autocomplete("test", "subject", typed)
    await g.autocomplete("answer", "subject", "ceDa")
    g.fixture("finished", "Cedar", 0)
    await g.autocomplete("test", "subject", "Spark")
    await g.autocomplete("answer", "subject", "Spark", sheet=g.number("Cedar"))
    for command in ("test", "answer", "sheet"):
        await g.autocomplete(command, "sheet", "Cedar")
    g.fixture("finished", "Cedar", 1)
    g.fixture("rename", "Cedar", "Amber")
    await g.autocomplete("test", "subject", "Spark")
    g.fixture("rename", "Amber", "Cedar")        # the newer Amber, the copy
    g.fixture("score", "Cedar", "Sp", 52)
    choices = await g.autocomplete("test", "subject", "kITing")
    await g.autocomplete("test", "subject", "Pattern")
    await g.autocomplete("test", "subject", "Pattern 7")
    await g.autocomplete("test", "subject", "Spark", sheet=g.number("Amber"))
    await g.cmd("test", subject=choices[1], feed=FACES)
    await g.cmd("test", subject=choices[1], who="peer")
    await g.cmd("test", subject="Spark", opposed=True, who="peer", feed=FACES)
    number = g.last("contests", "contest_id")
    await g.cmd("test", subject=choices[1], sheet=g.number("Amber"))
    await g.cmd("answer", contest=number, subject=choices[1], sheet=g.number("Amber"))
    drumming = await g.autocomplete("answer", "subject", "Drumming")
    await g.cmd("answer", contest=number, subject=drumming[1])
    prompt = await g.cmd("answer", contest=number, subject=drumming[1], sheet=g.number("Cedar"))
    await g.press(prompt, "Confirm", feed=FACES)
    punctuated = await g.autocomplete("test", "subject", "[A.B]-1")
    await g.cmd("test", subject=punctuated[1], sheet=g.number("Cedar"), feed=FACES)
    g.fixture("rename", "Cedar", "Cedar" * 14)
    g.fixture("specialisation", "Cedar" * 14, "Kiting", "S" * 32, "T" * 32, 1)
    row = await g.autocomplete("test", "subject", "T" * 32)
    await g.cmd("test", subject=row[0], feed=FACES)
    g.fixture("rename", "Amber", "Cedar" * 14)
    g.fixture("score", "Cedar" * 14, "Sp", 44)
    await g.autocomplete("test", "subject", "Pattern 69")


async def copy_and_delete(g):
    """A copy, the choice it asks for, the list, and an old offer on a deleted sheet."""
    copied = await g.cmd("sheet", sheet=g.number("Amber"), name="Cedar")
    await g.cmd("test", subject="Spark")
    await g.cmd("sheet")
    await g.autocomplete("sheet", "sheet", "")
    post = await g.cmd("test", sheet=g.number("Cedar"), subject="Spark", feed=FACES)
    prompt = await g.press(copied, "Delete")
    await g.press(prompt, "Confirm")
    await g.press(post, ADD)
    await g.cmd("sheet")


async def collection(g):
    """The list of sheets pages by eighteen, and each entry opens its sheet."""
    for i in range(19):
        await g.cmd("sheet", name=f"Spare {i}", who="third")
    listing = await g.cmd("sheet", who="third")
    later = await g.press(listing, "Next", who="third")
    await g.press(later, "Previous", who="third")
    await g.press(listing, "~Spare 3", who="third")


async def names(g):
    """A name too long or blank is refused; a copy of someone else's sheet is refused."""
    await g.cmd("sheet", name="N" * 71)
    await g.cmd("sheet", name="   ")
    await g.cmd("sheet", sheet=g.number("Birch"), name="Mine now")


def register(add):
    for name, fn in (("make", make_sheet), ("details", details), ("specialisations", specialisations), ("several", several_sheets),
                     ("copy-and-delete", copy_and_delete), ("collection", collection), ("names", names)):
        add(name, fn)
