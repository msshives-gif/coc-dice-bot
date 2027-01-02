"""Follow-ups append a reading or an adjustment to the original public check."""
from dataclasses import replace
import time

from engine.storage.channel_links import linked_to_campaign
from engine.table import audience, campaign_events, pending, pings, recovery, results, waiting_feed
from engine.table.console_text import mention
from engine.table.contracts import revise
from engine.table.journal import Line
from engine.table.outcomes import refuse
from engine.table.records import NUMBER, Outcome, Post, Throw, Version, in_time
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_typed
from eotebot import cards, changes, checks, minions, sheet, spending, sheet_rows


HIT = ("hit_apply", "hit_decline")
BUY = ("crit_buy", "crit_pass")
INJURY = ("inj_apply", "inj_decline")
PARTS = (HIT, BUY, INJURY)


def attack(test):
    return test.history[0].record["labels"].get("attack", {})


def parts(test):
    """The part number is the version that rolled it. Buying and crossing can occur in either order."""
    shot = attack(test)
    if not shot.get("loss"):
        return {}
    open_parts = {1: HIT}
    if shot["triggers"]:
        open_parts[0] = BUY
    for entry in test.history[1:]:
        result = entry.record
        del open_parts[result["part"]]
        if "roll" in result or result.get("share_due"):
            open_parts[entry.version] = INJURY
    return open_parts


def validate(test):
    for entry in test.history[1:]:
        row = entry.record
        if "roll" in row:
            if entry.source != "thrown" or entry.throws != (Throw(100, (row["roll"],)),):
                raise ValueError("Invalid injury reading")
        elif entry.kind != "adjust":
            raise ValueError("Unknown attack change")
    parts(test)


def abandoned(tx, test):
    return any(n and recovery.abandoned(tx, n, "fight", test.id)
               for n in (test.character, attack(test)["target"]))


def closure_key(number):
    return f"unsettled at the end #{number}"


def card_parts(test, opened):
    shot = attack(test)
    if shot["variant"] != "eote":
        return opened
    return {0: BUY} if shot["card"] and 0 in opened else {}


def closed_mask(tx, test):
    """An unlink stays final after relinking. Older readings can predate closure notes."""
    shot = attack(test)
    row = tx.execute("SELECT value FROM event_notes JOIN events USING(event_id) "
                     "WHERE campaign_id=? AND key=?", (test.campaign, closure_key(test.shown))).fetchone()
    if row:
        return row[0]
    if not results.active(tx, test.campaign):
        return sum(1 << p for p in card_parts(test, parts(test)))
    if "place" not in shot and (not linked_to_campaign(tx, test.channel, test.campaign) or tx.execute(
            "SELECT 1 FROM events WHERE campaign_id=? AND kind=? AND json_extract(lines,'$[0].old')=? "
            "AND utc_epoch(created_at)>=?", (test.campaign, campaign_events.CHANNEL_UNLINK,
                                            str(test.channel), test.history[0].created_at)).fetchone()):
        return sum(1 << p for p in card_parts(test, parts(test)))
    return 0


def opened(tx, test, now):
    current = parts(test)
    if not current or recovery.forfeited(tx, test.id) or abandoned(tx, test):
        return {}
    if test.character and recovery.abandoned(tx, test.character, "fight_buy", test.id):
        current.pop(0, None)
    if not test.character or not in_time(now, test.history[0].created_at + checks.WINDOW) or (
            0 in current and not spending.triggers(tx, test)[0]):
        current.pop(0, None)
    mask = closed_mask(tx, test) if card_parts(test, current) else 0
    return {p: kind for p, kind in current.items() if not mask & (1 << p)}


def campaign_attacks(tx, cid):
    for number, in tx.execute("""
        SELECT t.test_id FROM tests t JOIN test_versions v USING(test_id)
        WHERE t.campaign_id=? AND t.visibility='public' AND v.version=1
        AND json_extract(v.record,'$.labels.attack.loss')>0 ORDER BY t.test_id
    """, (cid,)):
        yield results.recorded_test(tx, number)


