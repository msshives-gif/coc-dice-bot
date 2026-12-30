"""Shared attempts (core pp. 187–191, 196, 220). Every roll stays a normal journal test."""
import json
from typing import NamedTuple

from engine.table import shown_ids
from engine.storage.channel_links import linked_channel
from engine.storage.one_tx import one_tx
from engine.table import audience, results
from engine.table.campaigns import Membership
from engine.table.journal import Line
from engine.table.outcomes import refuse as refused
from engine.table.records import About, Need, Outcome, Version
from engine.text.i18n import render
from engine.text.post_text import escape_markdown

from imbot import cast, influence, rules
from imbot.content import content, find_name
from imbot.subjects import resolve_subject


class Task(NamedTuple):
    id: int
    character: int
    campaign: int | None
    channel: str
    opener: str
    name: str
    subject: str
    difficulty: str
    modifier: int
    needed: int
    total: int
    attempts: int
    maximum: int | None
    pace: str
    state: str
    post: str | None


def read(tx, number):
    row = tx.execute("SELECT * FROM im_tasks WHERE task_id=?", (number,)).fetchone()
    return Task(*row) if row else None


def remember(conn, task, post):
    with one_tx(conn) as tx:
        tx.execute("UPDATE im_tasks SET post=? WHERE task_id=? AND post IS NULL", (post, task))


def update(tx, event):
    raw, = tx.execute("SELECT lines FROM events WHERE event_id=?", (event,)).fetchone()
    line = json.loads(raw)[0]
    tests = [n for n, in tx.execute("SELECT test_id FROM im_attempts WHERE event_id=? ORDER BY test_id", (event,))]
    return read(tx, line["row"]), tests


def latest(tx, task):
    raw, = tx.execute("SELECT lines FROM events WHERE kind='extended' AND character_id=? "
                      "AND json_extract(lines,'$[0].row')=? ORDER BY event_id DESC LIMIT 1",
                      (task.character, task.id)).fetchone()
    return json.loads(raw)[0]["new"]


def eligible(tx, sheet, actor, campaign):
    if campaign:
        return cast.eligible(tx, campaign, sheet)
    return bool(tx.execute("""
        SELECT 1 FROM live_characters JOIN im_sheets USING(character_id)
        WHERE character_id=? AND owner=? AND variant='im' AND finished=1
    """, (sheet, actor)).fetchone() and not Membership(tx).participations(sheet))


def here(tx, channel):
    link = linked_channel(tx, channel)
    return link[0] if link else None


def available(tx, task, actor, channel, *, manage=False, former=False):
    if not task or task.channel != str(channel) or here(tx, channel) != task.campaign:
        return False
    if former and task.campaign and audience.is_gm(tx, task.campaign, actor):
        return True
    if not eligible(tx, task.character, actor, task.campaign):
        return False
    if not task.campaign:
        return task.opener == actor
    return audience.is_gm(tx, task.campaign, actor) or (
        not manage and any(owner == actor == player for _, _, owner, player, *_ in cast.sheets(tx, task.campaign)))


def opened(tx, actor, channel, sheet=None, *, former=False):
    rows = tx.execute("SELECT * FROM im_tasks WHERE state='open' AND channel=? "
                      "AND (? IS NULL OR character_id=?) ORDER BY task_id DESC", (str(channel), sheet, sheet))
    tasks = (Task(*row) for row in rows)
    return [task for task in tasks if available(tx, task, actor, channel, former=former)]


def active(tx, campaign, character=None):
    return [Task(*row) for row in tx.execute(
        "SELECT * FROM im_tasks WHERE campaign_id=? AND state='open' "
        "AND (? IS NULL OR character_id=?) ORDER BY task_id", (campaign, character, character))]


def campaign_waiting(tx, campaign):
    return [n for n, in tx.execute("""
        SELECT test_id FROM im_attempts JOIN im_tasks USING(task_id)
        WHERE campaign_id=? AND state='open' AND event_id IS NULL ORDER BY test_id""", (campaign,))]


