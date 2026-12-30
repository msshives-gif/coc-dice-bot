"""Campaign encounters. Core pp. 198–200, 220, 390. No turns or rounds are stored."""
from engine.storage.channel_links import linked_channel
from engine.table import actions, audience, contracts, pings, recovery, results
from engine.table.journal import Line
from engine.table.outcomes import refuse
from engine.table.records import Action, Need, Outcome, Request
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_typed
from eotebot import cards, changes, checks, sheet
from eotebot.content import content


def current(tx, cid, place=None):
    return tx.execute("SELECT * FROM eote_encounters WHERE campaign_id=? AND status!='closed' "
                      "AND (? IS NULL OR place=?)", (cid, place, place)).fetchone()


def get(tx, number):
    return tx.execute("SELECT * FROM eote_encounters WHERE encounter_id=?", (number,)).fetchone()


def entries(tx, encounter):
    return tx.execute("SELECT * FROM eote_initiative WHERE encounter_id=? AND withdrawn=0 "
                      "ORDER BY test_id", (encounter,)).fetchall()


# Owner question 1. This removable section is the opening comparison only.
def ranking(rows):
    def key(row):
        return -row["successes"], -row["advantage"], row["npc"]

    ordered = sorted(rows, key=key)
    rank = 0
    for i, row in enumerate(ordered):
        if not i or key(row) != key(ordered[i-1]):
            rank = i + 1
        tied = rank <= i or i+1 < len(ordered) and key(row) == key(ordered[i+1])
        yield rank, tied, row


def slots(rows):
    for rank, tied, row in ranking(rows):
        yield render("enc_rank", rank=rank, tie="=" if tied else "", name=escape_typed(row["name"]),
                     side=render("enc_npc" if row["npc"] else "enc_player"),
                     successes=row["successes"], advantage=row["advantage"])


def jump(row):
    if row["message"]:
        return f'https://discord.com/channels/{row["guild"]}/{row["channel"]}/{row["message"]}'
    return f'<#{row["channel"]}>'


def roll_link(tx, number, guild):
    channel, post, shown = tx.execute("SELECT channel,post,coalesce(shown_id,test_id) FROM tests WHERE test_id=?",
                                     (number,)).fetchone()
    return f"https://discord.com/channels/{guild}/{channel}/{post}" if post else f"<#{channel}> /rolls #{shown}"


def entry_labels(tx, number):
    for rank, tied, row in ranking(entries(tx, number)):
        side = render("enc_npc" if row["npc"] else "enc_player")
        label = render("enc_entry", n=row["character_id"], side=side, rank=rank, tie="=" if tied else "",
                       successes=row["successes"], advantage=row["advantage"], name=row["name"])
        yield row, label


def choices(tx, cid, actor, kind, number):
    if kind == "withdraw":
        if not audience.is_gm(tx, cid, actor):
            return []
        return [(r["test_id"], label) for r, label in entry_labels(tx, number)]
    if kind != "recover" and audience.is_gm(tx, cid, actor):
        labels = {r["character_id"]: label for r, label in entry_labels(tx, number)} if kind == "move" else {}
        return [(n, labels.get(n, f"#{n} · {name}")) for n, name in cards.listed(tx, cid)]
    if kind == "recover":
        return [(n, f"#{n} · {name}") for n, name in tx.execute(
            "SELECT character_id,name FROM eote_recovery JOIN live_characters USING(character_id) "
            "WHERE encounter_id=? AND owner=? AND lapsed=0 AND test_id IS NULL ORDER BY character_id",
            (number, str(actor)))]
    return [(n, f"#{n} · {name}") for n, name in tx.execute(
        "SELECT character_id,name FROM campaign_cast JOIN live_characters USING(character_id) "
        "WHERE campaign_id=? AND user_id=? AND status='active' AND owner=? ORDER BY character_id",
        (cid, str(actor), str(actor)))]


