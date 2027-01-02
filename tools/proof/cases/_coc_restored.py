"""Press the address of the replacement published by recovery, including surviving siblings."""


def register(show):
    def wire(name, source, step, label, stored="", owner="keeper", std=False, zh=False, **kw):
        action = "discord.ui.item.Item.callback" + (",stored=" + stored if stored else "")
        group = "combat" if name in ("handgun", "tick") and not zh else "restored"
        show(group + "." + name, source, step, action, label, "restored." + name,
             who=owner, other="third", std=std, zh=zh, **kw)

    for std in (False, True):
        rules = "7e" if std else "pulp"
        for zh in ((False,) if std else (False, True)):
            if zh:
                source = "witness_play.combat.护甲_守秘人.pulp_zh.fresh"
            elif std:
                source = "witness_play.combat.armour_between_the_attack_and_the_targ.std.fresh"
            else:
                source = "witness_play.combat.armour_between_the_attack_and_the_targ.pulp.fresh"
            # Step 4 challenges the expired form as a bystander. Only the Keeper's submit publishes the post.
            step = 5
            for key, en, cn in (("target", "Apply to… (Keeper)", "结算给……（守秘人）"),
                                ("armour", "Armour (Keeper)", "护甲（守秘人）")):
                wire(key, source, step, cn if zh else en, "damage.post", std=std, zh=zh, alternate="assistant")
            for key, en, cn in (("tick", "Tick Submachine Gun (yours)", "标记冲锋枪成长（本人）"),
                                ("luck", "Spend Luck on a roll…", "对某次掷骰花费幸运…")):
                at = source if zh or key == "luck" else "R.fight.auto.old." + rules
                wire(key, at, step if at == source else 3,
                     cn if zh else en, owner="peer", std=std, zh=zh)
            table = ("witness_play.tables.掷躁狂症_守秘人.pulp_zh.fresh" if zh else
                     "witness_play.tables.roll_a_mania_keeper.std.fresh" if std else "table_posts.restart.pick")
            published = 4 if zh or std else 3
            wire("result", table, published, "查看结果" if zh else "View result", "table",
                 std=std, zh=zh, alternate="assistant")
            wire("condition", table, published, "添加为状态（守秘人）" if zh else "Add as condition (Keeper)",
                 "table.mark", std=std, zh=zh, alternate="assistant")
        wire("handgun", "R.fight.shots-pick.old." + rules, 5, "Tick Handgun (yours)", owner="peer", std=std)
        wire("robbed", "table_posts.restart.robbed" + (".std" if std else ""), 3, "View result", "table",
             owner="hero", std=std)
    for std, suffix, label in ((True, "std", "Which mania?"), (False, "pulp_zh", "哪种躁狂症？")):
        show("tables.mania_form", "witness_play.restored.condition." + suffix + ".fresh", 6,
             "engine.discord.decisions._Form,stored=table.mark", label, "restored.mania_form",
             std=std, zh=not std, fields={"line": "Station clocks"}, alternate="assistant")
    wire("crisis", "table_posts.restart.crisis", 3, "View result", "amnesia", "hero")
    wire("crisis", "witness_play.tables.more.crisis.pulp_zh.fresh", 6, "查看结果", "amnesia", "hero", zh=True)
    wire("old_result", "table_posts.old.crisis", 3, "View result", owner="hero")
    wire("old_condition", "table_posts.old.pick", 3, "Add as condition (Keeper)")
    wire("phobia", "table_posts.old.named", 4, "Roll a phobia (Keeper)", "table", alternate="assistant")
    for person, left, right in (("Ada", "Alert", "Lore"), ("Ada", "Quick Healer", "Strong Willed"),
                                ("Morgan", "Beady Eye", "Strong Willed")):
        for talent, chosen in ((left, right), (right, left)):
            other = f"add_{chosen}_to_{person}".lower().replace(" ", "_")
            wire((person + "_" + talent).lower().replace(" ", "_"),
                 f"witness_play.tables.{other}.pulp.fresh", 7 if person == "Morgan" else 4,
                 f"Add {talent} to {person}", "table", "hero")


