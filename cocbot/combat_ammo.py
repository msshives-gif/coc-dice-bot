"""Ammunition (docs/ROLLS.md "Ammunition").

A single attack (a /check of a weapon skill, either side of an opposed roll) made with a gun or bow picked from the sheet
(cocbot.combat_pick) takes its round off the sheet weapon's count at the roll, hit or miss, inside the roll's own
transaction; the round is recorded with the pick (combat_picks.ammo_before / ammo_after, migration 131), so a talent's
replacement roll, a Luck spend and the damage press take nothing more. Several shots and automatic fire take what they
fire in their own transaction (cocbot/combat_sets.py). A count of 0 refuses the attack before anything is
rolled (EmptyGun; the Discord layer offers Reload); a firearm malfunction takes none. A one-shot gun is treated as loaded
for each attack, but firing empties it. Bows with capacity one keep no count. Other weapons can carry counted uses;
a count that is not a plain number is left alone; a weapon from the list that is not on the sheet has no count to keep.
"""
from __future__ import annotations

import re
import sqlite3
import json
from typing import List, Optional, Tuple

from engine.errors import InvalidState
from engine.text.i18n import Msg, render
from cocbot.rolls.outcome import outcome, unfired


class EmptyGun(InvalidState):
    """The picked sheet weapon has 0 rounds: nothing is rolled. Carries what Reload needs."""

    def __init__(self, investigator_id: int, weapon_id: int, name: str, capacity: Optional[int], listed: bool = False,
                 msg: Optional[Msg] = None, *, uses: bool = False):
        super().__init__(msg or Msg("b15a_empty", weapon=name))
        self.investigator_id, self.weapon_id, self.name, self.capacity = \
            int(investigator_id), int(weapon_id), name, capacity
        self.listed = bool(listed)              # picked through the list's entry of its name
        self.uses = uses


class ShortGun(EmptyGun):
    """More shots asked than the picked sheet gun has rounds: nothing is rolled; the refusal says how
    many can be fired and offers Reload, as an empty gun's does."""

    def __init__(self, investigator_id: int, weapon_id: int, name: str, capacity: Optional[int], ammo: int, n: int,
                 listed: bool = False):
        key = "b16c1_shots_ammo_one" if int(ammo) == 1 else "sw_d_shots_ammo"
        super().__init__(investigator_id, weapon_id, name, capacity, listed, Msg(key, weapon=name, ammo=ammo, n=n))
        self.ammo, self.n = int(ammo), int(n)


_SEPARATE_AMMO = ("artillery", "demolitions")


def keeps_count(family, capacity: Optional[int], skill: Optional[str] = None) -> bool:
    """Throw, Artillery and Demolitions need only the count. A magazine is optional."""
    from cocbot import combat as C
    if family == C.BOW:
        return capacity != 1
    return family in (C.FIREARM, C.THROWN) or skill in _SEPARATE_AMMO or capacity is not None


def reload_size(weapon) -> Optional[int]:
    """The Minigun's count fits the ammo field but its belt exceeds the editable capacity column."""
    from cocbot import weapon_list as WL
    if weapon.ammo_capacity is None and weapon.skill_key == "machine_gun":
        entry = WL.get("minigun")
        if entry and WL.named(entry, weapon.name):
            return int(entry["ammo"])
    return weapon.ammo_capacity


def reload_seat(tx, owner, channel, character):
    """Pin an empty weapon to its player's current seat, including a personal sheet."""
    from cocbot.campaigns.service import CampaignService  # service imports the combat writers
    ctx = CampaignService(tx).context(owner, channel)
    if ctx and ctx.participant.investigator_id == character:
        return ctx.campaign.id
    return None


def reload_terms(tx, character, weapon):
    from cocbot.characters.sheet_values import load_weapons
    live = next((w for w in load_weapons(tx, character) if w.id == weapon), None)
    if live is None:
        raise InvalidState(Msg("b1_weapon_gone"))
    return dict(skill=live.skill_key, ammo=live.ammo, size=reload_size(live), mode=reload_mode(tx, live))


def check_load(weapon, size):
    """A reload may never take rounds away, including when specifying a missing capacity."""
    from cocbot import combat as C
    loaded = C.plain_ammo(weapon.ammo)
    if loaded is not None and loaded >= size:
        raise InvalidState(Msg("b15a_too_small", n=loaded) if loaded > size else Msg("section_already_full"))


