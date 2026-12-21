"""The docs point at files, functions and pages that exist (tools/docs_check.py).

Guards the code pages in docs/code/ and CONTRIBUTING.md while code moves: a renamed module or
function, or a moved page, fails here with the page and line that still name the old one.
"""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_checker():
    spec = importlib.util.spec_from_file_location("docs_check", ROOT / "tools" / "docs_check.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DocsPointAtRealThings(unittest.TestCase):
    def test_links_paths_and_names_resolve(self):
        checker = _load_checker()
        problems = [p for page in checker.pages() for p in checker.check_page(page)]
        self.assertEqual(problems, [], "\n".join(problems))
