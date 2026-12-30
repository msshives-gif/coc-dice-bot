"""Session and check accounting, core pp. 18, 21, 27–28, 315–316."""
from dataclasses import dataclass, replace

from engine.table import pings
from engine.rolling import pool
from engine.storage import campaigns
from engine.storage.channel_links import linked_channel
from engine.table import audience, counts
from engine.table.console_text import mention
from engine.table.outcomes import refuse
from engine.table.records import Outcome
from engine.text import limits
from engine.text.i18n import render
from engine.text.post_text import escape_typed
from eotebot import campaigns as policy, dice
from eotebot.campaigns import Roster, Spending, can_read, setting


SIDES = {"light": "dark", "dark": "light"}


def balance(values):
    return render("dest_balance", **{key: values.get(key, 0) for key in SIDES})


def summary(before, after):
    return f"{balance(before.values)} → {balance(after.values)}"


def target(character):
    return render("dest_sheet", n=character) if character else render("dest_gm")


def release_notice(tx, cid, *, preview=False, leaving=None):
    if preview:
        holds = counts.current(tx, cid).holds
        if leaving is not None:
            seat = Roster(tx).seat(cid, leaving)
            holds = [h for h in holds if policy.affected(h, leaving, seat.character_id if seat else None)]
    else:
        holds = policy.released_holds(tx, cid)
    lines = []
    for hold in holds:
        against = target(hold.character)
        if hold.character:
            name = Roster(tx).sheet_name(hold.character)
            against = render("dest_release_target", name=escape_typed(name), sheet=hold.character)
        line = render("dest_release_hold", user=mention(hold.actor), side=hold.name, target=against)
        lines.append(line if preview else render("dest_released_line", hold=line))
    if lines:
        return "\n".join([render("dest_releasing" if preview else "dest_released"), *lines])
    return ""


def rule_text(rule):
    return render("dest_" + rule.responders) + " " + render("dest_answers_" + rule.answers)


def view(tx, cid, user):
    if not cid:
        return render("dest_link")
    if not can_read(tx, cid, user):
        return render("dest_member")
    state = counts.current(tx, cid)
    lines = [render("dest_head", cid=cid, pool=balance(state.values)),
             rule_text(setting(tx, cid))]
    if campaigns.record(tx, cid)[2] != "active":
        lines.append(render("dest_archive"))
    for hold in state.holds:
        lines.append(render("dest_held", user=mention(hold.actor), side=hold.name, target=target(hold.character)))
    for row in counts.recent(tx, cid):
        reason = mention(row.reason) if row.operation == "release" and row.reason.isdecimal() else row.reason
        lines.append(render("dest_entry", n=row.state.revision, when=row.when, user=mention(row.actor),
                            action=render("dest_op_" + row.operation), reason=reason,
                            old=balance(row.previous), new=balance(row.state.values)))
    return "\n".join(lines)


def valid_reason(value):
    return isinstance(value, str) and value.strip() and value.isprintable() and "@" not in value and len(value) <= 100


def change(call, data):
    tx, cid, actor = call.tx, call.campaign, call.actor
    before = counts.current(tx, cid)
    gm = audience.is_gm(tx, cid, actor)
    side = "dark" if gm else "light"
    op = data["operation"]
    if (op == "story" and not policy.STORY_SPENDS) or (op == "reserve" and not policy.RESERVE_NEXT_CHECK):
        return refuse("dest_manual")
    notify = ()
    text = render("dest_op_" + op)
    if op in ("story", "set"):
        if not valid_reason(data.get("reason")):
            return refuse("dest_reason")
        reason = escape_typed(data["reason"].strip())
        if op == "set":
            values = {key: data[key] for key in SIDES}
            if any(type(n) is not int or not 0 <= n <= 999 for n in values.values()):
                return refuse("dest_range")
            after = replace(before, values=values)
            if any(after.available(key) < 0 for key in SIDES):
                return refuse("dest_reserved")
        else:
            if before.available(side) < 1:
                return refuse("dest_empty", side=side)
            after = before.spend([side], [SIDES[side]])
            text += " · " + render("dest_story", side=side, other=SIDES[side])
    elif op == "rule":
        if call.authority != "gm":
            return refuse("refuse_campaign_primary_gm")
        rule = Spending(data["responders"], data.get("answers") or setting(tx, cid).answers)
        if rule.responders not in ("any", "target") or rule.answers not in ("side", "player"):
            return refuse("roll_option")
        if before.holds:
            return refuse("dest_reserved")
        reason = rule_text(rule)
        after = before
    elif op in ("reserve", "withdraw"):
        sheet = data.get("sheet")
        if gm:
            if not (owner := Roster(tx).player(cid, sheet)):
                return refuse("cast_target")
            recipient = owner
        elif sheet is not None:
            return refuse("dest_player")
        else:
            recipient = pings.primary_gm(tx, cid)
        individual = not gm and setting(tx, cid).individual_slots
        hold = next((h for h in before.holds if h.character == sheet and (not individual or h.actor == actor)), None)
        if op == "withdraw":
            if not hold or hold.actor != actor:
                return refuse("dest_mine")
            after = before.release(hold)
        else:
            if hold:
                return refuse("dest_limit")
            if before.available(side) < 1:
                return refuse("dest_empty", side=side)
            after = before.hold(counts.Hold(side, actor, sheet))
            text += " · " + render("dest_order")
        reason = render("dest_held", user=mention(actor), side=side, target=target(sheet))
        if recipient:
            text += " · " + mention(recipient)
        notify = pings.recipients(actor, waiting=(recipient,), visible=op == "reserve")
    else:
        return refuse("roll_option")
    text = f"{text}\n{reason}\n{summary(before, after)}"
    result = counts.signed_change(call, op, reason, before, after, text, notify=notify, gm=op in ("rule", "set"))
    if op == "rule" and result.status == "done":
        version, _ = campaigns.latest_settings(tx, cid)
        campaigns.save_settings(tx, cid, version + 1, rule.to_json(), actor)
    return result


