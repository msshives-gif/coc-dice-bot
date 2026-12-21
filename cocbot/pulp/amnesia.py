"""A hero's pulp talents suspended by a bout of madness's Amnesia (Pulp Cthulhu pp. 75-76; docs/PULP.md
"Talents in play", "Talents suspended").

The bot holds the suspension as a campaign condition of its own (campaign_conditions.bot_key = KEY, migration 118's
column; no new schema), set when a bout's result is Amnesia in a campaign (apps/discord_bot/play/sanity/pulp_amnesia.py) and
removed by "Talents return" (real-time bout), a successful "Crisis: Luck roll" (summary bout) or by the Keeper as any
other condition. The label is stored in English ("Talents suspended (7 rounds)" or "Talents suspended (until a
crisis)") and named in the reader's language from its key (cocbot.pulp.states.condition_name).

While it is held, the readers of a hero's talents that were moved onto this module ask here (not every reader was): ``in_force`` leaves the pulp
talents out (insane talents stay: ours), and ``refusal`` is the words an active use is refused with. A roll made while
it was held says so on its message (``held_at``, read from the condition's added and removed times).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

from cocbot.campaigns import event_kinds as ek
from cocbot.campaigns.event_kinds import AMNESIA_LUCK as LUCK_EVENT
from cocbot.i18n import Msg
from cocbot.pulp import data
from cocbot.rulesets import PULP

KEY = "talents_suspended"
BOUT_TABLES = ("bout_real_time", "bout_summary")
LABEL_ROUNDS = "Talents suspended ({rounds} rounds)"
LABEL_CRISIS = "Talents suspended (until a crisis)"


@dataclass(frozen=True)
class Suspension:
    condition_id: int
    campaign_id: int
    investigator_id: int
    rounds: Optional[int]           # None: a summary bout (until a crisis)

    @property
    def summary(self) -> bool:
        return self.rounds is None


def is_amnesia(table_key: str, entry) -> bool:
    """The bout tables' Amnesia result (roll 1 on either table)."""
    return table_key in BOUT_TABLES and entry is not None and str(entry.name).strip().lower() == "amnesia"


def applies(conn, campaign_id: Optional[int], inv) -> bool:
    """Whether a bout's Amnesia suspends talents for this investigator: a Pulp hero in a Pulp campaign.
    Anyone else (a standard 7e investigator, any investigator in a standard 7e campaign) has no pulp talents to lose:
    the bot sets nothing, and the bout keeps its plain "Add as condition"."""
    if campaign_id is None or inv is None or not getattr(inv, "is_pulp", False):
        return False
    from cocbot.campaigns.service import CampaignService
    return CampaignService(conn).channel_rules(int(campaign_id))[1].ruleset == PULP


def label_for(rounds: Optional[int]) -> str:
    return LABEL_CRISIS if rounds is None else LABEL_ROUNDS.format(rounds=int(rounds))


def rounds_of(label: str) -> Optional[int]:
    m = re.search(r"\d+", label or "")
    return int(m.group(0)) if m else None


def _suspension(row) -> Suspension:
    return Suspension(int(row[0]), int(row[1]), int(row[2]), rounds_of(row[3]))


_ACTIVE = ("SELECT c.condition_id, c.campaign_id, c.investigator_id, c.label FROM campaign_conditions c "
           "JOIN campaign_investigators ci ON ci.campaign_id = c.campaign_id AND ci.investigator_id = c.investigator_id "
           "JOIN campaigns k ON k.campaign_id = c.campaign_id WHERE c.investigator_id=? AND c.bot_key=? "
           "AND ci.status='active' AND k.status='active'")


def held(conn, investigator_id: Optional[int]) -> Optional[Suspension]:
    """The suspension the hero holds now, in the active campaign it plays in (None: none)."""
    if investigator_id is None:
        return None
    r = conn.execute(_ACTIVE + " AND c.removed_at IS NULL ORDER BY c.condition_id DESC LIMIT 1",
                     (int(investigator_id), KEY)).fetchone()
    return None if r is None else _suspension(r)


def held_in(conn, campaign_id: int, investigator_id: int) -> Optional[Suspension]:
    r = conn.execute("SELECT condition_id, campaign_id, investigator_id, label FROM campaign_conditions WHERE "
                     "campaign_id=? AND investigator_id=? AND bot_key=? AND removed_at IS NULL "
                     "ORDER BY condition_id DESC LIMIT 1", (int(campaign_id), int(investigator_id), KEY)).fetchone()
    return None if r is None else _suspension(r)


def held_at(conn, investigator_id: Optional[int], when: Optional[str]) -> Optional[Suspension]:
    """The suspension that was held at ``when`` (a stored timestamp: a roll's created_at)."""
    if investigator_id is None or not when:
        return None
    r = conn.execute(_ACTIVE + " AND julianday(c.added_at) <= julianday(?) AND (c.removed_at IS NULL OR "
                     "julianday(c.removed_at) > julianday(?)) ORDER BY c.condition_id DESC LIMIT 1",
                     (int(investigator_id), KEY, str(when), str(when))).fetchone()
    return None if r is None else _suspension(r)


def is_pulp_talent(key: str) -> bool:
    return data.talent(str(key)) is not None


