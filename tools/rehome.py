"""python tools/rehome.py MANIFEST [--apply] [--json FILE]

Run at the checkout root containing both apps/ and cocbot/. Use moved.py whole-file lines only, e.g.
    apps/discord_bot/example.py -> apps/discord_bot/posts/example.py
Preview by default. JSON gives every source edit at its BEFORE line, including
imports. Inside the checkout only a previous plan may be overwritten.
Resolve all refusals before writing. Use a clean tree and keep BEFORE
for the independent checks. In a checkout, scan only files listed by git ls-files.
No application code runs. Exit 2 on refusal.

Move ordinary UTF-8 Python modules within importable trees. Keep local names,
including re-exports. Resolve relative imports in both locations. Use AST
positions to splice the original text and compile the result before writing.
Keep BOMs, line endings, comments and untouched spans. Split mixed imports in
place, using a semicolon on shared lines. Splitting an import between destinations
may change layout and which statement carries a trailing comment.
Refuse package initializers, ambiguous
package attributes, collisions, script entry points and unrepresentable
qualified references. All sources absent and all targets present counts as
already done. A partial move needs inspection. Writes are not transactional.
Refuse sibling lookups through a root import that may lose a loading side
effect, including from-imports and aliases. Remove emptied source folders.

Review every reported literal. Rewrite patch targets, import_module and
getLogger literals, repository maps, structural tests and Markdown code paths.
Translate existing exceptions only. Historical selfcheck manifests describe
old Git trees and stay frozen. Check by hand lists remaining full spellings
in comments, strings and other text. Fragments of a dotted path inside strings
are neither rewritten nor listed. It cannot find reflection, shadowing at
runtime, implicit star exports or computed commands.
Review __file__, import effects, implicit logger names and restart dispatch
by hand. A path-checked suffix asserts your own verification, never ours.
moved.py lists literal module renames for review and flags other literal changes.
"""
import argparse
import ast
from collections import defaultdict
from importlib.util import resolve_name
import io
import json
import keyword
import os
from pathlib import Path
import re
import subprocess
import tokenize

from bindings import References, Repository, literal
from docs_check import CODE_SPAN, FENCE
from imports import PROJECT, Index, module_name
from layers import reject_engine_exceptions
from packages import FIRST, GAMES, LAUNCHERS

ROOTS = (*PROJECT, "tests", "tools", "scripts")
SKIP = {".git", ".venv", "venv", ".replay", ".pytest_cache", "__pycache__",
        "_scratch", "node_modules", ".mypy_cache", ".ruff_cache", "data/sheets",
        *(game.data for game in GAMES.values() if game != FIRST)}
SCAN = ("entry scan: main guards, shebangs, start commands, systemd, Docker, setup/pyproject, "
        "python scripts and -m in repository text (excluding configuration secrets, "
        "sheets, audit and local papers, environments, caches, scratch and recordings)")


def manifest(path):
    moves, ignored = {}, []
    for number, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line, comment, _ = raw.partition("#")
        if comment:
            ignored.append(number)
        line = line.strip()
        if not line:
            continue
        pair = line.removesuffix(" path-checked").rstrip().split("->")
        if len(pair) != 2 or "::" in line or line.startswith(("+", "-", "~")):
            raise ValueError(f"line {number}: only whole-module moves accepted: {line}")
        old, new = (p.strip() for p in pair)
        for name in (old, new):
            parts = name.removesuffix(".py").split("/")
            if any(part.lower() in SKIP for part in parts[:-1]):
                raise ValueError(f"skipped module path {name}")
            if (not name.endswith(".py") or len(parts) < 2 or parts[-1] == "__init__"
                    or parts[0].lower() in {"data", "docs"}
                    or any(not s.isidentifier() or keyword.iskeyword(s) for s in parts)):
                raise ValueError(f"line {number}: invalid module path {name}")
            p = Path(name)
            if p.resolve() != Path.cwd() / name or any(
                    q.is_symlink() or q.is_junction() for q in (p, *p.parents)):
                raise ValueError(f"line {number}: unsafe path {name}")
        if Path(old) in map(Path, moves) or Path(new) in map(Path, moves.values()) or Path(old) == Path(new):
            raise ValueError(f"line {number}: duplicate source, shared target or self move: {line}")
        moves[old] = new
    if set(moves) & set(moves.values()):
        raise ValueError("move target exists as another source")
    return moves, ignored


