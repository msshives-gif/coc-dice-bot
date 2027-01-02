"""One shared card in a server channel, with a private exit for its owner."""
from cases import _housekeeping as house
from cases.eote_controls import attempt
from cases.eote_creation import READY, answers
from cases.eote_table import messages, private, reopen, scalar


async def start(g):
    page = await g.cmd("sheet", name="Leaf", guided=True, open_build=True)
    page = await g.press(page, "Open build here")
    assert page.has("Stop sharing") and page.has("Party size"), messages(g)
    return page


async def follow(g, *actions):
    page = await start(g)
    for action in actions:
        if isinstance(action, tuple):
            page = await g.option(page, *action, who="peer")
        else:
            page = await g.press(page, action, who="peer")
    return page


async def share(g):
    await g.cmd("sheet", name="Leaf", open_build=True)
    private(g)
    assert not scalar(g, "SELECT count(*) FROM eote_sheets")
    form = await g.cmd("sheet", guided=True, open_build=True)
    offer = await g.fill(form, "Leaf")
    private(g)
    assert not scalar(g, "SELECT count(*) FROM open_builds")
    first = await g.press(offer, "Open build here")
    assert first.has("Stop sharing") and first.has("Party size"), messages(g)
    page = await g.option(first, "Party size", 0, who="peer")
    assert page.has("Choose type"), messages(g)
    await g.press(first, "Stop sharing", who="peer")
    assert scalar(g, "SELECT count(*) FROM open_builds")
    await g.press(first, "Stop sharing")
    assert not scalar(g, "SELECT count(*) FROM open_builds")
    await g.option(page, "Choose type", 0, who="peer")
    private(g)
    await g.cmd("sheet", sheet=house.sheet(g), guided=True, open_build=True)
    private(g)
    assert not scalar(g, "SELECT count(*) FROM open_builds")


async def decline(g):
    offer = await g.cmd("sheet", name="Leaf", guided=True, open_build=True)
    await g.press(offer, "Cancel")
    private(g)
    assert "Not shared" in messages(g) and not scalar(g, "SELECT count(*) FROM open_builds")
    page = await reopen(g)
    private(g)
    assert page.has("Party size") and not page.has("Stop sharing")


async def journey(g):
    page = await start(g)
    receipts = []
    for action in (*READY, "Apply", "Confirm", "Advancement", "Raise characteristic", "Back to guided creation",
                   "Advancement", "Raise characteristic", (g.r.MENU, 0), "Confirm",
                   "Back to guided creation", "~Next", "Save thresholds", "~Next", "Roll Motivation",
                   "~Next", "Gear", "Pick from list", (g.r.MENU, 0), "Add and pay", "Confirm",
                   "Back to guided creation", "Review", "Finish", "Confirm"):
        if isinstance(action, tuple):
            page = await g.option(page, *action, who="peer")
        else:
            feed = [1, 6] if action == "Roll Motivation" else [2, 3] if action == "Confirm" else []
            page = await g.press(page, action, who="hero" if action == "Apply" else "peer", feed=feed)
        receipts.extend(m["content"] for m in g.line["messages"] if m["to"] == "everyone"
                        and "pressed by" in (m.get("content") or ""))
        assert "Last press" in messages(g), (action, messages(g))
    assert tuple(g.db.execute("SELECT finished,credits,experience FROM eote_sheets").fetchone()) == (1, 428, 61)
    assert len(receipts) == 3 and all(f"<@{g.uid('peer')}>" in post for post in receipts), receipts
    presses = list(g.db.execute("""
        SELECT json_extract(j.value,'$.new') FROM events e, json_each(e.lines) j
        WHERE e.kind='creation' AND json_extract(j.value,'$.key')='pressed_by'
          AND EXISTS (SELECT 1 FROM json_each(e.lines) l
                      WHERE json_extract(l.value,'$.key')='draft_name')
    """))
    assert [r[0] for r in presses] == [str(g.uid("peer"))] * 3
    purchases = g.db.execute("""
        SELECT e.kind, e.actor, json_extract(j.value,'$.new') FROM events e, json_each(e.lines) j
        WHERE e.kind IN ('advance','gear') AND json_extract(j.value,'$.key')='pressed_by'
        ORDER BY e.event_id
    """)
    assert list(map(tuple, purchases)) == [(kind, str(g.uid("hero")), str(g.uid("peer")))
                                           for kind in ("advance", "gear")]
    assert not scalar(g, "SELECT count(*) FROM open_builds")


