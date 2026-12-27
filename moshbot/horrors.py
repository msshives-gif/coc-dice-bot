"""Campaign opponents. UCR 2, PSG 17–19 and 28–29. Never project the profile into a public roll."""
import re

from engine.storage.channel_links import linked_channel
from engine.table import audience, contracts, results
from engine.table.changes import valid_name
from engine.table.journal import Line
from engine.table.outcomes import refuse, sheet_done
from engine.table.records import Display, Footer, Need, Outcome
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown as escape

from moshbot import attacks, campaigns, combat_content, gear, rules, wounds
from moshbot.content import content


def card(tx, n):
    return tx.execute("SELECT h.*,c.name,c.revision FROM mosh_horrors h JOIN characters c USING(character_id) "
                      "WHERE character_id=?", (n,)).fetchone()


def manager(tx, channel, actor, n=None):
    link = linked_channel(tx, channel)
    if not link or not results.active(tx, link[0]) or not audience.is_gm(tx, link[0], actor):
        return None
    if n is not None:
        row = card(tx, n)
        if not row or row["campaign_id"] != link[0]:
            return None
    return link[0]


def scope(tx, request):
    action = request.action
    if (not request.campaign or request.in_place or action.contest or action.test or not action.character
            or manager(tx, request.channel, request.actor, action.character) != request.campaign):
        campaigns.deny("horror_only")
    roll = action.kind == "start_test"
    return contracts.EventScope("anyone", () if roll else (contracts.EventPermit("horror", action.character),),
                                may=audience.GM, versions=(contracts.TestPermit(),) if roll else (),
                                record_campaign=True)


def profile(row):
    key = "horror_final" if row["wounds"] >= row["max_wounds"] else "horror_profile"
    return render(key, combat=row["combat"] if row["combat"] is not None else render("horror_instinct"),
                  instinct=row["instinct"], ap=row["ap"], wounds=row["wounds"], maximum=row["max_wounds"],
                  health=(f'{row["health"]}/{row["max_health"]}' if row["health"] else render("horror_fragile")))


def summary(row):
    return f'#{row["character_id"]} {escape(row["name"])} · {profile(row)}'


def weapons(tx, n):
    return tx.execute("SELECT * FROM mosh_attacks WHERE character_id=? ORDER BY attack_id", (n,)).fetchall()


def special_note(text):
    return " · " + escape(text) if text else ""


def weapon_line(item):
    return f'#{item["attack_id"]} {escape(item["name"])} · {item["damage"]}{special_note(item["special"])}'


def page(tx, row, user, place):
    cid = row["campaign_id"]
    if place == "private" and not results.active(tx, cid):
        return contracts.Page(render("horror_archived"), (), (), "", ())
    if place != "private" or not audience.is_gm(tx, cid, user):
        return contracts.Page(render("horror_only"), (), (), "", ())
    lines = [escape(row["notes"]), *(weapon_line(item) for item in weapons(tx, row["character_id"]))]
    if row["wounds"] >= row["max_wounds"]:
        lines.append(render("horror_dead"))
    return contracts.Page(summary(row), (), tuple(filter(None, lines)), render("horror_hint"), ())


def valid_text(value, limit):
    return isinstance(value, str) and len(value) <= limit and (not value or value.isprintable()) and "@" not in value


def start(call, name):
    cid = manager(call.tx, call.channel, call.actor)
    data = call.action.data["values"]
    if not cid or cid != data["campaign"]:
        return refuse("horror_only")
    if not valid_name(name) or not valid_text(data["notes"], 160):
        return refuse("horror_invalid")
    n = call.character
    call.tx.execute("INSERT INTO mosh_horrors VALUES(?,?,?,?,?,0,?,?,?,?)",
                    (n, cid, data["combat"], data["instinct"], data["ap"], data["wounds"],
                     data["health"], data["health"], data["notes"]))
    call.journal.event("horror", n, lines=(Line("name", None, name),))
    return sheet_done(n)


def arm(call, data):
    tx, n = call.tx, call.character
    name, expr, special = data["name"], data["damage"], data["special"]
    if (not valid_name(name) or not valid_text(name, 40) or not valid_text(special, 100)
            or not (combat_content.DICE.fullmatch(expr) or re.fullmatch("[0-9]{1,4}", expr))):
        return refuse("horror_invalid")
    key = data["attack_id"]
    if key is None:
        if len(weapons(tx, n)) >= 4:
            return refuse("horror_limit")
        key = tx.execute("INSERT INTO mosh_attacks(character_id,name,damage,special) VALUES(?,?,?,?)",
                         (n, name, expr, special)).lastrowid
    elif not tx.execute("UPDATE mosh_attacks SET name=?,damage=?,special=? WHERE character_id=? AND attack_id=?",
                        (name, expr, special, n, key)).rowcount:
        return refuse("horror_attack_missing")
    return render("horror_armed", attack=key, name=escape(name), damage=expr, special=special_note(special))


