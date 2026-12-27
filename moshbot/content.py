"""Installed vocabulary, thresholds and effects. Paths in errors use zero-based JSON indices."""
from dataclasses import dataclass
import re

from engine.storage.content import load_error, read_json


@dataclass(frozen=True)
class Content:
    stats: dict
    saves: dict
    classes: dict
    skills: dict
    panic: tuple
    rules: dict

    @property
    def scores(self):
        return self.stats | self.saves


_loaded = None


def content():
    if _loaded is None:
        raise RuntimeError("Content has not been installed")
    return _loaded


def require(ok, path, reason):
    if path != "root" and not path.startswith("root."):
        path = "root." + path
    if not ok:
        raise ValueError(f"{path} — {reason}")


def fields(row, path, required, optional=()):
    require(isinstance(row, dict), path, "expected an object")
    for key in required:
        require(key in row, f"{path}.{key}", "missing field")
    for i, key in enumerate(row):
        require(key in required or key in optional, f"{path}[{i}]", "unknown field")


def text(value, path, limit=40):
    require(isinstance(value, str) and 0 < len(value) <= limit and value == value.strip()
            and value.isprintable() and "@" not in value, path, f"expected a single line up to {limit} characters")


def number(value, path, high, low=1):
    require(type(value) is int and low <= value <= high, path, f"expected an integer from {low} to {high}")


def unique(names, name, path):
    require(name.casefold() not in names, path, "duplicate name or code")
    names.add(name.casefold())


def validate(data):
    lists = ("stats", "saves", "classes", "skills", "panic")
    fields(data, "root", (*lists, "rules"))
    for key in lists:
        require(isinstance(data[key], list) and data[key], key, "expected a nonempty list")
    rules = data["rules"]
    fields(rules, "rules", ("failure", "minimum", "cap", "stress_gain", "recovery"))
    number(rules["failure"], "rules.failure", 99)
    number(rules["cap"], "rules.cap", 100, 2)
    number(rules["minimum"], "rules.minimum", rules["cap"], 0)
    number(rules["stress_gain"], "rules.stress_gain", rules["cap"])
    recovery = rules["recovery"]
    fields(recovery, "rules.recovery", ("save", "hours"))
    number(recovery["hours"], "rules.recovery.hours", 999)
    labels = {"rest", "panic"}
    groups = {}
    for key in ("stats", "saves", "skills"):
        group = groups[key] = {}
        if key != "skills":
            require(len(data[key]) <= 5, key, "one editor form holds up to five scores")
        else:
            labels = set()
        for i, row in enumerate(data[key]):
            path = f"{key}[{i}]"
            skill = key == "skills"
            fields(row, path, ("code", "name", "tier", "bonus") if skill else ("code", "name"))
            code, name = row["code"], row["name"]
            text(name, path + ".name")
            require(isinstance(code, str) and re.fullmatch("[a-z][a-z0-9_]{0,29}", code),
                    path + ".code", "expected a short lowercase identifier")
            unique(labels, code, path + ".code")
            if name.casefold() != code:
                unique(labels, name, path + ".name")
            if skill:
                text(row["tier"], path + ".tier", 24)
                number(row["bonus"], path + ".bonus", 999)
            group[code] = row if skill else name
    saves = groups["saves"]
    require(isinstance(recovery["save"], str) and recovery["save"] in saves, "rules.recovery.save", "unknown Save")
    classes = {}
    names = set()
    triggers = {"panic", "panic_check"} | {op + k for op in ("failed:", "nearby:") for k in saves}
    for i, row in enumerate(data["classes"]):
        path = f"classes[{i}]"
        if isinstance(row, str):
            row = {"name": row}
        fields(row, path, ("name",), ("trigger", "response"))
        text(row["name"], path + ".name")
        unique(names, row["name"], path + ".name")
        if "response" in row or "trigger" in row:
            text(row.get("response"), path + ".response", 160)
            text(row.get("trigger"), path + ".trigger")
            require(row["trigger"] in triggers, path + ".trigger", "unknown trigger")
        classes[row["name"]] = row
    numeric = ("relief", "stress", "wounds", "minimum", "extra")
    for i, row in enumerate(data["panic"]):
        path = f"panic[{i}]"
        fields(row, path, ("name", "face"), (*numeric, "condition", "manual", "once", "code", "duration", "timed"))
        number(row["face"], path + ".face", i + 1, i + 1)
        text(row["name"], path + ".name", 60)
        require(any(k in row for k in (*numeric, "condition", "manual", "once")), path, "missing effect")
        if "code" in row:
            require("condition" in row and row["code"] in ("reverse", "panic_minus", "rest_minus", "mute"),
                    path + ".code", "expected condition and a supported effect")
        if "timed" in row:
            require(row["timed"] is True and "manual" in row, path + ".timed", "expected true and a reminder")
        if "duration" in row:
            d = row["duration"]
            fields(d, path + ".duration", ("dice", "sides", "unit"))
            number(d["dice"], path + ".duration.dice", 10)
            number(d["sides"], path + ".duration.sides", 100, 2)
            text(d["unit"], path + ".duration.unit", 16)
            require("manual" in row, path + ".manual", "missing timed reminder")
        require(not ("relief" in row and "stress" in row), path, "conflicting Stress effects")
        for key in numeric:
            if key in row:
                number(row[key], path + "." + key, 2 if key == "extra" else 100, 2 if key == "relief" else 1)
        for key in ("condition", "manual", "once"):
            if key in row:
                text(row[key], path + "." + key, 160)
    require(len(data["panic"]) == rules["cap"], "panic", "one ordered entry per die face up to rules.cap")
    return Content(groups["stats"], groups["saves"], classes, groups["skills"],
                   tuple(data["panic"]), rules)


def read_file(path):
    # Stop the decoder before it can print an arbitrary member in a duplicate path.
    keys = {
        "root": "stats saves classes skills panic rules",
        "root.rules": "failure minimum cap stress_gain recovery",
        "root.rules.recovery": "save hours",
        "root.classes[]": "name trigger response",
        "root.stats[]": "code name", "root.saves[]": "code name",
        "root.skills[]": "code name bonus tier",
        "root.panic[]": "face name relief stress wounds minimum extra condition code manual once duration timed",
        "root.panic[].duration": "dice sides unit",
    }

    def known(parent, key):
        return key in keys.get(re.sub(r"\[\d+\]", "[]", parent), "").split()

    return read_json(path, validate, known=known)


def content_path(settings):
    return settings.DATA_DIR / "mosh-content.json"


def load_content(conn, settings, log):
    global _loaded
    path = content_path(settings)
    data = read_file(path)
    for query, group, choices in (
        ("SELECT DISTINCT career FROM mosh_sheets WHERE career IS NOT NULL", "classes", data.classes),
        ("SELECT DISTINCT code FROM mosh_scores", "stats/saves", data.scores),
        ("SELECT DISTINCT code FROM mosh_skills", "skills", data.skills),
    ):
        for value, in conn.execute(query):
            if value not in choices:
                raise load_error(path, f"root.{group} lacks a saved entry")
    if conn.execute("SELECT 1 FROM mosh_sheets WHERE stress > ?", (data.rules["cap"],)).fetchone():
        raise load_error(path, "root.rules.cap is below a saved Stress value")
    _loaded = data
