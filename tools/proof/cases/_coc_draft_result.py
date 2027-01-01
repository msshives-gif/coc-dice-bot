"""Check draft changes against the fixture and the proposed input, including removals."""
import re
from collections import Counter

from cases import _coc_boxes as boxes, _coc_effects as effects
from cases._coc_again import offers

from cases._coc_destinations import HEADINGS

FORMS = dict(ageForm="AgeModal", splitForm="AgeSplitModal", pointsForm="PointsBoxModal",
             methodForm="MethodModal", charForm="EditorForm", choicesForm="ChoicesModal",
             specialForm="Modal", mythosForm="MythosModal", customForm="HomebrewModal",
             jobForm="OccupationSearchModal", skillForm="SkillEditModal", gadgetForm="TalentChoiceModal",
             bioForm="EditorForm", gearForm="EditorForm", storyForm="EditorForm", skillQuery="SkillSearchModal")
ALLOCATIONS = dict(dodge=("dodge", 10, 45), accounting=("accounting", 15, 20), credit=("credit_rating", 40, 40),
                   saveAccount=("accounting", 40, 45), saveCredit=("credit_rating", 35, 35),
                   saveClimb=("climb", 15, 35), coastal=("survival__coastal", 10, 20), reconcile=("brawl", 35, 60))
PICKS = dict(lastPick=["charm"], groupTick=["charm"], social=["charm"], refund=["persuade"],
             pair=["charm", "fast_talk"], acting=["acting"],
             dutch=["language_foreign__dutch"], dutchRefund=["language_foreign__dutch"], talk=["fast_talk"])
TALENTS = dict(random={"keen_vision": None, "resilient": None}, take={"keen_vision": None},
               gadget={"gadget": "Pocket radio"}, lore={"lore": "Sea legends"}, bow={"fast_load": "bow"})


def nav(g, effect, row, data):
    boxes.inert(row)
    visible = effects.messages(row)
    screens = [a for (a, _), _ in offers(row)]
    labels = [l for (_, l), _ in offers(row)]
    body = str(visible)
    titles = [e.get("title", "") for m in visible for e in m.get("embeds", ())]
    if effect in ("quick", "pointBuy"):
        numbers = data["fields"][0]["value"].split()
        for stat, number in zip("STR CON SIZ DEX APP INT POW EDU".split(), numbers, strict=True):
            assert f"**{stat}** {number}" in body, (stat, number)
        effect = "method"
    if effect == "talents" and "choose" in data and data["press"]["label"].endswith(("talents…", "天赋…")):
        chosen = [option["label"] for menu in effects.controls(row)
                  for option in menu.get("options", ()) if option.get("default")]
        assert data["choose"][0]["label"] in chosen, (data, chosen)
    if effect.startswith("jump"):
        steps = ("characteristics", "age", "occupation", "choices", "points", "review", "sheet") if g.standard else (
            "archetype", "characteristics", "talents", "occupation", "choices", "points", "review", "sheet")
        effect = steps[data["choose"][0]["index"]]
    if effect == "eight":
        assert "Save choices" in labels or "保存选择" in labels
        assert data["choose"][0]["label"].split(" ")[0] in body
    elif effect in HEADINGS:
        where = body if effect in ("sheet", "arrange") else str(titles)
        assert screens and any(k in where for k in HEADINGS[effect]), (effect, titles, labels[:3])
    elif effect in FORMS:
        modal, = [m for m in visible if m["kind"] == "send_modal"]
        assert modal["controls"] and len(screens) == 1 and FORMS[effect] in screens[0], (effect, screens)
    elif effect in ("custom", "jobQuery"):
        assert any(l.endswith(("Signal reader",) if effect == "custom" else ("Accountant", "会计师")) for l in labels)
    elif effect in ("ageSplit", "split"):
        assert any("._save" in a for a in screens) and "Morgan" in body
        if effect == "split":
            for change in ("STR 60 → 58", "CON 55 → 53", "DEX 70 → 69", "APP 50 → 45"):
                assert change in body, change
    elif effect in ("filter", "swap", "specialize", "coastalName", "skillQueryResult"):
        assert labels
        if effect in ("specialize", "coastalName", "skillQueryResult"):
            assert data["fields"][0]["value"] in body
        else:
            if effect == "swap":
                left, right = [option["label"].split(" — ") for option in data["choose"]]
                assert f"**{left[0]}** {right[1]}" in body and f"**{right[0]}** {left[1]}" in body
            else:
                assert any("picker_selected" in a or "move" in a for a in screens)
    elif effect == "viewDraft":
        assert "Morgan" in titles and "Morgan" in data["choose"][0]["label"]
    elif effect == "talentMenu":
        assert any("._picked" in a for a in screens)
    elif effect in ("gadgetQuestion", "fastQuestion"):
        assert ("Gadget" if effect == "gadgetQuestion" else "Fast Load") in body and labels
    elif effect == "deny":
        assert "refused" in body and "Morgan" in body
    elif effect.endswith("Box"):
        assert any("._save" in a or "._edit" in a for a in screens)
        aliases = dict(Accounting="会计", Law="法律", Listen="聆听", Persuade="说服", Charm="魅惑",
                       Stealth="潜行", Climb="攀爬", Navigate="领航")
        aliases.update({"Library Use": "图书馆使用", "Spot Hidden": "侦查", "Fast Talk": "话术", "Credit Rating": "信誉"})
        for line in data["fields"][0]["value"].splitlines():
            skill, amount = line.split(": ")
            name = aliases[skill] if g.lang == "zh" else skill
            if effect == "jobBox" and f"**{name}** 40" in body:
                continue  # Re-entering the same credit value leaves the budget intact.
            if effect in ("interestBox", "packageBox") and "❌ " + name in body:
                assert ("+5" in body if effect == "interestBox" else "package" in body or "经历" in body)
                continue
            total = int(amount) + dict(interestBox=20, archBox=20, packageBox=10).get(effect, 0)
            assert re.search(rf"{name} \d+ → {total}\b", body), (effect, name, total)
    else:
        raise AssertionError(effect)


