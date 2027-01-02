"""Current controls, directly and after restart. Each untouched restart starts on its own database."""
from cases.eote_campaign import GM, cast, confirm, person
from cases.eote_table import enter, ready, scalar


def attempt(reach, key, owner, fresh, values, feed=()):
    async def play(g):
        posts = await reach(g)
        caption = key(g) if callable(key) else key
        other = "peer" if owner != "peer" else "hero"
        if values:
            form = (await g.option(posts, g.r.MENU, who=owner) if caption is None else
                    await g.press(posts, caption, who=owner))
            if not fresh:
                for user in (other, owner, owner):
                    await g.fill(form, *values, who=user, feed=feed)
            await g.restart(form, "form", who=owner, feed=feed, fields={f"#{i}": v for i, v in enumerate(values)})
        else:
            selected = None
            if caption is None:
                caption = g.r.MENU
                selected = posts.get(caption)[2].options[0].value
            if not fresh:
                for user in (other, owner, owner):
                    await g.press(posts, caption, who=user, value=selected, feed=feed)
            if selected is None:
                await g.restart(posts, caption, who=owner, feed=feed)
            else:
                await g.restart()
                await g.dead(posts, caption, owner, True, value=selected)
    play.__doc__ = "Restart on an untouched copy." if fresh else "Wrong user, owner, repeat and restart."
    return play


def then(reach, key, owner="hero"):
    async def draw(g):
        posts = await reach(g)
        if key is None:
            return await g.option(posts, g.r.MENU, who=owner)
        return await g.press(posts, key, who=owner)
    return draw


async def draft(g):
    return await g.cmd("sheet", name="Pip")


def listed_draft(g):
    number = scalar(g, "SELECT character_id FROM characters WHERE name='Pip'")
    return f"#{number} Pip · draft"


async def listing(g):
    await draft(g)
    await enter(g, name="Leaf")
    page = await g.cmd("sheet")
    finished = scalar(g, "SELECT character_id FROM characters WHERE name='Leaf'")
    assert page.has(listed_draft(g))
    assert page.has(f"#{finished} Leaf") and not page.has(f"#{finished} Leaf · draft")
    return page


async def help_card(g):
    return await g.cmd("help")


async def public(g):
    return await g.cmd("test", subject="Sky", pool="1 Mint")


async def session(g):
    await cast(g)
    return await g.cmd("gm session", who=GM)


async def correction(g):
    await g.cmd("campaign create", name="Pool", who=GM)
    return await g.cmd("destiny set", light=1, dark=2, reason="Sky", who=GM)


async def adjust(g):
    n = await cast(g)
    return await g.cmd("cast adjust", sheet=n, field="strain", amount=2, reason="Rain", who=GM)


async def log(g):
    n = await cast(g)
    await confirm(g, "cast adjust", sheet=n, field="strain", amount=2, reason="Rain")
    return await g.cmd("sheet", sheet=n)


async def secret(g):
    await g.cmd("campaign create", name="Bay", who=GM)
    return await confirm(g, "gm test", subject="Spark", pool="1 Mint")


async def repost(g):
    post = await secret(g)
    await g.press(post, "Reveal", who=GM)
    return await g.press(post, "Reveal", who=GM)


async def leave(g):
    await cast(g)
    return await g.cmd("campaign leave")


async def remove(g):
    await cast(g)
    return await g.cmd("gm remove", who=GM, player=person(g))


async def end(g):
    await g.cmd("campaign create", name="Grove", who=GM)
    return await g.cmd("gm end", who=GM)


async def panel(g):
    await enter(g)
    await g.cmd("campaign create", name="Grove", who=GM)
    await g.cmd("campaign join", sheet=str(scalar(g, "SELECT character_id FROM characters")))
    return await g.cmd("gm panel", who=GM)


async def resume(g):
    denial = await then(then(panel, None, GM), "Deny", GM)(g)
    return await g.restart(denial, "Confirm", who=GM)


def register(add):
    def control(name, reach, key, owner="hero", values=None):
        for fresh in (False, True):
            add(name + (".fresh" if fresh else ".used"), attempt(reach, key, owner, fresh, values))

    editor = then(draft, "Edit")
    from cases._warnings import box_copies, box_retry, old_boxes
    from functools import partial
    add("copies", box_copies, editor, "Characteristics", "Root: 2", "Drift: 3", "Root: 6")
    add("old_boxes", old_boxes, editor, (("first", "Characteristics"), ("second", "Characteristics")))
    control("retry", partial(box_retry, editor=editor, caption="Characteristics", text="Root: 2\nDrift: 7",
                             allowed="1 to 6"), "Edit again")
    skills = then(draft, "Skills")
    picker = then(skills, "Choose skill")
    card = then(picker, None)
    taken = then(card, "Take")
    selected = then(taken, None)
    first = then(help_card, None)
    review = then(panel, None, GM)
    control("listing", draft, "Your sheets")
    control("listed", listing, listed_draft)
    control("details", editor, "View sheet")
    control("editor", draft, "Edit")
    control("delete", draft, "Delete")
    control("finish", ready, "Finish")
    control("skills", draft, "Skills")
    control("sheet", skills, "View sheet")
    control("skill", skills, "Choose skill")
    control("pick", picker, None)
    control("next", picker, "Next")
    control("previous", then(picker, "Next"), "Previous")
    control("search", picker, "Search")
    control("search.form", picker, "Search", values=("kite",))
    async def searched(g):
        return await g.fill(await g.press(await picker(g), "Search"), "kite")

    control("clear", searched, "Clear search")
    control("cancel", picker, "Cancel")
    control("take", card, "Take")
    control("back", card, "Back to the list")
    control("return", card, "Cancel")
    control("select", taken, None)
    control("remove", selected, "Remove skill")
    control("signed", log, "Signed changes")
    control("signed.view", then(log, "Signed changes"), "View sheet")
    for name, reach, title, answers in (
            ("name", editor, "Details", ("Bud", "Moth", "Weaver", "", "")),
            ("scores", editor, "Characteristics", ("Root: 1\nDrift: 1\nGlimmer: 2\nEcho: 2\nMist: 1\nBloom: 3",)),
            ("tracks", editor, "Wounds and strain", ("7", "0", "6", "2")),
            ("defence", editor, "Soak and defence", ("0", "1", "2")),
            ("skill", selected, "Edit", ("1", "1"))):
        control("edit." + name, reach, title)
        control("submit." + name, reach, title, values=answers)
    control("help", help_card, None)
    control("help.next", first, "Next")
    control("help.previous", then(first, "Next"), "Previous")
    control("help.back", first, "Back to the start")
    for name, reach, owner in (("delete", then(draft, "Delete"), "hero"), ("finish", then(ready, "Finish"), "hero"),
                               ("test", public, "hero"), ("session", session, GM), ("counts", correction, GM),
                               ("adjust", adjust, GM), ("leave", leave, "hero"), ("remove", remove, GM),
                               ("end", end, GM), ("denial", then(review, "Deny", GM), GM)):
        for key in ("Confirm", "Cancel"):
            control(name + "." + key.lower(), reach, key, owner)
    control("reveal", secret, "Reveal", GM)
    control("repost", repost, "Post again", GM)
    control("review", panel, None, GM)
    for key in ("Back", "Approve", "Deny"):
        control("review." + key.lower(), review, key, GM)
    control("resume", resume, "Resume", GM)
