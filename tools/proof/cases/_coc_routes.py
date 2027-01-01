"""Follow the older directions in the actual channel, using the named command."""
import re

from cases import _coc_effects as effects
from cases._coc_ways import answer, recovered, send, submit


BROKEN = {}
RETURN = {
    "rolls.party_warning.confirm": "keeper party",
    "rolls.party_warning.cancel": "keeper party",
    "wounds.cancel.std.R.hurt.week.old.7e": "keeper recovery",
    "pulp.answer_received_use_insane_understandi.pulp": "pulp talents",
    "pulp.已获回答_消耗疯狂理解.pulp_zh": "pulp talents",
}
RESTORED = {
    "combat.apply_the_fumble.pulp", "combat.apply_the_fumble.std", "combat.roll_damage_blackjack_cosh.pulp",
    "luck.record_this_month_s_treatment.std", "wounds.choose_dying_patient.pulp",
    "combat.ignore_the_fumble_of_shot_1_10_luck.pulp", "combat.ignore_the_fumble_10_luck.pulp",
    "combat.ignore_the_fumble_10_luck.pulp.C.fumble.ignore",
}
STRAY = "combat.stray_shot_damage_38_revolver.pulp.table_controls.stray"
REPLACE = {"combat.one_target.pulp": "check", "combat.two_targets.pulp": "check",
           "wounds.repost.std": "keeper recovery"}
COST = "pulp.roll_con_psychic_cost.pulp.cost.power"
SOAK = "combat.soak.pulp"


async def resume(g, name, body, owner, feed, expected):
    command = RETURN[name]
    assert "/" + command in body and "/keeper panel" not in body
    if command == "keeper party":
        panel = await g.keep("party", "Luck")
        await g.press(panel, "pick", g.r.K, (str(g.iid["hero"]),))
        await g.press(panel, "picked_button", g.r.K)
        assert "Ada" in str(g.line["messages"])
        row = {"coverage": g.hits}
    else:
        row = await send(g, dict(command=command, options={}), owner, ())
        assert not row["dice"] and not effects.facts(row, "history")
    target = recovered(row, {expected[1]})
    assert target and target[-1] == owner, (name, row)
    effects.check(await send(g, answer(g, target), owner, feed), *expected)


async def replacement(g, name, body, owner):
    command = REPLACE[name]
    assert "/" + command in body
    options = {}
    if command == "check":
        options = dict(target_or_skill="Rifle/Shotgun", weapon="list:g12_semi", shots=2)
        labels = ["One target", "Two targets"]
    else:
        labels = ["Post it again", "Cancel"]
    row = await send(g, dict(command=command, options=options), owner, (2, 2) if options else ())
    assert [c["label"] for c in effects.controls(row)] == labels
    assert all(recovered(row, {label})[-1] == owner for label in labels)
    assert ("shotgun" if options else "Lamp") in effects.text(row)
    assert not row["dice"] and not effects.facts(row, "history")


async def manual(g, owner):
    post = await g.cmd("character edit", who=owner)
    story = await g.press(post, "story_button", owner)
    page = await g.press(story, 2, owner)
    weapons = await g.press(page, "edit_select", owner, value="weapons")
    await g.press(weapons, "~添加" if g.lang == "zh" else "~Add", owner)
    from cases._coc_again import offers
    (_, target), = offers({"coverage": g.hits})
    assert target[2:] == (None, owner) and g.views[target[:2]][0].character == g.iid[owner]


async def follow(g, name, row, original, owner, feed, expected):
    from cases import witness_play
    from cases._coc_again import offers
    effect, label, uid, hero, _ = expected
    body = effects.text(row)
    assert not row["facts"]
    if name in RETURN:
        return await resume(g, name, body, owner, feed, expected)
    if name in REPLACE:
        return await replacement(g, name, body, owner)
    if effect == "page":
        assert "/rolls" in body
        await g.cmd("rolls", who=owner)
        assert "Your recent rolls" in str(g.line) and "Spot Hidden" in str(g.line)
        number = 13 if label == "▶" else 1
        await g.detail(owner, g.reader.ids.raw["r" + str(number)])
        assert f"Roll #{number} — Spot Hidden" in str(g.line["messages"])
        # Only the latest roll can still be bought up.
        assert any("Spend Luck" in label for (_, label), _ in offers({"coverage": g.hits})) == (number == 13)
        return
    if name == SOAK:
        assert "Enter the damage" in body and "again" in body
        address, = [a for a in g.editions.values() if a.get("label") == "Enter the damage"]
        receipt = await send(g, {"press": address}, owner, feed, old=True)
        target = recovered(receipt, {"Enter the damage"})
        assert target and target[3] == owner
        opened = await send(g, answer(g, target), owner, feed)
        result = await submit(g, opened, owner, feed, saved=original["fields"])
        return effects.check(result, *expected)
    token = re.search(r"/rolls roll:⟨(r\d+)⟩", body)[1]
    await g.detail(owner, g.reader.ids.raw[token])
    choices = dict(offers({"coverage": g.hits}))
    control, = witness_play.sets()[name][1]
    if effect.startswith(("weapon:", "declined")):
        assert control[:2] not in choices and ("weapon" in body or "武器" in body)
        assert "grenade" in str(g.line).lower() or "手榴弹" in str(g.line) or "Flintlock" in str(g.line)
        if effect != "declined":
            await manual(g, owner)
        return
    if name == COST:
        assert control[:2] not in choices
        target, = [t for (_, caption), t in choices.items() if caption == label]
    else:
        target = choices[control[:2]]
    assert target[-1] == owner
    result = await send(g, answer(g, target), owner, feed)
    if name == COST:
        assert [(e["hero"], e["actorUser"], e["field"], e["oldValue"], e["newValue"])
                for e in effects.facts(result, "history") if e["kind"] == "resource"] == [
                    (hero, uid, "hp", "24", "20"), (hero, uid, "mp", "2", "0")]
        return
    effects.check(result, *expected)
