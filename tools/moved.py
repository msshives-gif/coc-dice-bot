"""python tools/moved.py BEFORE AFTER [MANIFEST] [--json FILE]

Check Python under apps, cocbot, engine and scripts without importing it. Use relative
paths, one declaration per line (# comments). For example:

    cocbot/a.py::check -> cocbot/b.py::judge
    cocbot/a.py::A.check -> cocbot/b.py::B.check
    apps/a.py -> apps/b.py
    cocbot/data.py::ROOT -> cocbot/io/data.py::ROOT path-checked
    + cocbot/b.py::log
    - cocbot/a.py::obsolete
    ~ cocbot/a.py::module docstring
    ~ cocbot/a.py::Outer.method docstring

Whole-module moves may create empty package initializers on the new path
and retire empty or docstring-only initializers of vacated packages.
Review each printed string change. A whole-module declaration can rename
a dotted module name in a string constant, including an unchanged dotted
attribute suffix. It does not permit changes to prose or docstrings.
Only spelling is checked, so inspect coincidental matches such as IDs, keys, logger names and f-string fragments.
Members follow their class, definitions follow their module. A more specific
line takes precedence. A member declaration moves a definition in a class
body. Its callers must still resolve to that definition after a transfer
between owners. Unresolved calls on unrelated receivers with the same
method name are reported too and must be read by hand.
A renamed instance attribute cannot be declared.
The empty manifest permits no moves. Compare complete
ASTs except imports, source positions and references renamed by declared
moves. Preserve the order of statements left in each scope. Imports are
reported separately, including unexplained ones for review. Import edits
alone are permitted if bindings still agree. Exit 0 for a match, 1 for
differences, 2 for bad inputs.

A lifted import removes a name from a function, including a redundant
import or part of a statement. Require the same stable origin at module
level and no other binding in the function or enclosing functions. The
summary counts name sites per file. --json saves all accepted lifts.
Compare local imports by function and bound name. A declared move can
change the source without lifting the name. Allow regrouping and changes
of line within a suite. The import must still come before every use.
Reject partial removals, using statement positions
to identify missing copies where possible. Reject lifts out of try and
type guards. For a declared move, a try catching only project exceptions
does not guard an import from a module already loaded at the top in both
trees through another moved binding. Each such lift lists its handlers on
screen and in the JSON guard field. Reject direct third-party lifts outside Discord,
late module bindings and new top-level cycles including package imports.

This checker examines both trees without using the lifter's decisions.
They share module resolution, the import graph, guard and ordering helpers
and the reading of patches. Check indirect writes by hand. Neither proves
safe start-up order or availability of indirect optional dependencies.
Run tools/cold_start.py after every lift.

Check AFTER's project imports (even unused and local ones) and module
attribute uses against module bindings and submodules.
Each literal __all__ entry must also resolve in AFTER.

When a definition enters M, Alias.name may become name if Alias denotes M
and the bare load resolves to M's own module definition without shadowing.
Type parameters shadow names in generic functions and classes.
Outside a function body (including defaults, decorators and annotations
at definition time), the bare name must be bound only once.
No such rewrite for game launchers or scripts/ because __main__
and the imported module can have separate globals.
The reverse applies on leaving M. Each rewrite is listed. A top-level move
may drop its source name from an existing literal list or tuple __all__
and add its destination name to another. A declared removal (-) may drop
just its own entry too. Other entries keep their order and must resolve.
The existing exception for a class renamed in place still applies.

+ and - declare a genuinely new or gone top-level definition or single-name
assignment. A - and + sharing a name fail unless both end in distinct.
Read the full source printed for each. They do not authorize
other binding changes. A moved body may use a declared new module logger
initialized identically with logging.getLogger(__name__) in both modules.
These uses are listed because the logger name changes.

~ names the BEFORE module (use ::module) or a unique dotted definition,
including nested functions. It prints both texts and permits only a changed,
added or removed docstring. Unchanged text fails. All other syntax and
binding checks still apply. Discord .command and app_commands.context_menu
callbacks cannot use ~ because their docstrings supply command descriptions.

Moving a use of __file__ across directories requires path-checked on the
applicable line. It asserts the mover adjusted and verified the path. Only
the directory traversal is exempt from syntax comparison, not the rest of
the statement. A new destination module may add a leading docstring.

Checks lexical loads, global writes, imports in ImportError branches and
self/cls lookups and super() bases when moving a member between classes.
Review the list of possible decorator registrations at start-up. Plain
decorators are staticmethod, classmethod, property, dataclass, wraps,
contextmanager, lru_cache and the requests.copying context manager.
This assumes ordinary static bindings. Review conditional or repeated binds,
class namespaces, runtime attributes, star imports, strings, initialization
order and side effects. A potential shadow with a still-active local import
is advisory. Run the replay and cold-start checks too.
"""
import argparse
import ast
from collections import Counter, defaultdict
from dataclasses import dataclass
import difflib
import json
from pathlib import Path
import sys
import time
import tokenize

from bindings import Classes, LiftProof, command_callback, references, report_unresolved
from packages import LAUNCHERS
from imports import DEFINITIONS, PROJECT, TRIES, Index, defined, edges, module_name, type_test

