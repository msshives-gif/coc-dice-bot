"""python tools/patch_targets.py DIR

Check patches and writes to project modules from tests and tools. A
module must bind the patched name and read it as a global somewhere in
that module. A read in a different module does not count. A read alone
does not prove the test ran it. List external, computed, instance,
patch.dict and patch.multiple targets for inspection. Class members
have no module-global read rule.

Follow literal patch, patch.object and setattr targets, import aliases
and simple assignments as in bindings.py. Aliases are collected per
file, so reusing one name for several modules can be ambiguous.
Each file and target pair in patch_targets_allowed.txt excuses one patch
without a global read. Exit 1 on a missing module,
missing name, unlisted suspect patch or unused allowance.
"""
import argparse
import ast
from collections import Counter, defaultdict
from functools import cache
from pathlib import Path
import re
import symtable

from bindings import WriteScan
from imports import PROJECT, edges, files

ALLOWED = Path(__file__).with_name("patch_targets_allowed.txt")
ROOTS = (*PROJECT, "scripts", "tests", "tools")


class PatchScan(WriteScan):
    def call(self, node):
        # Also recognize patch.object in snippets where patch is supplied
        # by a fixture instead of imported from unittest.mock.
        if isinstance(node.func, ast.Attribute):
            if node.func.attr in ("dict", "multiple"):
                if (ast.unparse(node.func.value).split(".")[-1] == "patch"
                        or "unittest.mock.patch" in self.objects(node.func.value)):
                    self.record(node, (), None)
                return
            if node.func.attr not in ("patch", "object", "setattr"):
                return
            if node.func.attr == "object" and isinstance(node.func.value, ast.Name) and node.func.value.id == "patch":
                self.aliases["patch"].add("unittest.mock.patch")
        super().call(node)

    def nodes(self, tree):
        """Keep the two passes over a large test file small."""
        relevant = {ast.Import, ast.ImportFrom, ast.Assign, ast.AnnAssign, ast.Call}
        pending, found = [tree], []
        while pending:
            node = pending.pop()
            if type(node) in relevant or (type(node) is ast.Attribute and type(node.ctx) is ast.Store):
                found.append(node)
            for field in node._fields:
                value = getattr(node, field, None)
                if type(value) is list:
                    pending.extend(v for v in value if isinstance(v, ast.AST))
                elif isinstance(value, ast.AST):
                    pending.append(value)
        return found


class Targets:
    def __init__(self, root):
        self.root = root
        self.paths = files(root, ROOTS)
        self.packages = {m.rpartition(".")[0] for m in self.paths}

    def resolve(self, origin):
        # WriteScan wants dotted paths. Follow re-exports lazily, once
        # the path has actually appeared as the owner of a patch.
        return origin

    @cache
    def symbols(self, module):
        path = self.root / self.paths[module]
        return symtable.symtable(path.read_bytes(), str(path), "exec")

    @cache
    def imports(self, module):
        tree = ast.parse((self.root / self.paths[module]).read_bytes())
        return {name: origin.replace("::", ".") for stmt in tree.body
                if isinstance(stmt, (ast.Import, ast.ImportFrom))
                for edge in edges(stmt, module, self.paths) for name, origin in edge.names.items()}

    def check(self, module, name, seen=frozenset()):
        if module.startswith("replay."):
            module = "tools." + module  # cross_version runs with tools/ on sys.path
        if module.split(".")[0] not in ROOTS or module in seen:
            return "inspect"
        if module not in self.paths:
            parent, _, part = module.rpartition(".")
            if parent in self.paths:
                alias = self.imports(parent).get(part)
                if alias:
                    return self.check(alias, name, seen | {module})
                table = self.symbols(parent)
                if part in table.get_identifiers():
                    for scope in table.lookup(part).get_namespaces():
                        if scope.get_type() == "class" and name in scope.get_identifiers():
                            return "ok"
                    return "inspect"
            if module in self.packages and module + "." + name in self.paths:
                return "inspect"
            return "missing module"
        table = self.symbols(module)
        if name not in table.get_identifiers() or not table.lookup(name).is_local():
            if module + "." + name in self.paths:
                return "inspect"
            return "missing name"

        def reads(scope):
            if name in scope.get_identifiers():
                symbol = scope.lookup(name)
                if symbol.is_global() and symbol.is_referenced():
                    return True
            return any(reads(child) for child in scope.get_children())

        return "ok" if reads(table) else "no global read"


def check(root):
    targets = Targets(root)
    writes, unresolved = defaultdict(list), set()
    for mod, path in targets.paths.items():
        if not path.startswith(("tests/", "tools/")):
            continue
        source = (root / path).read_bytes()
        # Skip files without a possible patch or attribute assignment.
        if not re.search(rb"patch|setattr|\.\s*[\w\x80-\xff]+\s*=(?!=)", source):
            continue
        tree = ast.parse(source, path)
        PatchScan(targets, targets.paths, mod, tree, writes, unresolved)
    allowed = Counter(key for s in ALLOWED.read_text(encoding="utf-8").splitlines()
                      if (key := s.partition("#")[0].strip()))
    failed = False
    for site in sorted(unresolved):
        print(site, "inspect dynamic or bulk target")
    for target, sites in sorted(writes.items()):
        module, name = target.split("::")
        result = targets.check(module, name)
        for site in sorted(sites, key=lambda s: int(s.rsplit(":", 1)[1])):
            key = f"{site} {module}.{name}"
            pair = f"{site.rsplit(':', 1)[0]} {module}.{name}"
            if result == "no global read" and allowed[pair]:
                allowed[pair] -= 1
                print("allowed", key, result)
            else:
                print(result, key)
                failed |= result not in ("ok", "inspect")
    for pair in sorted(allowed.elements()):
        print("stale:", pair)
        failed = True
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    raise SystemExit(check(parser.parse_args().root))
