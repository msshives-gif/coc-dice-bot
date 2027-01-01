"""Subject and quantity checks against the fixture, published choice and typed inputs."""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Subject:
    hero: str
    hp: int
    name: str
    party: frozenset
    choice: str
    campaign: str


def bind(g, caption, action, effect):
    """Resolve names before dispatch. The standard and Pulp casts have different IDs.

    The fixture's default patient is Bob or Ada, including follow-ups where
    the original menu named the patient and the new button omits their name.
    """
    choice = next((c["label"] for c in action.get("choose", ())), "")
    seat = "hero"
    for player, name in g.name.items():
        if re.search(rf"\b{re.escape(name)}\b", choice or caption):
            seat = player
            break
    if "event:psy_fumble" in effect:  # Fin's second treatment
        seat = "peer"
    if "event:psy_treat" in effect or "event:pulp_heal" in effect and choice:
        assert g.name[seat] in choice
    if "armour:" in effect and not " / " in caption:
        seat = "peer"  # attacker's damage, not the Keeper who priced the armour
    iid = g.iid[seat]
    hp, = g.db.execute("SELECT hp_current FROM investigators WHERE investigator_id=?", (iid,)).fetchone()
    handle = g.reader.ids.get
    campaign = None
    if "event:wound_recovery_post" in effect or effect.startswith(("round:", "fall:")):
        campaign = handle("campaign", g.r.CampaignService(g.db).campaign_for_channel(g.ch).id)
    return Subject(handle("hero", iid), hp, g.name[seat],
                   frozenset(handle("hero", i) for i in g.iid.values()), choice, campaign)


def numbers(value):
    return [int(x) for x in value.split("+")]


def delta(events, field, subject, expected):
    """Check the entire sequence, including an unexpected extra target."""
    changes = [(e["hero"], int(e["newValue"]) - int(e["oldValue"])) for e in events
               if e["field"] == field and str(e["oldValue"]).isdecimal() and str(e["newValue"]).isdecimal()
               and not e.get("revertedByEvent") and not e.get("revertsEvent")]
    assert changes == [(subject.hero, n) for n in expected], (field, subject, expected, changes)


def applied(damage, subject, divisor=None):
    assert len(damage) == 1, ("expected one damage post", subject, damage)
    post, = damage
    recipients = list(post["detail"]["applied_hits"].values())
    assert recipients and all(pair[:2] == [subject.hero, subject.name] for pair in recipients), recipients
    if divisor:
        assert all(pair[-1] == divisor for pair in recipients), recipients


def ring(caption, divisor, subject, questions, events, damage):
    amount = int(re.search(r"\d+", caption)[0])
    assert amount == 23 // divisor, caption
    assert any(q["kind"] == "damage.ring" and q["status"] == "answered" and q["hero"] == subject.hero
               and q["answer"] == f"({subject.hero}, None, {divisor})" for q in questions)
    if damage:
        applied(damage, subject, divisor)
        delta(events, "hp", subject, [-min(subject.hp, amount)])
    else:
        pending(questions, subject, [amount])


def pending(questions, subject, amounts):
    q, = [q for q in questions if q["kind"] == "damage.resist" and q["status"] == "open"]
    assert q["hero"] == subject.hero and q["snapshot"]["data"]["amounts"] == amounts, (subject, amounts, q)


def payment(rows, subject, amount, party):
    payments = [p for p in rows if p.get("hero")]
    targets = subject.party if party else {subject.hero}
    assert len(payments) == len(targets) and {p["hero"] for p in payments} == targets
    for p in payments:
        detail = p["detail"]
        assert detail["investigator_id"] == p["hero"]
        assert detail["luck_after"] - detail["luck_before"] == amount, (amount, p)


def fact(value, rows, subject, questions, effect, uid, events):
    assert rows, value
    if value == "roll":
        assert all(r["hero"] == subject.hero and r["user"] == uid and r["effective"] == 11 for r in rows), rows
    elif value == "hero":
        assert {r["hero"] for r in rows if "hero" in r} == {subject.hero}
    elif value == "defence":
        assert rows[0]["chosenBy"] == uid and rows[0]["defence"] == effect.split()[0].partition(":")[2]
    elif value == "damage":  # reversing the sides creates no actual damage roll
        assert rows[0]["user"] == uid and rows[0]["detail"] == {"swapped": True}
    elif value in ("injury", "battered"):
        assert any(e["event"] == rows[0]["hpEvent"] and e["hero"] == subject.hero and e["field"] == "hp"
                   for e in events)
    elif value in ("runEnd", "verdict"):
        assert rows[0]["actorUser"] == uid
        assert any(q["hero"] == subject.hero and q["status"] == "answered" for q in questions)
        if value == "verdict":
            assert rows[0]["hit"] == int("dodged" in effect or "_hit" in effect)
        else:
            assert rows[0]["reason"] == "fight"
    elif value == "influence":
        assert rows[0]["actorUser"] == uid
        assert rows[0]["part"] == ("lift" if "roll:STR" in effect else "intimidate")
    else:
        raise ValueError(value)


def quantity(kind, value, row, effect, caption, subject, hero, events, questions):
    from cases._coc_effects import facts

    if kind in ("mp", "loss", "hp", "san", "pow", "cthulhu_mythos"):
        field = "san" if kind == "loss" else kind
        if value == "ring":
            return  # checked against the radius and HP by ring()
        if value.startswith("hit"):
            # The first selected hit exhausts Bob's five remaining HP.
            amount = int(re.findall(r"\d+", subject.choice)[-1]) if value == "hit" else int(value[3:])
            expected = [-min(subject.hp, amount)]
        elif "event:revert" in effect:
            changed, = [h for h in facts(row, "hero") if "hpCurrent" in h]
            assert changed["hero"] == subject.hero and changed["hpCurrent"] == subject.hp + int(value)
            return
        else:
            expected = [int(n) * (-1 if kind in ("loss", "mp") else 1) for n in value.split(",")]
        delta(events, field, subject, expected)
    elif kind == "unchanged":
        delta(events, value, subject, [])
    elif kind == "sheet_hp":
        assert any(h.get("hero") == subject.hero and h.get("hpCurrent") == int(value)
                   for h in facts(row, "hero"))
    elif kind == "payment":
        payment(facts(row, "payment"), subject, int(value), "party" in effect)
    elif kind == "party":
        assert "payment:" in effect
    elif kind == "heal":
        assert facts(row, "payment")[0]["detail"]["heal_amount"] == int(value)
    elif kind == "weapon":
        weapon, = facts(row, "weapon")
        assert weapon["hero"] == hero and re.search(value, weapon["name"])
    elif kind == "damage":
        post, = facts(row, "damage")
        assert post["hero"] == hero and [h["total"] for h in post["detail"]["hits"]] == numbers(value)
        if "fact:roll" in effect:
            assert post["detail"]["same_target"] == (caption == "One target")
    elif kind == "pending":
        pending(questions, subject, numbers(value))
    elif kind == "applied":
        applied(facts(row, "damage"), subject)
    elif kind == "zero":
        zero, = facts(row, "zero")
        assert zero["hero"] == subject.hero
        assert [a[0] for a in zero["answers"]] == numbers(value)
        assert bool(zero["undone"]) == ("answer:undo" in effect)
        if not zero["undone"]:
            assert zero["answers"][0][1] == ("answer:kill" in effect)
    elif kind == "soak":
        soak, = facts(row, "soak")
        assert soak["hero"] == subject.hero and soak["amount"] == int(value)
    else:
        raise ValueError((kind, value))
