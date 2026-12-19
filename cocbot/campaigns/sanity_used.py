"""Lane IN: getting used to a horror (Keeper Rulebook p. 169; docs/PULP.md "Sanity over a day").

The Keeper's Sanity-loss form may name the creature a loss is to (its optional "Creature" box). The total an investigator
has lost to one creature in a campaign never passes the most that creature costs in one encounter (the maximum of the
loss formula entered, `1/1D8`: 8), and each development phase lowers it by 1.

Nothing is stored as a counter: the tally is added up each time from the tagged losses themselves (the creature, its cap
and the loss before the cut are on the roll's stored Sanity-loss JSON, rolls.sanity_loss_json), each counting what is
left of it (sanity_day.loss_left: 0 once reverted, what is left after a reduction with Luck), in order with the
campaign's development phases ("development_phase" events, written by /keeper development), each of which lowers the
running total by 1, never below 0. A loss entered by a plain adjustment names no creature and counts toward none.
"""
from __future__ import annotations

import difflib
import json
import sqlite3
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

DEVELOPMENT_PHASE = "development_phase"
PHASE_WINDOW_SECONDS = 12 * 60 * 60      # a second /keeper development this soon (its buttons revived) is the same phase
MAX_CREATURE_TEXT = 40


def creature_key(text: object) -> str:
    """A creature's name as it is matched: capitals and surrounding (or doubled) spaces do not count."""
    return " ".join(str(text or "").split()).casefold()


def creature_shown(text: object) -> str:
    return " ".join(str(text or "").split())[:MAX_CREATURE_TEXT]


@dataclass(frozen=True)
class Tally:
    name: str          # as first entered in the campaign
    key: str
    lost: int          # the running total now
    cap: int           # the cap of the latest tagged loss


def _tagged(conn: sqlite3.Connection, campaign_id: int, investigator_id: Optional[int] = None) -> List[dict]:
    sql = ("SELECT roll_id, investigator_id, sanity_loss_json FROM rolls WHERE campaign_id=? AND sanity_loss_json IS "
           "NOT NULL AND json_extract(sanity_loss_json, '$.creature') IS NOT NULL "
           # B10 fix, T5: a loss the Keeper reverted counts for nothing, its name and cap included
           "AND NOT EXISTS (SELECT 1 FROM campaign_events e WHERE e.event_id = json_extract(sanity_loss_json, "
           "'$.event_id') AND e.reverted_by_event_id IS NOT NULL)")
    args: list = [int(campaign_id)]
    if investigator_id is not None:
        sql += " AND investigator_id=?"
        args.append(int(investigator_id))
    out = []
    for roll_id, iid, raw in conn.execute(sql + " ORDER BY roll_id", args):
        d = json.loads(raw)
        if creature_key(d.get("creature")):
            d["_investigator"] = iid
            out.append(d)
    return out


def known_names(conn: sqlite3.Connection, campaign_id: int) -> List[str]:
    """The creatures named in this campaign's losses, each once (its first spelling), in the order first used."""
    seen: Dict[str, str] = {}
    for d in _tagged(conn, campaign_id):
        seen.setdefault(creature_key(d["creature"]), creature_shown(d["creature"]))
    return list(seen.values())


def shown_as(conn: sqlite3.Connection, campaign_id: int, typed: object) -> str:
    """The name a loss is tagged with: the campaign's first spelling when it matches one, else as typed."""
    key = creature_key(typed)
    return next((n for n in known_names(conn, campaign_id) if creature_key(n) == key), creature_shown(typed))


def near_names(conn: sqlite3.Connection, campaign_id: int, typed: object) -> List[str]:
    """Names already used here that look like a typo of this new one (none when it matches one exactly)."""
    key = creature_key(typed)
    names = known_names(conn, campaign_id)
    keys = {creature_key(n): n for n in names}
    if not key or key in keys:
        return []
    close = difflib.get_close_matches(key, list(keys), n=3, cutoff=0.7)
    close += [k for k in keys if k not in close and (k in key or key in k)]       # "deep one" / "deep ones"
    return [keys[k] for k in close]


def _phases(conn: sqlite3.Connection, campaign_id: int) -> List[int]:
    return [int(r[0]) for r in conn.execute(
        "SELECT event_id FROM campaign_events WHERE campaign_id=? AND kind=? AND reverted_by_event_id IS NULL "
        "ORDER BY event_id", (int(campaign_id), DEVELOPMENT_PHASE))]


