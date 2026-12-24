"""Attacks and combatant cards, from tests/im_attacks.py: the attack's post, the target's answers, the pending
result and its Apply, the refusals, and cards made, changed and listed.

Each scenario makes its own sheets: Hazel (the hero's) attacks Birch (the peer's, who rolls once here first, so it
is at this table) or a card the hero made. Spark 40 for the Kiting and Whistling tests. Dice: the attack's two, then
the four it rolls for its result (a fresh location for the target and for a blow dealt back, a Severity for each);
the answer's two. An Apply rolls nothing."""

SCORES = dict(Sp=40)


def armed(g, name, who, entry):
    n = g.sheet(name, who=who, **SCORES)
    g.fixture("armed", name, entry)
    return n, g.last("im_weapons", "weapon_id")


async def seated(g, name, who, entry=None):
    """A sheet that has rolled in this channel: a target at this table."""
    n, weapon = armed(g, name, who, entry) if entry else (g.sheet(name, who=who, **SCORES), None)
    await g.cmd("test", subject="Spark", sheet=n, who=who, feed=(5, 5))
    return n, weapon


async def attack(g, sheet, weapon, target, *faces, who="hero", **options):
    return await g.cmd("attack", weapon=weapon, target=target,
                       sheet=sheet, who=who, feed=faces, **options)


def settled(g, kind, owner, *, critical=False):
    assert g.has("events", kind=kind, character_id=owner)
    if critical:
        assert g.has("im_critical_wounds", character_id=owner)


async def melee(g):
    """p. 211 opposed melee, p. 213 a Critical on both sides: the defender's deals a Critical Hit back (W3, W4). The
    answer writes only the defender's test; Fate between the answer and the Apply redraws the pending result; an
    Apply bound to the old result is redrawn, not applied; each part is applied by its own record's player."""
    hazel, brolly = armed(g, "Hazel", "hero", "brolly")
    birch, _ = await seated(g, "Birch", "peer", "brolly")
    post = await attack(g, hazel, brolly, birch, 3, 3, 5, 7, 3, 4)
    await g.press(post, "Dodge", who="third")                  # not the target's: refused, naming who can act
    await g.press(post, "Dodge", who="hero")
    await g.press(post, "Set added SL", who="peer")             # the roller's own: refused by the roller's name
    result = await g.restart(post, "Oppose: Brolly", who="peer")  # a restart between the attack and the answer
    await g.press(post, "No defence", who="peer")              # already answered
    await g.press(result, "Apply", who="hero")         # never the attacker on someone else's record
    await g.press(result, "+1 SL · 1 ordinary Fate", who="peer")  # Fate between the answer and the Apply
    fresh = await g.press(result, "Apply", who="peer")
    assert not g.has("events", kind="attack")
    remaining = await g.press(fresh, "Apply", who="peer")
    settled(g, "attack", birch, critical=True)
    await g.press(remaining, "Apply the blow back", who="hero")
    settled(g, "attack_back", hazel, critical=True)
    await g.cmd("rolls", number=g.last("tests", "test_id"), who="peer")


async def stale(g):
    """An Apply pressed after the record it lands on changed since the post was drawn is redrawn, not applied; the
    fresh one applies. Then a result declined: Decline."""
    hazel, gun = armed(g, "Hazel", "hero", "peashooter")
    birch, _ = await seated(g, "Birch", "peer")
    post = await attack(g, hazel, gun, birch, 3, 5, 1, 1, 1, 1)
    result = await g.press(post, "No defence", who="peer")
    await g.press(result, "Apply", who="hero")         # refused: the control the next press repeats
    g.fixture("revised", "Birch")                               # Birch's record changes (an edit elsewhere)
    fresh = await g.again("peer")
    assert not g.has("events", kind="attack")
    await g.press(fresh, "Apply", who="peer")
    settled(g, "attack", birch)
    assert g.has("im_sheets", character_id=birch, wounds=5)
    post = await attack(g, hazel, gun, birch, 3, 5, 1, 1, 1, 1)
    result = await g.press(post, "No defence", who="peer")
    await g.press(result, "Decline", who="peer")
    settled(g, "attack_declined", birch)


async def ranged(g):
    """p. 212: a dodge lowers the attack's SL; a full dodge misses and needs no press (W5, W7); the attack's own
    write takes the volley's rounds, so a second volley on the same magazine is refused; then a partial dodge, and
    Armour less the piercing rating (W14)."""
    hazel, gun = armed(g, "Hazel", "hero", "peashooter")
    birch, _ = await seated(g, "Birch", "peer")
    g.fixture("armoured", "Birch", "Boiler Suit", "Everywhere", 5)
    g.fixture("weapon", "Hazel", "peashooter", loaded=2)
    post = await attack(g, hazel, gun, birch, 2, 5, 1, 1, 1, 1, volley="advantage", distance="Garden")
    await attack(g, hazel, gun, birch, 2, 5, volley="advantage")  # the same rounds again: refused
    await g.press(post, "Dodge", who="peer", feed=(1, 4))
    await g.again("peer", same=True)                           # the same press, delivered twice
    g.fixture("weapon", "Hazel", "peashooter", loaded=6)
    post = await attack(g, hazel, gun, birch, 1, 5, 1, 1, 1, 1, volley="advantage")
    result = await g.press(post, "Dodge", who="peer", feed=(3, 4))
    await g.press(result, "Apply", who="peer")
    await g.cmd("sheet", sheet=birch, who="peer")


