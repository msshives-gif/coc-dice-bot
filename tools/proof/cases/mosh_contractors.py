"""Campaign contractors in the complete invented installation, including Death Saves."""
from cases._made import check_restore, private, read_card
from cases.mosh_downtime import confirmed
from cases.mosh_table import WARDEN, cast, enter, final_wound, install_death, person, scalar, take

OTHER = "975"
SECRET = "Thistledown"


def register(add):
    add("gm_read", gm_read)
    add("gm_restore", gm_restore)
    for case in (confidence, disclosure, payroll, equipment, replacement, boundaries, missing_payer, corrections, departure):
        add(case.__name__, case)


async def table(g, *, crew=False):
    install_death(g)
    n = await cast(g, mate=crew)
    if crew:
        await enter(g, name="Fern", who=OTHER)
        await g.cmd("warden invite", player=person(g, OTHER), who=WARDEN)
        await g.cmd("campaign join", sheet=str(n+2), who=OTHER)
    return n


async def hire(g, who="hero", **values):
    dice = values.pop("feed", [])
    preview = await g.cmd("contractor hire", name="Willow", beneficiary="Hazel", who=who, **values)
    assert not g.line["dice"]
    post = await g.restart(preview, "Confirm", who=who, feed=[*dice, 3, 4])
    return scalar(g, "SELECT max(character_id) FROM mosh_contractors"), post


async def gm_restore(g):
    await table(g)
    k, _ = await hire(g, occupation="Kite mender")
    cid = scalar(g, "SELECT campaign_id FROM mosh_contractors")
    await check_restore(g, cid, k, WARDEN, ("", "history"))
    await confirmed(g, "warden end", WARDEN)
    await check_restore(g, cid, k, WARDEN, ("", "history"))


async def gm_read(g):
    await table(g, crew=True)
    k, _ = await hire(g, occupation="Kite mender")
    cid = scalar(g, "SELECT campaign_id FROM mosh_contractors")
    await g.cmd("contractor motivation", who=WARDEN, card=k, text=SECRET)
    assistant = "976"
    await g.cmd("warden assistant", player=person(g, assistant), enabled=True, who=WARDEN)
    for archived in (False, True):
        if archived:
            await confirmed(g, "warden end", WARDEN)
        await g.cmd("sheet", sheet=k)
        assert SECRET not in private(g)
        for who in (WARDEN, assistant, OTHER):
            preview = None if archived else ("contractor rename", dict(card=k, name="Reed"))
            page = await read_card(g, "warden sheet", cid, k, "hero", who, "Willow",
                                   denied=who == OTHER, preview=preview)
            assert (SECRET in private(g)) == (who != OTHER)
            if who != OTHER:
                if not archived:
                    assert "/contractor" not in private(g)
                history = await g.restart(page, "Contractor history", who=who)
                assert "cannot be changed from here" in private(g) and history.has("View sheet")
                await g.press(history, "View sheet", who=who)
                assert SECRET in private(g)


async def player_views(g, k, n):
    # Compare what the reader sees, excluding transport addresses and receipt IDs.
    views = []

    def capture():
        views.extend((m.get("content"), m.get("embeds"), m.get("controls")) for m in g.line["messages"])

    for who in ("hero", "peer", OTHER):
        await g.cmd("contractor list", who=who)
        capture()
        await g.cmd("contractor list", card=k, who=who)
        capture()
        await g.cmd("rolls", who=who)
        capture()
    card = await g.cmd("sheet", sheet=k)
    capture()
    await g.press(card, "Contractor history")
    capture()
    await g.press(await g.cmd("sheet", sheet=n), "Contractors")
    capture()
    return views


