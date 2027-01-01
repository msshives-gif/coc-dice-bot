"""Proof of a sheet write. Compare with the pre-press projection, including deleted rows."""
import json
from collections import Counter

from cases._coc_effects import facts, messages, text


def inputs(g, effect):
    if effect == "create":
        return g.r.BIO
    if effect.startswith("box-"):
        return {effect[4:]: "Harbour"}
    return {
        "bio": dict(residence_input="Dover"), "body": dict(STR="65"), "mind": dict(INT="70"),
        "resources": dict(hp_input="5", mp_input="3", san_input="25", luck_input="10"),
        "money": dict(cash_input="$30"), "people": dict(people="June"), "look": dict(pronouns_input="they"),
        "story": dict(text_input="Sailed"), "skill": dict(skill_input="Listen", value_input="60"),
        "armour": {"#0": "3"}, "weapon": {"#0": "Cane", "#1": "Brawl"},
        "gear": {"#0": "Compass"}, "choice": {"#0": "Compass"}, "talent": {"#0": "keen_vision"},
        "search": dict(words="knife"), "bilingual": dict(words="colt"),
    }.get(effect)


def snapshot(g):
    return dict(g.reader.output.values())


def records(row):
    for path, value in row["facts"].items():
        if not path.endswith("/computed"):
            yield path.partition("/")[0], path, value


def inert(row, hero=None):
    messages(row)
    assert not row["dice"]
    for kind, path, value in records(row):
        assert kind in ("decision", "waiting"), (path, value)
        if hero and value and value.get("hero"):
            assert value["hero"] == hero, value


def changes(before, row, hero, wanted, *, extra=(), events=(), notices=0, dice=False):
    """Check all touched rows, and compare the full target ignoring only revision/time."""
    assert bool(row["dice"]) == dice
    wanted_counts = Counter(extra)
    wanted_counts.update(hero=1, history=len(events), notice=notices)
    actual = Counter()
    for kind, path, value in records(row):
        previous = before.get(path)
        touched = value or previous
        if touched.get("hero"):
            assert touched["hero"] == hero, (path, hero, touched)
        if kind in ("decision", "waiting"):
            continue
        actual[kind] += 1
        if kind == "hero":
            assert value and previous and value["hero"] == hero
            expected = dict(previous, **wanted)
            for field in ("updatedAt", "rev"):
                expected[field] = value[field]
            assert value == expected, {k: (expected[k], v) for k, v in value.items() if v != expected[k]}
    assert actual == wanted_counts, (actual, wanted_counts)
    assert [e["kind"] for e in facts(row, "history")] == list(events)


def finish(g, row, before, hero):
    """A finished sheet and a single archived creation copy owned by the same player."""
    uid = str(g.uid("hero"))
    heroes = {v["hero"]: v for v in facts(row, "hero") if "hero" in v}
    assert len(heroes) == 2
    live = heroes.pop(hero)
    copy, = heroes.values()
    assert live["status"] == "ready" and copy["status"] == "archived"
    assert copy["name"] == live["name"] + " (as created)"
    assert copy["ownerUser"] == live["ownerUser"] == uid
    assert copy["hero"] not in {v.get("hero") for v in before.values() if isinstance(v, dict)}
    original = before['hero/["' + hero + '"]']
    assert original["status"] == "draft"
    for field in ("ruleset", "age", "residence", "birthplace", "occupation", "archetypeKey",
                  "charApp", "charStr", "charCon", "charDex", "charEdu", "charInt", "charPow", "charSiz"):
        assert original[field] == live[field] == copy[field], field
    assert not row["dice"] and live["name"] in text(row)
    return live, copy


