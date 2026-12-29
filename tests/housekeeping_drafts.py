"""Two real creation readers under a single isolated installation."""
from contextlib import closing
from dataclasses import replace
import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine import launch
launch.universal()
from tests.housekeeping_kinds import check_kinds
from engine import config
from engine.bootstrap import bootstrap
from engine.storage.connection import connect
from engine.storage import campaigns, questions
from engine.storage.one_tx import one_tx
from engine.table import actions, contracts, counts, housekeeping, recovery, results, transfer
from engine.table.records import About, Action, Answer, Request, Viewer, number_choice
from eotebot.game import GAME as EOTE
from imbot.game import GAME as IM
from moshbot.game import GAME as MOSH


def exercise(db, path, game):
    counter = 0

    def submit(owner, action, writer):
        nonlocal counter
        counter += 1
        return actions.run(path, Request(str(counter), owner, "501", action), writer)

    for stale in (False, True):
        name = "Reed" if stale else "Ash"
        action = Action("start", data=dict(values=dict(guided=True)))
        result = submit("101", action, lambda call: contracts.start_sheet(call, name, game.key, limit=100))
        n = result.made.character
        if game.key == "im":
            from imbot.creation import draft_problem
            db.execute("INSERT INTO im_steps(character_id,step,method) VALUES (?, 'scores', 'roll')", (n,))
            db.execute("INSERT INTO im_parts VALUES (?, 'scores', 'Sp', 5)", (n,))

            def verify():
                assert bool(draft_problem(db, n)) == stale
                assert db.execute("SELECT amount FROM im_parts WHERE character_id=?", (n,)).fetchone()[0] == 5

            db.execute("INSERT INTO im_tasks(character_id,channel,opener,name,subject,difficulty,modifier,needed,pace) "
                       "VALUES (?, '501', '101', 'Mend', 'Spark', 'Cloudy', 0, 2, 'day')", (n,))
            db.commit()
            why = transfer.plan(db, n, "101", "202", int(time.time()))
            assert why.code == "give_task" and "Mend" in why and "501" in why
            with one_tx(db, dry=True) as tx:
                from engine.storage import builds
                builds.start(tx, n, "101", "42", "501", "opened")
                controls(tx, n, {"task": "finished sheet", "shared_build": "Stop sharing"})
                tx.execute("UPDATE im_sheets SET finished=1 WHERE character_id=?", (n,))
                controls(tx, n, {"task": "/extended edit", "shared_build": "Stop sharing"})
                problems, counts = transfer.host_move(path, tx, n, "202", abandon=True)
                assert not problems and counts["abandoned_task"] == 1
                assert counts["abandoned_shared_build"] == 1 and not builds.read(tx, n)
                assert tx.execute("SELECT state FROM im_tasks WHERE character_id=?", (n,)).fetchone()[0] == "cancelled"

        else:
            from moshbot.creation import draft
            db.execute("UPDATE mosh_drafts SET answers=? WHERE character_id=?", (json.dumps(dict(picks=[], credits=35)), n))

            def verify():
                assert draft(db, n) == ({} if stale else dict(draft_name=name, picks=[], credits=35))

        if stale:
            contracts.revise(db, n)
        db.commit()
        verify()
        for kind in ("sheet.archive", "sheet.restore"):
            rev, = db.execute("SELECT revision FROM characters WHERE character_id=?", (n,)).fetchone()
            outcome = submit("101", Action(kind, n, data=dict(revision=rev)), housekeeping.toggle)
            assert outcome.status == "done", outcome
            if kind == "sheet.archive":
                import asyncio
                asyncio.run(check_list(path, name))
            if kind == "sheet.archive" and game.key == "im":
                assert "Personal task #" in outcome.detail
                assert db.execute("SELECT state FROM im_tasks WHERE character_id=?", (n,)).fetchone()[0] == "cancelled"
            verify()
        key = transfer.issue(path, n, "101", "202", 42, 501).detail
        review = transfer.answer(path, key, "202", "501", "accept", "preview", "en")
        result = transfer.answer(path, key, "202", "501", review.detail.code(), "give" + str(n), "en")
        assert result.status == "done", result
        verify()
        from scripts.move_character import move
        errors, counts = move(SimpleNamespace(db=path, character=n, to="303", close_open_work=False, abandon_open_work=False, dry_run=True))
        assert not errors and counts["characters"] == 1
        verify()


