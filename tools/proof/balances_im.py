"""The second game: cross-check the Fate and Wounds a message shows against the stored sheet after that step.

* A sheet page (its title line "#⟨s1⟩ · Name"): Fate total, Fate available, Extra Fate and the n of "Wounds · n / max".
* A wound post ("Name takes n Damage · Wounds a → b", "Name heals n · Wounds a → b"): b, for the named sheet.
* A prompt that shows "Fate (total / available / extra) a/b/c → …" or "Available Fate goes from a to b. Extra Fate
  stays at c": the stored points it starts from, when the person acting has one sheet.
"""
from collections import Counter
import re

TITLE = re.compile(r"^#⟨(s\d+)⟩ · ", re.M)
PAGE = {"Fate total": "fateTotal", "Fate available": "fateNow", "Extra Fate": "fateExtra"}
LINE = re.compile(r"^(Fate total|Fate available|Extra Fate) · (\d+)$", re.M)
WOUNDS = re.compile(r"^Wounds · (\d+) / (\d+|—)", re.M)
POST = re.compile(r"^(.+?)(?: \(sheet #⟨(s\d+)⟩\))? (?:takes \d+ Damage|heals \d+(?: of \d+)?) · Wounds \d+ → (\d+)", re.M)
TRIPLE = re.compile(r"Fate \(total / available / extra\) (\d+)/(\d+)/(\d+) →")
SESSION = re.compile(r"Available Fate goes from (\d+) to (\d+)\. Extra Fate stays at (\d+)\.")
USERS = {"hero": "872", "peer": "873", "third": "874"}


class Balances:
    def __init__(self, seed, report=None):
        self.report = report
        self.state = {}
        self.count = Counter()
        self.receipts = set()
        self.update(seed)

    def update(self, facts):
        for k, v in facts.items():
            if k.startswith(("sheet/", "character/")):
                if v is None:
                    self.state.pop(k, None)
                else:
                    self.state[k] = v

    def match(self, field, shown, expected):
        self.count[field] += 1
        if shown != expected:
            raise ValueError(f"displayed {field} {shown!r}, projected {expected!r}")

    def sheet(self, handle):
        return self.state.get(f'sheet/["{handle}"]'), self.state.get(f"sheet/{handle}/computed")

    def named(self, name):
        found = [k.split('"')[1] for k, v in self.state.items() if k.startswith("character/") and v["name"] == name]
        return found[0] if len(found) == 1 else None

    def only(self, actor):
        owner = USERS.get(actor)
        found = [k.split('"')[1] for k, v in self.state.items() if k.startswith("character/") and v["owner"] == owner]
        return found[0] if len(found) == 1 else None

    def page(self, handle, text):
        stored, computed = self.sheet(handle)
        if stored is None:
            return
        for label, value in LINE.findall(text):
            self.match("page." + PAGE[label], int(value), stored[PAGE[label]])
        for wounds, highest in WOUNDS.findall(text):
            # The maximum is not checked: the page and the reader's computed fact come from one function
            # (imbot.sheet.derived), so that check could never fail. Playback compares the computed fact instead.
            self.match("page.wounds", int(wounds), stored["wounds"])

    def check(self, row):
        before = dict(self.state)
        self.update(row["facts"])
        for msg in row["messages"]:
            text = "\n".join([msg.get("content") or ""] + [e.get("description") or "" for e in msg.get("embeds", [])])
            starts = [(m.start(), m[1]) for m in TITLE.finditer(text)]
            for i, (at, handle) in enumerate(starts):
                self.page(handle, text[at:starts[i + 1][0] if i + 1 < len(starts) else len(text)])
            for name, handle, wounds in POST.findall(text):
                handle = handle or self.named(name.split(" · ")[-1])
                if handle and self.sheet(handle)[0]:
                    self.match("post.wounds", int(wounds), self.sheet(handle)[0]["wounds"])
            mine = self.only(row["actor"])
            if not mine:
                continue
            was = before.get(f'sheet/["{mine}"]')
            for total, now, extra in TRIPLE.findall(text):
                self.match("prompt.fate", (int(total), int(now), int(extra)),
                           (was["fateTotal"], was["fateNow"], was["fateExtra"]))
            for now, total, extra in SESSION.findall(text):
                self.match("session.fate", (int(now), int(total), int(extra)),
                           (was["fateNow"], was["fateTotal"], was["fateExtra"]))
