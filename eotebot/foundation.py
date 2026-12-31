"""One projection for the guided steps, confirmation and sheet write (core pp. 34–53, 92)."""
from collections import Counter
import json

from engine.text.i18n import render
from engine.text.post_text import escape_typed as escape
from eotebot.content import content
from eotebot.dice import digest


def draft(tx, n):
    row = tx.execute("SELECT d.answers,d.version,d.revision,c.revision,d.stage FROM eote_creation d "
                     "JOIN characters c USING(character_id) JOIN eote_sheets s USING(character_id) "
                     "WHERE d.character_id=? AND s.finished=0", (n,)).fetchone()
    if row is None:
        return None
    if row[2] != row[3] or row[1] != (content().creation or {}).get("digest"):
        return {}  # No interpretation of obsolete answers, even on Review.
    answers = json.loads(row[0])
    if row[4] == "applied":
        answers["applied"] = True
    return answers if compatible(answers) else {}


def tree_pin(a):
    tree = spec(a)
    codes = {k for row in tree["rows"] for k in row} if tree else set()
    codes.update((species(a) or {}).get("talents", ()))
    return digest([career(a), tree, {k: content().trees["talents"][k] for k in sorted(codes)}])


def compatible(a):
    """Check even unpinned foundation drafts before exposing answers to any screen."""
    job, tree, origin = career(a), spec(a), species(a)
    if ("career" in a and not job or "spec" in a and not tree or "species" in a and not origin
            or "tree_pin" in a and a["tree_pin"] != tree_pin(a)):
        return False
    applied = a.get("applied")
    if applied and not (job and tree and origin):
        return False
    if "option" in a and not (origin and option(a)):
        return False
    if applied and origin.get("options") and not option(a):
        return False

    def valid(key, eligible, count):
        picks = a.get(key, ())
        return (len(set(picks)) == len(picks) and set(picks).issubset(eligible)
                and (len(picks) == count if applied else len(picks) <= count))

    # While changing species the two tree picks survive until the new allowances apply.
    limits = allowances(a) if origin else dict(career=8, specialisation=4)
    if not valid("basic", job["skills"] if job else (), limits["career"]):
        return False
    if not valid("bonus", tree["skills"] if tree else (), limits["specialisation"]):
        return False
    if origin:
        for key, keys, count in grants(a):
            if len(keys) == count:
                continue
            if not keys:
                keys = set(content().skills).difference(flags(a)) if tree else ()
            if not valid(key, keys, count):
                return False
        if any(rank > 2 for rank in ranks(a).values()):
            return False
    return True


def find(rows, key):
    return next((r for r in rows if r["key"] == key), None)


def obligation():
    return content().creation["obligation"]


def costs(a):
    totals = Counter()
    for row in obligation()["extras"]:
        if row["key"] in a.get("extras", ()):
            totals[row["bonus"]] += row["amount"]
            totals["cost"] += row["cost"]
    return totals


def labels(a):
    if "own" in a:
        return [a["own"]]
    return [find(obligation()["types"], key)["label"] for key in a.get("types", ())]


def odd(a):
    value = a.get("value", 0)
    return len(a.get("types", ())) == 2 and value > 1 and value % 2


def obligation_total(a):
    return a["value"] + costs(a)["cost"]


def obligation_limit(a):
    # The floor is per character, including extras, not per share (pp. 43, 311).
    if "value" not in a:
        return ""
    total = obligation_total(a)
    if total < 5:
        if a["value"] == 1 and len(a["types"]) == 2:
            return render("build_zero_split")
        return render("build_minimum")
    if total > 100:
        return render("build_over")
    return ""


def debt(a):
    types = labels(a)
    value = a.get("value")
    if not types:
        return str(value or "")
    if not value or obligation_total(a) < 5 or odd(a) and "larger" not in a:
        return " · ".join([*types, str(value)] if value else types)
    if len(types) == 1:
        return f"{types[0]} {value}"
    return ", ".join(f"{label} {value // 2 + int(odd(a) and a['larger'] == i)}"
                     for i, label in enumerate(types))


