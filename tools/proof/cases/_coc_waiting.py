"""Waiting ranges and the distinct Resume handlers that they lead back to."""


def live_action(owner):
    return ("apps.discord_bot.play.luck.pulp_views." +
            ("start_spend,stored=spend" if owner == "hero" else "keeper_luck_recovery,stored=campaign.luck"))


async def current(g, owner, way):
    """Pair each retired address with a current Resume for the same account.
    Migrated campaign and history questions now go straight to confirmation.
    Use a current Luck confirmation to get a real bound Resume in both locales.
    """
    from cases._coc_ways import answer, locate, send
    from cases._coc_table import finish

    if owner == "hero":
        roll = await g.cmd("check", "Submachine Gun", weapon="Tommy gun", feed=(6, 9))
        question = await g.press(roll, 0)
        outcome = "waiting.jam"
    else:
        question = await g.keep("luck_recovery")
        outcome = "waiting.campaign"
    await g.restart(question, 0, g.game.actor(g.r, owner))
    label = "继续" if g.lang == "zh" else "Resume"
    action = live_action(owner)
    target = locate(g, action, label)
    assert target[3] == owner
    data = answer(g, target)
    if way == "used":
        check(g, await send(g, data, owner, ()), outcome, data)
    previous = g.bot
    await g.restart()
    assert g.bot is not previous
    row = await send(g, data, owner, (), old=True)
    await finish(g, row, data, owner, (), label, outcome, action, None)


async def old_history(g, _):
    await g.cmd("adjust", hp="-3")
    await g.perform(g.r.K, dict(legacy_prompt=dict(kind="history", resume=True)))


async def page(g, span):
    for _ in range(7 if span == "7–7" else 8):
        await g.press(await g.check("SAN", 45), "sanity_button", g.r.K)
    menu = await g.keep("panel")
    if span == "1–6":
        await g.press(menu, "~查看第" if g.lang == "zh" else "~Show items", g.r.K)


def via_confirm(source, owner):
    """Press the old question's Confirm as its owner. Cancel exits and a peer gets a refusal."""
    async def open_question(g, step):
        from cases._coc_ways import answer, prepare, send
        from old_screens import LEADS
        await prepare(g, source, step - 1)  # stop at the restart, before the first dead press
        assert g.n == step - 1
        cancel = next(t for t, item in reversed(g.editions.items()) if item["label"] in ("Cancel", "取消"))
        assert cancel[2] == 1
        first = (*cancel[:2], 0)
        assert g.editions[first]["label"] in ("Confirm", "确认", "Confirm (Keeper)", "确认（守秘人）",
                                              "Run it again", "再掷一次")
        row = await send(g, answer(g, (*first, owner)), owner, (), old=True)
        reply = row["messages"][-1]
        assert reply["private"] and reply["to"] == owner and reply["content"].startswith(LEADS)
    return open_question


async def dismissal(g, undo):
    from cases.waiting import abandoned
    await abandoned(g, undo)


