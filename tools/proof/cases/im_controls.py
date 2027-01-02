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
    caption = key(g) if callable(key) else key           # a caption naming a row, once the screen has made it
    await g.press(posts, caption, who=other, value=value, feed=feed)
    await g.press(posts, caption, who=owner, value=value, feed=feed)
    await g.press(posts, caption, who=owner, value=value, feed=feed)
    await after_restart(g, posts, caption, owner, value)
    fresh = await reach(g)
    await after_restart(g, fresh, key(g) if callable(key) else key, owner, value)


async def after_restart(g, posts, key, owner, value):
    if value is None:
        await g.restart(posts, key, who=owner)
    else:
        await g.restart()
        await g.dead(posts, key, owner, True, value=value)


async def five_forms(g, reach, values, *, other="peer", owner="hero", feed=()):
    form = await reach(g)
    await g.fill(form, *values, who=other, feed=feed)
    gear = g.scenario == "im_controls.gear.typed.submit"
    if gear:
        refusal, = g.line["messages"]
        assert refusal["private"] and refusal["content"] == "⚠️ Only the person who opened this can use it."
        assert not refusal["controls"]
    await g.fill(form, *values, who=owner, feed=feed)
    await g.fill(form, *values, who=owner, feed=feed)
    if gear:
        assert g.shows("This form was already saved. This copy made no further changes.")
    answers = {f"#{i}": v for i, v in enumerate(values)}
    saved = await g.restart(form, "form", who=owner, fields=answers)
    if gear:
        assert saved.has("Type an item") and saved.has("Edit") and saved.has("Remove")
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


async def collapsed(g):
    """A force field that collapsed under its Overload (p. 142), as an attack leaves it: its section offers to switch
    it on as repaired, which asks first."""
    n = await hazel(g)
    if not g.has("im_armour", character_id=n, entry="soap-bubble"):
        await taken(g, "Armour", "e:soap-bubble")
    g.fixture("collapsed", "Hazel", "soap-bubble")
    return await g.section(n, "Armour", g.last("im_armour", "armour_id", character_id=n, entry="soap-bubble"))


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

# --- an attack (tools/proof/cases/im_attacks.py): the target's answers are for its player, "no answer" and a Fumble
# roll for the attacker, a pending result's Apply and Decline for the player of the record each part lands on ---

async def _fighters(g, entry, guard="brolly"):
    if not g.has("characters", name="Striker"):
        g.sheet("Striker", Sp=40)
        g.fixture("armed", "Striker", entry)
        g.sheet("Guard", who="peer", Sp=40)
        g.fixture("armed", "Guard", guard)
        await g.cmd("test", subject="Spark", sheet=g.number("Guard"), who="peer", feed=(5, 5))  # at this table
    return g.number("Striker"), g.last("im_weapons", "weapon_id", character_id=g.number("Striker"))


async def attack_post(g):
    striker, weapon = await _fighters(g, "brolly")
    return await g.cmd("attack", weapon=weapon, target=g.number("Guard"), sheet=striker, feed=(3, 5, 1, 1, 1, 1))


async def shielded_post(g):
    """An attack on a Guard who holds a shield: its answers with the shield (p. 142)."""
    striker, weapon = await _fighters(g, "peashooter")
    if not g.has("im_armour", name="Tray"):
        g.fixture("armoured", "Guard", "Tray", "", None, "Brim (3)")
    return await g.cmd("attack", weapon=weapon, target=g.number("Guard"), sheet=striker, distance="Hill",
                       feed=(3, 5, 1, 1, 1, 1))


async def shielded_melee(g):
    striker, weapon = await _fighters(g, "brolly")
    if not g.has("im_armour", name="Tray"):
        g.fixture("armoured", "Guard", "Tray", "", None, "Brim (3)")
    return await g.cmd("attack", weapon=weapon, target=g.number("Guard"), sheet=striker, feed=(3, 5, 1, 1, 1, 1))


