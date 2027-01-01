"""Exercise the three installed Rules controllers in an isolated interpreter."""
import asyncio
from functools import partial
from pathlib import Path
import sys


if __name__ == "__main__":
    sys.path.insert(0, str(Path.cwd()))
    from engine import launch
    launch.universal()
    from tests.rules_screen import retry_numbers
    from tests.test_universal_merge import run
    asyncio.run(run(Path(sys.argv[1]), retry_numbers))
else:
    from tests import early
    from tests.test_universal_merge import _start

    @early.ahead(partial(_start, __file__))
    def test_retry_numbers():
        _start(__file__).result()