def packages(moves, files):
    """Check the final namespace, including collisions between two planned files."""
    create, remove = set(), set()
    for old, new in moves.items():
        if Path(new).exists():
            raise ValueError(f"target exists: {new}")
        if not Path(old).is_file():
            raise ValueError(f"missing source: {old}")
        if Path(new).with_suffix("").exists():
            raise ValueError(f"module/package collision: {new}")
        for folder in Path(new).parents[:-1]:
            sibling = folder.with_suffix(".py").as_posix()
            if (Path(sibling).exists() and sibling not in moves) or sibling in moves.values():
                raise ValueError(f"module/package collision: {sibling} and {folder}/")
            if folder.exists() and not folder.is_dir():
                raise ValueError(f"blocked destination: {folder}")
            marker = folder / "__init__.py"
            if not marker.exists():
                create.add(marker.as_posix())
    parents = {q for p in moves for q in Path(p).parents[:-1]}
    remaining = {q for p in moves.values() for q in Path(p).parents}
    for folder in sorted(parents - remaining, key=lambda p: -len(p.parts)):
        marker = folder / "__init__.py"
        if marker.as_posix() not in files or any(
                p != marker and p.as_posix() not in moves and p.name != "__pycache__"
                and (p / "__init__.py").as_posix() not in remove for p in folder.iterdir()):
            continue
        text = marker.read_text(encoding="utf-8-sig")
        tree = ast.parse(text)
        if not text.strip() or (len(tree.body) == 1 and ast.get_docstring(tree) is not None):
            remove.add(marker.as_posix())
    return sorted(create), sorted(remove)


def texts():
    # A linked worktree has a .git file. Source exports and selfcheck fixtures
    # have neither a file nor a directory there and use the ordinary walk.
    tracked = None
    if Path(".git").exists():
        try:
            result = subprocess.run(["git", "ls-files", "-z"], capture_output=True, timeout=30)
        except FileNotFoundError:
            raise ValueError("git is required to list tracked files in this checkout.") from None
        if result.returncode:
            raise ValueError("git ls-files failed: " + os.fsdecode(result.stderr).strip())
        tracked = {Path(os.fsdecode(name)) for name in result.stdout.split(b"\0") if name}
        tracked.update(parent for path in tuple(tracked) for parent in path.parents)

    def fail(error):
        raise error

    for folder, dirs, names in os.walk(".", onerror=fail):
        def included(name):
            p = Path(folder, name)
            return ((tracked is None or p in tracked)
                    and not name.lower().startswith(".env") and not name.lower().endswith((".env", ".settings", "-data"))
                    and name not in SKIP and p.as_posix() not in SKIP
                    and not p.is_symlink() and not p.is_junction())

        dirs[:] = sorted(d for d in dirs if included(d))
        for name in sorted(names):
            if not included(name):
                continue
            path = Path(folder, name)
            if path.suffix.lower() in {".pdf", ".sqlite3", ".db", ".pyc", ".xls", ".xlsx", ".log"}:
                continue
            data = path.read_bytes()
            if b"\0" not in data:
                yield path.as_posix(), data.decode("utf-8", errors="surrogateescape")


