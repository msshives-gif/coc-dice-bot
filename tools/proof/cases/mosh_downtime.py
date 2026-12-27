"""Money and advancement on the invented table."""
from cases.mosh_table import WARDEN, cast, enter, number, scalar


def register(add):
    for case in (accounts, study, shore, setbacks, contract, casualties, treatment, close, skilled, debt_limits):
        add(case.__name__, case)


async def confirmed(g, cmd, who="hero", **values):
    return await g.press(await g.cmd(cmd, who=who, **values), "Confirm", who=who)


async def accounts(g):
    """All or none for a cast charge. Only a seated owner can count survival."""
    n = await cast(g, mate=True)
    await g.cmd("credits change", sheet=n, who="peer", amount=40, reason="Missing")
    await confirmed(g, "warden pay", WARDEN, amount=25, reason="Survey")
    await confirmed(g, "warden pay", WARDEN, sheet=n, amount=-10, reason="Fuel")
    await g.cmd("warden pay", who=WARDEN, amount=-16, reason="Repairs")
    assert "Nothing charged" in str(g.line["messages"])
    assert list(map(tuple, g.db.execute("SELECT credits FROM mosh_accounts ORDER BY character_id"))) == [(15,), (25,)]
    await confirmed(g, "credits change", amount=-8, reason="Private provisions")
    await g.press(await g.cmd("sheet", sheet=n), "Credit history")
    assert "Private provisions" in str(g.line["messages"])
    await confirmed(g, "credits debtors", amount=3)
    assert any(not m.get("private") and "Debtors" in str(m) for m in g.line["messages"])
    await confirmed(g, "warden adjust", WARDEN, field="debtors", sheet=n, amount=-1)
    assert tuple(g.db.execute("SELECT minimum,stress FROM mosh_sheets ORDER BY character_id").fetchone()) == (4, 5)
    await g.cmd("warden sheet", who=WARDEN, sheet=n)
    assert "Debtors 2" in str(g.line["messages"]) and "Private provisions" not in str(g.line["messages"])
    post = await confirmed(g, "warden session", WARDEN)
    await g.press(post, "+1 High Score", who=WARDEN)
    await g.restart(post, "+1 High Score")
    await g.press(post, "+1 High Score")
    await g.cmd("downtime survived")
    assert list(map(tuple, g.db.execute("SELECT survived FROM mosh_accounts ORDER BY character_id"))) == [(1,), (0,)]
    await confirmed(g, "warden adjust", WARDEN, field="High Score", amount=2, sheet=n)
    copy = await g.cmd("sheet", sheet=n, name="Acorn")
    await g.press(copy, "Credit history")
    assert "7 cr carried" in str(g.line["messages"])
    assert scalar(g, "SELECT survived FROM mosh_accounts ORDER BY character_id DESC") == 3


async def study(g):
    """A course survives a restart and two competing confirmations."""
    await enter(g)
    n = number(g)
    await g.cmd("downtime train", skill="cloud_pleating")
    assert "Nothing charged" in str(g.line["messages"])
    await confirmed(g, "credits change", amount=50, reason="Field work")
    await g.cmd("downtime train", skill="tea_dowsing")
    assert "Cloud Pleating" in str(g.line["messages"])
    await confirmed(g, "downtime train", skill="cloud_pleating", full_time=True)
    await g.cmd("sheet", sheet=n)
    assert "2 years" in str(g.line["messages"])
    preview = await g.cmd("downtime complete", skill="cloud_pleating")
    second = await g.cmd("downtime complete", skill="cloud_pleating")
    await g.press(preview, "Confirm", who="peer")
    assert not scalar(g, "SELECT count(*) FROM mosh_skills")
    await g.restart(preview, "Confirm")
    await g.restart(second, "Confirm")
    await g.cmd("downtime complete", skill="cloud_pleating")
    assert list(map(tuple, g.db.execute("SELECT code FROM mosh_skills"))) == [("cloud_pleating",)]
    await confirmed(g, "downtime train", skill="tea_dowsing")
    await confirmed(g, "downtime complete", skill="tea_dowsing")
    assert scalar(g, "SELECT credits FROM mosh_accounts") == 11