async def check_list(path, name):
    from engine.discord import sheets
    it = SimpleNamespace(client=SimpleNamespace(db_path=path), user=SimpleNamespace(id=101),
                         channel_id=501, guild_id=42, data={})
    text, view = sheets.draw(it, key="list")
    assert "Live sheets" in text and name not in text, text
    text, view = sheets.draw(it, key="list", listing={"category": ""})
    assert "Archived · #" in text and name in text, text
    assert any("Archived · #" in option.label and name in option.label
               for item in view.children for option in getattr(item, "options", ())), text


async def stale_press(path, about, offer):
    from unittest.mock import AsyncMock, patch
    from engine.discord import replies, rolls, roll_posts
    from engine.table.confirmation import OfferButton
    user = SimpleNamespace(id=404)
    it = SimpleNamespace(client=SimpleNamespace(db_path=path), user=user, channel_id=501, guild_id=42, id=989)
    with patch.object(replies, "private", new_callable=AsyncMock) as private:
        await rolls.press(it, roll_posts.code(OfferButton.shown(about, offer), "private"))
        assert "Archiving" in private.await_args.args[1], private.await_args


async def cast_menu(path, n, cid):
    from apps.im_bot.campaigns import GM
    from apps.im_bot.pdf import Pdf
    it = SimpleNamespace(namespace=SimpleNamespace(campaign=f"#{cid}"), channel_id=501, guild_id=42,
                         user=SimpleNamespace(id=303))
    async def choices(cog, command):
        callback = command._params["sheet"].autocomplete
        return [(c.value, c.name) for c in await callback(cog, it, "Cop")]
    pdf, gm = Pdf(None, path), GM(None, path)
    assert await choices(pdf, pdf.cast) == await choices(gm, gm.view_sheet) == [(n, f"#{n} · Copper")]
    it.user.id = 101
    assert not await choices(pdf, pdf.cast)


def controls(tx, n, expected, now=10**10):
    policy = contracts._read("housekeeping", tx, n, "101", "202",
                             next((cid for cid, _ in housekeeping.seats(tx, n)), None), now)
    work = housekeeping.inspect(tx, n, "101", now, policy)
    assert not work.errors, work
    assert {item.kind for item in work.items} == set(expected), work
    for item in work.items:
        assert item.until is recovery.NEVER and expected[item.kind] in item.refusal, item


def age(db, path, n, kind, until, owner="101"):
    active = housekeeping.inspect(db, n, owner, until)
    item = next(i for i in (*active.items, *active.forfeits) if i.kind == kind)
    if kind == "fate":
        assert not active.blocks and active.forfeits == (item,)
    assert item.until == until and f"<t:{until}:" in item.refusal, item
    assert transfer.plan(db, n, owner, "202", until).code == item.code
    from unittest.mock import patch
    with one_tx(db, dry=True) as tx, patch("time.time", return_value=until):
        for flag in (False, True):
            errors, _ = transfer.host_move(path, tx, n, "202", close=True, abandon=flag)
            assert any(e.kind == kind for e in errors), errors
    assert isinstance(transfer.plan(db, n, owner, "202", until + 1), transfer.Plan)
    with one_tx(db, dry=True) as tx:
        rev, = tx.execute("SELECT revision FROM characters WHERE character_id=?", (n,)).fetchone()
        req = Request("archive", owner, "501", Action("sheet.archive", n, data=dict(revision=rev)))
        result = actions.run(path, req, housekeeping.toggle, inside=tx, clock=lambda: until + 1)
        assert result.status == "done" and housekeeping.archived(tx, n), result
    assert transfer.issue(path, n, owner, "202", 42, 501).status == "done"
    housekeeping.close_offer(db, n, owner, "withdrawn")
    db.commit()


def toggle(tx, path, n, owner="101", kind="archive", *, now=None, tag=""):
    rev, = tx.execute("SELECT revision FROM characters WHERE character_id=?", (n,)).fetchone()
    req = Request(f"{kind}{n}-{rev}-{tag}", owner, "501", Action("sheet." + kind, n, data=dict(revision=rev)))
    return actions.run(path, req, housekeeping.toggle, inside=tx, clock=lambda: now or int(time.time()))


