"""PSG 10–11, 18–21, 26–29, 32–35. One offer per procedure, one press per throw."""
import json
from typing import NamedTuple

from engine.storage.channel_links import linked_to_campaign
from engine.table import audience, pings
from engine.table.journal import Line
from engine.table.outcomes import refuse
from engine.table.records import Outcome
from engine.text.i18n import render
from engine.text.post_text import escape_typed as escape

from moshbot import accounts, campaigns, gear, rules, sheet, wounds
from moshbot.content import content


def lookup(group, text):
    items = (content().care or {}).get(group, {})
    key = gear.find(items, text)
    return items.get(key) or next((item for item in items.values()
                                   if item["name"].casefold() == text.strip().casefold()), None)


def eligible(tx, source, patient, cid, channel, actor):
    return (patient == source or cid and linked_to_campaign(tx, channel, cid)
            and campaigns.player(tx, cid, source) == str(actor) and campaigns.player(tx, cid, patient))


def aid():
    return render("care_aid", name=(content().care or {}).get("aid") or render("care_aid_generic"))


def floor_terms(minimum, points, item):
    """PSG 35 and WOM 50. Keep both readings and the reversible part of each."""
    amount = item["amount"]
    if item["target"] == "floor":
        whole, keep = min(minimum, amount), min(minimum, amount + points)
    else:
        whole, keep = max(0, minimum - amount), max(points, minimum - amount)
    return dict(minimum=minimum, points=points, whole=whole, keep=keep, remaining=points - (keep - whole))


def disputed(item):
    terms = item.get("floors")
    return terms and terms["whole"] != terms["keep"]


def warden_only(item, stage):
    return stage == "apply" and "maximum" in item and sheet.needs_warden(item["maximum"])


def maximum_details(item):
    return dict(name=content().scores[item["target"]], maximum=item["maximum"],
                low=sheet.SCORE_ENTRY.usual[0], high=sheet.SCORE_ENTRY.usual[1])


