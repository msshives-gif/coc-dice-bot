"""python tools/lift_imports.py DIR [--apply] [--json FILE]

Plan local import removals under apps and cocbot. Counts are name sites,
so a split line has both a removed and a kept entry. "Lifted" needs a
new module binding (possibly shared by many sites), "redundant" already
has one. The JSON includes the original statement and every refusal.

Move a local name as a whole within its function. Keep imports needed for
restart references, comments that would lose their import or suites that
would be empty. An existing module import must precede possible calls.
Re-index in memory until no local names move. Preserve line endings and
existing import order. No application code runs.

Check the result with moved.py. The tools share module resolution, the
import graph, guard and ordering helpers and the interpretation of patches.
Check reported writes by hand. Run tools/cold_start.py after every lift
and the replay before landing.

Not checked
    A conditional import might not run before use. A fallback can change.
    A package attribute can hide a physical submodule.
    A star import can overwrite a binding.
    The checker omits class-body imports from its function inventory.
    A nested nonlocal can lose its enclosing binding. The checker only parses the code.
    Two aliases bound to one name in a statement can collapse in the graph.
    Repeated definitions with the same qualified name can share a checker entry.
    Metaclasses can register classes at creation.
    __init_subclass__ can register subclasses or wrap their methods.
    A local callable can have the spelling of an allowed constructor.
    Imported aliases can hide environment lookups.
    The else arm of a main guard can run at import time.
    A project import can require an optional package indirectly.
    A conditional dependency may appear reachable without ever loading.
    Reachability does not establish initialization order or safe start-up.
    Reflection, dynamic imports and indirect writes can escape both tools.
    A moved comment can lose context even when it stays on the same import.
    Existing top-level imports can already hold stale copies of patched values.
    Eager imports can add start-up work. The effect allowlist is repository-specific.
"""
import argparse
import ast
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

from bindings import attribute_writes, report_unresolved
from imports import (DEFINITIONS, FUNCTIONS, TRIES, Index, analyse, defined, edges,
                     late_import, reachable, type_test)

IMPORTS = (ast.Import, ast.ImportFrom)
PROJECT = {"apps", "cocbot"}


class Initialization(ast.NodeVisitor):
    """Calls reviewed as constructing local data, not registering or doing I/O."""
    ordinary = set("""
        dataclass field staticmethod classmethod property contextmanager contextlib.contextmanager wraps copying
        lru_cache functools.lru_cache re.compile re.escape logging.getLogger json.dumps
        dict.fromkeys chr tuple set object range frozenset enumerate dataclasses.fields
        ContextVar contextvars.ContextVar WeakValueDictionary Context Path
        app_commands.Choice discord.Color.dark_grey discord.Color.dark_purple
        discord.Color.dark_teal discord.Color.light_grey
        Band CampaignRules CheckRules CreationRules Method Policy replace
        render repo_root standalone_profile _step LABELS.update
    """.split())

    def __init__(self, tree):
        self.effects = set()
        self.visit(tree)

    def visit_If(self, node):
        if ast.unparse(node.test) not in ("__name__ == '__main__'", "TYPE_CHECKING", "typing.TYPE_CHECKING"):
            self.generic_visit(node)

    def visit_FunctionDef(self, node):
        self.decorators(node)
        for expr in [*node.args.defaults, *node.args.kw_defaults, node.returns]:
            if expr:
                self.visit(expr)
        for arg in ast.iter_child_nodes(node.args):
            if isinstance(arg, ast.arg) and arg.annotation:
                self.visit(arg.annotation)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Lambda(self, node):
        self.visit(node.args)

    def visit_ClassDef(self, node):
        self.decorators(node)
        self.generic_visit(node)

    def decorators(self, node):
        for expr in node.decorator_list:
            name = ast.unparse(expr.func if isinstance(expr, ast.Call) else expr)
            if name not in self.ordinary:
                self.effects.add("@" + name)
            self.visit(expr)

    def visit_Call(self, node):
        name = ast.unparse(node.func)
        if name not in self.ordinary and not name.endswith(
                (".values", ".items", ".upper", ".lower", ".split", "(__file__).resolve")):
            self.effects.add(name)
        self.generic_visit(node)

    def visit_Attribute(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)) or node.attr == "environ":
            self.effects.add(ast.unparse(node))
        self.generic_visit(node)

    def visit_Subscript(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)) and ast.unparse(node.value) != "DESCRIBE":
            self.effects.add(ast.unparse(node.value))
        self.generic_visit(node)


