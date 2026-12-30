"""Invented concert mishaps, treatment and the maximum check."""
from functools import partial

from cases._made import notified
from cases.im_attacks import armed, attack, seated
from cases.im_campaign import GM, armed_cast, player
from cases.im_controls import five, five_forms
from cases.im_tests import ADD, BURN, EXTRA, REROLL

MAX = "Check at maximum Wounds"
DICE = (8, 3)


async def join(g, sheet, who="hero"):
    await g.cmd("gm invite", player=player(g, who), who=GM)
    await g.cmd("campaign join", sheet=str(sheet), who=who)


async def windy(g, wounds=0):
    n = g.sheet("Rose", Sp=45, wounds=wounds)
    await g.cmd("condition add", sheet=n, name="Breezy")
    return n


async def music(g):
    n = await windy(g)
    post = await g.cmd("test", sheet=n, subject="Whistling", feed=DICE)
    assert not g.shows("Breezy")
    return post


async def private(g):
    await music(g)
    posts = await g.cmd("rolls", number=g.last("tests", "test_id"))
    assert g.shows("Breezy")
    return posts


async def music_page(g):
    return await g.wounds_page(await windy(g, 2))


async def turn(g):
    n = await windy(g, 15)
    post = await g.cmd("test", sheet=n, subject="Whistling", feed=DICE)
    await g.press(post, "Apply Damage")
    assert g.has("im_sheets", character_id=n, wounds=17)
    hit = await g.press(await g.wounds_page(n), "Apply Damage · Breezy")
    await g.press(hit, MAX, feed=(9, 6))
    assert g.has("im_conditions", character_id=n, name="Homesick")
    await g.press(hit, MAX)
    await g.press(await g.wounds_page(n), "Roll Whistling · Breezy", feed=(1, 3))
    assert not g.has("im_conditions", character_id=n, name="Breezy")


async def injury(g):
    return await g.cmd("wound damage", sheet=g.sheet("Iris", Sp=45), amount=19)


async def gm(g):
    n = g.sheet("Honey", Sp=45)
    await g.cmd("campaign create", name="Hive", who=GM)
    await join(g, n)
    post = await g.cmd("cast damage", sheet=n, amount=19, who=GM)
    await g.press(post, MAX, who=GM, feed=(9, 7))
    assert g.has("im_conditions", character_id=n, name="Homesick")


async def duel(g):
    hero, weapon = armed(g, "Holly", "hero", "brolly")
    other = g.sheet("Rose", who="peer", Sp=45, wounds=18)
    await g.cmd("test", sheet=other, subject="Spark", who="peer", feed=DICE)
    for n, who in ((hero, "hero"), (other, "peer")):
        await g.cmd("condition add", sheet=n, name="Breezy", who=who)
    post = await attack(g, hero, weapon, other, 1, 3, 4, 6, 1, 1)
    assert g.shows("Target · Sheet effect · +1 Disadvantage") and not g.shows("Breezy")
    result = await g.press(post, "Dodge", who="peer", feed=(9, 7))
    assert result.has("+1 Disadvantage · effect 2")
    done = await g.press(result, "Apply", who="peer")
    await g.press(done, MAX, who="peer", feed=(9, 7))
    assert g.has("im_conditions", character_id=other, name="Homesick")


async def retaliation(g):
    hero, weapon = armed(g, "Dahlia", "hero", "brolly")
    await g.cmd("wound damage", sheet=hero, amount=18)
    other, _ = await seated(g, "Fern", "peer", "brolly")
    post = await attack(g, hero, weapon, other, 8, 6, 5, 7, 3, 4)
    result = await g.press(post, "Oppose: Brolly", who="peer", feed=(2, 2))
    hit = await g.press(result, "Apply the blow back")
    assert hit.has(MAX) and g.has("events", kind="attack_back", character_id=hero)
    await g.press(hit, MAX, feed=(9, 7))
    assert g.has("im_conditions", character_id=hero, name="Homesick")