def prepare(call, data, subject=None):
    """Validate the source and beneficiary before spending a roll. Freeze the actual alternative."""
    tx, source, cid = call.tx, call.character, call.campaign
    n = data.get("patient") or source
    if not eligible(tx, source, n, cid, call.channel, call.actor):
        return refuse("care_member")
    row = sheet.sheet(tx, n)
    if not row["finished"] or not sheet.sheet(tx, source)["finished"]:
        return refuse("roll_draft")
    group = data["group"]
    base = content()
    if group == "recover":
        r = base.rules["recovery"]
        item = dict(name=render("care_daily"), note=render("care_hours", hours=r["hours"]),
                    effect="health", save=r["save"])
    else:
        if not base.care:
            return refuse("care_missing")
        selected = lookup(group, data["item"])
        if not selected:
            if group == "drugs" and base.care.get("aid") and data["item"].strip().casefold() == base.care["aid"].casefold():
                return refuse("care_aid", name=base.care["aid"])
            return refuse("care_choices", choices=", ".join(v["name"] for v in base.care[group].values()))
        item = selected.copy()
    if group == "hazards" and item["effect"] == "cryo":
        from moshbot import upkeep
        extensions = upkeep.conditions(tx, cid, "cryo_delay", passenger=n)
        item["note"] = " · ".join([item["note"], *extensions])
    label = item["name"]
    lines = [item["note"]]
    if group == "treatments":
        options = {x["target"]: x for x in item.pop("effects")}
        choice = (data.get("target") or "").strip().casefold()
        target = choice or (next(iter(options)) if len(options) == 1 else None)
        if target not in options:
            return refuse("care_target", choices=", ".join(options))
        # The treatment's die belongs to the complication, the alternative's to its benefit.
        if "loss" in item:
            item["loss_sides"] = item.pop("sides")
        item.update(options[target], effect="treat")
        if target in base.scores:
            ceiling = data.get("maximum")
            current = sheet.scores(tx, n).get(target)
            if ceiling is None or current is None:
                return refuse("care_ceiling")
            if ceiling <= current:
                return refuse("care_above", name=base.scores[target], maximum=ceiling, current=current)
            item["maximum"] = ceiling
            if warden_only(item, "apply") and not (cid and linked_to_campaign(tx, call.channel, cid)
                                                   and campaigns.player(tx, cid, n)):
                return refuse("care_cast", **maximum_details(item))
            lines.append(render("care_restore", name=base.scores[target], maximum=ceiling,
                                amount=expression(item) if item.get("dice") or item.get("amount") else render("care_full")))
        elif data.get("maximum") is not None:
            return refuse("care_ceiling")
        elif target in ("minimum", "floor") and (points := accounts.contribution(tx, n)):
            item["floors"] = floor_terms(row["minimum"], points, item)
            if not subject:
                lines.insert(0, render("dock_floors" if disputed(item) else "dock_same_floor", **item["floors"]))
        else:
            lines.append(render("care_" + target, amount=item.get("amount") or render("care_full")))
        if target == "condition":
            condition = data.get("condition")
            note = condition_note(tx, n, condition)
            if not note:
                return refuse("care_condition_id")
            item.update(condition=condition, original=note)
            lines.append(escape(note))
        elif data.get("condition") is not None:
            return refuse("care_condition_id")
        if target == "bleeding":
            rate = gear.defence(tx, n)["bleeding"]
            if not rate:
                return refuse("hit_gone")
            item["rate"] = rate
        injury = data.get("injury")
        if injury:
            if not injury.isprintable() or not injury.strip() or "@" in injury:
                return refuse("care_injury_id")
            item["injury"] = injury
            lines.append(escape(injury))
        elif target == "injury":
            return refuse("care_injury_id")
        if item["recovery"]:
            lines.append(item["recovery"])
        lines.extend((render("care_table"), render("care_same")))
        if item.get("risk"):
            lines.append(render("care_chance", risk=item["risk"], accident=item["accident"]))
        if "loss" in item:
            lines.append(render("care_penalty", score=base.scores[item["loss"]], sides=item["loss_sides"], delay=item["delay"]))
        lines.append(render("care_called" if subject else "care_no_test"))
    elif group == "drugs":
        item["effect"] = "drug"
        if item.get("health"):
            if data.get("level") is not None:
                return refuse("care_unused")
            if not data.get("doses"):
                return refuse("care_doses")
            item["doses"] = data["doses"]
            lines.append(render("care_stim", health=item["health"], stress=item["stress"], doses=item["doses"],
                                die=item["overdose"], after=item["after"]))
        elif data.get("doses") is not None:
            return refuse("care_unused")
        else:
            lines.append(render("care_pills", damage=item["damage"], reduction=item["reduction"]))
            if data.get("level"):
                item["level"] = data["level"]
                lines.append(exposure(item))
        lines.append(render("care_supply", count=item["duration"], sides=item["sides"]))
    elif group == "hazards":
        if item["effect"] == "manual":
            if not data.get("amount") or data["amount"] > item["amount"]:
                return refuse("care_amount", maximum=item["amount"])
            item["limit"] = item.pop("amount")
            item.update(effect="damage", amount=data["amount"])
        elif data.get("amount") is not None:
            return refuse("care_unused")
        lines.append(render("care_hazard"))
    if group != "treatments" and item.get("save") != (subject.key if subject else None):
        return refuse("care_unused")
    if subject and subject.kind not in ("stat", "save"):
        return refuse("roll_unknown")
    if data.get("wound"):
        if item["effect"] not in ("damage", "toxic") and "damage" not in item:
            return refuse("care_unused")
        kind = data["wound"].strip().lower()
        if not base.combat or not wounds.valid_kind(kind, base.combat):
            return refuse("hit_type", choices=", ".join((base.combat or {}).get("wounds", {})))
        item["wound"] = kind
    item.update(patient=n, title=render("care_title", source=escape(sheet.sheet(tx, source)["name"]),
                                       name=label, sheet=n, patient=escape(row["name"])))
    item["description"] = "\n".join([item["title"], *lines])
    return item


def exposure(item):
    if "level" not in item:
        return render("care_reduction", amount=item["reduction"])
    return render("care_level", old=item["level"], new=item["level"] - item["reduction"])


def condition_note(tx, n, condition):
    record = tx.execute("SELECT note FROM mosh_conditions WHERE character_id=? AND condition_id=? "
                        "AND code IS NOT 'private'", (n, condition)).fetchone()
    return record[0] if record else None


def expression(item):
    return f'{item["dice"]}d{item["sides"]}' if "dice" in item else str(item["amount"])


