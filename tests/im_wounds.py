"""Wounds, Critical Wounds and conditions at the table. im_screens.py runs these in its own interpreter.

Each check makes its own sheet. Its values come from the invented fixture, its rules from the pages named.
"""
import __main__ as kit
import asyncio

import discord

from engine.discord import recovery, sheets
from engine.discord.controls import bare, stamped
from engine.storage.connection import get_conn
from roll_screen_game import A, click, key, reply, restart, submit

# Bonuses 5, 4 and 6 give a maximum of 5 + 2 × 4 + 6 = 19 and an allowance of 4 (p. 88). Initiative 2 + 3.
SCORES = dict(Ti=52, Bl=43, Fl=61, Mi=27, Pe=31)


def execute(sql, rows=((),)):
    with get_conn(kit.DB) as tx, tx:
        tx.executemany(sql, rows)


def one(sql):
    return kit.query(sql)[0][0]


def sheet(name="Hazel", wounds=0, **scores):
    execute("UPDATE characters SET name='Past'||character_id WHERE name='Hazel'")
    execute("INSERT INTO characters(owner,name,variant) VALUES (?,?,'im')", [(str(A), name)])
    n = one("SELECT max(character_id) FROM characters")
    execute(f"INSERT INTO im_sheets(character_id,fate_total,fate_now,finished,wounds) VALUES ({n},3,3,1,{wounds})")
    execute(f"INSERT INTO im_characteristics VALUES ({n},?,?)",
            [pair for pair in (SCORES | scores).items() if pair[1]])
    return n


def whole(it):
    """An answer in all its parts. The controls are on the last."""
    kind, args, data = it.response.calls[0]
    if kind == "send_modal":
        return args[0]
    # A press whose change the table sees: the post went to the channel, the screen follows privately.
    parts = [*([(args, data)] if kind != "defer" else []), *it.followup.calls]
    posted = [m.data.get("content", "") for m in getattr(it, "sent", ())]
    return dict(body="\n".join(a[0] if a else d["content"] for a, d in parts), view=parts[-1][1].get("view"),
                private=bool(data.get("ephemeral")) or kind == "defer", posted="\n".join(posted))


async def say(bot, n, path, *faces, **options):
    kit.roll(*faces)
    answer = whole(await kit.command(bot, path, sheet=n, **options))
    assert not answer["private"], answer["body"]
    return answer["body"]


async def refuse(bot, n, path, **options):
    kit.roll()
    before = kit.query("SELECT count(*) FROM events")
    answer = whole(await kit.command(bot, path, sheet=n, **options))
    assert answer["private"] and kit.query("SELECT count(*) FROM events") == before, answer["body"]
    return answer


async def press(bot, page, label):
    return whole(await kit.press(bot, page, label))


async def wounds_page(bot, n, key="page", section=""):
    """Opened by its key: the walk through Next is the screens scenario's."""
    it = kit.message(bot)
    await sheets.show(it, n, key=key, place=sheets.Place("wounds", section))
    return whole(it)


SECTIONS = {"Critical Wounds": "critical", "Conditions": "conditions"}


async def section(bot, n, title, row=None):
    page = await wounds_page(bot, n, "rows", SECTIONS[title])
    return await kit.choose(bot, page, row) if row else page


async def fill(bot, page, label, *values):
    return whole(await submit(bot, await press(bot, page, label), *values))


def last_wound(n):
    return one(f"SELECT max(critical_id) FROM im_critical_wounds WHERE character_id={n}")


def condition_id(n, name):
    return one(f"SELECT condition_id FROM im_conditions WHERE character_id={n} AND name='{name}'")


