"""Taking and reading talents (core pp. 102–117, guide pp. 62–67).

Per-taking facts only. Requirements and effects read the current sheet. A test snapshots
its matching hooks instead, so later sheet edits cannot rewrite a result.
"""
from dataclasses import dataclass
import re

from engine.text.i18n import render
from engine.text.post_text import escape_markdown
from imbot import attacks
from imbot.content import content, find_name
from imbot.gear_content import parse_trait
from imbot.talent_content import choice_kind
from imbot.wounds import bonus


FIELDS = ("entry", "taking", "option", "subject", "source", "waived", "used", "rolled", "parent_id")
CREATION = ("creation", "faction", "role", "origin")
SOURCES = (*CREATION, "play", "gm", "random", "xp")
# Reusing a choice needs a ruling. Identical fields on different ladder steps are intentional.
DISPUTED = ("ask", "choose", "base_choose", "upgrade")
LIMIT = 250  # a storage guard, not a rule


def legacy_spans(text):
    """Top-level delimiters only. Keep the offsets into the unmodified field."""
    closing = {"(": ")", "[": "]", "{": "}"}
    stack, start = [], 0
    for end, char in enumerate(text):
        if char in closing:
            stack.append(closing[char])
        elif stack and char == stack[-1]:
            stack.pop()
        elif not stack and char in ",;\n":
            if text[start:end].strip():
                yield start, end
            start = end + 1
    if text[start:].strip():
        yield start, len(text)


def legacy_parts(text):
    return [text[a:b].strip() for a, b in legacy_spans(text)]


def identity(row):
    return row["entry"], row["option"].casefold(), row["subject"].casefold()


def rows(tx, character):
    held = []
    seen = set()
    for saved in tx.execute("SELECT * FROM im_talents WHERE character_id=? ORDER BY talent_id", (character,)):
        row = dict(saved)
        if identity(row) in seen and content().talents.entries[row["entry"]]["repeat"] in DISPUTED:
            row["duplicate"] = True
        seen.add(identity(row))
        held.append(row)
    return held


def effects(row):
    data = content().talents
    result = {k: v for part in data.parts(row) for k, v in part["effects"].items()}
    # p. 113. Each approved lineage has its own access and conditional Influence.
    base = data.entries[row["entry"]]["effects"]
    if "lineage" in base and not row.get("duplicate"):
        result["lineage"] = base["lineage"]
        if base.get("conditional"):
            result.update(conditional=True, influence=base["influence"])
    return result


def grants(held):
    """pp. 92–98, 110, 113–114. A particular topic opens only that topic."""
    result = set()
    for row in held:
        effect = effects(row)
        for key in effect.get("access", ()):
            result.add(key.replace(":$", ":" + row["subject"]).casefold())
        if "lineage" in effect:
            name, key = effect["lineage"]
            if name.casefold() == row["subject"].casefold():
                result.add(key.casefold())
    return result


def access_paths():
    """Restrictions whose access must be rechecked even when a row has advances."""
    data = content().talents
    paths = {}
    for key, entry in data.entries.items():
        for part in (entry, *data.options[key].values(), *data.levels[key].values()):
            effect = part["effects"]
            for path in effect.get("access", ()):
                paths.setdefault(path.removesuffix(":$"), set()).add(entry["name"])
            if "lineage" in effect:
                paths.setdefault(effect["lineage"][1], set()).add(entry["name"])
    return paths


def label(row):
    entry = content().talents.entries[row["entry"]]
    return " · ".join(filter(None, (entry["name"], row["option"], row["subject"])))


