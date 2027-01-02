"""Creation witnesses. Replay a lost edit only through controls the recovered screen offers."""
from pathlib import Path
from unittest.mock import patch

import screens
from cases import draft_controls, _coc_effects as effects, _coc_boxes as boxes
from cases._coc_panels import Panel
from cases import _coc_receipts as receipts
from cases._coc_ways import prepare, reach, answer, send, locate, reenter
from cases._coc_again import offers

PRIVATE = dict(age45="age", split="split", social="social", custom="custom", jobQuery="search",
               skillQuery="skill", specialize="specialize")
DOUBLE = ("rerollINTSTR", "rerollSTRINT", "rerollEDUSTR", "rerollCONSTR")


def cases():
    count = {}
    for version in ("std", "pulp"):
        for line in Path(__file__).with_name("creation_" + version + ".tsv").read_text("utf8").splitlines():
            effect, source, at, variant, action, caption = line.split("\t")
            who = "keeper" if effect in ("approve", "deny") else "hero"
            name = f"creation.{effect}.{variant}"
            i = count[name] = count.get(name, 0) + 1
            yield name if i == 1 else name + "." + str(i), Panel(
                effect, source, int(at), variant, "", action, caption, who)


async def publish(g, panel):
    if panel.source.startswith("via."):
        parent = dict(cases())[panel.source[4:]]
        await publish(g, parent)
        target = locate(g, *parent.key)
        data, feed = input_for(g, parent.effect, target)
        for n in range(panel.step):
            if n == 2:
                await g.restart()
            await send(g, data, parent.owner, feed, old=n == 2)
    elif panel.source == "point":
        page = await g.r.characteristics(g, await draft_controls.new(g, None))
        preview = await g.form(page, "point_buy_button", box=g.r.BUY)
        await g.press(preview, "back_button")
    elif panel.source == "group":
        await reach(g, draft_controls.groups, ("confirm",), panel.step)
    else:
        await prepare(g, panel.source, panel.step)


def input_for(g, effect, target):
    values = dict(
        age45=["45"], split=["2", "2", "1"], pointBuy=[g.r.BUY], quick=[g.r.QUICK[g.standard]],
        mythos=["12", "yes"], coastalName=["Coastal"], custom=["Signal reader", "10-60", "EDU*4"],
        jobQuery=["Accountant"], accounting=["15", "0"], credit=["40", "0"], gadget=["Pocket radio"],
        lore=["Sea legends"], skillQuery=["Navigate"], specialize=["Norwegian"],
        archBox=["Climb: 5"], interestBox=["Stealth: 5"], jobBox=["Credit Rating: 40"],
        packageBox=["Navigate: 5"], quickBox=["Accounting: 80\nLaw: 70\nLibrary Use: 70\nListen: 60\n"
                                            "Persuade: 60\nSpot Hidden: 50\nCharm: 50\nFast Talk: 50\nCredit Rating: 40"])
    values["dodge"] = ["0", "10"]
    fields = {f"#{i}": v for i, v in enumerate(values.get(effect, ()))}
    if effect == "social":
        fields["#0"] = screens.children(g.views[target[:2]][0])[0][1].options[0].value
    option = int(effect[4:]) if effect.startswith("jump") and effect != "jump" else {
        "count": 1, "changeCount": 2}.get(effect, 0)
    if effect == "campaign" and target[2] is not None:
        item = g.views[target[:2]][2][target[2]]
        if hasattr(item, "options"):
            option = 1 if g.standard else 2
    data = answer(g, target, fields, option=option)
    if effect in ("swap", "pair"):
        item = g.views[target[:2]][2][target[2]]
        indices = (3, 4 if g.standard else 1) if effect == "swap" else (0, 1)
        data["choose"] = screens.choices(item, tuple(item.options[i].value for i in indices))
    feed = {"roll": g.r.ROLLS, "random": (1, 1, 2, 2), "war": (1,), "police": (1,),
            "apply": (99, 3), "ageSave": (99, 3, 10), "draftRoll": (1, 1)}
    return data, (4,) * 4 if effect.startswith("reroll") else feed.get(effect, ())


def route_to(rows, actor):
    seen = {}
    route = []
    for row in rows:
        data = row.get("input", {})
        if "command" in data:
            route.clear()
        entry = data.get("press") or data.get("submit")
        if entry and row["actor"] == actor:
            key = seen.get((entry["post"], entry["edition"], entry.get("index")))
            if key:
                route.append((key, data))
        if "coverage" in row:
            seen.update((t[:3], key) for key, t in offers(row))
    return route