def entry_points(index, paths, names, files):
    problems = []
    for path in paths:
        tree = index.trees[module_name(path)]
        if (module_name(path) in LAUNCHERS or path.endswith("/__main__.py")
                or files[path].startswith("#!")):
            problems.append(path)
        for n in ast.walk(tree):
            if isinstance(n, ast.Compare) and any(literal(x) == "__main__" for x in (n.left, *n.comparators)):
                problems.append(f"{path}:{n.lineno} main guard")
    for file, text in files.items():
        if file.startswith("docs/audit/"):
            continue  # Historical descriptions of Python files aren't launch instructions.
        name = Path(file).name.lower()
        config = (name.startswith(("dockerfile", "containerfile", "procfile", "setup.", "pyproject."))
                  or name.endswith((".service", ".socket", ".timer", ".dockerfile")))
        script = name.endswith((".cmd", ".sh", ".bat", ".ps1")) or name in ("start", "run", "makefile")
        lines = text.splitlines()
        for lineno, line in enumerate(lines, 1):
            normalized = line.replace("\\", "/")
            for m in names.finditer(normalized):
                prefix = normalized[:m.start()].lower()
                suffix = normalized[m.end():]
                if suffix.startswith("::") or suffix.lstrip().startswith("->"):
                    continue
                if lineno > 1 and not prefix.strip(" \t'\""):
                    previous = lines[lineno-2].rstrip()
                    if previous.endswith(("\\", ",", "\x60")):
                        prefix = previous.rstrip("\\\x60").lower() + " " + prefix
                if (config or re.search(r"(?:^|\W)-m[\s,'\x22\[]*$|execstart|entrypoint|run_module|run_path|"
                                        r"\b(?:uvicorn|gunicorn)\b|(?:^|['\x22])start\b", prefix)
                        or (m.group() in paths and (script or re.search(
                            r"\bpython(?:w|[0-9.]*)?\b|(?<![\w.])py\b|sys\.executable|(?:^|\s)\./$", prefix)))):
                    problems.append(f"{file}:{lineno} {m.group()}")
    if problems:
        raise ValueError("script or start command: " + ", ".join(sorted(set(problems))))


def pattern(keys):
    return re.compile(r"(?<![\w.])(?:" + "|".join(map(re.escape, sorted(keys, key=len, reverse=True))) + r")(?!\w)")


class Source:
    """AST columns are UTF-8 byte offsets. Token columns count characters."""
    def __init__(self, path, text):
        self.path, self.text = path, text.removeprefix("\ufeff")
        self.bom = text[:len(text) - len(self.text)]
        self.lines = self.text.split("\n")
        self.starts = [0]
        for line in self.lines:
            self.starts.append(self.starts[-1] + len(line) + 1)
        self.newline = "\r\n" if "\r\n" in text else "\n"
        self.edits = []
        self.hand = set()

    def pos(self, node, end=False):
        n, col = (node.end_lineno, node.end_col_offset) if end else (node.lineno, node.col_offset)
        return self.starts[n-1] + len(self.lines[n-1].encode()[:col].decode())

    def edit(self, start, stop, value, kind, line):
        if self.text[start:stop] != value:
            self.edits.append((start, stop, value, kind, line))

    def finish(self, report):
        out, last = [self.bom], 0
        for start, stop, value, kind, line in sorted(self.edits):
            if start < last:
                raise ValueError(f"{self.path}:{line} overlapping edits")
            out.extend((self.text[last:start], value))
            report.append(dict(file=self.path, line=line, kind=kind, old=self.text[start:stop], new=value))
            last = stop
        return "".join(out) + self.text[last:]

    def check(self, line, snippet, names):
        for i, row in enumerate(snippet.splitlines()):
            for m in names.finditer(row.replace("\\", "/")):
                self.hand.add((self.path, line+i, m.group()))


def relative(base, package, was_relative):
    if not was_relative:
        return base
    bits = package.split(".")
    while bits:
        head = ".".join(bits)
        if base == head or base.startswith(head + "."):
            return "." * (package.count(".") + 2 - len(bits)) + base[len(head):].lstrip(".")
        bits.pop()
    return base


