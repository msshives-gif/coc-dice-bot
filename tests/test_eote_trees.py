"""A sideways purchase and an older sheet with ambiguous entries."""
from types import SimpleNamespace

from eotebot.trees import Sheet


def test_paths_and_old_entries():
    tree = dict(label="Flume", career="stream",
                rows=[["wave", "foam", "mist", "mist"], ["foam", "wave", "mist", "mist"],
                      *[["wave", "foam", "mist", "mist"] for _ in range(3)]],
                right=[[0, 0, 0], [1, 0, 0], *[[0, 0, 0] for _ in range(3)]],
                down=[[0, 1, 1, 1], *[[1, 1, 1, 1] for _ in range(3)]])
    tables = dict(careers={"stream": dict(label="Stream")}, specialisations={"flume": tree},
                  talents={k: dict(label=k.title(), ranked=k != "foam") for k in ("wave", "foam", "mist")})
    book = SimpleNamespace(trees=tables, advancement={"talents": {"1": 2, "2": 7, "3": 9, "4": 14, "5": 21}})
    row = dict(specialisations="FLUME", career="Stream", experience=2)

    def model(*items):
        return Sheet(book, row, dict(enumerate(items, 1)))

    def typed(name, tier):
        return dict(name=name, tier=tier, code=None, spec=None, box=None, tree="flume", paid=2)

    assert model().drawings["flume"].open == {1, 2, 3, 4}
    start = typed("Foam", 1)
    top = model(start, typed("Mist", 1))
    assert top.boxes == {1: 2} and top.choices(2) == [3, 4, 7, 8, 11, 12, 15, 16, 19, 20]
    assert top.drawings["flume"].open == {1, 3, 4, 6}
    assert top.drawings["flume"].affordable == {1, 3, 4}
    link = typed("WAVE", 2)
    path = model(start, link)
    assert 5 in path.drawings["flume"].open
    assert path.price("foam", 2) == 0 and path.price("wave", 1) == 2
    side = typed("Foam", 2)
    assert 9 in model(start, link, side).drawings["flume"].open
    cut = model(start, side).drawings["flume"]
    assert cut.orphans == {5} and 9 not in cut.open
    placed = dict(start, code="foam", spec="flume", box=2)
    assert model(start, placed).boxes == {2: 2}

    # The only path to box 5 runs through a ranked box on row 2.
    unpaid = dict(link, paid=0)
    corrected = dict(placed, code="wave")
    for entry in (unpaid, dict(unpaid, spec="flume", code="wave", box=6)):
        stopped = model(start, entry).drawings["flume"]
        assert stopped.held[6] == 2 and 6 not in stopped.path and 5 not in stopped.open
    conflict = model(corrected, link).drawings["flume"]
    assert conflict.held[2] == 1 and not conflict.path and 5 not in conflict.open
    assert 6 not in model(corrected).drawings["flume"].open
    tree["down"][0][0] = 1
    first = model(dict(typed("Wave", 1), paid=0)).drawings["flume"]
    assert first.held[1] == 1 and 5 not in first.open
    around = model(corrected, typed("Wave", 1), side, link).drawings["flume"]
    assert around.path >= {1, 5, 6} and 2 not in around.path

    # Another tree supplies the free box. A gap still prevents its lower copies
    # from opening the next row until the sideways step connects them.
    tree["down"][0][0] = 0
    elsewhere = dict(start, tree="Brook")
    repeat = model(elsewhere).drawings["flume"]
    assert repeat.free == {2} and 6 in repeat.open and 9 not in repeat.open
    assert 9 in model(elsewhere, link).drawings["flume"].open
