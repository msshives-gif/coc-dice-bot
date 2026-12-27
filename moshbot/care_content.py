"""Optional operator data for care and exposure. PSG 10–11, 32–35."""
import re

from engine.storage import content as checks
from engine.storage.content import require


KEYS = {
    "root.care": "treatments drugs hazards oxygen aid",
    "root.care.treatments[]": "code name roll note recovery effects risk accident loss sides delay",
    "root.care.treatments[].effects[]": "target amount dice sides",
    "root.care.drugs[]": "code name note duration sides health stress overdose after damage reduction",
    "root.care.hazards[]": "code name note save effect amount sides",
    "root.care.oxygen": "die hours effort warning check note",
}
COMMON = ("code", "name", "note")
FIELDS = {"condition", "minimum", "floor", "wounds", "bleeding", "injury"}


def validate(data, scores, saves):
    from moshbot.content import fields, number, text, unique
    root = "root.care"
    require(not FIELDS.intersection(scores), root, "score code conflicts with treatment target")
    lists = ("treatments", "drugs", "hazards")
    fields(data, root, (*lists, "oxygen"), ("aid",))
    if "aid" in data:
        text(data["aid"], root + ".aid", 24)
    air = data["oxygen"]
    fields(air, root + ".oxygen", KEYS["root.care.oxygen"].split())
    for k, v in air.items():
        path = root + ".oxygen." + k
        if k == "note":
            text(v, path, 340)
        else:
            number(v, path, 999)
    require(air["warning"] > air["check"], root + ".oxygen", "expected descending thresholds")
    result = {"oxygen": air.copy()}
    if "aid" in data:
        result["aid"] = data["aid"]
    for group in lists:
        result[group] = {}
        path = root + "." + group
        checks.entries(data[group], path, problem="expected a nonempty list")
        seen = set()
        for i, item in enumerate(data[group]):
            pos = f"{path}[{i}]"
            fields(item, pos, COMMON, KEYS[path + "[]"].split())
            code = item["code"]
            require(isinstance(code, str) and re.fullmatch("[a-z][a-z0-9_]{0,29}", code),
                    pos + ".code", "expected lowercase code")
            unique(seen, code, pos + ".code")
            text(item["name"], pos + ".name")
            if code != item["name"].casefold():
                unique(seen, item["name"], pos + ".name")
            text(item["note"], pos + ".note", 340)
            if group == "treatments":
                treatment(item, pos, scores)
            elif group == "drugs":
                required = ("health", "stress", "overdose", "after") if "health" in item else ("damage", "reduction")
                fields(item, pos, (*COMMON, *required, "duration", "sides"))
                for k in (*required, "duration", "sides"):
                    number(item[k], pos + "." + k, 100)
            else:
                effect = item.get("effect")
                params = {"damage": ("amount",), "decay": ("amount",), "toxic": ("sides",),
                          "deadline": ("sides",), "cryo": (), "remind": (), "manual": ("amount",)}
                require(isinstance(effect, str) and effect in params, pos + ".effect", "unknown procedure")
                fields(item, pos, (*COMMON, "effect", *params[effect]), ("save",))
                if effect == "toxic":
                    require("save" in item, pos + ".save", "expected a Save for half damage")
                if "save" in item:
                    checks.reference(item["save"], saves, pos + ".save", "unknown Save")
                for key in params[effect]:
                    number(item[key], pos + "." + key, 100)
            result[group][code] = item.copy()

    # Installation notes may refer to other exposures by their stable keys.
    def hazard(match):
        item = result["hazards"].get(match[1])
        return "/hazard hazard:" + item["name"] if item else match[0]

    for item in [result["oxygen"], *(row for group in lists for row in result[group].values())]:
        item["note"] = re.sub(r"/hazard (?:hazard:)?([a-z][a-z0-9_]*)\b", hazard, item["note"])
    return result


def treatment(item, pos, scores):
    from moshbot.content import fields, number, text
    accident = ("risk", "accident") if "risk" in item else ()
    loss = ("loss", "sides", "delay") if "loss" in item else ()
    fields(item, pos, (*COMMON, "roll", "effects", "recovery", *accident, *loss))
    require(item["roll"] is None, pos + ".roll", "use null for a table-called check")
    if item["recovery"] is not None or not loss:
        text(item["recovery"], pos + ".recovery", 180)
    if accident:
        number(item["risk"], pos + ".risk", 100)
        text(item["accident"], pos + ".accident", 140)
    if loss:
        require(accident, pos + ".risk", "loss needs a risk")
        checks.reference(item["loss"], scores, pos + ".loss", "unknown score")
        for key in ("sides", "delay"):
            number(item[key], pos + "." + key, 100)
    checks.entries(item["effects"], pos + ".effects", problem="expected alternatives")
    seen = set()
    for i, row in enumerate(item["effects"]):
        path = f"{pos}.effects[{i}]"
        require(isinstance(row, dict), path, "expected effect object")
        params = ("dice", "sides") if "dice" in row else ("amount",)
        fields(row, path, ("target", *params))
        key = row["target"]
        checks.reference(key, set(scores) | FIELDS, path + ".target", "unknown effect")
        require(key not in seen, path, "repeated alternative")
        seen.add(key)
        if "dice" in row:
            require(key in scores, path, "expected a score")
            number(row["dice"], path + ".dice", 20)
            number(row["sides"], path + ".sides", 100)
        else:
            number(row["amount"], path + ".amount", 999, 0)
            if key in ("condition", "injury", "bleeding"):
                require(row["amount"] == 0, path + ".amount", "this effect takes zero")
