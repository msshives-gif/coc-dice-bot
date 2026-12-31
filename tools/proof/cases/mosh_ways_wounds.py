"""Armour decisions reached by taking alternative rows and signs."""
from cases import mosh_confirmations, mosh_table as table
from cases._mosh_ways import reach


async def prompt(g, story, label, occurrence):
    page, key = await reach(g, (story,), label, occurrence, False)
    await g.press(page, key)


def register(add):
    for kind, story, label, occurrence, dice in (
        ("review10_r3060a08418", table.revised_injury, "Glint −4", 1, ()),
        ("review10_r60c7ec0f22", table.revised_injury, "Hush −4", 1, ()),
        ("review10_r9b37ea511e", table.revised_injury, "Lilt −4", 1, ()),
        ("review10_rfbeddf82c2", table.revised_injury, "Glee −4", 1, ()),
        ("review7_effect_minus", table.costs, "Effect [−]", 2, (2, 3)),
        ("review7_keep_0", table.revised_injury, "Keep row 0", 1, ()),
        ("review7_keep_2", table.paired, "Keep row 2", 1, ()),
        ("review8_keep_7", table.paired, "Keep row 7", 1, ()),
        ("review8_keep_9", table.last_choice, "Keep row 9", 1, ()),
        ("review8_r3060a08418", table.direct_loss, "Glint −2", 2, ()),
        ("review8_r60c7ec0f22", table.direct_loss, "Hush −2", 2, ()),
        ("review8_r9b37ea511e", table.direct_loss, "Lilt −2", 2, ()),
        ("round2_c90ff17c69609a26", table.trauma, "Bleed · Chime", 1, (10,)),
    ):
        for answer in ("Confirm", "Cancel"):
            for fresh in (False, True):
                name = f"{kind}.{answer.lower()}" + (".fresh" if fresh else ".used")
                add(name, mosh_confirmations.press, answer, fresh, kind, prompt, dice, story, label, occurrence)