async def restart(g):
    first = await start(g)
    await g.dead(first, "Roll d100", "peer", False, elapsed=1801)
    private(g)
    assert not answers(g)["types"]
    first = await reopen(g)
    await g.restart(first, "Roll d100", who="peer")
    private(g)
    assert not answers(g)["types"]
    page = await reopen(g)
    assert page.has("Stop sharing"), messages(g)
    await g.press(page, "Roll d100", who="peer", feed=[22])
    assert any(m["to"] == "everyone" and f"pressed by <@{g.uid('peer')}>" in str(m) for m in g.line["messages"])
    assert "Last press" in messages(g) and answers(g)["types"], messages(g)
    recovery = await g.restart(page, "Review")
    assert recovery.has("Post it again") and recovery.has("Stop sharing")
    fresh = await g.press(recovery, "Post it again")
    assert fresh.has("Stop sharing") and "still shared" in messages(g)
    await g.restart(recovery, "Stop sharing")
    assert scalar(g, "SELECT count(*) FROM open_builds") == 1
    await g.restart(fresh, "Stop sharing")
    assert not scalar(g, "SELECT count(*) FROM open_builds")


async def race(g):
    page = await start(g)
    press = g.address(*page.get("Review"))
    await g.perform("hero", dict(press=press, overlap_edit=True,
                                 overlap=dict(actor="peer", press=g.address(*page.get("Roll d100")))))
    assert "busy" in messages(g) and not answers(g)["types"], messages(g)


async def cancel(g):
    page = await follow(g, *READY, "Apply", "Cancel", "Apply", "Confirm", "~Next", "Save thresholds", "~Next")
    assert page.get("Keep secret")[2].disabled
    form = await g.press(page, "Own Motivation", who="peer")
    page = await g.fill(form, "Star", who="peer")
    assert "Star" in messages(g)
    page = await g.press(page, "~Next", who="peer")
    form = await g.press(page, "Name and details", who="peer")
    page = await g.fill(form, "Edited", "Thoughtful", who="peer")
    assert "Edited" in messages(g)
    for action in ("Review", "Continue typed", "Confirm"):
        page = await g.press(page, action, who="peer")
    assert not scalar(g, "SELECT count(*) FROM open_builds")
    assert "Star" in scalar(g, "SELECT notes FROM eote_sheets")


async def remove(g):
    warning = await follow(g, ("Party size", 0), "Review", "Delete")
    assert "Shared draft" in messages(g), messages(g)
    await g.press(warning, "Confirm", who="peer")
    assert not scalar(g, "SELECT count(*) FROM open_builds")
    assert not scalar(g, "SELECT count(*) FROM eote_sheets")


async def retire(g):
    await follow(g, *READY, "Apply", "Confirm", "Back", "Undo foundation")
    n = house.sheet(g)
    pending = "SELECT max(question_id) FROM question_records WHERE kind='confirm' AND status='open'"
    undo = scalar(g, pending)
    assert undo and scalar(g, "SELECT count(*) FROM build_presses")
    warning = await g.press(await house.card(g, n), "Archive")
    assert "Shared draft" in messages(g) and "Undo foundation" in messages(g), messages(g)
    await g.restart(warning, "Confirm")
    ended = "SELECT answer FROM question_records WHERE status='stale' AND question_id=?"
    assert g.db.execute(ended, (undo,)).fetchone()[0] == "archived"
    assert not scalar(g, "SELECT count(*) FROM open_builds")
    assert not scalar(g, "SELECT count(*) FROM build_presses")
    assert scalar(g, "SELECT stage FROM eote_creation") == "applied"
    await g.press(await house.card(g, n), "Restore")
    page = await reopen(g)
    assert page.has("Skills"), messages(g)
    picker = await g.press(await g.press(page, "Advancement"), "Raise characteristic")
    await g.option(picker, g.r.MENU, 0)
    purchase = scalar(g, pending)
    private_undo = await g.press(await g.press(page, "Back"), "Undo foundation")
    undo = scalar(g, pending)
    warning = await g.press(await g.press(await reopen(g), "Review"), "Delete")
    assert "Undo foundation" in messages(g) and "Advancement" in messages(g), messages(g)
    await g.press(warning, "Confirm")
    assert g.db.execute(ended, (purchase,)).fetchone()[0] == "deleted"
    assert g.db.execute(ended, (undo,)).fetchone()[0] == "deleted"
    assert not scalar(g, "SELECT count(*) FROM eote_creation")
    await g.restart(private_undo, "Confirm")
    assert "deleted" in messages(g), messages(g)


def register(add):
    add("share", share)
    add("decline", decline)
    add("journey", journey)
    add("restart", restart)
    add("race", race)
    add("cancel", cancel)
    add("remove", remove)
    add("retire", retire)
    for fresh in (False, True):
        add(f"stop.{int(fresh)}", attempt(start, "Stop sharing", "hero", fresh, None))
