"""Discord inputs and proof of published control identities. No engine or launch imports."""
from collections import deque
from contextvars import ContextVar
from copy import deepcopy
import sys
from types import SimpleNamespace
from unittest.mock import patch

LOCALE = "en-US"
WHEN = "2026-01-15T12:00:00+00:00"
APPLICATION = 432


def user(uid):
    return dict(id=str(uid), username="User", discriminator="0", avatar=None)


def restrict(channel, uid):
    """Cold guild cache. The named member exists but cannot view this room."""
    async def lookup(user):
        return SimpleNamespace(id=user)

    channel.guild = SimpleNamespace(fetch_member=lookup)
    channel.permissions_for = lambda person: SimpleNamespace(view_channel=person.id != uid)


def member(permissions=0):
    return dict(roles=[], joined_at=WHEN, deaf=False, mute=False, flags=0, permissions=str(permissions))


def place(channel, kind=0, parent=None):
    obj = dict(id=str(channel), name="table", position=0, type=kind, permissions="0")
    if parent is not None:
        obj["parent_id"] = str(parent)
    if kind in (10, 11, 12):
        obj.update(owner_id="7", message_count=0, member_count=1, thread_metadata=dict(
            archived=False, auto_archive_duration=60, archive_timestamp=WHEN))
    return obj


def location(channel):
    return place(channel.id, channel.type.value, getattr(channel, "parent_id", None))


def payload(iid, kind, data, channel, *, guild=81, actor=7, permissions=0, message=None):
    packet = dict(id=str(iid), application_id=str(APPLICATION), type=kind, token="offline", version=1,
                  locale=LOCALE, attachment_size_limit=8388608, guild_id=str(guild), channel_id=channel["id"],
                  channel=channel, member=dict(member(permissions), user=user(actor)), data=data)
    if message is not None:
        mid, rows, private = message
        packet["message"] = dict(id=str(mid), channel_id=channel["id"], author=dict(user(APPLICATION), bot=True),
                                 content="", timestamp=WHEN, edited_timestamp=None, type=0, mention_everyone=False,
                                 mentions=[], mention_roles=[], attachments=[], embeds=[], pinned=False, tts=False,
                                 flags=64 if private else 0, components=rows)
    return packet


def command(qualified, options=(), resolved=None):
    name, *parts = qualified.split()
    children = list(options)
    for index, part in enumerate(reversed(parts)):
        children = [dict(type=2 if index else 1, name=part, options=children)]
    return dict(name=name, type=1, id="83", options=children, resolved=resolved or {})


def merged_options(root, path, focus=None, **values):
    """Use the published types, including merged integer switches."""
    for part in path.split()[1:]:
        root = next(o for o in root["options"] if o["name"] == part)
    types = {p["name"]: p["type"] for p in root["options"]}
    return [dict(name=k, value=v, type=types[k], focused=k == focus) for k, v in values.items()]


def qualify(data):
    names = [data["name"]]
    while (opts := data.get("options")) and opts[0]["type"] in (1, 2):
        data = opts[0]
        names.append(data["name"])
    return " ".join(names)


def slash(leaf, values, focus, attachments):
    params = {p.display_name: p.type.value for p in leaf.parameters}
    resolved, options = {}, []
    for name, value in values.items():
        if value is None:
            continue
        if not focus:
            name = next(p.display_name for p in leaf.parameters if p.name == name)
        kind = params[name]
        if kind in (6, 9):
            value = str(value.id)
            resolved.setdefault("users", {})[value] = user(value)
            resolved.setdefault("members", {})[value] = member()
        elif kind == 7:
            obj = location(value)
            obj["guild_id"] = str(value.guild_id)
            value = obj["id"]
            resolved.setdefault("channels", {})[value] = obj
        elif kind == 11:
            aid = str(len(attachments) + 1)
            url = "https://offline.invalid/" + aid
            attachments[aid] = value
            resolved.setdefault("attachments", {})[aid] = dict(
                id=aid, filename=value.value, size=len(value.data), url=url, proxy_url=url)
            value = aid
        else:
            value = getattr(value, "value", value)
        options.append(dict(name=name, type=kind, value=value))
        if name == focus:
            options[-1]["focused"] = True
    return command(leaf.qualified_name, options, resolved)


def equal_id(separate, mixed, marker):
    return bool(separate and mixed and separate.startswith("!") and mixed.startswith(marker)
                and separate[1:] == mixed[1:])


