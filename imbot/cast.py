"""Current cast and the narrow set of sheet events a GM can write for it."""
import json
from dataclasses import replace

from engine.table import pings
from engine.table import shown_ids
from engine.storage import campaigns
from engine.table.records import Post
from engine.storage.channel_links import linked_channel, linked_to_campaign
from engine.table import audience, authority, contracts
from engine.table.results import revealed_requests
from engine.table.campaigns import Membership
from engine.table.console_text import mention
from engine.table.records import Outcome
from engine.text import limits
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown
from imbot import influence


# Command operation -> the one event its existing writer records per sheet.
EVENTS = {"extended": "extended", "standing": "standing", "standing_mission": "standing_mission",
          "xp_award": "xp_award", "refund": "xp_refund", "session": "session",
          "damage": "damage", "critical": "critical", "treat": "treated", "heal": "heal",
          "condition": "condition", "uncondition": "condition", "fumble": "fumble", "corruption": "corruption"}


def sheets(tx, campaign):
    return tx.execute("""
        SELECT p.character_id, c.name, c.owner, p.user_id, s.finished, c.variant
        FROM campaign_cast p LEFT JOIN characters c USING(character_id)
        LEFT JOIN im_sheets s USING(character_id)
        WHERE p.campaign_id=? AND p.status='active' ORDER BY p.character_id""", (campaign,)).fetchall()


def _refuse(key, **params):
    raise authority.Cancel(Outcome("refused", Msg(key, **params)))


def test_scope(tx, request):
    """Only a single, unpaid sheet test in this campaign's linked place."""
    cid, action = request.campaign, request.action
    if not audience.is_gm(tx, cid, request.actor):
        _refuse("secret_gm")
    if campaigns.record(tx, cid)[2] != "active":
        _refuse("camp_inactive")
    if request.in_place or not linked_to_campaign(tx, request.channel, cid):
        _refuse("secret_place")
    if not secret_target(tx, cid, action.character):
        _refuse("cast_target")
    options = action.data["options"]
    if (options["concealed"] is not True or action.contest is not None or action.test is not None
            or action.offer or action.typed_name is not None or action.number is not None
            or options.keys() - {"concealed", "difficulty", "modifier", "added", "advantage", "disadvantage", "influence"}):
        _refuse("roll_options")
    permit = contracts.EventPermit("secret_test", action.character)
    return contracts.EventScope("anyone", (permit,), may=audience.GM, record_campaign=True,
                                versions=(contracts.TestPermit(),))


def secret_target(tx, cid, character):
    from imbot import combatants  # combatant edits use cast notices
    return eligible(tx, cid, character) or (cid and combatants.campaign(tx, character) == cid)


def eligible(tx, cid, character):
    return any(n == character and owner == player and finished and variant == "im"
               for n, _, owner, player, finished, variant in sheets(tx, cid))


def scope(tx, request):
    """Resolve again inside the transaction, before the runner reads even the first sheet."""
    cid, action = request.campaign, request.action
    if not audience.is_gm(tx, cid, request.actor):
        _refuse("cast_gm")
    if campaigns.record(tx, cid)[2] != "active":
        _refuse("camp_inactive")
    data = action.data["data"]
    if data.get("linked") != linked_to_campaign(tx, request.channel, cid):
        _refuse("standing_link")
    if not data.get("explicit"):
        link = linked_channel(tx, request.channel)
        if (link and link[0] != cid) or (not link and data.get("linked")):
            _refuse("cast_place")
    operation = data.get("operation")
    if operation == "extended" and data.get("op") in ("close", "cancel"):
        # A former lead is no longer in the cast. Only the original task can be closed.
        if not tx.execute("SELECT 1 FROM im_tasks WHERE task_id=? AND campaign_id=? AND character_id=? AND channel=?",
                          (data.get("task"), cid, action.character, request.channel)).fetchone():
            _refuse("ext_missing")
        return contracts.EventScope("anyone", (contracts.EventPermit("extended", action.character),),
                                    may=audience.GM, record_campaign=True)
    if operation == "superiority" and action.character is None:
        return contracts.EventScope("anyone", (), may=audience.GM, record_campaign=True)
    all_sheets = operation in ("xp_award", "session", "standing_mission") and action.character is None
    if operation not in EVENTS or operation in ("session", "standing_mission") and not all_sheets:
        _refuse("cast_target")
    permits = []
    for number, name, owner, player, finished, variant in sheets(tx, cid):
        if not all_sheets and number != action.character:
            continue
        if not finished or variant != "im" or owner != player:
            _refuse("cast_missing", sheet=number, name=escape_markdown(name or "—"))
        permits.append(contracts.EventPermit(EVENTS[operation], number))
    if not permits:
        _refuse("cast_empty" if all_sheets else "cast_target")
    return contracts.EventScope("anyone", tuple(permits), may=audience.GM, record_campaign=True)