def rewrite_import(src, stmt, moves, package, destination):
    """Change only the module tokens, alias names and separators between runs."""
    start = src.pos(stmt)
    line = stmt.lineno
    indent = src.text[src.starts[line-1]:start]
    tail = src.text[src.pos(stmt, True):src.starts[stmt.end_lineno]].strip()
    separator = "; " if indent.strip() or tail.startswith(";") else src.newline + indent
    plain = isinstance(stmt, ast.Import)
    if not plain:
        original = "." * stmt.level + (stmt.module or "")
        base = resolve_name(original, package)
        head = src.text[start:src.pos(stmt.names[0])]
        match = re.search(r"from\s+(.+?)\s+import\b", head, re.S)
        if not match:
            raise ValueError(f"{src.path}:{line} unsupported import header")
        grouped = "(" in head[match.end():].split("#")[0]
    last = None
    for alias in stmt.names:
        at, end = src.pos(alias), src.pos(alias, True)
        name = alias.name
        if plain:
            new = moves.get(name, name)
            prefix = new != name
            if prefix and not alias.asname and name.partition(".")[0] != new.partition(".")[0]:
                raise ValueError(f"{src.path}:{line} plain import changes root binding: {name}")
        else:
            child = base + "." + name
            if child in moves:
                parent, _, new = moves[child].rpartition(".")
            else:
                parent, new = moves.get(base, base), name
            prefix = relative(parent, destination, stmt.level)
            if parent == base and package == destination:
                prefix = original
            if last is None and prefix != original:
                src.edit(start+match.start(1), start+match.end(1), prefix, "import", line)
        if new != name:
            suffix = " as " + name if not plain and not alias.asname else ""
            body = src.text[at:end]
            length = len(re.split(r"\s+as\b", body, maxsplit=1)[0])
            src.edit(at, at+length, new+suffix, "import", alias.lineno)
        if last is not None and prefix != last:
            gap = src.text[previous:at]
            comma = gap.index(",")
            if not plain and grouped:
                opener = f"from {prefix} import ("
                rest = gap[comma+1:]
                if "\n" in rest and separator != "; ":
                    # Leave the preceding alias's comment beside it.
                    rest = rest[:rest.rfind("\n")+1] + indent + opener
                else:
                    rest = separator + opener + rest
                split = ",)" + rest
            else:
                split = separator + ("import " if plain else f"from {prefix} import ")
            src.edit(previous+comma, at, split, "split import", alias.lineno)
        previous, last = end, prefix


class Uses(References):
    """Collect only chains rooted in actual imports, using the checker's scopes."""
    def __init__(self, index, module, repo, src, moves):
        super().__init__(index, module, repo)
        self.src, self.moves = src, moves

    def check_plain_imports(self, tree):
        # A plain import binds only the root. Rewriting it can stop loading
        # a sibling that was available as a side effect of the old import.
        moved = {edge.target for edge in self.index.edges
                 if edge.source == self.module and edge.target in self.moves}
        roots = {m.partition(".")[0] for m in moved}
        if not roots:
            return
        explicit = {a.name for n in tree.body if isinstance(n, ast.Import)
                    for a in n.names if not a.asname and "." in a.name}
        explicit.update(moved)
        for node, use in self.uses.items():
            if use.root not in roots or not use.spelling.startswith(use.root + "."):
                continue
            if any(use.spelling == m or use.spelling.startswith(m + ".") for m in explicit):
                continue
            raise ValueError(f"{self.path}:{node.lineno} plain import may stop loading {use.spelling}")

    def visit_Attribute(self, node):
        super().visit_Attribute(node)
        use = self.uses.get(node)
        if not use or use.origin not in self.moves or not use.root:
            return
        if use.origin != use.root + "." + use.spelling.partition(".")[2]:
            return  # an unrelated re-export already preserving its attribute
        new = self.moves[use.origin]
        if not new.startswith(use.root + "."):
            raise ValueError(f"{self.path}:{node.lineno} cannot qualify {new} through {use.root}")
        replacement = new[len(use.root)+1:].split(".")
        parts = use.spelling.split(".")[1:]
        first = node
        while len(parts) > 1 and parts[0] == replacement[0] and len(replacement) > 1:
            parts.pop(0)
            replacement.pop(0)
        for _ in parts[1:]:
            first = first.value
        start = self.src.pos(first, True) - len(first.attr)
        end = self.src.pos(node, True)
        if "#" in self.src.text[start:end]:
            raise ValueError(f"{self.path}:{node.lineno} comment within changing attribute")
        self.src.edit(start, end, ".".join(replacement), "attribute", node.lineno)


