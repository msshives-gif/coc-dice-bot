"""Storage and copy for numbered children of an Edge sheet."""
from engine.table import contracts as c


TABLES = {
    "weapons": ("weapon_id", "name skill damage adds rating band qualities note encumbrance notices"),
    "gear": ("gear_id", "code name encumbrance quantity worn increase paid"),
    "talents": ("talent_id", "name tree tier paid code spec box granted"),
    "injuries": ("injury_id", "total code severity label effect test_id version"),
}


def storage():
    for key, (_, columns) in TABLES.items():
        yield c.Storage("eote_" + key, "character_id", tuple(columns.split()), True, True)


def copy(tx, source, target):
    maps = {}
    for key, (pk, columns) in TABLES.items():
        table, names = "eote_" + key, columns.replace(" ", ",")
        maps[table] = {number: tx.execute(
            f"INSERT INTO eote_{key}(character_id,{names}) SELECT ?,{names} FROM {table} WHERE {pk}=?",
            (target, number)).lastrowid for number in rows(tx, source, key)}
    return maps


def rows(tx, n, key):
    pk, _ = TABLES[key]
    return {r[pk]: dict(r) for r in tx.execute(
        f"SELECT * FROM eote_{key} WHERE character_id=? ORDER BY {pk}", (n,))}
