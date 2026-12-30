"""Every installed sheet dependency has an explicit disposition."""
import sqlite3
from importlib import import_module
from unittest.mock import patch

from engine.storage import connection, migrate
from engine.table.housekeeping import unclassified


def test_sheet_dependencies():
    for module in ("cocbot.coc", "imbot.game", "moshbot.game", "eotebot.game"):
        game = import_module(module).GAME
        tx = sqlite3.connect(":memory:")
        tx.row_factory = sqlite3.Row
        try:
            with patch.object(connection, "GAME", game), patch.object(migrate, "GAME", game):
                connection.install_functions(tx)
                migrate.migrate(tx)
                missing = unclassified(tx, game.schema)
                assert not missing, (game.key, missing)
                for table, scanner in game.schema.sheet_work.items():
                    package, _, name = scanner.rpartition(".")
                    assert callable(getattr(import_module(package), name, None)), (table, scanner)
        finally:
            tx.close()
