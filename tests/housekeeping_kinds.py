"""Check the actual question writers against the installed game's archive and transfer scans."""
import ast
from functools import cache
import json
from pathlib import Path
import re

from engine.storage import questions
from engine.storage.one_tx import one_tx
from engine.table import contracts, housekeeping
from tools.packages import GAMES
from tools.proof import inventory_coc as source

ROOT = Path(__file__).resolve().parents[1]
WRITERS = re.compile(r"\b(?:ask|declare|waiting_kind|" + "|".join(source.HELPERS) + r")\b")


@cache
def writers(folder):
    inv = source.Inventory()
    sealed = set()
    for path in (ROOT / folder).rglob("*.py"):
        name = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8-sig")
        if "sealed" in text:
            for node in ast.walk(ast.parse(text)):
                if isinstance(node, ast.Call) and source.name(node.func) in ("reserve", "new_test"):
                    for arg in node.keywords:
                        if arg.arg == "visibility" and any(getattr(v, "value", None) == "sealed"
                                                          for v in ast.walk(arg.value)):
                            sealed.add(name)
        if not WRITERS.search(text):
            continue
        if folder in inv.FOLDERS:
            # Includes declared creation steps, helper prefixes and the run loop.
            inv.scan(name, text)
            continue
        tree = ast.parse(text)
        for call in ast.walk(tree):
            if not isinstance(call, ast.Call) or source.name(call.func) not in ("ask", "declare"):
                continue
            if ast.unparse(call.func) == "crew.ask":
                continue  # Takes a save, not a kind. Its questions.ask is scanned in crew.py.
            value = call.args[1] if len(call.args) > 1 else next(k.value for k in call.keywords if k.arg == "kind")
            if isinstance(value, ast.Name):
                value, = [n.value for n in tree.body if isinstance(n, ast.Assign)
                          and any(source.name(t) == value.id for t in n.targets)]
            for kind in source.literals(value):
                inv.add("question", kind, name)
    return set(inv.items["question"]), sealed


def fight_offers():
    """Test offers live on a reading. They have no question_records row to find by AST."""
    from types import SimpleNamespace as NS
    from engine.table import recovery
    from eotebot import encounters, healing, hits, spending

    shot = dict(variant="eote", target=2, card=False)
    test = NS(id=3, shown=4, character=1, roller="101",
              history=[NS(created_at=100, record={"labels": {"attack": shot}})])
    # Symbol menus are optional, including for a GM. Archive or transfer forfeits the
    # whole window. Immediate awards and purchases have only normal Confirm questions.
    test.visibility = "public"
    test.campaign = None
    from unittest.mock import Mock
    db = Mock()
    assert spending.eligible(test) and spending.closed(db, test, 1001) == "spend_late"
    test.history[0].record["labels"]["combat_check"] = {"ownership": 0}
    db.execute.return_value.fetchone.return_value = (1,)
    assert spending.closed(db, test, 101) == "spend_closed"
    test.history[0].record["labels"]["recovery"] = shot
    for gm, who in ((None, "owner"), (5, "either")):
        item = healing.settlement(test, gm)
        assert item.until is recovery.NEVER and item.settler == who and not item.forfeit
        assert "Apply" in item.control and "Decline" in item.control
    offer = encounters.offer(2, 3, "post")
    assert offer.forfeit and offer.settler == "owner" and offer.until is recovery.NEVER
    for part in (hits.HIT, hits.INJURY):
        item = hits.settlement(test, 2, {1: part, 0: hits.BUY}, ["202"], None)
        assert item.until is recovery.NEVER and item.settler == "owner" and not item.forfeit
        assert "Apply" in item.control and "Decline" in item.control
    shot["variant"] = "rival"
    assert healing.settlement(test, 5).settler == "gm"
    assert hits.settlement(test, 2, {1: hits.HIT}, ["202"], 5).settler == "gm"
    for n in (1, 2):
        item = hits.settlement(test, n, {0: hits.BUY}, ["202"], 5)
        assert item.expired(1001) and not item.expired(999)
        assert bool(item.forfeit) == (n == 1)


def inventory(game):
    kinds, sealed = ({"campaign.unlink"} if game == "eote" else set()), set()
    for folder in ("engine", GAMES[game].app, GAMES[game].rules):
        asked, sites = writers(folder)
        kinds.update(asked)
        sealed.update(sites)
    return sorted(kinds), sorted(sealed)


