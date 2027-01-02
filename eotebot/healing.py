"""First aid, weekly checks and pending treatment. Core pp. 215–216, 219–221."""
from engine.storage.channel_links import linked_channel
from engine.table import audience, housekeeping, pending, pings, recovery, results, waiting_feed
from engine.table.outcomes import refuse
from engine.table.records import Outcome, Post, Version
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_typed
from eotebot import cards, checks, encounters, rest, sheet, sheet_rows
from eotebot.campaigns import Roster
from eotebot.content import content


KEYS = ("heal_apply", "heal_decline")


def medical(skill):
    rules = content().recovery
    return rules and skill in (rules["care"], rules["repair"])


def state(row):
    if row["wounds"] > row["wound_threshold"]:
        return "over"
    return "heavy" if row["wounds"] * 2 > row["wound_threshold"] else "light"


def level(item):
    if not item or not item["severity"]:
        checks.deny("rest_choose")
    for code, entry in content().difficulties.items():
        if entry["label"] == item["severity"] and "fear" not in entry and not entry["impossible"]:
            return code
    checks.deny("rest_choose")


def patient_cast(call, target):
    tx = call.tx
    card = cards.campaign(tx, target)
    if card:
        if card != call.campaign or not audience.is_gm(tx, card, call.actor):
            checks.deny("care_card")
        return card
    seats = housekeeping.seats(tx, target)
    if not seats:
        if target != call.character:
            checks.deny("care_patient")
        return None
    cid = seats[0][0]
    link = linked_channel(tx, call.channel)
    if not link or link[0] != cid or call.campaign != cid:
        checks.deny("care_place")
    return cid


def history(call, plan, cid):
    """Check the patient's encounter under the lock. Only the local preview gets references."""
    tx, n = call.tx, plan["target"]
    encounter = encounters.current(tx, cid) if cid else None
    number = encounter["encounter_id"] if encounter else None
    opened = encounter and encounter["status"] == "open"
    plan.update(encounter_id=number, phase=encounter["status"] if encounter else None)
    notes = [render("care_gate")]
    if opened:
        prior = tx.execute("SELECT t.channel,coalesce(t.shown_id,t.test_id) FROM eote_treatments h "
                           "JOIN tests t USING(test_id) WHERE h.character_id=? AND h.encounter_id=? "
                           "ORDER BY h.test_id DESC LIMIT 1", (n, number)).fetchone()
        if prior:
            link = render("care_ref", n=prior[1]) if prior[0] == call.channel else render("care_elsewhere")
            checks.deny("care_once", link=link)
    rows = tx.execute("""
        SELECT t.channel, t.campaign_id, coalesce(t.shown_id,t.test_id), t.created_at,
               t.character_id, h.injury_id
        FROM eote_treatments h JOIN tests t USING(test_id)
        WHERE h.character_id=? ORDER BY t.test_id DESC
    """, (n,))
    seen = set()
    for channel, campaign, shown, date, healer, injury in rows:
        here = channel == call.channel and campaign == cid
        if not here:
            continue
        if not opened and "recent" not in seen:
            notes.append(render("care_recent", link=render("care_ref", n=shown)))
            seen.add("recent")
        if not plan["injury"]:
            if opened or seen:
                break
        elif injury == plan["injury"]["injury_id"]:
            if "last" not in seen or healer == call.character:
                who = render("care_healer", n=healer) if healer else render("care_prior")
                notes.append(render("care_last", n=shown, date=date, who=who))
                seen.add("last")
                if healer == call.character:
                    break
    return notes


