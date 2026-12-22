"""Cross-check displayed balances against the projection, including intermediate steps."""
from collections import Counter
import re
import sys

if __package__:
    from .compare import records
else:
    from compare import records

RESOURCE = {"HP": "hp", "MP": "mp", "SAN": "san", "理智": "san", "幸运": "luck", "Luck": "luck"}
CURRENT = re.compile(r"(HP|MP|SAN|理智|Luck|幸运) (\d+|—)(?:\s*/\s*(\d+|—))?")
ADJUST = re.compile(r"(HP|MP|SAN|理智|Luck|幸运) (\d+) → (\d+)(?: of |，上限 )(\d+)[ (（]+([+-]\d+)")
ROLL = re.compile(r"(?:Roll|检定) #⟨(r\d+)⟩")
SHEET = re.compile(r"#⟨(h\d+)⟩")
MAX_CHANGE = {
    "hp": re.compile(r"(?:Max HP|生命值上限) (\d+) → (\d+)"),
    "mp": re.compile(r"(?:Max MP|魔法值上限) (\d+) → (\d+)"),
    "san": re.compile(r"(?:Max SAN|理智上限) (\d+) → (\d+)"),
}


def number(value):
    return None if value in (None, "—") else int(value)


class Balances:
    def __init__(self, seed, report=None):
        self.report = report
        self.state = {}
        self.count = Counter()
        self.receipts = set()
        self.update(seed)

    def update(self, facts):
        for k, v in facts.items():
            if k.startswith(("hero/", "roll/", "participation/", "history/")):
                if v is None:
                    self.state.pop(k, None)
                else:
                    self.state[k] = v

    def match(self, field, shown, expected):
        self.count[field] += 1
        if shown != expected:
            raise ValueError(f"displayed {field} {shown!r}, projected {expected!r}")

    def hero(self, title, notices=()):
        ids = [v["hero"] for v in self.state.values() if v.get("hero") and "ownerUser" in v
               and (title == v["name"] or title.startswith(v["name"] + " — "))]
        if len(ids) > 1:
            ids = [hero for hero in ids if any(n["hero"] == hero for n in notices)]
        if len(ids) != 1:
            raise ValueError(f"ambiguous hero {title!r}: {ids}")
        return ids[0]

    def points(self, hero):
        return {**self.state[f'hero/["{hero}"]'], **self.state[f"hero/{hero}/computed"]}

    def resources(self, text, hero):
        values = self.points(hero)
        found = set()
        for label, current, maximum in CURRENT.findall(text.replace("*", "")):
            field = RESOURCE[label]
            if field in found:
                continue
            found.add(field)
            self.match(field, number(current), values[field])
            if field != "luck" or maximum:
                self.match(field + "Max", number(maximum), 99 if field == "luck" else values[field+"Max"])
        if len(found) != 4:
            raise ValueError(f"incomplete resources: {text}")

    def maximum(self, row, hero, field, shown, line, previous, points):
        """A receipt can be composed on either side of a change to the cap."""
        after = 99 if field == "luck" else points[field + "Max"]
        old = previous.get(f"hero/{hero}/computed")
        before = after if old is None or field == "luck" else old[field + "Max"]
        if field in MAX_CHANGE:
            for start, end in MAX_CHANGE[field].findall(line):
                self.match("maximum.before", int(start), before)
                self.match("maximum.after", int(end), after)
        if shown not in (before, after):
            raise ValueError(f"displayed {field} maximum {shown}, projected {before} before and {after} after")
        when = "unchanged" if before == after else "before" if shown == before else "after"
        self.count["adjust.maximum." + when] += 1
        if self.report and before != after:
            self.report(f"{row['scenario']} step {row['step']} {hero} {field} maximum {before} → {after}, "
                        f"receipt {shown} ({when})")

    def check(self, row):
        previous = {k: self.state.get(k) for k in row["facts"] if k.endswith("/computed")}
        self.update(row["facts"])
        for msg in row["messages"]:
            parts = [msg.get("content") or ""]
            for embed in msg.get("embeds", []):
                title = embed.get("title", "")
                description = embed.get("description", "")
                parts.append(description)
                footer = embed.get("footer", {}).get("text", "")
                for f in embed.get("fields", []):
                    if f["name"] in ("Status", "Session resources", "本团资源"):
                        shown = SHEET.search(footer)
                        hero = shown[1] if shown else self.hero(title)
                        self.match("name", title.split(" — ")[0], self.points(hero)["name"])
                        self.resources(f["value"], hero)
                    if f["name"] == "Characteristics":
                        hero = SHEET.search(footer)
                        for stat, value in re.findall(r"\*\*([A-Z]{3})\*\* (\d+|—)", f["value"]):
                            self.match(stat, number(value), self.points(hero[1] if hero else self.hero(title))[
                                "char" + stat.title()])
                if title.startswith(("🕯️ Keeper Console", "🕯️ 守秘人控制台")):
                    for name, text in re.findall(r"\*\*(.+?)\*\* \(<@\d+>\) — ([^\n]+)", description):
                        self.resources(text, self.hero(name))
                roll = ROLL.search(footer)
                if roll:
                    info = self.state[f'roll/["{roll[1]}"]']
                    for value in re.findall(r"## 🎲 \x60(\d+)\x60", description):
                        self.match("natural", int(value), info["natural"])
                    for value in re.findall(r"\*\*(?:Target|目标)[:：]\*\* \x60(\d+)\x60", description):
                        self.match("target", int(value), info["target"])
            for part in parts:
                for line in part.splitlines():
                    for m in ADJUST.finditer(line):
                        names = re.findall(r"\*\*([^*\n]+)\*\* · ", line[:m.start()])
                        if not names:
                            raise ValueError("unnamed adjustment " + line)
                        field = RESOURCE[m[1]]
                        notices = [v for k, v in row["facts"].items() if v and k.startswith("notice/")
                                   and v["field"] == field
                                   and (v["oldValue"], v["newValue"]) == (int(m[2]), int(m[3]))]
                        hero = self.hero(names[-1], notices)
                        points = self.points(hero)
                        receipt = msg["post"], hero, field, m[2], m[3], m[4]
                        # An edit can leave the original receipt on an old post.
                        # Its values must have matched when first posted.
                        if receipt not in self.receipts:
                            self.match("adjust." + field, int(m[3]), points[field])
                            self.maximum(row, hero, field, int(m[4]), line, previous, points)
                            self.receipts.add(receipt)
                        self.match("adjust.delta", int(m[5]), int(m[3])-int(m[2]))


def audit(paths):
    errors, totals = Counter(), Counter()
    for path in paths:
        seeds = {}
        for spec, steps in records(path):
            if "seed" in spec:
                seeds[spec["seed"]] = spec["facts"]
            if steps:
                check = Balances(seeds[spec["fixture"]], report=print)
                for row in steps:
                    try:
                        check.check(row)
                    except (KeyError, ValueError) as exc:
                        if str(exc) not in errors:
                            print(spec["scenario"], row["step"], str(exc)[:200])
                        errors[str(exc)] += 1
                totals.update(check.count)
    print(totals, sum(errors.values()), "inconsistencies")
    return int(bool(errors))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(audit(sys.argv[1:]))
