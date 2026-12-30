"""Player-bound work that cannot be inherited with an investigator."""
from dataclasses import replace
from datetime import datetime, timezone

from engine.table import recovery, results
from engine.table.recovery import Item, NEVER
from engine.table.housekeeping import Policy
from engine.table.records import About, Viewer
from engine.text.i18n import Msg, utc_epoch
from cocbot import combat, combat_damage
from cocbot.campaigns import standing
from cocbot.campaigns.questions import PARTIAL_DAMAGE_HOURS, PLAYER_ROLLS
from cocbot.pulp import psychic, runs
from cocbot.pulp.roll_actions import offer_heal
from cocbot.pulp.roll_talent_service import RollTalentService
from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
from cocbot.rolls.service import RollService


def unrolled(tx, roll):
    return not combat.before_picks(tx, roll) and any(
        combat.damage_by_key(tx, f"dmg:{roll.id}:{key}") is None
        for key, _ in combat_damage.damage_choices(tx, roll, roll.opposed_of is not None))


def older_hits(tx, n, owner, now):
    svc = RollService(tx)
    rows = tx.execute("SELECT roll_id FROM rolls WHERE investigator_id=? AND user_id=? "
                      "AND utc_epoch(created_at)<? ORDER BY roll_id",
                      (n, owner, now - PARTIAL_DAMAGE_HOURS * 3600))
    for rid, in rows:
        roll = svc._get(rid)
        if (roll and not standing.roll_campaign(roll) and not roll.replaced_by
                and not recovery.forfeited(tx, rid) and unrolled(tx, roll)):
            yield roll


def end_personal_run(tx, run, event):
    tx.execute("INSERT INTO talent_run_ends(run_id,reason,actor_user_id) "
               "SELECT ?, 'fight', actor FROM events WHERE event_id=?", (run, event))


def _roll_choice(kind, roll):
    return Msg("archive_" + kind, number=roll.shown)


def seat_choices(tx, campaign, n, owner, now, *, public_only):
    """Archive's optional roll choices while this seat is still occupied."""
    svc = RollService(tx)
    for item in pending(tx, n, str(owner), campaign, now):
        if item.kind in ("run", "psychic") or item.expired(now):
            continue
        roll = svc._get(item.record)
        if standing.roll_campaign(roll) == campaign and not (public_only and roll.private):
            yield _roll_choice(item.kind, roll)
    # Heal has no deadline. Include combined checks with either healing skill.
    for rid, in tx.execute(
            "SELECT roll_id FROM rolls WHERE investigator_id=? AND campaign_id=? AND user_id=? "
            "AND (subject_key IN ('first_aid','medicine') OR EXISTS "
            "(SELECT 1 FROM roll_combined b WHERE b.roll_id IN (rolls.roll_id,rolls.parent_roll_id))) "
            "ORDER BY roll_id DESC", (n, campaign, str(owner))):
        roll = svc._get(rid)
        if not (public_only and roll.private) and offer_heal(tx, roll):
            yield _roll_choice("heal", roll)