def upload(commands):
    """Strip only offline_game.payload's extra checks and nested permission metadata."""
    def strip(c, root=False):
        c.pop("checks", None)
        if not root:
            del c["default_member_permissions"], c["dm_permission"]
        for child in c["options"]:
            if child["type"] in (1, 2):
                strip(child)
    result = deepcopy(commands)
    for command in result:
        strip(command, root=True)
    return result


def link_read(owner, row):
    """Recognize only the link lookup by the channel resolver, the link writer or the notice recheck."""
    from engine.discord import post_views, resolver
    from engine.storage import campaigns

    frame = sys._getframe(1)
    while frame:
        if frame.f_code is resolver.read.__code__:
            caller = frame.f_back
            if (frame.f_locals["query"] is campaigns.active_links and frame.f_locals["game"] is owner
                    and caller.f_code is resolver.active_links.__code__):
                if caller.f_back.f_code in (resolver.guard_link.__code__, post_views._check_notice.__code__):
                    return link_trace(row, *frame.f_locals["args"])
                if caller.f_back.f_code is resolver.resolve.__code__:
                    it = caller.f_locals["it"]
                    return link_trace(row, *resolver.location(it))
            break
        frame = frame.f_back


def link_trace(row, here, parent):
    """Record only whether each expanded statement matches. Never log SQL or its values."""
    def literal(value):
        return "NULL" if value is None else "'" + value.replace("'", "''") + "'"

    expected = ["PRAGMA busy_timeout=0",
                "SELECT l.channel_id, l.campaign_id, r.name FROM campaign_links l "
                "JOIN campaign_records r USING(campaign_id) WHERE l.channel_id IN "
                f"({literal(here)}, {literal(parent)}) AND r.status='active'"]
    seen = []
    row.setdefault("link_statements", []).append(seen)

    def trace(sql):
        seen.append(bool(expected) and " ".join(sql.split()) == expected.pop(0))
    return trace


def violation(row):
    """Check attribution at capture time and independently when reading back the log."""
    key, routed = row["game"], row["routed"]
    raw = row["type"] in ("message_delete", "message_delete_bulk")
    separate = row.get("separate")
    if not raw and (separate or routed) != key:
        return "wrong route"
    owner = key if raw else separate or routed
    if any(context != owner for context in row["outbound"]):
        return "wrong sender"
    if row.get("link_statements", []) != [[True, True] for o in row["opens"] if o[3] in ("link", "resolver")]:
        return "unexpected link query"
    for file, context, mode, phase in row["opens"]:
        routing = not separate and row["type"] in (2, 4) and phase == "resolver" and mode == "ro"
        if phase == "link" and not separate and routed and mode == "ro" and file != routed:
            routing = True
        if file in (None, "other", "store") or file != context or not routing and file != owner:
            return "cross-game open"
    if any(file != owner for file, _, _ in row["writes"]):
        return "cross-game write"


def interleave(scenarios):
    """Indices of each game's steps. At most one scenario per round can need a new client."""
    todo = {key: deque(enumerate(steps)) for key, steps in scenarios.items() if steps}
    while todo:
        for key in list(todo):
            index, step = todo[key][0]
            action = step["input"]
            if len(todo) > 1 and (action.get("restart") or action.get("replace")):
                continue
            yield key, index
            todo[key].popleft()
            if not todo[key]:
                del todo[key]
        if len(todo) > 1 and all(q[0][1]["input"].get("restart") or q[0][1]["input"].get("replace")
                                     for q in todo.values()):
            raise ValueError("two restarts in one round")


current = ContextVar("offline_request", default=None)


class Shutdown(BaseException):
    """The simulated process stops just before a public send."""


def outbound(request=None):
    from engine import launch
    if request := request or current.get():
        game = launch.peek()
        request.row["outbound"].append(game.key if game else None)
        # Record only code locations. They distinguish e.g. a live press from
        # recovery and a menu redraw from an ordinary response without reply text.
        frame = sys._getframe(1)
        calls = []
        while frame and len(calls) < 10:
            module = frame.f_globals.get("__name__", "")
            if module.startswith(("engine.", "apps.")):
                calls.append(f"{module.rsplit('.', 1)[-1]}.{frame.f_code.co_name}:{frame.f_lineno}")
            frame = frame.f_back
        request.row.setdefault("calls", []).append(calls)


