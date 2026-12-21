"""An open question is an offer, never authority to change its subject."""
from __future__ import annotations

import json
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime

from cocbot.campaigns.service import CampaignService, KEEPER_ROLES
from cocbot.characters.service import InvalidState
from cocbot.i18n import Msg
from cocbot.pulp.one_tx import one_tx


# Unlike opener_keeper, these do not bind the decision to the person who opened it.
KEEPER_AUDIENCES = ("keeper", "either", "member")
DAMAGE_OFFERS = ("damage.post", "damage.target", "damage.armour", "damage.ring", "damage.auto", "damage.hits")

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
    if kind == "sheet.roll":
        # A redraw of the very same offer shares its answer, including after restart.
        existing = conn.execute(
            "SELECT question_id FROM questions WHERE status='open' AND kind=? AND user_id=? "
            "AND investigator_id=? AND channel_id IS ? AND snapshot=? LIMIT 1",
            (kind, str(user), investigator, str(channel) if channel is not None else None,
             json.dumps(snapshot, ensure_ascii=False))).fetchone()
        if existing:
            return existing[0]
    cid, iid = campaign, investigator
    # Balances for amounts are context for the post, never write preconditions.
    fields = snapshot.get("amounts")
    if isinstance(fields, tuple) and cid:
        svc = CampaignService(conn)
        values = {}
        for r in conn.execute("SELECT investigator_id FROM campaign_investigators WHERE campaign_id=? "
                              "AND status='active' AND (? IS NULL OR investigator_id=?)", (cid, iid, iid)):
            inv = svc._view(svc._participant(cid, r[0]))
            values[str(inv.id)] = {k: getattr(inv, k) for k in fields}
        snapshot["amounts"] = values.get(str(iid), {}) if iid else values
    if kind in ("campaign.leave", "campaign.remove", "campaign.end", "campaign.luck"):
        snapshot["roster"] = roster(conn, campaign, snapshot["data"].get("target"))
    return conn.execute(
        "INSERT INTO questions(kind, snapshot, audience, user_id, campaign_id, investigator_id, "
        "roll_id, damage_id, event_id, condition_id, bout_id, channel_id, message_id) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (kind, json.dumps(snapshot, ensure_ascii=False), audience, user, campaign, investigator,
         roll, damage, event, condition, bout, channel, message)).lastrowid


def roster(conn, cid, target):
    rows = conn.execute("SELECT investigator_id,user_id,joined_at FROM campaign_investigators "
                        "WHERE campaign_id=? AND status='active' AND (? IS NULL OR user_id=?) "
                        "ORDER BY investigator_id", (cid, target, target))
    return [list(r) for r in rows]


def get(conn, key):
    row = conn.execute("SELECT * FROM questions WHERE question_id=?", (key,)).fetchone()
    return dict(row, snapshot=json.loads(row["snapshot"])) if row else None


def party_group(conn, q):
    group = q["snapshot"]["data"]["group"] or q["question_id"]
    return [dict(r, snapshot=json.loads(r["snapshot"])) for r in conn.execute(
        "SELECT * FROM questions WHERE kind='party' AND campaign_id=? "
        "AND (question_id=? OR json_extract(snapshot,'$.data.group')=?) ORDER BY question_id",
        (q["campaign_id"], group, group))]


def allowed(conn, q, actor, channel):
    if not q or q["channel_id"] != (str(channel) if channel is not None else None):
        return False
    rule, cid = q["audience"], q["campaign_id"]
    role = CampaignService(conn).role_of(cid, actor) if cid else None
    if rule in KEEPER_AUDIENCES and role in KEEPER_ROLES:
        return True
    if rule == "rollers":
        return str(actor) in q["snapshot"]["data"]["users"]
    if rule == "member":
        return bool(role)
    if rule == "keeper" or str(actor) != q["user_id"]:
        return False
    if rule == "opener_keeper":
        return role in KEEPER_ROLES
    return not cid or bool(role)


