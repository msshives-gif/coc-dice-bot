"""Count work and enumerate delivery addresses only on a newly made backup."""
from collections import Counter
from contextlib import closing
from pathlib import Path
import sqlite3

from engine import launch
from engine.storage.generation import read_generation
from scripts.switch_files import FIRST, KEYS, SECOND, backup, description, digest, now, require, save, snapshot


def activity(db, key):
    servers, channels, locations, addresses = set(), set(), {}, set()
    parents = {}

    def thread(channel, parent):
        if channel and parent and launch.valid_id(str(channel)) and launch.valid_id(str(parent)):
            require(parents.setdefault(str(channel), str(parent)) == str(parent), "Inconsistent thread records.")

    def remember(channel, guild=None):
        if guild and launch.valid_id(str(guild)):
            servers.add(str(guild))
        if not channel or not launch.valid_id(str(channel)):
            return
        channel = str(channel)
        channels.add(channel)
        if guild and str(guild) in servers:
            require(locations.setdefault(channel, str(guild)) == str(guild), "Conflicting channel records.")

    for query in (
        "SELECT channel_id, guild_id FROM campaign_links",
        "SELECT channel, guild FROM open_builds",
        "SELECT DISTINCT channel, NULL FROM tests WHERE local_channel=0",
        """SELECT DISTINCT t.channel, json_extract(v.record,'$.guild_id') FROM tests t
           JOIN test_versions v USING(test_id) WHERE t.local_channel=0 AND json_valid(v.record)""",
        "SELECT DISTINCT channel, NULL FROM contests",
        "SELECT DISTINCT channel_id, NULL FROM question_records",
        "SELECT DISTINCT channel_id, NULL FROM sheet_outbox",
        "SELECT DISTINCT NULL, substr(scope,7) FROM active_characters WHERE scope LIKE 'guild:%'",
    ):
        for row in db.execute(query):
            remember(*row)
    if key == FIRST:
        for query in ("SELECT DISTINCT channel_id, guild_id FROM rolls",
                      "SELECT DISTINCT channel_id, guild_id FROM bug_reports"):
            for row in db.execute(query):
                remember(*row)
        for row in db.execute("""SELECT channel_id,json_extract(dice_json,'$.thread_parent')
                                 FROM rolls WHERE json_valid(dice_json)"""):
            thread(*row)
        for row in db.execute("""SELECT j.key,j.value FROM question_records q,
                                 json_each(CASE WHEN json_valid(q.snapshot) THEN q.snapshot END,'$.thread') j"""):
            thread(*row)
    for row in db.execute("""SELECT destination,json_extract(context,'$.thread_parent')
                             FROM posts WHERE json_valid(context)"""):
        thread(*row)
    # Parent metadata locates a thread. It does not prove play in the parent.
    for channel, parent in parents.items():
        remember(channel, locations.get(parent))
    if key == SECOND:
        for table in ("im_combatants", "im_tasks"):
            for channel, in db.execute(f"SELECT DISTINCT channel FROM {table}"):
                remember(channel)

    queries = [
        "SELECT about_kind,destination,message_id,private FROM posts",
        "SELECT 'test',channel,post,0 FROM tests WHERE post IS NOT NULL",
        "SELECT 'contest',channel,first_post,0 FROM contests WHERE first_post IS NOT NULL",
        "SELECT 'contest',channel,second_post,0 FROM contests WHERE second_post IS NOT NULL",
        "SELECT 'question',channel_id,message_id,0 FROM question_records WHERE message_id IS NOT NULL",
        "SELECT 'draft',channel,message,0 FROM open_builds WHERE message IS NOT NULL",
    ]
    if key == SECOND:
        queries.extend([
            "SELECT 'task',channel,post,0 FROM im_tasks WHERE post IS NOT NULL",
            """SELECT 'board',json_extract(choices,'$.post[0]'),json_extract(choices,'$.post[1]')
               ,0 FROM im_patrons WHERE json_extract(choices,'$.post[1]') IS NOT NULL""",
        ])
    for query in queries:
        for kind, channel, message, hidden in db.execute(query):
            if not hidden:
                remember(channel)
            if message:
                addresses.add((kind, channel or "", message, hidden))

    links = dict(db.execute("""SELECT channel_id,campaign_id FROM campaign_links
                               JOIN campaign_records USING(campaign_id) WHERE status='active'"""))
    return dict(servers=sorted(servers), channels=sorted(channels), locations=locations,
                links=links, parents=parents, posts=sorted(addresses))


