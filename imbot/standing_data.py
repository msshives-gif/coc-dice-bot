"""Installation and transfer from a completed creation record (core pp. 56–73, Guide p. 44)."""
from engine.storage.one_tx import one_tx


COLUMNS = ("faction", "contact", "rating", "temporary")
WIDTH = 64


def validate(data, check):
    if "personal" not in data:
        return None
    values = data["personal"]
    keys = {"low", "high", "usual", "contacts", "step", "test_sl_per_point"}
    check.require(isinstance(values, dict) and values.keys() == keys, "personal", "incomplete or unknown fields")
    for key, value in values.items():
        check.integer(value, "personal." + key)
        check.require(abs(value) <= 999 and (key == "low" or value > 0), "personal." + key, "invalid scale")
    check.require(values["low"] <= -values["step"] and values["step"] <= values["usual"] <= values["high"],
                  "personal", "inconsistent bounds")
    return values


def clean(text):
    return " ".join(text.split())


def split_contact(text):
    # A free-form older answer can include titles or notes. Never infer a faction from a lone name.
    parts = [clean(s) for s in text.split(",")]
    if len(parts) == 2 and all(s and len(s) <= WIDTH and s.isprintable() for s in parts):
        return parts


def bounded(value, scale):
    return max(scale["low"], min(scale["high"], value)) if scale else value


# Distinguish both reviewed and new sheets from the first, unversioned backfill.
# Reuse the seed so an installation that has already recorded 114 needs no second migration.
CHECK = "v2:check:"
DONE = "v2:done:"


def legacy(tx, n):
    saved = tx.execute("SELECT unresolved FROM im_standing_seed WHERE character_id=?", (n,)).fetchone()
    if not saved:
        # New ordinary sheets record DONE at Finish. Absence on a finished sheet predates the feature.
        finished = tx.execute("SELECT finished FROM im_sheets WHERE character_id=?", (n,)).fetchone()
        return bool(finished and finished[0]), ""
    text = saved[0]
    return text.startswith(CHECK), text.removeprefix(CHECK).removeprefix(DONE)


def checked(tx, n):
    review, text = legacy(tx, n)
    if review:
        tx.execute("INSERT INTO im_standing_seed VALUES (?,?) ON CONFLICT(character_id) DO UPDATE SET "
                   "unresolved=excluded.unresolved", (n, DONE + text))
    return review


def _known(tx, n, data, parts):
    names = set((data.patrons or {}).get("factions", {}))
    creation = data.creation or {}
    names.update(row["name"] for row in creation.get("factions", {}).values())
    names.update(row["influence"] for key in ("factions", "duties") for row in creation.get(key, {}).values())
    names.update(f for f, in tx.execute("SELECT faction FROM im_standing WHERE character_id=? "
                                        "AND (contact='' OR rating IS NOT NULL)", (n,)))
    for entry, option in tx.execute("SELECT entry,option FROM im_talents WHERE character_id=?", (n,)):
        if data.talents.entries[entry]["effects"].get("influence"):
            names.add(option)
    return parts[1].casefold() in {clean(name).casefold() for name in names}


def seed(tx, n, data, *, older=False):
    prior = tx.execute("SELECT unresolved FROM im_standing_seed WHERE character_id=?", (n,)).fetchone()
    if prior and (not older or prior[0].startswith((CHECK, DONE))):
        return
    saved = tx.execute("SELECT influence,level,contact,complete FROM im_steps "
                       "WHERE character_id=? AND step='faction'", (n,)).fetchone()
    unresolved = ""
    if prior:
        unresolved = prior[0]
        # Only retract an untouched automatic guess. The original answer remains in im_steps.
        if saved and (parts := split_contact(saved[2])) and not _known(tx, n, data, parts):
            if tx.execute("DELETE FROM im_standing WHERE character_id=? AND contact=? AND faction=? "
                          "AND rating IS NULL AND temporary=0", (n, *parts)).rowcount:
                unresolved = saved[2]
    elif saved:
        faction, level, contact, complete = saved
        scale = data.personal
        if complete and level == 0:
            unresolved = contact
        elif (complete and clean(faction) and len(faction) <= WIDTH and faction.isprintable()
              and level > 0 and (not scale or level <= scale["high"])):
            seen = {(clean(f).casefold(), clean(c).casefold()) for f, c in tx.execute(
                "SELECT faction,contact FROM im_standing WHERE character_id=?", (n,))}
            if (clean(faction).casefold(), "") not in seen:
                tx.execute("INSERT INTO im_standing(character_id,faction,rating) VALUES (?,?,?)",
                           (n, clean(faction), level))
            parts = split_contact(contact)
            if parts and (not older or _known(tx, n, data, parts)):
                if (parts[1].casefold(), parts[0].casefold()) not in seen:
                    tx.execute("INSERT INTO im_standing(character_id,contact,faction) VALUES (?,?,?)", (n, *parts))
            else:
                unresolved = contact
        else:
            unresolved = " · ".join(filter(None, (f"{faction} {level:+}", contact)))
    tx.execute("INSERT INTO im_standing_seed VALUES (?,?) ON CONFLICT(character_id) DO UPDATE SET "
               "unresolved=excluded.unresolved", (n, (CHECK if older else DONE) + unresolved))


def backfill(conn, data):
    query = ("SELECT character_id FROM im_creation LEFT JOIN im_standing_seed USING(character_id) "
             "WHERE handed "
             "AND (unresolved IS NULL OR (unresolved NOT GLOB 'v2:check:*' AND unresolved NOT GLOB 'v2:done:*')) "
             "ORDER BY character_id")
    if not conn.execute(query).fetchone():
        return
    with one_tx(conn) as tx:
        for n, in tx.execute(query).fetchall():
            seed(tx, n, data, older=True)
