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


INSERTIONS = ("/messages/edit", "/messages/ack", "/messages/notice")
SEEN_BY = ("/messages/to", "/messages/private", "/messages/channel")


def secrecy(change):
    """An intention never changes who can see a message (plan 2.6). It may add or remove a whole message only when
    that message is a private one to the step's own actor. Exact edits to an existing public post and
    empty acknowledgements are checked separately under the original channel. A new notice must repeat
    an existing public edit verbatim in the same step, with no attachments, controls or pings."""
    if change["field"] in INSERTIONS:
        m = change["after"]
        pos = change["occurrence"]
        if (change["before"] != MISSING or not isinstance(m, dict) or m.get("private") is not False
                or m.get("to") != "everyone" or len(pos) != 1 or type(pos[0]) is not int or pos[0] < 1
                or (change["field"] == "/messages/edit" and (m.get("kind") != "edit" or not m.get("post")))
                or (change["field"] == "/messages/notice" and (
                    m.get("kind") != "channel" or not m.get("post") or not m.get("content")
                    or m.get("mentions") != {"parse": []} or any(m.get(k) != [] for k in ("files", "controls", "embeds"))
                    or set(m) != {"kind", "post", "content", "mentions", "private", "channel", "to",
                                  "files", "controls", "embeds", "tags"}))
                or (change["field"] == "/messages/ack" and
                    (m.get("kind") != "defer" or set(m) != {"kind", "private", "channel", "to"}))):
            raise ValueError(f"invalid in-place edit, notice or acknowledgement: {change}")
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
        self.insertions = {}
        self.option_labels = {}
        self.public = {}
        self.count = self.accepted = 0
        for change in intended:
            missing = any(encode(change.get(k)) == encode(MISSING) for k in ("before", "after"))
            # A nullable fact has no child paths until it holds an object. Match the entire object.
            filled = (change.get("field", "").startswith("/facts/") and change.get("before") is None
                      and isinstance(change.get("after"), dict))
            if (set(change) != set(KEY) or not (change["field"].startswith(("/messages/", "/facts/"))
                                               or missing and change["field"] == "/messages")
                    or not change["step"] or type(change["step"]) is not int
                    or not isinstance(change["occurrence"], list)
                    or (not missing and not filled and any(isinstance(change[k], (list, dict)) for k in ("before", "after")))
                    or encode(change) in self.unused):
                raise ValueError(f"invalid or duplicate intention {change}")
            secrecy(change)
            self.unused.add(encode(change))
            if change["field"] in INSERTIONS:
                self.insertions.setdefault(tuple(change[k] for k in CONTEXT), []).append(change)

    def align(self, expected, actual):
        """Account for exact extra edits of earlier public posts and empty acknowledgements.
        Keep every original message in order, including its channel and recipient checks."""
        context = tuple(expected[k] for k in CONTEXT)
        channel = expected.get("input", {}).get("channel")
        public = self.public.setdefault(context[0], set())
        messages = actual["messages"]
        for change in sorted(self.insertions.get(context, ()), key=lambda c: c["occurrence"], reverse=True):
            i = change["occurrence"][0] - 1
            m = change["after"]
            if (len(messages) <= len(expected["messages"]) or i >= len(messages)
                    or channel is None or m.get("channel") != channel or encode(messages[i]) != encode(m)
                    or m["kind"] == "edit" and (channel, m["post"]) not in public):
                continue
            if change["field"] == "/messages/notice":
                def repeated(rows):
                    return any(row.get("kind") == "edit" and row.get("post") != m["post"]
                               and row.get("private") is False and row.get("to") == "everyone"
                               and row.get("channel") == channel and row.get("content") == m["content"]
                               for row in rows)
                if not repeated(expected["messages"]) or not repeated(messages[:i]):
                    continue
            messages.pop(i)
            self.accept(encode(change))
        def addresses(rows):
            return {(m["channel"], m["post"]) for m in rows if m.get("post")
                    and m.get("private") is False and m.get("to") == "everyone"}
        public.update(addresses(expected["messages"]) & addresses(messages))

    def accept(self, key):
        self.unused.remove(key)
        self.accepted += 1
        self.report("intended " + key)

    def check(self, expected, actual, context=None):
        left, right = encode(expected), self.normalize(encode(actual))
        if self.insertions and "messages" in expected and "input" in expected:
            if tuple(expected[k] for k in CONTEXT) in self.insertions:
                row = json.loads(right)
                self.align(expected, row)
                right = encode(row)
            else:
                self.align(expected, actual)
        if left == right:
            return
        for path, pos, a, b in differences(json.loads(left), json.loads(right)):
            change = {k: (context or expected)[k] for k in CONTEXT}
            change.update(field=path, occurrence=list(pos), before=a, after=b)
            key = encode(change)
            if key in self.unused and path not in INSERTIONS:
                self.accept(key)
                if path == "/messages/controls/options/label":
                    message, menu, option = pos
                    post = expected["messages"][message - 1]
                    address = (expected["scenario"], post["post"], post["edition"], menu - 1, option - 1, a)
                    self.option_labels[address] = b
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
