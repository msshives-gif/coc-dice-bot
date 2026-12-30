"""Combat payments share one pool with the critical purchase (pp. 205–207).
A spend reads the roll but never changes the version that owns an open hit.
"""
from dataclasses import dataclass
import json

from engine.storage.channel_links import linked_to_campaign
from engine.table import audience, authority, contracts as c, pings, results
from engine.table.journal import Line
from engine.table.outcomes import refuse
from engine.table.records import Need, Outcome, Post, Version, in_time
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_typed
from eotebot import cards, checks, dice, sheet
from eotebot.content import content


def ownership(tx, n):
    # A restore or a return transfer cannot revive an old optional spend.
    return tx.execute("SELECT count(*) FROM events WHERE character_id=? AND kind IN ('sheet.archive','sheet.transfer')",
                      (n,)).fetchone()[0]


def mark(call, group, attack):
    from eotebot import encounters
    # Owner question 1. Only attacks and ordinary checks made during combat.
    row = encounters.current(call.tx, call.campaign) if call.campaign else None
    number = row["encounter_id"] if row and row["status"] == "open" else None
    group.revisions["combat_encounter"] = number
    if attack or number:
        return dict(encounter_id=number, ownership=ownership(call.tx, call.character))


def shot(test):
    return test.history[0].record["labels"].get("attack", {})


def eligible(test):
    labels = test.history[0].record["labels"]
    return bool(test.visibility == "public" and test.character and ("combat_check" in labels or shot(test)))


def ledger(tx, test):
    return [dict(row) for row in tx.execute(
        "SELECT * FROM eote_spends WHERE test_id=? ORDER BY sequence", (test.id,))]


def purchase(test):
    return next((v.record for v in test.history[1:] if v.record.get("key") == "crit_buy"), None)


def balance(net, rows, side, bought=None):
    good = side == "good"
    ordinary = max(0, net["effects"] * (1 if good else -1))
    special = net.get("triumph" if good else "despair", 0)
    if good and bought:
        ordinary -= bought["ordinary"]
        special -= bought["special"]
    for item in rows:
        if item["side"] == side:
            ordinary -= item["ordinary"]
            special -= item["special"]
    return ordinary, special


def critical(remaining, rating, count=0):
    ordinary, special = remaining
    possible = ordinary // rating if rating else 0
    paid = min(count, possible)
    return possible + special, paid * rating, count - paid


def triggers(tx, test, count=0):
    original = test.history[0].record
    remaining = balance(original["net"], ledger(tx, test), "good")
    return critical(remaining, shot(test)["weapon"]["rating"], count)


def budget(side, amounts):
    return render("spend_" + side, ordinary=amounts[0], special=amounts[1])


def remaining(test, rows, side):
    return balance(test.history[0].record["net"], rows, side, purchase(test))


def legacy(test):
    bought = purchase(test)
    return bought and "ordinary" not in bought


def closed(tx, test, now):
    if legacy(test):
        return "spend_legacy"
    if not in_time(now, test.history[0].created_at + checks.WINDOW):
        return "spend_late"
    if not results.active(tx, test.campaign):
        return "camp_inactive"
    if test.campaign and not linked_to_campaign(tx, test.channel, test.campaign):
        return "spend_closed"
    labels = test.history[0].record["labels"]
    if "combat_check" in labels:
        if labels["combat_check"]["ownership"] != ownership(tx, test.character):
            return "spend_closed"
    elif tx.execute("SELECT 1 FROM events WHERE character_id=? AND kind IN ('sheet.archive','sheet.transfer') "
                    "AND utc_epoch(created_at)>=?", (test.character, test.history[0].created_at)).fetchone():
        return "spend_closed"
    if not tx.execute("SELECT 1 FROM live_characters WHERE character_id=?", (test.character,)).fetchone():
        return "spend_closed"


