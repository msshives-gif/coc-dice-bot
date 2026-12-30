"""Owner and GM controls through the shared wrong-person, replay and restart checks."""
from cases.eote_advancement import buy, funds, purchase, section
from cases.eote_campaign import GM, cast
from cases.eote_controls import attempt, draft, then
from cases.eote_fights import card
from cases.eote_gear import add as carry
from cases.eote_spending import BAD, GOOD, skill
from cases.eote_table import ready, train


async def funded(g):
    await ready(g)
    return await funds(g)


async def trained(g):
    await funded(g)
    await train(g, 0, 0)
    return await g.option(await section(g, "Skills"), g.r.MENU)


async def ranked(g):
    await draft(g)
    await train(g, 0, 1)
    return await g.option(await section(g, "Skills"), g.r.MENU)


async def acquired(g):
    await funded(g)
    await buy(g, "Buy talent", "Float", "Loom", "1")
    return await g.option(await section(g, "Talents"), g.r.MENU)


async def alternatives(g):
    await acquired(g)
    await buy(g, "Buy specialisation", "Bell", "1")
    return await purchase(g, "Buy talent", "Float", "Bell", "3")


async def award(g):
    await cast(g)
    return await g.cmd("cast award", who=GM, amount=7, reason="Over the bridge")


async def benefit(g):
    await cast(g)
    post = await g.cmd("cast encounter", who=GM)
    await g.press(post, "Second manoeuvre")
    return await skill(g, [4, 4, 4])


async def cost(g):
    await cast(g)
    n = await card(g)
    await g.cmd("cast encounter", who=GM)
    return await skill(g, [3, 3, 3, 4], GM, sheet=n, adjustments="1 set")


async def loaded(g):
    await draft(g)
    return await g.option(await carry(g, 1), g.r.MENU)


def fill(reach, *values):
    async def submit(g):
        return await g.fill(await reach(g), *values)
    return submit


def register(add):
    def control(name, source, label, who="hero", values=None):
        for fresh in (True, False):
            add(name + (".fresh" if fresh else ".used"), attempt(source, label, who, fresh, values))

    for label in ("Advancement", "Gear", "Talents"):
        control(label, draft, label)
        control(label + ".back", then(draft, label), "View sheet")
    edit = then(draft, "Edit")
    control("funds", edit, "Experience and credits")
    control("funds.form", edit, "Experience and credits", values=("6", "2", "7"))
    advance = then(funded, "Advancement")
    control("raise", advance, "Raise characteristic")
    choose = then(advance, "Raise characteristic")
    control("choose", choose, None)
    control("train", trained, "Train")
    control("remove", acquired, "Remove talent")
    prompts = {"raise": then(choose, None), "train": then(trained, "Train")}
    for key, label, values in (("talent", "Buy talent", ("Float", "Loom", "2")),
                               ("tree", "Buy specialisation", ("Cloud", "1"))):
        control(key, advance, label)
        control(key + ".form", advance, label, values=values)
        prompts[key] = fill(then(advance, label), *values)
    for index, label in enumerate(("Confirm another rank", "Confirm unranked", "Cancel")):
        control("duplicate" + str(index), alternatives, label)
    gear = then(draft, "Gear")
    control("item", gear, "Add item")
    control("item.form", gear, "Add item", values=("Cord", "2", "1", "0", "0"))
    control("edit", loaded, "Edit")
    control("drop", loaded, "Remove item")
    prompts["drop"] = then(loaded, "Remove item")
    control("list", gear, "Pick from list")
    picker = then(then(funded, "Gear"), "Pick from list")
    for index, label in enumerate((None, "Type it", "Cancel")):
        control("picker" + str(index), picker, label)
    item = then(picker, None)
    control("back", item, "Back to the list")
    for key, label in (("pay", "Add and pay"), ("take", "Add without paying")):
        control(key, item, label)
        prompts[key] = then(item, label)
    control("good", benefit, GOOD)
    control("bad", cost, BAD, GM)
    menu = then(benefit, GOOD)
    control("select", menu, None)
    control("recover", menu, None, values=("1",))
    control("suffer", then(cost, BAD, GM), None, GM, ("1",))
    control("other", menu, "Other agreed spend")
    control("other.form", menu, "Other agreed spend", values=("Umbrella", "1", "0"))
    prompts["spend"] = fill(then(menu, None), "1")
    prompts["award"] = award
    prompts["skill_remove"] = then(ranked, "Reset and remove")
    for key, reach in prompts.items():
        for label in ("Confirm", "Cancel"):
            control(key + "." + label, reach, label, GM if key == "award" else "hero")
