"""Static use sites for moved.py. No application imports or execution.

Check project imports, module attributes and literal exports before stripping
imports. Count module bindings separately from lexical uses so definition-time
rewrites can reject repeated bindings. Type parameters have their own scope.

For a lifted import, check both trees for a single stable origin and for
shadowing in the function or its enclosing functions. A remaining local
binding blocks a lift. The lifter and checker share module resolution and
the reading of patches in application and support code, including root
conftest.py. Follow dotted targets up to the module that owns the slot.
Review unresolved and indirect writes by hand. Neither tool proves safe
start-up order or availability of indirect optional packages. Run
tools/cold_start.py after every lift.

moved.py may drop a declared removal's own __all__ entry. Remaining entries
must still resolve in order. A ~ docstring declaration needs an actual edit,
addition or deletion and leaves all other checks in force. Reject it on
.command and app_commands.context_menu functions: Discord reads that text.
"""
import ast
import builtins
from collections import Counter, defaultdict
from contextlib import contextmanager
from dataclasses import dataclass
from importlib.util import resolve_name

from imports import (DISCORD_MODULES, FUNCTIONS, PROJECT, catches_import_error, defined, dependencies, edges, files,
                     graph, late_import, reachable, targets)


def report_unresolved(sites):
    if sites:
        print("Writes this tool cannot follow: check by hand")
        print(*sorted(sites), sep="\n")


def literal(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value


class WriteScan:
    """Keep all possible import aliases in a file, including simple assignments."""
    def __init__(self, index, paths, mod, tree, writes, unresolved):
        self.index, self.paths, self.mod = index, paths, mod
        self.writes, self.unresolved = writes, unresolved
        self.aliases = defaultdict(set)
        self.assigned = defaultdict(list)
        nodes = self.nodes(tree)
        for node in nodes:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for edge in edges(node, mod, paths):
                    for name, origin in edge.names.items():
                        self.aliases[name].add(index.resolve(origin).replace("::", "."))
            elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value:
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    if isinstance(target, ast.Name):
                        self.assigned[target.id].append(node.value)
        for node in nodes:
            if isinstance(node, ast.Call):
                self.call(node)
            elif isinstance(node, (ast.Attribute, ast.Subscript)) and isinstance(node.ctx, (ast.Store, ast.Del)):
                if isinstance(node, ast.Subscript):
                    modules = self.namespace(node.value)
                    if modules is not None:
                        self.record(node, modules, literal(node.slice))
                else:
                    modules = self.objects(node.value)
                    if modules or self.dynamic_module(node.value):
                        self.record(node, modules, node.attr)

    def nodes(self, tree):
        return list(ast.walk(tree))

    def member(self, base, name):
        child = base + "." + name
        if child in self.paths:
            return child
        return self.index.resolve(base + "::" + name).replace("::", ".")

    def absolute(self, dotted):
        # Follow aliases only as far as the owner. Patching pkg.x writes
        # pkg's own slot even when pkg imports x from another module.
        base, *parts = dotted.split(".")
        for part in parts:
            base = self.member(base, part)
        return base

    def objects(self, expr, seen=frozenset()):
        if isinstance(expr, ast.Name) and expr.id not in seen:
            result = self.aliases[expr.id].copy()
            for value in self.assigned[expr.id]:
                result.update(self.objects(value, seen | {expr.id}))
            return result
        if isinstance(expr, ast.Attribute):
            return {self.member(base, expr.attr) for base in self.objects(expr.value, seen)}
        if (isinstance(expr, ast.Call) and expr.args and self.paths[self.mod].startswith("tools/")
                and getattr(expr.func, "id", getattr(expr.func, "attr", None)) == "bot_module"):
            # tools/replay/replay.py finds a Discord module by its file name, so that the
            # same script runs inside older checkouts; resolve it here the same way (in the
            # tools only: a function of this name elsewhere is somebody else's).
            stem = literal(expr.args[0])
            found = {m for m, p in self.paths.items()
                     if m.startswith(DISCORD_MODULES) and p.endswith(f"/{stem}.py")}
            if len(found) == 1:
                return found
        if isinstance(expr, ast.Call) and "importlib.import_module" in self.objects(expr.func, seen):
            kw = {k.arg: k.value for k in expr.keywords}
            name = literal(expr.args[0] if expr.args else kw.get("name"))
            package = literal(expr.args[1] if len(expr.args) > 1 else kw.get("package"))
            if name:
                try:
                    return {resolve_name(name, package)}
                except ImportError:
                    pass  # relative name without a known package
        return set()

    def dynamic_module(self, expr):
        if isinstance(expr, ast.Name):
            return any(isinstance(v, ast.Call) and "importlib.import_module" in self.objects(v.func)
                       for v in self.assigned[expr.id])
        return isinstance(expr, ast.Call) and "importlib.import_module" in self.objects(expr.func)

    def namespace(self, expr):
        if isinstance(expr, ast.Attribute) and expr.attr == "__dict__":
            return self.objects(expr.value)
        if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name):
            if expr.func.id == "globals":
                return {self.mod}
            if expr.func.id == "vars" and expr.args:
                return self.objects(expr.args[0])
        if (target := literal(expr)) and target.endswith(".__dict__"):
            return {self.absolute(target.removesuffix(".__dict__"))}

    def record(self, node, modules, name):
        site = f"{self.paths[self.mod]}:{node.lineno}"
        if not modules or not name:
            self.unresolved.add(site)
            return
        for module in modules:
            self.writes[module + "::" + name].append(site)

    def call(self, node):
        if not isinstance(node.func, (ast.Name, ast.Attribute)):
            return
        simple = node.func.id if isinstance(node.func, ast.Name) else node.func.attr
        names = self.objects(node.func) | {simple}
        kw = {k.arg: k.value for k in node.keywords}
        obj = node.args[0] if node.args else kw.get("target", kw.get("in_dict"))
        if "importlib.reload" in names:
            self.record(node, (), None)  # no individual slot is known
        elif any(n.endswith("patch.dict") for n in names):
            modules = self.namespace(obj)
            if modules is None:
                return  # an ordinary mapping, e.g. os.environ
            values = node.args[1] if len(node.args) > 1 else kw.get("values")
            if isinstance(values, ast.Dict):
                for key in values.keys:
                    self.record(node, modules, literal(key))
            elif values is not None:
                self.record(node, (), None)
            clear = node.args[2] if len(node.args) > 2 else kw.get("clear")
            if clear and not (isinstance(clear, ast.Constant) and clear.value is False):
                self.record(node, (), None)
            for name in kw.keys() - {"in_dict", "values", "clear"}:
                self.record(node, modules, name)
        elif any(n.endswith("patch.object") or n.split(".")[-1] in ("patch", "setattr", "delattr")
                 for n in names):
            if dotted := literal(obj):
                module, _, attr = dotted.rpartition(".")
                self.record(node, {self.absolute(module)} if module else set(), attr)
            else:
                attr = node.args[1] if len(node.args) > 1 else kw.get("attribute", kw.get("name"))
                self.record(node, self.objects(obj), literal(attr))


