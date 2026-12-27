"""Attacks at the table. im_screens.py runs these in its own interpreter.

Each check makes its own sheets: the attacker is A's, the target B's (or a combatant card). Values come from the
invented fixture; the rules from the pages named; reviewers' cases are named by review and finding (Opus n,
Astra n). Dice are given in the order the bot rolls them: the attack's two d10s, then the four it rolls for its
result (a fresh location for the target, one for a blow dealt back, a Severity for each), then any field's; the
answer's two. An Apply rolls nothing: what it writes is what the post showed.
"""
import __main__ as kit
import json
from contextlib import nullcontext

from helpers import shared_file_schema
from roll_screen_game import A, B, C, body, click, key, names, reply, restart, submit

# Spark 40 (the Kiting and Whistling tests), Tide 52 (StrB 5), Bloom 43 (TB 4), Flint 61: Maximum Wounds 19.
SCORES = dict(Sp=40, Ti=52, Bl=43, Fl=61, Mi=27, Pe=31)
ENTRIES = {row["id"]: row for row in json.loads((kit.Path(__file__).with_name("im_fixture.json")).read_text(
    encoding="utf8"))["weapons"]}
REFUSED = "⚠️ Only {}’s player can use this."


def execute(sql, rows=((),)):
    with kit.get_conn(kit.DB) as tx, tx:
        tx.executemany(sql, rows)


def one(sql):
    return kit.query(sql)[0][0]


def sheet(name, owner, **scores):
    with kit.get_conn(kit.DB) as tx, tx:
        n = tx.execute("INSERT INTO characters(owner,name,variant) VALUES (?,?,'im')", (str(owner), name)).lastrowid
        tx.execute("INSERT INTO im_sheets(character_id,fate_total,fate_now,finished) VALUES (?,3,3,1)", (n,))
        tx.executemany(f"INSERT INTO im_characteristics VALUES ({n},?,?)", (SCORES | scores).items())
    return n


async def seated(bot, name, owner, **scores):
    """A sheet that has made a test in this channel: a target at this table."""
    n = sheet(name, owner, **scores)
    kit.roll(5, 5)
    kit.post(await kit.command(bot, "test", owner, subject="Spark", sheet=n))
    return n


def weapon(n, entry, **changes):
    row = ENTRIES[entry] | changes
    execute("INSERT INTO im_weapons(character_id,entry,name,type,skill,specialisation,damage,bonus,range,magazine,"
            "loaded,traits,encumbrance) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [(n, entry, row["name"], row["type"], row["skill"], row["specialisation"], row["damage"],
              ",".join(row["bonus"]), row["range"], row["magazine"], row["magazine"], ",".join(row["traits"]),
              row["encumbrance"])])
    return one("SELECT max(weapon_id) FROM im_weapons")


def armour(n, name, areas, value, **more):
    columns = ["character_id", "name", "areas", "armour", *more]
    execute(f"INSERT INTO im_armour({','.join(columns)}) VALUES ({','.join('?' * len(columns))})",
            [(n, name, areas, value, *more.values())])
    return one("SELECT max(armour_id) FROM im_armour")


def wounds(n):
    return one(f"SELECT wounds FROM im_sheets WHERE character_id={n}")


def criticals(n):
    return one(f"SELECT count(*) FROM im_critical_wounds WHERE character_id={n}")


def loaded(gun):
    return one(f"SELECT loaded FROM im_weapons WHERE weapon_id={gun}")


def text(message):
    return str(message.data["embed"].to_dict())


async def attack(bot, attacker, weapon_id, target, *faces, user=A, **options):
    kit.roll(*faces)
    return await kit.command(bot, "attack", user, weapon=weapon_id, target=target, sheet=attacker, **options)


async def answer(bot, post, label, *faces, user=B, **kw):
    kit.roll(*faces)
    return await click(bot, post if isinstance(post, str) else key(post.data, label), user=user, **kw)


async def melee_struck_back(bot):
    """p. 211 opposed melee; p. 213 a Critical on either side, the defender's dealing a Critical Hit back (W3, W4).
    Opus 6, Astra 5: the answer writes nothing on a record; both sides keep their Fate until applied. Opus 9: refusals
    name who can act, the roller's Fate buttons too. Each part is applied by its own record's player (A.4)."""
    hazel, birch = sheet("Hazel", A), await seated(bot, "Birch", B)
    brolly, _ = weapon(hazel, "brolly"), weapon(birch, "brolly")
    post = kit.post(await attack(bot, hazel, brolly, birch, 3, 3, 5, 7, 3, 4))  # 33: +1 SL and a double: a Critical
    assert names(post.data)[:3] == ["Dodge", "No defence", "Oppose: Brolly"], names(post.data)
    assert "Waiting for Birch’s player" in text(post), text(post)
    before = kit.query("SELECT count(*) FROM events")
    for who in (A, C):  # the attacker and an outsider: refused privately, in words naming who can act
        refused = reply(await answer(bot, post, "Dodge", user=who))
        assert refused["body"] == REFUSED.format("Birch") and refused["ephemeral"], refused
    assert reply(await answer(bot, post, kit.ADD, user=B))["body"] == REFUSED.format("Hazel")
    assert kit.query("SELECT count(*) FROM events") == before
    bot = await restart(bot)
    # 22 with the Brolly's guard (Advantage): +2 SL, a double: the defence wins by 1 with a Critical. Pending: the
    # attacker's Critical Hit on Birch (location 5, Severity 3) and Birch's back on Hazel (location 7, Severity 4):
    # 2 + StrB 5 + the margin 1 = 8 Damage, no Armour there.
    result = kit.post(await answer(bot, post, "Oppose: Brolly", 2, 2))
    assert (wounds(birch), criticals(birch), wounds(hazel), criticals(hazel)) == (0, 0, 0, 0), text(result)
    shown = text(result)
    assert "(pending)" in shown and "8 Damage at Lantern" in shown and "applies it" in shown, shown
    assert "Answered: the result is on roll" in text(post), text(post)  # drawn once in full (Opus 13)
    apply_birch = key(result.data, "Apply")
    refused = reply(await click(bot, apply_birch, user=A))
    assert refused["body"] == REFUSED.format("Birch"), refused  # A.4: never the attacker on someone else's record
    # Birch's player buys +1 SL on the answer (p. 220) before applying: the defence now wins by 2, 9 back.
    paid = await answer(bot, result, kit.ADD, user=B)
    assert kit.pool(birch)[1] == 2 and "9 Damage at Lantern" in text(result), text(result)
    stale = await click(bot, apply_birch, user=B)
    assert criticals(birch) == 0, stale.response.calls  # bound to the tests as shown: redrawn, not applied
    apply_birch = key(result.data, "Apply")
    applied = await click(bot, apply_birch, user=B)
    second = reply(await click(bot, apply_birch, user=B))
    assert second["body"] == "That part of the result is already applied or declined."
    assert (wounds(birch), criticals(birch)) == (0, 1) and "Applied to Birch." in text(result), text(result)
    assert kit.ADD not in names(post.data) and kit.ADD not in names(result.data)  # no more Fate once applied
    again = await click(bot, key(result.data, "Apply the blow back"), user=A)
    assert (wounds(hazel), criticals(hazel)) == (9, 1), text(result)
    replay = await click(bot, apply_birch, user=B, request=applied.id)  # the same press, delivered twice
    assert (wounds(birch), criticals(birch), wounds(hazel), criticals(hazel)) == (0, 1, 9, 1), replay.response.calls
    assert kit.pool(hazel)[1] == 3 and not paid.sent and again.response.calls
    return bot


