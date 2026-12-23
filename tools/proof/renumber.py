"""Replay a tape with distinct higher starting numbers in the private fixture (the game adapter's shift)."""
import argparse
import asyncio
from functools import partial
from pathlib import Path
import sys

import games
import play


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path)
    parser.add_argument("tape", type=Path)
    parser.add_argument("--only")
    parser.add_argument("--skip", type=int, default=0)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--uniform-width", action="store_true",
                        help="a probe: change every number's width as well (the game's shift says how)")
    parser.add_argument("--cross-digits", action="store_true",
                        help="a probe: let a table's numbers cross a power of ten (the game's shift says how)")
    games.option(parser)
    args = parser.parse_args()
    game = games.load(args.game)
    shift = partial(game.shift, uniform_width=args.uniform_width, **({"cross_digits": True} if args.cross_digits else {}))
    sys.exit(asyncio.run(play.run(args.tree.resolve(), args.tape.resolve(), [], args.only, shift,
                                  args.skip, args.limit, game)))