def waiting(db, key):
    queries = {
        "questions": "question_records WHERE status='open'",
        "pending": "sheet_outbox WHERE delivery='pending'",
        "claimed": "sheet_outbox WHERE delivery='claimed'",
        "contests": "contests WHERE state='open'",
        "invited": "campaign_people WHERE status='invited'",
        "requests": "campaign_people WHERE status='requested'",
        "drafts": "open_builds",
    }
    if key == SECOND:
        queries.update(tasks="im_tasks WHERE state='open'", boards="im_patrons WHERE phase!='finished'",
                       influence="im_influence_requests WHERE status='waiting'",
                       due="im_corruption WHERE due=1")
    else:
        queries.update(reports="bug_reports WHERE status='open'")
    return {name: db.execute("SELECT count(*) FROM " + clause).fetchone()[0] for name, clause in queries.items()}


def inspect(key, path):
    from engine.storage import migrate

    with launch.using(description(key)), closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        require(migrate.check_database(db), "Expected a migrated database.")
        found = dict(db.execute("SELECT version,name FROM schema_migrations"))
        expected = {m.version: m.name for m in migrate.discover()}
        result = dict(ledger=found, pending=sorted(expected.keys() - found.keys()),
                      unknown=sorted(v for v, name in found.items() if expected.get(v) != name))
        if result["pending"] or result["unknown"]:
            return result
        generation = read_generation(db)
        result.update(lineage=generation.lineage, generation=generation.number, waiting=waiting(db, key),
                      open_questions=db.execute("""SELECT question_id,kind,channel_id,message_id
                          FROM question_records WHERE status='open'""").fetchall(), **activity(db, key))
        return result


def inventory(work, pairs, revision):
    sources = dict(pair.split("=", 1) for pair in pairs)
    require(len(pairs) == len(KEYS) and sources.keys() == set(KEYS))
    rows = {}
    for key in KEYS:
        source = Path(sources[key]).absolute()
        target = snapshot(work, key)
        stamp = backup(source, target)
        row = inspect(key, target)
        rows[key] = dict(row, identity=stamp, path=str(source), release=revision, time=now(), hash=digest(target))
        print(f"{target.name} integrity 1 ledger {len(row['ledger'])} pending migrations {len(row['pending'])} "
              f"unknown {len(row['unknown'])}")
        if "waiting" in row:
            print("servers", len(row["servers"]), "channels", len(row["channels"]), "links", len(row["links"]),
                  "addresses", len({(p[1], p[2]) for p in row["posts"]}))
            print(" ".join(f"{k} {n}" for k, n in row["waiting"].items()))
            kinds = Counter(p[0] for p in row["posts"])
            print("post records", *(f"{k} {kinds[k]}" for k in
                                    ("test", "contest", "reveal", "question", "draft", "board", "task")))
    save(work / "inventory.json", rows)
    print("inventory.json")
    require(all("waiting" in row for row in rows.values()), "Resolve the migration ledger first.")
    unmapped = set().union(*(r["channels"] for r in rows.values()))
    for row in rows.values():
        unmapped.difference_update(row["locations"])
    save(work / "unmapped.json", sorted(unmapped))
    print("unmapped.json", len(unmapped))
    print("both activity", len(set(rows[FIRST]["channels"]).intersection(rows[SECOND]["channels"])),
          "both linked", len(rows[FIRST]["links"].keys() & rows[SECOND]["links"].keys()))