def reload_blocked(conn, weapon) -> Optional[Msg]:
    """Why this sheet row cannot be reloaded, both when drawn and under the lock at a press."""
    from cocbot import combat as C
    if not keeps_count(C.family(conn, weapon.skill_key), weapon.ammo_capacity, weapon.skill_key):
        return Msg("section_no_ammo")
    size = reload_size(weapon)
    loaded = C.plain_ammo(weapon.ammo)
    if size is not None and loaded is not None and loaded >= size:
        return Msg("section_already_full")
    return None


def reload_mode(conn, weapon) -> str:
    """Sheet names are editable and have no list id. Prefer a catalogue match over custom gun hints."""
    from cocbot import combat as C, weapon_list as WL
    if C.family(conn, weapon.skill_key) != C.FIREARM:
        return "refill"
    entry = WL.matching(weapon.skill_key, weapon.name)
    if entry:
        key = entry["id"]
        if entry["kind"] == "other" or key == "taser_dart":
            return "refill"
        loose = (entry["kind"] == "shotgun" or key.startswith(("revolver_", "magnum_", "bolt_", "lever_"))
                 or key in {"elephant_gun", "marlin_444"})
    else:
        # Let the player decide for an unfamiliar model. A belt holster
        # or a detachable stock alone says nothing about the feed.
        name = weapon.name.casefold()
        fed = re.search(r"\b(?:magazine|clip|detachable[-\s]+mag|(?:mag|belt)[-\s]+fed)\b|"
                        r"[弹彈][匣夹夾链鏈带帶鼓]|[链鏈带帶盒匣夹夾]式供[弹彈]|[弹彈]盒供[弹彈]", name)
        loose = weapon.skill_key in ("handgun", "rifle_shotgun") and not fed
    return "loose" if loose else "full"


def spend_ammo(conn, live, before: int, fired: int) -> bool:
    """Deduct a shot or set in its transaction. Only a shot that fired consumes a +1 reminder."""
    cur = conn.execute("UPDATE investigator_weapons SET ammo=? WHERE weapon_id=? AND ammo IS ?",
                       (str(before - fired), live.id, live.ammo))
    if cur.rowcount != 1:
        raise InvalidState(Msg("cb_ammo_changed"))
    return fired > 0 and conn.execute(
        "UPDATE investigator_weapons SET loaded_one=0 WHERE weapon_id=? AND loaded_one=1", (live.id,)).rowcount == 1


def _available(live):
    from cocbot import combat as C, weapon_list as WL
    if not live.ammo:
        entry = WL.matching(live.skill_key, live.name)
        if WL.blast_radius(entry) and entry.get("single_use"):
            return 1
    return C.plain_ammo(live.ammo)


def counted(conn: sqlite3.Connection, investigator_id: Optional[int], pick, skill_key: Optional[str] = None):
    """The live weapon and rounds or uses available for this attack, if counted."""
    from cocbot import combat as C
    from cocbot.combat_pick import live_weapon
    if pick is None or investigator_id is None:
        return None
    live = live_weapon(conn, investigator_id, pick)
    if live is None:
        return None
    family = C.family(conn, pick.skill or skill_key)
    if not keeps_count(family, live.ammo_capacity, live.skill_key):
        return None
    count = _available(live)
    if family == C.FIREARM and live.ammo_capacity == 1 and count == 0:
        from cocbot import weapon_list as WL
        entry = WL.matching(live.skill_key, live.name)
        if not (entry and entry.get("single_use")):
            count = 1       # only reusable one-shot guns assume a reload
    return None if count is None else (live, count)


def _empty(conn, investigator_id, live, pick) -> EmptyGun:
    from cocbot import combat as C
    return EmptyGun(int(investigator_id), live.id, live.name, live.ammo_capacity, getattr(pick, "listed", False),
                    uses=C.family(conn, live.skill_key) not in (C.FIREARM, C.BOW))


def refuse_empty(conn: sqlite3.Connection, investigator_id: Optional[int], pick, skill_key: Optional[str] = None) -> None:
    """Before anything is rolled: EmptyGun when the picked sheet gun's count is 0."""
    got = counted(conn, investigator_id, pick, skill_key)
    if got is not None and got[1] <= 0:
        raise _empty(conn, investigator_id, got[0], pick)


