"""Review a join request, decide it or resume the denial."""
from cases._mosh_ways import screens
from cases import mosh_notices as notices
from cases import mosh_table as table


def register(add):
    show = screens(add)
    show(notices.typed, "Review a request", who="third")
    show(notices.typed, "Approve", "Back", "Deny", who="third")

    show(table.roster, "Cancel", "Confirm", at=2, who="peer")
    show(table.roster, "Resume", who="peer")
