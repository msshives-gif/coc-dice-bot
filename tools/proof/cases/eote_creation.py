"""Guided drafts on the invented starting tables. Every press uses the displayed edition."""
import json
from pathlib import Path

from cases import _housekeeping as house
from cases.eote_controls import attempt, then
from cases.eote_table import messages, private, reopen, scalar, setup
from cases.eote_trees import accept, menu, select


def answers(g):
    return json.loads(scalar(g, "SELECT answers FROM eote_creation"))


async def start(g):
    return await g.cmd("sheet", name="Leaf", guided=True)


async def steps(g, *actions):
    page = await start(g)
    for action in actions:
        if isinstance(action, tuple):
            page = await g.option(page, *action)
        else:
            page = await g.press(page, action)
    return page


EXTRAS = (("Party size", 0), ("Choose type", 0), "Next")
SPECIES = (*EXTRAS, "Spark", "Nest", "Next")
BURR = (*SPECIES, ("Species", 2), "Next")
TREE = (*BURR, ("Career", 0), "Next")
PICKS = (*TREE, ("Specialisation", 0), "Next")
CAREER = ("Kite Mending", "Star Sewing", "Wind Riding", "Cloud Painting", "Dew Tasting", "Frost Calling",
          "River Tuning", "Hill Folding")
BONUS = ("Kite Mending", "Ice Weaving", "Pearl Sorting", "Marsh Mapping")
BASIC = tuple("Career · " + name for name in CAREER)
EXTRA = tuple("Bonus · " + name for name in BONUS)
READY = (*PICKS, *BASIC[:6], *EXTRA[:3], "Next")
OUTSIDE = (*SPECIES, ("Species", 1), "Next", ("Career", 0), "Next", ("Specialisation", 0),
           "Next", *BASIC[:3], "Next", *EXTRA[:2], "Next")


async def applied(g):
    async def owned():
        trees = await g.press(await reopen(g), "Talent trees")
        return await g.option(await g.press(trees, "Talents"), g.r.MENU)

    page = await steps(g, *READY)
    preview = await g.press(page, "Apply")
    assert preview.get("Confirm")[2].style.name == "success"
    private(g)
    assert not scalar(g, "SELECT count(*) FROM eote_scores")
    await g.restart(preview, "Confirm")
    assert any(m["to"] == "everyone" and "Fog 11" in str(m) for m in g.line["messages"]), messages(g)
    assert scalar(g, "SELECT stage FROM eote_creation") == "applied"
    assert tuple(g.db.execute("SELECT species,career,specialisations,earned,experience,credits,finished "
                              "FROM eote_sheets").fetchone()) == ("Burr", "Weaver", "Spindle", 79, 79, 440, 0)
    assert scalar(g, "SELECT sum(rank) FROM eote_skills") == 9
    assert scalar(g, "SELECT sum(career_skill) FROM eote_skills") == 11
    assert scalar(g, "SELECT rank FROM eote_skills WHERE code='kite_mending'") == 2
    assert scalar(g, "SELECT count(*) FROM events WHERE kind='creation' AND lines LIKE '%foundation%'") == 1
    assert tuple(g.db.execute("SELECT paid,granted,box,spec FROM eote_talents").fetchone()) == (0, 1, None, None)
    await owned()
    assert "From species" in messages(g)
    drawing = await g.option(await g.press(await reopen(g), "Talent trees"), g.r.MENU)
    prompt = await select(g, await g.press(drawing, "Buy talent here"), "Row 1 · column 1")
    assert "rank 1 → 2" in messages(g)
    await accept(g, prompt)
    await owned()
    assert "rank 2" in messages(g).lower()
    n = house.sheet(g)
    await g.cmd("sheet", sheet=n, name="Branch")
    assert scalar(g, "SELECT sum(granted) FROM eote_talents") == 2
    await accept(g, await g.press(await owned(), "Remove talent"))
    assert scalar(g, "SELECT experience FROM eote_sheets ORDER BY character_id") == 77