def closing(tx, cid, place=None):
    now = int(time.time())
    closing = {}
    for test in campaign_attacks(tx, cid):
        if place is not None and str(attack(test).get("place", test.channel)) != str(place):
            continue
        if due := card_parts(test, opened(tx, test, now)):
            closing[test.shown] = sum(1 << p for p in due)
    return closing


def instructions(tx, test, current):
    shot = attack(test)
    if 1 in current:
        yield render("fight_hit_due" if shot["variant"] == "eote" else "fight_card_due")
    if count := sum(kind == INJURY for kind in current.values()):
        yield render("fight_inj_due", count=count)
    if 0 in current:
        left = spending.remaining(test, spending.ledger(tx, test), "good")
        yield render("fight_buy_due", count=spending.critical(left, shot["weapon"]["rating"])[0],
                     budget=spending.budget("good", left))


def decision_sheet(test, part):
    """A purchase belongs to the shooter. Each resulting injury belongs to the target."""
    return test.character if part == 0 else attack(test)["target"]


def decisions(tx, cid, *, departing=None):
    now = int(time.time())
    for test in campaign_attacks(tx, cid):
        shot = attack(test)
        due = opened(tx, test, now)
        if not due or not tx.execute("SELECT 1 FROM live_characters WHERE character_id=?", (shot["target"],)).fetchone():
            continue
        for part in tuple(due):
            n = decision_sheet(test, part)
            card = shot["card"] if part == 0 else shot["variant"] != "eote"
            if departing is not None:
                keep = n == departing
            else:
                keep = waiting_feed.present(tx, cid, n, card=card)
            if not keep:
                del due[part]
        if due:
            yield test, due


def waiting(tx, cid, user):
    gm = audience.is_gm(tx, cid, user)
    for test, due in decisions(tx, cid):
        shot = attack(test)
        if not gm and str(user) != test.roller and str(user) not in results.holder(tx, shot["target"])[0]:
            continue
        name = escape_typed(shot.get("target_name", ""))
        text = f"#{test.shown} · <#{test.channel}> · {name} #{shot['target']} · " + " ".join(instructions(tx, test, due))
        # Settling an injury can bring the highest open part back down to an earlier value.
        menu = render("fight_menu", roll=test.shown, target=name, sheet=shot["target"], channel=test.channel)
        yield waiting_feed.on_roll(tx, test, text, key=f"hit:{test.id}:{test.history[-1].version}", menu_text=menu)


def offers(tx, state):
    test = state.test
    shot = attack(test)
    if not shot.get("loss"):
        return
    target = shot["target"]
    found = tx.execute("SELECT revision FROM live_characters WHERE character_id=?", (target,)).fetchone()
    reads = (*state.reads, Version("sheet", target, found[0])) if found else state.reads
    current = opened(tx, test, state.now)
    for part, keys in [(1, HIT), (0, BUY), *((e.version, INJURY) for e in test.history[1:] if "roll" in e.record or e.record.get("share_due"))]:
        n = decision_sheet(test, part)
        if not n:
            continue
        why = None
        if part not in current:
            why = Msg("fight_closed")
        elif not found or abandoned(tx, test):
            why = Msg("fight_gone")
        if keys == BUY:
            limit = spending.triggers(tx, test)[0]
            if not limit:
                continue
            until = test.history[0].created_at + checks.WINDOW
            payments = spending.ledger(tx, test)
            for key in keys:
                offer = pending.part(tx, reads, test.id, n, key, render(key, count=limit),
                                     until=until, unavailable=why, choice=NUMBER if key == "crit_buy" else None)
                # Keep pre-ledger buttons valid until a payment changes the quoted budget.
                if payments and key == "crit_buy":
                    budget = spending.balance(test.history[0].record["net"], payments, "good")
                    offer = replace(offer, subjects=tuple(map(str, budget)))
                yield offer
        elif keys == HIT:
            for key in keys:
                yield pending.part(tx, reads, test.id, n, key, render(key), unavailable=why)
        else:
            original = test.history[part-1].record
            if original.get("share_due"):
                for action in ("apply", "decline"):
                    first = action == "apply" and 1 in current
                    offer = pending.part(tx, reads, test.id, n, f"inj_{action}_{part}_0",
                                         render("group_" + action), unavailable=why or (Msg("group_first") if first else None))
                    yield replace(offer, show_unavailable=True) if first and not why else offer
                continue
            choices = adjusted(tx, shot, original) if not why else original["choices"]
            # Equal totals can occur on both dice. Keep the two sources distinguishable.
            other = [adjusted(tx, shot, test.history[p-1].record) for p, kind in current.items()
                     if kind == INJURY and p != part] if not why else []
            suffix = ""
            if any(a["total"] == b["total"] for rows in other for a in rows for b in choices):
                suffix = render("fight_owed" if original["part"] else "fight_bought")
            for i, row in enumerate(choices):
                yield pending.part(tx, reads, test.id, n, f"inj_apply_{part}_{i}",
                                   render("inj_apply", total=row["total"], label=row["label"]) + suffix, unavailable=why)
            yield pending.part(tx, reads, test.id, n, f"inj_decline_{part}",
                               render("inj_decline", total=choices[0]["total"]) + suffix, unavailable=why)


