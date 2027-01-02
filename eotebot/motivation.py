"""Motivation choices and recorded rolls (core pp. 94–97)."""
from engine.table import contracts as c
from engine.table.journal import Line
from engine.text.post_text import escape_typed as escape

from eotebot import foundation as f
from eotebot.content import content
from eotebot.creation import button, menu, panel, word


def categories():
    return content().creation["motivation"]["categories"]


def band(rows, face):
    return next((r for r in rows if r["low"] <= face <= r["high"]), None)


def describe(result):
    if "own" in result:
        return result["own"]
    parts = []
    for key, entry in result.get("items", ()):
        row = f.find(categories(), key)
        parts.append(row["label"] + " · " + f.find(row["table"], entry)["label"])
    return ", ".join(parts)


def notes(a):
    for key in ("motive", "front"):
        if value := describe(a.get(key, {})):
            title = "hidden" if key == "motive" and a.get("secret") else key
            yield word(title) + " · " + value


def pending(a):
    return next((k for k in ("motive", "front") if a.get(k, {}).get("pair") is not None), None)


def missing(a):
    if pending(a):
        return word("pair")
    if not describe(a.get("motive", {})):
        return word("need_motive")
    return ""


def view(a, *, shared=False):
    secret = a.get("secret")
    lines = [word("permission_motive"), word("stop_secret" if shared else "privacy" if secret else "announce")]
    controls = [button("mot_roll", word("reroll")) if a.get("motive") else button("mot_roll", kind="step"),
                button("mot_own", fields=(c.FormField("label", "", maximum=40, required=True,
                                                      caption=word("motive")),)),
                button("secret", word("reveal" if secret else "secret"), disabled=shared)]
    if key := pending(a):
        chosen = a[key]["pair"]
        remaining = [r for r in categories() if r["key"] not in chosen]
        if remaining:
            controls.append(menu("pair_second" if chosen else "pair_first", remaining))
        else:
            lines.append(word("pair_short"))
        if chosen:
            lines.append(word("chosen") + " · " + f.find(categories(), chosen[0])["label"])
    else:
        controls.append(menu("category", categories()))
        if category := f.find(categories(), a.get("category")):
            controls.append(menu("entry_choice", category["table"]))
            lines.append(category["label"])
    if secret and describe(a.get("motive", {})):
        controls.append(button("front"))
        lines.append(word("front_rule"))
    for key in ("motive", "front"):
        if result := a.get(key):
            lines.extend(readings(result))
    return panel(controls, *lines, *map(escape, notes(a)))


def readings(result):
    if "die" in result:
        row = band(categories(), result["die"])
        yield f'd10 · {result["die"]} · ' + (row["label"] if row else word("double"))
    for (key, entry), face in zip(result.get("items", ()), result.get("rolls", ())):
        yield f'd100 · {face} · ' + describe({"items": [(key, entry)]})


def roll_entries(call, result, keys):
    result["items"], result["rolls"] = [], []
    for key in keys:
        face, = call.dice(1, 100)
        result["rolls"].append(face)
        result["items"].append((key, band(f.find(categories(), key)["table"], face)["key"]))


def record(call, a, key, choice, fields, lines):
    if key == "secret":
        a["secret"] = not a.get("secret")
        if not a["secret"]:
            a.pop("front", None)
        return
    if key == "category":
        a["category"] = choice
        return
    target = "front" if key == "front" else "motive"
    if key in ("pair_first", "pair_second"):
        target = pending(a)
        result = a[target]
        if key == "pair_first":
            result["pair"] = [choice]
            return
        roll_entries(call, result, [*result.pop("pair"), choice])
        rolled = list(readings(result))[1:]
    else:
        category = a.pop("category", None)
        if target == "motive":
            a.pop("front", None)
        result = a[target] = {}
        if key == "mot_own":
            result["own"] = fields["label"].strip()
            return
        if key == "entry_choice":
            result["items"] = [(category, choice)]
            return
        result["die"], = call.dice(1, 10)
        if row := band(categories(), result["die"]):
            roll_entries(call, result, [row["key"]])
        else:
            result["pair"] = []
        rolled = readings(result)
    line_key = "private_roll" if a.get("secret") else "creation_roll"
    lines.extend(Line(line_key, None, text) for text in rolled)