async def apply_once(g, row, owner):
    from cases._coc_effects import controls, facts, inert, messages
    from cases._coc_ways import answer, recovered, send

    menu, = controls(row)
    assert messages(row)[0]["private"] and messages(row)[0]["to"] == owner
    target = recovered(row, {menu["placeholder"]})
    pick = answer(g, target)
    assert pick["choose"][0]["label"] == g.name["hero"]
    applied = await send(g, pick, owner, ())
    if g.lang == "zh":
        # The sweep has three distinct targets. Choose the first volley.
        assert [q["kind"] for q in facts(applied, "decision") if q.get("status") == "open"] == ["damage.auto"]
        pick = answer(g, recovered(applied, {""}))
        applied = await send(g, pick, owner, ())
        pick = answer(g, recovered(applied, {"承受原伤害"}))
        owner = "hero"
        applied = await send(g, pick, owner, ())
    damage, = facts(applied, "damage")
    assert damage["armour"] == 2 and damage["roll"] == g.reader.ids.get("roll", 1)
    hero = g.reader.ids.get("hero", g.iid["hero"])
    hp = [7, 1, 0] if g.standard else [24, 19, 14] if g.lang == "zh" else [24, 18, 14, 11]
    assert [(e["hero"], int(e["oldValue"]), int(e["newValue"]))
            for e in facts(applied, "history") if e["field"] == "hp"] == [
                (hero, before, after) for before, after in zip(hp, hp[1:])]
    repeat = await send(g, pick, owner, ())
    inert(repeat)
    assert not repeat["facts"]


def check(g, row, outcome, data):
    from cases._coc_effects import controls, facts, messages, text
    from cases._coc_lists import sheet

    key = outcome.removeprefix("restored.")
    actor = row["actor"]
    body = text(row)
    buttons = controls(row)
    questions = [q for q in facts(row, "decision") if q.get("kind")]
    cid = g.reader.ids.get("campaign", g.cid)
    peer = g.reader.ids.get("hero", g.iid["peer"])
    first = g.reader.ids.get("roll", 1) if key in ("target", "armour", "handgun", "tick", "luck") else None
    assert bool(row["dice"]) == (key == "phobia")
    if key == "mania_form":
        assert any(e["kind"] == "condition_add" and e["hero"] == g.reader.ids.get("hero", g.iid["hero"])
                   and e["campaign"] == cid and "Station clocks" in e["newValue"] for e in facts(row, "history"))
    elif key in ("target", "armour"):
        assert [(q["kind"], q["campaign"], q["roll"], q["audience"], q["status"]) for q in questions] == [
            ("damage." + key, cid, first, "keeper", "open")]
        assert buttons and messages(row)[0]["to"] == actor
        if key == "target":
            assert {p[0] for p in questions[0]["snapshot"]["data"]["people"]} == {
                g.reader.ids.get("hero", i) for i in g.iid.values()}
        else:
            assert messages(row)[0]["kind"] == "send_modal" and "0-99" in buttons[0]["label"]
    elif key in ("handgun", "tick"):
        assert [(v["hero"], v["skillKey"], v["roll"]) for v in facts(row, "tick")] == [
            (peer, "handgun" if key == "handgun" else "submachine_gun", first)]
    elif key == "luck":
        assert actor == "peer" and messages(row)[0]["to"] == actor
        if g.lang == "zh":
            options = buttons[0]["options"]
            assert len(options) == 3 and all(f"第 {i} 组" in o["label"] and "44" in o["label"]
                                             for i, o in enumerate(options, 1))
        else:
            assert [(q["kind"], q["hero"], q["roll"], q["user"]) for q in questions] == [
                ("luck", peer, first, str(g.uid("peer")))]
            assert buttons[0]["label"] == "Hard: −1 Luck"
    elif key in ("condition", "old_condition"):
        title = "哪种躁狂症？" if g.lang == "zh" else "Which mania?" if g.standard else "Which phobia?"
        assert any(m["kind"] == "send_modal" and m["title"] == title and m["to"] == actor for m in messages(row))
    elif key in ("result", "phobia", "crisis", "old_result", "robbed"):
        expected = {"result": "躁狂症" if g.lang == "zh" else "Manias" if g.standard else "Phobias",
                    "phobia": "Phobias", "robbed": "Treasured", "crisis": "天赋恢复" if g.lang == "zh" else "talents",
                    "old_result": "talents"}[key]
        assert expected in body and g.name["hero"] in body
        if key == "phobia":
            assert any(q["status"] == "answered" and q["hero"] == g.reader.ids.get("hero", g.iid["hero"])
                       for q in questions)
        else:
            assert not facts(row, "history")
    else:
        person, skill = key.split("_", 1)
        assert [(t["hero"], t["talentKey"]) for t in facts(row, "talent")] == [(sheet(g, person.title()), skill)]

