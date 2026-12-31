"""Crew offers, group decisions and costs on injury receipts."""
from cases._mosh_ways import LATE_PLAYER, screens
from cases import mosh_battle as battle
from cases import mosh_economy as economy
from cases import mosh_notices as notices
from cases import mosh_ships as ships
from cases import mosh_table as table
from cases import mosh_upkeep as upkeep


def register(add):
    show = screens(add)
    for copy in range(1, 3):
        show(battle.attacks, ships.TAKE, at=copy, other=LATE_PLAYER)
        show(battle.attacks, ships.ALL, at=copy, who="third")

    show(battle.corrections, "Take my Stress", at=3, other=LATE_PLAYER)
    show(battle.corrections, "Warden · accept all outstanding", at=3, who="third")

    for copy in range(2, 6):
        show(battle.opposed, ships.TAKE, at=copy, other=LATE_PLAYER)
        show(battle.opposed, ships.ALL, at=copy, who="third")

    show(economy.awards, "Take my Stress", at=2, other=LATE_PLAYER)
    show(economy.awards, "Warden · accept all outstanding", at=2, who="third")

    show(notices.archive, "Take my Stress", other=LATE_PLAYER)
    show(notices.archive, "Warden · accept all outstanding", who="third")

    show(ships.panic_groups, "2 · Take crew effect", who="peer", other=LATE_PLAYER)
    show(ships.panic_groups, "~#", at=3, who="third")

    show(ships.shares, "Glee −2", "Glint −2", "Hush −2", who="peer")
    show(ships.shares, "Lilt −2", who="peer")
    show(ships.shares, "Glee −2", "Glint −2", "Hush −2", at=2, who="third")
    show(ships.shares, "Lilt −2", at=2, who="third")

    show(table.cascade, "Glee −1", "Glint −1", "Hush −1", who="peer")
    show(table.cascade, "Lilt −1", who="peer")
    show(table.cascade, "1 · I am Close", at=2, other=LATE_PLAYER)
    show(table.cascade, "1 · I am Close", at=3, other=LATE_PLAYER)

    show(table.crew, "1 · I am Close", "2 · I am Close", who="peer", other=LATE_PLAYER)
    show(table.crew, "~#", who="third")

    show(table.departed, "2 · Take crew effect", who="peer", other=LATE_PLAYER)
    show(table.departed, "2 · I am Close", who="peer", other=LATE_PLAYER)
    show(table.departed, "1 · I am Close", at=3, who="peer", other=LATE_PLAYER)

    show(table.direct_loss, "Glee −2", "Glint −2", "Hush −2")
    show(table.direct_loss, "Lilt −2")

    show(table.instant, "Effect", "Effect [+]", "Effect [−]")

    show(table.repeated_holder, "1 · Take crew effect", who="peer", other=LATE_PLAYER)

    show(table.required_skill, "2 · I am Close", who="peer", other=LATE_PLAYER)
    show(table.required_skill, "1 · I am Close", at=3, who="peer", other=LATE_PLAYER)
    show(table.required_skill, "~#", who="third")

    show(table.revised_injury, "Glee −4", "Glint −4", "Hush −4", at=2)
    show(table.revised_injury, "Lilt −4", at=2)

    for copy in range(3, 5):
        show(upkeep.inspections, ships.TAKE, at=copy, other=LATE_PLAYER)
        show(upkeep.inspections, ships.ALL, at=copy, who="third")

    show(upkeep.yard, "Take my Stress", at=2, other=LATE_PLAYER)
    show(upkeep.yard, "Warden · accept all outstanding", at=2, who="third")