FOLDERS = (*PROJECT, "scripts")


def manifest_key(item):
    file, sep, name = item.strip().partition("::")
    if not file.endswith(".py") or (sep and not all(p.isidentifier() for p in name.split("."))):
        raise ValueError(f"bad manifest entry {item}")
    return module_name(file) + sep + name


def read_moves(path):
    moves = {}
    checked = set()
    docs = set()
    added, gone, distinct = set(), set(), set()
    if path:
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.partition("#")[0].strip()
            if not line:
                continue
            if line.startswith("~"):
                sign, rest = line.split(maxsplit=1)
                item, kind = rest.rsplit(None, 1)
                if sign != "~" or kind != "docstring" or "::" not in item:
                    raise ValueError(f"bad manifest entry {line}")
                key = manifest_key(item).removesuffix("::module")
                if key in docs:
                    raise ValueError(f"duplicate declaration {line}")
                docs.add(key)
                continue
            if line.startswith(("+", "-")):
                sign, item = line.split(maxsplit=1)
                words = item.rsplit(None, 1)
                marked = words[-1] == "distinct"
                if marked:
                    item = words[0]
                file, _, name = item.partition("::")
                if (sign not in ("+", "-") or not file.endswith(".py")
                        or not name.isidentifier() or name == "__all__"):
                    raise ValueError(f"bad manifest entry {line}")
                key = module_name(file) + "::" + name
                if key in added or key in gone:
                    raise ValueError(f"duplicate declaration {line}")
                (added if sign == "+" else gone).add(key)
                if marked:
                    distinct.add(key)
                continue
            words = line.rsplit(None, 1)
            path_checked = words[-1] == "path-checked"
            if path_checked:
                line = words[0]
            old, new = (manifest_key(item) for item in line.split("->"))
            if old in moves or new in moves.values() or ("::" in old) != ("::" in new):
                raise ValueError(f"ambiguous manifest entry {line}")
            moves[old] = new
            if path_checked:
                checked.add(old)
    if (added | gone) & (moves.keys() | set(moves.values())):
        raise ValueError("a moved name cannot also be declared new or gone")
    pairs = [(src, dst) for src in sorted(gone) for dst in sorted(added)
             if src.partition("::")[2] == dst.partition("::")[2]
             and not {src, dst} <= distinct]
    return moves, checked, added, gone, pairs, docs


def move_source(key, moves):
    mod, sep, name = key.partition("::")
    prefix = name
    while prefix:
        if mod + sep + prefix in moves:
            return mod + sep + prefix
        prefix = prefix.rpartition(".")[0]
    return mod


def destination(key, moves):
    src = move_source(key, moves)
    return moves.get(src, src) + key[len(src):]


def label(key, index):
    mod, sep, name = key.partition("::")
    return index.paths.get(mod, mod) + sep + name


class StripImports(ast.NodeTransformer):
    def visit_Import(self, node):
        return None

    visit_ImportFrom = visit_Import


def parts(tree, mod):
    """Keep repeated definitions (e.g. property setters) and unnamed statements."""
    def split(body, parent):
        counts = Counter()
        for node in body:
            names = list(defined(node))
            name = ",".join(names) or "<statements>"
            counts[name] += 1
            key = parent + name
            if counts[name] > 1:
                key += f"#{counts[name]}"
            yield key, node
            if isinstance(node, ast.ClassDef):
                members, node.body = node.body, []
                yield from split(members, key + ".")
    return dict(split(tree.body, mod + "::"))


def owner(key):
    mod, _, name = key.partition("::")
    return mod + "::" + name.rpartition(".")[0]


def syntax_diff(old, new):
    def lines(node):
        if node is None:
            return []
        return ast.unparse(node).replace(", '", ",\n'").splitlines()
    diff = difflib.unified_diff(lines(old), lines(new), n=0, lineterm="")
    shown = [s[:150] for s in diff if s.startswith(("+", "-")) and not s.startswith(("---", "+++"))]
    if not shown:
        return "  different AST structure"
    sample = [s for sign in "-+" for s in [line for line in shown if line.startswith(sign)][:3]]
    return "\n".join("  " + s for s in sample) + ("\n  ..." if len(shown) > len(sample) else "")


