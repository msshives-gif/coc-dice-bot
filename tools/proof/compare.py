"""Exact changes. List indices identify the occurrence inside the step."""
import gzip
import json

if __package__:
    from .references_coc import bind   # the first game's older tapes carry a number index; no other tape does
else:
    from references_coc import bind

MISSING = {"missing": True}
CONTEXT = ("scenario", "step", "actor", "language")
KEY = (*CONTEXT, "field", "occurrence", "before", "after")


def encode(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def differences(a, b, field="", occurrence=()):
    if type(a) is type(b) and a == b and not isinstance(a, (dict, list)):
        return
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(a.keys() | b.keys()):
            path = field + "/" + k.replace("~", "~0").replace("/", "~1")
            if k not in a or k not in b:
                yield path, occurrence, a.get(k, MISSING), b.get(k, MISSING)
            else:
                yield from differences(a[k], b[k], path, occurrence)
    elif isinstance(a, list) and isinstance(b, list):
        for i in range(max(len(a), len(b))):
            pos = (*occurrence, i + 1)
            if i >= min(len(a), len(b)):
                yield field, pos, a[i] if i < len(a) else MISSING, b[i] if i < len(b) else MISSING
            else:
                yield from differences(a[i], b[i], field, pos)
    else:
        yield field, occurrence, a, b


SEEN_BY = ("/messages/to", "/messages/private", "/messages/channel")


def secrecy(change):
    """An intention never changes who can see a message (plan 2.6). It may add or remove a whole message only when
    that message is a private one to the step's own actor, such as a refusal to the presser."""
    if change["field"] in SEEN_BY:
        raise ValueError(f"intention changes who can see a message: {change}")
    if change["field"] == "/messages":
        message = change["after"] if encode(change["before"]) == encode(MISSING) else change["before"]
        if not (isinstance(message, dict) and message.get("private") is True and message.get("to") == change["actor"]):
            raise ValueError(f"intention adds or removes a message someone else can see: {change}")


class Compare:
    def __init__(self, intended=(), report=print, normalize=lambda s: s):
        self.report = report
        self.normalize = normalize
        self.unused = set()
        self.count = self.accepted = 0
        for change in intended:
            missing = any(encode(change.get(k)) == encode(MISSING) for k in ("before", "after"))
            if (set(change) != set(KEY) or not (change["field"].startswith(("/messages/", "/facts/"))
                                               or missing and change["field"] == "/messages")
                    or not change["step"] or type(change["step"]) is not int
                    or not isinstance(change["occurrence"], list)
                    or (not missing and any(isinstance(change[k], (list, dict)) for k in ("before", "after")))
                    or encode(change) in self.unused):
                raise ValueError(f"invalid or duplicate intention {change}")
            secrecy(change)
            self.unused.add(encode(change))

    def check(self, expected, actual, context=None):
        left, right = encode(expected), self.normalize(encode(actual))
        if left == right:
            return
        for path, pos, a, b in differences(json.loads(left), json.loads(right)):
            change = {k: (context or expected)[k] for k in CONTEXT}
            change.update(field=path, occurrence=list(pos), before=a, after=b)
            key = encode(change)
            if key in self.unused:
                self.unused.remove(key)
                self.accepted += 1
                self.report("intended " + key)
            else:
                self.count += 1
                self.report(key)

    def finish(self):
        for key in sorted(self.unused):
            self.report("unused " + key)
        self.report(f"{self.count} differences, {self.accepted} intended, {len(self.unused)} unused")
        return bool(self.count or self.unused)


def records(path):
    """Reject truncated, reordered, duplicated or empty recordings."""
    names, seeds = set(), {}
    scenario, count, total = None, 0, 0
    with gzip.open(path, "rb") as source:
        header = json.loads(next(source, b""))
        if header["format"] != 1:
            raise ValueError("unknown tape")
        yield header, None
        for line in source:
            obj = json.loads(line)
            if "scenarios" in obj:
                if (scenario or not names or len(names) != obj["scenarios"] or total != obj["steps"]
                        or next(source, None) is not None):
                    raise ValueError("invalid trailer")
                return
            if "seed" in obj:
                if scenario or obj["seed"] in seeds:
                    raise ValueError("invalid seed")
                seeds[obj["seed"]] = obj.get("numbers")
                yield obj, None
            elif "end" in obj:
                if not scenario or not count or obj["end"] != scenario or obj["steps"] != total:
                    raise ValueError("scenario boundary")
                if seeds[spec["fixture"]] is not None:
                    bind(steps, seeds[spec["fixture"]])
                yield spec, steps
                scenario = None
            elif "step" not in obj:
                if scenario or obj["scenario"] in names or obj["fixture"] not in seeds:
                    raise ValueError("invalid scenario")
                scenario, count, spec, steps = obj["scenario"], 0, obj, []
                names.add(scenario)
            else:
                count += 1
                total += 1
                if obj["scenario"] != scenario or obj["step"] != count:
                    raise ValueError(f"{scenario} expected step {count}")
                steps.append(obj)
        raise ValueError("missing trailer")