def check_packages(repo, moves):
    for module in (*moves, *moves.values()):
        parent, _, name = module.rpartition(".")
        scope = repo.bindings.get(parent)
        if not scope:
            continue
        if (name in scope.dynamic or "*" in scope.names or
                name in scope.names and (scope.names[name] != module or scope.counts[name] != 1)):
            raise ValueError(f"{parent.replace('.', '/')}/__init__.py: ambiguous package binding for {name}")


def target(value, moves):
    head = value.partition("::")[0]
    if not all(part.isidentifier() for part in head.split(".")):
        return
    for old, new in moves.items():
        if head == old or head.startswith(old + "."):
            return new + value[len(old):]


def string_calls(nodes, uses, moves, package, destination):
    """Only the target argument of a recognized call, never its other strings."""
    aliases = defaultdict(set)
    for n in nodes:
        if isinstance(n, ast.Assign) and n.value in uses:
            for left in n.targets:
                if isinstance(left, ast.Name):
                    aliases[left.id].add(uses[n.value].origin.replace("::", "."))
    for n in nodes:
        if not isinstance(n, ast.Call) or not isinstance(n.func, (ast.Attribute, ast.Name)):
            continue
        spelling = ast.unparse(n.func)
        use = uses.get(n.func)
        name = use.origin.replace("::", ".") if use else spelling
        root, dot, rest = spelling.partition(".")
        if len(aliases[root]) == 1 and name.startswith(("local ", "unbound ", "tools.", "tests.")):
            name = next(iter(aliases[root])) + dot + rest
        kw = {k.arg: k.value for k in n.keywords}
        obj = n.args[0] if n.args else kw.get("target", kw.get("in_dict", kw.get("name")))
        value = literal(obj)
        if not value:
            continue
        kind = ""
        if name == "importlib.import_module" or spelling == "importlib.import_module":
            kind = "import_module"
            if value.startswith("."):
                arg = n.args[1] if len(n.args) > 1 else kw.get("package")
                base = literal(arg)
                if isinstance(arg, ast.Name) and arg.id == "__package__":
                    base = package
                if not base:
                    continue
                absolute = resolve_name(value, base)
                if absolute in moves or base == package and package != destination:
                    yield obj, moves.get(absolute, absolute), kind
                continue
        elif name == "logging.getLogger" or spelling == "logging.getLogger":
            kind = "getLogger"
        elif (name.split(".")[-1] in {"patch", "setattr", "delattr"}
              or name.endswith(("patch.object", "patch.dict", "patch.multiple"))
              or spelling.endswith((".patch", ".setattr", ".delattr")) or spelling == "patch"):
            kind = "patch"
        if kind and (new := target(value, moves)):
            yield obj, new, kind