def rename_definition(node, key, target):
    if key == target:
        return
    name = target.split("::")[1].split(".")[-1].split("#")[0]
    if isinstance(node, DEFINITIONS):
        node.name = name
    elif isinstance(node, (ast.Assign, ast.AnnAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        if len(targets) == 1 and isinstance(targets[0], ast.Name):
            targets[0].id = name


def uses_of(node, uses, checks):
    # A qualified use can replace a bare name (and vice versa). Compare in
    # source order so a changed AST depth cannot swap two occurrences.
    loads, extra = [], defaultdict(list)
    for child in ast.walk(node):
        if child in uses:
            loads.append(uses[child])
        if child in checks:
            for use in checks[child]:
                extra[use.spelling].append(use.origin)
    return sorted(loads, key=lambda u: (u.node.lineno, u.node.col_offset)), extra


def own_member(qualified, bare, module):
    """Only the alias prefix may differ, even for a longer attribute chain."""
    _, dot, member = qualified.spelling.partition(".")
    return (dot and qualified.root == module and member == bare.spelling
            and bare.root == module + "::" + member.split(".")[0]
            and qualified.origin == bare.origin
            and isinstance(qualified.node.ctx, ast.Load) and isinstance(bare.node.ctx, ast.Load))


def compare_uses(left, right, moves, src, dst, loggers):
    problems, replacements = set(), {}
    rewrites, logger_uses = [], []
    script = any(m in LAUNCHERS or m.partition(".")[0] == "scripts" for m in (src, dst))
    loads, checks = left
    others, current = right
    for name in checks.keys() | current.keys():
        if [destination(v, moves) for v in checks[name]] != current[name]:
            problems.add(f"{name}: {checks[name]} -> {current[name]}")
    for use, other in zip(loads, others):
        expected = destination(use.origin, moves)
        if use.spelling.startswith(("self.", "cls.")) and expected == use.origin:
            # An instance field is not a module binding. Keep its syntax,
            # and only normalize a member rename declared in the manifest.
            continue
        if use.spelling == other.spelling:
            if other.origin != expected:
                change = f"{use.spelling}: {use.origin} -> {other.origin}"
                if (src != dst and other.root in loggers and use.root in loggers[other.root]
                        and expected == use.origin):
                    logger_uses.append(f"line {other.node.lineno} {change}")
                else:
                    problems.add(change)
        elif expected != use.origin and other.origin == expected:
            replacements[use.node] = other.node
        elif (src != dst and not script and expected == use.origin
              and (own_member(use, other, dst) or own_member(other, use, src))):
            replacements[use.node] = other.node
            rewrites.append(f"line {other.node.lineno} {use.spelling} -> {other.spelling} ({expected})")
        # Unmatched or unrelated names remain visible in the syntax diff.
    return problems, replacements, rewrites, logger_uses


def member_changes(src, dst, old, new, moves):
    a, b = owner(src), owner(dst)
    attrs = set()
    uses_super = False
    for stmt in old.members.get(src, ()):
        for node in ast.walk(stmt):
            if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                    and node.value.id in ("self", "cls")):
                attrs.add((node.value.id, node.attr))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "super":
                uses_super = True
    if uses_super:
        before, after = old.bases.get(a), new.bases.get(b)
        if (before is None or tuple(destination(x, moves) for x in before) != after
                or any(x.startswith(("unknown ", "unbound ")) for x in before)):
            yield f"super() bases: {before} -> {after}"
    for receiver, name in sorted(attrs):
        left = old.find(a, receiver, name)
        expected = destination(left, moves) if left else None
        right = new.find(b, receiver, expected.rsplit(".", 1)[-1] if expected else name)
        if left and right and (expected == right or old.signature(left) == new.signature(right)):
            continue
        yield f"{receiver}.{name}: {left or 'unresolved'} -> {right or 'unresolved'}"


def check_member_moves(before, after, moves, left, right, problems):
    members = [(src, dst) for src, dst in moves.items()
               if any("." in k.partition("::")[2] for k in (src, dst))]
    if not members:
        return
    old, new = Classes(before, left), Classes(after, right)
    for src, dst in members:
        for key, classes in ((src, old), (dst, new)):
            cls = owner(key)
            if cls in classes.bases and key not in classes.members:
                name = key.rsplit(".", 1)[1]
                if any(isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store)
                       and isinstance(n.value, ast.Name) and n.value.id == "self" and n.attr == name
                       for k, stmts in classes.members.items() if owner(k) == cls
                       for stmt in stmts for n in ast.walk(stmt)):
                    raise ValueError(f"{key}: a renamed instance attribute cannot be declared")
        if destination(owner(src), moves) == owner(dst) or owner(src) not in old.bases:
            continue
        for change in member_changes(src, dst, old, new, moves):
            problems.append(f"binding {label(src, before)} -> {label(dst, after)} {change}")
        # compare_uses handles lexical names and explicit Class.member.
        # It cannot see the type of a parameter or the result of a call.
        name = src.rsplit(".", 1)[1]
        for mod, tree in after.trees.items():
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load)
                        and node.attr == name):
                    continue
                use = right.get(node)
                if use and (use.origin == dst or use.origin in new.members
                            or use.root in after.paths and use.origin in after.bindings[use.root].values()):
                    continue
                problems.append(f"{after.paths[mod]}:{node.lineno} cannot resolve {ast.unparse(node)} "
                                f"after moving {src} -> {dst}")


class ReplaceReferences(ast.NodeTransformer):
    def __init__(self, replacements):
        self.replacements = replacements

    def visit(self, node):
        if node in self.replacements:
            return self.replacements[node]
        return super().visit(node)


PLAIN = {"builtins::staticmethod", "builtins::classmethod", "builtins::property",
         "dataclasses::dataclass", "functools::wraps", "functools::lru_cache",
         "contextlib::contextmanager", "engine.storage.requests::copying",
         "cocbot.db.sheet_outbox::copying"}  # Earlier checkouts.


def registration(node, uses):
    if isinstance(node, DEFINITIONS):
        for decorator in node.decorator_list:
            fn = decorator.func if isinstance(decorator, ast.Call) else decorator
            if fn not in uses or uses[fn].origin not in PLAIN:
                return ast.unparse(decorator)