async def delegated(g):
    await g.cmd("campaign create", name="Hive", who=GM)
    hero, weapon = armed(g, "Ash", "hero", "brolly")
    await join(g, hero)
    other = g.sheet("Plum", who="peer", Sp=45, wounds=18)
    await join(g, other, "peer")
    await g.cmd("test", sheet=other, subject="Spark", who="peer", feed=DICE)
    await g.cmd("condition add", sheet=other, name="Breezy", who="peer")
    post = await attack(g, hero, weapon, other, 1, 3, 4, 6, 1, 1)
    result = await g.press(post, "No defence", who="peer")
    done = await g.press(result, "Apply", who=GM)
    assert g.has("events", kind="attack", character_id=other)
    await g.press(done, MAX, who=GM, feed=(9, 7))
    assert g.has("im_conditions", character_id=other, name="Homesick")


async def aid(g, critical=False):
    if not g.has("characters", name="Healer"):
        healer = g.sheet("Healer", Sp=20)
        g.fixture("training", "Healer", "Chiming")
        await g.cmd("campaign create", name="Hive", who=GM)
        await join(g, healer)
        patient = g.sheet("Patient", who="peer", wounds=18)
        await join(g, patient, "peer")
    patient = g.number("Patient")
    options = {}
    if critical:
        await g.cmd("wound critical", sheet=patient, who="peer", location="Banner", feed=(4,))
        options["critical"] = g.last("im_critical_wounds", "critical_id")
    return await g.cmd("wound aid", sheet=g.number("Healer"), patient=patient, feed=(4, 2), **options)


async def treat_prompt(g):
    return await g.press(await aid(g, True), "Apply treatment", who="peer")


async def healing(g):
    post = await aid(g)
    notified(g, "peer")
    n = g.number("Patient")
    await g.press(post, "Apply treatment")
    await g.press(post, "Apply treatment", who="peer")
    assert g.has("im_sheets", character_id=n, wounds=15)
    repeat = await g.cmd("wound aid", sheet=g.number("Healer"), patient=n, feed=(4, 2))
    ask = await g.press(repeat, "Apply treatment", who=GM)
    await g.press(ask, "Confirm", who=GM)
    notified(g, "peer")
    assert g.has("im_sheets", character_id=n, wounds=12)
    await g.wounds_page(n, "peer")


async def rest(g):
    n = g.sheet("Petal", wounds=19)
    await g.press(await g.wounds_page(n), "Rest")
    return await g.press(await g.wounds_page(n), "Full day")


async def blocked(g):
    n = g.sheet("Thread", Sp=44)
    await g.cmd("condition add", sheet=n, name="Tangled")
    return await g.cmd("test", sheet=n, subject="Kiting")


async def scratch(g):
    n = g.sheet("Brass", Sp=42)
    await g.cmd("condition add", sheet=n, name="Scratchy")
    return await g.cmd("test", sheet=n, subject="Spark", feed=DICE)


async def stained(g, subject="Spark"):
    n = g.sheet("Pipes", Sp=42)
    await g.cmd("wound critical", sheet=n, location="Banner", feed=(4,))
    return await g.cmd("test", sheet=n, subject=subject, feed=DICE)


async def score(g, private):
    post = await stained(g, "Whistling")
    return await g.cmd("rolls", number=g.last("tests", "test_id")) if private else post


async def critical(g):
    await stained(g)
    assert g.shows("+1 Disadvantage") and not g.shows("Inky Smear")
    post = await g.cmd("rolls", number=g.last("tests", "test_id"))
    assert g.shows("Inky Smear")
    return post


async def downwind(g):
    hero, weapon = armed(g, "Beryl", "hero", "brolly")
    other, _ = await seated(g, "Lyra", "peer")
    for n, who in ((hero, "hero"), (other, "peer")):
        await g.cmd("condition add", sheet=n, name="Breezy", who=who)
    return await attack(g, hero, weapon, other, 1, 3, 4, 6, 1, 1)


async def private_attack(g):
    await downwind(g)
    return await g.cmd("rolls", number=g.last("tests", "test_id"))


async def automatic(g):
    hero, weapon = armed(g, "Lily", "hero", "brolly")
    other, _ = await seated(g, "Ray", "peer")
    await g.cmd("condition add", sheet=other, name="Tangled", who="peer")
    ask = await attack(g, hero, weapon, other)
    assert g.shows("Automatic Critical Hit") and not g.shows("Tangled")
    hit = await g.press(ask, "Confirm", feed=(1, 3, 4, 6, 1, 1))
    assert not hit.has("Dodge")
    await g.press(hit, "Apply", who="peer")
    assert g.has("im_critical_wounds", character_id=other)


