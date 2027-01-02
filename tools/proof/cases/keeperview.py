"""The owner and the Keeper see the same saved numbers, including explicit exceptions."""


def public(g):
    return "\n".join(m.get("content") or "" for m in g.line["messages"] if not m["private"])


async def refusal(g, route):
    """STR 45 cannot take SIZ 55. Only a specific exception may save the swap."""
    r = g.r
    who = r.A if route == "assistant" else "hero"
    if route == "assistant":
        await g.r.campaign_options(g, skill_cap=0)
        start = await g.cmd("character create", r.play.choice("coc7e"), who=who)
    else:
        start = await r.new_sheet(g, "free" if route == "self" else "open")
    page = await g.submit(start, who=who, **r.BIO)
    rolls = (3, 3, 3, 4, 4, 4, 2, 3, 6, 5, 5, 2, 2, 2, 4, 4, 3, 3, 4, 3, 4, 3, 3, 3)
    if route == "copy":
        await g.cmd("character copy", r.HERO, "Twin")
        g.ch = r.rs.LOUNGE
        page = await g.edit("Twin")
    rolled = await g.press(await r.characteristics(g, page, who), "roll_button", who, feed=rolls)
    if route == "copy":
        assert not public(g)
    if route == "thread":
        parent = g.ch
        g.at(r.rs.LOUNGE, "public_thread", parent)
        rolled = await r.characteristics(g, await g.edit(r.HERO))
    card = await g.press(rolled, "arrange_button", who)
    if route == "revert":
        assert card.get("approval_button")[2].disabled
        half = await g.press(card, "pick", value=("STR",))
        assert half.get("approval_button")[2].disabled
        card = await g.press(half, "cancel_button")
    tried = await g.press(card, "pick", who, value=("STR", "SIZ"))
    if route == "copy":
        assert "myself" in tried.get("approval_button")[2].label
        return
    assert tried.get("save_button")[2].disabled
    if route == "revert":
        await g.press(tried, "reset_button")
        assert "Nothing was saved" in str(g.line["messages"]) and not public(g)
        return
    asked = await g.press(tried, "approval_button", who)
    if route == "self":
        assert not public(g)
        back = await g.press(asked, "cancel_button")
        assert not public(g) and back.get("save_button")[2].disabled
        asked = await g.press(back, "approval_button")
        await g.press(asked, "confirm_button")
        assert not public(g) and "approved by the player" in str(g.line["messages"])
        pick = await g.press(await g.edit(r.HERO), "campaign_button")
        await g.press(pick, "campaign_select", value=g.cid)
        assert "approved by the player" in public(g) and "STR 55, CON 60, SIZ 45" in public(g)
        return
    assert "**STR 55**" in public(g) and "equal or higher" in public(g), str(g.line["messages"])[:450]
    assert "Waiting for the Keeper" in str(g.line["messages"])
    if route == "recover_changed":
        await g.submit(await g.r.edit_form(g, await g.edit(r.HERO), "chars1"), STR="30", APP="45")
        from unittest.mock import patch
        with patch.object(g, "emit", wraps=g.emit) as emitted:
            await g.restart(asked, "withdraw_button", who="hero")
        facts = emitted.call_args.args[0]["facts"]
        assert facts and all(k.startswith("decision/") for k in facts)
        assert any(v.get("answer") == "expired" and v.get("status") == "stale" for v in facts.values())
        _, question, receipt = g.line["messages"]
        assert not question["private"] and {b["label"] for b in question["controls"] if b["disabled"]} == {
            "Approve", "Refuse"}
        assert receipt["private"] and receipt["to"] == "hero" and receipt["embeds"]
        assert receipt["content"].startswith("The draft changed, so this request was closed. Your sheet was unchanged.")
        assert "Nothing was saved" not in receipt["content"]
        return
    if route in ("older", "older_live"):
        await g.press(asked, "refuse_button", r.K)
        fresh = await g.press(await r.characteristics(g, await g.edit(r.HERO)), "arrange_button")
        await g.press(await g.press(fresh, "pick", value=("APP", "SIZ")), "approval_button")
        if route == "older":
            await g.restart(asked, "withdraw_button", who="hero")
            assert "Waiting for the Keeper" in str(g.line["messages"])
        else:
            await g.submit(await g.r.edit_form(g, await g.edit(r.HERO), "chars1"), STR="30", APP="45")
            await g.press(asked, "withdraw_button")
        assert "refused" in str(g.line["messages"]) and not public(g)
        return
    if route == "relink":
        g.relink(g.ch)
        await g.restart(asked, "approve_button", who=r.K)
        assert not public(g) and "approved by the Keeper" not in str(g.line["messages"])
        return
    if route == "thread":
        assert any(m.get("channel") == r.rs.LOUNGE and m.get("controls") and not m["private"]
                   for m in g.line["messages"])
        g.at(parent)
        asked = await g.press(await r.characteristics(g, await g.edit(r.HERO)), "arrange_button")
    if route in ("withdraw", "thread"):
        await g.press(asked, "withdraw_button")
        assert "withdrawn" in public(g)
        return
    if route == "duplicate":
        await g.press(tried, "approval_button")
        assert not public(g) and "withdraw" in str(g.line["messages"]).lower()
        assert asked.get("approval_button")[2].disabled
    if route == "assistant":
        for button in ("approve_button", "refuse_button"):
            await g.press(asked, button, who)
            assert not public(g) and "another Keeper" in str(g.line["messages"])
    if route == "outsider":
        for who in (999999999999999999, "peer", "hero"):
            await g.press(asked, "approve_button", who)
            assert not public(g) and "Keeper" in str(g.line["messages"])
    if route == "skill":
        await g.cmd("character skill", "Listen", 50, r.HERO)
    if route in ("stale", "stale_card", "stale_public"):
        await g.submit(await g.r.edit_form(g, await g.edit(r.HERO), "chars1"), STR="30", APP="45")
        if route != "stale_card":
            await g.press(asked, "approve_button", r.K if route == "stale" else "peer")
        else:
            await g.press(asked, "back_button")
        assert "changed" in public(g) and "Waiting for the Keeper" not in str(g.line["messages"])
        if route == "stale":
            expired = await g.press(await r.characteristics(g, await g.edit(r.HERO)), "arrange_button")
            assert "changed" in str(g.line["messages"])
            legal = await g.press(expired, "pick", value=("CON", "DEX"))
            await g.press(legal, "save_button")
            await g.press(await r.characteristics(g, await g.edit(r.HERO)), "arrange_button")
            assert "changed since" not in str(g.line["messages"]) and "saved nothing" not in str(g.line["messages"])
        return
    if route == "refuse":
        back = await g.press(asked, "back_button")
        await g.press(asked, "refuse_button", r.A)
        assert "refused" in public(g)
        await g.press(back, "keep_button")
        assert "refused" in str(g.line["messages"]) and "Waiting for the Keeper" not in str(g.line["messages"])
        return
    if route == "restart":
        await g.restart(asked, "approve_button", who=r.A)
    else:
        await g.press(asked, "approve_button", r.K)
    assert "approved by the Keeper" in public(g)
    if route == "retired":
        await g.submit(await g.r.edit_form(g, await g.edit(r.HERO), "chars1"), STR="30", APP="55")
        await g.press(asked, "withdraw_button")
        earlier = " ".join(m.get("content") or "" for m in g.line["messages"])
        assert "STR 55, CON 60, SIZ 45, DEX 80, APP 30, INT 70, POW 50, EDU 65" in earlier
        assert "equal or higher" in str(g.line["messages"])
    if route == "approve":
        await g.press(asked, "withdraw_button")
        assert "approved by the Keeper" in str(g.line["messages"]) and "saved nothing" not in str(g.line["messages"])
        await g.submit(await g.r.edit_form(g, await g.edit(r.HERO), "chars1"), STR="30", APP="55")
        await g.press(await r.characteristics(g, await g.edit(r.HERO)), "arrange_button")
        assert "approved by the Keeper" not in str(g.line["messages"]) and "equal or higher" in str(g.line["messages"])


