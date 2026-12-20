"""Keep live investigator HP writes behind the hit pipeline."""
import ast
import re
from pathlib import Path


def test_in_play_hp_writes_go_through_hits():
    root = Path(__file__).resolve().parents[1]
    allowed = {"cocbot/campaigns/hits.py", "cocbot/campaigns/creation.py",
               "cocbot/db/legacy_import.py", "cocbot/export/sheet_import.py"}
    creation = {"_switch_plan", "_finalize", "copy"}
    sql = re.compile(r"""\bhp_current\b[\]"'\x60]*\s*=|\b(?:insert|replace)\b.*?\binvestigators\b.*?\bhp_current\b""",
                     re.I | re.S)
    violations = []

    def literal(node):
        return node.value if isinstance(node, ast.Constant) else None

    def hp_key(node):
        return literal(node) == "hp_current" or (
            isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name)
            and node.value.id == "COLUMNS" and literal(node.slice) == "hp")

    def writes_hp(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return sql.search(node.value)
        if isinstance(node, ast.Dict):
            return any(hp_key(key) for key in node.keys)
        if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store):
            return hp_key(node.slice)
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
            return node.attr == "hp_current"
        if isinstance(node, ast.keyword) and node.arg == "hp_current":
            # The repository materializes the object from a SELECT.
            return not (name == "cocbot/db/repo_investigators.py" and isinstance(node.value, ast.Subscript)
                        and literal(node.value.slice) == "hp_current")
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id == "setattr":
                return len(node.args) >= 2 and hp_key(node.args[1])
            return (isinstance(node.func, ast.Attribute) and node.func.attr == "_set_value"
                    and len(node.args) > 2 and literal(node.args[2]) == "hp")
        return False

    class Check(ast.NodeVisitor):
        def visit_FunctionDef(self, node):
            if name != "cocbot/characters/service.py" or node.name not in creation:
                self.generic_visit(node)

        def visit(self, node):
            if writes_hp(node):
                violations.append(f"{name}:{node.lineno}")
            super().visit(node)

    for folder in ("apps", "cocbot", "scripts", "data"):
        for path in (root / folder).rglob("*.py"):
            name = path.relative_to(root).as_posix()
            if name in allowed or name.startswith("data/sql/"):
                continue
            source = path.read_text(encoding="utf-8-sig")
            if "hp_current" in source.lower() or "_set_value" in source or "COLUMNS[" in source:
                Check().visit(ast.parse(source, filename=name))
    assert not violations, "Use cocbot.campaigns.hits.apply\n" + "\n".join(sorted(set(violations)))
