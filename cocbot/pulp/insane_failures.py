"""Pulp pp. 77–79. Draw once in the roll's transaction, judge again on redraw and Apply."""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Optional

from cocbot import combat_hits
from cocbot import combat
from cocbot.rolls.outcome import outcome
from engine.errors import InvalidState
from engine.text.i18n import Msg
from engine.rolling import dice
from cocbot.pulp import augment, roll_talents as RT
from cocbot.rolls.service import RollService
from cocbot.rulesets import PULP

CON = "insane_constitution"
INJURY = {"insane_strength": 3, "insane_dexterity": 4}
DURATION = {CON: 3, "insane_speed": 3, "insane_language": 6, "insane_vision": 10, "insane_hearing": 10}


def _root(conn, roll):
    return RT.chain(conn, roll.id)[0] if roll.replaces or roll.parent_roll_id else roll.id


def _declaration(conn, root):
    return next((t for t in RT.rows(conn, root) if t.how == "declared"), None)


def record(conn, roll, key, part, root=None) -> None:
    """An after-roll die or an easier difficulty can clear a failure. Neither rolls its cost again."""
    if (key not in INJURY and key not in DURATION) or not RT.consequence(part, roll)[0]:
        return
    if key in INJURY:
        bonus = []
        if key == "insane_strength":
            from cocbot.db import repo_investigators
            inv = repo_investigators.get(conn, roll.investigator_id)
            bonus = combat.db_terms(inv.derived().damage_bonus, "full")
        result = combat_hits.roll_hit([combat.Term(1, "dice", 1, INJURY[key])], bonus)
    else:
        result = {"total": dice.roll_dice(1, DURATION[key])[0]}
    conn.execute("INSERT INTO insane_failures(roll_id, result_json) VALUES (?, ?)", (root or roll.id, json.dumps(result)))


def record_push(conn, roll) -> None:
    """A combined check can fail on the other subject first. Draw only when the declared side first fails."""
    root = _root(conn, roll)
    declared = _declaration(conn, root)
    if not declared or conn.execute("SELECT 1 FROM insane_failures WHERE roll_id=?", (root,)).fetchone():
        return
    if declared.talent_key == augment.TALENT and not outcome(roll).passed:
        result = {"total": dice.roll_dice(1, 6)[0]}
        conn.execute("INSERT INTO insane_failures(roll_id, result_json) VALUES (?, ?)", (root, json.dumps(result)))
    else:
        record(conn, roll, declared.talent_key, declared.part, root)


@dataclass(frozen=True)
class Failure:
    root: int
    key: str
    result: dict
    incoming: Optional[int]
    applied: bool
    damage: Optional[int]


def current(conn, roll) -> Optional[Failure]:
    if roll is None or roll.replaced_by or roll.pushed_by:
        return None
    root = _root(conn, roll)
    row = conn.execute("SELECT result_json, incoming, applied_request_id FROM insane_failures WHERE roll_id=?",
                       (root,)).fetchone()
    if not row:
        return None
    declared = _declaration(conn, root)
    if not declared:
        return None
    key = declared.talent_key
    if key == augment.TALENT:
        if roll.attempt != "pushed" or outcome(roll).passed:
            return None
    elif not RT.consequence(declared.part, roll)[0]:
        return None
    result, incoming = json.loads(row[0]), row[1]
    settled = row[2] is not None and applied(conn, roll)
    damage = None
    if not settled and roll.luck_scope == "campaign" and roll.campaign_id and not roll.private:
        if key in INJURY and not result["db_unknown"]:
            damage = result["total"] or None
        elif key == CON:
            damage = incoming
    return Failure(root, key, result, incoming, settled, damage)


def applied(conn, roll) -> bool:
    """A Keeper applied an injury that still stands (History marks the exact HP event when it is reverted; the receipt
    stays against replay) or rolled Recall's bout anywhere on this chain."""
    from cocbot.pulp.table_effects import bout_done
    if roll.campaign_id is not None and bout_done(conn, roll.id):
        return True
    return conn.execute("SELECT 1 FROM insane_failures f LEFT JOIN insane_injuries i "
                        "ON i.request_id=f.applied_request_id LEFT JOIN campaign_events e ON e.event_id=i.hp_event_id "
                        "WHERE f.roll_id=? AND f.applied_request_id IS NOT NULL AND e.reverted_by_event_id IS NULL",
                        (_root(conn, roll),)).fetchone() is not None


def reopened_roll(conn, event_id):
    """For the History post, restore the buttons that Apply removed from the public roll."""
    row = conn.execute("SELECT f.applied_roll_id FROM insane_injuries i JOIN insane_failures f "
                       "ON f.applied_request_id=i.request_id WHERE i.hp_event_id=?", (event_id,)).fetchone()
    return RollService(conn)._get(row[0]) if row else None


def luck_refusal(conn, roll):
    from cocbot.pulp.table_effects import bout_done
    if roll.rules.ruleset == PULP:
        if roll.campaign_id is not None and bout_done(conn, roll.id):
            return "fx17c2_bout_settled"
        if applied(conn, roll):
            return "fx17x_injury"
    return None


def remember_hit(conn, roll, damage):
    """Keep the amount even on success so a redraw can show the reduction."""
    conn.execute("INSERT INTO insane_failures(roll_id, result_json, incoming) VALUES (?, '{}', ?) "
                 "ON CONFLICT(roll_id) DO UPDATE SET incoming=excluded.incoming", (roll.id, damage))