def attribute_writes(root, index, unresolved):
    paths = files(root, (*PROJECT, "scripts", "tools", "tests"))
    if (root / "conftest.py").is_file():
        paths["conftest"] = "conftest.py"
    writes = defaultdict(list)
    for mod, path in paths.items():
        tree = index.trees.get(mod) or ast.parse((root / path).read_bytes(), path)
        WriteScan(index, paths, mod, tree, writes, unresolved)
    return writes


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

    def bind(self, name, origin=None):
        self.names[name] = origin

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.bind(node.id)

    def visit_arg(self, node):
        self.bind(node.arg)

    def visit_FunctionDef(self, node):
        self.bind(node.name)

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
            self.bind(node.name)
        self.generic_visit(node)

    def visit_MatchAs(self, node):
        if node.name:
            self.bind(node.name)
        self.generic_visit(node)

    visit_MatchStar = visit_MatchAs

    def visit_MatchMapping(self, node):
        if node.rest:
            self.bind(node.rest)
        self.generic_visit(node)

    def visit_Import(self, node):
        for edge in edges(node, self.module, self.index.paths):
            for name, origin in edge.names.items():
                self.bind(name, origin)

    visit_ImportFrom = visit_Import


class LiftScope(Locals):
    """Retain every binding, including those hidden by a later import."""
    def __init__(self, index, module, node):
        super().__init__(index, module)
        self.all = defaultdict(list)
        if isinstance(node, FUNCTIONS):
            for arg in ast.iter_child_nodes(node.args):
                if isinstance(arg, ast.arg):
                    self.bind(arg.arg)
            for param in node.type_params:
                self.bind(param.name)
        for stmt in node.body:
            self.visit(stmt)

    def bind(self, name, origin=None):
        self.all[name].append(origin)

    def visit_comprehension(self, node):
        self.generic_visit(node)

    def visit_Lambda(self, node):
        for default in node.args.defaults + node.args.kw_defaults:
            if default:
                self.visit(default)

    def visit_FunctionDef(self, node):
        self.bind(node.name)
        for value in ast.iter_child_nodes(node):
            if isinstance(value, ast.arguments):
                for arg in ast.iter_child_nodes(value):
                    if isinstance(arg, ast.arg) and arg.annotation:
                        self.visit(arg.annotation)
                for default in value.defaults + value.kw_defaults:
                    if default:
                        self.visit(default)
            elif isinstance(value, (ast.expr, ast.keyword)):
                self.visit(value)

    visit_AsyncFunctionDef = visit_ClassDef = visit_FunctionDef


