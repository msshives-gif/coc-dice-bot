"""Read both sides of unresolved attacks with the same reader as Apply."""
from functools import partial

from engine.table import audience, results, shown_ids
from engine.table.records import About, Viewer
from engine.table.recovery import Item, NEVER
from engine.text.i18n import render
from engine.text.post_text import display_name
from imbot import attack_apply, attack_changes, attack_records, superiority
from imbot.rules import PROFILE


def pending_attack(tx, n, now):
    for test, in tx.execute("""
            SELECT test_id FROM tests JOIN test_versions USING(test_id)
            WHERE version=1 AND json_type(record,'$.attack')='object'
              AND (character_id=? OR json_extract(record,'$.attack.target')=?)
            """, (n, n)):
        attack = attack_records.of_test(tx, test)
        if not attack or not attack.decided or attack_records.defeated(tx, attack.target):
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
                       f"{label} #{number}", details=dict(number=number, sheet=offer.sheet))
        if not actionable and not any(done.values()):
            # A miss has no damage decision. Either reading can still change the result.
            yield Item("attack_window", test, state.last_roll_or_choice_at + PROFILE["R24"],
                       "wait", "expiry", "give_attack_window", details=dict(number=number))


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


def check(tx, n, owner, campaign, now):
    from engine.table.housekeeping import Policy

    blocks = []
    for task, name, channel in tx.execute("SELECT task_id,name,channel FROM im_tasks WHERE character_id=? "
                                          "AND campaign_id IS NULL AND state='open' ORDER BY task_id", (n,)):
        blocks.append(Item("task", task, NEVER, "owner", "/extended edit · " + render("ext_cancel"),
                           "give_task", f"personal task #{task}", cancel_task,
                           details=dict(task=task, name=display_name(name, markdown=True), channel=channel)))
    if campaign and superiority.current(tx, campaign).phase == "fight":
        blocks.append(Item("fight", campaign, NEVER, "gm", "/gm superiority · " + render("sup_do_end"),
                           "give_fight", f"campaign #{campaign} combat (Superiority reset to zero)",
                           partial(end_fight, now)))
    blocks.extend(pending_attack(tx, n, now))
    for test, channel in tx.execute(
            "SELECT test_id,channel FROM tests t WHERE character_id=:n AND roller=:owner "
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
                blocks.append(Item("fate", test, offer.until, "owner", offer.label, "give_fate_window",
                                   details=dict(number=shown_ids.shown(tx, test))))
                break
    waiting, = tx.execute("SELECT count(*) FROM im_influence_requests WHERE character_id=? AND status='waiting'",
                          (n,)).fetchone()
    return Policy(notes=("give_influence",) if waiting else (), personal=("talent_request",), releases=waiting,
                  blockers=tuple(blocks))
