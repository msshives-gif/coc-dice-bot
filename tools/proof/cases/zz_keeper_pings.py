"""Public requests on the Keeper console and player notices that must survive them."""
from cases import pending_answers as pending


def quiet(g):
    for m in g.line["messages"]:
        assert int(g.r.K) not in (m.get("mentions") or {}).get("users", ())


def player_notice(g, player="hero"):
    uid = int(g.uid(player))
    found = [m for m in g.line["messages"] if uid in (m.get("mentions") or {}).get("users", [])]
    assert len(found) == 1, found
    message, = found
    assert not message["private"] and "edit" not in message["kind"]
    assert message["mentions"] == {"parse": [], "users": [uid]}
    assert f"<@{uid}>" in message["content"]
    return message


async def expect(g, *kinds):
    user = int(g.r.K)
    tag = f"<@{user}>"
    addressed = []
    for m in g.line["messages"]:
        mentions = m.get("mentions") or {}
        if user in mentions.get("users", []):
            assert not m.get("private") and "edit" not in m["kind"]
            assert mentions == {"parse": [], "users": [user]}
            assert m["content"].count(tag) == 1
            addressed.append(m)
    # The same kind can be opened by a player or by an assistant.
    player = g.line["actor"] not in ("keeper", "assistant")
    assert len(addressed) == int(player and kinds[0] != "psychic"), (kinds, g.line["actor"], len(addressed))
    if kinds[0] in ("damage.resist", "wake"):
        receipt = player_notice(g)
        if kinds[0] == "wake":
            note = "（机器人的解读）。" if g.lang == "zh" else "(the bot's reading)."
            assert receipt["content"].endswith(note), receipt["content"]
    if "push_failed" in kinds or "roll.bout" in kinds:
        assert (tag + ("\uff1a" if g.lang == "zh" else ":")) in addressed[0]["content"]
    await g.keep("panel")
    quiet(g)
    body = g.line["messages"][-1]["embeds"][0]["description"]
    assert ("等你处理" if g.lang == "zh" else "Waiting on you") in body
    for kind in kinds:
        label = (g.r.i18n.render("sfa_payment", g.lang, left=5) if kind == "payment"
                 else g.r.i18n.render("wl_" + kind.replace(".", "_"), g.lang))
        assert label in body, (label, body)


async def draw_table(g, kind, who):
    key, feed = {"table": ("failed_casting", (12, 2, 5)), "table.mark": ("bout_real_time", (3, 5)),
                 "amnesia": ("bout_real_time", (1, 3))}[kind]
    return await g.cmd("pulp table", g.r.play.choice(key), g.name["hero"], who=who, feed=feed)


async def request(g, kind):
    r, a = g.r, g.r.A
    if kind == "push_failed":
        await r.push(g, await g.check("Spot Hidden", 88), 95)
        assert any("edit" in m["kind"] for m in g.line["messages"])
    elif kind in ("involuntary", "loss"):
        await g.check("SAN", 90 if kind == "involuntary" else 21)
    elif kind == "opposed":
        await g.check("Spot Hidden", 41, opposed=True)
        starter = g.line["messages"][0]["post"]
    elif kind == "roll.bout":
        await pending.rolls(g, kind)
    elif kind == "talent":
        await r.question(g, "effect", {})
    elif kind == "psychic":
        await r.divination(g)
        await g.check("Divination", 30)
    elif kind == "run.verdict":
        await r.augmented_shot(g)
    elif kind == "run.end":
        await pending.combat(g, kind)
    elif kind == "shortfall":
        g.talent("insane_constitution")
        await g.press(await g.cmd("adjust", mp="-16"), "pay")
        kind = "typed.resist"
    elif kind == "tough":
        g.talent("tough_guy")
        await g.cmd("adjust", hp="-7")
    elif kind == "payment":
        g.talent("tough_guy")
        await r.pay_tough(g)
    elif kind == "bout":
        await r.question(g, kind, {})
    elif kind == "self_help":
        await pending.sanity(g, kind)
    elif kind == "belief.first":
        await g.keep("change", g.name["hero"], "Believer", "no")
        await g.keep("change", g.name["hero"], "Cthulhu Mythos", "4")
        await g.cmd("adjust", san="-2")
    elif kind == "loss.reverted":
        form = await g.press(await g.check("SAN", 90), "sanity_button", r.K)
        await g.submit(form, r.K, loss="1/1", creature="")
        roster = await g.cmd("keeper panel", who=a)
        detail = await g.press(roster, "pick", a, g.iid["hero"])
        history = await g.press(detail, "~记录" if g.lang == "zh" else "~History", a)
        ask = await g.option(history, "revert_select", who=a)
        await g.press(ask, "confirm_button", a)
    elif kind == "san.bout":
        await g.cmd("adjust", san="-5")
        await g.check("INT", 30, extra=(4,))
        return await expect(g, kind, "mythos")
    elif kind in ("rest", "recovery"):
        if kind == "recovery":
            await g.cmd("adjust", san="-5")
            await g.check("INT", 30, extra=(4,))
        else:
            await g.cmd("adjust", hp="-4")
        await g.cmd("keeper day", who=a)
    elif kind in ("table", "table.mark", "amnesia"):
        if kind == "table":
            g.talent("insane_constitution")
        table = await draw_table(g, kind, a)
        if kind == "table":
            await expect(g, kind)
            await g.press(table, "apply_button", a)
            kind = "table.hit"
    elif kind == "injury":
        g.talent("insane_constitution")
        roll = await r.injury(g)
        await expect(g, "apply.injury")
        await g.press(roll, "~对 Ada" if g.lang == "zh" else "~Apply", a)
    elif kind == "defence":
        result = await r.opposed(g, "Brawl", 34, "45", 4, a, weapon="Club")
        await expect(g, "defence", "swap")
        won = await g.press(result, 1, a)
        form = await g.press(won, "damage_buttons.0", a)
        await g.submit(form, a, (4, 3, 2), formula="d6+3", impales=True, last_bonus=False)
        kind = "damage.post"
    elif kind in ("damage.zero", "damage.resist", "blast_shares", "hits_left"):
        route = {"damage.zero": "blast", "damage.resist": "single",
                 "blast_shares": "blast", "hits_left": "sweep"}[kind]
        if kind == "damage.zero":
            await r.initial(g, "dying")
        if kind == "damage.resist":
            g.talent("insane_constitution")
        menu = await g.press(await r.attack(g, route), "apply_button", a)
        choice = await g.press(menu, "select", a, g.iid["hero"])
        if route == "blast":
            await g.press(choice, 1, a)
        elif route == "sweep":
            await g.press(choice, "select", a, 1)
    else:
        await pending.wounds(g, kind)
    await expect(g, kind)
    if kind == "opposed":
        g.partial_messages = True
        await g.restart()
        history = await g.detail("peer", 1)
        form = await g.press(history, "against_button", "peer")
        await g.submit(form, "peer", r.dice(21), subject="DEX", dice="0")
        assert not edited(g, starter)
        assert all(not m["controls"] for m in g.line["messages"] if m.get("post") == starter)
    if kind == "round":
        paired_tasks()