async def ranged_rounds(bot):
    """p. 212 dodging; pp. 123, 125, 209 rounds. Opus 4, Astra 3: the attack's own write takes its rounds, so two
    attacks never fire the same ones, an empty weapon is refused, and a weapon removed before the answer costs
    nobody's rounds. W14 (pp. 124-125): piercing comes off the worn Armour before anything else."""
    hazel, birch = sheet("Hazel", A), await seated(bot, "Birch", B)
    gun = weapon(hazel, "peashooter")
    armour(birch, "Boiler Suit", "Everywhere", 5)
    execute(f"UPDATE im_weapons SET loaded=2 WHERE weapon_id={gun}")
    first = kit.post(await attack(bot, hazel, gun, birch, 2, 5, 1, 1, 1, 1, volley="advantage"))  # 25: +2 SL
    assert loaded(gun) == 0, text(first)  # taken at once, before any answer
    refused = reply(await attack(bot, hazel, gun, birch, 2, 5, volley="advantage"))
    assert refused["body"] == "Peashooter is empty. Use /reload first.", refused
    result = kit.post(await answer(bot, first, "Dodge", 1, 4))  # 14: +3 SL, more than the attack's: a miss
    assert "Nothing lands." in text(result) and not [n for n in names(result.data) if n.startswith("Apply")]
    execute(f"UPDATE im_weapons SET loaded=6 WHERE weapon_id={gun}")
    # 15: +3 SL; dodged 34: +1 SL, so +2 SL at the units digit's location (5: Spool) for 4 + 2 + 2 (the volley).
    # Armour 5 less the piercing 1: 4. So 4 Wounds.
    post = kit.post(await attack(bot, hazel, gun, birch, 1, 5, 1, 1, 1, 1, volley="advantage"))
    result = kit.post(await answer(bot, post, "Dodge", 3, 4))
    await click(bot, key(result.data, "Apply"), user=B)
    assert wounds(birch) == 4 and loaded(gun) == 4, text(result)
    post = kit.post(await attack(bot, hazel, gun, birch, 1, 5, 1, 1, 1, 1, volley="advantage"))
    execute(f"DELETE FROM im_weapons WHERE weapon_id={gun}")  # the weapon goes before the answer
    result = kit.post(await answer(bot, post, "No defence"))
    await click(bot, key(result.data, "Apply"), user=B)
    assert wounds(birch) == 4 + 5, text(result)  # 4 + 3 + 2 = 9 against Armour 4
    return bot


async def unaware_and_outsiders(bot):
    """p. 214 unaware. Opus 1, Astra 1: a target is the attacker's own, a sheet that rolled here, or a card made
    here, with one refusal for anything else; a stranger is not told a sheet's blank fields. Opus 2, Astra 2: an
    unaware attack's post shows its result, pending for the target's player; Fate on it changes the result shown."""
    hazel, birch = sheet("Hazel", A), await seated(bot, "Birch", B)
    gun = weapon(hazel, "peashooter")
    cole = sheet("Cole", C)
    theirs = weapon(cole, "peashooter")
    elsewhere = await kit.command(bot, "combatant new", B, name="SecretMob", wounds=6, role="Pawn", channel=99)
    card = one("SELECT max(character_id) FROM characters")
    for target, who, by, place in ((birch, C, cole, 999), (999, A, hazel, kit.HERE), (card, A, hazel, kit.HERE)):
        refused = reply(await attack(bot, by, theirs if by == cole else gun, target, 2, 2, user=who, unaware=True,
                                     channel=place))
        assert refused["body"] == "There is no sheet with that number at this table.", (refused, elsewhere)
    assert (wounds(birch), criticals(birch)) == (0, 0)
    blank = await seated(bot, "Blank", B)
    execute(f"DELETE FROM im_characteristics WHERE character_id={blank} AND short_name='Ti'")
    stranger = reply(await attack(bot, hazel, gun, blank, 2, 2))["body"]
    assert "Tide" not in stranger and "player must fill it in" in stranger, stranger
    # 22 at a chosen location, unaware: a Critical Hit. 4 + 2 SL = 6, no Armour: 6 Wounds and a Critical Wound.
    lone = kit.post(await attack(bot, hazel, gun, birch, 2, 2, 4, 1, 5, 1, unaware=True, location="Banner"))
    shown = text(lone)
    assert "Dodge" not in names(lone.data) and "Damage 6" in shown and "(pending)" in shown, shown
    assert reply(await click(bot, key(lone.data, "Apply"), user=A))["body"] == REFUSED.format("Birch")
    await answer(bot, lone, kit.ADD, user=A)  # the attacker's Fate before it is applied: Damage 7
    assert "Damage 7" in text(lone) and wounds(birch) == 0, text(lone)
    await click(bot, key(lone.data, "Apply"), user=B)
    assert (wounds(birch), criticals(birch)) == (7, 1) and "Applied to Birch." in text(lone), text(lone)
    return bot


async def cards_and_no_answer(bot):
    """W13, p. 317: a card its maker answers and applies for; a Troop-like role is defeated by any Critical Wound,
    and a defeated card is no target. Opus 8: a card is never "your only sheet". Opus 9: its refusal names its
    maker. A.5: no answer in time is recorded by the attacker and applied by the target's player."""
    hazel, birch = sheet("Hazel", A), await seated(bot, "Birch", B)
    gun = weapon(hazel, "peashooter")
    await kit.command(bot, "combatant new", A, name="Grub", wounds=6, role="Pawn", armour="2", dodge=25)
    card = one("SELECT max(character_id) FROM characters")
    post = kit.post(await attack(bot, hazel, gun, card, 1, 1, 1, 1, 2, 1, volley="advantage"))  # 11: +3, a Critical
    refused = reply(await answer(bot, post, "No defence", user=B))
    assert refused["body"] == "⚠️ Only the person who made Grub can use this.", refused
    result = kit.post(await answer(bot, post, "No defence", user=A))
    await click(bot, key(result.data, "Apply"), user=A)
    assert wounds(card) == 6 and criticals(card) == 1 and "Defeated" in text(result), text(result)
    assert reply(await attack(bot, hazel, gun, card, 1, 2))["body"] == "Grub is already defeated."
    sheet("Lone", "771")  # one sheet and then a card: the sheet stays the one a bare /test uses
    await kit.command(bot, "combatant new", "771", name="Moth", wounds=6, role="Pawn")
    kit.roll(5, 5)
    rolled = kit.post(await kit.command(bot, "test", "771", subject="Kiting"))
    assert "Lone" in text(rolled), text(rolled)
    post = kit.post(await attack(bot, hazel, gun, birch, 2, 3, 1, 1, 1, 1))  # 23: +2
    copy = reply(await kit.command(bot, "rolls", A, number=one("SELECT max(test_id) FROM tests")))
    assert "No answer (once time is up)" in names(copy), names(copy)  # greyed on the attacker's own copy
    assert "No answer" not in names(post.data)
    kit.now += 1801
    copy = reply(await kit.command(bot, "rolls", A, number=one("SELECT max(test_id) FROM tests")))
    assert "Hazel" in reply(await click(bot, key(copy, "No answer"), user=B))["body"]
    late = kit.post(await answer(bot, key(copy, "No answer"), "", user=A))
    assert reply(await click(bot, key(late.data, "Apply"), user=A))["body"] == REFUSED.format("Birch")
    await click(bot, key(late.data, "Apply"), user=B)
    assert wounds(birch) == 4 + 2, text(late)
    return bot


