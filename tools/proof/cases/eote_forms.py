"""Only invented bindings and file bytes cross the offline attachment boundary."""
from cases._made import private
from cases.eote_campaign import cast, GM
from cases.eote_table import scalar, setup
from eote_sheet_form import blank


def register(add):
    for case in (exports, draft, refuse):
        add(case.__name__, case)


def file(g, data):
    return g.r.Attachment("parcel", data)


async def exports(g):
    n = await cast(g)
    setup(g, "form")
    await g.cmd("pdf export", sheet=n)
    assert ".pdf" in private(g)
    await g.cmd("cast pdf", who=GM, sheet=n)
    assert ".pdf" in private(g)
    for route in ("pdf export", "cast pdf"):
        await g.cmd(route, who="peer", sheet=n)
        assert ".pdf" not in private(g)


async def draft(g):
    setup(g, "form")
    data = blank({"Alias": "Sprout", "Family": "Bee", "Job": "Tailor", "Cuts": "5", "Capacity": "4",
                  "Root": "2", "Padding": "6", "Mist": "bad", "Trade 0": "Y", "Knot 0-1": True,
                  "Cloth 0": "Green"})
    editor = await g.cmd("pdf import", file=file(g, data))
    assert editor.has("Details") and "bad" in private(g)
    assert tuple(g.db.execute("SELECT finished,wounds,soak_extra,notes FROM eote_sheets").fetchone()) == (
        0, 5, 4, "Cloth 0\nGreen")
    assert tuple(g.db.execute("SELECT code,rank,career_skill FROM eote_skills").fetchone()) == ("kite_mending", 1, 1)
    await g.cmd("pdf export")
    assert ".pdf" in private(g)
    await g.restart(editor, "Details")


async def refuse(g):
    for condition, expected in (("missing_blank", "character.pdf"), ("missing_map", "eote-content.json"),
                                ("mismatch", "correct sheet_forms"), ("form", "original editable")):
        setup(g, condition)
        await g.cmd("pdf import", file=file(g, blank(renamed=True)))
        assert expected in private(g), private(g)
    assert not scalar(g, "SELECT count(*) FROM characters")
