"""PSG 27–29. One covered reading per injury, one release, independent signed costs."""
import json

from engine.table import pings
from engine.storage.channel_links import linked_channel, linked_to_campaign
from engine.table import audience, campaign_events, contracts, recovery, results, shown_ids, waiting_feed
from engine.table.journal import Line
from engine.table.outcomes import refuse
from engine.table.records import Display, Footer, Need, Outcome
from engine.text.i18n import render
from engine.text.post_text import escape_typed as escape

from moshbot import campaigns, contractors, rules
from moshbot.content import content

READ = """SELECT d.*, c.owner,c.name FROM mosh_deaths d JOIN characters c USING(character_id) """


def offer(call, event):
    # A signed change away from the table can be picked up in a linked place.
    call.tx.execute("INSERT INTO mosh_deaths(event_id,character_id,campaign_id,channel) VALUES(?,?,?,?)",
                    (event, call.character, call.campaign, call.channel))


def retired(tx, row):
    return ("event_id" in row.keys() and
            recovery.abandoned(tx, row["character_id"], "death", row["event_id"]))


def retirement_work(tx, n, owner, now, deleting):
    from functools import partial
    from engine.table.housekeeping import Closure, retire_item
    from engine.text.i18n import Msg

    for row in tx.execute(READ + "WHERE d.character_id=? ORDER BY d.event_id", (n,)):
        moves = pending(tx, row)
        if not moves:
            continue
        event = row["event_id"]
        origin, = tx.execute("SELECT campaign_id FROM events WHERE event_id=?", (event,)).fetchone()
        if moves == ("check",):
            # Keep the seal's original reference for all existing release checks.
            test = row["test_id"]
            item = recovery.Item("sealed", test, recovery.NEVER, "owner", "/vitals", "give_sealed",
                                 f"covered reading from injury {event}")
            yield Closure(f"sealed:{event}:{test}:{moves}", Msg("retire_sealed", event=event),
                          row["campaign_id"], row["channel"] if row["campaign_id"] else None,
                          partial(retire_item, n, item), readings=(("sealed", test),))
            continue
        item = recovery.Item("death", event, recovery.NEVER, "owner", "/vitals", "give_sealed",
                             f"Death Save from injury {event}")
        if moves == ("seal",):
            label = Msg("retire_due", event=event)
        else:
            labels = tuple(Msg("retire_" + move) for move in moves if move in ("duration", "loss"))
            label = Msg("retire_revealed", event=event, choices=labels)
        yield Closure(f"death:{event}:{row['test_id']}:{moves}", label, row["campaign_id"] or origin,
                      row["channel"] if row["campaign_id"] or origin else None, partial(retire_item, n, item))


def carried(tx, n):
    """Old releases left an unrolled call attached to an inactive seat. Include those as well."""
    rows = tx.execute(READ + "WHERE d.character_id=? AND d.test_id IS NULL ORDER BY d.event_id", (n,))
    return next((row for row in rows if not retired(tx, row) and departure(tx, row)), None)


def departure(tx, row):
    """The original button cannot roll for a different table."""
    state = campaigns.departure(tx, row["event_id"])
    if state:
        return render({"ended": "death_ended", "left": "death_left", "returned": "death_returned"}[state],
                      sheet=row["character_id"])


def seal_item(tx, character, campaign, test, shown):
    if campaign and not results.active(tx, campaign):
        return None  # An ended campaign's sealed result is permanently inaccessible.
    control = f"/vitals sheet:{character} · " + render("death_check")
    if campaign and not campaigns.player(tx, campaign, character):
        control = render("give_rejoin", control=control)
    channel, = tx.execute("SELECT channel FROM tests WHERE test_id=?", (test,)).fetchone()
    return recovery.Item("sealed", test, recovery.NEVER, "either" if campaign else "owner", control,
                         "give_sealed", f"sealed test #{shown} (still sealed)",
                         details=dict(number=shown, channel=channel))