async def rules_by_hand(bot):
    """Pages 125, 140, 142, 210, 212, 215: the pulled blow (Opus 3, Astra 6), cover against an exposed location
    (Opus 5, Astra 9), +0 against +0 (W7), the shield used (W17, Astra 7), wear to 0 (W16, Astra 7), power armour's
    Critical Hit that does not Wound (Opus 11, Astra 6), a collapsed field (Astra 9), a deleted target (Opus 7)."""
    hazel, birch = sheet("Hazel", A), await seated(bot, "Birch", B)
    brolly, gun = weapon(hazel, "brolly"), weapon(hazel, "peashooter")
    execute(f"UPDATE im_sheets SET wounds=17 WHERE character_id={birch}")
    # pp. 106, 210. Without the location penalty the dice stay 25, not 52.
    execute("INSERT INTO im_talents(character_id,entry,taking,source,waived) VALUES (?,'lacquer',1,'role',1)",
            [(hazel,)])
    aimed = kit.post(await attack(bot, hazel, brolly, birch, 2, 5, 1, 1, 1, 1, location="Banner"))
    assert "Disadvantage 0" in text(aimed) and "Dice 25 →" not in text(aimed), text(aimed)
    # Pulled, 21 read with the Advantage of no defence (12: +3 SL): 2 + 5 + 3 = 10. Birch reaches 19 and the excess
    # makes no Critical Wound; the pain test is named.
    post = kit.post(await attack(bot, hazel, brolly, birch, 2, 1, 1, 1, 1, 1, pull=True))
    result = kit.post(await answer(bot, post, "No defence"))
    assert "test Fortitude (Pain), Challenging (+0), or fall Unconscious" in text(result), text(result)
    await click(bot, key(result.data, "Apply"), user=B)
    assert (wounds(birch), criticals(birch)) == (19, 0), text(result)
    execute(f"UPDATE im_sheets SET wounds=0 WHERE character_id={birch}")
    # Aimed at an exposed Banner behind the Shed (7): 15 is +3 SL, 4 + 3 = 7, no cover, no Armour: 7 Wounds.
    post = kit.post(await attack(bot, hazel, gun, birch, 1, 5, 1, 1, 1, 1, aim=True, cover="Shed", location="Banner",
                                 exposed=True))
    result = kit.post(await answer(bot, post, "No defence"))
    await click(bot, key(result.data, "Apply"), user=B)
    assert wounds(birch) == 7, text(result)
    # 40 dodged by 40: both +0, equal skill: the GM's (W7), and nothing is computed or applied.
    post = kit.post(await attack(bot, hazel, gun, birch, 4, 10, 1, 1, 1, 1))
    result = kit.post(await answer(bot, post, "Dodge", 4, 10))
    assert "equal skill" in text(result) and "Close: settled by hand" in names(result.data), text(result)
    # W14 (pp. 124-125, 142, 204): Armour 4 worn and a braced shield 2, less piercing 3, doubled (Mushy), then the
    # Garden Wall's 3: 9. A 20-Damage peashooter at 15 (+3 SL) does 23 - 9 = 14 Wounds (doubling everything first
    # would make 15 and 8 Wounds).
    vest, plate = armour(birch, "Vest", "Everywhere", 4, worn=1), armour(birch, "Plate", "", None, traits="Brim (2)",
                                                                         worn=1)
    heavy = weapon(hazel, "peashooter", damage=20, traits=["Prick (3)", "Mushy"])
    execute(f"UPDATE im_sheets SET wounds=0 WHERE character_id={birch}")
    post = kit.post(await attack(bot, hazel, heavy, birch, 1, 5, 1, 1, 1, 1, distance="Hill", cover="Garden Wall"))
    result = kit.post(await answer(bot, post, "Brace a shield · Plate"))
    assert "Armour 9" in text(result), text(result)
    await click(bot, key(result.data, "Apply"), user=B)
    assert wounds(birch) == 14, text(result)
    execute(f"DELETE FROM im_armour WHERE armour_id IN ({vest}, {plate})")
    execute(f"UPDATE im_sheets SET wounds=7 WHERE character_id={birch}")
    # W17: the shield braced is the one a wearing attack breaks; a Pinwheel (Fizz 5) beats Tray's 3 and goes on.
    tray, lid = armour(birch, "Tray", "", None, traits="Brim (3)", worn=1), armour(birch, "Lid", "", None,
                                                                                  traits="Brim (1)", worn=1)
    pin = weapon(hazel, "pinwheel")
    post = kit.post(await attack(bot, hazel, pin, birch, 2, 1, 1, 1, 1, 1, distance="Hill"))  # beyond: 21, +2
    result = kit.post(await answer(bot, post, "Brace a shield · Tray"))
    await click(bot, key(result.data, "Apply"), user=B)
    pieces = [row[0] for row in kit.query(f"SELECT name FROM im_armour WHERE character_id={birch}")]
    assert "Tray" not in pieces and "Lid" in pieces and wounds(birch) == 7 + 9, (pieces, text(result))
    close = kit.post(await attack(bot, hazel, pin, birch, 1, 5, 1, 1, 1, 1, distance="Garden"))
    assert not [n for n in names(close.data) if "Brace" in n], names(close.data)  # within the Zone: no brace
    # W16: worn through to 0 at the struck location, the piece is destroyed.
    hat = armour(birch, "Hat", "Everywhere", 2, worn=1)
    post = kit.post(await attack(bot, hazel, pin, birch, 2, 1, 1, 1, 1, 1, distance="Hill"))
    result = kit.post(await answer(bot, post, "No defence"))
    await click(bot, key(result.data, "Apply"), user=B)
    assert not kit.query(f"SELECT 1 FROM im_armour WHERE armour_id={hat}"), text(result)
    # p. 140: a Critical Hit stopped by a switched-on powered suit is ignored. 22: +2, 4 + 2 = 6 against 20 - 1.
    suit = armour(birch, "Kettle", "Everywhere", 20, type="Steam", worn=1, powered=1)
    before = criticals(birch)
    post = kit.post(await attack(bot, hazel, gun, birch, 2, 2, 1, 1, 1, 1))
    result = kit.post(await answer(bot, post, "No defence"))
    assert "does not Wound is ignored" in text(result), text(result)
    await click(bot, key(result.data, "Apply"), user=B)
    assert criticals(birch) == before and suit, text(result)
    # W18 (p. 142): a field at its Overload collapses and stays off, marked, until repaired. Volley 23 at +2 with
    # the Rattle: 4 + 2 + 2 = 8, at Bubble's Overload 7; its Protection rolled 3 + 4 + 1 = 8 stops all of it.
    bubble = armour(birch, "Bubble", "", None, protection="2d6+1", overload=7, powered=1, worn=1)
    post = kit.post(await attack(bot, hazel, gun, birch, 2, 3, 1, 1, 1, 1, 3, 4, volley="advantage", distance="Hill"))
    result = kit.post(await answer(bot, post, "No defence"))
    await click(bot, key(result.data, "Apply"), user=B)
    assert kit.query(f"SELECT powered, collapsed FROM im_armour WHERE armour_id={bubble}") == [(0, 1)], text(result)
    assert "stays off until it is repaired" in text(result)
    # Astra 8: a burst's +1 SL is kept when SL is set by hand. 34 is +1, +1 for the burst; set to 0 by hand: +2.
    post = kit.post(await attack(bot, hazel, gun, birch, 3, 4, 1, 1, 1, 1, burst=True, distance="Hill"))
    form = reply(await click(bot, key(post.data, "Set added SL")))
    await submit(bot, form, "0")
    result = kit.post(await answer(bot, post, "No defence"))
    assert "The attack hits with +2 SL." in text(result) and "Damage 6." in text(result), text(result)
    # Opus 7: the target deleted before the answer: the attacker records no answer and the post closes.
    gone = await seated(bot, "Gone", B)
    post = kit.post(await attack(bot, hazel, gun, gone, 2, 3, 1, 1, 1, 1))
    execute(f"DELETE FROM characters WHERE character_id={gone}")
    assert "is gone" in reply(await answer(bot, post, "Dodge"))["body"]  # says why, and who can end it
    kit.now += 1801
    copy = reply(await kit.command(bot, "rolls", A, number=one("SELECT max(test_id) FROM tests")))
    late = kit.post(await answer(bot, key(copy, "No answer"), "", user=A))
    assert "record is gone" in text(late) and not names(late.data), text(late)
    return bot