async def refused(g):
    """What /attack refuses before rolling: options the weapon or the attack cannot take, rounds short, an empty
    weapon, a target not at this table (one answer for all), the answer command."""
    hazel, gun = armed(g, "Hazel", "hero", "peashooter")
    birch, _ = await seated(g, "Birch", "peer")
    _, brolly = armed(g, "Holly", "hero", "brolly")
    await attack(g, hazel, gun, birch, volley="advantage", aim=True)
    await attack(g, hazel, gun, birch, burst=True, volley="advantage")
    await attack(g, hazel, gun, birch, charge=True)
    await attack(g, g.number("Holly"), brolly, birch, burst=True)
    await attack(g, hazel, gun, birch, overcharge=True, volley="spread")
    await attack(g, hazel, gun, birch, exposed=True)
    g.fixture("weapon", "Hazel", "peashooter", loaded=1)
    await attack(g, hazel, gun, birch, volley="advantage")
    g.fixture("weapon", "Hazel", "peashooter", loaded=0)
    await attack(g, hazel, gun, birch)
    g.fixture("weapon", "Hazel", "peashooter", loaded=6)
    await g.cmd("attack", weapon=gun, target=999, sheet=hazel)  # a number no sheet has
    stranger = g.sheet("Stranger", who="third", **SCORES)
    await g.cmd("attack", weapon=gun, target=stranger, sheet=hazel)  # a sheet that never rolled here: the same words
    await g.cmd("attack", weapon=gun, target=birch, who="peer")
    await g.autocomplete("attack", "weapon", "")
    await g.autocomplete("attack", "target", "")
    await attack(g, hazel, gun, birch, 4, 4, 1, 1, 1, 1)
    await g.cmd("answer", contest=g.last("contests", "contest_id"), subject="Spark", who="peer")  # buttons only


async def card(g):
    """W13: a card the hero makes, answers and applies for; a role defeated by any Critical Wound (p. 317, W26), no
    longer a target; the starter's "no answer" once time is up, applied by the target's player; the card's own
    commands and their refusals."""
    hazel, gun = armed(g, "Hazel", "hero", "peashooter")
    await g.cmd("combatant new", name="Grub", wounds=6, role="Pawn", armour="2", dodge=25)
    grub = g.number("Grub")
    await g.cmd("combatant new", name="Grub", wounds=6, role="Pawn", armour="Nowhere 2")
    await g.cmd("combatant edit", card=grub, armour="Spool 3")
    await g.cmd("combatant edit", card=grub)
    await g.cmd("combatant edit", card=grub, who="peer")
    await g.cmd("combatant list")
    await g.cmd("combatant list", who="peer")
    post = await attack(g, hazel, gun, grub, 1, 1, 1, 1, 2, 1, volley="advantage")
    await g.press(post, "No defence", who="peer")              # refused: names the card's maker
    result = await g.press(post, "No defence")
    await g.cmd("rolls", number=g.last("tests", "test_id"), who="third")
    await g.press(result.private(), "Grub · Apply")
    settled(g, "attack", grub, critical=True)
    await g.cmd("sheet", sheet=grub)
    await attack(g, hazel, gun, grub, 1, 2)                     # defeated: no longer a target
    birch, _ = await seated(g, "Birch", "peer")
    post = await attack(g, hazel, gun, birch, 2, 3, 1, 1, 1, 1, volley="advantage")
    g.later(1801)
    redrawn = await g.press(post, "Dodge", who="peer")         # time is up: the post now offers "no answer"
    await g.press(redrawn, "No answer", who="peer")
    late = await g.press(redrawn, "No answer")
    await g.press(late, "Apply")                       # the attacker may not apply it on Birch
    await g.press(late, "Apply", who="peer")
    await g.cmd("combatant new", name="Moth", wounds=29, armour="2", role="Pawn", melee=67,
                weapon="Fan", damage=3, dodge=71, who="peer")
    moth = g.number("Moth")
    # The maker rolled neither side. The private copy is the only place to see the figures.
    await attack(g, hazel, gun, moth, 2, 3, 1, 1, 4, 1, unaware=True)
    private = await g.cmd("rolls", number=g.last("tests", "test_id"), who="peer")
    await g.press(private, "Decline", who="peer")
    settled(g, "attack_declined", moth)
    post = await attack(g, hazel, gun, moth, 2, 3, 1, 1, 4, 1)
    g.later(1801)
    late = await g.press(await g.cmd("rolls", number=g.last("tests", "test_id")), "No answer")
    await g.press(late, "Apply", who="third")
    private = await g.cmd("rolls", number=g.last("tests", "test_id"), who="peer")
    await g.press(private, "Apply", who="peer")
    settled(g, "attack", moth)
    g.fixture("armed", "Hazel", "brolly")
    post = await attack(g, hazel, g.last("im_weapons", "weapon_id"), moth, 3, 3, 5, 7, 3, 4)
    result = await g.press(post, "Oppose: Fan", who="peer", feed=(2, 2))
    for who in ("hero", "third", "peer"):
        await g.cmd("rolls", number=g.last("tests", "test_id"), who=who)
    fresh = await g.press(result.private(), "Apply", who="peer")
    settled(g, "attack", moth, critical=True)
    await g.press(fresh, "Apply the blow back")
    settled(g, "attack_back", hazel, critical=True)


