"""The only dependencies on the Discord layer that may remain. Remove entries as they move."""
from collections import Counter
from pathlib import Path
import re
import subprocess
import sys

from tools.imports import Index, boundary
from tools.packages import LARGE

ALLOWED = Counter()


def test_cocbot_dependencies():
    root = Path(__file__).resolve().parents[1]
    index = Index(root, ("cocbot",), include=lambda text: b"apps" in text or b"discord" in text)
    found = Counter((e.source, e.scope, e.target, bound, origin.split("::")[-1])
                    for e in index.edges if boundary(e) for bound, origin in e.names.items())
    assert found == ALLOWED, f"new imports {found - ALLOWED}, remove exemptions {ALLOWED - found}"


def test_package_order():
    root = Path(__file__).resolve().parents[1]
    subprocess.run([sys.executable, "tools/layers.py", ".", "--check"], cwd=root, check=True)


def test_discord_file_size():
    root = Path(__file__).resolve().parents[1]
    sizes = {path.relative_to(root).as_posix(): len(path.read_text(encoding="utf8").splitlines())
             for path in (root / "apps/discord_bot").rglob("*.py")}
    table = (root / "CONTRIBUTING.md").read_text(encoding="utf8").split("## Where each moment of play lives")[1].split("\n## ")[0]
    assert not (missing := sizes.keys() - set(re.findall(r"apps/discord_bot/[\w/]+\.py", table))), sorted(missing)
    problems = []
    for path, lines in sorted(sizes.items()):
        limit = LARGE.get(path, 700)
        if lines > limit:
            problems.append(f"{path}: {lines} lines (limit {limit}), split the file by subject")
        elif path in LARGE and lines <= 700:
            problems.append(f"{path}: {lines} lines, remove from LARGE")
    for path in sorted(LARGE.keys() - sizes.keys()):
        problems.append(f"{path}: missing, remove from LARGE")
    assert not problems, '\n'.join([*problems, 'See CONTRIBUTING.md "Moving code".'])


def test_rules_file_size():
    root = Path(__file__).resolve().parents[1]
    sizes = {path.relative_to(root).as_posix(): len(path.read_text(encoding="utf8").splitlines())
             for path in (root / "cocbot").rglob("*.py")}
    sizes.pop("cocbot/catalogue.py")      # the text catalogue is data
    problems = [f"{path}: {lines} lines (limit 700), split the file by subject"
                for path, lines in sorted(sizes.items()) if lines > 700]
    assert not problems, '\n'.join([*problems, 'See CONTRIBUTING.md "Moving code".'])


def test_discord_handoffs_have_reasons():
    root = Path(__file__).resolve().parents[1]
    allowed = (root / "tools/layers_allowed.txt").read_text(encoding="utf8").splitlines()
    guide = (root / "CONTRIBUTING.md").read_text(encoding="utf8")
    documented = re.findall(r"^  - `([\w.]+ -> discord\.\w+)` \S.+$", guide, re.MULTILINE)
    assert Counter("local apps.discord_bot." + pair for pair in documented) == Counter(
        line for line in allowed if line.startswith(("local apps.discord_bot.", "top apps.discord_bot."))
    )
