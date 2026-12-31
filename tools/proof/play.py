"""python tools/proof/play.py TREE TAPE.gz [--game NAME] [--intended FILE] [--only PREFIX,...]"""
import argparse
import asyncio
from collections import Counter
import json
from pathlib import Path
import sys
import time

import compare
import driver
import games
import offline_game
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


def input_controls(message):
    """Descriptions are compared as output. They do not identify a press or a choice."""
    return [dict(control, options=[{k: v for k, v in option.items() if k != "description"}
                                   for option in control["options"]])
            if control.get("options") else control for control in message.get("controls", ())]


async def replay(g, steps, check):
    r = g.r
    g.option_labels = check.option_labels
    feeds = {r["unsealed"]["step"]: r["unsealed"]["feed"] for r in steps if "unsealed" in r}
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
                g.game.prepare(g, g.setup)
                feed = feeds.get(row["step"], action.pop("feed"))
                who = g.game.actor(r, row["actor"])
                if action.get("restart") or action.get("replace"):
                    await g.game.restart(g)
                await g.perform(who, action, feed)
            if len(actual) != 1:
                raise ValueError(f"expected one interaction, got {len(actual)}")
        except Exception as exc:
            check.check({"interaction": row["input"]},
                        {"interaction": f"{type(exc).__name__}: {exc}"}, row)
            return row["step"] - 1
        g.game.links(g.reader.ids.raw).resolve(actual[0]["facts"])
        if any(k in row["input"] for k in ANSWERED) and not answered(g, actual[0]["messages"]):
            # Every press, submission and dead-control attempt answers (plan 2.8). No intention excuses this.
            check.check({"answered": True}, {"answered": False}, row)
        check.check(result(row), actual[0])
        # An edit instead of a new public post can move the same controls and shift later handles.
        # Compare every output first. Only the next input's address follows the unchanged controls.
        prior, current = row["messages"], actual[0]["messages"]
        if len(current) == len(prior) + 1:
            # A standalone announcement can precede an edit and its private receipt.
            # Pair the controls in order only if every original control is still present.
            left = [m for m in prior if m.get("controls")]
            right = [m for m in current if m.get("controls")]
            if left and list(map(input_controls, left)) == list(map(input_controls, right)):
                prior, current = left, right
        if len(prior) > 1 and len(current) == 1 and current[0].get("private"):
            # Without a public notice, the sole private screen can move to the first slot.
            private = [m for m in prior if m.get("private")]
            if len(private) == 1:
                prior = private
        for old, new in zip(prior, current):
            if ("edition" in old and "edition" in new and old.get("controls")
                    and all(old.get(k) == new.get(k) for k in ("channel", "to", "private"))
                    and input_controls(old) == input_controls(new)
                    and (g.input_addresses or old["post"] != new["post"] or (old["kind"] == "followup" and new["kind"] == "edit"
                                                and not old["private"])
                         or (old["kind"] == "edit_message" and new["kind"] == "send_message"
                             and old["private"]))):
                g.input_addresses[old["post"], old["edition"]] = new["post"], new["edition"]
        try:
            g.audit.check(actual[0])
        except (KeyError, ValueError) as exc:
            check.check({"balance": "consistent"}, {"balance": str(exc)}, row)
    return len(steps)


async def run(root, path, intended, only, seed_wrapper=None, skip=0, limit=None, game=None):
    started = time.perf_counter()
    if game is None:
        raise ValueError("choose a game adapter (games.load)")
    r = offline_game.open_tree(root, game)
    if seed_wrapper:
        r.seed = seed_wrapper(r.seed)
    check = compare.Compare(intended, normalize=offline_game.portable)
    tree = await game.registration()
    world = driver.World(r, game)
    retired = Counter()
    spec_count = steps_count = 0
    seeds = {}
    context = dict(scenario="registration", step=0, actor="bot", language="both")
    for spec, steps in compare.records(path):
        # Check the entire source, including cases outside the playback range.
        if r.wire and "format" not in spec:
            for row in steps if steps is not None else [spec]:
                game.check_reference(row, retired)
        if "format" in spec:
            header = tape.header(r, tree, game)
            if spec.get("game", games.LEGACY) != game.NAME:
                print(f"The tape is for {spec.get('game', games.LEGACY)}, not {game.NAME}. Playback stopped before the first case.")
                return 1
            for key, value in game.header(r).items():   # the game's own fields, such as its installed blank sheets
                if spec.get(key, []) != value:
                    print(f"The tape's {key} is {spec.get(key, [])}, the candidate's is {value}. "
                          f"Playback stopped before the first case.")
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
    parser.add_argument("--intended", type=Path, help="Exact differences for this tape only")
    parser.add_argument("--only")
    parser.add_argument("--skip", type=int, default=0)
    parser.add_argument("--limit", type=int)
    games.option(parser)
    args = parser.parse_args()
    lines = args.intended.read_text("utf8").splitlines() if args.intended else ()
    intended = [json.loads(line) for line in lines if line.strip()]
    sys.exit(asyncio.run(run(args.tree.resolve(), args.tape.resolve(), intended, args.only,
                             skip=args.skip, limit=args.limit, game=games.load(args.game))))


if __name__ == "__main__":
    main()
