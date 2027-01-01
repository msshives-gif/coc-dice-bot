"""Shared confirmations, including both fresh and already answered copies at restart."""
from unittest.mock import patch

from cases._mosh_ways import other_player
from cases import mosh_battle as battle, mosh_contractors as contractors, mosh_downtime as downtime
from cases import mosh_economy as economy, mosh_notices as notices, mosh_receipts as receipts
from cases import mosh_sheet_forms as forms, mosh_ships as ships, mosh_table as table


# Reach each prompt along its normal table sequence. Archive and Delete have their own warning cases.
PROMPTS = (
    ("start_test", economy.rearm),
    ("care", table.exposure),
    ("contractor", receipts.loyalty),
    ("crew", table.crew),
    ("damage", table.trauma, (1, 2)),
    ("dock", downtime.setbacks),
    ("doff", table.limits),
    ("edit", table.paired, (2, 2)),
    ("enemy", battle.fight),
    ("enemy_new", battle.fight),
    ("gm.cast", downtime.treatment),
    ("gm.combat", notices.carried, (9,), "leave"),
    ("gm.dock", downtime.casualties),
    ("gm.session", table.summons),
    ("hire", contractors.gm_restore, (3, 4)),
    ("horror", table.fragile),
    ("manifest.manifest", forms.create),
    ("manifest.ship", forms.update),
    ("review11_effect_plus", table.instant, (2, 3)),
    ("review11_r9b37ea511e", table.revised_injury),
    ("review12_effect_minus", table.paired, (3, 5)),
    ("review13_effect", table.impact, (4,)),
    ("review7_effect", receipts.unpaid, (2,), "leave"),
    ("review7_effect_plus", table.costs, (5, 1)),
    ("review7_keep_1", table.paired),
    ("review7_keep_4", table.revised_injury),
    ("review8_effect", table.interruptions, (3,)),
    ("review8_keep_5", table.last_choice),
    ("review8_keep_6", table.paired),
    ("review8_rfbeddf82c2", table.direct_loss),
    ("review9_effect", table.paired, (2, 3)),
    ("review9_effect_plus", table.costs, (8, 8, 1, 1)),
    ("review9_rfbeddf82c2", table.interruptions),
    ("round1_", table.rounds),
    ("round2_eb3ac7247c9e4ea6", table.trauma, (10,)),
    ("round3_", table.limits),
    ("round4_", table.impact),
    ("ship", ships.boundaries),
    ("ship_new", battle.fight),
    ("vitals", table.later, (4,)),
)


async def reach(g, name, script, args):
    """Stop the existing scenario at this prompt, before it acts on either button."""
    kind, _, reason = name.partition(".")
    perform = g.perform
    # The old revision is part of the stable scenario name only. costs visits the same sign
    # twice, first for Stress and then for a score. Keep those targets distinct.
    review = kind.partition("_")[2] if kind.startswith("review") else ""
    skip = name == "review9_effect_plus"

    class Reached(Exception):
        pass

    async def until(*a, **kw):
        nonlocal skip
        posts = await perform(*a, **kw)
        for view, msg in posts.views:
            ask = getattr(view, "asks", None)
            if review and ask and ask["kind"].startswith("review"):
                character = view.asked.terms["character"]
                revision, = g.db.execute("SELECT revision FROM characters WHERE character_id=?", (character,)).fetchone()
                assert ask["kind"].partition("_")[0] == f"review{revision}", ask
                if ask["kind"] == f"review{revision}_{review}":
                    if skip:
                        skip = False
                        continue
                    # The typed box combines two edits that used to advance the revision twice.
                    assert revision == int(kind.partition("_")[0].removeprefix("review")) - 1, (name, ask)
                    raise Reached(posts, msg.to)
                continue
            if ask and ask["kind"] == kind and (not reason or ask["reasons"] == reason):
                raise Reached(posts, msg.to)
        return posts

    with patch.object(g, "perform", until):
        try:
            await script(g, *args)
        except Reached as prompt:
            return prompt.args
    raise AssertionError(name)


async def press(g, answer, fresh, name, script, feed=(), *args):
    page, owner = await reach(g, name, script, args)
    button = page.get(answer)
    q, = g.db.execute("SELECT max(question_id) FROM question_records WHERE kind='confirm'").fetchone()

    def state():
        status, = g.db.execute("SELECT status FROM question_records WHERE question_id=?", (q,)).fetchone()
        counts = g.db.execute("SELECT (SELECT count(*) FROM events), (SELECT count(*) FROM tests)").fetchone()
        return status, tuple(counts)

    def reply(word):
        messages = [m for m in g.line["messages"] if m["kind"] != "defer"]
        assert messages and all(m["private"] for m in messages), messages
        assert any(word in (m.get("content") or "") for m in messages), messages

    if not fresh:
        player = await other_player(g, owner)
        assert g.uid(player) != g.uid(owner)
    before = state()
    assert before[0] == "open"
    if not fresh:
        facts = g.reader.output.copy(), g.reader.computed.copy()
        await g.click(button, answer, player)
        reply("Only the person who opened this can use it.")
        assert not g.line["dice"] and state() == before
        assert (g.reader.output, g.reader.computed) == facts
        await g.click(button, answer, owner, feed=feed)
    else:
        await g.restart()
        await g.dead(page, answer, owner, True, components=True, feed=feed)
    saved = state()
    if answer == "Cancel":
        reply("Cancelled.")
        assert saved == ("withdrawn", before[1]), saved
        repeated = "already cancelled"
    else:
        messages = g.line["messages"]
        assert saved[0] == "answered", (name, saved)
        public = name not in ("dock", "doff", "enemy", "enemy_new", "horror")
        assert sum(m["kind"] == "channel" for m in messages) == int(public), messages
        receipt = "saved"
        if name.startswith("enemy"):
            receipt = "Cedar"
        elif name.startswith(("round", "review")) or name == "edit":
            receipt = "Elm"
        assert any(m["private"] and receipt.lower() in (m.get("content") or "").lower() for m in messages), messages
        # Some copies return the original private result instead of a short acknowledgement.
        repeated = {
            "start_test": "Roll #", "care": "Wound type", "damage": "Wound type", "dock": "Sheet saved",
            "doff": "Sheet saved", "edit": "Bleeding", "enemy_new": "Cedar", "hire": "Contractor #",
            "manifest.manifest": "Ship #", "ship_new": "Ship #",
        }.get(name, "already saved")
        if name.startswith("round"):
            repeated = "Bleeding"
        if name.startswith("review"):
            repeated = ("Effect" if "effect" in name else " · Elm")
    if not fresh:
        await g.click(button, answer, owner)
        reply(repeated)
        assert not g.line["dice"] and state() == saved
        await g.restart()
        await g.dead(page, answer, owner, True, components=True)
        reply(repeated)
        assert not g.line["dice"] and state() == saved


def register(add):
    for prompt in PROMPTS:
        for answer in ("Confirm", "Cancel"):
            for fresh in (False, True):
                case = f"{prompt[0]}.{answer.lower()}" + (".fresh" if fresh else "")
                add(case, press, answer, fresh, *prompt)
