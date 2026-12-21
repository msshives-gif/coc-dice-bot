"""python tools/layers.py DIR [--json FILE] [--check | --write-allowed]

Count imports against the order in packages.py. Explicit imports count
once per statement and target module, using the module imported, even
for a re-export. Class bodies count at import time. Skip type-only edges
as in imports.py. Discord can use all rules. The dashboard is separate.
The five moments share one rank and one target package, play.

An intended path overrides a legacy folder until the move. A matching
folder supplies the package without that entry. Delete redundant entries.
An incomplete map or a path that no longer exists fails in every mode.

Measuring alone exits 0 even with back-edges. --write-allowed records
the baseline beside this script. --check exits 1 for new or stale lines.
Line numbers are for finding imports only. Repeated top-level statements
count separately. Inside functions an existing pair covers more imports
to that same package. Review changes to the list before accepting them.
"""
import argparse
from collections import Counter
import json
from pathlib import Path

from imports import Index
from packages import INTENDED, MOMENTS, ORDER

ALLOWED = Path(__file__).with_name("layers_allowed.txt")
PLAY = {"play/" + m for m in MOMENTS}


def package_map(paths):
    packages = {}
    errors = [f"mapped file does not exist: {p}" for p in sorted(INTENDED.keys() - paths.values())]
    for module, path in paths.items():
        discord = path.startswith("apps/")
        side = "discord" if discord else "rules"
        relative = path.removeprefix("apps/discord_bot/" if discord else "cocbot/")
        folder, _, rest = relative.partition("/")
        valid = ORDER if discord else ORDER[:-2]
        if path.startswith("apps/dashboard/") or path == "apps/__init__.py":
            packages[module] = "dashboard"
            continue
        if discord and not path.startswith("apps/discord_bot/"):
            errors.append(f"unknown app: {path}")
            continue
        if folder == "catalogue":
            folder = "i18n"
        physical = folder if rest and folder in valid else None
        intended = INTENDED.get(path)
        if intended and intended.partition("/")[0] == physical:
            print(f"redundant map line: {path}")
            intended = None
        package = intended or physical
        if not package or (package not in valid and package not in PLAY):
            errors.append(f"missing or invalid package: {path}")
        else:
            packages[module] = side + "." + package.partition("/")[0]
    if errors:
        raise ValueError("\n".join(errors))
    return packages


def rank(package):
    # All rules packages sit below all Discord packages.
    side, name = package.split(".")
    return side == "discord", ORDER.index(name)


def measure(index):
    packages = package_map(index.paths)
    top, local = [], Counter()
    for edge in index.edges:
        if edge.type_only or edge.target not in packages:
            continue
        source, target = packages[edge.source], packages[edge.target]
        if "dashboard" in (source, target):
            continue
        if rank(source) >= rank(target):
            continue
        if edge.local:
            local[edge.source, target] += 1
        else:
            top.append(dict(module=edge.source, file=index.paths[edge.source], line=edge.line,
                            target=edge.target, names=edge.names))
    pairs = [dict(module=m, package=p, count=n) for (m, p), n in sorted(local.items())]
    return dict(packages=packages, counts=Counter(packages.values()), top=top, local=pairs)


def report(result):
    packages = result["packages"]
    print(len(packages), "modules")
    for name, count in sorted(result["counts"].items()):
        print(name, count)
    lines = Counter()
    totals = Counter()
    for item in result["top"]:
        module, target = item["module"], item["target"]
        names = ", ".join(f"{k}={v}" for k, v in sorted(item["names"].items()))
        line = f"top {module} -> {target} {names}"
        print(f"{item['file']}:{item['line']} {line}")
        lines[line] += 1
        totals[packages[module], packages[target], "top"] += 1
    for item in result["local"]:
        module, package = item["module"], item["package"]
        line = f"local {module} -> {package}"
        print(line, item["count"])
        lines[line] += 1
        totals[packages[module], package, "local"] += 1
    print("From -> To   top-level edges   function-level pairs")
    for a, b in sorted({(a, b) for a, b, _ in totals}):
        print(a, "->", b, totals[a, b, "top"], totals[a, b, "local"])
    print(len(result["top"]), "top-level back-edges,", len(result["local"]), "function-level pairs")
    return lines


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--json", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write-allowed", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    try:
        result = measure(Index(args.root))
        lines = report(result)
        if args.json:
            args.json.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        if args.write_allowed:
            ALLOWED.write_text("".join(s + "\n" for s in sorted(lines.elements())), encoding="utf-8")
        if args.check:
            allowed = Counter(ALLOWED.read_text(encoding="utf-8").splitlines())
            for line in sorted((lines - allowed).elements()):
                print("new:", line)
            for line in sorted((allowed - lines).elements()):
                print("stale:", line)
            return int(lines != allowed)
    except (OSError, ValueError, SyntaxError) as exc:
        print(exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