def timing(index):
    effects = {}
    graph = {m: set() for m in index.paths}
    for mod, tree in index.trees.items():
        found = Initialization(tree).effects
        if found:
            effects[mod] = sorted(found)
    for e in index.edges:
        if not e.local and not e.type_only and e.target in graph:
            graph[e.source].add(e.target)
    # Importing a child also executes package initializers.
    for mod in graph:
        parent = mod.rpartition(".")[0]
        if parent in graph:
            graph[mod].add(parent)
    reached = reachable(graph)
    earlier = {mod: ({mod} | deps) & effects.keys() for mod, deps in reached.items()}
    return effects, earlier


def imported(stmt, alias, mod, index):
    single = ast.Import([alias]) if isinstance(stmt, ast.Import) else ast.ImportFrom(stmt.module, [alias], stmt.level)
    edge = next(edges(ast.copy_location(single, stmt), mod, index.paths))
    (name, origin), = edge.names.items()
    return name, origin, edge.target


class Scope(ast.NodeVisitor):
    """Non-import bindings, import origins and declarations in one lexical scope."""
    def __init__(self, index, mod, owner):
        self.index, self.mod = index, mod
        self.writes = Counter()
        self.imports = defaultdict(list)
        self.direct = set()
        self.top_imports = {}
        if isinstance(owner, FUNCTIONS):
            self.visit(owner.args)
            self.writes.update(p.name for p in owner.type_params)
        for stmt in owner.body:
            if isinstance(stmt, IMPORTS):
                for alias in stmt.names:
                    name = imported(stmt, alias, mod, index)[0]
                    self.direct.add(name)
                    self.top_imports[name] = stmt
            elif isinstance(stmt, (*DEFINITIONS, ast.Assign, ast.AnnAssign)):
                if not isinstance(stmt, ast.AnnAssign) or stmt.value is not None:
                    self.direct.update(defined(stmt))
            self.visit(stmt)

    def visit_Name(self, node):
        if not isinstance(node.ctx, ast.Load):
            self.writes[node.id] += 1

    def visit_arg(self, node):
        self.writes[node.arg] += 1

    def visit_FunctionDef(self, node):
        self.writes[node.name] += 1
        annotations = [a.annotation for a in ast.iter_child_nodes(node.args) if isinstance(a, ast.arg)]
        for expr in (*node.decorator_list, *node.args.defaults, *node.args.kw_defaults,
                     *annotations, node.returns):
            if expr:
                self.visit(expr)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node):
        self.writes[node.name] += 1
        for expr in (*node.decorator_list, *node.bases, *node.keywords):
            self.visit(expr)

    def visit_Lambda(self, node):
        for expr in (*node.args.defaults, *node.args.kw_defaults):
            if expr:
                self.visit(expr)

    def visit_Global(self, node):
        self.writes.update(node.names)

    visit_Nonlocal = visit_Global

    def visit_ExceptHandler(self, node):
        if node.name:
            self.writes[node.name] += 1
        self.generic_visit(node)

    visit_MatchAs = visit_MatchStar = visit_ExceptHandler

    def visit_MatchMapping(self, node):
        if node.rest:
            self.writes[node.rest] += 1
        self.generic_visit(node)

    def visit_Import(self, node):
        for alias in node.names:
            name, origin, _ = imported(node, alias, self.mod, self.index)
            self.imports[name].append(origin)

    visit_ImportFrom = visit_Import


