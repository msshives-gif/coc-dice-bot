"""Inputs and destinations that share a wizard heading or callback."""
import re
from functools import cache

from cases import _coc_effects as effects
from cases._coc_again import offers


HEADINGS = dict(age=("Age", "年龄"), sheet=("Characteristics", "属性", "Archetype", "原型"),
                characteristics=("Characteristics", "属性"), points=("Skill points", "技能点数"),
                choices=("Skill choices", "技能选择"), occupation=("Occupation", "职业"),
                review=("Review", "检查"), arrange=("Rearrange rolls", "调整掷骰分配"),
                talents=("Talents", "天赋"), archetype=("Archetype", "原型"),
                campaign=("Campaign", "团"), rules=("Rules", "规则"), weapons=("Weapons", "武器"),
                backstory=("Backstory", "背景故事"), method=("point buy", "quick fire", "点数购买", "快速创建"),
                equipment=("Gear and weapons", "装备与武器"), options=("Pulp options", "低俗选项"))


@cache
def names():
    from cases import _coc_creation
    return {p: n.split(".", 2)[2] for n, p in _coc_creation.cases()}


# Each expected line is the editable part, before the explanatory comment.
ACCOUNT = "Accounting|Law|Library Use|Listen|Persuade"
QUICK = ACCOUNT + "|Spot Hidden|Charm|Fast Talk|Credit Rating"
PACKAGE = "Brawl|Climb|First Aid|Intimidate|Listen|Rifle/Shotgun|Sleight of Hand|Spot Hidden|Stealth|Survival|Throw"
PHYSICAL = ("Climb|Diving|Drive Auto|First Aid|Axe|Brawl|Chainsaw|Flail|Garrote|Spear|Sword|Whip|Bow|"
            "Flamethrower|Handgun|Heavy Weapon|Machine Gun|Rifle/Shotgun|Submachine Gun|Jump|Mechanical Repair|"
            "Ride|Stealth|Survival|Swim")
FIELD = "Throw|Swim|Psychology|Mechanical Repair|Listen|Intimidate|Brawl|Climb"
CHINESE = {}
for skills, translated in (
    (QUICK, "会计|法律|图书馆使用|聆听|说服|侦查|魅惑|话术|信誉"),
    (PACKAGE, "斗殴|攀爬|急救|恐吓|聆听|步枪/霰弹枪|妙手|侦查|潜行|生存|投掷"),
    (PHYSICAL, "攀爬|潜水|汽车驾驶|急救|斧|斗殴|电锯|链枷|绞具|矛|剑|鞭子|弓术|火焰喷射器|手枪|重武器|机关枪|步枪/霰弹枪|冲锋枪|跳跃|机械维修|骑术|潜行|生存|游泳"),
    ("Dodge|Psychology|Navigate|Language (Norwegian)|Language(Own)|Survival (Coastal)|Fighting (Oar) base 10",
     "闪避|心理学|领航|外语 (Norwegian)|母语|生存 (Coastal)|格斗 (Oar) base 10"),
):
    CHINESE.update(zip(skills.split("|"), translated.split("|"), strict=True))


FORM = {
    name: (pool, left, skills)
    for fixtures, pool, left, skills in (
        ("std std.8 std_zh std_zh.7 pulp.2 pulp_zh", "interest", 160, ""),
        ("std.2 std.13", "interest", 160, "Survival (Desert)"),
        ("std_zh.2 pulp.4 pulp_zh.3", "interest", 160, "Language (Norwegian)"),
        ("std.3 std_zh.3 pulp_zh.5", "interest", 160, "Navigate"),
        ("std.4 pulp.6", "interest", 160, "Appraise"),
        ("std_zh.4 pulp.8 pulp_zh.6", "interest", 160, "Language (Norwegian)|Language(Own)"),
        ("std.14 pulp.7", "interest", 160, "Stealth"),
        ("pulp.13 pulp_zh.9", "interest", 130, ""),
        ("std.5 std_zh.5 pulp.9 pulp_zh.7 pulp.15", "package", 70, PACKAGE),
        ("std.6 std_zh.6 pulp.10 pulp_zh.8", "package", 70, "Survival (Coastal)|" + PACKAGE),
        ("std.10 std_zh.8 pulp_zh.11", "package", 55, PACKAGE),
        ("std.12 std_zh.12 pulp.17 pulp_zh.15", "package", 70, "Survival (Coastal): 10"),
        ("std.7 std_zh.10 pulp.11 pulp_zh.13", "quick", None, QUICK),
        ("std.9", "occupation", 300, ACCOUNT + "|Credit Rating"),
        ("std_zh.9", "occupation", 290, "Dodge|Brawl|First Aid|Charm|Fast Talk|Listen|Psychology|Stealth|Credit Rating"),
        ("std.11", "occupation", 300, "Accounting: 40"),
        ("std_zh.11", "occupation", 300, "Credit Rating: 35"),
        ("pulp.14 pulp_zh.12", "occupation", 280, QUICK),
        ("pulp.16", "occupation", 300, "Credit Rating: 40|Law: 40|Accounting: 40|Charm: 30|Listen: 30|"
                                       "Fast Talk: 30|Library Use: 30|Spot Hidden: 30|Persuade: 30"),
        ("pulp pulp_zh.2", "archetype", 100, PHYSICAL),
        ("pulp.3 pulp_zh.4", "archetype", 100, "Fighting (Oar) base 10|" + PHYSICAL),
        ("pulp.5", "archetype", 100, "Intimidate|Climb|Brawl|Listen|Mechanical Repair|Psychology|Swim|Throw"),
        ("pulp.12 pulp_zh.10", "archetype", 100, FIELD),
        ("pulp_zh.14", "archetype", 100, "Climb: 15"),
    ) for name in fixtures.split()
}


