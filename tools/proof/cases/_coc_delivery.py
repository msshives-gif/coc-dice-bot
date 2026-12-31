"""Change a payment or process between reaching and using a play control."""
from cases import _coc_effects as effects
from cases._coc_ways import answer, locate, prepare, recovered, send


def register(add):
    add("combat.delivery.ended", ended)
    add("pulp.delivery.interrupted", interrupted)
    for draw in (2, 9):
        add(f"pulp.delivery.mark{draw}", interrupted, draw)
    add("pulp.delivery.refused_mark", interrupted, 9, True)
    add("pulp.delivery.reminder", reminder)
    add("luck.delivery.keeper", keeper_pages, std=True)


def private(row):
    assert all(m.get("private") and m["to"] == row["actor"] for m in effects.messages(row)), row


async def ended(g):
    await prepare(g, "A.soak.17", 3)
    target = locate(g, "apps.discord_bot.play.combat.soak_views.SoakModal", "Damage this round")
    data = answer(g, target, {"damage": "8", "off": "0"})
    g.setup.append(["end_payment"])
    g.game.prepare(g, g.setup[-1:])
    for old in (False, True):
        if old:
            await g.restart()
        row = await send(g, data, "hero", (), old=old)
        private(row)
        assert "Nothing is left" in effects.text(row) and not effects.controls(row)
        assert not row["dice"] and not any(effects.facts(row, k) for k in ("history", "hero", "injury", "payment"))
        assert not g.db.execute("SELECT 1 FROM tough_guy_uses WHERE kind='use'").fetchone()


CAST = "Keeper · Failed casting"


async def interrupted(g, draw=12, refused=False):
    await prepare(g, "table_controls.casting", 3)
    target = locate(g, "apps.discord_bot.play.rolls.failed_casting.casting_button.<locals>.press,stored=roll.casting", CAST)
    data = answer(g, target)
    failure = (dict(data, fail_public=True, refuse_once="first") if refused else
               dict(stop_before_post=data["press"], stop_response=True))
    result = await send(g, failure, "keeper", (draw, 2 if draw in (2, 9) else 1))
    assert result["dice"]
    if refused:
        private(result)
        assert "Saved" in effects.text(result) and not effects.controls(result)
    else:
        assert not result["messages"]
    saved, roll, hero = g.db.execute("SELECT answer,roll_id,investigator_id FROM questions "
                                     "WHERE kind='roll.casting' AND status='answered'").fetchone()
    assert "Failed Casting" in saved
    mark = {2: "Blinded", 9: "Bleeding eyes"}.get(draw)
    kind = "table.mark" if mark else "table"
    question, = g.db.execute("SELECT question_id FROM questions WHERE kind=? AND status='open' "
                             "AND roll_id=? AND investigator_id=?", (kind, roll, hero)).fetchone()
    for actor, old in (("keeper", False), ("assistant", False), ("assistant", True)):
        if old:
            await g.restart()
        row = await send(g, data, actor, (), old=old)
        effects.inert(row)
        private(row)
        assert saved in effects.text(row) and effects.controls(row)
        assert [q[0] for q in g.db.execute("SELECT question_id FROM questions WHERE kind=?", (kind,))] == [question]
    label = "Add as condition (Keeper)" if mark else effects.controls(row)[0]["label"]
    apply = await send(g, answer(g, recovered(row, {label})), "assistant", ())
    assert g.db.execute("SELECT status FROM questions WHERE question_id=?", (question,)).fetchone()[0] == "answered"
    if mark:
        assert [e["kind"] for e in effects.facts(apply, "history")] == ["condition_add"]
        labels = g.db.execute("SELECT label FROM campaign_conditions WHERE campaign_id=? AND investigator_id=?",
                              (g.cid, hero))
        assert [row[0] for row in labels] == [f"{mark}, 2 rounds"] and not apply["dice"]
    else:
        assert any(e["field"] == "hp" and int(e["oldValue"]) - int(e["newValue"]) == 1
                   for e in effects.facts(apply, "history"))
    again = await send(g, data, "keeper", (), old=True)
    effects.inert(again)
    private(again)
    assert saved in effects.text(again) and not effects.controls(again) and not again["dice"]


async def reminder(g):
    await prepare(g, "table_controls.casting", 3)
    roll, post = g.db.execute("SELECT roll_id,message_id FROM questions WHERE kind='roll.casting'").fetchone()
    waiting = g.r.waiting_store.keeper_waiting
    item, = [m for m in waiting(g.db, g.cid, keeper=g.r.K) if m.kind == "push_failed"]
    assert item.can_reopen and post and str(item.message_id) == post
    await g.perform(g.r.K, dict(command="rolls", options={}, elapsed=31 * 60))
    assert not any(m.roll_id == roll for m in waiting(g.db, g.cid, keeper=g.r.K))
    await g.restart()
    detail = await g.detail(g.r.A, roll)
    row = await send(g, dict(press=g.address(*detail.get("~Failed casting"))), "assistant", (12, 1))
    assert row["dice"] and "Failed Casting" in effects.text(row)


async def keeper_pages(g):
    g.setup.append(["crowded_cast"])
    g.game.prepare(g, g.setup[-1:])
    blast = await g.r.attack(g, "blast")
    for position in range(1, 11):
        await g.option(await g.press(blast, "apply_button", g.r.K), "select", position, g.r.K)
    page = await g.detail(g.r.K)
    button = page.get(2)
    data = dict(press=g.address(*button))
    effects.refusal(await send(g, data, "peer", ()))
    result = await send(g, data, "keeper", ())
    private(result)
    assert effects.controls(result) and "Resume" in str(effects.controls(result))
    await g.press(g.posts, "~Resume", g.r.K)