def attempt(call, options, contest):
    number, turn = options.pop("task")
    if contest is not None:
        return refused("ext_opposed")
    if not call.character or options.keys() & {"concealed", "due", "care", "corruption", "target", "weapon"}:
        return refused("ext_public")
    task = read(call.tx, number)
    if (not available(call.tx, task, call.actor, call.channel) or task.campaign != call.campaign
            or not eligible(call.tx, call.character, call.actor, task.campaign)
            or not task.campaign and call.character != task.character):
        return refused("ext_missing")
    if task.state != "open":
        return ended(task)
    if turn != task.attempts:
        return refused("ext_changed")
    pending = call.tx.execute("""
        SELECT test_id FROM im_attempts JOIN tests USING(test_id)
        WHERE task_id=? AND event_id IS NULL AND character_id=?
    """, (number, call.character)).fetchone()
    if pending:
        return refused("ext_wait", test=shown_ids.shown(call.tx, pending[0]))
    if options.get("difficulty") is None:
        options["difficulty"] = task.difficulty
    options["modifier"] = options.get("modifier", 0) + task.modifier
    return task


def attach(call, task, test):
    call.tx.execute("INSERT INTO im_attempts(test_id,task_id) VALUES (?,?)", (test, task.id))


def task_level(tx, test, version, final):
    if answer := influence.shared(tx, test, version):
        return rules.Level(answer["sl"], answer["passed"])
    return final


def contribution(final):
    # Preserve the pass/fail distinction for both signed zeroes (p. 190).
    return max(1, final.score) if final.passed else min(-1, final.score)


def state(task):
    return render("ext_state_" + task.state)


def ended(task):
    return refused("ext_ended", id=task.id, state=state(task))


def roll_line(tx, test, version, final):
    row = tx.execute("SELECT task_id,event_id,contribution,running,goal,outcome FROM im_attempts WHERE test_id=?",
                     (test,)).fetchone()
    if not row:
        # A lead deletion cascades through the attempt table. Its signed
        # cancellation still identifies each discarded test by version.
        closed = tx.execute("""
            SELECT json_extract(e.lines,'$[0].row'), e.reason
            FROM event_causes c JOIN events e USING(event_id)
            WHERE c.kind='test' AND c.record_id=? AND c.version=?
              AND e.kind='extended' AND e.campaign_id IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM characters WHERE character_id=e.character_id)
              AND e.authority='owner'
        """, (test, version)).fetchone()
        if closed:
            return render("retire_discarded", task=closed[0], name=escape_markdown(closed[1]))
        return
    number, event, delta, total, goal, outcome = row
    task = read(tx, number)
    name = escape_markdown(task.name)
    if event is not None and delta is None:
        return render("ext_void", id=number, name=name, total=total, needed=goal, state=render("ext_state_" + outcome))
    level = task_level(tx, test, version, final)
    if event is None:
        delta = contribution(level)
        line = render("ext_preview", id=number, name=name, delta=delta, total=task.total,
                      needed=task.needed, who=render("ext_gm" if task.campaign else "ext_owner"))
    else:
        line = render("ext_counted", id=number, name=name, delta=delta,
                      total=total, needed=goal, state=render("ext_state_" + outcome))
    if level.score == 0:
        line += " " + render("ext_marginal", zero=str(level), delta=delta)
    return line


def pending_rolls(tx, task):
    return tx.execute("""
        SELECT test_id,label FROM im_attempts JOIN tests USING(test_id)
        WHERE task_id=? AND event_id IS NULL ORDER BY test_id""", (task.id,))


def waiting(tx, task, now):
    for test, label in pending_rolls(tx, task):
        result = results.read_result(tx, About("test", test), now)
        delta = (contribution(task_level(tx, test, result.version, result.detail.final))
                 if result.detail and not result.closed else None)
        yield test, label, result.version, delta


def private_counts(tx, event):
    return [n for n, in tx.execute("""
        SELECT test_id FROM im_attempts JOIN im_influence_requests i USING(test_id)
        JOIN event_causes c USING(event_id)
        WHERE event_id=? AND contribution IS NOT NULL AND status='private'
          AND c.kind='test' AND c.record_id=i.test_id AND c.version=i.version
        ORDER BY test_id""", (event,))]