async def confidence(g):
    """Private motive, one short payment and one use of the penalty, including a Warden ruling."""
    n = await table(g, crew=True)
    await confirmed(g, "credits change", amount=30, reason="Passage")
    k, _ = await hire(g, occupation="Kite mender")
    await g.cmd("contractor motivation", who=WARDEN, card=k, text=SECRET)
    await g.cmd("contractor control", card=k, player=str(g.uid("peer")))
    await g.cmd("contractor list", card=k, who=WARDEN)
    assert SECRET in str(g.line["messages"])
    for who in ("hero", "peer", OTHER):
        await g.cmd("contractor list", who=who)
        await g.cmd("contractor list", card=k, who=who)
        await g.cmd("sheet", sheet=k, who=who)
    await g.press(await g.cmd("sheet", sheet=n), "Contractors")
    await confirmed(g, "contractor pay", card=k, amount=3)
    assert scalar(g, "SELECT credits FROM mosh_accounts") == 27
    assert scalar(g, "SELECT owed FROM mosh_contractors")
    await g.cmd("warden waiting", who=WARDEN)
    await g.cmd("contractor check", card=k, subject="loyalty", who=OTHER)
    post = await g.cmd("contractor check", card=k, subject="loyalty", who="peer", feed=[3, 6])
    assert not scalar(g, "SELECT owed FROM mosh_contractors")
    assert "[−]" in str(g.line["messages"]) and len(g.line["dice"]) == 2
    await g.press(post, "Override Loyalty · Warden")
    await g.restart(post, "Override Loyalty · Warden", who=WARDEN)
    assert "failure" in str(g.line["messages"]).lower()
    first = scalar(g, "SELECT test_id FROM tests")
    await g.cmd("contractor check", card=k, subject="loyalty", feed=[7])
    assert len(g.line["dice"]) == 1 and "[−]" not in str(g.line["messages"])
    await confirmed(g, "contractor pay", card=k, amount=0)
    before = await player_views(g, k, n)
    hidden = await g.cmd("contractor check", card=k, subject="loyalty", secret=True, who=WARDEN, feed=[70, 80])
    assert not scalar(g, "SELECT owed FROM mosh_contractors")
    assert all(m.get("private") for m in g.line["messages"] if m["kind"] != "defer")
    assert not hidden.has("Override Loyalty · Warden")
    assert before == await player_views(g, k, n)
    await g.restart(hidden, "Reveal", who=WARDEN)
    assert "Used the owed" in str(g.line["messages"])
    await g.cmd("contractor list", card=k)
    assert "Save [−] owed" not in str(g.line["messages"])
    await g.press(await g.cmd("sheet", sheet=k), "Contractor history")
    assert "used the owed" in str(g.line["messages"])
    await g.cmd("contractor control", card=k, who="peer")
    await g.cmd("contractor check", card=k, who="peer", subject="combat")
    for i in range(2):
        await g.restart(await g.cmd("contractor damage", card=k, direct=True), "Confirm")
    assert "Hazel" in str(g.line["messages"])
    await g.press(await g.cmd("sheet", sheet=k), "Contractor history")
    for who in ("hero", "peer", OTHER):
        await g.cmd("rolls", who=who)
        await g.cmd("rolls", roll=first, who=who)
        assert "failure" in str(g.line["messages"]).lower()
        await g.cmd("contractor list", card=k, who=who)
    await g.cmd("contractor check", card=k, subject="instinct")


async def disclosure(g):
    await table(g, crew=True)
    preview = await g.cmd("contractor hire", name="Retry")
    assert not g.line["dice"] and "Kite mender" not in str(g.line["messages"])
    await g.press(preview, "Cancel")
    k, _ = await hire(g, feed=[14])
    assert "Kite mender" in str(g.line["messages"]) and len(g.line["dice"]) == 3
    await g.cmd("contractor motivation", card=k, roll=True, who=WARDEN, feed=[17])
    await g.cmd("contractor control", card=k, player=str(g.uid("peer")))
    for visible in (False, True):
        if visible:
            await g.cmd("contractor motivation", card=k, shown=True, who=WARDEN)
        for who in ("hero", "peer", OTHER, WARDEN):
            await g.cmd("contractor list", card=k, who=who)
            assert ("Wish 17" in str(g.line["messages"])) == (who == WARDEN or visible and who != OTHER)
        await g.cmd("sheet", sheet=k)
        assert ("Wish 17" in str(g.line["messages"])) == visible
    await g.cmd("contractor motivation", card=k, clear=True, who=WARDEN)
    await g.cmd("contractor check", card=k, subject="combat", feed=[11])
    await g.cmd("contractor check", card=k, subject="instinct", who="peer", advantage=True, feed=[31, 55])
    await confirmed(g, "contractor pay", card=k, amount=0)
    private = await g.cmd("contractor check", card=k, subject="loyalty", who=WARDEN, secret=True, feed=[7, 8])
    await g.press(private, "Reveal", who=WARDEN)
    public = next(m["post"] for m in g.line["messages"] if m.get("embeds"))
    number = scalar(g, "SELECT max(test_id) FROM tests")
    read = await g.cmd("rolls", **g.shown(number), who=WARDEN)
    await g.restart(read, "Override Loyalty · Warden", who=WARDEN)
    corrected = {m["post"]: m for m in g.line["messages"] if m.get("embeds")}
    assert public in corrected and any(m["private"] for m in corrected.values())
    assert all("Failure" in str(m["embeds"]) for m in corrected.values())
    await g.cmd("contractor control", card=k)
    await g.cmd("contractor check", card=k, subject="combat", who="peer")
    await confirmed(g, "contractor dismiss", card=k)
    await g.cmd("contractor list", card=k, who=WARDEN)


