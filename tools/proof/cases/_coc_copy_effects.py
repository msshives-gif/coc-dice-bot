"""Bind a repeated menu's child before pressing it, including revisions invisible in the tape."""
from cases import _coc_effects as effects
from cases._coc_changes import changes
from cases._coc_lists import sheet


def subject(g, key, data, actor):
    action, label = key
    parent = g.scenario.removeprefix("witness_play.")
    hero = g.iid["hero"]
    if ",question=sheet/delete/" in action:
        return "lists.delete.yes", ()
    if ",question=editor/editor//archive/" in action:
        if parent.startswith("lists.archive_editor."):
            return "archive", (g.reader.ids.raw[sheet(g, "Spare " + g.name["hero"])],)
        return "lists.archive.yes", ()
    if "jd:sheet.give" in action:
        return "lists.confirm", ()
    if "campaign_requests.Denial" in action:
        return "review.confirm", ()
    if "RequestView._approve" in action:
        return "peer.join", ()
    if "stored=campaign.luck" in action:
        return "sheet", tuple(g.iid.values())
    if "stored=damage.ring" in action:
        name = next((v for k, v in (("rolls.follow.page3.", "Guest 7"), ("rolls.extra.resume.", "Guest 8"),
                                    ("rolls.follow.page11.", "Dora")) if parent.startswith(k)), g.name["hero"])
        return "sheet", (by_name(g, name),)
    if "_picked,stored=damage.target" in action or "_picked,stored=therapy" in action:
        if parent.startswith("luck.record_this_month"):
            return "old", ()
        return "sheet", (by_name(g, data["choose"][0]["label"].split(" (")[0]),)
    if "stored=luck" in action:
        return "sheet", (g.iid[actor],)
    if "ConfirmView._confirm,stored=console" in action:
        if parent.startswith(("waiting.condition.", "keeper.detail.remove_condition.")):
            return "old", ()
        if parent.startswith("keeper.follow.adjust."):
            return "sheet", (g.iid["third" if g.standard else "peer"],)
        return "sheet", (hero,)
    if any(t in action for t in (
            "stored=keeper.change", "ReloadView.ask", "SoakModal", "stored=psychic", "stored=loss",
            "stored=heal", "stored=week", "stored=personal.luck", "stored=reduce", "stored=spend",
            "OptionView._main", "jd:console", "jd:table.hit")) or label in ("Make active", "设为当前"):
        return "sheet", (hero,)
    return "old", ()


def by_name(g, name):
    (iid,), = g.db.execute("SELECT character_id FROM characters WHERE name=?", (name,))
    return iid


def result(g, key, data, row, outcome, ids):
    from cases import _coc_table as table
    action, label = key
    if outcome in ("lists.delete.yes", "lists.archive.yes", "lists.confirm", "review.confirm"):
        table.check(g, row, outcome, data)
    elif outcome == "peer.join":
        assert [(v["user"], v["status"]) for v in effects.facts(row, "membership")] == [
            (str(g.uid("peer")), "active")]
        assert [(p["hero"], p["status"]) for p in effects.facts(row, "participation") if "hero" in p] == [
            (g.reader.ids.get("hero", g.iid["peer"]), "active")]
    elif outcome == "archive":
        v, = effects.facts(row, "hero")
        assert v["name"] == "Spare " + g.name["hero"] and v["status"] == "archived"
    elif "sheet_editor.EditorView.press" in action:
        v, = effects.facts(row, "selection")
        assert v["hero"] == g.reader.ids.get("hero", g.iid["hero"])
    elif "ConfirmView._confirm,stored=console" in action and outcome == "sheet":
        hero = g.reader.ids.get("hero", ids[0])
        multi = ".waiting.adjust." in g.scenario and g.lang == "en"
        expected = {"hp": -4, "mp": -2, "san": -2, "luck": -3} if multi else {"hp": -2}
        events = effects.facts(row, "history")
        assert len(events) == len(expected) and all(e["hero"] == hero and e["actorUser"] == str(g.r.K)
                                                    for e in events)
        assert {e["field"]: int(e["newValue"]) - int(e["oldValue"]) for e in events} == expected
    elif "keeper_views." in action:
        table.check(g, row, "keeper.form." + action.split("stored=keeper.")[-1], data)
    elif "jd:console" in action and ".keeper.history." in g.scenario:
        table.check(g, row, "keeper.revert.confirm", data)


async def press(g, key, actor, data, feed):
    from cases._coc_again import changed
    from cases._coc_ways import send

    outcome, ids = subject(g, key, data, actor)
    with changes(g, outcome, target=ids, applies=lambda: changed(row)):
        row = await send(g, data, actor, feed)
        if changed(row):
            result(g, key, data, row, outcome, ids)
    return row