def access(tx, test, side, actor, channel, now):
    if not eligible(test) or str(channel) != test.channel:
        return "spend_closed"
    if why := closed(tx, test, now):
        return why
    if side == "bad" or cards.campaign(tx, test.character):
        if not test.campaign or not audience.is_gm(tx, test.campaign, actor):
            return "spend_gm"
        if not cards.campaign(tx, test.character):
            from eotebot.campaigns import Roster
            if not Roster(tx).player(test.campaign, test.character):
                return "spend_closed"
    elif actor != test.roller or actor not in results.holder(tx, test.character)[0]:
        return "spend_owner"
    if not content().spending:
        return "spend_missing"


def show_spending(test, rows):
    return bool(rows) or "combat_check" in test.history[0].record["labels"]


def describe(tx, test, now):
    if not tx or not eligible(test):
        return
    rows = ledger(tx, test)
    if legacy(test):
        yield render("spend_legacy")
        return
    if not show_spending(test, rows):
        return
    if not content().spending and not rows:
        return
    if bought := purchase(test):
        yield render("spend_bought", paid=budget("good", (bought["ordinary"], bought["special"])))
    for item in rows:
        yield render("spend_line", label=item["label"], count=item["quantity"],
                     paid=budget(item["side"], (item["ordinary"], item["special"])))
    if rows:
        yield render("spend_manual")
    for side in ("good", "bad"):
        if any(balance(test.history[0].record["net"], [], side)):
            left = remaining(test, rows, side)
            line = render("spend_left", budget=budget(side, left))
            yield line if any(left) else line + " · " + render("spend_empty")
    if now and (why := closed(tx, test, now)):
        yield render(why)


@dataclass(frozen=True)
class Option:
    code: str
    label: str
    role: str
    ordinary: int
    special: int
    repeat: bool
    key: str


def activation_digest(attack):
    book = content()
    keys = json.loads(attack["weapon"]["qualities"])
    if not book.combat or not keys:
        return None
    terms = {k: book.combat.qualities.get(k) for k in keys}
    rates = {k: v for k, v in (book.spending or {}).items() if v["role"] == "quality"}
    return dice.digest([terms, rates])


def applicable(condition, attack, hit):
    """None means the saved roll lacks evidence. Never sell that effect automatically."""
    if condition == "manual":
        return None
    if condition == "any":
        return True
    if not attack:
        return False
    if condition == "attack":
        return True
    if condition in ("close", "ranged"):
        return attack["ranged"] == (condition == "ranged") if "ranged" in attack else None
    if condition == "hit":
        return hit
    if condition == "damage" and not hit:
        return False
    if not attack.get("target"):
        return None
    if condition == "target":
        return True
    if condition == "damage" and "loss" in attack:
        return attack["loss"] > 0


def activations(attack, code, hit, notes):
    keys = json.loads(attack["weapon"]["qualities"])
    book = content().combat
    qualities = book.qualities if book else {}
    active = [k for k in keys if k in qualities and qualities[k]["active"]]
    if not active:
        return
    if not attack.get("activation") or attack["activation"] != activation_digest(attack):
        notes.append(render("spend_unpriced"))
        return
    for key in active:
        quality = qualities[key]
        mode = quality["activation"]
        if mode != "standard":
            notes.append(quality["label"] + " · " + render("activation_" + mode))
        elif hit:
            yield code + "." + key, quality["label"], quality["cost"]


def options(test, side, rows, actor, notes=None):
    if notes is None:
        notes = []
    attack = shot(test)
    hit = bool(attack and test.history[0].record["net"]["result"] > 0)
    available = remaining(test, rows, side)
    used = {row["code"] for row in rows if row["side"] == side}
    for code, row in content().spending.items():
        role = row["role"]
        if row["side"] != side or (not row["repeat"] and code in used):
            continue
        allowed = applicable(row["condition"], attack, hit)
        if allowed is None:
            notes.append(row["label"] + " · " + render("spend_check_" + row["condition"]))
        if not allowed or role == "critical":
            continue  # Buy critical has the injury target and its own settlement.
        if role == "recover_strain" and (actor["variant"] in ("minion", "rival") or not actor["strain"]):
            continue
        entries = [(code, row["label"], row["cost"])]
        if role == "quality":
            entries = activations(attack, code, hit, notes)
        for name, label, normal in entries:
            if name in used and not row["repeat"]:
                continue
            for special in (False, True):
                cost = row["special"] if special else normal
                if cost and cost <= available[int(special)]:
                    yield Option(name, label, role, 0 if special else cost, cost if special else 0,
                                 row["repeat"], name + (":special" if special else ":ordinary"))