def register(show):
    base = "apps.discord_bot."
    questions = "recovery.question_recovery."
    for std in (False, True):
        rules = "7e" if std else "pulp"
        for zh in (False, True):
            label = "继续" if zh else "Resume"
            variant = "std" if std else "pulp"
            def resume(key, source, step, action, who="hero"):
                if isinstance(source, str) and source.startswith("witness_play.luck."):
                    source = via_confirm(source, who)
                show("waiting." + key, source, step, base + action, label, "waiting." + key,
                     std=std, zh=zh, who=who)

            suffix = variant + ("_zh" if zh else "")
            show("waiting.denial", via_confirm("witness_play.campaign.review.cancel." + suffix + ".fresh", "keeper"), 11,
                 "engine.discord.campaign_requests.Denial.present,stored=console",
                 label, "waiting.denial", std=std, zh=zh, other="third")
            if zh:
                resume("adjust", "witness_play.keeper.form.adjust." + suffix + ".used", 6,
                       "recovery.console_recovery.restore_console.<locals>.write,stored=console", "keeper")
            # The Chinese roll-again story challenges the old button before the player's press.
            resume("personal", f"witness_play.luck.再掷一次.{variant}_zh.fresh" if zh else
                   ("witness_play.luck.cancel.std.a_pulp.standard.recovery.en.fresh" if std else
                    "pending_answers.restart.personal.luck"), 10 if zh else 9 if std else 6,
                   "play.luck.pulp_cog.confirm_recovery,stored=personal.luck")
            if not std or not zh:
                resume("campaign", "witness_play.luck.取消.pulp_zh.a_campaign.explicit.zh.fresh" if zh else
                       "R.panels.luck-recovery.old." + rules, 10 if zh else 2,
                       "play.luck.pulp_views.keeper_luck_recovery,stored=campaign.luck", "keeper")
            if std:
                source = ("witness_play.luck.取消.std_zh.a_pulp.standard.scope.zh.fresh" if zh else
                          "witness_play.luck.cancel.std.a_pulp.standard.scope.en.fresh")
            else:
                source = "witness_play.luck.取消.pulp_zh.a_pulp.conscious.zh.fresh" if zh else "R.fight.jam-confirm.old.pulp"
            resume("spend", source, 27 if std else 3, "play.luck.pulp_views.start_spend,stored=spend")
            if not std:
                resume("reduce", "witness_play.luck.more.cancel.pulp_zh.fresh" if zh else "B.reduce.expired",
                       6 if zh else 7, questions + "rebuild.<locals>.<lambda>,stored=reduce")
                for kind in ("end", "remove", "leave"):
                    resume(kind, f"decision_post.old.{kind}.resume", 1, "recovery.dead_buttons.legacy_resume,stored=campaign." +
                           kind, "hero" if kind == "leave" else "keeper")
                resume("history", old_history, None, "recovery.dead_buttons.legacy_resume,stored=console", "keeper")
            if zh:
                continue
            restore = "recovery.console_recovery.restore_console.<locals>."
            resume("condition", "R.panels.remove.old." + rules, 8, restore + "<lambda>,stored=console", "keeper")
            resume("adjust", "R.panels.confirm.old.7e" if std else "B.console.expired", 5,
                   restore + "write,stored=console", "keeper")
            if std:
                continue
            resume("resist", "luck_offers.resistance", 9,
                   "play.rolls.luck_offers.LuckMenu._press,custom=jg:p,stored=psychic.hit")
            resume("con", "pending_answers.restart.psychic.hit", 7,
                   "play.rolls.psychic_costs.PsychicConView._con,stored=psychic.hit")
            resume("push", "roll_offers.resistance", 9,
                   "recovery.roll_controls.resume_push.<locals>.resume,stored=psychic.hit")
            resume("tough", "B.tough.expired", 3, questions + "rebuild.<locals>.pay,stored=spend")


    from cases.waiting import dismissed
    for zh in (False, True):
        show("waiting.browse", dismissal, True, "engine.discord.waiting.press,custom=screen:jwait",
             "查看已移除项（1）" if zh else "Show dismissed (1)", "waiting.browse", zh=zh)
        show("waiting.restore", dismissed, None, "engine.discord.waiting.press,custom=screen:jwhide",
             "恢复一项…" if zh else "Restore an item…", "waiting.restore", zh=zh)
        for undo, verb, caption in ((False, "hide", "移除一项…" if zh else "Dismiss an item…"),
                                    (True, "show", "撤销" if zh else "Undo")):
            show("waiting." + verb, dismissal, undo, "engine.discord.waiting.press,custom=screen:jw" + verb,
                 caption, "waiting." + verb, zh=zh)

    for span in ("1–6", "7–7", "7–8"):
        for zh in (False, True):
            show("waiting.page" + span[-1], page, span, "engine.discord.waiting.press,custom=screen:jwait",
                 f"查看第 {span} 项" if zh else "Show items " + span, "waiting." + span, zh=zh)


