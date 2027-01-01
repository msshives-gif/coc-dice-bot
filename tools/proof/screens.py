"""Keep the posted copy, including prior editions used by stale-click tests."""
from collections import Counter
import hashlib
import inspect
import re
import sys
from types import SimpleNamespace

import discord


def visible(data):
    if isinstance(data, list):
        return [visible(x) for x in data]
    if isinstance(data, dict):
        return {k: visible(v) for k, v in data.items()
                if k not in ("id", "custom_id", "values") and
                not (k == "value" and "label" in data and "type" not in data)}
    return data


def component(item):
    data = visible(item.to_component_dict())
    data["row"] = item.row if item.row is not None else getattr(item, "_rendered_row", None)
    data["type"] = item.type.name
    return data


def caption(item):
    d = item.to_component_dict()
    return d.get("label") or d.get("placeholder") or d.get("text") or str(getattr(item, "emoji", "") or "")


def choices(item, values):
    if isinstance(item, discord.ui.UserSelect):
        return [dict(index=0, label=str(values))]
    options = [str(o.value) for o in item.options]
    values = values if isinstance(values, tuple) else (values,)
    return [{"index": options.index(str(v)), "label": item.options[options.index(str(v))].label}
            for v in values]


def selected_user(uid, guild_id):
    """The same bot, non-member and ordinary members in direct and gateway presses."""
    uid = int(uid)
    guild = SimpleNamespace(id=None if uid == 660002 else guild_id)
    return SimpleNamespace(id=uid, bot=uid == 660001, guild=guild)


def select(item, options, normalize):
    if isinstance(item, discord.ui.UserSelect):
        return [entry["label"] for entry in options]
    result = []
    for entry in options:
        opt = item.options[entry["index"]]
        if normalize(opt.label) != entry["label"]:
            raise LookupError(f"missing choice {entry}")
        result.append(opt.value)
    return result


def children(view):
    return [(caption(x), getattr(x, "component", x)) for x in view.children]


def form_inputs(form, fields):
    parts = children(form)
    answers = []
    for name, value in fields.items():
        if name.startswith("#") and name[1:].isdecimal():
            item = parts[int(name[1:])][1]     # the field at this position, as a person fills a form in order
        elif name.isdecimal():
            item = form.inputs[int(name)]
        elif hasattr(form, "inputs") and name in form.inputs:
            item = form.inputs[name]
        else:
            item = getattr(form, name)
        if isinstance(item, tuple):
            item = item[0]
        i = next(i for i, (_, x) in enumerate(parts) if x is item)
        entry = dict(index=i, label=parts[i][0])
        if hasattr(item, "options"):
            entry.update(choices=choices(item, value), multiple=isinstance(value, tuple))
        else:
            entry["value"] = value
        answers.append(entry)
    return answers


def fill(form, answers, normalize):
    parts = children(form)
    for entry in answers:
        label, item = parts[entry["index"]]
        if normalize(label) != entry["label"]:
            raise LookupError(f"missing field {entry}")
        if "choices" in entry:
            values = select(item, entry["choices"], normalize)
            if entry["multiple"]:
                item._values = values
            else:
                item._value = values[0]
        else:
            item._value = entry["value"]


def submitted(form, answers, normalize):
    """The components a form submission carries, in Discord's shape (a label holding its input), for old forms."""
    parts = children(form)
    out = []
    for entry in answers:
        label, item = parts[entry["index"]]
        if normalize(label) != entry["label"]:
            raise LookupError(f"missing field {entry}")
        if "choices" in entry:
            inner = dict(type=item.type.value, custom_id=item.custom_id, values=select(item, entry["choices"], normalize))
        else:
            inner = dict(type=item.type.value, custom_id=item.custom_id, value=entry["value"])
        out.append(dict(type=18, component=inner))
    return out


def files(kw, ids=None):
    for f in kw.get("attachments") or kw.get("files") or ([kw["file"]] if kw.get("file") else []):
        pos = f.fp.tell()
        try:
            f.fp.seek(0)
            if ids and re.fullmatch(r"report-\d+\.txt", f.filename):
                body = ids.report(f.fp.read().decode("utf8")).encode("utf8")
                digest, size = hashlib.sha256(body).hexdigest(), len(body)
            else:
                digest = hashlib.file_digest(f.fp, "sha256").hexdigest()
                size = f.fp.seek(0, 2)
        finally:
            f.fp.seek(pos)
        yield dict(name=f.filename, size=size, sha256=digest)


def wire_ids(part):
    if "custom_id" in part:
        yield part["custom_id"]
    if "component" in part:
        yield from wire_ids(part["component"])
    for child in part.get("components", ()):
        yield from wire_ids(child)


def publish(r, view):
    # Serialization is where the real Discord adapter installs the keys.
    form = isinstance(view, discord.ui.Modal)
    payload = view.to_dict() if form else {"components": view.to_components()}
    sent = list(wire_ids(payload))
    local = [view.custom_id] if form else []
    local.extend(item.custom_id for item in view.walk_children() if getattr(item, "custom_id", None) is not None)
    if Counter(sent) != Counter(local) or len(set(sent)) != len(sent):
        raise ValueError("duplicate or mismatched wire ID")
    stamp = r.wire.active.stamp
    for key in sent:
        if not key.startswith(stamp) or not 3 < len(key) <= 100 or len(stamp) != 3:
            raise ValueError("missing or invalid control stamp")
        r.wire_count += 1
        r.wire_longest = max(r.wire_longest, len(key))
    return payload


