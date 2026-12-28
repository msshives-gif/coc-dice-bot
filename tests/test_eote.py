"""Broken installation inputs fail at the row before the catalogue can be installed."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from eotebot.content import read_file


def test_bad_table():
    fixture = Path(__file__).with_name("eote_fixture.json").read_text(encoding="utf-8")
    with TemporaryDirectory() as folder:
        path = Path(folder) / "input.json"
        for member, i, field, value in (
            ("skills", 2, "characteristic", "nowhere"),
            ("dice", 1, "role", "boost"),
            ("dice", 3, "faces", [{}]),
            ("dice", 0, "faces", [{"typo": 1}] * 6),
            ("dice", 6, "faces", [{}] * 12),
            ("difficulties", 4, "count", True),
            ("difficulties", 4, "count", 2),
            ("difficulties", 5, "impossible", True),
            ("characteristics", 3, "typo", 2),
        ):
            data = json.loads(fixture)
            data[member][i][field] = value
            path.write_text(json.dumps(data), encoding="utf-8")
            with pytest.raises(SystemExit) as stopped:
                read_file(path)
            problem = str(stopped.value).replace(str(path), "")
            assert f"{member}[{i}]" in problem
            assert "typo" not in problem
        path.write_text(fixture.replace('"key":', '"key": "extra", "key":', 1), encoding="utf-8")
        with pytest.raises(SystemExit, match=r"dice\[0\].key .*duplicate"):
            read_file(path)
        path.write_bytes(b'{"dice": "\xff"}')
        with pytest.raises(SystemExit, match="UTF-8") as stopped:
            read_file(path)
        assert "0xff" not in str(stopped.value).lower()
