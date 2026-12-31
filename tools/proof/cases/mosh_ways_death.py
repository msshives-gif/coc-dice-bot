"""Sealed and published saves, including obligations carried out of a campaign."""
from cases._mosh_ways import screens
from cases import mosh_notices as notices
from cases import mosh_pings as pings
from cases import mosh_receipts as receipts
from cases import mosh_table as table


def register(add):
    show = screens(add)
    show((notices.carried, "end"), "Death Save", feed=(10,))
    show((notices.carried, "end"), "Owed Death Save")

    show((notices.carried, "leave"), "Death Save", feed=(10,))
    show((notices.carried, "leave"), "Owed Death Save")
    show((notices.carried, "leave"), "Owed Death Save", at=2)

    show(pings.release, "Death Save", feed=(10,))
    show(pings.release, "Check vitals · one turn", other="peer", reveal=True)
    show(pings.release, "Lose Max Health", "Lose Max Health [+]", "Lose Max Health [−]")
    show(pings.release, "Roll duration")

    show(receipts.revealed_end, "Lose Max Health", "Lose Max Health [+]", "Lose Max Health [−]")
    show(receipts.revealed_end, "Roll duration")

    show(receipts.separate, "Death Save", at=2, feed=(10,))

    show(receipts.together, "Check vitals · one turn", other="peer", reveal=True)

    show(receipts.unlinked_save, "Death Save", feed=(10,))
    show(receipts.unlinked_save, "Check vitals · one turn", other="peer", reveal=True)
    show(receipts.unlinked_save, "Lose Max Health", "Lose Max Health [+]", "Lose Max Health [−]")
    show(receipts.unlinked_save, "Roll duration")

    show(table.later, "Delayed Death Save")
    show(table.later, "Check vitals · one turn", other="peer", reveal=True)

    show(table.limits, "Death Save", feed=(10,))

    show(table.save_routes, "Death Save", at=3, feed=(10,))

    show(table.solo_death, "Death Save", feed=(10,))
    show(table.solo_death, "Check vitals · one turn", other="peer")
    show(table.solo_death, "Roll duration")
