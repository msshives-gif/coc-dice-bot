"""One owner's draft, two helpers. Inspect actual audience and saved identities on the way."""


RETIRED = "This screen was retired when the owner reopened the draft."


def visible(g):
    assert "exception" not in g.line, g.line.get("exception")
    posts = [m for m in g.line["messages"] if m.get("to") == "everyone" and m["kind"] != "defer"]
    posts = [m for m in posts if not (m["kind"] == "edit" and not m.get("controls") and m["content"] == RETIRED)]
    assert posts and all("Open build" in m["content"] for m in posts), str(g.line["messages"])[:400]
    assert all(f"<@{g.pressed.user.id}>" in m["content"] for m in posts)
    assert not any(m.get("private") and m.get("controls") for m in g.line["messages"])
    assert all(m.get("mentions") != "all" for m in posts)


def ended(g, *, finished=True):
    posts = [m for m in g.line["messages"] if m.get("to") == "everyone" and m["kind"] != "defer"]
    assert posts and all(not m.get("controls") and "Anyone here can press" not in m["content"] for m in posts), "live header"
    text = " ".join(m["content"] for m in posts)
    assert f"Sharing ended · Last press by <@{g.pressed.user.id}>" in text
    if finished:
        assert f"<@{g.uid('hero')}>'s archived investigators" in text and "The owner can restore" in text, text


def refused(g):
    assert "exception" not in g.line
    assert any(m.get("private") and m.get("content") for m in g.line["messages"]), g.line["messages"]
    assert not any(m.get("to") == "everyone" and m["kind"] != "defer" for m in g.line["messages"])


async def start(g):
    r = g.r
    g.ch = r.rs.LOUNGE
    form = await g.cmd("character create", r.play.choice("coc7e" if g.standard else "pulp"), "none", True)
    page = await g.submit(form, **r.BIO)
    visible(g)
    return page


async def numbers(g, page):
    page = await g.r.characteristics(g, page, "peer")
    for who, key, fields in (
        ("peer", "chars1", dict(STR="60" if g.standard else "85", CON="55", SIZ="65", DEX="70", APP="50")),
        (g.r.K, "chars2", dict(INT="80", POW="45", EDU="75", LUCK="50")),
    ):
        form = await g.press(page, "edit_select", who, key)
        visible(g)
        page = await g.submit(form, who, **fields)
        visible(g)
    return await g.press(page, "step_menu", "peer", "sheet")


async def standard(g):
    def helpers():
        ids = (str(g.uid("peer")), str(g.uid(g.r.K)))
        rows = g.db.execute(
            "SELECT c.*, i.*, a.scope FROM characters c JOIN investigators i ON c.character_id=i.investigator_id "
            "LEFT JOIN active_characters a ON c.character_id=a.character_id "
            "WHERE c.owner IN (?,?) ORDER BY c.character_id, a.scope", ids)
        preferences = g.db.execute("SELECT * FROM user_preferences WHERE user_id IN (?,?) ORDER BY user_id", ids)
        return tuple(map(tuple, rows)), tuple(map(tuple, preferences))

    before = helpers()
    assert before[0]
    page = await start(g)
    assert page.get("select_button")[2].disabled
    visible(g)
    campaign = await g.press(page, "campaign_button", "peer")
    visible(g)
    campaign = await g.press(campaign, "campaign_select", g.r.K, "none")
    visible(g)
    page = await g.press(campaign, "back_button", "peer")
    page = await numbers(g, page)
    story = await g.press(page, "story_button", "peer")
    visible(g)
    form = await g.press(story, "edit_select", "peer", "backstory:people")
    story = await g.submit(form, "peer", people="Aunt June")
    visible(g)
    assert any("Aunt June" in str(m.get("embeds")) for m in g.line["messages"])
    page = await g.edit(g.r.HERO)
    weapons = await g.r.story(g, page)
    visible(g)
    gun = await g.submit(await g.press(weapons, "~Add", "peer"), "peer",
                         **{"#0": "Ruby", "#1": "Handgun", "#4": "1;2;99;;6"})
    visible(g)
    load = await g.press(gun, "~Reload", "peer")
    visible(g)
    gun = await g.press(load, "~Full", g.r.K)
    visible(g)
    listing = await g.press(gun, "~Pick from list", "peer")
    found = await g.submit(await g.press(listing, "~Search", "peer"), "peer", words="revolver")
    card = await g.option(found, 0, 0, who="peer")
    selected = await g.press(card, 0, g.r.K)
    visible(g)
    remove = await g.press(selected, "~Remove", "peer")
    visible(g)
    await g.press(remove, 0, g.r.K)
    visible(g)
    page = await g.edit(g.r.HERO)
    assert any("portrait.png" in str(m.get("embeds")) for m in g.line["messages"])
    late = await g.press(page, "bio_button", g.r.K)
    confirm = await g.press(page, "finish_button", "peer")
    visible(g)
    page = await g.press(confirm, 1, g.r.K)
    visible(g)
    confirm = await g.press(page, "finish_button", "hero")
    await g.press(confirm, 0, "peer")
    ended(g)
    assert helpers() == before
    assert g.db.execute("SELECT answered_by FROM question_records WHERE kind='confirm' AND status='answered' "
                        "ORDER BY question_id DESC LIMIT 1").fetchone()[0] == str(g.uid("peer"))
    assert tuple(g.db.execute("SELECT owner_user_id, status FROM investigators WHERE name=?",
                              (g.r.HERO,)).fetchone()) == (str(g.uid("hero")), "ready")
    assert not g.db.execute("SELECT 1 FROM open_builds").fetchone()
    await g.submit(late, g.r.K, residence_input="Late")
    refused(g)


