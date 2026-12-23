"""What a return to the same campaign leaves out, and what a Keeper can ask again (docs/CAMPAIGNS.md).

Nothing is written at departure. Before the join line, previous_stay reads the earlier stay: this game day's
Sanity, a running bout, a typed INT roll still due, and the marks retired here, each paired with a mark of the
same kind the hero carries now. The pairing reads every carried mark, so a detour through another campaign keeps
it. A lookalike picked up elsewhere pairs too: right for a wound prompt, which asks about the hero as they are now,
and the reason nothing else is applied again.

After the marks arrive, offers looks at what the earlier stay left open. A wound prompt that still applies is
asked again by a Keeper's press, through the prompt's own view; refusal is the one reading of "still applies",
at the join and at the press. Everything else is a line saying what the Keeper does by hand, and its old question
is closed so that the waiting list does not show it.
"""
from collections import defaultdict

from engine.errors import CharacterError, InvalidState
from engine.storage.channel_links import linked_channel
from engine.storage.requests import current
from engine.text.i18n import Msg
from cocbot import event_kinds as ek
from cocbot.campaigns import (
    belief, carried, insanity_offers, questions, sanity_bouts, sanity_day as day, sanity_mythos, wounds,
)
from cocbot.campaigns.fatal_treatment import fatal_due
from cocbot.pulp import conscious, rules, states, states_std
from cocbot.pulp.table_effects import battered_to, insanity_hp
from cocbot.rulesets import PULP

# The prompts a Keeper can ask again: question kind -> action.
ASK = {"con.dying": "dying", "con.standard": "dying", "con.hourly": "hourly", "con.major": "major",
       "wake": "wake", "conscious": "conscious", "week": "week", "fatal.rule": "fatal"}
_KINDS = tuple(ASK) + ("mythos", "san.bout", "san.add", "san.talent", "recovery", "belief.first", "belief.luck",
                       "fatal.pick", "typed.zero", "damage.zero", "table.hit", "table", "rejoin")


def previous_stay(svc, cid, iid):
    db = svc.conn
    left = db.execute("SELECT max(event_id) FROM campaign_events WHERE campaign_id=? AND investigator_id=? "
                      "AND kind IN (?,?)", (cid, iid, ek.LEAVE, ek.REMOVE)).fetchone()[0]
    if not left:
        return None
    # take removes the live marks last, in condition order. Every carried mark counts,
    # wherever it was last carried from: a detour through another campaign keeps it.
    counts = defaultdict(int)
    for mark in carried.held(db, iid):
        counts[mark.state_key, mark.bot_key, mark.label] += 1
    old = {}
    if counts:
        for key, state, bot, label in db.execute(
                "SELECT condition_id,state_key,bot_key,label FROM campaign_conditions WHERE campaign_id=? "
                "AND investigator_id=? AND removed_at IS NOT NULL ORDER BY removed_at DESC,condition_id DESC",
                (cid, iid)):
            if counts[state, bot, label]:
                counts[state, bot, label] -= 1
                old[key] = state, bot, label
    # The day as the sheet shows it now: this stay's losses (an earlier return named the ones before).
    return day.day_state(db, cid, iid), sanity_bouts.open_bout(db, cid, iid), day.int_due(db, cid, iid), old


def _arrivals(svc, cid, iid, old):
    fresh = defaultdict(list)
    for mark in svc.conditions(cid, iid):
        fresh[mark.state_key, mark.bot_key, mark.label].append(mark.id)
    return {key: fresh[old[key]].pop(0) for key in sorted(old) if fresh[old[key]]}


def _source_mark(db, q):
    """The old mark behind a question, including a repeat bout from an earlier insanity."""
    data, event = q["snapshot"]["data"] or {}, q["event_id"]
    if q["kind"] == "recovery":
        return data["mark"]["id"]
    if q["kind"] == "fatal.rule":
        return data["people"][str(q["investigator_id"])][1]["condition_id"]
    if q["kind"] == "table":
        return data.get("mark")
    if q["kind"] in ("mythos", "san.add", "san.talent", "san.bout"):
        rows = db.execute("SELECT CAST(old_value AS INTEGER) FROM campaign_events WHERE campaign_id=? "
                          "AND investigator_id=? AND kind=? AND (event_id=? OR ref_id=? OR (? AND event_id<?)) "
                          "ORDER BY event_id DESC", (q["campaign_id"], q["investigator_id"], ek.SANITY_INSANITY,
                                                     event, event, q["kind"] == "san.bout", event)).fetchall()
        return [key for key, in rows]
    return q["condition_id"]