def prepare(call, group, values, kind, options):
    tx, actor, cid = call.tx, call.character, call.campaign
    book = content().recovery
    if not book:
        checks.deny("recovery_missing")
    week = kind == "week"
    target = actor if week else group.target
    if not target or not actor:
        checks.deny("care_patient")
    if not week:
        cid = patient_cast(call, target)
    if housekeeping.archived(tx, target):
        checks.deny("care_patient")
    if target != actor:
        if not cid:
            checks.deny("care_patient")
        roster = Roster(tx)
        if player := roster.player(cid, target):
            group.revisions["target_seat"] = roster.membership_revision(cid, player)
        elif cards.campaign(tx, target) != cid:
            checks.deny("care_patient")
    # The same check runs on Confirm under the writer lock, across all encounters.
    if not week and (prior := next(undecided(tx, patient=target), None)):
        local = prior.campaign == cid and (prior.channel == call.channel or audience.is_gm(tx, cid, call.actor))
        if local or prior.roller == call.actor or target == actor:
            checks.deny("care_pending", n=prior.shown)
        checks.deny("care_pending_elsewhere")
    row = sheet.sheet(tx, target)
    if not row["finished"] or row["variant"] == "minion":
        checks.deny("rest_ineligible")
    if week and group.subject.key != book["rest"]:
        checks.deny("rest_choose")
    saved = sheet_rows.rows(tx, target, "injuries")
    item = saved.get(options.get("treat"))
    if (options.get("treat") or week) and not item:
        checks.deny("rest_choose")
    extra = saved.get(options.get("bonus_injury"))
    if options.get("bonus_injury") and (not extra or extra == item or not week or not extra["severity"]):
        checks.deny("rest_choose")
    group.revisions.update(actor_revision=sheet.sheet(tx, actor)["revision"],
                           target_revision=row["revision"], recovery=book["digest"])
    plan = dict(kind=kind, target=target, variant=row["variant"], injury=item, extra=extra,
                own=target == actor, health=state(row), wounds=row["wounds"], strain=row["strain"],
                threshold=row["wound_threshold"], level=level(item) if item else book[state(row)])
    values["difficulty"] = plan["level"]
    subject = item["label"] + " · " + item["severity"] if item else render("care_tracks")
    group.notes.append(render("care_aim", name=escape_typed(row["name"]), subject=subject))
    if week:
        plan["nights"] = 7 * book["night"]
        if not call.confirmed:
            group.notes.append(render("rest_check", n=plan["nights"], extra=extra["label"] if extra else "—"))
    else:
        review = history(call, plan, cid)
        if row["variant"] != "eote":
            review.append(render("care_public"))
        if not call.confirmed:
            group.notes.extend(review)
        attempts, = tx.execute("SELECT count(*) FROM eote_treatments WHERE character_id=?", (target,)).fetchone()
        group.revisions.update(encounter_id=plan["encounter_id"], phase=plan.get("phase"), attempts=attempts)
        self_cost = book["droid" if group.subject.key == book["repair"] else "self"] if plan["own"] else 0
        tools = book["unequipped"] if options.get("bare") else 0
        plan.update(self_cost=self_cost, tools=tools)
        values["add_difficulty"] = values.get("add_difficulty", 0) + tools + self_cost
        group.notes.append(render("care_cost", own=self_cost, tools=tools))
        group.notes.append(render("care_options"))
        if not item and not row["wounds"] and row["variant"] == "eote":
            group.notes.append(render("care_zero"))
        group.target = None  # A patient is never the opponent for Destiny.
    return plan


