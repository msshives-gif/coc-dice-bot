"""Inspect a stopped SQLite backup before migration. Exit 1 for blockers, 0 for warnings alone."""
from collections import defaultdict
from contextlib import closing
from pathlib import Path
import argparse
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    sys.modules["dotenv"] = None  # Offline inspection never needs bot credentials.

import cocbot
from cocbot.campaigns.questions import _payments
from engine.text.i18n import stored_time


def blockers(db):
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='campaigns'").fetchone():
        yield from _messages(db, "102_coc_campaigns.sql")
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='rolls'").fetchone():
        yield from _messages(db, "105_rolls.sql")


def _messages(db, name):
    # Run exactly the migration's diagnostic SELECT, without its TEMP table or any writes.
    sql = (ROOT / "data/sql" / name).read_text("utf8")
    query = sql.split("CREATE TEMP TABLE migration_errors AS\n", 1)[1].split(";\n", 1)[0]
    if name == "105_rolls.sql":
        # The paired engine step creates any absent destinations empty.
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table in ("tests", "test_versions", "contests", "payments"):
            if table not in tables:
                query = query.replace(f"EXISTS(SELECT 1 FROM {table})", "0")
    for message, in db.execute(query):
        yield message


def warnings(db):
    members, casts, payments = defaultdict(list), defaultdict(list), defaultdict(list)
    for cid, user, role, status, updated in db.execute(
            "SELECT campaign_id,user_id,role,status,updated_at FROM campaign_members "
            "WHERE status IN ('requested','active') ORDER BY campaign_id,user_id"):
        group = "requests" if status == "requested" else f"active {role}"
        members[cid, group, stored_time(updated)].append(user)
    for (cid, group, at), users in members.items():
        if len(users) > 1:
            yield f"campaign_members campaign={cid} tied {group} updated_at={at} users={','.join(users)}"

    for hero, cid, updated in db.execute(
            "SELECT investigator_id,campaign_id,updated_at FROM campaign_investigators JOIN campaigns "
            "USING(campaign_id) WHERE campaign_investigators.status='active' AND campaigns.status='active' "
            "ORDER BY investigator_id,campaign_id"):
        casts[hero].append((cid, stored_time(updated)))
    for hero, entries in casts.items():
        if len(entries) > 1:
            latest = max((at for _, at in entries if at is not None), default=None)
            tied = [cid for cid, at in entries if at == latest]
            note = f", tied latest campaigns={tied}" if len(tied) > 1 else ""
            yield f"campaign_investigators hero={hero} active in campaigns={[c for c, _ in entries]}{note}"

    for cid, in db.execute("SELECT campaign_id FROM campaigns WHERE status='active' ORDER BY campaign_id"):
        for hero, reminder in _payments(db, cid, None):
            payments[cid, reminder.asked_at].append(hero)
    for (cid, at), heroes in payments.items():
        if len(heroes) > 1:
            yield f"pulp_events campaign={cid} tied open payments created_at={at} heroes={heroes}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path, help="Path to a consistent copy of the campaign database")
    args = parser.parse_args()
    with closing(sqlite3.connect(args.backup.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        errors = list(blockers(db))
        for error in errors:
            print("ERROR", error)
        notes = list(warnings(db))
        for note in notes:
            print("WARNING", note)
        print(f"{len(errors)} blockers, {len(notes)} warnings")
        return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
