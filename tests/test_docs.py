"""The docs point at files, functions and pages that exist (tools/docs_check.py).

Guards the code pages in docs/code/ and CONTRIBUTING.md while code moves: a renamed module or
function, or a moved page, fails here with the page and line that still name the old one.
"""
import sys
import unittest

from tests import early
from tools import docs_check as checker


def _docs():
    def scan(env):
        return early.run([sys.executable, "-B", "-X", "utf8", checker.__file__],
                         env=env, cwd=checker.ROOT, timeout=60)

    return early.start("docs check", scan, early.environ())


class DocsPointAtRealThings(unittest.TestCase):
    @early.ahead(_docs)
    def test_links_paths_and_names_resolve(self):
        result = _docs().result()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "")
