"""Exercise both copies of every control offered by a repeated action."""
from functools import cache
from pathlib import Path
import json
import re

from cases import _coc_effects as effects
from cases._coc_ways import answer, send


COPIES = set(Path(__file__).with_name("coc_copies.txt").read_text("utf8").splitlines())


def receipt(first, body):
    """A used-button receipt refers to this very press. A subject-specific
    answer must fit the original operation, even if it also says 'already'.
    """
    used = ("⚠️ This button has been used already.", "⚠️ 此按钮已被使用过。")
    if body in (*used, used[0] + " / " + used[1].removeprefix("⚠️ ")):
        return
    action = " ".join(v for k, v in first["coverage"] if k == "attempted")
    label = first["input"].get("press", {}).get("label") or ""
    if "ConfirmView." in action and ",stored=campaign." in action and re.search(
            "replaced by a newer one|更新的问题", body):
        kind = action.split(",stored=")[1]
        assert any(q["kind"] == kind and q["answer"] == "replaced" for q in effects.facts(first, "decision"))
        return
    if match := re.match(r"(.+?)(?: is already ticked| 已经标记过了)", body):
        assert match[1] in label, (match[1], label)
        return
    if "This was already cancelled." in body or "此项已经取消了。" in body:
        assert label.startswith(("Cancel", "取消")), label
        return
    if "This was already saved." in body or "此项已经保存过了。" in body:
        assert not label.startswith(("Cancel", "取消")), label
        assert "decisions." in action or "interactions.perform" in action, action
        return
    if action == "action:discord.ui.item.Item.callback" and label == "View result":
        assert "talents return" in body, body
        return
    if label == "Roll a phobia (Keeper)":
        assert "Phobias" in body, body
        return
    topics = (
        ("OpposedTickView", "opposed action"),
        ("pow_button", "POW improvement"),
        ("action_groups.Line", "already been pushed|已经孤注一掷"),
        ("AnswerForm", "opposed roll|对抗检定"),
        ("LuckMenu", "Luck was already spent|已经花费过幸运"),
        ("SanityLossModal", "Sanity loss|理智损失"),
        ("stored=campaign.luck", "Luck recovery|幸运恢复"),
        ("stored=spend", "already done|操作已完成"),
        ("JoinedView", "Reopen it with the original command"),
        ("ReloadView", "Ammo"),
        ("damage_views", "damage for this roll and weapon|武器的伤害"),
        ("attacks.OptionView", "/rolls roll:"),
        ("damage.armour", "Armour set|护甲已设"),
        ("personal.heal", "healing was given"),
        ("WakeView", "Unconscious|昏迷"),
        ("ToughGuy", "Tough Guy"),
        ("failed_casting", "Failed Casting"),
        ("KeeperPickView", "request is closed|请求已结束"),
        ("psychic.pay", "cost of this roll|此检定的消耗已经支付过"),
        ("_confirm,handler=apps.discord_bot.keeper.adjust_commands", "pressed Set|按过设置"),
        ("_cancel,handler=apps.discord_bot.keeper.adjust_commands", "Cancelled|已取消"),
        ("PostConcealedView", "concealed check|暗中检定"),
        ("AwardModal", "Luck award set|幸运奖励"),
        ("LossModal", "Loss set|损失已设置"),
        ("party_prompts", "rolled already for|rolled the award|掷过骰|掷过本次提示"),
        ("legacy_resume", "replaced by a newer one|更新的问题"),
        ("transfer.last", "withdrew this offer|已撤回"),
        ("sheet.give", "offer|邀请|转让"),
        ("open_build.escape", "Sharing is off|共享已停止"),
        ("stored=table", "Treasured Possession"),
        ("stored=amnesia", "talents return|天赋恢复"),
    )
    assert any(key in action and re.search(topic, body, re.I) for key, topic in topics), (action, label, body)