def selected(g, before, panel):
    draft = [v for k, v in before.items() if k.startswith("hero/") and v.get("status") == "draft"
             and v.get("ownerUser") == str(g.uid("hero"))]
    if len(draft) == 1:
        return draft[0]
    return next(v for v in draft if v["name"] == "Morgan")


def attributes(g, panel, prior, live):
    key, label = panel.effect, panel.caption
    if key in ("selfApprove", "approve"):
        note, = live["creationNotes"]
        assert note["msg"] == ("arr_player_note" if key == "selfApprove" else "arr_keeper_note")
        assert note["params"]["values"]["dict"]["STR"] == 55
        return dict(charStr=55, charSiz=45, creationNotes=[note])
    if key == "core":
        core, = re.findall(r"STR|CON|DEX|INT|APP|EDU", label)
        archetype, = [a for a in ("adventurer", "hunter", "egghead", "beefcake") if a in label.lower()]
        return dict(coreCharacteristic=core, archetypeKey=archetype, corePending=int(bool(prior["charStr"])))
    if key.startswith("reroll"):
        values = {"INT": dict(charInt=85), "STR": dict(charStr=85), "INTSTR": dict(charInt=85, charStr=60),
                  "STRINT": dict(charInt=70, charStr=85), "CONSTR": dict(charCon=85, charStr=60),
                  "EDUSTR": dict(charEdu=85, charStr=60), "CON": dict(charCon=85),
                  "EDU": dict(charEdu=85)}[key[6:]]
        return dict(**values, corePending=0, charRolls=None)
    if key in ("job", "jobRefund"):
        name = label.removeprefix("Take ").removeprefix("选取").split(" and ")[0]
        name = {"会计师": "Accountant", "精神病院护工": "Asylum Attendant", "警方(原作向)-警探": "Police-Detective",
                "运动员": "Athlete", "Actor, Stage": "Actor, Stage and Radio"}.get(name, name)
        return dict(occupation=name, creationStep="choices")
    if key == "quickSave":
        return {"char" + k: int(v) for k, v in zip("Str Con Siz Dex App Int Pow Edu".split(),
                                                   g.r.QUICK[g.standard].split(), strict=True)}
    if key in ("ageChange", "apply", "ageSave", "ageSkip", "undo"):
        if key == "ageChange":
            return dict(age=25, charStr=60, charCon=55, charDex=70, charApp=50, charEdu=75,
                        ageBand={"rolls": {"edu": [[99, 3], [10, None]]}})
        if key == "undo":
            return dict(ageBand=None)
        band = live["ageBand"]
        assert band["age"] == prior["age"]
        if key == "ageSkip":
            assert band["state"] == "skipped"
            return dict(ageBand=band)
        split = key == "ageSave"
        assert band["state"] == "applied" and band["taken"] == ({"STR": 2, "CON": 2, "DEX": 1} if split else {})
        return dict(ageBand=band, charEdu=78, **(dict(charStr=58, charCon=53, charDex=69, charApp=45) if split else {}))
    if key in ("war", "drop", "police", "mythos"):
        which, cost = {"war": ("war", 6), "drop": (None, 0), "police": ("police", 1), "mythos": ("mythos", 12)}[key]
        if key == "mythos":
            assert live["experience"]["mythos"] == dict(value=12, believer=True, roll=None)
        elif which:
            assert live["experience"]["rolls"][which]["total"] == cost
        return dict(experiencePackage=which, experienceSan=cost, experience=live["experience"])
    if key == "changeCount":
        return dict(creationTalents=2)
    if key in ALLOCATIONS:
        result = {}
        if key not in ("saveClimb", "coastal"):
            result["quickSkills"] = 0
        if key in ("saveAccount", "saveCredit"):
            result["creationStep"] = "allocation"
        return result
    if key in PICKS or key in TALENTS:
        if key == "pair":
            return dict(creationStep="allocation")
        return dict(creationStep="choices") if key in ("refund", "dutchRefund") else {}
    return dict(age45=dict(age=45), arrangeSave=dict(charDex=50, charApp=70) if g.standard else dict(charCon=60, charDex=55),
                stat=dict(skillPointStat="DEX"), quickSwitch=dict(quickSkills=1),
                retain=dict(corePending=0), count=dict(creationTalents=1), double=dict(lowPulpHp=0),
                low=dict(lowPulpHp=1), toStd=dict(ruleset="coc7e"), toPulp=dict(ruleset="pulp")).get(key)


