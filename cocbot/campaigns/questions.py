"""An open question is an offer, never authority to change its subject."""
from __future__ import annotations

import json
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime

from cocbot.campaigns import standing
from cocbot.campaigns.membership import Membership
from cocbot.db import question_records as records
from cocbot.db.question_records import StaleAnswer, expire, finish, withdraw_forms
from cocbot.event_kinds import SANITY_MYTHOS
from engine.errors import CharacterError, InvalidState
from engine.text.i18n import Msg, stored_time
from engine.storage.one_tx import one_tx
from engine.table import audience
from engine.text import refusals
from engine.storage.channel_links import linked_channel, thread_parent


# A question's stored audience (frozen names) in the engine's vocabulary. opener is the person it was asked of.
AUDIENCES = {"opener": audience.ACTOR, "opener_keeper": audience.ACTOR_IF_GM, "keeper": audience.GM,
             "either": audience.ACTOR_OR_GM, "member": audience.MEMBER, "rollers": audience.SIDES}
# Unlike opener_keeper, these do not bind the decision to the person who opened it.
KEEPER_AUDIENCES = ("keeper", "either", "member")
DAMAGE_OFFERS = ("damage.post", "damage.target", "damage.armour", "damage.ring", "damage.auto", "damage.hits")
UNAPPLIED_DAMAGE_HOURS = 2
PARTIAL_DAMAGE_HOURS = 24

# An application can be reverted in History after the post was closed.
# Both readers check remaining claims before offering Apply again.
OPEN_OR_APPLIED = "(q.status='open' OR (q.kind='damage.post' AND q.status='answered' AND q.answer='applied'))"


def absolute_values(raw, shown):
    """Only unsigned entries replace a displayed value. Signs survive clamping."""
    from cocbot.campaigns.quick_adjust import _relative
    return {k: value for k, value in shown.items() if (raw.get(k) or "").strip() and not _relative(raw[k])}


def ask(conn, kind, snapshot, audience, *, user=None, campaign=None, investigator=None,
        roll=None, damage=None, event=None, condition=None, bout=None, channel=None, message=None):
    if damage is not None and roll is None:
        row = conn.execute("SELECT roll_id FROM combat_damage WHERE damage_id=?", (damage,)).fetchone()
        if row:
            roll = row[0]
    if roll is not None and channel is None:
        row = conn.execute("SELECT channel_id FROM rolls WHERE roll_id=?", (roll,)).fetchone()
        if row:
            channel = row[0]
    if parent := thread_parent(channel):
        # Delivery can move an offer to a different channel. Bind the parent to this ID only.
        snapshot["thread"] = {str(channel): parent}
    if kind == "sheet.roll":
        # A redraw of the very same offer shares its answer, including after restart.
        existing = conn.execute(
            "SELECT question_id FROM questions WHERE status='open' AND kind=? AND user_id=? "
            "AND investigator_id=? AND channel_id IS ? AND snapshot=? ORDER BY asked_at,question_id LIMIT 1",
            (kind, str(user), investigator, str(channel) if channel is not None else None,
             json.dumps(snapshot, ensure_ascii=False))).fetchone()
        if existing:
            return existing[0]
    cid, iid = campaign, investigator
    # Balances for amounts are context for the post, never write preconditions.
    fields = snapshot.get("amounts")
    if isinstance(fields, tuple) and cid:
        svc = Membership(conn)
        values = {}
        for r in conn.execute("SELECT investigator_id FROM campaign_investigators WHERE campaign_id=? "
                              "AND status='active' AND (? IS NULL OR investigator_id=?) ORDER BY user_id", (cid, iid, iid)):
            inv = svc._view(svc._participant(cid, r[0]))
            values[str(inv.id)] = {k: getattr(inv, k) for k in fields}
        snapshot["amounts"] = values.get(str(iid), {}) if iid else values
    if kind in ("campaign.leave", "campaign.remove", "campaign.end", "campaign.luck"):
        snapshot["roster"] = roster(conn, campaign, snapshot["data"].get("target"))
    return records.ask(conn, kind, snapshot, audience, user, campaign, investigator, roll,
                       damage, event, condition, bout, channel, message)


