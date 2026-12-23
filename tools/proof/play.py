"""python tools/proof/play.py TREE TAPE.gz [--intended FILE] [--only PREFIX,...]"""
import argparse
import asyncio
from collections import Counter
import json
from pathlib import Path
import sys
import time
from unittest.mock import patch

import compare
import driver
import facts_coc
import offline_game
import references
import tape


ANSWERED = ("press", "submit", "dead")  # restart-only and command steps are not control attempts


def answered(g, messages):
    """Something other than a defer, or a defer the press marked as a deliberate selection (delivery.selection_only)."""
    if any(m.get("kind") != "defer" for m in messages):
        return True
    extras = getattr(getattr(g, "pressed", None), "extras", None)
    record = extras.get("delivery") if isinstance(extras, dict) else None
    return bool(messages) and getattr(record, "selection", False) is True


def result(row):
    return {k: v for k, v in row.items() if k not in ("coverage", "numbers")}


async def replay(g, steps, check):
    r = g.r
    for row in steps:
        actual = []
        g.emit = actual.append
        action = row["input"].copy()
        try:
            if action.pop("guild") != r.play.GUILD:
                raise ValueError("unexpected guild")
            g.ch = action.pop("channel")
            if "inspect" in action:
                if action["inspect"] != g.line["messages"][-1]["post"]:
                    raise LookupError("missing inspected post")
                actual.append(dict(scenario=g.scenario, step=g.n+1, actor=row["actor"], language=g.lang,
                                   input=row["input"], dice=[], messages=g.reader.ids.text(g.line["messages"]),
                                   facts=g.reader.read()))
            else:
                g.setup = action.pop("setup")
                driver.prepare(g, g.setup)
                feed = action.pop("feed")
                who = {"keeper": r.K, "assistant": r.A}.get(row["actor"], row["actor"])
                if action.get("restart") or action.get("replace"):
                    if isinstance(g, r.SheetGame):
                        # Reuse client shutdown and cache clearance. The tape
                        # determines whether ready runs alone or with a press.
                        with patch.object(g, "act", driver.interrupted):
                            await g.restart()
                    else:
                        previous = g.bot
                        g.bot = await r.offline_bot(previous.db_path)
                        await previous.close()
                await g.perform(who, action, feed)
            if len(actual) != 1:
                raise ValueError(f"expected one interaction, got {len(actual)}")
        except Exception as exc:
            check.check({"interaction": row["input"]},
                        {"interaction": f"{type(exc).__name__}: {exc}"}, row)
            return row["step"] - 1
        references.Links(g.reader.ids.raw).resolve(actual[0]["facts"])
        if any(k in row["input"] for k in ANSWERED) and not answered(g, actual[0]["messages"]):
            # Every press, submission and dead-control attempt answers (plan 2.8). No intention excuses this.
            check.check({"answered": True}, {"answered": False}, row)
        check.check(result(row), actual[0])
        try:
            g.audit.check(actual[0])
        except (KeyError, ValueError) as exc:
            check.check({"balance": "consistent"}, {"balance": str(exc)}, row)
    return len(steps)


async def run(root, path, intended, only, seed_wrapper=None, skip=0, limit=None):
    started = time.perf_counter()
    r = offline_game.open_tree(root)
    if seed_wrapper:
        r.seed = seed_wrapper(r.seed)
    check = compare.Compare(intended, normalize=offline_game.portable)
    tree = await offline_game.registration()
    world = driver.World(r)
    retired = Counter()
    spec_count = steps_count = 0
    seeds = {}
    context = dict(scenario="registration", step=0, actor="bot", language="both")
    for spec, steps in compare.records(path):
        # Check the entire source, including cases outside the playback range.
        if r.wire and "format" not in spec:
            for row in steps if steps is not None else [spec]:
                facts_coc.project_reference(row, retired)
        if "format" in spec:
            header = tape.header(r, tree)
            if spec.get("blank_sheets", []) != header["blank_sheets"]:
                print(f"Blank sheet files differ. Tape has {spec.get('blank_sheets', [])}, "
                      f"candidate has {header['blank_sheets']}. Playback stopped before the first case.")
                return 1
            check.check(spec, header, context)
        elif "seed" in spec:
            seeds[spec["seed"]] = spec
        elif not only or spec["scenario"].startswith(tuple(only.split(","))):
            if skip:
                skip -= 1
                continue
            if limit is not None and spec_count >= limit:
                continue

            def emit(obj):
                if "seed" in obj:
                    check.check(result(seeds[obj["seed"]]), result(obj), dict(
                        context, scenario=spec["scenario"], language=spec["language"]))

            async def execute(g):
                nonlocal steps_count
                steps_count += await replay(g, steps, check)

            await world.scenario(spec, emit, execute)
            spec_count += 1
            if spec_count % 100 == 0:
                print(spec_count, spec["scenario"], steps_count, round(time.perf_counter()-started, 2), flush=True)
    if not spec_count:
        raise ValueError("no scenarios selected")
    if r.wire:
        print("Whole tape retired values", dict(sorted(retired.items())))
        print("Stamped IDs", r.wire_count, "longest", r.wire_longest)
    print(spec_count, steps_count, round(time.perf_counter()-started, 2))
    return int(check.finish())


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path)
    parser.add_argument("tape", type=Path)
    parser.add_argument("--intended", type=Path, default=Path(__file__).with_name("intended.jsonl"))
    parser.add_argument("--only")
    parser.add_argument("--skip", type=int, default=0)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    intended = [json.loads(line) for line in args.intended.read_text("utf8").splitlines() if line.strip()]
    sys.exit(asyncio.run(run(args.tree.resolve(), args.tape.resolve(), intended, args.only,
                             skip=args.skip, limit=args.limit)))


if __name__ == "__main__":
    main()
