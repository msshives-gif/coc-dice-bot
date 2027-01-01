"""Action-specific postconditions on editor and wizard replays."""
import re
from contextlib import contextmanager
from unittest.mock import patch

from cases import _coc_boxes as boxes, _coc_effects as effects
from cases._coc_again import offers

QUESTIONS = {
    "sheet.age": "age ageSave ageSkip split undo",
    "sheet.step": ("age arrange arrangeSave body cancel characteristics core jump jump1 methodForm mind "
                   "pointBuy quick quickSave reroll retain roll talents"),
    "sheet.undo_age": "ageChange sheet",
    "creation.arrange": "approve arrange deny",
    "confirm": "askGear askTalents askWeapons cancel finish removeGear removeTalent removeWeapon reroll rollWarning unchecked",
    "belief": "belief", "attack.option": "bilingual",
    "sheet.characteristics": "body charForm mind",
    "sheet.method": "characteristics pointBuy quick quickSave",
    "sheet.package": "coastal coastalName drop jump mythos mythosForm points pointsForm police war",
    "draft.pick": "draftRoll viewDraft", "sheet.finish": "finish review share warning",
    "join.offer": "finish join", "sheet.resources": "resources values", "sheet.skill": "skill skillForm",
    "sheet.ruleset": "rules sheet toPulp toStd",
}
REPEATS = {
    "sheet.age": "age split", "sheet.step": "arrangeSave body characteristics jump jump1 mind roll",
    "confirm": "askGear askTalents askWeapons rollWarning unchecked", "belief": "belief",
    "sheet.characteristics": "charForm", "sheet.method": "pointBuy quick", "sheet.finish": "review warning",
    "sheet.resources": "values", "sheet.skill": "skillForm",
}
USED = {"sheet.step": "age arrange jump methodForm talents", "sheet.finish": "share"}


# Companion names keep the original tape names stable. A modal opener can
# remain on screen, whereas a navigation edit removes the original button.
ADDRESSES = {
    "editor.still_displayed.edit": "editor.gearForm.std",
    "editor.superseded.backstory": "editor.backstory.std.2",
    "creation.still_displayed.age": "creation.ageForm.std",
    "creation.superseded.cancel": "creation.age.std",
}


def register(add):
    from cases import _coc_creation, _coc_panels
    for name, original in ADDRESSES.items():
        family = _coc_creation if name.startswith("creation.") else _coc_panels
        panel = dict(family.cases())[original]
        add(name, family.run, panel, "used", std=True)


def address(g, target):
    from cases._coc_ways import displayed
    name = g.scenario.removeprefix("witness_play.")
    if name in ADDRESSES:
        assert displayed(g, target) == (".still_displayed." in name), name


def decisions(row, effect, user, hero, permitted):
    changed = [(k, v) for k, _, v in boxes.records(row) if k in ("decision", "waiting")]
    if permitted is not QUESTIONS:
        assert len(changed) <= 1, changed
    for kind, q in changed:
        assert kind == "decision" and q and q["user"] == user
        assert effect in permitted.get(q["kind"], "").split(), (effect, q["kind"])
        if q["hero"]:
            assert q["hero"] == hero, (q["hero"], hero)
        if permitted is not QUESTIONS:
            assert q["status"] == "open" and q["answer"] is None


@contextmanager
def guard(g, panel, hero):
    """Validate intermediate commands and re-entry presses as well as the final row."""
    send = g.emit
    effect = "reroll" if panel.effect.startswith("reroll") else panel.effect
    # Keeper approval changes the applicant's question.
    uid = str(g.uid("hero" if panel.owner == "keeper" else panel.owner))

    def inspect(row):
        if "step" in row and row.get("messages"):
            effects.messages(row)
            decisions(row, effect, uid, hero, QUESTIONS)
        return send(row)

    with patch.object(g, "emit", inspect):
        yield


def personal(row, owner):
    visible = effects.messages(row)
    assert row["actor"] == owner
    assert all(m.get("private") and m["to"] == owner for m in visible)
    return visible[-1]


def copy_back(row, data):
    """Read the bot's private copy before re-entry can supply any input."""
    assert not row["dice"]
    from engine.text.post_text import escape_lines
    body = personal(row, "hero")["content"]
    assert body.startswith(("Nothing was saved. Copy", "未保存。请将更改复制")), body
    for field in data["fields"]:
        if "choices" in field:
            for item in field["choices"]:
                assert item["label"] in body, (item, body)
        elif field["value"]:
            assert escape_lines(field["value"]) in body, (field, body)