def access(tx, cid, actor, channel, kind, number=None, post=None):
    if not content().recovery:
        return refuse("recovery_missing")
    if not results.active(tx, cid):
        return refuse("camp_inactive")
    link = linked_channel(tx, channel)
    if not link or link[0] != cid:
        return refuse("dest_link")
    if kind in ("open", "withdraw", "end") and not audience.is_gm(tx, cid, actor):
        return refuse("enc_gm")
    if kind != "open":
        row = current(tx, cid)
        if not row or row["encounter_id"] != number or (
                row["status"] != ("recovery" if kind == "recover" else "open")):
            return refuse("enc_lapsed" if kind == "recover" else "enc_changed" if kind == "end" else "enc_closed")
        if row["channel"] != str(channel) or not post or row["message"] != post:
            return refuse("enc_replaced", link=jump(row))


def submit(path, request, actor, channel, guild, cid, kind, number=None, choice=None, *, post=None, revision=None):
    action = Action("encounter", choice if kind == "move" else None,
                    data=dict(kind=kind, encounter=number, choice=choice, guild=str(guild), post=post, revision=revision))
    return actions.run(path, Request(str(request), str(actor), str(channel), action, campaign=cid), write)


def scope(tx, request):
    a = request.action
    data = a.data
    if why := access(tx, request.campaign, request.actor, request.channel, data["kind"], data["encounter"], data["post"]):
        from engine.table.authority import Cancel
        raise Cancel(why)
    return contracts.EventScope("anyone", (contracts.EventPermit("encounter", a.character),), record_campaign=True)


def write(call):
    tx, cid, actor = call.tx, call.campaign, call.actor
    data = call.action.data
    kind, number, choice = data["kind"], data["encounter"], data["choice"]
    notify = ()
    if kind == "open":
        row = current(tx, cid)
        if row and row["status"] == "open":
            return refuse("enc_duplicate", link=jump(row))
        if (row["encounter_id"] if row else None) != number or (row and data["post"] != row["message"]):
            return refuse("enc_changed")
        if row:
            tx.execute("UPDATE eote_encounters SET status='closed' WHERE encounter_id=?", (row["encounter_id"],))
        number = tx.execute("INSERT INTO eote_encounters(campaign_id,place,channel,guild) VALUES(?,?,?,?)",
                            (cid, str(linked_channel(tx, call.channel)[1]), call.channel, data["guild"])).lastrowid
        detail = number
    elif kind == "end":
        if not call.confirmed:
            cast = [list(r) for r in tx.execute(
                "SELECT character_id,user_id FROM campaign_cast WHERE campaign_id=? AND status='active' "
                "ORDER BY character_id", (cid,))]
            terms = dict(cast=cast, slots=[r["test_id"] for r in entries(tx, number)])
            return Outcome("needs", need=Need(("end",), render("enc_end_preview"), terms))
        tx.execute("UPDATE eote_encounters SET status='recovery',message=NULL WHERE encounter_id=?", (number,))
        tx.execute("INSERT INTO eote_recovery(encounter_id,character_id) "
                   "SELECT ?,character_id FROM campaign_cast WHERE campaign_id=? AND status='active'", (number, cid))
        notify = pings.recipients(actor, tx=tx, invited=tuple(n for n, in tx.execute(
            "SELECT character_id FROM eote_recovery WHERE encounter_id=?", (number,))))
        detail = Msg("enc_ended")
    elif kind == "withdraw":
        label = dict(choices(tx, cid, actor, kind, number)).get(choice)
        if not label:
            return refuse("enc_gone")
        tx.execute("UPDATE eote_initiative SET withdrawn=1 WHERE test_id=?", (choice,))
        detail = render("enc_withdrawn", name=escape_typed(label), link=roll_link(tx, choice, data["guild"]))
        notify = pings.recipients(actor, tx=tx, invited=tuple(n for n, in tx.execute(
            "SELECT character_id FROM eote_initiative WHERE test_id=? AND npc=0", (choice,))))
    elif kind == "move":
        label = dict(choices(tx, cid, actor, kind, number)).get(choice)
        if not label:
            return refuse("enc_choose")
        row = sheet.sheet(tx, choice)
        if row["revision"] != data["revision"]:
            return refuse("enc_stale")
        if row["variant"] == "minion":
            return refuse("enc_voluntary")
        field = "wounds" if row["variant"] == "rival" else "strain"
        rules = content().recovery
        old = row[field]
        value = old + rules["cost"]
        if value > (changes.wound_limit(row) if field == "wounds" else sheet.LIMIT):
            return refuse("fight_overflow")
        row[field] = value
        changes.write_track(call, field, value)
        detail = render("enc_spent", name=escape_typed(label), amount=rules["cost"],
                        field=sheet.label(field), maximum=rules["maximum"])
        warnings = "\n".join(sheet.warnings(row))
        call.journal.event("encounter", choice, lines=(Line(field, old, value),))
        return Outcome("done", detail=(detail, warnings, row["variant"] != "eote"))
    else:
        return refuse("enc_closed")
    call.journal.event("encounter", None, lines=(Line(kind, None, number),))
    return Outcome("done", detail=detail, notify=notify)


