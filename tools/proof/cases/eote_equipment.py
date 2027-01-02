"""Listed equipment through the owner controls and actual attacks."""
from cases.eote_advancement import funds, section
from cases.gateway_menus import entry as topic_index
from cases.eote_checks import pair
from cases.eote_controls import then
from cases.eote_fights import equip
from cases.eote_gear import pick
from cases.eote_guidance import BACK, shopping
from cases.eote_table import edit, messages, private, ready, reopen, scalar, setup
from cases.eote_ways import presses


async def card(g, page, index):
    return await g.option(await g.press(page, "Pick from list"), g.r.MENU, index)


async def restricted(g):
    page = await g.press(await shopping(g), "Gear")
    item = await card(g, page, 3)
    assert all(s in messages(g) for s in ("Restricted", "p. 42", "Rarity 8", "Hard points 6"))
    ask = await g.press(item, "Add and pay")
    assert "GM" in messages(g) and "p. 97" in messages(g) and "Use Wear" in messages(g)
    page = await g.restart(ask, "Confirm")
    page = await g.press(await g.press(await g.option(page, g.r.MENU), "Wear"), "Confirm")
    assert protection(g) == (0, 0, 0) and "armour 3" in messages(g)
    review = await g.press(await g.press(page, BACK), "Review")
    undo = await g.press(await g.press(review, "7. Edit Apply"), "Undo foundation")
    await g.press(undo, "Confirm")
    assert protection(g) == (0, 0, 0)


def protection(g):
    return tuple(g.db.execute("SELECT soak_extra,ranged,melee FROM eote_sheets ORDER BY character_id").fetchone())


async def selected(g, index=0):
    return await g.option(await section(g, "Gear"), g.r.MENU, index)


async def first(g):
    await ready(g)
    await g.press(await pick(g, 1), "Confirm")
    return await selected(g)


async def worn(g):
    await g.press(await g.press(await first(g), "Wear"), "Confirm")
    return await selected(g)


async def second(g):
    await worn(g)
    await g.press(await pick(g, 3), "Confirm")
    return await selected(g, 1)


async def protection_check(g):
    a, b = await pair(g)
    await g.press(await pick(g, 3), "Confirm")
    ask = await g.press(await selected(g), "Wear")
    assert "Soak · 5 → 8" in messages(g) and "Melee defence · 0 → 2" in messages(g)
    assert ask.get("Confirm")[2].style.name == "success"
    await g.restart(ask, "Confirm")
    await g.press(ask, "Confirm")
    assert protection(g) == (2, 1, 0)
    page = await reopen(g)
    for total in ("Extra soak · 5", "Ranged defence · 2", "Melee defence · 2"):
        assert total in messages(g)
    form = await g.press(await g.press(page, "Edit"), "Soak and defence")
    fields = form.form()[0].children
    assert [(f.text, f.component.default) for f in fields] == [
        ("Other soak", "2"), ("Other ranged defence", "1"), ("Other melee defence", "0")]
    assert all("Worn listed armour" in f.description and len(f.description) <= 100 for f in fields)
    weapon = await equip(g, b, ("Wind", "kit", "9 2 nest", "", ""), who="peer")
    preview = await g.cmd("attack", who="peer", weapon=weapon, target=a)
    assert "Target defence · 2 Soot" in messages(g)
    post = await g.press(preview, "Confirm", who="peer", feed=[1] + [3]*8)
    assert "Soak · 3 + 5" in messages(g) and "Wounds +2" in messages(g)
    await g.press(post, "Apply hit")
    assert scalar(g, "SELECT max(wounds) FROM eote_sheets") == 2
    await g.press(await g.press(await selected(g), "Take off"), "Confirm")
    assert protection(g) == (2, 1, 0)


