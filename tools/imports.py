"""python tools/imports.py DIR [--json FILE]

Inventory apps, all games and engine. Without FILE the edge list goes to stdout. Each
edge groups names from one statement by target module. A package import
of a submodule goes to that submodule. Origins are module or module::name,
following repository re-exports. Importing a child from outside its package
also runs the package initializer.
Exit 1 for a top-level project cycle, 0 otherwise.

The table counts local project edges by *module* (Repeat first, then a
top-level return path, then a return path needing local imports, then Clear).
Coverage tests the actual bindings, aliases included. A local import protected
by a try catching ImportError or ModuleNotFoundError is guarded: lifting it
can make an optional dependency mandatory. Otherwise the separate verdict
considers collisions with module bindings and other prospective lifts first,
then redundancy, direct/joint cycles and liftability. See conflicts and cycle
even where more than one applies. These are candidates for inspection.
Control flow, timing, star imports, dynamic loading and external cycles need
review. Class-body imports run at definition time and have their own namespace.
Simple TYPE_CHECKING guards and conjunctions that require them are omitted
from runtime graphs. More general tests may still run.
"""
import argparse
import ast
from collections import Counter, defaultdict
from dataclasses import dataclass, asdict
import json
from pathlib import Path
import sys
import time

if __package__:
    from .packages import GAMES, RULES, game_for
else:
    from packages import GAMES, RULES, game_for

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
DEFINITIONS = (*FUNCTIONS, ast.ClassDef)
TRIES = (ast.Try, ast.TryStar) if hasattr(ast, "TryStar") else (ast.Try,)
PROJECT = tuple(sorted(("apps", "engine", *RULES)))
DISCORD_MODULES = (*(game.discord + "." for game in GAMES.values()), "engine.discord.")


def module_name(path):
    return path[:-3].replace("/", ".").removesuffix(".__init__")


def files(root, folders=PROJECT):
    paths = [p for folder in folders for p in sorted((root / folder).rglob("*.py"))]
    if not paths:
        raise ValueError(f"no Python modules under {root}")
    return {module_name(p.relative_to(root).as_posix()): p.relative_to(root).as_posix() for p in paths}


def targets(node):
    if isinstance(node, ast.Name):
        yield node.id
    elif isinstance(node, (ast.Tuple, ast.List)):
        for item in node.elts:
            yield from targets(item)
    elif isinstance(node, ast.Starred):
        yield from targets(node.value)


def defined(node):
    if isinstance(node, DEFINITIONS):
        yield node.name
    elif isinstance(node, ast.Assign):
        for target in node.targets:
            yield from targets(target)
    elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.For, ast.AsyncFor, ast.NamedExpr)):
        yield from targets(node.target)
    elif isinstance(node, (ast.With, ast.AsyncWith)):
        for item in node.items:
            yield from targets(item.optional_vars)


@dataclass
class Edge:
    source: str
    target: str
    line: int
    scope: str
    local: bool
    names: dict
    type_only: bool = False
    guarded: bool = False


def catches_import_error(node):
    if not isinstance(node, TRIES):
        return False

    def matches(exc):
        if isinstance(exc, ast.Tuple):
            return any(map(matches, exc.elts))
        return exc is not None and ast.unparse(exc) in (
            "ImportError", "ModuleNotFoundError", "builtins.ImportError", "builtins.ModuleNotFoundError")

    return any(matches(h.type) for h in node.handlers)


def type_aliases(tree):
    return {"TYPE_CHECKING"} | {
        a.asname for n in ast.walk(tree)
        if isinstance(n, ast.ImportFrom) and n.module == "typing" and not n.level
        for a in n.names if a.name == "TYPE_CHECKING" and a.asname}


def type_test(test, aliases):
    return any(isinstance(n, ast.Name) and n.id in aliases or
               isinstance(n, ast.Attribute) and n.attr == "TYPE_CHECKING" for n in ast.walk(test))