async def edit(g, free):
    """The same private warning, with a public clause only during campaign play."""
    await g.r.place(g, "free" if free else "table")
    await g.submit(await g.r.edit_form(g, await g.edit(), "chars2"), INT="50")
    assert "Outside creation rules" in str(g.line["messages"])
    assert ("Outside creation rules" in public(g)) != free
    assert "INT" in public(g)


async def creation(g):
    """A Pulp draft from archetype through confirmed Finish."""
    await g.r.wizard(g, "open", "roll", "review")
    log = "\n".join(post.content or "" for post in g.deliveries.values() if post.to == "everyone")
    assert log.count("Skill choices · Charm, Fast Talk") == 1, "missing or repeated skill choices"
    for text in ("Archetype Beefcake · core STR", "Rolled · STR 85, CON 55",
                 "Rearranged · CON 55 → 60, DEX 60 → 55", "Talents Keen Vision, Quick Healer",
                 "Occupation Accountant", "Points spent · archetype 100, occupation 195, interest 80",
                 "Finished · 85 occupation points unspent", "50 personal interest points unspent"):
        assert text in log, (text, log)


async def quick_exit(g):
    r = g.r
    page = await g.submit(await r.new_sheet(g, "open"), **r.BIO)
    page = await r.accountant(g, await r.numbers(g, page, "quick_fire"))
    await r.allocate(g, page, "quick", {"Credit Rating": 40})
    await g.submit(await g.r.edit_form(g, await g.edit(r.HERO), "chars2"), EDU="71")
    done = await g.press(await g.press(await g.edit(r.HERO), "finish_button"), "finish_btn")
    if done.has("finish_btn"):
        await g.press(done, "finish_btn")
    await g.submit(await g.r.edit_form(g, await g.edit(r.HERO), "chars2"), EDU="5")
    assert "40 points were spent, the new value gives 20" in str(g.line["messages"])