def roster(conn, cid, target):
    rows = conn.execute("SELECT investigator_id,user_id,joined_at FROM campaign_investigators "
                        "WHERE campaign_id=? AND status='active' AND (? IS NULL OR user_id=?) "
                        "ORDER BY investigator_id", (cid, target, target))
    snapshot = [list(r) for r in rows]
    if target is not None:
        svc = Membership(conn)
        member = svc._member(cid, target)
        if member and member.status == "requested":
            revision = svc.membership_revision(cid, target, request=True)
            if revision is not None:
                snapshot.append(["request", revision])
        revision = svc.membership_revision(cid, target)
        if revision is not None:
            snapshot.append(["membership", revision])
    return snapshot


def get(conn, key):
    row = conn.execute("SELECT * FROM questions WHERE question_id=?", (key,)).fetchone()
    return dict(row, snapshot=json.loads(row["snapshot"])) if row else None


def party_group(conn, q):
    group = q["snapshot"]["data"]["group"] or q["question_id"]
    return [dict(r, snapshot=json.loads(r["snapshot"])) for r in conn.execute(
        "SELECT * FROM questions WHERE kind='party' AND campaign_id=? "
        "AND (question_id=? OR json_extract(snapshot,'$.data.group')=?) ORDER BY question_id",
        (q["campaign_id"], group, group))]


def rule_of(q):
    # Any other stored name was read as opener before the shared check, and still is.
    return AUDIENCES.get(q["audience"], audience.ACTOR)


def _about(q):
    # rollers never required a seat: its old rule was only "one of the two stored users".
    rollers = q["audience"] == "rollers"
    people = tuple((q["snapshot"].get("data") or {}).get("users") or ()) if rollers else ()
    return audience.About(channel=q["channel_id"], campaign=q["campaign_id"], actor=q["user_id"], people=people,
                          in_play=not rollers)


def refusal(conn, q, actor, channel):
    """None when ``actor`` may answer ``q`` from ``channel``, else the typed reason (engine/table/audience.py)."""
    return audience.refusal(conn, rule_of(q), _about(q), actor, channel=channel)


def allowed(conn, q, actor, channel):
    return bool(q) and refusal(conn, q, actor, channel) is None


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

    @property
    def player_roll(self) -> bool:
        # "either" also covers decisions such as conversion and talent effects.
        return _player_roll(self.kind)


def _player_roll(kind):
    return kind.startswith("con.") or kind in ("int", "party", "week", "develop", "preview")


def _development_due(conn, q, data):
    from cocbot.campaigns import self_help  # Defer play imports in this module to keep the package order.
    from cocbot.rolls.improvement import ticks
    cid, iid = q["campaign_id"], q["investigator_id"]
    phase = self_help.phase_event(conn, cid)
    if q["kind"] == "self_help":
        return phase and data.get("phase") in (None, phase) and not self_help.used(conn, cid, iid, phase)
    # Any open improvement button rolls the current ticks, even a previous phase's copy.
    if ticks(conn, iid):
        return True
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
    if dead(conn, q["campaign_id"], q["subject_id"]):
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


def _same_payment(conn, cid, iid, shown):
    from cocbot.pulp import tough_guy
    payment = tough_guy.payment(conn, cid, iid)
    return (payment.event if payment else 0, payment.left if payment else 0) == (shown["payment"], shown["left"])


def _post_id(q, data):
    """An ephemeral reply can carry a message id but has no channel permalink."""
    if data.get("private"):
        return None
    if q["kind"] == "bout":
        public = ("spend" in data or "belief" in data and not data.get("news")
                  or "typed" in data and not (data.get("origin") or {}).get("keeper"))
        if not public:
            return None
    return q["message_id"]


def _damage_waiting(conn, q):
    """The Apply button alone says nothing about whether a hero took a hit."""
    from cocbot import combat
    damage = combat.damage_by_id(conn, q["damage_id"])
    if not damage or damage.campaign_id != q["campaign_id"]:
        return None
    damage, reverted = combat.standing_damage(conn, damage)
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
                                       None, None, None, None, str(payment.left))