async def play(bot):
    """One evening: damage past the maximum, Dying, healing, treatment, conditions, a Fumble, typed rows, a restart."""
    n = sheet()
    text = await say(bot, n, "wound damage", amount=14)
    assert text == "Hazel takes 14 Damage · Wounds 0 → 14 / 19", text
    # p. 215: 8 Damage at 14 of 19 is 5 Wounds and 3 excess; the d10 and the excess give the Severity.
    text = await say(bot, n, "wound damage", 4, amount=8, location="Drum")
    w = last_wound(n)
    for part in ("Wounds 14 → 19 / 19", "Excess 3", "Severity rolled: 4 + 3", f"#{w} · Drum · Loose Peg (7)",
                 "Treatment: Glue and a clothes peg. Quicker with an audience.", "Condition: Giddy",
                 "Condition: Damp (Dewy)", "At Maximum Wounds. The band takes a break."):
        assert part in text, (part, text)
    assert "Dying" not in text and "If Damp caused" not in text  # Damp came from this wound, not before it
    print("Critical Wound post", text, sep="\n")
    page = await wounds_page(bot, n)
    for part in ("Wounds · 19 / 19", "1 untreated · allowance 4: more untreated than that is Dying", "Bloom Bonus · 4", "Initiative · 5",
                 f"#{w} Drum · Loose Peg (7) · Untreated · Glue and a clothes peg.",
                 f"Damp (Dewy) · Paper sticks to your fingers. · from Critical Wound #{w} · until the sun is out"):
        assert part in page["body"], (part, page["body"])
    print("Wounds page", page["body"], sep="\n")
    # p. 214: at the maximum every further Wound brings one. p. 215, W29: past the allowance means Dying.
    posts = [await say(bot, n, "wound damage", 7, 1, amount=3) for _ in range(4)]
    assert all("Location rolled: 7" in p and "Lantern · Inky Smear (4)" in p for p in posts), posts[0]
    assert "Dying" not in posts[2] and "Dying: 5 untreated Critical Wounds, more than the allowance of 4." in posts[3]
    assert "Condition: Inky (Blotted)" in posts[1] and "Inky (Blotted) is already at its last step" in posts[2]
    refused = await refuse(bot, n, "condition add", name="Giddy", step="Soaked")
    assert "steps by name" in refused["body"]
    assert "no longer on this sheet" in (await refuse(bot, n, "wound treat", critical=99999))["body"]
    steps = [(await say(bot, n, "condition add", name="Puzzled")).split("\n")[0] for _ in range(4)]
    assert steps[:3] == [f"Hazel · Condition: Puzzled ({s})" for s in ("Humming", "Off-key", "Silent")]
    assert "already at its last step" in steps[3]
    lowered = await say(bot, n, "condition add", name="Puzzled", step="Humming")
    assert lowered.startswith("Hazel · Condition now: Puzzled (Humming)")
    same = await refuse(bot, n, "condition add", name="Puzzled", step="Humming")  # nothing changes: nothing posted
    assert same["body"] == "Puzzled (Humming) is already at that step. Nothing changed.", same["body"]
    assert await say(bot, n, "condition remove", name="Puzzled") == "Hazel · Condition removed: Puzzled (Humming)"
    kit.roll(4)
    text = whole(await kit.command(bot, "fumble"))["body"]
    assert text == ("**Fumble · 4 · Spilled Pot** · no sheet\nYou are Inky, and so is the cat.\n"
                    "Not on any sheet yet: Inky. Record what applies with /condition add."), text
    kit.roll(4)  # whose Fumble it is, when a sheet is named
    assert whole(await kit.command(bot, "fumble", sheet=n))["body"].startswith("Hazel · **Fumble · 4 · Spilled Pot**")
    # By hand: a refusal in plain words, then a row that lists its conditions without adding them.
    wounds = await section(bot, n, "Critical Wounds")
    nowhere = (await fill(bot, wounds, "Add a Critical Wound", "Nowhere", "4", "", ""))["body"]
    assert nowhere == "Choose a listed hit location. Nothing on this form was saved.", nowhere
    typed = await fill(bot, wounds, "Add a Critical Wound", "lantern", "4", "yes", "by hand")
    assert "Its conditions, to add if they apply: Inky (Speckled)" in typed["body"], typed["body"]
    assert f"▸ #{last_wound(n)} Lantern · Inky Smear (4) · Treated · by hand" in typed["body"]
    prompt = await press(bot, typed, "Remove")
    assert prompt["body"].endswith("(Inky Smear)? Its conditions stay on the sheet.")
    confirmed = await kit.press(bot, prompt, "Confirm")
    kind, _, done = confirmed.response.calls[0]
    # From the page, as by command, the table sees it: the post, then the presser's screen.
    assert kind == "edit_message" and done["content"] == "Saved.", done
    assert "Hazel · Removed Critical Wound" in confirmed.sent[0].data["content"], confirmed.sent
    return await after_restart(bot, n)