def ask_gm(tx, number, kind):
    """A1 and R26 apply to the character, even in a different channel."""
    playing = Membership(tx).participations(number)
    if playing:
        camp = playing[0]
        people = [mention(user) for user, role in tx.execute(
            "SELECT user_id, role FROM campaign_people WHERE campaign_id=? AND status='active' ORDER BY user_id",
            (camp.id,)) if role in audience.gm_roles()]
        return Msg("cast_ask_" + kind, gms=", ".join(people), name=escape_markdown(camp.name), id=camp.id)


def refund_hint(restriction, awarding_campaign):
    """Never refer an owner to a different campaign's GMs for a reversal."""
    if restriction and awarding_campaign != restriction.params["id"]:
        return Msg("cast_other_award", id=awarding_campaign)
    return restriction


def latest_award(tx, character):
    """Return entry and campaign only for an original GM award."""
    row = tx.execute("""
        SELECT p.entry, e.campaign_id, e.authority, e.character_id FROM im_xp_active p
        JOIN events e USING(event_id) WHERE p.character_id=? AND p.target=''
        ORDER BY p.entry DESC LIMIT 1""", (character,)).fetchone()
    if row and row[2] in audience.gm_roles() and row[3] == character:
        return row[0], row[1]
    return None, None


def stamp(actor, when):
    return render("cast_by", gm=mention(actor), when=when)


DECISIONS = ("secret_test", "card", "card_answer", "attack", "attack_back", "attack_declined", "attack_manual",
             "xp_spend", "talent_decision", "talent_cancel")


def changes(call, *, changed=(), invited=()):
    """Read only this write's value lines. A new session may reset nothing."""
    sheets = list(changed)
    for sheet, kind, raw in call.tx.execute("SELECT character_id,kind,lines FROM events WHERE request=? ORDER BY event_id",
                                            (call.request,)):
        if kind in ("xp_award", "xp_refund"):
            sheets.append(sheet)
        elif kind in EVENTS.values() or kind in ("attack", "attack_back"):
            keys = {"standing", "condition", "critical", "treated", "wounds", "settled", "added_source",
                    "shield_broken", "field_collapsed", "rend", "armour_destroyed"}
            if kind == "standing":
                keys.add("reminder")  # A confirmed dismissal changes the reminder on the sheet.
            if any((kind == "session" or line["key"] in keys) and line["old"] != line["new"]
                   for line in json.loads(raw)):
                sheets.append(sheet)
    return pings.recipients(call.actor, tx=call.tx, changed=sheets, invited=invited)


def announced(call, outcome):
    """An extra signed post for a GM roll, including when the original post is only edited."""
    if outcome.status != "done" or call.authority not in audience.gm_roles():
        return outcome
    event = call.tx.execute("""
        SELECT e.character_id,c.name,e.actor,e.created_at,e.kind,e.lines,e.campaign_id
        FROM events e JOIN characters c USING(character_id) WHERE e.request=? AND e.character_id=?""",
        (call.request, call.character)).fetchone()
    post = Post.capture(call.tx, call.campaign, call.channel, notice(call.tx, event, public=True),
                        notify=changes(call))
    return replace(outcome, announcements=(post,))


