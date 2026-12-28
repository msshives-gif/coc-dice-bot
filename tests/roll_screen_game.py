"""The offline Pleatworks command module and its channel."""
import __main__ as kit
import ast
import json
import asyncio
import logging
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from engine.discord import attacks, interactions, recovery, roll_posts, rolls, roll_access, roll_options
from engine.discord.controls import bare, stamped
from engine.storage.generation import BARE_LIMIT
from engine.storage.connection import get_conn
from engine.table import actions, contracts as c, journal as j, prompts, records as r, results
from engine.table.confirmation import Button, OfferButton
from engine.text import refusals as wording
from engine.text.i18n import Msg, render
from fakes import check_controls, set_input, source_message

COST = ({"trim": -1},)
A, B, C = 872, 873, 874
HERE = 965
draws = []
calls = []
faults = {}
now = 845


def read_values(tx, character, keys, viewer, place, purpose):
    rev, amount = tx.execute("SELECT revision, trim FROM characters JOIN hems ON hems.owner=character_id "
                             "WHERE character_id=?", (character,)).fetchone()
    return c.Values(rev, (c.Value("trim", int(amount), int(amount), rev),))


def suggest_subjects(tx, text, viewer, place, character, rules, purpose):
    assert rules.version == 38 and purpose == "check" and place == "private"
    return (c.Suggestion("tuft", "Tuft", 32),) if text == "tu" else ()


def resolve_subject(call, text, character, number, purpose):
    assert call.tx._conn.in_transaction and purpose == "check"
    calls.append(call.request)
    if not text or (character is None) == (number is None):
        return r.Outcome("refused", Msg("choose_thread"))
    return r.Subject("plait", text, text.upper(), number if number is not None else 32, {},
                     rollable="ask" if text == "loop" else "yes")


def check_options(tx=None, character=None):
    if "specs" in faults:
        return faults["specs"]
    base = (r.Option("curl", "Curl", "toggle", False), r.Option("fix", "Fix", "number", None))
    if character is None:
        return base
    # Options that depend on the character: its own trim, offered as a choice.
    trim, = tx.execute("SELECT trim FROM hems WHERE owner=?", (character,)).fetchone()
    return (*base, r.Option("hem", "Hem", "choice", None, (f"trim {trim}",)))


def _trim(tx, character):
    return int(tx.execute("SELECT trim FROM hems WHERE owner=?", (character,)).fetchone()[0])


def _cut(tx, character, by):
    tx.execute("UPDATE hems SET trim=trim-? WHERE owner=?", (by, character))
    tx.execute("UPDATE characters SET revision=revision+1 WHERE character_id=?", (character,))


def _snip(call, test, target, attacker, cut):
    """One change across two records: the target loses trim and the attacker one spool, in one event."""
    if faults.get("silent"):  # a touched record changed with no line naming it: the runner stops the write
        _cut(call.tx, attacker, 1)
        return call.journal.event("snip", target, lines=(j.Line("trim", 0, 0),))
    lines = (j.Line("trim", _trim(call.tx, target), _trim(call.tx, target) - cut),
             j.Line("trim", _trim(call.tx, attacker), _trim(call.tx, attacker) - 1, character=attacker))
    _cut(call.tx, target, cut)
    _cut(call.tx, attacker, 1)
    return call.journal.event("snip", target, lines=lines)  # leaves the test open for its follow-up


def touches(tx, request):
    action = request.action
    if action.kind == "start_test" and action.data.get("options", {}).get("target"):
        target = action.data["options"]["target"]
        return (target,) if tx.execute("SELECT 1 FROM characters WHERE character_id=?", (target,)).fetchone() else ()
    if action.kind == "start_test" and isinstance(action.contest, int) and "answer" in action.data:
        first, = tx.execute("SELECT first_test_id FROM contests WHERE contest_id=?", (action.contest,)).fetchone()
        attacker, record = tx.execute("SELECT character_id, record FROM tests JOIN test_versions USING(test_id) "
                                      "WHERE test_id=? AND version=1", (first,)).fetchone()
        return (attacker, json.loads(record)["target"])
    return ()


def answer_with(call, contest, kind):
    """The kinds of answer on a snip: Weave rolls, Brace is a choice with no roll, and the starter's unanswered."""
    test = call.journal.reserve("weave" if kind == "weave" else kind, kind.upper())
    if kind == "weave":
        call.journal.reading(test, dict(face=throw(call), width=20), (), (), source="thrown")
    elif kind in ("brace", "unanswered"):
        call.journal.reading(test, dict(face=0, width=0, answer=kind), (), (), source="chosen", choice=r.number_choice(0))
    else:
        return r.Outcome("refused", Msg("no_trim"))
    call.journal.answer_contest(contest, test)
    first, = call.tx.execute("SELECT first_test_id FROM contests WHERE contest_id=?", (contest,)).fetchone()
    attacker, record = call.tx.execute("SELECT character_id, record FROM tests JOIN test_versions USING(test_id) "
                                       "WHERE test_id=? AND version=1", (first,)).fetchone()
    _snip(call, first, json.loads(record)["target"], attacker, 0 if kind == "brace" else 2)
    return r.Outcome("done")


def pay(call, test, version):
    amount, = call.tx.execute("SELECT trim FROM hems WHERE owner=?", (call.character,)).fetchone()
    before = int(amount)
    call.tx.execute("UPDATE hems SET trim=trim-1 WHERE owner=?", (call.character,))
    call.tx.execute("UPDATE characters SET revision=revision+1 WHERE character_id=?", (call.character,))
    return (call.journal.event("snip", call.character, lines=(j.Line("trim", before, before-1),),
                               pays=j.Pays("wisp", call.character, call.character, "trim", False,
                                           test=test, version=version)),)


def throw(call):
    draws.append(call.request)
    return call.dice(1, 43)[0]


def start_test(call, subject, options, contest, replaces):
    if "target" in options and not call.tx.execute(
            "SELECT 1 FROM characters WHERE character_id=?", (options["target"],)).fetchone():
        return r.Outcome("refused", Msg("attack_no_target"))
    if "received" in faults:
        faults["received"].append(options)
    chosen = options.get("fix")
    if chosen and not call.character:
        return r.Outcome("refused", Msg("no_trim"))
    reasons = tuple(name for name, flag in (("loop", subject.rollable == "ask"), ("fix", chosen)) if flag)
    if reasons and not call.confirmed and not faults.get("withdrawn"):
        return r.Outcome("needs", need=r.Need(reasons, faults.get("question", " + ".join(reasons)),
                                               {}, COST if chosen else ()))
    test = call.journal.reserve(subject.key, subject.label)
    paid = pay(call, test, 1) if chosen else ()
    if faults.get("snag"):
        raise ValueError("snag")
    face = chosen or throw(call)
    target = options.get("target")
    record = dict(face=face, width=subject.value, curl=options.get("curl"), **({"target": target} if target else {}))
    call.journal.reading(test, record, COST if chosen else (), paid, source="chosen" if chosen else "thrown",
                         choice=r.number_choice(chosen or None))
    if target and options.get("curl"):  # an unaware target: settled at once
        _snip(call, test, target, call.character, 2)
    elif contest in ("open", "named"):
        call.journal.open_contest(test, call.now + 47, sheet=target)
    elif contest:
        call.journal.answer_contest(contest, test)
    return r.Outcome("done")


def read_result(tx, record, now, sides):
    if faults.get("bad_read"):
        raise ValueError("Snag")
    if isinstance(record, r.Test):
        if faults.get("unknown"):
            raise results.Unreadable(record.id)
        if faults.get("waiting"):
            return r.Result(record.id, record.version, "waiting", "paused", False, (), None)
        for entry in record.history:
            if entry.kind == "reading":
                value = entry.record["face"]
            else:
                value += entry.record["lift"]
        return r.Result(record.id, record.version, True, "spun", False, (), value)
    winner = by = margin = None
    if sides[1]:
        diff = sides[0].detail - sides[1].detail
        winner = "gm" if not diff else "first" if diff > 0 else "second"
        by, margin = ("twist", abs(diff)) if diff else ("tie", None)
    return r.Comparison(record.id, record.state, record.version, record.until, sides, (), winner, by, margin)