class Endpoint:
    """Wrap the step's recorder, including any transient refusal or nested delivery."""
    _timed = True  # Small synthetic IDs cannot be used to measure gateway delay.

    def __init__(self, original):
        self.original = original
        self.request = current.get()  # Game-free replies schedule with an empty Context.

    def __getattr__(self, name):
        method = getattr(self.original, name)
        if name not in ("send_message", "send_modal", "defer", "send", "edit_message", "autocomplete"):
            return method

        async def call(*args, **kwargs):
            outbound(current.get() or self.request)
            if self.request.stop == "interrupt" and self.request.stopped:
                raise OSError("delivery interrupted")
            if name in ("send", "send_message") and not kwargs.get("ephemeral"):
                stop_delivery()
            return await method(*args, **kwargs)
        return call


def stop_delivery():
    if (request := current.get()) and request.stop:
        request.stopped = True
        if request.stop == "interrupt":
            raise OSError("delivery interrupted")
        raise Shutdown


def transport(stack):
    import discord
    from engine.discord import delivery

    class Message(discord.Message):
        """Keep discord.py's parsed edition. Send only mutations to the recorder."""
        def __init__(self, **kw):
            super().__init__(**kw)
            self.post = getattr(current.get().fake, "message", None)
            self.sent_at = discord.utils.parse_time(kw["data"]["timestamp"])

        @property
        def created_at(self):
            return self.sent_at

        async def edit(self, **kw):
            return await self.post.edit(**kw)

        async def delete(self, **kw):
            outbound()
            return await self.post.delete(**kw)

    stack.enter_context(patch.object(discord.interactions, "Message", Message))

    # Five-digit fixture IDs have no timestamp bits. Let discord.py calculate
    # webhook expiry from the issuing step, even on a much later press.
    stack.enter_context(patch.object(discord.Interaction, "created_at",
                                     property(lambda it: it.response.request.issued)))

    def original(method):
        async def call(it, *args, **kwargs):
            outbound()
            # A later request can edit a previous interaction's own reply.
            return await getattr(it.response.request.fake, method)(*args, **kwargs)
        return call

    async def read(attachment, **kwargs):
        return await current.get().attachments[str(attachment.id)].read()

    async def member_lookup(guild, uid):
        raise OSError("offline")

    async def send(channel, *args, **kwargs):
        fake = current.get().fake
        target = getattr(fake, "channel", None)
        if not hasattr(target, "send"):
            target = current.get().it.client.get_channel(channel.id)
        if target:
            return await target.send(*args, **kwargs)
        return await Endpoint(fake.followup).send(*args, **kwargs)

    def partial(channel, message_id):
        fake = current.get().fake
        target = getattr(fake, "channel", None)
        if not hasattr(target, "get_partial_message"):
            target = current.get().it.client.get_partial_messageable(channel.id)
        return target.get_partial_message(message_id)

    stack.enter_context(patch.object(delivery, "_ORIGINAL_EDIT", original("edit_original_response")))
    for method in ("original_response", "delete_original_response"):
        stack.enter_context(patch.object(discord.Interaction, method, original(method)))
    stack.enter_context(patch.object(discord.Attachment, "read", read))
    stack.enter_context(patch.object(discord.Guild, "fetch_member", member_lookup))
    for cls in (discord.TextChannel, discord.Thread, discord.VoiceChannel):
        stack.enter_context(patch.object(cls, "send", send))
        stack.enter_context(patch.object(cls, "get_partial_message", partial))


def attach(it):
    request = current.get()
    request.it = it
    i = request.fake
    it._cs_response, it._cs_followup = Endpoint(i.response), Endpoint(i.followup)


def register(state, view, mid=None):
    if mid is not None:
        state.prevent_view_updates_for(mid)
    if view is not None and not view.is_finished() and (mid is None or view.is_dispatchable()):
        state.store_view(view, mid)
        # Expiry is driven by recorded actions, never by a worker's wall clock.
        if timer := view._BaseView__timeout_task:
            timer.cancel()


def published(g, data, view, msg):
    """Freeze each edition before the recorder translates IDs into handles."""
    import discord
    if not hasattr(g, "editions_sent"):
        g.editions_sent = {}
    if isinstance(view, discord.ui.Modal):
        register(g.bot._connection, view)
        g.editions_sent[data["post"], data["edition"]] = deepcopy(getattr(current.get(), "message", None))
    elif msg is not None:
        if "view" in msg.options:
            register(g.bot._connection, view, msg.id)
        if view is not None:
            source = data["post"], data["edition"]
            g.editions_sent[source] = deepcopy(dict(content=data.get("content") or "",
                embeds=data.get("embeds", []), components=g.published[source]))


