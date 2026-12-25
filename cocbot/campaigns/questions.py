"""An open question is an offer, never authority to change its subject."""
from __future__ import annotations

import json
from contextlib import contextmanager

from cocbot import event_kinds as ek
from cocbot.campaigns.membership import Membership, ROLE_PLAYER
from cocbot.db import question_records as records
from cocbot.db.question_records import StaleAnswer, expire, finish, withdraw_forms
from engine.storage import builds
from engine.errors import InvalidState
from engine.text.i18n import Msg
from engine.storage.one_tx import one_tx
from engine.table import audience
from engine.text import refusals
from engine.storage.channel_links import thread_parent


# A question's stored audience (frozen names) in the engine's vocabulary. opener is the person it was asked of.
AUDIENCES = {"opener": audience.ACTOR, "opener_keeper": audience.ACTOR_IF_GM, "keeper": audience.GM,
             "either": audience.ACTOR_OR_GM, "member": audience.MEMBER, "rollers": audience.SIDES}
# Unlike opener_keeper, these do not bind the decision to the person who opened it.
KEEPER_AUDIENCES = ("keeper", "either", "member")
# Creation decisions whose Cancel (or Keep) closes them for good: a later press from any copy is told so.
CANCELLED_FOR_GOOD = ("sheet.age", "sheet.undo_age")


def package_question(q):
    data = q["snapshot"].get("data") or {}
    return q["kind"] == "sheet.package" or (q["kind"] == "sheet.step" and data.get("step") == "allocation"
                                           and (data.get("state") or {}).get("screen") == "package")


def package_receipt(q):
    if (q["answer"] or "").startswith("next:"):
        return "xp_replaced"
    if cancelled_for_good(q):
        return "action_already_cancelled"
    return {"spent": "xp_points_saved", "unchanged": "result_nothing_changed",
            "expired": "action_expired"}.get(q["answer"], "nb_used")


def cancelled_for_good(q) -> bool:
    """A final withdrawal, including old sheet.step package menus and Age undo confirmations."""
    if q["status"] != "withdrawn":
        return False
    if q["kind"] in CANCELLED_FOR_GOOD or (q["answer"] in ("left", "cancel") and package_question(q)):
        return True
    snapshot = q["snapshot"] if isinstance(q["snapshot"], dict) else {}
    data = snapshot.get("data") or {}
    return (q["kind"] == "sheet.step" and q["answer"] == "cancel" and data.get("step") == "age"
            and bool((data.get("state") or {}).get("ag_undo")))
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


def _open_switches(conn, investigator):
    return [row[0] for row in conn.execute(
        "SELECT question_id FROM questions WHERE kind='sheet.ruleset' AND investigator_id=? "
        "AND status='open' ORDER BY question_id DESC", (investigator,))]


def _same_switch(q, user, channel, data):
    press = builds.current.get()
    return (q["audience"] == "opener" and q["user_id"] == str(user)
            and q["channel_id"] == (str(channel) if channel is not None else None)
            and q["snapshot"]["data"] == data
            and (not press or q["message_id"] in (None, press.build.message)))


def cancelled_switch(q):
    return q["kind"] == "sheet.ruleset" and q["status"] == "withdrawn" and q["answer"] == "cancel"


def review_finish(q):
    """Includes original Review rows. A pre-editor sheet.finish has no Review step."""
    return q["kind"] in ("sheet.step", "sheet.finish") and (q["snapshot"].get("data") or {}).get("step") == "review"


def cancelled_review(q):
    return review_finish(q) and q["status"] == "withdrawn" and q["answer"] == "cancel"