async def payroll(g):
    await table(g)
    k, post = await hire(g, occupation="Pond keeper")
    await g.press(post, "Pay first month")
    assert "Not paid" in str(g.line["messages"])
    await confirmed(g, "credits change", amount=70, reason="Charter")
    await g.restart(post, "Pay first month")
    await g.press(post, "Pay first month")
    quote = await g.cmd("contractor pay", card=k, months=2)
    await g.press(quote, "Pay · 22 cr")
    quote = await g.cmd("contractor pay", card=k, hazard=True, feed=[2])
    await g.cmd("warden waiting", who=WARDEN)
    await g.restart(quote, "Pay · 22 cr")
    await g.press(quote, "Not paid")
    assert scalar(g, "SELECT credits FROM mosh_accounts") == 15
    quote = await g.cmd("contractor pay", card=k, hazard=True, months=3)
    await g.press(quote, "Pay · 33 cr")
    await g.restart(quote, "Not paid")
    await g.cmd("contractor check", card=k, subject="loyalty", advantage=True, feed=[4])
    await confirmed(g, "contractor loyalty", card=k, reason="job")
    preview = await g.cmd("contractor loyalty", card=k, reason="extreme", pool="1d6", who=WARDEN)
    await g.press(preview, "Confirm", who=WARDEN, feed=[4])
    await g.cmd("contractor pay", card=k, covered=True, who=WARDEN)
    await g.press(await g.cmd("sheet", sheet=scalar(g, "SELECT hirer FROM mosh_contractors")), "Credit history")
    assert "Contractor" in str(g.line["messages"])


async def equipment(g):
    n = await table(g)
    await take(g, 3)
    k, _ = await hire(g, WARDEN, occupation="Gong keeper", salary=18, wounds=2, combat=61, instinct=64)
    wid = scalar(g, "SELECT weapon_id FROM mosh_weapons")
    await g.cmd("attack", sheet=n, weapon=wid, distance="Lap", feed=[9])
    assert "/contractor damage" in str(g.line["messages"])
    await g.cmd("horror new", who=WARDEN, name="Kettle", instinct=73, combat=82, wounds=3)
    foe = scalar(g, "SELECT character_id FROM mosh_horrors")
    await g.cmd("horror weapon", card=foe, name="Clang", damage="4", who=WARDEN)
    clang = scalar(g, "SELECT attack_id FROM mosh_attacks")
    await g.cmd("horror attack", card=foe, attack=clang, who=WARDEN, feed=[12])
    assert "/contractor damage" in str(g.line["messages"])
    await g.cmd("contractor pay", card=k, covered=True, who=WARDEN)
    await g.cmd("contractor control", card=k, player=str(g.uid("hero")), who=WARDEN)
    preview = await g.cmd("contractor gear", card=k, loadout="Rain Caller", who=WARDEN)
    await g.press(preview, "Confirm", feed=[2], who=WARDEN)
    assert "Check the weave" in str(g.line["messages"])
    await g.cmd("contractor list", card=k)
    assert "Check the weave" in str(g.line["messages"])
    await g.cmd("contractor gear", card=k, ap=5, dr=2, armour="Bark", who=WARDEN)
    await g.cmd("contractor weapon", card=k, profile="Mint sprayer", who=WARDEN)
    weapon = scalar(g, "SELECT max(attack_id) FROM mosh_contractor_attacks")
    await g.cmd("contractor attack", card=k, attack=weapon, distance="Hill", damage_plus=True, damage_minus=True, feed=[21, 2])
    assert "1d4" in str(g.line["messages"]) and "cancelled" in str(g.line["messages"])
    assert len(g.line["dice"]) == 2
    await g.cmd("contractor weapon", card=k, profile="Dawn gong", attack=weapon, who=WARDEN)
    await g.cmd("contractor attack", card=k, attack=weapon, distance="Pond", feed=[21, 32, 4])
    assert "d100 [−]" in str(g.line["messages"]) and len(g.line["dice"]) == 3
    await g.cmd("contractor attack", card=k, attack=weapon, distance="Pond", advantage=True, feed=[21, 4])
    assert "cancelled" in str(g.line["messages"]) and len(g.line["dice"]) == 2
    await confirmed(g, "contractor damage", card=k, amount=6)
    assert not scalar(g, "SELECT wounds FROM mosh_contractors")
    await confirmed(g, "contractor damage", card=k, amount=50)
    assert scalar(g, "SELECT wounds FROM mosh_contractors") == 1
    await confirmed(g, "contractor adjust", WARDEN, card=k, field="loyalty", amount=89)
    await g.cmd("contractor adjust", who=WARDEN, card=k, field="loyalty", amount=1)
    await confirmed(g, "contractor damage", card=k, direct=True)
    assert "Hazel" in str(g.line["messages"])