async def bare_post(g):
    """A melee attack on Bare, the peer's sheet holding a shield but no weapon: unarmed, with or without it."""
    striker, weapon = await _fighters(g, "brolly")
    if not g.has("characters", name="Bare"):
        g.sheet("Bare", who="peer", Sp=40)
        g.fixture("armoured", "Bare", "Lid", "", None, "Brim (1)")
        await g.cmd("test", subject="Spark", sheet=g.number("Bare"), who="peer", feed=(5, 5))
    return await g.cmd("attack", weapon=weapon, target=g.number("Bare"), sheet=striker, feed=(3, 5, 1, 1, 1, 1))


async def pending_result(g):
    """A hit nobody defended: its result pending on the answer's post, with Apply and Decline for the Guard."""
    posts = await attack_post(g)
    return await g.press(posts, "No defence", who="peer")


async def pending_private(g):
    """The Guard's private copy of a pending result (its own answer): Apply and Decline there too."""
    await pending_result(g)
    return await g.cmd("rolls", number=g.last("tests", "test_id"), who="peer")


async def struck_back(g):
    """The Guard's Critical defence (22 with the Brolly's guard) against a 33: a blow struck back on the Striker,
    pending with Apply and Decline for the Striker's player."""
    striker, weapon = await _fighters(g, "brolly")
    posts = await g.cmd("attack", weapon=weapon, target=g.number("Guard"), sheet=striker, feed=(3, 3, 5, 7, 3, 4))
    return await g.press(posts, "Oppose: Brolly", who="peer", feed=(2, 2))


async def worn_choice(g):
    """A wearing hit where two pieces could be outermost: Apply names the piece the Guard's player picks (W16)."""
    striker, _ = await _fighters(g, "peashooter")
    if not g.has("im_weapons", name="Pinwheel"):
        g.fixture("armed", "Striker", "pinwheel")
    for piece in ("Vest", "Coat"):  # worn through by an earlier Apply: put on again
        if not g.has("im_armour", name=piece):
            g.fixture("armoured", "Guard", piece, "Everywhere", 2)
    pin = g.last("im_weapons", "weapon_id", character_id=striker)
    posts = await g.cmd("attack", weapon=pin, target=g.number("Guard"), sheet=striker, distance="Hill",
                        feed=(2, 1, 1, 1, 1, 1))
    return await g.press(posts, "No defence", who="peer")


async def own_card(g):
    """One person rolled both sides, so the maker's private buttons name the record."""
    striker, weapon = await _fighters(g, "peashooter")
    if not g.has("characters", name="Grub"):
        await g.cmd("combatant new", name="Grub", wounds=30, role="Pawn")
    posts = await g.cmd("attack", weapon=weapon, target=g.number("Grub"), sheet=striker, feed=(2, 3, 1, 1, 1, 1))
    return (await g.press(posts, "No defence")).private()


async def card_melee(g):
    striker, weapon = await _fighters(g, "brolly")
    if not g.has("characters", name="Moth"):
        await g.cmd("combatant new", who="peer", name="Moth", wounds=9, role="Pawn", melee=40, weapon="Fan", damage=3)
    return await g.cmd("attack", weapon=weapon, target=g.number("Moth"), sheet=striker, feed=(3, 5, 5, 7, 3, 4))


async def card_counter(g):
    """The attacker can settle the blow back on a private copy of the card's answer."""
    await g.press(await card_melee(g), "Oppose: Fan", who="peer", feed=(2, 2))
    return await g.cmd("rolls", number=g.last("tests", "test_id"))


def vest(g):
    return f"Apply: destroy Vest (#{g.last('im_armour', 'armour_id', name='Vest')})"


def coat(g):
    return f"Apply: destroy Coat (#{g.last('im_armour', 'armour_id', name='Coat')})"


async def by_hand_result(g):
    """+0 against +0 at equal skill (W7): the GM's, closed by the Guard's player."""
    striker, weapon = await _fighters(g, "peashooter")
    posts = await g.cmd("attack", weapon=weapon, target=g.number("Guard"), sheet=striker, feed=(4, 10, 1, 1, 1, 1))
    return await g.press(posts, "Dodge", who="peer", feed=(4, 10))


async def unaware_post(g):
    """An unaware Guard: the result pending on the attack's own post."""
    striker, weapon = await _fighters(g, "peashooter")
    return await g.cmd("attack", weapon=weapon, target=g.number("Guard"), sheet=striker, unaware=True,
                       feed=(2, 2, 4, 1, 5, 1))


