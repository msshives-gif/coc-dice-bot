"""PSG 28–29, 32, 44. Preview without dice. Draw only inside a confirmed change."""
import json

from engine.rolling.dice import MAX_DICE_COUNT
from engine.table.outcomes import refuse
from engine.text.i18n import render
from engine.text.post_text import escape_markdown as escape

from moshbot import gear, rules
from moshbot.content import content


def protection(suit, amount, cover, aa, breaks, lines, *, block="hit_block"):
    dr = suit["dr"] + cover.get("dr", 0)
    armour, barrier = suit["ap"], cover.get("ap", 0)
    after = max(0, amount - dr)
    ap = barrier + (0 if aa else armour)
    lines.append(render(block, damage=amount, dr=dr, after=after, ap=ap, net=max(0, after-ap)))
    if cover:
        lines.append(render("hit_barrier", cover=gear.describe(cover)))
    if aa:
        lines.append(render("hit_aa"))
    combined = not aa and armour and barrier
    if combined and after >= ap:
        if breaks not in ("armour", "cover", "both"):
            return refuse("hit_split", amount=after, ap=ap)
    elif breaks:
        return refuse("hit_unused")
    if armour and (aa or after >= ap and breaks != "cover"):
        suit["ap"] = 0
        lines.append(render("hit_break", name=escape(suit["armour"]), dr=suit["dr"]))
    if barrier and after >= ap and breaks != "armour":
        lines.append(render("hit_lost"))
    elif combined:
        lines.append(render("hit_partial"))
    return max(0, after - ap)


def pools(health, maximum, damage):
    """PSG 28. After protection, each zero refills the pool before the remainder."""
    gained, spent = divmod(maximum - health + damage, maximum)
    return gained, maximum - spent


def needs_column(row, suit, amount):
    """Care hits use worn protection only. Preview on a copy because armour can break."""
    return row["health"] > 0 and protection(suit.copy(), amount, {}, False, None, []) >= row["health"]


def apply_effect(row, suit, item, lines, pending):
    """PSG 19, 29. Fixed consequences now. Each rolled cost gets its own choice."""
    suit["bleeding"] += item.get("bleeding", 0)
    if "minimum" in item:
        proposed = row["minimum"] + item["minimum"]
        if proposed <= content().rules["cap"]:
            row["minimum"] = proposed
            rules.stress(row, 0)
        else:
            lines.append(render("roll_high", amount=proposed))
    if "loss" in item:
        pending.setdefault("effects", []).append(dict(loss=item["loss"], dice=item["dice"]))
    if "stress" in item:
        pending.setdefault("effects", []).append(dict(stress=item["stress"]))
    if item.get("fatal"):
        lines.append(render("hit_fatal"))
        pending["fatal"] = True
    elif item["face"] == 9:
        # PSG 29. The last severity calls immediately unless the row rules out a save.
        pending["immediate"] = True


def roll_effect(call, row, scores, pending, move, lines):
    effect = pending["effects"].pop(0)
    count, sides = effect.get("dice", 1), effect.get("stress", 10)
    pools = [call.dice(count, sides) for _ in range(1 if move == "effect" else 2)]
    amount = (max if move == "effect_minus" else min)(map(sum, pools))
    lines.append(render("hit_cost", label=render("hit_" + move), cost=gear.cost(effect),
                        dice=rules.dice_text(*pools, kept=amount), amount=amount))
    if "loss" in effect:
        code = effect["loss"]
        if code in scores and scores[code] - amount >= -99_999_999:
            scores[code] -= amount
        else:
            lines.append(render("hit_score_manual", score=code))
    elif excess := rules.stress(row, amount):
        pending["excess"] = pending.get("excess", 0) + excess


def draw(call, code, lines):
    signed = code.endswith(("+", "-"))
    column = content().combat["wounds"][code.rstrip("+-")]
    faces = [n % 10 for n in call.dice(2 if signed else 1, 10)]
    items = [column["rows"][face] for face in dict.fromkeys(faces)]
    lines.append(render("hit_roll", name=column["name"], score=escape(code), dice=rules.dice_text(faces)))
    lines.extend(gear.choice_text(item) for item in items)
    return dict(kind=code, items=items)


def settle(call, row, suit, pending, lines):
    """Keep the next unresolved choice in the existing sheet slot."""
    while pending.get("more"):
        result = pending["more"].pop(0)
        if len(result["items"]) > 1:
            pending.update(result)
            lines.append(render("hit_waiting", kind=escape(result["kind"])))
            if (pending.get("maximum") or pending.get("immediate")) and not pending.get("fatal"):
                lines.append(render("hit_held"))
            suit["pending"] = json.dumps(pending)
            return
        apply_effect(row, suit, result["items"][0], lines, pending)
    maximum = pending.pop("maximum", None)
    immediate = pending.pop("immediate", False)
    if not pending.get("fatal") and (maximum or immediate):
        if content().death:
            suit["death_due"] = True
            key = "hit_death" if call.campaign else "hit_solo_death"
            lines.append(render(key if maximum else "hit_immediate", sheet=row["character_id"]))
        else:
            lines.append(render("hit_death_manual"))
    elif maximum is False and content().death and not pending.get("fatal"):
        lines.append(render("hit_later", sheet=row["character_id"]))
    if pending.get("effects"):
        lines.append(render("hit_effect_due", cost=gear.cost(pending["effects"][0])))
    elif pending.get("excess"):
        lines.append(render("hit_excess", amount=pending["excess"]))
    suit["pending"] = json.dumps(pending) if pending.get("effects") or pending.get("excess") else ""