async def recover(g, panel, first, route, data, feed):
    if panel.owner == "keeper" or panel.effect == "join" and effects.facts(first, "membership"):
        return first
    if "fields" in data:
        receipts.lost(panel, first)
    row = first
    while True:
        boxes.inert(row)
        choices = dict(offers(row))
        if panel.key in choices:
            target = choices[panel.key]
            assert target[-1] == panel.owner
            result = await send(g, reenter(g, target, data), panel.owner, feed)
            if panel.effect == "pointsForm" and panel.caption == "Survival or a specialization":
                boxes.inert(result)
                button, = [t for (_, l), t in offers(result) if l == "Type interest points"]
                result = await send(g, answer(g, button), panel.owner, ())
                assert "Desert" in str(result["messages"]), str(result["messages"])[:245]
            return result
        if panel.effect in DOUBLE:
            raise AssertionError(("missing restored two-stat choice", panel.key, choices))
        # Work forward through the part of the original path still needed.
        candidates = [(i, key, saved) for i, (key, saved) in enumerate(route) if key in choices]
        if panel.effect == "pointBuy" and not candidates:
            # Switching a Pulp draft to 7e reopens on the sheet.
            entry, = [t for (_, label), t in choices.items() if label == "Characteristics"]
            row = await send(g, answer(g, entry), panel.owner, ())
            assert any(label == "Point buy" for (_, label), _ in offers(row))
            continue
        if panel.effect == "mythos" and not candidates:
            candidates = [(i, key, saved) for i, ((_, label), saved) in enumerate(route)
                          for key in choices if label == key[1] and "choose" in saved]
        assert candidates, (panel.key, list(choices)[:2], effects.text(row)[:80])
        i, key, saved = candidates[0] if panel.caption in ("Discard changes", "Keep editing") else candidates[-1]
        route = route[i+1:]
        target = choices[key]
        assert target[-1] == panel.owner
        row = await send(g, reenter(g, target, saved), panel.owner, ())


async def run(g, panel, way):
    from cases import _coc_draft_result as draft_result
    with patch.object(g, "emit", wraps=g.emit) as emitted:
        await publish(g, panel)
    target = locate(g, *panel.key)
    assert target[3] == panel.owner
    original = {k for k, t in offers({"coverage": g.hits}) if t[:2] == target[:2]}
    data, feed = input_for(g, panel.effect, target)
    before = boxes.snapshot(g)
    drafts = [v for k, v in before.items() if k.startswith("hero/") and v.get("status") == "draft"
              and v.get("ownerUser") == str(g.uid("hero"))]
    subject = (draft_result.selected(g, before, panel) if drafts else
               before['hero/["' + g.reader.ids.get("hero", g.iid["hero"]) + '"]'])
    if panel.effect == "join":
        from cases._coc_lists import sheet
        subject = before[f'hero/["{sheet(g, "Rita")}"]']
    with receipts.guard(g, panel, subject["hero"]):
        await exercise(g, panel, way, emitted, target, data, feed, before, subject, original)


async def exercise(g, panel, way, emitted, target, data, feed, before, subject, original):
    from cases import _coc_draft_result as draft_result
    if panel.effect in ("job", "jobRefund"):
        from cases import _coc_closing
        g.offered_card = _coc_closing.bind(g, target)
    if way == "used":
        g.require_player("peer")
        from cases._coc_changes import changes
        with changes(g, "old"):
            effects.refusal(await send(g, data, "peer", feed))
        first = await send(g, data, panel.owner, feed)
        draft_result.check(g, panel, before, first, data)
        repeat = await send(g, data, panel.owner, feed)
        if receipts.repeat(panel, first, repeat, str(g.uid("hero")), subject["hero"]):
            if not first["dice"] and not first["facts"]:
                draft_result.check(g, panel, before, repeat, data)

    if way == "used" and panel.effect == "join":
        from cases._coc_ways import displayed
        assert not displayed(g, target)  # synthetic press of a consumed invitation
    receipts.address(g, target)
    previous = g.bot
    await g.restart()
    assert previous is not g.bot
    if way == "fresh" and panel.effect in DOUBLE:
        receipts.refused_copy(await send(g, data, "peer", feed, old=True))
    restored = await send(g, data, panel.owner, feed, old=True)
    if way == "fresh" and data.get("fields"):
        from old_screens import directions
        directions(receipts.personal(restored, panel.owner), data["fields"])
    if panel.effect in PRIVATE:
        receipts.copy_back(restored, data)
    if way == "used":
        boxes.inert(restored)
        receipts.personal(restored, panel.owner)
        if panel.effect == "join":
            assert ("你的申请已在等待" if panel.fixture[1] else "Your request is already waiting for a Keeper") in effects.text(restored)
            assert "Rita" in str(first["messages"]) or effects.facts(first, "membership")
            return
        if panel.effect == "viewDraft":
            assert "/character view" in effects.text(restored)
            pick = dict(offers(restored))[panel.key]
            assert pick[-1] == panel.owner
            result = await send(g, reenter(g, pick, data), panel.owner, ())
            return draft_result.check(g, panel, before, result, data)
        receipts.used(panel, restored, first, data, str(g.uid("hero")), subject["hero"], subject["name"])
        if panel.effect == "draftRoll":
            history = await send(g, dict(command="rolls", options={}), panel.owner, ())
            receipts.personal(history, panel.owner)
            assert "Morgan · Climb" in str(history["messages"]) and not history["facts"] and not history["dice"]
    else:
        route = route_to([c.args[0] for c in emitted.call_args_list], panel.owner)
        if panel.effect in DOUBLE:
            assert set(dict(offers(restored))) == original
        result = await recover(g, panel, restored, route, data, feed)
        draft_result.check(g, panel, before, result, data)


def register(add, include_findings):
    for name, panel in cases():
        std, zh = panel.fixture
        add(name + ".used", run, panel, "used", std=std, zh=zh)
        add(name + ".fresh", run, panel, "fresh", std=std, zh=zh)
