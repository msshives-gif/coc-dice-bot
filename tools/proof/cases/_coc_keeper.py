"""Console controls, history, rulings, party settings and grants."""
from cases._coc_effects import controls, facts, text


BASE = "apps.discord_bot.keeper."


async def panel(g, page):
    k = g.r.K
    if page == "request":
        for who in ("hero", "peer"):
            await g.press(await g.cmd("campaign leave", who=who), "confirm_button", who)
            await g.cmd("campaign join", g.name[who], who=who)
    if page == "remove":
        await g.submit(await g.press(await g.panel(), 1, k), k, label_input="Bruised")
    if page in ("history", "older", "revert"):
        await g.cmd("adjust", mp="-2", reason="Lantern")
        history = await g.press(await g.keep("panel"), "~团记录" if g.lang == "zh" else "~Campaign history", k)
        if page == "older":
            await g.press(history, "older_button", k)
        if page == "revert":
            await g.option(history, "revert_select", who=k)
    elif page in ("request", "roster"):
        await g.keep("panel")
    elif page == "player":
        await g.cmd("adjust", mp="2")
    else:
        detail = await g.panel()
        if page in ("adjust", "set", "change", "condition"):
            modal = await g.press(detail, {"change": 3, "condition": 1}.get(page, 0), k)
            if page == "set":
                await g.submit(modal, k, **{"#1": "6"})


async def party(g, page):
    k = g.r.K
    group = page.startswith("group")
    view = await g.keep("party", "Luck" if group or "award" in page else "SAN" if "loss" in page else "Spot Hidden")
    if page in ("hidden", "prompt", "group.pick"):
        await g.press(view, "pick", k, (str(g.iid["peer"]),))
        # Non-Luck picks only defer. The original edition is still on screen.
        if page != "group.pick":
            return view
    if page in ("loss", "award"):
        await g.press(view, page + "_button", k)
    if page in ("roll", "roll.loss", "roll.award", "which"):
        if page == "roll.loss":
            await g.submit(await g.press(view, "loss_button", k), k, loss="0/3")
        if page == "roll.award":
            await g.submit(await g.press(view, "award_button", k), k, award="1D6")
        await g.press(view, "pick", k, (str(g.iid["hero"]), str(g.iid["third"])))
        prompt = await g.press(view, "picked_button", k)
        if page == "which":
            await g.press(prompt, "roll_button", k)


def register(show):
    for std in (False, True):
        for zh in (False, True):
            def case(key, page, action, en, cn, **kw):
                show("keeper." + key, panel, page, action, cn if zh else en, "keeper." + key, std=std, zh=zh, **kw)

            name = "Bob" if std else "Ada"
            roster = BASE + "roster_views.RosterView._"
            for key, en, cn in (
                ("refresh", "Refresh", "刷新"), ("history", "Campaign history", "团记录"),
                ("pick", "Inspect an investigator…", "查看调查员…"),
                ("request", "Review a join request (Keeper)…", "审核加入请求（守秘人）…"),
            ):
                case("roster." + key, "request" if key == "request" else "roster", roster + key, en, cn,
                     other="third", index=int(key in ("pick", "request")))
            for key, en, cn in (
                ("adjust", "Adjust HP·MP·SAN·Luck (Keeper)", "调整 HP·MP·理智·幸运（守秘人）"),
                ("change", "Change sheet (Keeper)", "修改角色卡（守秘人）"),
                ("add_condition", "Add condition (Keeper)", "添加状态（守秘人）"),
                ("remove_condition", "Remove condition (Keeper)…", "移除状态（守秘人）…"),
                ("back", "Back", "返回"), ("refresh", "Refresh", "刷新"), ("sheet", "Sheet", "角色卡"),
                ("history", "History", "记录"),
            ):
                case("detail." + key, "remove" if key == "remove_condition" else "detail",
                     BASE + "keeper_views.DetailView._" + key, en, cn)
            for key, en, cn, fields in (
                ("adjust", "Adjust " + name, "调整 " + name, {"#0": "-2"}),
                ("change", f"Change {name}'s sheet", f"修改 {name} 的角色卡", {"what": "CON", "value": "61"}),
                ("condition", "Add condition (Keeper) — " + name, "添加状态（守秘人） — " + name,
                 {"label_input": "Bruised"}),
            ):
                action = BASE + "keeper_views." + key.title() + "Modal,stored=keeper." + key
                case("form." + key, key, action, en, cn, fields=fields)
            for key, en, cn in (
                ("pick", "Revert a change (Keeper)…", "撤销某项更改（守秘人）…"),
                ("refresh", "Refresh", "刷新"), ("older", "Older", "更早"), ("newer", "Newer", "更新"),
                ("back", "Back", "返回"),
            ):
                action = "engine.discord.history." + ("View._pick" if key == "pick" else "_press")
                case("history." + key, "older" if key == "newer" else "history", action, en, cn)
            for key, en, cn in (("confirm", "Confirm (Keeper)", "确认（守秘人）"), ("cancel", "Cancel", "取消")):
                base = "apps.discord_bot.posts.panels.ConfirmView._" + key
                case("revert." + key, "revert", "engine.discord.decisions._live,custom=jd:console", en, cn)
                case("set." + key, "set", base + ",stored=console", en, cn)
                handler = BASE + "adjust_commands.player_command.<locals>.accept"
                case("player." + key, "player", base + ",handler=" + handler,
                     "Set" if key == "confirm" else en, "设为" if key == "confirm" else cn, who="hero")
            show("keeper.reveal", "waiting.reveal.zh" if zh else "R.rolls.concealed-posted.rolls." +
                 ("7e" if std else "pulp"), 1, BASE + "sheet_and_check.PostConcealedView._post",
                 "公开结果" if zh else "Post it", "keeper.reveal", std=std, zh=zh)

        for chinese in (False, True):
            prompts_for(show, std, chinese)
    shortfall(show)