def eligible(tx, row, channel, user, *, check=False):
    if retired(tx, row):
        return False
    cid = row["campaign_id"]
    if row["test_id"] and row["channel"] != str(channel):
        return False
    if row["test_id"] and recovery.abandoned(tx, row["character_id"], "sealed", row["test_id"]):
        return False
    if cid is None:
        return row["owner"] == str(user) and row["channel"] == str(channel)
    if not (results.active(tx, cid) and linked_to_campaign(tx, channel, cid)
            and campaigns.player(tx, cid, row["character_id"])):
        return False
    rule = audience.MEMBER if check else audience.NAMED_OR_GM
    return audience.may(tx, rule, audience.About(campaign=cid, people=(row["owner"],)), user)


def unrolled(tx, campaign):
    # Follow the current seat for an unrolled campaign injury. Solo calls stay separate.
    rows = tx.execute(READ + """
        JOIN campaign_cast a ON a.character_id=d.character_id AND a.status='active'
        JOIN events e ON e.event_id=d.event_id
        WHERE a.campaign_id=? AND d.test_id IS NULL AND e.campaign_id IS NOT NULL
        ORDER BY d.event_id""", (campaign,)).fetchall()
    return [row for row in rows if not retired(tx, row)]


def rolled_here(tx, campaign):
    """Only wounds whose original post was updated at sealing, never a carried injury."""
    return tx.execute(READ + """
        JOIN events e ON e.event_id=d.event_id AND e.campaign_id=d.campaign_id
        WHERE d.campaign_id=? AND d.event_id!=d.seal_event AND NOT EXISTS (
            SELECT 1 FROM events r WHERE r.campaign_id=d.campaign_id AND r.character_id=d.character_id
            AND r.kind IN (?,?) AND r.event_id BETWEEN d.event_id AND d.seal_event)
        ORDER BY d.event_id""", (campaign, campaign_events.LEAVE, campaign_events.REMOVE))


def released(tx, campaign):
    """Only sheets released by this end, including calls carried in from another table."""
    return sorted({n for n, event in tx.execute("""
        SELECT d.character_id,d.event_id FROM mosh_deaths d JOIN events e USING(event_id)
        JOIN events r ON r.character_id=d.character_id AND r.kind=?
        JOIN events x ON x.campaign_id=r.campaign_id AND x.request=r.request AND x.kind=?
        WHERE r.campaign_id=? AND e.campaign_id IS NOT NULL AND d.test_id IS NULL
        ORDER BY d.character_id""", (campaign_events.REMOVE, campaign_events.CAMPAIGN_ENDED, campaign))
                   if not recovery.abandoned(tx, n, "death", event)})


def waiting_to_roll(tx, campaign):
    for row in unrolled(tx, campaign):
        number = row["character_id"]
        # An earlier sealed result must be opened first. Its own line gives the channel.
        step = render("ship_ready") if existing_save(tx, number, campaign) else f"/vitals sheet:{number}"
        carried = departure(tx, row)
        if carried:
            step = render("death_carried") + " · " + step
        text = render("death_recover", sheet=number, name=escape(row["name"]), step=f"<@{row['owner']}> · {step}")
        yield waiting_feed.on_event(tx, row["event_id"], text, None if carried else "wound",
                                    key=f"death:{row['event_id']}:roll")


def waiting(tx, campaign, leaving=None, *, warning=False):
    rows = tx.execute(READ + """
        WHERE d.campaign_id=? AND d.test_id IS NOT NULL
          AND (? IS NULL OR EXISTS (SELECT 1 FROM campaign_cast a WHERE a.campaign_id=d.campaign_id
              AND a.character_id=d.character_id AND a.user_id=? AND a.status='active'))
          AND NOT EXISTS (SELECT 1 FROM posts p WHERE p.about_kind='reveal' AND p.about_id=d.test_id
              AND p.side=0 AND p.part=0 AND p.private=0)
        ORDER BY d.test_id""", (campaign, leaving, leaving)).fetchall()
    rows = [row for row in rows if (warning or campaigns.player(tx, campaign, row["character_id"]))
            and not recovery.abandoned(tx, row["character_id"], "sealed", row["test_id"])]
    shown = shown_ids.shown_many(tx, (row["test_id"] for row in rows))
    for row in rows:
        text = render("death_pending", name=escape(row["name"]), number=shown[row["test_id"]],
                      sheet=row["character_id"], channel=row["channel"])
        yield waiting_feed.on_event(tx, row["seal_event"], text, "covered",
                                    key=f"death:{row['event_id']}:wait")


