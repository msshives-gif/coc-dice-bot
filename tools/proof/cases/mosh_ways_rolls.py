"""Public rolls and their private lookup copies."""
from cases._mosh_ways import screens
from cases import mosh_table as table


def register(add):
    show = screens(add)
    show(table.both, "Glee −1", "Glint −1", "Hush −1")
    show(table.both, "Lilt −1")

    show(table.carry, "Reveal", who="third")

    show(table.controls, "Undo Stress")
    show(table.controls, "Panic Check [+]", "Panic Check [−]", "Panic required", feed=(6, 6, 1))
    show(table.controls, "1 · Rainbows", "3 · Bell fog")
    show(table.controls, "1 · Rainbows", at=2)

    show(table.cutoff, "Extra draw", "Extra draw [+]", "Extra draw [−]", feed=(6, 6, 1))
    show(table.cutoff, "Extra draw", "Extra draw [+]", "Extra draw [−]", at=2, feed=(6, 6, 1))

    show(table.earlier, "Relief", "Relief [+]", "Relief [−]", feed=(2, 2, 3))
    show(table.earlier, "Choose loss · 1")

    show(table.marked, "3 · Bell fog", "4 · Twin peaks")
    show(table.marked, "2 · Ripple")
    show(table.marked, "2 · Ripple", at=2)

    show(table.overflow, "Choose loss · 1")

    show(table.private_panic, "Undo Stress", at=2)
    show(table.private_panic, "Panic Check [+]", "Panic Check [−]", "Panic required", at=2, feed=(6, 6, 1))

    show(table.relief, "Relief", "Relief [+]", "Relief [−]", feed=(2, 2, 3))

    show(table.session_links, "Class [+]", "Class [+] and [−]", feed=(6, 6, 1))
    show(table.session_links, "Class [+]", "Class [+] and [−]", at=2, feed=(6, 6, 1))