def _roll_reminders(conn, campaign_id, investigator_id, keeper):
    """These reminders live on the roll itself, without a separate question."""
    from cocbot.campaigns.sanity_loss import can_enter
    from cocbot.rolls.opposed import can_answer
    from cocbot.rolls.outcome import outcome
    from cocbot.rolls.service import RollService
    rolls = RollService(conn)
    rows = conn.execute(
        "SELECT r.roll_id FROM rolls r JOIN campaigns c ON c.campaign_id=r.campaign_id "
        "WHERE c.status='active' AND r.campaign_id=? AND (? IS NULL OR r.investigator_id=?) "
        "AND utc_epoch(r.created_at)>=utc_epoch(strftime('%Y-%m-%dT%H:%M:%fZ','now','-30 minutes')) "
        "AND utc_epoch(r.created_at)<=utc_epoch(strftime('%Y-%m-%dT%H:%M:%fZ','now')) "
        "AND (r.opposed_of=r.roll_id OR r.attempt='pushed' OR (r.subject_kind='characteristic' AND r.subject_key='SAN')) "
        "ORDER BY r.roll_id", (campaign_id, investigator_id, investigator_id))
    for row in rows:
        roll = rolls._get(row[0])
        if roll is None or (roll.private and roll.user_id != str(keeper)):
            continue
        if roll.opposed_of:
            if not roll.channel_id or not can_answer(rolls, roll, keeper):
                continue
            kind = "opposed"
        elif outcome(roll).passed:
            if roll.subject_key != "SAN" or not can_enter(conn, keeper, roll.id):
                continue
            kind = "loss"
        else:
            kind = "push_failed" if roll.attempt == "pushed" else "involuntary"
        reopen = kind in ("loss", "opposed") or (kind == "involuntary" and can_enter(conn, keeper, roll.id))
        yield WaitingQuestion(kind, roll.investigator_name, stored_time(roll.created_at),
                              roll.guild_id, roll.channel_id, None, roll.id, can_reopen=reopen)


def keeper_waiting(conn, campaign_id, investigator_id=None, *, keeper=None) -> list[WaitingQuestion]:
    """Private Console items in posting order. Never rebuild a view here."""
    from cocbot.campaigns.sanity_loss import can_enter
    rows = conn.execute(
        "SELECT q.*, coalesce(i.name,json_extract(v.record,'$.investigator_name')) AS name, "
        "json_extract(v.record,'$.guild_id') AS guild_id, t.test_id AS stored_roll, "
        "coalesce(q.investigator_id,t.character_id) AS subject_id "
        "FROM questions q LEFT JOIN tests t ON t.test_id=q.roll_id AND t.local_channel=0 AND t.channel=q.channel_id "
        "LEFT JOIN test_versions v ON v.test_id=t.test_id AND v.version=1 "
        "LEFT JOIN characters i ON i.character_id=coalesce(q.investigator_id,t.character_id) "
        f"WHERE q.campaign_id=? AND {OPEN_OR_APPLIED} AND (q.audience IN (?,?,?) "
        "OR (q.kind IN ('psychic.pay','psychic.amount','psychic','psychic.hit') "
        "AND json_extract(v.record,'$.luck_scope')='campaign' AND t.visibility='public')) "
        "AND (? IS NULL OR coalesce(q.investigator_id,t.character_id)=?) "
        "ORDER BY utc_epoch(q.asked_at) NULLS LAST, q.question_id",
        (campaign_id, *KEEPER_AUDIENCES, investigator_id, investigator_id))
    items = list(_roll_reminders(conn, campaign_id, investigator_id, keeper))
    losses = {item.roll_id for item in items if item.kind in ("loss", "involuntary") and item.can_reopen}
    payments = dict(_payments(conn, campaign_id, investigator_id))
    links = {}
    repeats = set()
    latest = {}
    for q in rows:
        if q["kind"] == "rejoin":
            continue  # Only the reissued question awaits an answer.
        try:
            check_subject(conn, q)
        except InvalidState:
            continue
        if (_player_roll(q["kind"]) or q["kind"] in ("mythos", "san.bout", "self_help", "talent", "damage.ring")
                or q["kind"].startswith("psychic")) and standing.refusal(conn, campaign_id, q["subject_id"]):
            continue
        snapshot = json.loads(q["snapshot"])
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
            if ("psychic", rid) in repeats or not _cost_due(conn, q):
                continue
            repeats.add(("psychic", rid))
            items.append(WaitingQuestion("psychic", q["name"], stored_time(q["asked_at"]),
                                         None, q["channel_id"], None, rid, can_reopen=False))
            continue
        if kind in ("run.verdict", "run.end"):
            key = (kind, data["run"] if kind == "run.end" else q["roll_id"])
            if key in repeats:
                continue
            repeats.add(key)
        if kind == "loss" or (kind == "bout" and "loss" in data):
            if kind == "loss" and q["roll_id"] in losses:
                continue
            if not can_enter(conn, keeper, q["roll_id"], decision=q["question_id"]):
                continue
            losses.add(q["roll_id"])
        if kind in DAMAGE_OFFERS:
            kind = _damage_waiting(conn, q)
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
        reopen = True
        # Ending a fight and choosing a damage target still work after the roller leaves.
        needs_roller = kind != "run.end" and not (q["kind"] in DAMAGE_OFFERS and not q["investigator_id"])
        if q["stored_roll"] and q["subject_id"] and needs_roller:
            participant = Membership(conn)._participant(campaign_id, q["subject_id"])
            reopen = bool(participant and participant.status == "active")
        if q["stored_roll"] and kind in ("bonus", "npc"):
            from cocbot.campaigns.standing import may_roll_damage
            from cocbot.combat_damage import damage_choices
            from cocbot.rolls.service import RollService
            roll = RollService(conn)._get(q["stored_roll"])
            reopen = reopen and may_roll_damage(conn, roll, keeper) and (
                kind != "npc" or bool(damage_choices(conn, roll, opposed=True)))
        item = WaitingQuestion(kind, q["name"], stored_time(q["asked_at"]),
                               (link and link[2]) or q["guild_id"], q["channel_id"], _post_id(q, data),
                               q["stored_roll"], subject, reopen)
        if kind in ("develop", "self_help", "wake"):
            latest[kind, q["investigator_id"]] = item  # Eligible rows arrive oldest first.
        else:
            items.append(item)
    items.extend(latest.values())
    items.extend(payments.values())
    # A roll precedes the questions it generated, even at the same millisecond.
    items.sort(key=lambda item: (item.asked_at is None, item.asked_at))
    return items


