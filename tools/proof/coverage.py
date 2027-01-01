"""python tools/proof/coverage.py INVENTORY TAPE... --out REACH.json.gz"""
import argparse
from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path
import re
import sys

if __package__:
    from .compare import records
else:
    from compare import records


CRASH = "⚠️ Something went wrong"  # engine/discord/replies.py::error_text for an unexpected error
# The ways every control is attempted when a game claims it (plan 2.8): pressed or submitted by someone it was not
# shown to; by its person; by its person again on the same copy; after a restart on a copy pressed before; and after
# a restart on a freshly drawn copy nobody had pressed.
KINDS = ("someone else", "its person", "again", "after a restart", "fresh after a restart")
HANDLE = re.compile(r"⟨[^⟩]*⟩")


def caption(label):
    """A caption with its handles blanked, and a row's own name after its number dropped: the list's '#⟨s3⟩ Amber'
    and '#⟨s6⟩ Spare 3' are one control."""
    label = HANDLE.sub("⟨⟩", label or "")
    return "#⟨⟩ …" if label.startswith("#⟨⟩ ") else label


class Attempts:
    """Which controls a tape shows and how each was attempted. The recorder names each control as it is shown
    ('offered': its post, edition and position, what it does, its caption, and the person it is for); an attempt is
    looked up by the address it pressed, so shown, attempted and the five ways all use that one identity: what the
    control does with its caption. One caption on two screens, or on a public and a private post, is two controls.
    A greyed-only control needs an explicit, fully attempted live partner in the game's inventory.
    Each live caption still needs all five attempts of its own."""
    def __init__(self):
        self.ways = defaultdict(dict)       # (action, caption) -> {kind: (scenario, step)}
        self.shown = {}                     # (action, caption) -> (scenario, step)
        self.greyed = {}                    # (action, caption) -> (scenario, step) first shown greyed
        self.offers = 0

    def scenario(self):
        self.controls, self.pressed = {}, set()
        self.trail = []

    def row(self, scenario, row):
        for how, label in row.get("coverage", ()):
            if how in ("offered", "greyed"):
                post, edition, index, action, text, person = json.loads(label[len("control:"):])
                key = (action, caption(text))
                greyed = how == "greyed"
                self.controls[post, edition, index] = key, person, greyed
                (self.greyed if greyed else self.shown).setdefault(key, (scenario, row["step"]))
                self.offers += 1
        action = row["input"]
        if "command" in action:
            self.trail.append((row["step"], "command", action["command"], None))
        # The original CoC adjustment presses its confirmation inside the command step.
        mode = next((k for k in ("press", "submit", "dead", "confirm") if k in action), None)
        names = [label[7:] for how, label in row.get("coverage", ()) if how == "attempted"]
        if not mode or not names:
            return
        self.attempt(scenario, row["step"], row["actor"], mode, action[mode], names[0])
        # Dispatch requires the overlapping interaction to have actually run.
        # Its actor and address belong to that second input, even on one step.
        if other := action.get("overlap"):
            mode = "submit" if "submit" in other else "press"
            self.attempt(scenario, row["step"], other["actor"], mode, other[mode])

    def attempt(self, scenario, step, actor, mode, address, name=None):
        where = (address["post"], address["edition"], address.get("index"))
        if where not in self.controls:
            raise ValueError(f"{scenario} step {step}: an attempt on {where}, which no step showed")
        key, person, greyed = self.controls[where]
        if greyed:
            raise ValueError(f"{scenario} step {step}: an attempt on {where}, which was shown greyed")
        if name is not None and name != key[0]:
            raise ValueError(f"{scenario} step {step}: attempted {name}, shown as {key[0]}")
        # The person a control is for; '!x' is anyone but x (an invitation on x's public post).
        invitation = isinstance(person, str) and person.startswith("!")
        own = actor != person[1:] if invitation else actor == person
        if not own:
            ways = ["someone else"]
        elif mode == "dead":   # after a restart: on a copy its person pressed before, or on one nobody pressed
            ways = ["after a restart" if where in self.pressed else "fresh after a restart"]
        else:
            ways = ["again" if where in self.pressed else "its person"]
        if own:
            self.pressed.add(where)
        for way in ways:
            self.trail.append((step, way, key, where))
            self.ways[key].setdefault(way, (scenario, step))

    def questions(self, declared, require):
        """Every kind of question the game declares (its adapter's QUESTIONS) is shown and attempted every way, and
        none is shown that it does not declare: a kind with no scenario, or a new one undeclared, fails."""
        def kinds(keys):
            return {part[len(",question="):] for action, _ in keys for part in re.findall(r",question=[^,]*", action)}
        complete = kinds(key for key, ways in self.ways.items() if all(k in ways for k in KINDS))
        shown = kinds(self.shown) | kinds(self.ways)
        undeclared, missing = sorted(shown - declared), sorted(declared - complete)
        print(f"questions: {len(declared)} kinds declared, {len(complete & declared)} attempted every way; "
              f"{len(missing)} declared but not attempted every way, {len(undeclared)} shown but not declared")
        for name in missing:
            print(f"  declared, not attempted every way: {name}")
        for name in undeclared:
            print(f"  shown, not declared: {name}")
        if require and (missing or undeclared):
            raise ValueError(f"{len(missing)} declared questions not attempted every way, {len(undeclared)} undeclared")
        return complete & declared

    def report(self, require, greyed_pairs=()):
        gaps = [(key, [k for k in KINDS if k not in ways]) for key, ways in sorted(self.ways.items())]
        gaps = [(key, missing) for key, missing in gaps if missing]
        unpressed = sorted(set(self.shown) - set(self.ways))
        complete = self.ways.keys() - {key for key, _ in gaps}
        only_greyed = self.greyed.keys() - self.shown.keys()
        invalid = []
        for disabled, partner in greyed_pairs:
            grey, live = tuple(disabled), tuple(partner)
            if grey not in only_greyed:
                invalid.append(f"unused greyed declaration: {grey!r} is absent, live or already paired")
            elif live not in self.shown or live not in complete:
                invalid.append(f"greyed {grey!r} needs live partner {live!r} attempted every way")
            else:
                only_greyed.remove(grey)
        print(f"control attempts: {len(self.shown)} controls shown, {len(self.ways)} attempted, "
              f"{len(self.ways) - len(gaps)} every way ({', '.join(KINDS)}); {len(unpressed)} shown and never "
              f"attempted; {len(self.greyed)} also shown greyed, {len(only_greyed)} only ever greyed")
        for (action, label), missing in gaps:
            print(f"  {label!r} ({action}) never: {', '.join(missing)}")
        for action, label in unpressed:
            scenario, step = self.shown[action, label]
            print(f"  shown, never attempted: {label!r} ({action}) first at {scenario} step {step}")
        for action, label in sorted(only_greyed):
            scenario, step = self.greyed[action, label]
            print(f"  only ever greyed, never attempted: {label!r} ({action}) first at {scenario} step {step}")
        for error in invalid:
            print("  " + error)
        if require and invalid:
            raise ValueError(f"{len(only_greyed)} only ever greyed, invalid declaration: {invalid[0]}")
        if require and not self.offers:
            raise ValueError("no control was recorded as shown: the tape cannot show every control attempted")
        if require and (gaps or unpressed or only_greyed):
            raise ValueError(f"{len(gaps)} controls not attempted every way, {len(unpressed)} never attempted, "
                             f"{len(only_greyed)} only ever greyed")


