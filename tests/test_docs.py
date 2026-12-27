"""The docs point at files, functions and pages that exist (tools/docs_check.py).

Guards the code pages in docs/code/ and CONTRIBUTING.md while code moves: a renamed module or
function, or a moved page, fails here with the page and line that still name the old one.
"""
import unittest
from tools import docs_check as checker


class DocsPointAtRealThings(unittest.TestCase):
    def test_links_paths_and_names_resolve(self):
        problems = [p for page in checker.pages() for p in checker.check_page(page)]
        self.assertEqual(problems, [], "\n".join(problems))