def revise(conn, key, **fields):
    """Change the displayed options of a live question without opening a second decision."""
    with one_tx(conn) as tx:
        current = get(tx, key)
        if not current or current["status"] != "open":
            raise InvalidState(Msg("nb_used"))
        current["snapshot"]["data"].update(fields)
        records.revise(tx, key, current["snapshot"])


def receipt(conn, key, actor):
    row = get(conn, key)
    if row and row["status"] == "answered" and row["answered_by"] == str(actor):
        return row["answer"]


def changed_injury(conn, q):
    """Projected hits have no injury yet. Only guard an existing zero-HP ruling."""
    if q["kind"] not in ("personal", "undo", "typed.zero", "damage.zero", "table.hit"):
        return None
    if q["kind"] != "undo" and (q["snapshot"].get("premises") or {}).get("hp") != 0:
        return None
    from cocbot.campaigns.hits import zero_stamp
    data = q["snapshot"]["data"]
    if data.get("stamp", data.get("seen")) != zero_stamp(conn, q["campaign_id"], q["investigator_id"]):
        if q["kind"] == "undo":
            return Msg("fxcb_undo_changed")
        return Msg("fxcb_personal_changed" if q["kind"] == "personal" else "con1c_zero")


def check_subject(conn, q):
    """Cheap checks shared by recovery and the final answer."""
    if q["campaign_id"] is not None:
        row = conn.execute("SELECT status FROM campaigns WHERE campaign_id=?", (q["campaign_id"],)).fetchone()
        if not row or row[0] != "active":
            raise InvalidState(Msg("not_in_campaign"))
    if q["kind"] == "rejoin":
        from cocbot.campaigns.rejoin import validate
        validate(conn, q)
    if q["bout_id"] is not None:
        from cocbot.campaigns.sanity_bouts import open_bout
        current = open_bout(conn, q["campaign_id"], q["investigator_id"])
        if not current or current[0] != q["bout_id"]:
            raise InvalidState(Msg("con1c_bout"))
    if q["condition_id"] is not None:
        if not conn.execute("SELECT 1 FROM campaign_conditions WHERE condition_id=? AND campaign_id=? "
                            "AND investigator_id=? AND removed_at IS NULL",
                            (q["condition_id"], q["campaign_id"], q["investigator_id"])).fetchone():
            raise InvalidState(Msg("fx18z_old_wound"))
    if q["event_id"] is not None:
        if not conn.execute("SELECT 1 FROM campaign_events WHERE event_id=? AND campaign_id=? "
                            "AND reverted_by_event_id IS NULL", (q["event_id"], q["campaign_id"])).fetchone():
            raise InvalidState(Msg("con1c_event"))