async def refund(g):
    r = g.r
    page = await g.submit(await r.new_sheet(g, "open"), **r.BIO)
    page = await r.accountant(g, await r.numbers(g, page, "manual"))
    await r.allocate(g, page, "occupation", {"Credit Rating": 40, "Charm": 30})
    assert "occupation 70" in public(g)
    page = await g.press(await g.press(await g.edit(r.HERO), "creation_button"), "step_menu", value="choices")
    page = await g.press(page, "picker_buttons.0")
    page = await g.press(page, "category_select", value="social")
    page = await g.press(page, "skill_select", value=("fast_talk", "psychology"))
    await g.press(page, "save_button")
    assert public(g).count("occupation 40") == 1
    assert public(g).count("Skill choices · Fast Talk, Psychology") == 1, public(g)


async def core(g):
    r = g.r
    page = await g.submit(await r.new_sheet(g, "open"), **r.BIO)
    page = await r.numbers(g, page, "manual")
    # numbers() has already saved this pair.
    talents = await g.press(await g.edit(r.HERO), "talents_button")
    staged = await g.press(talents, 0, value=r.ticked(talents, 0, "Keen Vision", "Quick Healer"))
    assert staged.get("take_button")[2].disabled
    assert not public(g)
    arch = await g.press(page, "archetype_button")
    preview = await g.press(arch, "arch_select", value="egghead")
    done = await g.press(preview, "core_buttons.0")
    await g.press(done, "keep_button")
    assert public(g).count("INT 80") == 1


async def keeper_pools(g):
    r = g.r
    await r.wizard(g, "open", "roll", "review")
    await g.leave()
    await g.keep("invite", {"user": g.uid("hero")})
    await g.cmd("campaign join", r.HERO)
    iid = g.db.execute("SELECT investigator_id FROM investigators WHERE name='Morgan'").fetchone()[0]
    await g.keep("change", "Morgan", "EDU", "10", campaign=str(g.cid))
    assert "EDU 70" in public(g) and "195 points" not in public(g)
    assert any(m["private"] and "195 points were spent, the new value gives 40" in (m.get("content") or "")
               for m in g.line["messages"])
    assert not g.db.execute("SELECT 1 FROM sheet_outbox WHERE investigator_id=? AND field='char_edu' "
                            "AND detail IS NOT NULL", (iid,)).fetchone()


async def switch(g):
    """The primary Keeper can turn the log off, including across a restart."""
    await g.r.campaign_options(g, creation_log=False)
    assert "creation log: On → Off" in public(g)
    await g.restart()
    page = await g.submit(await g.r.new_sheet(g, "open"), **g.r.BIO)
    rolled = await g.press(await g.r.characteristics(g, page), "roll_button", feed=g.r.ROLLS)
    assert not public(g)
    await g.r.accountant(g, await g.press(rolled, "step_menu", value="sheet"))
    assert not public(g)


def register(add):
    for route in ("revert", "approve", "refuse", "withdraw", "duplicate", "stale", "stale_card", "stale_public", "skill",
                  "recover_changed", "older", "older_live", "retired", "thread", "restart", "outsider", "relink", "self", "assistant", "copy"):
        add(route, refusal, route, std=True)
    add("edit", edit, False)
    add("free_edit", edit, True)
    add("creation", creation)
    add("switch", switch, std=True)
    add("keeper_pools", keeper_pools)
    add("quick_exit", quick_exit, std=True)
    add("refund", refund, std=True)
    add("core", core)
