"""The second game: cross-check the Fate and Wounds a message shows against the stored sheet after that step.

* A sheet page (its title line "#⟨s1⟩ · Name"): Fate total, Fate available, Extra Fate and the n of "Wounds · n / max".
* A wound post ("Name takes n Damage · Wounds a → b", "Name heals n · Wounds a → b"): b, for the named sheet.
* A prompt that shows "Fate (total / available / extra) a/b/c → …" or "Available Fate goes from a to b. Extra Fate
  stays at c": the stored points it starts from, when the person acting has one sheet.
"""
import re

if __package__:
    from . import journal_facts
else:
    import journal_facts


PAGE = {"Fate total": "fateTotal", "Fate available": "fateNow", "Extra Fate": "fateExtra"}
LINE = re.compile(r"^(Fate total|Fate available|Extra Fate) · (\d+)$", re.M)
WOUNDS = re.compile(r"^Wounds · (\d+) / (\d+|—)", re.M)
POST = re.compile(r"^(.+?)(?: \(sheet #⟨(s\d+)⟩\))? (?:takes \d+ Damage|heals \d+(?: of \d+)?) · Wounds \d+ → (\d+)", re.M)
TRIPLE = re.compile(r"Fate \(total / available / extra\) (\d+)/(\d+)/(\d+) →")
SESSION = re.compile(r"Available Fate goes from (\d+) to (\d+)\. Extra Fate stays at (\d+)\.")
USERS = {"hero": "872", "peer": "873", "third": "874"}


class Balances(journal_facts.Balances):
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

    def message_text(self, msg):
        return "\n".join([super().message_text(msg)] + [e.get("description") or "" for e in msg.get("embeds", [])])

    def receipt(self, row, text, before):
        for name, handle, wounds in POST.findall(text):
            handle = handle or self.named(name.split(" · ")[-1])
            if handle and self.sheet(handle)[0]:
                self.match("post.wounds", int(wounds), self.sheet(handle)[0]["wounds"])
        mine = self.only(row["actor"])
        if not mine:
            return
        was = before.get(f'sheet/["{mine}"]')
        for total, now, extra in TRIPLE.findall(text):
            self.match("prompt.fate", (int(total), int(now), int(extra)),
                       (was["fateTotal"], was["fateNow"], was["fateExtra"]))
        for now, total, extra in SESSION.findall(text):
            self.match("session.fate", (int(now), int(total), int(extra)),
                       (was["fateNow"], was["fateTotal"], was["fateExtra"]))
