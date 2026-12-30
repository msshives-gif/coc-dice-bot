"""Read both sides of unresolved attacks with the same reader as Apply."""
from dataclasses import replace
from functools import partial

from engine.table import audience, housekeeping, results, shown_ids
from engine.table.records import About, Viewer
from engine.table.recovery import Item, NEVER
from engine.text.i18n import Msg, render
from engine.text.post_text import display_name
from imbot import attack_apply, attack_changes, attack_records, extended, superiority
from imbot.rules import PROFILE


def unanswered(tx, attack, now):
    """After timeout, settling the invitation can still create a hit on either sheet."""
    match = results.contest(tx, attack.contest, now)
    if not match or match.state != "expired":
        return
    assigned = results.settlement(tx, match)
    if assigned:
        about, rule = assigned
        candidates = list(about.people)
        if about.campaign:
            candidates.extend(user for user, in tx.execute(
                "SELECT user_id FROM campaign_people WHERE campaign_id=? AND status='active'", (about.campaign,)))
    else:
        candidates = [match.starter]
    actor = next((user for user in candidates if results.may_settle(tx, match, user)), None)
    if not actor:
        return
    offers = results.offers_for(tx, About("contest", match.id), Viewer(actor), "channel", now, match.channel)
    for offer in offers:
        if offer.key == results.UNANSWERED:
            number = shown_ids.shown(tx, attack.first)
            return Item("unanswered", attack.first, NEVER, "specified" if assigned else "owner",
                        rule if assigned else offer.label, "give_unanswered", f"unanswered attack #{number}",
                        settler_id=None if assigned else actor, details=dict(number=number, channel=match.channel))


def attacks(tx, n):
    for test, in tx.execute("""
            SELECT test_id FROM tests JOIN test_versions USING(test_id)
            WHERE version=1 AND json_type(record,'$.attack')='object'
              AND (character_id=? OR json_extract(record,'$.attack.target')=?)
            """, (n, n)):
        attack = attack_records.of_test(tx, test)
        if attack:
            yield attack


def pending_attack(tx, n, owner, now, archiving, reviews, notes, unfinished):
    for attack in attacks(tx, n):
        test = attack.first
        if not attack.decided:
            if item := unanswered(tx, attack, now):
                if archiving:
                    yield item
                else:
                    reviews["review_unanswered"] += 1
                    if attack.attacker == n:
                        state = results.position(tx, About("test", test), now)
                        if (not attack.record.get("card") and state.test.roller == owner
                                and attack_changes.pending_fumble(tx, attack, state.test, state.result.detail)):
                            unfinished.append(Item("fumble", test, NEVER, "owner", render("answer_unanswered"),
                                                   "give_before_fumble", f"Fumble #{item.details['number']}",
                                                   settler_id=owner, details=item.details))
                        else:
                            notes.append(Msg("give_attack_moves", **item.details))
            continue
        if not archiving:
            unfinished.extend(fumbles(tx, attack, n, owner, now))
        if attack_records.defeated(tx, attack.target):
            continue
        state = results.position(tx, About("test", test), now)
        done = attack_records.closings(tx, attack)
        number = shown_ids.shown(tx, test)
        parts = attack_apply.pending(tx, attack, state.test, *attack_records.readings(state))
        actionable = False
        for offer in attack_changes.part_offers(tx, state, attack, parts, done, None, "private"):
            if offer.unavailable or offer.key not in ("manual", "manual_back", "decline", "decline_back"):
                continue
            actionable = True
            back = offer.key.endswith("_back")
            side, label = ("back", "return hit") if back else ("target", "incoming hit")
            role = "either" if offer.may == audience.NAMED_OR_GM else "owner"
            yield Item("attack_" + side, test, NEVER, role, offer.label, "give_attack",
                       f"{label} #{number}", manual=offer.key.startswith("manual"),
                       details=dict(number=number, sheet=offer.sheet))
        if not actionable and not any(done.values()):
            # A miss has no damage decision. Either reading can still change the result.
            yield Item("attack_window", test, state.last_roll_or_choice_at + PROFILE["R24"],
                       "wait", "expiry", "give_attack_window", details=dict(number=number))


