"""The Keeper's waiting list ("Waiting on you" in /keeper panel): which stored questions and roll reminders still
wait on a Keeper, in posting order (docs/code/restart.md). The questions themselves live in cocbot/campaigns/questions.py."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime

from cocbot.campaigns.membership import roll_access
from cocbot.campaigns.questions import (
    DAMAGE_OFFERS, KEEPER_AUDIENCES, OPEN_OR_APPLIED, PARTIAL_DAMAGE_HOURS, UNAPPLIED_DAMAGE_HOURS, _same_payment,
    allowed, check_subject,
)
from cocbot.event_kinds import SANITY_MYTHOS
from engine.errors import CharacterError, InvalidState
from engine.table import audience, results, waiting_feed
from engine.text.i18n import stored_time
from engine.storage.channel_links import linked_channel


@dataclass(frozen=True)
class WaitingQuestion:
    kind: str
    name: str | None
    asked_at: datetime | None
    guild_id: str | None
    channel_id: str | None
    message_id: str | None
    roll_id: int | None
    subject: str = ""
    can_reopen: bool = True
    question_id: int | None = None
    private: bool = False
    private_to: str | None = None
    concealed: bool = False
    other_roller: bool = False
    key: str = ""

    @property
    def player_roll(self) -> bool:
        # "either" also covers decisions such as conversion and talent effects.
        return _player_roll(self.kind)


def _player_roll(kind):
    return kind.startswith("con.") or kind in ("int", "party", "week", "develop", "preview")


def _development_due(conn, q, data):
    from cocbot.campaigns import self_help  # Defer play imports in this module to keep the package order.
    from cocbot.rolls.improvement import deferred_ticks, ticks
    cid, iid = q["campaign_id"], q["investigator_id"]
    phase = self_help.phase_event(conn, cid)
    if q["kind"] == "self_help":
        return phase and data.get("phase") in (None, phase) and not self_help.used(conn, cid, iid, phase)
    # An old button uses today's marks, but a mark held for next phase owes no roll yet.
    marks = ticks(conn, iid)
    if marks:
        return len(marks) > len(deferred_ticks(conn, cid, iid, phase))
    return not conn.execute(
        "SELECT 1 FROM questions q JOIN campaign_events e ON e.event_id=? "
        "WHERE q.campaign_id=? AND q.investigator_id=? AND q.kind='develop' "
        "AND q.status='answered' AND utc_epoch(q.ended_at)>=utc_epoch(e.created_at)",
        (phase, cid, iid)).fetchone()


def _horror(conn, q, data):
    """Return the shared encounter only for a ruling that can still be made."""
    from cocbot.campaigns import sanity_bouts, sanity_day, sanity_mythos
    event, name = q["event_id"], q["name"]
    if q["kind"] == "mythos":
        if (sanity_mythos.insanity_refusal(conn, event, name) or sanity_mythos.same_loss_gain(conn, event)
                or conn.execute("SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=?",
                                (SANITY_MYTHOS, event)).fetchone()):
            return None
        event = conn.execute("SELECT ref_id FROM campaign_events WHERE event_id=?", (event,)).fetchone()[0]
    elif sanity_bouts.loss_bout_refusal(conn, q["campaign_id"], q["investigator_id"], event, name, data.get("insanity")):
        return None
    return sanity_day.shock_events(conn, event)[0] if event else q["event_id"]


def _talent_live(conn, q):
    from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
    return conn.execute("SELECT utc_epoch(?) > utc_epoch(strftime('%Y-%m-%dT%H:%M:%fZ','now')) - ?",
                        (q["asked_at"], LUCK_WINDOW_SECONDS)).fetchone()[0]


def _cost_due(conn, q):
    from cocbot.campaigns.hits import dead
    from cocbot.pulp import psychic
    if dead(conn, q["campaign_id"], q["investigator_id"]):
        return False
    try:
        if q["kind"] in ("psychic", "psychic.hit"):
            # A rolled shortfall can still be settled after the initial Pay window.
            psychic.pending_gate(conn, q["user_id"], q["roll_id"])
        else:
            psychic.needs_amount(conn, q["user_id"], q["roll_id"])
    except (CharacterError, psychic.AlreadyPaid):
        return False
    return True


def _keeper_offer(conn, q, data, *, default=True):
    """Some shared posts can still have a player button after the Keeper's part ends."""
    cid, iid = q["campaign_id"], q["investigator_id"]
    if q["kind"] == "talent":
        selection = data.get("selection")
        return not (selection and selection[0]) and _talent_live(conn, q)
    if q["kind"] == "rest":
        from cocbot.campaigns import wounds
        day, _ = wounds.current_day(conn, cid)
        return q["event_id"] == day and not conn.execute(
            "SELECT 1 FROM campaign_events WHERE campaign_id=? AND kind=? AND ref_id=?",
            (cid, wounds.REST_DAY, day)).fetchone()
    if q["kind"] in ("develop", "self_help"):
        return _development_due(conn, q, data)
    if q["kind"] == "int" and q["event_id"]:
        from cocbot.campaigns.sanity_day import int_rolled, shock_events
        # Old saves can still have an open button on the original loss.
        event = q["event_id"]
        return shock_events(conn, event)[1] == event and not int_rolled(conn, cid, iid, event)
    if q["kind"] in ("defence", "swap") and q["roll_id"]:
        from cocbot.combat_attacks import attacker_swapped, defence_of
        if q["kind"] == "swap":
            from cocbot.combat import damage_rolled
            if any(damage_rolled(conn, rid) for rid, in conn.execute(
                    "SELECT roll_id FROM rolls WHERE opposed_of=?", (q["roll_id"],))):
                return False
        # Choosing the attacker can settle the defence on the same post, and vice versa.
        return not attacker_swapped(conn, q["roll_id"]) and not defence_of(conn, q["roll_id"])
    if q["kind"] == "run.verdict" and q["roll_id"]:
        from cocbot.rolls.outcome import outcome
        from cocbot.rolls.service import RollService
        roll = RollService(conn)._get(q["roll_id"])
        return roll is not None and outcome(roll).waiting
    if q["kind"] == "roll.bout" and q["roll_id"]:
        from cocbot.pulp.table_effects import bout_due, bout_done
        from cocbot.rolls.service import RollService
        return bool(bout_due(conn, RollService(conn)._get(q["roll_id"]))) and not bout_done(conn, q["roll_id"])
    if q["kind"] == "run.end" and q["roll_id"]:
        from cocbot.pulp import runs
        run = runs.of_roll(conn, q["roll_id"])
        return run is not None and (run.active or run.end == runs.WAIT)
    if q["kind"] == "con.dying":
        return not data.get("dead")  # Avoid death alone is the player's choice.
    if q["kind"] == "con.wound" and q["event_id"]:
        from cocbot.pulp.con_checks import con_owed
        return con_owed(conn, cid, iid) == q["event_id"]
    if q["kind"] == "tough":
        from cocbot.pulp import tough_guy
        # Before Apply, the player alone can spend Luck. A redraw may also
        # have replaced the payment offered by an older copy.
        about = data["about"]
        hits = tough_guy.target_hits(conn, iid, q["damage_id"], about["hit_of"], about["full"])
        if not hits or not any(tough_guy._standing(conn, hit.event) for hit in hits):
            return False
        if data["action"] == "pay":
            own = tough_guy.own_lines(conn, q["damage_id"], iid, hits)
            if tough_guy.redo_refusal(conn, cid, iid, hits, q["name"], own):
                return False
        return _same_payment(conn, cid, iid, data)
    # The waiting list includes other kinds. Diagnostics distinguish untested from live.
    return default


