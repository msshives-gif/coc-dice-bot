"""Opposed attacks, defence choices and Heavy Hitter payments and refunds."""
from __future__ import annotations

import json
import sqlite3
from typing import Optional

from cocbot.rolls.outcome import outcome
from engine.text.i18n import Msg
from engine.errors import InvalidState
from cocbot.combat import BOW, FIREARM, HH_KEY, MELEE, THROWN, family, talent_off


def side_wins(conn: sqlite3.Connection, roll) -> bool:
    from cocbot.rolls.opposed import answered
    from cocbot.rolls.service import RollService
    out = answered(RollService(conn), roll.opposed_of)
    return out is not None and out.winner is not None and out.winner.id == roll.id


HH_BACK_KEY = "hh_back:{}"           # the request id of a payment's give-back (once: pulp_events.request_id)


def hh_paid_rolls(conn: sqlite3.Connection, investigator_id: int) -> dict:
    """{attack roll id: pulp_events id} of the hero's Heavy Hitter payments tied to an attack; a payment
    given back (give_back_heavy_hitter) no longer counts."""
    rows = [(int(event_id), json.loads(detail or "{}")) for event_id, detail in conn.execute(
            "SELECT event_id, detail_json FROM pulp_events WHERE kind='talent_spend' AND investigator_id=? "
            "ORDER BY event_id", (int(investigator_id),))]
    back = {int(d["hh_back_of"]) for _, d in rows if d.get("hh_back_of") is not None}
    out = {}
    for event_id, d in rows:        # a payment given back does not hide a later one for the roll
        if d.get("talent_key") == HH_KEY and d.get("talent_roll") is not None and event_id not in back:
            out.setdefault(int(d["talent_roll"]), event_id)
    return out


def give_back_heavy_hitter(conn: sqlite3.Connection, roll_ids, actor: object, why: str) -> list:
    """(Pulp Cthulhu p. 25): after a tie broken with Luck or a Keeper's swap of the attacker (why: "tie" or
    "swap"), a side of the opposed roll whose Heavy Hitter payment went to its hit, which no longer wins and whose
    damage was not rolled, gets the Luck back: a pulp_events talent_spend row the other way (detail hh_back_of: the
    payment; request id HH_BACK_KEY, so once) and, in a campaign, the Luck line "pulp_hh_back" in its history. Runs
    inside the caller's transaction; a give-back that cannot be written (the hero no longer an active participant, its
    Luck changed under it) leaves the rest standing and is reported. Returns [{"name", "cost", "before", "after"} or
    {"name", "cost", "failed": True}]."""
    from cocbot.pulp.roll_talents import chain
    from cocbot.rolls.service import RollService
    svc = RollService(conn)
    out = []
    for rid in roll_ids:
        roll = svc._get(int(rid))
        if roll is None or roll.investigator_id is None or roll.opposed_of is None or side_wins(conn, roll):
            continue
        links = chain(conn, roll.id)
        paid = hh_paid_rolls(conn, roll.investigator_id)
        event = next((paid[r] for r in links if r in paid), None)
        if event is None or any(conn.execute("SELECT 1 FROM combat_damage WHERE roll_id=? AND request_key LIKE 'dmg:%'",
                                             (int(r),)).fetchone() for r in links):
            continue
        row = conn.execute("SELECT campaign_id, luck_before, luck_after FROM pulp_events WHERE event_id=?",
                           (int(event),)).fetchone()
        inv = conn.execute("SELECT name, luck FROM investigators WHERE investigator_id=?",
                           (int(roll.investigator_id),)).fetchone()
        cost = max(0, int(row[1] or 0) - int(row[2] or 0)) if row else 0
        if not cost or inv is None or inv[1] is None:
            continue
        before = int(inv[1])
        after = min(99, before + cost)
        conn.execute("SAVEPOINT hh_back")
        try:
            cur = conn.execute(
                "INSERT OR IGNORE INTO pulp_events (user_id, investigator_id, campaign_id, kind, luck_before, luck_after, "
                "detail_json, request_id) VALUES (?, ?, ?, 'talent_spend', ?, ?, ?, ?)",
                (str(actor), int(roll.investigator_id), row[0], before, after,
                 json.dumps({"talent_key": HH_KEY, "hh_back_of": int(event), "hh_back_why": why,
                             "hh_back_roll": int(roll.id)}, sort_keys=True), HH_BACK_KEY.format(int(event))))
            if not cur.rowcount:                         # given back already
                conn.execute("RELEASE SAVEPOINT hh_back")
                continue
            back_id = int(cur.lastrowid)
            if row[0] is not None:
                from cocbot.campaigns.service import CampaignService
                CampaignService(conn).pulp_change_in_tx(actor, int(row[0]), int(roll.investigator_id), "hh_back",
                                                        before, after, pulp_event_id=back_id)
            else:
                from cocbot.characters.collection import touch
                touch(conn, int(roll.investigator_id), None)
                if conn.execute("UPDATE investigators SET luck=?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                                "WHERE investigator_id=? AND luck=?",
                                (after, int(roll.investigator_id), before)).rowcount != 1:
                    raise ValueError("luck changed")
        except Exception:
            conn.execute("ROLLBACK TO SAVEPOINT hh_back")
            conn.execute("RELEASE SAVEPOINT hh_back")
            out.append({"name": inv[0], "cost": cost, "failed": True})
            continue
        conn.execute("RELEASE SAVEPOINT hh_back")
        out.append({"name": inv[0], "cost": cost, "before": before, "after": after})
    return out


