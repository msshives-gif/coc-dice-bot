"""Static use sites for moved.py. No application imports or execution."""
import ast
import builtins
from collections import defaultdict
from dataclasses import dataclass

from imports import catches_import_error, defined, edges, targets


@dataclass
class Use:
    node: ast.AST
    origin: str
    spelling: str
    # The module alias or unshadowed module definition at the root of this load.
    root: str = ""


class Locals(ast.NodeVisitor):
    """Find lexical locals without descending into child scopes."""
    def __init__(self, index, module):
        self.index, self.module = index, module
        self.names = {}
        self.outer = set()

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.names[node.id] = None

    def visit_arg(self, node):
        self.names[node.arg] = None

    def visit_FunctionDef(self, node):
        self.names[node.name] = None

    visit_AsyncFunctionDef = visit_ClassDef = visit_FunctionDef

    def visit_Lambda(self, node):
        pass

    def visit_comprehension(self, node):
        self.visit(node.iter)
        for test in node.ifs:
            self.visit(test)

    def visit_Global(self, node):
        self.outer.update(node.names)

    visit_Nonlocal = visit_Global

    def visit_ExceptHandler(self, node):
        if node.name:
            self.names[node.name] = None
        self.generic_visit(node)

    def visit_MatchAs(self, node):
        if node.name:
            self.names[node.name] = None
        self.generic_visit(node)

    visit_MatchStar = visit_MatchAs

    def visit_MatchMapping(self, node):
        if node.rest:
            self.names[node.rest] = None
        self.generic_visit(node)

    def visit_Import(self, node):
        for edge in edges(node, self.module, self.index.paths):
            self.names.update(edge.names)

    visit_ImportFrom = visit_Import


class References(ast.NodeVisitor):
    def __init__(self, index, module):
        self.index, self.module = index, module
        self.env = {}
        self.locals = set()
        # A type-only annotation does not create a value at runtime.
        self.own = {name for stmt in index.trees[module].body
                    if not isinstance(stmt, ast.AnnAssign) or stmt.value is not None
                    for name in defined(stmt)}
        self.closure = index.bindings[module]
        self.uses = {}
        self.checks = defaultdict(list)
        self.branch = None
        self.owner = ""

    def visit_Module(self, node):
        # Initialization expressions see only bindings already executed.
        for stmt in node.body:
            self.visit(stmt)
            for name in defined(stmt):
                self.env[name] = f"{self.module}::{name}"

    def visit_Import(self, node):
        for edge in edges(node, self.module, self.index.paths):
            if edge.target != "__future__":
                self.env.update(edge.names)
                if self.branch:
                    guard, arm = self.branch
                    for name, origin in edge.names.items():
                        if isinstance(node, ast.Import):
                            origin = edge.target  # import pkg.x binds only pkg
                        self.checks[guard].append(Use(node, self.lookup(origin), f"{arm} import {name}"))

    visit_ImportFrom = visit_Import

    def visit_Try(self, node):
        if not catches_import_error(node):
            return self.generic_visit(node)
        # A use after the try sees only the last binding in the lexical
        # environment. Also compare the imports on each possible path.
        saved = self.branch
        self.branch = node, "try"
        for stmt in node.body:
            self.visit(stmt)
        for i, handler in enumerate(node.handlers):
            self.branch = node, f"except {i + 1}"
            self.visit(handler)
        self.branch = saved
        for stmt in node.orelse + node.finalbody:
            self.visit(stmt)

    visit_TryStar = visit_Try

    def visit_Global(self, node):
        # A write changes the module slot even if that slot was imported.
        for name in node.names:
            self.checks[node].append(Use(node, f"{self.module}::{name}", f"global {name}"))

    def visit_FunctionDef(self, node):
        # Defaults, annotations and decorators see the enclosing scope.
        for child in ast.iter_child_nodes(node):
            if not isinstance(child, ast.stmt) and not (isinstance(node, ast.Lambda) and child is node.body):
                self.visit(child)
        scope = Locals(self.index, self.module)
        scope.visit(node.args)
        body = [node.body] if isinstance(node, ast.Lambda) else node.body
        for stmt in body:
            scope.visit(stmt)
        saved = self.env, self.closure, self.branch, self.locals
        self.branch = None
        self.locals = self.locals | (scope.names.keys() - scope.outer)
        self.env = self.closure | {k: v for k, v in scope.names.items() if k not in scope.outer}
        self.closure = self.env
        for stmt in body:
            self.visit(stmt)
        self.env, self.closure, self.branch, self.locals = saved

    visit_AsyncFunctionDef = visit_Lambda = visit_FunctionDef

    def visit_ClassDef(self, node):
        saved = self.env, self.owner
        self.env = self.env.copy()
        self.owner = (self.owner + "." + node.name).lstrip(".")
        for child in ast.iter_child_nodes(node):
            self.visit(child)
            for name in defined(child):
                self.env[name] = f"{self.module}::{self.owner}.{name}"
        self.env, self.owner = saved

    def visit_ListComp(self, node):
        saved = self.env, self.closure
        self.env = self.env.copy()
        for gen in node.generators:
            self.visit(gen.iter)
            shadow = dict.fromkeys(targets(gen.target))
            self.env.update(shadow)
            self.closure = self.closure | shadow
            for test in gen.ifs:
                self.visit(test)
        if isinstance(node, ast.DictComp):
            self.visit(node.key)
            self.visit(node.value)
        else:
            self.visit(node.elt)
        self.env, self.closure = saved

    visit_SetComp = visit_DictComp = visit_GeneratorExp = visit_ListComp

    def lookup(self, origin):
        origin = self.index.resolve(origin)
        mod, _, name = origin.partition("::")
        if name and mod in self.index.paths and name.split(".")[0] not in self.index.bindings[mod]:
            return "unbound " + origin
        return origin

    def visit_Name(self, node):
        if not isinstance(node.ctx, ast.Load):
            return
        if node.id in self.env:
            origin = self.env[node.id]
            origin = "local " + node.id if origin is None else self.lookup(origin)
        elif hasattr(builtins, node.id):
            origin = "builtins::" + node.id
        else:
            origin = "unbound " + node.id
        # A local import can resolve to the same object as a module
        # definition. It still shadows the bare module name.
        root = ""
        if origin in self.index.paths:
            root = origin
        elif (node.id not in self.locals and node.id in self.own
              and self.index.bindings[self.module].get(node.id) == origin == f"{self.module}::{node.id}"):
            root = origin
        self.uses[node] = Use(node, origin, node.id, root)

    def visit_Attribute(self, node):
        self.visit(node.value)
        base = self.uses.get(node.value)
        if not base:
            return
        if self.owner and isinstance(node.value, ast.Name) and node.value.id in ("self", "cls"):
            origin = f"{self.module}::{self.owner}.{node.attr}"
        elif "::" not in base.origin and not base.origin.startswith(("unbound ", "local ")):
            sub = base.origin + "." + node.attr
            origin = sub if sub in self.index.paths else self.lookup(base.origin + "::" + node.attr)
        else:
            origin = base.origin + "." + node.attr
        self.uses.pop(node.value, None)
        self.uses[node] = Use(node, origin, base.spelling + "." + node.attr, base.root)