@dataclass(frozen=True)
class Quote:
    before: counts.Counts
    after: counts.Counts
    upgrades: tuple
    lines: tuple
    holders: tuple
    pending: bool

    def apply(self, call):
        if self.lines:
            counts.apply(call, "check", " · ".join(self.lines), self.before, self.after)


def quote(call, spend, impossible, victim, check, *, concealed, untargeted=False):
    """A GM rolling for a player can oppose that sheet, never pay with its owner's point."""
    tx, cid, actor = call.tx, call.campaign, call.actor
    if not cid:
        if impossible:
            return refuse("dest_outside")
        if spend or victim:
            return refuse("dest_member" if linked_channel(tx, call.channel) else "dest_link")
        return None
    gm = audience.is_gm(tx, cid, actor)
    from eotebot.cards import campaign

    pc = None if call.character and campaign(tx, call.character) else call.character
    if not gm and not pc:
        pc = Roster(tx).seat(cid, actor).character_id
    if victim and (pc or not (Roster(tx).player(cid, victim) or (gm and campaign(tx, victim) == cid))):
        return refuse("dest_victim")
    if not check:
        return refuse("dest_check") if spend or victim else None
    if impossible and gm:
        return refuse("dest_impossible")
    if impossible and spend:
        return refuse("dest_limit")
    before = after = counts.current(tx, cid)
    holds = [h for h in before.holds if h.character == pc]
    if holds and gm and pc and spend:
        return refuse("dest_limit")
    if holds and not pc and setting(tx, cid).responders == "target":
        # A patient and a place in the order never make a player the opponent.
        if not victim and not concealed and not untargeted:
            return refuse("dest_victim")
        player = Roster(tx).player(cid, victim) if victim else None
        holds = [h for h in holds if h.actor == player]
    pending = bool(holds and not pc and concealed)
    if pending:
        holds = []
    debits, upgrades, lines, holders = [], [], [], []
    if spend or impossible:
        side = "dark" if gm else "light"
        if before.available(side) < 1:
            return refuse("dest_empty", side=side)
        debits.append(side)
        use = "attempt" if impossible else "difficulty" if gm and pc else "ability"
        if not impossible:
            upgrades.append(use)
        lines.append(render("dest_flip", user=mention(actor), side=side, other=SIDES[side], use=render("dest_" + use)))
    for hold in holds:
        after = after.release(hold)
        debits.append(hold.name)
        upgrades.append("difficulty")
        lines.append(render("dest_flip", user=mention(hold.actor), side=hold.name, other=SIDES[hold.name],
                            use=render("dest_difficulty")))
        holders.append(hold.actor)
    after = after.spend(debits, [SIDES[s] for s in debits])
    return Quote(before, after, tuple(upgrades), tuple(lines), tuple(holders), pending)


def session(call, data, subject):
    cast = Roster(call.tx).active_participants(call.campaign)
    if not cast:
        return refuse("dest_cast")
    users = tuple(p.user_id for p in cast)
    tags = " ".join(map(mention, users))
    if len(tags) > 1800 or len(users) > limits.MENTION_USERS:
        return refuse("dest_large")
    before = counts.current(call.tx, call.campaign)
    if not call.confirmed:
        text = render("dest_session", users=tags, old=balance(before.values))
        return Outcome("needs", need=counts.preview(text, before, content=data.digest, users=tags))
    plan = pool.Build()
    plan.add(data.roles["force"], len(users), render("dest_dice"))
    labels = dice.labels_for(data, plan, subject, None, "")
    labels["users"] = tags
    test = call.journal.reserve("session", subject.label)
    record = dice.roll(call, data, plan, labels)
    after = counts.Counts(before.revision, {s: record["net"].get(s, 0) for s in SIDES})
    labels["spending"] = render("dest_started", pool=balance(after.values))
    call.journal.reading(test, record, (), (), source="thrown")
    counts.apply(call, "session", tags, before, after, gm=True)
    return Outcome("done")  # Only the shared pool changes.