async def secret(g):
    n = await windy(g)
    await g.cmd("campaign create", name="Hive", who=GM)
    await join(g, n)
    post = await g.cmd("gm test", who=GM, sheet=n, subject="Whistling", feed=DICE)
    assert g.shows("Breezy")
    await g.press(post, "+1 Disadvantage · effect 2", who=GM)
    assert g.shows("Already applied to this roll.")
    await g.cmd("rolls", **g.shown(g.last("tests", "test_id")))
    assert not g.shows("Breezy")
    await g.cmd("test", sheet=n, subject="Whistling", opposed=True, feed=DICE)
    assert g.shows("+1 Advantage")


async def card(g):
    await g.cmd("combatant new", name="Bell", wounds=6, role="Pawn", armour="2", dodge=25, who="peer")
    n = g.number("Bell")
    await g.cmd("condition add", sheet=n, name="Breezy", who="peer")
    hero, weapon = armed(g, "Percy", "hero", "brolly")
    post = await attack(g, hero, weapon, n, 1, 3, 4, 6, 1, 1)
    assert g.shows("Target · Sheet effect · +1 Disadvantage")
    await g.press(post, "Dodge", who="peer", feed=(9, 7))
    assert g.shows("+1 Advantage")
    hit = await g.cmd("wound damage", sheet=n, amount=6, who="peer")
    form = await g.press(hit, MAX, who="peer")
    await g.fill(form, "40", who="peer", feed=(9, 7))
    assert g.has("im_conditions", character_id=n, name="Homesick")
    assert g.shows("Condition gained · resolved now") and not g.shows("Homesick")


async def card_question(g):
    await g.cmd("combatant new", name="Oak", wounds=6, role="Pawn", armour="2", dodge=25)
    hit = await g.cmd("wound damage", sheet=g.number("Oak"), amount=6)
    return await g.press(hit, MAX)


async def failed(g):
    result = await g.press(await blocked(g), "Confirm", feed=(1, 2))
    assert g.shows("**-0 SL · Soot**")
    assert not any(result.has(key) for key in (ADD, EXTRA, REROLL, BURN))
    await g.cmd("rolls", number=g.last("tests", "test_id"))
    assert g.shows("**-0 SL · Soot**")
    n = g.number("Thread")
    await g.cmd("test", sheet=n, subject="Kiting", buy=1)
    assert g.shows("Roll without spending") and g.has("im_sheets", character_id=n, fate_now=3)
    await g.press(await g.cmd("test", sheet=n, subject="Kiting"), "Confirm", feed=(10, 1))
    assert g.shows("**-0 SL · Soot**") and not g.shows("always passes")


async def singing(g):
    n = g.sheet("Piper", Sp=45)
    await g.cmd("condition add", sheet=n, name="Muted")
    return await g.cmd("test", sheet=n, subject="Whistling", feed=(1, 2))


async def private_song(g):
    await singing(g)
    return await g.cmd("rolls", number=g.last("tests", "test_id"))


async def conditional(g):
    result = await singing(g)
    assert g.shows("**+3 SL")
    await g.press(result, "Automatic failure · effect 2")
    assert g.shows("**-0 SL · Soot**")


async def opposed_failure(g):
    thread = g.sheet("Thread", Sp=44)
    wren = g.sheet("Wren", who="peer", Sp=44)
    await g.cmd("condition add", sheet=thread, name="Tangled")
    ask = await g.cmd("test", sheet=thread, subject="Kiting", opposed=True)
    first = await g.press(ask, "Confirm", feed=(9, 5))
    await g.cmd("answer", contest=g.last("contests", "contest_id"), sheet=wren, subject="Kiting",
                who="peer", feed=(7, 2))
    answer = g.last("tests", "test_id")
    assert g.shows(f"#{answer} wins by higher SL · final +3 SL")
    assert g.shows("**-6 SL · Dust**") and not first.has(ADD)