def path_base(expr):
    """One link in a directory traversal. Keep filenames and other code."""
    if isinstance(expr, ast.Attribute) and expr.attr == "parent":
        return expr.value
    if (isinstance(expr, ast.Subscript) and isinstance(expr.value, ast.Attribute)
            and expr.value.attr == "parents" and isinstance(expr.slice, ast.Constant)):
        return expr.value.value
    if isinstance(expr, ast.Call) and not expr.keywords:
        if isinstance(expr.func, ast.Attribute) and expr.func.attr == "resolve" and not expr.args:
            return expr.func.value
        if len(expr.args) == 1 and ast.unparse(expr.func) in (
                "Path", "pathlib.Path", "dirname", "os.path.dirname"):
            return expr.args[0]


class FilePaths(ast.NodeTransformer):
    def __init__(self, checked):
        self.checked = checked
        self.paths = []

    def visit(self, node):
        root = node
        while (base := path_base(root)) is not None:
            root = base
        if isinstance(root, ast.Name) and root.id == "__file__":
            self.paths.append(ast.unparse(node))
            return root if self.checked else node
        return super().visit(node)


def rename_exports(node, names):
    if isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(node.value, (ast.Tuple, ast.List)):
        for item in node.value.elts:
            if isinstance(item, ast.Constant) and item.value in names:
                item.value = names[item.value]


def export_changes(old, new, leaving, entering):
    """Cancel only actual departures/arrivals. Compare the rest as usual."""
    if not all(isinstance(stmt, (ast.Assign, ast.AnnAssign))
               and isinstance(stmt.value, (ast.List, ast.Tuple)) for stmt in (old, new)):
        return

    def counts(stmt):
        return Counter(item.value for item in stmt.value.elts if isinstance(item, ast.Constant))

    before, after = counts(old), counts(new)
    for stmt, names, a, b, sign in ((old, leaving, before, after, "-"),
                                    (new, entering, after, before, "+")):
        for item in list(stmt.value.elts):
            if (isinstance(item, ast.Constant) and item.value in names
                    and a[item.value] == 1 and not b[item.value]):
                stmt.value.elts.remove(item)
                yield f"{sign} {item.value}"


def declarations(root, index, opposite, keys, problems):
    """Capture source before stripping imports and splitting classes."""
    declared, report = {}, []
    for key in sorted(keys):
        mod, _, name = key.partition("::")
        tree = index.trees.get(mod)
        nodes = [n for n in tree.body if name in defined(n)] if tree else []
        if (len(nodes) != 1 or not isinstance(nodes[0], (*DEFINITIONS, ast.Assign, ast.AnnAssign))
                or list(defined(nodes[0])) != [name] or name in opposite.defs.get(mod, ())):
            problems.append(f"expected a unique definition on only one side: {label(key, index)}")
            continue
        node = nodes[0]
        if isinstance(node, ast.Assign) and (len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name)):
            problems.append(f"expected a single-name assignment: {label(key, index)}")
            continue
        declared[key] = node
        with tokenize.open(root / index.paths[mod]) as source:
            lines = source.readlines()
        start = node.lineno
        if getattr(node, "decorator_list", ()):
            start = node.decorator_list[0].lineno
            while start > 1 and not lines[start - 1].startswith("@"):
                start -= 1  # parentheses can put the expression below the @
        report.append(f"{label(key, index)}\n" + "".join(lines[start - 1:node.end_lineno]).rstrip("\n"))
    return declared, report


def module_loggers(old, added, left, right):
    """A declaration permits a new logger, never a general name redirect."""
    def logger(node, uses):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)) or not isinstance(node.value, ast.Call):
            return False
        call = node.value
        return (ast.unparse(call) == "logging.getLogger(__name__)"
                and uses[call.func].origin == "logging::getLogger"
                and uses[call.args[0]].origin == "builtins::__name__")

    copies = {}
    for dst, node in added.items():
        if logger(node, right):
            signature = ast.dump(node)
            copies[dst] = {src for src, original in old.items()
                           if logger(original, left) and ast.dump(original) == signature}
    return copies


def doc_scopes(index, key):
    """Follow lexical names through control flow as well as class/function bodies."""
    def children(node):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, DEFINITIONS):
                yield child
            elif isinstance(child, (ast.stmt, ast.ExceptHandler, ast.match_case)):
                yield from children(child)

    mod, _, name = key.partition("::")
    scopes = [index.trees[mod]] if mod in index.trees else []
    if name:
        for part in name.split("."):
            scopes = [child for scope in scopes for child in children(scope) if child.name == part]
    return scopes


def docstring_changes(before, after, moves, docs, left, right, problems):
    """Remove just the declared leading strings, before imports or class bodies are split off."""
    def describe(key, index):
        return label(key, index) + ("" if "::" in key else "::module")

    def show(text):
        return "<absent>" if text is None else text

    report = []
    for key in sorted(docs):
        target = destination(key, moves)
        where = describe(key, before)
        if target != key:
            where += " -> " + describe(target, after)
        old, new = doc_scopes(before, key), doc_scopes(after, target)
        if len(old) != 1 or len(new) != 1:
            problems.append(f"{where}: missing or ambiguous docstring scope")
            continue
        a, b = old[0], new[0]
        previous, current = ast.get_docstring(a, clean=False), ast.get_docstring(b, clean=False)
        if previous == current:
            problems.append(f"{where}: no docstring difference")
            continue
        if command_callback(a, left) or command_callback(b, right):
            # Report the full texts below and count this difference exactly once.
            problems.append(f"{where}: Discord uses the callback docstring as the command description")
        report.append(f"{where}\nBefore:\n{show(previous)}\nAfter:\n{show(current)}")
        if previous is not None:
            a.body.pop(0)
        if current is not None:
            b.body.pop(0)
    return report


