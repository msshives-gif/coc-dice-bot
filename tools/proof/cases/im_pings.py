"""Public attacks, decisions after restart and a concealed test."""
from cases._made import notified
from cases.im_attacks import armed, attack, seated
from cases.im_campaign import GM, seated as campaign, secret


async def attack_target(g):
    n, weapon = armed(g, "Hazel", "hero", "brolly")
    target, _ = await seated(g, "Birch", "peer", "brolly")
    await attack(g, n, weapon, target, 3, 3, 5, 7, 3, 4)
    notified(g, "peer")


async def card(g):
    await g.cmd("combatant new", name="Grub", wounds=6, role="Pawn", armour="2", dodge=25)
    await g.cmd("combatant edit", card=g.number("Grub"), armour="Spool 3")
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])


async def award(g):
    await campaign(g)
    prompt = await g.cmd("gm award", sheet=g.number("Amber"), amount=7, reason="Crossing", who=GM)
    await g.restart(prompt, "Confirm", who=GM)
    notified(g, "hero")


async def hidden(g):
    await campaign(g)
    post = await secret(g)
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])
    await g.restart(post.private(), "Reveal", who=GM)
    notified(g, "hero")
    copy = await g.cmd("rolls", **g.shown(g.last("tests", "test_id")), who=GM)
    await g.press(copy, "Post again", who=GM)
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])


def register(add):
    for case in (attack_target, card, award, hidden):
        add(case.__name__, case)
