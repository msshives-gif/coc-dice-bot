"""Guard the boundary between stored comparisons and the verdict used at the table."""
import ast
import re
from pathlib import Path


def test_only_roll_storage_and_outcome_read_raw_verdicts():
    """This checks named verdict reads, including literal keys.
    It cannot see computed keys or a verdict rebuilt from dice, targets or natural levels.
    """
    root = Path(__file__).resolve().parents[1]
    allowed = {"cocbot/rolls/service.py", "cocbot/rolls/outcome.py"}
    forbidden = {"met", "effective_level", "succeeded", "headline", "natural_met"}
    candidate = re.compile(r"\b(" + "|".join(forbidden) + r")\b")
    violations = []
    for folder in ("apps", "cocbot", "engine", "scripts", "data"):
        for path in (root / folder).rglob("*.py"):
            name = path.relative_to(root).as_posix()
            if name in allowed:
                continue
            source = path.read_text(encoding="utf-8-sig")
            if not candidate.search(source):
                continue
            for node in ast.walk(ast.parse(source, filename=name)):
                if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
                    field = node.attr
                elif (isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load)
                      and isinstance(node.slice, ast.Constant)):
                    field = node.slice.value
                elif isinstance(node, ast.ImportFrom) and node.module and node.module.endswith("augment"):
                    field = next((a.name for a in node.names if a.name == "succeeded"), None)
                elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                      and node.func.id == "getattr" and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant)):
                    field = node.args[1].value
                else:
                    continue
                if field in forbidden:
                    violations.append(f"{name}:{node.lineno} reads {field}")
    assert not violations, "Use cocbot.rolls.outcome.outcome(roll)\n" + "\n".join(sorted(violations))
