"""Review a join request, decide it or resume the denial."""
from cases._finish_offers import join
from cases._mosh_ways import screens
from cases import mosh_notices as notices
from cases import mosh_table as table


def register(add):
    show = screens(add)
    show(notices.typed, "Review a request", who="third")
    show(notices.typed, "Approve", "Back", "Deny", who="third")

    show(table.roster, "Cancel", "Confirm", at=2, who="peer")
    show(table.roster, "Resume", who="peer")

    for name in ("Blue Harbor", "Mist", "Pier", "Quay", "Tin Harbor", notices.TYPED_NAME):
        slug = "typed" if name == notices.TYPED_NAME else name.lower().replace(" ", "_")
        for fresh in (False, True):
            add("join." + slug + (".fresh" if fresh else ".used"), join, table.enter, "warden", name, fresh)
