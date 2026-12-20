"""An open question is an offer, never authority to change its subject."""
from __future__ import annotations

import json
from contextlib import contextmanager

from cocbot.campaigns.service import CampaignService, KEEPER_ROLES
from cocbot.characters.service import InvalidState
from cocbot.i18n import Msg
from cocbot.pulp.one_tx import one_tx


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
    if rule in ("keeper", "either", "member") and role in KEEPER_ROLES:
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
    if q["kind"] == "tough":
        from cocbot.pulp import tough_guy
        payment = tough_guy.payment(conn, q["campaign_id"], q["investigator_id"])
        shown = q["snapshot"]["data"]
        if (payment.event if payment else 0) != shown["payment"] or (payment.left if payment else 0) != shown["left"]:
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
