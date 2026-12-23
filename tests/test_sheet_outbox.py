"""Structural coverage of the write boundary and each Discord entry point."""
import asyncio
import re
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from engine.storage.connection import get_conn
from engine.storage.requests import request, typed
from tests.helpers import fresh_db, prepared_db
from tests.test_pulp_discord_play import ALICE, TABLE, LOUNGE, heroes, it
from tests.fakes import HAVE_DISCORD

if HAVE_DISCORD:
    from engine.discord import announcer
    from engine.discord.bot import GameBot, register_commands


def test_sheet_writes_have_triggers():
    # Inspect the installed schema, including columns reached by dynamic UPDATEs.
    # Only drafts use allocations and creation inputs. An INSERT of a new hero,
    # copy and deletion of an archived hero aren't edits.
    creation = {"creation_step", "creation_campaign_id", "creation_validated", "skill_point_stat",
                "creation_talents", "core_pending", "char_rolls", "creation_notes", "experience_package",
                "experience_json", "experience_san", "age_band", "imported_sheet", "quick_skills", "occupation_id"}
    metadata = {"investigator_id", "character_id", "owner", "revision", "status", "status_before_archive", "created_at",
                "campaign_id", "from_campaign_id", "added_by", "removed_by", "state_source", "carried",
                "carried_at", "detail", "added_at", "updated_at", "archived_at", "rev", "source", "roll_id", "kind"}
    drafts = {"investigator_quick_values", "investigator_occupation_picks", "investigator_skill_points"}
    errors = []
    with closing(fresh_db()) as conn:
        tables = {name for name, in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
                  if name.startswith("investigator") or name in ("campaign_conditions", "carried_marks", "coc_sheets", "characters")}
        triggers = dict(conn.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger'"))
        files = [p for folder in ("cocbot", "apps", "engine", "data/sql") for p in Path(folder).rglob("*")
                 if p.suffix in (".py", ".sql")]
        for table in tables - drafts:
            for op in (("UPDATE",) if table in ("coc_sheets", "characters") else ("INSERT", "UPDATE", "DELETE")):
                sql = triggers.get(f"sheet_{table}_{op}", "")
                missing = set()
                if "sheet_write(" not in sql:
                    missing.add(table)
                else:
                    for _, column, *_ in conn.execute(f"PRAGMA table_info({table})"):
                        sides = ("NEW",) if op == "INSERT" else ("OLD",) if op == "DELETE" else ("OLD", "NEW")
                        if column not in creation | metadata:
                            if any(f"{side}.{column}," not in sql.replace(")", ",") for side in sides):
                                missing.add(column)
                for field in missing:
                    pattern = re.compile(rf"\b{field}\b", re.I)
                    locations = [f"{p}:{n}" for p in files for n, line in
                                 enumerate(p.read_text(encoding="utf8").splitlines(), 1) if pattern.search(line)]
                    errors.append(f"{op} {table}.{field} bypasses sheet_outbox at {locations[:10]}")
    assert not errors, "\n".join(errors)


def test_finished_editor_saves_and_refreshes_inside_and_outside_a_campaign():
    pytest.importorskip("discord")
    from apps.discord_bot.posts.panels import Ctx
    from apps.discord_bot.sheet.editor_views import SkillModal, render_panel
    from tests.fakes import set_input
    from tests.test_pulp_discord_play import GUILD, masks

    async def edit(path, iid, channel, value):
        ctx = Ctx(path, ALICE, GUILD, channel_id=channel)
        _, panel = render_panel(ctx, iid)
        form = SkillModal(ctx, panel.inv)
        set_input(form.skill_input, "Cthulhu Mythos")
        set_input(form.value_input, str(value))
        submit = it(ALICE, channel)
        await form.on_submit(submit)
        (kind, _, updated), = submit.response.calls
        assert kind == "edit_message" and updated["view"].inv.skills["cthulhu_mythos"] == value
        ((line,), options), = submit.followup.calls
        assert "Cthulhu Mythos" in line and not options.get("ephemeral")
        if channel == TABLE:
            assert "history #" in updated["content"] and "Keeper" in updated["content"]

    with prepared_db(heroes) as (path, ids):
        asyncio.run(edit(path, ids[0], LOUNGE, 4))
        with get_conn(path) as db:
            masks(db, ids[0])
        asyncio.run(edit(path, ids[0], TABLE, 92))


def test_all_interactions_and_recovery():
    discord = pytest.importorskip("discord")
    from apps.discord_bot.campaigns.campaign_cog import CampaignCog
    from apps.discord_bot.keeper.keeper_cog import KeeperCog
    from apps.discord_bot.sheet.characters_cog import CharacterCog
    from apps.discord_bot.play.luck.pulp_cog import PulpCog

    async def exercise(path, iid):
        bot = GameBot(path)
        for cls in (CharacterCog, CampaignCog, KeeperCog, PulpCog):
            await bot.add_cog(cls(bot, path))
        register_commands(bot)

        async def edit(interaction):
            with get_conn(path) as db, db:
                db.execute("UPDATE coc_sheets SET luck=luck-1 WHERE investigator_id=?", (iid,))
                db.execute("UPDATE coc_sheets SET gear='rope' WHERE investigator_id=?", (iid,))

        @bot.tree.command(name="edit")
        async def command(interaction):
            await edit(interaction)

        class Controls(announcer.View):
            @discord.ui.button(label="edit")
            async def button(self, interaction, button):
                await edit(interaction)

        class Form(announcer.Modal, title="edit"):
            async def on_submit(self, interaction):
                await edit(interaction)

        controls = Controls()
        select = discord.ui.Select(options=[discord.SelectOption(label="one")])  # Discord refuses an empty menu
        select.callback = edit
        controls.add_item(select)
        for n, callback in enumerate((command.callback, controls.button.callback, select.callback, Form().on_submit)):
            interaction = it(ALICE, TABLE if n == 0 else LOUNGE)
            await callback(interaction)
            (kind, (line,), kw), = interaction.response.calls
            assert kind == "send_message" and not kw.get("ephemeral")
            assert kw["allowed_mentions"].to_dict() == {"parse": []}
            assert line.startswith(f"**Ada** · Luck {50-n} → {49-n} of 99 (-1)")
            assert ("Gear — → rope" in line) == (n == 0)
            assert not interaction.followup.calls
        with get_conn(path) as db:
            assert db.execute("SELECT channel_id FROM sheet_outbox WHERE interaction_id=?",
                              (str(interaction.id),)).fetchone()[0] == str(LOUNGE)

        async def fail(interaction):
            await edit(interaction)
            with get_conn(path) as db, db:
                db.execute("UPDATE characters SET name='never' WHERE character_id=?", (iid,))
                raise ValueError("after commit")

        interaction = it(ALICE)
        with pytest.raises(ValueError):
            await announcer.run(interaction, fail, interaction)
        assert "Luck 46 → 45" in interaction.response.calls[0][1][0]
        with request(ALICE, TABLE, None):
            await edit(it(ALICE))
        late = it(ALICE, TABLE)
        await announcer.sweep(path, it=it(ALICE, LOUNGE))
        await announcer.sweep(path, it=late)
        await announcer.sweep(path, it=late)
        assert "Late · **Ada** · Luck 45 → 44" in late.response.calls[0][1][0]
        assert not late.followup.calls
        refused = it(ALICE)
        refused.response.send_message = AsyncMock(side_effect=[PermissionError(), SimpleNamespace(resource=None)])
        await command.callback(refused)
        assert refused.response.send_message.call_args.kwargs["ephemeral"]
        with get_conn(path) as db:
            assert db.execute("SELECT delivery FROM sheet_outbox ORDER BY id DESC").fetchone()[0] == "private"
        async def rich(interaction):
            await edit(interaction)
            await announcer.post(interaction, "Ruling", controls)

        public = it(ALICE)
        await announcer.run(public, rich, public)
        assert public.response.calls[0][2]["view"] is controls
        assert "Luck 43 → 42" in public.response.calls[0][1][0]
        assert not public.followup.calls

        async def secret(interaction):
            typed("a private reason", quiet=True)
            await edit(interaction)
            await announcer.post(interaction)

        private = it(ALICE)
        await announcer.run(private, secret, private)
        assert private.response.calls[0][2]["ephemeral"]
        assert "Luck 42 → 41" in private.response.calls[0][1][0]
        assert not private.followup.calls

        async def elsewhere(interaction):
            await edit(interaction)
            other = SimpleNamespace(channel=SimpleNamespace(id=TABLE))
            changes = announcer.Receipt(message=other)
            assert not changes.text
            changes.claim()

        other = it(ALICE, LOUNGE)
        await announcer.run(other, elsewhere, other)
        assert "Luck 41 → 40" in other.response.calls[0][1][0]
        with request(ALICE, TABLE, None):
            await edit(it(ALICE))
        channel = SimpleNamespace(send=AsyncMock())
        startup = SimpleNamespace(get_channel=lambda cid: channel if cid == TABLE else None)
        await announcer.sweep(path, bot=startup)
        await announcer.sweep(path, bot=startup)
        channel.send.assert_awaited_once()
        assert channel.send.call_args.args[0] == "Late · **Ada** · Luck 40 → 39 of 99 (-1)"
        with get_conn(path) as db:
            assert [tuple(r) for r in db.execute(
                "SELECT delivery,late FROM sheet_outbox ORDER BY id DESC LIMIT 4"
            )] == [("public", 1), ("public", 0), ("quiet", 0), ("claimed", 0)]
        # A private roll's change is visible. Neither private notes nor History
        # reasons are inputs to the public renderer.
        async def concealed(interaction):
            with get_conn(path) as db, db:
                db.execute("UPDATE coc_sheets SET notes='keeper only',char_pow=60 WHERE investigator_id=?", (iid,))
                db.execute("UPDATE coc_sheets SET luck=38 WHERE investigator_id=?", (iid,))
            await interaction.response.send_message("secret check 01", ephemeral=True)

        hidden = it(ALICE)
        await announcer.run(hidden, concealed, hidden)
        ((body,), options), = hidden.followup.calls
        assert not options.get("ephemeral")
        assert "Luck 39 → 38" in body and "POW" in body
        assert "secret check" not in body and "keeper only" not in body
        await bot.close()

    with prepared_db(heroes) as (path, ids):
        asyncio.run(exercise(path, ids[0]))
