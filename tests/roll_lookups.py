"""Exercise full replies against an invented four-game installation."""
from contextlib import closing, nullcontext
import sqlite3
from types import SimpleNamespace
from unittest.mock import patch


async def check(client):
    import discord
    from engine import launch
    from engine.discord import report, replies
    from engine.storage.connection import get_conn, install_functions
    from engine.storage.one_tx import one_tx
    from engine.table import journal, shown_ids, test_sets
    from engine.text.i18n import render
    from tests.fakes import fake_interaction
    from tests.test_shown_ids import GAMES, insert

    def interaction(channel=2, access=None):
        it = fake_interaction(744)
        it.type = discord.InteractionType.application_command
        it.channel_id, it.client, it.locale = channel, client, "en-US"
        it.extras = {"routed_game": game.key}
        if access is not None:
            permissions = SimpleNamespace(view_channel=access, read_message_history=True)
            room = SimpleNamespace(permissions_for=lambda user: permissions)
            it.guild = SimpleNamespace(get_channel_or_thread=lambda n: room if n == 2 else None)
        return it

    async def ask(command, channel=2, access=None, **params):
        it = interaction(channel, access)
        root, *sub = command.split()
        cmd = client.game_commands[game.key].roots[root]
        if sub:
            cmd = cmd.get_command(sub[0])
        args = (cmd.binding, it) if cmd.binding else (it,)
        await cmd.callback(*args, **params)
        assert not it.followup.calls and not it.edited
        (kind, args, fields), = it.response.calls
        assert fields["ephemeral"] and not fields.get("view") and not fields.get("embed")
        if "file" in fields:
            attachment = fields["file"]
            fields["file"] = (attachment.filename, attachment.fp.getvalue())
        return kind, args, fields

    for game in client.started.values():
        with launch.using(game), get_conn(client.db_path) as db:
            with one_tx(db) as tx:
                rules = next(g for g in GAMES if g.key == game.key)
                # A private roll predating migration 020 still has its old number.
                old = SimpleNamespace(allocate=lambda tx, visibility: None)
                with patch.object(test_sets, "shown_ids", old), patch.object(journal, "shown_ids", old):
                    legacy = insert(tx, rules, "private")
                with patch.object(shown_ids, "_source", return_value="abc123"):
                    insert(tx, rules, "concealed")
                public = int(shown_ids.shown(tx, insert(tx, rules, "public")))
                if game.key == "mosh":
                    tx.execute("""INSERT INTO tests(request,roller,character_id,subject,label,channel,rules_version,
                                  created_at,visibility,shown_id) VALUES ('c','1',77,'save','save','2',1,1,'sealed','beef00')""")

            async def compare(cmd, **kw):
                async def call(**options):
                    if cmd != "report":
                        return await ask(cmd, **kw, **options)
                    # Filing allocates a ticket. Compare replies at the same starting state.
                    with closing(sqlite3.connect(":memory:")) as copy, \
                            patch.object(report, "get_conn", return_value=nullcontext(copy)):
                        copy.row_factory = sqlite3.Row
                        install_functions(copy, ":memory:")
                        db.backup(copy)
                        return await ask(cmd, **kw, **options)
                key = "number" if cmd == "extended edit" else "roll"
                missing = await call(**{key: 99})
                attempts = [{key: legacy}, dict(code="ffffaa"), dict(code="bad"), dict(code=" #ABC123 "),
                            dict(code="abc123", channel=3, access=True)]
                if game.key == "mosh":
                    attempts.append(dict(code="beef00"))
                if game.key != "coc":
                    attempts.extend([{key: public, "channel": 3}, {key: public, "channel": 3, "access": False}])
                for options in attempts:
                    assert await call(**options) == missing, (game.key, cmd, options)
                if cmd == "rolls" and game.key != "coc":
                    elsewhere = await call(roll=public, channel=3, access=True)
                    assert elsewhere[1] == (render("jr_channel"),)

            await compare("rolls")
            if game.key == "im":
                with patch.object(shown_ids, "resolve", side_effect=AssertionError("task access comes first")):
                    await compare("extended edit", task=999, action="exclude")
            if game.key == "coc":
                await compare("report", text="Missing example")

                async def failed():
                    raise OSError("send failed")

                it = interaction()
                it.locale = "zh-CN"
                with patch.object(replies, "shown_ids") as references:
                    references.shown.side_effect = sqlite3.OperationalError("database is locked")
                    await replies.committed(it, failed(), number=legacy)
                    await replies.settle(it)
                    references.shown.assert_called_once()
                (_, args, fields), = it.response.calls
                assert args == (render("delivery_failed", "zh"),) and fields["ephemeral"]
                assert not it.followup.calls