def unfinished(tx, campaign, character=None):
    """Include the check itself for end cleanup. Only a published reading can owe a later step."""
    rows = tx.execute(READ + """
        WHERE d.campaign_id=? AND d.test_id IS NOT NULL
          AND (? IS NULL OR d.character_id=?) AND (duration_event IS NULL OR loss_event IS NULL)
        ORDER BY d.test_id""", (campaign, character, character))
    for row in rows:
        if moves := pending(tx, row):
            yield row, moves


def followups(tx, campaign):
    for row, moves in unfinished(tx, campaign):
        if moves != ("check",):
            yield row, moves


def steps_due(tx, row, moves, *, departed=False):
    # The two signs are alternatives for the same loss.
    step = "both" if "duration" in moves and "loss" in moves else moves[0]
    return render("death_departed" if departed else "death_due", number=shown_ids.shown(tx, row["test_id"]),
                  name=escape(row["name"]), steps=render("death_due_" + step))


def original_link(tx, row):
    address = results.reveal_address(tx, row["test_id"])
    link = linked_channel(tx, row["channel"], address[2] if address else None)
    return link and link[0] == row["campaign_id"]


def manual(tx, row, moves, *, ended, departed=False):
    due = steps_due(tx, row, moves, departed=departed)
    if ended:
        return render("death_by_hand", due=due)
    if not original_link(tx, row):
        return render("death_relink", due=due, channel=row["channel"])
    return render("death_away", due=due, sheet=row["character_id"], channel=row["channel"])


def waiting_steps(tx, campaign):
    for row, moves in followups(tx, campaign):
        if not campaigns.player(tx, campaign, row["character_id"]):
            continue
        latest = row["duration_event"] or row["loss_event"]
        due = steps_due(tx, row, moves)
        if original_link(tx, row):
            text = render("death_due_here", due=due, sheet=row["character_id"], channel=row["channel"])
        else:
            text = manual(tx, row, moves, ended=False)
        yield waiting_feed.on_event(tx, latest or row["seal_event"], text, "remaining" if latest else "revealed",
                                    key=f"death:{row['event_id']}:steps",
                                    menu_text=render("death_due_menu", due=due, channel=row["channel"]))


def warning(tx, campaign, leaving):
    lines = [item.detail for item in waiting(tx, campaign, leaving, warning=True)]
    if lines:
        lines.insert(0, render("death_leave" if leaving is not None else "death_end"))
    for row, moves in followups(tx, campaign):
        if leaving is None or campaigns.player(tx, campaign, row["character_id"]) == str(leaving):
            lines.append(manual(tx, row, moves, ended=leaving is None))
    due = [row for row in unrolled(tx, campaign) if leaving is None or row["owner"] == str(leaving)]
    if due:
        lines.append(f"{render('ship_ready')} · {render('death_title')} · {len(due)}")
        if count := sum(bool(departure(tx, row)) for row in due):
            lines.append(f"{render('death_carried')} · {count}")
        lines.append(render("death_carry"))
    return "\n".join(lines)


def may_unseal(tx, test, user):
    row = tx.execute(READ + "WHERE test_id=?", (test,)).fetchone()
    return bool(row and eligible(tx, row, row["channel"], user, check=True))


def character(tx, n):
    return tx.execute("""
        SELECT c.name,c.owner,c.character_id,a.campaign_id FROM characters c
        JOIN mosh_sheets s USING(character_id)
        LEFT JOIN campaign_cast a ON a.character_id=c.character_id AND a.status='active'
        WHERE c.character_id=? AND s.finished=1""", (n,)).fetchone()


def outside_play(tx, sheet, channel):
    cid = sheet["campaign_id"]
    return cid is not None and not linked_to_campaign(tx, channel, cid)