def resolve(call, record, plan, test):
    net, kind = record["net"], plan["kind"]
    success = max(0, net["result"])
    plan.update(heal=0, relief=0, removed=[])
    spending = []
    triumph = net.get("triumph", 0)
    advantage = max(0, net["effects"])
    if kind in ("recover", "initiative"):
        encounters.record(call, test, plan, net)
        spending.append(render("enc_scored" if kind == "initiative" else "enc_relief"))
        if kind == "recover":
            plan["relief"] = min(success, sheet.sheet(call.tx, call.character)["strain"])
    elif kind == "week":
        plan["heal"] = plan["nights"] + int(not success)
        if success:
            plan["removed"].append(plan["injury"])
        if success and net.get("triumph") and plan["extra"]:
            plan["removed"].append(plan["extra"])
            triumph -= 1
            spending.append(render("rest_spent"))
        elif triumph:
            spending.append(render("rest_manual" if success else "rest_disputed"))
    else:
        if success:
            if plan["injury"]:
                plan["removed"].append(plan["injury"])
            else:
                plan.update(heal=min(success, plan["wounds"]),
                            relief=min(max(0, net["effects"]), plan["strain"]) if plan["variant"] != "rival" else 0)
        if plan["relief"]:
            advantage -= plan["relief"]
            spending.append(render("care_spent", n=plan["relief"]))
        effective = bool(plan["heal"] or plan["relief"] or plan["removed"])
        plan["pending"] = effective and not plan["own"]
        link = linked_channel(call.tx, call.channel)
        call.tx.execute("INSERT INTO eote_treatments VALUES(?,?,?,?,?,?)",
                        (test, plan["target"], plan["encounter_id"], (plan["injury"] or {}).get("injury_id"),
                         str(link[1]) if link else None, not plan["pending"]))
    spending.append(render("care_remaining", advantage=advantage, triumph=triumph))
    record["labels"]["spending"] = "\n".join(spending)
    if kind == "initiative":
        return
    record["labels"]["recovery"] = plan
    if kind == "care" and not effective:
        plan["summary"] = render("care_nothing")
        return
    names = ", ".join(item["label"] for item in plan["removed"]) or "—"
    if plan.get("pending"):
        plan["summary"] = render("care_result", wounds=plan["heal"], strain=plan["relief"], injuries=names)
        return
    if kind == "week":
        result = render("rest_removed", name=names) if success else render("rest_kept", name=plan["injury"]["label"])
        plan["summary"] = render("rest_week_result", limit=plan["heal"], result=result)
    elif kind == "care":
        plan["summary"] = render("rest_self", name=names)
    row = sheet.sheet(call.tx, call.character)
    after = rest.healed(row, plan["heal"], plan["relief"], sleep=kind == "week")
    plan["receipt"] = rest.receipt(row, after)


def finish(call, test, version, plan):
    if "receipt" in plan:
        apply(call, test, version, plan, sheet.sheet(call.tx, call.character))


def apply(call, test, version, plan, row):
    sleep = plan["kind"] == "week"
    wounds, strain = plan["heal"], plan["relief"]
    if plan["kind"] == "care":
        # Older offers saved the track snapshot but quoted the full dice totals.
        wounds, strain = min(wounds, plan["wounds"]), min(strain, plan["strain"])
    after = rest.healed(row, wounds, strain, sleep=sleep)
    rest.save(call, row, after, sleep=sleep, removed=plan["removed"], test=test, version=version)
    return after


def reading(test):
    return test.history[0].record["labels"].get("recovery", {})


def waiting(tx, test):
    plan = reading(test)
    return (plan.get("pending") and test.version == 1
            and not recovery.abandoned(tx, plan["target"], "healing", test.id)
            and tx.execute("SELECT 1 FROM eote_treatments WHERE test_id=? AND closed=0", (test.id,)).fetchone())


def describe(tx, test, private):
    if not (plan := reading(test)):
        return
    if plan.get("summary"):
        yield plan["summary"]
    if waiting(tx, test):
        yield render("care_due")
    elif test.version > 1:
        answer = test.history[-1].record
        yield render(answer["key"] + "_done")
        if "receipt" in answer and (private or plan["variant"] == "eote"):
            yield answer["receipt"]
    elif plan.get("pending"):
        event = recovery.abandoned(tx, plan["target"], "healing", test.id)
        why = recovery.retirement_reason(tx, event)
        yield render("care_" + why if why else "care_closed")
    elif plan.get("receipt") and (private or plan.get("variant", "eote") == "eote"):
        yield plan["receipt"]


def offers(tx, position):
    test = position.test
    plan = reading(test)
    if not plan.get("pending"):
        return
    n = plan["target"]
    current = tx.execute("SELECT revision FROM live_characters WHERE character_id=?", (n,)).fetchone()
    reads = (*position.reads, Version("sheet", n, current[0])) if current else position.reads
    why = None if current and waiting(tx, test) else Msg("care_closed")
    for key in KEYS:
        yield pending.part(tx, reads, test.id, n, key, render(key), unavailable=why)


