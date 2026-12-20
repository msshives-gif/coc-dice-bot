"""Lane Am: Psychoanalysis in a campaign (Pulp Cthulhu p. 38; Keeper Rulebook pp. 72, 164-167; docs/PULP.md
"Psychoanalysis").

A participant's successful Psychoanalysis check in its campaign offers "Treat" (as First Aid offers "Heal"): the
roller picks another active participant (never oneself: ours), who gains 1D3 Sanity through the campaign's writer
(cocbot.campaigns.quick_adjust: logged, revertible, never past the maximum), and a temporary insanity the bot holds on
that patient has its hours halved (rounded up: ours), the condition's text updated and a history line saying so. Once
per roll (a TREAT_EVENT line keyed to the roll).

A fumbled check offers the Keeper "Apply the fumble": unless still in a bout, the patient loses 1D6 Sanity through the same
writer (so the day's total and the insanity rules apply), and a BARRED_EVENT line (investigator: the patient;
new value: the healer's investigator id) records that this healer can no longer treat that patient: a later Treat by
the pair is refused. Once per roll (a FUMBLE_EVENT line keyed to the roll).

Both rulesets; nothing here applies outside a campaign. Sweep S, S8: in a standard 7e campaign a Treat is read as
the month's therapy roll (Keeper Rulebook p. 72: 1D3 Sanity on a success), with no halving of a temporary insanity
(that is Pulp's, p. 38), and a permanently insane patient is refused (p. 164).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional

from cocbot.campaigns.sanity_day import days_kept
from cocbot.characters.service import InvalidState, NotFound
from cocbot.i18n import Msg, render
from cocbot.mechanics.checks import SuccessLevel

SKILL = "psychoanalysis"
TREAT_EVENT, FUMBLE_EVENT = "psy_treat", "psy_fumble"     # ref_id: the roll
BARRED_EVENT = "psy_barred"         # investigator: the patient; field "healer"; new value: the healer's investigator id
HALVED_EVENT = "psy_halved"         # ref_id: the temporary insanity's condition; old / new: its hours
LUCK_TREAT = "fx18q_treated"       # the benefit of an already recorded course, never another month
GAIN_DIE, LOSS_DIE = 3, 6
_CJK = re.compile("[一-鿿]")


def _scope(roll) -> bool:
    """A participant's own Psychoanalysis roll in its campaign (either ruleset)."""
    return (roll is not None and roll.subject_kind == "skill" and roll.subject_key == SKILL
            and getattr(roll, "luck_scope", None) == "campaign" and roll.campaign_id is not None
            and roll.investigator_id is not None and roll.replaced_by is None
            and getattr(roll, "opposed_of", None) is None)


def _done(conn, kind: str, roll_id: int) -> bool:
    return conn.execute("SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=?", (kind, int(roll_id))).fetchone() \
        is not None


def treat_done(conn, roll_id: int) -> bool:
    return _done(conn, TREAT_EVENT, roll_id)


def recorded_patient(conn, roll):
    """A failed course recorded before this roll's Luck spend. A normal Treat
    after spending Luck (even at maximum Sanity) must never reopen."""
    if not _scope(roll) or roll.natural_met or not roll.luck_spent:
        return None
    row = conn.execute(
        "SELECT t.investigator_id FROM campaign_events t JOIN campaign_events l ON l.ref_id=t.ref_id "
        "AND l.kind='luck_spend' AND l.event_id>t.event_id WHERE t.kind=? AND t.ref_id=? "
        "AND t.campaign_id=? AND t.old_value='unchanged'", (TREAT_EVENT, roll.id, roll.campaign_id)).fetchone()
    return row[0] if row and not _done(conn, LUCK_TREAT, roll.id) else None


def luck_refusal(conn, roll):
    """At both quote and spend, don't sell a treatment the recorded patient can't receive."""
    if not _scope(roll) or roll.met:
        return None
    row = conn.execute("SELECT investigator_id FROM campaign_events WHERE kind=? AND ref_id=?",
                       (TREAT_EVENT, roll.id)).fetchone()
    if row:
        iid = row[0]
        if (not any(p.id == iid for p in patients(conn, roll)) or permanently_insane(conn, roll.campaign_id, iid)
                or barred(conn, roll.campaign_id, roll.investigator_id, iid)):
            return "fx18q_patient_unavailable"
    return None