def scope(tx, request):
    action = request.action
    data = action.data["data"]
    if data["move"] == "later":
        sheet = character(tx, action.character)
        row = dict(sheet, channel=request.channel, test_id=None) if sheet else None
        if "event" in data:
            due = carried(tx, action.character)
            if not due or due[0] != data["event"]:
                campaigns.deny("death_stale")
    else:
        row = tx.execute(READ + "WHERE event_id=? AND character_id=?", (data["event"], action.character)).fetchone()
        if row and data["move"] == "seal" and departure(tx, row):
            campaigns.deny("death_stale")
    if (not row or row["campaign_id"] != request.campaign
            or not eligible(tx, row, request.channel, request.actor)):
        if data["move"] == "later":
            campaigns.deny("death_place", sheet=action.character)
        campaigns.deny("death_only")
    permit = contracts.EventPermit("vitals", action.character)
    return contracts.EventScope("owner", (permit,), record_campaign=True,
                                versions=(contracts.TestPermit(),) if data["move"] in ("seal", "later") else ())


def revealed_effect(tx, row):
    number = row["test_id"]
    if number and results.reveal_address(tx, number):
        return results.recorded_test(tx, number).history[0].record["effect"]


def pending(tx, row):
    if retired(tx, row):
        return ()
    if not row["test_id"]:
        return ("seal",)
    if recovery.abandoned(tx, row["character_id"], "sealed", row["test_id"]):
        return ()
    effect = revealed_effect(tx, row)
    if effect is None:
        return ("check",)
    moves = []
    if effect in ("wake", "dying") and not row["duration_event"]:
        moves.append("duration")
    if effect == "wake" and not row["loss_event"]:
        moves.extend(("loss", "plus", "minus"))
    return tuple(moves)


def existing_save(tx, n, campaign, later=False):
    rows = tx.execute("""
            SELECT test_id,channel,event_id FROM mosh_deaths d WHERE character_id=? AND campaign_id IS ?
            AND (test_id IS NOT NULL OR ?)
            AND NOT EXISTS (SELECT 1 FROM posts WHERE about_kind='reveal' AND about_id=d.test_id
                            AND side=0 AND part=0 AND private=0)
            ORDER BY test_id IS NULL, event_id""", (n, campaign, later))
    return next((r for r in rows if not recovery.abandoned(tx, n, "death", r[2])
                 and (not r[0] or not recovery.abandoned(tx, n, "sealed", r[0]))), None)