def refresh_switch(conn, key, investigator, user, channel, data):
    """A refresh can never start another offer, even if Cancel won during the rollback."""
    q = get(conn, key)
    if (not q or q["kind"] != "sheet.ruleset" or q["investigator_id"] != investigator
            or not _same_switch(q, user, channel, data)):
        raise InvalidState(Msg("screen_gone"))
    if q["status"] != "open":
        if cancelled_switch(q):
            raise InvalidState(Msg("action_already_cancelled"))
        raise InvalidState(Msg("nb_used"))
    check_subject(conn, q)
    return q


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
    if kind == "psychic.pay":
        # Both cards offer the same bill. Current MP is context, not the price.
        matches = conn.execute(
            "SELECT question_id, json_extract(snapshot,'$.data.charge') FROM questions "
            "WHERE status='open' AND kind=? AND roll_id=? AND user_id=? AND campaign_id IS ? "
            "AND investigator_id=? AND channel_id IS ? AND audience=? ORDER BY question_id",
            (kind, roll, str(user), campaign, investigator, str(channel) if channel is not None else None,
             audience)).fetchall()
        existing = None
        for key, charge in matches:
            if existing is None and charge == snapshot["data"]["charge"]:
                existing = key
            else:
                finish(conn, key, "stale", user, "superseded")
        if existing is not None:
            return existing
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
    if "terms" not in snapshot and kind in ("campaign.leave", "campaign.remove", "campaign.end", "campaign.luck"):
        snapshot["roster"] = roster(conn, campaign, snapshot["data"].get("target"))
    # All copies of one quote share its answer. Forward obsolete offers under the ask's lock.
    prior = _open_switches(conn, investigator) if kind == "sheet.ruleset" else []
    key = next((k for k in prior if _same_switch(get(conn, k), user, channel, snapshot["data"])), None)
    if key is None:
        key = records.ask(conn, kind, snapshot, audience, user, campaign, investigator, roll,
                          damage, event, condition, bout, channel, message)
    for old in prior:
        if old != key:
            finish(conn, old, "answered", builds.presser(user), f"next:{key}")
    return key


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


def campaign_terms(conn, camp, target, held_ticks):
    """One locked reading for the prompt and its comparison, including a return by the same player.
    Keep the older roster for readers of existing snapshots. All ids here are plain data."""
    def membership(user, state):
        event, = conn.execute(
            "SELECT max(event_id) FROM campaign_events WHERE campaign_id=? AND "
            "((kind=? AND actor_user_id=?) OR (kind IN (?,?,?,?) AND new_value=?) "
            "OR (kind IN (?,?,?) AND old_value=?))",
            (camp.id, ek.REQUEST, user, ek.INVITE, ek.JOIN, ek.DENY, ek.ASSISTANT_ADD, user,
             ek.LEAVE, ek.REMOVE, ek.ASSISTANT_REMOVE, user)).fetchone()
        return dict(user=user, state="member" if state == "active" else state, event=event)

    svc = Membership(conn)
    participants = conn.execute(
        "SELECT ci.user_id, ci.investigator_id, i.name FROM campaign_investigators ci JOIN investigators i "
        "ON i.investigator_id=ci.investigator_id WHERE ci.campaign_id=? AND ci.status='active' "
        "AND (? IS NULL OR ci.user_id=?) ORDER BY utc_epoch(ci.joined_at) NULLS LAST, ci.user_id",
        (camp.id, target, target)).fetchall()
    if target is not None and not participants:
        participants = [(str(target), None, None)]
    members, ticks = [], []
    for user, iid, name in participants:
        member = svc._member(camp.id, user)
        state = member.status if member and member.status != "removed" else "none"
        pending = None
        if member and member.pending_investigator_id:
            hero = member.pending_investigator_id
            row = conn.execute("SELECT name FROM investigators WHERE investigator_id=?", (hero,)).fetchone()
            pending = dict(investigator=hero, name=row[0] if row else None)
        members.append(dict(membership(user, state), investigator=iid, name=name, pending=pending))
        if target is None and held_ticks(conn, iid):
            ticks.append(name)
    terms = dict(cid=camp.id, name=camp.name, members=members, ticks=ticks)
    if target is None:
        terms["pending"] = [membership(user, state) for user, state in conn.execute(
            "SELECT user_id, status FROM campaign_members WHERE campaign_id=? AND role=? "
            "AND status IN ('invited', 'requested') ORDER BY user_id", (camp.id, ROLE_PLAYER))]
    return dict(terms=terms, roster=roster(conn, camp.id, target))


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


def _same_payment(conn, cid, iid, shown):
    from cocbot.pulp import tough_guy
    payment = tough_guy.payment(conn, cid, iid)
    return (payment.event if payment else 0, payment.left if payment else 0) == (shown["payment"], shown["left"])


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


def closed_on_return(conn, q):
    """The words for a prompt a return closed (answer "rejoin"): when the join post offers a Keeper's control to ask
    it again, that the next step is the Keeper's; otherwise where to look."""
    again = conn.execute("SELECT 1 FROM questions WHERE kind='rejoin' AND status='open' "
                         "AND json_extract(snapshot, '$.data.question')=?", (q["question_id"],)).fetchone()
    return "rejoin_closed_keeper" if again else "rejoin_closed"


def method_withdrawal(q):
    return "creation_proposal_changed" if (q["answer"] or "").startswith("next:") else "action_already_cancelled"