def check(conn, q, selected=None, *, answer=None):
    if q["kind"] in ("psychic", "psychic.hit") and q["status"] == "stale":
        from cocbot.pulp.psychic import CLOSED, stored
        p = stored(conn, q["roll_id"])
        if p and p.con == CLOSED:
            raise InvalidState(Msg("fxca_cost_closed", cost=p.cost, name=p.investigator_name))
    check_subject(conn, q)
    if "roster" in q["snapshot"]:
        current = roster(conn, q["campaign_id"], q["snapshot"]["data"].get("target"))
        if current != q["snapshot"]["roster"]:
            raise InvalidState(Msg("con1c_roster"))
    if q["kind"] == "console" and (q["snapshot"]["data"] or {}).get("deny"):
        data = q["snapshot"]["data"]
        svc = Membership(conn)
        member = svc._member(q["campaign_id"], data["deny"])
        if (not member or member.status != "requested" or
                svc.membership_revision(q["campaign_id"], data["deny"], request=True) != data.get("request_event")):
            raise InvalidState(Msg("un_request_changed"))
    if q["kind"] == "tough" and not _same_payment(conn, q["campaign_id"], q["investigator_id"], q["snapshot"]["data"]):
        raise InvalidState(Msg("b15t_receipt_used"))
    if q["roll_id"] is not None:
        from cocbot.rolls.service import RollService
        rolls = RollService(conn)
        roll = rolls._get(q["roll_id"])
        if not roll:
            raise InvalidState(Msg("roll_changed"))
        if q["kind"] == "tie":
            shown = q["snapshot"]["data"]
            side = rolls._get(shown["side"])
            if not side or side.state_version != shown["version"]:
                raise InvalidState(Msg("roll_changed"))
            luck = rolls._current_luck(side)
            if luck is not None and luck < side.effective - 1:
                raise InvalidState(Msg("luck_not_enough"))
        if q["kind"] == "luck":
            status = rolls.luck_status(q["user_id"], roll.id)
            if status.reason:
                raise InvalidState(Msg(status.reason))
        if q["kind"] in ("luck", "push", "tick", "personal.heal") and roll.state_version != q["snapshot"]["data"]["version"]:
            raise InvalidState(Msg("roll_changed"))
    snapshot = q["snapshot"]
    sets = dict(snapshot.get("sets") or {})
    if q["kind"] == "bout" and answer == "still":
        sets.pop("san", None)
    premises = dict(snapshot.get("premises") or {})
    cid, iid = q["campaign_id"], q["investigator_id"]
    reducible = premises.pop("reducible", None)
    if iid is None and selected is not None and str(selected) in (snapshot.get("amounts") or {}):
        iid = selected
    if iid is not None and (snapshot.get("premises") or sets or snapshot.get("amounts") or q["kind"] == "undo"):
        from cocbot.campaigns.quick_adjust import check_resources
        from cocbot.characters.service import InvestigatorService
        if cid:
            svc = Membership(conn)
            p = svc._participant(cid, iid)
            if not p or p.status != "active":
                if q["kind"] == "bout" and (snapshot["data"] or {}).get("typed"):
                    raise InvalidState(Msg("fx14l_bout_moved", name=snapshot["data"]["name"]))
                raise InvalidState(Msg("not_in_campaign"))
            inv = svc._view(p)
        else:
            inv = InvestigatorService(conn).get(q["user_id"], iid, include_archived=False)
        if problem := changed_injury(conn, q):
            raise InvalidState(problem)
        check_resources(inv, premises)
        check_resources(inv, sets)
    if reducible is not None:
        from cocbot.campaigns.belief import _can_reduce
        if not _can_reduce(conn, reducible, iid):
            raise InvalidState(Msg("con1c_reduction_closed"))


