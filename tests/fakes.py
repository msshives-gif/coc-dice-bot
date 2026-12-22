"""Shared offline Discord interactions, responses and form helpers."""
from datetime import datetime, timezone
from types import SimpleNamespace

from engine.discord import controls
from engine.storage.generation import BARE_LIMIT, STAMP_WIDTH, Generation

try:
    import discord  # noqa: F401
    HAVE_DISCORD = True
except ImportError:  # pragma: no cover
    HAVE_DISCORD = False

GUILD = 900000000000000001

# Unit fixtures that call callbacks directly skip setup_hook. Full launches replace this.
if controls.active is None:
    controls.active = Generation("offline", 0, datetime.now(timezone.utc))


def all_rows(conn):
    """Include migration records and SQLite counters in the stale-press comparison."""
    return {name: list(map(tuple, conn.execute(f'SELECT * FROM "{name}"')))
            for name, in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def check_controls(view):
    """Inspect the actual payload, including fields nested inside modal labels."""
    if view is None:
        return

    def check(part):
        if "custom_id" in part:
            custom = part["custom_id"]
            assert custom.startswith(controls.active.stamp), "unstamped control"
            assert STAMP_WIDTH < len(custom) <= STAMP_WIDTH + BARE_LIMIT
        if "component" in part:
            check(part["component"])
        for child in part.get("components", ()):
            check(child)

    if isinstance(view, discord.ui.Modal):
        check(view.to_dict())
    else:
        check({"components": view.to_components()})


def fake_thread(channel_id, parent_id, kind=None):
    return SimpleNamespace(id=channel_id, parent_id=parent_id, type=kind or discord.ChannelType.public_thread)


class FakeResponse:
    def __init__(self):
        self.calls = []
        self._done = False

    def is_done(self):
        return self._done

    async def _record(self, kind, *args, **kwargs):
        assert not self._done, "interaction responded to twice"
        check_controls(args[0] if kind == "send_modal" else kwargs.get("view"))
        self._done = True
        self.calls.append((kind, args, kwargs))

    async def send_message(self, *a, **k):
        await self._record("send_message", *a, **k)
        return SimpleNamespace(resource=None)  # Successful callback, without a simulated message.

    async def send_modal(self, modal):
        await self._record("send_modal", modal)

    async def edit_message(self, *a, **k):
        await self._record("edit_message", *a, **k)
        return SimpleNamespace(resource=None)

    async def defer(self, *a, **k):
        await self._record("defer", *a, **k)


class FakeFollowup:
    def __init__(self):
        self.calls = []

    async def send(self, *a, **k):
        check_controls(k.get("view"))
        self.calls.append((a, k))
        return SimpleNamespace(flags=SimpleNamespace(ephemeral=k.get("ephemeral", False)))


def fake_interaction(user_id, guild_id=GUILD, name="Player"):
    return SimpleNamespace(
        user=SimpleNamespace(id=user_id, display_name=name),
        guild_id=guild_id,
        response=FakeResponse(),
        followup=FakeFollowup(),
    )


async def as_discord(callback, interaction, *args):
    """Run a component's or form's callback as discord.py does for a stale screen: StaleScreen raised by the
    callback goes to the on_error of the view or form it belongs to (discord.ui.View._scheduled_task and
    Modal._scheduled_task send every exception there; the shared out-of-date handler is reached that way).
    Any other exception still reaches the test, as before."""
    from engine.errors import StaleScreen
    try:
        await callback(interaction, *args)
    except StaleScreen as e:
        owner = getattr(callback, "__self__", None) or getattr(callback, "parent", None)   # parent: a @button
        if isinstance(owner, discord.ui.Modal):
            await owner.on_error(interaction, e)
        elif isinstance(owner, discord.ui.View):
            await owner.on_error(interaction, e, None)
        else:
            raise


def set_input(text_input, value):
    # TextInput.value is read-only in discord.py; tests set the backing field.
    text_input._value = value
