"""An invented form carried through the command, its private review and the party post."""
import json
from types import SimpleNamespace

from cases.im_controls import five
from cases.im_patron import GM, hidden, start

FILLED = {"PATRON NAME": "Lark", "FACTION": "Lantern Guild", "DUTY": "Lamplighter",
          "MOTIVATION": "Shelter", "DEMEANOUR": "Patient", "PAY GRADE": "Tin",
          "BOONS": "Spare Wick\nSignal Bell", "LIABILITIES": "Brass Shadow\n-",
          "NOTES 1": "Bridge", "NOTES 2": "Violet\n---\nSaffron",
          "FACTION 1": "Orchard", "INFL 1": "+3", "FACTION 11": "Thorns", "INFL 11": "-6",
          "CONTACTS 11": "[contact] Quill", "INTEL 11": "Raven"}


PARTY = {"NOTES 2": "", "LIABILITIES": "", "CONTACTS 11": "", "INTEL 11": "",
         "FACTION 11": "", "INFL 11": ""}


def private(g):
    assert all(m.get("private") for m in g.line["messages"] if m["kind"] != "defer")


def upload(g, changes=None, who=GM):
    from im_patron_form import form
    return g.cmd("patron", sheet=g.r.Attachment("example", form({**FILLED, **(changes or {})})), who=who)


async def create(g):
    ask = await upload(g)
    private(g)
    assert not g.db.execute("SELECT 1 FROM im_patrons WHERE campaign_id=(SELECT max(campaign_id) FROM campaign_records)").fetchone()
    post = await g.press(ask, "Confirm", who=GM)
    hidden(g)
    assert g.shows("preparing the patron privately")
    return post.private()


async def finish(g, draft):
    post = await g.press(draft, "Done with Boons", who=GM)
    for i in (0, 1, 10):
        post = await g.press(post, "Resolve the flagged rows before accepting or finishing.", value=f"keep:{i}", who=GM)
    post = await g.press(post, "Accept rows", who=GM)
    ask = await g.press(post, "Finish", who=GM)
    return await g.press(ask, "Confirm", who=GM)