def refusal(svc, cid, inv, action, prior, condition, source):
    """Why asking this prompt again would not give what the hero would get now (a Msg), or None. Read when the
    return is announced and again at the press, so a control the warning offers is one that works."""
    db, iid, name = svc.conn, inv.id, inv.name
    settings = svc.channel_rules(cid)[1]
    pulp = settings.ruleset == PULP
    mark = next((m for m in svc.conditions(cid, iid) if m.id == condition), None)
    if mark is None:
        return Msg("rejoin_gone")
    held = states.held(db, cid, iid)
    if mark.state_key and not states.fits(svc, cid, iid, mark.state_key, inv.hp, held, pulp):
        return Msg("rejoin_changed")
    if action == "fatal":
        if db.execute("SELECT 1 FROM questions WHERE kind='fatal.rule' AND roll_id=? AND status='open'",
                      (prior["roll_id"],)).fetchone():
            return Msg("rejoin_newer")
        return None if fatal_due(db, prior["roll_id"], iid) else Msg("rejoin_changed")
    # The same prompt for this mark, asked since the return (by this control or by play), answers it.
    newer = db.execute("SELECT status FROM questions WHERE condition_id=? AND kind!='rejoin' "
                       "AND (kind=? OR (kind IN ('con.standard','con.dying') AND ?='dying')) "
                       "AND status IN ('open','answered') AND (?!='week' OR event_id=?) ORDER BY status DESC",
                       (condition, prior["kind"], action, action, source)).fetchone()
    if newer:
        return Msg("rejoin_newer" if newer[0] == "open" else "rejoin_done")
    if action == "avoid" and not (pulp and states.avoid_offered(db, cid, iid)):
        return Msg("rejoin_no_avoid")
    if action == "major" and (not states_std.con_due(held) or states_std.major_con_owed(db, cid, iid) is None
                              or not inv.hp):
        return Msg("s3_con_not_due", name=name)
    if action == "conscious":
        if not (pulp or settings.luck_spending):
            return Msg("rejoin_changed")
        return conscious.gone_in(db, cid, iid, name)
    if action == "wake":
        return conscious.wake_refusal(db, cid, iid, (prior["snapshot"]["data"] or {}).get("since") or 0, name)
    if action == "week":
        try:
            wounds.check_recovery(db, inv.owner_user_id, cid, source, iid)
        except CharacterError as exc:
            return exc.args[0]
    return None


def _day_count(svc, cid, inv, join, earlier):
    """The two counts a Keeper weighs after a return (the counting itself is sanity_day's): what the bot counts
    against from the join line on, and the threshold of the whole game day (from the campaign's day marker, with what
    was lost of it already). Without a recorded start for the day, the previous count's start, called that."""
    db, iid, name = svc.conn, inv.id, inv.name
    now = day.day_state(db, cid, iid)
    if not now.threshold:
        return None
    held = any(m.bot_key == day.INDEFINITE for m in svc.conditions(cid, iid))
    count = Msg("rejoin_count_held" if held else "rejoin_count_marks", name=name, now=now.start_san,
                now_fifth=now.threshold)
    whole = day.first_count(db, cid, iid, join)
    if whole is None or not whole.threshold:
        first = Msg("rejoin_previous_count", start=earlier.start_san, fifth=earlier.threshold)
    elif whole.lost:
        first = Msg("rejoin_first_count_lost", start=whole.start_san, fifth=whole.threshold, day_lost=whole.lost)
    else:
        first = Msg("rejoin_first_count", start=whole.start_san, fifth=whole.threshold)
    return dict(count=count, first=first)


