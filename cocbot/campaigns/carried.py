"""Batch 14, lane M: wound and insanity marks travel with the investigator (docs/PULP.md "Marks that travel").

The owner's decision (2026-12-19): the marks a campaign holds on a participant go with the investigator when its
membership there ends, and arrive in the next campaign it joins. One place holds them between campaigns (the table
carried_marks, migration 129); take() fills it when a membership ends, import_boxes() on a new draft from a PDF.
arrive() transfers the marks the joining campaign uses.

* What travels: the wound marks (Dead, Dying, Unconscious, and in standard 7e Major Wound and Stabilised), the
  insanities the bot set (temporary with its hours, indefinite, permanent) and every condition a Keeper typed (a phobia,
  a mania, anything else). What stays: Talents suspended by Amnesia (bound to rounds or a crisis in that campaign) and
  everything bound to the campaign's game day (Sanity lost today, the day's threshold), which is read from that
  campaign's history and is not a mark.
* take() removes the marks from the campaign it leaves (one history line, b14m_carried, names them), so a hero who
  leaves and rejoins the same campaign gets them back once, through arrive(), never twice.
* Fix run FX14M: a mark arrives as the mark it was. Each arrived row is tagged (campaign_conditions.carried, with what its
  state needs: a Major Wound's CON roll already made), and nothing at or after the join re-derives it: the join's
  reconcile runs before the marks arrive (it judges only marks the campaign held already), an arrived insanity is not
  one of the day's (sanity_day), an arrived Major Wound whose roll was made owes none (states_std.major_con_owed). Several
  marks of one kind all travel (two temporary insanities, two phobias). A mark the new campaign's ruleset does not use
  stays carried until a campaign that uses it. Outside a campaign the carried marks are the ones in force (in_force).
* arrive() sets each mark through the campaign's own writer, so everything that follows a mark follows it: a wound
  mark as the campaign's ruleset sets it (cocbot.pulp.states / states_std), an insanity as the day's rules set it
  (sanity_day._set, tied to the join line), a Keeper's condition as /keeper condition adds it. A mark already held there
  is not set twice. A sheet whose numbers contradict a mark (hit points above 0 beside Dying) gets the mark anyway, and
  the join note says the Keeper corrects it.
* Translation (ours): a Pulp campaign does not use Major Wound or Stabilised (Pulp Cthulhu p. 66): they are named and
  not set; they stay carried (fix run FX14M). A standard 7e campaign has no Dying without a Major Wound (Keeper Rulebook p. 120); a Pulp hero's Dying came
  from one hit of at least half the maximum, which is a Major Wound in 7e, so one is set beside it, and named.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Set, Tuple

from cocbot.i18n import Msg
from cocbot.pulp import states as S
from cocbot.rulesets import PULP

EVENT = "b14m_carried"          # the history line of the marks taken out of a campaign (new_value: their names)
INSANITIES = ("indefinite", "temporary", "permanent")
PULP_UNUSED = (S.MAJOR_WOUND, S.STABILISED)
TEMPORARY = "temporary"
CON_MADE = json.dumps({"con_made": 1})          # detail: a Major Wound whose CON roll was made (fix run FX14M)
# fix run FX14M, FM-4: the blank sheets' own boxes for the marks that have one (both sheets; "unconsious" as spelled)
PDF_BOXES = {S.MAJOR_WOUND: "attribute_major_wound_check", S.UNCONSCIOUS_ZERO: "attribute_unconsious_check",
             S.UNCONSCIOUS_CON: "attribute_unconsious_check", S.DYING: "attribute_dying_check",
             "temporary": "attribute_sanity_temporary_insanity_check",
             "indefinite": "attribute_sanity_indefinite_insanity_check"}
CONDITION_HEADS = {"phobia": ("phobia", "恐惧症", "恐懼症"), "mania": ("mania", "躁狂症", "狂躁症")}
PHOBIA_HEADS = tuple(head for heads in CONDITION_HEADS.values() for head in heads)
HARDENED = "mythos_hardened"                    # batch 16 N-4 (cocbot.campaigns.hardened.HARDENED)              # a typed condition naming one (a bout table's "Phobia: spiders"; ours)


@dataclass(frozen=True)
class Mark:
    label: str
    state_key: Optional[str] = None
    bot_key: Optional[str] = None
    detail: Optional[str] = None          # what the mark's state needs to arrive as it was (JSON), None: nothing
    mark_id: Optional[int] = None         # its carried_marks row, while carried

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
    contradicts: List[Mark] = field(default_factory=list)  # set, though the sheet's numbers say otherwise (FX14M)
    hp: Optional[int] = None
    san: Optional[int] = None

    @property
    def dead(self) -> bool:
        return any(m.state_key == S.DEAD for m in self.set)

    def __bool__(self) -> bool:
        return bool(self.set or self.not_used)


def travels(state_key: Optional[str], bot_key: Optional[str]) -> bool:
    if state_key is not None:
        return state_key in S.KEYS
    if bot_key is not None:
        return bot_key in INSANITIES or bot_key == HARDENED     # batch 16 N-4: Mythos Hardened travels too
    return True                     # a condition a Keeper typed


def held(conn, investigator_id: int, from_campaign_id: Optional[int] = None) -> List[Mark]:
    """The marks the investigator carries now (only those taken out of from_campaign_id, when given)."""
    sql = "SELECT label, state_key, bot_key, detail, mark_id FROM carried_marks WHERE investigator_id=?"
    args: list = [int(investigator_id)]
    if from_campaign_id is not None:
        sql += " AND from_campaign_id=?"
        args.append(int(from_campaign_id))
    return [Mark(r[0], r[1], r[2], r[3], int(r[4])) for r in conn.execute(sql + " ORDER BY mark_id", args)]


def in_force(conn, investigator_id: int) -> Tuple[Optional[int], List[Mark]]:
    """Fix run FX14M, rule 3: the marks that hold for this investigator now: (the campaign it plays in, that campaign's
    marks) for a participant, (None, the marks it carries) for an investigator in no campaign. The one question the
    rules marks enforce ask (no Sanity gain while Permanently insane, no treating oneself while Unconscious or Dying)."""
    from cocbot.campaigns.sheet_log import playing_campaign_id
    camp = playing_campaign_id(conn, investigator_id)
    if camp is None:
        return None, held(conn, investigator_id)
    rows = conn.execute("SELECT label, state_key, bot_key, carried FROM campaign_conditions WHERE campaign_id=? AND "
                        "investigator_id=? AND removed_at IS NULL ORDER BY condition_id",
                        (int(camp), int(investigator_id))).fetchall()
    return camp, [Mark(r[0], r[1], r[2], r[3]) for r in rows]


def arrived_held(conn, campaign_id: int, investigator_id: int) -> List[Mark]:
    """Fix run FX14M: the marks the campaign holds now that arrived with a join (campaign_conditions.carried)."""
    rows = conn.execute("SELECT label, state_key, bot_key, carried FROM campaign_conditions WHERE campaign_id=? AND "
                        "investigator_id=? AND removed_at IS NULL AND carried IS NOT NULL ORDER BY condition_id",
                        (int(campaign_id), int(investigator_id))).fetchall()
    return [Mark(r[0], r[1], r[2], r[3]) for r in rows]


def _detail(svc, campaign_id: int, investigator_id: int, state_key: Optional[str], carried_as: Optional[str]
            ) -> Optional[str]:
    """What a mark leaving the campaign needs to arrive as it was: a Major Wound whose CON roll was made (here, or
    in the campaign it came from) says so; anything else, what it arrived with."""
    if state_key == S.MAJOR_WOUND and not S._pulp(svc, campaign_id):
        from cocbot.pulp.states_std import major_con_owed
        return CON_MADE if major_con_owed(svc.conn, campaign_id, investigator_id) is None else None
    return carried_as if carried_as not in (None, "{}") else None


def names(marks: Sequence[Mark], lang: str, *, compact: bool = False) -> object:
    """The marks' names joined, in the reader's language (a dict of both for "both", as render takes it)."""
    if lang == "both":
        return {c: names(marks, c, compact=compact) for c in ("en", "zh")}
    out: List[str] = []
    for m in marks:
        n = m.label if compact and _phobia(m) else m.name(lang)
        if n not in out:
            out.append(n)
    return ("、" if lang == "zh" else ", ").join(out)


def import_boxes(conn, investigator_id: int, boxes: Sequence[str], hp: Optional[int]) -> Msg:
    """Inside the new draft's import transaction. Each box has one mark and no source campaign.
    Only Unconscious at zero HP clears on healing. A tick supplies no temporary insanity duration."""
    from cocbot.i18n import render
    unconscious = S.UNCONSCIOUS_ZERO if hp == 0 else S.UNCONSCIOUS_CON
    labels = {S.MAJOR_WOUND: "b16i_mark_major", unconscious: "b16i_mark_uncon", S.DYING: "b16i_mark_dying",
              TEMPORARY: "b16i_mark_temp", "indefinite": "b16i_mark_indef"}
    codes = []
    for key, code in labels.items():
        if PDF_BOXES[key] not in boxes:
            continue
        codes.append(code)
        conn.execute("INSERT INTO carried_marks (investigator_id, label, state_key, bot_key, detail) "
                     "VALUES (?, ?, ?, ?, ?)",
                     (investigator_id, S.LABELS.get(key) or render(code, "en"), key if key in S.KEYS else None,
                      key if key in INSANITIES else None, CON_MADE if key == S.MAJOR_WOUND else None))
    return Msg("fx18k_import_marks", marks={lang: sep.join(render(code, lang) for code in codes)
                                           for lang, sep in (("en", ", "), ("zh", "、"))})


def take(svc, campaign_id: int, investigator_id: int, actor_id: object) -> List[Mark]:
    """The membership ends (CampaignService._leave, inside its transaction): every travelling mark the campaign holds
    on the investigator goes into carried_marks and is removed from the campaign, with one history line naming them."""
    rows = svc.conn.execute("SELECT condition_id, label, state_key, bot_key, carried FROM campaign_conditions WHERE "
                            "campaign_id=? AND investigator_id=? AND removed_at IS NULL ORDER BY condition_id",
                            (int(campaign_id), int(investigator_id))).fetchall()
    out: List[Mark] = []
    for cond, label, state_key, bot_key, carried_as in rows:
        if not travels(state_key, bot_key):
            continue
        detail = _detail(svc, campaign_id, investigator_id, state_key, carried_as)
        svc.conn.execute("INSERT INTO carried_marks (investigator_id, from_campaign_id, label, state_key, bot_key, "
                         "detail) VALUES (?, ?, ?, ?, ?, ?)",
                         (int(investigator_id), int(campaign_id), label, state_key, bot_key, detail))
        svc.conn.execute("UPDATE campaign_conditions SET removed_by=?, removed_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                         "WHERE condition_id=?", (str(actor_id), int(cond)))
        out.append(Mark(label, state_key, bot_key))
    if out:
        # Keep the limited event space for names. History supplies the meanings in the reader's language.
        svc._log(campaign_id, actor_id, EVENT, investigator_id, "condition", None, names(out, "en", compact=True)[:200])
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
        # ours: that hit already knocked the hero out, so the Major Wound's CON roll is not owed in 7e (fix run FX14M)
        to_set.append(Mark(S.LABELS[S.MAJOR_WOUND], S.MAJOR_WOUND, detail=CON_MADE))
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
    done: List[int] = []                                   # the carried rows now set (or held) here
    for m in arrival.set:
        tag = m.detail or "{}"
        if m.state_key is not None:
            h = S.held(conn, campaign_id, investigator_id)
            unconscious = {S.UNCONSCIOUS_ZERO, S.UNCONSCIOUS_CON}
            if not (m.state_key in h or (m.state_key in unconscious and unconscious & set(h))):
                who = S._who(conn, campaign_id, investigator_id)    # else held here already; one Unconscious mark
                if pulp:
                    S._add(svc, campaign_id, investigator_id, m.state_key, actor_id, None, who)
                else:
                    states_std._add(svc, campaign_id, investigator_id, m.state_key, actor_id, None, who)
                _tag(conn, campaign_id, investigator_id, tag)
        elif m.bot_key == HARDENED:                 # batch 16 N-4: set as the bot sets it, once
            from cocbot.campaigns import hardened
            if not hardened.held(conn, campaign_id, investigator_id):
                hardened.add(svc, campaign_id, investigator_id, actor_id)
                _tag(conn, campaign_id, investigator_id, tag)
        elif m.bot_key is not None:
            # fix run FX14M, B-4: every temporary insanity arrives (each with its own hours); an indefinite or a
            # permanent one held here already (Sanity 0 at the join sets Permanent) is not set twice
            if m.bot_key == TEMPORARY or not conn.execute(
                    "SELECT 1 FROM campaign_conditions WHERE campaign_id=? AND investigator_id=? AND bot_key=? AND "
                    "removed_at IS NULL", (int(campaign_id), int(investigator_id), m.bot_key)).fetchone():
                if join_event is None:
                    continue                               # nothing to tie it to: it stays carried
                sanity_day._set(svc, actor_id, campaign_id, investigator_id, m.bot_key, m.label, int(join_event),
                                m.bot_key != TEMPORARY)
                _tag(conn, campaign_id, investigator_id, tag)
            elif join_event is not None:            # the join set it (Sanity 0): it arrived with the hero too
                conn.execute("UPDATE campaign_conditions SET carried=? WHERE carried IS NULL AND removed_at IS NULL AND "
                             "bot_key=? AND condition_id IN (SELECT CAST(old_value AS INTEGER) FROM campaign_events "
                             "WHERE kind=? AND ref_id=? AND old_value IS NOT NULL)",
                             (tag, m.bot_key, sanity_day.INSANITY, int(join_event)))
        else:
            cond = svc._insert_condition(campaign_id, investigator_id, m.label, actor_id, None, once=True)
            if cond is not None:
                conn.execute("UPDATE campaign_conditions SET carried=? WHERE condition_id=?", (tag, int(cond)))
        if m.mark_id is not None:
            done.append(m.mark_id)
    # fix run FX14M, A-3: a mark this ruleset does not use stays carried, for the next campaign that uses it
    conn.executemany("DELETE FROM carried_marks WHERE mark_id=?", [(i,) for i in done])
    _contradictions(svc, campaign_id, investigator_id, arrival)
    return arrival


def _tag(conn, campaign_id: int, investigator_id: int, tag: str) -> None:
    """The row a writer just inserted for this participant marked as arrived with the join (its detail)."""
    conn.execute("UPDATE campaign_conditions SET carried=? WHERE condition_id=(SELECT MAX(condition_id) FROM "
                 "campaign_conditions WHERE campaign_id=? AND investigator_id=?)",
                 (tag, int(campaign_id), int(investigator_id)))


def _contradictions(svc, campaign_id: int, investigator_id: int, arrival: Arrival) -> None:
    """Fix run FX14M, rule 3: the arrived marks the sheet's numbers contradict (Dying or the Unconscious of 0 hit points
    above 0; Permanently insane above 0 Sanity): set anyway, named on the join note for the Keeper to correct. Fix run
    FX14X, X-3: a wound mark is read against the marks now held by the states' own rule (S.fits), so Unconscious beside
    Stabilised at the 1 hit point First Aid gave (7e, K pp. 120-121) is not named."""
    from cocbot.campaigns.service import resource_value
    p = svc._participant(campaign_id, investigator_id)
    if p is None:
        return
    view = svc._view(p)
    hp, san = resource_value(view, "hp"), resource_value(view, "san")
    arrival.hp, arrival.san = hp, san
    h = S.held(svc.conn, campaign_id, investigator_id)
    pulp = svc.channel_rules(campaign_id)[1].ruleset == PULP
    for m in arrival.set:
        if (m.state_key in (S.DYING, S.UNCONSCIOUS_ZERO) and hp is not None and int(hp) > 0
                and not S.fits(svc, campaign_id, investigator_id, m.state_key, int(hp), h, pulp)) or \
                (m.bot_key == "permanent" and san is not None and int(san) > 0):
            arrival.contradicts.append(m)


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
        parts.append(Msg("fx14m_join_not_used", marks=names(arrival.not_used, "both")))
    if arrival.dead:
        parts.append(Msg("b14m_join_dead", name=arrival.name))
    if arrival.contradicts:                     # fix run FX14M: the mark arrived anyway; the Keeper corrects it
        parts.append(Msg("fx14m_join_contradicts", name=arrival.name, marks=names(arrival.contradicts, "both"),
                         hp="—" if arrival.hp is None else arrival.hp, san="—" if arrival.san is None else arrival.san))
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


def _phobia(m: Mark) -> bool:
    return m.state_key is None and m.bot_key is None and m.label.strip().lower().startswith(PHOBIA_HEADS)


def pdf_marks(conn, investigator_id: int) -> Tuple[Set[str], List[str], Optional[str]]:
    """Fix run FX14M, FM-4: the sheet PDF's marks (in_force: the campaign's for a participant, else the carried ones):
    (the sheet's check boxes to tick, the phobias and manias held as conditions for its Phobias and manias box, the
    story box's line naming the rest: Dead, Stabilised, Permanently insane, any other typed condition; None: none).
    Fix run FX14X, X-4: a temporary insanity ticks its box and is named on the line too, for its hours."""
    from cocbot.i18n import render
    camp, marks = in_force(conn, investigator_id)
    boxes = {PDF_BOXES[k] for m in marks for k in (m.state_key, m.bot_key) if k in PDF_BOXES}
    phobias = [m.label for m in marks if _phobia(m)]
    rest = [m for m in marks if not _phobia(m) and (m.bot_key == TEMPORARY or (m.state_key not in PDF_BOXES
                                                                             and m.bot_key not in PDF_BOXES))]
    if not rest:
        return boxes, phobias, None
    return boxes, phobias, render("b14m_pdf_marks" if camp is not None else "fx18k_pdf_carried", "en",
                                  marks=names(rest, "en"))


def pdf_line(conn, investigator_id: int) -> Optional[str]:
    """The sheet PDF's story-box line (English, as the PDF's other bot-written text): the marks in force that have no
    box of their own (pdf_marks); None when there are none."""
    return pdf_marks(conn, investigator_id)[2]


__all__ = ["Arrival", "EVENT", "Mark", "PDF_BOXES", "arrive", "arrived_held", "end_lines", "held", "import_boxes",
           "in_force", "leave_line", "names", "note", "pdf_line", "pdf_marks", "preview", "sheet_line", "take", "travels"]
