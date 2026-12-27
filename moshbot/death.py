"""PSG 27–29. One covered reading per injury, one release, independent signed costs."""
import json

from engine.table import audience, contracts, results
from engine.table.journal import Line
from engine.table.outcomes import refuse
from engine.table.records import Display, Footer, Outcome
from engine.text.i18n import render
from engine.text.post_text import escape_markdown as escape

from moshbot import campaigns
from moshbot.content import content

READ = """SELECT d.*, c.owner,c.name FROM mosh_deaths d JOIN characters c USING(character_id) """


def offer(call, event):
    # A signed change away from the table can be picked up in a linked place.
    call.tx.execute("INSERT INTO mosh_deaths(event_id,character_id,campaign_id,channel) VALUES(?,?,?,?)",
                    (event, call.character, call.campaign, call.channel))


def eligible(tx, row, channel, user, *, check=False):
    cid = row["campaign_id"]
    if row["test_id"] and row["channel"] != str(channel):
        return False
    if cid is None:
        return row["owner"] == str(user) and row["channel"] == str(channel)
    if not (results.active(tx, cid) and campaigns.here(tx, channel, cid)
            and campaigns.player(tx, cid, row["character_id"])):
        return False
    rule = audience.MEMBER if check else audience.NAMED_OR_GM
    return audience.may(tx, rule, audience.About(campaign=cid, people=(row["owner"],)), user)


def warning(tx, campaign, leaving):
    rows = tx.execute(READ + """
        WHERE d.campaign_id=? AND d.test_id IS NOT NULL
          AND (? IS NULL OR EXISTS (SELECT 1 FROM campaign_cast a WHERE a.campaign_id=d.campaign_id
              AND a.character_id=d.character_id AND a.user_id=? AND a.status='active'))
          AND NOT EXISTS (SELECT 1 FROM posts p WHERE p.about_kind='reveal' AND p.about_id=d.test_id
              AND p.side=0 AND p.part=0 AND p.private=0)
        ORDER BY d.test_id""", (campaign, leaving, leaving))
    lines = [render("death_pending", name=escape(row["name"]), number=row["test_id"],
                    sheet=row["character_id"], channel=row["channel"]) for row in rows]
    if not lines:
        return ""
    return "\n".join([render("death_leave" if leaving is not None else "death_end"), *lines])


def may_unseal(tx, test, user):
    row = tx.execute(READ + "WHERE test_id=?", (test,)).fetchone()
    return bool(row and eligible(tx, row, row["channel"], user, check=True))


def scope(tx, request):
    action = request.action
    data = action.data["data"]
    row = tx.execute(READ + "WHERE event_id=? AND character_id=?", (data["event"], action.character)).fetchone()
    if (not row or row["campaign_id"] != request.campaign
            or not eligible(tx, row, request.channel, request.actor)):
        campaigns.deny("death_only")
    permit = contracts.EventPermit("vitals", action.character)
    return contracts.EventScope("owner", (permit,), record_campaign=True,
                                versions=(contracts.TestPermit(),) if data["move"] == "seal" else ())


def revealed_effect(tx, row):
    number = row["test_id"]
    if number and results.reveal_address(tx, number):
        return results.recorded_test(tx, number).history[0].record["effect"]


def pending(tx, row):
    if not row["test_id"]:
        return ("seal",)
    effect = revealed_effect(tx, row)
    if effect is None:
        return ("check",)
    moves = []
    if effect in ("wake", "dying") and not row["duration_event"]:
        moves.append("duration")
    if effect == "wake" and not row["loss_event"]:
        moves.extend(("loss", "plus", "minus"))
    return tuple(moves)


def change(call, data):
    tx, key, move = call.tx, data["event"], data["move"]
    row = tx.execute(READ + "WHERE event_id=?", (key,)).fetchone()
    if move not in pending(tx, row) or move == "check":
        return refuse("death_stale")
    n = call.character
    if move == "seal":
        if not content().death:
            return refuse("death_missing")
        test = call.journal.reserve("death", render("death_title"), visibility="sealed")
        face = call.dice(1, 10)[0] % 10
        record = dict(kind="death", name=row["name"], face=face, effect=content().death[face])
        call.journal.reading(test, record, (), (), source="thrown")
        event = call.journal.event("vitals", n, lines=(Line("combat", None, render("death_wait", number=test)),))
        tx.execute("UPDATE mosh_deaths SET test_id=?,seal_event=?,channel=? WHERE event_id=?",
                   (test, event, call.channel, key))
    elif move == "duration":
        waking = revealed_effect(tx, row) == "wake"
        dice = call.dice(2, 10) if waking else call.dice(1, 5)
        text = render("death_minutes" if waking else "death_rounds", dice=str(dice), total=sum(dice))
        text += "\n" + render("death_duration_sign")
        event = call.journal.event("vitals", n, lines=(Line("combat", None, text),))
        tx.execute("UPDATE mosh_deaths SET duration_event=? WHERE event_id=?", (event, key))
    else:
        health, old = tx.execute("SELECT health,max_health FROM mosh_sheets WHERE character_id=?", (n,)).fetchone()
        dice = call.dice(1 if move == "loss" else 2, 5)
        loss = (max if move == "minus" else min)(dice)
        new = old - loss
        lines = [Line("combat", None, render("death_cost", label=render("death_" + move),
                                             dice=str(dice), amount=loss))]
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
    return Outcome("done")


def receipts(tx, events):
    from moshbot import warden  # signed changes also dispatch combat here
    for event in events:
        found = tx.execute("SELECT e.character_id,c.name,e.actor,e.lines FROM events e JOIN characters c "
                           "USING(character_id) WHERE event_id=? AND kind='vitals'", (event,)).fetchone()
        if found:
            n, name, actor, raw = found
            yield render("death_receipt", sheet=n, name=escape(name), actor=actor,
                         body=warden.summary([Line(**item) for item in json.loads(raw)]))


def display(tx, test, size):
    if not results.reveal_address(tx, test.id):
        return Display(render("death_title"), 0, (render("death_wait", number=test.id),), (), "")
    saved = test.history[0].record
    face = saved["face"]
    lines = [render("death_result", face=face, result=render("death_" + saved["effect"]))]
    if size == "line":
        return Display(render("death_title"), 0, tuple(lines), (), "")
    row = tx.execute(READ + "WHERE test_id=?", (test.id,)).fetchone()
    if row:
        for event in (row["duration_event"], row["loss_event"]):
            if event:
                lines.extend(receipts(tx, (event,)))
        if pending(tx, row):
            lines.append(render("death_more", sheet=test.character))
    return Display(render("death_title") + " · " + escape(saved["name"]), 0x875530, tuple(lines), (),
                   Footer(actor=f"<@{test.roller}>", number=test.id))
