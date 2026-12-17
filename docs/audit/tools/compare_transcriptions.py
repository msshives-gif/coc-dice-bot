"""Compare two independent transcriptions of the Pulp Cthulhu data tables.

Usage: python compare_transcriptions.py <repo_root> <x_transcription.json>

Left side: the repository's data/pulp/*.json (lane A). Right side: the independent
transcription (lane X). Prints every disagreement; exit code 1 if there is any.
Neither side is the authority: each disagreement is settled against the book text.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

APOSTROPHE = chr(0x2019)
TIMES = chr(0xD7)


def norm(s: str) -> str:
    s = s.lower().replace(APOSTROPHE, "'").replace("&", "and")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split())


def canon_formula_terms(terms) -> str:
    out = []
    for t in terms:
        stats = sorted(t["stats"])
        joiner = t.get("join", "|")
        out.append((f"({joiner.join(stats)})" if len(stats) > 1 else stats[0]) + f"*{t['mult']}")
    return "+".join(sorted(out))


def canon_formula_text(text: str) -> str:
    t = text.upper().replace(" ", "").replace(TIMES, "*")
    parts, depth, cur = [], 0, ""
    for ch in t:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "+" and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    out = []
    for p in parts:
        m = re.fullmatch(r"\(?([A-Z|+*0-9]+?)\)?\*(\d+)", p)
        if not m:
            out.append("?" + p)
            continue
        inner, mult = m.group(1), m.group(2)
        inner = re.sub(r"\*\d+", "", inner)
        if "+" in inner:
            # "(DEX+STR)*2" as printed for two occupations: the same as two separate terms
            out.extend(f"{s}*{mult}" for s in inner.split("+"))
            continue
        stats = sorted(inner.split("|"))
        out.append((f"({'|'.join(stats)})" if len(stats) > 1 else stats[0]) + f"*{mult}")
    return "+".join(sorted(out))


def main() -> int:
    root, xpath = Path(sys.argv[1]), Path(sys.argv[2])
    x = json.loads(xpath.read_text(encoding="utf-8"))
    load = lambda name: json.loads((root / "data" / "pulp" / name).read_text(encoding="utf-8"))
    problems = []
    say = problems.append

    # archetypes
    a = {norm(e["name"]): e for e in load("archetypes.json")["archetypes"]}
    b = {norm(e["name"]): e for e in x["archetypes"]}
    for k in sorted(set(a) ^ set(b)):
        say(f"archetype only on one side: {k} ({'A' if k in a else 'X'})")
    for k in sorted(set(a) & set(b)):
        if sorted(a[k]["core"]) != sorted(b[k]["core"]):
            say(f"archetype {k}: core A={sorted(a[k]['core'])} X={sorted(b[k]['core'])}")
        if "skills_as_printed" in a[k]:    # the as-printed lists were later removed from the data
            sa = sorted(norm(s) for s in a[k]["skills_as_printed"])
            sb = sorted(norm(s) for s in b[k]["skills"])
            if sa != sb:
                say(f"archetype {k}: skills differ; only A={sorted(set(sa) - set(sb))} only X={sorted(set(sb) - set(sa))}")
        oa = sorted(norm(s) for s in a[k]["suggested_occupations"])
        ob = sorted(norm(s) for s in b[k]["occupations"])
        if oa != ob:
            say(f"archetype {k}: occupations differ; only A={sorted(set(oa) - set(ob))} only X={sorted(set(ob) - set(oa))}")
        if a[k]["page"] != b[k]["page"]:
            say(f"archetype {k}: page A={a[k]['page']} X={b[k]['page']}")

    # talents
    ta = {(e["table"], e["roll"]): e for e in load("talents.json")["talents"]}
    tb = {(e["table"], e["roll"]): e for e in x["talents"]}
    for k in sorted(set(ta) ^ set(tb)):
        say(f"talent slot only on one side: {k} ({'A' if k in ta else 'X'})")
    for k in sorted(set(ta) & set(tb)):
        if norm(ta[k]["name"]) != norm(tb[k]["name"]):
            say(f"talent {k}: name A={ta[k]['name']!r} X={tb[k]['name']!r}")
        if ta[k].get("luck_cost") != tb[k].get("luck_cost"):
            say(f"talent {k} {ta[k]['name']}: luck_cost A={ta[k].get('luck_cost')!r} X={tb[k].get('luck_cost')!r}")

    # occupations
    oa = {norm(e["name_en"]): e for e in load("occupations.json")["occupations"]}
    ob = {norm(e["name"]): e for e in x["occupations"]}
    for k in sorted(set(oa) ^ set(ob)):
        say(f"occupation only on one side: {k} ({'A' if k in oa else 'X'})")
    for k in sorted(set(oa) & set(ob)):
        fa, fb = canon_formula_terms(oa[k]["skill_points"]), canon_formula_text(ob[k]["formula"])
        if fa != fb:
            say(f"occupation {k}: formula A={fa} X={fb} (X raw {ob[k]['formula']!r})")
        if list(oa[k]["credit_rating"]) != list(ob[k]["cr"]):
            say(f"occupation {k}: credit rating A={oa[k]['credit_rating']} X={ob[k]['cr']}")
        if "skills_as_printed" in oa[k]:    # removed from the data later; skipped when absent
            sa = sorted(norm(s) for s in oa[k]["skills_as_printed"])
            sb = sorted(norm(s) for s in ob[k]["skills"])
            if sa != sb:
                say(f"occupation {k}: printed skills differ; only A={sorted(set(sa) - set(sb))} only X={sorted(set(sb) - set(sa))}")
        if oa[k].get("page") != ob[k].get("page"):
            say(f"occupation {k}: page A={oa[k].get('page')} X={ob[k].get('page')}")

    # tables
    tables = load("tables.json")["tables"]
    for name in ("insane_talents", "bout_real_time", "bout_summary"):
        ra = {tuple(e["roll"]): norm(e["name"]) for e in tables[name]["entries"]}
        rb = {(tuple(e["roll"]) if isinstance(e["roll"], list) else (e["roll"], e["roll"])): norm(e["name"]) for e in x[name]}
        for k in sorted(set(ra) | set(rb)):
            if ra.get(k) != rb.get(k):
                say(f"table {name} roll {k}: A={ra.get(k)!r} X={rb.get(k)!r}")
    na, nb = len(tables["failed_casting"]["entries"]), len(x["failed_casting"])
    if na != nb:
        say(f"table failed_casting: A has {na} entries, X has {nb}")

    counts = {"archetypes": (len(a), len(b)), "talents": (len(ta), len(tb)), "occupations": (len(oa), len(ob))}
    print("counts (A, X):", counts)
    print("X doubts:", json.dumps(x.get("doubts", []), indent=1))
    print(f"{len(problems)} disagreement(s)")
    for p in problems:
        print(" -", p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