def show_result(tx, position, viewer, place, size):
    if callback := faults.pop("during_draw", None):
        callback()
    if position.test and position.test.id == faults.get("broken"):
        raise ValueError("torn")
    if faults.get("show") == "raise":
        raise ValueError("torn")
    if faults.get("show"):
        return "nonsense"
    if place == "channel":
        assert viewer == r.Viewer("") and size == "post"
    sides = (position.test,) if size == "line" else position.histories
    lines = [f"{t.label} #{t.id} v{t.version}" for t in sides]
    if position.test and position.result.passed == "waiting":
        lines.append(position.result.word)
    if position.contest and size != "line":
        lines.append(f"{position.contest.state} {position.comparison.winner}")
    if place == "private" and size == "post":
        assert viewer.user
        if faults.get("reader") == viewer.user:
            lines.append("reader copy")
    if place == "private" and size == "full":
        own, = [t for t in sides if t.roller == viewer.user]
        lines.append(f"inside {own.id}")
    notes = faults.get("notes", ())
    if faults.get("pairs"):
        notes = tuple((sides[0].id, f"tint{i}", f"Shade {i} " + "y" * 600) for i in range(6))
    return r.Display("Loom", 730, tuple(lines), (("Stitch", size),), f"Swatch #{sides[0].id}",
                     content=faults.get("content"), notes=notes)


def offers_for(tx, position, viewer, place, now):
    if position.test and position.test.id == faults.get("bad_side"):
        raise ValueError("Missing pattern")
    if faults.get("choices") == "raise":
        raise ValueError("snapped")
    if faults.get("choices"):
        return (None,)
    refs = position.reads
    if position.contest and not position.test and position.contest.may != "others":
        return (r.Offer((), position.contest.until, refs, "answer_weave", "Weave", "anyone"),
                r.Offer((), position.contest.until, refs, "answer_brace", "Brace", "anyone"),
                r.Offer((), None, refs, "answer_unanswered", "No answer", "anyone"))
    if position.contest and not position.test:
        return (r.Offer((), position.contest.until, refs, "answer", "Join", "anyone"),)
    if position.contest and position.contest.may != "others" and position.contest.state == "answered":
        tally = r.Offer((), None, refs, "tally", "Tally", "roller")  # a settled snip's follow-up: an event only
        named = int(position.contest.may.rpartition(":")[2])
        found = tx.execute("SELECT revision FROM characters WHERE character_id=?", (named,)).fetchone()
        if position.test.id != position.contest.first or not found:
            return (tally,)
        done = tx.execute("SELECT 1 FROM events WHERE kind='nod' AND character_id=?", (named,)).fetchone()
        reads = (*refs, r.Version("sheet", named, found[0]))
        nod = r.Offer((), None, reads, "nod", "Nod", "named", sheet=named,
                      unavailable=Msg("jr_closed") if done else None)
        count = r.Offer((), None, reads, "count", "Count", "named", sheet=named, choice=r.NUMBER)
        return (tally, nod, count) if place == "private" else (tally, nod)
    end = position.last_roll_or_choice_at + 83
    if faults.get("pairs"):
        return tuple(r.Offer((), end, refs, f"tint{i}", f"Tint {i}",
                             unavailable=Msg("no_trim") if i == 1 else None) for i in range(6))
    if faults.get("many"):
        return tuple(r.Offer((), end, refs, f"tag{n}", f"Tag {n}", "roller") for n in range(30))
    if faults.get("duplicate"):
        return (r.Offer(COST, end, refs, "redo", "Respin"),
                r.Offer(COST, end, refs, "redo", "Wind"),
                r.Offer(COST, end, refs, "lift", "Lift"))
    empty = viewer.character and tx.execute("SELECT 1 FROM hems WHERE owner=? AND trim=0",
                                             (viewer.character,)).fetchone()
    shortage = Msg("no_trim") if empty else None
    return (r.Offer(COST, end, refs, "redo", "Respin", unavailable=shortage),
            r.Offer(COST, end, refs, "lift", "Lift", unavailable=shortage),
            r.Offer((), end, refs, "turn", "Turn", "roller"),
            r.Offer(COST, end, refs, "pick", "Pick", confirm=True, choice=r.NUMBER, unavailable=shortage))


def answer(call, about, key, typed):
    test = about.id
    if key == "count":
        _cut(call.tx, call.character, typed.choice.value)
        call.journal.event("count", call.character, lines=(j.Line("count", 0, typed.choice.value),))
        return r.Outcome("done")
    if key == "nod":  # the named record's own event; it causes no test, so the roller's Tally stays
        call.journal.event("nod", call.character, lines=(j.Line("nodded", 0, 1),))
        return r.Outcome("done")
    if key == "tally":  # writes no version of its test; its event closes the test to further offers
        call.journal.event("tally", call.character, lines=(j.Line("tallied", 0, 1),),
                           causes=(r.Version("test", test, j.version_of(call.tx, test)),))
        return r.Outcome("done")
    if key == "redo" and faults.get("replace"):
        new = call.journal.reserve("twine", "TWINE", replaces=test)
        paid = pay(call, new, 1)
        call.journal.reading(new, {"face": throw(call)}, COST, paid, source="thrown")
        return r.Outcome("done")
    version = j.version_of(call.tx, test)
    if key == "pick" and not call.confirmed:
        return r.Outcome("needs", need=r.Need(("pick",), f"Pick {typed.choice.value}?", {}, COST))
    paid = () if key == "turn" else pay(call, test, version+1)
    if key == "lift":
        call.journal.adjust(test, {"lift": 1}, COST, paid)
    elif key == "turn":
        call.journal.reading(test, {"face": 38}, (), (), source="same", rereads=1)
    else:
        face = typed.choice.value if key == "pick" else throw(call)
        call.journal.reading(test, {"face": face}, COST, paid, source="chosen" if key == "pick" else "thrown",
                             choice=typed.choice if key == "pick" else None)
    return r.Outcome("done")


def register(bot):
    curl, fix = rolls.options()

    @bot.tree.command(name="spool", description="Spool thread")
    @discord.app_commands.describe(curl=curl.label, fix=fix.label)
    async def spool(interaction, subject: str, sheet: int = None, value: int = None,
                    opposed: int = None, curl: bool = False, fix: int = None):
        await rolls.start(interaction, subject, {"curl": curl, "fix": fix}, character=sheet,
                          number=value, contest="open" if opposed == 0 else opposed)

    @bot.tree.command(name="snip", description="Snip at another sheet")
    async def snip(interaction, subject: str, sheet: int, target: int, unaware: bool = False):
        await attacks.start(interaction, subject, {"curl": unaware, "fix": None}, character=sheet, target=target)

    @spool.autocomplete("subject")
    async def suggest(interaction, current: str):
        return await roll_options.suggestions(interaction, current, interaction.namespace.sheet)

    @bot.tree.command(name="spindles", description="Find spindles")
    async def spindles(interaction, number: int = None):
        await rolls.history(interaction, number)


class Message:
    def __init__(self, data, delivery):
        self.delivery = delivery
        self.reference = data.get("reference")
        self.id = 7931 + len(messages)
        self.channel_id = HERE
        self.flags = SimpleNamespace(ephemeral=False)
        self.data = data
        self.edits = 0
        self.blocked = None
        messages[self.id] = self

    async def edit(self, **data):
        if self.blocked:
            raise self.blocked
        check_controls(data.get("view"), sent=data)
        self.data = {**self.data, **data}
        self.edits += 1


messages = {}


def interaction(bot, user=A, channel=HERE, request=None, block=None):
    it = kit.interaction(bot, user, channel, request)
    it.channel.get_partial_message = messages.__getitem__
    it.sent, it.attempts = [], []

    def sender(delivery, send=None):
        async def deliver(*args, **data):
            it.attempts.append(bool(data.get("ephemeral")))
            if block == "embed" and data.get("embed"):
                raise discord.HTTPException(SimpleNamespace(status=400, reason="size"), "too long")
            if block == "denied" and data.get("embed"):
                raise PermissionError()
            denied = block == "both" or (block == "channel" and delivery == "channel")
            if denied or (block == "public" and not data.get("ephemeral")):
                if denied:
                    raise discord.Forbidden(SimpleNamespace(status=403, reason="blocked"), "blocked")
                raise PermissionError()
            # Let a competing answer reach the lock while the first send is pending.
            await asyncio.sleep(0)
            if send is None:                    # a channel post: no fake response checks it
                check_controls(data.get("view"), args, data)
            result = await send(*args, **data) if send else None
            if data.get("ephemeral"):
                return result
            assert kit.query(f"SELECT 1 FROM receipts WHERE request='{it.id}'")
            msg = Message(dict(data, content=args[0]) if args and "content" not in data else data, delivery)
            if block == "ephemeral":
                msg.flags.ephemeral = True
            if block == "elsewhere":
                msg.channel_id += 1
            it.sent.append(msg)
            return msg if delivery == "channel" else SimpleNamespace(resource=msg)
        return deliver

    it.response.send_message = sender("response", it.response.send_message)
    it.followup.send = sender("followup", it.followup.send)
    it.channel.send = sender("channel")
    return it


