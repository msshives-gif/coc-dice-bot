"""Warden corrections and movement from the waiting list."""
from cases._mosh_ways import screens
from cases import mosh_battle as battle


def register(add):
    show = screens(add)
    show(battle.corrections, "~Apply hit #", "~Void 2 own failures · ship #", "~Void own failure · enemy #", who="third")
    show(battle.corrections, "~Void 3 own failures · ship #", who="third")

    show(battle.earlier_hits, "~Void own failure · ship #", who="third")

    show(battle.resume_orders, "~Resume movement · ship #", who="third")