def paired_tasks():
    """A round receipt can share its heading with a ruling, in either order."""
    from types import SimpleNamespace
    from apps.discord_bot.posts.waiting import finished_roll
    from engine.discord.notifications import GMNotice
    from engine.text.i18n import render

    body = "Ada · a note · hit or miss?\n<@123> · fall unconscious?\n"
    for lang in ("en", "zh", "both"):
        ruling = render("wl_run_verdict", lang)
        for code in ("wl_round", "notice_opposed", "notice_opposed_long", "notice_opposed_action"):
            question = render(code, lang)
            handled = "wl_round" if code == "wl_round" else "notice_opposed"
            for pair in ((question, ruling), (ruling, question)):
                _, content = GMNotice("123", pair, ()).address(body)
                post = SimpleNamespace(content=content)
                assert finished_roll(post, handled) == {"content": ruling + "\n" + body}
                assert finished_roll(post, "wl_run_verdict") == {"content": question + "\n" + body}
                assert finished_roll(post, handled, "wl_run_verdict") == {"content": body}
                near = SimpleNamespace(content=content.replace("\n", " · player's note\n", 1))
                assert not finished_roll(near, handled)


async def quiet_actions(g):
    r = g.r
    await g.check("45", 31, r.K, opposed=True)
    quiet(g)
    await g.keep("day")
    quiet(g)
    await g.leave()
    quiet(g)
    await g.keep("invite", pending.member(g))
    quiet(g)
    await g.cmd("campaign join", g.name["hero"])
    assert all(not (m.get("mentions") or {}).get("users") for m in g.line["messages"])


async def player_request(g, kind):
    r = g.r
    if kind in ("blast_shares", "hits_left"):
        # The player settling the first hit leaves the remaining targets to the Keeper.
        route = "blast" if kind == "blast_shares" else "sweep"
        g.talent("insane_constitution")
        pending_hit = await r.apply(g, route, await r.attack(g, route))
        await g.press(pending_hit, "take")
    else:
        await draw_table(g, kind, "hero")
    assert g.line["actor"] == "hero"
    await expect(g, kind)


async def redraw(g):
    r = g.r
    post = await r.opposed(g, "Brawl", 4, "Brawl", 5, weapon="Kitchen knife")
    await expect(g, "swap")
    await g.press(post, "luck_button", "peer")
    quiet(g)
    assert all(f"<@{g.r.K}>" not in (m.get("content") or "")
               for m in g.line["messages"] if "edit" in m["kind"])
    await g.restart()
    await g.detail("hero", 1)
    quiet(g)


async def retry(g):
    form = await g.press(await g.check("STR", 81), "push_button")
    await g.submit(form, feed=g.r.dice(90), line="Lift with both hands", fail_public=True)
    await g.restart()
    assert any(m["kind"] == "channel" for m in g.line["messages"])
    quiet(g)
    await g.detail("hero", 2)
    quiet(g)


async def thread(g, forum):
    parent = g.ch
    if forum:
        parent = 812310000000000001
        await g.keep("channel", True, str(g.cid), g.channel(parent, "forum"))
    g.at(812310000000000002, "public_thread", parent)
    await g.check("SAN", 89)
    await expect(g, "involuntary")