def attacks(db, path, weapons):
    from imbot.rules import PROFILE
    from imbot import attack_records

    def make(name, owner):
        n = db.execute("INSERT INTO characters(owner,name,variant) VALUES (?,?,'im')", (owner, name)).lastrowid
        db.execute("INSERT INTO im_sheets(character_id,fate_total,fate_now,finished) VALUES (?,3,3,1)", (n,))
        db.executemany("INSERT INTO im_characteristics VALUES (?,?,?)",
                       [(n, k, v) for k, v in dict(Sp=40, Ti=52, Bl=43, Fl=61, Mi=27, Pe=31).items()])
        return n

    def weapon(n, name):
        w = next(row for row in weapons if row["id"] == name)
        return db.execute("INSERT INTO im_weapons(character_id,entry,name,type,skill,specialisation,damage,bonus,"
                          "range,magazine,loaded,traits,encumbrance) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (n, name, w["name"], w["type"], w["skill"], w["specialisation"], w["damage"],
                           ",".join(w["bonus"]), w["range"], w["magazine"], w["magazine"], ",".join(w["traits"]),
                           w["encumbrance"])).lastrowid

    a, b = make("North", "101"), make("South", "404")
    gun, blade = weapon(a, "peashooter"), weapon(a, "brolly")
    weapon(b, "brolly")
    db.commit()

    def request(tag, owner="101", sheet=a):
        return Request(tag, owner, "501", Action("roll", sheet))

    seat = actions.start_test(path, request("seat", "404", b), "Spark", {}, dice=lambda n, s: [5, 5], clock=lambda: 100)
    assert seat.status == "done", seat
    age(db, path, b, "fate", 100 + PROFILE["R24"], "404")
    with one_tx(db, dry=True) as tx:
        about = About("test", seat.tests[0])
        viewer = Viewer("404", b)
        choices = results.offers_for(tx, about, viewer, "private", 101, "501")
        old = next(o for o in choices if o.key == "correct")
        corrected = actions.answer(path, request("added", "404", b), about, old, Answer(choice=number_choice(1)),
                                   inside=tx, clock=lambda: 101)
        assert corrected.status == "done", corrected
        choices = results.offers_for(tx, about, viewer, "private", 101, "501")
        old = next(o for o in choices if o.key == "correct")
        archived = toggle(tx, path, b, "404", now=101)
        assert archived.status == "done" and "Fate and roll choices on #" in archived.detail, archived
        assert toggle(tx, path, b, "404", "restore", now=102).status == "done"
        assert not results.offers_for(tx, about, viewer, "private", 103, "501")
        stale = actions.answer(path, request("old", "404", b), about, old, Answer(choice=number_choice(2)),
                               inside=tx, clock=lambda: 103)
        assert stale.status == "refused", stale
        import asyncio
        from engine.storage.connection import using_connection
        with using_connection(path, db):
            asyncio.run(stale_press(path, about, old))
    with one_tx(db, dry=True) as tx:
        raw = json.dumps(dict(characters=[a], until=210, asker="roll", terms=dict(start=dict(character=a))))
        key = questions.ask(tx, "confirm", raw, "actor", user="101", channel="501")
        archived = toggle(tx, path, a, now=209)
        assert archived.status == "done" and f"Roll confirmation #{key}" in archived.detail
        assert tx.execute("SELECT status FROM question_records WHERE question_id=?", (key,)).fetchone()[0] == "stale"
    for kind in ("confirm", "attack.action", "attack.option"):
        raw = json.dumps(dict(characters=[a], until=210, asker="roll", linked=None))
        key = questions.ask(db, kind, raw, "actor", user="101", character=a, channel="501")
        db.commit()
        if kind.startswith("attack."):
            from unittest.mock import patch
            from engine.discord import attacks as menus, decision_types
            from engine.errors import InvalidState
            prompt = menus.Prompt(path, decision_types.read_in(db, key))
            it = SimpleNamespace(user=SimpleNamespace(id=101), channel_id=501)
            with patch("time.time", return_value=209):
                prompt.check(db, it)
            with patch("time.time", return_value=210):
                try:
                    prompt.check(db, it)
                except InvalidState:
                    pass
                else:
                    raise AssertionError("attack prompt still usable")
        age(db, path, a, kind, 210 if kind == "confirm" else 209)
        db.execute("UPDATE question_records SET status='stale' WHERE kind=?", (kind,))
        db.commit()
    for miss, stamp in ((True, 5000), (False, 50000)):
        seq = iter([2, 5, 1, 1, 1, 1] if miss else [3, 3, 5, 7, 3, 4])
        options = dict(weapon=gun, target=b, volley="advantage") if miss else dict(weapon=blade, target=b)
        strike = actions.start_test(path, request("attack" + str(stamp)), "Spark", options,
                                    dice=lambda n, s: [next(seq) for _ in range(n)],
                                    contest="named", clock=lambda: stamp)
        assert strike.status == "done", strike
        cid, first, deadline = db.execute("SELECT contest_id,first_test_id,until FROM contests "
                                          "ORDER BY contest_id DESC").fetchone()
        if miss:
            active = housekeeping.inspect(db, b, "404", deadline)
            assert any(item.kind == "contest" and item.until == deadline for item in active.items)
            for sheet, user in ((a, "101"), (b, "404")):
                when = deadline + PROFILE["R24"] + 1
                item, = housekeeping.inspect(db, sheet, user, when).items
                assert item.kind == "unanswered" and item.until is recovery.NEVER
                assert "<@101>" in item.refusal and "No answer" in item.refusal
                with one_tx(db, dry=True) as tx:
                    rev, = tx.execute("SELECT revision FROM characters WHERE character_id=?", (sheet,)).fetchone()
                    req = Request("archive", user, "501", Action("sheet.archive", sheet, data=dict(revision=rev)))
                    out = actions.run(path, req, housekeeping.toggle, inside=tx, clock=lambda: when)
                    assert out.status == "refused" and out.why.code == "give_unanswered", out
                    errors, counts = transfer.host_move(path, tx, sheet, "202")
                    assert not errors and counts["review_unanswered"] == 1 and not counts.get("abandoned_unanswered")

        about = About("contest", cid)
        offers = results.offers_for(db, about, Viewer("404", b), "channel", stamp + 10, "501")
        label = "Dodge" if miss else "Oppose: Brolly"
        answer = actions.answer(path, request("answer" + str(stamp), "404", b), about,
                                next(o for o in offers if o.label == label),
                                dice=lambda n, s: [1, 4] if miss else [2, 2], clock=lambda: stamp + 10)
        assert answer.status == "done", answer
        if miss:
            for n, owner in ((a, "101"), (b, "404")):
                age(db, path, n, "attack_window", stamp + 10 + PROFILE["R24"], owner)
                with one_tx(db, dry=True) as tx:
                    errors, receipt = transfer.host_move(path, tx, n, "202")
                    assert not errors and not any(k.startswith("abandoned") for k in receipt)
        else:
            controls(db, a, {"attack_target": "Decline", "attack_back": "Decline the blow back"})
            with one_tx(db, dry=True) as tx:
                errors, receipt = transfer.host_move(path, tx, a, "202", abandon=True)
                assert not errors and receipt["abandoned_attack_target"] == receipt["abandoned_attack_back"] == 1
                attack = attack_records.of_test(tx, first)
                assert all(attack_records.closings(tx, attack).values())
                assert not housekeeping.inspect(tx, b, "404", stamp + 11).blocks
            result = About("test", attack.second)
            for who, sheet, key in (("404", b, "decline"), ("101", a, "decline_back")):
                offers = results.offers_for(db, result, Viewer(who, sheet), "channel", stamp + 11, "501")
                done = actions.answer(path, request(key, who, sheet), result, next(o for o in offers if o.key == key),
                                      clock=lambda: stamp + 11)
                assert done.status == "done", done
                pending = {"attack_back": "Decline the blow back"} if key == "decline" else {}
                controls(db, a, pending, stamp + 11)

    with one_tx(db, dry=True) as tx:
        for n, owner in ((a, "101"), (b, "404")):
            archived = toggle(tx, path, n, owner, now=stamp + 12)
            assert archived.status == "done", archived

    strike = actions.start_test(path, request("fumble"), "Spark", dict(weapon=blade, target=b),
                                dice=lambda n, s: [9] * n, contest="named", clock=lambda: 90000)
    assert strike.status == "done", strike
    about = About("contest", db.execute("SELECT max(contest_id) FROM contests").fetchone()[0])
    offers = results.offers_for(db, about, Viewer("404", b), "channel", 90010, "501")
    answer = actions.answer(path, request("dodge", "404", b), about,
                            next(o for o in offers if o.label == "Dodge"),
                            dice=lambda n, s: [1, 4], clock=lambda: 90010)
    assert answer.status == "done", answer
    with one_tx(db, dry=True) as tx:
        errors, receipt = transfer.host_move(path, tx, a, "202")
        assert not errors and receipt["review_fumble"] == 1 and not receipt["review_unanswered"], receipt

    # No answer must really settle the invitation. Let the new reading's
    # joint window lapse before archiving both sheets.
    strike = actions.start_test(path, request("unanswered"), "Spark", dict(weapon=blade, target=b),
                                dice=lambda n, s: [9] * n, contest="named", clock=lambda: 150000)
    assert strike.status == "done", strike
    cid, until = db.execute("SELECT contest_id,until FROM contests ORDER BY contest_id DESC").fetchone()
    when = until + PROFILE["R24"] + 1
    about = About("contest", cid)
    offers = results.offers_for(db, about, Viewer("101"), "channel", when, "501")
    button = next(o for o in offers if o.key == results.UNANSWERED)
    assert button.label in housekeeping.inspect(db, a, "101", when).blocks[0]
    settled = actions.answer(path, request("no-answer", sheet=None), about, button, clock=lambda: when)
    assert settled.status == "done", settled
    with one_tx(db, dry=True) as tx:
        for n, owner in ((a, "101"), (b, "404")):
            out = toggle(tx, path, n, owner, now=when + PROFILE["R24"] + 1)
            assert out.status == "done", out