@dataclass
class Sheet:
    held: list
    scores: dict
    skills: dict
    special: dict

    @classmethod
    def read(cls, tx, character):
        def read(query):
            return tx.execute(query + " WHERE character_id=?", (character,))
        return cls(rows(tx, character), dict(read("SELECT short_name,score FROM im_characteristics")),
                   dict(read("SELECT name,advances FROM im_skills")),
                   {(p, n, s): a for p, n, s, a in read("SELECT skill,name,subject,advances FROM im_specialisations")})

    def advances(self, name, *, include_children=False):
        # p. 102 counts the named training only. The p. 92 sum is for a test.
        skill, _, spec = name.partition(":")
        own = self.skills.get(skill, 0) if not spec else 0
        if not spec and not include_children:
            return own
        return max([own] + [a for (p, n, _), a in self.special.items()
                            if skill in (p, "*") and spec in (n, "", "*")])

    def amount(self, expression):
        if type(expression) is int:
            return expression
        kind, name = expression.split(":", 1)
        return self.advances(name) if kind == "adv" else bonus(self.scores.get(name))

    def work(self, text):
        """Evaluate only the small expression language checked at catalogue load."""
        def shown(match):
            expr = match[1]
            op, _, tail = expr.partition(":")
            if op in ("mul", "add"):
                number, expr = tail.split(":", 1)
            value = self.amount(expr)
            if value is None:
                return "?"
            if op == "mul":
                value *= int(number)
            if op == "add":
                value += int(number)
            return str(value)
        return re.sub(r"{([^{}]+)}", shown, text)

    def meets(self, rule, option=""):
        """True, False, or unknown (the GM decides). pp. 102, 108, guide pp. 65, 67."""
        if not rule:
            return True
        kind, name, *tail = rule
        if kind in ("all", "any", "ambiguous"):
            checks = [self.meets(term, option) for term in rule[1:]]
            if kind == "ambiguous":
                return checks[0] if len(set(checks)) == 1 else None
            decisive = kind == "any"
            return decisive if decisive in checks else None if None in checks else not decisive
        if kind == "has":
            return any(row["entry"] == name for row in self.held)
        if kind == "adv":
            return self.advances(name.replace(":$", ":" + option)) >= tail[0]
        if kind == "sum":
            return sum(self.advances(n) for n in name) >= tail[0]
        if kind == "none":
            return not self.advances(name, include_children=True)
        if kind in ("min", "max"):
            score = self.scores.get(name)
            if score is None:
                return None
            return score >= tail[0] if kind == "min" else score <= tail[0]
        if kind == "influence" and self.influence(name) >= tail[0]:
            return True
        return None  # faction, remaining Influence, another player or permission

    def influence(self, name):
        return sum(effects(r).get("influence", 0) for r in self.held if r["option"].casefold() == name.casefold()
                   and not effects(r).get("conditional"))

    def warnings(self, row):
        data = content().talents
        item = data.entries[row["entry"]]
        if row["source"] == "random" and item["effects"].get("random_exception"):
            return [render("talent_random_check")]
        result = []
        for rule in (item["requirements"], data.levels[row["entry"]].get(row["taking"], {}).get("requirements")):
            if not row["option"] and ":$" in str(rule):
                continue  # the picker does not yet know the choice
            met = self.meets(rule, row["option"])
            if met is not True:
                key = "talent_check" if met is None else "talent_missing"
                result.append(render("talent_recheck" if row["waived"] else key,
                                     rule=describe(rule).replace(":$", ":" + row["option"])))
        return result

    def derived(self):
        # pp. 110, 113–115, 152, 163 and guide p. 64.
        roles = content().wound_scores
        values = [effects(r) for r in self.held]
        result = {}
        for key, role in (("augmetics", "toughness"), ("threshold", "willpower")):
            if key == "threshold" and not any("powers" in e for e in values):
                continue
            base = bonus(self.scores.get(roles[role]))
            scale = max((e.get(key, 1) for e in values), default=1)
            result[key] = None if base is None else base * scale
        result["corruption"] = 0 if any(e.get("immune") for e in values) else sum(e.get("corruption", 0) for e in values)
        result["powers"] = sum(e.get("powers", 0) for e in values)
        result["starting"] = content().starting_fate + sum(e.get("fate", 0) for e in values)
        return result


def taking_notes(sheet, row, effect, *, receipt=False):
    """The receipt needs the description too. The row already shows it."""
    data = content().talents
    option = data.options[row["entry"]].get(row["option"])
    if effect.get("conditional"):
        name = row["option"] if receipt else escape_markdown(row["option"])
        yield render("talent_conditional", name=name, n=effect["influence"])
    if "corruption" in effect:
        charge = effect["corruption"] if sheet.derived()["corruption"] else 0
        yield render("talent_charge", amount=charge)
    if any(data.hooks(row)):
        if row["taking"] > 1 or "corruption" in effect:
            if receipt and option:
                yield sheet.work(option["summary"])
            yield render("talent_reminder")
    elif option and option["hooks"] and effect:
        # The charge still applies, but the option did not add its bonus again.
        if receipt:
            yield sheet.work(option["summary"])
        yield render("talent_once")
    elif not effect or option and not option["effects"]:
        if receipt:
            yield sheet.work((option or data.entries[row["entry"]])["summary"])
        yield render("talent_manual_repeat" if row.get("duplicate") else "talent_manual")


def describe(rule):
    if not rule:
        return ""
    kind, name, *tail = rule
    if kind in ("any", "all", "ambiguous"):
        join = render("talent_" + kind)
        return "(" + f" {join} ".join(describe(r) for r in rule[1:]) + ")"
    if kind == "has":
        return content().talents.entries[name]["name"]
    if kind == "manual":
        return name
    if kind == "sum":
        name = " + ".join(name)
    return render("talent_req_" + kind, name=name, value=tail[0] if tail else "")


def removable(held, row):
    """Only the last taking can leave. Its linked grants must also be the last of their kind."""
    if row["parent_id"]:
        return False
    group = [row] + [r for r in held if r["parent_id"] == row["talent_id"]]
    return not any(r["entry"] == part["entry"] and r["taking"] > part["taking"]
                   for part in group for r in held)


def repeat_problem(item, earlier, duplicate, approved):
    """pp. 102, 105–108, 111, 114, 116. No default count inferred from silence."""
    mode, cap = item["repeat"], item["maximum"]
    if cap and len(earlier) >= cap:
        return "talent_limit"
    if not earlier:
        return
    if not approved and (mode == "ask" or mode == "upgrade" and len(earlier) > 1
                         or mode in ("choose", "upgrade", "base_choose") and duplicate):
        return "talent_repeat_gm"
    if mode in ("base", "distinct") and duplicate:
        return "talent_duplicate"