def card(tx, task, action=""):
    former = task.campaign and not cast.eligible(tx, task.campaign, task.character)
    if former:
        character = render("ext_former")
    else:
        character, = tx.execute("SELECT name FROM characters WHERE character_id=?", (task.character,)).fetchone()
    lines = [render("ext_title", id=task.id, name=escape_markdown(task.name), character=escape_markdown(character),
                    sheet=task.character, total=task.total, needed=task.needed, state=state(task)),
             render("ext_terms", subject=escape_markdown(task.subject), difficulty=task.difficulty,
                    modifier=task.modifier, attempts=task.attempts, limit=f"/{task.maximum}" if task.maximum else "",
                    pace=escape_markdown(task.pace) or render("ext_clock"))]
    if action:
        lines.append(action)
    if task.state == "open" and former:
        lines.append(render("ext_departed"))
    elif task.state == "open":
        lines.extend((render("ext_next" if task.campaign else "ext_solo", id=task.id, who=render("ext_gm")),
                      render("ext_failure"), render("ext_manual")))
    return "\n".join(lines)


def listing(tx, tasks, now):
    page = [(task, list(waiting(tx, task, now))) for task in tasks]
    shown = shown_ids.shown_many(tx, (n for _, pending in page for n, *_ in pending))
    return "\n\n".join("\n".join(_lines(tx, task, pending, shown)) for task, pending in page)


def _lines(tx, task, pending, shown):
    yield card(tx, task)
    for test, label, _, delta in pending:
        yield (render("ext_pending", test=shown[test], subject=escape_markdown(label), delta=delta)
               if delta is not None else render("ext_unreadable"))


def _open(call, data):
    name, pace = data["name"].strip(), data["pace"].strip()
    difficulty = find_name(content().difficulties, data["difficulty"])
    if (not name or not name.isprintable() or len(name) > 60 or len(pace) > 80 or pace and not pace.isprintable()
            or not difficulty or data["needed"] < 1 or data["maximum"] is not None and data["maximum"] < 1):
        return refused("ext_bad")
    subject = resolve_subject(call, data["subject"], call.character, None, "check")
    if isinstance(subject, Outcome):
        return subject
    number = call.tx.execute("""
        INSERT INTO im_tasks(character_id,campaign_id,channel,opener,name,subject,difficulty,modifier,needed,maximum,pace)
        VALUES (?,?,?,?,?,?,?,?,?,?,?)""", (call.character, call.campaign, call.channel, call.actor, name, subject.label,
                                            difficulty, data["modifier"], data["needed"], data["maximum"], pace)).lastrowid
    return read(call.tx, number)


def _outcome(task):
    if task.total >= task.needed:
        return "complete"
    if task.total < 0:
        return "negative"
    if task.maximum and task.attempts >= task.maximum:
        return "exhausted"
    return "open"


def references(tx, numbers, *, shown=None):
    numbers = tuple(numbers)
    if shown is None:
        shown = shown_ids.shown_many(tx, numbers)
    return ", ".join(f"#{shown[n]}" for n in numbers)


def _discard(call, task):
    return tuple((n, label, v, None) for n, label, v, _ in waiting(call.tx, task, call.now))


def cancel_lead(call, task):
    cancelled = task._replace(state="cancelled")
    pending = _discard(call, cancelled)
    return _save(call, cancelled, state(cancelled), pending, closing_campaign=task.campaign)


def archive(call, tasks):
    closing = [(task._replace(state="closed"), _discard(call, task)) for task in tasks]
    shown = shown_ids.shown_many(call.tx, (n for _, pending in closing for n, *_ in pending))
    return [_save(call, task, render("ext_archive"), pending, shown=shown) for task, pending in closing]