@dataclass(frozen=True)
class WaitingQuestion:
    kind: str
    name: str | None
    asked_at: datetime
    guild_id: str | None
    channel_id: str | None
    message_id: str | None
    roll_id: int | None
    subject: str = ""

    @property
    def player_roll(self) -> bool:
        # "either" also covers decisions such as conversion and talent effects.
        return self.kind.startswith("con.") or self.kind in ("int", "party", "week", "develop", "preview")


def _keeper_offer(conn, q, data, *, default=True):
    """Some shared posts can still have a player button after the Keeper's part ends."""
    cid, iid = q["campaign_id"], q["investigator_id"]
    if q["kind"] == "int" and q["event_id"]:
        from cocbot.campaigns.sanity_day import int_rolled, shock_events
        # Old saves can still have an open button on the original loss.
        event = q["event_id"]
        return shock_events(conn, event)[1] == event and not int_rolled(conn, cid, iid, event)
    if q["kind"] in ("defence", "swap") and q["roll_id"]:
        from cocbot.combat import attacker_swapped, defence_of
        # Choosing the attacker can settle the defence on the same post, and vice versa.
        return not attacker_swapped(conn, q["roll_id"]) and not defence_of(conn, q["roll_id"])
    if q["kind"] == "run.end" and q["roll_id"]:
        from cocbot.pulp import runs
        run = runs.of_roll(conn, q["roll_id"])
        return run is not None and (run.active or run.end == runs.WAIT)
    if q["kind"] == "con.dying":
        return not data.get("dead")  # Avoid death alone is the player's choice.
    if q["kind"] == "con.wound" and q["event_id"]:
        from cocbot.pulp.states import con_owed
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
    if conn.execute("SELECT ?<strftime('%Y-%m-%dT%H:%M:%fZ','now','-2 hours')", (q["asked_at"],)).fetchone()[0]:
        return None  # damage nobody applied within two hours is no longer waiting
    damage = combat.damage_by_id(conn, q["damage_id"])
    if not damage or damage.campaign_id != q["campaign_id"]:
        return None
    damage, reverted = combat.standing_damage(conn, damage)
    if combat.damage_complete(conn, damage):
        return None
    detail = damage.detail
    applied = detail.get("applied_hits") or {}
    blast = detail.get("blast_yards")
    if blast:
        if q["kind"] == "damage.ring":
            # A named target needs a distance even before the first share.
            return None if str(q["investigator_id"]) in applied else q["kind"]
        if q["kind"] in ("damage.post", "damage.target"):
            # A blast nobody was caught in is like any shot at a foe: nothing is owed.
            return "blast_shares" if applied or detail.get("npc") else None
    if not applied and not detail.get("npc"):
        return None     # rolled at a foe, or applied and taken back on purpose: /rolls still reopens it
    if q["kind"] not in ("damage.post", "damage.target"):
        return q["kind"]
    return "damage.post" if not applied and detail.get("npc") else "hits_left"


def _payments(conn, campaign_id, investigator_id):
    """A player may have paid directly, without a hit post or a Keeper question."""
    from cocbot.pulp.tough_guy import open_payment
    rows = conn.execute(
        "SELECT DISTINCT i.investigator_id, i.name FROM campaign_investigators p "
        "JOIN investigators i ON i.investigator_id=p.investigator_id "
        "JOIN campaigns c ON c.campaign_id=p.campaign_id "
        "JOIN pulp_events e ON e.campaign_id=p.campaign_id AND e.investigator_id=p.investigator_id "
        "WHERE p.campaign_id=? AND p.status='active' AND c.status='active' AND e.kind='talent_spend' "
        "AND (? IS NULL OR p.investigator_id=?)", (campaign_id, investigator_id, investigator_id))
    for iid, name in rows:
        payment = open_payment(conn, campaign_id, iid)
        if payment:
            yield iid, WaitingQuestion("payment", name, datetime.fromisoformat(payment.created_at),
                                       None, None, None, None, str(payment.left))