async def shore(g):
    """Keep the price, Save and conversion independent. Split once across two Saves."""
    await enter(g, stress="6")
    quote = await g.cmd("downtime shore", port="Ferry", advantage=True, feed=[1, 2, 3, 4])
    await g.press(quote, "Confirm · pay 6 cr")
    assert "Nothing charged" in str(g.line["messages"])
    await confirmed(g, "credits change", amount=100, reason="Wages")
    paid = await g.restart(quote, "Confirm · pay 6 cr")
    await g.press(quote, "Confirm · pay 6 cr")
    await g.press(paid, "Roll Glee", who="peer")
    post = await g.restart(paid, "Roll Glee [−]", feed=[12, 15])
    await g.press(paid, "Roll Glee")
    choice = await g.restart(post, "Convert", feed=[1, 1, 2, 3])
    await g.press(choice, "All current Stress · 5", who="peer")
    await g.restart(choice, "Above minimum · 4")
    await g.cmd("downtime allocate", save="Glint")
    await confirmed(g, "downtime allocate", save="Hush", amount=1)
    await confirmed(g, "downtime allocate", save="Glee")
    await g.cmd("downtime allocate", save="Hush")
    assert scalar(g, "SELECT credits FROM mosh_accounts") == 94
    assert scalar(g, "SELECT stress FROM mosh_sheets") == 2
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='glee'") == 39
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='hush'") == 30


async def stay(g, face):
    quote = await g.cmd("downtime shore", port="Docks", feed=[2])
    await g.press(quote, "Confirm · pay 6 cr")
    return await g.press(await g.cmd("downtime status"), "Roll Glee", feed=[face])


async def setbacks(g):
    """Ordinary failure resets before charging. Critical failure leaves Stress and calls Panic."""
    await enter(g, stress="6")
    await confirmed(g, "credits change", amount=40, reason="Salvage")
    await stay(g, 11)
    await confirmed(g, "downtime allocate", save="Hush")
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='hush'") == 33
    await stay(g, 73)
    assert scalar(g, "SELECT stress FROM mosh_sheets") == 3
    post = await stay(g, 55)
    assert scalar(g, "SELECT stress FROM mosh_sheets") == 4
    await g.press(post, "Panic required", feed=[6])
    await g.press(await g.cmd("downtime shore", port="Reef", feed=[2]), "Cancel quote")
    assert scalar(g, "SELECT credits FROM mosh_accounts") == 22
    quote = await g.cmd("downtime shore", port="Reef", feed=[2])
    post = await g.press(quote, "Confirm · pay 8 cr")
    choice = await g.press(post, "Roll Glee", feed=[15])
    await g.press(choice, "Above minimum · 2")
    await confirmed(g, "downtime allocate", save="Glee")
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='glee'") == 38


async def service(g, face):
    n = number(g)
    await confirmed(g, "downtime train", skill="kite_bells")
    post = await confirmed(g, "warden complete", WARDEN, sheet=n, skill="kite_bells")
    await g.restart(post, "Roll Lilt [+]", feed=[face, face])


async def contract(g):
    """Service grants the response, keeps the original class and offers the exceptional skill."""
    n = await cast(g, career="Lantern Tender", mate=True)
    await service(g, 11)
    await g.cmd("downtime service", skill="tea_dowsing", lower="Lilt")
    await g.cmd("downtime service", skill="tea_dowsing", lower="Glint")
    assert "Cloud Pleating" in str(g.line["messages"])
    await confirmed(g, "warden adjust", WARDEN, sheet=n, field="Glint", amount=-36)
    await g.cmd("downtime service", skill="frost_painting", lower="Glint")
    assert "Glint cannot lose" in str(g.line["messages"])
    await confirmed(g, "warden adjust", WARDEN, sheet=n, field="Glint", amount=36)
    await confirmed(g, "downtime service", skill="frost_painting", lower="Glint")
    await g.cmd("downtime service", skill="frost_painting", lower="Glint")
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='lilt'") == 46
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='glint'") == 34
    assert scalar(g, "SELECT count(*) FROM mosh_skills") == 3
    await g.cmd("warden sheet", sheet=n, who=WARDEN)
    assert "Additional response" in str(g.line["messages"])
    await g.cmd("panic", feed=[1])
    assert scalar(g, "SELECT count(*) FROM mosh_offers") == 1