def sites(parent, aliases, stack=(), blocked=""):
    for child in ast.iter_child_nodes(parent):
        guard = blocked
        if isinstance(parent, TRIES):
            guard = "try"
        if isinstance(parent, ast.If) and child in parent.body and type_test(parent.test, aliases):
            guard = "TYPE_CHECKING"
        if isinstance(child, IMPORTS):
            if stack or guard == "TYPE_CHECKING":
                reason = "class body" if stack and isinstance(stack[-1], ast.ClassDef) else guard
                yield child, stack, reason
        elif isinstance(child, DEFINITIONS):
            yield from sites(child, aliases, (*stack, child), guard)
        elif isinstance(child, (ast.stmt, ast.match_case, ast.ExceptHandler)):
            yield from sites(child, aliases, stack, guard)


class Plan:
    def __init__(self, root, index, unresolved):
        self.index = index
        self.effects, self.earlier = timing(index)
        self.patches = attribute_writes(root, index, unresolved)
        self.module = {m: Scope(index, m, t) for m, t in index.trees.items()}
        self.globals = {m: {name for n in ast.walk(t) if isinstance(n, ast.Global) for name in n.names}
                        for m, t in index.trees.items()}
        self.nonlocals = {m: {name for n in ast.walk(t) if isinstance(n, ast.Nonlocal) for name in n.names}
                          for m, t in index.trees.items()}
        self.rows = {(e["source"], e["line"], e["target"]): e for e in analyse(index)["edges"]}
        # cold_start.resolve_views inspects *all* top-level imports here.
        self.restart = {v for e in index.edges if e.source in (
                            "apps.discord_bot.recovery.dead_buttons", "apps.discord_bot.recovery.roll_question_recovery")
                        or (e.source == "apps.discord_bot.recovery.question_recovery" and
                            (not e.scope or e.scope.split(".")[0] == "rebuild")) for v in e.names.values()}

    def unstable(self, origin):
        seen = set()
        while "::" in origin:
            mod, name = origin.split("::")
            if origin in self.patches:
                return "write or patch", origin + " " + ", ".join(self.patches[origin])
            if mod not in self.module:
                break
            scope = self.module[mod]
            if name in self.globals[mod]:
                return "global write", origin
            if (origin in seen or name not in scope.direct or
                    scope.writes[name] + len(scope.imports.get(name, ())) != 1):
                return "unstable origin", origin
            seen.add(origin)
            if name not in scope.imports:
                break
            origin = scope.imports[name][0]

    def decide(self, mod, stmt, alias, stack, guard, scopes):
        name, origin, target = imported(stmt, alias, mod, self.index)
        edge = self.rows[mod, stmt.lineno, target]
        resolved = self.index.resolve(origin)
        scope = self.module[mod]
        reasons = {}

        def keep(reason, detail=""):
            reasons[reason] = detail

        if guard:
            keep(guard)
        if name in edge.get("conflicts", []):
            keep("conflict")
        same = name in scope.imports and all(self.index.resolve(v) == resolved for v in scope.imports[name])
        if edge.get("cycle") and edge["verdict"] != "redundant":
            keep(edge["cycle"])
        if target.partition(".")[0] not in PROJECT | sys.stdlib_module_names | {"discord"}:
            keep("third party", target)
        if target in self.effects:
            keep("side effect", target)
        elif extra := self.earlier.get(target, set()) - self.earlier[mod]:
            keep("earlier side effect", ", ".join(sorted(extra)))
        if mod == "apps.discord_bot.recovery.question_recovery" and origin not in self.restart:
            keep("restart inventory", origin)
        if problem := self.unstable(origin):
            keep(*problem)
        if same and (problem := self.unstable(scope.imports[name][0])):
            keep(*problem)
        if same and stack and name in scope.top_imports and late_import(
                self.index.trees[mod], stack[0], scope.top_imports[name]):
            keep("late module import", name)
        if name in self.nonlocals[mod]:
            keep("nonlocal reference", name)
        if isinstance(stmt, ast.Import) and not alias.asname and "." in target:
            # 'import pkg.a' and 'import pkg.b' both bind pkg. One does
            # not guarantee that the other's submodule was initialized.
            if any(e.source == mod and name in e.names and e.target != target
                   for e in self.index.edges):
                keep("different submodules", target)
        if name in scope.writes or name in self.globals[mod] or (
                name in scope.imports and (not same or name not in scope.direct or len(scope.imports[name]) != 1)):
            keep("module binding", name)
        if mod + "::" + name in self.patches:
            keep("patched destination", name)
        for owner in stack:
            if any(p.name == name for p in owner.type_params):
                keep("type parameter", owner.name)
            if isinstance(owner, FUNCTIONS):
                local = scopes[owner]
                if name in local.writes or any(self.index.resolve(v) != resolved for v in local.imports.get(name, ())):
                    keep("local binding", owner.name)
        return dict(name=name, origin=origin, resolved=resolved, target=target, verdict=edge.get("verdict"),
                    decision="kept" if reasons else "redundant" if same else "lifted",
                    reason=next(iter(reasons), "already imported" if same else "safe"), reasons=reasons)


