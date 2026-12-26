"""Shared offline Discord interactions, responses and form helpers."""
from datetime import datetime, timezone
from types import SimpleNamespace

from engine.discord import controls, limits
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


def check_controls(view, args=(), sent=None):
    """Inspect the actual payload, including fields nested inside modal labels, and check it against Discord's
    limits (limits.preflight) together with the content and embeds sent with it."""
    sent = sent or {}
    content = args[0] if args and isinstance(args[0], str) else sent.get("content")
    embeds = [*(sent.get("embeds") or ()), *((sent["embed"],) if sent.get("embed") is not None else ())]
    if isinstance(view, discord.ui.Modal):
        payload = view.to_dict()
        limits.preflight(payload)
    else:
        payload = {"components": view.to_components() if view is not None else []}
        limits.preflight({"content": content if isinstance(content, str) else None,
                          "embeds": [e.to_dict() for e in embeds if hasattr(e, "to_dict")],
                          **payload})
    if view is None:
        return
    if not isinstance(view, discord.ui.Modal):
        # A form-opening menu needs the actual host in announcer.run to restore its defaults.
        from engine.discord.menu_reset import SELECTS, hosts
        for item in view.walk_children():
            if item.type.value not in SELECTS:
                continue
            owner = getattr(item.callback, "parent", None)
            if not getattr(item.callback, "sheet_entry", False) or not hosts(owner, view):
                raise AssertionError(f"menu {item.custom_id!r} on {type(view).__qualname__} does not run through "
                                     "engine/discord/announcer.py::run (set its callback before add_item)")

    def check(part):
        if "custom_id" in part:
            custom = part["custom_id"]
            assert custom.startswith(controls.active.stamp), "unstamped control"
            assert STAMP_WIDTH < len(custom) <= STAMP_WIDTH + BARE_LIMIT
        if "component" in part:
            check(part["component"])
        for child in part.get("components", ()):
            check(child)

    check(payload)


def source_message(it, view, index=0):
    """The wire components on the message at the moment of a press."""
    if getattr(it, "message", None) is None:
        it.message = SimpleNamespace()
    it.message.components = [discord.ActionRow(row) for row in view.to_components()]
    item = view.children[index]
    it.data = dict(custom_id=item.custom_id, component_type=item.type.value)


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
        if kind == "send_modal":
            check_controls(args[0])
        elif kind != "defer":
            check_controls(kwargs.get("view"), args, kwargs)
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
        check_controls(k.get("view"), a, k)
        self.calls.append((a, k))
        return SimpleNamespace(flags=SimpleNamespace(ephemeral=k.get("ephemeral", False)))


def checked_edit(calls):
    """An ``edit_original_response`` (or a message's ``edit``) that records its payload and checks it against
    Discord's limits like every other reply. A test that needs another may replace it."""
    async def edit(*a, **k):
        check_controls(k.get("view"), a, k)
        calls.append(k)
        return SimpleNamespace(id=None, flags=SimpleNamespace(ephemeral=True))
    return edit


def with_edits(it):
    it.edited = []
    it.edit_original_response = checked_edit(it.edited)
    return it


def visible_reply(it):
    """Screen or private notice for UI assertions. Timing tests use response.calls and edited directly."""
    first = it.response.calls[0]
    if first[0] != "defer":
        return first
    if it.edited:
        payload = it.edited[-1]
        if payload.get("embed") or payload.get("view") or not first[2].get("thinking"):
            return "edit_message", (), payload
        return "send_message", (payload.get("content"),), dict(payload, ephemeral=first[2]["ephemeral"])
    args, fields = it.followup.calls[0]
    return "send_message", args, fields


def fake_interaction(user_id, guild_id=GUILD, name="Player"):
    return with_edits(SimpleNamespace(
        id=next(_editor_ids), user=SimpleNamespace(id=user_id, display_name=name),
        guild_id=guild_id,
        response=FakeResponse(),
        followup=FakeFollowup(),
    ))


def editor_press(it, callback, path, channel=900):
    """Supply the real private post, actor, channel and request ID for a shared confirmation."""
    from engine.discord import confirm, sheet_editor
    parent = getattr(callback, "parent", None)
    if isinstance(parent, (confirm.Decision, sheet_editor.EditorView)) or hasattr(parent, "roll_button"):
        it.client = SimpleNamespace(db_path=path)
        it.channel_id = getattr(it, "channel_id", None) or channel
        it.id = getattr(it, "id", None) or next(_editor_ids)
        button = next((item for item in parent.children if item.callback is callback), None)
        if button:
            on_private_button(it, button)
    return it


_editor_ids = iter(range(7000000, 8000000))


async def press_offer(button, it):
    it.type = discord.InteractionType.component
    it.data = dict(custom_id=button.custom_id, component_type=2)
    await button.callback(it)


async def submit_offer(modal, it, **values):
    it.type = discord.InteractionType.modal_submit
    it.data = dict(custom_id=modal.custom_id, components=[
        dict(type=4, custom_id=k, value=v) for k, v in values.items()])
    await modal.on_submit(it)


def on_private_button(it, button):
    """A live press on a private question, including the components Discord returns with it."""
    it.type = discord.InteractionType.component
    it.data = dict(custom_id=button.custom_id, component_type=2)
    it.message = SimpleNamespace(flags=SimpleNamespace(ephemeral=True),
                                 components=[discord.ActionRow(row) for row in button.view.to_components()])
    return it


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