def change(call, data):
    tx, op = call.tx, data["op"]
    closing = op in ("close", "cancel")
    if (here(tx, call.channel) != call.campaign
            or not closing and not eligible(tx, call.character, call.actor, call.campaign)
            or call.campaign and call.authority not in audience.gm_roles()):
        return refused("ext_denied")
    pending = ()
    if op == "open":
        task = _open(call, data)
        if isinstance(task, Outcome):
            return task
        action = render("ext_opened")
    else:
        task = read(tx, data["task"])
        if (not available(tx, task, call.actor, call.channel, manage=True, former=closing)
                or task.character != call.character or task.campaign != call.campaign):
            return refused("ext_missing")
        if task.state != "open":
            return ended(task)
        amount = data.get("amount")
        if op == "exclude":
            pending = tuple((n, label, v, None) for n, label, v, _ in waiting(tx, task, call.now)
                            if n == data.get("number"))
            if not pending or amount is not None:
                return refused("ext_wrong_roll")
            action = render("ext_excluded", test=shown_ids.shown(tx, data["number"]))
        elif data.get("number") is not None:
            return refused("ext_wrong_roll")
        elif op == "count":
            pending = tuple(waiting(tx, task, call.now))
            if not pending:
                return refused("ext_no_rolls")
            if any(delta is None for *_, delta in pending):
                return refused("ext_unreadable")
            labels = shown_ids.shown_many(tx, (n for n, *_ in pending))
            for n, _, version, _ in pending:
                ask = influence.latest(tx, n)
                if ask and ask.version == version and ask.status == "waiting":
                    return refused("ext_influence", test=labels[n])
            net = sum(delta for *_, delta in pending)
            rolls = ", ".join(render("ext_part", test=labels[n], delta=d) for n, _, _, d in pending)
            action = render("ext_accepted", rolls=rolls, delta=net)
            task = task._replace(total=task.total + net, attempts=task.attempts + 1)
        elif op in ("correct", "goal", "limit") and type(amount) is int and (
                op == "correct" or amount > 0 or op == "limit" and amount == 0):
            field = {"correct": "total", "goal": "needed", "limit": "maximum"}[op]
            old = getattr(task, field)
            new = None if op == "limit" and amount == 0 else amount
            action = render("ext_edited", action=render("ext_" + op), old=old if old is not None else render("ext_none"),
                            new=new if new is not None else render("ext_none"))
            task = task._replace(**{field: new})
        elif closing and amount is None:
            task = task._replace(state="closed" if op == "close" else "cancelled")
            action = state(task)
        else:
            return refused("ext_amount")
        if task.state == "open":
            task = task._replace(state=_outcome(task))
        if task.state != "open" and op != "count":
            pending = _discard(call, task)
            if not call.confirmed:
                warning = (render("ext_will_discard", rolls=references(tx, (n for n, *_ in pending)))
                           if pending else render("ext_no_discard"))
                question = render("ext_confirm_end" if closing else "ext_confirm",
                                  id=task.id, name=escape_markdown(task.name),
                                  state=action.lower() if closing else state(task), action=action, warning=warning)
                shown = {str(n): v for n, _, v, _ in pending}
                shown.update(total=task.total, goal=task.needed, attempts=task.attempts, limit=task.maximum)
                return Outcome("needs", need=Need(("extended",), question, shown))
    _save(call, task, action, pending)
    return Outcome("done")


def _save(call, task, action, pending, *, shown=None, closing_campaign=None):
    tx = call.tx
    if task.state != "open" and pending and all(delta is None for *_, delta in pending):
        if closing_campaign:
            rolls = ", ".join(references(tx, [n]) if results.recorded_test(tx, n).visibility == "public"
                              else render("retire_hidden_attempt") for n, *_ in pending)
        else:
            rolls = references(tx, (n for n, *_ in pending), shown=shown)
        action += "\n" + render("ext_discarded", rolls=rolls)
    tx.execute("UPDATE im_tasks SET total=?,needed=?,attempts=?,maximum=?,state=? WHERE task_id=?",
               (task.total, task.needed, task.attempts, task.maximum, task.state, task.id))
    by = (cast.stamp(call.actor, call.now) if task.campaign and not closing_campaign
          else render("ext_by", actor=call.actor, when=call.now))
    signed = render("ext_signed", action=action, by=by)
    # One event freezes every participating reading, including on a previous release.
    event = call.journal.event("extended", task.character, reason=task.name, closing_campaign=closing_campaign,
                               lines=(Line("extended", None, card(tx, task, signed), row=task.id),),
                               causes=tuple(Version("test", n, v) for n, _, v, _ in pending if v))
    tx.executemany("UPDATE im_influence_requests SET status='released' WHERE test_id=? AND status='waiting'",
                   ((n,) for n, _, _, delta in pending if delta is None))
    tx.executemany("UPDATE im_attempts SET event_id=?,contribution=?,running=?,goal=?,outcome=? WHERE test_id=?",
                   ((event, d, task.total, task.needed, task.state, n) for n, _, _, d in pending))
    return event
