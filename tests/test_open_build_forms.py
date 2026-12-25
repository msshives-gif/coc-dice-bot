"""A live helper form can outlast the shared card it came from."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.fakes import HAVE_DISCORD, all_rows, fake_interaction, set_input, visible_reply
from tests.helpers import prepared_db


@pytest.mark.skipif(not HAVE_DISCORD, reason="discord.py not installed")
def test_held_helper_forms_return_only_the_host_warning_and_the_submitters_entries():
    from apps.discord_bot.creation.characteristic_methods import MethodPreview
    from apps.discord_bot.creation.points_views import preview_screen
    from apps.discord_bot.posts.panels import Ctx
    from cocbot.mechanics.methods import POINT_BUY
    from cocbot.occupations.service import CreationService
    from engine.discord.open_build import Card
    from engine.storage import builds
    from engine.storage.connection import get_conn
    from engine.storage.one_tx import one_tx

    def helper(item):
        it = fake_interaction(222, guild_id=1)
        it.client, it.channel_id, it.message = SimpleNamespace(db_path=path), 12, message
        it.data = dict(custom_id=item.custom_id)
        return it

    async def hold(view, value):
        card = Card(builds.read(conn, inv.id), "en", message=message)
        card.bind(view)
        it = helper(view.edit_button)
        await view.edit_button.callback(it)
        _, (edit,), _ = visible_reply(it)
        set_input(edit.box, value)
        return edit

    async def exercise():
        method = MethodPreview(ctx, inv, POINT_BUY, "60 55 65 50 40 70 50 70", inv.rev).attach()
        _, points = preview_screen(ctx, inv.id, "interest", text="Climb: 10")
        for transition, warning in (("revision", "changed from another screen"), ("reopen", "Sharing is set to <#12>"),
                                    ("stop", "Sharing is off"), ("move", "This screen expired")):
            edits = (await hold(method, "**55** 60"), await hold(points, "Climb: **23**"))
            with one_tx(conn) as tx:
                if transition == "revision":
                    tx.execute("UPDATE characters SET revision=revision+1 WHERE character_id=?", (inv.id,))
                else:
                    tx.execute("DELETE FROM open_builds WHERE character_id=?", (inv.id,))
                    if transition != "stop":
                        share(tx, 98765 if transition == "move" else 12, transition)
            before = all_rows(conn)
            for edit, escaped in zip(edits, (r"\*\*55\*\* 60", r"Climb: \*\*23\*\*")):
                it = helper(edit)
                await edit.on_submit(it)
                _, (text,), fields = visible_reply(it)
                assert fields["ephemeral"] and not fields.get("view")
                assert warning in text and "98765" not in text
                assert (f"/character edit investigator:{inv.id}" in text) == (transition != "move")
                assert text.endswith("This press saved nothing.\nYour unsaved entries\n" + escaped)
                assert all_rows(conn) == before
            if transition == "stop":
                with one_tx(conn) as tx:
                    share(tx, 12, "again")

    def share(tx, channel, run):
        builds.start(tx, inv.id, ctx.owner_id, 1, channel, run)
        tx.execute("UPDATE open_builds SET message='40' WHERE character_id=?", (inv.id,))

    with prepared_db(in_memory=True) as (path, _), get_conn(path) as conn:
        message = SimpleNamespace(id=40, edit=AsyncMock())
        ctx = Ctx(path, 111, 1, channel_id=12)
        svc = CreationService(conn)
        inv = svc.investigators.create(ctx.owner_id, "Ada")
        svc.set_occupation(ctx.owner_id, inv.id, "accountant")
        inv = svc.investigators.get(ctx.owner_id, inv.id)
        with one_tx(conn) as tx:
            share(tx, 12, "original")
        asyncio.run(exercise())
