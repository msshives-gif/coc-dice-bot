"""Five attempts on the published editor address, including the fields typed before restart."""
from dataclasses import dataclass
from pathlib import Path
import re

from cases import _coc_boxes as boxes, _coc_editor as editor, _coc_effects as effects
from cases._coc_again import offers
from cases._coc_lists import sheet
from cases._coc_ways import locate, answer, send, displayed
from cases import _coc_receipts as receipts


@dataclass(frozen=True)
class Panel:
    effect: str
    source: str
    step: int
    variant: str
    subject: str
    action: str
    caption: str
    owner: str = "hero"

    @property
    def key(self):
        return self.action, self.caption

    @property
    def fixture(self):
        return self.variant.startswith("std"), self.variant.endswith("_zh")


def cases():
    count = {}
    for line in Path(__file__).with_name("editor_variants.tsv").read_text("utf8").splitlines():
        effect, source, at, variant, subject, action, caption = line.split("\t")
        panel = Panel(effect, source, int(at), variant, subject, action, caption,
                      "peer" if subject == "peer" else "hero")
        name = f"editor.{effect}.{variant}"
        index = count[name] = count.get(name, 0) + 1
        yield name if index == 1 else name + "." + str(index), panel


from cases import _coc_findings as defects


EXTRA = {}


def register(add, include_findings):
    for name, panel in cases():
        std, zh = panel.fixture
        add(name + ".used", run, panel, "used", std=std, zh=zh)
        add(name + ".fresh", run, panel, "fresh", std=std, zh=zh)


def labels(row):
    return [label for (_, label), _ in offers(row)]


def has(row, *names):
    return any(label in names or label.partition(" / ")[0] in names for label in labels(row))


def check(g, panel, data, name, hero, before, row):
    visible = effects.messages(row)
    key = panel.effect
    if (boxes.inputs(g, key) is not None and key not in ("search", "bilingual")) or key in (
            "stop", "publish", "active", "connection", "reroll", "finish", "take",
            "removeGear", "removeTalent", "removeWeapon"):
        boxes.check(g, row, before, hero, key, name)
        return
    boxes.inert(row, hero)
    titles = [e.get("title", "") for m in visible for e in m.get("embeds", ())]
    body = effects.text(row)
    from cases._coc_destinations import HEADINGS as destinations
    forms = {
        "biography": ("Biography", "背景"), "description": ("Backstory", "背景故事"),
        "skillForm": ("Skill", "技能"), "values": ("Current values", "当前数值"),
        "armourForm": ("Armour", "护甲"), "gearForm": ("Gear", "装备"),
        "weaponForm": ("Weapon", "武器"), "type": ("Weapon", "武器"),
        "choiceForm": ("Talent choice", "天赋选项"), "talentForm": ("Awarded Pulp talent", "获授的低俗天赋"),
        "find": ("Search the list", "搜索列表"), "reload": ("Magazine: .38 revolver", "弹匣：.38 revolver"),
    }
    if key in destinations:
        assert any(name in t and any(w in t for w in destinations[key]) for t in titles), (name, key, titles)
        assert labels(row)
    elif key in forms:
        form, = [m for m in visible if m["kind"] == "send_modal"]
        assert form["title"].startswith(forms[key]), form["title"]
        if editor.editing(panel):
            editor.bound_form(g, panel, hero, row)
        if key not in ("find", "reload", "choiceForm", "talentForm"):
            assert name in form["title"]
    elif key in ("main", "shareCancel"):
        assert name in titles and has(row, "Backstory", "背景故事", "Backstory / 背景故事"), titles
    elif key == "cancel":
        assert re.search("Cancelled|已取消", body) and name in str(titles)
        assert [(q["status"], q["answer"]) for q in effects.facts(row, "decision")
                if q.get("answer")] == [("withdrawn", "cancel")]
    elif key in ("unchecked", "askWeapons", "askGear", "askTalents"):
        assert name in body and has(row, "Confirm", "确认") and has(row, "Cancel", "取消")
        if key == "unchecked":
            assert any(s in body for s in ("skips the occupation", "basic sheet", "跳过职业", "基础角色卡"))
        if key.startswith("ask"):
            assert re.search("Remove|移除", body)
            assert {"askGear": "Rope", "askWeapons": "Club", "askTalents": "Gadget"}[key] in body
    elif key == "warning":
        assert re.search("edit this draft and finish|编辑草稿并完成", body)
        assert has(row, "Open build here", "在这里公开创建") and has(row, "Cancel", "取消")
    elif key == "belief":
        assert name in body and "3" in body and has(row, "Become a believer", "成为信徒")
    elif key in ("gearRow", "talentRow", "weaponRow"):
        assert name in str(titles) and has(row, "Edit", "编辑") and has(row, "Remove", "移除")
        assert data["choose"][0]["label"] in str(visible)
    elif key in ("later", "earlier"):
        assert body.startswith("2/2" if key == "later" else "1/2")
    elif key == "pick":
        assert has(row, "Add to sheet", "加入角色卡") and name in body
        assert data["choose"][0]["label"].split(" · ")[0] in body
    elif key in ("search", "bilingual", "catalogue", "clear", "filter", "forward", "reverse"):
        if key != "bilingual":
            assert name in body
        choices = effects.controls(row)[0].get("options")
        if key in ("search", "bilingual"):
            assert has(row, "Clear search", "清除搜索", "Clear search / 清除搜索")
            assert ("colt" if key == "bilingual" else "knife") in str(visible).lower()
        if key == "filter":
            assert effects.controls(row)[1]["options"][1]["default"]
        if key in ("forward", "reverse", "catalogue", "clear"):
            assert has(row, "Previous", "上一页") == (key == "forward") and choices
            assert not has(row, "Clear search", "清除搜索")
    else:
        raise AssertionError(key)