async def pulp(g):
    r = g.r
    page = await g.submit(await r.new_sheet(g, "free"), **r.BIO)
    page = await g.press(page, "step_menu", value="sheet")
    prompt = await g.press(page, "build_open_button")
    page = await g.press(prompt, 0)
    visible(g)
    page = await g.press(page, "archetype_button", "peer")
    page = await g.press(page, "arch_select", g.r.K, "beefcake")
    page = await g.press(page, "core_buttons.0", "peer")
    visible(g)
    page = await numbers(g, await g.press(page, "step_menu", "peer", "sheet"))
    talents = await g.press(page, "talents_button", g.r.K)
    talents = await g.option(talents, 1, 7, who="peer")
    detail = await g.press(talents, "take_button", g.r.K)
    form = await g.press(detail, "~Type it…", "peer")
    talents = await g.submit(form, "peer", value_input="Sea lights")
    visible(g)
    talents = await g.option(talents, 1, (), who="peer")
    staged = await g.press(talents, 0, "peer", r.ticked(talents, 0, "Keen Vision", "Quick Healer"))
    await g.press(staged, "take_button", "peer")
    visible(g)
    page = await r.accountant(g, await g.edit(r.HERO))
    page = await g.submit(await g.press(page, "edit_select", "peer", "credit_rating"), "peer",
                          occ_input="40", int_input="0")
    if page.has("save_button"):
        await g.press(page, "save_button", g.r.K)
    review = await g.press(await g.edit(r.HERO), "finish_button", "peer")
    visible(g)
    done = await g.press(review, "finish_btn", g.r.K)
    if done.has("finish_btn"):
        await g.press(done, "finish_btn", "peer")
    ended(g)
    assert tuple(g.db.execute("SELECT owner_user_id, status FROM investigators WHERE name=?",
                              (r.HERO,)).fetchone()) == (str(g.uid("hero")), "ready")
    assert not g.db.execute("SELECT 1 FROM open_builds").fetchone()


