"""A cast member's XP request. The decision holds the quote, never a debit or a reservation."""
from dataclasses import replace
import json

from engine.table import pings
from engine.errors import InvalidState
from engine.storage import history, questions
from engine.storage.channel_links import linked_channel
from engine.storage.one_tx import history_request
from engine.table import audience, campaign_events
from engine.table.campaigns import Membership
from engine.table.contracts import EventPermit, EventScope
from engine.table.journal import Line
from engine.table.records import Outcome, Post
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown
from imbot import cast, talents
from imbot.content import content

KIND = "talent_request"


def campaign(tx, character):
    playing = Membership(tx).participations(character)
    return playing[0].id if playing else None


def waiting(tx, character):
    return dict(tx.execute("SELECT json_extract(snapshot,'$.entry'),question_id FROM question_records "
                           "WHERE kind=? AND character_id=? AND status='open'", (KIND, character)))


def _name(tx, character):
    name, = tx.execute("SELECT name FROM characters WHERE character_id=?", (character,)).fetchone()
    return render("cast_sheet", name=escape_markdown(name), sheet=character)


def hold(call, cid, row, price, checks):
    from imbot import talent_sheet  # the picker also looks up outstanding requests
    tx, character = call.tx, call.character
    entry = row["entry"]
    card = talent_sheet._xp_card(tx, entry, character)
    data = dict(entry=entry, option=row["option"], subject=row["subject"], taking=row["taking"],
                price=price, checks=checks, reasons=talent_sheet.review_lines(checks), label=talents.label(row),
                seat=Membership(tx).membership_revision(cid, call.actor), card=card.lines)
    number = questions.ask(tx, KIND, json.dumps(data), audience.ACTOR_OR_GM, user=call.actor,
                           character=character, campaign=cid, channel=call.channel)
    label = escape_markdown(data["label"])
    public = render("request_post", sheet=_name(tx, character), talent=label, number=number, campaign=cid)
    notify = pings.recipients(call.actor, tx=tx, request=cid)
    return Outcome("done", detail=Msg("request_wait", number=number, talent=label, price=price),
                   announcements=(Post.capture(tx, cid, call.channel, public, notify=notify),), redraw=(f"sheet:{character}",))


def scope(tx, request):
    """The decision runner rechecks the audience before calling the writer. Limit its journal too."""
    key, cid = request.action.data["question"], request.campaign
    row = tx.execute("SELECT character_id,user_id FROM question_records WHERE question_id=? AND kind=? "
                     "AND campaign_id=? AND status='open'", (key, KIND, cid)).fetchone()
    permits = ()
    if row and request.actor != row[1] and audience.is_gm(tx, cid, request.actor):
        permits = tuple(EventPermit(kind, row[0]) for kind in ("xp_spend", "talent_decision"))
    return EventScope("anyone", (), optional=permits, question=key, record_campaign=True)


def validate(tx, ask, channel):
    link = linked_channel(tx, channel)
    if link and link[0] != ask.campaign:
        raise InvalidState(Msg("request_elsewhere", campaign=ask.campaign))


def interrupted(tx, ask):
    """A release by an older writer can leave a question open across a new seat."""
    member = Membership(tx)
    if member.membership_revision(ask.campaign, ask.user) != ask.snapshot.get("seat"):
        return True
    for n, _, owner, player, finished, variant in cast.sheets(tx, ask.campaign):
        if n == ask.character:
            if owner != ask.user or player != owner or not finished or variant != "im":
                raise InvalidState(Msg("cast_target"))
            return False
    return True


def record_release(tx, ask):
    # Attribute recovery to the release, never to a GM who happened to open the queue.
    row = tx.execute("SELECT actor FROM events WHERE campaign_id=? AND character_id=? AND kind IN (?,?) "
                     "ORDER BY event_id DESC LIMIT 1", (ask.campaign, ask.character, campaign_events.LEAVE,
                                                       campaign_events.REMOVE)).fetchone()
    actor = row[0] if row else ask.user
    text = render("request_released", talent=escape_markdown(ask.snapshot["label"]))
    history.append_change(tx, ask.campaign, ask.character, actor, "talent_cancel", "cancel", None, text, None)
    return text


def reconcile(tx, ask):
    if interrupted(tx, ask) and questions.finish(tx, ask.key, "stale", None, "released"):
        return record_release(tx, ask)


def _values(sheet, rule, option):
    if not rule:
        return
    kind, name, *tail = rule
    if kind in ("all", "any", "ambiguous"):
        for child in rule[1:]:
            yield from _values(sheet, child, option)
        return
    if kind == "sum":
        for skill in name:
            yield from _values(sheet, ["adv", skill], option)
        return
    if kind == "has":
        value = sum(r["entry"] == name for r in sheet.held)
        name = content().talents.entries[name]["name"]
    elif kind in ("adv", "none"):
        name = name.replace(":$", ":" + option)
        value = sheet.advances(name, include_children=kind == "none")
    elif kind in ("min", "max"):
        value = sheet.scores.get(name)
    elif kind == "influence":
        value = sheet.influence(name)
        name = render("request_recorded", name=name)
    else:
        return
    yield render("cast_value", field=escape_markdown(name), value="—" if value is None else value)


