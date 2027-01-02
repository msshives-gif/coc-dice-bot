"""Guided creation, typed entry and links back from review."""
from cases._mosh_ways import screens
from cases import mosh_creation as creation


def register(add):
    show = screens(add)
    show((creation.guided, 1), "~Edit Class", "~Edit Health and Stress", "~Edit Saves")
    show((creation.guided, 1), "~Edit Skills", "~Edit Stats")

    show((creation.guided, 2), "Glint -4", "Lilt -4")
    show((creation.guided, 2), "Skip loadout")
    show((creation.guided, 2), "Roll Credits")
    show((creation.guided, 2), "Name and details")
    show((creation.guided, 2), "Name and details", values=("Rowan", "they", "Blue skies"))
    show((creation.guided, 2), "~Edit Credits", "~Edit Profile")

    show(creation.complete, "Roll Stats", feed=(1, 2, 3, 4))
    show(creation.complete, "Roll Saves", feed=(2, 3, 4, 5))
    show(creation.complete, "Choose a class")
    show(creation.complete, "Roll Health", feed=(7,))

    show(creation.discard, "Enter a finished sheet", "Guided creation")

    show(creation.exceptional, "~Edit Starting gear")

    show(creation.master, "Glint +3", "Lilt +3")