async def boundaries(g):
    r = g.r
    page = await start(g)
    await g.press(page, "build_open_button", "peer")
    refused(g)
    await g.cmd("character edit", r.HERO, who="peer")
    refused(g)
    g.ch = r.rs.TABLE
    exit_card = await g.edit(r.HERO)
    refused(g)
    assert exit_card.has("~Stop sharing")
    await g.press(page, "story_button", "peer")
    refused(g)
    g.ch = r.rs.LOUNGE
    await g.dead(page, "bio_button", "peer", False)
    refused(g)
    await g.restart()
    await g.dead(page, "bio_button", g.r.K, True)
    refused(g)
    previous = page.get("bio_button")[1]
    page = await g.edit(r.HERO)
    visible(g)
    assert previous.view is None and previous.content == RETIRED, "retired header"
    page = await r.characteristics(g, page, "peer")
    await g.click(page.get("roll_button"), "roll_button", "peer", feed=r.ROLLS, fail_edit=True)
    refused(g)
    assert any("Saved." in m.get("content", "") for m in g.line["messages"])
    assert g.db.execute("SELECT char_str FROM investigators WHERE name=?", (r.HERO,)).fetchone()[0] == 60
    await g.again("peer", same=True)
    refused(g)
    page = await g.edit(r.HERO)
    form = await g.press(page, "bio_button", "peer")
    saved = await g.submit(form, "peer", residence_input="Dover")
    visible(g)
    await g.again("peer", same=True)
    refused(g)
    await g.press(saved, "build_open_button")
    private = await g.edit(r.HERO)
    assert private.has("build_open_button") and g.line["messages"][-1]["private"]
    prompt = await g.press(private, "build_open_button")
    page = await g.press(prompt, 0)
    archive = await g.press(page, "archive_button", "peer")
    await g.press(archive, 0, g.r.K)
    ended(g, finished=False)
    assert not g.db.execute("SELECT 1 FROM open_builds").fetchone()
    assert any("/character restore" in m.get("content", "") for m in g.line["messages"])
    assert not g.db.execute("SELECT 1 FROM build_presses").fetchone()


async def earlier_private(g):
    r = g.r
    g.ch = r.rs.LOUNGE
    page = await r.numbers(g, await g.submit(await r.new_sheet(g, "free"), **r.BIO), "manual")
    g.ch = r.rs.TABLE
    prompt = await g.press(await g.edit(r.HERO), "build_open_button")
    public = await g.press(prompt, 0)
    visible(g)
    await g.cmd("character occupation", "ZZZzzDUMMY", r.HERO)
    refused(g)
    assert any("No occupation matching" in m.get("content", "") for m in g.line["messages"])
    g.ch = r.rs.LOUNGE
    await g.press(page, "build_open_button")
    refused(g)
    assert any(str(r.rs.TABLE) in m.get("content", "") for m in g.line["messages"])
    pending = "SELECT question_id FROM questions WHERE kind='sheet.step' AND channel_id=?"
    before = list(g.db.execute(pending, (str(g.ch),)))
    await g.cmd("character edit", r.HERO)
    refused(g)
    assert list(g.db.execute(pending, (str(g.ch),))) == before
    await g.form(page, "bio_button", residence_input="Bristol")
    assert g.db.execute("SELECT residence FROM investigators WHERE name=?", (r.HERO,)).fetchone()[0] == "Bristol"
    g.ch = r.rs.TABLE
    await g.press(public, "story_button", "peer")
    refused(g)
    assert any("another screen" in m.get("content", "") and r.HERO in m["content"] for m in g.line["messages"])

    # Revoke from another channel, once with a reachable card and once with a missing post.
    for missing in (False, True):
        if missing:
            public = await g.press(await g.press(await g.edit(r.HERO), "build_open_button"), 0)
        original = public.get("bio_button")[1]
        held = await g.press(public, "bio_button", "peer") if missing else None
        g.ch = r.rs.LOUNGE
        private = await g.edit(r.HERO)
        await g.click(private.get("~Stop sharing"), "~Stop sharing", "hero", fail_edit=missing)
        posts = [m for m in g.line["messages"] if m.get("to") == "everyone" and m["kind"] != "defer"]
        answer = " ".join(m.get("content") or "" for m in g.line["messages"] if m["private"])
        assert not g.db.execute("SELECT 1 FROM open_builds").fetchone()
        assert "Sharing is off" in answer and ("no longer work" in answer) == missing
        if missing:
            assert not posts
        else:
            assert len(posts) == 1 and posts[0]["kind"] == "edit" and posts[0]["post"] == original.handle, "missing Stop edit"
            assert original.content == answer and original.view is None and not original.embeds
        g.ch = r.rs.TABLE
        if held:
            await g.submit(held, "peer", residence_input="Late")
            refused(g)