def mapped_strings(src, tree, files, moves, retired):
    for stmt in tree.body:
        if not isinstance(stmt, ast.Assign) or not isinstance(stmt.targets[0], ast.Name):
            continue
        label = stmt.targets[0].id
        if src.path == "tools/packages.py" and label == "INTENDED":
            for k, v in zip(stmt.value.keys, stmt.value.values):
                old, package = literal(k), literal(v)
                if not old:
                    continue
                if old in retired:
                    yield k, None, "drop package map"
                elif old in files:
                    new = files[old]
                    rel = new.removeprefix("apps/discord_bot/").removeprefix("cocbot/").removeprefix("engine/")
                    physical, sep, _ = rel.partition("/")
                    if sep and package and physical == package.partition("/")[0]:
                        yield k, None, "drop package map"
                    else:
                        yield k, new, "package map"
        elif src.path == "tests/test_questions.py" and label == "EXCEPTIONS":
            for k in stmt.value.keys:
                for old, new in files.items():
                    if old.startswith(("apps/discord_bot/", "engine/discord/")) and literal(k) == Path(old).stem:
                        yield k, Path(new).stem, "question stem"
        elif (src.path.startswith("tools/") and label.isupper()
              and (isinstance(stmt.value, (ast.Dict, ast.Set)) or "ALLOW" in label or "MAP" in label)):
            for n in ast.walk(stmt.value):
                if value := literal(n):
                    if new := files.get(value) or target(value, moves):
                        yield n, new, "map"


def rewrite_strings(src, nodes, changes, names):
    for n in nodes:
        if not (value := literal(n)):
            continue
        start, end = src.pos(n), src.pos(n, True)
        if n not in changes:
            src.check(n.lineno, value, names)
            continue
        new, kind = changes[n]
        if new is None:
            line = src.lines[n.lineno-1]
            if not re.fullmatch(r"\s*['\x22][^'\x22]+['\x22]\s*:\s*['\x22][^'\x22]+['\x22],?\s*", line):
                raise ValueError(f"{src.path}:{n.lineno} expected one package mapping per line")
            src.edit(src.starts[n.lineno-1], min(len(src.text), src.starts[n.lineno]), "", kind, n.lineno)
        elif new != value:
            token = src.text[start:end]
            if value not in token or token.count(value) != 1:
                src.check(n.lineno, value, names)
                continue
            src.edit(start, end, token.replace(value, new), kind, n.lineno)


def python_file(src, index, repo, paths, moves, names, retired):
    mod = module_name(src.path)
    tree = index.trees[mod]
    package = mod if src.path.endswith("/__init__.py") else mod.rpartition(".")[0]
    destination = moves[mod].rpartition(".")[0] if mod in moves else package
    visitor = Uses(index, mod, repo, src, moves)
    visitor.visit(tree)
    nodes = list(ast.walk(tree))
    visitor.check_plain_imports(tree)
    for item in repo.bindings[mod].exports:
        if mod + "." + item.value in moves or index.bindings[mod].get(item.value) in moves:
            src.hand.add((src.path, item.lineno, "__all__ " + item.value))
    changes = {n: (new, kind) for n, new, kind in string_calls(nodes, visitor.uses, moves, package, destination)}
    for n, new, kind in mapped_strings(src, tree, paths, moves, retired):
        changes[n] = (new, kind)
    for n in nodes:
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            rewrite_import(src, n, moves, package, destination)
        elif isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add) and literal(n.left) and literal(n.right):
            src.check(n.lineno, n.left.value + n.right.value, names)
        elif (src.path == "tests/test_roll_outcome.py" and "cocbot/pulp/augment.py" in paths
              and isinstance(n, ast.Call) and ast.unparse(n.func) == "node.module.endswith"
              and n.args and literal(n.args[0]) == "augment"):
            changes[n.args[0]] = (Path(paths["cocbot/pulp/augment.py"]).stem, "outcome stem")
        elif (src.path == "tools/lift_imports.py" and isinstance(n, ast.Compare)
              and ast.unparse(n.left) in ("e.source", "mod")):
            for arg in n.comparators:
                if literal(arg) in moves:
                    changes[arg] = (moves[arg.value], "restart map")
        elif src.path in {"tests/test_hp_writer.py", "tests/test_roll_outcome.py", "tests/test_sheet_outbox.py"}:
            if literal(n) in paths:
                changes[n] = (paths[n.value], "structural test")
        elif mod in moves and isinstance(n, ast.Name) and n.id == "__file__":
            src.hand.add((src.path, n.lineno, "__file__"))
    rewrite_strings(src, nodes, changes, names)
    for t in tokenize.generate_tokens(io.StringIO(src.text).readline):
        if t.type == tokenize.COMMENT:
            src.check(t.start[0], t.string, names)


