"""Read the campaign snapshot, including the table's fixed timing conventions."""
from engine.table.campaign_rules import Check, Rules, Switch
from imbot.rules import ORIGINAL


def _fixed(tx, campaign, before, after):
    return Check()


def switches():
    return Rules(tuple(
        Switch(key, "ruling_" + key, "rolls", "fixed", (value,), ("reading_" + key,))
        for key, value in ORIGINAL.items()
    ), _fixed)