def points(g, panel, before, row):
    pool, left, skills = FORM[names()[panel]]
    zh = g.lang == "zh"
    title = {"archetype": ("Archetype points", "原型点数"), "occupation": ("Occupation points", "职业点数"),
             "interest": ("Interest points", "兴趣点数"), "package": ("Package points", "经历点数"),
             "quick": ("Quick-fire values", "速攻数值")}[pool][zh]
    if left is not None:
        title += f" · 剩余 {left}" if zh else f" · {left} left"
    _, address = next(offers(row))
    modal = g.views[address[:2]][0]
    assert modal.title == title and modal.pool == pool, (title, modal.title, modal.pool)
    original = before[f'hero/["{g.reader.ids.get("hero", modal.parent.investigator_id)}"]']
    subject = "Rita" if names()[panel] in ("std.8", "std.9", "std.11") else "Morgan"
    assert original["name"] == subject and original["ownerUser"] == str(g.uid("hero"))
    expected = []
    for item in skills.split("|") if skills else ():
        skill, _, amount = item.partition(": ")
        if zh and panel.caption != "再次编辑":
            skill = CHINESE[skill]
        if zh and skill == "Survival (Coastal)":
            skill = CHINESE[skill]
        expected.append(f"{skill}: {amount or (15 if left == 55 and not expected else 0)}")
    actual = [s for line in modal.box.default.splitlines() if (s := line.split("#")[0].strip())]
    if skills == FIELD:
        actual.sort()
        expected.sort()
    assert actual == expected, (actual, expected)


def toggle(panel, row):
    labels = [label for (_, label), _ in offers(row)]
    expanded = panel.caption in ("Show all skills", "显示全部技能")
    opposite = {"Show all skills": "Show fewer skills", "显示全部技能": "显示较少技能",
                "Show fewer skills": "Show all skills", "显示较少技能": "显示全部技能"}
    assert opposite[panel.caption] in labels and panel.caption not in labels
    body = str([m.get("embeds") for m in effects.messages(row)])
    assert ("**Every other skill**" in body or "**其他所有技能**" in body) == expanded
    assert ("Acting **" in body or "人类学 **" in body) == expanded


def arrangement(g, panel, row):
    question, = [v for v in effects.facts(row, "decision") if "kind" in v]
    assert question["kind"] == "creation.arrange" and question["user"] == str(g.uid("hero"))
    if panel.action.endswith("._withdraw"):
        assert question["status"] == "withdrawn" and question["answer"] == "withdraw"
        return
    assert question["status"] == "open"
    post, = [m for m in effects.messages(row) if not m.get("private")]
    assert post["to"] == "everyone" and f"<@{g.r.K}>" in post["content"]
    assert [c["label"] for c in post["controls"] if not c.get("disabled")] == ["Approve", "Refuse"]
    assert all(who == "keeper" for (_, label), (*_, who) in offers(row) if label in ("Approve", "Refuse"))


def warning(panel, row):
    labels = [label for (_, label), _ in offers(row)]
    text = effects.text(row)
    assert any(l in labels for l in ("Cancel", "取消"))
    if panel.effect == "share":
        assert panel.caption in labels and ("edit this draft and finish" in text or "编辑草稿并完成" in text)
    elif panel.effect == "rollWarning":
        assert "Confirm" in labels or "确认" in labels
        assert "no archetype" in text or "尚未选择原型" in text
    else:
        number = re.search(r"\d+", panel.caption)[0]
        if "warning" in panel.caption or "警告" in panel.caption:
            assert "Keeper notes" in text or "守秘人" in text
            assert any(number in l and ("Finish anyway" in l or "仍然" in l) for l in labels)
        else:
            assert "not carried over" in text or "不会保留" in text
            assert any(number in l and ("lose" in l or "放弃" in l) for l in labels)
