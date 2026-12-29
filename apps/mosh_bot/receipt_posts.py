"""Addresses of public follow-ups. Edit only the original post after the answer commits."""
import json
import logging
import sqlite3

import discord

from engine.discord import roll_posts, roll_address, rolls, tasks
from engine.storage import questions
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table import results
from engine.text import limits
from engine.text.i18n import render
from engine.text.post_text import split_message
from moshbot import campaigns, care as procedures, combat, contractors, death, warden


def remember(view, path, event, calls=(), *, kind=None):
    """The shared sender calls on_held only for the public message with the controls."""
    def posted():
        try:
            with get_conn(path) as conn, one_tx(conn) as tx:
                if kind:
                    results.note_receipt(tx, event, kind, str(view.post_channel_id), str(view.message.id))
                elif calls:
                    for key, _ in calls:
                        questions.posted(tx, key, str(view.message.id), None)
                else:
                    procedures.remember_post(tx, event, view.message.id)
        except sqlite3.Error:
            logging.getLogger(__name__).warning("Could not save control address for event %s", event)
    view.on_held = posted
    return view


async def refresh_post(it, channel, message, *, roll=None, closed=False, event=None, text=None, view=None):
    """Best-effort cleanup after the receipt. A missing old post is not a delivery failure."""
    try:
        if roll is None:
            if str(it.channel_id) == channel:
                target = roll_address.public_message(it, channel, message)
            else:
                target = it.client.get_partial_messageable(int(channel)).get_partial_message(int(message))
            fields = {}
            if event:
                with get_conn(it.client.db_path) as tx:
                    row = tx.execute(warden.EVENTS + "AND e.event_id=?", (event,)).fetchone()
                    if row and row[5] in ("crew", "call"):
                        text = warden.notice(tx, row, revealed={}, settled=True)
                        if closed:
                            text += "\n" + render("camp_closed")
            if text:
                fields.update(content=text, allowed_mentions=discord.AllowedMentions.none())
            await target.edit(view=view, **fields)
        else:
            posts = roll_posts.Posts(it, rolls.press)
            posts.channel = channel

            def destination():
                if str(it.channel_id) == channel and hasattr(it.channel, "get_partial_message"):
                    return it.channel
                return it.client.get_partial_messageable(int(channel))

            if not await posts.redraw_post(roll, message, resolve_channel=destination,
                                           closed_text=render("camp_closed") if closed else None):
                raise LookupError("Roll no longer editable")
    except (discord.HTTPException, OSError, LookupError):
        logging.getLogger(__name__).warning("Could not refresh completed controls on %s in %s", message, channel)


def close_call(tx, it, key, *, ended=False):
    # Several questions can share one host. Only its last answer retires the button.
    row = tx.execute("""
        SELECT q.channel_id,q.message_id,CASE WHEN json_extract(q.snapshot,'$.note') IS NULL
            AND count(*)=1 THEN q.event_id END
        FROM question_records q JOIN question_records other
          ON other.channel_id=q.channel_id AND other.message_id=q.message_id AND other.kind=q.kind
        WHERE q.question_id=? AND q.kind='crew_check'
        GROUP BY q.question_id HAVING sum(other.status='open')=0""", (key,)).fetchone()
    if row:
        tasks.schedule(refresh_post(it, row[0], row[1], event=row[2], closed=ended))


def redraw(tx, it, number):
    channel, = tx.execute("SELECT channel FROM tests WHERE test_id=?", (number,)).fetchone()
    if message := results.post_id(tx, number, channel):
        tasks.schedule(refresh_post(it, channel, message, roll=number))


def unclaimed(tx, event):
    return tx.execute("SELECT 1 FROM mosh_survivors WHERE event_id=? AND claimed=0", (event,)).fetchone()


def finish_session(tx, it, event):
    if not unclaimed(tx, event):
        clear(tx, it, event, "session")


def replace_previous(tx, it, campaign, kind, event):
    previous, = tx.execute("SELECT max(event_id) FROM events WHERE campaign_id=? AND kind=? AND event_id<?",
                           (campaign, kind, event)).fetchone()
    if previous and (kind != "session" or unclaimed(tx, previous)):
        clear(tx, it, previous, kind)