def fumble_done(conn, roll_id: int) -> bool:
    return _done(conn, FUMBLE_EVENT, roll_id)


def is_fumble(roll) -> bool:
    return roll.effective_level == SuccessLevel.FUMBLE


def patients(conn, roll) -> list:
    """The other active participants of the roll's campaign (campaign views), in joining order."""
    from cocbot.campaigns.service import CampaignService
    svc = CampaignService(conn)
    rows = conn.execute("SELECT investigator_id FROM campaign_investigators WHERE campaign_id=? AND status='active' "
                        "ORDER BY joined_at", (int(roll.campaign_id),)).fetchall()
    return [svc._view(svc._participant(roll.campaign_id, iid)) for (iid,) in rows if int(iid) != roll.investigator_id]


def as_psy(roll, fumble: bool = False):
    """Fix FX16 B-1 and B-1b: the roll as Treat and the fumble's harm read it: its Psychoanalysis, in either position of
    a combined roll; for Treat when that skill and the verdict both succeeded, for the fumble's harm (``fumble``) when
    that skill's own comparison is a fumble (cocbot.rolls.combined.as_skill); None otherwise."""
    from cocbot.rolls.combined import as_skill
    return as_skill(roll, (SKILL,), fumble=fumble)


def offer_treat(conn, roll) -> bool:
    from cocbot.pulp.augment import succeeded     # batch 16 S-1: an augmented use's own result governs
    roll = as_psy(roll)
    return (_scope(roll) and succeeded(conn, roll) and not is_fumble(roll)
            and (not treat_done(conn, roll.id) or recorded_patient(conn, roll) is not None)
            and bool(patients(conn, roll)))


def offer_fumble(conn, roll) -> bool:
    roll = as_psy(roll, fumble=True)
    return _scope(roll) and is_fumble(roll) and not fumble_done(conn, roll.id) and bool(patients(conn, roll))


def offer_failure(conn, roll) -> bool:
    from cocbot.campaigns.service import CampaignService
    from cocbot.rulesets import PULP
    roll = as_psy(roll)
    return (_scope(roll) and not roll.pushed_by and not roll.met and not is_fumble(roll)
            and roll.rules.ruleset != PULP and not treat_done(conn, roll.id)
            and CampaignService(conn).channel_rules(roll.campaign_id)[1].ruleset != PULP
            and bool(patients(conn, roll)))


def barred(conn, campaign_id: int, healer_id: int, patient_id: int) -> bool:
    """The healer fumbled a treatment of this patient in this campaign (not reverted)."""
    return conn.execute("SELECT 1 FROM campaign_events WHERE campaign_id=? AND kind=? AND investigator_id=? AND "
                        "new_value=? AND reverted_by_event_id IS NULL",
                        (int(campaign_id), BARRED_EVENT, int(patient_id), str(int(healer_id)))).fetchone() is not None


MONTH_DAYS = 30       # batch 16 S-9, ours: a game month counted as 30 of the campaign's game days


class TreatAgain(InvalidState):
    """Batch 16 S-9: the patient was treated less than a game month ago (standard 7e, Keeper Rulebook p. 72): the
    press asks "Treat anyway?" first. ``day``: the game day of that treatment."""

    def __init__(self, msg, day: int, event: int):
        super().__init__(msg)
        self.day = int(day)
        self.event = event


def last_treated_day(conn, campaign_id: int, patient_id: int) -> Optional[int]:
    last = _recent(conn, campaign_id, patient_id)
    return last[0] if last else None