def valid_kind(kind, book):
    codes = kind.split("&")
    return (len(codes) <= 2 and len({c.rstrip("+-") for c in codes}) == len(codes)
            and all((c[:-1] if c.endswith(("+", "-")) else c) in book["wounds"] for c in codes))


def prepare(call, row, suit, scores, data):
    """Return a description and a continuation that runs only after agreement."""
    if not row["finished"]:
        return refuse("roll_draft")
    move = data["move"]
    pending = json.loads(suit["pending"] or "{}")
    if move.startswith("keep_"):
        choice = next((i for i in pending.get("items", ()) if move == f'keep_{i["face"]}'), None)
        if not choice:
            return refuse("hit_gone")
        del pending["items"]

        def keep(lines):
            apply_effect(row, suit, choice, lines, pending)
            settle(call, row, suit, pending, lines)
        return [gear.choice_text(choice), render("hit_manual")], keep
    if pending.get("items"):
        return refuse("hit_waiting", kind=escape(pending["kind"]))
    if pending.get("effects"):
        cost = gear.cost(pending["effects"][0])
        if move not in gear.EFFECTS:
            return refuse("hit_effect_due", cost=cost)

        def effect(lines):
            roll_effect(call, row, scores, pending, move, lines)
            settle(call, row, suit, pending, lines)
        return [render("hit_cost_preview", label=render("hit_" + move), cost=cost)], effect
    if move in gear.EFFECTS:
        return refuse("hit_gone")
    if move.startswith("reduce_"):
        code = next((k for k in content().scores if gear.reduction_key(k) == move), None)
        if not pending.get("excess") or code not in scores or code not in content().scores:
            return refuse("hit_gone")
        if scores[code] - pending["excess"] < -99_999_999:
            return refuse("roll_limit")
        scores[code] -= pending["excess"]
        suit["pending"] = ""
        return [], None
    if pending.get("excess"):
        return refuse("hit_excess", amount=pending["excess"])
    if row["health"] == 0 and not data.get("direct"):
        return refuse("hit_zero")
    book = content().combat
    kind = (data.get("kind") or "").strip().lower()
    lines = []
    direct = data.get("direct")
    if move == "bleed" or move.startswith("bleed_"):
        amount = suit["bleeding"]
        if not amount:
            return refuse("hit_gone")
        if move.startswith("bleed_"):
            kind = move[6:]
        if amount >= row["health"] and not kind:
            return refuse("hit_choose_type")
        lines.append(render("hit_bleed", n=amount))
    elif direct:
        if any(data.get(k) is not None for k in ("amount", "cover", "breaks")) or data.get("aa"):
            return refuse("hit_direct_only")
        amount = 0
        lines.append(render("hit_direct"))
    else:
        amount = data.get("amount")
        if type(amount) is not int or not 0 <= amount <= 99999999:
            return refuse("hit_amount")
        cover = {}
        if data.get("cover"):
            cover = book["cover"].get(gear.find(book["cover"], data["cover"]))
            if not cover:
                return refuse("hit_no_cover", covers=", ".join(book["cover"]))
        amount = protection(suit, amount, cover, data.get("aa"), data.get("breaks"), lines)
        if not isinstance(amount, int):
            return amount
    codes = kind.split("&")
    if kind:
        if not valid_kind(kind, book):
            return refuse("hit_type", choices=", ".join(book["wounds"]))
        lines.insert(0, render("hit_kind", kind=escape(kind)))
    elif "care_event" in data and amount >= row["health"]:
        return refuse("care_column", amount=data["amount"])
    elif move == "damage" and "care_event" not in data or amount >= row["health"]:
        return refuse("hit_type", choices=", ".join(book["wounds"]))
    if not direct and amount < row["health"]:
        row["health"] -= amount
        return lines, None

    gained = 1
    if not direct:
        original, maximum = row["health"], row["max_health"]
        gained, row["health"] = pools(original, maximum, amount)
        # The track calls for a save. Never run past it charging extra draws.
        room = max(1, row["max_wounds"] - row["wounds"])
        beyond = gained > room
        gained = min(gained, room)
        if gained * sum(1 + code.endswith(("+", "-")) for code in codes) > MAX_DICE_COUNT:
            return refuse("hit_many_manual", n=gained)
        if beyond:
            row["health"] = 0
        carry = amount - original - (gained - 1) * maximum
        lines.append(render("hit_carry", maximum=maximum, amount=carry))
        if row["health"] == original:
            lines.append(render("hit_same", n=original))
        if beyond:
            lines.append(render("hit_more"))
            if carry > maximum:
                lines.append(render("hit_remainder", amount=carry-maximum))
    if row["wounds"] + gained > 99_999_999:
        return refuse("roll_limit")
    row["wounds"] += gained
    if row["wounds"] > row["max_wounds"]:
        lines.append(render("hit_beyond"))
    lines.append(render("hit_draw" if gained == 1 else "hit_draws", kind=escape(kind), n=gained))

    if not call.confirmed:
        lines.append(render("hit_pending" if gained == 1 else "hit_multiple"))
        columns = [book["wounds"][code.rstrip("+-")]["rows"] for code in codes]
        if any("minimum" in a and "stress" in b for col in columns for other in columns
               for a in col for b in other if col is not other or a is b):
            lines.append(render("hit_order"))

    def finish(notes):
        results = [draw(call, code, notes) for _ in range(gained) for code in codes]
        notes.append(render("hit_manual"))
        settle(call, row, suit, dict(more=results, maximum=row["wounds"] == row["max_wounds"]), notes)
    return lines, finish