def collect(index, skip_docs, declarations):
    nodes = {}
    skip = set(declarations.values())
    for mod, tree in index.trees.items():
        if mod in skip_docs and ast.get_docstring(tree, clean=False) is not None:
            tree.body.pop(0)
        tree.body = [node for node in tree.body if node not in skip]
        StripImports().visit(tree)
        nodes.update(parts(tree, mod))
    return nodes


def package_markers(index, other, modules, retiring=False):
    """Check the original bodies before stripping even a single import."""
    parents = set()
    for module in modules:
        if "::" in module or module not in index.paths:
            continue
        while "." in module:
            module = module.rpartition(".")[0]
            parents.add(module)
    for mod in sorted(parents - other.paths.keys()):
        if not index.paths.get(mod, "").endswith("/__init__.py"):
            continue
        tree = index.trees[mod]
        if retiring and any(m.startswith(mod + ".") for m in other.paths):
            continue
        if not tree.body or (retiring and len(tree.body) == 1 and ast.get_docstring(tree) is not None):
            print("Retired" if retiring else "Created", "package marker", index.paths[mod])
            yield mod


def module_strings(node, other, modules, where, docstrings):
    """Normalize only matching string literals. The full AST must still agree."""
    def strings(tree):
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                yield n

    for a, b in zip(strings(node), strings(other)):
        if a in docstrings or a.value == b.value or not all(part.isidentifier() for part in a.value.split(".")):
            continue
        prefix = a.value
        while prefix and prefix not in modules:
            prefix = prefix.rpartition(".")[0]
        if prefix and modules[prefix] + a.value[len(prefix):] == b.value:
            print(f"module string {where}:{a.lineno} {a.value} -> {b.value}")
            a.value = b.value


def compare(before, after, moves, checked, added, gone, docs, problems, right):
    left = references(before)
    registered, aliases, export_edits, logger_uses = [], [], [], []
    check_member_moves(before, after, moves, left[0], right[0], problems)
    # Only a genuinely new module may gain a docstring without a declaration.
    sources = {key.partition("::")[0] for key in moves.keys() | gone.keys()}
    destinations = {key.partition("::")[0] for key in set(moves.values()) | added.keys()}
    skip_docs = destinations - before.paths.keys() - {destination(k, moves) for k in docs}
    for src, dst in moves.items():
        if src in before.trees and ast.get_docstring(before.trees[src], clean=False) is not None:
            skip_docs.discard(dst)
    doc_edits = docstring_changes(before, after, moves, docs, left[0], right[0], problems)
    modules = {k: v for k, v in moves.items() if "::" not in k}
    docstrings = {n.body[0].value for tree in before.trees.values() if modules for n in ast.walk(tree)
                  if isinstance(n, (ast.Module, *DEFINITIONS)) and ast.get_docstring(n, clean=False) is not None}
    retired = set(package_markers(before, after, moves, retiring=True))
    sources.update(retired)
    destinations.update(package_markers(after, before, moves.values()))
    old = collect(before, retired, gone)
    new = collect(after, skip_docs, added)
    loggers = module_loggers(old, added, left[0], right[0])
    exports = defaultdict(dict)
    leaving, entering = defaultdict(set), defaultdict(set)
    for key in gone:
        mod, _, name = key.partition("::")
        leaving[mod].add(name)
    for src, dst in moves.items():
        if src not in old and src not in before.paths:
            problems.append(f"missing manifest source {src}")
        if dst not in new and dst not in after.paths:
            problems.append(f"missing manifest target {dst}")
        mod, _, name = src.partition("::")
        if (isinstance(old.get(src), ast.ClassDef) and owner(src) == owner(dst) == mod + "::"):
            exports[mod][name] = dst.split("::")[1]
        target_mod, _, target_name = dst.partition("::")
        if name and "." not in name and "." not in target_name and mod != target_mod:
            leaving[mod].add(name)
            entering[target_mod].add(target_name)
    for m in before.paths:
        if m in after.paths and before.paths[m] != after.paths[m] and moves.get(m) != m:
            problems.append(f"undeclared module move {before.paths[m]} -> {after.paths[m]}")
        if destination(m, moves) not in after.paths and m not in sources:
            problems.append(f"removed module {before.paths[m]}")
    for m in after.paths:
        if m not in before.paths and m not in destinations:
            problems.append(f"added module {after.paths[m]}")
    matched = set()
    order = defaultdict(list)
    for key, node in old.items():
        target = destination(key, moves)
        where = label(key, before)
        if key != target:
            where += " -> " + label(target, after)
        if target not in new:
            problems.append(f"removed {where}\n{syntax_diff(node, None)}")
            continue
        if target in matched:
            problems.append(f"duplicate target {where}")
        matched.add(target)
        if destination(owner(key), moves) == owner(target):
            order[owner(target)].append(target)
        other = new[target]
        src, _, name = key.partition("::")
        dst = target.partition("::")[0]
        if src != dst:
            decorator = registration(node, left[0])
            if decorator:
                registered.append(f"{where} @{decorator}")
        if before.paths[src].rpartition("/")[0] != after.paths[dst].rpartition("/")[0]:
            paths = FilePaths(move_source(key, moves) in checked)
            paths.visit(node)
            if paths.checked:
                paths.visit(other)
            elif paths.paths:
                problems.append(f"path {where}: {', '.join(paths.paths)} (needs path-checked)")
        if name == "__all__":
            rename_exports(node, exports[src])
            for change in export_changes(node, other, leaving[src], entering[dst]):
                export_edits.append(f"{where} {change}")
        changed, replacements, rewrites, log_changes = compare_uses(
            uses_of(node, *left), uses_of(other, *right), moves, src, dst, loggers)
        aliases.extend(f"{where} {rewrite}" for rewrite in rewrites)
        logger_uses.extend(f"{where} {change}" for change in log_changes)
        for message in sorted(changed):
            problems.append(f"binding {where} {message}")
        rename_definition(node, key, target)
        if replacements and name != "__all__":
            node = ReplaceReferences(replacements).visit(node)
        if modules and name != "__all__":
            module_strings(node, other, modules, where, docstrings)
        if ast.dump(node) != ast.dump(other):
            problems.append(f"changed {where}\n{syntax_diff(node, other)}")
    actual = defaultdict(list)
    for key, node in new.items():
        if key not in matched:
            problems.append(f"added {label(key, after)}\n{syntax_diff(None, node)}")
        elif key in order[owner(key)]:
            actual[owner(key)].append(key)
    for group, expected in order.items():
        if expected != actual[group]:
            problems.append(f"order {label(group, after)} " + next(
                f"{a} -> {b}" for a, b in zip(expected, actual[group]) if a != b))
    return registered, aliases, export_edits, logger_uses, doc_edits