def other_file(src, paths, moves, names, shifts):
    markdown = src.path.lower().endswith(".md") and not src.path.startswith("docs/audit/")
    allowed = src.path in ("tools/layers_allowed.txt", "tools/patch_targets_allowed.txt")
    data = src.path.startswith("tools/selfcheck/") and not src.path.startswith("tools/selfcheck/manifests/")
    fenced = False
    for i, line in enumerate(src.lines, 1):
        if markdown and FENCE.match(line):
            fenced = not fenced
        spans = [m.span(2) for m in CODE_SPAN.finditer(line)] if markdown else []
        offset = src.starts[i-1]
        if src.path == "tools/patch_targets_allowed.txt" and (site := re.match(r"(\S+\.py):(\d+)", line)):
            path, number = site.group(1), int(site.group(2))
            delta = sum(d for n, d in shifts[path] if n <= number)
            if delta:
                src.edit(offset+site.start(2), offset+site.end(2), str(number+delta), "patch site", i)
        for m in names.finditer(line):
            key = m.group()
            if key in paths and markdown and (fenced or any(a <= m.start() < b for a, b in spans)):
                kind = "doc"
            elif (allowed or data) and "#" not in line[:m.start()]:
                kind = "allow-list" if allowed else "selfcheck data"
            else:
                src.hand.add((src.path, i, key))
                continue
            src.edit(offset+m.start(), offset+m.end(), paths.get(key) or moves[key], kind, i)


def plan(paths, report, manifest_path, json_path):
    moves = {module_name(k): module_name(v) for k, v in paths.items()}
    names = pattern([*paths, *moves])
    exclude = {p.resolve() for p in (manifest_path, json_path) if p}
    files = {p: s for p, s in texts() if Path.cwd() / p not in exclude}
    for path in paths.keys() - files.keys():
        raise ValueError(f"skipped module path {path}")
    create, remove = packages(paths, files)
    report.update(create=create, remove=remove)
    roots = set(ROOTS) | {p.split("/")[0] for p in paths}
    # Do not let the import scan reopen excluded Python files.
    modules = {module_name(p): p for p in sorted(files) if p.endswith(".py") and p.partition("/")[0] in roots}
    index = Index(Path("."), paths=modules)
    entry_points(index, paths, names, files)
    repo = Repository(index, (), None)
    check_packages(repo, moves)
    output, shifts = {}, defaultdict(list)
    code = set(index.paths.values())
    stems = {Path(p).stem for p in paths}
    for path in sorted(files, key=lambda p: (p not in code, p)):
        text = files[path]
        if (path not in paths and not any(s in text for s in stems)
                and path not in ("tools/patch_targets_allowed.txt", "tools/packages.py")):
            continue
        src = Source(path, text)
        if path in code:
            python_file(src, index, repo, paths, moves, names, remove)
        else:
            other_file(src, paths, moves, names, shifts)
        report["hand"].extend(sorted(src.hand))
        if src.edits or path in paths:
            result = src.finish(report["edits"])
            if path in code:
                compile(result.encode(), path, "exec")
                for a, b, new, kind, line in src.edits:
                    shifts[path].append((line, new.count("\n") - src.text[a:b].count("\n")))
            if path == "tools/layers_allowed.txt":
                reject_engine_exceptions(result.splitlines())
                if "#" not in result:
                    result = src.newline.join(sorted(result.splitlines())) + (src.newline if result.endswith("\n") else "")
            output[paths.get(path, path)] = result.encode("utf-8", errors="surrogateescape")
    for marker in create:
        output[marker] = b""
    return output