async def after_restart(bot, n):
    row = condition_id(n, "Damp")
    page = await section(bot, n, "Conditions", row)
    bot = await restart(bot)
    # An ID in the shape posted before sections existed still opens a page by position (the details page is
    # 7th now: a sheet always has one Specialisations page).
    old = reply(await click(bot, f"screen:jpage:{kit.HERE}:{n}:{A}.6:7f3a9c"))
    assert "Talent names" in old["body"], old["body"]
    # The ID cannot carry the write, so the bot says that nothing was done.
    for label in ("Gain again", "Remove"):
        again = whole(await click(bot, key(page, label)))
        assert again["body"].startswith("This action is no longer available. Please start again.\n"), again["body"]
        assert f"▸ #{row} Damp" in again["body"]
    form = await press(bot, again, "Edit")
    assert [f.component.default for f in form.children][:2] == ["Damp", "Dewy"]
    edited = whole(await submit(bot, form, "Damp", "Soaked", "rain", "noon"))
    assert f"▸ #{row} Damp (Soaked) · Every letter you write runs. · from rain · until noon" in edited["body"]
    return bot


async def earlier_overage(bot):
    """p. 215 margin: the excess is this Damage beyond the maximum. Wounds already above it are not."""
    n = sheet(wounds=30)
    text = await say(bot, n, "wound damage", 1, amount=1, location="Banner")
    print("Earlier overage", text, sep="\n")
    assert "Hazel had 30 Wounds on the sheet, above the maximum of 19. They now count as 19." in text
    assert "Excess 1\n" in text and "Severity rolled: 1 + 1" in text and "fatal" not in text
    n = sheet(wounds=30)
    text = await say(bot, n, "wound critical", 1, location="Banner")
    assert "30 Wounds are above the maximum of 19" in text
    assert "19 → 17" in await say(bot, n, "wound heal", amount=2)


async def blank_scores(bot):
    """pp. 88, 214: without the maximum nobody knows whether a hit brings a Critical Wound."""
    n = sheet(Ti=None, Bl=None)
    text = (await refuse(bot, n, "wound damage", amount=50))["body"]
    assert "Fill in Tide, Bloom on the sheet first" in text and one(f"SELECT wounds FROM im_sheets WHERE character_id={n}") == 0
    text = await say(bot, n, "wound critical", 4, location="Drum")
    assert "Bloom is blank. The bot can’t tell whether this is Dying" in text, text


async def lowered_score(bot):
    """p. 214: a lower score or a typed counter can reach the maximum, pass it or bring Dying."""
    n = sheet(wounds=17)
    execute(f"INSERT INTO im_critical_wounds(character_id,location,severity,entry) VALUES ({n},'Drum',5,'wood-4')", [()]*2)
    menu = await press(bot, whole(await kit.command(bot, "sheet", sheet=n)), "Edit")
    text = (await fill(bot, menu, "Characteristics 1 · Spark", "", "52", "", "13", "61"))["body"]
    assert "17 Wounds are above the maximum of 13" in text and "Dying: 2 untreated" in text, text
    text = (await fill(bot, menu, "Characteristics 1 · Spark", "", "52", "", "", "61"))["body"]
    assert "Maximum Wounds unknown: Bloom blank" in text, text
    # With the maximum unknown, a refused Wounds edit names the storage cap and what the maximum needs.
    assert (await fill(bot, menu, "Wounds", "1000001"))["body"] == (
        "Enter 0–1000000 Wounds. The maximum needs Bloom. Nothing on this form was saved.")
    n = sheet()
    menu = await press(bot, whole(await kit.command(bot, "sheet", sheet=n)), "Edit")
    assert "At Maximum Wounds. The band takes a break." in (await fill(bot, menu, "Wounds", "19"))["body"]
    assert (await fill(bot, menu, "Wounds", "99"))["body"] == "Enter 0–19 Wounds. Nothing on this form was saved."