def import_sites(index):
    """Include non-import statements as landmarks for moves within a scope."""
    sites = defaultdict(list)

    def walk(parent, mod, scope):
        group = sites[mod + "::" + scope]
        for field, value in ast.iter_fields(parent):
            if not isinstance(value, list):
                continue
            for node in value:
                if isinstance(node, (ast.ImportFrom, ast.Import)):
                    group.append((ast.unparse(node), node))
                elif isinstance(node, (ast.stmt, ast.ExceptHandler, ast.match_case)):
                    group.append(((field, type(node), getattr(node, "name", "")), None))
                    if isinstance(node, DEFINITIONS):
                        walk(node, mod, (scope + "." + node.name).lstrip("."))
                    else:
                        walk(node, mod, scope)
                    group.append((("end", field), None))

    for mod, tree in index.trees.items():
        walk(tree, mod, "")
    return sites


def imports_report(before, after, moves):
    old, new = import_sites(before), import_sites(after)
    report, unexplained = [], []
    reverse = {v: k for k, v in moves.items()}
    for scope in sorted(old.keys() | new.keys()):
        a, b = old[scope], new[scope]
        left, right = [x for x, _ in a], [x for x, _ in b]
        if left == right:
            continue
        diff = difflib.SequenceMatcher(None, left, right, autojunk=False)
        for op, i, j, p, q in diff.get_opcodes():
            if op == "equal":
                continue
            for sign, index, items, mapping, other in (
                    ("-", before, a[i:j], moves, new), ("+", after, b[p:q], reverse, old)):
                for text, node in items:
                    if node is None:
                        continue
                    where = label(scope, index).removesuffix("::")
                    line = f"{sign} {where}:{node.lineno} {text}"
                    report.append(line)
                    dest = destination(scope, mapping)
                    if dest != scope and any(t == text for t, _ in other.get(dest, ())):
                        continue
                    mod = scope.partition("::")[0]
                    extra = [k for e in edges(node, mod, index.paths) for k, v in e.names.items()
                             if destination(v, mapping) == v and destination(e.target, mapping) == e.target]
                    if extra:
                        unexplained.append(line + " [" + ", ".join(extra) + "]")
    for e in after.edges:
        if not e.local:
            continue
        for name, origin in e.names.items():
            new = after.bindings[e.source].get(name)
            old = before.bindings.get(e.source, {}).get(name)
            if new and new != old and after.resolve(new) != after.resolve(origin):
                report.append(f"local shadows new global {after.paths[e.source]}::{e.scope} "
                              f"{name}: {origin} -> {new} if lifted")
    return report, unexplained


@dataclass
class LocalImport:
    node: ast.stmt
    place: tuple
    origin: str
    target: str
    guard: str
    binding: str
    suite: list
    handlers: tuple


