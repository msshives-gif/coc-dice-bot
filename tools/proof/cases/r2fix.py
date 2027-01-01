"""Attack selection, opposed results and investigator creation after rehearsal."""


def seen(g):
    return str(g.line["messages"])


async def hits(g):
    r = g.r
    g.talent("heavy_hitter")
    knife = await g.check("Brawl", 4, opposed=True, weapon="Kitchen knife")
    await g.check("Brawl", 8, weapon="Club")
    assert "Roll #2" in seen(g) and "roll number on the confirmation matches this roll" in seen(g)
    form = await g.press(knife, "against_button", "peer")
    await g.submit(form, "peer", r.dice(42), subject="Dodge", dice="0")
    assert "Roll #1" in seen(g) and "cannot select this hit" in seen(g)
    assert "talent:heavy_hitter" not in seen(g)
    await g.cmd("pulp talent_luck", "heavy_hitter")
    assert "For roll #2" in seen(g) and "Confirm" in seen(g)


async def switch(g):
    r = g.r
    post = await r.opposed(g, "Brawl", 34, "45", 4, r.K, weapon="Club")
    await g.press(post, "~The other side attacked", r.K)
    assert "judged again" not in seen(g) and "See the result below" in seen(g)


async def basic(g):
    r = g.r
    g.at(810000000000000003)
    await g.autocomplete("character create", "campaign", "#")
    assert "Masks" in seen(g) and "No campaign" not in seen(g)
    page = await r.numbers(g, await g.submit(await g.cmd("character create", r.play.choice("pulp"), "none"), **r.BIO), "manual")
    confirm = await g.press(page, "finish_button")
    assert "HP 24/24" in seen(g) and "1 = " not in seen(g) and "Low Pulp HP" not in seen(g)
    assert "Talents at creation: 2" in seen(g)
    done = await g.press(confirm, 0)
    assert done.get("select_button")[2].style.value == 2


async def invitations(g):
    r = g.r
    # Several invitations do not imply consent to join either one.
    for n, title in enumerate(("Maps", "Cards")):
        g.at(810000000000000004 + n)
        await g.cmd("campaign create", title, True, r.play.choice("pulp"), who=r.K)
        await g.keep("invite", {"user": g.uid("hero")})
    g.at(810000000000000006)
    form = await g.cmd("character create", r.play.choice("pulp"), "none")
    page = await r.numbers(g, await g.submit(form, **r.BIO), "manual")
    done = await g.press(await g.press(page, "finish_button"), 0)
    assert "/campaign join" in seen(g) and done.get("select_button")[2].style.value == 2
    assert not any((c.get("label") or "").startswith("Join ") for m in g.line["messages"] for c in m.get("controls", ()))


def register(add):
    for case in (hits, switch, basic):
        add(case.__name__, case)
    add("invitations", invitations)