def reply(it):
    kind, args, data = it.response.calls[0]
    if kind == "send_modal":
        return args[0]
    if kind == "defer":
        if data.get("ephemeral") and it.edited:
            page, = it.edited
            return dict(page, body=page["content"], ephemeral=True)
        (args, data), = it.followup.calls
    else:
        assert kind == "send_message"
    assert data.get("ephemeral")
    return dict(data, body=args[0])


def body(data):
    return data["embed"].description


def key(data, name):
    return bare(kit.button(data["view"], name).custom_id)


def names(data):
    return [b.label for b in data["view"].children] if data.get("view") else []


async def click(bot, custom, *, modal=False, component=2, message=478, text=None, source=None, **kw):
    it = interaction(bot, **kw)
    it.type = discord.InteractionType.modal_submit if modal else discord.InteractionType.component
    private = custom.startswith(("c:", "x:", "jr:p:", "jr:n:p:"))
    it.message = SimpleNamespace(id=message, content=text, flags=SimpleNamespace(ephemeral=private))
    if source:
        source_message(it, source)
    it.data = dict(custom_id=stamped(custom), component_type=component)
    bot.dispatch("interaction", it)
    await asyncio.gather(*recovery._TASKS)
    assert not kit.missed
    return it


async def submit(bot, form, *values, **kw):
    assert len(form.children) == len(values)
    for field, value in zip(form.children, values):
        set_input(field.component, value)
    it = interaction(bot, **kw)
    await form.on_submit(it)
    return it


async def spool(bot, subject="tuft", sheet=1, value=None, opposed=None, curl=False, fix=None, **kw):
    it = interaction(bot, **kw)
    await bot.tree.get_command("spool").callback(it, subject, sheet, value, opposed, curl, fix)
    return it


async def history(bot, number=None, **kw):
    it = interaction(bot, **kw)
    await bot.tree.get_command("spindles").callback(it, number)
    return reply(it)


def refs():
    return kit.query("SELECT a.message_id,b.message_id,c.version FROM contests c "
                     "LEFT JOIN posts a ON a.about_kind='contest' AND a.about_id=c.contest_id AND a.side=1 "
                     "LEFT JOIN posts b ON b.about_kind='contest' AND b.about_id=c.contest_id AND b.side=2 "
                     "ORDER BY c.contest_id")


def count():
    return tuple(kit.query("SELECT count(*) FROM " + table)[0][0]
                 for table in ("tests", "test_versions", "events", "receipts"))


async def restart(bot):
    await bot.close()
    fresh = await kit.boot()
    assert not fresh._connection._view_store._views
    return fresh


async def check():
    log = kit.Log()
    logging.getLogger("engine").addHandler(log)
    clock = SimpleNamespace(time=lambda: now)
    with patch.object(rolls, "time", clock), patch.object(roll_access, "time", clock), patch.object(roll_posts, "time", clock), patch.object(prompts, "time", clock):
        bot = await kit.boot()
        assert not kit.game.facilities.questions and not kit.game.facilities.outbox
        assert not kit.query("SELECT name FROM sqlite_master WHERE name IN ('questions','sheet_outbox')")
        with get_conn(kit.DB) as tx, tx:
            for owner in (A, B, C):
                n = tx.execute("INSERT INTO characters(owner,name,variant) VALUES (?,'Net','tucked')",
                               (str(owner),)).lastrowid
                tx.execute("INSERT INTO hems(owner,trim) VALUES (?,37)", (n,))
        assert "haven’t" in (await history(bot))["body"]
        it = interaction(bot)
        it.namespace = SimpleNamespace(sheet=1)
        suggest = bot.tree.get_command("spool")._params["subject"].autocomplete
        item, = await suggest(it, "tu")
        assert (item.name, item.value) == ("Tuft · 32", "tuft")
        it.namespace.sheet = 2
        assert not await suggest(it, "tu")
        initial = await spool(bot)
        assert initial.sent, (initial.response.calls, log.seen)
        assert initial.attempts == [False]
        first, = initial.sent
        assert body(first.data) == "TUFT #1 v1" and names(first.data) == ["Respin", "Lift", "Turn", "Pick", "Pattern"]
        assert "Pattern" not in names(await history(bot, 1))
        assert first.data["embed"].fields[0].value == "post"
        assert kit.query("SELECT message_id FROM tests LEFT JOIN posts ON about_id=test_id AND about_kind='test'") == [(str(first.id),)]
        bot = await restart(bot)
        retry = await spool(bot, request=initial.id)
        assert retry.attempts == [True] and "TUFT #1" in body(reply(retry))
        assert kit.query("SELECT message_id FROM tests LEFT JOIN posts ON about_id=test_id AND about_kind='test'") == [(str(first.id),)]
        assert "#1" in (await history(bot))["body"]
        assert "inside 1" in body(await history(bot, 1))
        assert not names(await history(bot, 1, user=B))
        assert "embed" not in await history(bot, 1, channel=951)
        old = key(first.data, "Respin")
        assert "can’t use" in reply(await click(bot, "jr:c:broken"))["body"]
        assert "can’t use" in reply(await click(bot, old.replace("jr:c:", "jr:q:")))["body"]
        assert "haven’t" in (await history(bot, channel=951))["body"]
        before = count()
        # The offer arriving as a menu or a form writes nothing and is no longer available, as before the router.
        for crossed in (dict(component=3), dict(modal=True)):
            assert reply(await click(bot, old, **crossed))["body"] == render("action_gone", "en")
        for wrong in (dict(user=B), dict(channel=951)):
            refused = reply(await click(bot, old, **wrong))
            assert ("another channel" if "channel" in wrong else "character’s player") in refused["body"] and "embed" not in refused
        assert count() == before
        paid = await click(bot, old)
        assert paid.attempts == [True] and not paid.sent
        assert "v2" in body(first.data) and "inside 1" in body(reply(paid))
        assert len(draws) == 2 and count() == (1, 2, 1, 2)
        retry = reply(await click(bot, old, request=paid.id))
        assert "v2" in body(retry) and retry["body"] == "Roll #1"
        changed = reply(await click(bot, old))
        assert "out of date" in changed["body"] and "v2" in body(changed)
        assert len(draws) == 2 and count() == (1, 2, 1, 2)
        await click(bot, key(await history(bot, 1), "Lift"))
        assert "v3" in body(first.data) and count() == (1, 3, 2, 3)
        assert kit.query("SELECT trim FROM hems WHERE owner=1") == [("35",)]
        await kit.button(first.data["view"], "Turn").callback(interaction(bot))
        assert "v4" in body(first.data) and count() == (1, 4, 2, 4)
        assert kit.query("SELECT source FROM test_versions ORDER BY version") == [
            ("thrown",), ("thrown",), (None,), ("same",)]
        form = reply(await click(bot, key(await history(bot, 1), "Pick")))
        assert reply(await submit(bot, form, "no"))["body"] == "Enter a whole number."
        assert "Only the person who opened this can use it." in reply(await submit(bot, form, "8", user=B))["body"]
        prompt = reply(await submit(bot, form, "19"))
        assert "Pick 19?" == prompt["body"]
        await kit.reject_old(bot, (A, B, C), HERE,
                             [key(first.data, "Respin"), key(await history(bot, 1), "Pick"),
                              key(prompt, "Confirm"), key(prompt, "Cancel")], form)
        cancel = await click(bot, key(prompt, "Cancel"), source=prompt["view"])
        assert cancel.response.calls[0][2]["content"] == "Cancelled."
        cancelled = await click(bot, key(prompt, "Confirm"))   # a Cancel is kept: Confirm after it says so, privately
        assert reply(cancelled)["body"] == "This was already cancelled."
        prompt = reply(await submit(bot, form, "19"))
        assert count() == (1, 4, 2, 5) and len(draws) == 2   # the Cancel is a receipt
        confirm = key(prompt, "Confirm")
        assert not log.seen
        bot = await restart(bot)
        # A confirmation submitted as a form, or the answer form's ID pressed as a button, is not the
        # route's: it goes on to the game's own handler, as before the router, and writes nothing.
        for crossed, modal in ((confirm, True), (bare(form.custom_id), False)):
            it = interaction(bot)
            it.type = discord.InteractionType.modal_submit if modal else discord.InteractionType.component
            it.data = dict(custom_id=stamped(crossed), component_type=2)
            bot.dispatch("interaction", it)
            await asyncio.gather(*recovery._TASKS)
            assert kit.missed == [it.id] and count() == (1, 4, 2, 5)
            kit.missed.clear()
        # A menu carrying a Confirm's ID is the route's, and only a button presses a confirmation: it writes nothing.
        menu = reply(await click(bot, confirm, component=3))
        assert menu["body"] == "This is no longer available." and count() == (1, 4, 2, 5)
        for wrong, word in ((dict(user=B), "Only the person who opened this can use it."), (dict(channel=951), "original channel")):
            assert word in reply(await click(bot, confirm, **wrong))["body"]
        yes = await click(bot, confirm)
        assert yes.response.calls[0][0] == "edit_message"
        assert count() == (1, 5, 3, 6) and "v5" in body(first.data)
        assert kit.query("SELECT source,throws FROM test_versions WHERE version=5") == [("chosen", None)]
        assert len(draws) == 2 and not log.seen
        again = await click(bot, confirm)
        (kind, _, data), = again.response.calls
        assert kind == "send_message" and data["ephemeral"] and data.get("view") is None
        assert count() == (1, 5, 3, 6)
        assert kit.query("SELECT json_extract(record,'$.face') FROM test_versions WHERE version=5") == [(19,)]
        assert kit.query("SELECT trim FROM hems WHERE owner=1") == [("34",)]
        await bot.close()

        bot = await invitations(log)
        bot = await failures(bot, log)
        await refusals(bot, log)
        await delivery(bot, log)
        await questions(bot)
        await redraws(bot)
        await last_payment(bot)
        bot = await pages(bot)
        bot = await named(bot, log)
        assert not log.seen, log.seen
        await bot.close()
        limits()