def damage_pick(conn, roll):
    """Return the chosen weapon for a hit eligible for Roll damage and Heavy Hitter."""
    from cocbot.combat_pick import of_roll
    from cocbot.combat_luck import set_of
    if roll.replaced_by or not outcome(roll).passed:
        return None
    if roll.opposed_of is not None:
        if not side_wins(conn, roll):
            return None
    elif set_of(conn, roll.id) is not None:
        return None
    pick = of_roll(conn, roll.id)
    return pick if pick and pick.armed else None


def heavy_hitter_target(conn: sqlite3.Connection, inv, campaign_id: Optional[int], user_id: object):
    """The attack (Pulp Cthulhu p. 25) a Heavy Hitter payment goes to: the roller's newest combat roll with this
    hero in the Luck window (in its campaign, or none), which must be a melee hit (the winning side of an opposed
    attack counts) whose damage is not rolled yet and not paid for already, the talent acting on it. Paying before the
    attack is refused (ours: the book ties the die to dealing the damage, so the bot ties it to a hit). Returns the
    roll; raises InvalidState with the reason, before any Luck is taken."""
    from cocbot.pulp.roll_talents import chain
    from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
    from cocbot.rolls.service import RollService
    svc = RollService(conn)
    rows = conn.execute(
        "SELECT roll_id FROM rolls WHERE investigator_id=? AND campaign_id IS ? AND user_id=? AND subject_kind='skill' "
        f"AND utc_epoch(created_at) >= utc_epoch(strftime('%Y-%m-%dT%H:%M:%fZ','now','-{LUCK_WINDOW_SECONDS // 60} minutes')) "
        "ORDER BY roll_id DESC", (int(inv.id), campaign_id, str(user_id))).fetchall()
    paid = hh_paid_rolls(conn, inv.id)
    for (rid,) in rows:
        roll = svc._get(int(rid))
        if roll is None or roll.replaced_by is not None:
            continue
        fam = family(conn, roll.subject_key)
        if fam is None:
            continue
        args = dict(id=roll.id, subject=roll.subject_label, natural=f"{roll.natural:02d}")
        if fam != MELEE:
            raise InvalidState(Msg("fx13c_hh_not_melee", **args))
        if damage_pick(conn, roll) is None:
            raise InvalidState(Msg("fx13c_hh_missed", **args))
        if conn.execute("SELECT 1 FROM combat_damage WHERE roll_id=? AND request_key LIKE 'dmg:%'",
                        (int(roll.id),)).fetchone():
            raise InvalidState(Msg("fx13c_hh_after_damage", **args))
        if any(r in paid for r in chain(conn, roll.id)):
            raise InvalidState(Msg("fx13c_hh_paid", **args))
        why = talent_off(conn, inv, roll.rules.ruleset, HH_KEY, roll.created_at)
        if why is not None:
            raise InvalidState(Msg("fx13c_hh_off_at_roll", **args, why=Msg(f"fx13c_off_{why}")))
        return roll
    raise InvalidState(Msg("fx13c_hh_no_hit"))


# --- an opposed roll that is an attack (Keeper Rulebook pp. 103, 106) ------------------------------------