async def elsewhere(g, route, fail=False):
    """The owner ends sharing away from the card: that card is edited once and nothing new is posted."""
    r = g.r
    g.ch = r.rs.LOUNGE
    page = await r.numbers(g, await g.submit(await r.new_sheet(g, "free"), **r.BIO), "manual")
    g.ch = r.rs.TABLE
    card = (await g.press(await g.press(await g.edit(r.HERO), "build_open_button"), 0)).get("bio_button")[1]
    g.ch = r.rs.LOUNGE
    if route == "command":
        prompt = await g.cmd("character archive", r.HERO)
        assert "Shared draft" in str(g.line["messages"])
        await g.press(prompt, "~Confirm")
    else:
        if route == "list":
            group = await g.option(await g.cmd("character list", True), 1, 1)
            names = [o.label for o in group.get(0)[2].options]
            page = await g.option(group, 0, next(i for i, n in enumerate(names) if r.HERO in n))
        confirm = await g.press(page, 4 if route == "list" else route + "_button")
        await g.click(confirm.get(0), 0, "hero", fail_edit=fail)
    posts = [m for m in g.line["messages"] if m.get("to") == "everyone" and m["kind"] != "defer"]
    answer = " ".join(m.get("content") or "" for m in g.line["messages"] if m["private"])
    assert not g.db.execute("SELECT 1 FROM open_builds").fetchone()
    status = g.db.execute("SELECT status FROM investigators WHERE name=?", (r.HERO,)).fetchone()[0]
    assert status == ("ready" if route == "finish" else "archived") and answer, answer
    if fail:
        assert not posts and "Anyone here can press" in card.content and card.view is not None
        assert "no longer work" not in answer
        return
    assert len(posts) == 1 and posts[0]["kind"] == "edit" and posts[0]["post"] == card.handle, "missing card edit"
    assert card.view is None and not card.embeds, "live controls"
    head, *lines = card.content.split("\n")
    assert head == f"Sharing ended · Last press by <@{g.uid('hero')}>", card.content
    number = g.db.execute("SELECT investigator_id FROM investigators WHERE name=?", (r.HERO,)).fetchone()[0]
    if route == "finish":
        assert lines == [f"This investigator is finished. The owner can use `/character edit investigator:{number}` "
                         "privately and /campaign join to join a campaign."], lines
    else:
        assert lines ==[f"🗄️ **{r.HERO}** archived.", f"Restore with `/character restore investigator:{number}`."], lines
    if route == "list":
        shown = card.content
        await g.press(await g.cmd("character delete", r.HERO), 0)
        assert not [m for m in g.line["messages"] if m.get("to") == "everyone" and m["kind"] != "defer"]
        assert card.content == shown and not g.db.execute("SELECT 1 FROM investigators WHERE name=?", (r.HERO,)).fetchone()


async def workshop(g):
    r = g.r
    page = await start(g)
    rolled = await g.press(await r.characteristics(g, page, "peer"), "roll_button", "peer", feed=r.ROLLS)
    arrange = await g.press(rolled, "arrange_button", r.K)
    swap = await g.option(arrange, "pick", (3, 4), who="peer")
    leave = await g.press(swap, "back_button", r.K)
    visible(g)
    page = await g.press(leave, "save_button", "peer")
    visible(g)
    page = await g.edit(r.HERO)
    group = await r.occupation(g, page, "Antiquarian")
    visible(g)
    form = await g.press(group, "form_buttons.0", "peer")
    await g.submit(form, "peer", **{"0": g.form_choice(form, 0, 1), "1": "French", "2": g.form_choice(form, 2, 1)})
    visible(g)
    preview = await g.cmd("character allocate", "Fast Talk", 20, investigator=r.HERO)
    visible(g)
    await g.press(preview, "save_button", r.K)
    visible(g)
    choices = await g.press(await g.edit(r.HERO), "creation_button", "peer")
    form = await g.press(choices, "form_buttons.0", r.K)
    refund = await g.submit(form, r.K, **{"2": g.form_choice(form, 2, 3)})
    await g.press(refund, "cancel_button", "peer")
    visible(g)


