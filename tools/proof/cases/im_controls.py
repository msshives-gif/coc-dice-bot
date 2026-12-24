"""Every control the second game shows, attempted five ways (plan 2.8): by someone it was not shown to, by its person,
by its person again on the same copy, after a restart on that copy, and after a restart on a freshly drawn copy
nobody had pressed. Forms are submitted the same five ways, carrying their answers. One scenario per control.

coverage.py --require-four-ways (record_all passes it for this game) checks the claim on the tape: every control a
step shows is attempted, and every control attempted is attempted every way. A control is what its press does with
its caption, so a page's Previous and a section window's Previous are two controls."""

FACES = (8, 6)
FULL = dict(subject="Kiting", difficulty="Stormy", modifier=-20, advantage=1, disadvantage=2, added=-1, buy=1,
            buy_extra=1)
OTHER = 923


async def five(g, reach, key, *, value=None, other="peer", owner="hero", feed=()):
    posts = await reach(g)
    value = value(g) if callable(value) else value      # a row's number, once the screen has made it
    await g.press(posts, key, who=other, value=value, feed=feed)
    await g.press(posts, key, who=owner, value=value, feed=feed)
    await g.press(posts, key, who=owner, value=value, feed=feed)
    await after_restart(g, posts, key, owner, value)
    fresh = await reach(g)
    await after_restart(g, fresh, key, owner, value)


async def after_restart(g, posts, key, owner, value):
    if value is None:
        await g.restart(posts, key, who=owner)
    else:
        await g.restart()
        await g.dead(posts, key, owner, True, value=value)


async def five_forms(g, reach, values, *, other="peer", owner="hero", feed=()):
    form = await reach(g)
    await g.fill(form, *values, who=other, feed=feed)
    await g.fill(form, *values, who=owner, feed=feed)
    await g.fill(form, *values, who=owner, feed=feed)
    answers = {f"#{i}": v for i, v in enumerate(values)}
    await g.restart(form, "form", who=owner, fields=answers)
    fresh = await reach(g)
    await g.restart(fresh, "form", who=owner, fields=answers)


def press_then(reach, key, who="hero", value=None, feed=()):
    """A screen reached by one more press, as its person makes it."""
    async def reached(g):
        posts = await reach(g)
        if value is not None:
            return await g.press(posts, key, who=who, value=value(g) if callable(value) else value, feed=feed)
        return await g.press(posts, key, who=who, feed=feed)
    return reached


# --- how a person reaches each screen -----------------------------------------------------------------------

async def amber(g):
    return await g.cmd("sheet", sheet=g.number("Amber"))


async def draft(g):
    return await g.cmd("sheet", name="Hazel")


async def listing(g):
    if not g.has("characters", name="Spare 0"):
        for i in range(19):
            await g.cmd("sheet", name=f"Spare {i}")
    return await g.cmd("sheet")


async def delete_prompt(g):
    await g.cmd("sheet", sheet=g.number("Amber"), name="Cedar")
    return await g.press(await g.cmd("sheet", sheet=g.number("Cedar")), "Delete")


async def roll_post(g):
    return await g.cmd("test", sheet=g.number("Amber"), feed=FACES, **FULL)


async def opposed_post(g):
    return await g.cmd("test", subject="Spark", opposed=True, feed=FACES)


async def private_view(g):
    """A roll reopened with /rolls: the private copy, with its own offers."""
    await roll_post(g)
    return await g.cmd("rolls", number=g.last("tests", "test_id"))


async def chosen_prompt(g):
    return await g.cmd("test", subject="Spark", choose=13)


async def restricted_prompt(g):
    return await g.cmd("test", subject="Drumming", feed=FACES)


async def restricted_chosen_prompt(g):
    """A restricted subject with a chosen number: one question for both reasons."""
    return await g.cmd("test", subject="Drumming", choose=12, no_spend=True)


async def restricted_answer_prompt(g):
    """An invitation answered with a restricted subject: the answerer is asked first."""
    await g.cmd("test", subject="Spark", opposed=True, who="peer", feed=FACES)
    return await g.cmd("answer", contest=g.last("contests", "contest_id"), subject="Drumming")


