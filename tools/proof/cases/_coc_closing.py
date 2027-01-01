"""Independent fixture values and exact sets of rows for Finish and occupation Take."""
from collections import Counter
import json

from cases import _coc_effects as effects


# HP, MP, SAN (also the starting SAN), Luck (also the starting Luck).
# The suffixes are fixture identities, including the review reached via a warning.
RESOURCES = {
    name: values
    for values, variants in (
        ((12, 11, 55, 55), "std std.7 std_zh.3"),
        ((12, 10, 50, 55), "std.2 std.13 std_zh.2"),
        ((12, 9, 44, 50), "std.12"),
        ((12, 9, 45, 50), "std.3 std.4 std.5 std.6 std.8 std.9 std.10 std.11 std.14 std.15 "
                           "std_zh std_zh.4 std_zh.5 std_zh.6"),
        ((26, 11, 55, 70), "pulp pulp.8 pulp.10 pulp.11 pulp_zh.3"),
        ((24, 10, 50, 55), "pulp.6 pulp.7 pulp_zh.2"),
        ((24, 10, 50, 50), "pulp.13"),
        ((24, 9, 45, 50), "pulp.2 pulp.3 pulp.4 pulp.5 pulp.9 pulp.12 pulp.14 pulp.15 pulp.16 pulp.17 "
                           "pulp_zh pulp_zh.4 pulp_zh.5 pulp_zh.6"),
    ) for name in variants.split()
}
IMPORTS = {"std.4": 5, "std_zh": 5, "std.14": 7, "std.15": 6,
           "pulp.4": 6, "pulp_zh": 6, "pulp.16": 7, "pulp.17": 9}


def check(g, before, row, live, archive, fixture=None):
    from cases._coc_boxes import records

    editor = fixture is None
    hero, copy = live["hero"], archive["hero"]
    prior = before[f'hero/["{hero}"]']
    hp, mp, san, luck = (12 if g.standard else 24, 9, 45, 50) if editor else RESOURCES[fixture]
    guided = not editor and fixture not in IMPORTS
    quick = int(fixture in ("std.13", "std_zh.2", "pulp.6", "pulp.7", "pulp_zh.2")) if guided else None
    expected = dict(hpCurrent=hp, mpCurrent=mp, sanCurrent=san, sanStarting=san,
                    luck=luck, luckStarting=luck, creationValidated=int(guided), quickSkills=quick,
                    creationStep=None, corePending=0, believer=1, lowPulpHp=0, creationTalents=2)
    for sheet in (live, archive):
        assert {k: sheet[k] for k in expected} == expected, (fixture, sheet["hero"], expected)
        if fixture in IMPORTS:
            assert sheet["importedSheet"]["finished_with"] == IMPORTS[fixture]
        else:
            assert sheet["importedSheet"] is None
    assert live["archivedAt"] is None and archive["archivedAt"] and archive["statusBeforeArchive"] == "ready"

    # Stable keys are known before the press. New surrogate keys must be unused
    # and match their row, and only these particular additions are permitted.
    touched = {}
    for kind, path, value in records(row):
        assert value, ("unexpected deletion", path)
        touched[path] = value
    fixed = {f'hero/["{hero}"]', f'hero/["{copy}"]'}
    if fixture in IMPORTS:
        fixed.add(f'tick/["{hero}","spot_hidden"]')
    dynamic = Counter()
    for path, value in before.items():
        kind = path.partition("/")[0]
        if not value or value.get("hero") != hero:
            continue
        if kind in ("skill", "pick", "points", "talent"):
            fixed.add(path.replace(f'["{hero}"', f'["{copy}"', 1))
        elif kind == "weapon":
            dynamic["weapon"] += 1
    if prior["creationCampaign"]:
        dynamic["notice"] += 1
    if fixture in IMPORTS or fixture == "pulp.2":
        dynamic["decision"] += 1
    qkind = "confirm" if editor else "sheet.finish"
    questions = [path for path, v in before.items() if path.startswith("decision/[") and v
                 and v["kind"] == qkind and v["status"] == "open" and v["user"] == live["ownerUser"]]
    question, = questions
    fixed.add(question)
    answered = touched[question]
    assert answered["status"] == "answered" and answered["answeredBy"] == prior["ownerUser"]
    assert answered["kind"] == qkind and (editor or answered["answer"] == "finish")
    assert fixed <= touched.keys(), fixed - touched.keys()
    extra = touched.keys() - fixed
    assert Counter(k.partition("/")[0] for k in extra) == dynamic, (fixture, extra, dynamic)
    for path in extra:
        kind, _, key = path.partition("/")
        value = touched[path]
        assert path not in before
        ident = dict(weapon="weapon", notice="id", decision="question")[kind]
        assert json.loads(key) == [value[ident]]
        if kind == "weapon":
            assert value["hero"] == copy
        elif kind == "notice":
            assert (value["hero"], value["detail"]) == (hero, "creation_log_finish")
        else:
            assert (value["hero"], value["user"], value["kind"], value["status"]) == (
                hero, prior["ownerUser"], "join.offer", "open")
            assert value["snapshot"]["data"]["campaign"] == (prior["creationCampaign"] or
                                                             g.reader.ids.get("campaign", g.cid))


def terms(g, number):
    record, = g.db.execute("SELECT name_en,credit_min,credit_max,skill_points_json,slots_json FROM occupations "
                           "WHERE occupation_id=?", (number,))
    return tuple(record)


def bind(g, target):
    view = g.views[target[:2]][0]
    if view.pending:
        assert tuple(view.pending) == ("homebrew", "Signal reader", "10-60", "EDU*4"), view.pending
        return None
    return view.occupation_id, terms(g, view.occupation_id)


def occupation(g, bound, name, row):
    if bound is None:
        assert name == "Signal reader"
        card, = effects.facts(row, "occupation")
        assert (card["nameEn"], card["creditMin"], card["creditMax"], card["ownerUser"]) == (
            name, 10, 60, str(g.uid("hero")))
        assert card["skillPoints"] == [dict(stats=["EDU"], mult=4)]
        slot, = card["slots"]
        assert (slot["kind"], slot["count"]) == ("any", 8)
        return card["occupationCard"]
    number, promised = bound
    assert promised[0] == name and terms(g, number) == promised, (name, promised[0])
    return g.reader.ids.get("occupation", number)
