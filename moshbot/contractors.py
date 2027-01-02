"""Campaign hires and authority. PSG 40–41 and WOM 48."""

from engine.storage.channel_links import linked_channel
from engine.table import audience, contracts as c, lifecycle, results, waiting_feed
from engine.table.changes import valid_name
from engine.table.journal import Line
from engine.table.outcomes import refuse, sheet_done
from engine.table.records import Need, Outcome, Version
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_typed as escape

from moshbot import campaigns, cards, contract_log, gear, wages
from moshbot.content import content


READ = ("SELECT k.*,c.name,c.owner,c.revision,t.supplied,t.armour_note, "
        "(SELECT status FROM campaign_records r WHERE r.campaign_id=k.campaign_id) AS campaign_state "
        "FROM mosh_contractors k "
        "JOIN characters c USING(character_id) JOIN mosh_contract_terms t USING(character_id) ")
PAY = ("pay", "first", "accept", "decline")
FIELDS = ("combat", "instinct", "loyalty", "wounds", "max_wounds", "salary")


def card(tx, n):
    return tx.execute(READ + "WHERE character_id=?", (n,)).fetchone()


def visible(tx, row, user):
    """Only rights inherited through a transfer require a current seat.
    The hire signature survives even if the hiring character is later deleted.
    """
    if row["owner"] != str(user) or audience.is_gm(tx, row["campaign_id"], user):
        return True
    maker = tx.execute("SELECT actor FROM events WHERE character_id=? AND kind='contract_hire'",
                       (row["character_id"],)).fetchone()
    if maker:
        inherited = maker[0] != row["owner"]
    else:
        # Older cards without a hire signature need evidence of a transfer.
        inherited = tx.execute(
            "SELECT 1 FROM events WHERE character_id=? AND kind='sheet.transfer' "
            "AND json_extract(lines,'$[0].new')=? LIMIT 1", (row["hirer"], row["owner"])).fetchone()
    return not inherited or audience.seated(tx, row["campaign_id"], user)


def owner_access(tx, character, user):
    row = card(tx, character)
    return row is None or visible(tx, row, user)


def membership(tx, channel, actor):
    link = linked_channel(tx, channel)
    if link and results.active(tx, link[0]) and audience.role(tx, link[0], actor):
        return link[0]


def ended(tx, cid, user, row=None):
    cards = (row,) if row else tx.execute(READ + "WHERE campaign_id=? AND owner=?", (cid, str(user)))
    if audience.is_gm(tx, cid, user) or any(k["owner"] == str(user) and visible(tx, k, user) for k in cards):
        return Msg("contract_ended", campaign=cid)
    return Msg("contract_ended_private")


def unavailable(tx, channel, actor, row=None):
    if not content().contractors:
        return Msg("contract_off")
    if row:
        cid = row["campaign_id"]
        if not results.active(tx, cid):
            return ended(tx, cid, actor, row)
        if not audience.role(tx, cid, actor) and (row["owner"] == str(actor) or tx.execute(
                "SELECT 1 FROM events WHERE campaign_id=? AND kind='sheet.transfer' "
                "AND json_extract(lines,'$[0].old')=? LIMIT 1", (cid, str(actor))).fetchone()):
            return Msg("contract_left")
    link = linked_channel(tx, channel)
    if not link and (cid := lifecycle.ended_here(tx, channel)):
        return ended(tx, cid, actor)
    if link and tx.execute("SELECT 1 FROM campaign_people WHERE campaign_id=? AND user_id=? "
                           "AND status IN ('left','removed')", (link[0], str(actor))).fetchone():
        return Msg("contract_left")
    return Msg("contract_place")


def status(row):
    if row["wounds"] >= row["max_wounds"]:
        return "dead"
    return row["status"]


def inactive(row, gm):
    if status(row) == "dead":
        return Msg("contract_dead" if gm else "contract_dead_player")
    return Msg("contract_finished", card=row["character_id"])


def redirect(tx, n, user, channel, *, copy=False):
    """A character command targeting a card gets only a route this person can follow."""
    if not n or not (row := card(tx, n)):
        return
    cid = row["campaign_id"]
    if membership(tx, channel, user) != cid or not content().contractors or not visible(tx, row, user):
        return unavailable(tx, channel, user, row)
    if status(row) != "serving":
        return inactive(row, audience.is_gm(tx, cid, user))
    if str(user) not in (row["owner"], row["controller"]) and not audience.is_gm(tx, cid, user):
        return Msg("contract_pilot")
    return Msg("contract_copy" if copy else "contract_character")