async def require(g, first, repeat, way):
    # Keep the old-address check independent. A child can itself close the parent.
    # A pointer to some unspecified roll cannot serve as a receipt. If
    # the subject is a roll, the reference must belong to this very action.
    if [m["kind"] for m in repeat["messages"]] == ["defer"]:
        # Party settings acknowledge a selection without redrawing the page.
        assert [m["kind"] for m in first["messages"]] == ["defer"]
        assert not repeat["facts"] and not repeat["dice"] and not any(offers(repeat))
        return
    body = effects.text(repeat)
    if "/rolls" in body and not effects.controls(repeat):
        refs = set(re.findall(r"/rolls roll:⟨([^⟩]+)⟩", body))
        relevant = {v.get("roll") for v in first["facts"].values() if isinstance(v, dict)}
        assert refs and refs <= relevant, (refs, relevant, body)
    if not effects.controls(repeat):
        receipt(first, body)
    if any(offers(repeat)):
        name = g.scenario.removeprefix("witness_play.").rsplit(".", 1)[0]
        if name.startswith(("keeper.party.group.", "keeper.party.prompt_")):
            from cases._coc_f5 import publishing_again
            await publishing_again(g, first, repeat, way)
            return
        if way == "copies":
            await follow(g, first, repeat)
        else:
            assert name in COPIES, ("missing repeated controls case", name)


@cache
def inputs():
    from cases import _coc_children, _coc_table, witness_play

    result = {}
    for _, checks in (*witness_play.sets().values(), *_coc_table.sets().values(), *_coc_children.sets().values()):
        for action, label, _, choice, fields, feed, *_ in checks:
            result.setdefault((action, label), (fields, feed, getattr(choice, "member", None)))
    return result


def offers(row):
    for how, value in row["coverage"]:
        if how == "offered":
            p, e, i, action, label, who = json.loads(value[8:])
            key = action, re.sub("⟨[^⟩]*⟩", "⟨⟩", label)
            yield key, (p, e, i, who)


def changed(row):
    return bool(row["dice"]) or any(k.split("/")[0] not in ("decision", "waiting")
                                    and not k.endswith("/computed") for k in row["facts"])


async def follow(g, first, repeat):
    """A new menu may allow the first application, including by replacing
    the older menu. It must never allow both answers to take effect.
    """
    await follow_offers(g, [first, repeat], set())


async def follow_offers(g, rows, path):
    for key, target in offers(rows[-1]):
        fields, feed, member = inputs().get(key, (None, (), None))
        if target[2] is None and fields is None:
            assert key[0].endswith("SearchForm"), key
            fields = {"#0": "knife"}
        addresses = [address for r in rows for k, address in offers(r) if k == key]
        if len(addresses) == 1:
            addresses *= 2
        children = []
        applied = False
        for address in addresses:
            actor = address[3]
            data = answer(g, address, fields, member=member)
            from cases._coc_copy_effects import press
            row = await press(g, key, actor, data, feed)
            assert not row.get("exception") and "Something went wrong" not in str(row["messages"]), (key, row)
            if changed(row):
                if applied and ".party_prompts." in key[0]:
                    from cases._coc_findings import fail
                    rolls = [v for v in effects.facts(row, "roll") if "natural" in v]
                    assert row["dice"] and [r["hero"] for r in rolls] == [g.reader.ids.get("hero", g.iid[actor])]
                    fail("P1", row)
                assert not applied, ("duplicate effect", key, row)
                applied = True
            elif any(offers(row)):
                children.append(row)
        if path and "ConfirmView._confirm,stored=console" in key[0]:
            assert applied, ("no confirmation took effect", key)
        resume = key[1] in ("Resume", "继续")
        if resume and g.scenario.startswith(("witness_play.keeper.form.adjust.", "witness_play.keeper.follow.adjust.",
                                             "witness_play.waiting.adjust.")):
            for child in children:
                assert any("ConfirmView._confirm,stored=console" in action for (action, _), _ in offers(child))
            assert children, ("Resume lost the adjustment confirmation", key)
        if children and resume:
            # Resume may point back to the first confirmation. Exercise the
            # original and both replacements, sharing one application budget.
            assert key not in path
            await follow_offers(g, [rows[0], *children], path | {key})