@contextmanager
def answering(conn, key, actor, channel, answer, *, withdrawn=False, validate=None, selected=None,
              defer_stale=False, public=None):
    """Keep game-specific refusal precedence, including on copies of a closed control. ``public``: the press was on
    a message everyone sees (True), on a private one (False), or not known (None); a refusal of the press names the
    investigator only on a public one, and says only who can use such a control on a private one."""
    def closed(tx, q):
        if (q and (q["kind"] == "push" or q["kind"] == "psychic.hit" and q["snapshot"]["data"].get("offer"))
                and q["status"] == "answered" and allowed(tx, q, actor, channel)):
            from cocbot.rolls.service import RollService
            roll = RollService(tx)._get(q["roll_id"])
            if roll and roll.pushed_by:
                raise InvalidState(Msg("push_already", id=roll.pushed_by))
        if q and q["status"] == "stale" and q["answer"] == "campaign.end" and q["channel_id"] == str(channel):
            raise InvalidState(Msg("fxcc_ended"))
        if q and q["status"] == "stale" and q["answer"] == "rejoin" and q["kind"] != "rejoin":
            # closed by a return: say so to its audience, and who can act to anyone else (never "used already")
            if why := refusal(tx, q, actor, channel):
                raise InvalidState(refusals.message(why, rule_of(q), name=shown_name(tx, q) if public else None,
                                                    private=public is False))
            raise InvalidState(Msg(closed_on_return(tx, q)))
        if q and q["status"] == "stale" and allowed(tx, q, actor, channel):
            if q["answer"] == "rejoin":
                raise InvalidState(Msg("rejoin_closed"))
            if q["kind"] == "rejoin" and q["answer"] == "expired":
                raise InvalidState(Msg("rejoin_expired"))
            # Explain a still-invalid premise on another copy without reopening the row.
            check(tx, q, selected, answer=answer)
        if q and q["kind"].startswith("sheet.") and package_question(q):
            raise InvalidState(Msg(package_receipt(q)))
        if q and (cancelled_for_good(q) or cancelled_switch(q) or cancelled_review(q)):
            raise InvalidState(Msg("action_already_cancelled"))
        if q and q["status"] == "withdrawn" and q["kind"] == "sheet.method":
            raise InvalidState(Msg(method_withdrawal(q)))
        if q and q["status"] == "withdrawn" and q["kind"].startswith(("keeper.", "sheet.")):
            raise InvalidState(Msg("fxc_form_replaced"))
        if q and q["kind"] == "sheet.ruleset" and (q["answer"] or "").startswith("next:"):
            return InvalidState(Msg("action_replaced"))
        return InvalidState(Msg("nb_used"))

    def after(tx, q, result):
        kind = q["kind"]
        if (kind in ("keeper.adjust", "keeper.change", "keeper.condition")
                or result != "unchanged" and kind in ("sheet.characteristics", "sheet.skill", "sheet.resources")):
            withdraw_forms(tx, kind, q["user_id"], q["investigator_id"], key)
        if kind == "psychic.pay":
            # Pre-existing copies can also be answered before the next redraw.
            for other, in tx.execute(
                    "SELECT question_id FROM questions WHERE kind=? AND roll_id=? AND user_id=? "
                    "AND status='open' AND question_id<>?", (kind, q["roll_id"], q["user_id"], key)).fetchall():
                finish(tx, other, "stale", actor, "superseded")

    with records.answering(conn, key, actor, answer, read=get, closed=closed, after=after,
                           withdrawn=withdrawn, defer_stale=defer_stale) as (tx, q):
        if q["channel_id"] != (str(channel) if channel is not None else None):
            if q["kind"] == "develop":
                raise InvalidState(Msg("b3_dev_unlinked"))
            raise InvalidState(Msg("screen_channel"))
        subject = actor
        if press := builds.current.get():
            if (not q["kind"].startswith("sheet.") or q["investigator_id"] != press.build.character
                    or q["user_id"] != press.build.owner or str(actor) != press.actor):
                raise builds.Expired
            # Withdrawal skips the answer's premise checks, but still belongs to the same post.
            if (withdrawn and (q["kind"] == "sheet.ruleset" or review_finish(q)) and q["message_id"] is not None
                    and str(q["message_id"]) != press.build.message):
                raise builds.Expired
            subject = press.build.owner
        if why := refusal(tx, q, subject, channel):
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
        if q["kind"] == "sheet.ruleset":
            # Earlier versions could already have issued several warnings. Settle
            # siblings in the same transaction, including on withdrawal.
            for other in _open_switches(tx, q["investigator_id"]):
                if other != key:
                    finish(tx, other, "withdrawn" if withdrawn else "answered", actor,
                           "cancel" if withdrawn else f"next:{key}")