def refuse(items, reason):
    for item in items:
        if item["decision"] != "kept":
            item.update(decision="kept", reason=reason)
            item["reasons"][reason] = ""


def keep_groups(candidates, groups):
    """A refusal can strand a comment, which can in turn strand another name."""
    seen = set()
    for items, comment in candidates.values():
        fresh = {i["name"] for i in items if i["decision"] == "lifted"} - seen
        if comment and not fresh:
            refuse(items, "duplicate comment")
        seen.update(fresh)
    while True:
        for items in groups.values():
            if any(i["decision"] == "kept" for i in items):
                refuse(items, "remaining local import")
        split = [items for items, comment in candidates.values() if comment
                 and any(i["decision"] == "kept" for i in items)
                 and any(i["decision"] != "kept" for i in items)]
        if not split:
            return
        for items in split:
            refuse(items, "split comment")


def prefix(stmt):
    return "import " if isinstance(stmt, ast.Import) else "from " + "." * stmt.level + (stmt.module or "") + " import "


def format_from(head, names, width, indent=""):
    line = indent + head + ", ".join(name for name, comment in names)
    if not any(c for _, c in names[:-1]) and len(line + names[-1][1]) <= width:
        return [line + names[-1][1]]
    start = indent + head + "("
    pad = " " * len(start)
    out = []
    line = start
    for i, (name, comment) in enumerate(names):
        token = name + ("," if i + 1 < len(names) else ")") + comment
        if line.strip() and line != start and len(line) + 1 + len(token) > width:
            out.append(line)
            line = pad
        if line == start and len(line + token) > width:
            out.append(line)
            pad = line = indent + "    "
        line += ("" if line in (start, pad) else " ") + token
        if comment and i + 1 < len(names):
            out.append(line)
            line = pad
    out.append(line)
    return out


def category(module):
    root = module.partition(".")[0]
    if root in sys.stdlib_module_names:
        return 0
    if root in PROJECT or not root:
        return 2
    return 1


def vertical(segment):
    return len(segment) > 1 and segment[0].endswith("(") and segment[-1].strip() == ")"


def extend_from(head, node, segment, names, width):
    if vertical(segment):
        indent = segment[1][:len(segment[1]) - len(segment[1].lstrip())]
        old = segment[:-1]
        if not old[-1].split("#")[0].rstrip().endswith(","):
            value, marker, note = old[-1].partition("#")
            old[-1] = value.rstrip() + "," + value[len(value.rstrip()):] + marker + note
        return old + [indent + n + "," + c for n, c in names] + [segment[-1]]
    initial = [(ast.unparse(a), "") for a in node.names]
    if len(segment) > 1:
        # Keep earlier continuation lines intact. Only extend the last.
        last = segment[-1].rstrip()
        if last.endswith(")") and last.strip() != ")" and not any(c for _, c in names):
            line = last[:-1].rstrip().removesuffix(",")
            lines = segment[:-1]
            for name, _ in names:
                if len(line) + len(name) + 3 > width:
                    lines.append(line + ",")
                    line = " " * (len(last) - len(last.lstrip())) + name
                else:
                    line += ", " + name
            return lines + [line + ")"]
    return format_from(head, initial + names, width)


