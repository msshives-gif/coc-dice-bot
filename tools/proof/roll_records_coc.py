"""Read all physical test records independently of the compatibility views."""
import json


def _check(condition, what):
    if not condition:
        raise ValueError(f"unmapped test data: {what}")


def _throws(rows):
    return isinstance(rows, list) and all(
        set(t) == {"sides", "faces"} and type(t["sides"]) is int and t["faces"]
        and all(type(n) is int and 0 <= n <= t["sides"] for n in t["faces"]) for t in rows)


def decode(db):
    rolls, spends, expected, personal = [], [], {}, {}
    versions = {}
    for v in db.execute("SELECT * FROM test_versions ORDER BY rowid"):
        n, k, req, kind, record, source, rereads, throws, chosen, price, paid, stamp, origin = v
        _check(rereads is None and chosen is None and k in (1, 2), (n, k))
        if origin == "action":
            _check(req and (req.startswith("tests:") or req.isdecimal()), req)
            tests, contests, events = expected.setdefault(req, ([], [], []))
            tests.append(n)
            if k == 1:
                _check((source == "derived" and throws is None) or
                       (source == "thrown" and throws and _throws(json.loads(throws))), source)
        else:
            _check(origin == "import" and req is None and source is None and throws is None, origin)
        versions[n, k] = v

    matches = {}
    stored = {}
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='posts'").fetchone():
        stored = {(n, side): mid for n, side, mid in db.execute(
            "SELECT about_id,side,message_id FROM posts WHERE about_kind='contest' AND private=0 AND part=0")}
    for c in db.execute("SELECT * FROM contests"):
        n, k, state, first, second, starter, channel, may, until, a, b, origin = c
        _check(n == first and k == 1 + (second is not None) and may == "others"
               and state == ("open" if second is None else "answered")
               and (a, b) == (stored.get((n, 1)), stored.get((n, 2))) and (until is None if origin == "import" else type(until) is int), tuple(c))
        for side in (first, second):
            if side is not None:
                _check(side not in matches, side)
                matches[side] = c
    payments = {}
    for number, n, version, actor, kind, record, key, stamp, event in db.execute(
            "SELECT * FROM payments ORDER BY payment_id"):
        fields = json.loads(record)
        names = "old_effective new_effective old_level new_level luck_before luck_after".split()
        _check(set(fields) == set(names) and version == 2 and n not in payments and kind == "luck_spent", number)
        spends.append((number, n, actor, kind, *(fields[col] for col in names), key, stamp))
        payments[n] = actor, fields["luck_before"], fields["luck_after"], event, stamp

    concealed = {r[0] for r in db.execute("SELECT ref FROM events WHERE kind='concealed_roll'")}
    links = dict(db.execute("SELECT roll_id,replaces_roll_id FROM roll_talents WHERE how='applied'"))
    for t in db.execute("SELECT * FROM tests ORDER BY test_id"):
        (n, req, actor, hero, typed, subject, label, channel, rules, replaces, contest, post, last, stamp,
         origin, parent, campaign, visibility, was, local, permanent) = (
            t[key] for key in ("test_id request roller character_id typed_name subject label channel rules_version "
                               "replaces contest_id post last_roll_or_choice_at created_at origin parent_test_id "
                               "campaign_id visibility was_character local_channel permanent").split())
        v = versions.pop((n, 1))
        f = json.loads(v["record"])
        _check(v["kind"] == "reading" and v["request"] == req and v["origin"] == origin
               and v["created_at"] == stamp and v["price"] == v["paid_by"] == "[]"
               and post is None and permanent == 1 and replaces == links.pop(n, None), n)
        _check(set(f) == set(("investigator_name guild_id luck_scope subject_key subject_label target base_value "
                              "difficulty bonus_penalty dice_json natural natural_level rules_json visibility "
                              "effective effective_level " + ("updated_at" if origin == "import"
                                                             else "local_rules")).split()), n)
        name = f["investigator_name"]
        _check(f["subject_label"] == label and f["visibility"] == ("private" if visibility == "concealed"
               else visibility) and f["effective"] == f["natural"], n)
        if origin == "action" and hero is None and not was and subject == "numeric":
            _check(typed.isdigit() and int(typed) == f["target"], n)
        else:
            _check(typed == (None if hero is not None else name if was or origin == "import" else label)
                   and (not was or (name is not None and hero is None)), n)
        _check((last is None and origin == "import") or type(last) is int, n)
        if campaign is not None:
            _check((visibility == "concealed") == (n in concealed), n)
        if contest is not None:
            c = matches.pop(n)
            _check(c["contest_id"] == contest and (n != contest or
                   (c["starter"], c["channel"], c["origin"]) == (actor, channel, origin)), n)
            for k in (1, 2):
                if (entry := v if k == 1 else versions.get((n, k))) and entry["request"]:
                    group = expected[entry["request"]][1]
                    if contest not in group:
                        group.append(contest)
        if local:
            _check(channel == "", n)
            channel = None
        if f.get("local_rules"):
            _check(rules == 0, n)
            rules = None
        adj = versions.pop((n, 2), None)
        current, updated = f, f.get("updated_at", stamp)
        if adj:
            current, updated = json.loads(adj["record"]), adj["created_at"]
            payer, before, after, event, at = payments.pop(n)
            _check(set(current) == {"effective", "effective_level", "luck_spent"}
                   and adj["kind"] == "adjust" and adj["source"] is adj["throws"] is None
                   and before - after == current["luck_spent"] == f["natural"] - current["effective"]
                   and json.loads(adj["price"]) == [{"luck": after-before}]
                   and json.loads(adj["paid_by"]) == ([] if event is None else [event]), n)
            if adj["request"]:
                _check(event is not None and updated == at, n)
                expected[adj["request"]][2].append(event)
                if f["luck_scope"] == "personal":
                    _check(event not in personal, n)
                    personal[event] = (n, payer, before, after, adj["request"], at, hero)
            if event is not None and f["luck_scope"] == "campaign":
                _check(db.execute("SELECT 1 FROM events WHERE event_id=? AND ref=? AND kind='luck_spend'",
                                  (event, n)).fetchone() or campaign is None, n)
        rolls.append((n, actor, hero, name, campaign, channel, f["guild_id"], f["luck_scope"], subject,
                      f["subject_key"], label, f["target"], f["base_value"], f["difficulty"], f["bonus_penalty"],
                      f["dice_json"], f["natural"], f["natural_level"], f["rules_json"], rules, f["visibility"],
                      "original" if parent is None else "pushed", parent, current.get("luck_spent", 0),
                      current["effective"], current["effective_level"], int(bool(adj)), stamp, updated, contest)
                     + ((t["shown_id"],) if "shown_id" in t.keys() else ()))
    _check(not (versions or matches or payments or links), "orphan")
    for req, outcome, created, confirm in db.execute("SELECT * FROM receipts WHERE request GLOB 'tests:*'"):
        tests, contests, events = expected.pop(req)
        saved = json.loads(outcome)
        _check(type(created) is int and confirm is None and _throws(saved.pop("throws")) and saved == dict(
            status="done", tests=tests, contests=contests, events=events, made=dict(character=None, rows={}),
            redraw=[]), req)
    for req, (tests, contests, events) in expected.items():
        row = db.execute("SELECT outcome FROM receipts WHERE request=?", (req,)).fetchone()
        _check(row and req.isdecimal() and (events or not contests), "missing receipt")
        saved = json.loads(row[0])
        if events:
            payment = db.execute("SELECT record, external_key FROM payments WHERE test_id=? AND event_id=?",
                                 (tests[0], events[0])).fetchone()
            _check(len(events) == 1 and payment and payment[1] == req and saved["tests"] == tests
                   and saved["events"] == events and saved["contests"] == contests and saved["status"] == "done"
                   and saved["redraw"] in ([f"test:{tests[0]}", "offer:luck_" + d] for d in
                                           ("regular", "hard", "extreme", "aug_fifth", "aug_mythos", "aug_both"))
                   and _throws(saved["throws"]), req)
            continue
        parent, = db.execute("SELECT parent_test_id FROM tests WHERE test_id=?", (tests[0],)).fetchone()
        _check(parent and saved["tests"] == tests and saved["redraw"] == [f"test:{parent}", "offer:push"]
               and _throws(saved["throws"]), req)
    return {"rolls": rolls, "roll_events": spends}, personal


def personal_payment(row, pending):
    """The event and the numbered payment encode one spend, including both scores."""
    (number, request, action, kind, hero, actor, authority, reason, lines, follows, reads, reverts,
     pays, test, version, stamp, campaign, silent, ref, origin, given) = row
    n, payer, before, after, req, at, subject = pending.pop(number)
    _check((test, version, actor, request, stamp) == (n, 2, payer, req, at)
           and (subject is None or subject == hero) and number < 0 and origin == "action"
           and action == number and follows is reverts is campaign is ref is None and not silent and given
           and (authority, reason, reads, kind) == ("owner", "", "[]", "luck_spent")
           and json.loads(pays) == dict(effect=kind, payer=hero, beneficiary=hero, source="luck", lasting=False, also=None)
           and json.loads(lines) == [dict(key="luck", old=before, new=after, asked=None, row=None)], n)
