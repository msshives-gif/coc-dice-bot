"""Fear, core pp. 298–300. Only a player's own public check changes a sheet."""
from engine.table.journal import Line
from engine.table.records import Version
from engine.text.i18n import render

from eotebot import changes, dice, sheet
from eotebot.content import content


def skills():
    data = content()
    return {data.fear[k]: data.skills[data.fear[k]]["label"] for k in ("skill", "prepared")}


def words():
    normal, prepared = skills().values()
    return dict(normal=normal, prepared=prepared)


def preview(row, plan, group, stagger, secret):
    data = content()
    effects = data.fear["effects"]
    threat = effects["threat"]
    group.revisions.update(fear_table=dice.digest(data.fear), fear_sheet=row["revision"])
    if not secret:
        # A face holds at most two symbols. Reject an unrepresentable cost before drawing.
        maximum = len(plan.slots) * 2 * threat["strain_per_failure"]
        if row["strain"] + maximum > sheet.bounds("strain").high:
            return None
    return [render("fear_permission", **words()),
            render("fear_preview", rate=threat["strain_per_failure"], threshold=threat["stagger_at"]),
            render("fear_stagger_on" if stagger else "fear_stagger_off"),
            render("fear_proxy" if secret else "fear_own")]


def resolve(record, stagger, secret, row):
    """Save the original effects and threshold alongside the reading for later lookups."""
    effects = content().fear["effects"]
    net = record["net"]
    failures = max(0, -net["result"])
    threats = max(0, -net["effects"])
    lines = []
    passed = record["outcome"]["passed"]
    if passed:
        if effects["success"]["resist"]:
            lines.append(render("fear_pass"))
    else:
        lines.append(render("fear_fail", count=effects["failure"]["setback"]))
    if net["effects"] > 0:
        benefit = effects["advantage"]
        lines.append(render("fear_boost", count=benefit["boost"]))
        if net["effects"] >= benefit["share_at"]:
            lines.append(render("fear_share", count=benefit["boost"]))
    strain = 0
    if threats:
        rule = effects["threat"]
        strain = failures * rule["strain_per_failure"]
        eligible = threats >= rule["stagger_at"]
        if eligible and stagger:
            lines.append(render("fear_stagger", amount=strain))
            strain = 0
        else:
            if not failures:
                lines.append(render("fear_zero"))
            if eligible:
                lines.append(render("fear_alternative", amount=strain))
    if net.get("despair"):
        lines.append(render("fear_despair_pass" if passed else "fear_despair",
                            count=effects["despair"]["difficulty"]))
    if net.get("triumph"):
        options = [render("fear_" + key) for key in ("clear", "immune") if effects["triumph"][key]]
        lines.append(render("fear_triumph", options=(" " + render("fear_or") + " ").join(options)))
    if strain:
        if secret:
            lines.append(render("fear_manual_cost", amount=strain))
        else:
            new = row["strain"] + strain
            lines.append(render("fear_cost", amount=strain, old=row["strain"], new=new,
                                threshold=row["strain_threshold"]))
            lines.extend(sheet.warnings(dict(row, strain=new), ("strain",)))
    lines.append(render("fear_table"))
    record["labels"]["spending"] = "\n".join(lines)
    return 0 if secret else strain


def apply(call, test, version, old, amount):
    new = old + amount
    changes.write_track(call, "strain", new)
    call.journal.event("fear_strain", call.character, lines=(Line("strain", old, new),),
                       reads=(Version("test", test, version),))