async def delegated(g):
    r = g.r
    menu = await g.keep("party", "SAN")
    await g.press(menu, "pick", r.K, (str(g.iid["third"]),))
    prompt = await g.press(menu, "picked_button", r.K)
    await g.press(prompt, "roll_button", r.A, feed=r.dice(92))
    quiet(g)
    player_notice(g, "third")


async def heals(g):
    r = g.r
    first = await pending.wounds(g, "wake")
    await expect(g, "wake")
    await r.heal(g, "Medicine", 12)
    player_notice(g)
    quiet(g)
    await g.press(first.posts, "wake_button", r.K)
    quiet(g)
    hit = await g.cmd("adjust", hp="-6")
    await g.press(hit, "con_button", feed=r.dice(85))
    await r.heal(g)
    await expect(g, "wake")


def edited(g, post):
    edits = [m for m in g.line["messages"] if "edit" in m["kind"] and m["post"] == post]
    assert edits and all(f"<@{g.r.K}>" not in (m.get("content") or "") for m in edits)
    quiet(g)
    return edits[-1].get("content") or ""


async def cleared(g, reverse=False):
    r = g.r

    def words(code):
        return r.i18n.render(code, g.lang)

    roll = await g.check("SAN", 90)
    original = g.line["messages"][0]
    form = await g.press(roll, "sanity_button", r.K)
    await g.submit(form, r.K, loss="1/1", creature="")
    remaining = edited(g, original["post"])
    assert remaining == words("rs3_involuntary"), ("involuntary after loss", remaining)
    await g.keep("panel")
    quiet(g)
    panel = g.line["messages"][-1]["embeds"][0]["description"]
    assert words("wl_involuntary") in panel and words("wl_loss") not in panel

    # The action is narrated at the table, with no Discord control to press.
    # Exercise that ordering on the actual combined text without inventing a press.
    from types import SimpleNamespace
    from apps.discord_bot.posts.waiting import finished_roll

    combined = SimpleNamespace(content=original["content"])
    assert finished_roll(combined, "rs3_involuntary") == {"content": words("notice_loss")}
    assert finished_roll(combined, "wl_loss", "rs3_involuntary") == {"content": None}
    passed = await g.check("SAN", 20)
    post = g.line["messages"][0]["post"]
    form = await g.press(passed, "sanity_button", r.K)
    await g.submit(form, r.K, loss="0/1", creature="")
    assert not edited(g, post)

    result = await r.opposed(g, "Brawl", 34, "45", 4, r.K, weapon="Club")
    comparison = next(m for m in g.line["messages"] if m.get("controls"))
    assert all(not (m.get("content") or "") for m in g.line["messages"] if "edit" in m["kind"])
    quiet(g)
    # A defence settles the assumed attacker too. Swapping settles the defence.
    prompts = comparison["content"].splitlines()[:2]
    await g.press(result, 2 if reverse else 1, r.K)
    verdict = edited(g, comparison["post"])
    assert verdict and all(line not in verdict for line in prompts), verdict
    assert "Ada" in verdict and ("非玩家角色" if g.lang == "zh" else "NPC") in verdict

    await g.cmd("adjust", san="-5")
    crisis = await g.check("INT", 30, extra=(4,))
    original = g.line["messages"][-1]
    bout, mythos = words("s2_bout_offer"), words("s2_mythos_offer")
    for index in ((0, 1) if reverse else (1, 0)):
        await g.press(crisis, index, r.K, feed=(3, 4) if index else ())
        text = edited(g, original["post"])
        assert original["content"].splitlines()[0] in text
        assert (bout in text) == (reverse and index == 0), text
        assert (mythos in text) == (not reverse and index == 1), text


def register(add):
    for lang in ("en", "zh"):
        for script in (quiet_actions, redraw, retry):
            add(f"{script.__name__}.{lang}", script, zh=lang == "zh")
        add(f"thread.{lang}", thread, False, zh=lang == "zh")
        add(f"forum.{lang}", thread, True, zh=lang == "zh")
    for kind in """push_failed involuntary loss opposed roll.bout talent psychic run.verdict run.end payment
                   bout self_help belief.first loss.reverted san.bout rest recovery table table.mark amnesia
                   injury defence damage.zero damage.resist blast_shares hits_left wake round fatal.rule
                   typed.zero tough typed.resist wound shortfall""".split():
        for lang in ("en", "zh"):
            add(f"{kind}.{lang}", request, kind, zh=lang == "zh",
                std=kind in ("wake", "fatal.rule", "typed.zero", "damage.zero"))

    for lang in ("en", "zh"):
        for script in (delegated, heals, cleared):
            add(f"{script.__name__}.{lang}", script, zh=lang == "zh", std=script is heals)
        add(f"cleared_reverse.{lang}", cleared, True, zh=lang == "zh")
        for kind in ("table", "table.mark", "amnesia", "blast_shares", "hits_left"):
            add(f"player.{kind}.{lang}", player_request, kind, zh=lang == "zh")