async def stale_section(bot):
    """An old message acts only on what it showed, and two presses are not two gains."""
    n = sheet()
    await say(bot, n, "condition add", name="Inky")
    row = condition_id(n, "Inky")
    old = await section(bot, n, "Conditions", row)
    await fill(bot, old, "Edit", "Puzzled", "Humming", "", "")
    for label in ("Gain again", "Remove"):
        text = (await press(bot, old, label))["body"]
        assert text.startswith("Something changed.") and f"▸ #{row} Puzzled (Humming)" in text, text
    print("Stale press", text, sep="\n")
    now = await section(bot, n, "Conditions", row)
    await asyncio.gather(press(bot, now, "Gain again"), press(bot, now, "Gain again"))
    assert one(f"SELECT grade FROM im_conditions WHERE condition_id={row}") == 2
    await say(bot, n, "wound critical", 4, location="Banner")
    row = last_wound(n)
    old = await section(bot, n, "Critical Wounds", row)
    await fill(bot, old, "Edit", "Drum", "5", "", "")
    assert "Loose Peg" in (await press(bot, old, "Mark treated"))["body"]
    assert one(f"SELECT treated FROM im_critical_wounds WHERE critical_id={row}") == 0


async def further_damage(bot):
    """pp. 359, 361: an untreated wound can say what any further Damage there does."""
    n = sheet()
    first = await say(bot, n, "wound critical", 4, location="Drum", add=8)
    note = "Another knock here ends the concert."
    w = last_wound(n)
    assert "Warped Frame (12)" in first and note in first and note in (await wounds_page(bot, n))["body"]
    text = await say(bot, n, "wound damage", amount=1, location="Drum")
    assert f"Drum already carries Critical Wound #{w} (Warped Frame), untreated. {note}" in text, text
    # No place given: the GM knows. Another place: nothing to say. At the maximum: no ordinary Severity.
    assert f"If this Damage struck Drum: Critical Wound #{w}" in await say(bot, n, "wound damage", amount=1)
    assert note not in await say(bot, n, "wound damage", amount=1, location="Spool")
    text = await say(bot, n, "wound damage", amount=40, location="Drum")
    assert note in text and "Severity rolled" not in text and last_wound(n) == w, text
    # A Critical Wound rolled there directly: the earlier wound's line, without "if this struck Drum".
    text = await say(bot, n, "wound critical", 1, location="Drum")
    assert f"Drum already carries Critical Wound #{w} (Warped Frame), untreated. If this came from Damage there: " \
           f"{note}" in text and "If this Damage struck" not in text, text
    await say(bot, n, "wound treat", critical=w)
    assert note not in await say(bot, n, "wound damage", 1, amount=1, location="Drum")


async def barred_healing(bot):
    """p. 356: a condition that pushed someone past the maximum changes, and can bar healing."""
    n = sheet(wounds=19)
    text = await say(bot, n, "condition add", name="Damp")
    assert text == "Hazel · Condition: Damp (Dewy)\nLasts until the sun is out. Ending it: Stand by a stove.", text
    text = await say(bot, n, "wound damage", 1, amount=1, location="Banner")
    assert "If Damp caused this: Nothing mends until the stove is lit." in text, text
    ask = await refuse(bot, n, "wound heal", amount=4)
    print("Barred healing", ask["body"], sep="\n")
    assert "with Damp (Dewy). If that is what pushed them there: Nothing mends until the stove is lit. Heal 4 anyway?" in ask["body"]
    await kit.press(bot, ask, "Confirm")
    assert one(f"SELECT wounds FROM im_sheets WHERE character_id={n}") == 15
    assert "15 → 14" in await say(bot, n, "wound heal", amount=1)  # below the maximum nothing bars it
    chosen = await section(bot, n, "Conditions", condition_id(n, "Damp"))
    assert "Ending it: Stand by a stove.\nNothing mends until the stove is lit." in chosen["body"], chosen["body"]