async def exchange(g):
    await start(g, ("hero", "Amber"))
    await upload(g, who="hero")
    assert g.shows("current GM")
    draft = await create(g)
    await g.cmd("patron")
    assert g.shows("working in private")
    await g.press(draft, "GM sheet", who=GM)
    private(g)
    assert any("draft.pdf" in f["name"] for m in g.line["messages"] for f in m.get("files", ()))
    post = await finish(g, draft)
    hidden(g)
    await g.press(post, "Sheet (PDF)")
    private(g)
    assert any(f["name"] == "Lark - Party sheet.pdf" for m in g.line["messages"] for f in m.get("files", ()))
    reader = await g.press(post, "View patron")
    assert not reader.has("GM sheet")
    await g.press(reader, "Sheet (PDF)")
    private(g)
    assert any(f["name"] == "Lark - Party sheet.pdf" for m in g.line["messages"] for f in m.get("files", ()))
    await g.press(post, "GM view")
    assert g.shows("current GM")
    private(g)
    view = await g.press(post, "GM view", who=GM)
    await g.press(view, "GM sheet")
    private(g)
    assert not any(m.get("files") for m in g.line["messages"])
    await g.perform(GM, dict(press=g.address(*view.get("GM sheet")), refuse_once="followup"))
    assert not any(m.get("files") for m in g.line["messages"])
    private(g)
    await g.press(view, "GM sheet", who=GM)
    private(g)
    assert any(f["name"] == "Lark - GM sheet.pdf" for m in g.line["messages"] for f in m.get("files", ()))
    before = g.last("im_patrons", "revision")
    ask = await upload(g)
    assert g.shows("Nothing changed")
    await g.press(ask, "Confirm", who=GM)
    assert g.last("im_patrons", "revision") == before
    secret = g.last("im_patrons", "gm_data")
    edited = await upload(g, {**PARTY, "INFL 1": "+1", "FACTION 5": "Orchard", "INFL 5": "+2"})
    assert g.shows("Public fields only") and g.shows("party copy with edited rows")
    await g.press(edited, "Everything", who=GM)
    assert g.shows("Will replace · INFL 1") and g.shows("Will fill · FACTION 5, INFL 5")
    private(g)
    ask = await upload(g, {**PARTY, "PATRON NAME": "Wren"})
    assert g.shows("Public fields only") and g.shows("entire live grid") and not g.shows("Raven")
    assert g.shows("PATRON NAME · was\n│ Lark") and g.shows("PATRON NAME · will be\n│ Wren")
    private(g)
    replacement = await g.press(ask, "Everything", who=GM)
    assert g.shows("Will clear · LIABILITIES, GM notes, More GM notes") and g.shows("INTEL 11 · was\n│ Raven")
    private(g)
    await g.press(ask, "Confirm", who=GM)  # The first preview still means public fields only.
    assert g.last("im_patrons", "gm_data") == secret
    hidden(g)
    await g.press(replacement, "Confirm", who=GM)
    assert g.shows("changed") and g.last("im_patrons", "gm_data") == secret
    before += 1
    ask = await upload(g, {"PATRON NAME": "Kite", "NOTES 2": "Fresh\r\n---  \r\n"})
    assert g.shows("Everything") and g.shows("Will clear · More GM notes")
    assert g.shows("GM notes · was\n│ Violet") and g.shows("More GM notes · was\n│ Saffron")
    private(g)
    public_only = await g.press(ask, "Public fields only", who=GM)
    assert not g.shows("Saffron") and public_only.has("Everything")
    reply = await g.press(ask, "Confirm", who=GM)
    hidden(g)
    assert any("updated the patron. · Name" in m.get("content", "") for m in g.line["messages"] if not m.get("private"))
    assert reply.has("View patron") and g.last("im_patrons", "revision") == before + 1
    gm_line, public_line = g.db.execute(
        "SELECT gm_line,public_line FROM im_patron_history ORDER BY revision DESC LIMIT 1").fetchone()
    assert "Violet" in gm_line and "Saffron" in gm_line and "Saffron" not in public_line
    await g.press(ask, "Confirm", who=GM)
    assert g.shows("changed") and g.last("im_patrons", "revision") == before + 1
    ask = await upload(g, {"PATRON NAME": "Kite", "NOTES 2": "Violet", "INTEL 11": "Saffron"})
    await g.press(ask, "Confirm", who=GM)
    hidden(g)
    public = [m for m in g.line["messages"] if not m.get("private")]
    assert any(m.get("content", "").endswith("updated the patron.") for m in public)
    assert "Saffron" not in str(public) and "INTEL" not in str(public)
    ask = await upload(g, {**PARTY, "PATRON NAME": "Kite"})
    replace = await g.press(ask, "Everything", who=GM)
    await g.press(replace, "Confirm", who=GM)
    hidden(g)
    assert json.loads(g.last("im_patrons", "gm_data"))["rows"] == []
    assert json.loads(g.last("im_patrons", "choices"))["starting"] == [["Orchard", 3]]
    gm_line, public_line = g.db.execute(
        "SELECT gm_line,public_line FROM im_patron_history ORDER BY revision DESC LIMIT 1").fetchone()
    for name in ("Brass Shadow", "Quill", "Saffron", "-6"):
        assert name in gm_line and name not in public_line


async def draft_changes(g):
    await start(g)
    ask = await upload(g, PARTY)
    assert g.shows("GM’s part is still to do") and not g.shows("INFL 1")
    await g.press(ask, "Confirm", who=GM)
    assert json.loads(g.last("im_patrons", "gm_data"))["rows"] == []
    hidden(g)
    ask = await upload(g, {"DUTY": "Glassblower", "BOONS": "Spare Wick\nApple Cart"})
    assert g.shows("drop the old grant")
    ask = await g.press(ask, "Resolve this entry", value="drop", who=GM)
    assert g.shows("Duty grant · will be\n│ Blue Lens") and g.shows("Extra Boons · will be\n│ Apple Cart")
    await g.press(ask, "Confirm", who=GM)
    assert g.last("im_patron_history", "revision") == 2
    assert g.db.execute("SELECT public_line FROM im_patron_history WHERE revision=2").fetchone()[0] == (
        "worked on the patron in private.")


async def automatic(g):
    await start(g)
    await upload(g, {**PARTY, "FACTION 1": "", "INFL 1": ""})
    assert g.shows("GM’s part is still to do") and g.shows("automatic proposals") and g.shows("Lantern Guild +3")
    ask = await upload(g, {**PARTY, "FACTION 1": "", "INFL 1": "", "LIABILITIES": "Brass Shadow\n-"})
    assert g.shows("automatic proposals") and g.shows("INFL 2 · will be\n│ -2")
    draft = await g.press(ask, "Confirm", who=GM)
    draft = await g.press(draft.private(), "Done with Boons", who=GM)
    await g.press(draft, "Accept rows", who=GM)
    await upload(g, {"DUTY": "Glassblower"})
    assert g.shows("Needs approval again · Done with Boons, Accept rows")
    assert g.shows("Keep or replace these rows") and not g.shows("Spare Wick\n│ Signal Bell")


