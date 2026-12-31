"""The shared editor confirmations on English and Chinese copies."""
from cases.sheet_editor import draft
from cases.weapon_lists import weapons_page


async def reach(g, kind):
    if kind == "remove":
        page = await g.r.weapon(g, await weapons_page(g))
        return await g.press(await g.option(page, 0, 4), 5)
    if kind == "delete":
        await g.cmd("character copy", g.name["hero"], "Hazel")
        await g.cmd("character archive", "Hazel")
        return await g.cmd("character delete", "Hazel")
    page = await draft(g)
    if kind == "roll":
        page = await g.r.characteristics(g, page)
    return await g.press(page, kind + "_button")


async def decision(g, kind, cancel, fresh):
    page = await reach(g, kind)
    key = int(cancel)
    button = page.get(key)
    q, = g.db.execute("SELECT max(question_id) FROM question_records WHERE kind='confirm'").fetchone()

    def check(status, en, zh, *, notice=False):
        actual, = g.db.execute("SELECT status FROM question_records WHERE question_id=?", (q,)).fetchone()
        assert actual == status, (kind, actual, status)
        messages = [m for m in g.line["messages"] if m.get("content")]
        text = zh if g.lang == "zh" else en
        assert any(m["private"] and text in m["content"] for m in messages), messages
        public = [m for m in messages if not m["private"]]
        assert len(public) == int(notice), public
        if notice:
            assert "Pocket pistol" in public[0]["content"]

    feed = g.r.ROLLS if kind == "roll" and not cancel else ()
    if fresh:
        await g.restart()
        await g.dead(page, key, "hero", True, components=True, feed=feed)
    else:
        await g.click(button, key, "peer")
        check("open", "Only the person who opened", "只有打开此项的人可以使用")
        await g.click(button, key, "hero", feed=feed)

    if cancel:
        check("withdrawn", "Cancelled.", "已取消。")
        settled = ("withdrawn", "already cancelled", "已经取消")
    elif fresh and kind in ("roll", "finish"):
        # These editor operations restore the review first. Nothing applies until a new press.
        check("stale", "Screen reopened", "已重新打开界面")
        assert g.db.execute("SELECT 1 FROM question_records WHERE question_id>? AND kind='confirm' "
                            "AND status='open'", (q,)).fetchone()
    else:
        receipt = {"roll": ("Rolled", "已用标准骰子掷出"), "finish": ("ready for checks", "可进行检定"),
                   "remove": ("Saved.", "已保存。"), "archive": ("archived", "已归档"),
                   "delete": ("deleted", "已删除")}
        check("answered", *receipt[kind], notice=kind == "remove")
        settled = ("answered", "already saved", "已经保存")
    if not fresh:
        await g.click(button, key, "hero")
        check(*settled)
        await g.restart()
        await g.dead(page, key, "hero", True, components=True)
        check(*settled)


def register(add):
    for lang in ("en", "zh"):
        for kind in ("roll", "finish", "remove", "archive", "delete"):
            if lang == "en" and kind in ("archive", "delete"):
                continue  # housekeeping.warning
            for answer in ("confirm", "cancel"):
                for fresh in (False, True):
                    name = f"{lang}.{kind}.{answer}" + (".fresh" if fresh else "")
                    add(name, decision, kind, answer == "cancel", fresh, std=True, zh=lang == "zh")