def review(tx, ask):
    from imbot import talent_sheet  # the picker also looks up outstanding requests
    data = ask.snapshot
    card = [line for line in data["card"] if line != render("request_hint")]
    lines = [render("request_heading", number=ask.key, campaign=ask.campaign, sheet=_name(tx, ask.character),
                    talent=escape_markdown(data["label"])), *card]
    if data["reasons"] not in lines:
        lines.append(data["reasons"])
    sheet = talents.Sheet.read(tx, ask.character)
    earned, spent = tx.execute("SELECT xp_earned,xp_spent FROM im_sheets WHERE character_id=?",
                               (ask.character,)).fetchone()
    lines.append(render("request_now", left=earned-spent, price=content().talent_cost))
    if data["entry"] in content().talents.entries:
        for met, text, rule in sheet.checks(data):
            lines.append(talent_sheet.check_status(sheet, met, text, rule))
            lines.extend(dict.fromkeys(_values(sheet, rule, data["option"])))
        row, needs = talents.purchase(sheet, data["entry"], data["option"], data["subject"])
        if isinstance(row, str):
            lines.append(str(talent_sheet.refusal(row, needs, content().talents.entries[data["entry"]], sheet)))
        elif permits := [pair for pair in needs if pair[0] in talent_sheet.PERMITS]:
            lines.append(talent_sheet.review_lines(permits))
    return "\n".join(lines)


def decide(call, ask, choice, reason):
    """Only the stored player can withdraw. Only a current GM can spend, through the normal purchase."""
    from imbot import creation, talent_changes  # the purchase writer opens these decisions
    data, actor = ask.snapshot, call.actor
    label = escape_markdown(data["label"])
    if interrupted(call.tx, ask):
        text = record_release(call.tx, ask)
        return text, _name(call.tx, ask.character) + " · " + text, "released"
    if actor == ask.user:
        if choice != "withdraw":
            raise InvalidState(Msg("cast_gm"))
        text = render("request_withdrawn", talent=label)
        history.append_change(call.tx, ask.campaign, ask.character, actor, "talent_cancel", "withdraw", None, text, None)
        return text, _name(call.tx, ask.character) + " · " + text, "withdraw"
    if call.authority not in audience.gm_roles() or choice not in ("approve", "refuse"):
        raise InvalidState(Msg("cast_gm"))
    one = replace(call, action=replace(call.action, character=ask.character))
    public = None
    if choice == "approve":
        why = creation.busy(one.tx, one.character)
        if data["entry"] not in content().talents.entries:
            why = Msg("xp_talent_unknown")
        elif data["price"] != content().talent_cost:
            why = Msg("request_changed", old=data["price"], new=content().talent_cost)
        if not why:
            bought = talent_changes.purchase(one, data["entry"], data["option"], data["subject"], approval=data)
            why = bought.why
            if bought.status == "done":
                text = render("request_bought", talent=label, price=data["price"])
                event = one.tx.execute("SELECT lines FROM events WHERE request=? AND kind='xp_spend'",
                                       (one.request,)).fetchone()
                draws = talent_changes.tell(json.loads(event[0]), True)
                text = "\n".join((text, *draws))
                left, = one.tx.execute("SELECT xp_earned-xp_spent FROM im_sheets WHERE character_id=?",
                                       (one.character,)).fetchone()
                receipt = text + ("\n" if draws else " ") + render("request_left", left=left)
                return receipt, "\n".join([_signed(one, text), *(post.text for post in bought.announcements)]), "approved"
            if bought.status != "refused":
                raise RuntimeError("Approval cannot ask for another confirmation")
        if getattr(why, "code", "") == "xp_short":
            public = render("request_short", talent=label, price=data["price"])
            why = render("request_balance", **why.params)
        if getattr(why, "code", "") == "corr_busy":
            raise InvalidState(why)  # keep the request open and the decision private
        text = render("request_failed", talent=label, why=why)
    else:
        reason = " ".join(reason.split())
        text = render("request_refused", talent=label) + (" " + escape_markdown(reason) if reason else "")
    one.journal.event("talent_decision", one.character, lines=(Line("decision", None, text),))
    # A late control needs the outcome even after release. Keep only the public reason here.
    outcome = "failed:" if choice == "approve" else "refused:"
    return text, _signed(one, public or text), outcome + (public or text)


def _signed(call, text):
    return render("cast_notice", by=cast.stamp(call.actor, call.now), campaign=call.campaign,
                  name=escape_markdown(call.tx.execute("SELECT name FROM characters WHERE character_id=?",
                                                      (call.character,)).fetchone()[0]), sheet=call.character) + "\n" + text


def cancel(tx, cid, character, actor, *, taken=None, channel=None):
    """Close under the same lock as release or gain. History survives loss of the link."""
    notices = []
    for number, raw in tx.execute("SELECT question_id,snapshot FROM question_records WHERE campaign_id=? "
                                  "AND character_id=? AND kind=? AND status='open' ORDER BY question_id",
                                  (cid, character, KIND)).fetchall():
        data = json.loads(raw)
        if number == getattr(tx, "answering_id", None):
            continue
        if taken is not None and data["entry"] not in taken:
            continue
        reason = "released" if taken is None else "taken"
        text = render("request_" + reason, talent=escape_markdown(data["label"]))
        if questions.finish(tx, number, "stale", str(actor), reason):
            history.append_change(tx, cid, character, actor, "talent_cancel", "cancel", None, text, None)
            if taken is not None:  # departures carry these lines in the roster announcement
                notices.append(Post.capture(tx, cid, channel, _name(tx, character) + " · " + text))
    return tuple(notices)


def cancellations(tx, cid, character=None):
    return [f"{escape_markdown(name)} · {text}" for name, text in tx.execute("""
        SELECT c.name,json_extract(e.lines,'$[0].new') FROM events e JOIN characters c USING(character_id)
        WHERE e.kind='talent_cancel' AND e.campaign_id=? AND e.request=? AND (? IS NULL OR e.character_id=?)
        ORDER BY e.event_id""", (cid, history_request(tx), character, character))]
