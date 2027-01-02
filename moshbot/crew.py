"""PSG 4–5, 18, 21. A crew offer is optional. A check is a question for one owner."""
import json

from engine.storage import questions
from engine.storage.channel_links import linked_to_campaign
from engine.table import audience, journal, results
from engine.table.journal import Line
from engine.text import limits
from engine.text.i18n import render
from engine.text.post_text import escape_mentions, escape_typed

from moshbot import campaigns
from moshbot.content import content


def session(tx, campaign):
    return tx.execute("SELECT count(*),coalesce(max(event_id),0) FROM events WHERE campaign_id=? "
                      "AND kind='session'", (campaign,)).fetchone()


def available(tx, campaign, character):
    _, start = session(tx, campaign)
    return bool(start and not tx.execute("SELECT 1 FROM events WHERE campaign_id=? AND character_id=? "
                                         "AND kind='session_edge' AND event_id>?", (campaign, character, start)).fetchone())


def can_spend(tx, cid, channel, character, actor):
    return (bool(cid) and results.active(tx, cid) and linked_to_campaign(tx, channel, cid)
            and campaigns.player(tx, cid, character) == actor and available(tx, cid, character))


def spend(call, row):
    if (not content().classes.get(row["career"], {}).get("session_edge")
            or not can_spend(call.tx, call.campaign, call.channel, call.character, call.actor)):
        campaigns.deny("crew_spent")
    call.journal.event("session_edge", call.character, lines=(Line("session_edge", 1, 0),))


def ask(call, event, subject, *, character=None, note=None, minus=False, ship_call=None):
    character = character or call.character
    owner = campaigns.player(call.tx, call.campaign, character)
    terms = dict(subject=subject, label=content().saves.get(subject, render("roll_panic")))
    if minus:
        terms["distress_minus"] = True
    if note:
        terms["note"] = note
    if ship_call:
        terms["ship_call"] = ship_call
    career, = call.tx.execute("SELECT career FROM mosh_sheets WHERE character_id=?", (character,)).fetchone()
    terms["class_use"] = bool(content().classes.get(career, {}).get("session_edge"))
    return questions.ask(call.tx, "crew_check", json.dumps(terms), audience.ACTOR, campaign=call.campaign,
                         user=owner, character=character, channel=call.channel, event=event)


def call_status(key, label, status):
    if status == "open":
        return render("crew_open", key=key, label=label)
    state = status if status in ("answered", "withdrawn") else "closed"
    text = render("crew_settled", key=key, label=label, state=state)
    return text + panic_reminder(label) if state == "closed" else text


def panic_reminder(label):
    return " " + render("crew_manual_panic") if label == render("roll_panic") else ""


def departing_calls(tx, campaign, character, *, preview=False):
    rows = tx.execute("""
        SELECT question_id,name,json_extract(snapshot,'$.label') FROM question_records JOIN characters USING(character_id)
        WHERE campaign_id=? AND character_id=? AND kind='crew_check' AND status='open' ORDER BY question_id""",
                      (campaign, character))
    groups = {}
    for key, name, label in rows:
        groups.setdefault((name, label), []).append(f"#{key}")
    for (name, label), keys in groups.items():
        code = "crew_leaving" if preview else "crew_left"
        if len(keys) > 1:
            code += "_many"
        yield render(code, keys=", ".join(keys), name=escape_typed(name), label=label) + panic_reminder(label)


def outstanding(tx, cid, key):
    return tx.execute("SELECT character_id,channel_id,snapshot FROM question_records WHERE campaign_id=? "
                      "AND question_id=? AND kind='crew_check' AND status='open'", (cid, key)).fetchone()