async def layers(g):
    choices = await g.press(await second(g), "Wear")
    assert choices.has("Add soak") and choices.has("Keep the better soak")
    assert "7 → 10" in messages(g) and "7 → 8" in messages(g)
    await g.press(await g.press(choices, "Keep the better soak"), "Confirm")
    assert "Soak 8" in messages(g)
    await apply_row(g, "Add soak")
    assert "Soak 10" in messages(g)
    await apply_row(g, "Keep the better soak")
    assert "Soak 8" in messages(g)
    await apply_row(g, "Take off")
    await g.press(await pick(g, 3), "Confirm")
    duplicate = await g.press(await selected(g, 2), "Wear")
    assert duplicate.has("Confirm") and "Soak · 8 → 8" in messages(g)
    await g.press(duplicate, "Confirm")
    removal = await g.press(await selected(g, 1), "Remove item")
    assert "Rain wrap" in messages(g) and "Take off" not in messages(g)
    await g.press(removal, "Confirm")
    assert "Soak 8" in messages(g)
    await apply_row(g, "Remove item", 1)
    assert protection(g) == (2, 1, 0) and "armour 3" not in messages(g)


async def apply_row(g, label, index=0):
    return await g.press(await g.press(await selected(g, index), label), "Confirm")


async def mark(g, flag):
    await g.fill(await g.press(await selected(g), "Edit"), "Wrap", "1", "1", flag, "0")


async def edit_worn(g):
    await worn(g)
    await mark(g, "0")
    await apply_row(g, "Wear")
    await apply_row(g, "Take off")
    assert protection(g) == (2, 1, 0)
    await reopen(g)
    assert " = 5" in messages(g)


async def copied(g):
    await first(g)
    await edit(g, await reopen(g), "Soak and defence", "2", "2", "1")
    await apply_row(g, "Wear")
    await g.press(await pick(g, 3), "Confirm")
    choices = await g.press(await selected(g, 1), "Wear")
    await g.press(await g.press(choices, "Keep the better soak"), "Confirm")
    copy = await g.cmd("sheet", name="Pine", sheet=scalar(g, "SELECT character_id FROM characters"))
    row = await g.option(await g.press(copy, "Gear"), g.r.MENU, 1)
    await g.press(await g.press(row, "Take off"), "Confirm")
    assert scalar(g, "SELECT soak_extra FROM eote_sheets ORDER BY character_id DESC") == 2
    assert "Soak 7" in messages(g)


async def legacy(g):
    await first(g)
    await edit(g, await reopen(g), "Soak and defence", "1", "0", "0")
    await mark(g, "1")
    await apply_row(g, "Take off")
    assert protection(g) == (1, 0, 0)
    await apply_row(g, "Wear")
    await reopen(g)
    assert "Soak 6 · Root 3 + armour 2 + other 1" in messages(g)
    assert protection(g) == (1, 0, 0)


async def shield(g):
    await ready(g)
    await g.press(await pick(g, 5), "Confirm")
    await mark(g, "1")
    await reopen(g)
    assert "Melee defence · 3" in messages(g) and "Ranged defence · 3" in messages(g)


async def changed_list(g):
    await worn(g)
    setup(g, "new_suit")
    await apply_row(g, "Take off")
    assert protection(g) == (2, 1, 0)
    await g.press(await selected(g), "Wear")
    assert "Soak · 5 → 13" in messages(g)
    setup(g, "restore")
    await reopen(g)


async def confirm_attack(g, preview, restart, feed):
    if restart:
        return await g.restart(preview, "Confirm", components=True, feed=feed)
    return await g.press(preview, "Confirm", feed=feed)


async def symbols(g, quality, rating, expected, restart):
    a, b = await pair(g)
    weapon = await equip(g, a, ("Glow", "kit", f"9 {rating} nest", quality, ""))
    preview = await g.cmd("attack", weapon=weapon, target=b)
    assert "automatic" in messages(g)
    post = await confirm_attack(g, preview, restart, [4, 2] + [3]*8)
    assert bool(post.has("Buy critical (1–1)")) == (expected >= rating)
    assert scalar(g, "SELECT json_extract(record,'$.net.effects') FROM test_versions") == expected
    assert "automatic" in messages(g) and f"Remaining · {expected} advantage" in messages(g)
    menu = await g.press(post, "Spend advantage")
    assert menu.has(g.r.MENU)


