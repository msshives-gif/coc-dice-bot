"""Outcomes required at recording, independent of any reference tape."""
import re

from cases import _coc_outcomes as outcomes


def messages(row):
    visible = [m for m in row["messages"] if m["kind"] != "defer"]
    assert visible and any(m.get("content") or m.get("embeds") or m.get("controls") for m in visible), row
    assert not row.get("exception") and "Something went wrong" not in str(visible), row
    assert "Discord refused" not in str(visible) and "Discord 不允许" not in str(visible), visible
    return visible


def facts(row, kind):
    return [v for k, v in row["facts"].items() if k.startswith(kind + "/") and v]


def controls(row):
    return [c for m in messages(row) for c in m.get("controls", ()) if not c.get("disabled")]


def text(row):
    return "\n".join(str(m.get("content") or m.get("title") or "") for m in messages(row))


def refusal(row):
    for m in messages(row):
        assert m.get("private") and m.get("to") == row["actor"] and m.get("content"), row
        assert not m.get("controls") and m["kind"] != "send_modal", row
    assert not row["dice"] and not row["facts"], row
    assert re.search(
        r"Only [^\n]+ (?:can |makes )|This roll prompt is not for you: it asks \*\*|"
        r"belongs to someone else|Someone else must answer|只有[^\n]+(?:可以|才能|能在这里掷非玩家角色伤害)|"
        r"^仅 <@\d+> 可接受、确认或拒绝。仅 <@\d+> 可撤回。$|"
        r"这条检定提示不是给你的：它提示的是 \*\*|此项属于其他人|须由其他人应对", text(row)), row


def inert(row):
    """Repeatable navigation and new prompts are OK. Changing play is not."""
    visible = messages(row)
    assert not row["dice"], row
    assert not any(key.split("/")[0] in {
        "history", "payment", "roll", "spend", "hero", "tick", "damage", "weapon", "hit", "injury",
        "zero", "talent", "condition", "run", "runEnd", "verdict", "soak", "defence", "participation"
    } for key in row["facts"]), row
    if controls(row):
        return
    # Require a receipt, a specific refusal or directions, even for old screens.
    assert any(re.search(
        r"already|used already|no longer|isn't available|changed since|was given|is closed|cancelled|"
        r"reopen|expired|restart|/rolls|/check|Luck roll .* succeeded|Armour set|was not added|remains|was paid|paid already|"
        r"幸运检定 .* 成功|已|重启|重掷|重新|未添加|未保存|不再|取消|不可用|过期|结束",
        m.get("content") or "", re.I) for m in visible), row