def answer(call, about, key):
    test = results.recorded_test(call.tx, about.id)
    plan = reading(test)
    n = call.character
    if not waiting(call.tx, test) or n != plan["target"]:
        return refuse("care_closed")
    if cards.campaign(call.tx, n) and not cards.manager(call.tx, n, call.actor):
        return refuse("fight_gm")
    action = dict(key=key)
    apply_now = key == "heal_apply"
    if apply_now:
        saved = sheet_rows.rows(call.tx, n, "injuries")
        if any(saved.get(item["injury_id"]) != item for item in plan["removed"]):
            return refuse("care_gone")
        row = sheet.sheet(call.tx, n)
        after = rest.healed(row, plan["heal"], plan["relief"])
        action["receipt"] = rest.receipt(row, after)
    version = call.journal.adjust(test.id, action, (), ())
    close_treatment(call.tx, test.id)
    if apply_now:
        apply(call, test.id, version, plan, row)
    who = pings.recipients(call.actor, tx=call.tx, changed=(n,))
    if who:
        text = render("care_notice", user=who[0], n=test.shown)
        return Outcome("done", announcements=(Post(text, test.campaign, (test.channel,), notify=who),))
    return Outcome("done")


def closing(tx, cid, place):
    return [f"#{number}" for number, in tx.execute(
        "SELECT coalesce(t.shown_id,t.test_id) FROM eote_treatments h JOIN tests t USING(test_id) "
        "JOIN eote_cards c ON c.character_id=h.character_id WHERE c.campaign_id=? AND h.closed=0 "
        "AND (? IS NULL OR h.place=?) ORDER BY h.test_id", (cid, place, place))]


def close_treatment(tx, number):
    tx.execute("UPDATE eote_treatments SET closed=1 WHERE test_id=?", (number,))


def close_retired(n, item, tx, actor, why, call):
    from engine.table.housekeeping import retire_item
    close_treatment(tx, item.record)
    retire_item(n, item, tx, actor, why, call)


def close_cards(tx, cid, place):
    tx.execute("UPDATE eote_treatments SET closed=1 WHERE closed=0 AND (? IS NULL OR place=?) "
               "AND character_id IN (SELECT character_id FROM eote_cards WHERE campaign_id=?)", (place, place, cid))


def settlement(test, gm):
    plan = reading(test)
    who = "gm" if plan["variant"] != "eote" else "either" if gm else "owner"
    return recovery.Item("healing", test.id, recovery.NEVER, who, render("care_settle"),
                         "care_block", f"healing #{test.shown}", details=dict(number=test.shown))


def undecided(tx, *, patient=None, campaign=None):
    """Use the same live decisions for the treatment gate, lookup and sheet blockers."""
    if patient is not None:
        rows = tx.execute("SELECT test_id FROM eote_treatments WHERE character_id=? AND closed=0 "
                          "ORDER BY test_id", (patient,))
    else:
        rows = tx.execute("SELECT test_id FROM eote_treatments JOIN tests USING(test_id) "
                          "WHERE campaign_id=? AND visibility='public' AND closed=0 ORDER BY test_id", (campaign,))
    for number, in rows:
        test = results.recorded_test(tx, number)
        if waiting(tx, test):
            yield test


def decisions(tx, cid, *, departing=None):
    for test in undecided(tx, campaign=cid):
        plan = reading(test)
        n = plan["target"]
        if departing is not None:
            if n == departing:
                yield test, n
        elif waiting_feed.present(tx, cid, n, card=plan["variant"] != "eote"):
            yield test, n


def pending_list(tx, cid, user):
    gm = audience.is_gm(tx, cid, user)
    for test, n in decisions(tx, cid):
        if gm or str(user) == test.roller or str(user) in results.holder(tx, n)[0]:
            fields = dict(n=test.shown, channel=test.channel, patient=n)
            yield waiting_feed.on_roll(tx, test, render("care_listed", **fields), key=f"care:{test.id}",
                                       menu_text=render("care_menu", **fields))


def blockers(tx, n):
    for test in undecided(tx, patient=n):
        yield settlement(test, cards.named_campaign(tx, n, test.id, key="heal_apply"))
