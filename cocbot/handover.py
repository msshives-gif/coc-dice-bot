"""Player-bound work that cannot be inherited with an investigator."""
from datetime import datetime, timezone

from engine.table import recovery, results
from engine.table.recovery import Item, NEVER
from engine.table.housekeeping import Policy
from engine.table.records import About, Viewer
from engine.text.i18n import Msg, utc_epoch
from cocbot import combat, combat_damage
from cocbot.campaigns import standing
from cocbot.campaigns.questions import PARTIAL_DAMAGE_HOURS
from cocbot.pulp import psychic, runs
from cocbot.pulp.roll_talent_service import RollTalentService
from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
from cocbot.rolls.service import RollService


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
        if roll.replaced_by or standing.refusal(tx, standing.roll_campaign(roll), n):
            continue
        details = dict(number=roll.shown)
        if not combat.before_picks(tx, roll) and any(
                combat.damage_by_key(tx, f"dmg:{rid}:{key}") is None
                for key, _ in combat_damage.damage_choices(tx, roll, roll.opposed_of is not None)):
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


def question(tx, kind, test, key, now):
    if not test or kind not in ("run.end", "run.verdict"):
        return None
    if kind == "run.end":
        # The run itself carries the deadline, including on posts with duplicate buttons.
        return "close"
    roll = RollService(tx)._get(test)
    if (not runs.ruling_open(tx, roll) or not roll.campaign_id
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


def check(tx, n, owner, campaign, now):
    # A separate Tick decision belongs to the roller. The live action on a roll
    # itself blocks while offered. Old menus cannot acquire a new payer.
    return Policy(collection_checked=True, archive_ends_build=True, question=question,
                  imported_contest_until=imported_contest_until,
                  blockers=tuple(pending(tx, n, owner, campaign, now)),
                  retained=("rejoin", "damage.armour", "damage.zero", "roll.bout", "bout", "recovery",
                            "san.talent", "mythos", "san.bout", "loss", "fatal.rule", "wake",
                            "keeper.adjust", "keeper.change", "keeper.condition", "typed.zero", "console"),
                  personal=("sheet.skill", "sheet.resources", "sheet.characteristics", "creation.arrange",
                            "tick", "luck", "psychic.pay", "psychic.amount", "psychic.hit", "psychic",
                            "join.offer", "receipt", "personal", "undo"))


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
    return check(tx, n, old, campaign, now)