def project_errors_only(node, index, mod):
    """Recognize only project classes deriving directly from Exception."""
    def project_error(expr):
        if isinstance(expr, ast.Tuple):
            return bool(expr.elts) and all(map(project_error, expr.elts))
        if not isinstance(expr, ast.Name):
            return False
        module, _, name = index.resolve(mod + "::" + expr.id).partition("::")
        if module not in index.trees:
            return False
        return any(isinstance(c, ast.ClassDef) and c.name == name and not c.decorator_list
                   and len(c.bases) == 1 and isinstance(c.bases[0], ast.Name)
                   and c.bases[0].id == "Exception" for c in index.trees[module].body)

    return bool(node.handlers) and all(project_error(h.type) for h in node.handlers)


def local_imports(index, moves):
    """Locate each import between non-import statements in a particular suite."""
    scopes = {}
    sites = defaultdict(list)

    def walk(parent, scope, functions, path=(), guarded="", handlers=()):
        for field, suite in ast.iter_fields(parent):
            if not isinstance(suite, list):
                continue
            guard = guarded
            caught = handlers
            if isinstance(parent, TRIES) and guarded in ("", "project errors"):
                guard = ("project errors" if moves and field == "body" and project_errors_only(parent, index, mod)
                         else "try")
                if guard == "project errors":
                    caught += tuple(n.id for h in parent.handlers for n in ast.walk(h.type)
                                    if isinstance(n, ast.Name))
            if isinstance(parent, ast.If) and field == "body" and type_test(parent.test, aliases):
                guard = "TYPE_CHECKING"
            position = 0
            for child in suite:
                place = path + ((field, position),)
                if isinstance(child, (ast.Import, ast.ImportFrom)):
                    if (functions and scope.split(".")[-1] == functions[-1].name) or (not scope and guard):
                        for e in edges(child, mod, index.paths):
                            for name, origin in e.names.items():
                                key = mod + "::" + scope, name
                                # "import pkg.child" binds pkg but must still load the same child.
                                obj = e.target if isinstance(child, ast.Import) else index.resolve(origin)
                                sites[key].append(LocalImport(child, place, origin, e.target, guard,
                                                              destination(obj, moves), suite, caught))
                    continue
                if isinstance(child, DEFINITIONS):
                    key = (scope + "." + child.name).strip(".")
                    owners = functions if isinstance(child, ast.ClassDef) else (*functions, child)
                    scopes[mod + "::" + key] = owners
                    walk(child, key, owners, (), guard, caught)
                elif isinstance(child, (ast.stmt, ast.ExceptHandler, ast.match_case)):
                    walk(child, scope, functions, place, guard, caught)
                position += 1

    for mod, tree in index.trees.items():
        aliases = index.type_aliases[mod]
        scopes[mod + "::"] = ()
        walk(tree, "", ())
    return scopes, sites


def crossed_use(name, old, new):
    """Check statements passed by an import moving down its suite."""
    start, stop = old.place[-1][1], new.place[-1][1]
    if stop <= start:
        return
    statements = [s for s in new.suite if not isinstance(s, (ast.Import, ast.ImportFrom))]
    for stmt in statements[start:stop]:
        for node in ast.walk(stmt):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id == name:
                return node.lineno


def check_retained(where, path, name, function, old, new, problems):
    """A surviving local import rules out a lift, even if its source changed."""
    if len(new) < len(old):
        # Use exact landmarks for diagnostics only. Two copies at one
        # landmark, or a relocated survivor, can make the line ambiguous.
        counts = Counter((s.place, s.binding) for s in old)
        kept = Counter((s.place, s.binding) for s in new)
        if any(counts[key] != count for key, count in kept.items()):
            lines = ", ".join(str(s.node.lineno) for s in old)
            problems.append(f"{where} ambiguous partial removal of {name} at lines {lines}")
        else:
            for s in old:
                if (s.place, s.binding) not in kept:
                    problems.append(f"lifted import {where}:{s.node.lineno} {name}: "
                                    f"remaining local binding in {function}")
        return

    def suites(sites):
        # Keep the enclosing branch and order of bindings within it.
        # Ignore intervening statements and how aliases were grouped.
        groups = defaultdict(list)
        for site in sites:
            suite = site.place[:-1], site.place[-1][0]
            groups[suite].append(site)
        return groups

    current = suites(new)
    for suite, expected in suites(old).items():
        actual = iter(current[suite])
        for site in expected:
            match = next((s for s in actual if s.binding == site.binding), None)
            if not match:
                line = (current[suite] or new)[0].node.lineno
                bindings = [s.binding for s in current[suite]]
                problems.append(f"{path}:{line} local import {name}: expected {site.binding}, got {bindings}")
                break
            if line := crossed_use(name, site, match):
                problems.append(f"{path}:{match.node.lineno} local import {name} below use on line {line}")


def replaced_by_move(expected, dst, name, parents, after, uses):
    """A moved definition may become the file's own or be used via its module."""
    if expected == dst + "::" + name and name in after.defs[dst]:
        return True
    if name in after.bindings[dst] or not parents:
        return False
    return any(isinstance(node, ast.Attribute) and node in uses and uses[node].origin == expected
               and uses[node].root == expected.partition("::")[0] for node in ast.walk(parents[-1]))


