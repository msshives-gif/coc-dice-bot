"""Wounds, Critical Wounds and conditions at the table. im_screens.py runs these in its own interpreter.

Each check makes its own sheet. Its values come from the invented fixture, its rules from the pages named.
"""
import __main__ as kit
import asyncio
import json
import sqlite3
from types import SimpleNamespace

import discord

from engine.discord import recovery, sheets, sheet_viewer
from engine.discord.controls import bare, stamped
from engine.storage.connection import get_conn
from fakes import set_input, source_message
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
    await sheets.show(it, n, key=key, place=sheet_viewer.Place("wounds", section))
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
    assert "Choose a listed hit location." in nowhere and "> Location · Nowhere" in nowhere, nowhere
    typed = await fill(bot, wounds, "Add a Critical Wound", "lantern", "4", "yes", "by hand")
    assert "Its conditions, to add if they apply: Inky (Speckled)" in typed["body"], typed["body"]
    assert f"▸ #{last_wound(n)} Lantern · Inky Smear (4) · Treated · by hand" in typed["body"]
    prompt = await press(bot, typed, "Remove")
    assert prompt["body"].endswith("(Inky Smear)? Its conditions stay on the sheet.")
    confirmed = await kit.press(bot, prompt, "Confirm")
    kind, _, done = confirmed.response.calls[0]
    # One private screen: the question becomes the outcome above the section as it is now; the table sees the post.
    assert kind == "edit_message" and done["content"].startswith("Hazel · Removed Critical Wound"), done
    assert "**Critical Wounds**" in done["content"] and done["view"] and not confirmed.followup.calls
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
        assert again["body"].startswith("This screen timed out or the bot restarted. Nothing was saved by this press.\nPlease start again.\n"), again["body"]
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
    text = (await fill(bot, menu, "Characteristics", "Tide: 52\nBloom: 13\nFlint: 61"))["body"]
    assert "17 Wounds are above the maximum of 13" in text and "Dying: 2 untreated" in text, text
    text = (await fill(bot, menu, "Characteristics", "Tide: 52\nBloom: \nFlint: 61"))["body"]
    assert "Maximum Wounds unknown: Bloom blank" in text, text
    # With the maximum unknown, a refused Wounds edit names the storage cap and what the maximum needs.
    high = (await fill(bot, menu, "Wounds", "1000001"))["body"]
    assert "Enter 0–1000000 Wounds. The maximum needs Bloom." in high and "> Wounds · 1000001" in high, high
    n = sheet()
    menu = await press(bot, whole(await kit.command(bot, "sheet", sheet=n)), "Edit")
    assert "At Maximum Wounds. The band takes a break." in (await fill(bot, menu, "Wounds", "19"))["body"]
    high = (await fill(bot, menu, "Wounds", "99"))["body"]
    assert "Enter 0–19 Wounds." in high and "> Wounds · 99" in high, high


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


def _refused(failure):
    async def refuse(*args, **kwargs):
        raise failure
    return refuse


def _http(status):
    return discord.HTTPException(SimpleNamespace(status=status, reason="refused"), "refused")


def _pressing(bot, question=None, index=0):
    """A press on a private message, typed as Discord delivers it."""
    it = kit.message(bot)
    it.message = SimpleNamespace(flags=SimpleNamespace(ephemeral=True))
    it.type = discord.InteractionType.component
    if question:
        source_message(it, question["view"], index)
    return it


async def _remove_prompt(bot, n, note="by hand"):
    """A row's Remove pressed on its section: the section becomes the question."""
    wounds = await section(bot, n, "Critical Wounds")
    typed = await fill(bot, wounds, "Add a Critical Wound", "lantern", "4", "yes", note)
    it = _pressing(bot)
    await kit.button(typed["view"], "Remove").callback(it)
    assert it.response.calls[0][0] == "edit_message", it.response.calls
    return whole(it)


def _wounds(n):
    return kit.query(f"SELECT critical_id FROM im_critical_wounds WHERE character_id={n}")


async def posted_once(bot):
    """A confirmed removal the table is told about is posted exactly once, whatever Discord does with the presser's
    private answer (the edit and the new message refused, or timed out); pressing it again posts nothing more."""
    for failure in (_http(404), _http(503), TimeoutError()):
        n = sheet()
        prompt = await _remove_prompt(bot, n)
        it = _pressing(bot, prompt)
        it.response.edit_message = it.response.send_message = it.followup.send = _refused(failure)
        await kit.button(prompt["view"], "Confirm").callback(it)
        assert not _wounds(n), failure
        assert len(it.sent) == 1 and it.sent[0].data["content"].startswith("Hazel · Removed Critical Wound"), failure
        again = _pressing(bot, prompt)
        await kit.button(prompt["view"], "Confirm").callback(again)
        assert not again.sent and again.response.calls[0][0] == "send_message", failure


