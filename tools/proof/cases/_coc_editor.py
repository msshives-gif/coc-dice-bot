"""Open a particular box even where several edit menus and forms share a caption."""
from cases import sheet_editor, weapon_lists as weapons
from cases._coc_ways import prepare


async def section(g, source, name, pick, *, pair=False, both=False):
    zh = g.lang == "zh"
    title = {"Gear": "装备", "Talents": "天赋", "Weapons": "武器"}[name] if zh else name
    if both:
        title += " / " + {"Gear": "装备", "Talents": "天赋", "Weapons": "武器"}[name]
    if name == "Talents":
        g.talent("gadget")
    page = await g.press(await weapons.story(g), "=" + title)
    if name == "Gear" and (source != "add" or pick):
        page = await g.form(page, 0, **{"#0": "Rope"})
        page = await g.press(await weapons.story(g), "=" + title)
        if pair:
            await g.form(page, "~添加" if zh else "~Add", **{"#0": "Lantern"})
            page = await g.press(await weapons.story(g), "=" + title)
    if source != "add" or pick:
        if not pick:
            return
        options = page.get(0)[2].options
        name = weapons.ROWS[name] if source != "reload" else ".38 revolver"
        page = await g.option(page, 0, next(i for i, opt in enumerate(options) if name in opt.label))
    if source == "ask":
        await g.press(page, "~移除" if zh else "~Remove")
    if source == "add":
        button = ("编辑" if zh else "Edit") if pick else ("添加" if zh else "Add")
        await g.press(page, "~" + button)


def editing(panel):
    return panel.effect in ("gearForm", "weaponForm") and panel.caption in ("Edit", "编辑", "Edit / 编辑")


def bound_form(g, panel, hero, row):
    from cases._coc_again import offers
    (_, target), = offers(row)
    form = g.views[target[:2]][0]
    assert form.character == g.reader.ids.raw[hero]
    if panel.effect == "gearForm":
        wanted = 1
    else:
        (wanted,), = g.db.execute("SELECT weapon_id FROM investigator_weapons WHERE investigator_id=? AND name=?",
                                  (form.character, "Club"))
    assert all(field.row == wanted for field, _, _ in form.inputs), (wanted, [f.row for f, _, _ in form.inputs])
    return target


async def submit_edit(g, panel, hero, row):
    from cases import _coc_boxes as boxes
    from cases._coc_ways import answer, send
    from cases._coc_effects import messages, facts
    gear = panel.effect == "gearForm"
    target = bound_form(g, panel, hero, row)
    before = boxes.snapshot(g)
    values = {"#0": "Compass"} if gear else {"#0": "Cane", "#1": "Brawl"}
    result = await send(g, answer(g, target, values), panel.owner, ())
    messages(result)
    if gear:
        assert before[f'hero/["{hero}"]']["gear"] == "Rope\nLantern"
        boxes.changes(before, result, hero, {"gear": "Compass\nLantern"}, notices=1)
    else:
        earlier = {k: v for k, v in before.items() if k.startswith("weapon/") and v["hero"] == hero}
        assert len(earlier) >= 2
        key, = [k for k, v in earlier.items() if v["name"] == "Club"]
        assert key in result["facts"] and result["facts"][key]["name"] == "Cane", list(result["facts"])
        boxes.changes(before, result, hero, {}, extra=["weapon"], notices=1)
        saved, = facts(result, "weapon")
        assert saved["skillKey"] == "brawl" and saved["weapon"] == earlier[key]["weapon"]
        after = boxes.snapshot(g)
        assert all(after[k] == v for k, v in earlier.items() if k != key)


async def open_page(g, source, step):
    route, _, name = source.partition(".")
    if route == "return":
        if name == "peer":
            from cases._coc_routes import manual
            return await manual(g, "peer")
        section_name, _, action = name.partition(".")
        if section_name in ("Gear", "Talents", "Weapons"):
            return await section(g, action or "select", section_name, step, both=True)
        if name == "connection":
            return await open_page(g, name, step)
        page = await g.edit()
        if name in ("chars1", "chars2", "bio", "skill"):
            return await g.r.edit_form(g, page, name)
        if name == "main":
            return page
        page = await g.press(page, "story_button")
        if name == "people":
            return await g.press(page, "edit_select", value="backstory:people")
        if name == "story":
            return page
        page = await g.press(page, 2)
        page = await g.press(page, "edit_select", value="weapons")
        if name == "armour":
            return await g.press(page, "~Armour")
        if name in ("picker", "next", "card"):
            listing = await g.press(page, "~Pick from list")
            if name == "next":
                return await g.press(listing, "~Next")
            if name == "card":
                return await g.option(listing, 0, 11)
            return listing
        if name == "add":
            return await g.press(page, "~Add")
        assert name == "weapons"
        return page
    if route in ("ask", "add", "select", "reload", "rows"):
        return await section(g, route, name, step)
    if source == "spareResources":
        name = "Spare " + g.name["hero"]
        await g.cmd("character copy", g.name["hero"], name)
        return await g.press(await g.edit(name), "~HP·MP·SAN")
    if source == "spare":
        from cases._coc_lists import listing
        g.setup.append(["reserves"])
        g.game.prepare(g, g.setup[-1:])
        return await listing(g, "editor")
    if source == "public":
        g.ch = g.r.rs.LOUNGE
        form = await g.cmd("character create", g.r.play.choice("coc7e" if g.standard else "pulp"), "none", True)
        page = await g.submit(form, **g.r.BIO)
        if not g.standard:
            await g.press(page, "step_menu", value="sheet")
        return
    if route == "boxfield":
        return await g.press(await g.press(await g.edit(), "story_button"), "edit_select",
                             value="backstory:" + name)
    if source == "active":
        return await g.edit(g.name["hero"])
    if source == "both":
        await g.cmd("language", g.r.play.choice("both"))
        return await g.cmd("character view")
    if source == "card":
        return await weapons.card(g)
    if source == "new":
        return await g.r.new_sheet(g, "free")
    if source in ("finish", "unchecked", "offer", "morgan") or route == "draft":
        page = await sheet_editor.draft(g)
        if source == "finish":
            return await g.press(page, "finish_button")
        if source == "unchecked":
            return
        if source == "offer":
            return await g.press(page, "build_open_button")
        if name in ("chars1", "chars2", "bio", "resources", "skill"):
            return await g.r.edit_form(g, page, name)
    elif route == "rita":
        # Review now reopens its whole-gear form directly. Exercise Add from the actual gear list.
        await prepare(g, "witness_play.creation.gearForm." + name + ".used", step)
        page = await g.edit("Rita")
        name = "gear"
    elif source in ("connection", "people", "mind", "body") or route == "box":
        page = await g.edit()
        if source in ("mind", "body"):
            return await g.r.edit_form(g, page, "chars2" if source == "mind" else "chars1")
    else:
        return await prepare(g, source, step)
    page = await g.press(page, "story_button")
    if source == "connection":
        return await g.r.fill_box(g, page, "backstory:people", people="Aunt June")
    if name == "people" or source == "people":
        return await g.press(page, "edit_select", value="backstory:people")
    if name != "story":
        page = await g.press(page, 2)
    rows = await g.press(page, "edit_select", value=name or "weapons")
    if source == "morgan":
        return await g.press(rows, "~Pick from list")
    if name in ("gear", "weapons"):
        await g.press(rows, 0)
