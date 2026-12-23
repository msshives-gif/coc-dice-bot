"""The second game's commands and options the other modules leave out: /help, every sheet suggestion, a Critical Hit."""

SHEET_OPTIONS = ("test", "answer", "sheet", "fate session", "fate other", "wound damage", "wound critical",
                 "wound heal", "wound treat", "condition add", "condition remove", "fumble", "reload")


async def help_page(g):
    """The private guide, with the installation's table reminders."""
    await g.cmd("help")
    await g.cmd("help", who="third")


async def sheet_suggestions(g):
    """Each command's sheet option suggests the person's own sheets, by number or name."""
    await g.cmd("sheet", sheet=g.number("Amber"), name="Cedar")
    for command in SHEET_OPTIONS:
        await g.autocomplete(command, "sheet", "")
    for command in SHEET_OPTIONS:
        await g.autocomplete(command, "sheet", "ced")
    await g.autocomplete("wound damage", "sheet", "", who="third")
    await g.cmd("fumble", sheet=g.number("Amber"), feed=(3,))                 # a sheet named: its own
    await g.cmd("fumble", sheet=g.number("Birch"))                            # someone else's: refused


async def critical_hit(g):
    """A Critical Hit brings one Critical Wound even below the maximum (p. 214); with no place given the bot rolls it."""
    n = g.sheet()
    await g.cmd("wound damage", sheet=n, amount=2, critical_hit=True, feed=(3, 4))
    await g.cmd("wound damage", sheet=n, amount=2, location="Drum", critical_hit=True, feed=(4,))
    await g.cmd("wound damage", sheet=n, amount=0, critical_hit=True, feed=(5, 2))


def register(add):
    add("help", help_page)
    add("sheet-suggestions", sheet_suggestions)
    add("critical-hit", critical_hit)
