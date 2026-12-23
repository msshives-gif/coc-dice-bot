"""python tools/proof/balances.py TAPE... [--game NAME]

Cross-check displayed balances against the projection, including intermediate steps. The game's adapter
supplies the checker (its Balances class: check(row) raises KeyError or ValueError on a mismatch)."""
import argparse
from collections import Counter
from pathlib import Path
import sys

if __package__:
    from . import games
    from .compare import records
else:
    import games
    from compare import records


def audit(paths, balances):
    errors, totals = Counter(), Counter()
    for path in paths:
        seeds = {}
        for spec, steps in records(path):
            if "seed" in spec:
                seeds[spec["seed"]] = spec["facts"]
            if steps:
                check = balances(seeds[spec["fixture"]], report=print)
                for row in steps:
                    try:
                        check.check(row)
                    except (KeyError, ValueError) as exc:
                        if str(exc) not in errors:
                            print(spec["scenario"], row["step"], str(exc)[:200])
                        errors[str(exc)] += 1
                totals.update(check.count)
    print(totals, sum(errors.values()), "inconsistencies")
    return int(bool(errors))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tapes", nargs="+", type=Path)
    games.option(parser)
    args = parser.parse_args()
    sys.exit(audit(args.tapes, games.load(args.game).Balances))