async def replacement(g):
    n = await table(g)
    k, _ = await hire(g, occupation="Reed weaver")
    held = await g.press(await final_wound(g, n), "Death Save", feed=[3])
    await g.press(held, "Check vitals · one turn")
    assert "Willow" in str(g.line["messages"])
    quote = await g.cmd("contractor pay", card=k)
    await g.cmd("campaign leave")
    await confirmed(g, "warden end", WARDEN)
    await g.press(quote, "Pay · 5 cr")
    assert "campaign ended" in str(g.line["messages"])
    await g.cmd("sheet", sheet=k)
    for who in ("hero", WARDEN):
        await g.cmd("contractor list", who=who)
        assert "Willow" in str(g.line["messages"])
        page = await g.cmd("contractor list", card=k, who=who)
        await g.press(page, "Contractor history", who=who)
        assert "Campaign ended" in str(g.line["messages"]) and "Open quote" not in str(g.line["messages"])


async def boundaries(g):
    await table(g)
    k, _ = await hire(g, occupation="Cloud painter")
    for command, values in (
            ("test", dict(subject="Lilt")), ("panic", {}), ("rest", {}),
            ("attack", dict(weapon=1, distance="Pond")), ("damage", dict(kind="mist", direct=True)),
            ("recover", {}), ("treat", dict(treatment="Tea")), ("dose", dict(drug="Tea")),
            ("hazard", dict(hazard="Rain")), ("downtime status", {}), ("credits change", dict(amount=3, reason="Gift"))):
        await g.cmd(command, sheet=k, **values)
        assert "/contractor" in str(g.line["messages"]), command
    await g.cmd("sheet", sheet=k, name="Twin")
    assert (await g.cmd("sheet", sheet=k)).get("Delete")[2].disabled


async def missing_payer(g):
    n = await table(g)
    k, _ = await hire(g, occupation="Kite mender")
    quote = await g.cmd("contractor pay", card=k)
    await confirmed(g, "campaign leave")
    await g.press(quote, "Pay · 7 cr")
    assert "left this campaign" in str(g.line["messages"])
    page = await g.cmd("sheet", sheet=n)
    await g.press(await g.press(page, "Delete"), "Confirm")
    assert scalar(g, "SELECT hirer FROM mosh_contractors") is None
    await g.press(quote, "Pay · 7 cr", who=WARDEN)
    await g.cmd("contractor pay", card=k, who=WARDEN)
    assert scalar(g, "SELECT stage FROM mosh_wages WHERE closed_by IS NULL") == "quote"
    await g.cmd("contractor list", card=k, who=WARDEN)
    assert "sheet deleted" in str(g.line["messages"])
    await g.press(quote, "Not paid", who=WARDEN)
    await g.cmd("contractor pay", card=k, who=WARDEN, covered=True)


