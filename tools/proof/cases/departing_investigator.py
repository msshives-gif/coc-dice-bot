"""Departures name outstanding decisions, with one confirmation for the current terms."""
from cases.pending_answers import Answer, combat, member, membership, rolls, sanity


def visible(g, private=None):
    return "\n".join(str(m) for m in g.line["messages"] if private is None or m.get("private") == private)


def announced(g, word):
    posts = [m for m in g.line["messages"] if not m.get("private") and word in str(m)]
    assert len(posts) == 1 and posts[0]["mentions"] == {"parse": []}, g.line["messages"]


async def application(g):
    old = await membership(g, "join")
    prompt = await g.cmd("character archive", g.name["hero"])
    assert "Request to join Masks" in visible(g), visible(g)
    await g.press(prompt, "~Confirm")
    announced(g, "withdrew")
    assert "Withdrew the request to join Masks" in visible(g, True)
    await old.send(g, old.who)
    assert "withdrawn when the sheet was archived" in visible(g, True), visible(g)
    await g.keep("panel")
    assert not g.db.execute("SELECT 1 FROM campaign_people WHERE status='requested'").fetchone()


async def archived(g):
    await g.cmd("character copy", g.name["hero"], "Pine")
    await g.cmd("character archive", "Pine")
    await g.press(await g.cmd("character delete", "Pine"), "~Confirm")
    assert not g.db.execute("SELECT 1 FROM investigators WHERE name='Pine'").fetchone()


async def cost(g):
    await rolls(g, "psychic")
    await g.leave()
    assert "unpaid CON cost" in visible(g, False), visible(g)
    prompt = await g.cmd("character archive", g.name["hero"])
    assert "unpaid CON cost" in visible(g) and "Held until" in visible(g), visible(g)
    await g.press(prompt, "~Confirm")
    number, = g.db.execute("SELECT coalesce(shown_id, test_id) FROM tests JOIN coc_psychic_costs "
                           "ON test_id=roll_id WHERE json_extract(psychic_cost_json,'$.con')='pending'").fetchone()
    prompt = await g.cmd("character delete", g.name["hero"])
    assert "unpaid CON cost" in visible(g, True) and "by hand" in visible(g, True), visible(g)
    await g.press(prompt, "~Confirm")
    announced(g, "unpaid CON cost")
    assert "Keeper, resolve them by hand" in visible(g, False), visible(g)
    assert g.db.execute("SELECT 1 FROM coc_psychic_costs WHERE json_extract(psychic_cost_json,'$.con')='abandoned'").fetchone()
    for who in ("hero", g.r.K):
        await g.cmd("rolls", roll=number, who=who)
        detail = visible(g, True)
        assert "6 magic points" in detail and "Unpaid" in detail, detail
        assert "sheet was deleted" in detail and "Keeper, settle the cost by hand" in detail, detail
        assert "Roll CON" not in detail and "Pay the cost" not in detail, detail


async def held(g, action):
    injury = await combat(g, "apply.injury")
    if action == "end":
        prior = await membership(g, "campaign.end")
    loss = await sanity(g, "loss")
    if action == "end":
        prompt = Answer(await prior.send(g, prior.who), "confirm_button", prior.who)
    else:
        prompt = await membership(g, "campaign." + action)
    assert "apply the injury" in visible(g) and "enter Sanity loss" in visible(g), visible(g)
    await prompt.send(g, prompt.who)
    post = visible(g, False)
    assert "apply the injury" in post and "enter Sanity loss" in post, visible(g)
    if action == "leave":
        assert "Held until Ada returns" in visible(g, True)
    if action != "end":
        await g.keep("panel")
        assert "apply the injury" not in visible(g) and "enter Sanity loss" not in visible(g)
    for old in (injury, loss):
        await old.send(g, old.who)
        assert visible(g, True) and not visible(g, False), visible(g)
    if action == "leave":
        await g.keep("invite", member(g))
        await g.cmd("campaign join", g.name["hero"])
        await g.keep("panel")
        assert "apply the injury" in visible(g), visible(g)