async def conditional_answer(g):
    ray = g.sheet("Ray", Sp=40)
    piper = g.sheet("Piper", who="peer", Sp=45)
    await g.cmd("condition add", sheet=piper, name="Muted", who="peer")
    await g.cmd("test", sheet=ray, subject="Kiting", opposed=True, feed=(6, 5))
    first = g.last("tests", "test_id")
    post = await g.cmd("answer", contest=g.last("contests", "contest_id"), sheet=piper,
                       subject="Whistling", who="peer", feed=(9, 5))
    await g.press(post, "Automatic failure · effect 2", who="peer")
    assert g.shows("**-5 SL · Sand**") and g.shows(f"#{first} wins by higher SL · final +3 SL")


async def attack_failure(g):
    thread = g.sheet("Thread", Sp=53)  # Stormy brings Kiting to 40.
    g.fixture("armed", "Thread", "brolly")
    weapon = g.last("im_weapons", "weapon_id")
    wren, _ = await seated(g, "Wren", "peer", "brolly")
    await g.cmd("condition add", sheet=thread, name="Tangled")
    first = await g.press(await attack(g, thread, weapon, wren), "Confirm", feed=(8, 5, 4, 6, 1, 1))
    result = await g.press(first, "Dodge", who="peer", feed=(6, 2))
    assert "The defence wins by 2 SL." in str(g.line["messages"])
    assert g.shows("**-4 SL · Sand**") and not result.has("Apply")


LIMIT = "Only rolls up to 8 can pass · effect 1"


async def slippery(g, dice=(5, 2), *, cap=False, limit=True, score=40):
    n = g.sheet("Thread", Sp=score, Bl=20)
    g.fixture("armed", "Thread", "brolly")
    weapon = g.last("im_weapons", "weapon_id")
    ray, _ = await seated(g, "Ray", "peer")
    if limit:
        await g.cmd("condition add", sheet=n, name="Damp")
    if cap:
        await g.cmd("condition add", sheet=n, name="Muted")
    return await attack(g, n, weapon, ray, *dice, 4, 6, 1, 1)


async def private_slip(g):
    await slippery(g)
    return await g.cmd("rolls", number=g.last("tests", "test_id"))


async def unopposed(g, dice, cap=False, limit=False, helps=False):
    post = await slippery(g, dice, cap=cap, limit=limit, score=50 if helps else 40)
    n = g.number("Thread")
    if limit:
        post = await g.press(post, LIMIT)
    assert post.has(ADD) == (not helps)
    result = await g.press(post, "No defence", who="peer")
    if helps:
        assert "Read as 02, +5 SL" in str(g.line["messages"])
        assert result.has(ADD)
        await g.press(result, ADD)
        assert "Read as 02, +6 SL" in str(g.line["messages"]) and g.has("im_sheets", character_id=n, fate_now=2)
    else:
        assert ("The attack misses." if limit else "Read as 24, +2 SL") in str(g.line["messages"])
        assert not result.has(ADD) and not result.has(EXTRA)
        await g.press(post, ADD)
        assert g.shows("out of date") and g.has("im_sheets", character_id=n, fate_now=3)


async def unanswered(g):
    post = await slippery(g, (8, 7), cap=True, limit=False)
    number = g.last("tests", "test_id")
    g.later(60)
    await g.press(post, REROLL, feed=(4, 2))  # Keep Fate live past the answer deadline.
    g.later(1741)
    late = await g.cmd("rolls", number=number)
    assert late.has(ADD)
    result = await g.press(late, "No answer")
    assert "Read as 24, +2 SL" in str(g.line["messages"]) and not result.has(ADD)


async def spent_prompt(g, private=False):
    post = await g.press(await singing(g), ADD)
    assert g.shows("**+4 SL")
    if private:
        post = await g.cmd("rolls", number=g.last("tests", "test_id"))
    return await g.press(post, "Automatic failure · effect 2")


async def spent(g):
    ask = await spent_prompt(g)
    assert g.shows("Spent Fate stays spent.") and ask.has("Confirm")
    await g.press(ask, "Confirm")
    assert g.shows("**-0 SL · Soot**") and g.has("im_sheets", character_id=g.number("Piper"), fate_now=2)


async def miss(g):
    hero, weapon = armed(g, "Lily", "hero", "brolly")
    other, _ = await seated(g, "Ray", "peer")
    await g.cmd("condition add", sheet=other, name="Tangled", who="peer")
    result = await g.press(await attack(g, hero, weapon, other), "Confirm", feed=(9, 8, 4, 6, 1, 1))
    assert "The attack misses." in str(g.line["messages"]) and not result.has("Apply")
    assert not g.has("im_critical_wounds", character_id=other)


