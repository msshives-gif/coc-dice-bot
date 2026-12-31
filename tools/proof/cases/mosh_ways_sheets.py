"""Sheet navigation, editing and section actions."""
from cases._mosh_ways import screens
from cases import mosh_battle as battle
from cases import mosh_contractors as contractors
from cases import mosh_creation as creation
from cases import mosh_sheet_forms as sheet_forms
from cases import mosh_ships as ships
from cases import mosh_table as table


def register(add):
    show = screens(add)
    show(battle.absent_data, "Armour & Bleeding", "Conditions", "Edit")
    show(battle.absent_data, "Skills", "Weapons", "Your sheets")
    show(battle.absent_data, "Stress", values=("4", "2"))

    show(contractors.boundaries, "Contractor history")

    show(contractors.confidence, "View sheet", at=13, case_at=16)

    show(contractors.equipment, "Cancel")
    show(contractors.equipment, "Take")

    show(contractors.gm_read, "View sheet", at=13, case_at=16, who="third")

    show(contractors.payroll, "View sheet", at=5, case_at=6)

    show(contractors.replacement, "Contractors")

    show(creation.blank, "Health and Wounds", values=("11", "14", "0", "3"))
    show(creation.blank, "Credit history")

    show(creation.paused, "Creation rolls")
    show(creation.paused, "View sheet")

    show(creation.removal_prompt, "View sheet")
    show(creation.removal_prompt, "Cancel")

    show(sheet_forms.draft, "Health and Wounds", "Stress", "View sheet")

    show(ships.gm_read, "Ship history", who="peer", other="hero")

    show(table.costs, "Effect", "Effect [+]", "Effect [−]", at=2)

    show(table.critical, "Add reminder")
    show(table.critical, "View sheet", at=5, case_at=6)
    show(table.critical, "Remove")

    show(table.direct_loss, "Glee −2", "Glint −2", "Hush −2", at=2)
    show(table.direct_loss, "Lilt −2", at=2)

    show(table.duplicate, "Suspend bonus")

    show(table.entry, "~#")

    show(table.equipment, "Type weapon")
    show(table.equipment, "View sheet", at=5, case_at=6)
    show(table.equipment, "Type weapon", values=("Starlight", "Pond", "2d6 AA", "mist+", "7"))
    show(table.equipment, "Count by hand", "Edit special", "Remove")
    show(table.equipment, "Edit", at=9, case_at=10)
    show(table.equipment, "Set current shots", values=("4",))
    show(table.equipment, "Reload")
    show(table.equipment, "Weapon special", values=("Silver sparks",))

    show(table.firing, "Resume counting")

    show(table.impact, "Set Bleeding", "Type armour")
    show(table.impact, "View sheet", at=5, case_at=6)
    show(table.impact, "Cancel")
    show(table.impact, "Take")
    show(table.impact, "Remove armour")

    show(table.last_choice, "Keep row 5", "Keep row 9")

    show(table.limits, "Type armour", values=("Spruce", "10", "3", ""))

    show(table.paired, "Keep row 1", "Keep row 2")
    show(table.paired, "Keep row 6", "Keep row 7")
    show(table.paired, "Bleed with sign", values=("mist+",))

    show(table.partial_treatment, "Your crew actions", who="peer")

    show(table.places, "Add reminder", values=("Private sunset",))

    show(table.revised_injury, "Warden changes")
    show(table.revised_injury, "Keep row 0", "Keep row 4")
    show(table.revised_injury, "Glee −4", "Glint −4", "Hush −4")
    show(table.revised_injury, "Lilt −4")

    show(table.rounds, "Bleed one round")

    show(table.signed, "View sheet", at=5, case_at=6)

    show(table.trauma, "Bleed with sign", "Bleed · Chime", "Bleed · Mist")
    show(table.trauma, "Set Bleeding", values=("1",))

    show(table.withdrawals, "View sheet", at=9, case_at=11, who="peer")
