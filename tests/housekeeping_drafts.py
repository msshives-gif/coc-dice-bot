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
from engine import config
from engine.bootstrap import bootstrap
from engine.storage.connection import connect
from engine.storage import campaigns, questions
from engine.storage.one_tx import one_tx
from engine.table import actions, contracts, counts, housekeeping, recovery, results, transfer
from engine.table.records import About, Action, Request, Viewer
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
                controls(tx, n, {"task": "/extended edit", "shared_build": "Stop sharing"})
                problems, counts = transfer.host_move(path, tx, n, "202", abandon=True)
                assert not problems and counts["abandoned_task"] == 1
                assert counts["abandoned_shared_build"] == 1 and not builds.read(tx, n)
                assert tx.execute("SELECT state FROM im_tasks WHERE character_id=?", (n,)).fetchone()[0] == "cancelled"
            db.execute("UPDATE im_tasks SET state='cancelled' WHERE character_id=?", (n,))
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
    item = next(i for i in active.items if i.kind == kind)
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
    for kind in ("confirm", "attack.action", "attack.option"):
        raw = json.dumps(dict(characters=[a], until=210, asker="roll"))
        questions.ask(db, kind, raw, "actor", user="101", character=a, channel="501")
        db.commit()
        age(db, path, a, kind, 210)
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
            age(db, path, b, "contest", deadline, "404")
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


def campaign_work(db, path, game):
    from imbot import superiority

    result = actions.run(path, Request("make", "101", "501", Action("start", data=dict(values={}))),
                         lambda call: contracts.start_sheet(call, "Copper", game.key, limit=100))
    n = result.made.character
    cid = campaigns.create(db, "Quay", "303")
    db.execute("INSERT INTO campaign_people(campaign_id,user_id,role,status) VALUES (?,'101',?,'active')",
               (cid, game.campaign_player_role))
    db.execute("INSERT INTO campaign_cast(campaign_id,character_id,user_id) VALUES (?,?,'101')", (cid, n))
    if game.key == "im":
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


def panic(db, path):
    from moshbot.content import content
    from moshbot.rolls import unfinished

    result = actions.run(path, Request("make", "101", "501", Action("start")),
                         lambda call: contracts.start_sheet(call, "Brook", "mosh", limit=100))
    n = result.made.character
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
    with one_tx(db, dry=True) as tx:
        for channel, fields in enumerate((dict(overflow=3), dict(choices=[dict(face=2, name="Ash")]),
                                          dict(drawing=True), dict(waiting=True)), 502):
            key = tx.execute("INSERT INTO tests(roller,character_id,subject,label,channel,created_at,request,"
                             "rules_version,last_roll_or_choice_at) VALUES ('101',?,'Glee','Glee',?,100,'fixture',1,100)", (n, str(channel))).lastrowid
            record = dict(kind="panic", critical=False, passed=False, **fields)
            tx.execute("INSERT INTO test_versions(test_id,version,kind,record,price,paid_by,created_at,request) "
                       "VALUES (?,1,'adjust',?,'[]','[]',100,'fixture')", (key, json.dumps(record)))
        expected = {"panic": "Panic required", "overflow": "Choose loss", "choice": "2 · Ash",
                    "draw": "Extra draw", "relief": "Relief", "sealed": "Check vitals"}
        controls(tx, n, expected)
        errors, receipt = transfer.host_move(path, tx, n, "202", abandon=True)
        assert not errors and all(receipt["abandoned_" + name] == 1 for name in expected)
        assert not housekeeping.inspect(tx, n, "202", 10**10).blocks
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
    config.configure_universal({})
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
