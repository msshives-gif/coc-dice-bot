"""Standalone award prompts share controls with drafts but have no parent creation screen."""
from unittest.mock import patch

from cases import _coc_effects as effects, open_build, sheet_editor
from cases._coc_again import offers
from cases._coc_changes import changes
from cases._coc_ways import answer, locate, prepare, recovered, send, submit


from cases import _coc_boxes as boxes
from cases._coc_lists import sheet


def register(add):
    add("creation.award.bow", bow)
    add("creation.open.age.pulp", open_age, std=False)
    add("creation.open.age", open_age, std=True)
    for action in ("choose", "type"):
        for way in ("used", "fresh"):
            add("creation.award." + action + "." + way, award, action, way)


async def shared(g):
    """A helper opens their own form on the public draft, then loses access."""
    from cases import open_build
    g.require_player("peer")
    page = await open_build.start(g)
    if not g.standard:
        page = await g.press(page, "step_menu", value="sheet")
    hero = sheet(g, g.r.HERO)
    path = f'hero/["{hero}"]'
    before = boxes.snapshot(g)
    assert before[path]["ownerUser"] == str(g.uid("hero"))
    form = await g.press(page, "bio_button", "peer")
    page = await g.submit(form, "peer", residence_input="Dover")
    open_build.visible(g)
    assert boxes.snapshot(g)[path]["residence"] == "Dover"
    held = await g.press(page, "bio_button", "peer")
    g.ch = g.r.rs.TABLE
    await g.press(await g.edit(g.r.HERO), "~Stop sharing")
    assert not g.db.execute("SELECT 1 FROM open_builds").fetchone()
    g.ch = g.r.rs.LOUNGE
    before = boxes.snapshot(g)
    await g.submit(held, "peer", residence_input="Late")
    open_build.refused(g)
    assert before == boxes.snapshot(g) and before[path]["residence"] == "Dover"


async def open_age(g):
    page = await sheet_editor.draft(g)
    page = await g.press(await g.press(page, "build_open_button"), 0)
    open_build.visible(g)
    hero = sheet(g, g.r.HERO)
    if g.standard:
        age = await g.press(page, "creation_button", "peer")
        if not age.has("age_buttons.ag_btn_age"):
            age = await g.press(age, "step_menu", "peer", value="age")
        form = await g.press(age, "age_buttons.ag_btn_age", "peer")
    else:
        # Pulp sets age on Bio. Also exercise a wizard-only form below.
        form = await g.press(page, "bio_button", "peer")
    before = boxes.snapshot(g)
    with patch.object(g, "emit", wraps=g.emit) as emitted:
        page = await g.submit(form, "peer", age_input="45")
    open_build.visible(g)
    boxes.changes(before, emitted.call_args.args[0], hero, dict(age=45), extra=("build", "buildPress"))
    if not g.standard:
        job = await g.press(page, "creation_button", "peer")
        custom = await g.press(job, "~Custom occupation", "peer")
        before = boxes.snapshot(g)
        with patch.object(g, "emit", wraps=g.emit) as emitted:
            await g.submit(custom, "peer", **{"#0": "Signal reader", "#1": "10-60", "#2": "EDU*4"})
        open_build.visible(g)
        row = emitted.call_args.args[0]
        assert sorted(k for k, _, _ in boxes.records(row)) == ["build", "buildPress"]
        assert not row["dice"] and recovered(row, {"Take Signal reader"}), effects.text(row)
        assert before[f'hero/["{hero}"]'] == boxes.snapshot(g)[f'hero/["{hero}"]']


def award_key(action):
    callback = "apps.discord_bot.creation.pulp_talent_choice.TalentChoiceView."
    if action == "type":
        return callback + "_type", "Type it…"
    return callback + "_picked.<locals>.cb", "Choose…"


async def award(g, action, way):
    typed = action == "type"
    await prepare(g, "table_posts.awards" if typed else "gateway_menus.campaign_talents_again", 2 if typed else 1)
    key = award_key(action)
    target = locate(g, *key)
    assert target[-1] == "hero"
    data = answer(g, target)
    hero = g.reader.ids.get("hero", g.iid["hero"])

    async def act(data, *, again=False):
        row = await send(g, data, "hero", ())
        if typed:
            assert not row["facts"] and not row["dice"]
            assert any(m["kind"] == "send_modal" and "Lore" in m["title"] for m in effects.messages(row))
            if way == "fresh":
                (_, form), = offers(row)
                entry = answer(g, form, {"#0": "Sea legends"})
                await g.restart()
                prompt = await send(g, entry, "hero", (), old=True)
                assert not prompt["facts"] and not prompt["dice"]
                assert "Nothing was saved by this press." in effects.text(prompt)
                row = await send(g, answer(g, dict(offers(prompt))[key]), "hero", ())
                (_, form), = offers(row)
                value = g.views[form[:2]][0].value_input.default
                assert value == "Sea legends"
            else:
                value = "Sea legends"
            row = await submit(g, row, "hero", (), fields={"#0": value})
        else:
            assert data["choose"][0]["label"] == "Bow"
        if again:
            assert not row["facts"] and not row["dice"]
            assert effects.text(row) == "That choice is already saved."
        else:
            event, = effects.facts(row, "history")
            assert (event["hero"], event["kind"]) == (hero, "pulp_talent_choice")
            assert ("Sea legends" in event["newValue"] if typed else event["newValue"] == "Fast Load: Bow")

    if way == "used":
        g.require_player("peer")
        with changes(g, "old"):
            effects.refusal(await send(g, data, "peer", ()))
        await act(data)
        with changes(g, "old"):
            await act(data, again=True)
    previous = g.bot
    await g.restart()
    assert previous is not g.bot
    from cases._coc_receipts import refused_copy
    refused_copy(await send(g, data, "peer", (), old=True))
    restored = await send(g, data, "hero", (), old=True)
    assert "Nothing was saved by this press." in effects.text(restored)
    if way == "used":
        assert "Saved choice" in effects.text(restored)
        assert ("Sea legends" if typed else "Bow") in effects.text(restored)
    assert not restored["facts"] and not restored["dice"]
    assert ("Lore" if typed else "Fast Load") in effects.text(restored)
    fresh = dict(offers(restored))[key]
    assert fresh[-1] == "hero"
    await act(answer(g, fresh), again=way == "used")


async def bow(g):
    await prepare(g, "gateway_menus.campaign_talents_again", 1)
    target = locate(g, *award_key("choose"))
    assert target[-1] == "hero"
    data = answer(g, target)
    assert data["choose"][0]["label"] == "Bow"
    hero = g.reader.ids.get("hero", g.iid["hero"])
    # Keep both private prompts live. The old prompt came from talent_add.
    from cases.gateway_menus import labelled
    menu = await g.cmd("pulp talents")
    key, fast = labelled(menu, "Fast Load")
    await g.live_press(menu, key, fast)
    second = locate(g, *award_key("choose"))
    assert second[0] != target[0] and second[-1] == "hero"
    other = answer(g, second)
    assert other["choose"][0]["label"] == "Bow"
    from cases._coc_ways import displayed
    assert displayed(g, target) and displayed(g, second)
    data["gateway"] = other["gateway"] = True
    first = await send(g, data, "hero", ())
    event, = effects.facts(first, "history")
    assert (event["hero"], event["kind"], event["newValue"]) == (hero, "pulp_talent_choice", "Fast Load: Bow")
    assert displayed(g, second)
    row = await send(g, other, "hero", ())
    assert not row["facts"] and not row["dice"] and row["step"] == 5
    assert effects.text(row) == "That choice is already saved."