def campaign_work(db, path, game):
    from imbot import superiority

    result = actions.run(path, Request("make", "101", "501", Action("start", data=dict(values={}))),
                         lambda call: contracts.start_sheet(call, "Copper", game.key, limit=100))
    n = result.made.character
    check_kinds(db, game.key, n, "101")
    if game.key == "im":
        import asyncio
        from tests.housekeeping_kinds import check_give_switch
        asyncio.run(check_give_switch(db, path, n, "101"))
    cid = campaigns.create(db, "Quay", "303")
    db.execute("INSERT INTO campaign_people(campaign_id,user_id,role,status) VALUES (?,'101',?,'active')",
               (cid, game.campaign_player_role))
    db.execute("INSERT INTO campaign_cast(campaign_id,character_id,user_id) VALUES (?,?,'101')", (cid, n))
    if game.key == "im":
        db.execute("UPDATE im_sheets SET finished=1 WHERE character_id=?", (n,))
        db.execute("INSERT INTO campaign_people(campaign_id,user_id,role,status) VALUES (?,'303',?,'active')",
                   (cid, game.campaign_gm_role))
        db.commit()
        asyncio.run(cast_menu(path, n, cid))
        db.execute("INSERT INTO im_superiority(campaign_id,revision,actor,created_at,action,phase,total) "
                   "VALUES (?,1,'303',100,'fight','fight',5)", (cid,))
        expected = {"fight": "/gm superiority"}
    else:
        holds = (counts.Hold("light", "101", None), counts.Hold("dark", "303", n))
        counts.append(db, cid, "303", 100, "reserve", "", counts.Counts(),
                      counts.Counts(values=dict(light=1, dark=1), holds=holds))
        expected = {"destiny": "/destiny withdraw"}
    db.commit()
    controls(db, n, expected)
    if game.key == "im":
        with one_tx(db, dry=True) as tx:
            tx.execute("INSERT INTO im_tasks(character_id,channel,opener,name,subject,difficulty,modifier,needed,pace) "
                       "VALUES (?, '502', '101', 'Sew', 'Spark', 'Cloudy', 0, 2, 'day')", (n,))
            task = next(i for i in contracts._read("housekeeping", tx, n, "101", "202", cid, 100).blockers if i.kind == "task")
            assert "Cancel" not in task.refusal and "seat" in task.refusal and "host" in task.refusal
    with one_tx(db, dry=True) as tx:
        problems, _ = transfer.host_move(path, tx, n, "202")
        assert problems and problems[0].kind in expected
        if game.key == "eote":
            assert any("<@303> can use /destiny withdraw sheet:" in p.refusal for p in problems)
        errors, receipt = transfer.host_move(path, tx, n, "202", abandon=True)
        assert not errors, errors
        if game.key == "im":
            assert receipt["abandoned_fight"] == 1 and superiority.current(tx, cid).phase == "prepare"
        else:
            assert receipt["abandoned_destiny"] == 2 and not counts.current(tx, cid).holds
            assert counts.current(tx, cid).values == dict(light=1, dark=1)

    from engine.table.roster import roster
    with one_tx(db, dry=True) as tx:
        refused = toggle(tx, path, n)
        assert refused.status == "refused" and "Quay" in refused.why, refused
    roster(db).leave("101", cid)
    with one_tx(db, dry=True) as tx:
        out = toggle(tx, path, n)
        assert out.status == "done", out


