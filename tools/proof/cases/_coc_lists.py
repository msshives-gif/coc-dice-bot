"""Investigator list, warning and hand-over routes, including the seat that moves."""
import hashlib

from cases import _housekeeping as transfer
from cases._coc_effects import controls, facts, messages, text
from cases._coc_ways import reach, send


async def exit_card(g, _):
    from cases import open_build

    await reach(g, open_build.start, (), 2)
    g.ch = g.r.rs.TABLE
    await g.edit(g.r.HERO)


async def listing(g, page):
    if page == "list":
        await g.cmd("character list")
        return
    if page == "editor":
        await g.cmd("character edit", "Spare " + g.name["hero"])
        return
    if page in ("next", "previous"):
        for number in range(9):
            await g.cmd("character copy", g.name["hero"], f"Reserve {number}")
        first = await g.cmd("character list")
        if page == "previous":
            await g.press(first, "~下一页" if g.lang == "zh" else "~Next")
        return
    if page == "live":
        await transfer.card(g, g.iid["hero"])
        return
    await g.cmd("character copy", g.name["hero"], "Hazel")
    g.hazel = sheet(g, "Hazel")
    if page in ("archive", "archive.ask"):
        menu = await g.cmd("character list")
        card = await g.option(menu, 0, next(i for i, opt in enumerate(menu.get(0)[2].options) if "Hazel" in opt.label))
        if page == "archive.ask":
            await g.press(card, "~归档" if g.lang == "zh" else "~Archive")
        return
    await g.cmd("character archive", "Hazel")
    archived = await g.option(await g.cmd("character list"), 1, 2)
    card = await g.option(archived, 0, -1)
    if page == "delete.ask":
        await g.press(card, 2)


async def giving(g, page):
    if g.lang == "zh":
        g.setup.append(["recipient_language", transfer.receiver(g), g.lang])
        g.game.prepare(g, g.setup[-1:])
    await g.keep("invite", {"user": transfer.receiver(g)})
    picker = await g.press(await transfer.card(g, g.iid["hero"]), "~转让" if g.lang == "zh" else "~Give")
    if page == "picker":
        return
    post = await g.press(picker, 0, value=str(transfer.receiver(g)))
    if page == "confirm":
        await g.press(post, "~接受" if g.lang == "zh" else "~Accept", who=transfer.receiver(g))
    if page == "last":
        await g.press(post, "~撤回" if g.lang == "zh" else "~Withdraw")
    if page in ("sent", "last", "inbox"):
        await g.cmd("character list", who=transfer.receiver(g) if page == "inbox" else "hero")


