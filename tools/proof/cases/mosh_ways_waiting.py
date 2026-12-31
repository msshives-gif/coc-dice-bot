"""Paging through the Warden’s outstanding work."""
from cases._mosh_ways import screens
from cases import mosh_battle as battle


def register(add):
    show = screens(add)
    show(battle.corrections, "Show item 7", who="third")
    show(battle.corrections, "Show items 7–8", who="third")
    show(battle.corrections, "Show items 1–6", who="third")