def _recent(conn, campaign_id, patient_id):
    """Batch 16 S-9 (Keeper Rulebook p. 72: therapy of a patient once a game month, whoever the analyst): day and id
    of the patient's latest course whose Sanity line was not reverted, when less than a game
    month before today; None otherwise, or when the campaign keeps no game days."""
    from cocbot.campaigns.sanity_day import GAME_DAY, current_day
    if not days_kept(conn, campaign_id):
        return None
    _, today = current_day(conn, campaign_id)
    rows = conn.execute("SELECT event_id, old_value FROM campaign_events WHERE campaign_id=? AND kind IN (?, ?) "
                        "AND investigator_id=? ORDER BY event_id DESC",
                        (campaign_id, TREAT_EVENT, FUMBLE_EVENT, patient_id)).fetchall()
    for ev, change in rows:
        san = conn.execute("SELECT reverted_by_event_id FROM campaign_events WHERE campaign_id=? AND investigator_id=? "
                           "AND kind='resource' AND field='san' AND event_id<? ORDER BY event_id DESC LIMIT 1",
                           (int(campaign_id), int(patient_id), int(ev))).fetchone()
        if change != "unchanged" and san is not None and san[0] is not None:
            continue                        # that Treat's Sanity was taken back: it does not count
        d = conn.execute("SELECT new_value FROM campaign_events WHERE campaign_id=? AND kind=? AND event_id<? "
                         "ORDER BY event_id DESC LIMIT 1", (int(campaign_id), GAME_DAY, int(ev))).fetchone()
        day = int(d[0]) if d is not None and str(d[0]).isdigit() else 0
        return (day, ev) if today - day < MONTH_DAYS else None
    return None


def _monthly(svc, cid, patient, confirmed):
    from cocbot.rulesets import PULP
    if svc.channel_rules(cid)[1].ruleset == PULP:
        return
    last = _recent(svc.conn, cid, patient.id)
    if last and confirmed != last[1]:
        day, event = last
        raise TreatAgain(Msg("b16s_psy_again", name=patient.name, day=day), day, event)


def record_failure(conn, actor, roll_id, patient_id, confirmed):
    """Inside the picker's transaction. A failed monthly attempt changes no score."""
    from cocbot.campaigns.service import CampaignService
    from cocbot.campaigns.standing import require_roll
    from cocbot.rolls.service import RollService
    roll = RollService(conn)._get(roll_id)
    if not offer_failure(conn, roll):
        raise InvalidState(Msg("fx17w_therapy_changed"))
    svc = CampaignService(conn)
    cid = roll.campaign_id
    svc.require_keeper(actor, cid)
    require_roll(conn, roll)
    if patient_id == roll.investigator_id:
        raise InvalidState(Msg("am_psy_self"))
    patient = svc.entry(actor, cid, patient_id).investigator
    _check_bar(conn, roll, patient)
    if permanently_insane(conn, cid, patient.id):
        raise InvalidState(Msg("sw_s_psy_permanent", name=patient.name))
    _monthly(svc, cid, patient, confirmed)
    svc._log(cid, actor, TREAT_EVENT, patient.id, "san", "unchanged", roll.subject_label, ref_id=roll_id)
    return patient.name


def _check_bar(conn, roll, patient) -> None:
    if barred(conn, roll.campaign_id, roll.investigator_id, patient.id):
        raise InvalidState(Msg("am_psy_barred", healer=roll.investigator_name or "?", name=patient.name))