def panic(db, path):
    from moshbot.content import content
    from moshbot.rolls import unfinished

    result = actions.run(path, Request("make", "101", "501", Action("start")),
                         lambda call: contracts.start_sheet(call, "Brook", "mosh", limit=100))
    n = result.made.character
    check_kinds(db, "mosh", n, "101")
    db.execute("UPDATE mosh_sheets SET finished=1,career=?,health=10,max_health=10,wounds=0,max_wounds=2 "
               "WHERE character_id=?", (next(iter(content().classes)), n))
    db.executemany("INSERT INTO mosh_scores VALUES (?,?,40)", [(n, key) for key in content().scores])
    db.commit()
    result = actions.start_test(path, Request("panic", "101", "501", Action("roll", n)),
                                "Glee", {}, dice=lambda count, sides: [99])
    assert result.status == "done" and unfinished(db, n, "501"), result
    assert transfer.plan(db, n, "101", "202", int(time.time())).code == "give_panic"
    from moshbot import death
    event, = db.execute("SELECT event_id FROM events WHERE character_id=? AND kind='create'", (n,)).fetchone()
    db.execute("INSERT INTO mosh_deaths(event_id,character_id,channel) VALUES(?,?,'501')", (event, n))
    db.commit()
    data = dict(move="seal", event=event)
    req = Request("seal", "101", "501", Action("vitals", n, data=dict(data=data)))
    sealed = actions.run(path, req, lambda call: death.change(call, data), dice=lambda count, sides: [4])
    assert sealed.status == "done" and death.existing_save(db, n, None), sealed
    cid = campaigns.create(db, "Orbit", "303")
    contractor = db.execute("INSERT INTO characters(owner,name,variant) VALUES ('303','Spruce','contractor')").lastrowid
    db.execute("INSERT INTO mosh_contractors(character_id,campaign_id,hirer,occupation,salary,combat,instinct,"
               "loyalty,max_wounds,controller,beneficiary) VALUES (?,?,?,'Scout',0,30,40,50,1,'101','303')",
               (contractor, cid, n))
    db.commit()

    def obligations(tx):
        for channel, fields in enumerate((dict(overflow=3), dict(choices=[dict(face=2, name="Ash")]),
                                         dict(drawing=[dict(face=1)], chain=[dict(face=1, extra=1)]),
                                         dict(waiting=[dict(face=3, relief=6)], pending=0)), 502):
            key = tx.execute("INSERT INTO tests(roller,character_id,subject,label,channel,created_at,request,"
                             "rules_version,last_roll_or_choice_at) VALUES ('101',?,'Glee','Glee',?,100,'fixture',1,100)",
                             (n, str(channel))).lastrowid
            record = dict(kind="panic", critical=False, passed=False, **fields)
            tx.execute("INSERT INTO test_versions(test_id,version,kind,record,price,paid_by,created_at,request) "
                       "VALUES (?,1,'adjust',?,'[]','[]',100,'fixture')", (key, json.dumps(record)))

    with one_tx(db, dry=True) as tx:
        tx.execute("UPDATE characters SET owner='101' WHERE character_id=?", (contractor,))
        tx.execute("UPDATE mosh_contractors SET controller=NULL WHERE character_id=?", (contractor,))
        obligations(tx)
        expected = {"panic": "Panic required", "overflow": "Choose loss", "choice": "2 · Ash",
                    "draw": "Extra draw", "relief": "Relief", "sealed": "Check vitals"}
        controls(tx, n, expected)
        seal = next(item for item in housekeeping.inspect(tx, n, "101", 10**10).items if item.kind == "sealed")
        assert "<#501>" in seal.refusal and "host" in seal.refusal
        errors, receipt = transfer.host_move(path, tx, n, "202", abandon=True)
        assert receipt["review_contractor_payer"] == 1 and not receipt["review_wage_quotes"]
        assert not errors and all(receipt["abandoned_" + name] == 1 for name in expected)
        assert not housekeeping.inspect(tx, n, "202", 10**10).blocks
    from engine.storage.connection import using_connection
    with using_connection(path, db), one_tx(db, dry=True) as tx:
        assert results.unseal(path, seal.record, "501", "101") == "revealed"
        obligations(tx)
        for channel, key in enumerate(("panic", "overflow", "row2", "draw", "ordinary"), 501):
            test = unfinished(tx, n, str(channel))
            about = About("test", test)
            offers = results.offers_for(tx, about, Viewer("101", n), "channel", 500, str(channel))
            button = next(o for o in offers if o.key == key)
            assert any(button.label in block for block in housekeeping.inspect(tx, n, "101", 500).blocks)
            if key == "overflow":
                button = next(o for o in offers if o.key.startswith("loss_"))
            req = Request("resolve-" + key, "101", str(channel), Action("answer", n))
            out = actions.answer(path, req, about, button, inside=tx, dice=lambda count, sides: [2] * count)
            assert out.status == "done", out
        out = toggle(tx, path, n)
        assert out.status == "done", out
    controls(db, n, {"panic": "Panic required", "sealed": "Check vitals"})
    print(n)