def report(index, paths, out, require_four_ways=False, groups=None):
    index = index.copy()
    greyed_pairs = index.pop("greyed_pairs", ())
    hits = {k + ":" + name: defaultdict(lambda: defaultdict(list)) for k, entries in index.items()
            for name in entries}
    scenarios = set()
    missing = defaultdict(list)
    offered, chosen = Counter(), set()
    attempts = Attempts()
    witnesses = {}
    count = 0
    for path in paths:
        for spec, steps in records(path):
            if steps is None:
                continue
            scenario = spec["scenario"]
            if scenario in scenarios:
                raise ValueError(f"duplicate {scenario}")
            scenarios.add(scenario)
            attempts.scenario()
            selected = groups and scenario.startswith(groups.PREFIX)
            if selected:
                witness = witnesses[scenario] = Attempts()
                witness.scenario()
                witness.fixture = (spec["standard"], spec["language"])
            for row in steps:
                count += 1
                attempts.row(scenario, row)
                if selected:
                    witness.row(scenario, row)
                for msg in row["messages"]:
                    for control in msg.get("controls", ()):
                        if control.get("type") == "select":
                            caption = control.get("placeholder") or ""
                            for i, opt in enumerate(control["options"]):
                                offered[caption, i, opt["label"]] += 1
                action = row["input"]
                for choice in action.get("choose", ()):   # a live press, or a menu chosen after a restart
                    chosen.add(((action.get("press") or action["dead"])["label"], choice["index"], choice["label"]))
                observed = {tuple(pair) for pair in row.get("coverage", ())}
                # Only claim a refusal when a warning actually reached the
                # user. Keep all raised classes separate, including catches
                # that led to a successful fallback.
                contents = [(m.get("content") or "").lstrip() for m in row["messages"]]
                if any(c.startswith(CRASH) for c in contents):
                    # The generic line for an unexpected error is a crash shown to the table, never a refusal.
                    raise ValueError(f"{scenario} step {row['step']}: the table saw the generic error line")
                warning = any(c.startswith("⚠") for c in contents)
                for how, label in list(observed):
                    if label.startswith("refusal:") and label.rsplit(".", 1)[-1].startswith("_"):
                        observed.discard((how, label))  # private control flow on older tapes
                        continue
                    if warning and how == "raised":
                        observed.add(("refused", label))
                    if how == "rendered" and index["text"].get(label[5:], {}).get("guards"):
                        observed.add(("guard key", label))
                    if how == "rendered" and "text." + label[5:] in index.get("refusal", {}):
                        observed.add(("refused", "refusal:text." + label[5:]))   # a refusal answered as a text
                    if how in ("attempted", "offered", "greyed"):
                        observed.discard((how, label))      # what a control does: counted in Attempts, not the index
                for how, label in sorted(observed):
                    # Older tapes counted the attempt before History fell back.
                    old_lookup = (how == "rendered" and label not in hits and label.startswith("text:ev_")
                                  and "event:history." + label.removeprefix("text:ev_") in hits)
                    if old_lookup or (how == "missing text" and label.startswith("text:")):
                        missing[label].append((scenario, row["step"]))
                        continue
                    if label not in hits:
                        raise ValueError(f"{scenario} step {row['step']}: unclassified {label}")
                    hits[label][how][scenario].append(row["step"])
    print(f"{len(scenarios)} scenarios, {count} steps")
    # Where the inventory also tracks stored question rows, keep those distinct from button identities.
    category = "confirmation" if "confirmation" in index else "question"
    if category in index:
        for name in attempts.questions(set(index[category]), require_four_ways):
            hits[category + ":" + name]["attempted"]["every way"].append(0)   # reached: attempted all five ways
    if attempts.offers or attempts.ways or require_four_ways or greyed_pairs:
        attempts.report(require_four_ways, greyed_pairs)
    if groups:
        groups.check(attempts, witnesses, KINDS)
    for label, attempts in sorted(missing.items()):
        scenario, step = attempts[0]
        print(f"WARNING missing catalogue key {label[5:]} requested at {scenario} step {step} "
              f"({len(attempts)} steps). These lookups earn no render credit.")
    with out.open("wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as stream:
        stream.write(json.dumps({k: v or "NONE" for k, v in hits.items()},
                                sort_keys=True, ensure_ascii=False).encode("utf8"))
    totals = []
    for kind, entries in sorted(index.items()):
        misses, unused, modes = [], [], Counter()
        for name in entries:
            history = hits[kind + ":" + name]
            modes.update(history.keys())
            if not history:
                misses.append(name)
            if "shown" in history and "pressed" not in history and "submitted" not in history:
                unused.append(name)
        reached = len(entries) - len(misses)
        totals.append((kind, len(entries), reached, len(unused), len(misses)))
        print(f"{kind} {reached}/{len(entries)} reached, {len(misses)} NONE", dict(modes))
        for name in sorted(misses, key=lambda x: (-entries[x]["uses"], x)):
            print("  " + name)
        print(f"  {len(unused)} shown, never used")
        for name in sorted(unused, key=lambda x: (-entries[x]["uses"], x)):
            print("    " + name)
        if kind == "menu":
            print(f"  {len(offered.keys() - chosen)}/{len(offered)} posted choices never selected")
            for (caption, i, label), n in offered.most_common():
                if (caption, i, label) not in chosen:
                    print(f"    {caption!r} position {i+1} {label!r} ({n} offers)")
    print("Kind           Total  Reached  Shown, never used  NONE")
    for kind, total, reached, unused, absent in totals:
        print(f"{kind:14} {total:5}  {reached:7}  {unused:17}  {absent:4}")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("tapes", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--require-four-ways", action="store_true",
                        help="fail unless every control shown is attempted every way (the game claims it)")
    parser.add_argument("--require-groups", metavar="GAME",
                        help="check the completed groups declared by this game adapter")
    args = parser.parse_args()
    groups = None
    if args.require_groups:
        import games
        groups = games.load(args.require_groups).CONTROL_GROUPS
    report(json.loads(args.inventory.read_text("utf8")), args.tapes, args.out, args.require_four_ways, groups)


if __name__ == "__main__":
    main()
