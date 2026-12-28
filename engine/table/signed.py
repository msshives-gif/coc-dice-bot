"""Store the public explanation once. Read it back for delivery and the sheet log."""
import json

from engine.table import contracts
from engine.table.journal import Line
from engine.table.records import Outcome
from engine.text.i18n import render


def notice(text):
    return Line("notice", None, text)


def delivered(call, notify=()):
    return Outcome("done", notify=tuple(str(user) for user in notify if str(user) != call.actor))


def notices(tx, signature, *, events=(), character=None):
    """Only opt-in events carry the notice line. Its body must be safe for every viewer."""
    if character is None and not events:
        return
    where = "character_id=?" if character is not None else "event_id IN (SELECT value FROM json_each(?))"
    value = character if character is not None else json.dumps(events)
    rows = tx.execute(f"SELECT actor,created_at,campaign_id,json_extract(lines,'$[#-1].new') "
                      f"FROM events WHERE {where} AND campaign_id IS NOT NULL "
                      "AND json_extract(lines,'$[#-1].key')='notice' ORDER BY event_id DESC", (value,))
    for actor, when, cid, text in rows:
        yield render(signature, actor=actor, when=when, campaign=cid) + "\n" + text


def log(tx, character, signature, key, title):
    rows = tuple(contracts.Row(i, text.split("\n")[1][:75], text)
                 for i, text in enumerate(notices(tx, signature, character=character), 1))
    if rows:
        heading = render(title)
        yield contracts.Section(key, heading, rows, heading=heading)
