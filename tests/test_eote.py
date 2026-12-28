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
            ("dice", 1, "label", "MINTed"),
            ("dice", 1, "key", "min"),
            ("dice", 1, "label", "Yo"),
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
            assert "typo" not in problem and "MINTed" not in problem
        path.write_text(fixture.replace('"key":', '"key": "extra", "key":', 1), encoding="utf-8")
        with pytest.raises(SystemExit, match=r"dice\[0\].key .*duplicate"):
            read_file(path)
        path.write_bytes(b'{"dice": "\xff"}')
        with pytest.raises(SystemExit, match="UTF-8") as stopped:
            read_file(path)
        assert "0xff" not in str(stopped.value).lower()


def test_adjustments_accept_both_orders_and_preserve_each_count():
    from eotebot.dice import adjustments

    expected = dict(boost=1, setback=2, upgrade_ability=3, upgrade_difficulty=4,
                    downgrade_ability=5, downgrade_difficulty=6, remove_setback=7, remove_boost=8)
    assert adjustments("boo 1, SET 2 3 upa upd 4 doa 5 dod 6 7 res 8 reb") == expected
    assert adjustments("remove boost 8 remove_setback 7 downgrade difficulty 6 downgrade_ability 5 "
                       "upgrade_difficulty 4 upgrade ability 3 setback 1 1 setback boost 1") == expected
    assert not any(adjustments("  ").values())
    for invalid in ("2 boost 19 boo", "2 upgrade", "downgrade 1", "-1 boost", "2 boo 3", "1.5 set"):
        with pytest.raises(ValueError):
            adjustments(invalid)