def fumbles(tx, attack, n, owner, now):
    for number in (attack.first, attack.second):
        if not number:
            continue
        test = results.recorded_test(tx, number)
        if test.character != n or test.roller != owner:
            continue
        offers = results.offers_for(tx, About("test", number), Viewer(owner, n), "private", now, test.channel)
        for offer in offers:
            if offer.key == "fumble" and offer.may == "roller":
                shown = shown_ids.shown(tx, number)
                yield Item("fumble", number, NEVER, "owner", offer.label, "give_fumble",
                           f"Fumble #{shown}", settler_id=owner, details=dict(number=shown, channel=test.channel),
                           forfeit=Msg("give_leave_fumble", number=shown))


def end_fight(now, tx, campaign, event):
    revision = superiority.current(tx, campaign).revision + 1
    tx.execute("INSERT INTO im_superiority(campaign_id,revision,actor,created_at,action,phase,total) "
               "VALUES (?,?,'host',?,'end','prepare',0)", (campaign, revision, now))


def cancel_task(tx, task, event):
    """Discard only uncounted attempts. Earlier totals and their signers stay intact."""
    total, goal = tx.execute("UPDATE im_tasks SET state='cancelled' WHERE task_id=? AND state='open' "
                             "AND campaign_id IS NULL RETURNING total,needed", (task,)).fetchone()
    tx.execute("UPDATE im_attempts SET event_id=?,running=?,goal=?,outcome='cancelled' "
               "WHERE task_id=? AND event_id IS NULL", (event, total, goal, task))


def _end_roll(n, item, tx, actor, why, call):
    housekeeping.forfeit(tx, n, actor, item, why)


def retire(n, tx, item, deleting):
    if item.kind in ("attack_back", "attack_target"):
        if item.details["sheet"] != n:
            return housekeeping.Closure(f"other:{item.kind}:{item.record}:{item.manual}",
                                        Msg("retire_other_hit", **item.details), stays=True)
        if item.manual:
            item = replace(item, kind=item.kind + "_manual")
            label = Msg("retire_manual", **item.details)
        else:
            label = Msg("retire_" + item.kind, **item.details)
        return housekeeping.retire_reading(tx, n, item, label)
    if deleting and item.kind in ("unanswered", "attack_window"):
        return housekeeping.Closure(f"{item.kind}:{item.record}",
                                    Msg("retire_" + item.kind, number=item.details["number"]), stays=True)
    if item.kind == "fate":
        test = results.recorded_test(tx, item.record)
        if deleting or not attack_records.of_test(tx, item.record):
            label = Msg("archive_fate", number=test.shown)
            return housekeeping.retire_reading(tx, n, item, label, public=test.visibility == "public",
                                               finish=partial(_end_roll, n, item))


def _cancel(task, tx, actor, why, call):
    extended.cancel_lead(call, task)


def led_tasks(tx, n):
    for row in tx.execute("SELECT * FROM im_tasks WHERE character_id=? AND campaign_id IS NOT NULL "
                          "AND state='open' ORDER BY task_id", (n,)):
        task = extended.Task(*row)
        rolls, waiting = [], []
        for test, _ in extended.pending_rolls(tx, task):
            roll = results.recorded_test(tx, test)
            waiting.append((test, roll.version))
            if roll.visibility == "public":
                rolls.append(render("retire_attempt", actor=roll.roller, number=roll.shown))
            else:
                rolls.append(render("retire_hidden_attempt"))
        values = dict(task=task.id, name=display_name(task.name, markdown=True))
        notice = Msg("retire_cancelled", **values, rolls=", ".join(rolls) if rolls else Msg("ext_none"))
        yield housekeeping.Closure(f"task:{task.id}:{waiting}", Msg("retire_task", **values),
                                   task.campaign, task.channel, partial(_cancel, task), notice,
                                   refresh=(task, tuple(test for test, _ in waiting)))


