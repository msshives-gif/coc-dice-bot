"""python tools/layers.py DIR [--json FILE] [--check [--manifest FILE] | --write-allowed]

Count imports against the order in packages.py. Explicit imports count
once per statement and target module, using the module imported, even
for a re-export. Class bodies count at import time. Hard boundaries in
imports.py include type-only imports and apply even to unknown targets.
Otherwise skip type-only edges. Discord can use all rules.
The five moments share one rank and one target package, play.

An intended path overrides a legacy folder until the move. A matching
folder supplies the package without that entry. Delete redundant entries.
An incomplete map or a path that no longer exists fails in every mode.

The engine sits below all games and admits no exceptions. Measuring alone
allows back-edges within the package order. --write-allowed records
the baseline beside this script. --check exits 1 for new or stale lines.
Line numbers are for finding imports only. Repeated top-level statements
count separately. Inside functions an existing pair covers more imports
to that same package. Review changes to the list before accepting them.
With a moved.py manifest, match remaining exceptions one for one after
declared moves. A bound name may follow the declared rename or stay as
an alias. Both endpoints must keep their packages, including inside functions.
Use the intended map or the package folder. An unknown old package or an
arbitrary new alias fails. This comparison leaves the baseline unchanged.
"""
import argparse
from collections import Counter
import json
from pathlib import Path

from imports import Index, boundary
from moved import destination, read_moves
from packages import ENGINE_ORDER, FIRST, GAMES, INTENDED, MOMENTS, ORDER, UNIVERSAL_APP

ALLOWED = Path(__file__).with_name("layers_allowed.txt")
PLAY = {"play/" + m for m in MOMENTS}


def package_for(path, *, report_redundant=False):
    for key, game in GAMES.items():
        if game != FIRST:
            if path.startswith(game.app + "/"):
                return "discord." + key
            if path.startswith(game.rules + "/"):
                return "rules." + key
    if path == "apps/__init__.py":
        return "apps"
    if path.startswith(UNIVERSAL_APP + "/"):
        return "discord.main"
    discord = path.startswith("apps/")
    if discord and not path.startswith(FIRST.app + "/"):
        raise ValueError(f"unknown app: {path}")
    if path.startswith("engine/"):
        side, valid, relative = "engine", ENGINE_ORDER, path.removeprefix("engine/")
    elif discord:
        side, valid, relative = "discord", ORDER, path.removeprefix(FIRST.app + "/")
    else:
        side, valid, relative = "rules", ORDER[:-2], path.removeprefix(FIRST.rules + "/")
    folder, _, rest = relative.partition("/")
    physical = folder if rest and folder in valid else None
    intended = INTENDED.get(path)
    if intended and intended.partition("/")[0] == physical:
        if report_redundant:
            print(f"redundant map line: {path}")
        intended = None
    package = intended or physical
    if not package or (package not in valid and (side == "engine" or package not in PLAY)):
        raise ValueError(f"missing or invalid package: {path}")
    return side + "." + package.partition("/")[0]


def package_map(paths):
    packages = {}
    errors = [f"mapped file does not exist: {p}" for p in sorted(INTENDED.keys() - paths.values())]
    for module, path in paths.items():
        try:
            packages[module] = package_for(path, report_redundant=True)
        except ValueError as exc:
            errors.append(str(exc))
    if errors:
        raise ValueError("\n".join(errors))
    return packages


def rank(package):
    side, name = package.split(".")
    if side == "engine":
        return 0, ENGINE_ORDER.index(name)
    # Only the first game has an internal order. Other games have one rank per side.
    return (2 if side == "discord" else 1), (0 if name in GAMES and name not in ORDER else ORDER.index(name))


def measure(index):
    for edge in index.edges:
        if boundary(edge):
            raise ValueError(f"{index.paths[edge.source]}:{edge.line} forbidden import: {edge.source} -> {edge.target}")
    packages = package_map(index.paths)
    top, local = [], Counter()
    for edge in index.edges:
        if edge.type_only or edge.target not in packages:
            continue
        source, target = packages[edge.source], packages[edge.target]
        if "apps" in (source, target):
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


def same_package(old, new):
    if old == new:
        return True

    def package(module):
        # A departed module may no longer have a file or a mapping.
        stem = module.replace(".", "/")
        path = stem + "/__init__.py" if stem + "/__init__.py" in INTENDED else stem + ".py"
        return package_for(path)

    try:
        return package(old) == package(new)
    except ValueError:
        return False


def moved_line(old, new, moves):
    kind, source, arrow, target, *names = old.split()
    importer = destination(source, moves)
    head = f"{kind} {importer} {arrow} "
    if not new.startswith(head) or not same_package(source, importer):
        return False
    if kind == "local":
        return new == head + target
    actual, _, bindings = new[len(head):].partition(" ")
    if not same_package(target, actual):
        return False
    remaining = Counter(bindings.split(", "))
    for pair in names:
        bound, origin = pair.rstrip(",").split("=")
        moved = destination(origin, moves)
        # Plain import pkg.sub binds pkg. Other imports name the target
        # itself or a definition that may move to another module.
        module = origin.partition("::")[0]
        expected = moved.partition("::")[0] if module == target else destination(target, moves)
        if actual != expected:
            return False
        binding = f"{bound}={moved}"
        if not remaining[binding] and bound == origin.replace("::", ".").split(".")[-1]:
            renamed = moved.replace("::", ".").split(".")[-1]
            binding = f"{renamed}={moved}"
        if not remaining[binding]:
            return False
        remaining[binding] -= 1
    return remaining.total() == 0


def reject_engine_exceptions(lines):
    for line in lines:
        fields = line.split()
        if len(fields) >= 2 and fields[1].partition(".")[0] == "engine":
            raise ValueError(f"no layer exceptions for engine: {line}")


def check(lines, allowed, moves):
    reject_engine_exceptions(allowed)
    reject_engine_exceptions(lines)
    new, stale = lines - allowed, allowed - lines
    if moves:
        for old in sorted(stale.elements()):
            for line in sorted(new):
                if new[line] and moved_line(old, line, moves):
                    print("moved:", line, "(was", old + ")")
                    new[line] -= 1
                    stale[old] -= 1
                    break
    for line in sorted(new.elements()):
        print("new:", line)
    for line in sorted(stale.elements()):
        print("stale:", line)
    return int(bool(new.total() or stale.total()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--json", type=Path)
    parser.add_argument("--manifest", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write-allowed", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.manifest and not args.check:
        parser.error("--manifest requires --check")
    try:
        result = measure(Index(args.root))
        lines = report(result)
        if args.json:
            args.json.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        if args.write_allowed:
            reject_engine_exceptions(lines)
            ALLOWED.write_text("".join(s + "\n" for s in sorted(lines.elements())), encoding="utf-8")
        if args.check:
            allowed = Counter(ALLOWED.read_text(encoding="utf-8").splitlines())
            return check(lines, allowed, read_moves(args.manifest)[0])
    except (OSError, ValueError, SyntaxError) as exc:
        print(exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
