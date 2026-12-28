"""Roll cards and history lines show the readings and outstanding consequences of a test."""
from engine.text.i18n import render
from engine.text.post_text import escape_markdown

from moshbot import attacks, rules


def duration_text(item):
    d = item["duration"]
    return render("duration", dice=", ".join(map(str, item["time"])), amount=sum(item["time"]), unit=d["unit"])


def describe(roll, campaign=None):
    kind = roll["kind"]
    if kind == "undo":
        note = render("roll_undone" if campaign else "roll_undone_solo")
        if roll.get("spent"):
            note += " " + render("hit_spent")
        return [note] + [
            render("roll_change", field=k, old=a, new=b) for k, a, b in roll.get("restored", ())]
    if kind == "loss":
        return [render("roll_change", field=roll["label"], old=roll["before"], new=roll["after"])]
    if kind == "relief":
        lines = []
    elif kind == "draw":
        mark = {0: "", 1: " [+]", -1: " [−]"}[roll["edge"]]
        lines = [render("panic_faces", mark=mark, faces=", ".join(map(str, roll["faces"])))]
    elif kind == "row":
        lines = [render("roll_selected")]
    else:
        lines = dice_lines(roll)
    lines.extend(row_lines(roll.get("rows", ()), offered=bool(roll.get("crew"))))
    for k, old, new in roll["changes"]:
        lines.append(render("roll_change", field=render("field_" + k), old=old, new=new))
    return lines


def row_lines(rows, preview=False, offered=False):
    """Show only the current preview. Earlier versions would repeat each instruction."""
    lines = []
    for item in rows:
        if item.get("deferred"):
            continue
        lines.append(f'**{item["face"]} · {item["name"]}**')
        if preview:
            if "extra" in item:
                lines.append(render("roll_extra", count=item["extra"]))
            for key, sign in (("stress", "+"), ("minimum", "+"), ("wounds", "−")):
                if key in item:
                    field = "max_wounds" if key == "wounds" else key
                    lines.append(f'{render("field_" + field)} {sign}{item[key]}')
            if rules.needs_relief(item):
                lines.append(render("roll_relief_due", sides=item["relief"]))
            if duration := item.get("duration"):
                lines.append(render("roll_duration_due", count=duration["dice"], sides=duration["sides"],
                                    unit=duration["unit"]))
        if "amount" in item:
            mark = {0: "", 1: " [+]", -1: " [−]"}.get(item.get("edge", 0))
            dice = ", ".join(map(str, item.get("dice", [item["amount"]])))
            lines.append(render("roll_relief", sides=item["relief"], mark=mark, dice=dice, amount=item["amount"]))
        if "time" in item:
            lines.append(duration_text(item))
        if "excess" in item:
            lines.append(render("roll_excess", n=item["excess"]))
        if "condition" in item:
            key = "roll_condition" if item.get("code") else "roll_uncoded"
            if "echo" in item:
                key = "crew_echo"
            lines.append(item["condition"] if preview else render(key, note=item["condition"]))
            if item.get("code") == "mute":
                lines.append(render("sheet_bind"))
        if "all_stress" in item:
            lines.append(render("crew_order", n=item["all_stress"]))
        if "once" in item and not ((offered or preview) and ("all_stress" in item or "close_stress" in item)):
            lines.append(render("roll_once", note=item["once"]))
        if "manual" in item:
            lines.append(render("roll_manual", note=item["manual"]))
        if "manual_floor" in item:
            lines.append(render("roll_high", amount=item["manual_floor"]))
        if item.get("danger"):
            lines.append(render("sheet_danger"))
    return lines


def remaining(faces, rows):
    """The journal has draw order. Each missing child precedes its own parent's floor."""
    drawn = iter(faces)
    by_face = {item["face"]: item for item in rows}
    steps = []

    def visit():
        face = next(drawn, None)
        if face is None:
            steps.append(render("roll_draw"))
            return
        item = by_face[face]
        for _ in range(item.get("extra", 0)):
            visit()
        if steps:
            steps.append(render("roll_defer", name=item["name"], amount=item.get("minimum", 0)))

    visit()
    return " → ".join(steps)