async def close_zero(g):
    a, b = await pair(g)
    weapon = await equip(g, a, ("Bud", "kit", "+0 2 nest", "rust", ""))
    await g.press(await g.cmd("attack", weapon=weapon, target=b), "Confirm", feed=[1] + [3]*8)
    assert "Damage · base 1 + successes 1 = 2" in messages(g)


async def named(g, restart):
    a, b = await pair(g)
    entry = await card(g, await section(g, "Weapons"), 1)
    await g.press(await g.press(entry, "Add free"), "Confirm")
    weapon = scalar(g, "SELECT weapon_id FROM eote_weapons")
    preview = await g.cmd("attack", weapon=weapon, target=b)
    for text in ("p. 211", "strain", "p. 163", "GM", "decline"):
        assert text in messages(g)
    await confirm_attack(g, preview, restart, [1] + [3]*8)
    assert "p. 163" in messages(g) and "p. 211" in messages(g)
    assert "organic" in messages(g) and "Crippled" in messages(g)
    assert scalar(g, "SELECT json_extract(qualities,'$.dust') FROM eote_weapons") == 4
    assert scalar(g, "SELECT json_extract(qualities,'$.flare') FROM eote_weapons") == 0


async def special(g):
    a, b = await pair(g)
    entry = await card(g, await section(g, "Weapons"), 4)
    await g.press(await g.press(entry, "Add free"), "Confirm")
    weapon = scalar(g, "SELECT max(weapon_id) FROM eote_weapons")
    preview = await g.cmd("attack", weapon=weapon, distance="bank", target=b)
    assert "tripod" in messages(g) and "premature" in messages(g)
    await g.press(preview, "Confirm", feed=[1] + [3]*8)
    assert "short range" in messages(g) and "Decline" in messages(g)


async def added_copy(g):
    await added(g)
    copy = await g.cmd("sheet", name="Pine", sheet=scalar(g, "SELECT character_id FROM characters"))
    assert "Soak 10" in messages(g)
    row = await g.option(await g.press(copy, "Gear"), g.r.MENU, 1)
    assert row.has("Keep the better soak")


async def older(g):
    a, b = await pair(g)
    weapon = await equip(g, a, ("Pea", "kit", "9 2 nest", "gle 2, gold", ""))
    setup(g, "no_roles")
    await g.cmd("attack", weapon=weapon, target=b)
    assert "only what" in messages(g) and "Help" in messages(g)
    page = await g.cmd("help")
    fights = await g.option(page, g.r.MENU, topic_index(page, g.r.MENU, "fights"))
    await g.press(fights, "Next")
    for word in ("1 boo", "1 set", "1 dif", "Brawn", "1 damage", "1 threat", "1 advantage"):
        assert word in messages(g)
    setup(g, "restore")
    await reopen(g)


async def prices(g):
    await pair(g)
    await card(g, await section(g, "Weapons"), 4)
    assert "half" not in messages(g)
    await card(g, await section(g, "Weapons"), 2)
    assert "Edit → Experience and credits" in messages(g)


async def guided_price(g):
    await card(g, await g.press(await shopping(g), "Weapons"), 2)
    assert "Adjust credits" in messages(g) and "heavy" in messages(g)