def validate(data, view):
    def limit(label, value, maximum):
        if value > maximum:
            raise ValueError(f"{label} {value} exceeds {maximum}")

    def length(label, value, maximum):
        size = len(value or "")
        limit(label, size, maximum)
        return size

    length("content", data.get("content"), 2000)
    embeds = data.get("embeds", [])
    limit("embeds", len(embeds), 10)
    total = 0
    for e in embeds:
        total += length("title", e.get("title"), 256)
        total += length("description", e.get("description"), 4096)
        total += length("footer", e.get("footer", {}).get("text"), 2048)
        total += length("author", e.get("author", {}).get("name"), 256)
        limit("embed fields", len(e.get("fields", [])), 25)
        for field in e.get("fields", ()):
            total += length("field name", field["name"], 256)
            total += length("field value", field["value"], 1024)
    limit("embed text", total, 6000)
    if view is None:
        return
    modal = isinstance(view, discord.ui.Modal)
    if modal:
        length("form title", view.title, 45)
        length("form id", view.custom_id, 100)
        limit("form fields", len(view.children), 5)
    ids, widths = set(), Counter()
    for label, item in children(view):
        key = getattr(item, "custom_id", None)
        if key is not None:
            length("custom id", key, 100)
            if not key or key in ids:
                raise ValueError("empty or duplicate custom id")
            ids.add(key)
        if modal:
            length("form label", label, 45)
            if isinstance(item, discord.ui.TextInput):
                limit("text input", item.max_length or 0, 4000)
                length("text default", item.default, 4000)
                length("text placeholder", item.placeholder, 100)
        else:
            row = item.row if item.row is not None else item._rendered_row
            limit("row number", row + 1, 5)
            widths[row] += item.width
            limit("row width", widths[row], 5)
        if isinstance(item, discord.ui.Button):
            length("button label", label, 80)
            length("link", item.url, 512)
        if hasattr(item, "options"):
            limit("menu options", len(item.options), 25 if isinstance(item, discord.ui.Select) else 10)
            if isinstance(item, discord.ui.Select):
                if not 0 <= item.min_values <= item.max_values <= len(item.options) or not item.max_values:
                    raise ValueError("invalid menu selection limits")
            length("placeholder", getattr(item, "placeholder", None), 150)
            for opt in item.options:
                length("option label", opt.label, 100)
                length("option value", opt.value, 100)
                length("option description", getattr(opt, "description", None), 100)


def install(r, sites, ui):
    """ui: the module prefixes whose construction sites the inventory names (the game adapter's UI)."""
    # Capture construction sites while the Python frame is still on the stack.
    def instrument(cls):
        original = cls.__init__

        def init(item, *args, **kwargs):
            original(item, *args, **kwargs)
            frame = sys._getframe(1)
            while frame:
                module = frame.f_globals.get("__name__")
                if module and module.startswith(ui):
                    key = sites.get((module, frame.f_lineno))
                    if key:
                        item.proof_site = key
                        break
                frame = frame.f_back
        cls.__init__ = init

    if sites:
        original_children = discord.ui.View._init_children

        def decorated(view):
            result = original_children(view)
            for raw in view.__view_children_items__.values():
                if inspect.isfunction(raw):
                    item = getattr(view, raw.__name__)
                    item.proof_site = sites[raw.__module__, raw.__code__.co_firstlineno]
            return result
        discord.ui.View._init_children = decorated
        for cls in (discord.ui.Button, discord.ui.UserSelect, discord.ui.Select, discord.ui.RadioGroup, discord.ui.CheckboxGroup):
            instrument(cls)

    class Post(r.Message):
        def __init__(self, game, private=False, channel=None):
            super().__init__(game, private)
            self.place = game.ch if channel is None else channel
            self.to = game.line["actor"] if private else "everyone"
            self.poster = game.line["actor"]        # whose step made the post: a public control's usual person
            self.attachments = []
            self.handle = "m" + str(len(game.messages) + 1)
            game.messages[str(self.id)] = self.handle
            game.deliveries[str(self.id)] = self

        def record(self, kind, args, kw):
            self.options = kw
            # Confirm checks the exact stamped button on the source message. Keep legacy posts as recorded.
            def question(view):
                return hasattr(view, "asks") or any("jd:" in (getattr(item, "custom_id", None) or "")
                                                    for item in getattr(view, "children", ()))

            if "view" in kw and (question(kw["view"]) or question(self.view)):
                view = kw["view"]
                # A stopped wire-only edit has no constructors or callbacks of its own.
                # Carry the site only for a button actually copied from this very post.
                if view and view.is_finished() and self.view:
                    # Discord serializes by row, which need not be insertion order.
                    originals = {item.custom_id: item for item in self.view.children if item.custom_id}
                    for index, new in enumerate(view.children):
                        old = originals.get(new.custom_id)
                        if old is None and index < len(self.view.children):
                            old = self.view.children[index]
                        if (type(new) is type(old) and (new.custom_id == old.custom_id or
                                getattr(new, "label", None) == getattr(old, "label", None) or
                                "question:" in (new.custom_id or "") and "jd:" in (old.custom_id or ""))
                                and getattr(new, "style", None) == getattr(old, "style", None)
                                and not hasattr(new, "proof_site") and hasattr(old, "proof_site")):
                            new.proof_site = old.proof_site
                self.components = [discord.ActionRow(row) for row in view.to_components()] if view else []
            if any(k in kw for k in ("file", "files", "attachments")):
                self.attachments = list(files(kw, self.game.reader.ids))
            return super().record(kind, args, kw)

        async def delete(self, **kw):
            self.game.line["messages"].append(dict(kind="delete", post=self.handle, channel=self.place, to=self.to))

    r.Message = Post
    r.control = component