def halved_hours(hours: int) -> int:
    """Half the hours, rounded up (ours: a temporary insanity of 1 hour stays 1)."""
    return max(1, (int(hours) + 1) // 2)


@dataclass(frozen=True)
class Halved:
    old: Optional[int]
    new: Optional[int]


def _halve_temporary(svc, actor_id: object, campaign_id: int, patient_id: int) -> Optional[Halved]:
    """The patient's temporary insanity held by the bot, its hours halved in its label (inside the caller's
    transaction). None means no mark. Unknown hours must be halved at the table."""
    r = svc.conn.execute("SELECT condition_id, label FROM campaign_conditions WHERE campaign_id=? AND investigator_id=? "
                         "AND bot_key='temporary' AND removed_at IS NULL ORDER BY condition_id DESC LIMIT 1",
                         (int(campaign_id), int(patient_id))).fetchone()
    if r is None:
        return None
    m = re.search(r"[0-9]+", r[1] or "")
    if m is None:
        return Halved(None, None)
    old = int(m.group(0))
    new = halved_hours(old)
    lang = "zh" if _CJK.search(r[1]) else "en"
    label = render("s2_cond_temporary", lang, hours=new)
    svc.conn.execute("UPDATE campaign_conditions SET label=? WHERE condition_id=?", (label, int(r[0])))
    svc._log(campaign_id, actor_id, HALVED_EVENT, patient_id, "hours", old, new, None, ref_id=int(r[0]))
    return Halved(old, new)


def permanently_insane(conn, campaign_id: int, patient_id: int) -> bool:
    """Sweep S, S8: the patient holds the bot's Permanently insane mark (standard 7e: no treatment helps, Keeper
    Rulebook p. 164)."""
    return conn.execute("SELECT 1 FROM campaign_conditions WHERE campaign_id=? AND investigator_id=? AND "
                        "bot_key='permanent' AND removed_at IS NULL", (int(campaign_id), int(patient_id))).fetchone() \
        is not None


@dataclass(frozen=True)
class Treated:
    result: object                  # cocbot.campaigns.quick_adjust.QuickResult
    roll: int                       # 1D3
    halved: Optional[Halved]
    healer: str
    ruleset: str


def treat(conn, user_id: object, channel_id: object, roll_id: int, patient_id: int, rng,
          anyway: Optional[int] = None) -> Treated:
    """Treat: the roll's success given to one other active participant, the roller as actor. Batch 16 S-9: in a
    standard 7e campaign that keeps game days, a patient treated less than a game month ago raises TreatAgain unless
    ``anyway`` names that treatment's event (the second press)."""
    from cocbot.campaigns.quick_adjust import quick_adjust
    from cocbot.rolls.service import RollService
    raw = RollService(conn)._get(int(roll_id))
    roll = as_psy(raw)                          # fix FX16 B-1: a combined roll's Psychoanalysis and the verdict
    if raw is not None and roll is None and getattr(raw, "combined", None) is not None:
        raise InvalidState(Msg("am_psy_not_success"))
    if roll is None or not _scope(roll) or str(roll.user_id) != str(user_id):
        raise NotFound(Msg("roll_not_found"))
    from cocbot.pulp.augment import succeeded     # batch 16 S-1: an augmented use's own result governs
    if not succeeded(conn, roll) or is_fumble(roll):
        raise InvalidState(Msg("am_psy_not_success"))
    recorded = recorded_patient(conn, roll)
    if treat_done(conn, roll.id) and recorded != int(patient_id):
        raise InvalidState(Msg("am_psy_done"))
    gain = 0
    change = {}
    got: List[Optional[Halved]] = [None]
    pulp: List[bool] = [True]

    def resolve(svc):
        nonlocal gain
        if treat_done(svc.conn, roll.id) and recorded_patient(svc.conn, roll) != int(patient_id):
            raise InvalidState(Msg("am_psy_done"))
        ctx = svc.context(user_id, channel_id)
        if ctx is None or ctx.campaign.id != roll.campaign_id or ctx.investigator.id != roll.investigator_id:
            raise InvalidState(Msg("nb_other_hero"))
        if int(patient_id) == roll.investigator_id:
            raise InvalidState(Msg("am_psy_self"))
        p = svc._participant(roll.campaign_id, int(patient_id))
        if p is None or p.status != "active":
            raise NotFound(Msg("not_in_campaign"))
        view = svc._view(p)
        _check_bar(svc.conn, roll, view)
        from cocbot.rulesets import PULP
        is_pulp = svc.channel_rules(roll.campaign_id)[1].ruleset == PULP
        pulp[0] = recorded is None and is_pulp
        if permanently_insane(svc.conn, roll.campaign_id, view.id):
            raise InvalidState(Msg("b14s_gain_refused" if is_pulp else "sw_s_psy_permanent", name=view.name))
        if recorded is None:
            _monthly(svc, roll.campaign_id, view, anyway)
        gain = int(rng.randint(1, GAIN_DIE))
        change["san"] = f"+{gain}"
        return ctx.campaign, view

    def after(svc, camp, inv, changes) -> None:
        if recorded is not None:
            svc._log(camp.id, user_id, LUCK_TREAT, inv.id, ref_id=roll.id, new=roll.id)
            return
        # A capped or fully halved result has no resource line to revert.
        svc._log(camp.id, user_id, TREAT_EVENT, inv.id, "san", None if changes and changes[0].applied else "unchanged",
                 roll.subject_label, ref_id=roll.id)
        if pulp[0]:                 # sweep S, S8: halving a temporary insanity is Pulp's (p. 38), not standard 7e's
            got[0] = _halve_temporary(svc, user_id, camp.id, inv.id)

    res = quick_adjust(conn, user_id, resolve, change, reason=roll.subject_label, after=after)
    return Treated(res, gain, got[0], roll.investigator_name or "?", res.ruleset)


@dataclass(frozen=True)
class Fumbled:
    result: Optional[object]
    roll: int                       # 1D6, or 0 when the bout prevented the loss
    healer: str
    healer_id: int


class BoutPending(InvalidState):
    def __init__(self, name, bout):
        super().__init__(Msg("fx17c2_therapy_question", name=name, bout=bout[1]))
        self.name, self.event = name, bout[0]


def apply_fumble(conn, keeper_id: object, roll_id: int, patient_id: int, rng, *, answer=None, anyway=None) -> Fumbled:
    """A Keeper settles the fumble, including any answer (bout event id, over) for this patient."""
    from cocbot.pulp.one_tx import one_tx
    with one_tx(conn) as tx:
        return _fumble(tx, keeper_id, roll_id, patient_id, rng, answer, anyway)


def _fumble(conn, keeper_id, roll_id, patient_id, rng, answer, anyway):
    from cocbot.campaigns.sanity_bouts import open_bout, end_bout
    from cocbot.campaigns.service import CampaignService
    from cocbot.campaigns.standing import require_roll
    from cocbot.campaigns.quick_adjust import quick_adjust
    from cocbot.rolls.service import RollService
    roll = as_psy(RollService(conn)._get(int(roll_id)), fumble=True)     # fix FX16 B-1b: its own fumble
    if roll is None or not _scope(roll) or not is_fumble(roll):
        raise NotFound(Msg("roll_not_found"))
    require_roll(conn, roll)
    svc = CampaignService(conn)
    if fumble_done(conn, roll.id):
        raise InvalidState(Msg("am_psy_done"))
    camp = svc.require_keeper(keeper_id, roll.campaign_id)
    if int(patient_id) == roll.investigator_id:
        raise InvalidState(Msg("am_psy_self"))
    view = svc.entry(keeper_id, roll.campaign_id, int(patient_id)).investigator
    _check_bar(conn, roll, view)
    _monthly(svc, camp.id, view, anyway)
    bout = open_bout(conn, camp.id, view.id)
    if answer is not None and (not bout or bout[0] != answer[0]):
        raise InvalidState(Msg("fx17c2_therapy_stale"))
    if bout and answer is None:
        raise BoutPending(view.name, bout)

    def after(svc, camp, inv, changes) -> None:
        svc._log(camp.id, keeper_id, FUMBLE_EVENT, inv.id, "san", None if changes and changes[0].applied else "unchanged",
                 roll.subject_label, ref_id=roll.id)
        svc._log(camp.id, keeper_id, BARRED_EVENT, inv.id, "healer", roll.investigator_name or "?",
                 str(int(roll.investigator_id)), None, ref_id=roll.id)

    if bout:
        if not answer[1]:
            after(svc, camp, view, ())
            return Fumbled(None, 0, roll.investigator_name or "?", int(roll.investigator_id))
        end_bout(conn, keeper_id, camp.id, view.id, bout[0])
    loss = int(rng.randint(1, LOSS_DIE))
    res = quick_adjust(conn, keeper_id, lambda _: (camp, view), {"san": f"-{loss}"}, reason=roll.subject_label, after=after,
                       rolled=True)            # fix FX16N, N-2: the bot rolled it, so Mythos Hardened halves it
    return Fumbled(res, loss, roll.investigator_name or "?", int(roll.investigator_id))


__all__ = ["BARRED_EVENT", "FUMBLE_EVENT", "Fumbled", "HALVED_EVENT", "Halved", "MONTH_DAYS", "SKILL", "TREAT_EVENT",
           "BoutPending", "TreatAgain", "Treated", "days_kept", "last_treated_day",
           "apply_fumble", "barred", "fumble_done", "halved_hours", "is_fumble", "offer_fumble", "offer_treat",
           "patients", "treat", "treat_done"]
