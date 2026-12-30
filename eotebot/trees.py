"""A reading of one sheet against the current drawings (pp. 35, 93, 128, 300)."""
from collections import Counter, deque
from dataclasses import replace
from textwrap import wrap

from engine.table import contracts as c
from engine.text import limits
from engine.text.i18n import render
from engine.text.post_text import escape_typed


def names(row):
    return [s.strip() for s in row["specialisations"].split(",") if s.strip()]


def lookup(table, label):
    return next((key for key, item in table.items() if item["label"].casefold() == label.casefold()), None)


def tier(box):
    return (box - 1) // 4 + 1


def position(box):
    return render("tree_position", tier=tier(box), column=(box - 1) % 4 + 1)


def short_position(box):
    return f"{tier(box)}{'ABCD'[(box - 1) % 4]}"


def links(tree):
    graph = {box: set() for box in range(1, 21)}
    for field, step in (("right", 1), ("down", 4)):
        for i, row in enumerate(tree[field]):
            for box, flag in enumerate(row, 4*i + 1):
                if flag:
                    graph[box].add(box + step)
                    graph[box + step].add(box)
    return graph


def connected(graph, held):
    reached = held.intersection(range(1, 5))
    queue = deque(reached)
    while queue:
        for box in (graph[queue.popleft()] & held) - reached:
            reached.add(box)
            queue.append(box)
    return reached


class Drawing:
    def __init__(self, tree):
        self.tree = tree
        self.graph = links(tree)
        self.codes = dict(enumerate((code for row in tree["rows"] for code in row), 1))
        self.held = {}

    def available(self, sheet):
        # A recorded position stays reserved even when it cannot carry a path.
        valid = {b for b, n in self.held.items() if self.codes[b] == sheet.codes[n]
                 and (sheet.entries[n]["paid"] or not sheet.talents[self.codes[b]]["ranked"])}
        # P. 128. Traverse unrecorded repeats only as the walk reaches them from the top.
        repeats = {b for b, code in self.codes.items() if b not in self.held and sheet.free(code)}
        self.path = connected(self.graph, valid | repeats)
        self.free = repeats & self.path
        self.orphans = valid - self.path
        self.blocked = self.held.keys() - valid
        self.open = {b for b in self.graph if b not in self.held and (b <= 4 or self.graph[b] & self.path)}
        self.reachable = self.open - self.free
        self.affordable = {b for b in self.reachable if sheet.price(self.codes[b], tier(b)) <= sheet.experience}

    def mark(self, box):
        if box in self.orphans or box in self.blocked:
            return "!"
        if box in self.held:
            return "#"
        if box in self.free:
            return "="
        if box in self.open:
            return "+" if box in self.affordable else "~"
        return "."

    def match(self, number, code, row):
        candidates = [b for b, key in self.codes.items() if key == code and tier(b) == row]
        if not candidates:
            return "tree_wrong_row"
        if len(candidates) > 1:
            return "tree_ambiguous"
        box, = candidates
        if box in self.held:
            return "tree_taken"
        self.held[box] = number
        return ""