def find(row, *names):
    for (_, label), target in offers(row):
        if label in names or label.partition(" / ")[0] in names:
            return target
    raise AssertionError((names, labels(row), effects.text(row)[:90]))


async def reopen(g, panel, row, data, feed, hero):
    """Stay on the returned screen. A menu selection may already have been replayed."""
    key = panel.effect
    if key in ("cancel", "removeGear", "removeWeapon", "removeTalent", "pick", "filter", "bilingual",
               "gearRow", "weaponRow", "talentRow") or ".sheet_open.turn" in panel.action:
        return row
    boxes.inert(row, hero)
    if key == "create":
        retry = answer(g, find(row, "Create privately", "私下创建"))
        row = await send(g, retry, panel.owner, ())
        target = locate(g, *panel.key)
    elif key == "stop":
        assert "/character edit" in effects.text(row)
        await g.edit(g.r.HERO)
        target = locate(g, *panel.key)
    elif "fields" in data:
        receipts.lost(panel, row)
        if key in ("body", "mind"):
            row = await send(g, answer(g, find(row, "Characteristics", "属性")), "hero", ())
            boxes.inert(row, hero)
        if key == "gear" and "sheet_editor.EditorForm" in panel.action:
            menu = find(row, "Edit…", "编辑…")
            row = await send(g, answer(g, menu, option=0), "hero", ())
            boxes.inert(row, hero)
        if key.startswith("box-") or key in ("people", "look", "money", "story", "body", "mind"):
            menu = find(row, "Edit…", "编辑…")
            select = g.views[menu[:2]][2][menu[2]]
            field = {"people": "people", "body": "STR", "mind": "INT", "story": "story",
                     "look": "look", "money": "money"}.get(key, key[4:])
            match = {"STR": ("STR", "力量"), "INT": ("INT", "智力"), "look": ("Portrait", "肖像"),
                     "money": ("Money", "资金"), "story": ("My story", "我的故事")}
            names = match.get(field, (data["fields"][0]["label"],))
            index, = [i for i, o in enumerate(select.options) if any(w in o.label for w in names)]
            opener = answer(g, menu, option=index)
        else:
            captions = {"resources": ("HP·MP·SAN",), "bio": ("Bio", "基本信息"), "skill": ("Skill", "技能"),
                        "search": ("Search", "搜索"), "armour": ("Armour", "护甲"), "choice": ("Edit", "编辑")}
            opener = answer(g, find(row, *captions.get(key, ("Add", "添加"))))
        row = await send(g, opener, panel.owner, ())
        boxes.inert(row, hero)
        target = find(row, panel.caption)
    else:
        if key == "clear":
            assert has(row, "Search", "搜索") and not has(row, "Clear search", "清除搜索")
            assert receipts.personal(row, panel.owner)["content"].startswith(receipts.LOSS)
            return row
        target = find(row, panel.caption)
    assert target[-1] == panel.owner
    if key == "gear" and "sheet_editor.EditorForm" in panel.action:
        # Review's all-gear box comes back as Add on the empty gear list.
        assert data["fields"][0]["value"] == "Compass"
        return await send(g, answer(g, target, {"#0": data["fields"][0]["value"]}), panel.owner, feed)
    from cases._coc_ways import reenter
    fresh = reenter(g, target, data)
    if key == "finish":
        # Reopening the unchecked editor confirmation replaces its question.
        g.closing_before = boxes.snapshot(g)
    return await send(g, fresh, panel.owner, feed)