def injury(call, shot, row, triggers=1):
    """pp. 157, 206, 215–218. One die for both interpretations of a threshold injury."""
    existing = len(sheet_rows.rows(call.tx, shot["target"], "injuries"))
    die, = call.dice(1, 100)
    row.update(roll=die, existing=existing, triggers=triggers)
    row["choices"] = totals(shot, row, existing)


def adjusted(tx, shot, row):
    return totals(shot, row, len(sheet_rows.rows(tx, shot["target"], "injuries")))


def totals(shot, row, existing):
    die, triggers = row["roll"], row["triggers"]
    vicious = shot["tags"].get("vicious", 0)
    choices = []
    for ranks in ((0, vicious) if vicious and row["part"] == 1 else (vicious,)):
        total = die + 10 * (existing + ranks + triggers - 1)
        item = next(r for r in shot["table"] if r["low"] <= total and (r["high"] is None or total <= r["high"]))
        choices.append(dict(item, total=total, ranks=ranks, counted=existing))
    return choices


def damage(call, shot, entry):
    row = sheet.sheet(call.tx, call.character)
    track = shot["track"]
    before = row[track]
    high = changes.wound_limit(row) if track == "wounds" else sheet.LIMIT
    group = row["variant"] == "minion"
    if group:
        was = minions.standing(row)
    loss = minions.loss(row) if entry["part"] != 1 else shot["loss"]
    after = min(high, before + loss)
    if track == "strain" and before + shot["loss"] > high:
        return refuse("fight_overflow")
    row[track] = after
    if group:
        left = minions.standing(row)
        entry.update(fallen=was - left, left=left)
    elif track == "wounds" and before <= row["wound_threshold"] < after:
        injury(call, shot, entry)
    elif track == "wounds" and before > row["wound_threshold"]:
        entry["already_over"] = True
    entry.update(before=before, after=after, warnings=list(sheet.warnings(row, injury_rolled="roll" in entry)))
    changes.write_track(call, track, after)
    return Line(track, before, after)


def save(call, test, action, i):
    part = action["part"]
    row = adjusted(call.tx, attack(test), test.history[part-1].record)[i]
    action["accepted"] = row
    number = call.tx.execute(
        "INSERT INTO eote_injuries(character_id,total,code,severity,label,effect,test_id,version) "
        "VALUES(?,?,?,?,?,?,?,?)", (call.character, row["total"], row["key"], row["severity_label"],
                                    row["label"], row["effect"], test.id, part)).lastrowid
    revise(call.tx, call.character)
    return Line("injury", None, row["label"], row=number)


