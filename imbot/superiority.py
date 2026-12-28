"""Encounter state and roll choices (Core pp. 187, 196–199). The table tracks turns."""
from typing import NamedTuple

from engine.storage.channel_links import linked_to_campaign
from engine.table import results
from engine.table.journal import Line
from engine.table.records import Need, Offer, Outcome, Post
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown

from imbot import cast, influence, rules
from imbot.content import content


class Pool(NamedTuple):
    revision: int = 0
    phase: str = "prepare"
    total: int = 0
    encounter: int = 0


def current(tx, campaign):
    row = tx.execute("""SELECT revision,phase,total,
                        (SELECT coalesce(max(revision),0) FROM im_superiority
                         WHERE campaign_id=? AND action IN ('prepare','end'))
                        FROM im_superiority WHERE campaign_id=? ORDER BY revision DESC LIMIT 1""",
                     (campaign, campaign)).fetchone()
    return Pool(*row) if row else Pool()


def summary(pool):
    return render("sup_" + pool.phase, total=pool.total, cap=content().superiority["preparation"])


def panel(tx, campaign, *, log=False):
    if not content().superiority:
        return render("sup_missing")
    lines = [summary(current(tx, campaign)), render("sup_manual")]
    if log:
        lines.append(render("sup_manage"))
        for actor, when, action, total in tx.execute(
                "SELECT actor,created_at,action,total FROM im_superiority WHERE campaign_id=? "
                "ORDER BY revision DESC LIMIT 5", (campaign,)):
            lines.append(render("sup_entry", stamp=cast.stamp(actor, when), action=render("sup_do_" + action),
                                total=total))
    return "\n".join(lines)


def change(call, data):
    """The GM scope checks current rights under the same lock as this append."""
    rules = content().superiority
    if not rules:
        return Outcome("refused", Msg("sup_missing"))
    before = current(call.tx, call.campaign)
    phase, total = before.phase, before.total
    action, amount = data["action"], data.get("amount")
    if action in ("prepare", "set", "raise", "lower"):
        if type(amount) is not int or amount < 0:
            return Outcome("refused", Msg("sup_amount"))
        if action == "prepare":
            phase = "prepare"
        total = total + amount if action == "raise" else max(0, total - amount) if action == "lower" else amount
    elif amount is not None:
        return Outcome("refused", Msg("sup_auto"))
    elif action == "end":
        phase, total = "prepare", 0
    elif action in ("fight", "surprised", "surprise"):
        phase = "fight"
        if action == "surprise":
            total += rules["gain"]
        elif action == "surprised":
            total = max(0, total - rules["loss"])
    elif action == "gain":
        total += rules["gain"]
    elif action == "loss":
        total = max(0, total - rules["loss"])
    else:
        return Outcome("refused", Msg("sup_action"))
    if phase == "prepare" and total > rules["preparation"]:
        return Outcome("refused", Msg("sup_cap", cap=rules["preparation"]))
    if total > 999999999:
        return Outcome("refused", Msg("sup_large"))
    if before.phase == "fight" and action in ("end", "prepare") and not call.confirmed:
        question = render("sup_boundary", campaign=call.campaign, action=render("sup_do_" + action), total=total)
        return Outcome("needs", need=Need(("cast",), question, {"revision": before.revision}))
    revision = before.revision + 1
    after = Pool(revision, phase, total, revision if action in ("prepare", "end") else before.encounter)
    call.tx.execute("INSERT INTO im_superiority(campaign_id,revision,actor,created_at,action,phase,total) "
                    "VALUES (?,?,?,?,?,?,?)", (call.campaign, after.revision, call.actor, call.now, action, phase, total))
    public = render("sup_signed", stamp=cast.stamp(call.actor, call.now), campaign=call.campaign,
                    action=render("sup_do_" + action), old=before.total, state=summary(after))
    return Outcome("done", announcements=(Post.capture(call.tx, call.campaign, call.channel, public),))


def used(test):
    return next((v.record["superiority"] for v in test.history[1:] if "superiority" in v.record), None)


def _eligible(tx, test):
    if not linked_to_campaign(tx, test.channel, test.campaign):
        return False
    return any(n == test.character and owner == player == test.roller and finished and variant == "im"
               for n, _, owner, player, finished, variant in cast.sheets(tx, test.campaign))


def snapshot(call):
    pool = current(call.tx, call.campaign)
    saved = {"revision": pool.encounter, "fight": pool.phase == "fight"}
    if isinstance(call.action.contest, int):
        match = results.contest(call.tx, call.action.contest, call.now)
        opener = results.recorded_test(call.tx, match.first)
        if opener.campaign is not None:
            issue = encounter_issue(opener, pool)
            if opener.campaign != call.campaign or issue == "sup_past":
                saved["late_answer"] = True
            elif issue == "sup_before":
                saved["opened_before"] = True
            elif issue == "sup_unknown":
                saved["unknown_opener"] = True
    return saved


def encounter_issue(test, pool):
    """The first reading owns the encounter, even on a reroll or after restart."""
    saved = test.history[0].record.get("encounter")
    if not isinstance(saved, dict) or type(saved.get("revision")) is not int or type(saved.get("fight")) is not bool:
        return "sup_unknown"
    if saved["revision"] != pool.encounter or saved.get("late_answer"):
        return "sup_past"
    if saved.get("unknown_opener"):
        return "sup_unknown"
    if pool.phase != "fight":
        return "sup_inactive"
    if saved.get("opened_before"):
        return "sup_opened_before"
    if not saved["fight"]:
        return "sup_before"