async def retiring(g, opened):
    await combat(g, "injury" if opened else "apply.injury")
    if opened:
        await sanity(g, "loss")
    else:
        await g.check("SAN", 89)
    expected = "resist the injury" if opened else "apply the injury"
    await g.leave()
    assert "involuntary action" in visible(g, False) and expected in visible(g, False), visible(g)
    prompt = await g.cmd("character archive", g.name["hero"])
    assert "Held until" in visible(g) and "involuntary action" in visible(g) and expected in visible(g), visible(g)
    await g.press(prompt, "~Confirm")
    kinds = ("apply.injury", "injury", "loss")
    sql = "SELECT count(*) FROM questions WHERE kind IN (?,?,?) AND "
    assert g.db.execute(sql + "status='open'", kinds).fetchone()[0] == (2 if opened else 1)
    prompt = await g.cmd("character delete", g.name["hero"])
    assert "involuntary action" in visible(g) and expected in visible(g), visible(g)
    await g.press(prompt, "~Confirm")
    announced(g, "resolve them by hand")
    assert expected in visible(g, False) and "involuntary action" in visible(g, False)
    assert g.db.execute(sql + "status='stale' AND answer='deleted'", kinds).fetchone()[0] == (2 if opened else 1)


async def party(g):
    old = await sanity(g, "party")
    await g.live_press(await g.keep("remove", member(g)), "confirm_button", who=g.r.K)
    assert "Left · **Ada**" in visible(g, False), visible(g)
    assert g.db.execute("SELECT answer FROM questions WHERE kind='party' ORDER BY question_id").fetchone()[0] == "party.left"
    await g.cmd("character archive", g.name["hero"])
    await g.restart()
    await g.live_press(await g.cmd("campaign leave", who="peer"), "confirm_button", who="peer")
    assert "Left ·" in visible(g, False) and g.name["peer"] in visible(g, False), visible(g)
    recovered = await g.dead(old.posts, old.key, "third", True, components=True)
    await g.live_press(recovered, "~Roll", who="third", feed=g.r.dice(35))
    assert "Everyone still playing has rolled" in visible(g, False) and "Left ·" in visible(g, False), visible(g)
    edits = [m for m in g.line["messages"] if m["kind"] == "edit" and not m["private"]]
    assert len(edits) == 1 and not edits[0]["controls"] and "Rolled: **Cy**" in edits[0]["content"]
    assert "Waiting for" not in visible(g, False)
    await g.cmd("character restore", g.name["hero"])
    await g.keep("invite", member(g))
    await g.cmd("campaign join", g.name["hero"])
    assert not g.db.execute("SELECT 1 FROM questions WHERE kind='party' AND status='open'").fetchone()
    await g.dead(old.posts, old.key, "hero", True, components=True)
    assert "no open choice" in visible(g, True), visible(g)


async def live(g, name):
    await g.press(await g.keep("party", name), "all_button", g.r.K)
    await g.live_press(await g.cmd("campaign leave"), "confirm_button")
    assert "Left · **Ada**" in visible(g, False), visible(g)
    assert "Waiting for" in visible(g, False)
    await g.keep("invite", member(g))
    await g.cmd("campaign join", g.name["hero"])
    await g.live_press(await g.cmd("campaign leave", who="peer"), "confirm_button", who="peer")
    assert "Left · **Ada**" in visible(g, False) and "Waiting for" in visible(g, False), visible(g)


async def award(g):
    k = g.r.K
    panel = await g.keep("party", "Luck")
    await g.submit(await g.press(panel, "award_button", k), k, award="1D6")
    old = await g.press(panel, "all_button", k)
    await g.live_press(await g.cmd("campaign leave"), "confirm_button")
    assert "Left · **Ada**" in visible(g, False)
    await g.restart()
    recovered = await g.dead(old, "roll_button", "third", True, components=True)
    await g.live_press(recovered, "~Roll", who="third", feed=(3,))
    assert "Left · **Ada**" in visible(g, False), visible(g)
    await g.live_press(await g.keep("end"), "confirm_button", who=k)
    await g.dead(old, "roll_button", "peer", True, components=True)
    assert "ended" in visible(g, True), visible(g)


async def lowest(g):
    await g.press(await g.keep("party", "Luck"), "group_button", g.r.K)
    named = next(who for who in ("hero", "peer", "third") if "**" + g.name[who] + "**" in visible(g, False))
    await g.live_press(await g.cmd("campaign leave", who=named), "confirm_button", who=named)
    assert "Left ·" in visible(g, False) and "Waiting for" in visible(g, False), visible(g)


def register(add):
    add("lowest", lowest)
    add("award", award)
    add("live", live, "Spot Hidden")
    add("san", live, "SAN")
    add("delete", archived)
    add("roll", retiring, False)
    add("forms", retiring, True)
    add("application", application)
    add("cost", cost)
    add("party", party)
    for action in ("leave", "remove", "end"):
        add(action, held, action)