def scope(tx, request):
    test = results.recorded_test(tx, request.action.data["test_id"])
    if test.character != request.action.character or test.campaign != request.campaign:
        raise authority.Cancel(refuse("spend_closed"))
    gm = request.action.data["side"] == "bad" or cards.campaign(tx, test.character)
    return c.EventScope("anyone", (c.EventPermit("spend", test.character),),
                        may=audience.GM if gm else audience.OWNER, record_campaign=bool(test.campaign))


def write(call):
    from eotebot import changes
    tx, n, data = call.tx, call.character, call.action.data
    test = results.recorded_test(tx, data["test_id"])
    side = data["side"]
    if why := access(tx, test, side, call.actor, call.channel, call.now):
        return refuse(why)
    row = sheet.sheet(tx, n)
    rows = ledger(tx, test)
    before = remaining(test, rows, side)
    if data["key"] == "other":
        label = data["label"].strip()
        if not label or len(label) > 60 or not label.isprintable():
            return refuse("spend_text")
        option = Option("@other", escape_typed(label), "story", data["ordinary"], data["special"], False, "other")
    else:
        option = next((o for o in options(test, side, rows, row) if o.key == data["key"]), None)
        if not option:
            return refuse("spend_again")
    count = data["count"]
    if option.role == "recover_strain" and count > row["strain"]:
        return refuse("spend_max", limit=row["strain"])
    ordinary, special = count * option.ordinary, count * option.special
    after = before[0]-ordinary, before[1]-special
    if count < 1 or (count != 1 and not option.repeat) or min(*after, ordinary, special) < 0 or ordinary+special == 0:
        return refuse("spend_cost")
    lines = [Line("spend", None, option.code)]
    text = [render("spend_line", label=option.label, count=count, paid=budget(side, (ordinary, special))),
            render("spend_left", budget=budget(side, after))]
    field = None
    if option.role in ("recover_strain", "suffer_strain"):
        field = "wounds" if row["variant"] in ("minion", "rival") else "strain"
        old = row[field]
        value = old-count if side == "good" else old+count
        value = min(value, changes.wound_limit(row) if field == "wounds" else sheet.LIMIT)
        row[field] = value
        lines.append(Line(field, old, value))
        text.append(render("spend_change", field=sheet.label(field), old=old, new=value))
        text.extend(sheet.warnings(row))
    else:
        text.append(render("spend_manual"))
    if not call.confirmed:
        from eotebot.campaigns import Roster
        roster = Roster(tx)
        return Outcome("needs", need=Need(("symbols",), "\n".join(text), dict(
            seat=roster.membership_revision(test.campaign, call.actor) if test.campaign else None,
            owner_seat=roster.membership_revision(test.campaign, row["owner"]) if test.campaign else None,
            sequence=len(rows), version=test.version, revision=row["revision"], budget=budget(side, before),
            book=dice.digest(content().spending), combat=content().combat.digest if content().combat else "")))
    label = option.label
    if field and row["variant"] == "eote":
        label += " · " + " ".join(text[2:])
    tx.execute("INSERT INTO eote_spends VALUES(?,?,?,?,?,?,?,?)",
               (test.id, len(rows)+1, side, option.code, label, count, ordinary, special))
    notices = ()
    if field and value != old:
        changes.write_track(call, field, value)
        if side == "bad" and row["variant"] == "eote":
            who = pings.recipients(call.actor, tx=tx, changed=(n,))
            if who:
                note = render("spend_notice", owner=who[0], n=test.shown)
                notices = (Post(note, test.campaign, (test.channel,), notify=who),)
    call.journal.event("spend", n, lines=tuple(lines), reads=(Version("test", test.id, test.version),))
    return Outcome("done", detail=Msg("spend_saved", reading="\n".join(text)), announcements=notices)
