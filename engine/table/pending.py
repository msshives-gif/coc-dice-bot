"""Quote a public follow-up for a named sheet, including the audience for withdrawn buttons."""
from engine.table import audience, results
from engine.table.records import Offer


def part(tx, reads, test, sheet, key, label, *, unavailable=None, share=True, until=None, choice=None):
    may = audience.NAMED
    if share and results.named_campaign(tx, sheet, test, key=key):
        may = audience.NAMED_OR_GM
    return Offer((), until, reads, key, label, may, sheet=sheet, unavailable=unavailable, choice=choice)