def prompts_for(show, std, zh):
    def prompt(key, page, action, en, cn, outcome, **kw):
        show("keeper.party." + key, party, page, action, cn if zh else en, "party." + outcome,
             std=std, zh=zh, **kw)

    view = BASE + "party_views."
    for key, page, en, cn in (
        ("bp", "settings", "Bonus or penalty dice (none)", "奖励或惩罚骰（无）"),
        ("diff", "settings", "Difficulty (Regular)", "难度（常规）"),
        ("picked", "settings", "Pick investigators", "选择调查员"),
        ("group", "group", "Group Luck roll", "团队幸运检定"),
        ("group", "group.pick", "Group Luck: lowest of those picked", "团队幸运：所选者中最低"),
        ("hidden", "hidden", "Roll it hidden", "暗骰"),
        ("prompt_all", "settings", "Prompt everyone", "提示全员"),
        ("prompt_picked", "prompt", "Prompt picked", "提示所选"),
        ("set_award", "settings.award", "Set an award", "设置奖励"),
        ("set_loss", "settings.loss", "Set the loss", "设置损失"),
    ):
        outcome = page if key == "group" else key
        setting = key in ("bp", "diff", "picked")
        prompt("settings" if setting else outcome, page, view + "ReadoutView._" + key, en, cn, outcome,
               index=int(setting), feed=(2, 3) if key == "hidden" else ())
    for key, en, cn, fields in (("award", "Luck award for this prompt", "本次提示的幸运奖励", {"award": "1D6"}),
                                ("loss", "Sanity loss for this prompt", "本次提示的理智损失", {"loss": "0/3"})):
        prompt(key, key, view + key.title() + "Modal", en, cn, key, fields=fields)
    prompts = BASE + "party_prompts."
    prompt("which", "which", prompts + "KeeperWhichView._picked", "Whose roll?", "替谁掷？", "which",
           index=1, feed=(2, 3))
    # Both invitees can answer for themselves. Peer was not invited.
    for key, cls, en, cn in (("roll", "PromptView._roll", "Roll", "掷骰"),
                             ("roll.loss", "PromptView._roll,stored=party", "Roll", "掷骰"),
                             ("roll.award", "AwardPromptView._roll,stored=party", "Roll my award", "掷我的奖励")):
        prompt(key, key, prompts + cls, en, cn, key, who="hero", alternate="third",
               feed=(3,) if key == "roll.award" else (2, 3))


def shortfall(show):
    magic = BASE + "magic_point_shortfall.MagicChoice."
    for amount, std, zh, source in (
        (11, False, False, "A.typed.both.pulp.full"), (12, False, False, "A.typed.both.pulp.above"),
        (12, True, False, "A.typed.both.7e.below"), (13, True, False, "A.typed.both.7e.full-13"),
        (24, False, False, "A.typed.both.pulp.below"), (25, False, False, "A.typed.both.pulp.full-25"),
        (3, True, False, "B.short-zero.answer-1"), (3, False, False, "B.shortfall.answer-1"),
        (5, True, False, "A.typed.both.7e.full"), (6, True, False, "A.typed.both.7e.above"),
        (7, False, False, "A.typed.both.fail"), (12, False, True, "A.typed.pay.zh"),
        (3, False, True, "B.shortfall.zh"),
    ):
        show("keeper.pay" + str(amount), source, 1, magic + "pay,stored=magic",
             f"支付 {amount} 点生命值" if zh else f"Pay {amount} HP", "keeper.pay", who="hero", std=std, zh=zh)
        if amount == 3:
            show("keeper.zero", source, 1, magic + "stop_at_zero,stored=magic",
                 "魔法值降至 0 即止" if zh else "Stop at 0 MP", "keeper.zero", who="hero", std=std, zh=zh)