async def last_payment(bot):
    with get_conn(kit.DB) as tx, tx:
        tx.execute("UPDATE hems SET trim=1 WHERE owner=3")
    first, = (await spool(bot, sheet=3, user=C)).sent
    second, = (await spool(bot, sheet=3, user=C)).sent
    original = first.data["embed"]
    stale = key(first.data, "Respin")
    await click(bot, key(second.data, "Lift"), user=C)
    assert first.edits == 0 and "Lift" in names(first.data)
    before = count(), len(draws), second.edits
    first.blocked = discord.NotFound(SimpleNamespace(status=404, reason="gone"), "gone")
    assert reply(await click(bot, stale, user=C))["body"] == "No trim."
    first.blocked = None
    assert reply(await click(bot, stale, user=C))["body"] == "No trim."
    assert names(first.data) == ["Turn"] and first.edits == 1
    assert first.data["embed"] is original
    assert (count(), len(draws), second.edits) == before


async def refusals(bot, log):
    # Include conditional reasons and both spellings of Outcome's why argument.
    reasons = set()
    for path in Path(actions.__file__).parents[1].rglob("[!.]*.py"):
        for node in ast.walk(ast.parse(path.read_bytes())):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            name = getattr(node.func, "id", getattr(node.func, "attr", None))
            if name == "_refuse":
                why = node.args[0]
            elif name == "Outcome" and ast.unparse(node.args[0]) == "'refused'":
                why = node.args[1] if len(node.args) > 1 else next(k.value for k in node.keywords if k.arg == "why")
            else:
                continue
            choices = (why.body, why.orelse) if isinstance(why, ast.IfExp) else (why,)
            reasons.update(part.value for part in choices if isinstance(part, ast.Constant))
    assert reasons == wording.RUNNER.keys(), reasons ^ wording.RUNNER.keys()
    for why in reasons:
        for roll in (False, True):
            text = interactions.reason(why, "en", roll=roll)
            assert text.strip() and text != why
    for why, expected in (("channel", "That roll belongs to another channel."),
                          ("sheet", "Choose a sheet of your own."), ("number", "Enter a whole number."),
                          ("loose_end", "This is no longer available.")):
        refused = r.Outcome("refused", why)
        it = interaction(bot, B)
        await interactions.perform(it, r.Action("weave"), lambda call: refused)
        assert reply(it)["body"] == expected
        it = interaction(bot, B)
        await rolls._refused(it, refused, None)
        assert reply(it)["body"] == expected

    first = messages[int(refs()[0][0])]
    second = messages[int(refs()[0][1])]
    second.blocked = None
    edits = second.edits
    faults["bad_side"] = 2
    await roll_posts.Posts(interaction(bot, B), rolls.press).redraw(3)
    assert second.edits == edits + 1 and any(f"post {first.id}" in line for line in log.seen)
    faults.clear()
    log.seen.clear()


async def delivery(bot, log):
    prompt = reply(await spool(bot, "loop", user=B, sheet=2))
    it = interaction(bot, B)
    it.message = SimpleNamespace(flags=SimpleNamespace(ephemeral=True))
    refused = discord.NotFound(SimpleNamespace(status=404, reason="gone"), "gone")
    it.response.edit_message = it.response.send_message = it.followup.send = AsyncMock(side_effect=refused)
    it.response.defer = AsyncMock(side_effect=refused)
    await kit.button(prompt["view"], "Confirm").callback(it)
    it.response.defer.assert_awaited_once()
    public, = it.sent
    assert public.delivery == "channel" and public.reference is None
    assert kit.query(f"SELECT post FROM tests WHERE request='{it.id}'") == [(str(public.id),)]
    assert kit.query(f"SELECT message_id FROM tests LEFT JOIN posts ON about_id=test_id AND about_kind='test' WHERE request='{it.id}'") == [(str(public.id),)]
    log.seen.clear()

    for reason in ("embed", "ephemeral", "elsewhere"):
        failed = await spool(bot, user=B, sheet=2, block=reason)
        n, post = kit.query("SELECT test_id, message_id FROM tests LEFT JOIN posts ON about_id=test_id AND about_kind='test' ORDER BY test_id DESC LIMIT 1")[0]
        assert post is None and str(failed.id) in log.seen[-1]
        if reason == "embed":
            assert failed.attempts == [False, True, True]
            assert f"/rolls number:{n}" in reply(failed)["body"]
            for failure in ("embed", "denied"):
                lookup = await history(bot, n, user=B, block=failure)
                assert lookup["body"] == "I couldn’t read this roll." and "embed" not in lookup
        log.seen.clear()
    faults["broken"] = n-1
    recent = (await history(bot, user=B))["body"]
    assert f"#{n-1} · I couldn’t read this roll." in recent and f"TUFT #{n} v1" in recent
    assert f"roll {n-1}" in log.seen[-1]
    assert (await history(bot, n-1, user=B))["body"] == "I couldn’t read this roll."
    faults.clear()
    faults["waiting"] = True
    assert "paused" in body(await history(bot, n, user=B))
    assert (await history(bot, n, user=B, channel=724))["body"] == "That roll belongs to another channel."
    faults.clear()
    log.seen.clear()

    first, = (await spool(bot, user=B, sheet=2)).sent
    old = key(first.data, "Respin")
    old_id = roll_posts.decode(old)[0].about.id
    before = count()
    for fault in ("unknown", "bad_read"):
        faults[fault] = True
        unreadable = await click(bot, old, user=B)
        assert reply(unreadable)["body"] == "I couldn’t read this roll."
        if fault == "unknown":      # the noted message could not be redrawn
            text, options = unreadable.followup.calls[0]
            assert options["ephemeral"] and f"/rolls number:{old_id}" in text[0] and "Saved" not in text[0]
        else:                       # no edit requested
            assert not unreadable.followup.calls
        assert log.seen and all("Unhandled Discord error" not in line for line in log.seen)
        faults.clear()
        log.seen.clear()
    assert reply(await click(bot, old, user=B, component=3))["body"] == "This is no longer available."
    assert count() == before
    faults["replace"] = True
    faults["content"] = "Weather: rain"             # the game's content line, sent beside the card
    second, = (await click(bot, old, user=B)).sent
    faults.clear()
    new_id = roll_posts.decode(key(second.data, "Lift"))[0].about.id
    assert second.data["content"] == "Weather: rain"
    assert new_id != old_id and f"TWINE #{new_id}" in body(second.data)
    assert kit.query(f"SELECT message_id FROM tests LEFT JOIN posts ON about_id=test_id AND about_kind='test' WHERE replaces={old_id}") == [(str(second.id),)]
    assert not names(first.data) and first.data["content"] == f"Weather: rain\nReplaced by roll #{new_id}."
    from engine.discord import delivery as deliveries
    updated = await click(bot, key(second.data, "Lift"), user=B, block="embed")
    assert deliveries.record(updated).status is deliveries.Status.PARTIAL
    assert "private reply" in reply(updated)["body"]
    assert not updated.sent and "v2" in body(second.data)
    stale = reply(await click(bot, old, user=B))
    assert "out of date" in stale["body"] and f"TWINE #{new_id} v2" in body(stale)
    assert names(stale) == names(second.data)

    def close(call):
        call.journal.event("hem", 2, causes=(r.Version("test", new_id, 2),))
        return r.Outcome("done")

    actions.run(kit.DB, r.Request("hem", str(B), str(HERE), r.Action("hem", 2)), close)
    closed = reply(await click(bot, key(second.data, "Lift"), user=B))
    assert closed["body"] == "This roll can’t be changed." and not names(closed)