def check_kinds(db, game, n, owner, *, scanned=None):
    if game == "eote":
        fight_offers()
    kinds, sealed = scanned if scanned is not None else inventory(game)
    sealed = set(sealed)
    assert sealed == ({"moshbot/death.py"} if game == "mosh" else set())
    with one_tx(db, dry=True) as tx:
        policy = contracts._read("housekeeping", tx, n, owner, "404", None, 100)
        assert not sealed or callable(policy.seal)
        role_questions = set()
        for kind in sorted(kinds):
            for user in (("303",) if kind == housekeeping.OFFER else (owner, "303")):
                raw = json.dumps(dict(characters=[n], until=101, asker="roll", data={}))
                key = questions.ask(tx, kind, raw, "opener", user=user, character=n)
                if kind == "campaign.assistant":
                    role_questions.add(key)
        for work in (housekeeping.inspect(tx, n, owner, 100), housekeeping.inspect(tx, n, owner, 100, policy)):
            assert not work.errors, (game, work.errors)
            assert {item.kind for item in work.items} == {"confirm", "attack.action", "attack.option"}
            closed = {kind for _, kind in work.closes}
            assert "campaign.assistant" not in closed and role_questions.isdisjoint(work.follows)
            assert "attack.slot" in closed
            if game == "coc":
                assert {"personal.heal", "therapy.recorded", "roll.effect", "wound", "preview", "table"} <= closed
                assert not {"damage.armour", "rejoin", "rest", "mythos", "san.bout", "con.dying"} & closed
            if game == "im":
                assert "talent_request" in closed
            if game == "mosh":
                assert work.follows


async def check_give_switch(db, path, n, owner):
    from dataclasses import replace
    from types import SimpleNamespace as NS
    from unittest.mock import AsyncMock, patch

    from engine import config, launch
    from engine.discord import decisions, help, replies, sheet_open, sheets, transfer
    from engine.game import resolve
    from engine.storage.connection import using_connection
    from engine.table import transfer as writer
    from engine.text.i18n import render

    game = launch.current()
    settings = config.settings_for(game)
    it = NS(client=NS(db_path=path), user=NS(id=int(owner)), channel_id=501, guild_id=42, data={})

    def card():
        return sheets.draw(it, key="list", listing={"entry": str(n), "category": "live"})[1]

    with (using_connection(path, db), one_tx(db, dry=True) as tx,
          patch.object(replies, "language", return_value="en"),
          patch.object(replies, "private", new_callable=AsyncMock) as private):
        revision, = tx.execute("SELECT revision FROM characters WHERE character_id=?", (n,)).fetchone()
        data = dict(owner=owner, until=10**10, name="Ash", revision=revision)
        key = questions.ask(tx, housekeeping.OFFER, json.dumps(data),
                            "actor", user="404", character=n)
        with patch.dict(config._settings, {game.key: replace(settings, DISCORD_GIVE=True)}):
            declared = resolve(game.help)()
            topic = next(t.key for t in declared.topics if t.giving)
            enabled, _ = help.draw(declared, "en", help.Start(""), topic)
            original = card()
            give = next(b for b in original.children if getattr(b, "label", None) == "Give")
        with patch.dict(config._settings, {game.key: replace(settings, DISCORD_GIVE=False)}):
            off, _ = help.draw(declared, "en", help.Start(""), topic)
            assert "Give in a server channel." in enabled.description
            assert "Give in a server channel." not in off.description
            assert "Finish rolls first" not in off.description
            assert off.description.count(render("give_disabled", "en")) == 1
            assert [b.label for b in card().children] == [b.label for b in original.children if b != give]
            view = sheets.Controls(it)
            for actor in (owner, "404"):
                transfer.inbox_button(tx, view, NS(user=actor, lang="en"))
            assert not view.children
            it.data = dict(component_type=2, custom_id=give.custom_id)
            it.message = NS(components=[NS(children=[give])])
            await sheet_open.restore(it, give.custom_id)
            await transfer.picker(it, character=n)
            await transfer.offer(it, n, NS(id=404))
            await decisions.press(it, path, key, "withdraw")
            assert private.await_count == 4
            assert all(call.args[1] == render("give_disabled", "en") for call in private.await_args_list)
            assert writer.issue(path, n, owner, "404", 42, 501).why.code == "give_disabled"
            assert writer.answer(path, key, owner, "501", "withdraw", "1", "en").why.code == "give_disabled"
            assert questions.is_open(tx, key)
            with patch("time.time", return_value=data["until"]), patch.object(transfer, "grey") as grey:
                with one_tx(tx, dry=True) as trial:
                    _, counts = writer.host_move(path, trial, n, "404")
                    assert counts["offers"] == 0
                await transfer.refresh(it)
                assert not questions.is_open(tx, key)
                grey.assert_not_called()