class LiftProof:
    """Check the actual module slots and lexical scopes in one checkout."""
    def __init__(self, root, index, unresolved):
        self.index = index
        self.writes = attribute_writes(root, index, unresolved)
        self.scopes = {}
        self.top = defaultdict(dict)
        self.imports = {}
        self.graph = graph(index)
        self.reach = reachable(self.graph)
        self.globals = defaultdict(set)
        for mod, tree in index.trees.items():
            for node in ast.walk(tree):
                if isinstance(node, ast.Global):
                    self.globals[mod].update(node.names)
            for stmt in tree.body:
                if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                    for edge in edges(stmt, mod, index.paths):
                        self.top[mod].update(edge.names)
                        for name in edge.names:
                            self.imports[mod, name] = stmt, edge.target
                elif (isinstance(stmt, (*FUNCTIONS, ast.ClassDef, ast.Assign))
                      or isinstance(stmt, ast.AnnAssign) and stmt.value is not None):
                    for name in defined(stmt):
                        self.top[mod][name] = mod + "::" + name

    def scope(self, mod, node):
        if node not in self.scopes:
            self.scopes[node] = LiftScope(self.index, mod, node)
        return self.scopes[node]

    def stable(self, origin, seen=frozenset()):
        if "::" not in origin:
            return True
        if origin in self.writes or origin in seen:
            return False
        mod, name = origin.split("::", 1)
        if mod not in self.index.trees:
            return True  # external module, no project writes
        bindings = self.scope(mod, self.index.trees[mod]).all
        if name in self.globals[mod] or len(bindings[name]) != 1 or name not in self.top[mod]:
            return False
        target = self.top[mod][name]
        return target == origin or self.stable(target, seen | {origin})

    def check(self, mod, parents, name, origin, required):
        resolved = self.index.resolve(origin)
        if required and self.scope(mod, parents[-1]).all[name]:
            return f"remaining local binding in {parents[-1].name}"
        if not self.stable(origin):
            return f"unstable origin {origin}"
        for node in parents:
            scope = self.scope(mod, node)
            if name in scope.outer or any(v is None or self.index.resolve(v) != resolved for v in scope.all[name]):
                return f"another binding in {node.name}"
        slot = mod + "::" + name
        if slot in self.writes or name in self.globals[mod]:
            return f"mutable destination {slot}"
        bindings = self.scope(mod, self.index.trees[mod]).all[name]
        if required or bindings:
            if (len(bindings) != 1 or not bindings[0] or name not in self.top[mod]
                    or self.index.resolve(bindings[0]) != resolved or not self.stable(slot)):
                return f"expected one top-level import of {resolved}"
        if required:
            stmt, _ = self.imports[mod, name]
            if late_import(self.index.trees[mod], parents[0], stmt):
                return "module import may run after the function"

    def cycle(self, mod, name, previous):
        _, target = self.imports[mod, name]
        for dep in dependencies(mod, target, self.index.paths):
            if dep not in previous and (dep == mod or mod in self.reach.get(dep, ())):
                return f"top-level import cycle through {dep}"


