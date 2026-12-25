"""Keep live investigator HP writes behind the hit pipeline."""
import ast
import re
from pathlib import Path


def test_in_play_hp_writes_go_through_hits():
    """This catches literal writes and simple local names for HP keys.
    It cannot follow keys through mappings, helpers or dynamically assembled SQL.
    """
    root = Path(__file__).resolve().parents[1]
    allowed = {"cocbot/campaigns/hits.py", "cocbot/campaigns/creation.py",
               "cocbot/export/sheet_import.py"}
    # _set_resources also writes HP indirectly via its limits mapping. Its caller
    # set_resources calls refuse_if_playing before permitting that sheet edit.
    creation = {
        "cocbot/characters/service.py": {"_switch_plan", "_finalize"},
        "cocbot/characters/collection.py": {"copy"},
        "cocbot/characters/characteristics.py": {"_set_resources"},
        # The Age step's Undo gives back a typed HP the application lowered. Both callers are draft-only
        # (service.py::_age_draft; age.py::change_question for the Bio form), and only a ready investigator
        # can join a campaign (cocbot/campaigns/roster.py join and approve), so a draft never plays.
        "cocbot/characters/age.py": {"undo_changes"},
    }
    sql = re.compile(r"""\bhp_current\b[\]"'\x60]*\s*=|\b(?:insert|replace)\b.*?\b(?:investigators|coc_sheets)\b.*?\bhp_current\b""",
                     re.I | re.S)
    violations = []

    def literal(node):
        return node.value if isinstance(node, ast.Constant) else None

    keys = set()

    def hp_key(node):
        return literal(node) == "hp_current" or (isinstance(node, ast.Name) and node.id in keys) or (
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
            nonlocal keys
            if node.name not in creation.get(name, ()):
                outer, keys = keys, set()
                self.generic_visit(node)
                keys = outer

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_Assign(self, node):
            if hp_key(node.value):
                keys.update(t.id for t in node.targets if isinstance(t, ast.Name))
            self.generic_visit(node)

        def visit(self, node):
            if writes_hp(node):
                violations.append(f"{name}:{node.lineno}")
            super().visit(node)

    for folder in ("apps", "cocbot", "engine", "scripts", "data"):
        for path in (root / folder).rglob("*.py"):
            name = path.relative_to(root).as_posix()
            if name in allowed or name.startswith("data/sql/"):
                continue
            source = path.read_text(encoding="utf-8-sig")
            if "hp_current" in source.lower() or "_set_value" in source or "COLUMNS[" in source:
                Check().visit(ast.parse(source, filename=name))
    assert not violations, "Use cocbot.campaigns.hits.apply\n" + "\n".join(sorted(set(violations)))