def prepare(call, group, values, kind, number, post):
    tx, n = call.tx, call.character
    row = get(tx, number)
    if not row:
        checks.deny("enc_closed")
    cid = row["campaign_id"]
    if why := access(tx, cid, call.actor, call.channel, kind, number, post):
        from engine.table.authority import Cancel
        raise Cancel(why)
    if n not in dict(choices(tx, cid, call.actor, kind, number)):
        checks.deny("enc_lapsed" if kind == "recover" else "enc_choose")
    rules = content().recovery
    if kind == "initiative":
        prior = tx.execute("SELECT test_id FROM eote_initiative WHERE encounter_id=? AND character_id=? "
                           "AND withdrawn=0", (number, n)).fetchone()
        if prior:
            checks.deny("enc_again", link=roll_link(tx, prior[0], row["guild"]))
        skills = rules["ready"], rules["unsure"]
    else:
        skills = rules["compose"], rules["focus"]
    if group.subject.key not in skills:
        checks.deny("enc_choose")
    if group.subject.key == rules["ready"]:
        group.notes.append(render("enc_ready"))
    elif group.subject.key == rules["unsure"]:
        group.notes.append(render("enc_unsure"))
    if not call.confirmed and cards.campaign(tx, n):
        group.notes.append(render("enc_public"))
    values["difficulty"] = rules[kind]
    group.revisions.update(recovery=rules["digest"], actor_revision=sheet.sheet(tx, n)["revision"])
    group.notes.append(render("enc_" + kind) + " · " + jump(row))
    return dict(kind=kind, encounter_id=number)


def record(call, test, plan, net):
    tx, n = call.tx, call.character
    if plan["kind"] == "initiative":
        row = sheet.sheet(tx, n)
        tx.execute("INSERT INTO eote_initiative(test_id,encounter_id,character_id,name,npc,successes,advantage) "
                   "VALUES(?,?,?,?,?,?,?)", (test, plan["encounter_id"], n, row["name"], row["variant"] != "eote",
                                             max(0, net["result"]), max(0, net["effects"])))
    else:
        tx.execute("UPDATE eote_recovery SET test_id=? WHERE encounter_id=? AND character_id=?",
                   (test, plan["encounter_id"], n))


def lapse(tx, n, number, event):
    tx.execute("UPDATE eote_recovery SET lapsed=1 WHERE character_id=? AND encounter_id=?", (n, number))


def offer(n, number, link):
    return recovery.Item("strain", number, recovery.NEVER, "owner", render("enc_settle", link=link),
                         "enc_block", "End-of-encounter recovery",
                         lambda tx, key, event: lapse(tx, n, key, event), forfeit=Msg("enc_forfeit"))


def offers(tx, n):
    for row in tx.execute("SELECT e.* FROM eote_encounters e JOIN eote_recovery USING(encounter_id) "
                          "WHERE status='recovery' AND character_id=? AND test_id IS NULL AND lapsed=0", (n,)):
        yield offer(n, row["encounter_id"], jump(row))