def show(report):
    print(SCAN)
    if report["ignored"]:
        print("ignored # comments on lines", *report["ignored"])
    if report["done"]:
        print("nothing to do")
        return
    print("apply" if report["apply"] else "preview")
    for old, new in report["moves"].items():
        print("move", old, "->", new)
    for key in ("create", "remove"):
        for path in report[key]:
            print(key, path)
    imports = defaultdict(list)
    for row in report["edits"]:
        if row["kind"] in ("import", "split import", "attribute"):
            imports[row["file"]].append(row["line"])
    for file, lines in imports.items():
        print("code", file + ":" + ",".join(map(str, sorted(set(lines)))))
    strings = defaultdict(list)
    for row in report["edits"]:
        if row["kind"] not in ("import", "split import", "attribute"):
            key = row["kind"], row["file"], row["old"].strip(), row["new"]
            strings[key].append(str(row["line"]))
    for (kind, file, old, new), lines in strings.items():
        print(f"{kind} {file}:{','.join(lines)} {old} -> {new or '(remove)'}")
    print("check by hand" + ("" if report["hand"] else " (none)"))
    for path, line, key in report["hand"]:
        print(f"{path}:{line} {key}")


def apply(paths, output, report):
    for name, data in output.items():
        file = Path(name)
        file.parent.mkdir(parents=True, exist_ok=True)
        if name in paths.values() or name in report["create"]:
            with file.open("xb") as f:
                f.write(data)
        else:
            file.write_bytes(data)
    for name in [*paths, *report["remove"]]:
        Path(name).unlink()
    parents = {folder for path in paths for folder in Path(path).parents[:-1]}
    for folder in sorted(parents, key=lambda p: -len(p.parts)):
        if not any(folder.iterdir()):
            folder.rmdir()


def follow_up(path):
    print(f"""Next, in order
python tools/moved.py BEFORE . "{path}"
python tools/patch_targets.py .
# Only for reviewed path changes or removals, never new exceptions
# python tools/layers.py . --write-allowed
python tools/layers.py . --check
python tools/cold_start.py . --json commands.json
# Compare commands.json with BEFORE
python -m pytest -q tests/test_docs.py
python -m pytest -q
python tools/replay/replay.py . .replay/after.jsonl
python tools/replay/diff.py .replay/before.jsonl .replay/after.jsonl""")


def check_json(path, manifest_path):
    target = path.resolve()
    if (target == manifest_path.resolve() or path.suffix.lower() == ".py" or path.is_symlink()
            or any(p.lower().startswith(".env") or p.lower().endswith((".env", ".settings")) for p in target.parts)):
        raise ValueError("unsafe JSON output path")
    if target.is_relative_to(Path.cwd()) and target.exists():
        try:
            previous = json.loads(path.read_bytes())
        except ValueError:
            previous = None
        if not (isinstance(previous, dict) and previous.get("scan") == SCAN
                and isinstance(previous.get("moves"), dict)
                and all(isinstance(previous.get(k), list) for k in ("ignored", "edits", "hand", "create", "remove"))
                and all(isinstance(previous.get(k), bool) for k in ("apply", "done"))):
            raise ValueError(f"not a rehome plan: {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    try:
        if Path("__init__.py").exists() or not all(Path(r).is_dir() for r in ("apps", FIRST.rules)):
            raise ValueError("run in the top folder of the checkout, not inside a package")
        paths, ignored = manifest(args.manifest)
        done = all(not Path(a).exists() and Path(b).is_file() for a, b in paths.items())
        report = dict(moves=paths, ignored=ignored, apply=args.apply, done=done,
                      scan=SCAN, edits=[], hand=[], create=[], remove=[])
        if args.json:
            check_json(args.json, args.manifest)
        output = {} if done else plan(paths, report, args.manifest, args.json)
        if args.json:
            args.json.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
        show(report)
        if args.apply and not done:
            apply(paths, output, report)
            follow_up(args.manifest)
    except (OSError, ValueError, ImportError, SyntaxError, tokenize.TokenError, subprocess.TimeoutExpired) as exc:
        parser.exit(2, f"{SCAN}\nrefused: {exc}\n")


if __name__ == "__main__":
    main()