def _side_kind(conn: sqlite3.Connection, roll) -> str:
    """"fight" (a Fighting skill), "dodge", "number" (a typed value: a non-player character) or "other"."""
    if roll.subject_kind == "numeric":
        return "number"
    if roll.subject_kind != "skill":
        return "other"
    if roll.subject_key == "dodge":
        return "dodge"
    fam = family(conn, roll.subject_key)
    if fam in (FIREARM, BOW):
        return "shot"                                    # a firearm or bow attack is not opposed (K p. 113)
    if fam == THROWN:
        return "throw"                                   # dodged as a Fighting attack (K p. 108)
    return "fight" if fam == MELEE else "other"


def attack_case(conn: sqlite3.Connection, first, second):
    """(case, the attacking side's roll) when an opposed roll is an attack, read from the skills rolled; (None, None)
    for an ordinary opposed roll. A Fighting skill against Dodge: "dodge", the Fighting side attacks. A typed value
    against Dodge: "dodge", the value attacks. Fighting against Fighting: "fight_back", the side that started the
    roll attacks (ours). A typed value that started, answered with Fighting: "fight_back", the value attacks. Fighting or Throw
    that started, answered with a typed value: the bot cannot tell whether the non-player character dodged or fought
    back: the Keeper's stored answer (set_defence), else "ask"."""
    a, b = _side_kind(conn, first), _side_kind(conn, second)
    pair = {a, b}
    if "shot" in pair:              # a firearm (or a bow, treated like one: K p. 108) is never opposed
        return "firearm", (first if a == "shot" else second)
    if pair == {"fight", "dodge"} or pair == {"throw", "dodge"}:   # a thrown attack dodged as Fighting is
        return "dodge", (first if a in ("fight", "throw") else second)
    if pair == {"number", "dodge"}:
        return "dodge", (first if a == "number" else second)
    if a == "fight" and b == "fight":
        return "fight_back", (second if attacker_swapped(conn, first.id) else first)     # the Keeper's swap
    if a == "number" and b == "fight":
        return "fight_back", first
    if a in ("fight", "throw") and b == "number":
        if a == "fight" and attacker_swapped(conn, first.id):
            return "fight_back", second
        chosen = defence_of(conn, first.id)
        return (chosen or "ask"), first
    return None, None


def assumed_attacker(conn: sqlite3.Connection, first, second) -> Optional[str]:
    """For an attack whose attacker the bot took without being told: "started" (Fighting against Fighting, or a
    Fighting skill answered with a typed value and no defence chosen: the side that started attacks), "swapped" (a
    Keeper said the other side attacked), else None."""
    a, b = _side_kind(conn, first), _side_kind(conn, second)
    if a != "fight" or b not in ("fight", "number"):
        return None
    if attacker_swapped(conn, first.id):
        return "swapped"
    if b == "number" and defence_of(conn, first.id) is not None:
        return None
    return "started"


SIDE_KEY = "side:{}"        # a combat_damage row with no damage: a Keeper's "the other side attacked", once


def attacker_swapped(conn: sqlite3.Connection, first_roll_id: int) -> bool:
    return conn.execute("SELECT 1 FROM combat_damage WHERE request_key=?",
                        (SIDE_KEY.format(int(first_roll_id)),)).fetchone() is not None


def swap_attacker(conn: sqlite3.Connection, first_roll_id: int, actor: object) -> bool:
    """The other side of this opposed roll attacked; stored once (no migration: a combat_damage row keyed
    "side:<first roll>", which no damage reader matches). Whether it was stored now."""
    cur = conn.execute("INSERT OR IGNORE INTO combat_damage (request_key, roll_id, user_id, weapon_name, detail_json) "
                       "VALUES (?, NULL, ?, '', ?)", (SIDE_KEY.format(int(first_roll_id)), str(actor),
                                                   json.dumps({"swapped": True})))
    return bool(cur.rowcount)


def defence_of(conn: sqlite3.Connection, first_roll_id: int) -> Optional[str]:
    r = conn.execute("SELECT defence FROM combat_defence WHERE first_roll_id=?", (int(first_roll_id),)).fetchone()
    return r[0] if r else None


def set_defence(conn: sqlite3.Connection, first_roll_id: int, defence: str, actor: object) -> bool:
    """The Keeper's answer for an attack against a typed value, once (a second answer keeps the first). Whether it was
    stored now."""
    cur = conn.execute("INSERT OR IGNORE INTO combat_defence (first_roll_id, defence, chosen_by) VALUES (?, ?, ?)",
                       (int(first_roll_id), defence, str(actor)))
    conn.commit()
    return bool(cur.rowcount)
