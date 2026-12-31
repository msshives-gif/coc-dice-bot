"""Build a complete offline reference or check an existing tape against the scenario list."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import sys
import time

import compare
import games
import offline_game

HERE = Path(__file__).resolve().parent
PART_SIZE = 420
GAME = []       # the chosen game's adapter, for every stage that loads a game or reads its facts
GAME_TOOLS = ("inventory", "tape", "play", "balances", "renumber")


def complete(path, expected):
    found = set()
    total = 0
    for spec, steps in compare.records(path):
        if steps is not None:
            found.add(spec["scenario"])
            total += len(steps)
    for name in sorted(expected - found):
        print("missing", name)
    for name in sorted(found - expected):
        print("extra", name)
    if expected != found:
        sys.exit(1)
    print(f"Completeness OK, {len(found)} scenarios, {total} steps", flush=True)
    return total


def run(out, stage, tool, *args):
    log = out / (stage + ".log")
    with log.open("xb") as stream:
        try:
            result = subprocess.run([sys.executable, "-W", "ignore", HERE / (tool + ".py"), *args,
                                     *(GAME if tool in GAME_TOOLS else ())],
                                    stdout=stream, stderr=subprocess.STDOUT, timeout=235)
        except subprocess.TimeoutExpired:
            sys.exit(f"{stage} exceeded 235 seconds. See {log}")
    lines = log.read_text("utf8").splitlines()
    if result.returncode:
        print(*lines[-5:], sep="\n", file=sys.stderr)
        sys.exit(f"{stage} failed. See {log}")
    return lines


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    start = time.perf_counter()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path)
    parser.add_argument("output", type=Path, nargs="?")
    parser.add_argument("--check", type=Path, metavar="TAPE")
    parser.add_argument("--exclude", action="append", default=[], metavar="SCENARIO")
    games.option(parser)
    args = parser.parse_args()
    game = games.load(args.game)
    GAME[:] = ["--game", args.game]
    if bool(args.check) == bool(args.output):
        parser.error("supply either an output directory or --check TAPE")
    root = args.tree.resolve()
    out = args.output.resolve() if args.output else None
    path = args.check.resolve() if args.check else out / "reference.gz"
    replay = offline_game.open_tree(root, game)
    expected = {case[0] for case in game.cases(replay, args.exclude)}
    if not expected:
        sys.exit("empty reference")
    if args.check:
        complete(path, expected)
        return

    out.mkdir(parents=True)
    index = out / "inventory.json"

    def summary(message):
        nonlocal timer
        now = time.perf_counter()
        print(f"{message} ({now-timer:.2f}s)", flush=True)
        timer = now

    timer = start
    run(out, "inventory", "inventory", root, index)
    summary("Inventory OK")
    exclude = [s for name in args.exclude for s in ("--exclude", name)]
    parts = []
    part_size = getattr(game, "PART_SIZE", PART_SIZE)
    for offset in range(0, len(expected), part_size):
        count = min(part_size, len(expected) - offset)
        parts.append((out / f"part-{len(parts)+1:03}.gz", ["--skip", str(offset), "--limit", str(count)]))
    for part, selection in parts:
        run(out, part.stem + "-record", "tape", root, part, *selection, *exclude)
    summary(f"Record OK, {len(parts)} parts, up to {part_size} scenarios each")
    for part, _ in parts:
        lines = run(out, part.stem + "-play", "play", root, part)
        if lines[-1] != "0 differences, 0 intended, 0 unused":
            sys.exit(f"{part} requires an exact replay")
    summary(f"Playback OK, {len(parts)} parts, 0 differences")
    run(out, "join", "join", path, *(part for part, _ in parts))
    summary("Join OK")
    total = complete(path, expected)
    timer = time.perf_counter()
    coverage = run(out, "coverage", "coverage", index, path, "--out", out / "coverage.gz",
                   *(["--require-four-ways"] if game.FOUR_WAYS else []),
                   *(["--require-groups", game.NAME] if getattr(game, "CONTROL_GROUPS", None) else []))
    warnings = [line for line in coverage if line.startswith("WARNING")]
    summary(f"Coverage OK, {len(warnings)} warnings. See coverage.log")
    for line in coverage:
        if line.startswith("control attempts:"):
            print(line, flush=True)
    for line in warnings:
        print(line, flush=True)
    balances = run(out, "balances", "balances", path)
    earlier = [line for line in balances if line.endswith("(before)")]
    summary(f"Balances OK, 0 inconsistencies, {len(earlier)} earlier maxima")
    for line in earlier:
        print(line, flush=True)
    for part, selection in parts:
        run(out, part.stem + "-renumber", "renumber", root, path, *selection)
    summary(f"Renumber OK, {len(parts)} ranges, 0 differences")
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    print(f"{len(expected)} scenarios, {total} steps, {path.stat().st_size} bytes, "
          f"{time.perf_counter()-start:.2f} seconds, SHA-256 {digest}")


if __name__ == "__main__":
    main()