def rewrite(plan, mod, raw, report):
    tree = plan.index.trees[mod]
    newline = "\r\n" if b"\r\n" in raw else "\n"
    encoding = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
    source = raw.decode(encoding)
    lines = source.splitlines()
    width = max(88, min(120, max(map(len, lines), default=0)))
    scopes = {n: Scope(plan.index, mod, n) for n in ast.walk(tree) if isinstance(n, FUNCTIONS)}
    block = []
    first = int(ast.get_docstring(tree, clean=False) is not None)
    for stmt in tree.body[first:]:
        if not isinstance(stmt, IMPORTS):
            break
        block.append(stmt)
    existing = {prefix(n): n for n in block if isinstance(n, ast.ImportFrom)}
    candidates = {}
    groups = defaultdict(list)
    for stmt, stack, guard in sorted(sites(tree, plan.index.type_aliases[mod]), key=lambda x: x[0].lineno):
        items = [plan.decide(mod, stmt, a, stack, guard, scopes) for a in stmt.names]
        segment = lines[stmt.lineno - 1:stmt.end_lineno]
        tail = segment[-1].encode()[stmt.end_col_offset:].decode()
        if (segment[0][:stmt.col_offset].strip() or (tail.strip() and not tail.lstrip().startswith("#"))
                or any("#" in s for s in segment[:-1])):
            refuse(items, "shared line or comment")
        if tail.strip() and any(i["decision"] == "kept" for i in items):
            refuse(items, "split comment")
        for item in items:
            if stack and isinstance(stack[-1], FUNCTIONS):
                groups[stack[-1], item["name"]].append(item)
            item.update(file=plan.index.paths[mod], function=".".join(n.name for n in stack),
                        line=stmt.lineno, statement="\n".join(segment).lstrip())
            top = existing.get(prefix(stmt))
            old = lines[top.lineno - 1:top.end_lineno] if top else []
            if old and not vertical(old) and any("#" in s or ";" in s for s in old):
                if item["decision"] == "lifted":
                    refuse([item], "existing comment")
        report.extend(items)
        candidates[stmt] = (items, tail.rstrip())

    # Never remove the last statement of any suite, even an if or else arm.
    for node in ast.walk(tree):
        for _, body in ast.iter_fields(node):
            if isinstance(body, list) and body and all(s in candidates for s in body):
                if all(i["decision"] != "kept" for s in body for i in candidates[s][0]):
                    refuse(candidates[body[-1]][0], "empty suite")

    keep_groups(candidates, groups)
    changes = {}
    additions = defaultdict(list)
    seen = set()
    for stmt, (items, comment) in candidates.items():
        up = [(a, i) for a, i in zip(stmt.names, items) if i["decision"] != "kept"]
        if not up:
            continue
        fresh = [(a, i) for a, i in up if i["decision"] == "lifted" and i["name"] not in seen]
        for a, i in fresh:
            seen.add(i["name"])
            note = comment if a is fresh[-1][0] else ""
            head = prefix(stmt)
            if isinstance(stmt, ast.Import):
                head += ast.unparse(a)
            additions[head].append((ast.unparse(a), note, i["target"]))
        left = [(ast.unparse(a), "") for a, i in zip(stmt.names, items) if i["decision"] == "kept"]
        start, end = stmt.lineno - 1, stmt.end_lineno
        replacement = []
        if left:
            indent = lines[start][:stmt.col_offset]
            if isinstance(stmt, ast.Import):
                replacement = [indent + "import " + ", ".join(n for n, _ in left)]
            else:
                replacement = format_from(prefix(stmt), left, width, indent)
        elif end < len(lines) and not lines[end].strip():
            end += 1
        changes[start] = end, replacement
    if not changes:
        return raw

    insert = defaultdict(list)
    groups = defaultdict(list)
    for node in block:
        module = node.module if isinstance(node, ast.ImportFrom) else node.names[0].name
        if module != "__future__":
            groups[category(module or "")].append(node)
    anchor = block[-1].end_lineno if block else tree.body[0].end_lineno if first else min(
        [tree.body[0].lineno] + [d.lineno for d in getattr(tree.body[0], "decorator_list", [])]) - 1
    for head, new in additions.items():
        names = [(n, c) for n, c, _ in new]
        if head in existing:
            node = existing[head]
            segment = lines[node.lineno - 1:node.end_lineno]
            changes[node.lineno - 1] = node.end_lineno, extend_from(head, node, segment, names, width)
        else:
            kind = category(new[0][2])
            peers = groups.get(kind, [])
            if head.startswith("import "):
                peers = [n for n in peers if isinstance(n, ast.Import)] or peers
            at = peers[-1].end_lineno if peers else anchor
            insert[at, kind].extend([head + names[0][1]] if head.startswith("import ")
                                    else format_from(head, names, width))
    output = []
    pos = 0
    while pos < len(lines):
        for kind in range(3):
            if (pos, kind) in insert:
                if kind not in groups and output and output[-1].strip():
                    output.append("")
                output.extend(insert[pos, kind])
        if pos == anchor and not block and additions and lines[pos].strip():
            output.append("")
        if pos in changes:
            pos, replacement = changes[pos]
            output.extend(replacement)
        else:
            output.append(lines[pos])
            pos += 1
    result = newline.join(output) + (newline if source.endswith("\n") else "")
    compile(result, plan.index.paths[mod], "exec")
    return result.encode(encoding)


