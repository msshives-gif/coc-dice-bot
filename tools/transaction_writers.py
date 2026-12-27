"""Find direct transaction control in game writers. Run from the repository root."""
import ast
import re
import sys
from pathlib import Path

if __package__:
    from .packages import GAME_FOLDERS
else:
    from packages import GAME_FOLDERS


CONTROL = re.compile(r"^(?:\s|--[^\n]*(?:\n|$)|/\*.*?\*/)*(BEGIN|SAVEPOINT|RELEASE|COMMIT|ROLLBACK|END)\b",
                     re.I | re.S)
INTEREST = re.compile(r"\b(commit|rollback|executescript|execute|executemany|connect|isolation_level|autocommit|with)\b")


def called(expr):
    if isinstance(expr, ast.Call):
        return ast.unparse(expr.func).split(".")[-1]


def problems(source):
    """Check literal SQL and simple bindings. Dynamic SQL still needs review."""
    if not INTEREST.search(source):
        return
    nodes = list(ast.walk(ast.parse(source)))
    handles = {"conn", "connection", "db", "tx"}
    constants = {}
    for node in nodes:
        if isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                if called(item.context_expr) == "get_conn" and isinstance(item.optional_vars, ast.Name):
                    handles.add(item.optional_vars.id)
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(node.value, ast.Constant):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                if isinstance(target, ast.Name) and isinstance(node.value.value, str):
                    constants.setdefault(target.id, []).append(node.value.value)
    for node in nodes:
        if isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                expr = item.context_expr
                if isinstance(expr, (ast.Name, ast.Attribute)) and ast.unparse(expr).split(".")[-1] in handles:
                    yield node.lineno, "connection context manager"
                if called(expr) == "one_tx":
                    for child in ast.walk(node):
                        if isinstance(child, ast.Await):
                            yield child.lineno, "await inside a transaction"
        if isinstance(node, ast.Attribute):
            if node.attr in ("commit", "rollback", "executescript"):
                yield node.lineno, node.attr
            if node.attr in ("autocommit", "isolation_level") and isinstance(node.ctx, ast.Store):
                yield node.lineno, node.attr
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr == "connect" and ast.unparse(node.func) == "sqlite3.connect":
            yield node.lineno, "sqlite3.connect"
        if node.func.attr in ("execute", "executemany") and node.args:
            sql = node.args[0]
            if isinstance(sql, ast.JoinedStr) and sql.values:
                sql = sql.values[0]
            texts = constants.get(sql.id, ()) if isinstance(sql, ast.Name) else ()
            if isinstance(sql, ast.Constant) and isinstance(sql.value, str):
                texts = (sql.value,)
            for text in texts:
                if match := CONTROL.match(text):
                    yield node.lineno, match[1]


def check(root):
    errors = []
    paths = [path for folder in GAME_FOLDERS for path in (root / folder).rglob("*.py")]
    # Campaign writers use the same transaction discipline after moving into the engine.
    for folder in ("engine/discord", "engine/table"):
        paths.extend((root / folder).glob("campaign*.py"))
    paths.extend(root / name for name in (
        "engine/table/roster.py", "engine/table/lifecycle.py", "engine/discord/screen_tags.py",
        "engine/storage/campaigns.py", "engine/storage/history.py", "engine/storage/questions.py",
    ) if (root / name).is_file())
    for path in sorted(paths):
        for line, problem in problems(path.read_text(encoding="utf-8-sig")):
            errors.append(f"{path.relative_to(root)}:{line}: use one_tx instead of {problem}")
    return errors


if __name__ == "__main__":
    findings = check(Path(sys.argv[1] if len(sys.argv) > 1 else "."))
    print("\n".join(findings) or "Transaction writers OK")
    sys.exit(bool(findings))