def _roll_reminders(conn, campaign_id, investigator_id, keeper):
    """These reminders live on the roll itself, without a separate question."""
    from cocbot.rolls.opposed import can_answer
    from cocbot.rolls.outcome import outcome
    from cocbot.rolls.service import RollService
    rolls = RollService(conn)
    rows = conn.execute(
        "SELECT r.roll_id FROM rolls r JOIN campaigns c ON c.campaign_id=r.campaign_id "
        "WHERE c.status='active' AND r.campaign_id=? AND (? IS NULL OR r.investigator_id=?) "
        "AND r.created_at>strftime('%Y-%m-%dT%H:%M:%fZ','now','-30 minutes') "
        "AND r.created_at<=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
        "AND (r.opposed_of=r.roll_id OR r.attempt='pushed' OR (r.subject_kind='characteristic' AND r.subject_key='SAN')) "
        "ORDER BY r.roll_id", (campaign_id, investigator_id, investigator_id))
    for row in rows:
        roll = rolls._get(row[0])
        if roll is None:
            continue
        if roll.opposed_of:
            if not roll.channel_id or not can_answer(rolls, roll, keeper):
                continue
            kind = "opposed"
        elif outcome(roll).passed:
            continue
        else:
            kind = "push_failed" if roll.attempt == "pushed" else "involuntary"
        yield WaitingQuestion(kind, roll.investigator_name, datetime.fromisoformat(roll.created_at),
                              roll.guild_id, roll.channel_id, None, roll.id)


def keeper_waiting(conn, campaign_id, investigator_id=None, *, keeper=None) -> list[WaitingQuestion]:
    """Private Console items in posting order. Never rebuild a view here."""
    rows = conn.execute(
        "SELECT q.*, coalesce(i.name, r.investigator_name) AS name, "
        "coalesce(c.guild_id, r.guild_id) AS guild_id, r.roll_id AS stored_roll "
        "FROM questions q LEFT JOIN rolls r ON r.roll_id=q.roll_id AND r.channel_id=q.channel_id "
        "LEFT JOIN campaign_channels c ON c.campaign_id=q.campaign_id AND c.channel_id=q.channel_id "
        "LEFT JOIN investigators i ON i.investigator_id=coalesce(q.investigator_id,r.investigator_id) "
        f"WHERE q.campaign_id=? AND {OPEN_OR_APPLIED} AND q.audience IN (?,?,?) "
        "AND (? IS NULL OR coalesce(q.investigator_id,r.investigator_id)=?) "
        "ORDER BY q.asked_at, q.question_id",
        (campaign_id, *KEEPER_AUDIENCES, investigator_id, investigator_id))
    items = list(_roll_reminders(conn, campaign_id, investigator_id, keeper))
    if keeper is not None:
        from cocbot.campaigns.concealed import CONCEALED, POSTED
        for r in conn.execute(
                "SELECT r.* FROM campaign_events e JOIN rolls r ON e.ref_id=r.roll_id "
                "JOIN campaigns c ON c.campaign_id=e.campaign_id AND c.status='active' "
                "WHERE e.campaign_id=? AND e.kind=? AND r.user_id=? "
                "AND (? IS NULL OR r.investigator_id=?) "
                "AND NOT EXISTS (SELECT 1 FROM campaign_events p WHERE p.kind=? AND p.ref_id=e.ref_id)",
                (campaign_id, CONCEALED, str(keeper), investigator_id, investigator_id, POSTED)):
            items.append(WaitingQuestion("concealed", r["investigator_name"], datetime.fromisoformat(r["created_at"]),
                                         r["guild_id"], r["channel_id"], None, r["roll_id"]))
    payments = dict(_payments(conn, campaign_id, investigator_id))
    repeats = set()
    for q in rows:
        try:
            check_subject(conn, q)
        except InvalidState:
            continue
        data = json.loads(q["snapshot"]).get("data") or {}
        if not _keeper_offer(conn, q, data):
            continue
        kind = q["kind"]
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
        items.append(WaitingQuestion(kind, q["name"], datetime.fromisoformat(q["asked_at"]),
                                     q["guild_id"], q["channel_id"], _post_id(q, data), q["stored_roll"], subject))
    items.extend(payments.values())
    # A roll precedes the questions it generated, even at the same millisecond.
    items.sort(key=lambda item: item.asked_at)
    return items


