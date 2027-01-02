"""Player-bound work that cannot be inherited with an investigator."""
from dataclasses import replace
from functools import partial
from datetime import datetime, timezone

from engine.table import recovery, results, shown_ids
from engine.table.recovery import Item, NEVER
from engine.table.housekeeping import Closure, Policy, forfeit, retire_reading
from engine.table.records import About, Viewer
from engine.text.i18n import Msg, render, utc_epoch
from engine.text.post_text import escape_markdown
from cocbot import combat, combat_damage
from cocbot.campaigns import standing
from cocbot.campaigns.questions import DAMAGE_OFFERS, PARTIAL_DAMAGE_HOURS, PLAYER_ROLLS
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


CONSEQUENCES = {
    "apply.injury": "wl_apply_injury", "injury": "wl_injury", "damage.resist": "wl_damage_resist",
    "wound": "wl_wound", "typed.resist": "wl_typed_resist", "preview": "held_preview",
    "psychic.hit": "held_psychic_hit", "table.hit": "wl_table_hit", "loss": "wl_loss",
    "reduce": "held_reduce", "table": "held_table", "table.mark": "held_mark",
    "belief": "held_belief", "belief.first": "wl_belief_first", "belief.luck": "held_belief_luck",
    "psychic": "held_con", "involuntary": "wl_involuntary", "loss.reverted": "wl_loss_reverted",
    "involuntary.loss": "wl_involuntary_loss",
}


def consequences(tx, campaign, n=None):
    """Group copies of a question with its underlying roll reminder, before filtering away seats."""
    from cocbot.campaigns.waiting import roll_reminders

    entries = {}

    def add(key, iid, name, kind, roll, shown):
        identity = (iid, roll or -key, kind)
        if identity not in entries:
            entries[identity] = [[], iid, name, kind, shown, roll]
        if key:
            entries[identity][0].append(key)

    rows = tx.execute("""
        SELECT q.question_id,q.kind,q.roll_id,i.character_id,i.name,t.visibility,coalesce(t.shown_id,t.test_id)
        FROM questions q LEFT JOIN tests t ON t.test_id=q.roll_id
        JOIN characters i ON i.character_id=coalesce(q.investigator_id,t.character_id)
        WHERE coalesce(q.campaign_id,t.campaign_id) IS ? AND (? IS NULL OR i.character_id=?)
        AND q.status='open' ORDER BY q.question_id
    """, (campaign, n, n))
    for key, kind, roll, iid, name, visibility, shown in rows:
        # A standalone form with neither a campaign nor a roll has no return
        # to wait for. Its own personal/independent policy still applies.
        if kind not in CONSEQUENCES or (not campaign and not roll):
            continue
        if kind in ("psychic", "psychic.hit"):
            payment = psychic.stored(tx, roll) if roll else None
            if not payment or not payment.pending:
                continue
        add(key, iid, name, kind, roll, shown if not roll or visibility == "public" else None)
    for rid, iid, name, visibility, shown in tx.execute("""
        SELECT t.test_id,i.character_id,i.name,t.visibility,coalesce(t.shown_id,t.test_id)
        FROM tests t JOIN characters i USING(character_id) JOIN coc_roll_details d ON d.roll_id=t.test_id
        WHERE t.campaign_id IS ? AND (? IS NULL OR t.character_id=?)
        AND json_extract(d.psychic_cost_json,'$.con')=? ORDER BY t.test_id
    """, (campaign, n, n, psychic.PENDING)):
        if (payment := psychic.stored(tx, rid)) and payment.pending:
            add(None, iid, name, "psychic", rid, shown if visibility == "public" else None)
    if campaign:
        keeper, = tx.execute("SELECT created_by FROM campaigns WHERE campaign_id=?", (campaign,)).fetchone()
        for roll, reminder in roll_reminders(tx, campaign, n, keeper, held=True):
            iid, rid = roll.investigator_id, roll.id
            if reminder.kind not in CONSEQUENCES or not iid:
                continue
            kind = reminder.kind
            prior = entries.pop((iid, rid, "loss"), None)
            if kind == "involuntary" and (prior or reminder.can_reopen):
                kind = "involuntary.loss"
            add(None, iid, roll.investigator_name, kind, rid, None if reminder.concealed else roll.shown)
            if prior:
                entries[iid, rid, kind][0].extend(prior[0])
    return list(entries.values())