async def forms(g):
    page = await g.fill(await g.press(await g.cmd("sheet"), "Guided creation"), "Reef")
    await g.fill(await g.press(page, "Agreed value"), "101")
    assert "value" not in answers(g)
    page = await g.fill(await g.press(page, "Agreed value"), "7")
    page = await g.fill(await g.press(page, "Own type"), "*Drizzle*")
    page = await g.press(page, "Next")
    page = await g.press(page, "Spark")
    assert not page.get("Crest")[2].disabled
    page = await g.press(page, "Remove Spark")
    page = await g.press(page, "Crest")
    page = await g.press(page, "Remove Crest")
    page = await g.press(page, "None")
    page = await g.option(await g.press(page, "Next"), "Species", 3)
    page = await g.press(page, "Tufted +13")
    page = await g.option(await g.press(page, "Next"), "Career", 0)
    page = await g.option(await g.press(page, "Next"), "Specialisation", 0)
    page = await g.press(page, "Next")
    first = await g.press(page, BASIC[0])
    assert first.get(BASIC[0])[2].disabled and first.get(EXTRA[0])[2].disabled
    await g.press(page, BASIC[0])
    assert answers(g)["basic"] == ["kite_mending"]
    page = await g.press(first, "Undo last career pick")
    for key in (*BASIC[:3], *EXTRA[1:3], "Next", "Apply", "Confirm"):
        page = await g.press(page, key)
    assert tuple(g.db.execute("SELECT species,experience,earned,credits FROM eote_sheets").fetchone()) == (
        "Plume", 70, 70, 317)
    assert dict(g.db.execute("SELECT code,score FROM eote_scores")) == dict(root=2, drift=3, glimmer=1, echo=3, mist=1, bloom=1)
    assert scalar(g, "SELECT sum(rank) FROM eote_skills") == 6
    page = await g.press(page, "Review")
    assert "Form" not in scalar(g, "SELECT notes FROM eote_sheets")
    page = await g.press(page, "5. Edit Gear and details")
    assert "2d8" in messages(g)
    await accept(g, await g.press(await g.press(page, "Review"), "Continue typed"))
    assert scalar(g, "SELECT notes FROM eote_sheets").startswith("Obligation · *Drizzle* 7")
    await reopen(g)
    assert "Form · Tufted" in messages(g)


async def split(g):
    page = await g.option(await start(g), "Party size", 1)
    return await g.press(page, "Roll d100", feed=[95, 99, 4, 6, 29])


async def rolls(g):
    page = await split(g)
    posts = [str(m) for m in g.line["messages"] if m["to"] == "everyone" and "d100" in str(m)]
    assert len(posts) == 1 and posts[0].count("d100") == 5 and "Fog" in posts[0] and "Tide" in posts[0]
    page = await g.press(page, "Larger half · Tide")
    assert "Fog 3, Tide 4" in messages(g)
    page = await g.fill(await g.press(page, "Agreed value"), "6")
    assert "Fog 3, Tide 3" in messages(g)
    page = await g.option(page, "Party size", 2)
    assert "minimum of 5" in messages(g)
    page = await g.press(page, "Roll d100", feed=[55])
    assert answers(g)["types"] == ["ash"]
    for i in range(4):
        page = await g.option(page, "Choose type", i)
    for i in range(3):
        page = await g.option(page, "Party size", i)
    page = await g.press(page, "Next")
    page = await g.press(page, "Spark")
    assert not page.get("Nest")[2].disabled
    prompt = await g.press(page, "Nest")
    assert prompt.has("Confirm") and "New total" in messages(g)
    page = await g.restart(prompt, "Confirm")
    assert answers(g)["extras"] == ["spark", "nest"]
    assert "minimum of 5" not in messages(g)
    await g.press(await g.press(page, "Delete"), "Confirm")
    assert not scalar(g, "SELECT count(*) FROM eote_creation")


async def changes(g):
    page = await steps(g, *SPECIES, ("Species", 0), "Species · River Tuning")
    page = await g.press(page, "Change species")
    assert "grant0" not in answers(g)
    page = await g.option(page, "Species", 0)
    page = await g.press(page, "Species · Kite Mending")
    page = await g.option(await g.press(page, "Next"), "Career", 0)
    page = await g.option(await g.press(page, "Next"), "Specialisation", 1)
    page = await g.press(page, "Change specialisation")
    page = await g.option(page, "Specialisation", 0)
    page = await g.press(await g.press(page, "Next"), BASIC[0])
    page = await g.press(await g.press(page, "Review"), "Edit Career")
    page = await g.press(page, "Change career")
    assert not {"spec", "basic", "bonus"}.intersection(answers(g))
    assert answers(g)["grant0"] == ["kite_mending"]
    assert "Cleared" in messages(g) and "Spindle" in messages(g)
    page = await g.option(page, "Career", 1)
    page = await g.press(await g.press(page, "Review"), "Edit Specialisation")
    for i in (0, 1):
        page = await g.option(page, "Specialisation", i)
        page = await g.press(page, "Change specialisation")