def title(row):
    return f'#{row["character_id"]} {escape(row["name"])} · {escape(row["occupation"])}'


def state_label(row):
    if row["campaign_state"] == "archived" and status(row) == "serving":
        return render("contract_archived")
    return render("contract_dead_label" if status(row) == "dead" else "contract_" + status(row))


def summary(row):
    return title(row) + " · " + render("contract_summary", loyalty=row["loyalty"], wounds=row["wounds"],
                                       maximum=row["max_wounds"], salary=row["salary"],
                                       state=state_label(row))


def event_kind(data):
    if data.get("loadout"):
        return "kit"
    return data.get("reason", data["move"])


def scope(tx, request):
    action, cid, actor = request.action, request.campaign, request.actor
    n = action.character
    row = card(tx, n)
    if not content().contractors:
        campaigns.deny("contract_off")
    if (not cid or request.in_place or action.test or action.contest or not row or row["campaign_id"] != cid
            or membership(tx, request.channel, actor) != cid or not visible(tx, row, actor)):
        why = unavailable(tx, request.channel, actor, row)
        campaigns.deny(why.code, **why.params)
    gm = audience.is_gm(tx, cid, actor)
    maker = actor == row["owner"]
    pilot = actor == row["controller"]
    roll = action.kind == "start_test"
    data = action.data["options" if roll else "data"]
    move = "roll" if roll else data["move"]
    if status(row) != "serving" and move not in ("adjust", "override", "clear"):
        why = inactive(row, gm)
        campaigns.deny(why.code, **why.params)
    if not gm:
        if (move in ("adjust", "motivation", "override", "clear") or data.get("covered") or data.get("secret")
                or data.get("reason") == "extreme"):
            campaigns.deny("contract_gm")
        if move in ("roll", "damage", "rename"):
            if not maker and not pilot:
                campaigns.deny("contract_pilot")
        elif move in PAY or move == "loyalty":
            if not maker or not row["hirer"]:
                campaigns.deny("contract_payer")
        elif not maker and not (move == "control" and pilot and data["player"] is None):
            if pilot:
                campaigns.deny("contract_return", route=render("contract_handback", card=n))
            campaigns.deny("contract_maker")
    if roll:
        return c.EventScope("anyone", (), (c.EventPermit("contract_save", n),), may=audience.MEMBER,
                            versions=(c.TestPermit(),), record_campaign=True)
    optional = ()
    if move in PAY:
        event = "pay"
        if row["hirer"]:
            optional = (c.EventPermit("wage_charge", row["hirer"]),)
    else:
        event = event_kind(data)
        if move == "dismiss":
            from moshbot import ships
            if (ship := ships.berth(tx, n)) and ship["campaign_id"] == cid:
                optional = (c.EventPermit("ship_crew", ship["character_id"]),)
    return c.EventScope("anyone", (c.EventPermit("contract_" + event, n),), optional,
                        may=audience.MEMBER, record_campaign=True)


def hire(call, data):
    book = content().contractors
    if not book:
        return refuse("contract_off")
    tx, actor, cid = call.tx, call.actor, data["campaign"]
    if membership(tx, call.channel, actor) != cid:
        return refuse("contract_place")
    gm = audience.is_gm(tx, cid, actor)
    hirer = data["hirer"]
    if gm and hirer is not None or not gm and campaigns.player(tx, cid, hirer) != actor:
        return refuse("contract_hirer")
    name, job = data["name"], data["occupation"]
    if not valid_name(name) or not cards.valid_text(name, 70) or not cards.valid_text(data["beneficiary"], 100):
        return refuse("contract_text")
    custom = {key: data[key] for key in ("combat", "instinct", "wounds", "salary")}
    if any(v is not None for v in custom.values()):
        if not gm:
            return refuse("contract_gm")
        if not job or not cards.valid_text(job, 32) or not job.strip() or None in custom.values():
            return refuse("contract_custom")
        item = dict(custom, name=job)
        method = render("contract_custom_job")
    elif job is None:
        item = None
        method = ""
    else:
        item = next((r for r in book["hire"] if r["name"].casefold() == job.strip().casefold()), None)
        if not item:
            return refuse("contract_custom_hint" if gm else "contract_occupation")
        method = render("contract_chosen")
    payer = render("contract_employer") if gm else render("contract_hiring", sheet=hirer)
    if not call.confirmed:
        text = hire_text(data, item, method, payer)
        return Outcome("needs", need=Need(("hire",), text, dict(profile=item, dice=book["loyalty"],
                                                               payer=payer, text=text)))
    return c.start_sheet(call, name, "contractor", limit=100)