async def notes(g):
    hero, weapon = armed(g, "Lily", "hero", "brolly")
    other, _ = await seated(g, "Ray", "peer")
    await g.cmd("condition add", sheet=hero, name="Breezy")
    await g.cmd("condition add", sheet=other, name="Tangled", who="peer")
    ask = await attack(g, hero, weapon, other)
    target = "Target · Sheet effect · Check with the target’s player or GM."
    assert g.shows(target) and not g.shows("spare bow")
    await g.press(ask, "Confirm", feed=(1, 3, 4, 6, 1, 1))
    assert g.shows(target) and g.shows("on your private copy")
    number = g.last("tests", "test_id")
    await g.cmd("rolls", number=number)
    assert g.shows(target) and g.shows("Tie your hat down.") and not g.shows("spare bow")
    await g.cmd("rolls", number=number, who="peer")
    assert g.shows("Check the spare bow.") and not g.shows("Tie your hat down.")


async def ceiling(g, bonus):
    await g.cmd("combatant new", name="Moth", wounds=6, role="Pawn", dodge=67, who="peer",
                **({"toughness": bonus} if bonus else {}))
    n = g.number("Moth")
    await g.cmd("condition add", sheet=n, name="Muted", who="peer")
    hero, weapon = armed(g, "Hazel", "hero", "brolly")
    post = await attack(g, hero, weapon, n, 1, 3, 4, 6, 1, 1)
    await g.press(post, "Dodge", who="peer", feed=(1, 2))
    if bonus:
        public = str([m for m in g.line["messages"] if not m["private"]])
        assert "Sheet effect · SL ceiling" in public and "SL ceiling 2" not in public
    else:
        assert g.shows("**+5 SL · Success**")
    await g.cmd("rolls", number=g.last("tests", "test_id"), who="peer")
    assert g.shows("SL ceiling 2" if bonus else "Missing bonus. Check the SL limit by hand.")


async def restricted(g, limit):
    n = g.sheet("Thread", Sp=80, Bl=30, fate=(2, 2, 1))
    await g.cmd("condition add", sheet=n, name="Tangled")
    post = await g.cmd("test", sheet=n, subject="Spark" if limit else "Whistling", feed=(2, 1))
    assert g.shows("**-0 SL" if limit else "**+3 SL")
    assert not post.has(ADD) and not post.has(EXTRA)
    assert not g.shows("SL ceiling 3")


async def retained(g):
    n = g.sheet("Thread", Sp=50, Bl=30)
    await g.cmd("condition add", sheet=n, name="Muted")
    post = await g.cmd("test", sheet=n, subject="Spark", feed=(3, 1))
    reached = await g.press(post, ADD)
    assert not reached.has(ADD)
    await g.press(post, ADD)
    assert g.shows("out of date") and g.has("im_sheets", character_id=n, fate_now=2)


async def paid(g):
    await g.cmd("test", sheet=await windy(g), subject="Whistling", choose=12)
    assert g.shows("Breezy") and not g.shows("Roll anyway?")


async def delegated_effect(g):
    hero, weapon = await armed_cast(g, "brolly")
    await g.cmd("combatant new", name="Bell", wounds=6, role="Pawn", dodge=40, who="peer")
    n = g.number("Bell")
    await g.cmd("condition add", sheet=n, name="Breezy", who="peer")
    post = await attack(g, hero, weapon, n, 1, 3, 4, 6, 1, 1)
    await g.press(post, "Dodge", who=GM, feed=(9, 7))
    number = g.last("tests", "test_id")
    key = "+1 Disadvantage · effect 2"
    await g.press(await g.cmd("rolls", number=number, who="peer"), key, who="peer")
    again = await g.cmd("rolls", number=number, who="peer")
    assert again.get(key)[2].disabled and g.shows("Already applied to this roll.")


