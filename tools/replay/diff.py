"""Compare UTF-8 replay files by scenario and step. Exit 0 only on byte
equality with consecutive steps starting at 1 and one final state per
scenario. Exit 1 for differences or broken sequences, 2 for unreadable input.
"""
import json
import sys
from pathlib import Path

ABSENT = object()
NOUNS = {"messages":"message", "embeds":"embed", "fields":"field", "controls":"control",
         "options":"option", "dice":"die"}


def read(path):
    entries = {}
    issues = []
    current = None
    expected = 1
    with Path(path).open("rb") as f:
        for pos, raw in enumerate(f, 1):
            try:
                item = json.loads(raw.decode("utf-8"))
                name, step = key = item["scenario"], item["step"]
                if not isinstance(name, str) or (type(step) is not int and step != "state"):
                    raise ValueError("expected a scenario name and step number or 'state'")
                if key in entries:
                    issues.append(f"{path}, line {pos}: duplicate scenario and step {key}")
                    continue
                if name != current:
                    if current is not None:
                        issues.append(f"{path}: missing final state for {current}")
                    current, expected = name, 1
                if step == "state":
                    current = None
                else:
                    if (name, "state") in entries or step != expected:
                        issues.append(f"{path}, line {pos}: {name} expected step {expected}, got {step}")
                    expected = step + 1
                entries[key] = pos, raw
            except (ValueError, KeyError, TypeError) as error:
                raise ValueError(f"{path}, line {pos}: {error}") from error
    if current is not None:
        issues.append(f"{path}: missing final state for {current}")
    if not entries:
        issues.append(f"{path}: no scenarios")
    for issue in issues:
        print(issue)
    return entries, len(issues)


def show(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def changes(a, b, path="", field=""):
    if a is ABSENT or b is ABSENT:
        added = a is ABSENT
        value = b if added else a
        yield f"{path or 'step'} {'added' if added else 'removed'} {show(value)}"
        return
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(a.keys() | b.keys()):
            if k == "rows" and not path and all(isinstance(r.get(k), dict) for r in (a, b)):
                for table in sorted(a[k].keys() | b[k].keys()):
                    old, new = a[k].get(table, {}), b[k].get(table, {})
                    if not isinstance(old, dict) or not isinstance(new, dict):
                        yield from changes(a[k].get(table, ABSENT), b[k].get(table, ABSENT), table)
                        continue
                    for row in sorted(old.keys() | new.keys()):
                        yield from changes(old.get(row, ABSENT), new.get(row, ABSENT), f"{table} row {row}")
                    if not old and not new and (table in a[k]) != (table in b[k]):
                        yield f"empty {table} collection {'added' if table in b[k] else 'removed'}"
            elif k in NOUNS and isinstance(a.get(k), list) and isinstance(b.get(k), list):
                yield from changes(a[k], b[k], path, k)
            else:
                yield from changes(a.get(k, ABSENT), b.get(k, ABSENT), f"{path} {k}".strip(), k)
    elif isinstance(a, list) and isinstance(b, list):
        for i in range(max(len(a), len(b))):
            x = a[i] if i < len(a) else ABSENT
            y = b[i] if i < len(b) else ABSENT
            part = f"{path} {NOUNS.get(field,'item')} {i+1}".strip()
            if field=="fields" and isinstance(x, dict) and "name" in x:
                part += f" ({x['name']})"
            yield from changes(x, y, part)
    elif type(a) != type(b) or a != b:
        yield f"{path} changed from {show(a)} to {show(b)}"


def compare(left, right):
    (a, bad_a), (b, bad_b) = read(left), read(right)
    scenarios = set()
    steps = count = 0
    # A missing step should not mark every subsequent scenario as reordered.
    shared_a = [key for key in a if key in b]
    shared_b = [key for key in b if key in a]
    moved = {key for key, other in zip(shared_a, shared_b) if key != other}
    for key in [*a, *(k for k in b if k not in a)]:
        name, step = key
        if key not in a or key not in b:
            lines = ["step added" if key in b else "step removed"]
        else:
            ia, x = a[key]
            ib, y = b[key]
            lines = []
            if key in moved:
                lines.append(f"record moved from line {ia} to {ib}")
            if x != y:
                lines.extend(list(changes(json.loads(x), json.loads(y))) or
                             ["JSON encoding, formatting or line ending changed"])
        if lines:
            print(f"{name}  /  step {step}")
            for line in lines:
                print(f"  {line}")
            scenarios.add(name)
            steps += 1
            count += len(lines)
    print(f"{count} differences across {steps} records in {len(scenarios)} scenarios "
          f"({len(a)} vs {len(b)} records), {bad_a + bad_b} sequence errors")
    return int(bool(count or bad_a or bad_b))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: python diff.py A.jsonl B.jsonl")
    try:
        sys.exit(compare(*sys.argv[1:]))
    except (ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        sys.exit(2)