def hire_text(data, item, method, payer):
    if item is None:
        return render("contract_random", name=escape(data["name"]), payer=payer, beneficiary=beneficiary(data))
    return render("contract_hire", name=escape(data["name"]), method=method, job=escape(item["name"]),
                  combat=item["combat"], instinct=item["instinct"], maximum=item["wounds"],
                  salary=item["salary"], payer=payer, beneficiary=beneficiary(data))


def start(call, name):
    if call.action.kind != "hire" or not call.confirmed:
        return refuse("contract_place")
    data, n = call.action.data["data"], call.character
    terms = call.confirmed.need.shown
    item, pool = terms["profile"], terms["dice"]
    face, text = None, terms["text"]
    if item is None:
        face = call.dice(1, 100)[0] % 100
        item = next(r for r in content().contractors["hire"] if r["from"] <= face <= r["to"])
        text = hire_text(data, item, f"d100 · {face:02}", terms["payer"])
    loyalty, dice = wages.roll_pool(call, pool)
    loyalty += pool["add"]
    if pool["add"]:
        dice += f'{pool["add"]:+}'
    call.tx.execute("INSERT INTO mosh_contractors(character_id,campaign_id,hirer,occupation,face,salary,"
                    "combat,instinct,loyalty,max_wounds,beneficiary) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (n, data["campaign"], data["hirer"], item["name"], face, item["salary"],
                     item["combat"], item["instinct"], loyalty, item["wounds"], data["beneficiary"]))
    call.tx.execute("INSERT INTO mosh_contract_terms(character_id,supplied) VALUES(?,?)", (n, data["hirer"] is None))
    text += "\n" + render("contract_start", dice=dice, loyalty=loyalty)
    call.journal.event("contract_hire", n, lines=(Line("contract", None, text),))
    return sheet_done(n)


def beneficiary(row):
    return escape(row["beneficiary"]) or render("contract_beneficiary")


def death(row):
    return render("contract_death", beneficiary=beneficiary(row))


def motivation(call, data):
    tx, n = call.tx, call.character
    old = tx.execute("SELECT * FROM mosh_motivations WHERE character_id=?", (n,)).fetchone()
    shown, text, face = data["shown"], data["text"], None
    if sum((data["clear"], data["roll"], text is not None)) > 1 or data["clear"] and shown is not None:
        return refuse("contract_motive_usage")
    if data["clear"]:
        tx.execute("DELETE FROM mosh_motivations WHERE character_id=?", (n,))
        detail = "contract_cleared"
    else:
        if data["roll"]:
            choices = content().contractors["motivations"]
            if not choices:
                return refuse("contract_typed")
            face = call.dice(1, 100)[0] % 100
            text = choices[face]
        elif text is None:
            if not old or shown is None:
                return refuse("contract_motive_usage")
            text, face = old["note"], old["face"]
        if not cards.valid_text(text, 100) or not text.strip():
            return refuse("contract_text")
        tx.execute("INSERT OR REPLACE INTO mosh_motivations VALUES(?,?,?,?)", (n, face, text, bool(shown)))
        detail = "contract_shown" if shown else "contract_hidden"
    call.journal.event("contract_motivation", n)
    return Outcome("done", detail=Msg(detail))


