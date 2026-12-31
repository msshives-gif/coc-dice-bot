"""Campaign exits, crew calls and ship decisions."""
from cases._mosh_ways import screens
from cases import mosh_battle as battle
from cases import mosh_economy as economy
from cases import mosh_notices as notices
from cases import mosh_pings as pings
from cases import mosh_receipts as receipts
from cases import mosh_table as table
from cases import mosh_upkeep as upkeep


def register(add):
    show = screens(add)
    show((receipts.unpaid, "leave"), "Cancel", "Confirm", at=2)

    show(battle.attacks, "Apply first hit alone", at=2, who="third")

    show(battle.automatic, "Failure bypasses Hull", "Failure through Hull", "Skip automatic failure", who="third")

    show(battle.yard, "Failure bypasses Hull · Add after Hull", "Failure bypasses Hull · Add before Hull", "Failure through Hull · Add after Hull", who="third")
    show(battle.yard, "Failure through Hull · Add before Hull", who="third")
    show(battle.yard, "Void mistaken hit", at=2, who="third")

    show(economy.additions, "Add capacity", "Treat as total", who="third")

    show(economy.awards, "Crew bonus")
    show(economy.awards, "One roll for all", "Roll separately")

    show(economy.enterprise, "Back wages", "Raise Save", "Repair voucher")
    show(economy.enterprise, "Yard voucher")
    show(economy.enterprise, "Include penalty", "Separate business roll")

    show(economy.rearm, "Automatic success", "Roll normally", who="third")

    show(economy.safety, "Ignore this hit", "Incoming hit only", who="third")
    show(economy.safety, "Take the hit", who="third")

    show(economy.vouchers, "Maximum only", "Raise current Hull too", who="third")
    show(economy.vouchers, "Cancel", at=2, who="third")

    show(economy.workshop, "Apply again", "Name only", who="third")

    show(notices.breach, "Hush [+]", "Hush [−]", "Hush required")
    show(notices.breach, "Hush Save", values=("", "", ""))

    show(notices.empty_archive, "Cancel", "Confirm", who="third")

    show(notices.standing, "Cancel", "Confirm", who="third")

    show(pings.private_copy, "Panic Check [+]", "Panic Check [−]", "Panic Check required", feed=(6, 6, 1))

    show(table.summons, "Class [+]", "Class [+] and [−]", feed=(6, 6, 1))

    show(table.withdrawals, "Glee [+]", "Glee [−]", "Glee required", who="peer")
    show(table.withdrawals, "Glee Save", who="peer", values=("", "", ""))

    show(upkeep.disputed, "Add both leaks", "Overlap leaks", who="third")
    show(upkeep.disputed, "Add after Hull", "Add before Hull", who="third")