# Kinds with a possible public target and kinds that must never supply one. A kind alone proves no delivery.
PUBLIC_SOURCES = frozenset("""
    creation.arrange party develop self_help int rest recovery week wake round con.major con.wound con.standard con.hourly con.dying
    san.bout roll.bout roll.casting mythos belief.first bout amnesia table table.mark table.hit typed.zero typed.resist wound injury
    apply.injury tough defence swap fatal.rule run.verdict run.end damage.zero damage.resist
""".split()) | frozenset(DAMAGE_OFFERS)
PRIVATE_SOURCES = frozenset("""
    draft.pick sheet.step sheet.ruleset sheet.method sheet.undo_age sheet.characteristics sheet.skill sheet.resources sheet.finish
    sheet.roll join.offer join rejoin console keeper.adjust keeper.change keeper.condition campaign.leave campaign.remove
    campaign.end campaign.luck spend personal.luck magic personal undo luck push tick roll.effect personal.heal psychic.pay
    therapy.recorded talent psychic.amount psychic psychic.hit tie npc bonus receipt preview conscious san.roll heal
    heal.again fatal.pick therapy therapy.month loss reduce belief belief.luck san.talent san.add confirm
    sheet.age sheet.package party.repeat
""".split())


def _destination(q, snapshot, link):
    """A saved id without a matching delivery receipt may be an old private fallback."""
    delivery = snapshot.get("delivery") or {}
    if delivery.get("channel") != q["channel_id"] or delivery.get("message") != q["message_id"]:
        return None, False, None
    if delivery.get("visibility") == "private":
        return None, True, delivery.get("recipient")
    if (link and q["kind"] in PUBLIC_SOURCES and delivery.get("visibility") == "public"
            and not (snapshot.get("data") or {}).get("private")):
        return q["message_id"], False, None
    return None, False, None