async def questions(bot):
    question = reply(await spool(bot, "loop", user=B, sheet=2))
    before = count()
    for change in ("question", "withdrawn"):
        faults[change] = "Still loop?"
        it = interaction(bot, B)
        await kit.button(question["view"], "Confirm").callback(it)
        data = reply(it)
        if change == "question":
            # Asked again; the old question is closed as replaced (its receipt), and says so if pressed again.
            assert data["body"] == "Something changed. Check the new details.\nStill loop?"
            assert count() == (*before[:3], before[3] + 1)
            old, question = question, data
            again = interaction(bot, B)
            await kit.button(old["view"], "Confirm").callback(again)
            assert reply(again)["body"] == render("action_replaced", "en")
            before = count()
        else:
            assert data["body"] == "This is out of date." and "embed" not in data
            assert count() == before
        faults.clear()

    first, = (await spool(bot, opposed=0, user=B, sheet=2)).sent
    invite = key(first.data, "Join")
    choice = r.Option("hidden", "Thread width", "choice", 14, choices=(-7, 14))
    labels = tuple(r.Option(f"setting{i}", f"Extra length {i}", "number", None) for i in range(9))
    faults.update(specs=(choice, *labels), received=[])
    form = reply(await click(bot, invite, user=C))
    assert form.settings.default.splitlines() == ["Thread width=", *(item.label + "=" for item in labels)]
    width = "For Thread width, choose one of these values.\n-7\n14"
    for text, expected in (("Thread width=6", width),
                           ("Thread width=-7,thread width=14", "Enter Thread width only once.\n" + width),
                           ("Extra length 3=9223372036854775808", "For Extra length 3, enter a whole number."),
                           ("Thread width=seven", "Enter a whole number.\n" + width)):
        assert reply(await submit(bot, form, "3", "braid", "", text, user=C))["body"] == expected
    assert not faults["received"]
    faults["specs"] = ()
    empty = reply(await click(bot, invite, user=C))
    invalid = reply(await submit(bot, empty, "3", "braid", "", "Curl=no", user=C))
    assert invalid["body"] == "This roll has no options. Leave the options blank."
    shades = tuple(f"{i} " + "x"*90 for i in range(24))
    faults["specs"] = (r.Option("tone", "Shade", "choice", None, choices=shades),)
    long_form = reply(await click(bot, invite, user=C))
    error = await submit(bot, long_form, "3", "braid", "", "Shade=missing", user=C)
    parts = [reply(error)["body"], *(args[0] for args, kw in error.followup.calls if kw["ephemeral"])]
    assert all(len(part) <= 2000 for part in parts)
    assert "\n".join(parts).splitlines() == ["For Shade, choose one of these values.", *shades]
    faults["specs"] = tuple(r.Option(str(i), f"Pattern {i} " + "x"*92, "number", None) for i in range(42))
    overflow = await click(bot, invite, user=C)
    too_long = reply(overflow)
    assert "Use the command" in too_long["body"] and "Pattern 0 " in too_long["body"]
    assert "Pattern 41 " in overflow.followup.calls[-1][0][0]
    twist = r.Option("bend", "Twist, inner", "number", None, range=(-6, 13))
    shape = r.Option("shape", "Loops [a=b]", "choice", "Plain",
                     choices=("Plain", "Bent, twice", "Edge [x=y]", "Left, Thread width=14"))
    faults["specs"] = (twist, shape, choice, *labels)
    form = reply(await click(bot, invite, user=C))
    assert rolls._options(form.specs, form.settings.default, form.lang)["shape"] == "Plain"
    literal = "Loops [a=b]=Left, Thread width=14, Twist, inner=4"
    parsed = rolls._options(form.specs, literal, form.lang)
    assert parsed["shape"] == "Left, Thread width=14" and parsed["bend"] == 4
    assert rolls._options(form.specs, "Loops [a=b]=edge [x=y]", form.lang)["shape"] == "Edge [x=y]"
    invalid = reply(await submit(bot, form, "3", "braid", "", "Twist, inner=18", user=C))
    assert invalid["body"] == "For Twist, inner, enter a whole number from -6 to 13."
    valid = "twist, INNER = -4, Loops [a=b]=bent, twice\nThread width=-7"
    assert (await submit(bot, form, "3", "braid", "", valid, user=C)).sent
    received, = faults["received"]
    assert (received["hidden"], received["bend"], received["shape"]) == (-7, -4, "Bent, twice")
    faults.clear()


async def redraws(bot):
    pending = interaction(bot, B)
    initial_send = pending.response.send_message

    async def replace_before_delivery(**data):
        faults["replace"] = True
        private = await history(bot, number(), user=B)
        replacement = await click(bot, key(private, "Respin"), user=B)
        faults.clear()
        fresh, = replacement.sent
        assert fresh.delivery == "channel" and fresh.reference is None
        assert replacement.response.is_done()
        return await initial_send(**data)

    it = interaction(bot, B)
    send = it.response.send_message

    async def delayed(**data):
        private = await history(bot, number(), user=B)
        await click(bot, key(private, "Lift"), user=B)
        return await send(**data)

    def number():
        return kit.query("SELECT max(test_id) FROM tests")[0][0]

    pending.response.send_message = replace_before_delivery
    await rolls.start(pending, "lag", {}, character=2)
    early, = pending.sent
    assert not names(early.data) and early.data["content"] == f"Replaced by roll #{number()}."

    it.response.send_message = delayed
    await rolls.start(it, "net", {}, character=2)
    first, = it.sent
    n = number()
    assert body(first.data) == f"NET #{n} v2"
    original = first.edit
    entered, release = asyncio.Event(), asyncio.Event()

    async def hold(**data):
        if not entered.is_set():
            entered.set()
            await release.wait()
        await original(**data)

    first.edit = hold
    slow = asyncio.create_task(rolls.press(interaction(bot, B), key(first.data, "Lift")))
    await asyncio.wait_for(entered.wait(), 3)
    try:
        fresh = await history(bot, n, user=B)
        assert "v3" in body(fresh), body(fresh)
        later_it = interaction(bot, B)
        later = asyncio.create_task(rolls.press(later_it, key(fresh, "Lift")))
        await asyncio.sleep(0)  # The writer commits before its first send yields.
        elsewhere = interaction(bot, B, channel=988)
        await asyncio.wait_for(roll_posts.Posts(elsewhere, rolls.press).redraw(n), 2)
        current = body(await history(bot, n, user=B))
        assert "v4" in current, (current, later_it.response.calls, later)
        assert body(first.data) == f"NET #{n} v2"
    finally:
        release.set()
        await asyncio.gather(slow, later)
    assert body(first.data) == f"NET #{n} v4"
    wrong = interaction(bot, B)
    wrong.channel.id = HERE + 1
    edits = first.edits
    await roll_posts.Posts(wrong, rolls.press).redraw(n)
    assert first.edits == edits

    # Change ownership between formatting and fetching the buttons.
    with get_conn(kit.DB) as tx:
        tx.execute("PRAGMA journal_mode=WAL").fetchone()

    def change_owner():
        with get_conn(kit.DB) as tx, tx:
            tx.execute("UPDATE characters SET owner='904' WHERE character_id=2")

    faults["during_draw"] = change_owner
    assert "Lift" in names(await history(bot, n, user=B))
    assert "Lift" not in names(await history(bot, n, user=B))