def adjust(call, row, data):
    key, delta = data["field"], data["amount"]
    if key not in FIELDS or not delta:
        return refuse("warden_field")
    old = row[key]
    high = {"salary": 999999999, "wounds": row["max_wounds"]}.get(key, 99)
    low = max(1, row["wounds"]) if key == "max_wounds" else 0
    if not low <= old+delta <= high:
        return refuse("contract_bound", field=render("contract_" + key), low=low, high=high)
    if key == "salary" and (quote := wages.pending(call.tx, call.character)):
        return refuse("contract_open", terms=wages.terms(quote), card=call.character)
    text = render("roll_change", field=render("contract_" + key), old=old, new=old+delta)
    after = dict(row, **{key: old+delta})
    if status(after) == "dead" and status(row) != "dead":
        text += "\n" + death(row) + wages.dropping(call.tx, call.character)
    elif status(after) != status(row):
        text += "\n" + render("contract_" + status(after))
    if not call.confirmed:
        return wages.preview(row, title(row) + "\n" + text)
    call.tx.execute(f"UPDATE mosh_contractors SET {key}=? WHERE character_id=?", (old+delta, call.character))
    return text


def hit(call, row, data):
    lines = [render("contract_before", card=summary(row))]
    result = cards.hit(dict(row), data, lines)
    if isinstance(result, Outcome):
        return result
    after, gained = result
    lines.append(render("contract_after", card=summary(after)))
    if gained:
        lines.append(render("contract_injury"))
    if status(after) == "dead":
        lines.append(death(row) + wages.dropping(call.tx, call.character))
    text = "\n".join(lines)
    if not call.confirmed:
        return wages.preview(row, text)
    call.tx.execute("UPDATE mosh_contractors SET wounds=?,ap=? WHERE character_id=?",
                    (after["wounds"], after["ap"], call.character))
    return text


def arm(call, data):
    if data["profile"]:
        choices = (content().combat or {}).get("weapons", {})
        item = choices.get(gear.find(choices, data["profile"]))
        if not item or data["name"] or data["damage"] or data["special"]:
            return refuse("contract_weapon")
        data = dict(data, **cards.profile(item), installed=True)
    elif not data["name"] or not data["damage"]:
        return refuse("contract_weapon")
    result = cards.arm(call, data, True)
    if isinstance(result, Outcome):
        return result
    return result + "\n" + render("contract_manual")


def equip(call, row, data):
    tx, n = call.tx, call.character
    values = {k: data[k] for k in ("armour", "ap", "dr", "beneficiary", "notes") if data[k] is not None}
    for key, limit in (("armour", 40), ("beneficiary", 100), ("notes", 160)):
        if key in values and not cards.valid_text(values[key], limit):
            return refuse("contract_text")
    lines = []
    if data["loadout"]:
        if not content().creation or not content().combat:
            return refuse("contract_no_kit")
        choices = content().creation["classes"]
        career = gear.find(choices, data["loadout"])
        if not career or values.keys() & {"ap", "armour", "dr"}:
            return refuse("contract_gear_usage")
        if not call.confirmed:
            return wages.preview(row, render("contract_replace_kit", card=title(row), career=career),
                                 version=content().creation["version"])
        face = call.dice(1, 10)[0] % 10
        kit = choices[career]["loadouts"][face]
        suit = kit["armour"]
        if isinstance(suit, str):
            suit = content().combat["armour"][suit]
        values.update(armour=suit["name"], ap=suit["ap"], dr=suit.get("dr", 0))
        lines.append(render("contract_kit") + f'{escape(career)} · d10 · {face}' + cards.special_note(kit["note"]))
        tx.execute("DELETE FROM mosh_contractor_attacks WHERE character_id=?", (n,))
        for weapon in kit["weapons"]:
            item = cards.profile(content().combat["weapons"][weapon["name"]])
            saved = cards.arm(call, dict(item, attack_id=None, installed=True), True)
            if isinstance(saved, Outcome):
                return saved
            lines.append(saved)
        lines.append(render("contract_manual"))
    if not values:
        return refuse("contract_gear_usage")
    if "armour" in values:
        note = suit.get("special", "") if data["loadout"] else ""
        tx.execute("UPDATE mosh_contract_terms SET armour_note=? WHERE character_id=?", (note, n))
        if note:
            lines.append(render("contract_armour_note", note=escape(note)))
    for key, value in values.items():
        tx.execute(f"UPDATE mosh_contractors SET {key}=? WHERE character_id=?", (value, n))
        lines.append(f'{render("contract_field_" + key)} · {escape(str(value)) or "—"}')
    return "\n".join(lines)