async def corrections(g):
    await table(g, crew=True)
    k, _ = await hire(g, occupation="Kite mender")
    await g.cmd("contractor control", card=k, player=str(g.uid("peer")))
    await confirmed(g, "contractor rename", "peer", card=k, name="Wren")
    await confirmed(g, "contractor rename", WARDEN, card=k, name="Wren", occupation="Reed weaver")
    await confirmed(g, "contractor adjust", WARDEN, card=k, field="loyalty", amount=25)
    for face in (100, 22):
        post = await g.cmd("contractor check", card=k, subject="loyalty", feed=[face])
        assert "Critical" in str(g.line["messages"])
        await g.press(post, "Override Loyalty · Warden", who=WARDEN)
        for _ in range(2):
            assert "Failure" in str(g.line["messages"]) and "Critical" not in str(g.line["messages"])
            await g.cmd("rolls", roll=scalar(g, "SELECT max(test_id) FROM tests"))
    await confirmed(g, "contractor pay", card=k, amount=0)
    await confirmed(g, "contractor pay", card=k, amount=0)
    assert "does not stack" in str(g.line["messages"])
    hidden = await g.cmd("contractor check", card=k, subject="loyalty", who=WARDEN, secret=True, feed=[70, 80])
    await g.restart(hidden, "Clear owed reminder", who=WARDEN)
    await g.cmd("contractor list", card=k)
    assert "Save [−] owed" not in str(g.line["messages"])
    await confirmed(g, "contractor adjust", WARDEN, card=k, field="loyalty", amount=63)
    await g.cmd("contractor loyalty", card=k, who=WARDEN, reason="extreme", pool="1d6")
    assert "exceeds 99" in str(g.line["messages"]) and not g.line["dice"]


async def departure(g):
    """The maker retains a sheet, but only current members can act in the campaign."""
    await table(g, crew=True)
    k, _ = await hire(g, occupation="Kite mender")
    cid = scalar(g, "SELECT campaign_id FROM mosh_contractors")
    await g.cmd("contractor control", card=k, player=str(g.uid("peer")))
    quote = await g.cmd("contractor pay", card=k, hazard=True, months=2)
    for who in ("peer", OTHER):
        await g.cmd("contractor list", card=k, who=who)
        text = str(g.line["messages"])
        assert "/contractor pay" not in text and "/contractor dismiss" not in text
        assert ("/contractor control" in text) == (who == "peer")
    await confirmed(g, "campaign leave")
    page = await g.cmd("sheet", sheet=k)
    text = str(g.line["messages"])
    assert "left this campaign" in text and "/contractor" not in text
    assert page.get("Delete")[2].disabled
    await g.press(page, "Contractor history")
    assert "/contractor" not in str(g.line["messages"])
    await g.press(quote, "Pay · 14 cr")
    assert "left this campaign" in str(g.line["messages"])
    await g.cmd("contractor control", card=k, who=WARDEN)
    assert scalar(g, "SELECT controller FROM mosh_contractors") == str(g.uid(WARDEN))
    assert "/contractor control" in str(g.line["messages"])
    card = await g.cmd("contractor list", card=k, who=WARDEN)
    assert card.get("Pay · 14 cr")[2].disabled and not card.get("Not paid")[2].disabled
    await g.press(card, "Not paid", who=WARDEN)
    await confirmed(g, "contractor dismiss", WARDEN, card=k)
    await g.cmd("contractor pay", card=k, who=WARDEN)
    assert "dismissed" in str(g.line["messages"])
    await confirmed(g, "warden end", WARDEN)
    await g.cmd("campaign create", name="Cloud Harbor", who=WARDEN)
    for who in ("hero", WARDEN):
        await g.cmd("contractor control", card=k, who=who)
        assert f"/contractor list campaign:{cid}" in str(g.line["messages"])
        await g.cmd("contractor list", campaign=cid, who=who)
        assert "Willow" in str(g.line["messages"])
        await g.cmd("contractor list", card=k, who=who)
        assert "/contractor pay" not in str(g.line["messages"])