async def party_draft(g):
    await start(g)
    empty = {**PARTY, "FACTION 1": "", "INFL 1": ""}
    await g.press(await upload(g, empty), "Confirm", who=GM)
    ask = await upload(g, {**empty, "LIABILITIES": "-\n-"})
    assert g.shows("automatic proposals") and g.shows("INFL 1 · will be\n│ +3") and g.shows("INFL 2 · will be\n│ +1")
    draft = await g.press(ask, "Confirm", who=GM)
    draft = await g.press(draft.private(), "Done with Boons", who=GM)
    draft = await g.press(draft, "Accept rows", who=GM)
    ask = await g.press(draft, "Finish", who=GM)
    await g.press(ask, "Confirm", who=GM)
    assert any(field["name"] == "Last revealed Influence" and "Lantern Guild +3" in field["value"]
               and "Orchard +1" in field["value"]
               for m in g.line["messages"] if not m.get("private")
               for embed in m["embeds"] for field in embed["fields"])
    ask = await upload(g, {**empty, "DUTY": "Glassblower"})
    await g.press(ask, "Confirm", who=GM)
    assert any(m.get("content", "").endswith("updated the patron. · Duty") for m in g.line["messages"])


async def resolve(g):
    await start(g)
    post = await upload(g, {"FACTION": "Lantern Guld", "MOTIVATION": "My own words",
                            "BOONS": "Missing", "LIABILITIES": "Brass Shadow", "DEMEANOUR": "Patien"})
    key = "Resolve this entry"
    assert post.get(key)[2].options[0].label == "Lantern Guild"
    post = await g.press(post, key, value="0", who=GM)
    assert g.shows("Patien")
    post = await g.press(post, key, value="keep", who=GM)
    assert g.shows("Not recognised") and g.shows("Missing")
    post = await g.press(post, key, value="drop", who=GM)
    assert g.shows("My own words") and g.shows("Patien") and post.has("Confirm")
    private(g)
    await g.restart(post, "Confirm", who=GM)
    assert g.shows("preview has expired") and not g.db.execute("SELECT 1 FROM im_patrons").fetchone()


async def role(g):
    await start(g, ("hero", "Amber"))
    peer = SimpleNamespace(id=g.uid("peer"), bot=False)
    await g.cmd("gm assistant", player=peer, enabled=True, who=GM)
    await create(g)
    view = await g.cmd("patron", who="peer")
    await g.press(view, "GM sheet", who="peer")
    private(g)
    assert any(m.get("files") for m in g.line["messages"])
    ask = await upload(g, {"PATRON NAME": "Finch"}, who="peer")
    await g.cmd("gm assistant", player=peer, enabled=False, who=GM)
    for post, key in ((view, "GM sheet"), (view, "Party sheet"), (ask, "Confirm")):
        await g.press(post, key, who="peer")
        private(g)
        assert g.shows("current GM") and not any(m.get("files") for m in g.line["messages"])
    await g.dead(view, "GM sheet", "peer", True)
    assert not any(m.get("files") for m in g.line["messages"])
    assert g.last("im_patrons", "revision") == 1


async def refuse(g):
    from im_patron_form import NAMES, form
    await start(g)
    for data, reason in ((b"hello", "isn’t a PDF"), (b"%PDF-1.5 broken", "couldn’t read"),
                         (form(names=()), "No form fields"),
                         (form(names=("Example",)), "don’t match"),
                         (form(names=(*NAMES, "FACTION 12")), "eleven rows"),
                         (form({"INFL 1": "+8"}), "Row 1 needs")):
        await g.cmd("patron", who=GM, sheet=g.r.Attachment("example", data))
        private(g)
        assert g.shows(reason)
    assert not g.db.execute("SELECT 1 FROM im_patrons").fetchone()


async def controls(g, key):
    places = iter((965, 930))

    async def reach(g):
        place = next(places)
        g.at(place)
        await g.cmd("campaign create", name=f"Wind {place}", who=GM)
        if key == "Confirm":
            return await upload(g)
        if key == "Resolve this entry":
            return await upload(g, {"PAY GRADE": "Tinn"})
        draft = await create(g)
        if key in ("Public fields only", "Everything"):
            return await upload(g, {**PARTY, "FACTION 1": "", "INFL 1": ""} if key == "Everything" else {})
        if key == "Sheet (PDF)":
            return await finish(g, draft)
        return draft

    await five(g, reach, key, owner=GM, value="0" if key == "Resolve this entry" else None)


def register(add):
    add("exchange", exchange)
    add("draft", draft_changes)
    add("automatic", automatic)
    add("party_draft", party_draft)
    add("resolve", resolve)
    add("role", role)
    add("refuse", refuse)
    for key in ("GM sheet", "Party sheet", "Sheet (PDF)", "Confirm", "Resolve this entry", "Everything", "Public fields only"):
        add("control." + key.split()[0].lower(), controls, key)
