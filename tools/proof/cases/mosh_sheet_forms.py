"""Official form commands against invented private data and drawings."""
from cases._made import private
from cases.mosh_table import WARDEN, cast, scalar
from cases.mosh_ships import make, board
from mosh_sheet_form import blank, vessel


def register(add):
    for case in (exports, draft, refuse, create, update, stale, twice):
        add(case.__name__, case)


def install(g, *kinds):
    g.setup.append(["blanks", *kinds])
    g.game.prepare(g, g.setup)


def file(g, data):
    return g.r.Attachment("unrelated", data)


async def exports(g):
    install(g, "character", "ship")
    n = await cast(g)
    for who, path in (("hero", "pdf export"), (WARDEN, "warden pdf")):
        await g.cmd(path, sheet=n, who=who)
        assert ".pdf" in private(g)
    await g.cmd("pdf export", sheet=n, who="peer")
    assert ".pdf" not in private(g)
    ship = await make(g)
    await board(g, ship)
    await g.cmd("pdf export", sheet=ship)
    assert "/ship pdf" in private(g)
    await g.cmd("ship pdf", ship=ship)
    assert ".pdf" in private(g)
    await g.cmd("ship pdf", ship=ship, who="peer")
    assert ".pdf" not in private(g)


async def draft(g):
    install(g, "character")
    data = blank("character", {"Alias": "Hazel", "Trade": "Pond Singer", "Lilt": "51", "Hush": "odd",
                               "Kite_Bells": True, "Weather": "Sun", "Credits": "14", "Health": "7"})
    page = await g.cmd("pdf import", file=file(g, data))
    assert page.has("Details") and "odd" in private(g)
    assert tuple(g.db.execute("SELECT finished,health,notes FROM mosh_sheets").fetchone()) == (0, 7, "Weather\nSun")
    assert scalar(g, "SELECT code FROM mosh_skills") == "kite_bells"
    assert scalar(g, "SELECT score FROM mosh_scores") == 51
    assert scalar(g, "SELECT credits FROM mosh_accounts") == 14
    await g.cmd("pdf export")
    assert ".pdf" in private(g)


async def refuse(g):
    install(g)
    await g.cmd("pdf import", file=file(g, vessel()))
    assert "character.pdf" in private(g)
    install(g, "character", "ship")
    await g.cmd("pdf import", file=file(g, vessel()))
    assert "/ship import" in private(g)
    await g.cmd("pdf import", file=file(g, blank("character", renamed=True)))
    assert "original fields" in private(g)
    assert not scalar(g, "SELECT count(*) FROM characters")


async def create(g):
    install(g, "ship")
    await cast(g)
    data = file(g, vessel())
    await g.cmd("ship import", file=data)
    assert "Warden" in private(g)
    ask = await g.cmd("ship import", who=WARDEN, file=data)
    assert "Maple" in private(g) and "Elm" in private(g)
    assert not scalar(g, "SELECT count(*) FROM mosh_ships")
    await g.restart(ask, "Confirm", who=WARDEN)
    assert tuple(g.db.execute("SELECT hull,max_hull,fuel,max_fuel,others FROM mosh_ships").fetchone()) == (4, 5, 3, 9, 0)
    assert not scalar(g, "SELECT count(*) FROM mosh_ship_crew")
    assert scalar(g, "SELECT bonus FROM mosh_ship_items") == 2


async def preview(g):
    install(g, "ship")
    await cast(g)
    ship = await make(g)
    data = file(g, blank("ship", {"Cargo": "Blue ink", "Beacon": True}))
    ask = await g.cmd("ship import", who=WARDEN, file=data, ship=ship)
    assert "Blue ink" in private(g)
    return ship, ask


async def update(g):
    _, ask = await preview(g)
    await g.restart(ask, "Confirm", who=WARDEN)
    assert scalar(g, "SELECT cargo FROM mosh_ships") == "Blue ink"
    assert any(not m["private"] and "Blue ink" in m["content"] for m in g.line["messages"])


async def stale(g):
    ship, ask = await preview(g)
    await g.cmd("ship set", ship=ship, cargo="Red ink", who=WARDEN)
    await g.press(ask, "Confirm", who=WARDEN)
    assert "changed" in private(g)
    assert scalar(g, "SELECT cargo FROM mosh_ships") == "Red ink"


async def twice(g):
    _, ask = await preview(g)
    address = g.address(*ask.get("Confirm"))
    await g.perform(WARDEN, dict(press=address, overlap=dict(press=address, actor=WARDEN),
                                 overlap_followup=True, overlap_channel=True))
    assert scalar(g, "SELECT count(*) FROM events WHERE kind='ship_import'") == 1