def resume(path):
    from moshbot.rolls import unfinished

    game = replace(MOSH, data_dir=str(path.parent), db_default=str(path))
    config.configure_universal({})
    with launch.using(game), closing(connect(path)) as db:
        bootstrap(db)
        n, reason = db.execute("SELECT character_id,reason FROM events WHERE actor='host' "
                               "AND kind='sheet.transfer'").fetchone()
        from moshbot import death
        assert "abandoned Panic #" in reason and not unfinished(db, n, "501"), reason
        shown, = db.execute("SELECT shown_id FROM tests WHERE visibility='sealed'").fetchone()
        assert shown and f"sealed test #{shown} (still sealed)" in reason and not death.existing_save(db, n, None)
        assert db.execute("SELECT controller FROM mosh_contractors WHERE hirer=?", (n,)).fetchone()[0] == "202"
        test, = db.execute("SELECT test_id FROM mosh_deaths WHERE character_id=?", (n,)).fetchone()
        assert not death.may_unseal(db, test, "202")
        assert not db.execute("SELECT 1 FROM posts WHERE about_kind='reveal'").fetchone()
        assert isinstance(transfer.plan(db, n, "202", "303", int(time.time())), transfer.Plan)
        result = actions.start_test(path, Request("next", "202", "501", Action("roll", n)),
                                    "Glee", {}, dice=lambda count, sides: [12])
        assert result.status == "done", result


