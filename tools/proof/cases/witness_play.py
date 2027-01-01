"""Five attempts per play control. The two branches use independent databases."""
from cases import _coc_combat, _coc_luck, _coc_pulp, _coc_rolls, _coc_tables, _coc_wounds
from cases._coc_ways import offers, run


# Run a quarantined set with register(add, include_findings=True) during investigation.
# Keep its original assertions. The group gate also checks the exact identity of each gap.
FINDINGS = {}


def sets():
    groups = {}

    def show(name, source, step, action, caption, who, effect, *, std=False, zh=False, fields=None,
             feed=(), other=None, alternate=None):
        # Either roller may settle a personal contest. In that case third challenges
        # and the other roller has a separate outcome check. On an invitation the
        # starter must be refused and both other seated players can answer.
        other = other or ("hero" if who == "peer" else "peer")
        setup = source, step, std, zh
        previous, checks = groups.setdefault(name, (setup, []))
        assert previous == setup
        checks.append((action, caption, who, effect, fields, feed, other, alternate))

    for family in (_coc_rolls, _coc_luck, _coc_combat, _coc_wounds, _coc_pulp, _coc_tables):
        family.register(show)

    def after(parent, name, action, label, effect, *, recovered=False, **kw):
        (source, step, std, zh), checks = groups[parent]
        previous = checks[0]
        who = kw.pop("who", previous[2])
        show(name, (source, step, previous, recovered), None, action, label, who, effect, std=std, zh=zh, **kw)

    from cases._coc_followups import register
    register(after)
    from cases import _coc_campaign
    _coc_campaign.reopened(show, after)
    return groups


def register(add, include_findings=False):
    add("luck.offers.next", offers, -1)
    add("luck.offers.previous", offers, -2)
    from cases import _coc_delivery
    _coc_delivery.register(add)
    groups = sets()
    assert FINDINGS.keys() <= groups.keys()
    for name, ((source, step, std, zh), checks) in groups.items():
        if name in FINDINGS and not include_findings:
            continue
        for way in ("used", "fresh", "alternate"):
            if way == "alternate" and not checks[0][-1]:
                continue
            add(name + "." + way, run, source, step, checks, way, std=std, zh=zh)
    from cases import _coc_table
    from cases._coc_again import COPIES
    for name in sorted(COPIES & groups.keys()):
        (source, step, std, zh), checks = groups[name]
        add(name + ".copies", run, source, step, checks, "copies", std=std, zh=zh)
    _coc_table.register(add, include_findings)
    from cases import _coc_children
    _coc_children.register(add)
    from cases import _coc_panels
    _coc_panels.register(add, include_findings)
    from cases import _coc_help
    _coc_help.register(add)
    from cases import _coc_creation
    _coc_creation.register(add, include_findings)
    for role in ("hero", "keeper"):
        add("help.superseded." + role, _coc_help.superseded, role)
    from cases import _coc_receipts
    _coc_receipts.register(add)
    from cases import _coc_draft_findings
    for std in (True, False):
        add("creation.open.peer." + ("std" if std else "pulp"), _coc_draft_findings.shared, std=std)
    _coc_draft_findings.register(add)
