"""python tools/replay/cmp_tables.py A B [--allow table.column ...]

Check the sequence and stored state. Exit 1 for a broken or different
sequence or any unexpected state change, 2 for unreadable input. Repeat
--allow to permit value changes in existing columns of matching rows.
Each allowance must match a change. Wildcards are refused.
Added or removed rows, columns and tables always fail. Non-state fields
are informational only. Use diff.py to check messages and exact bytes.
"""
import argparse
from collections import Counter, defaultdict
import json
import sys

from diff import read, show


def compare_table(table, left, right, allowed, counts):
    if not isinstance(left, dict) or not isinstance(right, dict):
        return show(left) != show(right)
    failed = left.keys() != right.keys()
    for key in left.keys() & right.keys():
        a, b = left[key], right[key]
        if not isinstance(a, dict) or not isinstance(b, dict):
            failed |= show(a) != show(b)
            continue
        failed |= a.keys() != b.keys()
        for column in a.keys() & b.keys():
            old, new = show(a[column]), show(b[column])
            if old != new:
                if (table, column) in allowed:
                    counts[table, column, old, new] += 1
                else:
                    failed = True
    return failed


def compare(left, right, allowed):
    (a, bad_a), (b, bad_b) = read(left), read(right)
    print("records", len(a), len(b), "only a", [k for k in a if k not in b][:5],
          "only b", [k for k in b if k not in a][:5])
    failed = bool(bad_a or bad_b)
    if list(a) != list(b):
        failed = True
        print("scenario or step missing, added or out of order")
        for pos, (first, second) in enumerate(zip(a, b), 1):
            if first != second:
                print(f"record {pos}: {first} -> {second}")
                break
    tables, other, counts = Counter(), Counter(), Counter()
    scenarios, examples = defaultdict(set), {}
    for key, (_, raw) in a.items():
        if key not in b or raw == b[key][1]:
            continue
        x, y = json.loads(raw), json.loads(b[key][1])
        name, step = key
        if step != "state":
            for field in (x.keys() | y.keys()) - {"messages"}:
                if field not in x or field not in y or show(x[field]) != show(y[field]):
                    other[field] += 1
            continue
        rx, ry = x.pop("rows", None), y.pop("rows", None)
        if show(x) != show(y):
            failed = True
            print(name, "state fields changed", show(x), "->", show(y))
        if not isinstance(rx, dict) or not isinstance(ry, dict):
            print(name, "missing or invalid state rows")
            failed = True
            continue
        for table in sorted(rx.keys() | ry.keys()):
            if table in rx and table in ry and show(rx[table]) == show(ry[table]):
                continue
            old, new = rx.get(table), ry.get(table)
            if table not in rx or table not in ry or compare_table(table, old, new, allowed, counts):
                failed = True
                print(name, "unexpected state change in", table)
            tables[table] += 1
            scenarios[table].add(name)
            if table not in examples:
                if isinstance(old, dict) and isinstance(new, dict):
                    row = next(k for k in sorted(old.keys() | new.keys())
                               if k not in old or k not in new or show(old[k]) != show(new[k]))
                    examples[table] = name, len(old), len(new), (row, old.get(row), new.get(row))
                else:
                    examples[table] = name, old, new
    print("non-state field differences outside messages:", dict(other))
    for table, count in tables.most_common():
        print(table, count, "scenarios", len(scenarios[table]))
        print("   ", show(examples[table])[:900])
    for (table, column, old, new), count in sorted(counts.items()):
        print(f"allowed {table}.{column}: {old} -> {new}: {count}")
    for table, column in sorted(allowed - {(t, c) for t, c, _, _ in counts}):
        print(f"unused --allow {table}.{column}")
        failed = True
    return int(failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("left")
    parser.add_argument("right")
    parser.add_argument("--allow", action="append", default=[])
    args = parser.parse_args()
    allowed = set()
    for item in args.allow:
        if "*" in item:
            parser.error(f"unsupported wildcard: {item}")
        parts = item.split(".")
        if len(parts) != 2 or not all(parts):
            parser.error("use --allow table.column")
        allowed.add(tuple(parts))
    try:
        return compare(args.left, args.right, allowed)
    except (ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