async def revisit(g, page, title):
    return await g.press(await g.press(page, "Review"), "Edit " + title)


async def river_bonus(g, fresh):
    setup(g, "overlapping_skills")
    label = "Bonus · River Tuning"
    page = await steps(g, *PICKS, BASIC[6])
    before = answers(g)
    revision = scalar(g, "SELECT revision FROM eote_creation")
    sheet = tuple(g.db.execute("SELECT * FROM eote_sheets").fetchone())

    def check(reply, picked):
        private(g)
        assert any(reply in (m.get("content") or "") for m in g.line["messages"]), messages(g)
        assert answers(g) == (dict(before, bonus=["river_tuning"]) if picked else before)
        assert scalar(g, "SELECT revision FROM eote_creation") == revision + int(picked)
        assert scalar(g, "SELECT count(*) FROM events WHERE kind='creation' "
                         "AND lines LIKE '%bonus_river_tuning%'") == int(picked)
        assert tuple(g.db.execute("SELECT * FROM eote_sheets").fetchone()) == sheet
        assert not scalar(g, "SELECT count(*) FROM eote_skills")

    assert not page.get(label)[2].disabled
    if not fresh:
        await g.press(page, label, who="peer")
        check("Only the person who opened this", False)
        saved = await g.press(page, label)
        check("Sheet saved", True)
        assert saved.get(label)[2].disabled
        await g.press(page, label)
        check("This draft changed", True)
    reopened = await g.restart(page, label)
    check("Screen reopened", not fresh)
    assert reopened.get(label)[2].disabled == (not fresh)
    if fresh:
        await g.press(reopened, label)
        check("Sheet saved", True)
    setup(g, "restore")
    await reopen(g)


async def overlap(g):
    setup(g, "overlapping_skills")
    page = await steps(g, *PICKS, BASIC[0], BASIC[6], *BASIC[1:5], EXTRA[0], "Bonus · River Tuning", EXTRA[2], "Next")
    assert not page.get("Apply")[2].disabled
    page = await g.press(await revisit(g, page, "Species"), "Change species")
    page = await g.option(page, "Species", 0)
    assert all(not page.get("Species · " + name)[2].disabled for name in (CAREER[0], CAREER[6]))
    assert "Pick 1 skill" in messages(g) and "clears its bonus pick" in messages(g)
    page = await g.press(page, "Species · Kite Mending")
    assert "Cleared" in messages(g) and "bonus · Kite Mending" in messages(g)
    assert answers(g)["bonus"] == ["river_tuning"]
    page = await g.press(await revisit(g, page, "Free ranks"), EXTRA[2])
    await accept(g, await g.press(await g.press(page, "Review"), "Apply"))
    assert scalar(g, "SELECT count(*) FROM eote_skills WHERE rank=2") == 2
    setup(g, "restore")
    await reopen(g)


async def species_walk(g):
    # Each ordered pair of different fixture species once, starting with a complete draft.
    page = await steps(g, *READY)
    for species in (0, 1, 2, 3, 0, 2, 1, 3, 1, 0, 3, 2):
        page = await g.press(await revisit(g, page, "Species"), "Change species")
        page = await g.option(page, "Species", species)
        if species == 0:
            page = await g.press(page, "Species · River Tuning")
        elif species == 3:
            page = await g.press(page, "Tufted +13")
        assert "option" not in answers(g) or species == 3
        groups = (("Free ranks", BASIC + EXTRA),)
        if species == 1:
            groups = (("Career ranks", BASIC), ("Specialisation ranks", EXTRA),
                      ("Species ranks", ("Species · Root Binding", "Species · Pebble Polishing")))
        for title, buttons in groups:
            page = await revisit(g, page, title)
            for button in buttons:
                if not page.get(button)[2].disabled:
                    page = await g.press(page, button)
        page = await g.press(page, "Review")
        assert not page.get("Apply")[2].disabled, (species, answers(g))
        page = await g.press(page, "Edit Apply")


