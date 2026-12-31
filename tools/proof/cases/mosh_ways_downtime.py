"""Session awards, bookings, training and shore leave."""
from cases._mosh_ways import LATE_PLAYER, screens
from cases import mosh_downtime as downtime
from cases import mosh_receipts as receipts
from cases import mosh_table as table


def register(add):
    show = screens(add)
    show(downtime.accounts, "+1 High Score", other=LATE_PLAYER)

    show(downtime.casualties, "Roll Lilt", "Roll Lilt [+]", "Roll Lilt [−]", feed=(12, 12))
    show(downtime.casualties, "Roll Lilt", "Roll Lilt [+]", "Roll Lilt [−]", at=2, feed=(12, 12))
    show(downtime.casualties, "Roll Lilt", "Roll Lilt [+]", "Roll Lilt [−]", at=3, feed=(12, 12))

    show(downtime.close, "Cancel quote", "Confirm · pay 6 cr")
    show(downtime.close, "Roll Glee", "Roll Glee [+]", "Roll Glee [−]", feed=(73, 73))

    show(downtime.contract, "Roll Lilt", "Roll Lilt [+]", "Roll Lilt [−]", feed=(12, 12))

    show(downtime.setbacks, "Cancel quote", "Confirm · pay 6 cr")
    show(downtime.setbacks, "Roll Glee", "Roll Glee [+]", "Roll Glee [−]", feed=(73, 73))
    show(downtime.setbacks, "Cancel quote", "Confirm · pay 6 cr", at=2)
    show(downtime.setbacks, "Roll Glee", "Roll Glee [+]", "Roll Glee [−]", at=3, feed=(73, 73))
    show(downtime.setbacks, "Cancel quote", "Confirm · pay 6 cr", at=3)
    show(downtime.setbacks, "Roll Glee", "Roll Glee [+]", "Roll Glee [−]", at=5, feed=(73, 73))
    show(downtime.setbacks, "Confirm · pay 8 cr")
    show(downtime.setbacks, "Cancel quote", at=4)
    show(downtime.setbacks, "Confirm · pay 8 cr", at=2)
    show(downtime.setbacks, "Cancel quote", at=5)
    show(downtime.setbacks, "Roll Glee", "Roll Glee [+]", "Roll Glee [−]", at=7, feed=(73, 73))
    show(downtime.setbacks, "Above minimum · 2", "All current Stress · 4")

    show(downtime.shore, "Cancel quote", "Confirm · pay 6 cr")

    show(downtime.skilled, "Roll Lilt", "Roll Lilt [+]", "Roll Lilt [−]", feed=(12, 12))
    show(downtime.skilled, "Roll Lilt [+] · Cloud Pleating", "Roll Lilt [−] · Cloud Pleating", "Roll Lilt · Cloud Pleating", feed=(12, 12))
    show(downtime.skilled, "Cancel quote", "Confirm · pay 8 cr")
    show(downtime.skilled, "Roll Glee", "Roll Glee [+]", "Roll Glee [−]", feed=(73, 73))
    show(downtime.skilled, "Roll Glee [+] · Cloud Pleating", "Roll Glee [−] · Cloud Pleating", "Roll Glee · Cloud Pleating", feed=(73, 73))
    show(downtime.skilled, "Above minimum · 0", "All current Stress · 2")
    show(downtime.skilled, "Confirm · pay 4 cr")
    show(downtime.skilled, "Above minimum · 0", "All current Stress · 2", at=2)

    show(receipts.shore, "Convert", "Convert [+]", "Convert [−]")
    show(receipts.shore, "Above minimum · 4", "All current Stress · 5")

    show(receipts.unclaimed, "+1 High Score", other=LATE_PLAYER)
    show(receipts.unclaimed, "+1 High Score", at=2, who="peer", other=LATE_PLAYER)

    show(table.permissions, "+1 High Score", other=LATE_PLAYER)

    show(table.reissued, "+1 High Score", other=LATE_PLAYER)
    show(table.reissued, "+1 High Score", at=2, other=LATE_PLAYER)

    show(table.session_links, "+1 High Score", other=LATE_PLAYER)

    show(table.summons, "+1 High Score", at=2, other=LATE_PLAYER)
