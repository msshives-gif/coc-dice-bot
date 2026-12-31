"""Topic selection and navigation on the private help card."""
from cases._mosh_ways import screens
from cases import mosh_table as table


def register(add):
    show = screens(add)
    show(table.interruptions, "Next", other="peer", screen=True)

    show(table.startup, "Pick a topic…", other="peer", screen=True)
    show(table.startup, "Back to the start", other="peer", screen=True)