async def lower(g):
    page = await steps(g, *READY)
    page = await g.option(await revisit(g, page, "Obligation"), "Party size", 2)
    assert "New total" in messages(g)
    page = await accept(g, page)
    assert answers(g)["extras"] == ["spark", "nest"]
    page = await g.press(await revisit(g, page, "Extra Obligation"), "None")
    assert "minimum is 5" in messages(g)
    page = await accept(g, page)
    page = await g.fill(await g.press(await revisit(g, page, "Obligation"), "Agreed value"), "1")
    page = await accept(g, page)
    page = await g.press(page, "Roll d100", feed=[97, 13, 30])
    assert "would be zero" in messages(g) and not page.has("Larger half · Fog")
    preview = await g.press(await g.press(page, "Review"), "Apply")
    assert "would be zero" in messages(g) and "edit Notes" in messages(g)
    page = await accept(g, preview)
    assert any(m["to"] == "everyone" and "would be zero" in str(m) for m in g.line["messages"])
    await accept(g, await g.press(await g.press(page, "Review"), "Continue typed"))
    notes = scalar(g, "SELECT notes FROM eote_sheets")
    assert "proposed total 1" in notes and "Fog 0" not in notes and "Tide 0" not in notes
    from engine.table.exceptions_log import latest
    assert "minimum is 5" in latest(g.db, scalar(g, "SELECT character_id FROM characters"))[1]


async def high(g):
    page = await steps(g, *READY)
    page = await g.fill(await g.press(await revisit(g, page, "Obligation"), "Agreed value"), "100")
    page = await accept(g, page)
    preview = await g.press(await g.press(page, "Review"), "Apply")
    assert "107" in messages(g) and "Pause XP" in messages(g)
    await accept(g, preview)
    assert "Pause XP" in messages(g) and "Spend XP" not in messages(g)


async def convert(g):
    page = await steps(g, *OUTSIDE, "Species · Root Binding", "Species · Pebble Polishing", "Next")
    await accept(g, await g.press(page, "Apply"))
    query = "SELECT count(*) FROM eote_skills WHERE NOT career_skill AND rank=1"
    prompt = await select(g, await menu(g, "Buy specialisation"), "Bobbin")
    assert "outside species grants" in messages(g) and scalar(g, query) == 2
    await accept(g, prompt)
    assert scalar(g, query) == 0
    assert scalar(g, "SELECT sum(rank) FROM eote_skills WHERE code IN ('root_binding','pebble_polishing')") == 2
    await g.press(await reopen(g), "Review")
    assert "Outside grants" in messages(g) and "Root Binding" in messages(g)


async def outside(g):
    page = await steps(g, *OUTSIDE)
    assert not page.has("Species · Kite Mending") and not page.has("Species · Ice Weaving")
    page = await g.press(page, "Species · Root Binding")
    page = await g.press(page, "More choices ›")
    page = await g.press(page, "Species · Spark Tending")
    page = await g.press(page, "Undo last species pick")
    page = await g.press(page, "Species · Spark Tending")
    await accept(g, await g.press(await g.press(page, "Next"), "Apply"))
    assert scalar(g, "SELECT count(*) FROM eote_skills WHERE NOT career_skill AND rank=1") == 2


async def stale(g):
    page = await steps(g, *READY)
    preview = await g.press(page, "Apply")
    setup(g, "tree_price")
    await g.press(preview, "Confirm")
    assert not scalar(g, "SELECT count(*) FROM eote_scores")
    setup(g, "restore")
    preview = await g.press(await reopen(g), "Apply")
    other = await g.press(await reopen(g), "Edit Free ranks")
    await g.press(other, "Undo last bonus pick")
    await g.press(preview, "Confirm")
    assert not scalar(g, "SELECT count(*) FROM eote_scores") and len(answers(g)["bonus"]) == 2
    private(g)


async def paused(g):
    page = await start(g)
    page = await g.option(page, "Party size")
    setup(g, "guided_edit")
    setup(g, "new_budget")
    page = await reopen(g)
    assert page.has("Continue typed") and "paused" in messages(g)
    setup(g, "restore")
    assert (await reopen(g)).has("Roll d100") and answers(g)["value"] == 11
    setup(g, "without_creation")
    assert not (await g.cmd("sheet")).has("Guided creation")
    prompt = await g.press(await reopen(g), "Continue typed")
    assert prompt.get("Confirm")[2].style.name == "danger"
    page = await g.restart(prompt, "Confirm")
    assert page.has("Edit") and not scalar(g, "SELECT count(*) FROM eote_creation")
    setup(g, "restore")
    await reopen(g)


