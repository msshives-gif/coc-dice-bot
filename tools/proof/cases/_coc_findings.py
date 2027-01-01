"""Expected failures live outside the reference tape. Re-record them at the gate."""
from pathlib import Path

from cases import _coc_effects as effects
from cases._coc_routes import BROKEN


WAYS = {"K1": "again", "P1": "again", "W1": "someone else", "K2": "someone else",
        "L1": "fresh after a restart", "R1": "after a restart", "E1": "fresh after a restart"}
REASONS = {
    "C1": "another player's age submission changes Morgan's age",
    "C2": "another player's split opens an age decision for Morgan",
    "C3": "another player's submission saves Charm on Morgan",
    "C4": "another player's custom occupation opens Take Signal reader",
    "C5": "another player's search opens Take Accountant",
    "C6": "another player's skill search opens the filtered skill picker",
    "C7": "another player's specialization selects Norwegian",
    "C8": "restored reroll omits the previous core",
    "C9": "used draft viewer directs its owner to /rolls",
    "T1": "repeating Bow writes another Fast Load event",
    "T2": "an awarded Fast Load choice directs the owner to /rolls",
    "T3": "an awarded Lore text request directs the owner to /rolls",
    "H1": "another player edits the original private help card",
    "E2": "creation form mentions rerunning the command without saying the entered values were lost",
    "E3": "superseded sharing address directs the owner to /rolls",
    "E1": "draft sharing warning directs the owner to /rolls",
    "K1": "repeat rolls again",
    "P1": "duplicate party prompt rolls again",
    "K2": "refused selection consumes the Keeper's choice",
    "W1": "unused Resume reported used to the wrong person",
    "L1": "no replacement or directions",
    "R1": "non-roll control directs the presser to /rolls",
}
WAYS.update(dict.fromkeys(("H1", "C1", "C2", "C3", "C4", "C5", "C6", "C7"), "someone else"))
WAYS.update(E2="fresh after a restart", E3="after a restart", T1="again", T2="fresh after a restart", T3="fresh after a restart",
            C8="fresh after a restart", C9="after a restart")

for name, (code, marker) in BROKEN.items():
    WAYS[code] = "fresh after a restart"
    REASONS[code] = "promised destination lacks " + name.split(".")[1]
for i in range(1, 8):
    REASONS[f"C{i}"] += " (wanted: refused unless the draft is being built in the open)"
EXPECTED, CLASSES = {}, {}
for entry in Path(__file__).with_name("coc_findings.tsv").read_text("utf8").splitlines():
    case, code, step, category = entry.split("\t")
    synthetic = (code == "R1" and case.startswith(("campaign.offer.", "creation.join."))) or code in ("E3", "H1", "C1", "C2", "C3", "C4", "C5", "C6", "C7")
    assert category == ("SYNTHETIC" if synthetic else "PLAYER-FACING")
    CLASSES[case] = category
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
    from cases import _coc_panels as panels
    branch = "fresh" if WAYS[code] == "fresh after a restart" else "used"
    try:
        if name in BROKEN:
            from cases import witness_play
            (source, at, _, _), checks = witness_play.sets()[name]
            g.challenge_direction = True
            await witness_play.run(g, source, at, checks, branch)
        elif name in panels.EXTRA:
            g.challenge_stale = code == "E3"
            g.challenge_loss = code == "E2"
            await panels.run(g, dict(panels.cases())[panels.EXTRA[name][0]], branch)
        elif name in dict(panels.cases()):
            await panels.run(g, dict(panels.cases())[name], branch)
        else:
            (source, at, _, _), checks = table.sets()[name]
            await table.run(g, source, at, checks, branch)
    except Finding as exc:
        assert exc.args == (code, step, REASONS[code]), (name, exc.args, step)
        return
    raise AssertionError(f"{name}.{branch} unexpectedly passed {code} at {step}")


async def verify():
    import driver
    import games
    import offline_game
    from cases import _coc_table as table, witness_play

    from cases import _coc_panels as panels
    listed = {**{n: REASONS[c] for n, (c, _) in BROKEN.items()}, **table.FINDINGS, **witness_play.FINDINGS}
    listed.update({n: REASONS[c] for n, (_, c) in panels.EXTRA.items()})
    assert listed == {name: REASONS[k] for name, (k, _) in EXPECTED.items()}, "finding inventory drift"
    game = games.load("coc")
    r = offline_game.open_tree(Path(__file__).resolve().parents[3], game)
    world = driver.World(r, game, {})
    world.instrument()
    groups = {**table.sets(), **witness_play.sets()}
    for name, (code, step) in EXPECTED.items():
        if name in panels.EXTRA:
            std, zh = dict(panels.cases())[panels.EXTRA[name][0]].fixture
        elif name in dict(panels.cases()):
            std, zh = dict(panels.cases())[name].fixture
        else:
            (_, _, std, zh), _ = groups[name]
        branch = "fresh" if WAYS[code] == "fresh after a restart" else "used"
        scenario = "witness_play." + name + "." + branch

        def emit(row):
            if "step" in row:
                game.links(world.current.reader.ids.raw).resolve(row["facts"])

        await world.scenario(game.spec(scenario, std, zh), emit, lambda g: record(g, name))
    for category in ("PLAYER-FACING", "SYNTHETIC"):
        count = sum(v == category for v in CLASSES.values())
        print(f"{category}: {count} quarantined ways reproduced at their declared steps")