def shown_name(conn, q):
    """The character of the person the question was asked of, as a public post of it shows them: the roll's hero
    where they rolled it, else the question's investigator where it is theirs (a damage question's roll is the
    attacker's, a treatment's investigator is the patient). None for a roll that is hidden or concealed (or gone),
    whose post names no one, or when neither is theirs."""
    if q["roll_id"] is not None:
        seen = conn.execute("SELECT visibility, investigator_name, user_id FROM rolls WHERE roll_id=?",
                            (q["roll_id"],)).fetchone()
        if seen is None or seen[0] != "public":
            return None
        if str(seen[2]) == str(q["user_id"]):
            return seen[1]
    if q["investigator_id"] is None:
        return None
    row = conn.execute("SELECT name, owner_user_id FROM investigators WHERE investigator_id=?",
                       (q["investigator_id"],)).fetchone()
    return row[0] if row and str(row[1]) == str(q["user_id"]) else None


@contextmanager
def answering(conn, key, actor, channel, answer, *, withdrawn=False, validate=None, selected=None,
              defer_stale=False, public=None):
    """Keep game-specific refusal precedence, including on copies of a closed control. ``public``: the press was on
    a message everyone sees (True), on a private one (False), or not known (None); a refusal of the press names the
    investigator only on a public one, and says only who can use such a control on a private one."""
    def closed(tx, q):
        if q and q["kind"] == "push" and q["status"] == "answered" and allowed(tx, q, actor, channel):
            from cocbot.rolls.service import RollService
            roll = RollService(tx)._get(q["roll_id"])
            if roll and roll.pushed_by:
                raise InvalidState(Msg("push_already", id=roll.pushed_by))
        if q and q["status"] == "stale" and q["answer"] == "campaign.end" and q["channel_id"] == str(channel):
            raise InvalidState(Msg("fxcc_ended"))
        if q and q["status"] == "stale" and allowed(tx, q, actor, channel):
            if q["answer"] == "rejoin":
                raise InvalidState(Msg("rejoin_closed"))
            if q["kind"] == "rejoin" and q["answer"] == "expired":
                raise InvalidState(Msg("rejoin_expired"))
            # Explain a still-invalid premise on another copy without reopening the row.
            check(tx, q, selected, answer=answer)
        if q and q["status"] == "withdrawn" and q["kind"].startswith(("keeper.", "sheet.")):
            raise InvalidState(Msg("fxc_form_replaced"))
        return InvalidState(Msg("nb_used"))

    def after(tx, q, result):
        kind = q["kind"]
        if (kind in ("keeper.adjust", "keeper.change", "keeper.condition")
                or result != "unchanged" and kind in ("sheet.characteristics", "sheet.skill", "sheet.resources")):
            withdraw_forms(tx, kind, q["user_id"], q["investigator_id"], key)
        if kind in ("sheet.finish", "sheet.roll") or kind == "sheet.step" and answer in ("finish", "roll"):
            withdraw_forms(tx, "sheet.roll", q["user_id"], q["investigator_id"])

    with records.answering(conn, key, actor, answer, read=get, closed=closed, after=after,
                           withdrawn=withdrawn, defer_stale=defer_stale) as (tx, q):
        if q["channel_id"] != (str(channel) if channel is not None else None):
            if q["kind"] == "develop":
                raise InvalidState(Msg("b3_dev_unlinked"))
            raise InvalidState(Msg("screen_channel"))
        if why := refusal(tx, q, actor, channel):
            raise InvalidState(refusals.message(why, rule_of(q), name=shown_name(tx, q) if public else None,
                                                private=public is False))
        try:
            if not withdrawn:
                check(tx, q, selected, answer=answer)
                if validate:
                    validate(tx, q)
        except InvalidState as exc:
            raise StaleAnswer(exc) from exc
        tx.answering_id = key
        yield tx