async def keep(g, host):
    await g.option(await start(g), "Party size", 1)
    n = house.sheet(g)
    copy = await g.cmd("sheet", sheet=n, name="Bud")
    assert copy.has("Edit") and "original" in messages(g)
    assert scalar(g, "SELECT count(*) FROM eote_creation") == 1
    await g.press(await house.card(g, n), "Archive")
    await g.press(await house.card(g, n), "Restore")
    assert (await reopen(g)).has("Roll d100")
    if host:
        setup(g, "move_progress")
    else:
        offer = await house.offer(g, n)
        review = await g.press(offer, "Accept", who="peer")
        assert review.has("Confirm transfer"), messages(g)
        await g.press(review, "Confirm transfer", who="peer")
    page = await g.cmd("sheet", sheet=n, who="peer")
    assert page.has("Roll d100") and answers(g)["value"] == 7
    await g.press(page, "Roll d100", who="peer", feed=[4])
    assert answers(g)["types"] == ["fog"]


async def menu_attempt(g, source, key, fresh):
    post = await source(g)
    if not fresh:
        for who in ("peer", "hero", "hero"):
            await g.option(post, key, who=who, feed=(17, 24) if key == "Second category" else ())
    await g.restart(post, key, value=post.get(key)[2].options[0].value)


def route(*actions):
    async def reach(g):
        return await steps(g, *actions)
    return reach


async def listing(g):
    return await g.cmd("sheet")


async def paused_version(g):
    await g.option(await start(g), "Party size")
    setup(g, "new_version")
    return await reopen(g)


async def restart_prompt(g):
    return await g.press(await paused_version(g), "Start guided again")


async def restart_guided(g):
    prompt = await restart_prompt(g)
    assert prompt.get("Confirm")[2].style.name == "danger"
    page = await g.restart(prompt, "Confirm")
    assert page.has("Party size") and "value" not in answers(g)
    assert scalar(g, "SELECT name FROM characters") == "Leaf"
    setup(g, "restore")
    await reopen(g)


async def agreed(g):
    page = await g.fill(await g.press(await start(g), "Agreed value"), "101")
    assert "101" in messages(g) and "5–100" in messages(g) and "p. 43" in messages(g)
    await g.restart(page, "Confirm")
    assert answers(g)["value"] == 101


async def restart_applied(g):
    await accept(g, await g.press(await steps(g, *READY), "Apply"))
    setup(g, "new_version")
    prompt = await g.press(await reopen(g), "Start guided again")
    assert "Kite" in messages(g) or "kite" in messages(g)
    assert scalar(g, "SELECT count(*) FROM eote_scores") == 6
    page = await g.restart(prompt, "Confirm")
    assert page.has("Party size") and not scalar(g, "SELECT count(*) FROM eote_scores")
    assert not scalar(g, "SELECT count(*) FROM eote_skills")


async def high_score(g):
    from cases.eote_table import edit
    return await edit(g, await g.cmd("sheet", name="Elm"), "Characteristics 1–3", "6", "1", "2")


async def high_pdf(g):
    from cases.eote_forms import blank, file
    setup(g, "restart_form")
    return await g.cmd("pdf import", file=file(g, blank({"Alias": "Hill", "Root": "6"})))


async def gm_page(g):
    from cases.eote_campaign import person, GM
    from cases.eote_table import ready
    await g.press(await g.press(await ready(g, high=True), "Finish"), "Confirm")
    n = scalar(g, "SELECT character_id FROM characters")
    await g.cmd("campaign create", name="Harbor", who=GM)
    await g.cmd("gm invite", player=person(g), who=GM)
    await g.cmd("campaign join", sheet=str(n))
    await g.cmd("rolls", pending=True, who=GM)
    assert "Outside the book" in messages(g)
    return await g.cmd("gm sheet", who=GM, sheet=n)


async def incomplete_sheet(g):
    from cases.eote_table import edit
    page = await g.cmd("sheet", name="Elm")
    for form, values in (("Characteristics 1–3", ("2", "1", "3")), ("Characteristics 4–6", ("4", "5", "1")),
                         ("Wounds and strain", ("7", "0", "6", "0"))):
        page = await edit(g, page, form, *values)
    return page


async def blanks_prompt(g):
    return await g.press(await incomplete_sheet(g), "Finish")


async def blanks(g):
    prompt = await blanks_prompt(g)
    assert "Species" in messages(g) and "Career" in messages(g)
    page = await g.restart(prompt, "Confirm")
    from cases._warnings import rename
    await rename(g, page, 2)
    await g.press(await g.cmd("test", subject="kite_mending", difficulty="still"), "Confirm")
    assert g.line["dice"]