async def treatment(bot):
    """pp. 219, 356: treatment may end what a wound gave. The bot names what is still on the sheet."""
    n = sheet()
    await say(bot, n, "wound critical", 4, location="Banner", add=5)
    w = last_wound(n)
    await say(bot, n, "condition add", name="Homesick")
    text = await say(bot, n, "wound treat", critical=w)
    print("Treatment", text, sep="\n")
    assert text == (f"Hazel · Critical Wound #{w} (Banner · Burst Seam) treated.\n"
                    f"Still on the sheet: Damp (Soaked) [Critical Wound #{w}], Puzzled (Humming) [Critical Wound #{w}]. "
                    "Remove any that the treatment ended."), text
    chosen = await section(bot, n, "Critical Wounds", w)
    chosen = await press(bot, chosen, "Mark untreated")
    assert "Buttons everywhere.\nQuicker with an audience." in chosen["body"], chosen["body"]
    # From the page, as by command, the table sees the change.
    assert f"Critical Wound #{w} (Banner · Burst Seam) marked untreated" in chosen["posted"], chosen
    assert "Still on the sheet: Damp (Soaked)" in (await fill(bot, chosen, "Edit", "Banner", "9", "yes", ""))["body"]
    # Another untreated wound that also gives the condition: the bot says the treatment did not end it.
    execute(f"INSERT INTO im_critical_wounds(character_id,location,severity,entry) "
            f"SELECT character_id,location,severity,entry FROM im_critical_wounds WHERE critical_id={w}")
    other = last_wound(n)
    execute(f"UPDATE im_critical_wounds SET treated=0 WHERE critical_id={w}")
    execute(f"UPDATE im_conditions SET source='Critical Wound #{w}; Critical Wound #{other}' "
            f"WHERE character_id={n} AND name='Damp'")
    treated = await press(bot, await section(bot, n, "Critical Wounds", w), "Mark treated")
    assert f"Damp also comes from untreated Critical Wound #{other}: this treatment did not end it." \
        in treated["posted"], treated
    # A condition's Remove asks first, as a Critical Wound's does; the post says it is gone.
    ask = await press(bot, await section(bot, n, "Conditions", condition_id(n, "Homesick")), "Remove")
    assert ask["body"].startswith(f"Remove condition #{condition_id(n, 'Homesick')} Homesick?"), ask["body"]
    gone = await kit.press(bot, ask, "Confirm")
    assert "Condition removed: Homesick" in gone.sent[0].data["content"]
    assert "isn't on this sheet" in (await refuse(bot, n, "condition remove", name="Homesick"))["body"]


async def gained_again(bot):
    """p. 356: a condition lasts as its cause says, so a second gain keeps what is known of the first."""
    n = sheet()
    read = f"SELECT grade,source,until FROM im_conditions WHERE character_id={n} AND name='Inky'"
    await say(bot, n, "condition add", name="Inky", source="a leaky pen", until="sunrise")
    await say(bot, n, "condition add", name="Inky")
    assert kit.query(read) == [(2, "a leaky pen", "sunrise")]
    text = await say(bot, n, "wound critical", 4, location="Banner")
    w = last_wound(n)
    assert "Inky now has more than one duration: sunrise; the next bell. The GM decides which holds." in text, text
    assert kit.query(read) == [(2, f"a leaky pen; Critical Wound #{w}", "sunrise; the next bell")]
    assert "more than one" not in await say(bot, n, "wound critical", 4, location="Banner")


async def edited_entry(bot):
    """pp. 214–215, 358–361: a correction to another table row says what a fresh roll of it would."""
    n = sheet()
    execute(f"INSERT INTO im_critical_wounds(character_id,location,severity,entry,treated) VALUES ({n},'Drum',5,'wood-4',?)",
            [(0,)]*4 + [(1,)])
    w = last_wound(n)
    chosen = await section(bot, n, "Critical Wounds", w)
    chosen = await fill(bot, chosen, "Edit", "Drum", "5", "no", "")
    assert "Dying: 5 untreated" in chosen["body"], chosen["body"]
    chosen = await fill(bot, chosen, "Edit", "Banner", "9", "no", "")
    assert "Its conditions, to add if they apply: Damp (Soaked), Puzzled (Humming)" in chosen["body"]
    assert "Treatment: A needle" in chosen["body"]
    text = (await fill(bot, chosen, "Edit", "Banner", "12", "no", ""))["body"]
    fatal = "This entry is fatal. Only the patron can call an encore."
    assert "Last seen over the harbour.\n" + fatal in text and "No treatment needed" not in text, text
    assert f"Gone with the Wind (12) · {fatal}" in (await wounds_page(bot, n))["body"]


