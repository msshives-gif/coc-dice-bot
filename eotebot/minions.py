"""Core pp. 389–390 and FAQ. Wounds are cumulative and a tie leaves the member standing."""
from engine.text.i18n import render


def share(row):
    return row["wound_threshold"] // row["members"] if row["wound_threshold"] else None


def standing(row):
    size = share(row)
    fallen = max(0, row["wounds"] - 1) // size if size else 0
    return max(0, row["members"] - fallen)


def loss(row):
    # The GM resolves the strict boundary at zero. Never invent damage.
    return share(row)


def count(row):
    return render("group_count", left=standing(row), total=row["members"])
