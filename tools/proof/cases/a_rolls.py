"""Expression rolls, extra check options and private bug reports."""
import re

from cases._roll_lookup import missing


async def expressions(g):
    await g.cmd("roll", "2d6 + 1d4 - 2", feed=(3, 6, 4))
    await g.cmd("roll", "d8+db", feed=(4, 3))
    await g.cmd("roll", "d6", hidden=True)
    await g.cmd("roll", "d6", hidden=True, who=g.r.K, feed=(2,))
    await g.cmd("roll", "d8+db", who=g.r.K)
    await g.restart()
    await g.cmd("roll", "d20", who="peer", feed=(17,))
    g.at(g.r.rs.LOUNGE)
    await g.cmd("roll", "1d8+db", hidden=True, feed=(7, 2))
    for expr in (" ", "d", "d0", "1+bad", "d6++2", "2" * 201, "100001",
                 "d6+" * 10 + "1", "9999d6", "d999999", "60d6+60d6"):
        await g.cmd("roll", expr)
    await g.cmd("character unselect")
    await g.cmd("character unselect", True)
    await g.cmd("roll", "db")
    await g.submit(await g.r.new_sheet(g, "free"), **g.r.BIO)
    await g.cmd("character select", g.r.HERO)
    await g.cmd("roll", "db")


async def checks(g):
    choice = g.r.play.choice
    await g.check("Spot Hidden", 47, bonus_penalty=1, talents=False, extra=(2,))
    await g.check("Spot Hidden", 46, hidden=True)
    await g.check("Throw", 35, range=choice("long"), extra=(4,))
    await g.check("Handgun", 35, "peer", (4,), range=choice("long"), weapon=g.r.GUN)
    await g.check("Brawl", 31, dual=True, weapon="unarmed", extra=(1,))
    await g.check("Handgun", 41, "peer", (3, 4), weapon=g.r.GUN, dual=True)
    await g.check("Submachine Gun", 31, "peer", (6, 4, 3), weapon="Tommy gun", bullets=6, volley=3)
    await g.check("Spot Hidden", 47, volley=3)
    g.at(g.r.rs.LOUNGE)
    await g.check("Spot Hidden", 46, hidden=True, bonus_penalty=-1, extra=(8,))


async def reports(g):
    await g.cmd("report", "  ")
    await g.check("Spot Hidden", 48)
    # Read the public receipt. The driver records the roll by appearance.
    footer = g.line["messages"][0]["embeds"][0]["footer"]["text"]
    number = int(re.search(r"#(\d+)", footer)[1])
    await g.cmd("report", "A blue mark on my check", roll=number)
    await g.cmd("report", "A second note")
    await g.cmd("report", "Another player's roll", roll=number, who="peer")
    await g.cmd("report", "Keeper review", roll=number, who=g.r.K)
    await g.restart()
    await g.cmd("report", "After restart", roll=number)
    g.at(g.r.rs.LOUNGE)
    await g.cmd("report", "Other room", roll=number, who="third")
    await g.cmd("report", "记录 🔍", who=g.r.A)


async def outside(g):
    g.at(g.r.rs.LOUNGE)
    await g.restart()
    await g.cmd("report", "Another writer", busy=True)
    await g.cmd("report", "No roll attached")
    await g.cmd("report", "Not a positive roll number", roll=-1, who="peer")
    await g.cmd("report", "x" * 1000, who=g.r.K)


async def unavailable(g):
    await missing(g)
    await g.cmd("report", "Missing check", roll=1)
    await g.cmd("report", "Missing check", code="ffeeaa", who="peer")


def register(add):
    add("unavailable", unavailable)
    for zh in (False, True):
        lang = "zh" if zh else "en"
        for case in (expressions, checks, reports, outside):
            add(f"{case.__name__}.{lang}", case, zh=zh)
        add(f"standard.{lang}", expressions, std=True, zh=zh)