async def pages(bot):
    """More buttons than one message holds: a page at a time, never a 26th that Discord refuses."""
    faults["many"] = True
    try:
        post, = (await spool(bot, sheet=3, user=C)).sent
        number = int(kit.query("SELECT max(test_id) FROM tests")[0][0])
        assert len(post.data["view"].children) == 24 and names(post.data)[-2:] == ["Tag 22", "Next"]
        # A turn waits for the channel's redraws: its read and its edit can't land between another's.
        async with roll_posts.Posts(interaction(bot), rolls.press)._lock(post.id):
            waiting = asyncio.ensure_future(click(bot, key(post.data, "Next"), message=post.id))
            await asyncio.sleep(0.05)
            assert not waiting.done()
        turned = await waiting
        assert turned.response.calls[0][0] == "defer"
        data, = turned.edited
        assert names(data) == [f"Tag {n}" for n in range(23, 30)] + ["Previous"]
        # A redraw (a spend, a refresh) keeps the page the post was turned to.
        await roll_posts.Posts(interaction(bot), rolls.press).redraw(number)
        assert names(post.data)[-1] == "Previous"
        # A private copy keeps its text ("Roll #n" or why it came privately) when turned.
        own = await history(bot, number, user=C)
        private = await click(bot, key(own, "Next"), user=C, text=own["body"])
        assert "content" not in private.response.calls[0][2] and names(private.response.calls[0][2])[-1] == "Previous"
        # The game's line and any warning are replaced on a turn, not added to the old ones; the first line stays.
        faults["content"] = "New state"
        fresh = await click(bot, key(own, "Next"), user=C, text=own["body"] + "\nOld state")
        assert fresh.response.calls[0][2]["content"] == own["body"].split("\n")[0] + "\nNew state"
        # A notice in two languages, as "both" draws it (one under the other when long), is kept whole.
        def paired(code, lang, **kw):
            text = render(code, lang, **kw)
            return text + "\n" + text.upper() if code == "roll_footer" else text
        with patch.object(roll_posts, "render", paired):
            notice = paired("roll_footer", "en", id=number)
            both = await click(bot, key(own, "Next"), user=C, text=notice + "\nOld state")
        assert both.response.calls[0][2]["content"] == notice + "\nNew state"
        del faults["content"]
        assert "belongs to another" not in reply(await click(bot, "jr:n:c:999999:1"))["body"]   # no such roll
        bot = await restart(bot)
        for code, mid, text in ((key(data, "Previous"), post.id + 1, None),
                                (key(own, "Next"), post.id, None), (key(data, "Previous"), 478, "private")):
            refused = interaction(bot, user=C)
            refused.message = SimpleNamespace(id=mid, flags=SimpleNamespace(ephemeral=text is not None))
            await rolls.press(refused, code)
            assert refused.response.calls[0][0] == "send_message" and refused.response.calls[0][2]["ephemeral"]
        again = await click(bot, key(data, "Previous"), message=post.id)
        assert names(again.response.calls[0][2])[:2] == ["Tag 0", "Tag 1"]
        faults.clear()
        faults["notes"] = tuple(f"{i} " + "y" * 600 for i in range(6))
        post, = (await spool(bot, sheet=3, user=C)).sent
        seen = post.data["content"].splitlines()
        data = post.data
        while "Next" in names(data):
            turn = await click(bot, key(data, "Next"), message=post.id)
            data = turn.response.calls[0][2]
            seen.extend(data["content"].splitlines())
        assert tuple(seen) == faults["notes"]
        faults["pairs"] = True
        post, = (await spool(bot, sheet=3, user=C)).sent
        data = post.data
        number = int(kit.query("SELECT max(test_id) FROM tests")[0][0])
        for public in (True, False):
            data = post.data if public else await history(bot, number, user=C)
            seen = set()
            while True:
                text = data.get("body") or data["content"]
                for i in range(6):
                    assert (f"Shade {i}" in text) == (f"Tint {i}" in names(data))
                    if f"Shade {i}" in text:
                        seen.add(i)
                        if i == 1:
                            assert kit.button(data["view"], "Tint 1").disabled and "No trim." in text
                if "Next" not in names(data):
                    break
                turn = await click(bot, key(data, "Next"), user=C, message=post.id, text=None if public else text)
                data = turn.response.calls[0][2]
            assert seen == set(range(6))
        denied = reply(await click(bot, key(post.data, "Tint 0"), user=B, message=post.id))
        assert denied["ephemeral"] and "character’s player" in denied["body"], denied
    finally:
        faults.clear()
    return bot


def limits():
    high = 2**63-1
    for kind in ("test", "contest"):
        target = r.About(kind, high)
        item = r.Offer(COST, 901, (r.Version(kind, high, high),), "a"*20)
        for place in ("channel", "private"):
            button = OfferButton.shown(target, item)
            custom = roll_posts.code(button, place)
            assert len(custom) <= BARE_LIMIT
            if kind == "test":
                assert roll_posts.decode(custom) == (button, place)
            else:
                invite = OfferButton(target, high, "answer", button.digest)
                assert roll_posts.decode(roll_posts.code(invite, place)) == (invite, place)
    for kind in ("answer", "answer_p", "start_test"):
        key_code = "a"*20 if kind != "start_test" else ""
        yes = Button(kind, high, key_code, -(2**63), str(kit.USER), str(kit.CHANNEL), 2**32-1, bytes(12), 2**32-1)
        assert len(yes.encode()) <= BARE_LIMIT and Button.decode(yes.encode()) == yes