async def casualties(g):
    """A failed tour grants fewer choices. Death closes the course without grants."""
    n = await cast(g, career="Wind Dancer")
    await service(g, 73)
    await confirmed(g, "downtime service", skill="moth_song")
    assert scalar(g, "SELECT count(*) FROM mosh_skills") == 3
    await enter(g, name="Birch", stress="6")
    await confirmed(g, "downtime train", skill="kite_bells", sheet=n+1)
    post = await confirmed(g, "downtime complete", skill="kite_bells", sheet=n+1)
    await g.press(post, "Roll Lilt", feed=[99])
    assert "Warden rules" in str(g.line["messages"]) and "Choose loss" not in str(g.line["messages"])
    await g.cmd("sheet", sheet=n+1)
    assert "Killed in service" in str(g.line["messages"])
    assert scalar(g, "SELECT count(*) FROM mosh_skills") == 3
    await enter(g, name="Ash", career="Rain Caller")
    await confirmed(g, "downtime train", skill="kite_bells", sheet=n+2)
    post = await confirmed(g, "downtime complete", skill="kite_bells", sheet=n+2)
    await g.press(post, "Roll Lilt", feed=[12])
    await confirmed(g, "downtime service", sheet=n+2, skill="moth_song", extra="kelp_ropes", lower="Glint")
    assert scalar(g, f"SELECT count(*) FROM mosh_skills WHERE character_id={n+2}") == 4


async def debt_limits(g):
    await enter(g)
    n = number(g)
    await confirmed(g, "credits debtors", amount=2)
    await g.cmd("credits debtors", amount=4)
    assert "Stress cap" in str(g.line["messages"])
    edit = await g.press(await g.cmd("sheet", sheet=n), "Edit")
    await g.fill(await g.press(edit, "Stress"), "5", "1")
    assert "/credits debtors" in str(g.line["messages"]) and "/warden" not in str(g.line["messages"])
    await confirmed(g, "credits debtors", amount=-1)
    assert scalar(g, "SELECT minimum FROM mosh_sheets") == 3
    offer = await g.cmd("treat", treatment="dew", target="minimum")
    await confirmed(g, "credits debtors", amount=1)
    await g.press(offer, "Apply care")
    assert "offer /treat again" in str(g.line["messages"])
    await confirmed(g, "credits debtors", amount=1)
    await g.press(await g.cmd("treat", treatment="dew", target="minimum"), "Apply care")
    await g.press(await g.cmd("treat", treatment="dew", target="minimum"), "Treat whole minimum · 1")
    await g.cmd("sheet", sheet=n, name="Acorn")
    assert scalar(g, f"SELECT absorbed FROM mosh_debt_relief WHERE character_id={n+1}") == 2
    await confirmed(g, "credits debtors", sheet=n+1, amount=-3)
    assert list(map(tuple, g.db.execute("SELECT minimum FROM mosh_sheets ORDER BY character_id"))) == [(1,), (0,)]


