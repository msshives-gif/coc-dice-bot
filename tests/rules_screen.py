"""Drive the Keeper's real Console and the campaign controls with fresh interactions."""
from tests.fakes import visible_reply


async def retry_numbers(client):
    """Use each game's real audience and private page, with invented numbers on the two without any."""
    from contextlib import ExitStack
    from unittest.mock import patch

    import discord
    from engine import launch
    from engine.discord import campaign_rules as ui
    from engine.discord.campaign_screen import Context
    from engine.storage.connection import get_conn
    from engine.table import campaign_rules as model
    from engine.table.roster import roster
    from tests.fakes import fake_interaction, on_private_button

    def click():
        it = fake_interaction(7, guild_id=81)
        it.client, it.channel_id, it.locale = client, 3981, None
        it.extras = {"routed_game": key}
        it.type = discord.InteractionType.component
        return it

    async def open_box(button):
        it = on_private_button(click(), button)
        await button.callback(it)
        (kind, args, _), = it.response.calls
        assert kind == "send_modal"
        return args[0]

    async def submit(form, text):
        it = on_private_button(click(), button)
        it.type = discord.InteractionType.modal_submit
        form.raw._value = text
        await form.on_submit(it)
        assert not it.followup.calls and not it.edited
        (reply,) = it.response.calls
        return reply

    for key in ("coc", "im", "eote"):
        with launch.using(client.started[key]), ExitStack() as stack:
            ctx = Context(client.db_path, 7, 81, "en", 3981)
            with get_conn(ctx.db_path) as db:
                cid = roster(db).create(7, "Test numbers").id
            original = click()
            await ui.show(original, ctx, cid)
            page = visible_reply(original)[2]["view"]
            if key != "coc":
                assert not page.numbers
                fields = (model.Switch("count", "cr_rolls", "rolls", "number", (), low=1, high=5),
                          model.Switch("cap", "cr_join", "join", "number", (0, 10, 25), low=0, high=25))
                spec = model.Rules(fields, lambda *args: model.Check())
                values = {"count": 1, "cap": 10}
                fixture = stack.enter_context(patch.object(ui, "model", wraps=model))
                fixture.rules.return_value = spec
                fixture.saved.return_value = model.Draft(1, values, values)
                original = click()
                await ui.show(original, ctx, cid)
                page = visible_reply(original)[2]["view"]
            first, second, allowed = (("critical_max", "skill_cap", "0, 30–200") if key == "coc"
                                      else ("count", "cap", "0, 10, 25"))
            button = next(b for b in page.children if getattr(b, "label", None) == "Numbers…")
            box = await open_box(button)
            for bad in ("-5", "1", "201", "＋999", "abc"):
                typed = f"  {first}: 03\n\n# keep this\n{second}: {bad}\n"
                kind, args, fields = await submit(box, typed)
                assert kind == "send_message" and fields["ephemeral"] and not fields.get("view")
                assert len(args[0]) < 150 and "Line 4" in args[0] and "Numbers…" in args[0]
                assert ("whole number" if bad == "abc" else allowed) in args[0]
                box = await open_box(button)
                assert box.raw.default == typed
            kind, _, fields = await submit(box, f"{first}: 3\n{second}: 0")
            assert kind == "edit_message" and fields["view"].draft.values[first] == 3
            new = next(b for b in fields["view"].children if getattr(b, "label", None) == "Numbers…")
            # Another submission from the old edition must hand the unused text back privately.
            kind, args, fields = await submit(box, f"{first}: 4")
            assert kind == "send_message" and fields["ephemeral"]
            assert args[0].replace(r"\_", "_").count(f"> One value per line · {first}: 4") == 1, args[0]
            assert "abc" not in (await open_box(new)).raw.default


def press(case, it, call, label, values=None):
    it.client = case.bot
    view = call[2]["view"]
    item = view.children[label] if isinstance(label, int) else next(c for c in view.children if getattr(c, "label", None) == label)
    if values is not None:
        item._values = values
    case.arun(item.callback(it))
    return visible_reply(it)


def options(case, it, *, ruleset=None, save=True, **changes):
    from tests.test_pulp_discord_play import it as new

    def fresh():
        other = new(it.user.id, it.channel_id)
        other.guild_id, other.client = it.guild_id, case.bot
        return other

    cog = getattr(case, "keeper_cog", None) or case.keeper
    it.client = case.bot
    case.arun(cog.panel.callback(cog, it))
    call = press(case, fresh(), visible_reply(it), "Rules")
    if ruleset:
        call = press(case, fresh(), call, 0, [ruleset])
    menu = call[2]["view"].children[1]
    keys = {o.value[2:] for o in menu.options}
    if keys.intersection(changes):
        ticks = [o.value for o in menu.options if changes.get(o.value[2:], o.default)]
        call = press(case, fresh(), call, 1, ticks)
    numbers = [f"{k}: {v}" for k, v in changes.items() if k not in keys]
    if numbers:
        form = press(case, fresh(), call, "Numbers…")[1][0]
        form.raw._value = "\n".join(numbers)
        submit = fresh()
        case.arun(form.on_submit(submit))
        call = visible_reply(submit)
    if save and call[2].get("view") and not call[2]["view"].children[-2].disabled:
        call = press(case, fresh(), call, "Save")
        if getattr(call[2]["view"].children[0], "label", None) == "Confirm":
            call = press(case, fresh(), call, "Confirm")
    return call
