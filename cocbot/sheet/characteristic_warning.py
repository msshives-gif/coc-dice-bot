"""Describe one typed edit against the original allocations and dice, without changing either."""
from cocbot.mechanics import arrangement
from cocbot.occupations import catalogue
from cocbot.occupations.choices import load_points
from cocbot.occupations.rules import interest_budget, occupation_budget
from engine.storage.requests import current
from engine.text.i18n import Msg, encode_msgs


def notices(tx, before, after, *, keeper=False, public=True):
    if before.characteristics == after.characteristics:
        return ()
    notes = [] if keeper else [Msg("sheet_creation_warning")]
    if before.occupation_id and not before.quick_skills:
        points = load_points(tx, before.id)
        occ = catalogue.get(tx, before.occupation_id)
        for index, code, budget in (
            (0, "sheet_creation_occ", lambda c: occupation_budget(occ, c, before.skill_point_stat)),
            (1, "sheet_creation_interest", interest_budget),
        ):
            if index == 0 and not occ:
                continue
            total = budget(after.characteristics).total
            spent = sum(pair[index] for pair in points.values())
            if total is not None and spent > total and budget(before.characteristics).total != total:
                notes.append(Msg(code, spent=spent, budget=total))
    record = arrangement.load(before.char_rolls)
    if record and not keeper:
        if not arrangement.same_values(record.rolls, after.characteristics):
            notes.append(Msg("sheet_creation_different"))
        elif arrangement.problems(record.rolls, after.characteristics, record.core):
            notes.append(Msg("sheet_creation_refused"))
        else:
            notes.append(Msg("sheet_creation_allowed"))
    req = current.get()
    if not keeper and public and notes and req:
        # Keep the calculation with the write. An intervening edit must not change this receipt.
        tx.execute("UPDATE sheet_outbox SET detail=? WHERE id=(SELECT min(id) FROM sheet_outbox "
                   "WHERE interaction_id=? AND investigator_id=? AND field GLOB 'char_*')",
                   (encode_msgs(notes), req.key, before.id))
    return tuple(notes)