def _label(entry):
    _, _, _, kind, shown, roll = entry
    if roll and shown is None:
        return Msg("held_private")
    label = Msg(CONSEQUENCES[kind])
    return Msg("held_roll", what=label, number=shown) if shown is not None else label


def consequence_lines(entries, lang, *, end=False):
    groups = {}
    for entry in entries:
        groups.setdefault(tuple(entry[1:3]), []).append(_label(entry))
    return [render("held_end" if end else "held_return", lang, name=escape_markdown(name), choices=tuple(labels))
            for (_, name), labels in groups.items()]


def departure_work(tx, campaign, n, *, player=False):
    """Capture the sheet's live Console entries before releasing its seat."""
    from cocbot.campaigns.waiting import keeper_waiting
    keeper, = tx.execute("SELECT created_by FROM campaigns WHERE campaign_id=?", (campaign,)).fetchone()
    choices = []
    for item in keeper_waiting(tx, campaign, n, keeper=keeper, departing=True):
        if item.kind == "psychic":
            # The Console groups the initial bill and the later CON check.
            # Only the latter is already named by the held-consequence scan.
            if (payment := psychic.stored(tx, item.roll_id)) and payment.pending:
                continue
        elif item.kind in CONSEQUENCES or item.kind == "party":
            continue  # Already named as held, or closed by the party post.
        if item.concealed:
            choices.append(Msg("held_private"))
            continue
        if item.kind == "push_failed":
            choices.append(Msg("seat_push", number=shown_ids.shown(tx, item.roll_id)))
            continue
        label = (Msg("sfa_payment", left=item.subject) if item.kind == "payment"
                 else Msg("wl_" + item.kind.replace(".", "_")))
        if item.roll_id:
            label = Msg("seat_roll", what=label, number=shown_ids.shown(tx, item.roll_id))
        choices.append(label)
    if choices:
        return Msg("seat_open_player" if player else "seat_open", choices=tuple(choices))


def _delete_held(n, entries, tx, actor, why, call):
    from engine.table.housekeeping import record_retirement
    for keys, _, _, kind, _, roll in entries:
        if kind == "psychic":
            payment = psychic.stored(tx, roll)
            psychic._replace(tx, replace(payment, con=psychic.ABANDONED))
        if not keys:
            record_retirement(tx, n, actor, kind, roll, why)


def bound_work(tx, n, owner, now, deleting):
    tables = tx.execute("""
        SELECT coalesce(q.campaign_id,t.campaign_id) FROM question_records q LEFT JOIN tests t USING(test_id)
        WHERE coalesce(q.character_id,t.character_id)=? AND q.status='open'
        UNION SELECT campaign_id FROM tests WHERE character_id=?
    """, (n, n))
    for cid, in tables:
        entries = consequences(tx, cid, n)
        if not entries:
            continue
        params = dict(name=escape_markdown(entries[0][2]), choices=tuple(map(_label, entries)))
        keys = tuple(q for entry in entries for q in entry[0])
        readings = tuple(("psychic", roll) for _, _, _, kind, _, roll in entries if kind == "psychic")
        yield Closure(f"held:{cid}:{entries}", Msg("held_delete" if deleting else "held_return", **params),
                      cid, finish=partial(_delete_held, n, entries), stays=not deleting, questions=keys,
                      readings=readings, announcement=Msg("held_deleted", **params))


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
            # Leaving does not reset the original payment window.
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


