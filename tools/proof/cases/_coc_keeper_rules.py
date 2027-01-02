"""Keeper Console rules, including the independent quiet/public choice on edits."""
from dataclasses import replace
from unittest.mock import patch

import screens
from cases._coc_changes import changes
from cases._coc_effects import facts, messages, refusal, text
from cases._coc_ways import answer, locate, send


def posted(g, row, version, *, log=False):
    public = [m for m in messages(row) if not m["private"]]
    assert len(public) == 1 and public[0]["channel"] == g.ch and "→" in str(public), row
    assert ("Lamp" if g.standard else "Masks") in public[0]["content"], row
    cid = g.reader.ids.get("campaign", g.cid)
    history, = [k for k in row["facts"] if k.startswith('history/')]
    keys = {history, f'campaign/{cid}/computed', f'rules/["{cid}",{version}]'}
    if log:
        keys.add(f'creation_log_off/["{cid}"]')
    assert keys == row["facts"].keys() and not row["dice"], row
    assert [(e["campaign"], e["kind"]) for e in facts(row, "history")] == [(cid, "rules")], row


async def switches(g):
    svc = g.r.CampaignService(g.db)
    other, = g.db.execute("SELECT campaign_id FROM campaign_records WHERE campaign_id<>?", (g.cid,)).fetchone()
    untouched = svc.channel_rules(other)
    before, original = svc.channel_rules(g.cid)
    label = "规则" if g.lang == "zh" else "Rules"
    g.require_player("peer")
    row = await send(g, dict(command="keeper panel", options={}), "peer", ())
    assert not row["facts"] and not row["dice"]
    assert all(m["private"] and m["to"] == "peer" and not m.get("controls") for m in messages(row))
    panel = await g.cmd("keeper panel", who=g.r.A)
    page = await g.press(panel, "=" + label, g.r.A)
    assert all(item.disabled for item in page.get(0)[0].children[:-1])
    assert str(g.r.K) in str(g.line["messages"])
    assert svc.channel_rules(g.cid) == (before, original)
    options = dict(critical_max=4, luck_spending=False, luck_cap=10, allow_other_ruleset=True, skill_cap=67,
                   experience_packages=False, age_modifiers=False, modern_game=True, mythos_hardened=True,
                   creation_log=False)
    if not g.standard:
        options.update(pulp_talents=3, pulp_avoid_death=False, pulp_halve_san=False, pulp_fumble_cost=25,
                       pulp_low_hp=True)
    expected = replace(original, **options, fumble="only_100", improvement_on="failure",
                       talent_pick="keeper" if g.standard else "player")
    with changes(g, "rules"), patch.object(g, "emit", wraps=g.emit) as emitted:
        await g.r.campaign_options(g, **options, fumble=True, improvement_on=True,
                                   **({} if g.standard else {"talent_pick": True}))
        assert svc.channel_rules(g.cid) == (before + 1, expected), g.line
        posted(g, emitted.call_args.args[0], before + 1, log=True)
        await g.restart()
        assert svc.channel_rules(g.cid) == (before + 1, expected)
        target = "pulp" if g.standard else "coc7e"
        await g.r.campaign_options(g, ruleset=target, creation_log=True,
                                   **({"talent_pick": True} if g.standard else {}))
        switched = replace(expected, ruleset=target, creation_log=True, talent_pick="player", luck_spending=g.standard)
        assert svc.channel_rules(g.cid) == (before + 2, switched)
        posted(g, emitted.call_args.args[0], before + 2, log=True)
        assert svc.channel_rules(other) == untouched


QUESTION = "Page.act,question=rules/campaign_rules//consequences/False/"
CONTROLS = {
    "open": ("open_rules", "Rules", "规则"),
    "choice": ("Page.choice.<locals>.pick", "ruleset", "规则体系"),
    "tick": ("Page.tick", "Tick to turn on", "勾选以开启"),
    "numbers": ("Page.act", "Numbers…", "数值…"),
    "submit": ("Numbers", "Numbers…", "数值…"),
    "save": ("Page.act", "Save", "保存"),
    "back": ("Page.act", "Back", "返回"),
    "confirm": (QUESTION, "Confirm", "确认"),
    "return": (QUESTION, "Back", "返回"),
}


def register_controls(show):
    for step, (callback, en, zh) in CONTROLS.items():
        for standard in (False, True):
            for chinese in (False, True):
                show("keeper.rules." + step, five, step, "engine.discord.campaign_rules." + callback,
                     zh if chinese else en, step, std=standard, zh=chinese)