async def treatment(g):
    """Care quotes both floors. Editing and signed changes protect the reversible part."""
    n = await cast(g)
    await confirmed(g, "warden adjust", WARDEN, sheet=n, field="minimum", amount=-1)
    await confirmed(g, "credits debtors", amount=2)
    await g.cmd("warden adjust", who=WARDEN, sheet=n, field="minimum", amount=-2)
    assert "whole:True" in str(g.line["messages"])
    edit = await g.press(await g.cmd("sheet", sheet=n), "Edit")
    await g.fill(await g.press(edit, "Stress"), "4", "1")
    assert "whole:True" in str(g.line["messages"])
    offer = await g.cmd("treat", treatment="dew", target="minimum")
    await g.restart(offer, "Keep debt part · 2", who=WARDEN)
    assert scalar(g, "SELECT minimum FROM mosh_sheets") == 2
    await g.press(offer, "Treat whole minimum · 1")
    assert "already" not in str(g.line["messages"]).lower()
    await confirmed(g, "warden adjust", WARDEN, sheet=n, field="minimum", amount=1)
    offer = await g.cmd("treat", treatment="dew", target="minimum", subject="Glee", feed=[12])
    await g.press(offer, "Treat whole minimum · 1")
    assert scalar(g, "SELECT minimum FROM mosh_sheets") == 1
    await confirmed(g, "warden adjust", WARDEN, sheet=n, field="minimum", amount=-1, whole=True)
    await confirmed(g, "warden adjust", WARDEN, sheet=n, field="minimum", amount=1)
    await confirmed(g, "credits debtors", amount=-2)
    assert scalar(g, "SELECT minimum FROM mosh_sheets") == 1


async def close(g):
    """Withdraw a paid course or paid stay once. No implicit refund or skill."""
    n = await cast(g)
    await confirmed(g, "credits change", amount=30, reason="Wages")
    await confirmed(g, "downtime train", skill="cloud_pleating")
    await confirmed(g, "warden close", WARDEN, sheet=n, skill="cloud_pleating")
    await g.cmd("downtime complete", skill="cloud_pleating")
    quote = await g.cmd("downtime shore", port="Docks", feed=[2])
    paid = await g.press(quote, "Confirm · pay 6 cr")
    post = await g.cmd("warden close", sheet=n, who=WARDEN)
    await g.restart(post, "Confirm", who=WARDEN)
    assert "/warden pay" in str(g.line["messages"])
    await g.press(paid, "Roll Glee")
    assert scalar(g, "SELECT credits FROM mosh_accounts") == 12
    assert not scalar(g, "SELECT count(*) FROM mosh_projects")
    assert not scalar(g, "SELECT count(*) FROM mosh_skills")
    assert scalar(g, "SELECT count(*) FROM events WHERE kind='close'") == 2


async def skilled(g):
    """An agreed learned skill changes each linked result. The minimum alone can convert."""
    await cast(g, stress="2")
    await confirmed(g, "credits change", amount=40, reason="Wages")
    await confirmed(g, "downtime train", skill="cloud_pleating")
    await confirmed(g, "downtime complete", skill="cloud_pleating")
    await confirmed(g, "downtime train", skill="kite_bells")
    await confirmed(g, "downtime complete", skill="kite_bells")
    await g.autocomplete("downtime status", "skill", "Cloud")
    await g.cmd("downtime status", skill="moth_song")
    assert "learned skill" in str(g.line["messages"])
    check = await g.cmd("downtime status", skill="Cloud Pleating")
    await g.restart(check, "Roll Lilt · Cloud Pleating", feed=[44])
    await confirmed(g, "downtime service", skill="tea_dowsing", lower="Glint")
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='lilt'") == 46
    quote = await g.cmd("downtime shore", port="Reef", feed=[2])
    await g.press(quote, "Confirm · pay 8 cr")
    check = await g.cmd("downtime status", skill="cloud_pleating")
    choice = await g.press(check, "Roll Glee [+] · Cloud Pleating", feed=[40, 72])
    await g.restart(choice, "All current Stress · 2", who=WARDEN)
    await g.press(choice, "Above minimum · 0")
    await confirmed(g, "downtime allocate", save="glee")
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='glee'") == 38
    quote = await g.cmd("downtime shore", port="Reef", feed=[1])
    paid = await g.press(quote, "Confirm · pay 4 cr")
    choice = await g.press(paid, "Roll Glee", feed=[11])
    await g.press(choice, "Above minimum · 0")
    assert not scalar(g, "SELECT count(*) FROM mosh_projects")
