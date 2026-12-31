"""Manifest, transponder, movement, hits and repeated issues."""
from cases._mosh_ways import screens
from cases import mosh_battle as battle
from cases import mosh_economy as economy
from cases import mosh_notices as notices
from cases import mosh_ships as ships
from cases import mosh_upkeep as upkeep


def register(add):
    show = screens(add)
    show((battle.end_notice, "accepted_503"), "~Apply hit #", who="third")

    show(battle.archived, "Ship history", who="third", other="hero")

    show(battle.attacks, "Apply hit", "Void mistaken hit", who="third")
    show(battle.attacks, "Apply first hit alone", "~Combine with #", who="third")

    show(battle.leaks, "Compare declared bids", "Include leaks", who="third")
    show(battle.leaks, "Crew Thrusters")
    show(battle.leaks, "Enemy Thrusters", who="third")

    show(battle.loadouts, "Switch transponder off")
    show(battle.loadouts, "Ship history", at=2, other="peer", screen=True)

    show(economy.enterprise, "Choose outcome")

    show(notices.typed, "Ship manifest", other="peer", screen=True)

    show(ships.manifest, "Switch transponder on")

    # Both players aboard can switch the transponder. Fern is seated but ashore.
    show(ships.shares, "Ship history", other=ships.OTHER, screen=True)
    show(ships.shares, "Switch transponder off", other=ships.OTHER)
    show(ships.shares, "Ship manifest", other="peer", screen=True)

    show(ships.voyage, "Next", other="peer", screen=True)

    show(upkeep.earlier, "Ship history", who="third", other="peer", screen=True)
    show(upkeep.earlier, "Switch transponder off", who="third", other="peer")

    show(upkeep.hand_work, "Switch transponder off", who="third", other="peer")
    show(upkeep.hand_work, "Warden · Same issue #2", who="third")
    show(upkeep.hand_work, "Warden · Same issue #3", who="third")

    show(upkeep.inspections, "Warden · Same issue #4", who="third")
    show(upkeep.inspections, "Warden · Same issue #6", who="third")
    show(upkeep.inspections, "Warden · Same issue #7", "Warden · Same issue #8", who="third")

    show(upkeep.journeys, "Ship manifest", other="peer", screen=True)