async def five(g, check, way):
    action, caption, owner, choice, _, _, other, _ = check
    step = choice.outcome
    svc = g.r.CampaignService(g.db)
    target = "pulp" if g.standard else "coc7e"
    line = "大成功范围: 4" if g.lang == "zh" else "critical range: 4"
    named = step in ("confirm", "return")
    if named:
        await g.r.campaign_options(g, allow_other_ruleset=True)
        g.setup.append(["campaign_draft", "Finch"])
        g.game.prepare(g, g.setup[-1:])
    version, profile = svc.channel_rules(g.cid)
    switched = replace(profile, ruleset=target, luck_spending=g.standard or profile.luck_spending)

    def button(key):
        return "=" + CONTROLS[key][2 if g.lang == "zh" else 1]

    async def offer(page=None):
        if page is None:
            page = await g.keep("panel")
        if step != "open":
            if page.has(button("open")):
                page = await g.press(page, button("open"), g.r.K)
            if step == "submit":
                await g.press(page, button("numbers"), g.r.K)
            if step in ("save", "back"):
                await g.press(page, 1, g.r.K, selected(page))
            if named:
                page = await g.press(page, 0, g.r.K, target)
                await g.press(page, button("save"), g.r.K)
                assert "Finch" in str(g.line["messages"])
        address = locate(g, action, caption)
        assert address[-1] == owner, address
        data = answer(g, address, {"raw": line} if step == "submit" else None)
        if step in ("tick", "choice"):
            item = page.get(1 if step == "tick" else 0)[2]
            data["choose"] = screens.choices(item, selected(page) if step == "tick" else target)
        return data

    def selected(page):
        return tuple(o.value for o in page.get(1)[2].options if (o.default or o.value == "e:modern_game")
                     and not (step == "back" and o.value == "e:creation_log"))

    def quiet(row):
        messages(row)
        assert not row["facts"] and not row["dice"], row

    async def act(data):
        row = await send(g, data, owner, ())
        assert not row["dice"]
        if step in ("save", "confirm"):
            posted(g, row, version + 1)
            saved = switched if named else replace(profile, modern_game=True)
            assert svc.channel_rules(g.cid) == (version + 1, saved)
            assert g.posts.get(button("save"))[2].disabled
            return
        quiet(row)
        assert svc.channel_rules(g.cid) == (version, profile)
        if step == "numbers":
            assert messages(row)[-1]["kind"] == "send_modal"
        elif step == "back":
            assert g.posts.has(button("open"))
            expected = ("已勾选但未保存 — 现代游戏\n已取消勾选但未保存 — 创建日志\n规则 · 未按「保存」，已保存的选择未变。"
                        if g.lang == "zh" else "Ticked but not saved — modern game\nUnticked but not saved — creation log\n"
                        "Rules · You left without pressing Save. Your saved choices are unchanged.")
            assert text(row) == expected, row
        else:
            draft = g.posts.get(0)[0].draft
            expected = {"choice": switched, "tick": replace(profile, modern_game=True),
                        "submit": replace(profile, critical_max=4), "return": switched, "open": profile}[step]
            assert draft.values == {k: v for k, v in vars(expected).items() if k != "roll_visibility"}
            assert bool(draft.dirty) == (step != "open")

    with changes(g, "rules"):
        data = await offer()
        if way == "used":
            g.require_player(other)
            refusal(await send(g, data, other, ()))
            await act(data)
            quiet(await send(g, data, owner, ()))
        previous = g.bot
        await g.restart()
        assert previous is not g.bot
        restored = await send(g, data, owner, (), old=True)
        quiet(restored)
        assert g.posts.has(button("back")) and g.posts.get(button("save"))[2].disabled
        if step == "submit":
            field_label, opener = ("每行一个数值", "数值…") if g.lang == "zh" else ("One value per line", "Numbers…")
            assert f"> {field_label} · {line}" in text(restored)
            assert opener in text(restored) and not g.posts.get("=" + opener)[2].disabled
        if way == "fresh":
            page = g.posts
            if step == "open":
                page = await g.press(page, button("back"), g.r.K)
            await act(await offer(page))


async def visibility(g):
    g.setup.append(["reserves"])
    g.game.prepare(g, g.setup[-1:])
    await g.keep("panel")  # Observe the reserves fixture before measuring either command.
    hero = g.reader.ids.get("hero", g.iid["hero"])
    cid = g.reader.ids.get("campaign", g.cid)
    for quiet in (True, False):
        for command, options in (("adjust", dict(mp="-1")), ("change", dict(what="CON", value="+2"))):
            with changes(g, "keeper.visibility"):
                row = await send(g, dict(command="keeper " + command, options=dict(
                    investigator=g.name["hero"], quiet=quiet, **options)), "keeper", ())
            history, = [k for k in row["facts"] if k.startswith("history/")]
            notice, = [k for k in row["facts"] if k.startswith("notice/")]
            keys = {history, notice, f"campaign/{cid}/computed", f'hero/["{hero}"]'}
            if quiet:
                keys.add(history.replace("history/", "quiet/"))
            if command == "adjust":
                keys.add(f"hero/{hero}/computed")
            assert row["facts"].keys() == keys and not row["dice"], row
            public = [m for m in messages(row) if not m.get("private")]
            assert bool(public) != quiet and all(m["channel"] == g.ch for m in public)
            field, amount = ("mp", -1) if command == "adjust" else ("CON", 2)
            assert [(e["campaign"], e["hero"], e["field"], int(e["newValue"]) - int(e["oldValue"]))
                    for e in facts(row, "history")] == [(cid, hero, field, amount)], row


def register(add):
    for std in (True, False):
        for zh in (True, False):
            for function in (switches, visibility):
                add("keeper.rules." + function.__name__ + (".std" if std else ".pulp") + ("_zh" if zh else ""),
                    function, std=std, zh=zh)