class Sheet:
    """Owner question 3. Reconcile old rows in memory, reserving explicit positions first."""
    def __init__(self, book, row, entries):
        self.tables = book.trees
        self.talents = self.tables["talents"]
        self.specs = self.tables["specialisations"]
        self.careers = self.tables["careers"]
        self.prices = book.advancement
        self.experience = row["experience"]
        self.career = lookup(self.careers, row["career"])
        self.listed = [(name, lookup(self.specs, name)) for name in names(row)]
        self.drawings = {key: Drawing(self.specs[key]) for _, key in self.listed if key}
        self.entries = entries
        self.codes, self.sources, self.reasons, self.boxes = {}, {}, {}, {}
        self.ranks = Counter()
        for n, item in sorted(entries.items()):
            code = self.codes[n] = item["code"] or lookup(self.talents, item["name"])
            spec = self.sources[n] = item["spec"] or lookup(self.specs, item["tree"])
            if code and item["paid"] > 0:
                self.ranks[code] += 1
            if item["box"] and spec in self.drawings:
                self.drawings[spec].held[item["box"]] = n
        for n, code in self.codes.items():
            item = entries[n]
            if item["box"]:
                self.boxes[n] = item["box"]
                continue
            drawing = self.drawings.get(self.sources[n])
            if not drawing:
                self.reasons[n] = "tree_unlisted" if self.sources[n] else "tree_typed"
            elif not code:
                self.reasons[n] = "tree_unknown"
            elif reason := drawing.match(n, code, item["tier"]):
                self.reasons[n] = reason
        for drawing in self.drawings.values():
            drawing.available(self)
            self.boxes.update((n, b) for b, n in drawing.held.items())

    def choices(self, n):
        drawing = self.drawings.get(self.sources.get(n))
        if not drawing or n not in self.reasons:
            return []
        return [b for b, code in drawing.codes.items() if code == self.codes[n] and b not in drawing.held]

    def free(self, code):
        return not self.talents[code]["ranked"] and code in self.codes.values()

    def price(self, code, row):
        return 0 if self.free(code) else self.prices["talents"][str(row)]

    def specialisation(self, key):
        # Owner question 2. Unknown careers use the outside rate, disclosed before purchase.
        outside = self.career != self.specs[key]["career"]
        cost = self.prices["specialisation"] * (len(self.listed) + 1)
        note = "tree_outside" if outside else "tree_inside"
        return cost + (self.prices["outside"] if outside else 0), note if self.career else "tree_unrecognised"

    def skills(self):
        basic = self.careers[self.career]["skills"] if self.career else ()
        bonus = (skill for key in self.drawings for skill in self.specs[key]["skills"])
        return tuple(dict.fromkeys((*basic, *bonus)))

    def flags(self, n):
        key, code = self.sources[n], self.codes[n]
        drawing = self.drawings.get(key)
        if code and self.talents[code]["ranked"] and not self.entries[n]["paid"]:
            yield render("tree_no_rank")
        if n not in self.boxes:
            return
        box = self.boxes[n]
        if not drawing:
            yield render("tree_unlisted")
            drawing = Drawing(self.specs[key])
        elif box in drawing.orphans:
            yield render("tree_orphan")
        if drawing.codes[box] != code:
            yield render("tree_mismatch", saved=self.talents[code]["label"],
                         now=self.talents[drawing.codes[box]]["label"])

    def rank(self, code):
        if self.talents[code]["ranked"]:
            return render("tree_rank", rank=self.ranks[code])
        return render("tree_held")

    def box_label(self, key, box):
        return render("tree_box", position=position(box).capitalize(), name=self.talents[self.drawings[key].codes[box]]["label"])

    def options(self, key):
        drawing = self.drawings[key]
        for box in sorted(drawing.open):
            code = drawing.codes[box]
            price = self.price(code, tier(box))
            if not price:
                note = render("tree_free")
            elif self.talents[code]["ranked"]:
                note = render("tree_next", price=price, rank=self.ranks[code] + 1)
            else:
                note = render("tree_box_cost", price=price)
            if box <= 4:
                note = render("tree_top", cost=note)
            else:
                parent = min(drawing.graph[box] & drawing.path)
                prefix = render("tree_join", cost=note, position=position(parent), name="")
                name = self.talents[drawing.codes[parent]]["label"]
                note = prefix + limits.fit(name, limits.OPTION_TEXT - len(prefix), separators=())
            yield str(box), self.box_label(key, box), note

    def grid(self, key, room=limits.MESSAGE - 160):
        # Nine monospaced lines, 52 columns.
        drawing = self.drawings[key]
        labels = limits.distinct([self.talents[code]["label"] for code in drawing.codes.values()], 10)
        lines = ["```"]
        for i in range(5):
            line, below = f"{i+1} ", "  "
            for box in range(4*i + 1, 4*i + 5):
                mark = drawing.mark(box)
                line += (mark + labels[box - 1]).ljust(13 if box % 4 else 11, "-" if box+1 in drawing.graph[box] else " ")
                below += ("|" if box+4 in drawing.graph[box] else " ").ljust(13)
            lines.append(line)
            if i < 4:
                lines.append(below.rstrip() or " ")
        lines.extend(("```", render("tree_legend"),
                      " · ".join(render("tree_cost", tier=r, price=self.prices["talents"][str(r)]) for r in range(1, 6))))
        return self.warnings(key, lines, room)

    def summary(self, key, gap=" · "):
        drawing = self.drawings[key]
        return render("tree_summary", career=self.careers[drawing.tree["career"]]["label"], gap=gap,
                      held=len(drawing.path | drawing.orphans), count=len(drawing.reachable),
                      affordable=len(drawing.affordable))

    def narrow(self, key):
        drawing = self.drawings[key]
        held, counts = self.summary(key, "\n").splitlines()
        lines = [*wrap(drawing.tree["label"], limits.NARROW), *wrap(held, limits.NARROW), counts,
                 render("tree_columns"), "```"]
        boxes, rooms = [], {}
        for box, code in drawing.codes.items():
            neighbours = drawing.graph[box]
            if box <= 4:
                link = render("tree_start")
            elif box in drawing.reachable:
                link = render("tree_via", links=short_position(min(neighbours & drawing.path)))
            else:
                link = render("tree_links", links=" ".join(map(short_position, sorted(neighbours))))
            cost = (self.entries[drawing.held[box]]["paid"] if box in drawing.held
                    else self.price(code, tier(box)))
            start = f"{short_position(box)} {drawing.mark(box)}"
            price = " " + render("tree_price", price=cost)
            room = limits.NARROW - len(start + price)
            if room - len(link) - 1 < 12:
                end = price + "\n    " + link
            else:
                end = price + " " + link
                room -= len(link) + 1
            name = self.talents[code]["label"]
            rooms[name] = min(room, rooms.get(name, room))
            boxes.append((start, name, end))
        # Keep repeated names consistent. A shortened suffix can itself match a third name.
        labels = limits.apart(list(rooms), list(rooms.values()), separators=())
        if len(set(labels)) != len(labels):
            labels = limits.distinct(list(rooms), min(rooms.values()), separators=())
        short = dict(zip(rooms, labels))
        lines.extend(start + short[name] + end for start, name, end in boxes)
        lines.extend(("```", render("tree_legend")))
        return self.warnings(key, lines, limits.MESSAGE - 300, narrow=True)

    def warnings(self, key, lines, room, *, narrow=False):
        drawing = self.drawings[key]

        def add(text):
            lines.extend(wrap(text, limits.NARROW) if narrow else [text])

        if key == self.listed[0][1] and self.career and self.specs[key]["career"] != self.career:
            add(render("tree_first"))
        for box, n in sorted(drawing.held.items()):
            for flag in self.flags(n):
                line = f"{position(box)} · {flag}"
                # Every warning also appears in full beside its entry on the paged card.
                if len("\n".join(lines)) + len(line) + 80 > room:
                    add(render("tree_more_flags"))
                    return lines
                add(line)
        return lines

    def sections(self):
        rows = []
        # The shared section also prints these summaries on the parent sheet.
        compact = len(self.listed) > 12
        for i, (name, key) in enumerate(self.listed, 1):
            if key:
                line = self.summary(key)
                rows.append(c.Row(i, self.specs[key]["label"], line, brief=line))
            else:
                rows.append(c.Row(i, escape_typed(name), render("tree_typed")))
        if compact or sum(len(r.label) + len(r.line) + 8 for r in rows) > 820:
            rows = [replace(r, brief=r.line, line="") for r in rows]
        room = limits.MESSAGE - 250 - sum(len(r.label) + len(r.line) + 8 for r in rows)
        for i, (_, key) in enumerate(self.listed):
            summary = () if rows[i].line else (rows[i].brief,)
            detail = tuple(self.grid(key, room - 110)) if key else ()
            narrow = tuple(self.narrow(key)) if key else ()
            rows[i] = replace(rows[i], detail=summary + detail, compact=narrow)
        yield c.Section("trees", render("tree_title"), tuple(rows), positional=True, empty=render("advance_first"),
                        layouts=(render("tree_list"), render("tree_grid")), stale_change=render("tree_stale"),
                        links=(("tree_buy", render("tree_here"), True),))
        rows = []
        for n, item in self.entries.items():
            label = escape_typed(item["name"])
            parts = [label, render("tree_entry") if n in self.reasons else self.rank(self.codes[n]),
                     escape_typed(item["tree"]),
                     position(self.boxes[n]) if n in self.boxes else render("tree_row", tier=item["tier"]),
                     render("tree_paid", paid=item["paid"])]
            if n in self.reasons:
                parts.append(render(self.reasons[n]))
                if self.codes[n]:
                    parts.append(self.rank(self.codes[n]))
                if self.sources[n] in self.drawings and self.codes[n] and not self.choices(n):
                    parts.append(render("tree_no_place"))
            parts.extend(self.flags(n))
            rows.append(c.Row(n, label, " · ".join(parts), brief=item["tree"],
                              greyed=() if self.choices(n) else ("place",)))
        title = render("advance_talents")
        yield c.Section("talents", title, tuple(rows), heading=title, intro=render("tree_checked"),
                        empty=render("advance_empty"), remove=render("advance_remove"),
                        links=(("place", render("tree_place"), True),))