def obligation_line(a):
    total = obligation_total(a)
    if total < 5:
        return render("build_proposed", types=", ".join(labels(a)), total=total,
                      warning=obligation_limit(a))
    return render("build_debt", split=debt(a), extra=total - a["value"], total=total)


def obligation_key(a):
    # A typed copy keeps only the signed-off numeric terms written into Notes.
    return render("build_amounts", start=a["value"], total=obligation_total(a))


def notes(a):
    lines = [obligation_line(a)]
    if costs(a)["cost"] > a["value"]:
        lines.append(render("build_over_note"))
    if costs(a)["cost"] > a["value"] or not 5 <= obligation_total(a) <= 100:
        lines.append(obligation_key(a))
    if form := option(a):
        lines.append(render("build_form_note", label=form["label"]))
    return "\n".join(lines)


def spending(a):
    if obligation_total(a) > 100:
        return render("build_over")
    return render("advance_check")


def species(a):
    return find(content().creation["species"], a.get("species"))


def career(a):
    return content().trees["careers"].get(a.get("career"))


def spec(a):
    row = content().trees["specialisations"].get(a.get("spec"))
    return row if row and row["career"] == a.get("career") else None


def option(a):
    return find(species(a).get("options", ()), a.get("option"))


def talents(a):
    return [content().trees["talents"][k]["label"] for k in species(a)["talents"]]


def skill(key):
    return content().skills[key]["label"]


def names(keys):
    return ", ".join(map(skill, keys))


def flags(a):
    return tuple(dict.fromkeys((*career(a)["skills"], *spec(a)["skills"])))


def grants(a):
    for i, grant in enumerate(species(a)["skills"]):
        yield f"grant{i}", grant["from"], grant["count"]


def allowances(a):
    return species(a).get("picks", content().creation["picks"])


def groups(a):
    picks = allowances(a)
    yield "basic", career(a)["skills"], picks["career"]
    yield "bonus", spec(a)["skills"], picks["specialisation"]
    for key, keys, count in grants(a):
        if not keys:
            yield key, [k for k in content().skills if k not in flags(a)], count


def ranks(a):
    result = Counter(a.get("basic", []) + a.get("bonus", []))
    for key, keys, count in grants(a):
        result.update(keys if len(keys) == count else a.get(key, []))
    return result


def funds(a):
    extra = costs(a)
    xp = species(a)["xp"] + (option(a) or {}).get("xp", 0) + extra["xp"]
    return xp, content().creation["credits"]["start"] + extra["credits"]


def scores(row):
    return ", ".join(f"{label} {row['scores'][key]}" for key, label in content().characteristics.items())


def bases(row):
    return render("build_bases", wound=row["wound"], strain=row["strain"], xp=row["xp"])


def totals(a):
    xp, credits = funds(a)
    extra = costs(a)
    return render("build_totals", base=species(a)["xp"], option=(option(a) or {}).get("xp", 0),
                  extra=extra["xp"], xp=xp, start=content().creation["credits"]["start"],
                  bonus=extra["credits"], credits=credits)


def identity(a):
    label = species(a)["label"]
    if form := option(a):
        label += " · " + form["label"]
    return " · ".join((label, career(a)["label"], spec(a)["label"]))


def foundation(a):
    trained = ranks(a)
    marked = flags(a)
    for line in (identity(a), scores(species(a)), bases(species(a)), totals(a), notes(a)):
        yield escape(line)
    yield spending(a)
    for kind, codes in (("marked", marked), ("outside", [k for k in trained if k not in marked])):
        if codes:
            yield render("build_" + kind, skills=", ".join(f"{skill(k)} {trained[k]}" for k in codes))
    if free := talents(a):
        yield render("build_talents", talents=", ".join(free))
