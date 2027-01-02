"""Phone rehearsal. Check the wording on the delivered posts and the sheet after leaving them."""
from unittest.mock import patch

from cases import _coc_keeper
from cases.talent_safety import firearm, opened
from cases.talent_steps import held, hero, no_partial_hint, tick, text


def description(g):
    return next(m["embeds"][0]["description"] for m in g.line["messages"] if m.get("embeds"))


def content(g):
    return next(m["content"] for m in g.line["messages"] if m.get("content"))


async def lists(g):
    page = await opened(g)
    zh = g.lang == "zh"
    assert description(g) == (
        "**天赋** · 已勾选：0/2 项。\n从列表中共勾选 2 项，再按**选取**。\n按**杂项天赋 ›**查看其他列表。" if zh else
        "**Talents** · Ticked: 0 of 2.\nTick 2 in total from the lists, then press **Take**.\n"
        "More lists under **Miscellaneous talents ›**."), description(g)
    turn = page.get("later_button")[2]
    assert not turn.disabled and turn.style.value == 2
    page = await tick(g, page, "physical", "Keen Vision")
    hint = "再勾选 1 项，或按「选取」保存当前选择。" if zh else "Tick 1 more, or press Take to save your selection."
    assert hint in description(g).splitlines(), description(g)
    assert ("• **Keen Vision**：" if zh else "• **Keen Vision**: ") + "Bonus die on Spot Hidden rolls." in description(g)
    assert description(g).count("Keen Vision") == 1
    assert not held(g) and page.get("take_button")[2].style.value == 3


async def lead(g, fix):
    from cases._step_colours import focus
    from cases.review_fixes import press_fix, review
    from cases.talent_steps import start

    if fix:
        page = await g.press(await start(g), "roll_button", feed=g.r.ROLLS)
        await g.r.accountant(g, await g.edit(g.r.HERO))
        page = await press_fix(g, await review(g), "talents:count")
    else:
        page = await opened(g)
    onward = "review_button" if fix else "next_button"
    for count, names in enumerate(((), ("Keen Vision",), ("Keen Vision", "Quick Healer"))):
        if count:
            page = await tick(g, page, "physical", *names)
            assert ("Tick 1 more, or press Take" in description(g)) == (count == 1)
            assert not page.get("take_button")[2].disabled
            page = await g.press(page, "take_button")
        assert len(held(g)) == count
        assert ("Tick 2 in total" in description(g)) == (count == 0)
        assert ("Tick 1 more from the lists, then press **Take**." in description(g)) == (count == 1)
        turn = page.get("later_button")[2]
        assert not turn.disabled and turn.style.value == 2
        focus(page, None if count < 2 else onward, onward)


async def lowered_take(g):
    page = await tick(g, await opened(g), "physical", "Keen Vision", "Quick Healer")
    assert not page.get("take_button")[2].disabled
    await g.r.campaign_options(g, pulp_talents=1)
    page = await g.press(page, "take_button")
    assert text(g).count("Untick 1") == 1 and page.get("take_button")[2].disabled and not held(g)
    no_partial_hint(g)
    page = await tick(g, page, "physical", "Keen Vision")
    await g.press(page, "take_button")
    assert held(g) == {"keen_vision": None}


async def leave(g):
    page = await tick(g, await opened(g), "physical", "Keen Vision")
    saved = await g.press(page, "take_button")
    assert ("从列表中再勾选 1 项，再按**选取**。" if g.lang == "zh" else "Tick 1 more from the lists") in description(g)
    page = await tick(g, saved, "physical", "Quick Healer")
    await g.press(page, "step_menu", value="sheet")
    assert content(g) == (
        "已勾选但未选取 — Quick Healer\n已取消勾选但未保存 — Keen Vision\n天赋 · 已保存的选择未变。" if g.lang == "zh" else
        "Ticked but not taken — Quick Healer\nUnticked but not saved — Keen Vision\n"
        "Talents · Your saved choices are unchanged."), content(g)
    assert held(g) == {"keen_vision": None}


