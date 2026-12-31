import re


async def players(g):
    await g.cmd("help")
    await g.cmd("help", who="peer")
    g.at(g.r.rs.LOUNGE)
    await g.cmd("help", who="third")


async def keepers(g):
    await g.cmd("help", who=g.r.K)
    await g.cmd("help", who=g.r.A)
    g.at(g.r.rs.LOUNGE)
    await g.cmd("help", who=g.r.K)


async def both(g):
    await g.cmd("language", g.r.play.choice("both"), who=g.r.K)
    await g.cmd("help", who=g.r.K)
    await g.cmd("language", g.r.play.choice("both"))
    await g.cmd("help")
    await g.cmd("language", g.r.play.choice("both"), who=g.r.A)
    await g.cmd("help", who=g.r.A)


NEWCOMER = 777000000000000777   # a person with no investigator and no campaign


async def starts(g):
    """Each situation's starting card: playing here, the Keeper and the assistant, finished but not in this place's
    campaign, a Keeper and a finished investigator where no campaign plays, nobody yet, and a draft."""
    r = g.r
    for who in ("hero", "peer", "third", r.K, r.A):
        await g.cmd("help", who=who)
    g.at(r.rs.TABLE if g.standard else r.rs.LAMP_CH)    # the other table's campaign: finished, not in it
    await g.cmd("help")
    g.at(r.rs.LOUNGE)
    for who in (r.K, "hero", NEWCOMER):
        await g.cmd("help", who=who)
    form = await g.cmd("character create", r.play.choice("coc7e"), who=NEWCOMER)
    await g.submit(form, who=NEWCOMER, **r.BIO)
    await g.cmd("help", who=NEWCOMER)


async def _follow_draft(g, who, name, number):
    await g.cmd("help", who=who)
    card = g.line["messages"][0]["embeds"][0]["description"]
    (command, investigator), = re.findall(r"`/([^`]+?) investigator:(\d+)`", card)
    assert name in card and investigator == str(number), card
    return await g.cmd(command, investigator=investigator, who=who)


async def drafts(g):
    """Follow the starting card and the extra line while playing someone else, before and after Roll."""
    r = g.r
    g.at(r.rs.LOUNGE)
    for name in ("First", "Second"):
        form = await g.cmd("character create", r.play.choice("coc7e"), "none", who=NEWCOMER)
        await g.submit(form, who=NEWCOMER, name_input=name)
    for who, name in ((NEWCOMER, "Second"), ("hero", "Spare")):
        if who == "hero":
            form = await g.cmd("character create", r.play.choice("coc7e"), "none")
            await g.submit(form, name_input=name)
            g.at(r.rs.TABLE)
        number, = g.db.execute("SELECT investigator_id FROM investigators WHERE name=?", (name,)).fetchone()
        editor = await _follow_draft(g, who, name, number)
        view, _, roll = editor.get("characteristics_button")
        assert view.viewer.character == number and not roll.disabled
        await g.press(await r.characteristics(g, editor, who), "roll_button", who, feed=r.ROLLS)
        editor = await _follow_draft(g, who, name, number)
        occupation = await g.press(editor, "creation_button", who)
        view, _, search = occupation.get("search_button")
        assert view.investigator_id == number and not search.disabled


def _index(posts, topic):
    return [option.value for option in posts.get("menu")[2].options].index(topic)


async def topics(g):
    """A topic opened from the menu, paged both ways, Back to the start; presses on an expired panel and after a
    restart draw the page their id names; a player pressing a Keeper page's id gets the starting card."""
    k = g.r.K
    start = await g.cmd("help", who=k)
    keeper = await g.option(start, "menu", _index(start, "keeper"), who=k)
    second = await g.press(keeper, "next_button", k)
    await g.press(second, "previous_button", k)
    back = await g.press(second, "back_button", k)
    rolling = await g.option(back, "menu", _index(back, "rolling"), who=k)
    await g.dead(rolling, "next_button", k, False)
    await g.restart()
    await g.dead(second, "next_button", k, True)
    await g.dead(back, "menu", k, True, value="wrong")
    await g.dead(second, "next_button", "hero", True)


def register(add):
    for zh in (False, True):
        lang = "zh" if zh else "en"
        add(f"players.{lang}", players, zh=zh)
        add(f"keepers.{lang}", keepers, zh=zh)
    add("both", both)
    add("drafts", drafts)
    add("starts.pulp", starts)
    add("starts.std", starts, std=True)
    add("starts.zh", starts, zh=True)
    add("topics", topics)
    add("topics.zh", topics, zh=True)