def check(g, row, outcome, data):
    import re
    from cases._coc_effects import controls, facts

    key = outcome.split(".")[1]
    name = g.name["hero"]
    camp = "Lamp" if g.standard else "Masks"
    labels = [c.get("label") for c in controls(row)]
    body = str(row["messages"])
    assert not row["dice"] and not facts(row, "history")
    if key == "browse":
        assert ("恢复一项…" if g.lang == "zh" else "Restore an item…") in body
        assert not facts(row, "dismissal")
        return
    if key in ("hide", "show", "restore"):
        assert ("投掷 NPC 伤害" if g.lang == "zh" else "roll NPC damage") in body, body
        hidden = key == "hide"
        en = "Dismissed from your list" if hidden else "Back on your list"
        zh = "已从你的列表移除" if hidden else "已放回你的列表"
        assert (zh if g.lang == "zh" else en) in body
        change, = [value for key, value in row["facts"].items() if key.startswith("dismissal/")]
        assert (change is not None) == hidden
        if hidden:
            assert ("已移除 1 项" if g.lang == "zh" else "1 dismissed") in body
            assert ("查看已移除项（1）" if g.lang == "zh" else "Show dismissed (1)") in labels
            assert ("撤销" if g.lang == "zh" else "Undo") in labels
        assert all(m["private"] for m in row["messages"] if m["kind"] != "defer")
        return
    if "–" in key:
        first, last = map(int, key.split("–"))
        rolls = [g.reader.ids.get("roll", rid) for rid, in g.db.execute(
            "SELECT test_id FROM tests WHERE campaign_id=? ORDER BY test_id", (g.cid,))]
        assert re.findall(r"/rolls roll:⟨(.*?)⟩", body) == rolls[first-1:last]
        assert name in body and camp in body and any(label and label.startswith(("Show items", "查看第")) for label in labels)
        return
    assert labels, ("Resume did not reopen the question", key, body)
    if key == "personal":
        assert name in body and labels[0] in ("Run it again", "再掷一次")
    elif key in ("con", "push", "resist"):
        assert name in body and "4 damage" in body and labels[0].startswith("Roll CON")
    else:
        assert len(labels) >= 2 and labels[0] in ("Confirm", "确认", "Confirm (Keeper)", "确认（守秘人）") and labels[1] in ("Cancel", "取消"), labels
        if key == "denial":
            assert str(g.uid("hero")) in body and str(g.uid("peer")) not in body
        elif key in ("leave", "remove", "end"):
            assert camp in body and (key != "remove" or str(g.uid("hero")) in body)
            assert any(q.get("kind") == "campaign." + key and q["status"] == "open" and
                       q["campaign"] == g.reader.ids.get("campaign", g.cid) for q in facts(row, "decision"))
        elif key == "campaign":
            assert camp in body and ("Luck" in body or "幸运" in body)
        else:
            price = "1" if g.standard or g.lang == "zh" else "10"
            expected = {"jam": "50 − 10", "condition": "Phobia: rain", "adjust": ("12 → 10" if g.standard else "24 → 22") if g.lang == "zh" else
                        ("12 → 8" if g.standard else "24 → 20"),
                        "spend": "50 − " + price, "tough": "Tough Guy", "history": "24 → 21",
                        "reduce": "6" if g.lang == "zh" else "8"}[key]
            assert name in body and expected in body, body


async def rolls(g):
    """Two similar rolls. Reopen the first after client replacement."""
    await g.check("SAN", 45)
    await g.check("SAN", 55)
    await g.restart()
    from cases._coc_ways import send
    from driver import pack

    def selected(n):
        return {key: pack(g, key, value) for key, value in g.shown(n).items()}
    row = await send(g, dict(command="rolls", options={}), "hero", ())
    first, last = (g.reader.ids.get("roll", i) for i in (1, 2))
    body = str(row["messages"])
    assert first in body and last in body and g.name["hero"] in body, body
    row = await send(g, dict(command="rolls", options=selected(1)), "hero", ())
    body = str(row["messages"])
    assert first in body and last not in body and g.name["hero"] in body and "45" in body
    assert any(m.get("private") and m["to"] == "hero" and "Regular success" in str(m.get("embeds"))
               for m in row["messages"])
    await g.cmd("adjust", hp="-1")
    aid = await g.check("First Aid", 31, "peer")
    await g.press(aid, "~Heal", "peer")
    await g.restart()
    row = await send(g, dict(command="rolls", options=selected(3)), "peer", ())
    assert any(m["to"] == "peer" and m.get("controls") and g.name["peer"] in str(m) for m in row["messages"])

