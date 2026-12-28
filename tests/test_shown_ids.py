"""Copies of each released schema, including an allocator ahead of its last retained roll."""
from contextlib import closing
import re
from string import Formatter
from unittest.mock import patch

import pytest

from cocbot.coc import GAME as COC
from engine import launch
from engine.text import i18n, neutral
from engine.storage import migrate as runner
from engine.storage.connection import connect
from engine.storage.one_tx import one_tx
from engine.table import results, shown_ids
from engine.table.journal import Journal
from engine.table.records import Action, Request
from engine.table.test_sets import TestSet as Batch
from eotebot.game import GAME as EOTE
from imbot.game import GAME as IM
from moshbot.game import GAME as MOSH

GAMES = (COC, IM, MOSH, EOTE)


def schema(db):
    return set(map(tuple, db.execute("SELECT type, name, sql FROM sqlite_master")))


@pytest.mark.parametrize("game", GAMES, ids=lambda g: g.key)
def test_upgrade_copy(game):
    with (patch.object(launch, "_game", game), closing(connect(":memory:")) as old,
          closing(connect(":memory:")) as fresh, closing(connect(":memory:")) as copy):
        released = [m for m in runner.discover() if m.version != 20 and m.name != "108_shown_ids.sql"]
        with patch.object(runner, "discover", return_value=released):
            runner.migrate(old)
        with old:
            old.execute("""INSERT INTO tests(request, roller, typed_name, subject, label, channel,
                           rules_version, created_at, visibility, permanent)
                           VALUES ('a','1','50','numeric','50','2',1,1,'concealed',1)""")
            old.execute("UPDATE sqlite_sequence SET seq=41 WHERE name='tests'")
        old.backup(copy)
        runner.migrate(copy)
        runner.migrate(fresh)
        assert schema(copy) == schema(fresh)
        assert tuple(copy.execute("SELECT test_id, shown_id FROM tests").fetchone()) == (1, None)
        assert copy.execute("SELECT public_number FROM roll_counter").fetchone()[0] == 41


def insert(tx, game, visibility):
    if game is COC:
        batch = Batch(tx, None, None)
        batch.begin()
        from cocbot.rolls.service import _new

        concealed = visibility == "concealed"
        return _new(batch, ("1", None, None, None, "2", None, "none", "numeric", None, "50", 50,
                            None, "regular", 0, "{}", 42, "SUCCESS", "{}", None,
                            "private" if concealed else visibility), concealed=concealed)
    req = Request(visibility, "1", "2", Action("test", typed_name="50"))
    tx._journal_request = req
    return Journal(tx, req, 1, 1).reserve("numeric", "50", visibility=visibility)


@pytest.mark.parametrize("game", GAMES, ids=lambda g: g.key)
def test_numbers_and_rollback(game):
    with patch.object(launch, "_game", game), closing(connect(":memory:")) as db:
        runner.migrate(db)
        with one_tx(db) as tx, patch.object(shown_ids, "_source", side_effect=["123456", "a3f91c", "a3f91c", "beef42"]):
            first = insert(tx, game, "public")
            hidden = insert(tx, game, "concealed")
            other = insert(tx, game, "private" if game is COC else "concealed")
            second = insert(tx, game, "public")
            assert shown_ids.shown_many(tx, [first, hidden, other, second]) == {
                first: "1", hidden: "a3f91c", other: "beef42", second: "2"}
            assert shown_ids.resolve(tx, " #A3F91C ") == hidden
            assert shown_ids.resolve(tx, "a3f91c") == hidden
            assert shown_ids.resolve(tx, 2) == second
            assert shown_ids.resolve(tx, second) is None
            with patch.object(shown_ids, "_source", return_value="1e0000"):
                exponent = insert(tx, game, "concealed")
            assert shown_ids.resolve(tx, "1e0000") == exponent
            assert shown_ids.resolve_many(tx, [1, "1e0000"]) == {1: first, "1e0000": exponent}
            results.note_reveal(tx, hidden, "2", "901")
            assert results.reveal_address(tx, hidden)[:2] == ("2", "901")
            assert shown_ids.shown(tx, hidden) == "a3f91c"
            # A previous writer leaves both the new column and the counter untouched.
            old = tx.execute("""INSERT INTO tests(request, roller, typed_name, subject, label, channel,
                                rules_version, created_at, permanent)
                                VALUES ('old','1','50','numeric','50','2',1,1,1)""").lastrowid
            resumed = insert(tx, game, "public")
            assert shown_ids.resolve(tx, old) == old
            assert shown_ids.resolve(tx, old + 1) == resumed


def test_typed_number():
    assert shown_ids.normalise("#57") == 57
    assert shown_ids.normalise("##57") is None
    assert shown_ids.normalise("junk") is None


@pytest.mark.parametrize("game", GAMES, ids=lambda g: g.key)
def test_roll_hints(game):
    """Exercise every real hint, including shared fallbacks and both languages."""
    with patch.object(launch, "_game", game):
        tables = i18n._build_texts(game)
        for index, lang in enumerate(game.texts.languages):
            for key in tables.catalogue.keys() | neutral.CATALOGUES[lang].keys():
                row = tables.catalogue.get(key)
                text = row[index] if row else neutral.template(key, lang)
                if not text or "/rolls" not in text:
                    continue
                hints = re.findall(r"/rolls\s+\S+?:\s*#?\{", text)
                if hints:
                    args = {field: "1e0000" for _, field, _, _ in Formatter().parse(text) if field}
                    args["option"] = game.commands.roll_number
                    line = i18n._render_one(key, lang, args, (tables, None))
                    assert line.count("/rolls code:1e0000") == len(hints), (key, lang, line)