async def replaced_question(bot):
    """The terms change under a Confirm whose in-place edit Discord refuses, so the new question comes anew: the old
    question is closed as replaced, and neither of its buttons claims anything else afterwards."""
    n = sheet()
    prompt = await _remove_prompt(bot, n)
    await say(bot, n, "condition add", name="Puzzled")
    it = _pressing(bot, prompt)
    it.response.edit_message = _refused(_http(404))
    await kit.button(prompt["view"], "Confirm").callback(it)
    (kind, args, data), = it.response.calls       # the edit refused: the new question came as a new message
    assert kind == "send_message" and args[0].startswith("Something changed. Check the new details.\n"), args
    await kit.button(data["view"], "Confirm").callback(_pressing(bot, data))
    assert not _wounds(n)
    for label in ("Cancel", "Confirm"):
        old = _pressing(bot, prompt)
        await kit.button(prompt["view"], label).callback(old)
        kind, args, data = old.response.calls[0]
        assert kind == "send_message" and data["ephemeral"] and args[0] == (
            "This question was replaced by a newer one. Answer that one instead. If you don't see it, start again."), (
            label, old.response.calls)


async def ends_with_a_screen(bot):
    """A removal asked in place of its section: past its deadline its Confirm says so with the section as it is now;
    a late Confirm after a Cancel answers privately, leaving the restored section; a Cancel whose edits Discord
    refuses still brings the section, anew."""
    n = sheet()
    prompt = await _remove_prompt(bot, n)
    from engine.table import actions
    clock = actions.run.__kwdefaults__["clock"]
    actions.run.__kwdefaults__["clock"] = lambda: clock() + 1900       # 31 minutes and more on
    try:
        late = _pressing(bot, prompt)
        await kit.button(prompt["view"], "Confirm").callback(late)
    finally:
        actions.run.__kwdefaults__["clock"] = clock
    kind, _, data = late.response.calls[0]
    assert kind == "edit_message" and data["content"].startswith("This has expired.") and data["view"], data
    assert "**Critical Wounds**" in data["content"] and _wounds(n)
    old = prompt
    prompt = await _remove_prompt(bot, n, "second")
    again = _pressing(bot, old)
    await kit.button(old["view"], "Confirm").callback(again)
    (kind, args, data), = again.response.calls
    assert kind == "send_message" and data["ephemeral"] and not data.get("view")
    assert args[0] == "This has expired. Please start again." and _wounds(n)
    cancel = _pressing(bot, prompt, 1)
    await kit.button(prompt["view"], "Cancel").callback(cancel)
    assert cancel.response.calls[0][0] == "edit_message" and cancel.response.calls[0][2]["view"]
    for label in ("Confirm", "Cancel"):
        again = _pressing(bot, prompt)
        await kit.button(prompt["view"], label).callback(again)
        assert [c[0] for c in again.response.calls] == ["send_message"], again.response.calls
    prompt = await _remove_prompt(bot, n, "third")
    refused = _pressing(bot, prompt, 1)
    refused.response.edit_message = refused.followup.send = _refused(_http(503))
    await kit.button(prompt["view"], "Cancel").callback(refused)
    kind, args, data = refused.response.calls[-1]
    assert kind == "send_message" and "Cancelled." in args[0] and "**Critical Wounds**" in args[0] and data["view"]


async def swept_question(bot):
    """A question closed as past its deadline when a later question is asked in the channel (the sweep), then pressed
    after a restart. Neither button can replace a later screen or write a receipt."""
    n = sheet()
    prompt = await _remove_prompt(bot, n)
    execute("UPDATE question_records SET snapshot=json_set(snapshot,'$.until',1) WHERE kind='confirm' AND status='open'")
    await _remove_prompt(bot, sheet("Other"))          # remember() sweeps the earlier question
    assert kit.query("SELECT status, answer FROM question_records WHERE kind='confirm' "
                     f"AND json_extract(snapshot, '$.terms.character')={n}") == [("stale", "expired")]
    bot = await restart(bot)
    receipts = one("SELECT count(*) FROM receipts")
    for label in ("Confirm", "Cancel"):
        it = await click(bot, key(prompt, label))
        (kind, args, data), = it.response.calls
        assert kind == "send_message" and data["ephemeral"] and data.get("view") is None
        assert args[0] == "This has expired. Please start again."
    assert _wounds(n) and one("SELECT count(*) FROM receipts") == receipts
    return bot


async def cancel_after_refusal(bot):
    """The old pair survived a failed edit. Recover its Cancel against a stored refusal."""
    from engine.table import prompts
    from engine.table.confirmation import Button

    for why, expected in (("unavailable", "This is no longer available."),
                          ("expired", "This has expired. Please start again.")):
        n = sheet()
        prompt = await _remove_prompt(bot, n)
        code = key(prompt, "Confirm")
        prompts.retire(kit.DB, Button.decode(code), str(A))
        outcome = json.dumps(dict(status="refused", why=why, close_question=None))
        execute("INSERT INTO receipts(request,outcome,created_at,confirmation) VALUES (?,?,1,?)",
                [("refused-" + why, outcome, code)])
        bot = await restart(bot)
        answer = whole(await click(bot, key(prompt, "Cancel")))
        assert answer["private"] and answer["body"] == expected and _wounds(n), answer
    return bot