async def answer_prompt(g):
    await opposed_post(g)
    return await g.cmd("answer", contest=g.last("contests", "contest_id"), subject="Spark", choose=85, who="peer")


async def other_prompt(g):
    return await g.cmd("fate other", use="Anthem")


async def session_prompt(g):
    await g.cmd("fate other", use="Chorus", source="now")
    return await g.cmd("fate session", sheet=g.number("Amber"))


async def heal_prompt(g):
    n = g.number("Hazel") if g.has("characters", name="Hazel") else None
    if n is None:
        n = g.sheet(wounds=19)
        await g.cmd("condition add", sheet=n, name="Damp")
    else:
        await g.cmd("wound damage", sheet=n, amount=4)
    return await g.cmd("wound heal", sheet=n, amount=4)


async def hazel(g):
    """Hazel with a Critical Wound, Inky (two steps) and Puzzled (three)."""
    if g.has("characters", name="Hazel"):
        return g.number("Hazel")
    n = g.sheet()
    await g.cmd("wound critical", sheet=n, location="Banner", add=5, feed=(4,))
    await g.cmd("condition add", sheet=n, name="Inky")
    await g.cmd("condition add", sheet=n, name="Puzzled")
    return n


async def wounded(g):
    """Hazel, with a Critical Wound and Puzzled (Humming) on the sheet again if a press removed or moved them."""
    n = await hazel(g)
    if not g.has("im_critical_wounds", character_id=n, treated=0):
        await g.cmd("wound critical", sheet=n, location="Banner", add=5, feed=(4,))
    if not g.has("im_conditions", character_id=n, name="Puzzled", grade=1):   # at its first step of three, so a
        await g.cmd("condition add", sheet=n, name="Puzzled", step="Humming")  # Gain again of one step shows
    return n


async def critical(g):
    n = await wounded(g)
    return await g.section(n, "Critical Wounds", g.last("im_critical_wounds", "critical_id", character_id=n, treated=0))


async def critical_list(g):
    return await g.section(await wounded(g), "Critical Wounds")


async def treated(g):
    n = await wounded(g)
    if not g.has("im_critical_wounds", character_id=n, treated=1):
        await g.cmd("wound treat", sheet=n, critical=g.last("im_critical_wounds", "critical_id", character_id=n))
    return await g.section(n, "Critical Wounds", g.last("im_critical_wounds", "critical_id", character_id=n, treated=1))


async def critical_remove_prompt(g):
    return await g.press(await critical(g), "Remove")


async def puzzled(g):
    n = await wounded(g)
    return await g.section(n, "Conditions", g.condition(n, "Puzzled"))


async def condition_list(g):
    return await g.section(await wounded(g), "Conditions")


async def many(g):
    if not g.has("characters", name="Holly"):
        g.sheet("Holly")
        g.fixture("wounds", "Holly", "Banner", 4, "cloth-3", 30, 0)
    return await g.section(g.number("Holly"), "Critical Wounds")


async def specialisations(g):
    n = await hazel(g)
    if not g.has("im_specialisations", character_id=n):
        g.fixture("specialisation", "Hazel", "Kiting", "Tails", "", 1)
    return await g.section(n, "Specialisations")


async def specialisation(g):
    n = await hazel(g)
    page = await specialisations(g)
    return await g.press(page, g.r.MENU, value=g.last("im_specialisations", "specialisation_id"))


async def section_of(g, title):
    return await g.section(await hazel(g), title)


async def weapons(g):
    return await section_of(g, "Weapons")


async def picker(g, title="Weapons"):
    return await g.press(await section_of(g, title), "From the list")


async def category_search(g):
    """Miss and then find a weapon within a category, then recover the filtered selection."""
    category = await g.pick(await picker(g), "c:Clockwork")
    miss = await g.fill(await g.press(category, "Search"), "zzz")
    found = await g.fill(await g.press(miss, "Search"), "Pinwheel")
    await g.restart()
    await g.dead(found, "Weapons", "hero", True, value="e:pinwheel")