async def over_notes(g):
    page = await steps(g, *READY)
    page = await g.option(await revisit(g, page, "Obligation"), "Party size", 2)
    page = await accept(g, page)
    page = await accept(g, await g.press(await g.press(page, "Review"), "Apply"))
    await accept(g, await g.press(await g.press(page, "Review"), "Continue typed"))
    assert "Extra Obligation exceeds" in scalar(g, "SELECT notes FROM eote_sheets")
    from cases._warnings import copied
    await copied(g, scalar(g, "SELECT character_id FROM characters"))


async def beyond(g):
    page = await steps(g, *EXTRAS, "Spark", "Nest", "Crest")
    assert "New total" in messages(g)
    return page


def register(add):
    from cases._warnings import attempts
    add("restart_guided", restart_guided)
    add("restart_applied", restart_applied)
    add("agreed", agreed)
    add("blanks", blanks)
    add("over_notes", over_notes)
    attempts(add, "restart", paused_version, "Start guided again")
    attempts(add, "reviewed", gm_page, "Mark exception reviewed", owner="third")
    attempts(add, "draft", incomplete_sheet, "Finish")
    for reach in (high_pdf, high_score, restart_prompt, beyond, blanks_prompt):
        attempts(add, reach.__name__, reach, "Confirm", "Cancel")

    for fn in (applied, forms, rolls, changes, outside, stale, paused, overlap, species_walk, lower, high, convert):
        add(fn.__name__, fn)
    add("move", keep, True)
    add("housekeeping.give", keep, False)
    add("river.used", river_bonus, False)
    add("river.fresh", river_bonus, True)

    def control(source, *labels, values=None, feed=()):
        nonlocal index
        for label in labels:
            index += 1
            for fresh in (False, True):
                add(f"press{index}.{int(fresh)}", attempt(source, label, "hero", fresh, values, feed))

    index = 0
    for key in ("Guided creation", "Enter a finished sheet"):
        control(listing, key)
        control(listing, key, values=("Crane",))
    for key, value in (("Agreed value", "7"), ("Own type", "Flake")):
        control(start, key)
        control(start, key, values=(value,))
    control(start, "Review", "Delete")
    control(start, "Roll d100", feed=(13,))
    control(split, "Larger half · Fog", "Larger half · Tide")
    for i, (path, name) in enumerate((((), "Party size"), ((), "Choose type"), (SPECIES, "Species"),
                                      (BURR, "Career"), (TREE, "Specialisation"),
                                      (EXTRAS, "Go to another step…"))):
        for fresh in (False, True):
            add(f"menu{i}.{int(fresh)}", menu_attempt, route(*path), name, fresh)
    control(route(*SPECIES), "Back")
    control(route(*EXTRAS, "None"), "Next")
    control(route(*EXTRAS), "Spark", "Nest", "Crest", "None")
    for key in ("Spark", "Nest", "Crest"):
        control(route(*EXTRAS, key), "Remove " + key)
    control(route(*SPECIES), "Not listed · continue typed")
    control(route(*SPECIES, ("Species", 0)), "Change species", "Species · River Tuning", "Species · Kite Mending")
    control(route(*SPECIES, ("Species", 0), "Species · Kite Mending"), "Undo last species pick")
    control(route(*SPECIES, ("Species", 3)), "Fringed +0", "Tufted +13")
    control(route(*BURR, ("Career", 0)), "Change career")
    control(route(*TREE, ("Specialisation", 0)), "Change specialisation")
    control(route(*PICKS), *BASIC, *EXTRA)
    control(route(*PICKS, BASIC[0], EXTRA[1]), "Undo last career pick", "Undo last bonus pick")
    control(route(*READY), "Apply")
    control(then(start, "Review"), "Continue typed")
    for source in (route(*READY, "Apply"), route(*SPECIES, "Not listed · continue typed")):
        control(source, "Confirm", "Cancel")
    control(route(*READY, "Review"), *("Edit " + name for name in
            ("Obligation", "Extra Obligation", "Species", "Career", "Specialisation", "Free ranks", "Apply")))
    control(route(*OUTSIDE, "Review"), "Edit Career ranks", "Edit Specialisation ranks", "Edit Species ranks")
    control(route(*OUTSIDE), "More choices ›")
    control(route(*OUTSIDE, "More choices ›"), "‹ Earlier choices")
    skills = json.loads((Path(__file__).parents[3] / "tests/eote_fixture.json").read_text("utf8"))["skills"]
    for i, row in enumerate(skills[11:]):
        page = ("More choices ›",) if i >= 14 else ()
        control(route(*OUTSIDE, *page), "Species · " + row["label"])