def require_answer(call, key, subject):
    """Consume only inside the roll transaction. Invalid options or a failed throw roll it back."""
    due = call.tx.execute(
        "SELECT question_id,snapshot FROM question_records WHERE campaign_id=? AND user_id=? "
        "AND channel_id=? AND character_id=? AND status='open' AND kind='crew_check' ORDER BY question_id",
        (call.campaign, call.actor, call.channel, call.character)).fetchall()
    if key is None:
        if due:
            campaigns.deny("crew_wait")
        return
    if not any(n == key and json.loads(data)["subject"] == subject for n, data in due):
        campaigns.deny("crew_closed")
    if not questions.finish(call.tx, key, "answered", call.actor, subject):
        campaigns.deny("crew_closed")
    return next(json.loads(data) for n, data in due if n == key)


def response(row, subject, failed, critical, learned, acquired=None):
    """Match the acting class or warn the roller about a nearby class, without assuming a crew."""
    data = content()
    career = data.classes.get(row["career"], {})
    triggers = set()
    if subject.kind == "panic" or (critical and failed):
        triggers.add("panic_check")
    if failed:
        triggers.add("panic" if subject.kind == "panic" else "failed:" + subject.key)
    notes = [career["response"]] if career.get("trigger") in triggers else []
    if row["career"] and row["career"] not in data.classes:
        notes.append(render("sheet_uninstalled", name=escape_typed(row["career"])))
    if "panic" in triggers:
        # PSG 25. A learned skill alone does not record how it was acquired.
        for other in data.classes.values():
            if other != career and other["name"] == acquired:
                notes.append(other["response"])
            elif other != career and other.get("trigger") == "panic" and other.get("training") in learned:
                if save := other.get("crew_save"):
                    notes.append(render("crew_acquired_save", name=other["name"], save=data.saves[save]))
                else:
                    notes.append(render("crew_acquired", name=other["name"], note=other["response"]))
    notes.extend(c["response"] for c in data.classes.values() if c.get("trigger") == "nearby:" + subject.key)
    if subject.kind == "rest":
        save = subject.parts["save"]
        code = subject.parts["code"]
        if career.get("trigger") == "failed:" + code:
            notes.append(render("rest_response_failed", save=save, note=career["response"]))
        for other in data.classes.values():
            if other.get("trigger") == "nearby:" + code:
                notes.append(render("rest_response_nearby", save=save, note=other["response"]))
    return notes


def effects(test):
    return [effect for v in test.history for effect in v.record.get("crew", ())]


def add(tx, test, roll, cast, scope, label, amount=0, save=None, holders=None, echo=None):
    count = journal.version_of(tx, test)
    slot = count * 1000 + len(roll.setdefault("crew", []))
    roll["crew"].append(dict(slot=slot, scope=scope, label=label, amount=amount, save=save))
    if echo:
        roll["crew"][-1]["echo"] = echo
    tx.executemany("INSERT INTO mosh_offers(test_id,slot,character_id,condition_id) VALUES (?,?,?,?)",
                   [(test, slot, n, holders.get(n) if holders else None)
                    for n in cast if holders is None or n in holders])


def offer(call, test, row, roll):
    """Freeze effect, audience and, for a reactive condition, the last eligible instance."""
    cid, tx = call.campaign, call.tx
    career = content().classes.get(row["career"], {})
    failed_save = roll["kind"] == "save" and not roll["passed"]
    if roll["kind"] == "panic" and not roll["passed"] and "crew_save" not in career:
        from moshbot import accounts
        acquired = accounts.account(tx, call.character)["response"]
        if acquired:
            career = content().classes[acquired]
    class_save = roll["kind"] == "panic" and not roll["passed"] and "crew_save" in career
    class_stress = failed_save and career.get("trigger") == "failed:" + roll.get("code", "") and "crew_stress" in career
    if (not cid or not results.active(tx, cid) or not linked_to_campaign(tx, call.channel, cid)
            or campaigns.player(tx, cid, call.character) != call.actor):
        if class_save or class_stress:
            roll["manual_crew"] = True
        return
    cast = [p.character_id for p in campaigns.Roster(tx).active_participants(cid) if p.character_id != call.character]
    if class_save:
        code = career["crew_save"]
        add(tx, test, roll, cast, "ally", render("crew_save", save=content().saves[code]), save=code)
    if roll["kind"] in ("save", "rest") and not roll["passed"]:
        if class_stress:
            add(tx, test, roll, cast, "ally", career["name"], career["crew_stress"])
        for effect in content().panic:
            if "echo" in effect:
                code = "echo:" + str(effect["face"])
                # AUTOINCREMENT bounds the original set even if the newest instance is removed.
                holders = dict(tx.execute("SELECT character_id,max(condition_id) FROM mosh_conditions "
                                          "WHERE code=? GROUP BY character_id", (code,)))
                if any(n in holders for n in cast):
                    add(tx, test, roll, cast, "holder", effect["name"], effect["echo"], holders=holders, echo=code)
    for item in roll.get("rows", ()):
        if not item.get("deferred"):
            for scope in ("close", "all"):
                if amount := item.get(scope + "_stress"):
                    add(tx, test, roll, cast, scope, item["name"], amount)