class ModuleBindings(Locals):
    """Possible runtime bindings, including branches and try suites."""
    def __init__(self, index, module):
        super().__init__(index, module)
        self.counts = Counter()
        self.exports = []
        self.dynamic = set()
        self.visit(index.trees[module])

    def bind(self, name, origin=None):
        super().bind(name, origin)
        self.counts[name] += 1

    def visit_FunctionDef(self, node):
        super().visit_FunctionDef(node)
        # Recognize only the explicit lazy exports in a module __getattr__.
        if node.name == "__getattr__" and node.args.args:
            arg = node.args.args[0].arg
            for stmt in node.body:
                if not isinstance(stmt, ast.If) or not isinstance(stmt.body[-1], ast.Return):
                    continue
                test = stmt.test
                if (isinstance(test, ast.Compare) and isinstance(test.left, ast.Name)
                        and test.left.id == arg and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq)
                        and isinstance(test.comparators[0], ast.Constant)):
                    self.dynamic.add(test.comparators[0].value)

    def visit_If(self, node):
        if (isinstance(node.test, (ast.Name, ast.Attribute))
                and ast.unparse(node.test) in ("TYPE_CHECKING", "typing.TYPE_CHECKING")):
            for stmt in node.orelse:
                self.visit(stmt)
        else:
            self.generic_visit(node)

    def visit_ExceptHandler(self, node):
        self.generic_visit(node)  # Python clears the exception target on exit.

    def visit_Delete(self, node):
        for target in node.targets:
            for name in targets(target):
                self.names.pop(name, None)  # Retain the count of earlier writes.

    def export_items(self, value):
        if isinstance(value, ast.BinOp) and isinstance(value.op, ast.Add):
            self.export_items(value.left)
            self.export_items(value.right)
        elif isinstance(value, (ast.List, ast.Tuple)):
            self.exports.extend(item for item in value.elts
                                if isinstance(item, ast.Constant) and isinstance(item.value, str))

    def visit_Assign(self, node):
        if node.value is None:  # A bare annotation creates no value.
            return
        if "__all__" in defined(node):
            self.export_items(node.value)
        self.generic_visit(node)

    visit_AnnAssign = visit_AugAssign = visit_Assign

    def visit_Call(self, node):
        fn = node.func
        if (isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name)
                and fn.value.id == "__all__" and len(node.args) == 1):
            arg = node.args[0]
            if fn.attr == "extend":
                self.export_items(arg)
            elif fn.attr == "append" and isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                self.exports.append(arg)
        self.generic_visit(node)


class Repository:
    def __init__(self, index, folders, problems):
        self.folders, self.problems = folders, problems
        self.bindings = {mod: ModuleBindings(index, mod) for mod in index.trees}
        self.packages = {mod for mod, path in index.paths.items() if path.endswith("/__init__.py")}
        # Namespace packages need no __init__.py.
        for mod in index.trees:
            while "." in mod:
                mod = mod.rpartition(".")[0]
                self.packages.add(mod)
        self.modules = self.packages | self.bindings.keys()

    def has(self, module, name):
        if module + "." + name in self.modules:
            return True
        if name == "__path__" and module in self.packages:
            return True
        if name in ("__name__", "__doc__", "__package__", "__loader__", "__spec__", "__dict__", "__file__"):
            return True
        scope = self.bindings.get(module)
        return scope is not None and (name in scope.names or name in scope.dynamic
                                      or name in ("__cached__", "__builtins__"))

    def check(self, path, node, kind, module, name=None):
        if self.problems is None or module.partition(".")[0] not in self.folders:
            return
        if module not in self.modules or (name is not None and not self.has(module, name)):
            missing = module if name is None else module + "." + name
            self.problems.append(f"{path}:{node.lineno} unresolved {kind} {missing}")

    def check_import(self, path, source, node):
        # Validate the individual aliases before edges() groups them by
        # bound name. Even two imports as the same name must both succeed.
        if self.problems is None:
            return
        if isinstance(node, ast.Import):
            for alias in node.names:
                self.check(path, alias, "import", alias.name)
            return
        package = source if source in self.packages else source.rpartition(".")[0]
        try:
            module = resolve_name("." * node.level + (node.module or ""), package)
        except ImportError:
            self.problems.append(f"{path}:{node.lineno} invalid relative import {ast.unparse(node)}")
            return
        for alias in node.names:
            self.check(path, alias, "import", module, None if alias.name == "*" else alias.name)