def rename(call, row, data):
    name = data["name"]
    if not valid_name(name) or not cards.valid_text(name, 70):
        return refuse("contract_text")
    job = row["occupation"]
    if data["occupation"] is not None:
        job = next((item["name"] for item in content().contractors["hire"]
                    if item["name"].casefold() == data["occupation"].strip().casefold()), None)
        if not job:
            return refuse("contract_occupation")
    labels = dict(old=title(row), name=escape(name), job=escape(job))
    if not call.confirmed:
        return wages.preview(row, render("contract_rename", **labels))
    call.tx.execute("UPDATE characters SET name=? WHERE character_id=?", (name, call.character))
    if job != row["occupation"]:
        call.tx.execute("UPDATE mosh_contractors SET occupation=?,face=NULL WHERE character_id=?", (job, call.character))
    return render("contract_renamed", **labels)


def warden(tx, cid):
    return tx.execute("SELECT user_id FROM campaign_people WHERE campaign_id=? AND role='warden' "
                      "AND status='active'", (cid,)).fetchone()[0]


def control(call, row, data):
    player = data["player"]
    if player is not None and audience.role(call.tx, call.campaign, player) != "player":
        return refuse("contract_player")
    if player == row["owner"]:
        player = None
    fallback = player is None and not audience.role(call.tx, call.campaign, row["owner"])
    if fallback:
        player = call.actor if audience.is_gm(call.tx, call.campaign, call.actor) else warden(call.tx, call.campaign)
    call.tx.execute("UPDATE mosh_contractors SET controller=? WHERE character_id=?", (player, call.character))
    return render("contract_fallback" if fallback else "contract_control", player=player or row["owner"])


def dismiss(call, row, data):
    from moshbot import ships
    text = render("contract_release", record=wages.record(call.tx, call.character, all_steps=True))
    text += wages.dropping(call.tx, call.character)
    ship = ships.berth(call.tx, call.character)
    if ship and ship["campaign_id"] == row["campaign_id"]:
        note = render("ship_dismissed", card=title(row), ship=ships.title(ship))
        text += "\n" + note
        if call.confirmed:
            ships.departure(call, ship, call.character, note)
            call.tx.execute("DELETE FROM mosh_ship_crew WHERE character_id=?", (call.character,))
    if not call.confirmed:
        return wages.preview(row, title(row) + "\n" + text)
    call.tx.execute("UPDATE mosh_contractors SET status='dismissed' WHERE character_id=?", (call.character,))
    return text


def remember_publication(tx, test, message):
    tx.execute("INSERT INTO mosh_loyalty(test_id,character_id,used,publication) VALUES(?,?,0,?) "
               "ON CONFLICT(test_id) DO UPDATE SET publication=excluded.publication",
               (test.id, test.character, message))


def loyalty(test):
    record = test.history[0].record
    return record.get("kind") == "contractor" and record.get("subject") == "loyalty"


def can_override(tx, test):
    return (loyalty(test) and test.history[0].record["passed"]
            and results.active(tx, test.campaign) and not ruled(tx, test))


def ruled(tx, test):
    return tx.execute("SELECT actor,json_extract(lines,'$[0].asked') FROM events "
                      "WHERE character_id=? AND kind='contract_override' "
                      "AND json_extract(lines,'$[0].old')=?", (test.character, test.id)).fetchone()


def already_ruled(test, prior):
    if prior[1] is None:
        return Msg("contract_ruling", roll=test.shown, actor=prior[0])
    route = render("contract_history_rule", roll=test.shown) if prior[1] == "history" else render("contract_override")
    return Msg("contract_already_ruled", roll=test.shown, actor=prior[0], route=route)


def override(call, data):
    test = results.recorded_test(call.tx, data["roll"])
    if (not test or test.character != call.character or test.channel != call.channel or test.campaign != call.campaign
            or test.history[0].record.get("subject") != "loyalty" or not test.history[0].record["passed"]):
        return refuse("contract_ruled")
    if prior := ruled(call.tx, test):
        return Outcome("refused", already_ruled(test, prior))
    text = render("contract_ruling", roll=test.shown, actor=call.actor)
    call.journal.event("contract_override", call.character,
                       lines=(Line("contract", test.id, text, asked=data.get("source")),),
                       reads=(Version("test", test.id, test.version),))
    return Outcome("done", detail=Msg("contract_ruling", roll=test.shown, actor=call.actor))