def keeper_ruling(kind, audience):
    return kind in ("defence", "swap") and audience in ("keeper", "opener_keeper")


def table_decision(kind, audience, named):
    return (keeper_ruling(kind, audience) or kind == "run.end"
            or (kind in DAMAGE_OFFERS and named is None))


def decision_sheet(kind, audience, named):
    """A roll is evidence. Only a decision that acts on a sheet needs that seat."""
    return None if table_decision(kind, audience, named) else named


def keeps_question(kind, audience, direct, rolled, retiring, *, asked_owner):
    if rolled != retiring or direct == retiring:
        return False
    # An opener-only decision can name the beneficiary instead of the actor.
    if audience == "opener" and asked_owner:
        return False
    return table_decision(kind, audience, direct) or direct is not None


def question(tx, kind, test, key, now, audience):
    # These writers really ask different people. A Keeper ruling can outlive
    # the player's seat, but a private offer or a pair of rollers cannot.
    if kind in ("defence", "swap"):
        return "retain" if keeper_ruling(kind, audience) else "close"
    if kind in ("table", "table.hit", "apply.injury", "magic"):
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


def _forfeit(n, item, tx, actor, why, call):
    forfeit(tx, n, actor, item, why)


def retire(n, tx, item, deleting):
    if item.kind == "contest":
        first, = tx.execute("SELECT first_test_id FROM contests WHERE contest_id=?", (item.record,)).fetchone()
        roll = RollService(tx)._get(first)
        ended = roll and tx.execute("SELECT 1 FROM campaign_records WHERE campaign_id=? AND status='archived'",
                                     (roll.campaign_id,)).fetchone()
        if roll and (ended or roll.investigator_id == n and standing.refusal(tx, standing.roll_campaign(roll), n)):
            # Nobody can answer for this seat. Keep the original post and record
            # the closure on its opening roll, even if the sheet later rejoins.
            item = replace(item, record=first)
            label = Msg("archive_contest", number=roll.shown)
            if roll.investigator_id != n:
                label = Msg("archive_invited", number=roll.shown, name=roll.investigator_name or f"<@{roll.user_id}>")
            return retire_reading(tx, n, item, label,
                                  public=False, finish=partial(_forfeit, n, item))
        return
    if item.kind not in ("push", "luck", "tick", "cost", "talent", "damage"):
        return
    roll = RollService(tx)._get(item.record)
    label = _roll_choice(item.kind, roll)
    return retire_reading(tx, n, item, label, public=not roll.private, finish=partial(_forfeit, n, item))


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
    return Policy(retirement_work=bound_work, retire=partial(retire, n), collection_checked=True,
                  archive_ends_build=True, question=question, keeps_question=keeps_question,
                  reviews=dict(review_old_damage=len(hits)),
                  notes=(Msg("give_old_damage", rolls=", ".join(hits)),) if hits else (),
                  imported_contest_until=imported_contest_until,
                  blockers=tuple(items),
                  follows=PLAYER_ROLLS,
                  retained=(
                      "party.sent", "party.repeat",
                      "rejoin", "keeper.adjust", "keeper.change", "keeper.condition", "campaign.luck", "party.hidden",
                      "damage.post", "damage.target", "damage.armour", "damage.ring", "damage.auto",
                      "damage.hits", "damage.zero", "typed.zero", "npc", "fatal.rule", "wake", "rest",
                      "roll.bout", "roll.casting", "bout", "recovery", "san.talent", "mythos", "san.bout", "loss", "table.mark"),
                  personal=(
                      "draft.pick", "sheet.skill", "sheet.resources", "sheet.characteristics", "sheet.age", "sheet.undo_age",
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
    if inv.is_archived and new is not None:
        return Policy("give_archived")
    if new and at_capacity(tx, new):
        return Policy("give_full")
    if new and name_taken(tx, new, inv.name):
        return Policy("give_name")
    return check(tx, n, old, campaign, now, archiving=new is None)
