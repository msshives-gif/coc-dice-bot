"""Shared offline Discord interactions, responses and form helpers."""
from types import SimpleNamespace

try:
    import discord  # noqa: F401
    HAVE_DISCORD = True
except ImportError:  # pragma: no cover
    HAVE_DISCORD = False

GUILD = 900000000000000001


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
    from cocbot.errors import StaleScreen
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