def finish(conn, key, status, actor, answer):
    changed = conn.execute(
        "UPDATE questions SET status=?, answered_by=?, answer=?, ended_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
        "WHERE question_id=? AND status='open'", (status, str(actor), str(answer), key))
    if not changed.rowcount:
        raise InvalidState(Msg("nb_used"))


def withdraw_forms(conn, kind, user, iid, before=None):
    conn.execute("UPDATE questions SET status='withdrawn', ended_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                 "WHERE status='open' AND kind=? AND user_id=? AND investigator_id=? "
                 "AND (? IS NULL OR question_id<?)", (kind, str(user), iid, before, before))


def expire(conn):
    conn.execute("UPDATE questions SET status='stale', answer='expired', "
                 "ended_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE status='open' "
                 "AND asked_at<strftime('%Y-%m-%dT%H:%M:%fZ','now','-60 days')")


def revise(conn, key, **fields):
    """Change the displayed options of a live question without opening a second decision."""
    with one_tx(conn) as tx:
        current = get(tx, key)
        if not current or current["status"] != "open":
            raise InvalidState(Msg("nb_used"))
        current["snapshot"]["data"].update(fields)
        tx.execute("UPDATE questions SET snapshot=? WHERE question_id=?",
                   (json.dumps(current["snapshot"], ensure_ascii=False), key))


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
            svc = CampaignService(conn)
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


@contextmanager
def answering(conn, key, actor, channel, answer, *, withdrawn=False, validate=None, selected=None):
    """Serialize competing answers. Only a stale subject closes a refused question.
    A writer exception (including a correctable input error) rolls the entire press back.
    """
    stale = None
    with one_tx(conn) as tx:
        q = get(tx, key)
        if q and q["kind"] == "push" and q["status"] == "answered" and allowed(tx, q, actor, channel):
            from cocbot.rolls.service import RollService
            roll = RollService(tx)._get(q["roll_id"])
            if roll and roll.pushed_by:
                raise InvalidState(Msg("push_already", id=roll.pushed_by))
        if q and q["status"] == "stale" and q["answer"] == "campaign.end" and q["channel_id"] == str(channel):
            raise InvalidState(Msg("fxcc_ended"))
        if q and q["status"] == "stale" and allowed(tx, q, actor, channel):
            # Explain a still-invalid premise on another copy without reopening the row.
            check(tx, q, selected, answer=answer)
        if q and q["status"] == "withdrawn" and q["kind"].startswith(("keeper.", "sheet.")):
            raise InvalidState(Msg("fxc_form_replaced"))
        if not q or q["status"] != "open":
            raise InvalidState(Msg("nb_used"))
        if not allowed(tx, q, actor, channel):
            if q["kind"] == "develop" and q["channel_id"] != str(channel):
                raise InvalidState(Msg("b3_dev_unlinked"))
            if q["kind"] == "roll.effect":
                raise InvalidState(Msg("rt_apply_not_yours"))
            if q["audience"] == "keeper":
                raise InvalidState(Msg("nt_keeper_only"))
            raise InvalidState(Msg("nb_not_yours" if q["roll_id"] else "con1c_owner"))
        try:
            if not withdrawn:
                check(tx, q, selected, answer=answer)
                if validate:
                    validate(tx, q)
        except InvalidState as exc:
            stale = exc
            finish(tx, key, "stale", actor, exc.args[0])
        else:
            tx.answering_id = key
            yield tx
            result = getattr(tx, "receipt", answer)
            finish(tx, key, "withdrawn" if withdrawn else "answered", actor, result)
            if not withdrawn and (q["kind"] in ("keeper.adjust", "keeper.change", "keeper.condition") or
                                  result != "unchanged" and q["kind"] in (
                                      "sheet.characteristics", "sheet.skill", "sheet.resources")):
                withdraw_forms(tx, q["kind"], q["user_id"], q["investigator_id"], key)
            if not withdrawn and (q["kind"] in ("sheet.finish", "sheet.roll") or
                                  q["kind"] == "sheet.step" and answer in ("finish", "roll")):
                withdraw_forms(tx, "sheet.roll", q["user_id"], q["investigator_id"])
    if stale:
        raise stale