async def proposal(g):
    zh = g.lang == "zh"
    page = await tick(g, await opened(g), "physical", "Keen Vision")
    page = await tick(g, await g.press(page, "take_button"), "physical")
    page = await tick(g, page, "combat", "Fast Load")
    page = await tick(g, await g.press(page, "later_button"), "miscellaneous", "Gadget")
    before = hero(g).rev
    question = await g.press(page, "take_button")
    assert content(g) == (
        "**Morgan · 第 3/7 步 · 天赋**\n回答最后一题后将保存 Fast Load, Gadget 和你的答案。\n"
        "保存将移除 Keen Vision 及相关的已保存选项。\n跳过此项后只保留 Gadget。\n"
        "取消会放弃本次所有答案，返回列表并保留原来的勾选。\n**Fast Load** 需要选择：选择它对应的技能。" if zh else
        "**Morgan · Step 3 of 7 · Talents**\nThe last answer saves these talents with your choices — Fast Load, Gadget.\n"
        "Saving will remove Keen Vision, including any saved choices.\nIf you skip this one, only Gadget will remain.\n"
        "Cancel discards all pending answers and returns to your ticks.\n**Fast Load** needs a choice: pick the skill it is for."
    ), content(g)
    second = await g.option(question, 0)
    form = await g.press(second, "=输入…" if zh else "=Type it…")
    back = await g.press(second, "=取消" if zh else "=Cancel")
    assert back.has("earlier_button") and held(g) == {"keen_vision": None}
    assert [o.label for o in back.get("table_selects.miscellaneous")[2].options if o.default] == ["Gadget"]
    first = await g.press(back, "earlier_button")
    assert [o.label for o in first.get("table_selects.combat")[2].options if o.default] == ["Fast Load"]
    assert not any(o.default for o in first.get("table_selects.physical")[2].options)
    await g.submit(form, value_input="Radio")
    assert hero(g).rev == before and held(g) == {"keen_vision": None}
    retry = await g.press(first, "take_button")
    assert retry.has("=跳过Fast Load" if zh else "=Skip Fast Load")
    await g.restart()
    await g.dead(retry, "=取消" if zh else "=Cancel", "hero", True)
    assert hero(g).rev == before and held(g) == {"keen_vision": None}


async def cancelled_roll(g, stale):
    await g.r.campaign_options(g, pulp_talents=1)
    page = await tick(g, await opened(g), "combat", "Fast Load")
    saved = await firearm(g, await g.press(page, "take_button"), "Handgun")
    page = await tick(g, saved, "combat")
    assert "remove Fast Load" in description(g)
    question = await g.press(page, "random_button", feed=(4, 2))
    assert "remove Fast Load" in content(g) and "Gadget" in content(g)
    if stale:
        other = await g.press(await g.edit(g.r.HERO), "talents_button")
        other = await tick(g, other, "combat")
        other = await tick(g, other, "physical", "Quick Healer")
        assert "remove Fast Load" in description(g)
        await g.press(other, "take_button")
    before = hero(g).rev
    back = await g.press(question, "=Cancel")
    assert hero(g).rev == before and not g.line["dice"]
    if stale:
        assert held(g) == {"quick_healer": None} and back.get("take_button")[2].disabled
        assert [o.label for o in back.get(0)[2].options if o.default] == ["Quick Healer"]
    else:
        assert held(g) == {"fast_load": "handgun"} and "remove Fast Load" in description(g)
        assert not any(o.default for menu in back.get(0)[0].table_selects.values() for o in menu.options)
    await g.restart()
    await g.dead(question, "=Cancel", "hero", True)
    assert hero(g).rev == before and held(g) == ({"quick_healer": None} if stale else {"fast_load": "handgun"})


async def reduced(g):
    page = await tick(g, await opened(g), "physical", "Keen Vision")
    page = await tick(g, page, "mental", "Lore")
    question = await g.press(page, "take_button")
    await g.r.campaign_options(g, pulp_talents=0)
    page = await g.press(question, "=Cancel")
    assert not held(g) and text(g).count("Untick 2") == 1
    assert [o.label for menu in page.get(0)[0].table_selects.values() for o in menu.options if o.default] == [
        "Keen Vision", "Lore"]


async def hidden(g):
    page = await _coc_keeper.party(g, "hidden")
    await g.press(page, "hidden_button", g.r.K, feed=(2, 3))
    await g.press(page, "diff_select", g.r.K, "hard")
    assert page.get("diff_select")[0].difficulty == "hard"
    expected = (
        "此提示已掷过暗骰。\nErin · #⟨shown-1⟩ Spot Hidden (trained) 60（常规）：32 常规成功\n"
        "每次结果均按原难度判定，不会改变。要进行新的掷骰，请打开 `/keeper party`。\n"
        "稍后可在此频道用 `/rolls` 的 `code` 选项查看 #⟨shown-1⟩。" if g.lang == "zh" else
        "Already rolled on this prompt.\nErin · #⟨shown-1⟩ Spot Hidden (trained) 60 (Regular): 32 Regular success\n"
        "Each result stands at its original difficulty. For a new roll, open `/keeper party`.\n"
        "To look up #⟨shown-1⟩ later, use `/rolls` here with the `code` option.")
    g.require_player("peer")
    with patch.object(g, "emit", wraps=g.emit) as emitted:
        await repeat(g, page, expected, emitted)