class References(ast.NodeVisitor):
    def __init__(self, index, module, repo):
        self.index, self.module = index, module
        self.repo = repo
        self.path = index.paths[module]
        self.in_body = False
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
        for item in self.repo.bindings[self.module].exports:
            self.repo.check(self.path, item, "__all__", self.module, item.value)
        # Initialization expressions see only bindings already executed.
        for stmt in node.body:
            self.visit(stmt)
            for name in defined(stmt):
                self.env[name] = f"{self.module}::{name}"

    def visit_Import(self, node):
        self.repo.check_import(self.path, self.module, node)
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

    @contextmanager
    def type_scope(self, node):
        params = getattr(node, "type_params", ())
        if not params:
            yield
            return
        saved = self.env, self.closure, self.locals
        shadow = dict.fromkeys(p.name for p in params)
        self.env = self.env | shadow
        self.closure = self.closure | shadow
        self.locals = self.locals | shadow.keys()
        for param in params:
            self.visit(param)
        yield
        self.env, self.closure, self.locals = saved

    def visit_FunctionDef(self, node):
        # Defaults and decorators are outside the type parameter scope.
        for expr in (*getattr(node, "decorator_list", ()), *node.args.defaults, *node.args.kw_defaults):
            if expr is not None:
                self.visit(expr)
        with self.type_scope(node):
            for arg in ast.iter_child_nodes(node.args):
                if isinstance(arg, ast.arg):
                    self.visit(arg)
            if getattr(node, "returns", None):
                self.visit(node.returns)
            self.function_body(node)

    visit_AsyncFunctionDef = visit_Lambda = visit_FunctionDef

    def function_body(self, node):
        scope = Locals(self.index, self.module)
        scope.visit(node.args)
        body = [node.body] if isinstance(node, ast.Lambda) else node.body
        for stmt in body:
            scope.visit(stmt)
        saved = self.env, self.closure, self.branch, self.locals, self.in_body
        self.in_body = True
        self.branch = None
        self.locals = self.locals | (scope.names.keys() - scope.outer)
        self.env = self.closure | {k: v for k, v in scope.names.items() if k not in scope.outer}
        self.closure = self.env
        for stmt in body:
            self.visit(stmt)
        self.env, self.closure, self.branch, self.locals, self.in_body = saved

    def visit_ClassDef(self, node):
        for decorator in node.decorator_list:
            self.visit(decorator)
        with self.type_scope(node):
            for base in (*node.bases, *node.keywords):
                self.visit(base)
            saved = self.env, self.owner
            self.env = self.env.copy()
            self.owner = (self.owner + "." + node.name).lstrip(".")
            for child in node.body:
                self.visit(child)
                for name in defined(child):
                    self.env[name] = f"{self.module}::{self.owner}.{name}"
            self.env, self.owner = saved

    def visit_TypeAlias(self, node):
        with self.type_scope(node):
            self.visit(node.value)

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
        if name and mod in self.repo.modules:
            if mod + "." + name in self.repo.modules:
                return mod + "." + name
            if not self.repo.has(mod, name.split(".")[0]):
                return "unbound " + origin
        return origin

    def visit_Assign(self, node):
        # An assignment such as A = A.factory() still reads the old alias.
        self.visit(node.value)
        for target in node.targets:
            self.visit(target)

    def visit_AnnAssign(self, node):
        if node.value is not None:
            self.visit(node.value)
        if node.value is not None or not isinstance(node.target, ast.Name):
            self.visit(node.target)
        self.visit(node.annotation)

    def visit_NamedExpr(self, node):
        self.visit(node.value)
        self.visit(node.target)

    def visit_Name(self, node):
        if not isinstance(node.ctx, ast.Load):
            if self.env.get(node.id) in self.repo.modules:
                self.env[node.id] = None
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
        if origin in self.repo.modules:
            root = origin
        elif (node.id not in self.locals and node.id in self.own
              and (self.in_body or self.repo.bindings[self.module].counts[node.id] == 1)
              and self.index.bindings[self.module].get(node.id) == origin == f"{self.module}::{node.id}"):
            root = origin
        self.uses[node] = Use(node, origin, node.id, root)

    def visit_Attribute(self, node):
        self.visit(node.value)
        base = self.uses.get(node.value)
        if not base:
            return
        if base.origin in self.repo.modules:
            self.repo.check(self.path, node, "attribute", base.origin, node.attr)
        if self.owner and isinstance(node.value, ast.Name) and node.value.id in ("self", "cls"):
            origin = f"{self.module}::{self.owner}.{node.attr}"
        elif "::" not in base.origin and not base.origin.startswith(("unbound ", "local ")):
            sub = base.origin + "." + node.attr
            origin = sub if sub in self.repo.modules else self.lookup(base.origin + "::" + node.attr)
        else:
            origin = base.origin + "." + node.attr
        self.uses.pop(node.value, None)
        self.uses[node] = Use(node, origin, base.spelling + "." + node.attr, base.root)


def references(index, folders=(), problems=None):
    repo = Repository(index, folders, problems)
    uses, checks = {}, {}
    for mod, tree in index.trees.items():
        visitor = References(index, mod, repo)
        visitor.visit(tree)
        uses.update(visitor.uses)
        checks.update(visitor.checks)
    return uses, checks


def command_callback(node, uses):
    """Check both the decorator as written and its origin through imports."""
    if not isinstance(node, FUNCTIONS):
        return False
    for decorator in node.decorator_list:
        fn = decorator.func if isinstance(decorator, ast.Call) else decorator
        if isinstance(fn, ast.Attribute) and fn.attr == "command":
            return True
        if fn in uses:
            use = uses[fn]
            if (use.origin.replace("::", ".").endswith((".command", ".app_commands.context_menu"))
                    or use.spelling == "app_commands.context_menu"):
                return True
    return False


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