def clear(tx, it, event, kind, **fields):
    if post := results.receipt_address(tx, event, kind):
        tasks.schedule(refresh_post(it, *post, **fields))


def injury_text(tx, row, notice):
    n, event = row["character_id"], row["event_id"]
    # Only the final part carries controls. Keep the rest of that receipt intact.
    signed = tx.execute(warden.EVENTS + "AND e.event_id=? AND e.kind='fight'", (event,)).fetchone()
    owner = (row["owner"],)
    text = (combat.injury_post(warden.notice(tx, signed, revealed={}), owner) if signed
            else next(combat.receipts(tx, (event,), owner)))
    part = split_message(text)[-1]
    calls = {render(code, sheet=n) for code in ("hit_death", "hit_solo_death", "hit_immediate")}
    part = "\n".join(line for line in part.splitlines() if line not in calls)
    return limits.fit(part.strip(), limits.MESSAGE - len(notice) - 1) + "\n" + notice


def table_controls(tx, campaign):
    """Campaign-wide actions stay with the Wardens until archive."""
    for event, kind in tx.execute("""
            SELECT max(event_id), 'oxygen' FROM events WHERE campaign_id=? AND kind='oxygen'
            UNION ALL
            SELECT w.event_id, 'quote' FROM mosh_wages w JOIN mosh_contractors k USING(character_id)
            WHERE k.campaign_id=? AND w.stage='quote' AND w.closed_by IS NULL
            UNION ALL
            SELECT e.event_id, 'salary' FROM events e JOIN mosh_contractors k USING(character_id)
            WHERE k.campaign_id=? AND e.kind='contract_hire' AND k.status='serving' AND k.wounds<k.max_wounds
            AND NOT EXISTS (SELECT 1 FROM mosh_wages w WHERE w.character_id=k.character_id AND w.kind='salary')
            ORDER BY 1""", (campaign, campaign, campaign)):
        if event and (post := results.receipt_address(tx, event, kind)):
            yield post
    for number, channel, public in tx.execute("""
            SELECT t.test_id,t.channel,l.publication FROM tests t LEFT JOIN mosh_loyalty l USING(test_id)
            WHERE t.campaign_id=? AND t.subject='contractor' AND (t.visibility='public' OR l.publication IS NOT NULL)
            ORDER BY t.test_id""", (campaign,)):
        test = results.recorded_test(tx, number)
        if contractors.can_override(tx, test):
            if message := public or results.post_id(tx, number, channel):
                yield channel, message


