"""Campaign opponents. UCR 2, PSG 17–19 and 28–29. Never project the profile into a public roll."""
from engine.storage.channel_links import linked_channel
from engine.table import audience, contracts, results
from engine.table.changes import valid_name
from engine.table.journal import Line
from engine.table.outcomes import refuse, sheet_done
from engine.table.records import Need, Outcome
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown as escape

from moshbot import campaigns, cards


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


def page(tx, row, user, place, *, reading=False):
    cid = row["campaign_id"]
    if place == "private" and not reading and not results.active(tx, cid):
        return contracts.Page(render("horror_archived"), (), (), "", ())
    if place != "private" or not audience.is_gm(tx, cid, user):
        return contracts.Page(render("horror_only"), (), (), "", ())
    lines = [escape(row["notes"]), *(cards.weapon_line(item) for item in cards.weapons(tx, row["character_id"]))]
    if row["wounds"] >= row["max_wounds"]:
        lines.append(render("horror_dead"))
    return contracts.Page(summary(row), (), tuple(filter(None, lines)), "" if reading else render("horror_hint"), ())


def start(call, name):
    cid = manager(call.tx, call.channel, call.actor)
    data = call.action.data["values"]
    if not cid or cid != data["campaign"]:
        return refuse("horror_only")
    if not valid_name(name) or not cards.valid_text(data["notes"], 160):
        return refuse("horror_invalid")
    n = call.character
    call.tx.execute("INSERT INTO mosh_horrors VALUES(?,?,?,?,?,0,?,?,?,?)",
                    (n, cid, data["combat"], data["instinct"], data["ap"], data["wounds"],
                     data["health"], data["health"], data["notes"]))
    call.journal.event("horror", n, lines=(Line("name", None, name),))
    return sheet_done(n)


def hit(call, row, data):
    n = call.character
    if row["wounds"] >= row["max_wounds"]:
        return refuse("horror_dead")
    lines = [summary(row)]
    hit_result = cards.hit(dict(row), data, lines)
    if isinstance(hit_result, Outcome):
        return hit_result
    after, gained = hit_result
    count = after["wounds"]
    lines.append(profile(after))
    if count == row["max_wounds"]:
        lines.append(render("horror_dead"))
    elif gained:
        lines.append(render("horror_tactics"))
    text = "\n".join(lines)
    if not call.confirmed:
        return Outcome("needs", need=Need(("combat",), text, dict(revision=row["revision"])))
    call.tx.execute("UPDATE mosh_horrors SET health=?,wounds=?,ap=? WHERE character_id=?",
                    (after["health"], count, after["ap"], n))
    return text


def change(call, data):
    row = card(call.tx, call.character)
    text = cards.arm(call, data) if data["move"] == "arm" else hit(call, row, data)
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
    combat = attack is not None or options.get("combat", False)
    if combat and row["combat"] is not None:
        target = row["combat"]
    label = render("horror_attack" if attack else "horror_combat" if combat else "horror_check")
    if combat and row["combat"] is None:
        label = render("horror_substitute") if not attack else label + " · " + render("horror_substitute")
    return cards.roll(call, row, options, label, target, "horror")


def display(tx, test, viewer, place, size, word):
    private = place == "private" and audience.is_gm(tx, test.campaign, viewer.user) and results.active(tx, test.campaign)
    return cards.display(test, word, private, cards.targets(tx, test), size=size)