async def burned_promise(bot):
    """p. 220, Astra 5: a number chosen by burning Fate wins an opposed test by at least 1 SL. Hazel rolls 85, burns
    and chooses 31 (+1 SL); Birch opposes with 12 (+3): Hazel still wins, by 1, for 2 + StrB 5 + 1 = 8 Damage."""
    hazel, birch = sheet("Hazel", A), await seated(bot, "Birch", B)
    brolly, _ = weapon(hazel, "brolly"), weapon(birch, "brolly")
    post = kit.post(await attack(bot, hazel, brolly, birch, 8, 5, 1, 1, 1, 1))
    form = reply(await click(bot, key(post.data, kit.BURN)))
    decision = reply(await submit(bot, form, "31"))
    confirm = key(decision, "Confirm")
    await click(bot, confirm)
    late = await click(bot, confirm)
    saved = reply(late)
    assert saved.get("embed") and not names(saved) and not late.sent
    assert kit.pool(hazel)[:2] == (2, 2), kit.pool(hazel)
    result = kit.post(await answer(bot, post, "Oppose: Brolly", 1, 2))
    assert "The attack wins by 1 SL." in text(result) and "Damage 8" in text(result), text(result)
    await click(bot, key(result.data, "Apply"), user=B)
    assert wounds(birch) == 8, text(result)
    return bot


def latest():
    return one("SELECT max(test_id) FROM tests")


async def copy_of(bot, number, who):
    return reply(await kit.command(bot, "rolls", who, number=number))


def bump(n):
    execute(f"UPDATE characters SET revision=revision+1 WHERE character_id={n}")


async def stale_copy(bot, post, button, who, label="Apply"):
    fresh = reply(await click(bot, button, user=who))
    assert "Press again" in fresh["body"] and label in names(fresh), fresh
    assert key(post.data, label) != button
    return fresh


async def two_hits(bot):
    """Opus 1, 7. The second press must redraw for someone who rolled neither test."""
    a, b = sheet("Elm", A), await seated(bot, "Ash", B)
    w = weapon(a, "peashooter")
    left, right = [kit.post(await attack(bot, a, w, b, *dice, 1, 1, 1, 1, unaware=True))
                   for dice in ((2, 3), (3, 4))]
    old = key(right.data, "Apply")
    await answer(bot, left, "Apply")
    fresh = await stale_copy(bot, right, old, B)
    assert wounds(b) == 6 and "11" in str(fresh["embed"].to_dict())
    await answer(bot, right, "Apply")
    assert (wounds(b), criticals(b)) == (11, 2)


async def fresh_back(bot):
    """Opus 1, 5, 12. Only the receiver can take the blow back. A closed part tells everyone the same thing."""
    a, b = sheet("Pine", A), await seated(bot, "Yew", B)
    weapon(b, "brolly")
    post = kit.post(await attack(bot, a, weapon(a, "brolly"), b, 3, 3, 5, 7, 3, 4))
    result = kit.post(await answer(bot, post, "Oppose: Brolly", 2, 2))
    label = "Apply the blow back"
    old = key(result.data, label)
    for who in (B, C):
        assert reply(await click(bot, old, user=who))["body"] == REFUSED.format("Pine")
    assert not criticals(a) and not criticals(b)
    execute(f"UPDATE im_sheets SET wounds=1 WHERE character_id={a}")
    bump(a)
    fresh = await stale_copy(bot, result, old, A, label)
    assert wounds(a) == 1 and "9" in str(fresh["embed"].to_dict())
    await click(bot, key(fresh, label), user=A)
    assert wounds(a) == 9 and criticals(a) == 1 and not criticals(b)
    for who in (A, B, C):
        assert reply(await click(bot, old, user=who))["body"] == "That part of the result is already applied or declined."
    decline = key(result.data, "Decline")
    await click(bot, decline, user=B)
    assert "already applied or declined" in reply(await click(bot, decline, user=A))["body"]


async def from_history(bot):
    """Astra 2, 14. Either number works even if the answer post no longer exists."""
    for owner in (A, B):
        a, b = sheet("Pear", A), await seated(bot, "Plum", owner)
        weapon(b, "brolly")
        post = kit.post(await attack(bot, a, weapon(a, "brolly"), b, 3, 3, 5, 7, 3, 4))
        result = kit.post(await answer(bot, post, "Oppose: Brolly", 2, 2, user=owner))
        assert text(result).count("ends Fate") == 1
        second = latest()
        execute(f"DELETE FROM posts WHERE about_kind='contest' AND side=2 AND about_id=(SELECT contest_id FROM contests WHERE second_test_id={second})")
        prefix = "Pear · " if owner == A else ""
        target = "Plum · " if owner == A else ""
        for number in (second, second - 1):
            mine = await copy_of(bot, number, A)
            theirs = await copy_of(bot, number, owner)
            assert prefix + "Apply the blow back" in names(mine) and target + "Apply" in names(theirs)
            assert "8 Damage at Lantern" in str(mine["embed"].to_dict())
            if owner == A:
                assert (prefix if number < second else target) + kit.ADD in names(mine), names(mine)
            else:
                assert "Apply" not in names(mine) and "Apply the blow back" not in names(theirs)
        await click(bot, key(theirs, target + "Apply"), user=owner)
        mine = await copy_of(bot, second, A)
        await click(bot, key(mine, prefix + "Apply the blow back"), user=A)
        assert criticals(b) == criticals(a) == 1 and wounds(a) == 8


async def transfers(bot):
    """Opus 9. A new owner and a repaired blank both get live controls."""
    a, b = sheet("Larch", A), await seated(bot, "Palm", B)
    gun = weapon(a, "peashooter")
    post = kit.post(await attack(bot, a, gun, b, 2, 3, 1, 1, 1, 1, unaware=True))
    old = key(post.data, "Apply")
    execute(f"UPDATE characters SET owner='{C}' WHERE character_id={b}")
    bump(b)
    assert "Only Palm" in reply(await click(bot, old, user=B))["body"]
    await stale_copy(bot, post, old, C)
    await answer(bot, post, "Apply", user=C)
    assert wounds(b) == 6
    post = kit.post(await attack(bot, a, gun, b, 3, 4, 1, 1, 1, 1))
    execute(f"DELETE FROM im_characteristics WHERE character_id={b} AND short_name='Ti'")
    bump(b)
    result = kit.post(await answer(bot, post, "No defence", user=C))
    assert "Apply" not in names(result.data)
    # P3. A current Decline is final. Reopen the result to refresh it.
    assert f"Fill in Palm’s sheet, then reopen /rolls number:{latest()}." in text(result)
    assert "Decline" not in text(result)
    old = key(result.data, "Decline")
    execute(f"INSERT INTO im_characteristics VALUES ({b},'Ti',52)")
    bump(b)
    assert "Apply" in names(await copy_of(bot, latest(), C))
    await stale_copy(bot, result, old, C)
    await answer(bot, result, "Apply", user=C)
    assert wounds(b) == 11


async def changed_attack(bot):
    """Astra 15. Only the other test changed. A receiving sheet version alone cannot catch it."""
    a, b = sheet("Poppy", A), await seated(bot, "Lilac", B)
    post = kit.post(await attack(bot, a, weapon(a, "peashooter"), b, 2, 5, 1, 1, 1, 1))
    result = kit.post(await answer(bot, post, "No defence"))
    old = key(result.data, "Apply")
    await answer(bot, post, kit.ADD, user=A)
    await stale_copy(bot, result, old, B)
    assert wounds(b) == 0
    await answer(bot, result, "Apply")
    assert wounds(b) == 7