def fixed_point(root):
    index = Index(root)
    originals = {mod: (root / path).read_bytes() for mod, path in index.paths.items()}
    pending = originals.copy()
    report = []
    unresolved = set()
    while True:
        plan = Plan(root, index, unresolved)
        current = []
        changed = []
        for mod, path in index.paths.items():
            result = rewrite(plan, mod, pending[mod], current)
            if result != pending[mod]:
                pending[mod] = result
                changed.append(mod)
        if not report:
            report = current
        else:
            # Retained names stay in source order, even across a split.
            remaining = [i for i in report if i["decision"] == "kept"]
            for old, item in zip(remaining, current, strict=True):
                if any(old[k] != item[k] for k in ("file", "function", "name", "origin")):
                    raise ValueError(f"unexpected import change in {old['file']}:{old['line']}")
                if item["decision"] != "kept":
                    old.update({k: item[k] for k in ("decision", "reason", "reasons")})
        if not changed:
            break
        for mod in changed:
            index.trees[mod] = ast.parse(pending[mod], index.paths[mod])
        index.bindings.clear()
        index.edges.clear()
        index.defs.clear()
        for mod, tree in index.trees.items():
            index.scan(tree, mod)
    updates = {root / index.paths[m]: data for m, data in pending.items() if data != originals[m]}
    report_unresolved(unresolved)
    return plan.effects, report, updates


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    effects, report, updates = fixed_point(args.root)
    if args.apply:
        for file, result in updates.items():
            file.write_bytes(result)
    if args.json:
        args.json.write_text(json.dumps(dict(effects=effects, names=report), indent=2,
                                        ensure_ascii=False) + "\n", encoding="utf8")
    totals = Counter(i["decision"] for i in report)
    for key in ("lifted", "redundant", "kept"):
        print(f"{key:28} {totals[key]:5}")
    for reason, count in Counter(i["reason"] for i in report if i["decision"] == "kept").most_common():
        print(f"  {reason:26} {count:5}")
    print(f"{len(updates)} files", "changed" if args.apply else "would change")


if __name__ == "__main__":
    main()