async def invitations(log):
    global now
    bot = await kit.boot()
    first, = (await spool(bot, opposed=0)).sent
    invite = key(first.data, "Join")
    assert refs() == [(str(first.id), None, 1)]
    assert "open" in body(first.data)
    assert "inside" not in body(first.data)
    bot = await restart(bot)
    assert "Join" not in names(await history(bot, 2))
    outside = await history(bot, 2, user=B)
    assert names(outside) == ["Join"] and "inside" not in body(outside)
    assert "here" in reply(await spool(bot, sheet=2, opposed=88, user=B))["body"]
    assert "started" in reply(await click(bot, invite))["body"]
    assert "started" in reply(await spool(bot, opposed=1))["body"]
    before = count()
    faults["unknown"] = True
    assert "couldn’t read" in reply(await click(bot, invite, user=B))["body"]
    faults.clear()
    for denied, expected in ((await click(bot, invite, user=B, channel=879), "another channel"),
                             (await spool(bot, sheet=1, opposed=1, user=B), "sheet of your own")):
        assert expected in reply(denied)["body"] and "embed" not in reply(denied)
    form = reply(await click(bot, invite, user=B))
    await kit.reject_old(bot, (A, B, C), HERE, [invite, key(outside, "Join")], form)
    assert len(bare(form.custom_id)) <= BARE_LIMIT and form.children[0].component.default == "2"
    assert form.children[-1].component.placeholder == "Curl, Fix"
    for wrong, word in ((dict(user=C), "Only the person who opened this can use it."), (dict(user=B, channel=941), "original channel")):
        assert word in reply(await submit(bot, form, "", "", "", "", **wrong))["body"]
    for sheet, value, opts in (("", "", ""), ("2", "9", ""), ("", "a", "")):
        assert ("whole number" if value == "a" else "Check") in reply(await submit(bot, form, sheet, "ply", value, opts, user=B))["body"]
    # The answering sheet's own options: sheet 2 also has its Hem.
    for opts, expected in (("tuft=4", "I don’t recognize “tuft”. Use label=value with one of these labels.\nCurl\nFix\nHem"),
                           ("Hem=trim 9", "For Hem, choose one of these values.\ntrim 37"),
                           ("Curl", "For Curl, enter yes or no."),
                           ("Curl=loose", "For Curl, enter yes or no.")):
        assert reply(await submit(bot, form, "2", "ply", "", opts, user=B))["body"] == expected
    assert "sheet of your own" in reply(await submit(bot, form, "1", "ply", "", "", user=B))["body"]
    with get_conn(kit.DB) as tx, tx:
        tx.execute("UPDATE characters SET revision=revision+1 WHERE character_id=2")
    stale = reply(await submit(bot, form, "2", "ply", "", "", user=B))
    assert "out of date" in stale["body"] and "open" in body(stale)
    assert count() == before
    assert calls[-1] == kit.query("SELECT request FROM tests WHERE test_id=2")[0][0]
    assert "Pick one" in reply(await spool(bot, sheet=None, opposed=1, user=B))["body"]
    invite_b = reply(await click(bot, key(outside, "Join"), user=B))
    invite_c = reply(await click(bot, invite, user=C))
    invalid = reply(await submit(bot, invite_b, "", "ring", "28", "fix=8", user=B))
    assert invalid["body"] == "No trim."
    assert count() == before and not log.seen
    n = len(draws)
    answered, too = await asyncio.gather(submit(bot, invite_b, "2", "ply", "", "curl=yes", user=B),
                                         submit(bot, invite_c, "3", "late", "", "", user=C))
    assert len(draws) == n+1 and len(answered.sent) == 1
    second, = answered.sent
    assert second.delivery == "channel" and second.reference is None and answered.response.is_done()
    assert refs() == [(str(first.id), str(second.id), 2)]
    assert "answered" in body(first.data) == body(second.data) and "Join" not in names(first.data)
    assert "inside" not in body(second.data)
    assert kit.query("SELECT json_extract(record,'$.curl') FROM test_versions WHERE test_id=3") == [(1,)]
    for item in (too, await click(bot, invite, user=C), await spool(bot, sheet=3, opposed=1, user=C)):
        data = reply(item)
        assert data["body"] == "Someone already answered this roll." and "answered" in body(data) and not names(data)
    for item in (await click(bot, invite, user=C, channel=772),
                 await spool(bot, sheet=3, opposed=1, user=C, channel=772)):
        data = reply(item)
        assert data["body"] == "That roll belongs to another channel." and "embed" not in data
    again = await click(bot, invite_b.custom_id, modal=True, user=B, request=answered.id)
    assert "answered" in body(reply(again)) and not again.sent and len(draws) == n+1
    assert "start again" in reply(await click(bot, invite_c.custom_id, modal=True, user=C))["body"]
    for number in (2, 3):
        for who, side in ((A, 2), (B, 3), (C, None)):
            detail = await history(bot, number, user=who)
            assert "answered" in body(detail) and "PLY #3" in body(detail)
            if side:
                assert body(detail).splitlines()[-1] == f"inside {side}"
                assert roll_posts.decode(key(detail, "Lift"))[0].about.id == side
            else:
                assert "inside" not in body(detail) and not names(detail)
    assert "#3" not in (await history(bot))["body"] and "#2" not in (await history(bot, user=B))["body"]
    old = key(second.data, "Lift")
    pick = reply(await click(bot, key(second.data, "Pick"), user=B))
    seal = key(reply(await submit(bot, pick, "21", user=B)), "Confirm")
    edits = first.edits, second.edits
    await click(bot, key(first.data, "Lift"))
    assert first.edits > edits[0] and second.edits > edits[1]
    assert kit.query("SELECT json_array_length(reads) FROM events ORDER BY event_id DESC LIMIT 1") == [(3,)]
    assert "TUFT #2 v2" in body(first.data) == body(second.data)
    assert refs()[0][-1] == 2
    before = count()
    bot = await restart(bot)
    # The Pick is still offered: its question is asked again in its place, with the new terms; nothing is written but
    # the old question's receipt saying it was replaced.
    sealed = await click(bot, seal, user=B)
    kind, _, data = sealed.response.calls[0]
    assert kind == "edit_message" and data["content"] == "Something changed. Check the new details.\nPick 21?"
    assert count() == (*before[:3], before[3] + 1)
    assert reply(await click(bot, seal, user=B))["body"] == render("action_replaced", "en")
    stale = reply(await click(bot, old, user=B))
    assert "out of date" in stale["body"] and "TUFT #2 v2" in body(stale)
    before = count()
    first.blocked = discord.NotFound(SimpleNamespace(status=404, reason="gone"), "gone")
    lifted = await click(bot, key(second.data, "Lift"), user=B)
    assert len(lifted.followup.calls) == 1
    (args, notice), = lifted.followup.calls
    assert notice["ephemeral"] and "Saved" in args[0] and "/rolls number:3" in args[0]
    assert "PLY #3 v2" in body(second.data)
    first.blocked, second.blocked = None, PermissionError()
    lifted = await click(bot, key(await history(bot, 2), "Lift"))
    assert "/rolls number:2" in lifted.followup.calls[-1][0][0]
    assert "TUFT #2 v3" in body(first.data) and "PLY #3 v2" in body(first.data)
    assert not log.seen

    other, = (await spool(bot, opposed=0)).sent
    form = reply(await click(bot, key(other.data, "Join"), user=B))
    typed, = (await submit(bot, form, "", "strand", "24", "", user=B)).sent
    assert "STRAND" in body(typed.data) and names(typed.data) == ["Turn"]
    assert kit.query("SELECT typed_name, character_id FROM tests WHERE test_id=5") == [("strand", None)]
    assert kit.query("SELECT json_extract(record,'$.width') FROM test_versions WHERE test_id=5") == [(24,)]

    last, = (await spool(bot, opposed=0)).sent
    form = reply(await click(bot, key(await history(bot, 3, user=B), "Pick"), user=B))
    another = key(reply(await submit(bot, form, "8", user=B)), "Confirm")
    lost = reply(await spool(bot, subject="loop", sheet=2, opposed=3, fix=13, user=B))
    assert lost["body"] == "loop + fix" and names(lost) == ["Confirm", "Cancel"]
    before = count()
    bot = await restart(bot)
    for wrong, word in ((dict(user=C), "Only the person who opened this can use it."), (dict(user=B, channel=891), "original channel")):
        assert word in reply(await click(bot, key(lost, "Confirm"), **wrong))["body"]
    assert count() == before
    # The question was asked before the restart: its stored terms (the typed subject included) answer the Confirm
    # as the live button would have.
    confirm = await click(bot, key(lost, "Confirm"), user=B)
    assert "answered" in body(last.data) and refs()[-1] == (str(last.id), str(confirm.sent[0].id), 2)
    assert confirm.response.calls[0][0] == "edit_message" and confirm.attempts == [False]
    assert confirm.sent[0].delivery == "channel" and confirm.sent[0].reference is None
    assert "Saved roll #7." in confirm.response.calls[0][2]["content"]
    assert kit.query("SELECT source FROM test_versions WHERE test_id=7") == [("chosen",)]
    before = count()
    # Its roll changed, but the Pick is still offered: asked again in place; only the replaced receipt is written.
    again = await click(bot, another, user=B)
    assert again.response.calls[0][2]["content"] == "Something changed. Check the new details.\nPick 8?"
    assert count() == (*before[:3], before[3] + 1)
    assert not log.seen

    end, = (await spool(bot, opposed=0)).sent
    old = key(end.data, "Join")
    late = key(end.data, "Lift")
    now += 47
    assert isinstance(reply(await click(bot, old, user=B)), rolls.Input)
    now += 1
    before = count()
    for attempt in (await click(bot, old, user=B), await spool(bot, sheet=2, opposed=4, user=B)):
        data = reply(attempt)
        assert data["body"] == "Time is up for this roll." and "expired" in body(data)
    assert "expired" in body(end.data) and "Join" not in names(end.data)
    assert refs()[-1] == (str(end.id), None, 1)
    now += 35
    assert "Lift" in names(await history(bot, 8))
    now += 1
    expired = reply(await click(bot, late))
    assert "Time is up" in expired["body"] and not names(expired) and "expired" in body(expired)
    assert count() == before
    return bot


SNIP = ()


async def snip(bot, sheet=None, target=None, unaware=False, **kw):
    it = interaction(bot, **kw)
    sheet, target = sheet or SNIP[0], target or SNIP[1]
    await bot.tree.get_command("snip").callback(it, "tuft", sheet, target, unaware)
    return it


def trims():
    return kit.query(f"SELECT owner, CAST(trim AS INTEGER) FROM hems WHERE owner IN {SNIP} ORDER BY owner")