def begin(call, item, test=None, roll=None):
    """A discretionary treatment check gates the offer. No failure cost beyond normal rules."""
    if isinstance(item, Outcome):
        return item
    effect = item["effect"]
    stage = "apply"
    text = item["description"]
    needs_success = effect in ("health", "treat")
    if roll and effect != "toxic" and roll["passed"] != needs_success:
        roll["care"] = text + "\n" + render("care_none")
        return
    if effect == "toxic":
        item["half"] = roll["passed"]
    if effect == "damage":
        stage = "hit"
    if effect == "deadline":
        days = call.dice(1, item["sides"])[0]
        deadline = render("care_days" if roll else "care_minutes", amount=days)
        item["note"] += " " + deadline
        text += "\n" + deadline + " " + render("care_timer")
        item["description"] = text
    route = render("care_recover_route" if effect == "health" else "care_route")
    text += "\n" + route + "\n" + instruction(item, stage)
    if roll is not None:
        if "floors" in item:
            roll["floors"] = item["floors"]
        roll["care"] = text
    event = call.journal.event("care_offer", call.character, lines=(Line("care", None, text),))
    call.tx.execute("INSERT INTO mosh_care VALUES(?,?,?,?,?,?,?,?,?)",
                    (event, test, call.campaign, call.channel, call.character, item["patient"],
                     json.dumps(item), stage, event))
    if warden_only(item, stage):
        return Outcome("done", notify=pings.recipients(call.actor, tx=call.tx, request=call.campaign))
    return Outcome("done", notify=pings.recipients(call.actor, tx=call.tx, invited=(item["patient"],)))


def pool(item, stage):
    if stage == "risk":
        return 1, 100, True  # A low percentile triggers the complication.
    if stage == "loss" and "loss_sides" in item:
        return 1, item["loss_sides"], False
    if stage == "overdose":
        return 1, item["overdose"], True
    if stage == "apply":
        if item["effect"] == "drug":
            return 1, item.get("health") or item["damage"], "health" in item
        if item["effect"] == "toxic":
            return 1, item["sides"], False
        if "dice" in item:
            return item["dice"], item["sides"], True


def label(item, stage):
    if stage == "apply":
        key = {"drug": "dose", "health": "restore", "decay": "decay", "toxic": "damage",
               "deadline": "record", "remind": "record", "cryo": "record"}
        stage = key.get(item["effect"], stage)
    return render("care_press_" + stage)


def instruction(item, stage):
    if stage == "apply" and disputed(item):
        return render("dock_apply")
    if stage == "hit":
        if "round_up" in item:
            return render("care_half", amount=item["rolled_damage"], low=item["amount"], high=item["round_up"])
        return render("care_hit", amount=item["amount"], kind=escape(item.get("wound", "—")))
    if stage == "apply" and item["effect"] == "decay":
        return render("care_decay", amount=item["amount"])
    who = render("care_verify", **maximum_details(item)) if warden_only(item, stage) else render("care_actor")
    if dice := pool(item, stage):
        count, sides, high = dice
        prefix = render("care_loss", score=content().scores[item["loss"]]) + " " if stage == "loss" else ""
        return prefix + render("care_throw", who=who, label=label(item, stage), count=count, sides=sides,
                               keep=render("care_more" if high else "care_less"))
    return render("care_apply", who=who, label=label(item, stage))


def unfinished(tx, campaign, character):
    return tx.execute("""
        SELECT o.*, patient.name AS patient, source.name AS healer FROM mosh_care o
        JOIN characters patient ON patient.character_id=o.character_id
        JOIN characters source ON source.character_id=o.source_id
        WHERE o.campaign_id=? AND o.stage NOT IN ('done','left')
        AND (? IS NULL OR o.source_id=? OR o.character_id=?) ORDER BY o.event_id""",
                      (campaign, character, character, character))


def manual_details(item, stage):
    if stage == "hit":
        amount = (render("care_round", rolled=item["rolled_damage"], low=item["amount"], high=item["round_up"])
                  if "round_up" in item else item["amount"])
        kind = escape(item["wound"]) if item.get("wound") else render("care_choose_kind")
        text = render("care_manual_hit", amount=amount, kind=kind)
        return text + " " + exposure(item) if item["effect"] == "drug" else text
    dice = pool(item, stage)
    if not dice:
        return render("care_legacy")
    count, sides, high = dice
    text = render("care_manual_roll", count=count, sides=sides, keep=render("care_more" if high else "care_less"))
    if stage == "overdose":
        return text + " " + render("care_over", doses=item["doses"])
    if stage == "risk":
        text += " " + render("care_risk_limit", risk=item["risk"], accident=item["accident"])
        if "loss" in item and "loss_sides" in item:
            text += " " + render("care_penalty", score=content().scores.get(item["loss"], item["loss"]),
                                 sides=item["loss_sides"], delay=item["delay"])
    return text