def check(g, row, outcome, data):
    import re
    from cases._coc_effects import messages

    key = outcome.removeprefix("keeper.")
    cid = g.reader.ids.get("campaign", g.cid)
    heroes = {seat: g.reader.ids.get("hero", iid) for seat, iid in g.iid.items()}
    seat = "hero"
    if key.startswith("peer.form."):
        seat = "third" if g.standard else "peer"
        key = key.removeprefix("peer.")
        assert g.name[seat] in data["submit"]["title"]
    name, hero = g.name[seat], heroes[seat]
    camp = "Lamp" if g.standard else "Masks"
    pick = data.get("choose", [{}])[0].get("label", "")
    events = facts(row, "history")
    assert all(e["campaign"] == cid for e in events)
    questions = [q for q in facts(row, "decision") if "kind" in q]
    if key in ("party.bp", "party.diff", "party.picked"):
        assert not row["facts"] and not row["dice"] and [m["kind"] for m in row["messages"]] == ["defer"]
        address = data["press"]
        view = g.views[address["post"], address["edition"]][0]
        if key == "party.picked":
            assert [g.name[s] for s in g.players if g.iid[s] in view.picked] == [pick.split()[0]]
        elif key == "party.diff":
            assert pick in ("Hard", "困难") and view.difficulty == "hard"
        else:
            assert pick in ("1 penalty die", "1 颗惩罚骰") and view.bp == -1
        return
    visible = messages(row)
    body = str(visible)
    labels = [c.get("label") or c.get("placeholder") for c in controls(row)]
    titles = [embed.get("title", "") for m in visible for embed in m.get("embeds", [])]
    assert not any("⚠️" in (m.get("content") or "") for m in visible if not events and not questions), body
    if key in ("roster.refresh", "detail.back", "history.back"):
        assert any(camp in t for t in titles) and all(n in body for n in g.name.values()) and len(labels) >= 3
    elif key in ("roster.history", "detail.history", "history.refresh", "history.older", "history.newer"):
        assert any((name if key == "detail.history" else camp) in t and ("History" in t or "记录" in t)
                   for t in titles), titles
        if key.startswith("history."):
            assert ("Lantern" in body) == (key != "history.older")
            assert ("Newer" in labels or "更新" in labels) == (key == "history.older")
    elif key in ("roster.pick", "detail.refresh"):
        assert (pick or name) in titles and len(labels) >= 7
    elif key == "roster.request":
        seat, = [s for s in g.players if g.name[s] in pick]
        assert g.name[seat] in body and len(labels) == 3
        assert any(q["campaign"] == cid and q["hero"] == heroes[seat] and q["kind"] == "join" for q in questions)
    elif key == "detail.sheet":
        assert name in body and titles and len(labels) >= 2 and all(m["private"] for m in visible)
    elif key.startswith("detail.") and key != "detail.remove_condition":
        kind = "keeper." + key.split(".")[1].removeprefix("add_")
        assert any(m["kind"] == "send_modal" and name in m["title"] for m in visible)
        assert any(q["kind"] == kind and q["hero"] == hero and q["campaign"] == cid for q in questions)
    elif key in ("history.pick", "detail.remove_condition", "form.adjust"):
        assert len(labels) == 2 and name in body
        q, = [q for q in questions if q["kind"] == "console" and q["campaign"] == cid]
        if key == "history.pick":
            assert "Lantern" in body and q["event"] and q["event"] in pick, (pick, q)
        else:
            assert q["hero"] == hero
            if key == "form.adjust":
                assert q["snapshot"]["data"]["raw"]["hp"] == "-2"
            else:
                assert "Bruised" in body and pick == "Bruised"
    elif key.endswith(".cancel"):
        assert not events and ("Cancelled" in body or "取消" in body)
        if key != "player.cancel":
            assert any(q["status"] == "withdrawn" and q["campaign"] == cid for q in questions)
    elif key in ("player.confirm", "set.confirm", "revert.confirm"):
        expected = {"player.confirm": ("9", "2"), "set.confirm": ("9", "6"), "revert.confirm": ("7", "9")}[key]
        assert [(e["hero"], e["field"], e["oldValue"], e["newValue"]) for e in events
                if not e["revertedByEvent"]] == [(hero, "mp", *expected)], events
    elif key in ("form.condition", "form.change", "reveal"):
        assert events and all(e["hero"] == hero and e["actorUser"] == str(g.r.K) for e in events), events
        if key == "form.condition":
            assert [(e["kind"], e["newValue"]) for e in events] == [("condition_add", "Bruised")]
        elif key == "form.change":
            assert any(e["field"] == "CON" and e["newValue"] == "61" for e in events), events
        else:
            assert events[0]["kind"] == "concealed_post" and events[0]["ref"]
            assert any(not m["private"] and m["channel"] == g.ch and name in str(m) for m in visible)
    elif key in ("pay", "zero"):
        price = int(re.search(r"\d+", data["press"]["label"])[0])
        assert any(q["kind"] == "magic" and q["campaign"] == cid and q["hero"] == hero
                   and q["answer"] == ("pay" if price else "stop") for q in questions)
        if price == 7 or price == 3 and g.standard:
            kind = "typed.resist" if price == 7 else "typed.zero"
            assert any(q["kind"] == kind and q["hero"] == hero and q["snapshot"]["data"]["short"] == price
                       for q in questions)
        else:
            assert all(e["hero"] == hero for e in events)
            if price:
                hit, = [e for e in events if e["magicDamage"]]
                assert hit["magicDamage"] == price and int(hit["newValue"]) == max(0, int(hit["oldValue"]) - price)
            else:
                assert any(e["field"] == "mp" and e["newValue"] == "0" for e in events)
                assert not any(e["magicDamage"] for e in events)
    elif key in ("party.set_loss", "party.set_award"):
        title = "Sanity loss" if key.endswith("loss") else "Luck award"
        if g.lang == "zh":
            title = "理智损失" if key.endswith("loss") else "幸运奖励"
        assert any(m["kind"] == "send_modal" and title in m["title"] for m in visible)
    elif key in ("party.award", "party.loss"):
        expected = "1D6" if key == "party.award" else "0/3"
        assert expected in text(row) and getattr(g.views[data["submit"]["post"], data["submit"]["edition"]][0].panel,
                                                 key.split(".")[1]) == expected
    elif key in ("party.prompt_picked", "party.prompt_all", "party.group", "party.group.pick"):
        seats = {"party.prompt_all": set(g.players), "party.group": {"hero"}}.get(key, {"peer"})
        post, = [m for m in visible if not m["private"]]
        assert post["channel"] == g.ch and labels in (["Roll"], ["掷骰"])
        assert set(post["mentions"]["users"]) == {g.uid(s) for s in seats}, post
        assert all(g.name[s] in post["content"] for s in seats)
    elif key == "party.roll.award":
        assert row["dice"] and [(e["hero"], e["field"], e["oldValue"], e["newValue"]) for e in events] == [
            (heroes[row["actor"]], "luck", "50", "53")], events
    elif key in ("party.roll", "party.roll.loss", "party.which", "party.hidden"):
        seat = "peer" if key.endswith("hidden") else row["actor"]
        if key == "party.which":
            seat, = [s for s in g.players if g.name[s] == pick]
        roll, = [r for r in facts(row, "roll") if "natural" in r]
        assert row["dice"] and roll["natural"] == 32 and roll["hero"] == heroes[seat] and roll["campaign"] == cid
        assert roll["subjectKey"] == ("SAN" if key.endswith("loss") else "spot_hidden")
        assert roll["visibility"] == ("private" if key.endswith("hidden") else "public")
    else:
        raise ValueError(key)


async def proxy(g):
    """The Keeper can roll on behalf of an invited player. Name a specific one."""
    from cases._coc_ways import answer, locate, send

    g.setup.append(["reserves"])
    g.game.prepare(g, g.setup[-1:])
    await party(g, "which")
    label = "替谁掷？" if g.lang == "zh" else "Whose roll?"
    target = locate(g, BASE + "party_prompts.KeeperWhichView._picked", label)
    choice = answer(g, target, option=1)
    assert choice["choose"][0]["label"] == g.name["third"]
    row = await send(g, choice, "keeper", (2, 3))
    check(g, row, "party.which", choice)

