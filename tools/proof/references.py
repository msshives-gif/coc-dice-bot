"""Resolve positional and encoded links once both ends of a step are known."""
from copy import deepcopy
import re


class Links:
    def __init__(self, raw):
        self.raw = raw
        self.reverse = {}

    def handle(self, prefix, key):
        if key is None:
            return None
        if prefix not in self.reverse:
            self.reverse[prefix] = {n: k for k, n in self.raw.items()
                                    if k.startswith(prefix) and k[len(prefix):].isdigit()}
        number = self.raw.get(key, key)
        if isinstance(number, str) and number.isdecimal():
            number = int(number)
        return self.reverse[prefix].get(number, key)

    def damage(self, fact):
        key = fact["requestKey"]
        if key:
            fact["requestKey"] = re.sub(r"^(dmg|side):(\d+)\b",
                                        lambda m: m[1] + ":" + self.handle("r", m[2]), key)
        detail = fact["detail"]
        # A blast indexes hits by hero. Ordinary volleys use hit positions.
        if detail.get("blast_yards"):
            for label in ("applied_hits", "tough"):
                if label in detail:
                    detail[label] = {self.handle("h", k): v for k, v in detail[label].items()}
        for hit in (detail.get("applied_hits") or {}).values():
            hit[0] = self.handle("h", hit[0])
        for hit in (detail.get("tough") or {}).values():
            hit[0] = self.handle("e", hit[0])
            hit[3] = self.handle("h", hit[3])
        if "tough_lines" in detail:
            detail["tough_lines"] = {self.handle("h", iid): [self.handle("e", v) for v in events]
                                     for iid, events in detail["tough_lines"].items()}

    def history(self, fact):
        kind = fact["kind"]
        if kind in ("first_aid_fatal", "first_aid_died", "first_aid_spared", "pulp_augment_san",
                    "psy_treat", "psy_fumble", "psy_barred", "psychoanalysis_luck"):
            fact["ref"] = self.handle("r", fact["ref"])
        if kind == "psy_barred":
            fact["newValue"] = self.handle("h", fact["newValue"])
        if kind == "psychoanalysis_luck":
            fact["newValue"] = self.handle("r", fact["newValue"])
        if kind == "judged_roll" and isinstance(fact["oldValue"], list):
            fact["oldValue"] = [self.handle("e", n) for n in fact["oldValue"]]
        if kind in ("sanity_int", "sanity_int_after"):
            fact["newValue"] = re.sub(r"^#(\d+)", lambda m: "#" + self.handle("r", m[1]), fact["newValue"])

    def resolve(self, facts):
        blasts = {fact["damage"] for key, fact in facts.items()
                  if fact and key.startswith("damage/") and fact["detail"].get("blast_yards")}
        for path, fact in facts.items():
            if not fact:
                continue
            group = path.partition("/")[0]
            if group not in ("damage", "history", "soak", "notice"):
                continue
            # The adapter retains these rows for its next cell-by-cell audit.
            # Do not let serialization alter that baseline.
            fact = facts[path] = deepcopy(fact)
            if group == "damage":
                self.damage(fact)
            elif group == "history":
                self.history(fact)
            elif group == "soak":
                for line in fact["lines"] or ():
                    if fact["damage"] in blasts:
                        line[0] = self.handle("h", line[0])
                    line[1] = self.handle("e", line[1])
            elif group == "notice" and fact["attack"]:
                fact["attack"] = re.sub(r"^damage:(\d+)$", lambda m: "damage:" + self.handle("d", m[1]),
                                        fact["attack"])
        return facts


def bind(rows, seed):
    """Older parts included the number index and could leave links unresolved."""
    raw = seed.copy()
    for row in rows:
        raw.update(row["numbers"] if "numbers" in row else {})
        Links(raw).resolve(row["facts"])