def end_cleanup(tx, campaign, character=None):
    """Capture addresses before the roster closes checks and detaches unrolled injuries."""
    calls = tx.execute(
        "SELECT min(question_id) FROM question_records WHERE campaign_id=? AND kind='crew_check' "
        "AND status='open' AND message_id IS NOT NULL AND (? IS NULL OR character_id=?) "
        "GROUP BY channel_id,message_id ORDER BY min(question_id)", (campaign, character, character)).fetchall()
    injuries = []
    for row in death.unrolled(tx, campaign):
        n = row["character_id"]
        if character is not None and character != n:
            continue
        if death.departure(tx, row):
            continue
        if post := results.receipt_address(tx, row["event_id"], "wound"):
            notice = render("death_left" if character else "death_ended", sheet=n)
            injuries.append((*post, injury_text(tx, row, notice)))
    completed = []
    # The sheet can owe a cost without a save, or after its save was rolled.
    # Do not clear a second time if this receipt is getting a departure line above.
    for n, in tx.execute("""
            SELECT a.character_id FROM campaign_cast a JOIN mosh_defence d USING(character_id)
            WHERE a.campaign_id=? AND a.status='active' AND d.pending!=''
            AND (? IS NULL OR a.character_id=?) ORDER BY a.character_id""", (campaign, character, character)):
        source = combat.cost_source(tx, n)
        if source and tx.execute("SELECT 1 FROM events WHERE event_id=? AND campaign_id=?",
                                 (source, campaign)).fetchone() and not campaigns.departure(tx, source):
            if post := results.receipt_address(tx, source, "wound"):
                if not any(tuple(post) == item[:2] for item in injuries):
                    completed.append(post)
    for row in tx.execute(death.READ + "WHERE d.campaign_id=? AND d.test_id IS NOT NULL "
                          "AND (? IS NULL OR d.character_id=?) ORDER BY d.event_id", (campaign, character, character)):
        moves = death.pending(tx, row)
        if not moves or character is not None and moves == ("check",):
            continue
        latest = row["duration_event"] or row["loss_event"]
        kind = "remaining" if latest else "revealed" if results.reveal_address(tx, row["test_id"]) else "covered"
        if post := results.receipt_address(tx, latest or row["seal_event"], kind):
            completed.append(post)
    posts = {}
    for number, channel in tx.execute(
            "SELECT DISTINCT t.test_id,t.channel FROM mosh_offers o JOIN tests t USING(test_id) "
            "WHERE t.campaign_id=? AND o.status='open' "
            "AND (? IS NULL OR o.character_id=? OR t.character_id=?) ORDER BY t.test_id",
            (campaign, character, character, character)):
        if message := results.post_id(tx, number, channel):
            posts[channel, message] = number
    for offer in tx.execute(
            "SELECT * FROM mosh_care WHERE campaign_id=? AND stage NOT IN ('done','left') "
            "AND (? IS NULL OR source_id=? OR character_id=?) ORDER BY event_id",
            (campaign, character, character, character)):
        if message := json.loads(offer["snapshot"]).get("care_post"):
            completed.append((offer["channel"], message))
        if number := offer["test_id"]:
            if message := results.post_id(tx, number, offer["channel"]):
                posts[offer["channel"], message] = number

    latest, = tx.execute("SELECT max(event_id) FROM events WHERE campaign_id=? AND kind='session'",
                         (campaign,)).fetchone()
    if latest and unclaimed(tx, latest) and not tx.execute(
            "SELECT 1 FROM mosh_survivors WHERE event_id=? AND claimed=0 AND character_id!=?",
            (latest, character)).fetchone():
        if post := results.receipt_address(tx, latest, "session"):
            completed.append(post)
    if character is None:
        completed.extend(table_controls(tx, campaign))

    def retire_posts(it):
        with get_conn(it.client.db_path) as conn:
            for key, in calls:
                close_call(conn, it, key, ended=character is None)
        for channel, message in dict.fromkeys(map(tuple, completed)):
            tasks.schedule(refresh_post(it, channel, message))
        for channel, message, text in injuries:
            tasks.schedule(refresh_post(it, channel, message, text=text))
        for (channel, message), number in posts.items():
            tasks.schedule(refresh_post(it, channel, message, roll=number, closed=character is None))

    return retire_posts


def retire(tx, it, event):
    # The receipt hook is synchronous. Queue edits only once the change has committed.
    withdrawn = tx.execute("SELECT q.question_id FROM question_records q JOIN events e "
                           "ON q.event_id=e.follows WHERE e.event_id=? AND e.kind='withdraw' "
                           "AND q.kind='crew_check' AND q.status='withdrawn'", (event,)).fetchone()
    if withdrawn:
        close_call(tx, it, withdrawn[0])
    if row := tx.execute("SELECT campaign_id FROM events WHERE event_id=? AND kind='oxygen'", (event,)).fetchone():
        replace_previous(tx, it, row[0], "oxygen", event)
    offer = tx.execute("SELECT * FROM mosh_care WHERE last_event=? AND event_id!=?", (event, event)).fetchone()
    if offer:
        retire_care(tx, it, offer)


def retire_care(tx, it, offer):
    if message := json.loads(offer["snapshot"]).get("care_post"):
        tasks.schedule(refresh_post(it, offer["channel"], message))
    if number := offer["test_id"]:
        redraw(tx, it, number)


def retire_copies(tx, it, detail):
    if isinstance(detail, procedures.Superseded):
        for event in detail.events:
            retire_care(tx, it, procedures.record(tx, event))