async def methods(g):
    r = g.r
    page = await start(g)
    for key, box in (("point_buy_button", r.BUY), ("quick_fire_button", r.QUICK[True])):
        form = await g.press(await r.characteristics(g, page, "peer"), key, "peer")
        preview = await g.submit(form, "peer", box=box)
        visible(g)
        page = await g.press(preview, "save_button", r.K)
        visible(g)
        page = await g.edit(r.HERO)


async def pools(g):
    r = g.r
    page = await r.numbers(g, await start(g), "manual")
    visible(g)
    options = await g.press(page, "pulp_options_button", "peer")
    switch = await g.press(options, "switch_button", r.K)
    await g.press(switch, "~Cancel", "peer")
    visible(g)
    points = await r.accountant(g, await g.edit(r.HERO))
    visible(g)
    assert not g.db.execute("SELECT 1 FROM sheet_outbox WHERE detail='creation_log_choices'").fetchone()
    package = await g.press(points, r.emoji(points, "\U0001f396\ufe0f"), "peer")
    chosen = await g.option(package, "pick", 1, who=r.K)
    form = await g.press(chosen, "box_button", "peer")
    preview = await g.submit(form, "peer", box=r.first_skill(form, 15))
    saved = await g.press(preview, "save_button", "peer")
    changed = await g.press(saved, r.emoji(saved, "🎖️"), "peer")
    visible(g)
    await g.press(await g.option(changed, "pick", 2, who=r.K), "~Keep the package", "peer")
    visible(g)