def references(index):
    uses, checks = {}, {}
    for mod, tree in index.trees.items():
        visitor = References(index, mod)
        visitor.visit(tree)
        uses.update(visitor.uses)
        checks.update(visitor.checks)
    return uses, checks


def instance_fields(init):
    for stmt in init.body:
        if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            lhs = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
            for target in lhs:
                if (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)
                        and target.value.id == "self"):
                    yield target.attr, stmt


class Classes:
    """Static class namespaces for transfers between unrelated classes."""
    def __init__(self, index, uses):
        self.bases = {}
        self.members = defaultdict(list)
        self.uses = uses
        for mod, tree in index.trees.items():
            for node in tree.body:
                if isinstance(node, ast.ClassDef):
                    self.add(mod + "::" + node.name, node)

    def add(self, key, node):
        self.bases[key] = tuple(self.base_origin(base) for base in node.bases)
        for stmt in node.body:
            for name in defined(stmt):
                self.members[key + "." + name].append(stmt)
            if isinstance(stmt, ast.ClassDef):
                self.add(key + "." + stmt.name, stmt)
            if isinstance(stmt, ast.FunctionDef) and stmt.name == "__init__":
                for name, assignment in instance_fields(stmt):
                    self.members[key + ".__init__." + name].append(assignment)

    def base_origin(self, base):
        if isinstance(base, ast.Subscript):
            base = base.value
        return self.uses[base].origin if base in self.uses else "unknown " + ast.unparse(base)

    def order(self, key, seen=()):
        # Python's C3 merge. External classes are leaves. Do not guess an
        # order for a cyclic or inconsistent graph.
        if key in seen:
            return []
        bases = self.bases.get(key, ())
        chains = [self.order(base, seen + (key,)) for base in bases]
        if not all(chains):
            return []
        chains.append(list(bases))
        result = [key]
        while any(chains):
            head = next((c[0] for c in chains if c and all(c[0] not in d[1:] for d in chains)), None)
            if head is None:
                return []
            result.append(head)
            for chain in chains:
                if chain and chain[0] == head:
                    chain.pop(0)
        return result

    def find(self, key, receiver, name):
        order = self.order(key)
        if receiver == "self":
            for cls in order:
                if cls + ".__init__" in self.members:
                    field = cls + ".__init__." + name
                    if field in self.members:
                        return field
                    break
        for cls in order:
            origin = cls + "." + name
            if origin in self.members:
                return origin

    def signature(self, origin):
        # Equal spelling in two modules can still call different helpers.
        return [(ast.dump(stmt), [self.uses[n].origin for n in ast.walk(stmt)
                                  if n in self.uses and not self.uses[n].spelling.startswith(("self.", "cls."))])
                for stmt in self.members[origin]]
