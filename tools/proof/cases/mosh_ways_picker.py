"""Equipment and skill lists, search and return links."""
from cases._mosh_ways import screens
from cases import mosh_contractors as contractors
from cases import mosh_creation as creation
from cases import mosh_table as table


def register(add):
    show = screens(add)
    show(contractors.equipment, "Weapons", at=8, case_at=9)
    show(contractors.equipment, "Back to the list")

    show(creation.removal_prompt, "Choose skill")
    show(creation.removal_prompt, "Search")
    show(creation.removal_prompt, "Skills", at=2)
    show(creation.removal_prompt, "Back to the list")

    show(table.equipment, "Choose weapon")

    show(table.impact, "Choose armour")
    show(table.impact, "Armour & Bleeding", at=8, case_at=9)
    show(table.impact, "Back to the list")

    show(table.skills, "Search the list", values=("Cloud",))
    show(table.skills, "Clear search")
