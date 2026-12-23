"""python tools/proof/tape.py TREE OUTPUT.gz [--game NAME] [--only PREFIX,...]"""
import argparse
import asyncio
import gzip
import hashlib
from pathlib import Path
import sys
import time

import discord

import driver
import games
import offline_game


def header(r, tree, game):
    digest = lambda data: hashlib.sha256(r.encode(data).encode()).hexdigest()
    return dict(format=1, **game.header(r), commands=offline_game.payload(tree), catalogue={
        k: digest(v) for k, v in (r.i18n.CATALOG | {"neutral": r.neutral.CATALOGUES}).items()},
        python=sys.version.split()[0], discord=discord.__version__, sqlite=r.sqlite3.sqlite_version,
        clock=r.epoch.isoformat())


async def record(root, output, only, limit, skip=0, exclude=(), game=None):
    start = time.perf_counter()
    if game is None:
        raise ValueError("choose a game adapter (games.load)")
    r = offline_game.open_tree(root, game)
    cases = game.cases(r, exclude)
    tree = await game.registration()
    inv = game.inventory(root, tree, r)
    world = driver.World(r, game, inv.sites)
    world.instrument()
    count = 0
    names = set()
    with output.open("xb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", compresslevel=2, mtime=0) as out:
        def emit(row):
            nonlocal count
            if "step" in row:
                count += 1
                game.links(world.current.reader.ids.raw).resolve(row["facts"])
            out.write((offline_game.portable(r.encode(row)) + "\n").encode("utf8"))
        emit(header(r, tree, game))
        for name, desc, script, args, standard, zh in cases:
            if only and not name.startswith(tuple(only.split(","))):
                continue
            if skip:
                skip -= 1
                continue
            if name in names:
                raise ValueError(name)
            names.add(name)
            spec = game.spec(name, standard, zh)

            async def run(g):
                try:
                    await script(g, *args)
                    if g.added and (not g.n or g.setup):
                        raise ValueError(f"{name} needs an interaction after setup")
                except Exception as exc:
                    if not game.tolerate(r, name, g, exc, emit):
                        raise
            await world.scenario(spec, emit, run)
            emit(dict(end=name, steps=count))
            if len(names) % 100 == 0:
                print(len(names), name, count, round(time.perf_counter()-start, 2), flush=True)
            if limit and len(names) == limit:
                break
        if not names:
            raise ValueError("empty selection")
        emit(dict(scenarios=len(names), steps=count))
    print(len(names), count, output.stat().st_size, round(time.perf_counter()-start, 2), flush=True)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--only")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--skip", type=int, default=0)
    parser.add_argument("--exclude", action="append", default=[])
    games.option(parser)
    args = parser.parse_args()
    output = args.out.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    asyncio.run(record(args.tree.resolve(), output, args.only, args.limit, args.skip, args.exclude,
                       games.load(args.game)))


if __name__ == "__main__":
    main()