def archive_choices(tx, n, owner, now, items):
    for item in items:
        if item.kind == "psychic":
            # A campaign payment cannot be completed after leaving its cast.
            roll = RollService(tx)._get(item.record)
            if standing.refusal(tx, standing.roll_campaign(roll), n) or not psychic.offer(tx, roll, check_time=False):
                yield replace(item, settler="wait", control="expiry")
            else:
                yield item
        elif item.kind == "run":
            # Archive has no campaign seat. windows() only returned personal runs.
            yield replace(item, finish=end_personal_run, forfeit=Msg("archive_run", number=item.record))
        else:
            roll = RollService(tx)._get(item.record)
            if standing.roll_campaign(roll) or roll.opposed_of is not None:
                if item.kind == "damage":
                    yield item
                else:
                    yield replace(item, settler="wait", control="expiry", code="archive_joint")
            else:
                yield replace(item, forfeit=_roll_choice(item.kind, roll))
    # Heal has no timer. Several posts can offer the same personal roll.
    for rid, in tx.execute("SELECT DISTINCT test_id FROM question_records WHERE kind='personal.heal' "
                           "AND status='open' AND character_id=? AND user_id=? AND test_id IS NOT NULL "
                           "ORDER BY test_id DESC", (n, owner)):
        roll = RollService(tx)._get(rid)
        if roll and offer_heal(tx, roll):
            yield Item("heal", rid, NEVER, "owner", Msg("nb_btn_heal"), "give_window",
                       f"personal heal #{roll.shown}", details=dict(number=roll.shown),
                       forfeit=_roll_choice("heal", roll))
    # The 24-hour transfer check does not limit the damage writer.
    for roll in older_hits(tx, n, owner, now):
        if roll.opposed_of is None:
            yield Item("damage", roll.id, NEVER, "owner", Msg("give_roll_control", number=roll.shown),
                       "give_damage", f"personal damage #{roll.shown}", details=dict(number=roll.shown),
                       forfeit=Msg("archive_damage", number=roll.shown))


def pending(tx, n, owner, campaign, now):
    instant = datetime.fromtimestamp(now, timezone.utc)
    for run, cid, until in runs.windows(tx, n, campaign):
        yield Item("run", run.run_id, until, "either" if cid else "owner", Msg("fx17b2_end"),
                   "give_run", details=dict(number=run.run_id))

    # Leaving a campaign does not reset the original payment window.
    for rid, start in tx.execute("SELECT r.roll_id,utc_epoch(r.created_at) FROM rolls r "
                                "JOIN coc_roll_details d USING(roll_id) "
                                "WHERE r.investigator_id=? AND json_extract(d.psychic_cost_json,'$.con')=?",
                                (n, psychic.PENDING)):
        paid = psychic.stored(tx, rid)
        if paid and paid.pending:
            shown = RollService(tx)._get(rid).shown
            control = Msg("ps_btn_con") if paid.hp_part else Msg("np_btn_pay", cost=paid.cost)
            yield Item("psychic", rid, int(start) + LUCK_WINDOW_SECONDS, "owner", control,
                       "give_psychic", details=dict(number=shown))

    svc = RollService(tx, lambda: instant)
    for rid, start in tx.execute("""
            SELECT roll_id,utc_epoch(created_at) FROM rolls
            WHERE investigator_id=:n AND user_id=:owner
            AND utc_epoch(created_at)>=:damage
            ORDER BY roll_id DESC
            """, dict(n=n, owner=owner, damage=now-PARTIAL_DAMAGE_HOURS*3600)):
        roll = svc._get(rid)
        if recovery.forfeited(tx, rid) or roll.replaced_by or standing.refusal(tx, standing.roll_campaign(roll), n):
            continue
        details = dict(number=roll.shown)
        if unrolled(tx, roll):
            yield Item("damage", rid, int(start) + PARTIAL_DAMAGE_HOURS * 3600,
                       "either" if standing.roll_campaign(roll) else "owner",
                       Msg("give_roll_control", number=roll.shown), "give_damage", details=details)
        until = int(start) + LUCK_WINDOW_SECONDS
        if (cost := psychic.offer(tx, roll, check_time=False)) and not psychic.paid(tx, roll):
            control = Msg("np_btn_pay_varies") if cost == psychic.VARIES else Msg("np_btn_pay", cost=cost)
            yield Item("cost", rid, until, "owner", control, "give_cost", details=details)
        if RollTalentService(tx, svc.clock).display(roll).buttons:
            yield Item("talent", rid, until, "owner", Msg("give_roll_control", number=roll.shown),
                       "give_talent", details=details)
        choices = results.offers_for(tx, About("test", rid), Viewer(owner, n), "private", now, roll.channel_id)
        for choice in choices:
            if choice.key in ("push", "luck", "tick") and not choice.unavailable:
                yield Item(choice.key, rid, choice.until, "owner", choice.label, "give_window", details=details)


