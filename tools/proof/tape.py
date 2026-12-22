"""python tools/proof/tape.py TREE OUTPUT.gz [--only PREFIX,...]"""
import argparse
import asyncio
import gzip
import hashlib
import json
from pathlib import Path
import sys
import time

import discord

import casebook
import driver
import inventory
import offline_game
import references


def header(r, tree):
    digest = lambda data: hashlib.sha256(r.encode(data).encode()).hexdigest()
    sheets = sorted(name for name in r.sheet_pdf.SHEET_FILES.values()
                    if (r.source / "data/sheets" / name).is_file())
    return dict(format=1, blank_sheets=sheets, commands=offline_game.payload(tree), catalogue={
        k: digest(v) for k, v in (r.i18n.CATALOG | {"neutral": r.neutral.CATALOGUES}).items()},
        python=sys.version.split()[0], discord=discord.__version__, sqlite=r.sqlite3.sqlite_version,
        clock=r.epoch.isoformat())


async def record(root, output, only, limit, skip=0, exclude=()):
    start = time.perf_counter()
    r = offline_game.open_tree(root)
    cases = casebook.selected(r, exclude)
    tree = await offline_game.registration()
    inv = inventory.build(root, tree, r)
    world = driver.World(r, inv.sites)
    world.instrument()
    count = 0
    names = set()
    with output.open("xb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", compresslevel=2, mtime=0) as out:
        def emit(row):
            nonlocal count
            if "step" in row:
                count += 1
                references.Links(world.current.reader.ids.raw).resolve(row["facts"])
            out.write((offline_game.portable(r.encode(row)) + "\n").encode("utf8"))
        emit(header(r, tree))
        for name, desc, script, args, standard, zh in cases:
            if only and not name.startswith(tuple(only.split(","))):
                continue
            if skip:
                skip -= 1
                continue
            if name in names:
                raise ValueError(name)
            names.add(name)
            spec = dict(scenario=name, standard=bool(standard), language="zh" if zh else "en",
                        sheets=name[0] in "DEFGR", recovery=name.startswith("R."))
            if name[0].islower():
                spec.update(added=True, sheets=True, recovery=True)

            spec["fixture"] = "zh-standard" if zh and standard else spec["language"]

            async def run(g):
                try:
                    await script(g, *args)
                    if g.added and (not g.n or g.setup):
                        raise ValueError(f"{name} needs an interaction after setup")
                except r.Missing:
                    if name != "A.psychic.hp-dead" or g.n != 4:
                        raise
                    # The closed bill deliberately has no next action. Compare
                    # the entire last edition again as an absence assertion.
                    emit(dict(scenario=name, step=5, actor="hero", language=g.lang, input=dict(
                        inspect=g.line["messages"][-1]["post"], channel=g.ch, guild=r.play.GUILD),
                        messages=g.reader.ids.text(g.line["messages"]), dice=[], facts=g.reader.read()))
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
    args = parser.parse_args()
    output = args.out.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    asyncio.run(record(args.tree.resolve(), output, args.only, args.limit, args.skip, args.exclude))


if __name__ == "__main__":
    main()