def take_round(conn: sqlite3.Connection, roll_id: int, investigator_id: Optional[int], pick,
               skill_key: Optional[str] = None, natural: Optional[int] = None) -> Optional[Tuple[int, int]]:
    """Inside the roll's transaction, after the pick is stored: one round off the picked sheet gun (before, after);
    EmptyGun at 0 (the caller's transaction is rolled back: nothing rolled); None when no count is kept, or when the
    roll (``natural``) is the weapon's malfunction: the gun did not fire (as a jammed shot of several, Keeper Rulebook
    p. 118)."""
    got = counted(conn, investigator_id, pick, skill_key)
    if got is None:
        return None
    live, count = got
    if count <= 0:
        raise _empty(conn, investigator_id, live, pick)
    if unfired(pick, natural):
        return None
    loaded_one = spend_ammo(conn, live, count, 1)
    conn.execute("UPDATE combat_picks SET ammo_before=?, ammo_after=?, loaded_one=? WHERE roll_id=?",
                 (count, count - 1, loaded_one, int(roll_id)))
    return count, count - 1


def replaced_round(conn: sqlite3.Connection, old, natural: int) -> Optional[Tuple[int, int]]:
    """Inside a replacement's transaction (a talent applied after the roll, RollService.
    insert_replacement): when the chain's first roll was the gun's malfunction (no round taken) and the replacement
    ``natural`` is not, the shot was fired after all, so its round comes off now, once (recorded on the first roll's
    pick, as take_round records it). None otherwise; EmptyGun at 0 refuses the replacement."""
    from cocbot.combat_pick import of_roll
    from cocbot.pulp.roll_talents import chain
    root = chain(conn, int(old.id))[0]
    r = conn.execute("SELECT ammo_before FROM combat_picks WHERE roll_id=?", (int(root),)).fetchone()
    if r is None or r[0] is not None or not _shot_alone(conn, int(root)):
        return None
    pick = of_roll(conn, root)
    from cocbot.rolls.service import RollService
    first = RollService(conn)._get(root)
    if first is None or not outcome(first).unfired or unfired(pick, natural):
        return None
    # a gun from the list added to the sheet since the roll: its round comes off that sheet gun
    return take_round(conn, root, first.investigator_id, sheet_pick(conn, first.investigator_id, pick) or pick,
                      first.subject_key, natural)


def sheet_pick(conn: sqlite3.Connection, investigator_id: Optional[int], pick):
    """The sheet weapon a pick stands for now: a sheet pick itself; a list pick whose weapon the sheet
    holds now (cocbot.combat_pick.from_list_or_sheet's name test); else None."""
    from cocbot import combat_pick as P
    from cocbot import weapon_list as WL
    from cocbot.db import repo_investigators
    if pick is None or investigator_id is None:
        return None
    if pick.source == P.SHEET:
        return pick
    entry = WL.get(pick.list_id or "") if pick.source == P.LIST else None
    inv = repo_investigators.get(conn, int(investigator_id)) if entry is not None else None
    if inv is None:
        return None
    got = P.from_list_or_sheet(conn, inv.id, entry, getattr(inv, "ruleset", None), "en")
    return got if got.source == P.SHEET else None


def newest(conn: sqlite3.Connection, roll_id: int) -> int:
    """The roll that stands for this one now: the end of its chain going forward (a talent's
    replacement, a pushed roll)."""
    from cocbot.pulp.roll_talents import replaced_by
    seen = [int(roll_id)]
    while True:
        nxt = replaced_by(conn, seen[-1])
        if nxt is None:
            r = conn.execute("SELECT roll_id FROM rolls WHERE parent_roll_id=? AND attempt='pushed'",
                             (seen[-1],)).fetchone()
            nxt = None if r is None else int(r[0])
        if nxt is None or nxt in seen:
            return seen[-1]
        seen.append(nxt)


def round_counted(conn: sqlite3.Connection, roll_id: int) -> bool:
    """The attack of this roll's chain already took its rounds off a sheet gun (recorded on the
    first roll's pick)."""
    from cocbot.pulp.roll_talents import chain
    r = conn.execute("SELECT ammo_before FROM combat_picks WHERE roll_id=?", (chain(conn, int(roll_id))[0],)).fetchone()
    return r is not None and r[0] is not None


def take_fired(conn: sqlite3.Connection, roll_id: int, live, fired: int) -> Tuple[int, int]:
    """Inside the caller's transaction, the rounds an attack made with a gun from the list fired
    taken off the sheet gun of that name (never below 0), recorded on the attack's first roll as take_round records a
    round. (before, after)."""
    before = _available(live)
    if before is None:
        raise InvalidState(Msg("cb_ammo_changed"))
    after = max(0, before - int(fired))
    cur = conn.execute("UPDATE investigator_weapons SET ammo=? WHERE weapon_id=? AND ammo IS ?",
                       (str(after), live.id, live.ammo))
    if cur.rowcount != 1:
        raise InvalidState(Msg("cb_ammo_changed"))
    record_fired(conn, roll_id, before, after)
    return before, after