async def stack_loss(bot):
    """Astra 1. One actual weapon at stake. A thrown unit has already left the row."""
    a, b = sheet("Stone", A), await seated(bot, "Brick", B)
    for entry, count in (("peashooter", 4), ("peashooter", 1), ("soda-bottle", 4), ("soda-bottle", 1)):
        held = entry == "peashooter"
        row = weapon(a, entry, traits=["Rickety", "Zap (3)"] if held else ["Rickety", "Boom"])
        execute(f"UPDATE im_weapons SET quantity={count} WHERE weapon_id={row}")
        post = kit.post(await attack(bot, a, row, b, 9, 9, 1, 1, 1, 1, overcharge=held))
        result = kit.post(await answer(bot, post, "No defence"))
        if held:
            assert "permanently destroy one" in text(post), text(post)
        await answer(bot, post, "Roll the Fumble", 7, user=A)
        assert "blows apart instead" in text(post), text(post)
        left = kit.query(f"SELECT quantity FROM im_weapons WHERE weapon_id={row}")
        assert left == ([] if held and count == 1 else [(count - 1,)])
        if held:
            assert f"{count} → {count-1}" in text(post)
        else:
            assert "already spent" in text(post) and "launcher itself" not in text(post)
            await answer(bot, result, "Close: settled by hand")
            if count == 1:
                assert "none left" in reply(await attack(bot, a, row, b))["body"]
    row = weapon(a, "peashooter", traits=["Rickety", "Zap (3)"])
    post = kit.post(await attack(bot, a, row, b, 9, 9, 1, 1, 1, 1, overcharge=True))
    await answer(bot, post, "No defence")
    await answer(bot, post, "Roll the Fumble", 3, user=A)
    assert "rules a jam" in text(post) and loaded(row) == 4


async def manual(bot):
    """Astra 7, 10. Validate before firing. A hand close is a decision, including on a transfer."""
    from imbot.content import content
    from imbot import gear_sheet
    from unittest.mock import patch
    a, b = sheet("Fig", A), await seated(bot, "Bay", B)
    launcher = weapon(a, "catapult")
    for ammo in ("", "brolly"):
        execute(f"UPDATE im_weapons SET ammunition='{ammo}' WHERE weapon_id={launcher}")
        assert "compatible" in reply(await attack(bot, a, launcher, b))["body"] and loaded(launcher) == 2
    bottle = weapon(a, "soda-bottle")
    with patch.dict(content().combat["defence"], payload_only=["soda-bottle"]):
        assert "launcher" in reply(await attack(bot, a, bottle, b))["body"]
    execute(f"UPDATE im_weapons SET ammunition='soda-bottle' WHERE weapon_id={launcher}")
    with patch.dict(gear_sheet.armoury()["weapons"]["soda-bottle"], traits=["Boom", "Rickety"]):
        post = kit.post(await attack(bot, a, launcher, b, 9, 9, 1, 1, 1, 1))
    result = kit.post(await answer(bot, post, "No defence"))
    assert "Flak" in text(result) and "Blast" in text(result) and "Apply" not in names(result.data)
    await answer(bot, post, "Roll the Fumble", 7, user=A)
    assert loaded(launcher) == 1
    assert "already spent" in text(post) and "If the table rules the launcher itself is destroyed" in text(post)
    label = "Close: settled by hand"
    old = key(result.data, label)
    execute(f"UPDATE characters SET owner='{C}' WHERE character_id={b}")
    bump(b)
    await stale_copy(bot, result, old, C, label)
    await answer(bot, result, label, user=C)
    assert one(f"SELECT count(*) FROM events WHERE kind='attack_manual' AND character_id={b}") == 1
    for shown in (text(result), str((await copy_of(bot, latest(), A))["embed"].to_dict())):
        assert "GM’s decision" in shown and "Blast" in shown and "declined" not in shown
    post = kit.post(await attack(bot, a, bottle, b, 2, 3, 1, 1, 1, 1))
    result = kit.post(await answer(bot, post, "No defence", user=C))
    await answer(bot, result, "Apply", user=C)
    assert one(f"SELECT count(*) FROM im_conditions WHERE character_id={b} AND name='Damp'") == 1
    post = kit.post(await attack(bot, a, weapon(a, "peashooter"), b, 4, 10, 1, 1, 1, 1))
    result = kit.post(await answer(bot, post, "Dodge", 4, 10, user=C))
    old = key(result.data, label)
    execute(f"DELETE FROM characters WHERE character_id={b}")
    await click(bot, old, user=C)
    assert "record is gone" in text(result) and label not in names(result.data), text(result)


async def armour_back(bot):
    """Astra 4, 5 and Opus 8. The attacker picks, sees the loss, and destroys only that piece."""
    a, b = sheet("Poplar", A), await seated(bot, "Apple", B)
    w = weapon(a, "brolly")
    assert "cannot attack itself" in reply(await attack(bot, a, w, a))["body"]
    weapon(b, "brolly", traits=["Fizz (2)"])
    coat = armour(a, "Coat", "Everywhere", 1, worn=1)
    vest = armour(a, "Vest", "Everywhere", 3, worn=1)
    post = kit.post(await attack(bot, a, w, b, 3, 3, 5, 7, 3, 4))
    result = kit.post(await answer(bot, post, "Oppose: Brolly", 2, 2))
    assert "Coat (Armour 1) will be destroyed" in text(result)
    assert "Apply the blow back" not in names(result.data) and f"Apply: wear Vest (#{vest})" in names(result.data)
    await answer(bot, result, "Decline")
    label = f"Apply: destroy Coat (#{coat})"
    old = key(result.data, label)
    bump(a)
    await stale_copy(bot, result, old, A, label)
    await answer(bot, result, label, user=A)
    assert kit.query(f"SELECT name,rend FROM im_armour WHERE character_id={a}") == [("Vest", "")]
    assert wounds(a) == 4 and not criticals(b)
    # The attacker's remaining layer is a powered suit. Losing it changes the maximum on this same press.
    execute(f"UPDATE im_armour SET type='Steam', powered=1, armour=1 WHERE armour_id={vest}")
    bump(a)
    post = kit.post(await attack(bot, a, w, b, 3, 4, 5, 7, 3, 4))
    result = kit.post(await answer(bot, post, "Oppose: Brolly", 2, 2))
    loss = "Maximum Wounds 21 → 19: Vest destroyed"
    assert loss in text(result), text(result)
    await answer(bot, result, "Apply the blow back", user=A)
    assert loss in text(result) and not kit.query(f"SELECT 1 FROM im_armour WHERE armour_id={vest}")


async def inputs(bot):
    """Astra 5, 6. Missing inputs, asymmetric protection and zero."""
    a, b = sheet("Lime", A), await seated(bot, "Mint", B)
    w, blade = weapon(a, "brolly"), weapon(b, "brolly")
    post = kit.post(await attack(bot, a, w, b, 3, 4, 5, 7, 3, 4))
    execute(f"DELETE FROM im_characteristics WHERE character_id={b} AND short_name='Ti'")
    bump(b)
    assert "Tide" in reply(await answer(bot, post, "Oppose: Brolly", 2, 2))["body"]
    execute(f"INSERT INTO im_characteristics VALUES ({b},'Ti',52)")
    execute(f"UPDATE im_weapons SET damage=0,bonus='' WHERE weapon_id={blade}")
    bump(b)
    result = kit.post(await answer(bot, post, "Oppose: Brolly", 2, 2))
    assert "1 Damage at Lantern" in text(result)
    split = weapon(a, "rolled-newspaper")
    weapon(b, "rolled-newspaper")
    execute(f"UPDATE im_weapons SET powered=1 WHERE character_id IN ({a},{b}) AND entry='rolled-newspaper'")
    post = kit.post(await attack(bot, a, split, b, 3, 3, 5, 7, 3, 4))
    result = kit.post(await answer(bot, post, "Oppose: " + ENTRIES["rolled-newspaper"]["name"], 2, 2))
    assert text(result).count("separately by hand") == 2 and not any(s.startswith("Apply") for s in names(result.data))
    await answer(bot, result, "Close blow back: settled by hand", user=A)
    await answer(bot, result, "Close: settled by hand")
    assert text(result).count("GM’s decision") == 2
    # A blank record suspends even a manual exit. Its old control must refresh when filled in again.
    post = kit.post(await attack(bot, a, split, b, 2, 3, 5, 7, 3, 4))
    execute(f"DELETE FROM im_characteristics WHERE character_id={b} AND short_name='Ti'")
    bump(b)
    result = kit.post(await answer(bot, post, "No defence"))
    old = key(result.data, "Decline")
    assert "Close: settled by hand" not in names(result.data)
    execute(f"INSERT INTO im_characteristics VALUES ({b},'Ti',52)")
    bump(b)
    await stale_copy(bot, result, old, B, "Close: settled by hand")
    await answer(bot, result, "Close: settled by hand")
    assert "GM’s decision" in text(result)