def main(folder):
    import os
    os.environ["BOT_LOCK_DIR"] = str(folder)
    config.configure_universal({game.env_prefix + "DISCORD_GIVE": "1" for game in (IM, MOSH, EOTE)})
    for game in (IM, MOSH, EOTE):
        root = folder / game.data_dir
        root.mkdir()
        path = root / "local.db"
        installed = replace(game, data_dir=str(root), db_default=str(path))
        fixture = ROOT / "tests" / (game.key + "_fixture.json")
        data = json.loads(fixture.read_text(encoding="utf8"))
        if game.key == "mosh":
            data["death"] = json.loads((ROOT / "tests/mosh_death_fixture.json").read_text(encoding="utf8"))
        (root / (game.key + "-content.json")).write_text(json.dumps(data), encoding="utf8")
        with launch.using(installed), closing(connect(path)) as db:
            bootstrap(db)
            if game.key != "eote":
                exercise(db, path, installed)
            if game.key == "im":
                attacks(db, path, data["weapons"])
            if game.key in ("im", "eote"):
                campaign_work(db, path, game)
            if game.key == "mosh":
                panic(db, path)


if __name__ == "__main__":
    if sys.argv[1] == "--game":
        # Install only the invented content in this fresh interpreter. Keep CLI path checks enabled.
        from unittest.mock import patch
        from scripts.move_character import main as host
        path = Path(sys.argv[sys.argv.index("--db") + 1])
        with patch.object(config, "repo_root", return_value=path.parent.parent):
            sys.exit(host())
    elif sys.argv[1] == "resume":
        resume(Path(sys.argv[2]))
    else:
        main(Path(sys.argv[1]))
