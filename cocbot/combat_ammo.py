"""Batch 15, lane A: ammunition (docs/ROLLS.md "Ammunition").

A single attack (a /check of a weapon skill, either side of an opposed roll) made with a gun or bow picked from the sheet
(cocbot.combat_pick) takes its round off the sheet weapon's count at the roll, hit or miss, inside the roll's own
transaction; the round is recorded with the pick (combat_picks.ammo_before / ammo_after, migration 131), so a talent's
replacement roll, a Luck spend and the damage press take nothing more. Several shots and automatic fire take what they
fire in their own transaction (apps/discord_bot/combat_views.py). A count of 0 refuses the attack before anything is
rolled (EmptyGun; the Discord layer offers Reload); a roll that is the weapon's malfunction did not fire and takes none. A weapon whose magazine holds 1 keeps no count and is never refused;
a count that is not a plain number is left alone; a weapon from the list that is not on the sheet has no count to keep.
"""
from __future__ import annotations

import sqlite3
from typing import List, Optional, Tuple

from cocbot.characters.service import InvalidState
from cocbot.i18n import Msg


class EmptyGun(InvalidState):
    """The picked sheet weapon has 0 rounds: nothing is rolled. Carries what Reload needs."""

    def __init__(self, investigator_id: int, weapon_id: int, name: str, capacity: Optional[int]):
        super().__init__(Msg("b15a_empty", weapon=name))
        self.investigator_id, self.weapon_id, self.name, self.capacity = \
            int(investigator_id), int(weapon_id), name, capacity


def counted(conn: sqlite3.Connection, investigator_id: Optional[int], pick, skill_key: Optional[str] = None):
    """(the sheet weapon as it is now, its count) when the pick is a sheet gun or bow keeping a count: a plain number,
    a magazine not of 1; else None."""
    from cocbot import combat as C
    from cocbot.combat_pick import live_weapon
    if pick is None or investigator_id is None:
        return None
    if C.family(conn, pick.skill or skill_key) not in (C.FIREARM, C.BOW):
        return None
    live = live_weapon(conn, investigator_id, pick)
    if live is None or live.ammo_capacity == 1:
        return None
    count = C.plain_ammo(live.ammo)
    return None if count is None else (live, count)


def refuse_empty(conn: sqlite3.Connection, investigator_id: Optional[int], pick, skill_key: Optional[str] = None) -> None:
    """Before anything is rolled: EmptyGun when the picked sheet gun's count is 0."""
    got = counted(conn, investigator_id, pick, skill_key)
    if got is not None and got[1] <= 0:
        raise EmptyGun(int(investigator_id), got[0].id, got[0].name, got[0].ammo_capacity)  # type: ignore[arg-type]


def take_round(conn: sqlite3.Connection, roll_id: int, investigator_id: Optional[int], pick,
               skill_key: Optional[str] = None, natural: Optional[int] = None) -> Optional[Tuple[int, int]]:
    """Inside the roll's transaction, after the pick is stored: one round off the picked sheet gun (before, after);
    EmptyGun at 0 (the caller's transaction is rolled back: nothing rolled); None when no count is kept, or when the
    roll (``natural``) is the weapon's malfunction: the gun did not fire (as a jammed shot of several, Keeper Rulebook
    p. 118)."""
    from cocbot import combat as C
    got = counted(conn, investigator_id, pick, skill_key)
    if got is None:
        return None
    live, count = got
    if count <= 0:
        raise EmptyGun(int(investigator_id), live.id, live.name, live.ammo_capacity)  # type: ignore[arg-type]
    if natural is not None and C.malfunctioned(int(natural), pick.malfunction):
        return None
    cur = conn.execute("UPDATE investigator_weapons SET ammo=? WHERE weapon_id=? AND ammo=?",
                       (str(count - 1), live.id, live.ammo))
    if cur.rowcount != 1:
        raise InvalidState(Msg("cb_ammo_changed"))
    conn.execute("UPDATE combat_picks SET ammo_before=?, ammo_after=? WHERE roll_id=?", (count, count - 1, int(roll_id)))
    return count, count - 1


def lines(conn: sqlite3.Connection, roll, lang: str) -> List[str]:
    """The roll's post: the round its attack took ("Ammo 6 → 5 on the sheet."), or that a gun from the list keeps no
    count. Only on the roll that took it (the first of its chain)."""
    from cocbot import combat as C
    from cocbot.i18n import render
    from cocbot.pulp.roll_talents import chain
    if roll is None or getattr(roll, "id", None) is None or roll.subject_kind != "skill":
        return []
    if chain(conn, int(roll.id))[0] != int(roll.id):
        return []
    r = conn.execute("SELECT source, name, ammo_before, ammo_after FROM combat_picks WHERE roll_id=?",
                     (int(roll.id),)).fetchone()
    if r is None:
        return []
    if r[2] is not None:
        return [render("cb_ammo_left", lang, before=r[2], after=r[3])]
    if r[0] == "list" and C.family(conn, roll.subject_key) in (C.FIREARM, C.BOW) and _shot_alone(conn, roll.id):
        return [render("b15a_list_no_count", lang, weapon=r[1])]
    return []


def _shot_alone(conn: sqlite3.Connection, roll_id: int) -> bool:
    """Not a shot of several or a volley (their own post speaks of the rounds)."""
    from cocbot import combat as C
    return C._shot_of(conn, int(roll_id)) is None and _volley(conn, int(roll_id)) is None


def _volley(conn, roll_id: int):
    from cocbot import combat as C
    return C._volley_of(conn, roll_id)


__all__ = ["EmptyGun", "counted", "lines", "refuse_empty", "take_round"]