def closing(offer, character, *, preview=False):
    item = json.loads(offer["snapshot"])
    if "apply" not in item.get("paid", {}):
        return ""
    stage = offer["stage"]
    step = (render("care_due_loss", score=content().scores.get(item["loss"], item["loss"]))
            if stage == "loss" else render("care_due_" + stage))
    patient = escape(offer["patient"])
    if character is None:
        text = render("care_ending" if preview else "care_ended", patient=patient, step=step)
    else:
        name = escape(offer["healer"]) if character == offer["source_id"] else patient
        text = render("care_departing" if preview else "care_departed", name=name, patient=patient, step=step)
    text += " " + manual_details(item, stage)
    if stage != "hit" or item["effect"] == "drug":
        text += " " + render("care_stands")
    return text


def reading(tx, test, roll):
    """On redraw replace the spent instruction, keeping the original result and any deadline."""
    if not roll.get("care"):
        return roll
    offer = tx.execute("SELECT * FROM mosh_care WHERE test_id=?", (test,)).fetchone()
    if not offer:
        return roll
    item = json.loads(offer["snapshot"])
    if offer["stage"] in ("left", "done"):
        step = render("care_stale" if offer["stage"] == "done" and not item.get("paid") else "care_complete")
    elif offer["event_id"] != offer["last_event"]:
        step = render("care_follow", step=instruction(item, offer["stage"]))
    else:
        return roll
    return dict(roll, care=item["description"] + "\n" + step)


def remember_post(tx, event, message):
    # Only the current stage owns this message. A late delivery must not replace the next stage.
    tx.execute("UPDATE mosh_care SET snapshot=json_set(snapshot,'$.care_post',?) WHERE last_event=?",
               (str(message), event))


def record(tx, event):
    return tx.execute("SELECT * FROM mosh_care WHERE event_id=?", (event,)).fetchone()


def target_cleared(tx, n, via, *, condition=None):
    """Only the removal or stop is satisfied. Retain the original recovery and risk."""
    target = "condition" if condition is not None else "bleeding"
    tx.execute("UPDATE mosh_care SET snapshot=json_set(snapshot,'$.cleared',?,'$.clear_revision',?) "
               "WHERE character_id=? AND stage='apply' AND json_extract(snapshot,'$.target')=? "
               "AND json_extract(snapshot,'$.condition') IS ? AND json_extract(snapshot,'$.cleared') IS NULL",
               (via, sheet.sheet(tx, n)["revision"], n, target, condition))


def note_fill(tx, n, row, lines, via):
    """A manual refill is evidence of a change, not of which Save it used."""
    for line in lines:
        if line.key == "health" and line.old is not None and line.old < line.new == row["max_health"]:
            fill = dict(via=via, old=line.old, new=line.new, revision=row["revision"])
            tx.execute("UPDATE mosh_care SET snapshot=json_set(snapshot,'$.fill',json(?)) "
                       "WHERE character_id=? AND stage='apply' AND json_extract(snapshot,'$.effect')='health'",
                       (json.dumps(fill), n))


class Superseded(NamedTuple):
    events: tuple[int, ...]


def supersede_copies(tx, n, item, event):
    """Retire overlapping copies without recording a payment against a different offer ID."""
    def terms(entry):
        return {k: v for k, v in entry.items() if k not in ("title", "description", "fill", "via", "care_post")}

    retired = []
    for key, raw in tx.execute("SELECT event_id,snapshot FROM mosh_care WHERE character_id=? AND stage='apply' "
                               "AND event_id!=?", (n, event)).fetchall():
        if terms(json.loads(raw)) == terms(item):
            tx.execute("UPDATE mosh_care SET stage='done' WHERE event_id=?", (key,))
            retired.append(key)
    return Superseded(tuple(retired)) if retired else None


def prior_step(offer, data):
    """A receipt must match the event, step and chosen terms. A closed offer alone proves nothing."""
    stage = data["stage"]
    if offer["stage"] == stage and stage != "done":
        return None
    item = json.loads(offer["snapshot"])
    paid = item.get("paid", {}).get(stage)
    if stage == "hit" and paid:
        if data.get("amount") != paid["amount"] or (data.get("kind") and data["kind"] != paid["kind"]):
            return refuse("care_stale")
    elif paid is None or paid != data.get("basis", data.get("edge", 0)):
        return refuse("care_stale")
    return refuse("care_paid", where=render("care_via_" + item.get("via", "post")))