def check(g, row, before, hero, effect, name):
    uid = str(g.uid("hero"))
    if effect == "create":
        assert [k for k, _, _ in records(row)] == ["hero"] and not row["dice"]
        new, = [v for v in facts(row, "hero") if "name" in v]
        assert (new["ownerUser"], new["name"], new["age"], new["residence"], new["birthplace"],
                new["ruleset"], new["status"]) == (
                    uid, "Morgan", 30, "Boston", "Leeds", "coc7e" if g.standard else "pulp", "draft")
        assert "Morgan" in str(messages(row))
        return
    if effect in ("stop", "publish"):
        assert not row["dice"]
        saved = {}
        for kind, path, v in records(row):
            if effect == "stop" and kind == "buildPress":
                assert v is None and (path not in before or before[path]["character"] == hero)
                continue
            assert kind not in saved
            saved[kind] = path, v
        path, value = saved.pop("build")
        assert json.loads(path.split("/")[1]) == [hero]
        if effect == "stop":
            assert not value and before[path]["character"] == hero
        else:
            assert value["character"] == hero and value["presser"] == uid and path not in before
            _, press = saved.pop("buildPress")
            assert press["character"] == hero and press["presser"] == uid
            assert any(not m["private"] and m.get("controls") for m in messages(row))
        assert not saved, saved
        return
    if effect == "finish":
        from cases import _coc_closing
        live, copy = finish(g, row, before, hero)
        _coc_closing.check(g, before, row, live, copy)
        assert (live["hpCurrent"], live["mpCurrent"], live["sanCurrent"]) == (12 if g.standard else 24, 9, 45)
        assert all(k in ("hero", "talent", "decision") for k, _, _ in records(row))
        assert sorted((t["hero"], t["talentKey"]) for t in facts(row, "talent")) == (
            [] if g.standard else [(copy["hero"], key) for key in ("keen_vision", "quick_healer")])
        return
    draft = name in ("Morgan", "Rita")
    events = {
        "body": "sheet_characteristic", "mind": "sheet_characteristic", "people": "sheet_story",
        "skill": "sheet_skill", "connection": "sheet_key_connection", "choice": "pulp_talent_choice",
        "talent": "pulp_talent_add", "removeTalent": "pulp_talent_remove",
    }
    values = {
        "body": dict(charStr=65), "mind": dict(charInt=70), "bio": dict(residence="Dover"),
        "people": dict(backstory={"people": "June"}), "connection": dict(keyConnection="people"),
        "money": dict(cash="$30"), "story": dict(myStory="Sailed"), "look": dict(pronouns="they"),
        "resources": dict(hpCurrent=5, mpCurrent=3, sanCurrent=25, luck=10),
        "gear": dict(gear="Compass"), "armour": dict(armour=3), "removeGear": dict(gear=None),
    }
    if effect.startswith("box-"):
        values[effect] = dict(backstory={effect[4:]: "Harbour"})
        events[effect] = "sheet_story"
    extra = {"removeTalent": "talent", "removeWeapon": "weapon", "talent": "talent", "choice": "talent",
             "weapon": "weapon", "take": "weapon", "skill": "skill", "active": "selection"}
    if effect == "reroll":
        rolls = dict(STR=60, CON=55, SIZ=65, DEX=70, APP=50, INT=70, POW=55, EDU=70)
        if not g.standard:
            rolls.update(STR=85, SIZ=70, DEX=60, APP=60, INT=65)
        values[effect] = {"char" + key.title(): val for key, val in rolls.items()}
        values[effect].update(luck=55 if g.standard else 70, creationStep="occupation",
                              charRolls=dict(core=None if g.standard else "STR", rolls=rolls,
                                             ruleset="coc7e" if g.standard else "pulp"))
    assert effect in values or effect in extra, effect
    changes(before, row, hero, values.get(effect, {}), extra=[extra[effect]] if effect in extra else [],
            notices=0 if draft or effect == "active" else 4 if effect == "resources" else 1,
            events=[] if draft or effect not in events else [events[effect]], dice=effect == "reroll")
    for event in facts(row, "history"):
        assert event["actorUser"] == uid and event["campaign"] == g.reader.ids.get("campaign", g.cid)
    if effect == "skill":
        skill, = facts(row, "skill")
        assert (skill["skillKey"], skill["value"]) == ("listen", 60)
    if effect in ("weapon", "take"):
        weapon, = facts(row, "weapon")
        assert weapon["skillKey"] == "brawl" and weapon["name"] == (
            "Cane" if effect == "weapon" else "大型刀具（砍刀）" if g.lang == "zh" else "Knife, large (machete)")
        if effect == "take":
            assert weapon["damage"] == "1D8+DB" and weapon["impales"] == 1
    if effect in ("removeWeapon", "removeTalent"):
        path, = [p for k, p, v in records(row) if k == extra[effect] and v is None]
        assert before[path].get("name", before[path].get("talentKey")) == (
            "Club" if effect == "removeWeapon" else "gadget")
    if effect == "active":
        selected, = facts(row, "selection")
        assert selected["hero"] == hero and selected["scope"] == "guild:" + str(g.r.play.GUILD)
    if effect in ("talent", "choice"):
        talent, = facts(row, "talent")
        assert talent["talentKey"] == ("keen_vision" if effect == "talent" else "gadget")
        if effect == "choice":
            assert talent["note"] == "Compass"
