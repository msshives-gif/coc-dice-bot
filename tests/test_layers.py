"""The only dependencies on the Discord layer that may remain. Remove entries as they move."""
from collections import Counter
from pathlib import Path
import re
import subprocess
import sys

from tools.imports import Index, boundary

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


def test_discord_handoffs_have_reasons():
    root = Path(__file__).resolve().parents[1]
    allowed = (root / "tools/layers_allowed.txt").read_text(encoding="utf8").splitlines()
    guide = (root / "CONTRIBUTING.md").read_text(encoding="utf8")
    documented = re.findall(r"^  - `([\w.]+ -> discord\.\w+)` \S.+$", guide, re.MULTILINE)
    assert Counter("local apps.discord_bot." + pair for pair in documented) == Counter(
        line for line in allowed if line.startswith(("local apps.discord_bot.", "top apps.discord_bot."))
    )
