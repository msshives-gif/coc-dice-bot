"""Other participants in a check. Core pp. 24–26 and 201."""
from dataclasses import dataclass, replace
import re

from engine.rolling import pool
from engine.table import audience, authority, housekeeping, results
from engine.table.console_text import mention
from engine.table.outcomes import refuse
from engine.table.records import About, Verdict
from engine.text.i18n import render
from engine.text.post_text import escape_typed
from eotebot import cards, dice, sheet
from eotebot.campaigns import Roster
from eotebot.content import content


WINDOW = 900


def deny(key, **params):
    raise authority.Cancel(refuse(key, **params))


def lookup(text, rows, label):
    if isinstance(text, str):
        word = text.strip().casefold()
        return next((key for key, row in rows.items() if word in (key.casefold(), label(row).casefold())), None)


def skill_key(text):
    key = lookup(text, content().skills, lambda row: row["label"])
    if not key and isinstance(text, str):
        data = content()
        short = text.strip().casefold()
        if data.combat:
            key = next((k for k, row in data.combat.skills.items() if row["short"] == short), None)
        if not key and data.recovery:
            for field in ("ready", "unsure", "compose", "focus", "care", "repair", "rest"):
                name = data.recovery[field]
                if dice.short_name(data.skills[name]["label"]) == short:
                    return name
    return key


def level_key(text):
    return lookup(text, content().difficulties, dice.level_label)


def parse(against):
    """Separate the invitation address from the options stored on the confirmation."""
    if against is None:
        return None, {}
    value = against.strip().casefold()
    match = re.fullmatch(r"(?:competitive|com)(?:\s+#?([1-9][0-9]{0,17}))?", value)
    if match:
        return ("named", {"rival": int(match[1])}) if match[1] else ("open", {})
    if re.fullmatch(r"[1-6]\s+[0-5]", value):
        score, rank = map(int, value.split())
        return None, dict(opposition=score, training=rank)
    match = re.fullmatch(r"#?([1-9][0-9]{0,17})\s*·\s*(.+)", value)
    if match and (key := skill_key(match[2])):
        return None, dict(opponent=int(match[1]), opposing_skill=key)
    raise ValueError("Unknown opposition")


def conflict(contest, terms, difficulty, typed, target, helper, secret):
    if contest and secret:
        return "match_public"
    if contest and typed is not None:
        return "match_skill"
    if terms.get("opponent") or terms.get("opposition"):
        if difficulty is not None:
            return "against_level"
        if typed is not None:
            try:
                if dice.negative(content(), typed):
                    return "against_pool"
            except pool.PoolError:
                pass  # The ordinary parser reports the invalid word.
        if target and terms.get("opponent") not in (None, target):
            return "against_target"
    if helper is not None and typed is not None:
        return "help_skill"
    if helper and helper in (terms.get("opponent"), terms.get("rival")):
        return "help_other"


def member(call, number, role):
    roster = Roster(call.tx)
    if call.character == number:
        deny("help_self" if role == "helper" else "against_self")
    if role == "helper" and housekeeping.archived(call.tx, number):
        deny("help_live_sheet")
    if call.campaign:
        card = role == "opponent" and cards.campaign(call.tx, number) == call.campaign
        if card and not audience.is_gm(call.tx, call.campaign, call.actor):
            deny("fight_gm")
        if not card and not roster.player(call.campaign, number):
            deny("help_cast" if role == "helper" else "against_cast")
    elif role != "helper":
        deny("against_campaign")
    elif call.action.data["options"].get("cid"):
        deny("help_cast")
    else:
        if cards.campaign(call.tx, number):
            deny("help_cast")
        owners, _ = results.holder(call.tx, number)
        if not owners:
            deny("help_cast")
        if call.actor not in owners:
            deny("help_owner")
    row = sheet.sheet(call.tx, number)
    if row["variant"] == "minion":
        from eotebot import minions
        if not minions.standing(row):
            deny("group_out")
    if not row["finished"]:
        deny("help_draft_sheet")
    if role == "rival" and row["owner"] == call.actor:
        deny("against_self")
    return row


def ratings(tx, number, key):
    stat = content().skills[key]["characteristic"]
    return sheet.scores(tx, number)[stat], sheet.rank(tx, number, key)


def assisted(subject, score, rank, choice):
    """Take exactly one rating from each. If both improve, prefer more dice then more conversions."""
    own = subject.parts["score"], subject.value
    candidates = [(score, own[1]), (own[0], rank)]
    if choice:
        if score <= own[0] or rank <= own[1]:
            deny("help_choice")
        best = candidates[0 if choice == "cha" else 1]
    else:
        best = max(candidates, key=lambda pair: (max(pair), min(pair)))
    if score <= own[0] and rank <= own[1]:
        return subject, "help_boost"
    return replace(subject, parts=dict(subject.parts, score=best[0]), value=best[1]), (
        "help_stat" if best == candidates[0] else "help_rank")


