"""Check literal SQL writes to game tables with a designated writer."""
import ast
from pathlib import Path
import re
import sys

if __package__:
    from .packages import GAME_FOLDERS
else:
    from packages import GAME_FOLDERS

OWNERS = {
    "campaign_counts": "engine/table/counts.py",
    "campaign_records": "engine/storage/campaigns.py",
    "campaign_people": "engine/storage/campaigns.py",
    "campaign_cast": "engine/storage/campaigns.py",
    "campaign_links": "engine/storage/campaigns.py",
    "campaign_settings": "engine/storage/campaigns.py",
    "posts": ("engine/table/results.py", "engine/storage/migrate.py"),
    "tests": ("engine/table/journal.py", "engine/table/test_sets.py"),
    "contests": ("engine/table/journal.py", "engine/table/test_sets.py"),
    "test_versions": ("engine/table/journal.py", "engine/table/test_sets.py"),
    "payments": "engine/table/test_sets.py",
    "question_records": "engine/storage/questions.py",
    "questions": "engine/storage/questions.py",
    "coc_sanity_losses": "cocbot/db/roll_details.py",
    "coc_psychic_costs": "cocbot/db/roll_details.py",
}
WRITE = re.compile(
    r'\b(?:(?:insert(?:\s+or\s+\w+)?|replace)\s+into|update(?:\s+or\s+\w+)?|delete\s+from)'
    r'\s+(?:main\.)?["\x60\[]?(\w+)', re.I)


def check(root):
    for folder in (*GAME_FOLDERS, "engine", "scripts"):
        for path in (root / folder).rglob("*.py"):
            source = path.read_text("utf-8-sig")
            if not any(name in source.lower() for name in OWNERS):
                continue
            for node in ast.walk(ast.parse(source)):
                if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                    continue
                for match in WRITE.finditer(node.value):
                    table = match[1].lower()
                    owner = OWNERS.get(table)
                    # The migration restores unchanged rows before recreating triggers.
                    if (path.relative_to(root).as_posix() == "engine/schema/019_sealed.py"
                            and node.value == "INSERT INTO tests SELECT * FROM temp.saved_rolls"):
                        continue
                    if path.relative_to(root).as_posix() == "engine/table/results.py" and table in ("tests", "contests"):
                        # Only the compatibility mirrors belong to the post writer.
                        sql = " ".join(node.value.lower().split())
                        if sql in (
                            "update tests set post=? where test_id=? and permanent=0",
                            "update contests set first_post=case when first_test_id=? then ? else first_post end, "
                            "second_post=case when second_test_id=? then ? else second_post end where contest_id=?",
                        ):
                            continue
                    if owner and path.relative_to(root).as_posix() not in ((owner,) if isinstance(owner, str) else owner):
                        yield f"{path}:{node.lineno}: write {table} through {OWNERS[table]}"


if __name__ == "__main__":
    errors = list(check(Path(sys.argv[1] if len(sys.argv) > 1 else ".")))
    print("\n".join(errors) or "Table writers OK")
    sys.exit(bool(errors))