def question(tx, kind, test, key, now, audience):
    # These writers really ask different people. A Keeper ruling can outlive
    # the player's seat, but a private offer or a pair of rollers cannot.
    if kind in ("table", "table.hit", "apply.injury", "magic", "defence", "swap"):
        return "retain" if audience in ("keeper", "opener_keeper") else "close"
    if kind != "run.verdict":
        return None
    if not test:
        return "close"
    roll = RollService(tx)._get(test)
    if (not roll or not runs.ruling_open(tx, roll) or not roll.campaign_id
            or standing.refusal(tx, roll.campaign_id, roll.investigator_id)):
        return "close"
    return Item("talent_ruling", test, NEVER, "gm", Msg("give_roll_control", number=roll.shown),
                "give_ruling", f"talent ruling #{roll.shown} (question {key})",
                lambda db, _, event: recovery.end_question(db, key, event),
                details=dict(number=roll.shown))


def imported_contest_until(created):
    # Import 105 kept the original opening time but stored no invitation deadline.
    from cocbot.rolls.opposed import OPPOSED_WINDOW_SECONDS
    return int(utc_epoch(created)) + OPPOSED_WINDOW_SECONDS


def check(tx, n, owner, campaign, now, *, archiving=False):
    # Keep independent rulings, including campaign checks a Keeper can
    # roll for the investigator. Optional menus close even if their author
    # was the Keeper. Live costs, roll choices and runs are checked above.
    items = pending(tx, n, owner, campaign, now)
    hits = []
    if archiving:
        items = archive_choices(tx, n, owner, now, items)
    else:
        hits = [f"#{r.shown}" for r in older_hits(tx, n, owner, now)]
    return Policy(collection_checked=True, archive_ends_build=True, question=question,
                  reviews=dict(review_old_damage=len(hits)),
                  notes=(Msg("give_old_damage", rolls=", ".join(hits)),) if hits else (),
                  imported_contest_until=imported_contest_until,
                  blockers=tuple(items),
                  follows=PLAYER_ROLLS,
                  retained=(
                      "rejoin", "keeper.adjust", "keeper.change", "keeper.condition", "campaign.luck",
                      "damage.post", "damage.target", "damage.armour", "damage.ring", "damage.auto",
                      "damage.hits", "damage.zero", "typed.zero", "npc", "fatal.rule", "wake", "rest",
                      "roll.bout", "bout", "recovery", "san.talent", "mythos", "san.bout", "loss", "table.mark"),
                  personal=(
                      "sheet.skill", "sheet.resources", "sheet.characteristics", "sheet.age", "sheet.undo_age",
                      "sheet.package", "sheet.method", "sheet.step", "sheet.ruleset", "sheet.finish", "sheet.roll",
                      "creation.arrange", "join.offer", "tick", "luck", "push", "tie", "bonus", "roll.effect",
                      "psychic.pay", "psychic.amount", "psychic.hit", "psychic", "talent", "run.end",
                      "personal", "undo", "receipt", "personal.luck", "round", "spend", "party",
                      "wound", "preview", "injury", "damage.resist", "typed.resist", "tough", "conscious",
                      "week", "personal.heal", "heal", "heal.again", "fatal.pick", "therapy", "therapy.month",
                      "therapy.recorded", "san.add", "san.roll", "reduce", "amnesia", "belief", "belief.luck",
                      "belief.first", "develop", "self_help"))


def housekeeping(tx, n, old, new, campaign, now=None, *, apply=False, revisions=None):
    """Homebrew creators, combat signers and past actors remain the people who acted."""
    from cocbot.db.repo_investigators import advance_screen, get, name_taken
    from cocbot.characters.collection import at_capacity

    if revisions:
        return
    if apply:
        advance_screen(tx, n, None)
        return
    inv = get(tx, n)
    if inv.is_archived:
        return Policy("give_archived")
    if new and at_capacity(tx, new):
        return Policy("give_full")
    if new and name_taken(tx, new, inv.name):
        return Policy("give_name")
    return check(tx, n, old, campaign, now, archiving=new is None)