async def protection(bot):
    """Opus 2, 3 and Astra 6, 9. The field roll, worn exception and shield belong to different moments."""
    a, b = sheet("Lilac", A), await seated(bot, "Ash", B)
    gun = weapon(a, "peashooter")
    post = kit.post(await attack(bot, a, gun, b, 2, 3, 1, 1, 1, 1))
    field = armour(b, "Soap", "", None, protection="2d6+1", overload=7, powered=1, worn=1, entry="soap-bubble")
    result = kit.post(await answer(bot, post, "No defence"))
    assert "after this attack: not counted" in text(result)
    await answer(bot, result, "Apply")
    assert wounds(b) == 6
    post = kit.post(await attack(bot, a, gun, b, 2, 3, 1, 1, 1, 1, 3, 4))
    execute(f"UPDATE im_armour SET powered=0 WHERE armour_id={field}")
    result = kit.post(await answer(bot, post, "No defence"))
    assert "Blinded" in text(result)
    await answer(bot, result, "Apply")
    assert wounds(b) == 6
    suit = armour(b, "Kettle", "Everywhere", 20, type="Steam", worn=1, powered=0)
    post = kit.post(await attack(bot, a, gun, b, 2, 2, 1, 1, 1, 1))
    result = kit.post(await answer(bot, post, "No defence"))
    await answer(bot, result, "Apply")
    assert "does not Wound is ignored" in text(result) and not criticals(b)
    execute(f"DELETE FROM im_armour WHERE armour_id={suit}")
    pin = weapon(a, "pinwheel")
    for remove in (False, True):
        tray = armour(b, "Tray", "", None, traits="Brim (7)", worn=1)
        post = kit.post(await attack(bot, a, pin, b, 2, 1, 1, 1, 1, 1, distance="Hill"))
        result = kit.post(await answer(bot, post, "Brace a shield · Tray"))
        old = key(result.data, "Apply")
        if remove:
            execute(f"DELETE FROM im_armour WHERE armour_id={tray}")
            lid = armour(b, "Lid", "", None, traits="Brim (1)", worn=1)
        else:
            execute(f"UPDATE im_armour SET traits='Brim (1)' WHERE armour_id={tray}")
        bump(b)
        await stale_copy(bot, result, old, B)
        assert "stops the blow" in text(result)
        await answer(bot, result, "Apply")
        assert wounds(b) == 6 and not kit.query(f"SELECT 1 FROM im_armour WHERE armour_id={tray}")
    assert "gone or replaced" in text(result)
    weapon(b, "brolly")
    post = kit.post(await attack(bot, a, weapon(a, "brolly", traits=["Fizz (5)"]), b, 3, 3, 5, 7, 3, 4))
    result = kit.post(await answer(bot, post, "Oppose: Brolly · Lid", 2, 2))
    assert "remove the shield by hand" in text(result)
    await answer(bot, result, "Apply")
    assert one(f"SELECT armour_id FROM im_armour WHERE armour_id={lid}") == lid


async def scope_and_cards(bot):
    """Astra 3, 9. A borrowed answer cannot seat a card. Defeat closes both open and answered hits on the card."""
    a, b = sheet("Gorse", A), sheet("Hidden", C)
    gun = weapon(a, "peashooter")
    execute(f"DELETE FROM im_characteristics WHERE character_id={a} AND short_name='Sp'")
    for target in (b, 1234567):
        assert reply(await attack(bot, a, gun, target))["body"] == "There is no sheet with that number at this table."
    execute(f"INSERT INTO im_characteristics VALUES ({a},'Sp',40)")
    # P4. The owner alone gets the instruction. Following it makes the sheet eligible.
    elm = sheet("Elm", A)
    assert reply(await attack(bot, a, gun, elm))["body"] == "Make a test with Elm in this channel first."
    kit.roll(5, 5)
    kit.post(await kit.command(bot, "test", A, subject="Spark", sheet=elm))
    assert "No defence" in names(kit.post(await attack(bot, a, gun, elm, 2, 3, 1, 1, 1, 1)).data)
    await kit.command(bot, "combatant new", C, name="Locust", wounds=6, role="Pawn", dodge=20)
    mob = one("SELECT max(character_id) FROM characters")
    p, q, r = [kit.post(await attack(bot, a, gun, mob, 1, 1, 3, 1, 1, 1)) for _ in range(3)]
    old = key(q.data, "Dodge")
    assert "Locust’s maker" in text(p)
    one_hit, next_hit = [kit.post(await answer(bot, item, "No defence", user=C)) for item in (p, r)]
    assert "Locust’s maker" in text(one_hit)
    blast = kit.post(await attack(bot, a, weapon(a, "soda-bottle", traits=["Boom"]), mob, 2, 3, 1, 1, 1, 1))
    manual = kit.post(await answer(bot, blast, "No defence", user=C))
    await answer(bot, one_hit, "Apply", user=C)
    await answer(bot, manual, "Close: settled by hand", user=C)
    await click(bot, old, user=C)
    await answer(bot, next_hit, "Apply", user=C)
    for item in (q, next_hit, manual):
        assert text(item).count("already defeated") == 1 and not names(item.data), (text(item), names(item.data))
    assert criticals(mob) == 1
    execute(f"UPDATE im_combatants SET channel='999' WHERE character_id={mob}")
    for actor in (A, C):
        assert not await kit.commands._targets(kit.message(bot, user=actor), "Locust")
    assert "no sheet" in reply(await attack(bot, a, gun, mob))["body"]


async def later_defeat(bot):
    """P1, P2 and P2b. A second exchange defeats the card, not the attacker (pp. 213, 317)."""
    a = sheet("Rowan", A)
    w = weapon(a, "brolly")
    for name, dice in (("Hopper", (3, 3)), ("Midge", (8, 7)), ("Gnat", (9, 9))):
        await kit.command(bot, "combatant new", B, name=name, wounds=30, role="Pawn", melee=67, weapon="Fan",
                          damage=3, dodge=81)
        b = one("SELECT max(character_id) FROM characters")
        post = kit.post(await attack(bot, a, w, b, *dice, 5, 7, 3, 4))
        result = kit.post(await (answer(bot, post, "Oppose: Fan", 2, 2) if name == "Hopper"
                                 else answer(bot, post, "Dodge", 1, 2)))
        number = latest()
        before = await copy_of(bot, number, A)
        assert kit.ADD in names(before)
        kit.post(await attack(bot, a, w, b, 3, 3, 5, 7, 3, 4, unaware=True))
        await click(bot, key(await copy_of(bot, latest(), B), "Apply"), user=B)
        assert criticals(b) == 1
        mine = await copy_of(bot, number, A)
        assert kit.ADD not in names(mine)
        if name == "Hopper":
            assert "Hopper is already defeated." in payload(mine) and "ends Fate" not in payload(mine)
            assert "Decline the blow back" in names(mine) and "Apply the blow back" in names(before)
            assert not names(await copy_of(bot, number, B))
            await answer(bot, result, "Apply")
            assert criticals(b) == 1 and "Apply the blow back" in names(result.data)
            await click(bot, key(mine, "Apply the blow back"), user=A)
            assert (wounds(a), criticals(a)) == (6, 1) and "Applied to Rowan." in text(result)
        elif name == "Midge":
            seen = payload(await copy_of(bot, number, C))
            assert "The defence wins by 11 SL." in seen and "Nothing lands." in seen and "defeated" not in seen
        else:
            for copy in (before, mine, await copy_of(bot, number - 1, A)):
                assert "Roll the Fumble" in names(copy)
            await answer(bot, key(mine, "Roll the Fumble"), "", 3, user=A)
            assert one(f"SELECT count(*) FROM events WHERE kind='attack_fumble' AND character_id={a}") == 1
            assert "Roll the Fumble" not in names(post.data)