async def expired_attack(g):
    """An attack nobody answered in time, its post redrawn by a late press: it offers "no answer"."""
    posts = await attack_post(g)
    g.later(1801)
    return await g.press(posts, "Dodge", who="peer")


async def expired_private(g):
    """The attacker's private copy of an attack nobody answered in time: it offers "no answer" to them alone."""
    await attack_post(g)
    g.later(1801)
    return await g.cmd("rolls", number=g.last("tests", "test_id"))


async def fumbled_attack(g):
    """An attack that fumbled (77 at Spark 40), answered: the attacker's private copy offers to roll the Fumble."""
    striker, weapon = await _fighters(g, "brolly")
    posts = await g.cmd("attack", weapon=weapon, target=g.number("Guard"), sheet=striker, feed=(7, 7, 1, 1, 1, 1))
    await g.press(posts, "No defence", who="peer")
    return await g.cmd("rolls", number=g.last("tests", "test_id") - 1)  # the attack: the answer came after it


async def fumbled_post(g):
    striker, weapon = await _fighters(g, "brolly")
    posts = await g.cmd("attack", weapon=weapon, target=g.number("Guard"), sheet=striker, feed=(7, 7, 1, 1, 1, 1))
    return await g.press(posts, "No defence", who="peer")     # the attack's post, redrawn with its follow-up


def button(reach, key, **kw):
    async def scenario(g):
        await five(g, reach, key, **kw)
        if key == "Apply the blow back":
            striker = g.number("Striker")
            assert g.has("events", kind="attack_back", character_id=striker)
            assert g.has("im_critical_wounds", character_id=striker)
    caption = key if isinstance(key, str) else "A row's control"
    scenario.__doc__ = f"{caption}: someone else, its person, again, after a restart, after a restart on a fresh copy."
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
                ("Characteristics", ("Spark: 45\nMist: 30",)),
                ("Advances", ("Whistling: 1\nCarving: 1\nCraft 4: 1\nCraft 9: 1",)),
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


async def talent_page(g):
    return await g.page(g.number("Amber"), "Talents")


async def talents(g):
    return await g.press(await talent_page(g), "Talents")


async def talent_list(g):
    return await g.press(await talents(g), "Add from list")


async def talent_card(g):
    return await g.pick(await talent_list(g), "e:canvas")


async def found_talent(g):
    return await g.fill(await g.press(await talent_list(g), "Search"), "canvas")


async def counter(g):
    if not g.has("im_talents", entry="pollen") or g.has("im_talents", entry="pollen", used=1):
        return await g.fill(await g.press(await talents(g), "Add by name"), "Pollen", "", "", "2", "")
    return await g.section(g.number("Amber"), "Talents", g.last("im_talents", "talent_id"))


async def spent_counter(g):
    if g.has("im_talents", entry="pollen", used=1):
        return await g.section(g.number("Amber"), "Talents", g.last("im_talents", "talent_id"))
    return await g.press(await counter(g), "Mark used")


async def talent_roll(g):
    if not g.has("im_talents", entry="knot_reader"):
        await g.fill(await g.press(await talents(g), "Add by name"), "Knotter", "", "", "", "role")
    elif g.has("im_talents", entry="knot_reader", used=1):
        await g.press(await session_prompt(g), "Confirm")
    return await g.cmd("test", sheet=g.number("Amber"), subject="Whistling", feed=(4, 2))


async def talent_copy(g):
    await talent_roll(g)
    return await g.cmd("rolls", number=g.last("tests", "test_id"))


async def many_talents(g):
    if not g.has("im_talents", entry="pollen"):
        g.fixture("talent_rows", "Amber", 30)
    return await talents(g)


async def long_roll(g):
    if not g.has("im_talents", entry="hem_1"):
        g.fixture("talent_rows", "Amber", 18)
    return await g.cmd("test", sheet=g.number("Amber"), subject="Carving", feed=(4, 2))


async def long_copy(g):
    await long_roll(g)
    return await g.cmd("rolls", number=g.last("tests", "test_id"))


async def aimed_copy(g):
    await aimed(g)
    return await g.cmd("rolls", number=g.last("tests", "test_id"))


