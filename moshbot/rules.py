"""Roll outcomes (PSG 17–23). The installation supplies the thresholds and the table."""
from moshbot.content import content


def check(faces, target, edge, rest=False, reverse=False):
    """A double changes the outcome rank. Rest breaks equal successful ranks by relief."""
    def rank(face):
        passed = face == 0 or face < min(target, content().rules["failure"])
        critical = face // 10 == face % 10
        if reverse and critical:
            passed = False
        return (2 if passed else 1) + (critical if passed else -critical), face % 10 if passed and rest else 0

    selected = (min if edge < 0 else max)(faces, key=rank)
    level, relief = rank(selected)
    return dict(kept=selected, passed=level >= 2, critical=level in (0, 3), relief=relief)


def panic(faces, stress, edge):
    """Escaping beats a row. The book gives no ordering for different effects."""
    selected = (min if edge < 0 else max)(faces, key=lambda n: n > stress)
    choose = max(faces) <= stress and len(set(faces)) > 1
    return dict(kept=None if choose else selected, passed=selected > stress, critical=False)


def panic_rows(draws):
    """PSG 21. Rebuild resolution order from the selected draws, stopping at missing children."""
    source = iter(draws)
    rows = []
    pending = 0

    def visit():
        nonlocal pending
        item = next(source, None)
        if item is None:
            pending += 1
            return
        for _ in range(item.get("extra", 0)):
            visit()
        rows.append(dict(item, deferred=True) if pending else item.copy())

    visit()
    return rows, pending


def relief(rows, dice, edge):
    """Choose the sign for this relief throw independently of the Panic Check."""
    item = next(x for x in rows if needs_relief(x))
    faces = dice(1 + abs(edge), item["relief"])
    item.update(dice=faces, amount=(min if edge < 0 else max)(faces), edge=edge)


def needs_relief(item):
    return "relief" in item and "amount" not in item and not item.get("deferred")


def stress(row, amount):
    """Apply a change in place and return how many points still need a score choice."""
    raw = row["stress"] + amount
    cap = content().rules["cap"]
    row["stress"] = min(cap, max(row["minimum"], raw))
    return max(0, raw - cap)