@dataclass
class Participants:
    subject: object
    notes: list
    users: list
    revisions: dict
    target: int | None


def prepare(call, subject, options, values, contest, target):
    group = Participants(subject, [], [], {}, target)
    data = content()
    if isinstance(contest, int):
        if values["difficulty"] is not None:
            deny("match_level")
        state = results.position(call.tx, About("contest", contest), call.now)
        opening = state.comparison.sides[0].detail.labels
        level = opening["level"]
        values["difficulty"] = level["key"]
        if data.difficulties.get(level["key"]) != level:
            deny("match_changed")
        group.notes.append(render("match_join", n=contest))
        group.users.append(state.contest.starter)
        group.users.extend(opening.get("recipients", ()))
    elif contest:
        group.notes.append(render("match_start", minutes=WINDOW // 60))
    if options.get("opposition"):
        values["negative"] = options["opposition"], options["training"]
        group.notes.append(render("against_npc", score=options["opposition"], rank=options["training"]))
    for role in ("opponent", "rival", "helper"):
        number = options.get(role)
        if number is None:
            continue
        row = member(call, number, role)
        owner = row["owner"]
        card = row["variant"] in cards.KINDS
        if not card:
            group.users.append(owner)
        group.revisions[role + "_revision"] = row["revision"]
        if call.campaign and not card:
            group.revisions[role + "_seat"] = Roster(call.tx).membership_revision(call.campaign, owner)
        name = f'{escape_typed(row["name"])} #{number} {mention(owner)}'
        if card:
            name = f'{escape_typed(row["name"])} #{number}'
        if role == "opponent":
            key = options["opposing_skill"]
            if key not in data.skills:
                deny("against_input")
            score, rank = values["negative"] = ratings(call.tx, number, key)
            group.notes.append(render("against_sheet", name=name, skill=data.skills[key]["label"],
                                      score=score, rank=rank))
            if audience.is_gm(call.tx, call.campaign, call.actor):
                # A cast skill already identifies the player side. A typed GM check needs the target.
                group.target = None if card or (call.character and not cards.campaign(call.tx, call.character)) else number
        elif role == "rival":
            group.notes.append(render("match_named", name=name))
        else:
            score, rank = ratings(call.tx, number, subject.key)
            group.subject, kind = assisted(subject, score, rank, values.get("contribution"))
            values["aid"] = kind == "help_boost"
            group.notes.append(render("help_action", name=name, effect=render(kind), score=score, rank=rank))
            if score > subject.parts["score"] and rank > subject.value:
                other = (subject.parts["score"], rank) if kind == "help_stat" else (score, subject.value)
                group.notes.append(render("help_both", score=other[0], rank=other[1]))
    return group


def counts(side, total):
    reading = side.detail
    raw, net = reading.raw, reading.net
    triumph = raw.get("triumph", 0)
    if total:
        return raw.get("success", 0) + triumph, triumph, raw.get("advantage", 0)
    return max(net["result"], 0), triumph, max(net["effects"], 0)


def decision(sides, total):
    first, second = (counts(side, total) for side in sides)
    if not any(side.passed for side in sides):
        return None, "draw"
    for key, left, right in zip(("success", "triumph", "advantage"), first, second):
        if left != right:
            return ("first" if left > right else "second"), key
    return "gm", "tie"


def compare(match, sides):
    winner = by = None
    detail = ()
    if sides[1]:
        net, total = detail = tuple(decision(sides, mode) for mode in (False, True))
        winner, by = net if net[0] == total[0] else (None, "split")
    return Verdict(match.id, match.state, match.version, match.until, sides, (), winner, by, None, detail)


def verdict(comparison):
    if comparison.state == "open":
        return render("match_open", n=comparison.contest, until=comparison.until)
    if comparison.state == "expired":
        return render("match_expired", n=comparison.contest)
    if comparison.by == "draw":
        return render("match_draw")
    if comparison.by == "tie":
        return render("match_tie")
    lines = []
    for mode, (who, why) in zip(("net", "total"), comparison.detail):
        outcome = render("match_tie") if who == "gm" else render(
            "match_won", who=render("match_" + who), by=render("symbol_" + why))
        scores = [" / ".join(map(str, counts(side, mode == "total"))) for side in comparison.sides]
        lines.append(render("match_scores", mode=render("match_" + mode), left=scores[0],
                            right=scores[1], outcome=outcome))
    if comparison.by == "split":
        lines.append(render("match_split"))
    return "\n".join(lines)