async def passive(g):
    a, b = await pair(g)
    weapon = await equip(g, a, ("Twig", "kit", "4 2 nest", "gle 2, fog 1, oak 3, gold", ""))
    preview = await g.cmd("attack", weapon=weapon, target=b)
    for line in ("Gleam · 2 Mint", "Fog · 1 Soot", "Oak · 1 Stone", "Gold", "automatic advantage", "Defensive"):
        assert line in messages(g), messages(g)
    await g.press(preview, "Confirm", feed=[1] + [3]*12)
    assert "Damage · base 5 + successes 1 = 6" in messages(g)
    weapon = await equip(g, a, ("Petal", "kit", "0 2 nest", "rust", ""))
    preview = await g.cmd("attack", weapon=weapon)
    assert "automatic threat" in messages(g)
    await g.press(preview, "Confirm", feed=[1] + [3]*6)
    assert "Damage · base 0 + successes 1 = 1" in messages(g)


async def reminders(g):
    a, b = await pair(g)
    weapon = await equip(g, a, ("Fluff", "win", "7 2 ridge", "nee 1, mist 2, rain, dust 1, frost 1, dew", ""))
    await g.cmd("attack", weapon=weapon, target=b, distance="bank")
    for text in ("Cortosis", "optional", "first", "GM", "1 dif", "Mist", "ammunition", "rounds", "Blast", "Ion"):
        assert text in messages(g), messages(g)


async def stun(g):
    a, b = await pair(g)
    await funds(g)
    entry = await card(g, await section(g, "Weapons"), 2)
    assert "half" in messages(g) and "p. 63" in messages(g)
    ask = await g.press(entry, "Add and pay")
    await g.restart(ask, "Confirm")
    assert scalar(g, "SELECT credits FROM eote_sheets ORDER BY character_id") == 57
    assert scalar(g, "SELECT sum(encumbrance) FROM eote_weapons") == 2
    assert scalar(g, "SELECT count(*) FROM eote_weapons") == 2
    weapon = scalar(g, "SELECT weapon_id FROM eote_weapons WHERE name='Petal bow · stun' AND band='bank'")
    await g.cmd("attack", weapon=weapon, target=b, distance="brook")
    private(g)
    assert not scalar(g, "SELECT count(*) FROM tests")
    preview = await g.cmd("attack", weapon=weapon, target=b, distance="bank")
    post = await g.press(preview, "Confirm", feed=[1] + [3]*8)
    await g.press(post, "Apply hit", who="peer")
    assert scalar(g, "SELECT max(strain) FROM eote_sheets") == 4
    assert not scalar(g, "SELECT max(wounds) FROM eote_sheets")


async def paired_undo(g):
    page = await g.press(await shopping(g), "Weapons")
    item = await card(g, page, 3)
    page = await g.press(await g.press(item, "Add and pay"), "Confirm")
    assert scalar(g, "SELECT count(*) FROM eote_weapons WHERE band='nest'") == 2
    assert scalar(g, "SELECT count(*) FROM eote_weapons WHERE qualities LIKE '%needle%'") == 1
    review = await g.press(await g.press(page, BACK), "Review")
    undo = await g.press(await g.press(review, "7. Edit Apply"), "Undo foundation")
    await g.press(undo, "Confirm")
    assert not scalar(g, "SELECT count(*) FROM eote_weapons")


async def effects(g):
    await ready(g)
    for index, text in ((0, "Adjustments"), (1, "environment"), (4, "Brawn"), (5, "wearer")):
        await card(g, await section(g, "Gear"), index)
        assert text in messages(g)


async def attachments(g):
    await ready(g)
    for key in ("Gear", "Weapons"):
        await section(g, key)
        assert "Attachments and hard points" in messages(g)


async def layered(g, label="Keep the better soak"):
    choice = await g.press(await second(g), "Wear")
    await g.press(await g.press(choice, label), "Confirm")
    return await selected(g)


async def added(g):
    return await layered(g, "Add soak")


async def action(g, source, label, fresh, expected=None):
    page = await source(g)
    before = protection(g)
    count = scalar(g, "SELECT count(*) FROM events WHERE kind='gear'")
    async for mode, response in presses(g, page, label, fresh):
        if mode == "first" and label not in ("Confirm", "Cancel"):
            assert response.has("Confirm") or response.has("Add soak")
        assert protection(g) == before
        if expected:
            assert scalar(g, "SELECT sum(worn) FROM eote_gear") == expected[0]
            assert scalar(g, "SELECT armour_add FROM eote_sheets") == expected[1]
        assert scalar(g, "SELECT count(*) FROM events WHERE kind='gear'") == count + bool(expected)