def check(row, effect, caption, uid, hero, subject):
    """Read changed facts, not the existence of a reply or a hit on a renderer."""
    visible = messages(row)
    buttons = controls(row)
    questions = [q for q in facts(row, "decision") if "kind" in q]
    events = facts(row, "history")
    for test in effect.split():
        kind, _, value = test.partition(":")
        if kind == "dice":
            assert row["dice"], test
        elif kind == "fact":
            outcomes.fact(value, facts(row, value), subject, questions, effect, uid, events)
        elif kind == "event":
            matches = [e for e in events if e["kind"] == value]
            target = None if value in ("rest_day", "wound_recovery_post") else subject.hero
            assert matches and all(e["hero"] == target for e in matches), (test, target, matches)
            if value == "wound_recovery_post":
                post, = matches
                assert post["campaign"] == subject.campaign and post["newValue"] == "0" and post["actorUser"] == uid, (post, subject, uid)
            if value == "rest_day":
                assert matches[0]["newValue"] == "2"
            if value == "hp_hit":
                assert matches[0]["oldValue"] == effect.split()[0].split(":")[1]
            if value == "pulp_heal":
                assert any(q["answer"] == target for q in questions if q["kind"] in ("heal", "heal.again"))
        elif kind == "answer_target":
            assert any(q["kind"] == "damage.target" and q["status"] == "answered"
                       and q["answer"].startswith("(" + subject.hero + ",") for q in questions), test
        elif kind == "answer":
            assert any(q["status"] == "answered" and q["answer"] == value for q in questions), test
        elif kind == "open":
            assert buttons and any(q["status"] == "open" and q["kind"] == value for q in questions), test
            if value == "heal":
                assert any(len(b.get("options", [])) >= 2 for b in buttons)
            if value in ("damage.ring", "damage.auto"):
                assert any(q["kind"] == value and q["hero"] == subject.hero for q in questions)
        elif kind == "cancel":
            assert any(q["status"] == "withdrawn" and q["kind"] == value for q in questions), test
        elif kind == "form":
            assert any(m["kind"] == "send_modal" and m["to"] == row["actor"] and m["controls"]
                       and re.search(value.replace("_", " "), m["title"]) for m in visible), test
        elif kind == "buttons":
            assert any(re.search(value, b.get("label") or b.get("placeholder") or "") for b in buttons), test
        elif kind == "menu":
            assert any(b.get("options") for b in buttons), test
        elif kind == "tick":
            ticks = facts(row, "tick")
            assert {t["skillKey"] for t in ticks} == set(value.split("+")), test
            assert all(t["hero"] == hero and t["roll"] for t in ticks), test
        elif kind in ("round", "fall"):
            cost = int(re.findall(r"\d+", caption)[-1])
            assert not row["dice"] and not facts(row, "payment")
            if kind == "round":
                expected = [q["snapshot"]["data"]["expect"] for q in questions
                            if q["kind"] == "spend" and q["status"] == "open"]
                assert buttons and [(e["investigator_id"], e["campaign_id"], e["luck"], e["cost"])
                                    for e in expected] == [(hero, subject.campaign, int(value), cost)], row
            else:
                assert cost > int(value) and str(cost) in text(row) and value in text(row)
                assert [(v["hero"], v["label"]) for v in facts(row, "condition")] == [(hero, "Unconscious")]
                assert [(e["campaign"], e["hero"]) for e in events
                        if e["kind"] == "conscious_fall"] == [(subject.campaign, hero)]
        elif kind == "price":
            cost = int(re.search(r"−?(\d+)", caption)[1])
            spend, = facts(row, "spend")
            assert spend["actorUser"] == uid and spend["luckBefore"] - spend["luckAfter"] == cost, test
            assert any(e["kind"] == "luck_spend" and e["hero"] == hero
                       and int(e["oldValue"]) - int(e["newValue"]) == cost for e in events), test
        elif kind in ("opposed", "push", "roll"):
            assert row["dice"], test
            rolls = [r for r in facts(row, "roll") if r["user"] == uid]
            if kind == "push":
                assert any(r["attempt"] == "pushed" and r["parentRoll"] for r in rolls), test
            elif kind == "opposed":
                assert any(r["opposedOf"] and r["subjectKey"] == "dodge" for r in rolls), test
            else:
                assert any(r["subjectKey"] == value for r in rolls), test
        elif kind == "no_san":
            assert not any(e["field"] == "san" for e in events), test
        elif kind == "talent":
            assert any(t["hero"] == hero and t["talentKey"] == value for t in facts(row, "talent")), test
        elif kind == "ammo":
            assert any(w["hero"] == hero and w["ammo"] == value for w in facts(row, "weapon")), test
        elif kind == "reload":
            assert len(buttons) >= 3 and value in text(row), test
        elif kind == "armour":
            assert any(d["hero"] == subject.hero and d["armour"] == int(value) and d["armourBy"] == uid for d in facts(row, "damage")), test
        elif kind == "ring":
            outcomes.ring(caption, int(value), subject, questions, events, facts(row, "damage"))
        elif kind == "more":
            assert any(b.get("options") and b["options"][0]["label"] == "Guest 22" for b in buttons), test
        elif kind == "stage":
            stage, = [q["snapshot"]["stage"] for q in questions if q["kind"] == "attack.option"]
            assert buttons and stage["mode"] == ("main" if value == "main" else "list"), test
            assert stage["spot"]["page"] == int(value == "next"), test
            assert bool(stage["spot"]["words"]) == (value in ("next", "previous")), test
        elif kind == "choice":
            assert buttons and any(q["kind"] == "talent" and q["snapshot"]["data"]["selection"][0] == value
                                   for q in questions), test
        elif kind == "result":
            assert re.search(value.replace("_", " "), text(row)), test
        elif kind == "casting":
            assert "Failed Casting" in text(row), test
        elif kind == "cancelled":
            assert "Cancelled" in text(row) and not row["facts"], test
        elif kind == "declined":
            assert re.search("was not added|未添加", text(row)) and not facts(row, "weapon"), test
        elif kind == "page":
            assert any(m["kind"] == "edit_message" and m.get("controls") for m in visible), test
        else:
            outcomes.quantity(kind, value, row, effect, caption, subject, hero, events, questions)
