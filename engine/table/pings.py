"""First public delivery only. Call under the writer's lock with visible changes."""
from engine.config import GAME


class RollCall(tuple):
    """A new required roll can address the person who triggered it, too."""

    def __new__(cls, users):
        return super().__new__(cls, recipients(None, waiting=users))


def primary_gm(tx, campaign):
    if GAME.campaign_gm_role:
        row = tx.execute("SELECT user_id FROM campaign_people WHERE campaign_id=? AND role=? AND status='active'",
                         (int(campaign), GAME.campaign_gm_role)).fetchone()
        return row[0] if row else None


def revealed_owner(tx, position):
    """First publication of a previously concealed character roll."""
    return recipients(None, tx=tx, invited=(position.test.character,)) or None


def recipients(actor, *, tx=None, changed=(), invited=(), waiting=(), request=None, visible=True):
    """Games select actual sheet deltas and invitations. Made cards have no player.
    Keep overflow names. The destination, tag positions and cap belong to delivery.
    """
    if not visible:
        return ()
    users = list(waiting)
    if request is not None:
        users.append(primary_gm(tx, request))
    for number in dict.fromkeys((*changed, *invited)):
        if number is None:
            continue
        row = tx.execute("SELECT owner,variant FROM live_characters WHERE character_id=?", (number,)).fetchone()
        if row and row[1] not in GAME.made_variants:
            users.append(row[0])
    return tuple(dict.fromkeys(str(u) for u in users if u and str(u) != str(actor)))