def record_fired(conn: sqlite3.Connection, roll_id: int, before: int, after: int) -> None:
    """The rounds an attack fired, counted now on a sheet gun, recorded on its first roll's pick (so a
    second offer or a later replacement does not count them again)."""
    from cocbot.pulp.roll_talents import chain
    conn.execute("UPDATE combat_picks SET ammo_before=?, ammo_after=? WHERE roll_id=?",
                 (int(before), int(after), chain(conn, int(roll_id))[0]))


def rounds_fired(conn: sqlite3.Connection, roll_id: int) -> int:
    """Use the set's count or count one round if any attempt fired."""
    from cocbot.pulp.roll_talents import chain
    ids = chain(conn, newest(conn, int(roll_id)))        # the roll as it finally stands
    root = int(ids[0])
    for like in ("shots:%", "auto:%"):
        r = conn.execute("SELECT detail_json FROM combat_damage WHERE request_key LIKE ? AND roll_id<=? "
                         "ORDER BY roll_id DESC LIMIT 1", (like, root)).fetchone()
        d = json.loads(r[0] or "{}") if r else {}
        if any(v.get("roll_id") == root for v in d.get("volleys") or ()):
            return int(d.get("fired") or 0)
    return int(_first_fired(conn, ids) is not None)


def _first_fired(conn, ids):
    """Only the first attempt to fire takes a round from the weapon."""
    from cocbot.rolls.service import RollService
    svc = RollService(conn)
    for rid in ids:
        roll = svc._get(rid)
        if roll and not outcome(roll).unfired:
            return rid
    return None


def lines(conn: sqlite3.Connection, roll, lang: str) -> List[str]:
    """Firing reminders and weapons without a sheet count. The announcer supplies ammo spent."""
    from cocbot import combat as C
    from cocbot.pulp.roll_talents import chain
    if roll is None or getattr(roll, "id", None) is None or roll.subject_kind != "skill":
        return []
    root = chain(conn, int(roll.id))[0]
    r = conn.execute("SELECT source, name, ammo_before, ammo_after, loaded_one FROM combat_picks WHERE roll_id=?",
                     (int(root),)).fetchone()
    if r is None:
        return []
    uses = C.family(conn, roll.subject_key) not in (C.FIREARM, C.BOW)
    if r[2] is not None:                    # on the roll that fired (a malfunction's replacement)
        if _first_fired(conn, chain(conn, roll.id)) != roll.id:
            return []
        out = []
        if r[4]:
            out.append(render("fx17b3_load_fire", lang))
        return out
    if root != int(roll.id):
        return []
    separate = roll.subject_key in _SEPARATE_AMMO
    if r[0] == "sheet" and not separate and roll.subject_key != C.THROW_SKILL:
        return []
    if r[0] in ("sheet", "list") and _shot_alone(conn, root):
        from cocbot.combat_pick import of_roll
        pick = of_roll(conn, root)
        numeric = pick is not None and C.plain_ammo(pick.ammo) is not None
        if r[0] == "list" and (not uses or numeric):
            return [render("fx17b_list_uses" if uses else "b15a_list_no_count", lang, weapon=r[1])]
        if separate and not numeric:
            return [render("fx18f5_ammo_manual", lang)]
        if roll.subject_key == C.THROW_SKILL:
            return [render("fx18p_uncounted", lang)]
    return []


def _shot_alone(conn: sqlite3.Connection, roll_id: int) -> bool:
    """Not a shot of several or a volley (their own post speaks of the rounds)."""
    from cocbot import combat as C
    return C._shot_of(conn, int(roll_id)) is None and _volley(conn, int(roll_id)) is None


def _volley(conn, roll_id: int):
    from cocbot import combat as C
    return C._volley_of(conn, roll_id)


__all__ = ["EmptyGun", "ShortGun", "counted", "keeps_count", "lines", "newest", "record_fired", "refuse_empty", "replaced_round",
           "round_counted", "rounds_fired", "sheet_pick", "take_fired", "take_round", "reload_mode", "reload_size",
           "reload_blocked", "spend_ammo"]