async def card(g, title="Weapons", entry="e:pinwheel"):
    return await g.pick(await picker(g, title), entry)


async def taken(g, title="Weapons", entry="e:pinwheel"):
    """A row taken from the list, shown selected on its section."""
    return await g.press(await card(g, title, entry), "Take")


async def weapon(g):
    return await taken(g)


async def armour(g):
    return await taken(g, "Armour", "e:tea-cosy")


async def kazoo(g):
    return await taken(g, "Weapons", "e:kazoo")


def greyed(posts, key):
    """A full weapon shows its Reload or Mark recharged greyed: present, not pressable."""
    if not posts.get(key)[2].disabled:
        raise ValueError(f"{key} pressable on a full weapon")


async def spent(g, entry, key):
    """A weapon taken full shows `key` greyed; spent (no rounds loaded), its section offers it pressable."""
    greyed(await taken(g, "Weapons", "e:" + entry), key)
    g.fixture("weapon", "Hazel", entry, loaded=0)
    n = await hazel(g)
    return await g.section(n, "Weapons", g.last("im_weapons", "weapon_id", character_id=n, entry=entry))


async def spent_kazoo(g):
    return await spent(g, "kazoo", "Mark recharged")


async def spent_weapon(g):
    return await spent(g, "pinwheel", "Reload")


async def stacked(g):
    """A second piece over a first on the same place: a woolly hat taken after the tea cosy can be worn over it."""
    if not g.has("im_armour", entry="tea-cosy"):
        await taken(g, "Armour", "e:tea-cosy")
    return await taken(g, "Armour", "e:woolly-hat")


async def gear(g):
    return await taken(g, "Gear", "e:kettle")


async def suit(g):
    """A powered suit, which can be switched off."""
    return await taken(g, "Armour", "e:boiler-suit")


async def full_list(g):
    """A list one row below its limit, drawn; the limit reached meanwhile; the copy drawn before still offers its
    controls (the new copy has them disabled): Type an item and Take, from a card drawn before."""
    n = await hazel(g)
    g.fixture("gear_rows", "Hazel", 49)
    before = await section_of(g, "Gear")
    old_card = await card(g, "Gear", "e:kettle")
    g.fixture("gear_rows", "Hazel", 1)
    await section_of(g, "Gear")
    await g.fill(await g.press(before, "Type an item"), "Spoon", "1", "0", "")
    await g.press(old_card, "Take")


TABLE = {"Armour": "im_armour", "Gear": "im_gear"}
KEY = {"Armour": "armour_id", "Gear": "gear_id"}


def press_then_form(reach, key, values, who="hero"):
    """A screen reached by opening a form and submitting it."""
    async def reached(g):
        return await g.fill(await g.press(await reach(g), key, who=who), *values, who=who)
    return reached


# --- the scenarios ----------------------------------------------------------------------------------------------

def button(reach, key, **kw):
    async def scenario(g):
        await five(g, reach, key, **kw)
    scenario.__doc__ = f"{key}: someone else, its person, again, after a restart, after a restart on a fresh copy."
    return scenario


def form(reach, key, values, **kw):
    async def scenario(g):
        await five_forms(g, press_then(reach, key, who=kw.get("owner", "hero")), values, **kw)
    scenario.__doc__ = f"The {key} form: submitted five ways, carrying its answers after a restart."
    return scenario


def menu(reach, row):
    async def scenario(g):
        await five(g, reach, g.r.MENU, value=row)
    scenario.__doc__ = "A section's menu: a row chosen five ways."
    return scenario


def confirm(reach, key="Confirm", **kw):
    return button(reach, key, **kw)