def answer(call, about, key):
    test = results.recorded_test(call.tx, about.id)
    shot = attack(test)
    if not shot or not key.startswith(("crit_", "hit_", "inj_")):
        return Outcome("refused", "out_of_date")
    n = call.character
    if cards.campaign(call.tx, n) and not cards.manager(call.tx, n, call.actor):
        return refuse("fight_gm")
    action = dict(key=key)
    line = None
    if key in BUY:
        action["part"] = 0
        if key == "crit_buy":
            count = call.action.number
            limit, ordinary, special = spending.triggers(call.tx, test, count or 0)
            if not count or not 1 <= count <= limit:
                return refuse("fight_count", count=limit)
            action.update(ordinary=ordinary, special=special)
            if shot["variant"] == "minion":
                action.update(share_due=True, triggers=count)
            else:
                injury(call, shot, action, count)
    elif key in HIT:
        action["part"] = 1
        if key == "hit_apply":
            line = damage(call, shot, action)
            if isinstance(line, Outcome):
                return line
    else:
        _, decision, version, *choice = key.split("_")
        action["part"] = int(version)
        if decision == "apply":
            if shot["variant"] == "minion":
                if 1 in parts(test):
                    return refuse("group_first")
                line = damage(call, shot, action)
            else:
                line = save(call, test, action, int(choice[0]))
    if "roll" in action:
        version = call.journal.reading(test.id, action, (), (), source="thrown")
    else:
        version = call.journal.adjust(test.id, action, (), ())
    if line:
        call.journal.event("hit" if key == "hit_apply" else "injury", n, lines=(line,),
                           reads=(Version("test", test.id, version),))
    if (line or "roll" in action) and audience.is_gm(call.tx, test.campaign, call.actor):
        who = pings.recipients(call.actor, tx=call.tx, changed=(shot["target"],))
        if who:
            notice = render("fight_notice", player=mention(who[0]), number=test.shown)
            return Outcome("done", announcements=(Post(notice, test.campaign, (test.channel,), notify=who),))
    return Outcome("done")


def describe(tx, test, private, now):
    shot = attack(test)
    if not shot.get("target"):
        return
    hidden = shot["variant"] != "eote"
    if hidden and private and "soak" in shot:
        yield render("fight_private", base=shot["base"], extra=shot["extra"], soak=shot["soak"])
    current = opened(tx, test, now) if shot.get("loss") else {}
    for kind, why in tx.execute("SELECT json_extract(lines,'$[0].key'),json_extract(lines,'$[0].new') "
                                "FROM events WHERE kind='sheet.retired' AND ref=?", (test.id,)):
        if kind in ("fight", "fight_buy"):
            yield render(f"retired_{kind}_{why}")
    yield from instructions(tx, test, current)
    if shot.get("loss") and card_parts(test, parts(test)) and closed_mask(tx, test):
        yield render("fight_unsettled")
    for entry in test.history[1:]:
        row = entry.record
        if row.get("share_due"):
            if entry.version in current:
                yield render("group_first" if 1 in current else "group_critical")
        if "fallen" in row:
            yield render("group_hit_done" if row["part"] == 1 else "group_share_done")
            if row["part"] != 1 and not row["fallen"] and row["left"]:
                yield render("group_ruling")
            yield render("group_fall", count=row["fallen"], left=row["left"])
            if not row["left"]:
                yield render("group_out")
        if "after" in row:
            if not hidden or private:
                yield render("fight_applied", track=sheet.label(shot["track"]), n=row["after"] - row["before"])
                # P. 216. Use the saved change, even if the threshold has since changed.
                if row["part"] == 1 and shot["track"] == "wounds" and row["after"] - row["before"] < shot["loss"]:
                    yield render("fight_capped")
                yield render("fight_track", old=row["before"], new=row["after"])
                yield from row["warnings"]
            else:
                if "fallen" not in row:
                    yield render("fight_card_applied", track=sheet.label(shot["track"]))
                if row["warnings"]:
                    yield render("fight_check")
            if row.get("already_over"):
                yield render("fight_over")
            if hidden and "roll" in row:
                yield render("fight_rival_critical" if shot["variant"] == "rival" else "fight_nemesis_critical")
        elif shot["variant"] == "minion" and row["key"].startswith("inj_decline"):
            yield render("group_passed")
        elif row["key"] != "crit_buy":
            yield render("fight_decided", action=render("_".join(row["key"].split("_")[:2]) + "_done"))
        if accepted := row.get("accepted"):
            source = test.history[row["part"] - 1].record
            yield render("fight_d100", die=source["roll"], existing=accepted["counted"],
                         extra=source["triggers"] - 1, ranks=accepted["ranks"], total=accepted["total"])
            yield render("fight_accepted", total=accepted["total"], count=accepted["counted"],
                         label=accepted["label"], ranks=accepted["ranks"])
            yield render("fight_row", label=accepted["label"], total=accepted["total"],
                         level=accepted["severity_label"] or "—", effect=accepted["effect"])
            if accepted["kind"] != "injury":
                yield render("fight_death")
        if "roll" in row:
            due = entry.version in current
            choices = adjusted(tx, shot, row) if due else row["choices"]
            if due:
                yield render("fight_provisional", n=choices[0]["counted"])
            else:
                yield render("fight_initial")
            if due and len(choices) == 2:
                yield render("fight_pick")
            for item in choices:
                yield render("fight_d100", die=row["roll"], existing=item.get("counted", row["existing"]),
                             extra=row["triggers"] - 1, ranks=item["ranks"], total=item["total"])
                yield render("fight_row", label=item["label"], total=item["total"],
                             level=item["severity_label"] or "—", effect=item["effect"])
                if item["kind"] != "injury":
                    yield render("fight_death")
            if due:
                yield render("fight_effect")