def refused_copy(row):
    visible, = row["messages"]
    assert visible.get("private") and visible["to"] == row["actor"]
    assert visible["kind"] == "send_message" and visible["content"], visible
    assert not visible.get("controls") and not visible.get("embeds")
    assert not row["facts"] and not row["dice"]


LOSS = ("Nothing was saved. Copy your changes into the current form.", "未保存。请将更改复制到当前表单。", "The expired form saved nothing. Enter the values again.", "表单已失效，内容未保存。请重新输入。",
        "This form expired. Nothing was saved. Enter it again.", "表单已过期，未保存任何内容。请重新填写。",
        "Reopen the form. It expired without saving.", "请重新打开表单，原表单已过期，未保存。")


def lost(panel, row):
    message = personal(row, panel.owner)
    body = message.get("content", "").removeprefix("⚠️ ")
    if panel.effect == "search":
        assert "not applied. Search again." in body or "没有生效。请重新搜索。" in body
    elif panel.effect == "bilingual":
        assert "colt" in body
    else:
        assert body.startswith(LOSS), (panel.effect, body[:110])


def repeat(panel, first, row, user, hero):
    boxes.inert(row, hero)
    decisions(row, panel.effect, user, hero, REPEATS)
    body = effects.text(row)
    if not any(offers(row)):
        personal(row, panel.owner)
        assert re.search(r"Something changed\. Check|This screen changed\.|This button has been used already|"
                         r"This was already cancelled|No changes\.|You already asked|内容有变动|界面已更改|"
                         r"此按钮已被使用过|此项已经取消了|没有更改。|Arrangement approved by the Keeper|"
                         r"The Keeper refused this arrangement", body), (panel.effect, body[:120])
        return False
    if "This screen was out of date" in body or "此界面已过期" in body:
        assert "Nothing was saved" in body or "未保存任何内容" in body
        return False

    def destination(r):
        return ([(k, t[-1]) for k, t in offers(r)],
                [m["title"] for m in effects.messages(r) if m.get("title")],
                [e.get("title") for m in effects.messages(r) for e in m.get("embeds", ())])

    assert destination(first) == destination(row), panel.effect
    return True


def used(panel, row, first, data, user, hero, name):
    boxes.inert(row, hero)
    decisions(row, panel.effect, user, hero, USED)
    last = personal(row, panel.owner)
    body = last.get("content") or ""
    key = panel.effect
    if key == "create":
        # Already submitted. The named draft must have been created in the first press.
        assert "/character create" in body and effects.facts(first, "hero")
        return
    if key == "draftRoll":
        assert "/rolls" in body and effects.facts(first, "roll")
        return
    assert "/rolls" not in body
    if "fields" in data:
        if body in ("Saved.", "已保存。", "Saved. / 已保存。"):
            assert effects.facts(first, "hero") and name in str(last["embeds"])
        else:
            lost(panel, row)
        return
    if key in ("approve", "deny"):
        assert ("approved by the Keeper" if key == "approve" else "Keeper refused") in body
        return
    if not body:
        assert name in str(last["embeds"]) and list(offers(row))
        assert [k for k, _ in offers(first)] == [k for k, _ in offers(row)]
        return
    if "investigator:⟨" in body:
        assert f"/character edit investigator:⟨{hero}⟩" in body, (hero, body[:170])
        assert re.search(r"screen expired|saved sheet|already (cancelled|saved|been used)|already saved|"
                         r"Resume the draft|Enter the values again|Request withdrawn|"
                         r"继续创建角色|角色卡|未保存|过期|重新输入|已保存|已失效|草稿", body), body[:160]
        return
    if key == "stop":
        assert "/character edit" in body and "/character restore" in body
        return
    if body.startswith(("This action is no longer available. Please start again.", "此操作已不可用。请重新开始。",
                        "**Weapons list", "**武器列表", "机器人重启后搜索已清除", "A restart cleared the search.")):
        assert list(offers(row)) and name in str(last), (name, body[:100])
        return
    if ("This screen expired. This press saved nothing. Enter any missing choices again." in body
            or "此页面已过期。此次点击未保存任何内容。请重新输入缺少的选择。" in body):
        assert list(offers(row)) and name in str(last.get("embeds")), name
        return
    if key in ("characteristics", "arrange", "swap", "arrangeSave"):
        assert re.search("arrangement|排列|request", body, re.I), body
        return
    assert body.startswith(("This was already cancelled.", "此项已经取消了。", "This was already saved.",
                            "此项已经保存过了。", "This button has been used already.", "此按钮已被使用过。",
                            "The points were already saved.", "点数已保存。")), (key, body[:120])
