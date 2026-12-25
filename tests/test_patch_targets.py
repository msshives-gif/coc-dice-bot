"""A module patch must still reach a lookup of the patched name."""
import tempfile
from pathlib import Path

from tools.selfcheck import answer, run, tree


def test_patch_targets():
    """A local argument hides the global. Selfcheck scans the checkout and its allowances."""
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        tree(root, {"cocbot/game.py": "def roll(): pass\ndef play(roll): roll()",
                    "tests/t.py": "patch('cocbot.game.roll')"})
        ok, detail = answer("patch", run("patch_targets.py", root), 1,
                            "no global read tests/t.py:1 cocbot.game.roll")
        assert ok, detail
