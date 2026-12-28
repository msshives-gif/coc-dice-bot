"""An offline migration rehearsal and boundaries that can change a verdict."""
from contextlib import closing
from dataclasses import replace
import json
from pathlib import Path
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.launch import choose
from moshbot.game import GAME


def run(folder):
    config = folder / "settings"
    config.write_text("DISCORD_TOKEN=offline\nMOSH_APPLICATION_ID=1234\n", encoding="utf-8")
    path = folder / "mosh-content.json"
    fixture = ROOT / "tests/mosh_fixture.json"
    data = json.loads(fixture.read_text(encoding="utf-8"))
    data["death"] = json.loads((ROOT / "tests/mosh_death_fixture.json").read_text(encoding="utf-8"))
    raw = json.dumps(data, ensure_ascii=False, indent=2)
    path.write_text(raw, encoding="utf-8")
    game = replace(GAME, env_file=str(config), data_dir=str(folder), db_default=str(folder / "local.db"))
    choose(game)
    from engine.bootstrap import bootstrap
    from engine.storage.connection import connect
    from moshbot import rules
    from moshbot.content import read_file

    with closing(connect()) as db:
        assert bootstrap(db)
        assert not bootstrap(db)

    # Even a repeated, unexpected member must not leak into decoder diagnostics.
    path.write_text(raw.replace('"dice": 2', '"private label": 1, "private label": 2'), encoding="utf-8")
    try:
        read_file(path)
    except SystemExit as error:
        assert "root.panic[0].duration[0]" in str(error) and "private label" not in str(error)
    else:
        raise AssertionError("Accepted an unknown field")

    data = json.loads(raw)
    code, links = next(iter(data["creation"]["prerequisites"].items()))
    links.append(links[0])
    path.write_text(json.dumps(data), encoding="utf-8")
    try:
        read_file(path)
    except SystemExit as error:
        assert "duplicate prerequisite" in str(error) and code not in str(error) and links[0] not in str(error)
    else:
        raise AssertionError("Accepted a repeated prerequisite")

    assert rules.check([0], 0, 0)["passed"]
    assert rules.check([0, 17], 40, 1, reverse=True)["kept"] == 17
    assert not rules.check([87], 106, 0)["passed"]
    assert not rules.check([39], 39, 0)["passed"]
    assert rules.check([55, 76], 40, 1)["kept"] == 76
    assert rules.check([11, 17], 40, -1, True)["kept"] == 17
    assert rules.check([19, 23], 40, 1, True)["relief"] == 9
    assert rules.panic([4, 5], 5, 1)["kept"] is None
    assert not rules.panic([5], 5, 0)["passed"]


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        run(Path(temp))