def delete_refusal(tx, n, now):
    # Keep settlement instructions for seated characters who cannot delete.
    from engine.table.housekeeping import seats
    if not seats(tx, n):
        return
    items = list(blockers(tx, n, now))
    if items:
        text = "\n".join(str(item.refusal) for item in items[:5])
        return Msg("fight_more", first=text, count=len(items)-5) if len(items) > 5 else Msg("fight_list", entries=text)


def blockers(tx, n, now):
    """A target must settle its part. A buyer can pass or let the ordinary window lapse."""
    from eotebot import healing
    yield from healing.blockers(tx, n)
    for test_id, in tx.execute("""
        SELECT t.test_id FROM tests t JOIN test_versions v USING(test_id)
        WHERE v.version=1 AND json_extract(v.record,'$.labels.attack.loss')>0
        AND (t.character_id=? OR json_extract(v.record,'$.labels.attack.target')=?)
        ORDER BY t.test_id
    """, (n, n)):
        test = results.recorded_test(tx, test_id)
        shot = attack(test)
        players, _ = results.holder(tx, shot["target"])
        if not players or not (current := opened(tx, test, now)):
            continue
        cid = cards.named_campaign(tx, shot["target"], test_id, key="hit_decline")
        if item := settlement(test, n, current, players, cid):
            yield item


def settlement(test, n, opened, players, cid):
    """The last non-optional decision takes priority over any expiring purchase."""
    test_id, number = test.id, test.shown
    shot = attack(test)
    if any(kind != BUY for kind in opened.values()):
        settler = "gm" if shot["variant"] != "eote" else "either" if cid else "owner"
        return recovery.Item("fight", test_id, recovery.NEVER, settler,
                            render("fight_settle", sheet=shot["target"]), "fight_block",
                            f"hit or injury #{number}", details=dict(number=number),
                            settler_id=players[0] if n != shot["target"] and settler != "gm" else None)
    elif 0 in opened and test.character:
        owner = n == test.character
        return recovery.Item("fight", test_id, test.history[0].created_at + checks.WINDOW,
                            "gm" if shot["card"] else "owner",
                            render("crit_pass"), "fight_block", details=dict(number=number),
                            settler_id=test.roller if not owner and not shot["card"] else None,
                            forfeit=Msg("fight_forfeit", number=number) if owner else None)