async def incomplete_card(bot):
    """P5. Absent Damage and a genuine zero have different answers, including on a pre-fix post."""
    from im_wounds import whole
    a = sheet("Fir", A)
    w = weapon(a, "brolly")
    made = reply(await kit.command(bot, "combatant new", B, name="Wasp", wounds=30, role="Pawn", melee=60))
    b = one("SELECT max(character_id) FROM characters")
    hint = "Without Damage this card cannot oppose with a weapon."
    assert hint in made["body"]
    changed = whole(await kit.command(bot, "combatant edit", B, card=b, dodge=40))
    assert hint in changed["body"] and hint not in changed["posted"]
    post = kit.post(await attack(bot, a, w, b, 4, 6, 5, 7, 3, 4))
    assert "Dodge" in names(post.data) and "No defence" in names(post.data)
    assert not any(label.startswith("Oppose") for label in names(post.data))
    await kit.command(bot, "combatant edit", B, card=b, damage=0)
    old = key(await copy_of(bot, latest(), B), "Oppose: its weapon")
    execute(f"UPDATE im_combatants SET damage=NULL WHERE character_id={b}")
    refused = reply(await click(bot, old, user=B))
    assert refused["body"] == "Give Wasp a Damage with /combatant edit first." and refused["ephemeral"], refused


async def card_edit(bot):
    """Astra 13. A role change can drop an override and the clamp reports exactly what was lost."""
    from im_wounds import whole
    await kit.command(bot, "combatant new", C, name="Gnat", wounds=12, role="Pawn", allowance=4)
    mob = one("SELECT max(character_id) FROM characters")
    execute(f"UPDATE im_sheets SET wounds=10 WHERE character_id={mob}")
    changed = whole(await kit.command(bot, "combatant edit", C, card=mob, role="Crown", toughness=3, wounds=6))
    assert "10 → 6" in changed["body"] and "Cleared" in changed["body"], changed
    assert "10 → 6" not in changed["posted"] and "Cleared" not in changed["posted"], changed
    assert wounds(mob) == 6 and one(f"SELECT allowance FROM im_combatants WHERE character_id={mob}") is None
    with kit.get_conn(kit.DB) as tx, tx:
        for i in range(50):
            n = tx.execute("INSERT INTO characters(owner,name,variant) VALUES ('922',?,'combatant')",
                           (f"{i}" + "Q"*34,)).lastrowid
            tx.execute("INSERT INTO im_sheets(character_id,finished,fate_total,fate_now) VALUES (?,1,0,0)", (n,))
            tx.execute("INSERT INTO im_combatants(character_id,role,maximum,channel) VALUES (?,'Pawn',10,'1')", (n,))
    listed = reply(await kit.command(bot, "combatant list", 922))["body"]
    assert f"{50-listed.count('· Wounds')} more cards omitted" in listed and len(listed) <= 2000


async def burn_location(bot):
    """Astra 5. Choosing 11 need not strike Drum. The follow-up persists across restart in either direction."""
    for back in (False, True):
        a, b = sheet("Pip", A), await seated(bot, "Bud", B)
        weapon(b, "brolly", traits=[])
        post = kit.post(await attack(bot, a, weapon(a, "brolly"), b, *( (3, 4) if back else (8, 5)), 5, 7, 3, 4))
        result = kit.post(await answer(bot, post, "Oppose: Brolly", *((8, 5) if back else (3, 4))))
        actor, receiver = (B, A) if back else (A, B)
        form = reply(await click(bot, key((result if back else post).data, kit.BURN), user=actor))
        prompt = reply(await submit(bot, form, "11", user=actor))
        await click(bot, key(prompt, "Confirm"), user=actor)
        assert ("Lantern" if back else "Spool") in text(result), text(result)
        await answer(bot, result if back else post, "Critical: Banner", user=actor)
        bot = await restart(bot)
        copy = await copy_of(bot, latest(), receiver)
        assert "Banner" in str(copy["embed"].to_dict()), copy
        await click(bot, key(copy, "Apply the blow back" if back else "Apply"), user=receiver)
        assert one(f"SELECT location FROM im_critical_wounds WHERE character_id={a if back else b}") == "Banner"
    return bot


def payload(data):
    """Every visible part of a roll message, including private notices and component captions."""
    return "\n".join([data.get("body") or "", data.get("content") or "",
                      str({k: v for k, v in data["embed"].to_dict().items() if k != "color"})
                      if data.get("embed") else "", *names(data)])


def maker_reply(it):
    (args, data), = [(args, data) for args, data in it.followup.calls if data.get("ephemeral")]
    return dict(data, body=args[0])


async def audience(bot, result, number, hidden, shown):
    for data in [result.data, await copy_of(bot, number, A), await copy_of(bot, number, C)]:
        visible = payload(data)
        assert not any(word in visible for word in hidden), visible
        assert all(word in visible for word in shown), visible
    return await copy_of(bot, number, B)


async def card_audience(bot):
    """A double on each side. Only the player sees their balance from the card's counterblow."""
    from engine.table import contracts
    from engine.table.records import Viewer
    a = sheet("Rowan", A)
    await kit.command(bot, "combatant new", B, name="Hopper", wounds=835, armour="734", role="Pawn",
                      melee=67, weapon="Fan", damage=3, dodge=81)
    b = one("SELECT max(character_id) FROM characters")
    post = kit.post(await attack(bot, a, weapon(a, "brolly"), b, 3, 3, 5, 7, 3, 4))
    number = latest()
    assert names(post.data)[:3] == ["Dodge", "No defence", "Oppose: Fan"]
    it = await answer(bot, post, "Oppose: Fan", 2, 2)
    result, private = kit.post(it), maker_reply(it)
    hidden = ("734", "1468", "835", "Target 67", "(67)", "Severity rolled: 3", "more than its", "Hopper takes")
    hidden += ("6 Damage at Lantern", "Rowan takes 6 Damage", "Wounds 0 → 6 / 19")
    shown = ("defence wins by 3 SL", "Hopper is hit hard", "Hopper is Defeated", "22", "+4 SL · Success",
             "Critical blow back at Lantern")
    balance = "Rowan · Wounds 0 → 6"
    assert balance in payload(await copy_of(bot, number, A))
    assert balance not in payload(result.data) and balance not in payload(await copy_of(bot, number, C))
    maker = await audience(bot, result, number, hidden, (*shown, "Hopper’s maker"))
    for data in (private, maker):
        assert all(s in payload(data) for s in ("Armour 1468 (734 worn", "Target 67", "Severity rolled: 3", "more than its"))
        assert "Apply" in names(data) and "Decline" in names(data)
    assert not any(word in payload(post.data) for word in hidden)
    wrong = reply(await answer(bot, result, "Apply", user=A))
    assert "made Hopper" in payload(wrong) and not any(word in payload(wrong) for word in hidden)
    bump(b)
    fresh = await stale_copy(bot, result, key(private, "Apply"), B)
    assert "Target 67" in payload(fresh) and "734" in payload(fresh)
    await audience(bot, result, latest(), hidden, shown)
    await click(bot, key(fresh, "Apply"), user=B)
    await audience(bot, result, latest(), hidden, (*shown, "Applied to Hopper."))
    event = one(f"SELECT max(event_id) FROM events WHERE character_id={b}")
    with kit.get_conn(kit.DB) as tx:
        def story(user, place):
            return " ".join(contracts.tell(tx, (event,), Viewer(str(user)), place))
        assert "734" in story(B, "private")
        assert "Hopper is Defeated" in story(B, "channel")
        for line in (story(B, "channel"), story(A, "private"), story(C, "private")):
            assert not any(word in line for word in hidden), line
    await answer(bot, result, "Apply the blow back", user=A)
    await audience(bot, result, number, hidden, (*shown, "Applied to Rowan."))
    execute(f"DELETE FROM characters WHERE character_id IN ({a},{b})")
    old = payload(await copy_of(bot, number, C))
    assert "Target 40" in old and not any(word in old for word in hidden), old