def in_force(conn, investigator_id: Optional[int], talents: Sequence[str]) -> Tuple[str, ...]:
    """The talents that act now: all of them, or, while suspended, the insane talents only (ours)."""
    talents = tuple(talents)
    if not talents or held(conn, investigator_id) is None:
        return talents
    return tuple(k for k in talents if not is_pulp_talent(k))


def ends(s: Suspension) -> Msg:
    """How the suspension ends, as a message."""
    return Msg("am_ends_crisis") if s.summary else Msg("am_ends_rounds", rounds=s.rounds)


def refusal(conn, investigator_id: Optional[int], talent_key: str) -> Optional[Msg]:
    """The refusal of an active use of ``talent_key`` while the hero's talents are suspended (None: allowed). An insane
    talent is never refused here."""
    if not is_pulp_talent(talent_key):
        return None
    s = held(conn, investigator_id)
    if s is None:
        return None
    from cocbot.ui.pulp_text import talent_display
    return Msg("am_refused", talent=talent_display(talent_key), ends=ends(s))


def _who(conn, investigator_id: int) -> str:
    r = conn.execute("SELECT name FROM investigators WHERE investigator_id=?", (int(investigator_id),)).fetchone()
    return r[0] if r else "?"


def suspend(svc, actor_id: object, campaign_id: int, investigator_id: int, rounds: Optional[int]) -> Suspension:
    """Set the condition (inside the caller's transaction). One held already is replaced by the new one (the later
    bout's duration is the one that counts: ours). Each is a condition line in the history under ``actor_id``."""
    old = held_in(svc.conn, campaign_id, investigator_id)
    if old is not None:
        lift(svc, actor_id, old)
    text = label_for(rounds)
    cur = svc.conn.execute("INSERT INTO campaign_conditions (campaign_id, investigator_id, label, added_by, bot_key) "
                           "VALUES (?, ?, ?, ?, ?)", (int(campaign_id), int(investigator_id), text, str(actor_id), KEY))
    svc._log(campaign_id, actor_id, ek.CONDITION_ADD, investigator_id, "condition", None, text, None,
             ref_id=int(cur.lastrowid))
    return Suspension(int(cur.lastrowid), int(campaign_id), int(investigator_id), rounds)


def lift(svc, actor_id: object, s: Suspension) -> bool:
    """Remove the condition (inside the caller's transaction); False when it was removed already."""
    r = svc.conn.execute("SELECT label FROM campaign_conditions WHERE condition_id=? AND removed_at IS NULL",
                         (int(s.condition_id),)).fetchone()
    if r is None:
        return False
    svc.conn.execute("UPDATE campaign_conditions SET removed_by=?, removed_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                     "WHERE condition_id=? AND removed_at IS NULL", (str(actor_id), int(s.condition_id)))
    svc._log(s.campaign_id, actor_id, ek.CONDITION_REMOVE, s.investigator_id, "condition", r[0], None, None,
             ref_id=int(s.condition_id))
    return True


def _tx(conn):
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")


def set_from_bout(conn, actor_id: object, campaign_id: int, investigator_id: int,
                  rounds: Optional[int]) -> Suspension:
    """A bout's Amnesia came up for this participant: the condition set, in its own transaction."""
    from cocbot.campaigns.service import CampaignService
    svc = CampaignService(conn)
    _tx(conn)
    try:
        s = suspend(svc, actor_id, campaign_id, investigator_id, rounds)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return s


def end(conn, actor_id: object, condition_id: int) -> bool:
    """"Talents return": the condition removed (False: it was removed already)."""
    from cocbot.campaigns.service import CampaignService
    r = conn.execute("SELECT condition_id, campaign_id, investigator_id, label FROM campaign_conditions WHERE "
                     "condition_id=? AND bot_key=?", (int(condition_id), KEY)).fetchone()
    if r is None:
        return False
    _tx(conn)
    try:
        done = lift(CampaignService(conn), actor_id, _suspension(r))
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return done


def crisis_roll(conn, actor_id: object, condition_id: int, roll_id: int, success: bool) -> Optional[bool]:
    """A crisis Luck roll read once (a LUCK_EVENT line keyed to the roll): a success removes the condition. Returns
    whether it was removed now; None when the condition was gone before the roll was read."""
    from cocbot.campaigns.service import CampaignService
    r = conn.execute("SELECT condition_id, campaign_id, investigator_id, label, removed_at FROM campaign_conditions "
                     "WHERE condition_id=? AND bot_key=?", (int(condition_id), KEY)).fetchone()
    if r is None or r[4] is not None:
        return None
    s = _suspension(r)
    svc = CampaignService(conn)
    _tx(conn)
    try:
        svc._log(s.campaign_id, actor_id, LUCK_EVENT, s.investigator_id, "luck", None,
                 "success" if success else "failure", None, ref_id=int(roll_id))
        removed = lift(svc, actor_id, s) if success else False
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return removed


__all__ = ["applies", "BOUT_TABLES", "KEY", "LUCK_EVENT", "Suspension", "crisis_roll", "end", "ends", "held", "held_at",
           "held_in", "in_force", "is_amnesia", "is_pulp_talent", "label_for", "lift", "refusal", "rounds_of",
           "set_from_bout", "suspend"]
