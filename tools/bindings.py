"""Static use sites for moved.py. No application imports or execution."""
import ast
import builtins
from dataclasses import dataclass

from imports import defined, edges, targets


@dataclass
class Use:
    node: ast.expr
    origin: str
    spelling: str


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

    def visit_Import(self, node):
        for edge in edges(node, self.module, self.index.paths):
            self.names.update(edge.names)

    visit_ImportFrom = visit_Import


class References(ast.NodeVisitor):
    def __init__(self, index, module):
        self.index, self.module = index, module
        self.env = {}
        self.closure = index.bindings[module]
        self.uses = {}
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

    visit_ImportFrom = visit_Import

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
        saved = self.env, self.closure
        self.env = self.closure | {k: v for k, v in scope.names.items() if k not in scope.outer}
        self.closure = self.env
        for stmt in body:
            self.visit(stmt)
        self.env, self.closure = saved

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
        saved = self.env
        self.env = saved.copy()
        for gen in node.generators:
            self.visit(gen.iter)
            self.env.update(dict.fromkeys(targets(gen.target)))
            for test in gen.ifs:
                self.visit(test)
        if isinstance(node, ast.DictComp):
            self.visit(node.key)
            self.visit(node.value)
        else:
            self.visit(node.elt)
        self.env = saved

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
        self.uses[node] = Use(node, origin, node.id)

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
        self.uses[node] = Use(node, origin, base.spelling + "." + node.attr)


def references(index, module):
    visitor = References(index, module)
    visitor.visit(index.trees[module])
    return visitor.uses