def type_only_test(test, aliases):
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
        return any(type_only_test(value, aliases) for value in test.values)
    return (isinstance(test, ast.Name) and test.id in aliases or
            isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING")


def late_import(tree, owner, binding):
    """Could initialization call this function before the import?

    Plain function bodies don't run on definition. Treat other intervening
    statements (including a containing class) conservatively.
    """
    for stmt in tree.body:
        if stmt is binding:
            return False
        if stmt.end_lineno < owner.lineno:
            continue
        if stmt is owner and isinstance(stmt, FUNCTIONS) and not stmt.decorator_list:
            continue
        if isinstance(stmt, FUNCTIONS) and not (
                stmt.decorator_list or stmt.args.defaults or any(stmt.args.kw_defaults)
                or stmt.returns or any(a.annotation for a in ast.iter_child_nodes(stmt.args)
                                       if isinstance(a, ast.arg))):
            continue
        return True
    return True


def edges(node, source, paths, scope="", local=False):
    grouped = defaultdict(dict)
    if isinstance(node, ast.Import):
        for alias in node.names:
            bound = alias.asname or alias.name.split(".")[0]
            grouped[alias.name][bound] = alias.name if alias.asname else bound
    else:
        base = node.module or ""
        if node.level:
            parts = source.split(".")
            if not paths[source].endswith("/__init__.py"):
                parts.pop()
            base = ".".join(parts[:len(parts) + 1 - node.level] + ([base] if base else []))
        for alias in node.names:
            sub = f"{base}.{alias.name}"
            bound = alias.asname or alias.name
            if sub in paths:
                grouped[sub][bound] = sub
            else:
                grouped[base][bound] = f"{base}::{alias.name}"
    for target, names in grouped.items():
        yield Edge(source, target, node.lineno, scope, local, names)


class Index:
    def __init__(self, root, folders=PROJECT, include=None, *, paths=None):
        self.paths = files(root, folders) if paths is None else paths
        self.trees = {}
        self.bindings = defaultdict(dict)
        self.edges = []
        self.defs = defaultdict(set)
        self.type_aliases = {}
        for source, path in self.paths.items():
            text = (root / path).read_bytes()
            if include and not include(text):
                continue
            tree = ast.parse(text, path)
            self.trees[source] = tree
            self.scan(tree, source)

    def scan(self, parent, source, scope="", local=False, type_only=False, guarded=False):
        if isinstance(parent, ast.Module):
            self.type_aliases[source] = type_aliases(parent)
        protected = catches_import_error(parent)
        type_guard = isinstance(parent, ast.If) and type_only_test(parent.test, self.type_aliases[source])
        for node in ast.iter_child_nodes(parent):
            checked = type_only or (type_guard and node in parent.body)
            optional = guarded or (protected and (node in parent.body or node in parent.handlers))
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for edge in edges(node, source, self.paths, scope, local):
                    edge.type_only = checked
                    edge.guarded = optional
                    self.edges.append(edge)
                    if not checked and not scope and edge.target != "__future__":
                        self.bindings[source].update(edge.names)
            elif isinstance(node, ast.stmt):
                if not scope:
                    for name in defined(node):
                        self.bindings[source][name] = f"{source}::{name}"
                        self.defs[source].add(name)
                if isinstance(node, DEFINITIONS):
                    self.scan(node, source, (scope + "." + node.name).lstrip("."),
                              local or isinstance(node, FUNCTIONS), checked, optional and isinstance(node, ast.ClassDef))
                else:
                    self.scan(node, source, scope, local, checked, optional)
            elif isinstance(node, (ast.ExceptHandler, ast.match_case)):
                self.scan(node, source, scope, local, checked, optional)

    def resolve(self, origin):
        seen = set()
        while "::" in origin and origin not in seen:
            seen.add(origin)
            mod, name = origin.split("::", 1)
            origin = self.bindings.get(mod, {}).get(name, origin)
        return origin


def reachable(graph):
    result = {}
    for source, adjacent in graph.items():
        todo = list(adjacent)
        seen = set()
        while todo:
            node = todo.pop()
            if node not in seen:
                seen.add(node)
                todo.extend(graph[node] - seen)
        result[source] = seen
    return result


def cycles(reach):
    seen = set()
    for source, targets_ in reach.items():
        if source in targets_ and source not in seen:
            group = sorted(t for t in targets_ if source in reach[t])
            seen.update(group)
            yield group


def boundary(edge):
    """Hard boundaries include local, type-only and unresolved imports.

    Admit external libraries explicitly so a new game's package is off limits
    even before it appears in the project inventory.
    """
    source = edge.source.partition(".")[0]
    target = edge.target.partition(".")[0]
    discord = target == "discord" or edge.target == "engine.discord" or edge.target.startswith("engine.discord.")
    if source == "apps":
        owner = game_for(edge.source)
        if target in RULES or target == "apps":
            return game_for(edge.target) != owner
    if source in RULES:
        return target == "apps" or discord or (target in RULES and target != source)
    if source == "engine":
        if discord:
            return not (edge.source == "engine.discord" or edge.source.startswith("engine.discord."))
        if edge.source == "engine.config" and edge.target == "dotenv":
            return False  # Optional settings-file reader.
        if edge.source == "engine.forms.worker" and target == "pypdf":
            return False  # Only the isolated interpreter parses forms.
        return target != "engine" and target not in sys.stdlib_module_names
    return False


def dependencies(source, target, paths):
    yield target
    while "." in target:
        target = target.rpartition(".")[0]
        if source == target or source.startswith(target + "."):
            break  # already initializing or initialized when source runs
        if target in paths:
            yield target


def graph(index, *, local=False):
    result = {m: set() for m in index.paths}
    for e in index.edges:
        if not e.type_only and (local or not e.local) and e.target in result:
            result[e.source].update(dependencies(e.source, e.target, index.paths))
    return result


def analyse(index):
    top, full = graph(index), graph(index, local=True)
    candidates = defaultdict(set)
    for e in index.edges:
        if not e.scope or e.local:
            for key, origin in e.names.items():
                candidates[e.source, key].add(index.resolve(origin))
    direct, all_paths = reachable(top), reachable(full)
    table, repeats, verdicts = defaultdict(Counter), Counter(), Counter()
    rows = []
    for e in index.edges:
        row = asdict(e)
        rows.append(row)
        row["origins"] = origins = {k: index.resolve(v) for k, v in e.names.items()}
        if not e.local:
            continue
        src, dst = e.source, e.target
        same = [k for k, v in origins.items() if k in index.bindings[src]
                and index.resolve(index.bindings[src][k]) == v]
        conflicts = sorted(k for k in origins if k in index.defs[src]
                           or len(candidates[src, k]) > 1 or k == "*")
        coverage = "all" if len(same) == len(origins) else "some" if same else "none"
        deps = set(dependencies(src, dst, index.paths))
        cycle = ("direct" if src in deps or any(src in direct.get(d, ()) for d in deps) else
                 "joint" if any(src in all_paths.get(d, ()) for d in deps) else None)
        verdict = ("guarded" if e.guarded else "conflict" if conflicts else "redundant" if coverage == "all"
                   else cycle or "liftable")
        row.update(coverage=coverage, conflicts=conflicts, cycle=cycle, verdict=verdict)
        verdicts[verdict] += 1
        if not e.type_only and dst in full:
            kind = "repeat" if dst in top[src] else cycle or "clear"
            table[src.split(".")[0] + " -> " + dst.split(".")[0]][kind] += 1
            if kind == "repeat":
                repeats[coverage] += 1
    return dict(modules=sorted(full), edges=rows, top_cycles=list(cycles(direct)),
                full_cycles=list(cycles(all_paths)), table=table, repeats=repeats, verdicts=verdicts,
                boundary=[asdict(e) for e in index.edges if boundary(e)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    start = time.perf_counter()
    result = analyse(Index(args.root))
    if args.json:
        args.json.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    else:
        for row in result["edges"]:
            print(row)
    print(len(result["modules"]), "modules")
    print("                  Direct Joint Repeat Clear Total")
    total = sum(result["table"].values(), Counter())
    for label, counts in sorted(result["table"].items()) + [("Total", total)]:
        print(f"{label:17}", *(f"{counts[k]:5}" for k in ("direct", "joint", "repeat", "clear")),
              f"{counts.total():5}")
    print("Repeat coverage", dict(result["repeats"]), "All local imports", dict(result["verdicts"]))
    for key in ("top_cycles", "full_cycles"):
        print(key, [len(c) for c in result[key]] if args.json else result[key])
    for edge in result["boundary"]:
        print(edge)
    print(f"{time.perf_counter() - start:.2f}s")
    return int(bool(result["top_cycles"]))


if __name__ == "__main__":
    raise SystemExit(main())