def change(call, data):
    tx, n, move = call.tx, call.character, data["move"]
    if move == "later":
        row = character(tx, n)
    else:
        key = data["event"]
        row = tx.execute(READ + "WHERE event_id=?", (key,)).fetchone()
        if move not in pending(tx, row) or move == "check":
            return refuse("death_stale")
    if move in ("seal", "later"):
        if not content().death:
            return refuse("death_missing")
        # An ordinary offer can wait behind a covered save. Never seal two, even on competing presses.
        owed = data.get("event") if move == "later" else None
        if move == "later" and not owed and carried(tx, n):
            return refuse("death_reopen", sheet=n)
        existing = existing_save(tx, n, call.campaign, move == "later" and not owed)
        if existing:
            # Only an unrolled campaign offer can move to another linked channel.
            channel = call.channel if call.campaign and not existing["test_id"] else existing["channel"]
            return refuse("death_existing", sheet=n, channel=channel)
        if move == "later" and not call.confirmed:
            prompt = render("death_resume" if owed else "death_confirm", name=escape(row["name"]), sheet=n)
            return Outcome("needs", need=Need(("combat",), prompt, {"sheet": n, "event": owed} if owed else {"sheet": n}))
        test = call.journal.reserve("death", render("death_title"), visibility="sealed")
        face = call.dice(1, 10)[0] % 10
        record = dict(kind="death", name=row["name"], face=face, effect=content().death[face])
        call.journal.reading(test, record, (), (), source="thrown")
        event = call.journal.event("vitals", n, lines=(Line("combat", None, render("death_wait", number=shown_ids.shown(tx, test), sheet=n)),))
        if owed:
            key = owed
            tx.execute("UPDATE mosh_deaths SET campaign_id=? WHERE event_id=?", (call.campaign, key))
        elif move == "later":
            key = event
            offer(call, event)
        tx.execute("UPDATE mosh_deaths SET test_id=?,seal_event=?,channel=? WHERE event_id=?",
                   (test, event, call.channel, key))
    elif move == "duration":
        waking = revealed_effect(tx, row) == "wake"
        dice = call.dice(2, 10) if waking else call.dice(1, 5)
        text = render("death_minutes" if waking else "death_rounds", dice=rules.dice_text(dice), total=sum(dice))
        text += "\n" + render("death_duration_sign")
        event = call.journal.event("vitals", n, lines=(Line("combat", None, text),))
        tx.execute("UPDATE mosh_deaths SET duration_event=? WHERE event_id=?", (event, key))
    else:
        health, old = tx.execute("SELECT health,max_health FROM mosh_sheets WHERE character_id=?", (n,)).fetchone()
        dice = call.dice(1 if move == "loss" else 2, 5)
        loss = (max if move == "minus" else min)(dice)
        new = old - loss
        lines = [Line("combat", None, render("death_cost", label=render("death_" + move),
                                             dice=rules.single_dice(dice, loss), amount=loss))]
        if new < 1:
            lines.append(Line("combat", None, render("death_manual", maximum=old, new=new)))
        else:
            tx.execute("UPDATE mosh_sheets SET max_health=?,health=? WHERE character_id=?", (new, min(health, new), n))
            contracts.revise(tx, n)
            lines.append(Line("max_health", old, new))
            if health > new:
                lines.extend((Line("health", health, new), Line("combat", None, render("death_ceiling"))))
        event = call.journal.event("vitals", n, lines=tuple(lines))
        tx.execute("UPDATE mosh_deaths SET loss_event=? WHERE event_id=?", (event, key))
    changed = (n,) if move in ("loss", "plus", "minus") and new >= 1 else ()
    return Outcome("done", notify=pings.recipients(call.actor, tx=tx, changed=changed))


def receipts(tx, events):
    from moshbot import warden  # signed changes also dispatch combat here
    for event in events:
        found = tx.execute("SELECT e.character_id,c.name,e.actor,e.lines FROM events e JOIN characters c "
                           "USING(character_id) WHERE event_id=? AND kind='vitals'", (event,)).fetchone()
        if found:
            n, name, actor, raw = found
            yield render("death_receipt", sheet=n, name=escape(name), actor=actor,
                         body=warden.summary([Line(**item) for item in json.loads(raw)]))


def released_reading(test):
    saved = test.history[0].record
    return saved["face"], render("death_" + saved["effect"])


def display(tx, test, size):
    if not results.reveal_address(tx, test.id):
        return Display(render("death_title"), 0, (render("death_wait", number=test.shown, sheet=test.character),), (), "")
    saved = test.history[0].record
    face, effect = released_reading(test)
    lines = [render("death_result", face=face, result=effect)]
    if size == "line":
        return Display(render("death_title"), 0, (escape(saved["name"]) + " · " + lines[0],), (), "")
    row = tx.execute(READ + "WHERE test_id=?", (test.id,)).fetchone()
    if row:
        if saved["effect"] == "dead":
            hires = [contractors.title(k) for k in contractors.hired(tx, test.character)
                     if k["campaign_id"] == test.campaign and k["campaign_state"] == "active"
                     and contractors.status(k) == "serving"]
            if hires:
                lines.append(render("contract_orphan", roster=", ".join(hires)))
        for event in (row["duration_event"], row["loss_event"]):
            if event:
                lines.extend(receipts(tx, (event,)))
        if moves := pending(tx, row):
            if test.campaign and (not campaigns.player(tx, test.campaign, test.character) or not original_link(tx, row)):
                lines.append(manual(tx, row, moves, ended=not results.active(tx, test.campaign)))
            else:
                lines.append(render("death_more", sheet=test.character))
    lines.append(f"<@{test.roller}>")
    return Display(render("death_title") + " · " + escape(saved["name"]), 0x875530, tuple(lines), (),
                   Footer(number=test.shown))
