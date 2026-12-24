"""An attack: a test opened as a contest that names its answerer, the owner of the target's record.

The flow, for every game that attacks:

1. The attacker's post. ``start`` makes the attack test with the game's options and the target's number in
   ``options["target"]`` and ``contest="named"``; the game's start_test checks under the lock that the target is at
   this table, takes what the attack uses from the attacker's own record, and opens the contest naming the target
   (engine/table/journal.py::Journal.open_contest with ``sheet=``), or opens none when the target cannot answer.
2. The named defender's buttons. The game offers the kinds of answer the target has on that contest (offers keyed
   ``answer_<kind>``, engine/table/contracts.py::answer_with); only the target's owner may press them, and anyone
   else is refused privately in words naming who can act (engine/discord/rolls.py::answerer). The answer writes
   the answering side only. Once the contest expires, the attacker may record no answer (``answer_unanswered``).
3. The result. What follows is the game's offers on the newest side's test, kept on the journal so every button
   survives a restart: a pending result's Apply and Decline are named follow-ups (Offer may "named") for the
   player of the record each part lands on, so a press writes only on the presser's own records; Fate stays on
   each side's own test until then.

The engine never reads the game's damage, armour or wounds.
"""
from __future__ import annotations

from discord import app_commands

from engine.discord import rolls
from engine.storage.connection import get_conn
from engine.table import contracts
from engine.text.i18n import render


async def start(it, subject, options, *, character, target, number=None):
    """The attacker's post: the test of ``subject`` (a sheet value of ``character``), aimed at sheet ``target``."""
    return await rolls.start(it, subject, {**options, "target": target}, character=character, number=number,
                             contest="named")


def targets(it, current, more=()):
    """Choices for an attack's target: the sheets that rolled in this channel, then ``more``
    (the game's own rows, (number, name) pairs), each once, matching what was typed. A record its maker answers for
    (a card) says so."""
    game = contracts.current()
    with get_conn(it.client.db_path) as tx:
        rows = tx.execute("""
            SELECT character_id, name, variant FROM characters WHERE character_id IN (
                SELECT character_id FROM tests WHERE channel=? AND character_id IS NOT NULL)
            ORDER BY character_id""", (str(it.channel_id),)).fetchall()
        # A made record is local to the place supplied by the game, even if it answered elsewhere.
        rows = [(n, name) for n, name, variant in rows if not contracts.made(variant)]
        variants = {number: variant for number, variant in tx.execute(
            f"SELECT character_id, variant FROM characters WHERE character_id IN "
            f"({','.join('?' * (len(rows) + len(more))) or 'NULL'})", [n for n, *_ in (*rows, *more)])}
    seen, choices = set(), []
    for number, name in (*map(tuple, rows), *more):
        if number in seen or current.casefold() not in f"{number} {name}".casefold():
            continue
        seen.add(number)
        variant = variants.get(number)
        mark = f" · {render(game.variants[variant])}" if variant and contracts.made(variant) else ""
        choices.append(app_commands.Choice(name=f"#{number} · {name}{mark}"[:100], value=number))
    return choices[:25]