async def unstored_question(bot):
    """Both live dispatch and recovery need the open question, even for an input-free Finish or Delete."""
    n = sheet()
    execute(f"UPDATE im_sheets SET finished=0 WHERE character_id={n}")
    page = whole(await kit.command(bot, "sheet", sheet=n))
    finish = await press(bot, page, "Finish")
    delete = await press(bot, page, "Delete")
    async def live(prompt):
        view = prompt["view"]
        item = kit.button(view, "Confirm")
        callback = item.callback
        completed = asyncio.Event()

        async def answer(it):
            try:
                await callback(it)
            finally:
                completed.set()

        item.callback = answer
        it = _pressing(bot, prompt)
        it.message.id, it.message.interaction_metadata, it.message.interaction = 478, None, None
        it.data = dict(custom_id=item.custom_id, component_type=2)
        bot._connection._view_store.add_view(view, 478)
        try:
            recovery.dispatch_control(bot, it, gateway=True)
            await asyncio.wait_for(completed.wait(), 5)
        finally:
            item.callback = callback
            bot._connection._view_store.remove_view(view)
        assert "no longer available" in whole(it)["body"], it.response.calls

    receipts = one("SELECT count(*) FROM receipts")
    execute("DELETE FROM question_records WHERE kind='confirm'")
    for prompt in (finish, delete):
        await live(prompt)
    inconsistent = await press(bot, page, "Finish")
    execute("UPDATE question_records SET snapshot=json_set(snapshot,'$.until',1) WHERE kind='confirm'")
    await live(inconsistent)
    retired = await press(bot, page, "Delete")
    execute("UPDATE question_records SET status='stale' WHERE kind='confirm'")
    await live(retired)
    assert one("SELECT count(*) FROM receipts") == receipts
    bot = await restart(bot)
    for prompt in (finish, delete):
        answer = whole(await click(bot, key(prompt, "Confirm")))
        assert answer["body"] == "This screen timed out or the bot restarted. Nothing was saved by this press.\nPlease start again.", answer
    assert one(f"SELECT finished FROM im_sheets WHERE character_id={n}") == 0 and one(
        f"SELECT count(*) FROM characters WHERE character_id={n}") == 1
    return bot


async def settled_with_receipt(bot):
    """The question a Confirm answers ends in the runner's own transaction: if that fails, nothing was saved, so
    the error's advice to try again (the view's on_error) is true."""
    from engine.storage import questions
    n = sheet()
    prompt = await _remove_prompt(bot, n)
    real = questions.finish

    def failing(*args, **kwargs):
        raise sqlite3.OperationalError("disk I/O error")
    questions.finish = failing
    it = _pressing(bot, prompt)
    try:
        await kit.button(prompt["view"], "Confirm").callback(it)
    except sqlite3.OperationalError:
        pass
    else:
        raise AssertionError("the failed close should reach the view's on_error")
    finally:
        questions.finish = real
    assert _wounds(n) and not it.sent and not it.response.calls


async def roll_copy(bot):
    """A Burn asked from the private copy of a roll replaces that copy; Cancel brings the copy back; Confirm turns it
    into the result: one private message, the public post redrawn."""
    kit.roll(8, 6)
    roll = kit.post(await kit.command(bot, "test", sheet=sheet(), subject="Chiming"))
    number = one(f"SELECT about_id FROM posts WHERE about_kind='test' AND message_id='{roll.id}'")
    copy = reply(await kit.command(bot, "rolls", number=number))
    for label in ("Cancel", "Confirm"):
        form = await kit.press(bot, copy, "Burn 1 Fate · choose 1–100")
        modal, = (args[0] for kind, args, _ in form.response.calls if kind == "send_modal")
        it = _pressing(bot)
        it.type = discord.InteractionType.modal_submit
        set_input(modal.children[0].component, "7")
        await modal.on_submit(it)
        kind, _, data = it.response.calls[0]
        assert kind == "edit_message" and data["content"].startswith("Burn one Fate to use 7?") and data["embed"] is None
        answer = _pressing(bot, data, int(label == "Cancel"))
        await kit.button(data["view"], label).callback(answer)
        kind, _, data = answer.response.calls[0]
        assert kind == "edit_message" and data.get("embed") is not None and not answer.followup.calls, data
        assert ("Cancelled." if label == "Cancel" else f"Roll #{number}") in data["content"], data
    assert "Chosen 07" in kit.body(roll.data)


CHECKS = (play, earlier_overage, blank_scores, lowered_score, stale_section, further_damage, barred_healing,
          treatment, gained_again, edited_entry, gained_page, posts_name_the_sheet, many_rows, copied_sheet)
# The one confirmation's edges (update 10's fix run), after the second half.
CONFIRMS = (posted_once, replaced_question, ends_with_a_screen, swept_question, unstored_question, settled_with_receipt,
            cancel_after_refusal, roll_copy)


async def check(bot, part):
    """The checks in two halves, each in its own interpreter beside the others."""
    half = len(CHECKS) // 2
    for run in CHECKS[:half] if part == 0 else CHECKS[half:] + CONFIRMS:
        bot = await run(bot) or bot
    return bot
