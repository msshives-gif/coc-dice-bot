"""Check the private talent catalogue and resolve references before accepting any sheet."""
from dataclasses import dataclass
import re


KEYS = ("talents", "talent_options", "talent_ladders", "random_talents", "talent_mutations", "talent_aliases")
COMMON = {"name", "summary", "hooks", "effects"}
FIELDS = COMMON | {"id", "book", "page", "aliases", "requirements", "option", "repeat", "maximum",
                   "source", "excludes", "category", "handling"}


def valid_topic(text):
    return 0 < len(text) <= 32 and text != "-" and ":" not in text and text.isprintable()


def choice_kind(item, taking):
    return "" if taking == 1 and item["repeat"] in ("base", "upgrade", "base_choose") else item["option"]


@dataclass(frozen=True)
class Catalogue:
    entries: dict
    names: dict
    options: dict
    levels: dict
    random: list
    mutations: list
    aliases: dict

    def valid_choice(self, key, taking, option, subject):
        kind = choice_kind(self.entries[key], taking)
        if any(len(t) > 60 or t != t.strip() or not t.isprintable() for t in (option, subject) if t):
            return False
        if kind.startswith("choice"):
            selected = self.options[key].get(option)
            if not selected:
                return False
            effect = selected["effects"]
            if any(path.endswith(":$") for path in effect.get("access", ())) and not valid_topic(subject):
                return False
            if effect.get("topic"):
                return bool(subject)
        return (bool(option) == (kind in ("choice", "choice_subject", "pair", "lineage"))
                and (kind == "lineage" or bool(subject) == (kind in ("subject", "choice_subject", "pair"))))

    def hooks(self, row):
        """Shared rules speak once. A new subject or option keeps its own conditions."""
        if row.get("duplicate"):
            return
        entry = self.entries[row["entry"]]
        for part in self.parts(row, describe=True):
            for hook in part["hooks"]:
                if part is entry and row["taking"] > 1:
                    mode = entry["repeat"]
                    if mode == "choose" and not any(":$" in k for k in hook["on"]):
                        continue
                    if mode not in ("stack", "distinct", "choose", "ask"):
                        continue
                yield hook

    def parts(self, row, *, describe=False):
        key = row["entry"]
        if describe or row["taking"] == 1 or self.entries[key]["repeat"] in ("stack", "distinct", "choose"):
            yield self.entries[key]
        if level := self.levels[key].get(row["taking"]):
            yield level
        if (describe or not row.get("duplicate")) and (option := self.options[key].get(row["option"])):
            yield option