def _damage_waiting(conn, q, damage, reverted):
    """The Apply button alone says nothing about whether a hero took a hit."""
    from cocbot import combat
    if combat.damage_complete(conn, damage):
        return None
    detail = damage.detail
    applied = detail.get("applied_hits") or {}
    blast = detail.get("blast_yards")
    # Withdrawing one target's hit doesn't settle the other targets.
    multiple = bool(blast) or (len(damage.hits) > 1 and not detail.get("barrels"))
    started = bool(applied) or (bool(reverted) and multiple)
    # Target menus can stay open after Apply. They share the attack's deadline and roster.
    post = q
    if q["kind"] != "damage.post":
        post = conn.execute("SELECT asked_at, status, snapshot FROM questions WHERE damage_id=? "
                            "AND kind='damage.post' AND question_id<? ORDER BY question_id DESC LIMIT 1",
                            (damage.id, q["question_id"])).fetchone() or q
    hours = PARTIAL_DAMAGE_HOURS if started else UNAPPLIED_DAMAGE_HOURS
    if not conn.execute("SELECT utc_epoch(?) >= utc_epoch(strftime('%Y-%m-%dT%H:%M:%fZ','now')) - ? * 3600",
                        (post["asked_at"], hours)).fetchone()[0]:
        return None
    if blast:
        if post["status"] == "answered":
            # The damage post saved HP for everyone active when it was asked.
            targets = json.loads(post["snapshot"]).get("amounts")
            if targets is not None and all(iid in applied for iid in targets):
                return None
        if q["kind"] == "damage.ring":
            # A named target needs a distance even before the first share.
            return None if str(q["investigator_id"]) in applied else q["kind"]
        if q["kind"] in ("damage.post", "damage.target"):
            # A blast nobody was caught in is like any shot at a foe: nothing is owed.
            return "blast_shares" if started or detail.get("npc") else None
    if not started and (not detail.get("npc") or (reverted and q["kind"] == "damage.post")):
        return None  # A foe's damage or a withdrawn single-target hit. /rolls still reopens it.
    if q["kind"] not in ("damage.post", "damage.target"):
        return q["kind"]
    return "damage.post" if not started else "hits_left"


def _payments(conn, campaign_id, investigator_id):
    """A player may have paid directly, without a hit post or a Keeper question."""
    from cocbot.pulp.tough_guy import open_payment
    rows = conn.execute(
        "SELECT i.investigator_id, i.name FROM campaign_investigators p "
        "JOIN investigators i ON i.investigator_id=p.investigator_id "
        "JOIN campaigns c ON c.campaign_id=p.campaign_id "
        "JOIN pulp_events e ON e.campaign_id=p.campaign_id AND e.investigator_id=p.investigator_id "
        "WHERE p.campaign_id=? AND p.status='active' AND c.status='active' AND e.kind='talent_spend' "
        "AND (? IS NULL OR p.investigator_id=?) GROUP BY i.investigator_id ORDER BY min(e.event_id)",
        (campaign_id, investigator_id, investigator_id))
    for iid, name in rows:
        payment = open_payment(conn, campaign_id, iid)
        if payment:
            yield iid, WaitingQuestion("payment", name, stored_time(payment.created_at),
                                       None, None, None, None, str(payment.left),
                                       key=f"pay:{iid}:{payment.event}")