def hit(call, row, data):
    n = call.character
    if row["wounds"] >= row["max_wounds"]:
        return refuse("horror_dead")
    lines = [summary(row)]
    suit = dict(dr=0, ap=row["ap"], armour=row["name"])
    if data["direct"]:
        if data["amount"] is not None or data["aa"] or data["cover"] or data["breaks"]:
            return refuse("hit_direct_only")
        lines.append(render("hit_direct"))
        amount = 0
    else:
        cover = {}
        if data["cover"]:
            covers = (content().combat or {}).get("cover", {})
            cover = covers.get(gear.find(covers, data["cover"]))
            if not cover:
                return refuse("hit_no_cover", covers=", ".join(covers))
        if data["amount"] is None:
            return refuse("hit_amount")
        amount = wounds.protection(suit, data["amount"], cover, data["aa"], data["breaks"], lines)
        if not isinstance(amount, int):
            return amount
    health, maximum = row["health"], row["max_health"]
    gained = int(data["direct"] or amount > 0)
    if health and not data["direct"]:
        gained, health = wounds.pools(health, maximum, amount)
    gained = min(gained, row["max_wounds"] - row["wounds"])
    count = row["wounds"] + gained
    lines.append(render("horror_gained", n=gained))
    after = dict(row, wounds=count, health=health, ap=suit["ap"])
    lines.append(profile(after))
    if count == row["max_wounds"]:
        lines.append(render("horror_dead"))
    elif gained:
        lines.append(render("horror_tactics"))
    text = "\n".join(lines)
    if not call.confirmed:
        return Outcome("needs", need=Need(("combat",), text, dict(revision=row["revision"])))
    call.tx.execute("UPDATE mosh_horrors SET health=?,wounds=?,ap=? WHERE character_id=?",
                    (health, count, suit["ap"], n))
    return text


def change(call, data):
    row = card(call.tx, call.character)
    text = arm(call, data) if data["move"] == "arm" else hit(call, row, data)
    if isinstance(text, Outcome):
        return text
    contracts.revise(call.tx, call.character)
    call.journal.event("horror", call.character, lines=(Line("combat", None, text),))
    return Outcome("done", detail=Msg("horror_saved", body=text))


def roll(call, options):
    row = card(call.tx, call.character)
    if not row or call.authority not in audience.gm_roles():
        return refuse("horror_only")
    if row["wounds"] >= row["max_wounds"]:
        return refuse("horror_dead")
    attack = options["attack_id"]
    target = row["instinct"]
    if attack is not None:
        item = next((w for w in weapons(call.tx, call.character) if w["attack_id"] == attack), None)
        if not item:
            return refuse("horror_attack_missing")
    combat = attack is not None or options.get("combat", False)
    if combat and row["combat"] is not None:
        target = row["combat"]
    label = render("horror_attack" if attack else "horror_combat" if combat else "horror_check")
    if combat and row["combat"] is None:
        label = render("horror_substitute") if not attack else label + " · " + render("horror_substitute")
    test = call.journal.reserve("horror", label, visibility="concealed" if options["secret"] else "public")
    edge = int(options["advantage"]) - int(options["disadvantage"])
    faces = [x % 100 for x in call.dice(1 + abs(edge), 100)]
    reading = rules.check(faces, target, edge)
    reading.update(kind="horror", faces=faces, edge=edge, target=target, name=row["name"])
    if attack:
        damage = dict(item, edge=int(options["damage_plus"]) - int(options["damage_minus"]))
        del damage["character_id"]
        if reading["passed"]:
            attacks.damage(call, damage, {})
        reading["attack"] = damage
    call.journal.reading(test, reading, (), (), source="thrown")
    return Outcome("done")


def display(tx, test, viewer, place, size, word):
    saved = test.history[0].record
    if size == "line":
        return Display(test.label, 0, (f"{test.label} · {word}",), (), "")
    sign = {-1: " [−]", 0: "", 1: " [+]"}
    lines = [render("horror_roll", sign=sign[saved["edge"]], dice=rules.dice_text(saved["faces"]), kept=saved["kept"], result=word)]
    private = place == "private" and audience.is_gm(tx, test.campaign, viewer.user) and results.active(tx, test.campaign)
    if private:
        lines.append(render("horror_target", name=escape(saved["name"]), target=saved["target"]))
    if attack := saved.get("attack"):
        if private:
            lines.append(weapon_line(attack))
        if "amount" in attack:
            lines.append(render("horror_damage", sign=sign[attack["edge"]],
                                dice=attacks.damage_dice(attack) or "—",
                                amount=attack["amount"]))
            lines.append(render("horror_apply"))
        else:
            lines.append(render("hit_miss"))
    lines.append(f"<@{test.roller}>")
    return Display(test.label, 0x753E61, tuple(lines), (), Footer(number=test.id))