async def run(g, panel, way):
    if panel.variant == "pulp_both":
        await g.cmd("language", g.r.play.choice("both"))
    if editor.editing(panel):
        await editor.section(g, "select", panel.source.split(".")[1], 1, pair=True,
                             both=panel.variant == "pulp_both")
    else:
        await editor.open_page(g, panel.source, panel.step)
    name = {"seat": g.name[panel.owner], "peer": g.name["peer"], "spare": "Spare " + g.name["hero"]}.get(panel.subject, panel.subject)
    hero = None if name == "new" else sheet(g, name, panel.owner)
    target = locate(g, *panel.key)
    assert target[-1] == panel.owner, target
    data = answer(g, target, boxes.inputs(g, panel.effect), option=int(panel.effect in ("pick", "filter")))
    with receipts.guard(g, panel, hero):
        await exercise(g, panel, way, target, data, name, hero)


async def exercise(g, panel, way, target, data, name, hero):
    feed = g.r.ROLLS if panel.effect == "reroll" else ()
    before = boxes.snapshot(g)
    if way == "used":
        other = "hero" if panel.owner == "peer" else "peer"
        g.require_player(other)
        from cases._coc_changes import changes
        with changes(g, "old"):
            effects.refusal(await send(g, data, other, feed))
        result = await send(g, data, panel.owner, feed)
        check(g, panel, data, name, hero, before, result)
        repeat = await send(g, data, panel.owner, feed)
        boxes.inert(repeat, hero)
        receipts.decisions(repeat, panel.effect, str(g.uid(panel.owner)), hero, receipts.REPEATS)
        if panel.effect == "stop":
            assert re.search("Sharing is off|共享已停止", effects.text(repeat))
        elif panel.effect in ("search", "bilingual"):
            check(g, panel, data, name, hero, before, repeat)
        elif panel.effect in ("create", "publish", "stop", "active", "connection", "take") or "fields" in data:
            assert re.search(r"saved|already|expired|changed|out of date|已|过期|变动|变化|改变|不再|更新",
                             effects.text(repeat), re.I), effects.text(repeat)
        elif panel.effect.startswith("remove") or panel.effect in ("cancel", "finish", "reroll"):
            assert re.search("already|已经", effects.text(repeat))
        else:
            check(g, panel, data, name, hero, before, repeat)
    if way == "used" and panel.effect in ("publish", "shareCancel"):
        assert not displayed(g, target)
        shared = g.db.execute("SELECT count(*) FROM open_builds").fetchone()[0]
    receipts.address(g, target)
    previous = g.bot
    await g.restart()
    assert previous is not g.bot
    if way == "fresh" and panel.effect in ("publish", "shareCancel"):
        receipts.refused_copy(await send(g, data, "peer", feed, old=True))
        assert displayed(g, target)
    row = await send(g, data, panel.owner, feed, old=True)
    if panel.effect == "shareCancel":
        last = receipts.personal(row, panel.owner)
        assert not displayed(g, target) and not row["facts"] and not row["dice"]
        assert "Nothing was shared." in last["content"] or "未共享任何内容。" in last["content"]
        assert not has(row, "Cancel", "取消") and has(row, "Backstory", "背景故事")
        return
    if way == "fresh" and panel.effect == "publish":
        cleared, current = row["messages"]
        assert cleared["kind"] == "edit_message" and cleared["post"] == target[0]
        status, = cleared["controls"]
        assert cleared["private"] and status["disabled"] and not displayed(g, target)
        assert status["label"] in ("Out of date. Continue below.", "界面已过期。请在下方继续。")
        assert current["kind"] == "followup" and current["private"] and current["to"] == panel.owner
    if way == "used":
        if panel.effect == "publish":
            last = receipts.personal(row, panel.owner)
            assert not row["facts"] and not row["dice"] and "/rolls" not in last["content"]
            assert ("已在 <#" if panel.fixture[1] else "Sharing is set to <#") in last["content"]
            assert shared == g.db.execute("SELECT count(*) FROM open_builds").fetchone()[0] == 1
            assert effects.controls(row)
            return
        receipts.used(panel, row, result, data, str(g.uid(panel.owner)), hero, name)
        if panel.effect == "create":
            from old_screens import LEADS
            retry = answer(g, find(row, "Create privately", "私下创建"))
            await g.restart()
            expired = await send(g, retry, panel.owner, (), old=True)
            assert not expired["facts"] and receipts.personal(expired, panel.owner)["content"].startswith(LEADS)
        return
    if data.get("fields") and panel.effect != "bilingual":
        from old_screens import directions
        directions(receipts.personal(row, panel.owner), data["fields"])
    if panel.effect == "create":
        assert not row["facts"] and not row["dice"]
        receipts.lost(panel, row)
    result = await reopen(g, panel, row, data, feed, hero)
    check(g, panel, data, name, hero, getattr(g, "closing_before", before), result)
    if editor.editing(panel):
        await editor.submit_edit(g, panel, hero, result)