def register(show):
    for std in (False, True):
        for zh in (False, True):
            def case(key, page, action, en, cn, **kw):
                show("lists." + key, listing, page, "engine.discord." + action, cn if zh else en, "lists." + key,
                     who="hero", std=std, zh=zh, **kw)
            case("select", "list", "sheet_list._move", "Your investigators", "你的调查员", index=1)
            case("category", "list", "sheet_list._move", "Every category", "全部类别", index=1)
            case("back", "live", "sheet_list._move", "Back to the list", "返回列表")
            case("view", "live", "sheets.show", "View sheet", "查看角色卡")
            case("delete", "stored", "sheets.delete", "Delete", "删除")
            case("restore", "stored", "sheet_editor.write,key=restore", "Restore", "恢复")
            case("archive_editor", "editor", "sheet_editor.EditorView.press", "Archive", "归档")
            case("archive", "archive", "sheet_editor.write,key=archive", "Archive", "归档")
            for key, prefix in (("archive", "editor,kind=editor,question=editor/editor//archive/False/archive"),
                                ("delete", "sheet,kind=delete,question=sheet/delete//delete/False/delete:")):
                case(key + ".yes", key + ".ask", "interactions.perform,asker=" + prefix, "Confirm", "确认")
                case(key + ".no", key + ".ask", "confirm.cancel,asker=" + prefix, "Cancel", "取消")
            case("edit", "live", "sheets.show,key=edit", "Edit", "编辑")
            case("give", "live", "transfer.picker", "Give", "转让")
            if not std:
                for key, cn in (("next", "下一页"), ("previous", "上一页")):
                    case(key, key, "sheet_list._move", key.title(), cn)

        def offer(key, page, action, label, receiver=False, **kw):
            cn = {"picker": "选择服务器成员", "accept": "接受", "decline": "拒绝", "withdraw": "撤回",
                  "confirm": "确认转让", "sent": "发出的转让 (1)", "last": "最近的转让 · #⟨⟩", "inbox": "待处理的转让（1）"}
            for chinese in (False, True):
                show("lists.housekeeping." + key, giving, page, "engine.discord." + action,
                     cn[key] if chinese else label, "lists." + key, who=667788 if receiver else "hero",
                     std=std, zh=chinese, **kw)
        offer("picker", "picker", "transfer.picker.<locals>.choose", "Choose a server member", member=667788)
        offer("inbox", "inbox", "transfer.inbox", "Offers waiting (1)", True)
        offer("sent", "sent", "transfer.inbox", "Offers sent (1)")
        offer("last", "last", "transfer.last", "Last offer · #⟨⟩")
        for key in ("accept", "decline", "withdraw", "confirm"):
            offer(key, key, "decisions._live,custom=jd:sheet.give",
                  "Confirm transfer" if key == "confirm" else key.title(), key != "withdraw")
    for zh in (False, True):
        show("lists.stop", exit_card, None, "engine.discord.open_build.escape.<locals>.stop",
             "停止共享" if zh else "Stop sharing", "lists.stop", who="hero", std=True, zh=zh)


async def exchange(g):
    """Use an invented one-field output template and the existing tiny import form."""
    g.setup.append(["reserves"])
    g.game.prepare(g, g.setup[-1:])
    name = g.name["hero"]
    expected = hashlib.sha256(g.r._pdf({"investigator_name": name})).hexdigest()
    for who, cmd in (("hero", "character pdf"), ("keeper", "keeper pdf")):
        row = await send(g, dict(command=cmd, options=dict(investigator=name), sample_pdf=True), who, ())
        post, = [m for m in messages(row) if m.get("files")]
        assert post["private"] and post["to"] == who
        assert any(f["name"].startswith(name + "_") and f["sha256"] == expected for f in post["files"]), post
    from cases._coc_changes import changes
    with changes(g, "import"):
        await reach(g, g.r.exchange, ("basic",), 5)
    imported = g.r.InvestigatorService(g.db).get(
        g.uid("hero"), g.reader.ids.raw[sheet(g, "Rita")])
    assert imported.id != g.iid["hero"] and imported.status == "draft"
    assert imported.ruleset == ("coc7e" if g.standard else "pulp")
    assert sheet(g, name) == g.reader.ids.get("hero", g.iid["hero"])


def sheet(g, name, owner="hero"):
    record = g.db.execute("SELECT character_id FROM characters WHERE name=? AND owner=?",
                          (name, str(g.uid(owner)))).fetchall()
    assert len(record) == 1, (name, record)
    return g.reader.ids.get("hero", record[0][0])


