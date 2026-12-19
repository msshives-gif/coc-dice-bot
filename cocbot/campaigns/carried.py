"""Batch 14, lane M: wound and insanity marks travel with the investigator (docs/PULP.md "Marks that travel").

The owner's decision (2026-12-19): the marks a campaign holds on a participant go with the investigator when its
membership there ends, and arrive in the next campaign it joins. One place holds them between campaigns (the table
carried_marks, migration 129); take() fills it when a membership ends, arrive() empties it when the investigator joins.

* What travels: the wound marks (Dead, Dying, Unconscious, and in standard 7e Major Wound and Stabilised), the
  insanities the bot set (temporary with its hours, indefinite, permanent) and every condition a Keeper typed (a phobia,
  a mania, anything else). What stays: Talents suspended by Amnesia (bound to rounds or a crisis in that campaign) and
  everything bound to the campaign's game day (Sanity lost today, the day's threshold), which is read from that
  campaign's history and is not a mark.
* take() removes the marks from the campaign it leaves (one history line, b14m_carried, names them), so a hero who
  leaves and rejoins the same campaign gets them back once, through arrive(), never twice.
* arrive() sets each mark through the campaign's own writer, so everything that follows a mark follows it: a wound
  mark as the campaign's ruleset sets it (cocbot.pulp.states / states_std), an insanity as the day's rules set it
  (sanity_day._set, tied to the join line), a Keeper's condition as /keeper condition adds it. A mark already held there
  is not set twice. Then the join's reconcile (states.reconcile) judges the wound marks against the hit points now, as
  it does for any returning hero.
* Translation (ours): a Pulp campaign does not use Major Wound or Stabilised (Pulp Cthulhu p. 66): they are named and
  not set. A standard 7e campaign has no Dying without a Major Wound (Keeper Rulebook p. 120); a Pulp hero's Dying came
  from one hit of at least half the maximum, which is a Major Wound in 7e, so one is set beside it, and named.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

from cocbot.i18n import Msg
from cocbot.pulp import states as S
from cocbot.rulesets import PULP

EVENT = "b14m_carried"          # the history line of the marks taken out of a campaign (new_value: their names)
INSANITIES = ("indefinite", "temporary", "permanent")
PULP_UNUSED = (S.MAJOR_WOUND, S.STABILISED)


@dataclass(frozen=True)
class Mark:
    label: str
    state_key: Optional[str] = None
    bot_key: Optional[str] = None

    def name(self, lang: str) -> str:
        return S.condition_text(self.state_key, self.bot_key, self.label, lang)


@dataclass
class Arrival:
    """What arrive() did (or, from preview(), would do) for one investigator joining one campaign."""
    investigator_id: int
    name: str
    set: List[Mark] = field(default_factory=list)          # set here (or held here already)
    not_used: List[Mark] = field(default_factory=list)     # the campaign's ruleset has no such mark: not set
    added_major: bool = False                              # a Major Wound set beside a Pulp Dying (7e)

    @property
    def dead(self) -> bool:
        return any(m.state_key == S.DEAD for m in self.set)

    def __bool__(self) -> bool:
        return bool(self.set or self.not_used)


def travels(state_key: Optional[str], bot_key: Optional[str]) -> bool:
    if state_key is not None:
        return state_key in S.KEYS
    if bot_key is not None:
        return bot_key in INSANITIES
    return True                     # a condition a Keeper typed


def held(conn, investigator_id: int, from_campaign_id: Optional[int] = None) -> List[Mark]:
    """The marks the investigator carries now (only those taken out of from_campaign_id, when given)."""
    sql = "SELECT label, state_key, bot_key FROM carried_marks WHERE investigator_id=?"
    args: list = [int(investigator_id)]
    if from_campaign_id is not None:
        sql += " AND from_campaign_id=?"
        args.append(int(from_campaign_id))
    return [Mark(r[0], r[1], r[2]) for r in conn.execute(sql + " ORDER BY mark_id", args)]


def names(marks: Sequence[Mark], lang: str) -> object:
    """The marks' names joined, in the reader's language (a dict of both for "both", as render takes it)."""
    if lang == "both":
        return {c: names(marks, c) for c in ("en", "zh")}
    out: List[str] = []
    for m in marks:
        n = m.name(lang)
        if n not in out:
            out.append(n)
    return ("、" if lang == "zh" else ", ").join(out)


def take(svc, campaign_id: int, investigator_id: int, actor_id: object) -> List[Mark]:
    """The membership ends (CampaignService._leave, inside its transaction): every travelling mark the campaign holds
    on the investigator goes into carried_marks and is removed from the campaign, with one history line naming them."""
    rows = svc.conn.execute("SELECT condition_id, label, state_key, bot_key FROM campaign_conditions WHERE "
                            "campaign_id=? AND investigator_id=? AND removed_at IS NULL ORDER BY condition_id",
                            (int(campaign_id), int(investigator_id))).fetchall()
    out: List[Mark] = []
    for cond, label, state_key, bot_key in rows:
        if not travels(state_key, bot_key):
            continue
        svc.conn.execute("INSERT INTO carried_marks (investigator_id, from_campaign_id, label, state_key, bot_key) "
                         "VALUES (?, ?, ?, ?, ?)", (int(investigator_id), int(campaign_id), label, state_key, bot_key))
        svc.conn.execute("UPDATE campaign_conditions SET removed_by=?, removed_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                         "WHERE condition_id=?", (str(actor_id), int(cond)))
        out.append(Mark(label, state_key, bot_key))
    if out:
        svc._log(campaign_id, actor_id, EVENT, investigator_id, "condition", None, names(out, "en")[:200])
    return out


def _plan(marks: Sequence[Mark], pulp: bool) -> Tuple[List[Mark], List[Mark], bool]:
    """(to set, not used here, a Major Wound added beside Dying) for a campaign of this ruleset."""
    to_set: List[Mark] = []
    not_used: List[Mark] = []
    for m in marks:
        (not_used if pulp and m.state_key in PULP_UNUSED else to_set).append(m)
    keys = {m.state_key for m in to_set}
    added = not pulp and S.DYING in keys and S.MAJOR_WOUND not in keys
    if added:
        to_set.append(Mark(S.LABELS[S.MAJOR_WOUND], S.MAJOR_WOUND))
    return to_set, not_used, added


def _name_of(conn, investigator_id: int) -> str:
    r = conn.execute("SELECT name FROM investigators WHERE investigator_id=?", (int(investigator_id),)).fetchone()
    return r[0] if r else "?"


def preview(svc, campaign_id: int, investigator_id: int) -> Arrival:
    """What arrive() would set, read only (a Keeper's request screen, before approving)."""
    pulp = svc.channel_rules(campaign_id)[1].ruleset == PULP
    to_set, not_used, added = _plan(held(svc.conn, investigator_id), pulp)
    return Arrival(int(investigator_id), _name_of(svc.conn, investigator_id), to_set, not_used, added)


def arrive(svc, campaign_id: int, investigator_id: int, actor_id: object, join_event: Optional[int]) -> Arrival:
    """The investigator joins (CampaignService._activate, inside its transaction, before the join's reconcile): each
    carried mark is set through the campaign's own writer, unless held there already; then carried_marks is emptied."""
    from cocbot.campaigns import sanity_day
    from cocbot.pulp import states_std
    arrival = preview(svc, campaign_id, investigator_id)
    if not arrival:
        return arrival
    conn = svc.conn
    pulp = svc.channel_rules(campaign_id)[1].ruleset == PULP
    for m in arrival.set:
        if m.state_key is not None:
            h = S.held(conn, campaign_id, investigator_id)
            unconscious = {S.UNCONSCIOUS_ZERO, S.UNCONSCIOUS_CON}
            if m.state_key in h or (m.state_key in unconscious and unconscious & set(h)):
                continue                                   # held here already; one Unconscious mark, never two
            who = S._who(conn, campaign_id, investigator_id)
            if pulp:
                S._add(svc, campaign_id, investigator_id, m.state_key, actor_id, None, who)
            else:
                states_std._add(svc, campaign_id, investigator_id, m.state_key, actor_id, None, who)
        elif m.bot_key is not None:
            if conn.execute("SELECT 1 FROM campaign_conditions WHERE campaign_id=? AND investigator_id=? AND bot_key=? "
                            "AND removed_at IS NULL", (int(campaign_id), int(investigator_id), m.bot_key)).fetchone():
                continue                                   # held here already (Sanity 0 at the join sets Permanent)
            if join_event is not None:
                sanity_day._set(svc, actor_id, campaign_id, investigator_id, m.bot_key, m.label, int(join_event), True)
        else:
            svc._insert_condition(campaign_id, investigator_id, m.label, actor_id, None, once=True)
    conn.execute("DELETE FROM carried_marks WHERE investigator_id=?", (int(investigator_id),))
    return arrival


def note(arrival: Optional[Arrival], done: bool) -> Optional[Msg]:
    """The join note naming what arrived (done) or will arrive (a request not yet approved); None: nothing carried."""
    if not arrival:
        return None
    parts = []
    if arrival.set:
        parts.append(Msg("b14m_join_set" if done else "b14m_join_will_set", name=arrival.name,
                         marks=names(arrival.set, "both")))
    if arrival.added_major:
        parts.append(Msg("b14m_join_major_added", name=arrival.name))
    if arrival.not_used:
        parts.append(Msg("b14m_join_not_used", marks=names(arrival.not_used, "both")))
    if arrival.dead:
        parts.append(Msg("b14m_join_dead", name=arrival.name))
    return Msg("b14m_join_note", lines={c: " ".join(_local(p, c) for p in parts) for c in ("en", "zh")})


def _local(m: Msg, lang: str) -> str:
    from cocbot.i18n import localize
    return localize(m, lang)


def leave_line(conn, investigator_id: int, campaign_id: int, lang: str) -> Optional[str]:
    """The leave, remove or end post's line for one investigator: the marks it carries out of this campaign."""
    from cocbot.i18n import render
    marks = held(conn, investigator_id, campaign_id)
    if not marks:
        return None
    return render("b14m_leave_carries", lang, name=_name_of(conn, investigator_id), marks=names(marks, lang))


def end_lines(conn, campaign_id: int, lang: str) -> List[str]:
    """The end post's lines: each released investigator that carries marks out of the campaign."""
    ids = [int(r[0]) for r in conn.execute("SELECT DISTINCT investigator_id FROM carried_marks WHERE from_campaign_id=? "
                                           "ORDER BY investigator_id", (int(campaign_id),))]
    return [x for x in (leave_line(conn, i, campaign_id, lang) for i in ids) if x]


def sheet_line(conn, investigator_id: int, lang: str) -> Optional[Tuple[str, str]]:
    """The personal sheet's field (title, value) for the marks carried, read only; None when none."""
    from cocbot.i18n import label, render
    marks = held(conn, investigator_id)
    if not marks:
        return None
    return (label("b14m_sheet_title", lang, 256),
            render("b14m_sheet_value", lang, marks=names(marks, lang))[:1024])


def pdf_line(conn, investigator_id: int) -> Optional[str]:
    """The sheet PDF's line (English, as the PDF's other bot-written text): the marks the campaign it plays in holds,
    else the marks it carries; None when there are none."""
    from cocbot.campaigns.sheet_log import playing_campaign_id
    from cocbot.i18n import render
    camp = playing_campaign_id(conn, investigator_id)
    if camp is not None:
        rows = conn.execute("SELECT label, state_key, bot_key FROM campaign_conditions WHERE campaign_id=? AND "
                            "investigator_id=? AND removed_at IS NULL ORDER BY condition_id",
                            (int(camp), int(investigator_id))).fetchall()
        marks = [Mark(r[0], r[1], r[2]) for r in rows]
        return render("b14m_pdf_marks", "en", marks=names(marks, "en")) if marks else None
    marks = held(conn, investigator_id)
    return render("b14m_pdf_carried", "en", marks=names(marks, "en")) if marks else None


__all__ = ["Arrival", "EVENT", "Mark", "arrive", "end_lines", "held", "leave_line", "names", "note", "pdf_line",
           "preview", "sheet_line", "take", "travels"]