def clear(call, data):
    test = results.recorded_test(call.tx, data["roll"])
    if (not test or test.character != call.character or test.channel != call.channel or test.campaign != call.campaign
            or results.reveal_address(call.tx, test.id) or not call.tx.execute(
                "UPDATE mosh_loyalty SET cleared=1 WHERE test_id=? AND used=1 AND cleared=0", (test.id,)).rowcount):
        return refuse("contract_changed")
    c.revise(call.tx, call.character)
    call.journal.event("contract_clear", call.character, lines=(Line("contract", None, render("contract_released")),))
    return Outcome("done")


def change(call, data):
    row = card(call.tx, call.character)
    move = data["move"]
    if move in PAY:
        return wages.pay(call, row, data)
    if move == "motivation":
        return motivation(call, data)
    if move == "override":
        return override(call, data)
    if move == "clear":
        return clear(call, data)
    handlers = dict(rename=rename, control=control, adjust=adjust, gear=equip, damage=hit, dismiss=dismiss,
                    loyalty=wages.raise_loyalty)
    text = arm(call, data) if move == "weapon" else handlers[move](call, row, data)
    if isinstance(text, Outcome):
        return text
    c.revise(call.tx, call.character)
    kind = event_kind(data)
    event = call.journal.event("contract_" + kind, call.character, lines=(Line("contract", None, text),))
    if status(card(call.tx, call.character)) != "serving":
        wages.close(call.tx, call.character, event)
    return Outcome("done")


def roll(call, subject, options):
    row = card(call.tx, call.character)
    key = subject.key
    if key not in ("loyalty", "combat", "instinct") or not row:
        return refuse("contract_character")
    owed = key == "loyalty" and bool(row["owed"])
    if owed:
        options = dict(options, disadvantage=True)
        call.tx.execute("UPDATE mosh_contractors SET owed=0 WHERE character_id=?", (call.character,))
        if not options["secret"]:
            c.revise(call.tx, call.character)
            call.journal.event("contract_save", call.character, lines=(Line("contract", None, render("contract_used")),))
    label = render("contract_attack" if options["attack_id"] else "contract_" + key)
    return cards.roll(call, row, options, label, row[key], "contractor", subject=key, owed=owed,
                      cancelled=options["advantage"] and options["disadvantage"])


def display(tx, test, result, size):
    saved = test.history[0].record
    lines = []
    if saved["owed"]:
        lines.append(render("contract_used"))
    if saved["cancelled"]:
        lines.append(render("roll_cancelled"))
    if result.detail["critical"]:
        lines.append(render("contract_critical"))
    if saved["subject"] == "loyalty":
        lines.append(render("contract_crew" if result.passed else "contract_self"))
        if actor := ruled(tx, test):
            lines.append(render("contract_ruling", roll=test.shown, actor=actor[0]))
        elif result.passed and results.active(tx, test.campaign):
            lines.append(render("contract_judge"))
            if test.visibility == "concealed" and results.reveal_address(tx, test.id):
                lines.append(render("contract_revealed_judge", roll=test.shown))
    return cards.display(test, result.word, True, lines, size=size)


def motive(tx, row, user):
    if not visible(tx, row, user):
        return ""
    gm = audience.is_gm(tx, row["campaign_id"], user)
    item = tx.execute("SELECT * FROM mosh_motivations WHERE character_id=?", (row["character_id"],)).fetchone()
    if not item:
        return render("contract_no_motive") if gm else ""
    if gm or item["shown"] and (str(user) == row["controller"] or row["hirer"] and str(user) == row["owner"]):
        face = f'd100 · {item["face"]:02} · ' if item["face"] is not None else ""
        return render("contract_shown" if item["shown"] else "contract_hidden") + " · " + face + escape(item["note"])
    return ""


def hired(tx, n):
    return tx.execute(READ + "WHERE hirer=? ORDER BY character_id", (n,)).fetchall()


def section(key, label, entries):
    return c.Section(key, label, tuple(c.Row(i, text[:70], text) for i, text in enumerate(entries, 1)), heading=label)