def prepare(sheet, key, option="", subject="", source="play", *, approved=False, creation_draw=False):
    """Check one proposed taking, without writing. Return a row or a refusal text key."""
    data = content().talents
    item = data.entries.get(key)
    if not item or source not in SOURCES:
        return "talent_unknown"
    if len(sheet.held) >= LIMIT:
        return "talent_full"
    if item["source"] == "creation" and source not in CREATION and not (creation_draw and source == "random"):
        return "talent_creation"
    approved = approved or source == "gm"
    if item["source"] == "permission" and source not in CREATION and not approved:
        return "talent_permission"
    if any(item["excludes"] == r["entry"] or data.entries[r["entry"]]["excludes"] == key for r in sheet.held):
        return "talent_excluded"
    earlier = [r for r in sheet.held if r["entry"] == key]
    taking = len(earlier) + 1
    kind = choice_kind(item, taking)
    if kind.startswith("choice"):
        option = find_name(data.options[key], option)
    if not data.valid_choice(key, taking, option, subject):
        return "talent_option"
    row = dict(entry=key, taking=taking, option=option, subject=subject, source=source,
               waived=int(source in CREATION), used=0, rolled="", parent_id=None)
    duplicate = any(identity(r) == identity(row) for r in earlier)
    if why := repeat_problem(item, earlier, duplicate, approved):
        return why
    if duplicate and item["repeat"] in DISPUTED:
        row["duplicate"] = True
    if source == "xp" and (stat := item["effects"].get("cap")):
        limit = bonus(sheet.scores.get(stat))
        purchased = sum(r["source"] == "xp" for r in earlier)
        if limit is not None and purchased >= limit:
            return "talent_purchase_limit"
        if not approved and (limit is None or purchased != len(earlier)):
            return "talent_purchase_check"
    return row


def cap_note(row, sheet):
    # p. 114. The printed cap is clear, what counts as a purchase here is not.
    if stat := content().talents.entries[row["entry"]]["effects"].get("cap"):
        value = bonus(sheet.scores.get(stat))
        held = sum(r["entry"] == row["entry"] for r in sheet.held)
        if value is not None and held > value + 1:
            return render("talent_over", value=value)
        return render("talent_cap_note", value="?" if value is None else value)


def reset(row):
    return effects(row).get("reset")


def triggers(subject, data, incoming):
    """Test keys from the actual subject. A defence is not an attack."""
    parts = subject.parts
    names = {"any", parts.get("characteristic"), "stat" if subject.kind == "stat" else "trained"}
    if subject.kind == "skill":
        names.add(subject.key.partition(":")[2])
    if "parent" in parts:
        names.update((parts["parent"], parts["parent"] + ":" + parts["specialisation"]))
    if "answer" in data:
        names.update(("defence", "incoming_" + incoming))
        if attacks.is_melee_answer(data["answer"]["kind"]):
            names.add("parry")
    elif "attack" in data or parts.get("kind") == "attack":
        weapon = data.get("attack", {}).get("weapon", {})
        names.update(("attack", weapon.get("group")))
        names.update("trait:" + parse_trait(t)[0].casefold() for t in weapon.get("traits", ()))
        if data.get("attack", {}).get("situation", {}).get("aim"):
            names.add("aim")
    elif parts.get("kind") == "manifesting":
        names.add("manifesting")
    return names


def snapshot(sheet, subject, data, incoming="", *, answering=False):
    matches = triggers(subject, data, incoming)
    if answering or "answer" in data:
        matches.add("opposed_answer")
    notes = []
    catalogue = content().talents
    for row in sheet.held:
        entry = catalogue.entries[row["entry"]]
        if entry["effects"].get("latest_hook") and any(
                r["entry"] == row["entry"] and r["taking"] > row["taking"] for r in sheet.held):
            continue
        for hook in catalogue.hooks(row):
            if any(all(k.replace(":$", ":" + row["option"]) in matches
                       for k in term.split("&")) for term in hook["on"]):
                notes.append(dict(row=row["talent_id"], name=label(row), sl=sheet.amount(hook["sl"]),
                                  text=sheet.work(hook["text"]), auto=hook["auto"]))
    if notes:
        data["talents"] = notes
        data["typed"] += automatic(notes)


def automatic(notes):
    return sum(n["sl"] for n in notes if n["auto"] and n["sl"])


def reminders(test):
    used = {e.record.get("talent") for e in test.history[1:]}
    for i, note in enumerate(test.history[0].record.get("talents", ())):
        name = escape_markdown(note["name"])
        if note["sl"]:
            name = render("talent_offer", name=name, value=note["sl"])
        elif note["sl"] is None:
            name += " · " + render("talent_blank")
        if i in used or note["auto"]:
            name += " · " + render("talent_applied")
        text = f"#{test.id} · {name} · {note['text']}"
        yield (test.id, f"talent_{i}", text) if note["sl"] and not note["auto"] else text