def check(g, panel, before, row, data):
    from cases import _coc_destinations as destinations
    effect = panel.effect
    if effect == "pointsForm":
        destinations.points(g, panel, before, row)
    if panel.action.endswith("._toggle_all"):
        destinations.toggle(panel, row)
    if panel.caption in ("Ask the Keeper to approve", "Withdraw request"):
        destinations.arrangement(g, panel, row)
    if effect in ("warning", "share", "rollWarning"):
        boxes.inert(row)
        return destinations.warning(panel, row)
    if effect in ("campaign", "clearCampaign") and "choose" in data:
        prior = selected(g, before, panel)
        name = "Lamp" if g.standard else "Masks"
        (cid,), = g.db.execute("SELECT campaign_id FROM campaign_records WHERE name=?", (name,))
        target = g.reader.ids.get("campaign", cid)
        clear = effect == "clearCampaign"
        assert prior["creationCampaign"] == (target if clear else None), prior["creationCampaign"]
        boxes.changes(before, row, prior["hero"], {"creationCampaign": None if clear else target})
        options = effects.controls(row)[0]["options"]
        assert [o["label"] for o in options if o.get("default")] == [data["choose"][0]["label"]]
        return
    if effect == "join":
        from cases._coc_lists import sheet
        campaign = g.reader.ids.get("campaign", g.cid)
        person = str(g.uid("hero"))
        hero = sheet(g, "Rita")
        assert not row["dice"] and prior_ready(before, hero)
        kinds = Counter(k for k, _, v in boxes.records(row) if k != "decision")
        assert kinds == Counter(membership=1, history=1), kinds
        member, = effects.facts(row, "membership")
        assert (member["campaign"], member["user"], member["status"], member["pendingHero"]) == (
            campaign, person, "requested", hero), member
        event, = effects.facts(row, "history")
        assert event["campaign"] == campaign and event["kind"] == "request"
        assert "Rita" in str(effects.messages(row))
        return
    if effect == "keepJob":
        boxes.inert(row)
        text = str(row["messages"])
        assert any(offers(row)) and panel.caption.removeprefix("Keep ").removeprefix("保留") in text
        assert any(s in text for s in ("Keeping", "保留", "Occupation set", "职业已设"))
        return
    if effect == "skillQuery":
        return nav(g, "skillQueryResult", row, data)
    if effect == "skillLookup":
        return nav(g, "skillQuery", row, data)
    if effect not in ("finish", "roll", "draftRoll") and not effect.startswith("reroll") and effect not in (
        *PICKS, *ALLOCATIONS, *TALENTS, "core", "job", "jobRefund", "selfApprove", "approve", "quickSave", "ageChange",
        "apply", "ageSave", "ageSkip", "undo", "war", "drop", "police", "mythos", "age45", "arrangeSave", "stat", "quickSwitch",
        "retain", "count", "changeCount", "double", "low", "toStd", "toPulp"):
        return nav(g, effect, row, data)
    prior = selected(g, before, panel)
    hero = prior["hero"]
    if effect == "draftRoll":
        roll, = effects.facts(row, "roll")
        assert roll["hero"] == hero and roll["subjectKey"] == "climb" and roll["natural"] == 11
        assert [k for k, _, _ in boxes.records(row) if k != "decision"] == ["roll"]
        return
    if effect == "roll":
        return boxes.check(g, row, before, hero, "reroll", "Morgan")
    if effect == "finish":
        live, copy = boxes.finish(g, row, before, hero)
        assert live["creationStep"] is None
        from cases import _coc_closing, _coc_creation
        fixture, = [n.removeprefix("creation.finish.") for n, p in _coc_creation.cases() if p == panel]
        _coc_closing.check(g, before, row, live, copy, fixture)
        copy_check(before, row, live, copy)
        for k, path, v in boxes.records(row):
            assert k in ("decision", "hero", "skill", "pick", "points", "tick", "talent", "weapon", "notice"), path
            if k not in ("decision", "hero"):
                assert v and v["hero"] in (copy["hero"], hero)
        return
    live, = [v for v in effects.facts(row, "hero") if "name" in v]
    values = attributes(g, panel, prior, live)
    if effect in ("job", "jobRefund"):
        from cases import _coc_closing
        values["occupationCard"] = _coc_closing.occupation(g, g.offered_card, values["occupation"], row)
    extra = []
    if effect in ALLOCATIONS:
        skill, amount, total = ALLOCATIONS[effect]
        p, = effects.facts(row, "points")
        v, = effects.facts(row, "skill")
        bucket = {"saveClimb": "archetype", "coastal": "package", "reconcile": "interest", "dodge": "interest"}.get(effect, "occupation")
        assert (p["skillKey"], p[bucket + "Points"], v["skillKey"], v["value"]) == (skill, amount, skill, total), (p, v)
        extra += ["points", "skill"]
    if effect in PICKS:
        assert sorted(v["skillKey"] for v in effects.facts(row, "pick")) == PICKS[effect]
        extra += ["pick"] * len(PICKS[effect])
    if effect in ("job", "jobRefund") and values["occupation"] == "Signal reader":
        extra.append("occupation")
    if effect in TALENTS:
        talents = effects.facts(row, "talent")
        assert all(t["source"] == "creation" for t in talents)
        assert {t["talentKey"]:t.get("note") for t in talents} == TALENTS[effect]
        extra += ["talent"] * len(TALENTS[effect])
    if effect in ("refund", "dutchRefund", "jobRefund", "quickSwitch", "drop", "police"):
        removed = {"refund": "fast_talk", "dutchRefund": "language_foreign__french", "drop": "survival__coastal",
                   "police": "charm"}.get(effect, "credit_rating")
        for kind in ("points", "skill"):
            path, = [path for k, path, v in boxes.records(row) if k == kind and v is None]
            assert before[path]["skillKey"] == removed
        extra += ["points", "skill"]
        if effect == "jobRefund":
            extra += ["pick", "pick"]
    if effect in ("dutch", "drop", "dutchRefund", "coastal"):
        extra += (["definition"] + ["translation"] * 2 + ["alias"] * 4) * (2 if effect == "dutchRefund" else 1)
    if effect == "mythos":
        extra.append("skill")
        v, = effects.facts(row, "skill")
        assert v["value"] == 12 and v["skillKey"] == "cthulhu_mythos"
    notices = int((effect in TALENTS or effect == "pair") and not g.standard
                  or effect == "approve" or effect == "accounting" and panel.variant == "pulp_zh")
    boxes.changes(before, row, hero, values, extra=extra, notices=notices,
                  dice=effect in ("apply", "ageSave", "war", "police", "random") or effect.startswith("reroll"))
    effects.messages(row)


