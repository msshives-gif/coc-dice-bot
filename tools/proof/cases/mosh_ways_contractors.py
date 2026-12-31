"""Wages, loadout and Loyalty controls on cards and receipts."""
from cases._mosh_ways import screens
from cases import mosh_contractors as contractors
from cases import mosh_receipts as receipts
from cases.mosh_downtime import confirmed


async def salary(g, occupation):
    await contractors.table(g)
    card, _ = await contractors.hire(g, occupation=occupation)
    await confirmed(g, "credits change", amount=40, reason="Charter")
    await g.cmd("contractor pay", card=card)
    # Let the hire receipt lose its first-month button before testing the quote.
    page = await g.cmd("contractor list", card=card)
    history = await g.press(page, "Contractor history")
    await g.press(history, "Contractor")


async def kite(g):
    await salary(g, "Kite mender")


async def reed(g):
    await salary(g, "Reed weaver")


def register(add):
    show = screens(add)
    show(contractors.corrections, "Clear owed reminder", who="third")

    show(contractors.departure, "Pay · 14 cr")

    show(contractors.disclosure, "Post again", who="third")
    show(contractors.disclosure, "Override Loyalty · Warden", at=3, who="third")

    show(kite, "Not paid", "Pay · 7 cr", at=3)
    show(contractors.missing_payer, "Contractor history", who="third", other="peer", screen=True)
    show(contractors.missing_payer, "Loadout · Lantern Tender", "Loadout · Pond Singer", who="third")
    show(contractors.missing_payer, "Loadout · Rain Caller", "Loadout · Wind Dancer", who="third")

    show(contractors.payroll, "Pay · 22 cr")
    show(contractors.payroll, "Pay · 33 cr")

    show(reed, "Pay · 5 cr", at=3)
    show(contractors.replacement, "Contractor")

    show(receipts.loyalty, "Pay first month")
    show(receipts.loyalty, "Override Loyalty · Warden", who="third")
    show(receipts.loyalty, "Reveal", who="third")