async def gained_page(bot):
    """A section is found by name, so a sheet that gains a page keeps its open screens."""
    n = sheet()
    await say(bot, n, "condition add", name="Inky")
    row = condition_id(n, "Inky")
    page = await section(bot, n, "Conditions", row)
    execute(f"INSERT INTO im_specialisations(character_id,skill,name,advances) VALUES ({n},'Whistling','Lilt',1)")
    assert f"▸ #{row} Inky (Blotted)" in (await press(bot, page, "Gain again"))["body"]
    form = await press(bot, page, "Edit")
    bot = await restart(bot)
    for it in (await click(bot, key(page, "View sheet")), await click(bot, bare(form.custom_id), modal=True)):
        assert f"▸ #{row} Inky (Blotted)" in whole(it)["body"], whole(it)["body"]
    return bot


async def posts_name_the_sheet(bot):
    n, twin = sheet("Juniper", wounds=5), sheet("Juniper")
    assert await say(bot, n, "wound heal", amount=22) == "Juniper (sheet #%d) heals 5 of 22 · Wounds 5 → 0 / 19" % n
    assert (await say(bot, twin, "condition add", name="Giddy")).startswith(f"Juniper (sheet #{twin}) · Condition: Giddy")
    assert (await say(bot, n, "wound critical", 4, location="Banner")).startswith(f"Juniper (sheet #{n}) · Severity")
    it = kit.message(bot)
    it.namespace = kit.SimpleNamespace(sheet=n)
    assert [c.value for c in await kit.commands._criticals(it, "smear")] == [last_wound(n)]
    # With no sheet chosen, every sheet's untreated wounds, named; treat finds the sheet from the number.
    it.namespace = kit.SimpleNamespace(sheet=None)
    across = await kit.commands._criticals(it, "Juniper")
    assert across and all("Juniper" in c.name for c in across), [c.name for c in across]
    treated = whole(await kit.command(bot, "wound treat", critical=last_wound(n)))
    assert f"Juniper (sheet #{n}) · Critical Wound #{last_wound(n)}" in treated["body"], treated


async def many_rows(bot):
    """Every row stays reachable, and the longest row number survives a restart."""
    n = sheet()
    execute(f"INSERT INTO im_critical_wounds(character_id,location,severity,entry) VALUES ({n},'Banner',4,'cloth-3')", [()]*250)
    page = await fill(bot, await section(bot, n, "Critical Wounds"), "Add a Critical Wound", "Drum", "1", "", "")
    assert f"▸ #{last_wound(n)} Drum" in page["body"] and "11/11" in page["body"]
    sequence, highest = one("SELECT seq FROM sqlite_sequence WHERE name='im_critical_wounds'"), 2**63 - 1
    execute(f"INSERT INTO im_critical_wounds(critical_id,character_id,location,severity,entry) "
            f"VALUES ({highest},{n},'Drum',1,'wood-1')")
    page = await section(bot, n, "Critical Wounds")
    select, = [item for item in page["view"].children if isinstance(item, discord.ui.Select)]
    bot = await restart(bot)
    it = kit.message(bot)
    it.type = discord.InteractionType.component
    it.data = dict(custom_id=stamped(bare(select.custom_id)), component_type=3, values=[str(highest)])
    bot.dispatch("interaction", it)
    await asyncio.gather(*recovery._TASKS)
    assert f"▸ #{highest} Drum" in whole(it)["body"]
    execute(f"DELETE FROM im_critical_wounds WHERE critical_id={highest}")
    execute(f"UPDATE sqlite_sequence SET seq={sequence} WHERE name='im_critical_wounds'")
    return bot


async def copied_sheet(bot):
    n = sheet()
    await say(bot, n, "wound critical", 4, location="Banner", add=5)
    await kit.command(bot, "sheet", sheet=n, name="Hazel’s twin")
    copy = one("SELECT max(character_id) FROM characters")
    assert copy != n and last_wound(copy) != last_wound(n)
    assert kit.query(f"SELECT DISTINCT source FROM im_conditions WHERE character_id={copy}") == [
        (f"Critical Wound #{last_wound(copy)}",)]


CHECKS = (play, earlier_overage, blank_scores, lowered_score, stale_section, further_damage, barred_healing,
          treatment, gained_again, edited_entry, gained_page, posts_name_the_sheet, many_rows, copied_sheet)


async def check(bot, part):
    """The checks in two halves, each in its own interpreter beside the others."""
    half = len(CHECKS) // 2
    for run in CHECKS[:half] if part == 0 else CHECKS[half:]:
        bot = await run(bot) or bot
    return bot
