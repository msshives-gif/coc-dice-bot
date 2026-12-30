"""The campaign of origin is immutable, even across a copy or a change of channel links."""
from engine.storage.channel_links import linked_channel, linked_to_campaign
from engine.table import audience, authority, contracts as c, results
from engine.table.outcomes import refuse
from engine.text.i18n import render

KINDS = ("rival", "nemesis", "minion")


def campaign(tx, n):
    row = tx.execute("SELECT campaign_id FROM eote_cards WHERE character_id=?", (n,)).fetchone()
    return row[0] if row else None


def manager(tx, n, user):
    origin = campaign(tx, n)
    return origin and audience.is_gm(tx, origin, user)


def create(call):
    link = linked_channel(call.tx, call.channel)
    if not link or not audience.is_gm(call.tx, link[0], call.actor):
        raise authority.Cancel(refuse("fight_gm"))
    call.tx.execute("INSERT INTO eote_cards VALUES (?,?)", (call.character, link[0]))


def named_campaign(tx, n, test=None, contest=None, key=""):
    origin = campaign(tx, n)
    if key == "start_test":
        return origin
    if not test or contest or not key.startswith(("hit_", "inj_", "crit_", "heal_")):
        return None
    row = tx.execute("""
        SELECT t.campaign_id, t.channel, t.character_id, CASE WHEN ? THEN json_extract(v.record,'$.labels.recovery.target')
               ELSE json_extract(v.record,'$.labels.attack.target') END
        FROM tests t JOIN test_versions v USING(test_id)
        WHERE t.test_id=? AND v.version=1 AND t.visibility='public'
    """, (key.startswith("heal_"), test)).fetchone()
    if not row:
        return None
    cid, channel, actor, target = row
    if not cid or not linked_to_campaign(tx, channel, cid) or not results.active(tx, cid):
        return None
    if key.startswith("crit_"):
        return origin if origin == cid and n == actor else None
    if n == target and (origin == cid or tx.execute(
            "SELECT 1 FROM campaign_cast WHERE campaign_id=? AND character_id=? AND status='active'",
            (cid, n)).fetchone()):
        return cid


def scope(tx, request):
    a, cid, user = request.action, request.campaign, request.actor
    n = a.character
    if not n:
        return
    origin = campaign(tx, n)
    if origin and not audience.is_gm(tx, origin, user):
        raise authority.Cancel(refuse("fight_gm"))
    if a.kind == "start_test" and origin:
        from eotebot.campaigns import verify_table

        verify_table(tx, request, a.data["options"])
        if not results.active(tx, origin):
            raise authority.Cancel(refuse("camp_inactive"))
        if cid != origin or not linked_to_campaign(tx, request.channel, cid):
            raise authority.Cancel(refuse("fight_gm"))
        events = (c.EventPermit("secret_test", n),) if a.data["options"].get("concealed") else ()
        return c.EventScope("anyone", events, optional=(c.EventPermit("recovery", n),),
                            may=audience.GM, versions=(c.TestPermit(),), record_campaign=True)
    if not (a.test and a.offer and request.in_place and cid and audience.is_gm(tx, cid, user)):
        return
    if named_campaign(tx, n, a.test, a.contest, a.offer) != cid:
        return
    version, = tx.execute("SELECT max(version) FROM test_versions WHERE test_id=?", (a.test,)).fetchone()
    events = ()
    if a.offer == "heal_apply":
        events = (c.EventPermit("recovery", n),)
    elif a.offer == "hit_apply":
        events = (c.EventPermit("hit", n),)
    elif a.offer.startswith("inj_apply"):
        events = (c.EventPermit("injury", n),)
    return c.EventScope("anyone", events, may=audience.GM, versions=(c.TestPermit(a.test, version + 1),))


def listed(tx, cid, *, names_only=False, acting=False):
    from eotebot import minions
    items = []
    for row in tx.execute(
            "SELECT character_id,name,variant,members,wounds,wound_threshold FROM live_characters "
            "JOIN eote_cards USING(character_id) JOIN eote_sheets USING(character_id) "
            "WHERE campaign_id=? AND finished=1 ORDER BY character_id", (cid,)):
        if acting and row["variant"] == "minion" and not minions.standing(row):
            continue
        name = row["name"]
        if not names_only:
            name += " · " + render("fight_" + row["variant"])
            if row["variant"] == "minion":
                name += " · " + minions.count(row)
        items.append((row["character_id"], name))
    return items


def actors(tx, table, user):
    yield from tx.execute("SELECT character_id,name FROM live_characters JOIN eote_sheets USING(character_id) "
                          "WHERE owner=? AND variant='eote' AND finished=1 ORDER BY character_id", (str(user),))
    if table.get("role") in audience.gm_roles():
        yield from listed(tx, table["cid"], acting=True)
