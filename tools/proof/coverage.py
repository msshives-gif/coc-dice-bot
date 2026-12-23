"""python tools/proof/coverage.py INVENTORY TAPE... --out REACH.json.gz"""
import argparse
from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path
import sys

if __package__:
    from .compare import records
else:
    from compare import records


CRASH = "⚠️ Something went wrong"  # engine/discord/replies.py::error_text for an unexpected error


def report(index, paths, out):
    hits = {k + ":" + name: defaultdict(lambda: defaultdict(list)) for k, entries in index.items()
            for name in entries}
    scenarios = set()
    missing = defaultdict(list)
    offered, chosen = Counter(), set()
    count = 0
    for path in paths:
        for spec, steps in records(path):
            if steps is None:
                continue
            scenario = spec["scenario"]
            if scenario in scenarios:
                raise ValueError(f"duplicate {scenario}")
            scenarios.add(scenario)
            for row in steps:
                count += 1
                for msg in row["messages"]:
                    for control in msg.get("controls", ()):
                        if control.get("type") == "select":
                            caption = control.get("placeholder") or ""
                            for i, opt in enumerate(control["options"]):
                                offered[caption, i, opt["label"]] += 1
                action = row["input"]
                for choice in action.get("choose", ()):
                    chosen.add((action["press"]["label"], choice["index"], choice["label"]))
                observed = {tuple(pair) for pair in row.get("coverage", ())}
                # Only claim a refusal when a warning actually reached the
                # user. Keep all raised classes separate, including catches
                # that led to a successful fallback.
                contents = [(m.get("content") or "").lstrip() for m in row["messages"]]
                if any(c.startswith(CRASH) for c in contents):
                    # The generic line for an unexpected error is a crash shown to the table, never a refusal.
                    raise ValueError(f"{scenario} step {row['step']}: the table saw the generic error line")
                warning = any(c.startswith("⚠") for c in contents)
                for how, label in list(observed):
                    if label.startswith("refusal:") and label.rsplit(".", 1)[-1].startswith("_"):
                        observed.discard((how, label))  # private control flow on older tapes
                        continue
                    if warning and how == "raised":
                        observed.add(("refused", label))
                    if how == "rendered" and index["text"].get(label[5:], {}).get("guards"):
                        observed.add(("guard key", label))
                for how, label in sorted(observed):
                    # Older tapes counted the attempt before History fell back.
                    old_lookup = (how == "rendered" and label not in hits and label.startswith("text:ev_")
                                  and "event:history." + label.removeprefix("text:ev_") in hits)
                    if old_lookup or (how == "missing text" and label.startswith("text:")):
                        missing[label].append((scenario, row["step"]))
                        continue
                    if label not in hits:
                        raise ValueError(f"{scenario} step {row['step']}: unclassified {label}")
                    hits[label][how][scenario].append(row["step"])
    print(f"{len(scenarios)} scenarios, {count} steps")
    for label, attempts in sorted(missing.items()):
        scenario, step = attempts[0]
        print(f"WARNING missing catalogue key {label[5:]} requested at {scenario} step {step} "
              f"({len(attempts)} steps). These lookups earn no render credit.")
    with out.open("wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as stream:
        stream.write(json.dumps({k: v or "NONE" for k, v in hits.items()},
                                sort_keys=True, ensure_ascii=False).encode("utf8"))
    totals = []
    for kind, entries in sorted(index.items()):
        misses, unused, modes = [], [], Counter()
        for name in entries:
            history = hits[kind + ":" + name]
            modes.update(history.keys())
            if not history:
                misses.append(name)
            if "shown" in history and "pressed" not in history and "submitted" not in history:
                unused.append(name)
        reached = len(entries) - len(misses)
        totals.append((kind, len(entries), reached, len(unused), len(misses)))
        print(f"{kind} {reached}/{len(entries)} reached, {len(misses)} NONE", dict(modes))
        for name in sorted(misses, key=lambda x: (-entries[x]["uses"], x)):
            print("  " + name)
        print(f"  {len(unused)} shown, never used")
        for name in sorted(unused, key=lambda x: (-entries[x]["uses"], x)):
            print("    " + name)
        if kind == "menu":
            print(f"  {len(offered.keys() - chosen)}/{len(offered)} posted choices never selected")
            for (caption, i, label), n in offered.most_common():
                if (caption, i, label) not in chosen:
                    print(f"    {caption!r} position {i+1} {label!r} ({n} offers)")
    print("Kind           Total  Reached  Shown, never used  NONE")
    for kind, total, reached, unused, absent in totals:
        print(f"{kind:14} {total:5}  {reached:7}  {unused:17}  {absent:4}")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("tapes", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report(json.loads(args.inventory.read_text("utf8")), args.tapes, args.out)


if __name__ == "__main__":
    main()