def missing_reason(error):
    """Classify only lookups that stopped before the gateway parser."""
    import driver
    import screens
    frame = error.__traceback__
    while frame.tb_next:
        frame = frame.tb_next
    code = frame.tb_frame.f_code
    local = frame.tb_frame.f_locals
    if code.co_name == "locate" and isinstance(local.get("self"), screens.Screens):
        if type(error) in (LookupError, IndexError):
            return "control"
        entry = local.get("entry")
        if (type(error) is KeyError and "view" not in local and "form" not in local
                and isinstance(entry, dict) and "post" in entry and "edition" in entry
                and error.args == ((entry["post"], entry["edition"]),)):
            return "edition"
    if code is driver.unpack.__code__ and type(error) is KeyError:
        arg = local["arg"]
        if "handle" in arg and error.args == (arg["handle"],):
            return "handle"
    return "unclassified"


class Inputs:
    """Translate each tape action into input for the connection state parser."""

    def command(self, g, name):
        root, *parts = name.split()
        cmd = (self.client.tree.get_command(root) if self.args.separate
               else self.client.game_commands[g.game.NAME].roots[root])
        for part in parts:
            cmd = cmd.get_command(part)
        return cmd

    def packet(self, g, i, kind, data, message=None):
        channel = getattr(i, "channel", None)
        here = location(channel) if hasattr(channel, "type") else place(i.channel_id)
        return payload(i.id, kind, data, here, guild=i.guild_id, actor=i.user.id,
                       permissions=g.action.get("permissions", 0), message=message)

    async def slash(self, g, i, cmd, options, focus=None):
        attachments = {}
        data = slash(cmd, options, focus, attachments)
        return await self.feed(g, i, self.packet(g, i, 4 if focus else 2, data), attachments)

    async def delete(self, g, i, post, bulk):
        data = dict(channel_id=str(i.channel_id), guild_id=str(i.guild_id))
        if bulk:
            data["ids"] = [str(post.id), "999999"]
        else:
            data["id"] = str(post.id)
        await self.feed(g, i, data, event="message_delete_bulk" if bulk else "message_delete")

    async def control(self, g, i, address, view, item, action, choices, dead=False):
        import discord
        import screens
        source = address["post"], address["edition"]
        form = isinstance(view, discord.ui.Modal)
        msg = i.message
        store = self.client._connection._view_store
        custom = g.posted_ids[*source, address.get("index")]
        normalize = g.reader.ids.text
        # The tape can still hold the old Python object after a client restart.
        live = not view.is_finished() and view in g.live
        if dead:
            data = dict(i.data)
            if form:
                data.setdefault("components", [])
                data.pop("component_type", None)
            else:
                data["component_type"] = item.type.value
            if (store._modals.get(custom) is view if form else store._synced_message_views.get(msg.id) is view):
                store.remove_view(view)
        else:
            if action.get("expire_group"):
                await view.expire(view.offers)
            data = dict(custom_id=custom)
            if form:
                fields = [dict(e, value=str(g.reader.ids.raw[e.pop("handle")])) if "handle" in e else e
                          for e in map(dict, action["fields"])]
                data["components"] = screens.submitted(view, fields, normalize)
            else:
                data.update(component_type=item.type.value)
                if "choose" in action:
                    data["values"] = screens.select(item, choices, normalize)

        # Without resolved users discord.py passes bare strings to the picker.
        if isinstance(item, discord.ui.UserSelect) and "values" in data:
            users, members = {}, {}
            for uid in data["values"]:
                person = screens.selected_user(uid, i.guild_id)
                users[uid] = dict(user(uid), bot=person.bot)
                if person.guild.id is not None:
                    members[uid] = member()
            data["resolved"] = dict(users=users, members=members)

        # Radio groups submit one scalar. Other choice controls submit arrays.
        for row in data.get("components", ()):
            field = row.get("component", {})
            if field.get("type") == discord.ComponentType.radio_group.value and "values" in field:
                picks = field.pop("values")
                field["value"] = picks[0] if picks else None

        async def edit_message(mid, **kw):
            post = g.deliveries.get(str(mid))
            if post is None:
                raise discord.NotFound(SimpleNamespace(status=404, reason="Gone"), "Unknown Message")
            return await post.edit(**kw)

        i.followup.edit_message = edit_message
        message = (msg.id, [], msg.flags.ephemeral) if msg else None
        packet = self.packet(g, i, 5 if form else 3, data, message)
        if msg:
            body = packet["message"]
            body.update(deepcopy(g.editions_sent[source]))
            body["timestamp"] = msg.created_at.isoformat()
            if dead and action.get("components"):
                body["components"] = [row.to_dict() for row in msg.components]
        state = "dead" if dead else "live" if live else "finished" if view.is_finished() else "retired"
        await self.feed(g, i, packet, control=[type(view).__name__, state])