def denial(tx, test, detail, pool):
    if test.visibility != "public":
        return Msg("sup_secret")
    if not test.campaign:
        return Msg("sup_outside")
    if not content().superiority:
        return Msg("sup_missing")
    if not _eligible(tx, test):
        return Msg("sup_cast")
    if issue := encounter_issue(test, pool):
        return Msg(issue)
    if used(test) is not None:
        return Msg("sup_used")
    if not pool.total:
        return Msg("sup_empty")
    if detail.limits and detail.limits.get("fail"):
        return Msg("sup_failure")
    adjusted = rules.adjustments(detail.base, detail.number, detail.typed + pool.total, detail.bought, detail.profile)
    if rules.restricted(adjusted, detail.number, detail.limits) == detail.final:
        return Msg("sup_unchanged")


def offer(tx, position, until, detail):
    test = position.test
    pool = current(tx, test.campaign)
    why = denial(tx, test, detail, pool)
    # The engine binds the caption into the offer digest and requotes it under the write lock.
    return Offer((), until, position.reads, "superiority", render("sup_button", total=pool.total), "roller",
                 unavailable=why, show_unavailable=bool(test.campaign and not encounter_issue(test, pool)))


def apply(call, position, detail):
    test = position.test
    if call.actor != test.roller:
        return Outcome("refused", Msg("sup_roller"))
    pool = current(call.tx, test.campaign)
    if why := denial(call.tx, test, detail, pool):
        return Outcome("refused", why)
    ask = influence.latest(call.tx, test.id)
    if not call.confirmed and ask and ask.version == test.version and ask.status in ("revealed", "private"):
        return Outcome("needs", need=Need(("superiority",), render("sup_answered", total=pool.total),
                                         {"attempt": ask.attempt, "total": pool.total}))
    # The bonus belongs to the test. It neither pays Fate nor changes the shared value.
    call.journal.adjust(test.id, {"superiority": pool.total}, (), ())
    return Outcome("done")


def receipt(tx, first, owner, lines):
    """Record the reminder with the blow, so later pool changes cannot rewrite the receipt."""
    if not first.campaign or not content().superiority:
        return
    pool = current(tx, first.campaign)
    if encounter_issue(first, pool):
        return
    keys = {line.key for line in lines}
    if "defeated" in keys:
        lines.append(Line("sup_record_gain", None, pool.encounter))
    elif "critical" in keys and cast.eligible(tx, first.campaign, owner):
        # Prior recorded blows are conclusive. Manual and unrecorded injuries are for the GM.
        earlier = tx.execute("""SELECT 1 FROM events e JOIN tests t ON t.test_id=json_extract(e.lines,'$[0].new')
                                WHERE e.character_id=? AND e.kind IN ('attack','attack_back')
                                AND json_extract(e.lines,'$[#-1].key')='sup_record_loss'
                                AND json_extract(e.lines,'$[#-1].new')=? AND t.campaign_id=? LIMIT 1""",
                             (owner, pool.encounter, first.campaign)).fetchone()
        if not earlier:
            lines.append(Line("sup_record_loss", None, pool.encounter))


def notes(tx, histories, sides, attack, viewer, place):
    from imbot import attack_apply, attack_records, card_profiles, combatants

    cards = set()
    explained = set()
    first = histories[0]
    for test, side in zip(histories, sides):
        if not test.campaign:
            continue
        card = test.character and (test.subject.startswith("card:") or combatants.card(tx, test.character))
        if card:
            cards.add(test.character)
        if "due" in test.history[0].record:
            if not encounter_issue(test, current(tx, test.campaign)):
                explained.add(render("sup_instant"))
            continue
        if not card and test.character and "inputs" in test.history[0].record and used(test) is None:
            if side.closed or (attack and (attack_records.closed(tx, attack)
                                           or attack_records.fumbles(tx, test.id, test.character))):
                continue
            pool = current(tx, test.campaign)
            if not pool.revision:
                continue
            detail = side.detail
            if attack and attack.decided and test.id == attack.first:
                detail, _ = attack_apply.verdict(attack, detail, sides[1].detail if len(sides) > 1 else None)
            why = denial(tx, test, detail, pool)
            explained.add(why or render("sup_reminder", total=pool.total))
    if attack:
        cards.update(n for n in (attack.target, attack.attacker) if combatants.card(tx, n))
    if cards and first.campaign:
        pool = current(tx, first.campaign)
        if pool.revision:
            explained.add(render(encounter_issue(first, pool) or "sup_compare"))
        else:
            cards.clear()
    if render("sup_opened_before") in explained:
        explained.discard(render("sup_before"))
    yield from sorted(explained)
    for card in sorted(cards):
        if not combatants.may_see_numbers(tx, card, viewer, place):
            continue
        score = card_profiles.scores(tx, card).get("meta:Resolve")
        if score is None:
            continue
        cid = combatants.campaign(tx, card)
        if not cid:
            continue
        name, = tx.execute("SELECT name FROM characters WHERE character_id=?", (card,)).fetchone()
        if cid == first.campaign:
            issue = encounter_issue(first, pool)
            check = render("sup_uncompared") if issue else summary(pool) + " · " + render(
                "sup_over" if pool.total > score else "sup_under")
        else:
            # A standalone opener has no encounter snapshot. Show the private caveat
            # only for a card in a fight at the table where the roll was made.
            if not first.campaign and (not linked_to_campaign(tx, first.channel, cid)
                                       or current(tx, cid).phase != "fight"):
                continue
            check = render("sup_unknown")
        yield render("sup_private", name=escape_markdown(name), score=score, check=check)
        if not score:
            yield render("sup_zero")