def page(tx, row, user, place, *, listing=False, reading=False):
    n = row["character_id"]
    state = state_label(row)
    cid, user = row["campaign_id"], str(user)
    active = results.active(tx, cid)
    if not visible(tx, row, user):
        why = Msg("contract_left") if active else ended(tx, cid, user, row)
        return c.Page("", (), (), why, ())
    member = active and audience.role(tx, cid, user)
    gm = member in audience.gm_roles()
    serving = active and status(row) == "serving"
    manager = not reading and serving and member and (gm or user == row["owner"]) and bool(content().contractors)
    payer_active = wages.can_charge(tx, row)
    can_pay = manager and payer_active
    quote = wages.pending(tx, n) if serving else None
    if not active and status(row) != "serving":
        state += " · " + render("contract_archived")
    lines = [state, render("contract_stats", combat=row["combat"], instinct=row["instinct"], loyalty=row["loyalty"],
                           wounds=row["wounds"], maximum=row["max_wounds"]),
             render("contract_monthly" if can_pay and not quote else "contract_final",
                    card=n, salary=row["salary"], record=wages.record(tx, n))]
    if quote:
        lines.append(wages.summary(quote, actions=not listing and manager and (gm or bool(row["hirer"]))))
        if listing and can_pay:
            lines.append(render("contract_quote", card=n))
    if serving and wages.visible_owed(tx, row):
        lines.append(render("contract_owed"))
    payer = render("contract_hiring", sheet=row["hirer"]) if row["hirer"] else render(
        "contract_employer" if row["supplied"] else "contract_lost" if row["supplied"] == 0 else "contract_legacy")
    if serving and not payer_active:
        if row["hirer"]:
            payer += " · " + render("contract_no_payer")
        if gm and manager:
            payer += " " + render("contract_coverage", card=n)
    pilot = row["controller"] or row["owner"]
    if serving and not audience.role(tx, cid, pilot):
        pilot = row["owner"] if audience.role(tx, cid, row["owner"]) else warden(tx, cid)
    lines.extend((payer,
                  render("contract_control", player=pilot),
                  render("contract_to", beneficiary=beneficiary(row)), escape(row["notes"])))
    if place == "private":
        lines.append(motive(tx, row, user))
    lines.append(render("contract_suit", armour=escape(row["armour"]) or "—", ap=row["ap"], dr=row["dr"]))
    if row["armour_note"]:
        lines.append(render("contract_armour_note", note=escape(row["armour_note"])))
    if not content().creation or not content().combat:
        lines.append(render("contract_no_kit"))
    arsenal = tuple(cards.weapon_line(item) for item in cards.weapons(tx, n, True))
    parts = (section("arsenal", render("contract_arsenal"), arsenal),) if arsenal else ()
    parts += (section("history", render("contract_history"), contract_log.history(tx, n)),)
    if not content().contractors and active:
        footer = render("contract_off")
    elif not active:
        footer = ended(tx, cid, user, row)
    elif not member:
        footer = render("contract_left")
    elif not serving:
        footer = render("contract_inactive")
    elif manager:
        handover = render("contract_handover", card=n) if contract_log.players(tx, cid, exclude=row["owner"]) else ""
        footer = render("contract_route", card=n, handover=handover)
    elif not reading and user == row["controller"]:
        footer = render("contract_handback", card=n)
    else:
        footer = ""
    return c.Page(title(row), (), tuple(filter(None, lines)), footer, (), parts)


def waiting(tx, cid):
    for row in tx.execute(READ + "WHERE campaign_id=? AND status='serving' AND wounds<max_wounds ORDER BY character_id", (cid,)):
        if row["owed"]:
            event, = tx.execute("SELECT max(event_id) FROM mosh_wages WHERE character_id=? "
                                "AND (stage='unpaid' OR amount<due)", (row["character_id"],)).fetchone()
            yield waiting_feed.on_event(tx, event, title(row) + " · " + render("contract_owed"), "shortfall",
                                        key=f"owed:{row['character_id']}:{event}")
        if item := wages.pending(tx, row["character_id"]):
            text = title(row) + " · " + wages.summary(item, actions=True)
            yield waiting_feed.on_event(tx, item["event_id"], text, "quote", key=f"quote:{item['event_id']}")


def warning(tx, cid, leaving):
    names = [title(row) for row in tx.execute(READ + "WHERE campaign_id=? AND status='serving' AND wounds<max_wounds "
                                             "ORDER BY character_id", (cid,))
             if leaving is None or str(leaving) in (row["owner"], row["controller"])]
    return render("contract_ending" if leaving is None else "contract_leaving", roster=", ".join(names)) if names else ""