def validate(data, check, stats, skills, armoury):
    entries, names, options, levels = {}, {}, {}, {}
    subjects = set(skills)
    for skill, item in skills.items():
        subjects.update(skill + ":" + s["name"] for s in item["specialisations"])
        subjects.update((skill + ":*", skill + ":$"))
    triggers = subjects | stats.keys() | {"any", "aim", "attack", "defence", "manifesting", "opposed_answer"}
    traits = armoury["traits"]
    triggers.update({"stat", "trained", "melee", "ranged", "parry", "incoming_melee", "incoming_ranged"})
    triggers.update("trait:" + name.casefold() for name in traits)

    def require(ok, why):
        check.require(ok, path, why)

    def shape(row, fields):
        require(isinstance(row, dict) and row.keys() == fields, f"expected {sorted(fields)}")

    def rows(key, fields):
        nonlocal path
        for i, row in enumerate(check.list(data.get(key), key)):
            path = f"{key}[{i}]"
            optional = set()
            if key == "talent_mutations" and isinstance(row, dict):
                optional = row.keys() & {"positive_note", "negative_note"}
                for field in optional:
                    check.text(row[field], path)
            shape(row, fields | optional)
            yield row

    def rule(expr):
        if expr == []:
            return
        check.list(expr, path)
        op, *args = expr
        if op in ("all", "any", "ambiguous"):
            require(len(args) >= 2, "missing requirement")
            for part in args:
                rule(part)
            return
        require(op in ("adv", "min", "max", "influence", "sum", "has", "none", "manual", "faction")
                and len(args) == (1 if op in ("has", "none", "manual", "faction") else 2), "invalid requirement")
        if len(args) == 2:
            check.number(args[1], path)
        if op == "sum":
            for key in check.list(args[0], path):
                require(check.text(key, path) in subjects, "unknown advance")
            return
        name = check.text(args[0], path)
        if op in ("min", "max"):
            require(name in stats, "unknown characteristic")
        if op == "has":
            require(name in entries, "unknown talent")
        if op in ("adv", "none"):
            require(name in subjects or (name.startswith("*:") and any(s.endswith(name[1:]) for s in subjects)),
                    "unknown requirement subject")

    def formula(value):
        if type(value) is int:
            require(abs(value) <= 100, "invalid SL")
            return
        kind, _, name = check.text(value, path).partition(":")
        require(kind == "adv" and name in subjects and not name.endswith(":$")
                or kind == "bonus" and name in stats, "unknown calculation")

    def template(text):
        rest = check.text(text, path)
        for match in re.finditer(r"{([^{}]+)}", rest):
            expr = match[1]
            if operation := re.fullmatch(r"(?:mul|add):([0-9]{1,3}):(.+)", expr):
                expr = operation[2]
            formula(expr)
            rest = rest.replace(match[0], "")
        require("{" not in rest and "}" not in rest, "invalid calculation")

    def effects(row):
        template(row["summary"])
        require(isinstance(row["effects"], dict), "expected effects")
        for key, value in row["effects"].items():
            if key in ("carry", "augmetics", "threshold", "fate", "influence", "corruption", "powers", "draw"):
                require(check.number(value, path, 1) <= 100, "effect too large")
            elif key in ("immune", "random_exception", "mutate", "topic", "conditional", "aim_location",
                         "ignore_immediate", "melee_location", "latest_hook"):
                check.boolean(value, path)
            elif key == "cap":
                require(check.text(value, path) in stats, "unknown cap")
            elif key == "permission":
                check.text(value, path)
            elif key == "reset":
                require(value in ("session", "round", "encounter", "turn", "mission"), "unknown reset")
            elif key == "access":
                for name in check.list(value, path):
                    require(check.text(name, path).removesuffix(":$") in subjects, "unknown access")
            else:
                formats = {"agile": (traits, stats, stats), "guard": (None, traits, traits),
                           "spread": (traits, traits), "rend": (traits, traits, int), "lineage": (None, subjects)}
                require(key in formats and len(check.list(value, path)) == len(formats[key]), "bad effect")
                for item, allowed in zip(value, formats[key]):
                    if allowed is int:
                        check.number(item, path, 1)
                    else:
                        check.text(item, path)
                        require(allowed is None or item in allowed, "unknown effect reference")
        require(not row["effects"].get("conditional") or "influence" in row["effects"], "missing Influence")
        for hook in check.list(row["hooks"], path, empty=True):
            shape(hook, {"on", "text", "sl", "auto"})
            for name in check.list(hook["on"], path):
                require(all(key in triggers for key in check.text(name, path).split("&")), "unknown trigger")
            template(hook["text"])
            formula(hook["sl"])
            check.boolean(hook["auto"], path)

    path = ""
    for row in rows("talents", FIELDS):
        key = check.text(row["id"], path, 40)
        require(re.fullmatch("[a-z0-9_-]+", key) and key not in entries, "invalid or duplicate id")
        entries[key], options[key], levels[key] = row, {}, {}
        for name in (row["name"], *check.list(row["aliases"], path, empty=True)):
            folded = check.text(name, path, 60).casefold()
            require(folded not in names, "duplicate name or alias")
            names[folded] = key
        require(row["book"] in ("core", "guide") and row["category"] in tuple("ABCDEFG")
                and row["handling"] in ("apply", "remind", "leave"), "bad classification")
        check.number(row["page"], path, 1)
        check.number(row["maximum"], path)
        require(row["source"] in ("", "creation", "permission")
                and row["repeat"] in ("once", "ask", "stack", "base", "distinct", "ladder", "choose", "upgrade", "base_choose")
                and row["option"] in ("", "choice", "choice_subject", "pair", "lineage", "subject"), "bad taking")
        effects(row)
    for key, item in entries.items():
        path = "talents." + key
        rule(item["requirements"])
        require(item["excludes"] == "" or check.text(item["excludes"], path) in entries, "unknown exclusion")
    for key in ("talent_options", "talent_ladders"):
        option = key == "talent_options"
        for row in rows(key, COMMON | ({"talent"} if option else {"talent", "step", "requirements"})):
            owner = check.text(row["talent"], path)
            require(owner in entries, "unknown talent")
            group = (options if option else levels)[owner]
            name = check.text(row["name"], path, 60)
            index = name if option else check.number(row["step"], path, 2)
            require(str(index).casefold() not in {str(k).casefold() for k in group}, "duplicate option or step")
            if not option:
                rule(row["requirements"])
            effects(row)
            group[index] = row
    for key, item in entries.items():
        path = "talents." + key
        require(item["option"].startswith("choice") == bool(options[key]), "check option list")
        if item["repeat"] == "ladder":
            require(len(levels[key]) == item["maximum"] - 1 and max(levels[key], default=0) == item["maximum"],
                    "missing ladder step")
        else:
            require(not levels[key], "unexpected steps")
        require(item["repeat"] != "once" or item["maximum"] == 1, "once only")
    for key in ("random_talents", "talent_mutations"):
        last = 0
        for row in rows(key, {"max", "choices"} if key == "random_talents" else {"max", "positive", "negative"}):
            last = check.number(row["max"], path, last + 1)
            if "choices" in row:
                for name in check.list(row["choices"], path, empty=True):
                    require(check.text(name, path) in entries and "draw" not in entries[name]["effects"],
                            "missing or recursive grant")
            else:
                for sign in ("positive", "negative"):
                    check.text(row[sign], path, 60)
        require(last == 100, "expected every percentile")
    path = "talent_aliases"
    aliases = data.get(path)
    require(isinstance(aliases, dict), "expected name mappings")
    for alias, target in aliases.items():
        check.text(alias, path)
        require(check.text(target, path) in subjects, "unknown subject")
    return Catalogue(entries, names, options, levels, data["random_talents"], data["talent_mutations"], aliases)
