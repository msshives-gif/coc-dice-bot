"""What the campaign's damage offers can do, from the standing claims on the attack."""
from cocbot import combat
from cocbot.campaigns import questions
from cocbot.campaigns.service import CampaignService
from cocbot.characters.sheet_values import load
from cocbot.combat_apply import free_reverted
from cocbot.db import question_records
from engine.errors import InvalidState
from engine.text.i18n import Msg


def terms(d):
    return dict(armour=d.armour, applied=d.applied_to, claims=d.detail.get("applied_hits"),
                version=d.detail.get("luck_version"), hits=d.hits)


def subject(tx, q):
    questions.check_subject(tx, q)
    d = combat.damage_by_id(tx, q["damage_id"])
    if not d or not d.campaign_id or d.campaign_id != q["campaign_id"] or d.roll_id != q["roll_id"]:
        raise InvalidState(Msg("cb_damage_gone"))
    if d.roll_id and not tx.execute("SELECT 1 FROM rolls WHERE roll_id=? AND visibility='public'",
                                    (d.roll_id,)).fetchone():
        raise InvalidState(Msg("cb_damage_gone"))
    return d


def standing(tx, d):
    d, reverted = combat.standing_damage(tx, d)
    return d, reverted, combat.damage_complete(tx, d)


def available(tx, q):
    d, _, done = standing(tx, subject(tx, q))
    if q["status"] == "answered":
        if q["kind"] != "damage.post" or q["answer"] != "applied":
            return False
        # Finishing a blast never gives a later arrival a share.
        if d.detail.get("blast_yards"):
            original = q["snapshot"]["amounts"] or {}
            return any(i not in d.detail.get("applied_hits", {}) for i in original)
    return not done


def targets(tx, damage_id, actor):
    d = free_reverted(tx, damage_id)
    roster = CampaignService(tx).roster(actor, d.campaign_id)
    people = [(e.investigator.id, e.investigator.name, load(tx, e.investigator.id).armour) for e in roster
              if not d.detail.get("blast_yards") or str(e.investigator.id) not in d.detail.get("applied_hits", {})]
    if not people:
        raise InvalidState(Msg("fx18f1_complete" if d.detail.get("blast_yards") else "cb_apply_nobody"))
    return people


def open_armour(tx, q):
    d, _ = combat.standing_damage(tx, subject(tx, q))
    snapshot = dict(data=terms(d), prompt=None, premises=None, sets=None, amounts=("hp",))
    return questions.ask(tx, "damage.armour", snapshot, "keeper", campaign=d.campaign_id, damage=d.id,
                         roll=d.roll_id, message=q["message_id"], channel=q["channel_id"])


def check_armour(tx, q):
    d, _, done = standing(tx, subject(tx, q))
    if done:
        raise InvalidState(Msg("cb_armour_after_apply"))
    if terms(d) != q["snapshot"]["data"]:
        raise InvalidState(Msg("con1c_armour"))


def save_armour(tx, damage_id, text, actor):
    try:
        points = combat.clean_armour(text)
    except ValueError:
        raise InvalidState(Msg("cb_armour_bad", text=text[:20])) from None
    combat.set_armour(tx, damage_id, points, actor)
    return points


def active(tx, key):
    q = questions.get(tx, key)
    if not q or question_records.expired(tx, key):
        raise InvalidState(Msg("action_expired"))
    return subject(tx, q)