async def card_range(bot):
    """The maker need not have rolled. Even a public redraw by that maker conceals protection."""
    a = sheet("Spruce", A)
    gun = weapon(a, "peashooter", traits=["Fizz (2)"])
    await kit.command(bot, "combatant new", B, name="Beetle", wounds=847, armour="3", role="Pawn", dodge=71)
    b = one("SELECT max(character_id) FROM characters")
    execute(f"UPDATE im_sheets SET wounds=614 WHERE character_id={b}")
    hidden = ("614", "617", "847", "(71)", "Target 71", "Armour 3", "3 worn", "wears down", "takes 3 Damage")
    shown = ("Damage 6", "Beetle is hit")
    post = kit.post(await attack(bot, a, gun, b, 2, 3, 1, 1, 4, 1))
    it = await answer(bot, post, "Dodge", 9, 7)
    result = kit.post(it)
    private = await audience(bot, result, latest(), hidden, (*shown, "Dice 97", "Failure"))
    for data in (maker_reply(it), private):
        assert all(word in payload(data) for word in ("Target 71", "614 → 617 / 847", "Armour 3", "wears down")), payload(data)
    await answer(bot, result, "Decline")
    await audience(bot, result, latest(), hidden, ("Beetle: declined.",))
    post = kit.post(await attack(bot, a, gun, b, 2, 3, 1, 1, 4, 1))
    kit.now += 1801
    expired = await copy_of(bot, latest(), A)
    assert not any(word in payload(expired) for word in hidden)
    late = kit.post(await click(bot, key(expired, "No answer"), user=A))
    private = await audience(bot, late, latest(), hidden, (*shown, f"/rolls number:{latest()}"))
    assert "614 → 617 / 847" in payload(private) and "Apply" in names(private)
    await click(bot, key(private, "Apply"), user=B)
    assert wounds(b) == 617
    await audience(bot, late, latest(), hidden, (*shown, "Applied to Beetle."))
    lone = kit.post(await attack(bot, a, gun, b, 2, 3, 1, 1, 4, 1, unaware=True))
    private = await audience(bot, lone, latest(), (*hidden, "Armour 1", "620", "Drum 1"),
                             ("Beetle is hit hard", "Condition: Giddy", f"/rolls number:{latest()}"))
    assert "617 → 620 / 847" in payload(private) and "Apply" in names(private), payload(private)
    await answer(bot, lone, "Decline")
    execute(f"UPDATE im_combatants SET armour='819' WHERE character_id={b}")
    post = kit.post(await attack(bot, a, gun, b, 2, 3, 1, 1, 4, 1))
    it = await answer(bot, post, "No defence")
    private = await audience(bot, kit.post(it), latest(), (*hidden, "819"), ("The blow does not get through.",))
    for data in (private, maker_reply(it)):
        assert "Armour 819" in payload(data) and "Apply" in names(data)
    # The same rolls on a player record keep full numbers for everyone.
    other = await seated(bot, "Teak", B)
    armour(other, "Linen", "Everywhere", 3, worn=1)
    post = kit.post(await attack(bot, a, gun, other, 2, 3, 1, 1, 4, 1))
    it = await answer(bot, post, "No defence")
    assert not it.followup.calls
    await audience(bot, kit.post(it), latest(), (), ("Armour 3", "Teak takes 3 Damage", "0 → 3 / 19"))


async def card_pieces(bot):
    """Cards have a single rating. Exercise a layered recipient through the real picker without adding card gear."""
    from types import SimpleNamespace
    from unittest.mock import patch
    from imbot import attack_apply
    a = sheet("Oak", A)
    await kit.command(bot, "combatant new", B, name="Cricket", wounds=814, role="Pawn")
    b = one("SELECT max(character_id) FROM characters")
    coat = armour(b, "Night silk", "Everywhere", 1, worn=1)
    armour(b, "Mist velvet", "Everywhere", 2, worn=1)
    armour(b, "Blue veil", "", None, protection="2d6+1", overload=7, powered=1, worn=1, entry="soap-bubble")
    gun = weapon(a, "peashooter", traits=["Fizz (2)"], damage=14)
    with patch.object(attack_apply, "combatants", SimpleNamespace(card=lambda tx, n: None)):
        post = kit.post(await attack(bot, a, gun, b, 2, 3, 1, 1, 1, 1, 1, 2))
        it = await answer(bot, post, "No defence")
        hidden = ("Night silk", "Mist velvet", "Blue veil", "814", "Armour 3", "takes 9 Damage")
        private = await audience(bot, kit.post(it), latest(), hidden, ("Cricket", "Damage 16"))
        label = f"Apply: destroy Night silk (#{coat})"
        for data in (maker_reply(it), private):
            assert label in names(data) and "Mist velvet" in payload(data) and "Blue veil" in payload(data), payload(data)
        await click(bot, key(private, label), user=B)
        assert wounds(b) == 9 and not kit.query(f"SELECT 1 FROM im_armour WHERE armour_id={coat}")
        await audience(bot, kit.post(it), latest(), hidden, ("Applied to Cricket.",))


async def two_makers(bot):
    """Each maker sees just their own numbers. Neither card can spend Fate."""
    await kit.command(bot, "combatant new", A, name="Weevil", wounds=826, armour="713", role="Pawn")
    a = one("SELECT max(character_id) FROM characters")
    await kit.command(bot, "combatant weapon", A, card=a, name="Brolly", skill="Kiting", damage=5, score=53)
    blade = one(f"SELECT weapon_id FROM im_weapons WHERE character_id={a}")
    await kit.command(bot, "combatant new", B, name="Ant", wounds=816, armour="715", role="Pawn",
                      melee=69, weapon="Fan", damage=3)
    b = one("SELECT max(character_id) FROM characters")
    opening = kit.post(await attack(bot, a, blade, b, 3, 3, 5, 7, 3, 4))
    it = await answer(bot, opening, "Oppose: Fan", 2, 2)
    result = kit.post(it)
    number = latest()
    left = ("Target 53", "713")
    right = ("Target 69", "715")
    for data in (opening.data, result.data, await copy_of(bot, number, C)):
        assert not any(s in payload(data) for s in (*left, *right)), payload(data)
    for data in (maker_reply(it), await copy_of(bot, number - 1, B)):
        assert all(s in payload(data) for s in right) and not any(s in payload(data) for s in left), payload(data)
    mine = await copy_of(bot, number, A)
    assert "ordinary Fate" not in payload(mine) and "ordinary Fate" not in payload(maker_reply(it))
    assert all(s in payload(mine) for s in left) and not any(s in payload(mine) for s in right), payload(mine)
    await click(bot, key(mine, "Apply the blow back"), user=A)
    assert "Applied to Weevil." in text(result) and "713" not in text(result)
    # Future-version fallback must never dump either side's inputs to a bystander.
    execute(f"UPDATE tests SET rules_version=9999 WHERE test_id={number}")
    raw = payload(await copy_of(bot, number, C))
    assert "53" not in raw and "69" not in raw, raw


CHECKS = (card_audience, card_range, card_pieces, two_makers, later_defeat, incomplete_card, two_hits, changed_attack,
          fresh_back, from_history, transfers, scope_and_cards, card_edit, burn_location,
          stack_loss, manual, armour_back, inputs, protection, melee_struck_back, ranged_rounds, unaware_and_outsiders,
          cards_and_no_answer, rules_by_hand, burned_promise)


async def check(bot):
    for run in CHECKS:
        with nullcontext() if run in (burn_location, melee_struck_back) else shared_file_schema(kit.DB):
            bot = await run(bot) or bot
    print("Attacks", *(run.__name__ for run in CHECKS))
    return bot