def offers(svc, cid, inv, actor, join, previous):
    """The rejoin questions (one per prompt a Keeper can ask again) and the lines for the rest."""
    if not previous:
        return ()
    db, iid, name = svc.conn, inv.id, inv.name
    earlier, running, int_loss, old = previous
    marks = _arrivals(svc, cid, iid, old)
    settings = svc.channel_rules(cid)[1]
    pulp = settings.ruleset == PULP
    asks, lines = {}, []

    def say(code, **params):
        msg = Msg(code, **params)
        if msg not in lines:
            lines.append(msg)

    def close(q):
        if q["status"] == "open":
            questions.finish(db, q["question_id"], "stale", actor, "rejoin")

    def ask(action, q, condition, source=None):
        source = q["event_id"] if source is None else source
        why = refusal(svc, cid, inv, action, q, condition, source)
        if why and action == "avoid":
            say("rejoin_no_avoid")
        elif not why:
            identity = q["roll_id"] if action == "fatal" else source if action == "week" else condition
            asks.setdefault((action, identity), (condition, dict(action=action, name=name, source=source,
                                                                 question=q["question_id"])))

    def retired(condition):
        return db.execute("SELECT 1 FROM campaign_conditions WHERE condition_id=? AND removed_at IS NOT NULL",
                          (condition,)).fetchone()

    def battered(condition, rolled):
        """(HP when that insanity began, or at the roll without a record; what Battered leaves)."""
        start = insanity_hp(db, cid, iid, condition, rolled)
        start = rolled if start is None else start
        return start, battered_to(start, inv.hp or 0)

    if earlier.threshold and (earlier.lost or earlier.start_san != inv.san):
        count = _day_count(svc, cid, inv, join, earlier)
        if count:
            if earlier.lost:
                say("rejoin_day", lost=earlier.lost, **count)
            else:
                say("rejoin_start", **count)
    if running:
        say("rejoin_running")
    if int_loss:
        typed = day.int_due(db, cid, iid) == int_loss
        posted = db.execute("SELECT 1 FROM questions WHERE kind='int' AND event_id=? AND status='open'",
                            (int_loss,)).fetchone()
        if typed or posted:
            say("rejoin_int_waiting" if typed else "rejoin_int", loss=day.shock_loss(db, int_loss))
    if pulp and db.execute(
            "SELECT 1 FROM pulp_events p JOIN campaign_events e ON e.event_id=? WHERE p.campaign_id=? "
            "AND p.investigator_id=? AND p.kind='heal' AND json_extract(p.detail_json,'$.heal_kind')='natural' "
            "AND utc_epoch(p.created_at)>=utc_epoch(e.created_at) AND utc_epoch(p.created_at)<"
            "(SELECT utc_epoch(created_at) FROM campaign_events WHERE event_id=?)",
            (earlier.start_event, cid, iid, join)).fetchone():
        say("rejoin_natural")
    period = day.current_day(db, cid)[0]
    marks_now = {m.id: m for m in svc.conditions(cid, iid)}
    horrors = set()
    rows = db.execute(
        "SELECT question_id FROM questions WHERE campaign_id=? AND (investigator_id=? OR kind='fatal.pick') "
        "AND (status='open' OR (kind='mythos' AND status='answered')) "
        f"AND kind IN ({','.join('?' for _ in _KINDS)}) ORDER BY question_id", (cid, iid, *_KINDS)).fetchall()
    for key, in rows:
        q = questions.get(db, key)
        kind, event, data = q["kind"], q["event_id"], q["snapshot"]["data"] or {}
        if kind == "rejoin":
            # An earlier return's control: ask its prompt again for the mark that came back this time.
            close(q)
            if data.get("question") and q["condition_id"] in marks:
                ask(data["action"], questions.get(db, data["question"]), marks[q["condition_id"]], data["source"])
            continue
        if kind in ("typed.zero", "damage.zero", "table.hit"):
            if questions.changed_injury(db, q):
                say("rejoin_damage" if kind == "damage.zero" else "rejoin_zero")
                close(q)
            continue
        if kind == "fatal.pick":
            if (str(iid) in data["people"] and data["people"][str(iid)][1]["condition_id"] in marks
                    and fatal_due(db, q["roll_id"], iid)):
                say("rejoin_patient")
            continue
        if kind in ("belief.first", "belief.luck"):
            close(q)
            if event > period and not inv.believer and day.loss_left(db, event) and not svc.later_belief(iid, event):
                say("rejoin_belief", name=name, cost=belief.encounter_cost(db, cid, inv, event))
            continue
        before = _source_mark(db, q)
        before = next((k for k in before if k in old), None) if isinstance(before, list) else before
        mark = marks.get(before)
        if kind in ASK:
            # The prompt for a retired mark is closed (its snapshot kept for the re-offer): a press on it says so.
            if kind == "fatal.rule" or before in old:
                close(q)
            if mark:
                ask("avoid" if data.get("dead") else ASK[kind], q, mark)
            continue
        if kind == "table":
            # Battered only: Apply reads the insanity it was rolled for, which left with the hero.
            if data.get("hp") is not None and retired(before):
                close(q)
                start, to = battered(before, data["hp"])
                if mark and (inv.hp or 0) > to:
                    say("rejoin_battered", name=name, hp=to, start=start)
            continue
        if mark or (kind == "recovery" and retired(before)):
            close(q)
        if not mark:
            continue
        if kind == "recovery":
            if insanity_offers.recovery_open(db, cid, inv, marks_now.values(), before, old[before][1],
                                             data["period"], data["removed"]):
                say("rejoin_recovery", name=name)
        elif kind == "san.bout":
            if not sanity_bouts.bout_rolled(db, event) and day.loss_left(db, event):
                say("rejoin_san_bout", name=name)
                # A bout rolled by hand reads the insanity from the return, not from its onset.
                start, to = battered(before, inv.hp)
                if inv.hp is not None and start != inv.hp:
                    say("rejoin_bout_hp", name=name, hp=min(to, inv.hp), start=start)
        elif kind == "san.add":
            if data["key"] not in inv.talents:
                say("rejoin_san_add", talent=rules.insane_talents()[data["key"]].name)
        elif kind in ("mythos", "san.talent"):
            if (kind == "mythos" and q["status"] == "open" and not sanity_mythos.same_loss_gain(db, event)
                    and not db.execute("SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=?",
                                       (ek.SANITY_MYTHOS, event)).fetchone()):
                loss = db.execute("SELECT ref_id FROM campaign_events WHERE event_id=?", (event,)).fetchone()[0]
                horrors.add(day.shock_events(db, loss)[0] if loss else event)
                if len(horrors) == 1 and sanity_mythos.next_gain(db, iid) == sanity_mythos.MYTHOS_FIRST:
                    say("rejoin_mythos_first", gain=sanity_mythos.MYTHOS_FIRST,
                        extra=sanity_mythos.MYTHOS_FIRST - sanity_mythos.MYTHOS_LATER)
                else:
                    say("rejoin_mythos", gain=sanity_mythos.MYTHOS_LATER)
            if pulp and inv.is_pulp and insanity_offers.draw_open(db, event):
                say("rejoin_talent", name=name)

    request = current.get()
    channel = request.channel if request else next(iter(svc.linked_channels(cid)), None)
    result = []
    counts = defaultdict(int)
    for action, _ in asks:
        counts[action] += 1
    for condition, data in asks.values():
        if counts[data["action"]] > 1:
            data["number"] = questions.get(db, data["question"])["roll_id"] if data["action"] == "fatal" \
                else data["source"]
        key = questions.ask(db, "rejoin", dict(data=data, prompt=None), "keeper", campaign=cid, investigator=iid,
                            condition=condition, event=join, channel=channel)
        result.append(questions.get(db, key))
    if not result and not lines:
        return ()
    return (Msg("rejoin_warning", name=name), *result, *lines)


def validate(db, q):
    """A Keeper's control on a join post works only for that stay, that mark and a channel still the campaign's."""
    cid, iid = q["campaign_id"], q["investigator_id"]
    latest = db.execute("SELECT max(event_id) FROM campaign_events WHERE campaign_id=? AND investigator_id=? "
                        "AND kind IN (?,?,?)", (cid, iid, ek.JOIN, ek.LEAVE, ek.REMOVE)).fetchone()[0]
    if latest != q["event_id"]:
        raise InvalidState(Msg("rejoin_left"))
    if q["condition_id"] is not None and not db.execute(
            "SELECT 1 FROM campaign_conditions WHERE condition_id=? AND removed_at IS NULL",
            (q["condition_id"],)).fetchone():
        raise InvalidState(Msg("rejoin_gone"))
    link = linked_channel(db, q["channel_id"]) if q["channel_id"] is not None else None
    if not link or int(link[0]) != int(cid):
        raise InvalidState(Msg("rejoin_channel"))
