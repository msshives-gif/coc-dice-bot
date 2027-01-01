"""Fast offline regression checks for the mixed proof. Run with python tools/proof/mixed_check.py."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

import coc_controls
import mixed_run
import screens
import wire


class Reader(coc_controls.People, screens.Screens):
    pass


class MixedChecks(unittest.TestCase):
    def test_changed_replay_input_blocks_rejoin(self):
        with tempfile.TemporaryDirectory() as directory:
            tree = Path(directory)
            tape = tree / "tape"
            tape.write_bytes(b"same recording")
            args = SimpleNamespace(tree=tree, shards=1, sample=None, coc=tape, im=tape, mosh=tape, eote=tape)
            paths = ["tools/packages.py", "engine/schema/002_preferences.sql", "data/sql/105_rolls.sql",
                     "data/sql/lang/seed_i18n_en.sql", "data/sql/lang/seed_i18n_zh.sql",
                     "data/pulp/talents.json", "tests/im_fixture.json", "tests/mosh_fixture.json",
                     "tests/mosh_death_fixture.json", "tests/eote_fixture.json"]
            for name in paths:
                (tree / name).parent.mkdir(parents=True, exist_ok=True)
                (tree / name).write_bytes(b"original")
            record = dict(inputs=mixed_run.inputs(args))
            (tree / "run.json").write_text(json.dumps(record), encoding="utf8")
            mixed_run.load(tree, mixed_run.inputs(args))
            for name in paths:
                with self.subTest(name=name):
                    (tree / name).write_bytes(b"modified")
                    try:
                        with self.assertRaisesRegex(ValueError, "run input differs: tree"):
                            mixed_run.load(tree, mixed_run.inputs(args))
                    finally:
                        (tree / name).write_bytes(b"original")

    def test_only_a_missing_view_is_an_edition_gap(self):
        reader = Reader.__new__(Reader)
        reader.views = {}
        for item in (dict(index=0), dict(title="Form")):
            for entry, reason in ((dict(post="p", edition=1, **item), "edition"),
                                  (dict(edition=1, **item), "unclassified"),
                                  (dict(post="p", **item), "unclassified")):
                with self.subTest(entry=entry):
                    try:
                        reader.locate(entry, str)
                    except KeyError as error:
                        self.assertEqual(wire.missing_reason(error), reason)
                    else:
                        self.fail("lookup unexpectedly succeeded")


if __name__ == "__main__":
    unittest.main()
