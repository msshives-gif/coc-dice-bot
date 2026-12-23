"""A journal action's receipt: what a completed request saved, written once by the runner and read back for a
repeated press (engine/table/actions.py::run), and a Cancel's (engine/table/prompts.py::cancel)."""
from __future__ import annotations

import json
from dataclasses import asdict

from engine.table.confirmation import Button
from engine.table.journal import JournalError
from engine.table.records import Made, Outcome


def _valid_id(value):
    return type(value) is int and 0 < value < 2**63


def _receipt(outcome: Outcome, metadata) -> str:
    made = outcome.made
    if (outcome.status != "done" or outcome.need is not None or outcome.confirmation is not None
            or not isinstance(outcome.redraw, tuple)
            or not all(isinstance(tag, str) and tag.strip() for tag in outcome.redraw)
            or not isinstance(made, Made) or (made.character is not None and not _valid_id(made.character))
            or not isinstance(made.rows, dict)
            or any(not isinstance(name, str) or not name.strip() or not isinstance(rows, dict)
                   or not all(_valid_id(k) and _valid_id(v) for k, v in rows.items())
                   for name, rows in made.rows.items())):
        raise JournalError("Invalid completed outcome")
    encoded = json.dumps(dict(status=outcome.status, tests=outcome.tests, contests=outcome.contests,
                              events=outcome.events, made=asdict(made), redraw=outcome.redraw, **metadata))
    if _replay(encoded) != Outcome("replayed", tests=outcome.tests, contests=outcome.contests,
                                   events=outcome.events, made=made, redraw=outcome.redraw):
        raise JournalError("Cannot reconstruct completed outcome")
    return encoded


def _replay(receipt: str) -> Outcome:
    saved = json.loads(receipt)
    if saved.get("status") in ("cancelled", "replaced"):
        # A Cancel (engine/table/prompts.py::cancel), or a question asked again with new terms: no answer to give.
        return Outcome("cancelled", why=saved["status"])
    if saved.get("status") == "refused":
        return Outcome("refused", why=saved["why"], close_question=saved["close_question"])
    made = saved["made"]
    rows = {name: {int(k): v for k, v in mapping.items()} for name, mapping in made["rows"].items()}
    return Outcome("replayed", tests=tuple(saved["tests"]), contests=tuple(saved["contests"]),
                   events=tuple(saved["events"]), made=Made(made["character"], rows),
                   redraw=tuple(saved["redraw"]))


def recorded(tx, request: str) -> Outcome | None:
    row = tx.execute("SELECT outcome FROM receipts WHERE request=?", (request,)).fetchone()
    return _replay(row[0]) if row else None


def answered(tx, button: Button) -> Outcome | None:
    row = tx.execute("SELECT outcome FROM receipts WHERE confirmation=?", (button.encode(),)).fetchone()
    return _replay(row[0]) if row else None