def check(g, row, outcome, data):
    key = outcome.removeprefix("lists.")
    owner = str(g.uid("hero"))
    name = g.name["hero"]
    hero = g.reader.ids.get("hero", g.iid["hero"])
    body = text(row)
    buttons = controls(row)
    labels = [c.get("label") or c.get("placeholder") for c in buttons]
    questions = [q for q in facts(row, "decision") if "kind" in q]
    assert not row["dice"]
    if key != "confirm":
        assert not facts(row, "history")
    if key in ("back", "category", "next", "previous"):
        options = [o["label"].removeprefix("⭐ ") for o in buttons[0]["options"]]
        if key == "previous":
            assert options == [name] + [f"Reserve {n}" for n in range(9)]
        elif key == "next":
            assert options == ["Spare " + name]
        else:
            assert options[:2] == [name, "Spare " + name]
            if key == "category":
                assert len(options) == 2 and buttons[1]["options"][1]["default"]
    elif key == "select":
        assert "Spare " + name in body and labels[0] in ("View sheet", "查看角色卡")
    elif key in ("edit", "view"):
        assert any(e["title"] == name for m in messages(row) for e in m.get("embeds", []))
        assert labels[0] in (("Backstory", "背景故事") if key == "view" else ("Characteristics", "属性"))
    elif key == "stop":
        target = sheet(g, "Morgan")
        assert ("Sharing is off" in body or "共享" in body) and row["facts"]['build/["' + target + '"]'] is None
    elif key == "give":
        assert labels in (["Choose a server member"], ["选择服务器成员"]) and messages(row)[0]["private"]
    elif key in ("restore", "archive.yes"):
        changes = facts(row, "hero")
        assert len(changes) == 1 and changes[0]["ownerUser"] == owner
        assert changes[0]["hero"] == g.hazel and changes[0]["name"] == "Hazel"
        assert changes[0]["status"] == ("ready" if key == "restore" else "archived")
    elif key.startswith(("archive", "delete")):
        spare = key == "archive_editor"
        target = sheet(g, "Spare " + name) if spare else g.hazel
        assert len(questions) == 1 and questions[0]["snapshot"]["characters"] == [target]
        q = questions[0]
        assert q["user"] == owner and q["snapshot"]["terms"]["do"] == (
            "delete" if key.startswith("delete") else "editor")
        if key == "delete.yes":
            removed = {k for k, v in row["facts"].items() if k.startswith("hero/") and not k.endswith("/computed")}
            assert removed == {'hero/["' + target + '"]'} and q["status"] == "answered"
            assert not facts(row, "hero") and sheet(g, name) == hero
        elif key.endswith(".no"):
            assert q["status"] == "withdrawn" and sheet(g, "Hazel") == target
            assert not any(k.startswith("hero/") for k in row["facts"])
        else:
            assert q["status"] == "open" and ("Spare " + name if spare else "Hazel") in body
            assert labels[:2] in (["Confirm", "Cancel"], ["确认", "取消"])
            if key == "delete":
                assert any(s in body for s in ("can’t get this sheet back", "无法找回", "cannot be undone", "无法撤销"))
            else:
                assert "/character restore" in body
                assert "clears it as active" in body or "取消其当前选择" in body
    else:
        recipient = str(transfer.receiver(g))
        assert recipient in body and owner in body and name in body and "⟨" + hero + "⟩" in body
        if key in ("picker", "withdraw", "confirm", "decline"):
            assert len(questions) == 1
            q = questions[0]
            assert (q["kind"], q["hero"], q["user"], q["snapshot"]["owner"]) == (
                "sheet.give", hero, recipient, owner)
            if key == "picker":
                assert q["status"] == "open" and labels[:3] in (["Accept", "Decline", "Withdraw"], ["接受", "拒绝", "撤回"])
            elif key == "confirm":
                assert q["answer"] == "accepted" and q["answeredBy"] == recipient
                cid = g.reader.ids.get("campaign", g.cid)
                assert [(e["campaign"], e["hero"], e["kind"], e["oldValue"], e["newValue"])
                        for e in facts(row, "history")] == [(cid, hero, "sheet.transfer", owner, recipient)]
                assert [(p["campaign"], p["hero"], p["user"], p["status"])
                        for p in facts(row, "participation")] == [(cid, hero, recipient, "active")]
                assert sheet(g, "Spare " + name) != hero
            else:
                assert q["answer"] == ("withdrawn" if key == "withdraw" else "declined")
                assert sheet(g, name) == hero
        elif key == "last":
            assert "withdrew" in body or "撤回" in body
        else:
            expected = {"sent": "Withdraw", "inbox": "Accept", "accept": "Confirm transfer"}
            if g.lang == "zh":
                expected = {"sent": "撤回", "inbox": "接受", "accept": "确认转让"}
            assert labels[0] == expected[key] and sheet(g, name) == hero
            if key == "accept":
                assert ("Lamp" if g.standard else "Masks") in body