async def repeat(g, page, expected, emitted):
    for restarted in (False, True):
        if restarted:
            await g.restart()
        for who in ("peer", g.r.A, g.r.K):
            if restarted:
                await g.dead(page, "hidden_button", who, True)
            else:
                await g.press(page, "hidden_button", who)
            row = emitted.call_args.args[0]
            assert not row["facts"]
            assert all(m["private"] for m in row["messages"])
            message = row["messages"][-1]
            assert not g.line["dice"]
            if who == g.r.K:
                assert message["to"] == "keeper" and message["content"] == "⚠️ " + expected, content(g)
            else:
                assert "shown-1" not in str(row["messages"]) and "Spot Hidden" not in message["content"]
                assert "32 Regular success" not in text(g) and "32 常规成功" not in text(g)


async def recovered(g, page):
    await g.restart()
    with patch.object(g, "emit", wraps=g.emit) as emitted:
        await g.dead(page, "hidden_button", g.r.K, True)
        row = emitted.call_args.args[0]
    assert not row["facts"] and not row["dice"]
    assert all(m["private"] for m in row["messages"])
    # Handles in the tape expand the six-character codes. Measure the actual sends.
    clear, *answers = row["messages"]
    status, = clear["controls"]
    assert clear["kind"] == "edit_message" and status["disabled"]
    en, zh = "Out of date. Continue below.", "界面已过期。请在下方继续。"
    assert status["label"] == {"en": en, "zh": zh, "both": f"{en} / {zh}"}[row["language"]]
    assert answers and all(m["kind"] == "followup" for m in answers)
    assert all(m["to"] == "keeper" for m in row["messages"])
    raw = [m["content"] for m in g.line["messages"]]
    assert raw and all(len(part) <= 2000 for part in raw)
    return [m["content"] for m in answers]


async def reverse(g):
    page = await _coc_keeper.party(g, "hidden")
    labels = [o.label for o in page.get("pick")[2].options]
    assert labels.index("Ada 60") < labels.index("Erin 60"), labels
    await g.press(page, "hidden_button", g.r.K, feed=(2, 3))
    await g.press(page, "pick", g.r.K, (str(g.iid["hero"]),))
    await g.press(page, "hidden_button", g.r.K, feed=(5, 9))
    answer = "\n".join(await recovered(g, page))
    assert "Erin · #⟨shown-1⟩ Spot Hidden (trained) 60 (Regular): 32 Regular success" in answer, answer
    assert "Ada · #⟨shown-2⟩ Spot Hidden (trained) 60 (Regular): 95 Failure" in answer, answer


async def full_party(g):
    guests = ["Twin *A*"] * 2 + [f"Guest {i}" for i in range(20)]
    g.setup.append(["crowded_cast", guests])
    g.game.prepare(g, g.setup[-1:])
    page = await g.keep("party", "Spot Hidden")
    options = page.get("pick")[2].options
    assert len(options) == 25
    for option in options:
        await g.press(page, "pick", g.r.K, (option.value,))
        await g.press(page, "hidden_button", g.r.K, feed=(2, 3))
    await g.cmd("language", g.r.play.choice("both"), who=g.r.K)
    parts = await recovered(g, page)
    assert len(parts) > 1
    lines = "\n".join(parts).splitlines()
    for i, option in enumerate(options, 1):
        name = option.label.rsplit(" ", 1)[0]
        en = zh = name
        if name == "Twin *A*":
            number = g.reader.ids.get("hero", option.value)
            en = rf"Twin \*A\* · Investigator #⟨{number}⟩"
            zh = rf"Twin \*A\* · 调查员 #⟨{number}⟩"
        for label, result in ((en, "(Regular): 32 "), (zh, "（常规）：32 ")):
            assert any(f"{label} · #⟨shown-{i}⟩ Spot Hidden" in line and result in line for line in lines), (i, label, lines)


async def luck(g):
    g.talent("heavy_hitter")
    await g.check("Brawl", 8, weapon="unarmed")
    assert description(g).splitlines()[-1] == (
        "💪 **Ada** · 重击手 · 检定 #1。在**掷伤害**前用 `/pulp talent_luck talent:heavy_hitter`，"
        "仅在确认页的检定编号与本次一致时按**确认**，支付 10 点幸运，增加一个伤害骰。" if g.lang == "zh" else
        "💪 **Ada** · Heavy Hitter · Roll #1. Use `/pulp talent_luck talent:heavy_hitter` and press **Confirm** "
        "only if the roll number on the confirmation matches this roll. Pay 10 Luck for an extra die before **Roll damage**."
    ), description(g)


def register(add):
    for case in (lists, leave, proposal, hidden, luck):
        for language in ("en", "zh"):
            add(f"{case.__name__}.{language}", case, zh=language == "zh")
    add("cancel_roll", cancelled_roll, False)
    add("cancel_stale", cancelled_roll, True)
    add("reduced", reduced)
    add("lead", lead, False)
    add("lead_fix", lead, True)
    add("lowered_take", lowered_take)
    add("reverse", reverse)
    add("full_party", full_party, std=True)