def description(effect):
    show = escape_typed if effect.get("raw_label") else escape_mentions
    line = render("crew_" + effect["scope"], label=show(effect["label"]))
    if effect["amount"]:
        line += render("crew_gain", n=effect["amount"])
    if effect["scope"] == "holder" and not effect.get("echo"):
        line += " " + render("crew_legacy_holder", n=effect["amount"])
    return line


def call_overflow(owners):
    extra = len(set(owners)) - limits.MENTION_USERS
    if extra > 0:
        return render("ship_call_more", n=extra, limit=limits.MENTION_USERS)


def open_shares(tx, campaign, test, slot):
    if not results.active(tx, campaign):
        return []
    return tx.execute("SELECT character_id,owner FROM mosh_offers JOIN characters USING(character_id) "
                      "WHERE test_id=? AND slot=? AND status='open' ORDER BY character_id",
                      (test, slot)).fetchall()


def open_for(tx, test, effect):
    # Older offers have only their single original ID and no effect code.
    return [n for n, in tx.execute(
        "SELECT o.character_id FROM mosh_offers o WHERE test_id=? AND slot=? AND status='open' "
        "AND (o.condition_id IS NULL OR EXISTS (SELECT 1 FROM mosh_conditions c "
        "WHERE c.character_id=o.character_id AND (c.condition_id=o.condition_id OR "
        "(c.code=? AND c.condition_id<o.condition_id)))) ORDER BY o.character_id",
        (test, effect["slot"], effect.get("echo")))]


def offer_available(tx, test, effect, viewer=None):
    if not results.active(tx, test.campaign) or not linked_to_campaign(tx, test.channel, test.campaign):
        return False
    eligible = open_for(tx, test.id, effect)
    if viewer and not audience.is_gm(tx, test.campaign, viewer.user):
        seat = campaigns.Roster(tx).seat(test.campaign, viewer.user)
        return seat is not None and seat.character_id in eligible
    return bool(eligible)


def offer_lines(tx, test, viewer):
    offers = effects(test)
    if not offers:
        if test.visibility == "public" and any(v.record.get("manual_crew") for v in test.history):
            yield render("crew_manual")
        return
    slots = {slot for slot, in tx.execute("SELECT DISTINCT slot FROM mosh_offers WHERE test_id=?", (test.id,))}
    enabled = False
    for i, effect in enumerate(offers, 1):
        yield f"{i} · {description(effect)}"
        if not slots:
            continue
        if effect["slot"] not in slots:
            yield render("crew_empty")
        elif offer_available(tx, test, effect, viewer):
            enabled = True
        elif open_for(tx, test.id, effect):
            other = viewer and offer_available(tx, test, effect)
            yield render("crew_other" if other else "crew_closed")
        else:
            yield render("crew_taken")
    if not slots:
        yield render("crew_empty")
    elif enabled:
        yield render("crew_offer")


def lookup(tx, cid, channel, number, slot):
    try:
        test = results.recorded_test(tx, number)
    except results.Unreadable:
        return None
    if (test and test.campaign == cid and test.channel == str(channel) and test.visibility == "public"
            and results.active(tx, cid) and linked_to_campaign(tx, channel, cid)):
        return next((item for item in effects(test) if item["slot"] == slot), None)