def copy_check(before, row, live, archive):
    """Check the archived inventory against the draft as it stood before Finish."""
    hero = live["hero"]
    prior = before['hero/["' + hero + '"]']
    closing = {"status", "creationStep", "creationValidated", "creationNotes", "importedSheet", "quickSkills",
               "rev", "updatedAt", "hpCurrent", "mpCurrent", "sanCurrent", "luckStarting", "sanStarting"}
    assert {k for k in live if live[k] != prior[k]} <= closing
    assert live["luckStarting"] == prior["luck"]
    assert {k for k in archive if archive[k] != live[k]} <= {
        "hero", "name", "status", "statusBeforeArchive", "rev", "archivedAt", "createdAt"}
    copied = ("skill", "pick", "points", "talent", "weapon")

    def assets(snapshot, target):
        result = Counter()
        for path, fact in snapshot.items():
            kind = path.partition("/")[0]
            if kind in copied and fact and fact["hero"] == target:
                fields = tuple(sorted((k, v) for k, v in fact.items() if k not in ("hero", "weapon")))
                result[kind, fields] += 1
        return result

    assert assets(before, hero) == assets(row["facts"], archive["hero"])
    assert not assets(row["facts"], hero)
    ticks = [(v["hero"], v["skillKey"]) for v in effects.facts(row, "tick")]
    assert ticks == ([(hero, "spot_hidden")] if prior["name"] == "Rita" else [])


def prior_ready(before, hero):
    return before['hero/["' + hero + '"]']["status"] == "ready"