EDITOR_FORMS = (("Character details", ("Amber", "left", "Quick hands", "A note")),
                ("Characteristics 1 · Spark", ("45", "", "", "", "")),
                ("Characteristics 2 · Mist", ("30", "", "", "")),
                ("Advances 1 · Whistling", ("1", "", "", "", "")),
                ("Advances 2 · Carving", ("1", "", "", "", "")),
                ("Advances 3 · Craft 4", ("1", "", "", "", "")),
                ("Advances 4 · Craft 9", ("1", "", "", "", "")),
                ("Fate", ("9", "8", "6")),
                ("Wounds", ("2",)),
                ("Solars and sundries", ("40", "0")))


async def editor(g):
    return await g.press(await amber(g), "Edit")


async def stale_answer(g):
    """An answer whose question went out of date (the opener burned meanwhile) while the invitation is still open:
    its Confirm asks again in place, at the new price."""
    first = await g.cmd("test", subject="Spark", opposed=True, feed=FACES)
    pending = await g.cmd("answer", contest=g.last("contests", "contest_id"), subject="Spark", choose=85, who="peer")
    await g.press(await g.fill(await g.press(first, "Burn 1 Fate · choose 1–100"), "1"), "Confirm")
    return await g.press(pending, "Confirm", who="peer")


async def private_invitation(g):
    """The invitation on its answerer's private /rolls copy of the opened roll."""
    first = await g.cmd("test", subject="Spark", opposed=True, feed=FACES)
    await g.press(await g.fill(await g.press(first, "Burn 1 Fate · choose 1–100"), "1"), "Confirm")
    return await g.cmd("rolls", number=g.last("tests", "test_id"), who="peer")


async def private_kept(g):
    """Keep original dice pressed on the private /rolls copy: its answer's private copy offers Reverse again."""
    return (await g.press(await private_view(g), "Keep original dice")).private()


async def private_burn(g):
    """The burn's confirmation, drawn from the private /rolls copy's form."""
    return await g.fill(await g.press(await private_view(g), "Burn 1 Fate · choose 1–100"), "7")


async def many_gear(g):
    """A Gear section with more rows than one window holds."""
    n = await hazel(g)
    if not g.has("im_gear", character_id=n, name="Spoon 0"):
        g.fixture("gear_rows", "Hazel", 30)
    return await section_of(g, "Gear")


async def answer_invite_as_answerer(g):
    """The invitation is for anyone but the roller: the roller is refused; the answerer presses, again, and after a
    restart. (contest.invite presses it the other way round: the answerer once, the roller four times.)"""
    await five(g, opposed_post, "Answer an opposed roll", other="hero", owner="peer")


async def answer_form(g):
    await five_forms(g, press_then(opposed_post, "Answer an opposed roll", who="peer"), ("Spark", ""), other="hero",
                     owner="peer", feed=FACES)


async def answer_form_again(g):
    """The Answer form opened from the invitation's private copy (an answer whose prompt went out of date)."""
    await five_forms(g, press_then(private_invitation, "Answer an opposed roll", who="peer"), ("Spark", ""),
                     other="hero", owner="peer", feed=FACES)


async def screen_elsewhere(g):
    """Its person, from another channel: the screen's own check refuses (screen_channel), not the sheet's."""
    for reach, key in ((amber, "Next"), (editor, "Fate"), (critical, "Mark treated")):
        posts = await reach(g)
        g.at(OTHER)
        await g.press(posts, key)
        g.at(965)


async def sheet_gone(g):
    """Its person, after the sheet itself was deleted: the inner check refuses, not the screen's."""
    await g.cmd("sheet", sheet=g.number("Amber"), name="Cedar")
    cedar = g.number("Cedar")
    page = await g.cmd("sheet", sheet=cedar)
    menu_post = await g.press(page, "Edit")
    prompt = await g.press(await g.cmd("sheet", sheet=cedar), "Delete")
    await g.press(prompt, "Confirm")
    await g.press(page, "Next")
    await g.press(menu_post, "Fate")
    await g.cmd("sheet", sheet=cedar)          # the deleted sheet's number: still that sheet's handle on the tape