class Screens:
    def __init__(self):
        self.messages = {}
        self.deliveries = {}
        self.views = {}
        self.posted_ids = {}
        self.published = {}         # (post, edition): its rows as serialized for Discord (a gateway press sends them)
        self.bindings = {}
        self.editions = {}
        self.hits = set()

    def identify(self, item, mode):
        site = getattr(item, "proof_site", None)
        if not site and self.sites:
            if isinstance(item, discord.ui.Modal):
                site = self.sites.get((type(item).__module__, type(item).__name__))
            else:
                callback = getattr(item, "callback", None)
                original = getattr(inspect.unwrap(callback), "callback", None)
                if original is not None:
                    site = self.sites.get((original.__module__, original.__code__.co_firstlineno))
            if not site:
                self.invalid_post = ValueError(f"unclassified {type(item)} {item!r} {getattr(item, 'callback', None)}")
                raise self.invalid_post
        if site:
            self.hits.add((mode, site))
        return site

    def record(self, data, view=None, msg=None):
        try:
            payload = publish(self.r, view) if view is not None and self.r.wire else None
            validate(data, view)
        except Exception as error:
            self.invalid_post = error  # also fail if the sender catches delivery errors
            raise
        super().record(data, view, msg)
        modal = isinstance(view, discord.ui.Modal)
        if modal or msg is None:
            data.update(channel=self.ch, to=self.line["actor"] if modal or data.get("private") else "everyone")
        else:
            data.pop("message")
            for key in ("delete_after", "silent", "suppress_embeds", "tts"):
                if key in msg.options:
                    data[key] = msg.options[key]
            mentions = msg.options.get("allowed_mentions")
            default = self.bot.allowed_mentions
            if mentions is None:
                mentions = default
            elif default:
                mentions = default.merge(mentions)
            data.update(post=msg.handle, channel=msg.place, to=msg.to, files=msg.attachments,
                        mentions=mentions.to_dict() if mentions else None,
                        tags=re.findall(r"<@(?:!|&)?\d+>|@everyone|@here", data.get("content") or ""))
        if view is None:
            return
        data["timeout"] = view.timeout
        post = "f" + str(len(self.views) + 1) if modal else msg.handle
        edition = sum(p == post for p, _ in self.views) + 1
        data.update(post=post, edition=edition)
        self.views[post, edition] = (view, msg, list(view.children))
        if payload is not None and not modal:
            self.published[post, edition] = payload["components"]
        self.offered(view, msg, post, edition, modal)
        if modal:
            self.posted_ids[post, edition, None] = view.custom_id
            self.identify(view, "shown")
            self.bindings[view, msg, view] = dict(post=post, edition=edition, title=view.title)
            if msg:
                data["origin"] = msg.handle
            for _, item in children(view):
                if hasattr(item, "options"):
                    self.identify(item, "shown")
            return
        for index, item in enumerate(view.children):
            self.posted_ids[post, edition, index] = getattr(item, "custom_id", None)
            self.identify(item, "shown")
            # Keep the wire caption even if an edit replaces an action with a readable result.
            self.editions[post, edition, index] = dict(post=post, edition=edition, index=index,
                                                      type=item.type.name, label=caption(item), disabled=item.disabled)
            # A repeated click can refer to the original, enabled copy even
            # after an edit disabled the very same Python object.
            if (view, msg, item) not in self.bindings or not item.disabled:
                self.bindings[view, msg, item] = self.editions[post, edition, index]

    def offered(self, view, msg, post, edition, modal):
        """A game whose controls name what they do records each control as it is shown (driver.Actions)."""

    def address(self, view, msg, item):
        return self.bindings[view, msg, item].copy()

    def locate(self, entry, normalize):
        view, msg, items = self.views[entry["post"], entry["edition"]]
        item = view if "title" in entry else items[entry["index"]]
        seen = (self.address(view, msg, item) if "title" in entry else
                self.editions[entry["post"], entry["edition"], entry["index"]])
        if normalize(seen) != entry or seen.get("disabled"):
            raise LookupError(f"missing or disabled {entry}")
        return view, msg, item