def resisted_hit(conn, roll):
    if roll.subject_key != "CON" or not outcome(roll).passed or roll.replaced_by or roll.pushed_by:
        return None
    row = conn.execute("SELECT incoming FROM insane_failures WHERE roll_id=?", (_root(conn, roll),)).fetchone()
    return row[0] if row else None


def hit_plan(conn, actor, owner, iid, cid, guild, channel, *, private=False):
    """A Keeper acts on the named participant's CON, never the Keeper's own active hero."""
    from cocbot.campaigns.checks import CheckPlan, plan_check
    from cocbot.campaigns.roster import CampaignContext
    from cocbot.campaigns.service import CampaignService
    from cocbot.campaigns.standing import require, require_pulp
    from cocbot.characters.check_target import resolve_check_target
    require(conn, cid, iid)
    require_pulp(conn, cid)
    if cid is None:
        if str(actor) != str(owner):
            raise InvalidState(Msg("pulp_changed"))
        from cocbot.characters.acting import chosen
        with chosen(owner, iid, resume=True):
            plan = plan_check(conn, owner, guild, channel, "CON", hidden=True)
        if plan.campaign or not plan.target.investigator or plan.target.investigator.id != iid:
            raise InvalidState(Msg("pulp_changed"))
        return plan
    svc = CampaignService(conn)
    if str(actor) != str(owner):
        svc.require_keeper(actor, cid)
    here = svc.campaign_for_channel(channel)
    if not private and (not here or here.id != cid):
        raise InvalidState(Msg("pulp_changed"))
    participant = svc.seat(cid, owner)
    if not participant or participant.investigator_id != iid:
        raise InvalidState(Msg("pulp_changed"))
    inv = svc._view(participant)
    version, rules = svc.channel_rules(cid)
    ctx = CampaignContext(svc.campaign(cid), inv, participant, rules, version)
    target = resolve_check_target(conn, owner, guild, "CON", investigator=inv)
    return CheckPlan(target, rules, ctx.campaign, version, ctx, hidden=private)


def damage_due(conn, roll):
    """Only an unspent preview (success or failure) or a Keeper's choice of injury."""
    from cocbot.pulp.table_effects import halved
    if roll is None:
        return None
    incoming = resisted_hit(conn, roll)
    if incoming:
        return None if applied(conn, roll) else halved(incoming)
    failure = current(conn, roll)
    if failure and not failure.applied:
        return failure.incoming if failure.key == CON else failure.damage
    return None


def settle(conn, roll, request_id, event=None):
    # Immediate decisions belong to the source action (e.g. the combat post).
    # Only a preview or standalone injury can reopen from its own HP line.
    conn.execute("INSERT INTO insane_injuries(request_id, hp_event_id) VALUES (?, ?)", (str(request_id), event))
    conn.execute("UPDATE insane_failures SET applied_request_id=?, applied_roll_id=? WHERE roll_id=?",
                 (str(request_id), roll.id, _root(conn, roll)))


def apply(conn, roll_id, actor, request_id, *, expected=None, guild=None, channel=None, reduce=None):
    """Under one_tx. As for /keeper adjust, a direct injury bypasses equipment and uses the wound rules."""
    from cocbot.campaigns.quick_adjust import keeper_adjust
    from cocbot.campaigns.standing import require_roll, require_pulp
    roll = RollService(conn)._get(roll_id)
    damage = damage_due(conn, roll) if roll else None
    if not damage or (expected is not None and expected != damage):
        raise InvalidState(Msg("fx17d2_gone"))
    require_roll(conn, roll)
    require_pulp(conn, roll.campaign_id)
    if conn.execute("SELECT 1 FROM insane_injuries WHERE request_id=?", (str(request_id),)).fetchone():
        raise InvalidState(Msg("pulp_request_reused"))
    reason = str(Msg("fx17d2_reason", id=roll.shown))
    planned = None
    if reduce:
        # The Keeper chose an injury on STR or DEX. A CON preview is already resolved.
        from cocbot.campaigns.service import CampaignService
        CampaignService(conn).require_keeper(actor, roll.campaign_id)
        from cocbot.campaigns.hits import plan
        inv = CampaignService(conn).entry(actor, roll.campaign_id, roll.investigator_id).investigator
        planned = plan(conn, roll.campaign_id, inv, "injury", damage, reduce=reduce)
        damage = planned.damage
    if roll.subject_key == "CON" and roll.campaign_id is None:
        from cocbot.pulp.service import PulpService
        hit_plan(conn, actor, roll.user_id, roll.investigator_id, None, guild, channel)
        res = PulpService(conn).wound_personal(actor, damage, guild, channel, source="resolved")
        settle(conn, roll, request_id)
        return res
    if resisted_hit(conn, roll) and str(actor) == str(roll.user_id):
        from cocbot.campaigns.quick_adjust import player_adjust
        hit_plan(conn, actor, actor, roll.investigator_id, roll.campaign_id, guild, channel)
        res = player_adjust(conn, actor, channel, {"hp": f"-{damage}"}, reason, source="resolved")
    else:
        res = keeper_adjust(conn, actor, roll.campaign_id, roll.investigator_id, {"hp": f"-{damage}"},
                            reason=reason, source="resolved" if roll.subject_key == "CON" else "injury", planned=planned)
    event = res.hp_event_id
    settle(conn, roll, request_id, event)
    return res if damage else None
