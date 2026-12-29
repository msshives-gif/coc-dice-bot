"""Shared archive and transfer cases and all five control paths."""
from cases import _housekeeping


def register(add):
    _housekeeping.register(add, complete=True)
    add("helper", archived_helper)


async def archived_helper(g):
    """An explicit helper number cannot bypass availability, even on an old Confirm."""
    from cases.eote_checks import SKILL
    from cases.eote_table import enter

    await enter(g)
    await enter(g, name="Puff")
    helper, = g.db.execute("SELECT max(character_id) FROM characters").fetchone()
    options = dict(subject=SKILL, sheet=_housekeeping.sheet(g), helper=helper, difficulty="still")
    preview = await g.cmd("test", **options)
    # Simulate a previously archived helper against a saved roll prompt.
    _housekeeping.fixture(g, "retire-helper")
    await g.press(preview, "Confirm")
    assert "live helper" in str(_housekeeping.private_replies(g))
    await g.cmd("test", **options)
    assert "live helper" in str(_housekeeping.private_replies(g))
    assert not g.db.execute("SELECT 1 FROM tests").fetchone()