def notice(tx, event, *, public=False, shown=None):
    """The same signed result on the post, the receipt and the owner's sheet."""
    from imbot import wound_text  # wound_text uses the sheet's labels
    character, name, actor, when, kind, raw, cid = event
    lines = json.loads(raw)
    if shown is None and (kind == "card_answer" or kind.startswith("attack")):
        shown = shown_ids.shown_many(tx, (lines[0]["new"],))
    if kind == "extended":
        return lines[0]["new"]
    heading = render("cast_notice", by=stamp(actor, when), sheet=character,
                     name=escape_markdown(name or "—"), campaign=cid)
    if kind == "talent_cancel":
        heading = render("request_cancel_by", actor=mention(actor), campaign=cid, sheet=character,
                         name=escape_markdown(name or "—"))
    if kind == "secret_test":
        body = [render("secret_notice", name=escape_markdown(name or "—"))]
        if public:
            return body[0]
    elif kind in ("standing", "standing_mission"):
        from imbot import standing_changes  # the writer uses the sheet's revision
        body = standing_changes.tell(lines)
    elif kind == "corruption":
        body = [lines[0].get("asked") or render("corr_updated")] if public else [lines[0]["new"]]
    elif kind == "card_answer":
        body = [render("cast_answer", attack=shown[lines[0]["new"]], answer=escape_markdown(lines[0]["asked"]))]
    elif kind == "card":
        from imbot import attack_text, combatants  # use the sheet
        if public:
            body = attack_text.public_event(tx, kind, character, lines)
        elif lines[0]["key"] == "card_armament" and lines[0].get("asked"):
            label = {"reload": "gear_reload", "recharge": "gear_recharged",
                     "manual": "npc_manual_on", "count": "npc_count_on"}[lines[0]["asked"]]
            body = [render("cast_value", field=render(label), value=f"#{lines[0]['row']}")]
        else:
            body = [render("cast_value", field=render(line["key"]), value=combatants.shown(line["key"], line["new"]))
                    for line in lines]
    elif kind.startswith("attack"):
        body = [render("cast_" + kind, attack=shown[lines[0]["new"]])]
    elif kind in ("talent_decision", "talent_cancel"):
        body = [lines[0]["new"]]
    elif kind in ("xp_award", "xp_refund", "xp_spend"):
        body = [lines[0]["asked"].split("\n")[0]]
    elif kind == "session":
        body = [render("cast_refreshed")]
        if not public:
            for line in lines:
                if line["key"] == "fate_now":
                    body.append(render("cast_fate", old=line["old"], new=line["new"]))
                if line["key"] == "talent_used":
                    body.append(render("cast_restored", talent=escape_markdown(line["asked"])))
    else:
        body = wound_text.tell_event(tx, kind, character, lines, None, "channel" if public else "private",
                                     name=escape_markdown(name or "—"), campaign=cid)
    return "\n".join((heading, *body))


def _parts(text):
    """Repeat the signature on every part. Leave room for numbering and the continuation label."""
    heading, body = text.split("\n", 1)
    room = limits.DESCRIPTION - len(heading) - 100
    if len(body) <= room:
        return [(body.partition("\n")[0], text)]
    parts = []
    while len(body) > room:
        cut = body.rfind("\n", room // 2, room) + 1
        if not cut:
            cut = limits.timestamp_boundary(body, room)
            if cut < 2:  # An oversized token with no room even for an escape pair.
                cut = room
            # A pair of backslashes is complete. An odd one escapes the next character.
            if (cut - len(body[:cut].rstrip("\\"))) % 2:
                cut -= 1
        parts.append(body[:cut])
        body = body[cut:]
    parts.append(body)
    rows = []
    for index, part in enumerate(parts, 1):
        label = render("cast_part", part=index, total=len(parts))
        rows.append((label, "\n".join((heading, label, part))))
    return rows


def logged(tx, character):
    """Whether the owner's private first page shows the GM changes section."""
    return any(section.key == "gm_log" for section in log(tx, character, "")[1])


def log(tx, character, title):
    rows = []
    events = tx.execute("""
            SELECT e.character_id, c.name, e.actor, e.created_at, e.kind, e.lines, e.campaign_id, e.request
            FROM events e JOIN characters c USING(character_id)
            WHERE e.character_id=? AND e.campaign_id IS NOT NULL AND (e.authority IN (?,?) OR e.kind='talent_cancel')
            ORDER BY e.event_id""", (character, *audience.gm_roles())).fetchall()
    shown = shown_ids.shown_many(tx, (json.loads(row[5])[0]["new"] for row in events
                                      if row[4] == "card_answer" or row[4].startswith("attack")))
    revealed = revealed_requests(tx, (row[7] for row in events if row[4] == "secret_test"))
    for event in events:
        if event[4] not in EVENTS.values() and event[4] not in DECISIONS:
            continue
        text = notice(tx, event[:7], shown=shown)
        if event[4] == "secret_test":
            if address := revealed.get(event[7]):
                text += "\n" + render("secret_shared", number=address[0], channel=address[1])
            else:
                text = stamp(event[2], event[3]) + "\n" + notice(tx, event[:7], public=True)
        # Assign stable row numbers oldest first, then show newest first with each entry in reading order.
        for label, line in reversed(_parts(text)):
            rows.append(contracts.Row(len(rows)+1, label, line))
    lines, sections = [], []
    if rows:
        rows.reverse()
        sections.append(contracts.Section("gm_log", render("cast_log"), tuple(rows), heading=title))
        lines.append(render("cast_latest", change=limits.fit(text, 650)))
    if entries := influence.owner_lines(tx, character):
        history = [contracts.Row(i, key, line) for i, (key, line) in enumerate(entries, 1)]
        sections.append(contracts.Section("influence", render("infl_list"), tuple(reversed(history)), heading=title))
        lines.append(entries[-1][1])
    return tuple(lines), tuple(sections)