def shared_dependency(left, right, src, dst, origin, moves):
    """Another top-level import already loads both the old and new module."""
    if origin not in moves:
        return False
    source = origin.partition("::")[0]
    target = moves[origin].partition("::")[0]
    return any((src, alias) in left.imports and (dst, alias) in right.imports
               and other != origin and other in moves and other.partition("::")[0] == source
               and moves[other].partition("::")[0] == target and right.top[dst].get(alias) == moves[other]
               for alias, other in left.top[src].items())


def lifted_imports(args, before, after, moves, gone, problems, uses):
    old, local = local_imports(before, moves)
    new, remaining = local_imports(after, {})
    lifted = []
    unresolved = set()
    left = LiftProof(args.before, before, unresolved)
    right = LiftProof(args.after, after, unresolved)
    report_unresolved(unresolved)
    for (scope, name), sites in local.items():
        dest = destination(scope, moves)
        if dest not in new or any(scope == k or scope.startswith(k + ".") for k in gone):
            continue  # definition changes are checked separately
        where = label(scope, before).removesuffix("::")
        src, _, function = scope.partition("::")
        dst = dest.partition("::")[0]
        if kept := remaining.get((dest, name)):
            check_retained(where, after.paths[dst], name, function.split(".")[-1], sites, kept, problems)
            continue
        for site in sites:
            node, origin, target, guard = site.node, site.origin, site.target, site.guard
            resolved = before.resolve(origin)
            mapped = destination(resolved, moves)
            if mapped != resolved and replaced_by_move(mapped, dst, name, new[dest], after, uses):
                continue  # compare_uses checks the replacement against the manifest
            # A moved definition can stop being re-exported from its old path.
            expected = mapped if mapped != resolved else destination(origin, moves)
            if guard == "project errors":
                guard = "" if shared_dependency(left, right, src, dst, origin, moves) else "try"
            if guard:
                problem = f"import left {guard} guard"
            elif not new[dest]:
                problem = "missing destination function"
            elif target.partition(".")[0] not in sys.stdlib_module_names | {*PROJECT, "discord"}:
                problem = f"third-party import {target}"
            else:
                problem = (left.check(src, old[scope], name, origin, False) or
                           right.check(dst, new[dest], name, expected, True) or
                           right.cycle(dst, name, left.graph[src]))
            if not problem and mapped != after.resolve(expected):
                problem = "origin changed"
            if not problem and isinstance(node, ast.Import) and site.binding != expected and not any(
                    isinstance(stmt, ast.Import) and any(a.name == site.binding for a in stmt.names)
                    for stmt in after.trees[dst].body):
                problem = f"missing submodule import {site.binding}"
            if problem:
                problems.append(f"lifted import {where}:{node.lineno} {name}: {problem}")
            else:
                entry = dict(file=before.paths[src], function=function, line=node.lineno,
                             name=name, origin=origin, resolved=resolved)
                if site.guard == "project errors":
                    entry["guard"] = list(dict.fromkeys(site.handlers))
                    print(f"lift from try {where}:{node.lineno} {name} catches {', '.join(entry['guard'])}")
                lifted.append(entry)
    return lifted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("manifest", type=Path, nargs="?")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    start = time.perf_counter()
    try:
        moves, checked, added, gone, pairs, docs = read_moves(args.manifest)
        before, after = Index(args.before, FOLDERS), Index(args.after, FOLDERS)
        warnings = [f"{label(src, before)} -> {label(dst, after)}" for src, dst in pairs]
        problems = []
        added, additions = declarations(args.after, after, before, added, problems)
        gone, removals = declarations(args.before, before, after, gone, problems)
        imports, unexplained = imports_report(before, after, moves)
        right = references(after, FOLDERS, problems)
        lifted = lifted_imports(args, before, after, moves, gone, problems, right[0])
        registered, aliases, exports, loggers, doc_edits = compare(
            before, after, moves, checked, added, gone, docs, problems, right)
    except (OSError, SyntaxError, ValueError) as exc:
        parser.error(str(exc))
    for src, dst in moves.items():
        print(f"Declared {label(src, before)} -> {label(dst, after)}")
    if args.json:
        args.json.write_text(json.dumps(lifted, indent=2) + "\n", encoding="utf-8")
    print(f"Lifted imports: {len(lifted)}")
    if lifted:
        print("Run tools/cold_start.py: this check does not prove the modules still import in every order.")
    for path, count in sorted(Counter(item["file"] for item in lifted).items()):
        print(f"{path}: {count}")
    for title, entries in (("Imports", imports), ("Imports unexplained by manifest", unexplained),
                           ("Module alias rewrites", aliases),
                           ("__all__ departures and arrivals", exports),
                           ("Declared docstring changes", doc_edits),
                           ("declared new", additions),
                           ("declared gone: a reader must agree", removals),
                           ("declared gone and declared new under one name: probably a move; "
                            "declare it as a move so its body is compared", warnings),
                           ("Changed module logger uses", loggers),
                           ("registered on import: check that the new module is imported at start-up", registered),
                           ("Differences", problems)):
        if entries:
            print(title)
            print(*entries, sep="\n")
    count = len(moves) + len(added) + len(gone) + len(docs)
    differences = len(problems) + len(warnings)
    print(f"{count} declared, {differences} differences, {time.perf_counter() - start:.2f}s")
    return int(bool(differences))


if __name__ == "__main__":
    sys.exit(main())