async def defeated(g):
    await g.cmd("combatant new", name="Oak", wounds=6, role="Pawn")
    n = g.number("Oak")
    old = await g.cmd("wound damage", sheet=n, amount=6)
    hit = await g.cmd("wound damage", sheet=n, amount=1, feed=(2, 3))
    assert g.has("im_critical_wounds", character_id=n) and not hit.has(MAX)
    assert not (await g.wounds_page(n)).has(MAX)
    await g.press(old, MAX)
    assert g.shows("no longer current")


async def card_damage(g):
    await g.cmd("campaign create", name="Bridge", who=GM)
    await g.cmd("combatant new", name="Bell", wounds=6, role="Pawn", toughness=2, who="peer")
    n = g.number("Bell")
    await g.cmd("condition add", sheet=n, name="Breezy", who="peer")
    form = await g.press(await g.wounds_page(n, "peer"), "Roll Whistling · Breezy", who="peer")
    roll = await g.fill(form, "40", who="peer", feed=(9, 7))
    await g.press(roll, "Apply Damage", who=GM)
    public = str([m for m in g.line["messages"] if not m["private"]])
    assert "Bell is hit" in public and "Wounds" not in public
    assert g.has("im_sheets", character_id=n, wounds=2)


def register(add):
    add("opposed_failure", opposed_failure)
    add("conditional_answer", conditional_answer)
    add("attack_failure", attack_failure)
    add("unanswered", unanswered)
    add("spent", spent)
    for reach in (slippery, private_slip):
        add(reach.__name__, partial(five, reach=reach, key=LIMIT))
    for place in ("channel", "private"):
        for label in ("Confirm", "Cancel"):
            reach = partial(spent_prompt, private=place == "private")
            add("spent_"+place+label, partial(five, reach=reach, key=label))
    add("cap_reversal", partial(unopposed, dice=(4, 2), cap=True))
    add("limit_reversal", partial(unopposed, dice=(5, 2), limit=True))
    add("both_reversal", partial(unopposed, dice=(5, 2), cap=True, limit=True))
    add("inside_limit", partial(unopposed, dice=(2, 10), limit=True, helps=True))
    for case in (failed, conditional, miss, notes, retained, paid, delegated_effect, defeated, card_damage):
        add(case.__name__, case)
    add("blank", partial(ceiling, bonus=None))
    add("ceiling", partial(ceiling, bonus=2))
    add("limited", partial(restricted, limit=True))
    add("capped", partial(restricted, limit=False))
    for reach in (singing, private_song, stained, critical):
        label = "Automatic failure" if reach in (singing, private_song) else "Difficulty at least Stormy"
        add(reach.__name__+"_press", partial(five, reach=reach, key=label+" · effect 2"))
    for place in ("channel", "private"):
        add("score_"+place, partial(five, reach=partial(score, private=place == "private"),
                                    key="Difficulty at least Stormy · effect 1"))
    add("automatic", automatic)
    add("critical", critical)
    add("retaliation", retaliation)
    add("delegated", delegated)
    add("secret", secret)
    add("card", card)
    add("value", partial(five_forms, reach=card_question, values=("40",), feed=DICE))
    for name, fn in (("turn", turn), ("gm", gm), ("duel", duel), ("healing", healing), ("private", private)):
        add(name, fn)
    for i, (reach, label, feed) in enumerate((
        (music, "+1 Disadvantage · effect 2", DICE),
        (downwind, "+1 Disadvantage · effect 8", ()),
        (private_attack, "+1 Disadvantage · effect 8", ()),
        (private, "+1 Disadvantage · effect 2", ()),
        (scratch, "Gain condition", ()), (scratch, "Apply Damage", (3,)),
        (music, "Apply Damage", ()), (music, "Roll Whistling", DICE),
        (music_page, "Apply Damage · Breezy", ()), (music_page, "Roll Whistling · Breezy", DICE),
        (music_page, "Rest", ()), (music_page, "Full day", ()), (injury, MAX, DICE),
        (blocked, "Confirm", DICE), (blocked, "Cancel", ()), (rest, "Confirm", ()), (rest, "Cancel", ()))):
        add(f"press{i}", partial(five, reach=reach, key=label, feed=feed))
    for label in ("Confirm", "Cancel"):
        add("critical"+label, partial(five, reach=treat_prompt, key=label, owner="peer", other="hero"))
    add("apply", partial(five, reach=aid, key="Apply treatment", owner="peer", other="hero"))