def roll_reminders(conn, campaign_id, investigator_id, keeper, *, held=False):
    """These reminders live on the roll itself, without a separate question."""
    from cocbot.campaigns.sanity_loss import WINDOW_SECONDS, can_enter, failed_reminder, latest_reverted_loss_event
    from cocbot.rolls.opposed import can_answer
    from cocbot.rolls.outcome import outcome
    from cocbot.rolls.service import RollService
    rolls = RollService(conn)
    rows = conn.execute(
        "SELECT r.roll_id FROM rolls r JOIN campaigns c ON c.campaign_id=r.campaign_id "
        "JOIN tests t ON t.test_id=r.roll_id AND NOT (t.character_id IS NULL AND t.was_character) "
        "WHERE c.status='active' AND r.campaign_id=? AND (? IS NULL OR r.investigator_id=?) "
        "AND utc_epoch(r.created_at)>=utc_epoch(strftime('%Y-%m-%dT%H:%M:%fZ','now'))-? "
        "AND utc_epoch(r.created_at)<=utc_epoch(strftime('%Y-%m-%dT%H:%M:%fZ','now')) "
        "AND (r.opposed_of=r.roll_id OR r.attempt='pushed' OR (r.subject_kind='characteristic' AND r.subject_key='SAN')) "
        "ORDER BY r.roll_id", (campaign_id, investigator_id, investigator_id, WINDOW_SECONDS))
    for row in rows:
        roll = rolls._get(row[0])
        if not roll or (held and (roll.subject_key != "SAN" or roll.opposed_of)):
            continue
        # Departure and retirement previews still need to name held work while away.
        if not held and roll.investigator_id and not waiting_feed.present(conn, campaign_id, roll.investigator_id):
            continue
        access = roll_access(conn, campaign_id, roll.id, roll.user_id, keeper, roll.visibility)
        if access is None:
            continue
        concealed = access == "private"
        if roll.opposed_of:
            if not roll.channel_id or not can_answer(rolls, roll, keeper):
                continue
            kind, reopen = "opposed", True
        elif outcome(roll).passed:
            if roll.subject_key != "SAN" or not can_enter(conn, keeper, roll.id, held=held):
                continue
            kind, reopen = "loss", True
        else:
            failed = failed_reminder(conn, keeper, roll, held=held)
            if failed is None:
                continue        # its loss was reverted and can no longer be entered again
            kind, reopen = failed
        guild, channel, message = roll.guild_id, roll.channel_id, None
        if kind == "push_failed" and not roll.private:
            row = conn.execute("SELECT question_id FROM questions WHERE kind='roll.casting' AND roll_id=? "
                               "AND campaign_id=? AND channel_id=? AND status='open'",
                               (roll.id, campaign_id, channel)).fetchone()
            if row:
                from cocbot.campaigns import questions
                q = questions.get(conn, row[0])
                link = linked_channel(conn, channel, roll.thread_parent)
                if link and link[0] == campaign_id and questions.allowed(conn, q, keeper, channel):
                    message = _destination(q, q["snapshot"], link)[0]
                    reopen = True
        if roll.private and not concealed:
            address = results.reveal_address(conn, roll.id)
            if address:
                dest, post, parent = address
                if parent is None and dest == channel:
                    parent = roll.thread_parent  # Older addresses only have the roll's thread context.
                link = linked_channel(conn, dest, parent)
                if link and link[0] == int(campaign_id):
                    guild, channel, message = link[2], dest, post
        key = f"roll:{roll.id}:{kind}"
        if kind in ("loss", "loss.reverted"):
            event = latest_reverted_loss_event(conn, roll.id)
            if event is not None:
                key += f":{event}"
        yield roll, WaitingQuestion(kind, roll.investigator_name, stored_time(roll.created_at),
                              guild, channel, message, roll.id, can_reopen=reopen, concealed=concealed,
                              other_roller=concealed and roll.user_id != str(keeper), key=key)


