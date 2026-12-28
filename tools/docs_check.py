"""Check that the project's Markdown pages point at things that exist.

For every tracked Markdown file at the repository root and under ``docs/`` (in a
git checkout the pages come from ``git ls-files``, so untracked local files are
never read; a tree that is not a checkout, such as an exported copy, holds only
tracked files and is walked):

* every relative link ``[text](target)`` resolves to a file or folder;
* every repository path written in backticks (``apps/...``, ``cocbot/...``, ``engine/...``,
  ``tests/...``, ``tools/...``, ``scripts/...``, ``data/...``, ``docs/...``)
  exists, unless it is on ``NOT_YET`` below;
* every ``path.py::name`` reference names a function, class or assignment
  defined in that file (``Class.method`` is looked up inside the class).

Run ``python tools/docs_check.py``: it prints one line per problem and exits
1 if there is any. ``tests/test_docs.py`` runs it with the suite.
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

if __package__:
    from .packages import RULES
else:
    from packages import RULES

ROOT = Path(__file__).resolve().parent.parent

# docs/AUDIT.md is the baseline audit of the original code: it names files that
# were removed on purpose.
SKIP_DIRS = ("docs/AUDIT.md",)

PREFIXES = ("apps", *RULES, "engine", "tests", "tools", "scripts", "data", "docs")

# Paths the pages name on purpose although they are not in a fresh clone:
# git-ignored local folders and files.
NOT_YET = frozenset({
    "data/sheets/",
    "data/sheets/standard.pdf",
    "data/sheets/pulp.pdf",
    "data/sheets/cjk.ttf",
    "data/coc_bot.sqlite3",
    "data/coc_journal.sqlite3",
    "data/test_bot.sqlite3",
    "data/test.sqlite3",
    "docs/pulp/",
})

LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
FENCE = re.compile(r"^\s*(```|~~~)")
CODE_SPAN = re.compile(r"(`+)(.+?)\1")
PATH = re.compile(
    r"(?<![\w./-])((?:%s)/[\w./*<>{}-]*)(::[A-Za-z_][\w.]*)?" % "|".join(PREFIXES)
)
LINE_SUFFIX = re.compile(r":\d+(?:[-–]\d+)?$")


def tracked_files() -> list[str] | None:
    """Paths git tracks under ROOT, or None when ROOT is not the top of a checkout."""
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=ROOT,
                             capture_output=True, text=True, check=True).stdout.strip()
        if not top or Path(top).resolve() != ROOT.resolve():
            return None
        listed = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT,
                                capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    return [name for name in listed.decode("utf-8").split("\0") if name]


def pages() -> list[Path]:
    tracked = tracked_files()
    if tracked is None:
        found = sorted(ROOT.glob("*.md")) + sorted((ROOT / "docs").rglob("*.md"))
    else:
        md = [name for name in tracked if name.endswith(".md") and (ROOT / name).is_file()]
        found = (sorted(ROOT / name for name in md if "/" not in name)
                 + sorted(ROOT / name for name in md if name.startswith("docs/")))
    return [p for p in found
            if not any(p.relative_to(ROOT).as_posix().startswith(s) for s in SKIP_DIRS)]


@lru_cache(maxsize=None)
def defined_names(path: Path) -> dict[str, set[str]]:
    """Top-level names of a module, and the names defined in each class."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: dict[str, set[str]] = {"": set()}

    def targets(node) -> list[str]:
        if isinstance(node, ast.Assign):
            out = []
            for t in node.targets:
                out += [n.id for n in ast.walk(t) if isinstance(n, ast.Name)]
            return out
        if isinstance(node, (ast.AnnAssign, ast.AugAssign)) and isinstance(node.target, ast.Name):
            return [node.target.id]
        return []

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names[""].add(node.name)
        names[""].update(targets(node))
        if isinstance(node, ast.ClassDef):
            inner = names.setdefault(node.name, set())
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    inner.add(sub.name)
                inner.update(targets(sub))
        if isinstance(node, (ast.If, ast.Try)):  # names defined under a guard
            for sub in ast.walk(node):
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    names[""].add(sub.name)
    return names


def check_path(raw: str, symbol: str | None) -> str | None:
    path = LINE_SUFFIX.sub("", raw.rstrip(".,;:)"))
    if any(ch in path for ch in "*<>") or "NNN" in path:
        return None  # a pattern, not a path
    if path in NOT_YET or path.rstrip("/") + "/" in NOT_YET:
        return None
    target = ROOT / path
    if not target.exists():
        # `data/sql/002` names a migration by its number
        if target.name.isdigit() and target.parent.is_dir() and any(
                p.name.startswith(target.name + "_") for p in target.parent.iterdir()):
            return None
        return f"no such path: {path}"
    if symbol:
        if target.suffix != ".py":
            return f"{path}{symbol}: not a Python file"
        parts = symbol[2:].split(".")
        names = defined_names(target)
        if parts[0] not in names[""]:
            return f"{path}{symbol}: not defined in that file"
        if len(parts) == 2 and parts[1] not in names.get(parts[0], set()):
            return f"{path}{symbol}: not defined in that class"
        if len(parts) > 2:
            return f"{path}{symbol}: use path.py::name or path.py::Class.name"
    return None


def check_page(page: Path) -> list[str]:
    problems = []
    rel = page.relative_to(ROOT).as_posix()
    in_fence = False
    for number, line in enumerate(page.read_text(encoding="utf-8").splitlines(), 1):
        if FENCE.match(line):
            in_fence = not in_fence
            continue
        spans = [line] if in_fence else [m.group(2) for m in CODE_SPAN.finditer(line)]
        for span in spans:
            for m in PATH.finditer(span):
                problem = check_path(m.group(1), m.group(2))
                if problem:
                    problems.append(f"{rel}:{number}: {problem}")
        if in_fence:
            continue
        for m in LINK.finditer(CODE_SPAN.sub("", line)):
            target = m.group(1)
            if re.match(r"^[a-z][a-z0-9+.-]*:", target) or target.startswith("#"):
                continue
            file_part = target.split("#", 1)[0]
            if not (page.parent / file_part).exists():
                problems.append(f"{rel}:{number}: broken link: {target}")
    return problems


def main() -> int:
    problems = [p for page in pages() for p in check_page(page)]
    for p in problems:
        print(p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
