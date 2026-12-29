"""Private installation hooks for the shared offline table."""
import importlib.util


# Preserve the starting IDs of tables in older recordings.
LAST_TABLES = ("im_tasks",)


def populate(r):
    populate, = r.borrow(r.source / "tests/im_screens.py", "populate")
    populate(r.folder / "im-content.json")
    r.CONTENT = r.folder / "im-content.json"
    if importlib.util.find_spec("pypdf"):
        from im_patron_form import form
        (r.folder / "patron.pdf").write_bytes(form())


def load(r):
    from im_wounds import SCORES
    from imbot import patron_form
    # Concurrent replay workers can spend the live deadline waiting for CPU.
    patron_form.TIMEOUT = 180
    r.SCORES = SCORES
    r.seed = lambda db: seed(db, r.HERO, r.PEER)


def seed(db, HERO, PEER):
    """Two finished sheets, as tests/im_screens.py makes them through the commands: Spark 44, Fate 9/9/6."""
    sheets = {}
    for user, name in ((HERO, "Amber"), (PEER, "Birch")):
        n = db.execute("INSERT INTO characters(owner,name,variant) VALUES (?,?,'im')", (str(user), name)).lastrowid
        db.execute("INSERT INTO im_sheets(character_id,finished,fate_total,fate_now,fate_extra) VALUES (?,1,9,9,6)", (n,))
        db.execute("INSERT INTO im_characteristics VALUES (?,'Sp',44)", (n,))
        sheets[name] = n
    db.commit()
    return sheets