def register(add):
    for key, reach in (("Next", amber), ("Edit", amber), ("Delete", amber), ("Your sheets", amber),
                       ("Finish", draft)):
        add("sheet." + key.lower().replace(" ", "-"), button(reach, key))
    add("sheet.previous", button(press_then(amber, "Next"), "Previous"))
    add("editor.view-sheet", button(editor, "View sheet"))
    for i, (key, values) in enumerate(EDITOR_FORMS):
        add(f"editor.{i+1}.open", button(editor, key))
        add(f"editor.{i+1}.submit", form(editor, key, values))
    for title in ("Specialisations", "Critical Wounds", "Conditions", "Weapons", "Armour", "Gear"):
        async def page(g, title=title):
            return await g.page(await hazel(g), title)
        add("page." + title.lower().replace(" ", "-"), button(page, title))
    add("finish.confirm", confirm(press_then(draft, "Finish")))
    add("finish.cancel", confirm(press_then(draft, "Finish"), "Cancel"))
    add("delete.confirm", confirm(delete_prompt))
    add("delete.cancel", confirm(delete_prompt, "Cancel"))
    add("list.first", button(listing, "~Amber"))
    add("list.middle", button(listing, "~Spare 3"))
    add("list.last", button(press_then(listing, "Next"), "~Spare 18"))
    add("list.next", button(listing, "Next"))
    add("list.previous", button(press_then(listing, "Next"), "Previous"))
    for key in ("Set added SL", "+1 SL · 1 ordinary Fate", "+1 SL · 1 extra Fate", "Reroll · 1 ordinary Fate",
                "Reroll · 1 extra Fate", "Burn 1 Fate · choose 1–100", "Keep original dice"):
        name = key.split(" · ")[0].lower().replace(" ", "-").replace("+", "plus-") + ("-extra" if "extra" in key else "")
        add("roll." + name, button(roll_post, key, feed=FACES))
        add("private." + name, button(private_view, key, feed=FACES))
    add("roll.reverse-again", button(press_then(roll_post, "Keep original dice"), "Reverse again"))
    add("roll.set-sl.submit", form(roll_post, "Set added SL", ("2",)))
    add("roll.burn.submit", form(roll_post, "Burn 1 Fate · choose 1–100", ("7",)))
    add("roll.burn.confirm", confirm(burn))
    add("roll.burn.cancel", confirm(burn, "Cancel"))
    add("contest.invite", button(opposed_post, "Answer an opposed roll"))
    add("contest.invite-answerer", answer_invite_as_answerer)
    add("contest.form", answer_form)
    add("contest.answer.confirm", confirm(answer_prompt, other="hero", owner="peer", feed=FACES))
    add("contest.answer.cancel", confirm(answer_prompt, "Cancel", other="hero", owner="peer"))
    add("contest.answer-restricted.confirm", confirm(restricted_answer_prompt, other="peer", feed=FACES))
    add("contest.answer-restricted.cancel", confirm(restricted_answer_prompt, "Cancel", other="peer"))
    add("prompt.restricted-chosen.confirm", confirm(restricted_chosen_prompt))
    add("prompt.restricted-chosen.cancel", confirm(restricted_chosen_prompt, "Cancel"))
    for what, reach in (("chosen", chosen_prompt), ("restricted", restricted_prompt), ("other", other_prompt),
                        ("session", session_prompt), ("heal", heal_prompt), ("critical-remove", critical_remove_prompt),
                        ("condition-remove", press_then(puzzled, "Remove")),
                        ("special-remove", press_then(specialisation, "Remove"))):
        add(f"prompt.{what}.confirm", confirm(reach))
        add(f"prompt.{what}.cancel", confirm(reach, "Cancel"))
    add("critical.menu", menu(critical_list, lambda g: g.last("im_critical_wounds", "critical_id")))
    for key in ("Edit", "Remove", "Mark treated", "View sheet", "Add a Critical Wound"):
        add("critical." + key.lower().replace(" ", "-"), button(critical, key))
    add("critical.mark-untreated", button(treated, "Mark untreated"))
    add("critical.add.submit", form(critical, "Add a Critical Wound", ("Drum", "3", "", "")))
    add("critical.edit.submit", form(critical, "Edit", ("Banner", "9", "yes", "noted")))
    add("critical.window-next", button(many, "Next"))
    add("critical.window-previous", button(press_then(many, "Next"), "Previous"))
    add("condition.menu", menu(condition_list, lambda g: g.condition(g.number("Hazel"), "Puzzled")))
    for key in ("Edit", "Remove", "Gain again", "View sheet", "Add a condition"):
        add("condition." + key.lower().replace(" ", "-"), button(puzzled, key))
    add("condition.add.submit", form(puzzled, "Add a condition", ("Giddy", "", "a fall", "")))
    add("condition.edit.submit", form(puzzled, "Edit", ("Puzzled", "Silent", "a riddle", "noon")))
    add("special.add", button(specialisations, "Add a specialisation"))
    add("special.add.submit", form(specialisations, "Add a specialisation", ("Whistling", "Lilt", "", "2")))
    add("special.menu", menu(specialisations, lambda g: g.last("im_specialisations", "specialisation_id")))
    for key in ("Edit", "Remove", "View sheet"):
        add("special." + key.lower().replace(" ", "-"), button(specialisation, key))
    add("special.edit.submit", form(specialisation, "Edit", ("Kiting", "Tails", "", "2")))
    for title, typed, values in (("Weapons", "Type a weapon", ("Umbrella", "", "kiting (tails)", "2+Ti", "")),
                                 ("Armour", "Type armour", ("Glow", "", "", "0", "")),
                                 ("Gear", "Type an item", ("Spoon", "1", "0", ""))):
        lower = title.lower()

        async def section_reach(g, title=title):
            return await section_of(g, title)

        async def picker_reach(g, title=title):
            return await picker(g, title)
        add(f"{lower}.from-the-list", button(section_reach, "From the list"))
        add(f"{lower}.view-sheet", button(section_reach, "View sheet"))
        add(f"{lower}.typed", button(section_reach, typed))
        add(f"{lower}.typed.submit", form(section_reach, typed, values))
        add(f"{lower}.picker.search", button(picker_reach, "Search"))
        add(f"{lower}.picker.type-it", button(picker_reach, "Type it"))
        add(f"{lower}.picker.cancel", button(picker_reach, "Cancel"))
        add(f"{lower}.picker.search.submit", form(picker_reach, "Search", ("o",)))
    add("weapons.picker.entry", button(picker, "Weapons", value="e:pinwheel"))
    add("weapons.picker.category", button(picker, "Every category", value="c:Paper"))
    add("weapons.picker.category-search", category_search)
    add("weapons.card.take", button(card, "Take"))
    add("gear.solars", button(lambda g: section_of(g, "Gear"), "Solars and sundries"))
    add("gear.solars.submit", form(lambda g: section_of(g, "Gear"), "Solars and sundries", ("40", "0")))
    add("gear.full", full_list)
    for key in ("Edit", "Remove", "Ammunition", "Traits and fittings", "Switch off", "Roll Confetti"):
        add("weapon." + key.lower().replace(" ", "-"), button(weapon, key))
    add("weapon.reload", button(spent_weapon, "Reload"))
    for key in ("Edit", "Remove", "Fittings and damage"):
        add("armour." + key.lower().replace(" ", "-"), button(armour, key))
    for key in ("Edit", "Remove"):
        add("gear-row." + key.lower().replace(" ", "-"), button(gear, key))
    add("weapon.ammunition.submit", form(weapon, "Ammunition", ("3", "3", "1", "Glitter Pellets", "1")))
    for title, entry, category, row_menu, take in (("Armour", "e:tea-cosy", "c:Knitted", "Armour", armour),
                                                   ("Gear", "e:kettle", "c:Kitchen", "Gear", gear)):
        lower = title.lower()

        async def picker_reach(g, title=title):
            return await picker(g, title)

        async def card_reach(g, title=title, entry=entry):
            return await card(g, title, entry)
        entries = "Armour, shields and force fields" if title == "Armour" else "Gear"
        add(f"{lower}.picker.entry", button(picker_reach, entries, value=entry))
        add(f"{lower}.picker.category", button(picker_reach, "Every category", value=category))
        add(f"{lower}.card.take", button(card_reach, "Take"))
        add(f"{lower}.card.back", button(card_reach, "Back to the list"))
        add(f"{lower}.menu", button(take, row_menu, value=lambda g, t=title: g.last(TABLE[t], KEY[t])))
    add("weapons.card.back", button(card, "Back to the list"))
    add("weapons.menu", button(weapon, "Weapons", value=lambda g: g.last("im_weapons", "weapon_id")))
    for title in ("Weapons", "Armour", "Gear"):
        async def searched(g, title=title):
            return await g.fill(await g.press(await picker(g, title), "Search"), "o")
        add(f"{title.lower()}.picker.clear-search", button(searched, "Clear search"))
    add("weapon.clear-the-roll", button(press_then(weapon, "Roll Confetti", feed=(6,)), "Clear the roll"))
    add("weapon.switch-on", button(press_then(weapon, "Switch off"), "Switch on"))
    add("armour.take-off", button(armour, "Take off"))
    add("armour.wear", button(press_then(armour, "Take off"), "Wear"))
    add("gear-row.wear", button(gear, "Wear"))
    add("gear-row.take-off", button(press_then(gear, "Wear"), "Take off"))
    add("weapon.traits.submit", form(weapon, "Traits and fittings", ("fizz (2), sticky", "gilded", "Hat Pin", "0", "")))
    add("weapon.edit.submit", form(weapon, "Edit", ("Pinwheel", "", "kiting (tails)", "7", "Garden")))
    add("armour.fittings.submit", form(armour, "Fittings and damage", ("Creaky", "Banner 1", "", "")))
    add("armour.edit.submit", form(armour, "Edit", ("Tea Cosy", "", "", "2", "")))
    add("gear-row.edit.submit", form(gear, "Edit", ("Kettle", "2", "4", "")))
    add("weapon.roll-fizzles", button(kazoo, "Roll Fizzles", feed=(3,)))
    add("weapon.mark-recharged", button(spent_kazoo, "Mark recharged"))
    add("armour.switch-off", button(suit, "Switch off"))
    add("armour.switch-on", button(press_then(suit, "Switch off"), "Switch on"))
    add("private.reverse-again", button(private_kept, "Reverse again"))
    add("private.set-sl.submit", form(private_view, "Set added SL", ("2",)))
    add("private.burn.submit", form(private_view, "Burn 1 Fate · choose 1–100", ("7",)))
    add("private.burn.confirm", confirm(private_burn))
    add("private.burn.cancel", confirm(private_burn, "Cancel"))
    add("contest.invite-again", button(private_invitation, "Answer an opposed roll", other="hero", owner="peer"))
    add("contest.answer-again.confirm", confirm(stale_answer, other="hero", owner="peer", feed=FACES))
    add("contest.answer-again.cancel", confirm(stale_answer, "Cancel", other="hero", owner="peer"))
    add("contest.form-again", answer_form_again)
    add("gear.window-next", button(many_gear, "Next"))
    add("gear.window-previous", button(press_then(many_gear, "Next"), "Previous"))
    for what, reach in (("weapon", weapon), ("armour", armour), ("gear-row", gear)):   # each section's removal asks
        add(f"prompt.{what}-remove.confirm", confirm(press_then(reach, "Remove")))
        add(f"prompt.{what}-remove.cancel", confirm(press_then(reach, "Remove"), "Cancel"))
    add("armour.wear-over", button(stacked, "Wear over"))
    add("armour.wear-under", button(press_then(stacked, "Wear over"), "Wear under"))
    add("layers.elsewhere", screen_elsewhere)
    add("layers.sheet-gone", sheet_gone)


async def burn(g):
    """The burn's confirmation, drawn from its form."""
    return await g.fill(await g.press(await roll_post(g), "Burn 1 Fate · choose 1–100"), "7")