async def named(bot, log):
    """A contest that names its answerer (an attack on sheet 2, B's): kinds of answer, who may press, expiry and
    the starter's "no answer", one answer only, the same press twice, a restart between attack and answer, one
    change across two records, and options that depend on the character."""
    global now, SNIP
    with get_conn(kit.DB) as tx, tx:  # fresh sheets: A's, B's (the target) and C's
        SNIP = tuple(tx.execute("INSERT INTO characters(owner,name,variant) VALUES (?,'Net','tucked')",
                                (str(owner),)).lastrowid for owner in (A, B, C))
        for n in SNIP:
            tx.execute("INSERT INTO hems(owner,trim) VALUES (?,37)", (n,))
    assert [o.key for o in rolls.options()] == ["curl", "fix"]
    assert rolls.options(SNIP[1], db=kit.DB)[-1].choices == ("trim 37",)
    assert "no sheet" in reply(await snip(bot, target=99))["body"]
    start = trims()
    opening = await snip(bot)
    assert opening.sent, (opening.response.calls, log.seen)
    post, = opening.sent
    assert names(post.data)[:2] == ["Weave", "Brace"] and "open" in body(post.data)  # answers first, own row
    assert kit.query("SELECT may FROM contests ORDER BY contest_id DESC LIMIT 1") == [(f"named:sheet:{SNIP[1]}",)]
    from unittest.mock import patch
    from engine.discord import attacks
    here = interaction(bot)
    assert SNIP[0] in [item.value for item in attacks.targets(here, "Net")]
    with patch.object(c, "made", return_value=True):
        assert not attacks.targets(here, "Net")
        assert [item.value for item in attacks.targets(here, "Net", [(SNIP[1], "Net")])] == [SNIP[1]]
    before, weave, brace = count(), key(post.data, "Weave"), key(post.data, "Brace")
    for who in (A, C):  # the starter and an outsider: refused privately, naming who can act
        refused = reply(await click(bot, weave, user=who))
        assert refused["body"] == "⚠️ Only Net’s player can use this." and refused["ephemeral"], refused
    assert count() == before and trims() == start
    bot = await restart(bot)  # a restart between the attack and the answer
    with patch.object(c, "made", return_value=True):
        answered = await click(bot, weave, user=B)
    result, = answered.sent
    assert "inside" not in body(result.data)
    assert any(data.get("ephemeral") and "inside" in body(data) for _, data in answered.followup.calls)
    assert "answered" in body(result.data) and "answered" in body(post.data) and "Weave" not in names(post.data)
    after = trims()
    assert after == [(SNIP[0], start[0][1] - 1), (SNIP[1], start[1][1] - 2), start[2]]
    event, = kit.query("SELECT character_id, json_array_length(lines) FROM events ORDER BY event_id DESC LIMIT 1")
    assert event == (SNIP[1], 2) and count()[2:] == (before[2] + 1, before[3] + 1)  # one event, one receipt
    again = await click(bot, weave, user=B, request=answered.id)  # the same press delivered twice
    assert not again.sent and trims() == after and count()[2:] == (before[2] + 1, before[3] + 1)
    late = reply(await click(bot, brace, user=B))
    assert late["body"] == "Someone already answered this roll." and trims() == after
    nod = key(post.data, "Nod")  # a named follow-up: shown to everyone, pressed only by the named record's player
    for who in (A, C):
        assert reply(await click(bot, nod, user=who))["body"] == "⚠️ Only Net’s player can use this."
    second, = kit.query("SELECT second_test_id FROM contests ORDER BY contest_id DESC LIMIT 1")[0]
    with patch.dict(faults, reader=str(C)):
        assert "reader copy" in body(await history(bot, second, user=C))
    copy = await history(bot, second, user=B)
    # Count is private to B but belongs to the first test, rolled by A.
    assert "Count" not in names(post.data) and "Count" in names(copy)
    wrong = reply(await click(bot, key(copy, "Count"), user=A))
    assert wrong["ephemeral"] and wrong["body"] == "⚠️ Only the person who opened this can use it."
    form = reply(await click(bot, key(copy, "Count"), user=B))
    await submit(bot, form, "7", user=B)
    assert kit.query("SELECT character_id, json_extract(lines,'$[0].new') FROM events WHERE kind='count'") == [
        (SNIP[1], 7)]
    stale = await click(bot, nod, user=B)
    assert key(reply(stale), "Nod") == key(await history(bot, second, user=B), "Nod")
    assert key(post.data, "Nod") != nod
    nod = key(post.data, "Nod")
    nodded = await click(bot, nod, user=B)
    assert "can’t be changed" in reply(await click(bot, nod, user=C))["body"]
    assert kit.query("SELECT character_id FROM events WHERE kind='nod'") == [(SNIP[1],)], nodded.response.calls
    assert "Nod" not in names(post.data) and "Tally" in names(post.data)
    await click(bot, nod, user=B, request=nodded.id)  # the same press twice: one event
    assert kit.query("SELECT count(*) FROM events WHERE kind='nod'") == [(1,)]
    before = count()  # a follow-up on the settled attack: an offer that writes only an event, after a restart too
    tally = key(post.data, "Tally")
    bot = await restart(bot)
    assert (await click(bot, tally)).sent == [] and count()[:2] == before[:2] and count()[2] == before[2] + 1
    assert "can’t be changed" in reply(await click(bot, tally))["body"] and count()[2] == before[2] + 1

    post, = (await snip(bot)).sent  # nobody answers in time: the starter settles it as unanswered
    now += 48
    stale = reply(await click(bot, key(post.data, "Weave"), user=B))
    assert "Time is up" in stale["body"] and names(post.data)[0] == "No answer" and "Weave" not in names(post.data)
    refused = reply(await click(bot, key(post.data, "No answer"), user=B))
    assert refused["body"] == "⚠️ Only Net’s player can use this."  # the starter's, named
    before, start = count(), trims()
    faults["silent"] = True  # a touched record that changed with no line naming it stops the write
    failing = await click(bot, key(post.data, "No answer"))
    failed, failed_id = reply(failing), failing.id
    faults.clear()
    assert "Nothing changed" in failed["body"] and count() == before and trims() == start
    assert log.seen == [f"Roll failed before commit for request {failed_id}"]
    log.seen.clear()
    settling = await click(bot, key(post.data, "No answer"))
    assert settling.sent, (settling.response.calls, log.seen)
    settled, = settling.sent
    assert "answered" in body(settled.data) and trims() == [(SNIP[0], start[0][1] - 1), (SNIP[1], start[1][1] - 2), start[2]]
    assert kit.query("SELECT roller, character_id FROM tests ORDER BY test_id DESC LIMIT 1") == [(str(A), None)]

    start = trims()
    lone = await snip(bot, unaware=True)
    assert lone.sent, (lone.response.calls, log.seen)
    alone = lone.sent[0]  # an unaware target cannot answer: settled in the attack's write
    assert "Weave" not in names(alone.data) and trims() == [(SNIP[0], start[0][1] - 1), (SNIP[1], start[1][1] - 2), start[2]]
    assert not log.seen
    return bot


async def failures(bot, log):
    global now
    now += 4
    first, = (await spool(bot, opposed=0)).sent
    before = count()
    faults["snag"] = True
    failed = reply(await spool(bot, sheet=2, user=B, opposed=5))
    assert "Nothing changed" in failed["body"] and count() == before
    faults.clear()
    assert len(log.seen) == 1
    log.seen.clear()
    with get_conn(kit.DB) as tx, tx:
        tx.execute("CREATE TRIGGER skip BEFORE UPDATE ON contests BEGIN SELECT RAISE(IGNORE); END")
    failed = reply(await spool(bot, sheet=2, user=B, opposed=5))
    assert "Nothing changed" in failed["body"] and count() == before
    assert not log.seen
    with get_conn(kit.DB) as tx, tx:
        tx.execute("DROP TRIGGER skip")
    log.seen.clear()
    refused = reply(await spool(bot, sheet=2, user=B, opposed=5, block="public"))
    assert refused["body"] == "I couldn’t post here. Here’s your private copy of roll #10."
    assert "inside 10" in body(refused) and "Lift" in names(refused)
    assert refs()[-1] == (str(first.id), None, 2) and "answered" in body(first.data)
    assert not log.seen
    bot = await restart(bot)
    n = len(draws)
    lost = await spool(bot, opposed=0, block="both")
    assert lost.attempts == [False, True, True]
    assert len(draws) == n+1 and refs()[-1] == (None, None, 1)
    assert log.seen and all(str(lost.id) in line for line in log.seen), log.seen
    bot = await restart(bot)
    assert "#11" in (await history(bot))["body"]
    assert "inside 11" in body(await history(bot, 11))
    assert "Join" in names(await history(bot, 11, user=C))
    assert refs()[-1] == (None, None, 1)
    assert len((await history(bot))["body"].splitlines()) <= 11
    for fault in ("show", "choices"):
        for how in ("raise", "invalid"):
            log.seen.clear()
            faults[fault] = how
            done = await spool(bot)
            faults.clear()
            saved = reply(done)
            assert "/rolls number:" in saved["body"] and "try again" not in saved["body"]
            assert str(done.id) in log.seen[-1] and len(kit.query(f"SELECT * FROM receipts WHERE request='{done.id}'")) == 1
    log.seen.clear()
    assert "haven’t" in (await history(bot, user=C))["body"]
    faults["duplicate"] = True
    partial = await history(bot, 11)
    assert names(partial) == ["Lift"] and "Some choices" in partial["body"] and log.seen
    faults.clear()
    log.seen.clear()
    stale, = (await spool(bot)).sent
    recent = (await history(bot))["body"].splitlines()
    assert len(recent) == 11 and recent[1].startswith("#16 ·")
    button = key(stale.data, "Lift")
    with get_conn(kit.DB) as tx, tx:
        tx.execute("DELETE FROM characters WHERE character_id=1")
    before = count()
    gone = reply(await click(bot, button))
    assert "out of date" in gone["body"] and "inside" in body(gone) and names(gone) == ["Turn"]
    assert count() == before
    assert not log.seen
    return bot