def keeper_waiting(conn, campaign_id, investigator_id=None, *, keeper, departing=False) -> list[WaitingQuestion]:
    """Private Console items in posting order. Never rebuild a view here."""
    from cocbot.campaigns.sanity_loss import can_enter
    from cocbot.handover import decision_sheet
    if not audience.is_gm(conn, campaign_id, keeper):
        return []
    rows = conn.execute(
        "SELECT q.*, src.visibility, src.roller, src.campaign_id AS roll_campaign, "
        "coalesce(i.name,json_extract(v.record,'$.investigator_name')) AS name, "
        "json_extract(v.record,'$.guild_id') AS guild_id, t.test_id AS stored_roll, "
        "src.character_id AS opener, src.was_character "
        "FROM questions q LEFT JOIN tests src ON src.test_id=q.roll_id "
        # Only the original channel can supply a local roll shortcut and the historical subject fallback.
        "LEFT JOIN tests t ON t.test_id=src.test_id AND t.local_channel=0 AND t.channel=q.channel_id "
        "LEFT JOIN test_versions v ON v.test_id=t.test_id AND v.version=1 "
        "LEFT JOIN characters i ON i.character_id=coalesce(q.investigator_id,t.character_id) "
        # A shared confirmation's stored terms (kind confirm, engine/table/prompts.py) wait on the person asked
        # alone: never on the Keeper's list, whatever audience a later version gives them.
        f"WHERE q.campaign_id=? AND q.kind!='confirm' AND {OPEN_OR_APPLIED} AND (q.audience IN (?,?,?) "
        "OR (q.kind IN ('psychic.pay','psychic.amount','psychic','psychic.hit') "
        "AND json_extract(v.record,'$.luck_scope')='campaign')) "
        "AND (? IS NULL OR coalesce(q.investigator_id,t.character_id)=?) "
        "ORDER BY utc_epoch(q.asked_at) NULLS LAST, q.question_id",
        (campaign_id, *KEEPER_AUDIENCES, investigator_id, investigator_id))
    items = [item for _, item in roll_reminders(conn, campaign_id, investigator_id, keeper)]
    losses = {item.roll_id for item in items if item.kind in ("loss", "involuntary", "loss.reverted") and item.can_reopen}
    payments = dict(_payments(conn, campaign_id, investigator_id))
    links = {}
    repeats = set()
    run_items = {}
    latest = {}
    for q in rows:
        if q["roll_id"] is not None and q["roll_campaign"] != campaign_id:
            continue
        concealed = False
        if q["roll_id"] is not None:
            access = roll_access(conn, campaign_id, q["roll_id"], q["roller"], keeper, q["visibility"])
            concealed = access == "private"
            # An opener's psychic cost is a reminder for Keepers only on a public roll.
            if access is None or (concealed and q["audience"] not in KEEPER_AUDIENCES):
                continue
        if q["audience"] in KEEPER_AUDIENCES and not allowed(conn, q, keeper, q["channel_id"]):
            continue
        if q["kind"] == "rejoin":
            continue  # Only the reissued question awaits an answer.
        if q["kind"] == "roll.casting":
            continue  # Optional draw on the failed push, already covered by its consequence reminder.
        snapshot = json.loads(q["snapshot"])
        try:
            check_subject(conn, dict(q, snapshot=snapshot))
        except InvalidState:
            continue
        sheet = decision_sheet(q["kind"], q["audience"], q["investigator_id"])
        if departing and sheet != investigator_id:
            continue
        if sheet and not waiting_feed.present(conn, campaign_id, sheet):
            continue
        place = (q["channel_id"], snapshot.get("thread", {}).get(q["channel_id"]))
        if place not in links:
            link = linked_channel(conn, *place)
            links[place] = link if link and link[0] == int(campaign_id) else None
        link = links[place]
        if q["kind"] == "party" and (not link or not q["message_id"]):
            continue  # A lost response can leave a usable button but no confirmed delivery.
        if not link and q["audience"] not in KEEPER_AUDIENCES:
            continue
        data = snapshot.get("data") or {}
        if q["kind"] == "san.talent" or (q["kind"] == "table" and data.get("action") == "pick"):
            continue
        if not _keeper_offer(conn, q, data):
            continue
        kind = q["kind"]
        if kind == "int" and q["event_id"]:
            key = (kind, q["event_id"])
            if key in repeats:
                continue
            repeats.add(key)
        if kind in ("mythos", "san.bout"):
            loss = _horror(conn, q, data)
            if not loss or (kind, loss) in repeats:
                continue
            repeats.add((kind, loss))
        if kind == "rest":
            if (kind, q["investigator_id"]) in repeats:
                continue
            repeats.add((kind, q["investigator_id"]))
        if kind.startswith("psychic"):
            rid = q["stored_roll"]
            source = q["roll_id"]
            cost = f"psychic:{rid}" if rid else f"q{q['question_id']}"
            group = ("psychic", source or cost)
            if group in repeats or not _cost_due(conn, q):
                continue
            repeats.add(group)
            items.append(WaitingQuestion("psychic", q["name"], stored_time(q["asked_at"]),
                                         None, q["channel_id"], None, rid, can_reopen=False, key=cost))
            continue
        if kind == "loss" or (kind == "bout" and "loss" in data):
            if kind == "loss" and q["roll_id"] in losses:
                continue
            if not can_enter(conn, keeper, q["roll_id"], decision=q["question_id"]):
                continue
            losses.add(q["roll_id"])
        occurrence = ""
        if kind in DAMAGE_OFFERS:
            from cocbot import combat
            damage = combat.damage_by_id(conn, q["damage_id"])
            if not damage or damage.campaign_id != q["campaign_id"]:
                continue
            damage, reverted = combat.standing_damage(conn, damage)
            # A History reversal can revive the same hit on the same answered post.
            if reverted:
                reversal = max((row[0] for event in reverted for row in conn.execute(
                    "SELECT reverted_by_event_id FROM campaign_events WHERE event_id=? AND reverted_by_event_id IS NOT NULL",
                    (event,))), default=max(reverted))
                occurrence = f"claim:{q['question_id']}:{reversal}"
            kind = _damage_waiting(conn, q, damage, reverted)
            if not kind:
                continue
        if q["damage_id"] and kind in ("damage.post", "blast_shares", "hits_left", "damage.ring", "tough"):
            # Target menus and repeated redraws of Apply refer to the same outstanding damage.
            key = (q["damage_id"], kind, q["investigator_id"], q["channel_id"])
            if key in repeats:
                continue
            repeats.add(key)
        subject = data["readout"]["label"] if kind == "party" else ""
        if kind == "tough" and data["action"] == "apply":
            if payments.pop(q["investigator_id"], None) is None:
                continue  # one payment can cover several hits
            kind, subject = "payment", str(data["left"])
        reopen = not (q["opener"] or q["was_character"]) or waiting_feed.present(conn, campaign_id, q["opener"])
        if q["stored_roll"] and kind in ("bonus", "npc"):
            from cocbot.campaigns.standing import may_roll_damage
            from cocbot.combat_damage import damage_choices
            from cocbot.rolls.service import RollService
            roll = RollService(conn)._get(q["stored_roll"])
            reopen = reopen and may_roll_damage(conn, roll, keeper) and (
                kind != "npc" or bool(damage_choices(conn, roll, opposed=True)))
        post, private, recipient = _destination(q, snapshot, link)
        item = WaitingQuestion(kind, q["name"], stored_time(q["asked_at"]),
                               (link and link[2]) or q["guild_id"], q["channel_id"], None if concealed else post,
                               q["stored_roll"], subject, reopen, q["question_id"], private=private,
                               private_to=recipient, concealed=concealed,
                               other_roller=concealed and q["roller"] != str(keeper), key=occurrence)
        if kind in ("run.verdict", "run.end"):
            # A later roll or reveal can supply the first usable public link for the same decision.
            key = (kind, data["run"] if kind == "run.end" else q["roll_id"])
            if key in run_items:
                index = run_items[key]
                if item.message_id and not items[index].message_id:
                    items[index] = item
                continue
            run_items[key] = len(items)
        if kind == "recovery" and (data.get("mark") or {}).get("id"):
            # Earlier saves may have two prompts for one mark.
            latest[kind, data["mark"]["id"]] = item
        elif kind in ("develop", "self_help", "wake"):
            latest[kind, q["investigator_id"]] = item  # Eligible rows arrive oldest first.
        else:
            items.append(item)
    items.extend(latest.values())
    items.extend(payments.values())
    # A roll precedes the questions it generated, even at the same millisecond.
    # All five clocks have the same duration. Keep a pushed failure immediately
    # ahead of its follow-ups even if a question was posted later.
    clocks = {"loss", "involuntary", "loss.reverted", "opposed", "talent"}
    newest = {}
    for item in items:
        if item.roll_id and item.asked_at:
            newest[item.roll_id] = max(item.asked_at.timestamp(), newest.get(item.roll_id, 0))

    def priority(item):
        stamp = item.asked_at.timestamp() if item.asked_at else 0
        if item.kind in clocks:
            return 0, stamp, item.question_id or 0
        if item.kind == "push_failed":
            return 1, -newest.get(item.roll_id, stamp), float("-inf")
        return 1, -stamp, -(item.question_id or 0)

    items.sort(key=priority)
    return items