async def fumble(g):
    """A Fumble on the attack (77 at Spark 40: −3 SL, a double): a miss needs no press; the attacker may roll the
    Fumble table (p. 355), once."""
    hazel, brolly = armed(g, "Hazel", "hero", "brolly")
    birch, _ = await seated(g, "Birch", "peer", "brolly")
    post = await attack(g, hazel, brolly, birch, 7, 7, 1, 1, 1, 1)
    redrawn = await g.press(post, "No defence", who="peer")     # the attack's post is redrawn with its follow-up
    await g.press(redrawn, "Roll the Fumble", feed=(6,))
    await g.again("hero", same=True)                           # the same press twice: one roll, the post redrawn


async def unaware(g):
    """An unaware target makes no answer: the result is pending on the attack's own post (p. 214, a success a
    Critical Hit), the attacker's Fate changes it, the attacker may not apply it, the target's player does."""
    hazel, gun = armed(g, "Hazel", "hero", "peashooter")
    birch, _ = await seated(g, "Birch", "peer")
    post = await attack(g, hazel, gun, birch, 2, 2, 4, 1, 5, 1, unaware=True, location="Banner")
    await g.press(post, "Apply")
    redrawn = await g.press(post, "+1 SL · 1 ordinary Fate")
    await g.press(redrawn, "Apply", who="peer")
    await g.cmd("rolls", number=g.last("tests", "test_id"), who="peer")


async def by_hand(g):
    """Steps the bot names instead of computing (W7 +0 against +0 at equal skill; Blast), each closed by its
    target's player; a braced shield and a wearing weapon (W17: that shield breaks; W16: the piece to wear is the
    player's pick when two could be outermost)."""
    hazel, gun = armed(g, "Hazel", "hero", "peashooter")
    birch, _ = await seated(g, "Birch", "peer")
    post = await attack(g, hazel, gun, birch, 4, 10, 1, 1, 1, 1)
    result = await g.press(post, "Dodge", who="peer", feed=(4, 10))
    await g.press(result, "Close: settled by hand", who="peer")
    settled(g, "attack_manual", birch)
    g.fixture("armed", "Hazel", "soda-bottle")
    bottle = g.last("im_weapons", "weapon_id")
    g.fixture("weapon", "Hazel", "soda-bottle", quantity=4, traits="Boom, Rickety")
    post = await attack(g, hazel, bottle, birch, 9, 9, 1, 1, 1, 1)
    result = await g.press(post, "No defence", who="peer")
    fresh = await g.press(result, "Roll the Fumble", feed=(7,))
    assert g.has("im_weapons", weapon_id=bottle, quantity=3)
    await g.press(fresh, "Close: settled by hand", who="peer")
    assert g.db.execute("SELECT count(*) FROM events WHERE kind='attack_manual' AND character_id=?",
                        (birch,)).fetchone()[0] == 2
    g.fixture("armed", "Hazel", "pinwheel")
    pin = g.last("im_weapons", "weapon_id")
    g.fixture("armoured", "Birch", "Tray", "", None, "Brim (3)")
    post = await attack(g, hazel, pin, birch, 2, 1, 1, 1, 1, 1, distance="Hill")
    result = await g.press(post, "Brace a shield · Tray", who="peer")
    await g.press(result, "Apply", who="peer")
    g.fixture("armoured", "Birch", "Vest", "Everywhere", 2)
    g.fixture("armoured", "Birch", "Coat", "Everywhere", 2)
    post = await attack(g, hazel, pin, birch, 2, 1, 1, 1, 1, 1, distance="Hill")
    result = await g.press(post, "No defence", who="peer")
    await g.press(result, f"Apply: destroy Coat (#{g.last('im_armour', 'armour_id')})", who="peer")
    await g.cmd("sheet", sheet=birch, who="peer")


def register(add):
    for name, fn in (("melee", melee), ("stale", stale), ("ranged", ranged), ("refused", refused), ("card", card),
                     ("fumble", fumble), ("unaware", unaware), ("by-hand", by_hand)):
        add(name, fn)