async def recovered(g, source, label, expected, compare=False):
    """Reopen the row, use its new controls, then answer the actual stored question after restart."""
    row = await source(g)
    original = protection(g)
    count = scalar(g, "SELECT count(*) FROM events WHERE kind='gear'")
    opener = "Wear" if compare else label
    await g.restart(row, opener, who="peer", components=True)
    private(g)
    assert scalar(g, "SELECT count(*) FROM events WHERE kind='gear'") == count
    row = await g.dead(row, opener, "hero", True, components=True)
    private(g)
    if compare:
        choices = await g.press(row, "Wear")
        assert "7 → 10" in messages(g) and "7 → 8" in messages(g)
        assert choices.has("Add soak") and choices.has("Keep the better soak")
        row = choices
    post = g.line["messages"][-1]["post"]
    question = await g.press(row, label)
    private(g)
    assert any(m.get("post") == post for m in g.line["messages"])
    assert scalar(g, "SELECT count(*) FROM events WHERE kind='gear'") == count
    if label == "Cancel":
        assert question.has("Wear") and not question.has("Confirm")
        assert not question.has("Cancel") and not question.has("Add soak")
    else:
        assert question.has("Confirm") and question.has("Cancel")
        if label == "Remove item":
            assert "Soak · 7 → 5" in messages(g)
        await g.restart(question, "Confirm", who="peer", components=True)
        private(g)
        assert scalar(g, "SELECT count(*) FROM events WHERE kind='gear'") == count
        await g.dead(question, "Confirm", "hero", True, components=True)
        assert scalar(g, "SELECT count(*) FROM events WHERE kind='gear'") == count + 1
    assert protection(g) == original
    assert scalar(g, "SELECT coalesce(sum(worn),0) FROM eote_gear") == expected[0]
    assert scalar(g, "SELECT armour_add FROM eote_sheets") == expected[1]
    if label == "Remove item":
        assert not scalar(g, "SELECT count(*) FROM eote_gear")


def register(add):
    for case in (restricted, protection_check, layers, legacy, edit_worn, copied, shield, changed_list, close_zero,
                 special, added_copy, older, prices, guided_price, passive, reminders, stun, paired_undo, effects, attachments):
        add(case.__name__, case)
    for suffix, restart in (("", True), (".live", False)):
        add("named" + suffix, named, restart)
        add("inferior" + suffix, symbols, "rust", 2, 1, restart)
        add("superior" + suffix, symbols, "gold", 3, 3, restart)
    choose = then(second, "Wear")
    add("recovered.remove", recovered, worn, "Remove item", (0, 0))
    add("recovered.back", recovered, second, "Cancel", (1, 0), True)
    after = dict(wear=(1, 0), off=(0, 0), stack=(2, 1), best=(2, 0), add_again=(2, 1), best_again=(2, 0))
    for key, source, label in (("wear", first, "Wear"), ("off", worn, "Take off"), ("choose", second, "Wear"),
                               ("stack", choose, "Add soak"), ("best", choose, "Keep the better soak"),
                               ("add_again", layered, "Add soak"), ("best_again", added, "Keep the better soak"),
                               ("back", choose, "Cancel")):
        if key in after:
            compare = key in ("stack", "best")
            add("recovered." + key, recovered, second if compare else source, label, after[key], compare)
        for fresh in (True, False):
            suffix = ".fresh" if fresh else ".used"
            add(key + suffix, action, source, label, fresh)
            if key not in ("choose", "back"):
                for answer in ("Confirm", "Cancel"):
                    add(key + "." + answer + suffix, action, then(source, label), answer, fresh,
                        after[key] if answer == "Confirm" else None)