async def approvals(g):
    """The card belongs to a player. The request is a separate campaign decision."""
    r, campaign = g.r, g.ch
    rolls = (3, 3, 3, 4, 4, 4, 2, 3, 6, 5, 5, 2, 2, 2, 4, 4, 3, 3, 4, 3, 4, 3, 3, 3)

    def logged(text):
        lines = [m for m in g.line["messages"] if not m["private"] and text in (m.get("content") or "")]
        assert len(lines) == 1 and lines[0]["channel"] == campaign, lines
        assert not lines[0].get("controls")

    async def swap(page):
        card = await g.press(page, "arrange_button", "peer")
        tried = await g.press(card, "pick", value=("STR", "SIZ"))
        assert tried.get("save_button")[2].disabled and "Not saved" in str(g.line["messages"])
        return tried

    await g.r.campaign_options(g, skill_cap=0)
    form = await g.cmd("character create", r.play.choice("coc7e"), str(g.cid), True)
    page = await g.submit(form, **r.BIO)
    rolled = await g.press(await r.characteristics(g, page, "peer"), "roll_button", "peer", feed=rolls)
    logged("Rolled · STR 45")
    await g.again("peer", same=True, feed=rolls)
    refused(g)
    tried = await swap(rolled)
    back = await g.press(tried, "reset_button", "peer")
    visible(g)
    assert "Nothing was saved" in str(g.line["messages"])
    tried = await g.press(back, "pick", value=("STR", "SIZ"))
    asked = await g.press(tried, "approval_button", "peer")
    owner, by, prompt = g.db.execute(
        "SELECT user_id, json_extract(snapshot,'$.presser'), json_extract(snapshot,'$.prompt') "
        "FROM question_records WHERE kind='creation.arrange' AND status='open'").fetchone()
    assert owner == str(g.uid("hero")) and by == str(g.uid("peer"))
    assert f"<@{by}> asks the Keeper to approve an exception for **{r.HERO}** (<@{owner}>'s draft)" in prompt, prompt
    assert any("Waiting for the Keeper" in str(m.get("embeds")) and f"<@{by}>" in m["content"]
               for m in g.line["messages"])
    await g.press(asked, "approve_button", "peer")
    refused(g)
    await g.press(asked, "refuse_button", r.K)
    await g.press(asked, "back_button", "peer")
    assert "refused" in str(g.line["messages"]) and "Waiting for the Keeper" not in str(g.line["messages"])

    # A separate build channel must not move the campaign decision or its log.
    await g.press(await g.edit(r.HERO), "build_open_button")
    g.ch = r.rs.LOUNGE
    opened = await g.press(await g.press(await g.edit(r.HERO), "build_open_button"), 0)
    asked = await g.press(await swap(await r.characteristics(g, opened, "peer")), "approval_button", "peer")
    assert any(m.get("channel") == campaign and "asks the Keeper" in (m.get("content") or "")
               and m.get("controls") for m in g.line["messages"])
    g.ch = campaign
    await g.press(asked, "approve_button", r.K)
    logged("Rearranged · STR 45 → 55")
    g.ch = r.rs.LOUNGE
    await g.press(asked, "withdraw_button", "peer")
    refused(g)
    assert "another screen" in str(g.line["messages"])
    assert tuple(g.db.execute("SELECT owner_user_id, char_str, char_siz FROM investigators WHERE name=?",
                              (r.HERO,)).fetchone()) == (owner, 55, 45)

    typed = await r.edit_form(g, await g.edit(r.HERO), "chars1", "peer")
    await g.submit(typed, "peer", STR="50")
    logged("Typed · STR 50")
    choices = await r.occupation(g, await g.edit(r.HERO))
    picker = await g.press(choices, "picker_buttons.0", "peer")
    skills = await g.press(picker, "category_select", "peer", "knowledge")
    await g.press(skills, "skill_select", "peer", ("anthropology", "history"))
    logged("Skill choices · Anthropology, History")
    g.ch = campaign
    await g.r.campaign_options(g, creation_log=False)
    g.ch = r.rs.LOUNGE
    typed = await r.edit_form(g, await g.edit(r.HERO), "chars1")
    await g.submit(typed, STR="45")
    visible(g)
    assert g.db.execute("SELECT char_str FROM investigators WHERE name=?", (r.HERO,)).fetchone()[0] == 45

    form = await g.cmd("character create", r.play.choice("coc7e"), "none", True)
    page = await g.submit(form, **dict(r.BIO, name_input="Rowan"))
    page = await r.characteristics(g, page)
    for button in ("discard_button", "save_button"):
        preview = await g.form(page, "point_buy_button", box=r.BUY)
        leave = await g.press(preview, 2, "peer")
        assert "Save before leaving?" in str(g.line["messages"])
        if button == "save_button":
            preview = await g.press(leave, "keep_button")
            visible(g)
            leave = await g.press(preview, 2)
        page = await g.press(leave, button, "peer")
        visible(g)
        assert ("Changes discarded" if button == "discard_button" else "Characteristics saved") in str(g.line["messages"])
    overwrite = await g.press(page, "roll_button", "peer")
    tried = await swap(await g.press(overwrite, 0, feed=rolls))
    confirm = await g.press(tried, "approval_button", "peer")
    visible(g)
    await g.press(confirm, "confirm_button", "peer")
    visible(g)
    note = f"Arrangement approved without a Keeper by <@{by}> on <@{owner}>'s open draft."
    assert note in str(g.line["messages"]) and "approved by the player" not in str(g.line["messages"])
    await g.cmd("character view", "Rowan")
    assert note in str(g.line["messages"]), "missing helper in saved notes"
    assert not g.db.execute("SELECT 1 FROM sheet_outbox WHERE name='Rowan' AND field='creation'").fetchone()


def register(add):
    add("open_approvals", approvals, std=True)
    add("open_workshop", workshop, std=True)
    add("open_pools", pools)
    add("open_methods", methods, std=True)
    add("open_earlier_private", earlier_private, std=True)
    for route in ("command", "list", "archive", "finish"):
        add("open_ended_" + route, elsewhere, route, std=True)
    add("open_ended_failed", elsewhere, "list", True, std=True)
    add("open_standard", standard, std=True)
    add("open_pulp", pulp)
    add("open_boundaries", boundaries, std=True)