async def aimed(g):
    striker, weapon = await _fighters(g, "peashooter")
    if not g.has("im_talents", entry="harbour"):
        for entry, option, count in (("Canvas", "Blue Weft", ""), ("Harbour", "", "2")):
            rows = await g.section(striker, "Talents")
            await g.fill(await g.press(rows, "Add by name"), entry, option, "", count, "")
    return await g.cmd("attack", weapon=weapon, target=g.number("Guard"), sheet=striker, distance="Hill",
                       aim=True, feed=(3, 5, 1, 1, 1, 1))


async def opening(g):
    return await g.cmd("sheet")


async def guided(g):
    name = "July" if g.has("characters", name="June") else "June"
    return await g.cmd("sheet", name=name, guided=True)


def guided_controls(add):
    def path(slug, reach, key, value=None, feed=()):
        add("guided."+slug, button(reach, key, value=value, feed=feed))
        return press_then(reach, key, value=value, feed=feed)

    def typed(slug, reach, key, answer):
        open_form = path(slug, reach, key)
        add("guided."+slug+"-form", form(reach, key, (answer,)))

        async def submitted(g):
            return await g.fill(await open_form(g), answer)
        return submitted

    typed("start", opening, "Guided creation", "Flute")
    typed("ordinary", opening, "Enter a finished sheet", "Chime")
    path("delete", press_then(guided, "Review"), "Delete")
    path("review", guided, "Review")
    typed("buy", guided, "Point buy · 0 XP", "7 7 7 7 7 7 7 7 7")
    async def wrong(g):
        form = await g.press(await guided(g), "Point buy · 0 XP")
        return await g.fill(form, "Spark: 4\nMist: ?")

    add("guided.retry-box", button(wrong, "Edit again"))
    rolled = path("roll", guided, "Roll")
    again = path("again", rolled, "Reroll · 0 XP")
    for slug, reach, xp in (("arrange", rolled, 14), ("reorder", again, 0)):
        typed(slug, reach, f"Arrange · {xp} XP", "20 20 20 20 20 20 20 20 20")
    path("accept", again, "Keep · 0 XP")
    origin = path("keep", rolled, "Keep · 31 XP")
    path("jump", origin, "Go to another step…", "scores")
    back = path("back", origin, "Back")
    path("next", back, "~Next")
    path("redo", back, "Redo")
    rolled_origin = path("roll-core", origin, "Roll · Core · 13 XP")
    path("reuse", press_then(rolled_origin, "Redo"), "Use saved roll")
    path("roll-guide", origin, "Roll · Guide · 13 XP")
    guide = path("guide", origin, "Choose · Guide", "cloud-town")
    path("training", press_then(guide, "Stat · 1/1", value="Pe"), "Skill · 1/1", "Carving")
    core = path("core", origin, "Choose · Core", "reed-bank")
    ready = path("increase", core, "Stat · 1/1", "Ti")
    path("clear", ready, "Reset picks")
    faction = path("apply", ready, "Apply grants")
    path("from-origin", faction, "Roll · Core · 43 XP")
    path("from-guide", faction, "Roll · Guide · 43 XP")
    glass = press_then(press_then(faction, "Choose", value="glaziers"), "Box or complete duty", value="box")
    glass = press_then(press_then(glass, "Skill · 1/2", value="Chiming"), "Skill · 2/2", value="Carving")
    path("influence", glass, "Influence · GM approval to change faction", "Pipers")
    selected = path("faction", faction, "Choose", "pipers")
    box = path("box", selected, "Box or complete duty", "box")
    for i, skill in enumerate(("Kiting", "Whistling", "Whistling", "Kiting"), 1):
        box = path(f"box-{i}", box, f"Skill · {i}/4", skill)
    talent = path("talent", box, "Talent · 1/1", "canvas")
    kit = typed("details", talent, "Add details", "Blue Weft")
    second = path("kit", kit, "Kit · 1/2", "Tin cup")
    contact = path("second", second, "Kit · 2/2", "Silk cord")
    typed("contact", contact, "Add details", "Fife, Hill")
    duty = path("duty", selected, "Box or complete duty", "reed-cutter")
    role = press_then(duty, "Apply grants")
    patron = path("assigned", role, "Patron decides · 27 XP")
    path("patron", patron, "Patron’s choice", "rover")
    caller = path("role", role, "Choose", "caller")
    for i in (1, 2):
        caller = path(f"skill-{i}", caller, f"Skill · {i}/2", "Whistling")
    caller = press_then(caller, "Talent · 1/1", value="deep_pockets")
    for i in (1, 2):
        caller = path(f"spec-{i}", caller, f"Spec · {i}/2", "Kiting:Tails")
    equipment = press_then(press_then(role, "Choose", value="rover"), "Apply grants")
    review = press_then(equipment, "Review")
    for title in ("Characteristics", "Origin", "Faction or duty", "Role"):
        path("edit-"+title.lower().split()[0], review, "~Edit "+title)
    path("continue", review, "Continue to editor")
    path("random", review, "Roll random talent", feed=(61,))
    path("ideas", guided, "Suggest")
    path("prelude", role, "No role · prelude")
    more = path("more", equipment, "Next")
    path("previous", more, "Previous")
    bought = path("shop", equipment, "Buy equipment", "e:gear:kettle:9:Dear")
    path("return", bought, "Redo")
    funded = press_then(press_then(patron, "Patron’s choice", value="rover"), "Apply grants")
    story = path("kit-ready", funded, "Equipment ready")
    path("to-story", press_then(story, "Back"), "Next: Adding detail")
    path("appearance-roll", story, "Roll a detail", "1")
    answers = path("personal", story, "Accept step")
    end = path("questions", answers, "Accept step")
    path("omen", end, "Roll Divination")
    path("choose-chart", end, "Pick a Divination", "e:1")
    handed = path("hand", end, "Dominant hand", "right")
    xp = path("touches", handed, "Accept step")
    path("to-xp", press_then(xp, "Back"), "Next: Creation XP")

    def submit(slug, reach, title, *values):
        opened = path(slug, reach, title)
        add("guided."+slug+"-form", form(reach, title, values))

        async def submitted(g):
            return await g.fill(await opened(g), *values)
        return submitted

    submit("identity", story, "Name, goals and connections", "Sky", "Trek", "Rise", "Band")
    submit("look", story, "Appearance", "Budding", "Tall", "Bright", "Azure", "Short")
    submit("mark", story, "Features", "Speckles")
    questions = path("reply", answers, "Answer questions", ("q0", "q1", "q2", "q5", "q6"))
    add("guided.reply-form", five_forms, questions, ("Chips", "Kites", "School", "Pies", ""))
    submit("choose-omen", end, "Choose Divination", "Park")
    pending = submit("advance", xp, "Price advance", "Sp", "", "", "", "")
    talent = submit("talent-price", xp, "Price talent", "Deep Pockets", "", "")
    submit("change-talent", talent, "Edit again", "Deep Pockets", "", "")
    submit("change", pending, "Edit again", "Ti", "", "", "", "")
    path("cancel", pending, "Cancel")
    saved = path("save", pending, "Save")
    path("undo", saved, "Redo")
    ready = path("ready", xp, "XP ready")
    for i, title in enumerate(("Equipment", "Adding detail", "Questions", "Finishing touches", "Creation XP")):
        path(f"fix-{i}", ready, "~Edit "+title)
    path("finish", ready, "Finish")


