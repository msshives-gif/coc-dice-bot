"""Resolve a stored choice before applying a hit. The source supplies its own writer."""
from __future__ import annotations

import json

from cocbot.campaigns.hits import apply, can_resist, zero_stamp
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import InvestigatorService
from cocbot.pulp import insane_failures as F, states_std
from cocbot.pulp.roll_talent_service import RollTalentService
from cocbot.pulp.table_effects import halved
from cocbot.rolls.outcome import outcome
from cocbot.rulesets import PULP
from engine.errors import InvalidState
from engine.text.i18n import Msg, render


def resistance(tx, actor, owner, iid, cid, guild, channel, private, offer, request, resist, language, result_line):
    notes, hidden = [], []
    plan = F.hit_plan(tx, actor, owner, iid, cid,
                      guild, channel, private=private)
    inv = plan.target.investigator
    if not can_resist(tx, inv, cid):
        raise InvalidState(Msg("pulp_changed"))
    if not tx.execute("INSERT OR IGNORE INTO hit_choices(offer_id,request_id) VALUES (?,?)",
                      (offer, str(request))).rowcount:
        raise InvalidState(Msg("nb_used"))

    def reduce(amount):
        if not resist or not amount:
            return amount
        key = f"hit:{offer}:{len(notes) + len(hidden)}"
        out = RollTalentService(tx).check(plan, owner, guild_id=guild,
                                          channel_id=channel, declare=F.CON, request_id=key)
        if out.replayed:
            raise InvalidState(Msg("nb_used"))
        roll = out.roll
        F.remember_hit(tx, roll, amount)
        effect = {lang: result_line(tx, roll, lang) for lang in ("en", "zh")}
        F.settle(tx, roll, key)
        destination = hidden if roll.private else notes
        if roll.private:
            reduce.private_roll = roll.id
        destination.append(render("fx18p_result", language, id=roll.shown, number=roll.effective,
                            target=roll.target, effect=effect))
        return halved(amount) if outcome(roll).passed else amount

    reduce.resistance = offer if resist else None
    reduce.notes = notes
    reduce.private = hidden
    reduce.private_roll = None
    return inv, reduce


def at_zero(tx, actor, owner, iid, cid, request, hits, kill, source, write, validate=None):
    result = ruling = None
    if cid:
        svc = CampaignService(tx)
        live = svc.entry(actor, cid, iid).investigator
        if validate:
            hits = validate(tx, live)
        if (live.owner_user_id != owner
                or svc.channel_rules(cid)[1].ruleset == PULP):
            raise InvalidState(Msg("pulp_changed"))
    # Preserve each hit's receipt for History. Only the first can kill.
    answers = [(amount, kill and i == 0, actor) for i, (_, amount) in enumerate(hits)]
    if not tx.execute("INSERT OR IGNORE INTO zero_hit_answers "
                      "(request_id,investigator_id,campaign_id,actor_user_id,answers) VALUES (?,?,?,?,?)",
                      (request, iid, cid, str(actor), json.dumps(answers))).rowcount:
        raise InvalidState(Msg("nb_used"))
    if cid:
        with states_std.rulings(tx, cid, iid, answers):
            result = write(tx)
        if getattr(result, "adjusted_answers", None) is not None:
            answers = result.adjusted_answers
            tx.execute("UPDATE zero_hit_answers SET answers=? WHERE request_id=?",
                       (json.dumps(answers), request))
    else:
        live = InvestigatorService(tx).get(actor, iid, include_archived=False)
        apply(CampaignService(tx), None, live, actor, source, answers[0][0],
              expected={"hp": 0}, personal_answer=(request, kill))
        ruling = zero_stamp(tx, None, iid)
    return result, ruling, answers
