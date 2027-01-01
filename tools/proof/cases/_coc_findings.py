"""Expected failures live outside the reference tape. Re-record them at the gate."""
from pathlib import Path

from cases import _coc_effects as effects


WAYS = {"K1": "again", "P1": "again", "W1": "someone else", "K2": "someone else",
        "L1": "fresh after a restart", "R1": "after a restart"}
REASONS = {
    "K1": "repeat rolls again",
    "P1": "duplicate party prompt rolls again",
    "K2": "refused selection consumes the Keeper's choice",
    "W1": "unused Resume reported used to the wrong person",
    "L1": "no replacement or directions",
    "R1": "non-roll control directs the presser to /rolls",
}
EXPECTED = {}
for entry in Path(__file__).with_name("coc_findings.tsv").read_text("utf8").splitlines():
    case, code, step = entry.split("\t")
    assert case not in EXPECTED and code in WAYS, entry
    EXPECTED[case] = code, int(step)


class Finding(AssertionError):
    """Never accept a generic exception as evidence of a known failure."""


def fail(code, row):
    raise Finding(code, row["step"], REASONS[code])


def used_instead(row, code):
    if effects.text(row) in ("⚠️ This button has been used already.", "⚠️ 此按钮已被使用过。"):
        assert not row["dice"] and not row["facts"] and not effects.controls(row)
        assert all(m.get("private") and m["to"] == row["actor"] for m in effects.messages(row))
        fail(code, row)


def old_reply(row, outcome):
    if outcome in ("request", "keeper.pay", "keeper.zero") and "/rolls" in effects.text(row):
        assert not row["dice"] and not row["facts"] and not effects.controls(row)
        fail("R1", row)


async def record(g, name):
    """Run the original, unskipped way. A pass, wrong step or wrong reason fails recording."""
    from cases import _coc_table as table

    code, step = EXPECTED[name]
    (source, at, _, _), checks = table.sets()[name]
    branch = "fresh" if code == "L1" else "used"
    try:
        await table.run(g, source, at, checks, branch)
    except Finding as exc:
        assert exc.args == (code, step, table.FINDINGS[name]), (name, exc.args, step)
        return
    raise AssertionError(f"{name}.{branch} unexpectedly passed {code} at {step}")


async def verify():
    import driver
    import games
    import offline_game
    from cases import _coc_table as table, witness_play

    listed = {**table.FINDINGS, **witness_play.FINDINGS}
    assert listed == {name: REASONS[k] for name, (k, _) in EXPECTED.items()}, "finding inventory drift"
    game = games.load("coc")
    r = offline_game.open_tree(Path(__file__).resolve().parents[3], game)
    world = driver.World(r, game, {})
    world.instrument()
    groups = table.sets()
    for name, (code, step) in EXPECTED.items():
        (_, _, std, zh), _ = groups[name]
        branch = "fresh" if code == "L1" else "used"
        scenario = "witness_play." + name + "." + branch

        def emit(row):
            if "step" in row:
                game.links(world.current.reader.ids.raw).resolve(row["facts"])

        await world.scenario(game.spec(scenario, std, zh), emit, lambda g: record(g, name))
    print(f"{len(EXPECTED)} quarantined ways reproduced at their declared steps")