def retirement_work(tx, n, owner, now, deleting):
    from imbot import corruption_changes

    if deleting:
        yield from led_tasks(tx, n)
    yield from corruption_changes.retirement(tx, n)
    for attack in attacks(tx, n):
        if not attack.decided:
            continue
        for number in (attack.first, attack.second):
            if not number:
                continue
            test = results.recorded_test(tx, number)
            if test.character != n or attack_records.fumbles(tx, number, n):
                continue
            offers = results.offers_for(tx, About("test", number), Viewer(owner, n), "private", now, test.channel)
            if any(offer.key == "fumble" and not offer.unavailable for offer in offers):
                item = Item("fumble", number, NEVER, "owner", render("offer_fumble"),
                            "give_fumble", f"Fumble #{test.shown}")
                closure = housekeeping.retire_reading(tx, n, item, Msg("retire_fumble", number=test.shown))
                # The defending card's answer can have no table of its own.
                first = results.recorded_test(tx, attack.first)
                yield replace(closure, campaign=closure.campaign or first.campaign)


def check(tx, n, owner, campaign, now, *, archiving=False):
    from engine.table.housekeeping import Policy

    blocks = []
    for task, name, channel in tx.execute("SELECT task_id,name,channel FROM im_tasks WHERE character_id=? "
                                          "AND campaign_id IS NULL AND state='open' ORDER BY task_id", (n,)):
        available = extended.available(tx, extended.read(tx, task), owner, channel, former=True)
        control = "/extended edit · " + render("ext_cancel") if available else render("give_task_place")
        blocks.append(Item("task", task, NEVER, "owner" if available else "specified", control,
                           "give_task", f"personal task #{task}", cancel_task,
                           details=dict(task=task, name=display_name(name, markdown=True), channel=channel),
                           forfeit=Msg("archive_task", task=task) if archiving else None))
    if campaign and superiority.current(tx, campaign).phase == "fight":
        blocks.append(Item("fight", campaign, NEVER, "gm", "/gm superiority · " + render("sup_do_end"),
                           "give_fight", f"campaign #{campaign} combat (Superiority reset to zero)",
                           partial(end_fight, now)))
    reviews = dict(review_unanswered=0, review_fumble=0)
    notes = []
    unfinished = []
    blocks.extend(pending_attack(tx, n, owner, now, archiving, reviews, notes, unfinished))
    reviews["review_fumble"] = len(unfinished)
    for test, channel, contest, cid in tx.execute(
            "SELECT test_id,channel,contest_id,campaign_id FROM tests t WHERE character_id=:n AND roller=:owner "
            "AND (last_roll_or_choice_at>=:start OR EXISTS (SELECT 1 FROM tests other "
            "WHERE other.contest_id=t.contest_id AND other.last_roll_or_choice_at>=:start)) "
            "ORDER BY test_id", dict(n=n, owner=owner, start=now - PROFILE["R24"])):
        attack = attack_records.of_test(tx, test)
        if attack and attack.decided:
            continue  # One joint window or outstanding hit decisions, never a second block for Fate.
        offers = results.offers_for(tx, About("test", test), Viewer(owner, n), "private", now, channel)
        for offer in offers:
            if (offer.may in ("roller", audience.ACTOR, audience.OWNER) and not offer.unavailable
                    and offer.until is not None):
                number = shown_ids.shown(tx, test)
                if archiving and (attack or contest or cid):
                    # Changing the reading does not close the other side's window.
                    blocks.append(Item("fate", test, offer.until, "wait", "expiry", "give_fate_window",
                                       details=dict(number=number)))
                else:
                    blocks.append(Item("fate", test, offer.until, "owner", offer.label, "give_fate_window",
                                       details=dict(number=number), forfeit=Msg("archive_fate", number=number)))
                break
    waiting, = tx.execute("SELECT count(*) FROM im_influence_requests WHERE character_id=? AND status='waiting'",
                          (n,)).fetchone()
    if waiting:
        notes.append(Msg("give_influence"))
    return Policy(retire=partial(retire, n), retirement_work=retirement_work,
                  notes=tuple(notes), personal=("talent_request",), releases=waiting,
                  blockers=tuple(blocks), reviews=reviews, unfinished=tuple(unfinished))