def ship_offer(call, test, reading, players, amount):
    """SBT 6–7. Frozen audience, acceptance before any Panic call."""
    add(call.tx, test, reading, players, "aboard", reading["name"], amount)
    if escape_typed(reading["name"]) != reading["name"]:
        reading["crew"][-1]["raw_label"] = True
    reading["crew"][0]["panic"] = reading["critical"]


def passenger_names(saved):
    """Older records already escaped Markdown, but could still contain Discord tags."""
    show = escape_typed if saved.get("raw_passengers") else escape_mentions
    for n, name in saved["passengers"]:
        yield n, show(name)


def status_lines(tx, test, effect, *, history=False, only_open=False):
    active = results.active(tx, test.campaign)
    if not history:
        yield description(effect)
    for _, line in passenger_lines(tx, test, effect, active, only_open=only_open):
        yield line
    if active and not history and effect["panic"] and linked_to_campaign(tx, test.channel, test.campaign):
        yield render("ship_calls")


def passenger_lines(tx, test, effect, active, *, only_open=False):
    """Keep names separate for the short menu, including names containing the line separator."""
    states = dict(tx.execute("SELECT character_id,status FROM mosh_offers WHERE test_id=? AND slot=?",
                             (test.id, effect["slot"])))
    for n, name in passenger_names(test.history[0].record):
        status = states.get(n)
        if only_open and (not active or status != "open" or not campaigns.player(tx, test.campaign, n)):
            continue
        if status == "taken":
            result = tx.execute("SELECT lines FROM events WHERE character_id=? AND kind='crew' "
                                "AND json_extract(lines,'$[0].asked')=? AND json_extract(lines,'$[0].row')=?",
                                (n, test.id, effect["slot"])).fetchone()
            note = render("ship_taken")
            for change in json.loads(result[0]) if result else ():
                key = change["key"]
                if key.startswith("score:"):
                    note += " · " + content().scores.get(key[6:], key[6:])
                elif key != "stress":
                    continue
                note += f' · {change["old"]} → {change["new"]}'
            if effect["panic"]:
                note += render("ship_called")
        elif active and status == "open":
            current = tx.execute("SELECT stress FROM mosh_sheets WHERE character_id=?", (n,)).fetchone()
            excess = current[0] + effect["amount"] - content().rules["cap"] if current else 0
            note = render("ship_pending", amount=effect["amount"]) if effect["amount"] else render("ship_ready")
            if excess > 0:
                note += render("ship_excess", n=excess)
            if effect["panic"]:
                note += render("ship_next")
        else:
            note = render("ship_expired")
            if effect["panic"]:
                note += render("ship_expired_panic")
        yield name, f"#{n} {name} · {note}"


def collective(effect):
    # PSG 21. A Close row needs an individual decision about proximity.
    return effect["scope"] in ("all", "aboard")


def take_label(effect, i):
    """The button an owner, or a Warden choosing a sheet, presses to take this effect."""
    if effect["scope"] == "aboard":
        return render("ship_accept" if effect["amount"] else "ship_call")
    return render("crew_take_all" if effect["scope"] == "all" else "crew_take", i=i)


def take_button(tx, test, slot):
    roll = results.recorded_test(tx, test)
    return next((take_label(item, i) for i, item in enumerate(effects(roll), 1) if item["slot"] == slot), "")


def group_targets(tx, cid, channel, test, slot):
    effect = lookup(tx, cid, channel, test, slot)
    if not effect or not collective(effect):
        return (), ()
    ready, excess = [], []
    for n in open_for(tx, test, effect):
        if campaigns.player(tx, cid, n):
            stress, = tx.execute("SELECT stress FROM mosh_sheets WHERE character_id=?", (n,)).fetchone()
            (excess if stress + effect["amount"] > content().rules["cap"] else ready).append(n)
    return ready, excess
