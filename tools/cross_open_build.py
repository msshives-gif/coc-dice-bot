"""Independent downgrade probe. Run python tools/cross_open_build.py CURRENT PREVIOUS."""
import asyncio
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch


def check(current, previous):
    with tempfile.TemporaryDirectory() as folder:
        for mode, tree in (("share", current), ("private", previous)):
            subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "--worker", mode, folder],
                           cwd=tree, check=True)


async def shared_draft(mode, folder, D, Table, bootstrap):
    """An old release must still be able to use a shared draft as an ordinary private one."""
    file = folder / "shared.db"
    if mode == "share":
        with D.prepared_db(D.seed, in_memory=True) as (uri, fixtures), closing(D.connect(uri)) as db:
            g = Table(await D.offline_bot(uri), db, fixtures, True, False, [])
            try:
                await g.characters()
                g.ch = D.rs.LOUNGE
                with patch.object(D.play, "it", g.interaction):
                    form = await g.cmd("character create", D.play.choice("coc7e"), "none", True)
                    card = await g.submit(form, **D.BIO)
                view, msg, _ = card.get("bio_button")
                if msg.flags.ephemeral or not db.execute(
                        "SELECT 1 FROM open_builds WHERE character_id=? AND message=?",
                        (view.viewer.character, str(msg.id))).fetchone():
                    raise D.Missing("no public build before downgrade")
                with closing(D.sqlite_open(file)) as destination:
                    db.backup(destination)
                (folder / "shared.json").write_text(json.dumps([fixtures, view.viewer.character]), encoding="utf8")
            finally:
                await g.bot.close()
    else:
        fixtures, iid = json.loads((folder / "shared.json").read_text(encoding="utf8"))
        with closing(D.connect(str(file))) as db:
            bootstrap(db)
            g = Table(await D.offline_bot(str(file)), db, fixtures, True, False, [])
            try:
                await g.characters()
                g.ch = D.rs.LOUNGE
                with patch.object(D.play, "it", g.interaction):
                    card = await g.edit(D.HERO)
                    view, msg, _ = card.get("bio_button")
                    if view.viewer.character != iid or not msg.flags.ephemeral or card.has("build_open_button"):
                        raise D.Missing("downgraded editor was not private")
                    await g.form(card, "bio_button", residence_input="York")
                    row = db.execute("SELECT owner_user_id, status, residence FROM investigators "
                                     "WHERE investigator_id=?", (iid,)).fetchone()
                    if tuple(row) != (str(g.uid(D.P)), "draft", "York") or any(
                            m.get("controls") and not m["private"] for m in g.line["messages"]):
                        raise D.Missing("downgraded private edit failed")
            finally:
                await g.bot.close()


def main():
    if sys.argv[1] == "--worker":
        # Only the worker can import a game's offline harness. Its cwd selects the release.
        from cross_version import D, Message, Table, bootstrap
        with (patch.object(sqlite3, "connect", D.timed_db), patch.object(D, "Message", Message),
              patch.object(time, "time", lambda: D.instant.timestamp())):
            asyncio.run(shared_draft(sys.argv[2], Path(sys.argv[3]), D, Table, bootstrap))
    else:
        check(sys.argv[1], sys.argv[2])
        print("Open draft downgrade passed")


if __name__ == "__main__":
    main()