def hit_amounts(item):
    return (item["amount"], item["round_up"]) if "round_up" in item else (item["amount"],)


def live(tx, offer, cid, channel, n):
    return (offer and offer["campaign_id"] == cid and offer["channel"] == str(channel) and offer["character_id"] == n
            and (not cid or linked_to_campaign(tx, channel, cid) and campaigns.player(tx, cid, n)
                 and campaigns.player(tx, cid, offer["source_id"])))


def settle(call, change):
    """Each button binds one stage. Duplicate or superseded signs never reach the dice."""
    from moshbot import changes, combat
    data, tx, n = change.data, call.tx, call.character
    offer = record(tx, data["care_event"])
    if not live(tx, offer, call.campaign, call.channel, n) or offer["stage"] == "left":
        return refuse("care_closed")
    if refusal := prior_step(offer, data):
        return refusal
    item, stage = json.loads(offer["snapshot"]), offer["stage"]
    if warden_only(item, stage) and call.authority not in audience.gm_roles():
        return refuse("care_verify" if call.campaign else "care_cast", **maximum_details(item))
    if stage == "hit":
        if (data.get("amount") not in hit_amounts(item) or data["move"] != "damage"
                or item.get("wound") and data.get("kind") != item["wound"]):
            return refuse("care_closed")
        if gear.defence(tx, n)["pending"]:
            return refuse("care_wait")
        result = combat.change(call, change)
        if result.status == "done":
            item.setdefault("paid", {})["hit"] = dict(amount=data["amount"], kind=data.get("kind"))
            tx.execute("UPDATE mosh_care SET stage='done',snapshot=? WHERE event_id=?",
                       (json.dumps(item), offer["event_id"]))
        return result

    row, scores = sheet.sheet(tx, n), sheet.scores(tx, n)
    old, before = row.copy(), scores.copy()
    effect, target = item["effect"], item.get("target")
    if "loss" in item and "loss_sides" not in item:
        # Pre-fix snapshots flattened two different dice. Never charge the ambiguous die.
        return refuse("care_legacy")
    if "maximum" in item and target not in scores:
        return refuse("care_closed")
    if item.get("loss") and item["loss"] not in scores:
        return refuse("care_closed")
    lines = [Line("care", None, item["title"])]
    notes = []
    next_stage = "done"

    def remind(note, code="timer"):
        key = changes.add_condition(tx, n, note, code)
        lines.append(Line("condition", None, note, row=key))

    def remove(key, note):
        tx.execute("DELETE FROM mosh_conditions WHERE condition_id=? AND character_id=?", (key, n))
        if effect == "drug":
            target_cleared(tx, n, "post", condition=key)
        lines.append(Line("condition", note, None, row=key))

    if dice := pool(item, stage):
        count, sides, high = dice
        edge = data["edge"]
        throws = [call.dice(count, sides) for _ in range(1 + abs(edge))]
        amount = (max if high == (edge > 0) else min)(map(sum, throws))
        mark = {0: "", 1: " [+]", -1: " [−]"}[edge]
        notes.append(render("care_dice", label=label(item, stage) + mark,
                            dice=rules.dice_text(*throws, kept=amount), amount=amount))
    else:
        amount = item.get("amount", 0)

    if stage == "overdose":
        notes.append(render("care_over" if amount < item["doses"] else "care_safe", doses=item["doses"]))
    elif stage == "risk":
        if amount <= item["risk"]:
            notes.append(item["accident"])
            if "loss" in item:
                days = call.dice(1, item["delay"])[0]
                remind(item["accident"] + " " + render("care_stuck", amount=days))
                notes.append(render("care_timer"))
                next_stage = "loss"
            else:
                notes.append(render("care_manual"))
        else:
            notes.append(render("care_clear"))
    elif stage == "loss":
        scores[item["loss"]] -= amount
    elif effect == "health":
        fill = item.get("fill")
        if fill and (data.get("fill_revision") != fill["revision"] or data.get("decision") not in ("used", "restore")):
            return refuse("care_stale")
        if fill and data["decision"] == "used":
            item["via"] = fill["via"]
            notes.append(render("care_counted", where=render("care_via_" + fill["via"])))
        else:
            row["health"] = row["max_health"]
            notes.append(render("care_health"))
    elif effect == "treat":
        if item.get("cleared"):
            notes.append(render("care_cleared", where=render("care_via_" + item["cleared"])))
        elif target == "condition":
            if condition_note(tx, n, item["condition"]) != item["original"]:
                return refuse("care_changed")
            remove(item["condition"], item["original"])
        elif target == "bleeding":
            suit = gear.defence(tx, n)
            if suit["bleeding"] != item["rate"]:
                return refuse("care_changed")
            suit["bleeding"] = 0
            gear.store(tx, n, suit)
            lines.append(Line("bleeding", item["rate"], 0))
        elif target == "wounds":
            row[target] = max(0, row[target] - amount) if amount else 0
            notes.append(render("care_lasting"))
        elif target in ("floor", "minimum"):
            points = accounts.contribution(tx, n)
            terms = floor_terms(row["minimum"], points, item)
            if item.get("floors") != (terms if points else None):
                return refuse("dock_reoffer")
            choice = data.get("basis")
            if disputed(item):
                if choice not in ("whole", "keep"):
                    return refuse("care_stale")
                notes.append(render("dock_applied_" + choice, **terms))
                if choice == "whole":
                    accounts.protect(tx, n, accounts.account(tx, n)["debtors"], terms["remaining"])
            elif choice:
                return refuse("care_stale")
            row["minimum"] = terms[choice or "keep"]
        elif target != "injury":
            if scores[target] >= item["maximum"]:
                return refuse("care_changed")
            scores[target] = min(item["maximum"], scores[target] + amount) if amount else item["maximum"]
        if item["recovery"] or item.get("injury"):
            remind(" · ".join(filter(None, [item["name"], item.get("injury"), item["recovery"]])))
        if item.get("risk"):
            next_stage = "risk"
    elif effect == "drug":
        timer = call.dice(item["duration"], item["sides"])
        note = render("care_time", dice=rules.dice_text(timer), amount=sum(timer))
        notes.append(render("care_timer"))
        if "health" in item:
            row["health"] = min(row["health"] + amount, row["max_health"])
            rules.stress(row, -item["stress"])
            for key, value in tx.execute("SELECT condition_id,note FROM mosh_conditions "
                                         "WHERE character_id=? AND code='cryo'", (n,)).fetchall():
                remove(key, value)
            notes.append(render("care_cured"))
            if item["doses"] > item["after"]:
                next_stage = "overdose"
            else:
                notes.append(render("care_first"))
        else:
            note += " " + exposure(item)
            item["amount"], next_stage = amount, "hit"
        remind(" · ".join([item["name"], item["note"], note]))
    elif effect == "toxic":
        item["rolled_damage"] = amount
        item["amount"] = amount // 2 if item["half"] else amount
        if item["half"] and amount % 2:
            item["round_up"] = item["amount"] + 1
        next_stage = "hit"
    elif effect == "decay":
        for k in content().scores:
            if k not in scores:
                return refuse("care_changed")
            scores[k] -= amount
    else:
        remind(item["name"] + " · " + item["note"], "cryo" if effect == "cryo" else "timer")
    if any(abs(x) > sheet.SCORE_LIMIT for x in scores.values()):
        return refuse("roll_limit")
    retired = None
    if stage == "apply" and effect in ("health", "treat"):
        retired = supersede_copies(tx, n, item, offer["event_id"])
    item.setdefault("paid", {})[stage] = data.get("basis", data.get("edge", 0))
    lines.extend(Line(k, old[k], row[k]) for k in sheet.COUNTERS if old[k] != row[k])
    lines.extend(Line("score:" + k, before[k], v) for k, v in scores.items() if before[k] != v)
    if next_stage != "done":
        notes.append(instruction(item, next_stage))
    lines.extend(Line("care", None, note) for note in notes)
    changes.save(tx, n, row, scores)
    event = call.journal.event("care", n, lines=tuple(lines), follows=offer["last_event"])
    tx.execute("UPDATE mosh_care SET stage=?,last_event=?,snapshot=? WHERE event_id=?",
               (next_stage, event, json.dumps(item), offer["event_id"]))
    if stage == "apply" and target in ("condition", "bleeding") and not item.get("cleared"):
        target_cleared(tx, n, "post", condition=item.get("condition"))
    changed = (n,) if any(line.key != "care" for line in lines) else ()
    invited = (n,) if next_stage != "done" else ()
    return Outcome("done", detail=retired,
                   notify=pings.recipients(call.actor, tx=tx, changed=changed, invited=invited))