def tallies(conn: sqlite3.Connection, campaign_id: int, investigator_id: int) -> List[Tally]:
    """Every creature this investigator has lost Sanity to in the campaign, its running total added up now."""
    from cocbot.campaigns.sanity_day import loss_left
    names: Dict[str, str] = {}
    for d in _tagged(conn, campaign_id):                       # the campaign's first spelling
        names.setdefault(creature_key(d["creature"]), creature_shown(d["creature"]))
    steps: List[Tuple[int, Optional[str], int, int]] = []       # (event, key or None for a phase, left, cap)
    caps: Dict[str, int] = {}
    for d in _tagged(conn, campaign_id, investigator_id):
        k = creature_key(d["creature"])
        caps[k] = int(d.get("cap") or 0)
        if d.get("event_id") is not None:
            steps.append((int(d["event_id"]), k, loss_left(conn, int(d["event_id"])), caps[k]))
    if not caps:
        return []
    steps += [(e, None, 0, 0) for e in _phases(conn, campaign_id)]
    running = {k: 0 for k in caps}
    for _, k, left, cap in sorted(steps):
        if k is None:
            running = {x: max(0, v - 1) for x, v in running.items()}
        else:
            running[k] = min(max(cap, running[k]), running[k] + left)    # never past the cap it was cut under
    return [Tally(names.get(k, k), k, running[k], caps[k]) for k in caps]


def tally_of(conn: sqlite3.Connection, campaign_id: int, investigator_id: int, typed: object) -> Optional[Tally]:
    key = creature_key(typed)
    return next((t for t in tallies(conn, campaign_id, investigator_id) if t.key == key), None)


def tally_line(conn: sqlite3.Connection, campaign_id: int, investigator_id: int, lang: str) -> Optional[str]:
    """'Used to horrors: Deep ones 6/8 · Byakhee 2/9' for the Keeper's sheet and the Console (None: no tally above 0)."""
    from cocbot.i18n import render
    shown = [t for t in tallies(conn, campaign_id, investigator_id) if t.lost > 0]
    if not shown:
        return None
    def items(one: str) -> str:
        return " · ".join(render("in_tally_over" if t.lost > t.cap else "in_tally_item", one, name=t.name, lost=t.lost,
                                 cap=t.cap) for t in shown)    # B10 fix, T5: never "15/8"
    # fix run Y, Y7: in "both", each half in its own language (not the English explanation under the Chinese)
    return render("in_tally_line", lang, items={c: items(c) for c in ("en", "zh")} if lang == "both" else items(lang))


@dataclass(frozen=True)
class PhaseRow:
    name: str
    creature: str
    before: int
    after: int
    cap: int


def development_phase(conn: sqlite3.Connection, actor_id: object, campaign_id: int,
                      investigator_ids: List[int]) -> Tuple[bool, List[PhaseRow]]:
    """/keeper development: the campaign's development phase is logged (it lowers every tally by 1), unless one was
    logged in the last 12 hours (the command run again to revive its buttons). (counted now, each tally that fell)."""
    from cocbot.campaigns.service import CampaignService
    from cocbot.db import repo_investigators as repo
    svc = CampaignService(conn)
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        recent = conn.execute(
            "SELECT 1 FROM campaign_events WHERE campaign_id=? AND kind=? AND reverted_by_event_id IS NULL AND "
            "julianday('now') - julianday(created_at) < ?", (int(campaign_id), DEVELOPMENT_PHASE,
                                                              PHASE_WINDOW_SECONDS / 86400.0)).fetchone()
        if recent is not None:
            conn.rollback()
            return False, []
        before = {iid: tallies(conn, campaign_id, iid) for iid in investigator_ids}
        svc._log(campaign_id, actor_id, DEVELOPMENT_PHASE)
        rows = []
        for iid in investigator_ids:
            after = {t.key: t for t in tallies(conn, campaign_id, iid)}
            inv = repo.get(conn, int(iid))
            for t in before[iid]:
                if t.lost > 0:
                    rows.append(PhaseRow(inv.name if inv else "?", t.name, t.lost, after[t.key].lost, t.cap))
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return True, rows


__all__ = ["DEVELOPMENT_PHASE", "MAX_CREATURE_TEXT", "PhaseRow", "Tally", "creature_key", "creature_shown",
           "development_phase", "known_names", "near_names", "shown_as", "tallies", "tally_line", "tally_of"]