def chain_lines(history):
    # The entry which drew the rows owns their dice. A later relief press owns the latest preview.
    def drawn(v):
        return v.record.get("drawing") or v.record.get("waiting") or v.record.get("rows")

    draw = next((v for v in history if drawn(v)), None)
    if not draw:
        return []
    current = next(v for v in reversed(history) if drawn(v))
    latest, rows = current.record, drawn(current)
    lines = []
    chain = next((v.record["chain"] for v in reversed(history) if v.record.get("chain")), ())
    if len(chain) > 1:
        faces = [item["face"] for item in chain]
        lines.append(render("roll_draws", faces=" → ".join(map(str, faces))))
    elif len(rows) > 1:
        # Earlier readings bundled extra throws with the initial Panic or row choice.
        start = 1 if draw.record["kind"] == "panic" else 0
        faces = [draw.record["kept"]] + [t.faces[0] for t in draw.throws[start:start + len(rows) - 1]]
        lines.append(render("roll_draws", faces=" → ".join(map(str, faces))))
    if latest.get("drawing"):
        if history[-1].record.get("choices"):
            lines.append(render("draw_select", n=latest["pending"]))
        for item in rows:
            if item.get("deferred"):
                lines.append(render("draw_parent", name=item["name"], count=item["extra"],
                                    floor=item.get("minimum", 0)))
    if latest.get("waiting") or latest.get("drawing") and any(not r.get("deferred") for r in rows):
        lines.append(render("roll_preview"))
        lines.extend(row_lines(rows, preview=True))
    if len(rows) > 1 and latest.get("pending") and not latest.get("drawing"):
        lines.append(render("roll_remaining", n=latest["pending"], steps=remaining(faces, rows)))
    if len(rows) > 1 and not chain:
        lines.append(render("roll_sign_scope"))
    elif any("time" in item for item in rows):
        lines.append(render("timer_sign"))
    return lines


def dice_lines(roll):
    kind = roll["kind"]
    panic = kind == "panic"
    label = roll["label"]
    edge = {0: "", 1: " [+]", -1: " [−]"}[roll["edge"]]
    if roll["skill"] or roll.get("bonus"):
        label += f' · {roll["base"]}'
    if skill := roll["skill"]:
        label += f' + {skill["name"]} {0 if roll.get("muted") else skill["bonus"]}'
    if roll.get("bonus"):
        label += f' + {roll["bonus"]} ({escape_markdown(roll["reason"])})'
    if roll["save"]:
        label += " · " + roll["save"]
    dice = [str(f) if panic else f"{f:02}" for f in roll["faces"]]
    if roll.get("choices"):
        lines = [render("roll_pair", label=label + edge, target=roll["target"], dice=", ".join(dice))]
    else:
        kept = str(roll["kept"]) if panic else f'{roll["kept"]:02}'
        lines = [render("roll_line", label=label + edge, op=">" if panic else "<", target=roll["target"],
                        dice=", ".join(dice), kept=kept, result=rules.verdict(roll))]
    if roll.get("cancelled"):
        lines.append(render("roll_cancelled"))
    lines.extend(roll.get("applied", ()))
    if roll.get("fixed"):
        lines.append(render("roll_fixed"))
    if roll["critical"] and "downtime" not in roll:
        lines.append(render("roll_critical_note"))
    if roll.get("attack"):
        lines.extend(attacks.lines(roll))
    if roll.get("care"):
        lines.append(roll["care"])
    if roll.get("recovery"):
        lines.append(roll["recovery"])
    if kind == "rest" and roll["passed"]:
        lines.append(render("roll_rest_note", amount=roll["relief"]))
    return lines