def register(add):
    guided_controls(add)
    for name, reach in (("notes", long_roll), ("copy", long_copy)):
        add("talent." + name + "-next", button(reach, "Next"))
        add("talent." + name + "-previous", button(press_then(reach, "Next"), "Previous"))
    add("talent.rows-next", button(many_talents, "Next"))
    add("talent.rows-previous", button(press_then(many_talents, "Next"), "Previous"))
    add("talent.attack", button(aimed, "+3 SL · Canvas · Blue Weft"))
    add("talent.attack-private", button(aimed_copy, "+3 SL · Canvas · Blue Weft"))
    for name, reach, key in (("page", talent_page, "Talents"), ("list", talents, "Add from list"),
                             ("type", talents, "Add by name"), ("view", talents, "View sheet"),
                             ("next", talent_list, "Next"), ("previous", press_then(talent_list, "Next"), "Previous"),
                             ("search", talent_list, "Search"), ("clear", found_talent, "Clear search"),
                             ("cancel", talent_list, "Cancel"), ("take", talent_card, "Take"),
                             ("back", talent_card, "Back to the list"), ("card-cancel", talent_card, "Cancel"),
                             ("use", counter, "Mark used"), ("reset", spent_counter, "New round"),
                             ("remove", counter, "Remove"), ("confirm", press_then(counter, "Remove"), "Confirm"),
                             ("keep", press_then(counter, "Remove"), "Cancel"),
                             ("apply", talent_roll, "+4 SL · Knot Reader"),
                             ("private", talent_copy, "+4 SL · Knot Reader")):
        add("talent." + name, button(reach, key))
    add("talent.entry", button(talent_list, "Talents", value="e:canvas"))
    add("talent.menu", menu(counter, lambda g: g.last("im_talents", "talent_id")))
    add("talent.search-submit", form(talent_list, "Search", ("knotter",)))
    add("talent.take-submit", form(talent_card, "Take", ("Canvas", "Blue Weft", "", "", "")))
    add("talent.type-submit", form(talents, "Add by name", ("Pollen", "", "", "2", "")))
    for key, reach in (("Next", amber), ("Edit", amber), ("Delete", amber), ("Your sheets", amber),
                       ("Finish", draft)):
        add("sheet." + key.lower().replace(" ", "-"), button(reach, key))
    add("sheet.previous", button(press_then(amber, "Next"), "Previous"))
    from cases._warnings import box_retry
    from functools import partial
    for slug, title, text in (("scores", "Characteristics", "Spark: 31\nMist: 101"),
                              ("skills", "Advances", "Whistling: 1\nCarving: 99")):
        reach = partial(box_retry, editor=editor, caption=title, text=text)
        add("editor.retry." + slug, button(reach, "Edit again"))
    add("editor.view-sheet", button(editor, "View sheet"))
    for i, (key, values) in enumerate(EDITOR_FORMS):
        add(f"editor.{i+1}.open", button(editor, key))
        add(f"editor.{i+1}.submit", form(editor, key, values))
    for title in ("Specialisations", "Critical Wounds", "Conditions", "Weapons", "Armour", "Gear", "XP log"):
        async def page(g, title=title):
            return await g.page(await hazel(g), title)
        add("page." + title.lower().replace(" ", "-"), button(page, title))
    add("xp.spend", button(experience, "Spend XP"))
    add("xp.submit", form(experience, "Spend XP", ("Spark", "", "", "", "")))
    add("xp.menu", menu(experience, lambda g: 1))
    add("xp.view", button(experience, "View sheet"))
    add("xp.next", button(long_log, "Next"))
    add("xp.previous", button(press_then(long_log, "Next"), "Previous"))
    add("xp.undo", button(purchased, "Take back"))
    for key in ("Confirm", "Cancel"):
        add("xp.award." + key.lower(), confirm(award_prompt, key))
        add("xp.manual." + key.lower(), confirm(manual_prompt, key))
        add("xp.spend." + key.lower(), confirm(xp_prompt, key))
        add("xp.refund." + key.lower(), confirm(press_then(purchased, "Take back"), key))
        add("xp.talent.price-" + key.lower(), confirm(xp_talent_prompt, key))
    for name, reach, key in (("open", experience, "Talent"), ("next", xp_talents, "Next"),
                             ("previous", press_then(xp_talents, "Next"), "Previous"),
                             ("search", xp_talents, "Search"), ("clear", xp_found, "Clear search"),
                             ("cancel", xp_talents, "Cancel"), ("take", xp_talent_card, "Take"),
                             ("option", xp_option_card, "Take"), ("back", xp_talent_card, "Back to the list"),
                             ("card-cancel", xp_talent_card, "Cancel")):
        add("xp.talent." + name, button(reach, key))
    add("xp.talent.entry", button(xp_talents, "Talents to buy with XP", value="e:pollen"))
    add("xp.talent.search-submit", form(xp_talents, "Search", ("pollen",)))
    add("xp.talent.option-submit", form(xp_option_card, "Take", ("Canvas", "Blue Weft", "")))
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
    add("armour.repaired-switch-on", button(collapsed, "Repaired: switch on"))
    add("prompt.field-repaired.confirm", confirm(press_then(collapsed, "Repaired: switch on")))
    add("prompt.field-repaired.cancel", confirm(press_then(collapsed, "Repaired: switch on"), "Cancel"))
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
    for key in ("Oppose: Brolly", "Dodge", "No defence"):
        add("attack." + key.split(":")[0].lower().replace(" ", "-"), button(attack_post, key, other="third", owner="peer"))
    add("attack.oppose-shield", button(shielded_melee, "Oppose: Brolly · Tray", other="third", owner="peer"))
    add("attack.unarmed", button(bare_post, "Oppose unarmed", other="third", owner="peer"))
    add("attack.unarmed-shield", button(bare_post, "Oppose unarmed · Lid", other="third", owner="peer"))
    add("attack.brace", button(shielded_post, "Brace a shield · Tray", other="third", owner="peer"))
    add("attack.dodge-brace", button(shielded_post, "Dodge, shield braced · Tray", other="third", owner="peer"))
    add("attack.apply", button(pending_result, "Apply", other="hero", owner="peer"))
    add("attack.decline", button(pending_result, "Decline", other="hero", owner="peer"))
    add("attack.apply-private", button(pending_private, "Apply", other="hero", owner="peer"))
    add("attack.decline-private", button(pending_private, "Decline", other="hero", owner="peer"))
    add("attack.apply-back", button(struck_back, "Apply the blow back", other="peer", owner="hero"))
    add("attack.decline-back", button(struck_back, "Decline the blow back", other="peer", owner="hero"))
    add("attack.card-apply-back", button(card_counter, "Apply the blow back"))
    add("attack.card-decline-back", button(card_counter, "Decline the blow back"))
    add("attack.card-apply", button(own_card, "Grub · Apply"))
    add("attack.card-decline", button(own_card, "Grub · Decline"))
    add("attack.card-melee", button(card_melee, "Oppose: Fan", other="third", owner="peer", feed=(2, 2)))
    add("attack.apply-vest", button(worn_choice, vest, other="hero", owner="peer"))
    add("attack.apply-wear", button(worn_choice, coat, other="hero", owner="peer"))
    add("attack.close-by-hand", button(by_hand_result, "Close: settled by hand", other="hero", owner="peer"))
    add("attack.apply-unaware", button(unaware_post, "Apply", other="hero", owner="peer"))
    add("attack.no-answer", button(expired_attack, "No answer", other="peer"))
    add("attack.no-answer-private", button(expired_private, "No answer", other="peer"))
    add("attack.fumble", button(fumbled_post, "Roll the Fumble", other="peer", feed=(6,)))
    add("attack.fumble-private", button(fumbled_attack, "Roll the Fumble", other="peer", feed=(6,)))
    add("layers.elsewhere", screen_elsewhere)
    add("layers.sheet-gone", sheet_gone)


async def award_prompt(g):
    return await g.cmd("xp award", amount=53, reason="Relay")


async def experience(g):
    return await g.press(await award_prompt(g), "Confirm")


async def manual_prompt(g):
    await experience(g)
    return await g.cmd("xp manual", amount=13, reason="Extra practice")


async def long_log(g):
    if not g.has("im_xp_log", entry=26):
        for i in range(26):
            await g.press(await g.cmd("xp award", amount=1, reason=f"Lap {i+1}"), "Confirm")
    return await g.section(g.number("Amber"), "XP log")


async def xp_prompt(g):
    await experience(g)
    return await g.fill(await g.cmd("xp spend"), "Kiting", "Tails", "", "6", "School")


async def purchased(g):
    return await g.press(await xp_prompt(g), "Confirm")


async def xp_talents(g):
    """The XP log's list of talents to buy (the shared picker)."""
    return await g.press(await experience(g), "Talent")


async def xp_talent_card(g):
    return await g.pick(await xp_talents(g), "e:pollen")


async def xp_option_card(g):
    return await g.pick(await xp_talents(g), "e:canvas")


async def xp_found(g):
    return await g.fill(await g.press(await xp_talents(g), "Search"), "pollen")


async def xp_talent_prompt(g):
    return await g.press(await xp_talent_card(g), "Take")


async def burn(g):
    """The burn's confirmation, drawn from its form."""
    return await g.fill(await g.press(await roll_post(g), "Burn 1 Fate · choose 1–100"), "7")
