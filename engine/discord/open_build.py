"""One ordinary channel card for a shared draft. Only live callbacks have authority."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from uuid import uuid4

import discord

from engine import launch
from engine.config import GAME
from engine.discord import controls, delivery, form_drafts, menu_reset, replies, screen_tags
from engine.errors import CharacterError, StaleScreen
from engine.game import resolve
from engine.storage import builds
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.text.i18n import render
from engine.text.limits import MESSAGE
from engine.text.post_text import split_message

PREFIX = "jbuild:"


def words(key, lang, **values):
    return resolve(GAME.commands.build_text)(key, lang, **values)


def busy(exc):
    # Shared-cache locks can have extended codes, e.g. SQLITE_LOCKED_SHAREDCACHE.
    return getattr(exc, "sqlite_errorcode", 0) & 255 in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


async def notice(it, key, **values):
    if launch._universal and key == "build_busy":
        return await replies.database_busy(it)
    return await replies.private(it, words(key, replies.presser_language(None, it), **values))


def check_draft(tx, character, user, revision=None):
    if not GAME.commands.open_draft or not resolve(GAME.commands.open_draft)(tx, character, user, revision):
        raise builds.Expired


def reserve(tx, it, character, *, revision=None, reopen=False):
    from engine.discord.sheet_receipts import guard_link  # announcer dispatches these controls
    check_draft(tx, character, it.user.id, revision)
    guard_link(tx, it.channel_id)
    return builds.start(tx, character, it.user.id, it.guild_id, it.channel_id, it.id, reopen=reopen)


def private_address(build, action):
    marker = action + f"{int(build.run):016x}" if GAME.uses("step_entry") and build.run.isdecimal() else ""
    return screen_tags._tagged(PREFIX, uuid4().hex, marker)


def escape(it, build, lang):
    """The private way out needs neither a working post nor access to the original channel."""
    if str(it.user.id) != build.owner:
        return None
    from engine.discord.announcer import View  # announcer dispatches these controls
    view = View(timeout=900)
    button = discord.ui.Button(label=words("build_stop", lang))
    # The run distinguishes two shares by one owner here. Only a current owner can stop it.
    button.custom_id = private_address(build, "e0")

    async def end(interaction):
        await stop(interaction, build, lang)

    button.callback = end
    view.add_item(button)
    return view


async def stop(interaction, build, lang):
    if str(interaction.user.id) != build.owner:
        return await replies.refuse(interaction, "not_yours", audience="owner")
    await replies.defer_private(interaction)
    try:
        with get_conn(interaction.client.db_path) as conn, one_tx(conn) as tx:
            active = builds.read(tx, build.character)
            if not active or (active.owner, active.run) != (str(interaction.user.id), build.run):
                raise builds.Expired
            check_draft(tx, build.character, interaction.user.id)
            tx.execute("DELETE FROM open_builds WHERE character_id=? AND run=?", (build.character, build.run))
    except (builds.Expired, CharacterError):
        return await expired(interaction, build=build)
    except sqlite3.OperationalError as exc:
        if not busy(exc):
            raise
        return await notice(interaction, "build_busy", id=build.character)
    text = words("build_stopped", lang, id=build.character)
    public = words("build_end", lang) if GAME.uses("step_entry") else text
    if not await retire(interaction, active, public):
        text += "\n" + words("build_old_buttons", lang)
    await pointer(interaction, text)


async def elsewhere(it, build, *, recovered=False):
    lang = replies.presser_language(None, it)
    if str(it.user.id) != build.owner:
        return await replies.refuse(it, "not_yours", audience="owner")
    text = words("build_elsewhere", lang, channel=build.channel, id=build.character)
    if recovered:
        text = render("old_screen", lang) + "\n" + text
    return await replies.private(it, text, escape(it, build, lang), allowed_mentions=discord.AllowedMentions.none())


async def expired(it, custom=None, *, build=None, receipt="", refused_form=None):
    """An opaque dead ID alone identifies no sheet. Never use it to recover a write."""
    lang = replies.presser_language(None, it)
    draft = delivery.record(it).draft
    press = builds.current.get()
    if not (press and (press.saved or press.receipt)):
        if draft and not build:
            return await form_drafts.unavailable(it, words("build_expired", lang))
        if not draft and custom and it.type is discord.InteractionType.modal_submit:
            saved = form_drafts.shared_saved(it)
            if not saved and launch.current().sheet_editor:
                return await form_drafts.give_back(it, form_drafts.incoming(it), header=words("build_expired", lang),
                                                   recovery=True, lang=lang, reopen=False)
            return await form_drafts.expired(it, saved_before=saved)
    if not build:
        if (custom and GAME.uses("step_entry") and it.type is discord.InteractionType.component
                and await recover_shared(it, custom, lang)):
            return
        if menu_reset.is_menu(it) and menu_reset.live_host(it) is not None:
            return await notice(it, "screen_menu_redrawn")
        return await replies.private(it, render("old_screen", lang) + "\n" + words("build_expired", lang))
    try:
        with get_conn(it.client.db_path) as tx:
            active = builds.read(tx, build.character)
            if active and active.owner == build.owner:
                if (str(it.channel_id) == active.channel and active.run == build.run
                        and active.screen == build.screen and active.message == build.message
                        and active.revision != build.revision):
                    text = words("build_changed", lang, tx=tx, build=active)
                elif str(it.user.id) == active.owner or str(it.channel_id) == active.channel:
                    text = words("build_elsewhere", lang, channel=active.channel, id=active.character)
                else:
                    text = words("build_expired", lang)
            else:
                text = words("build_expired", lang, tx=tx, build=build)
            if refused_form:
                # Outside the shared channel only the host warning and the submitted text may be shown.
                here = active and active.owner == build.owner and active.channel == str(it.channel_id)
                text = refused_form(tx if here else None, lang, text)
    except sqlite3.OperationalError as exc:
        if not busy(exc):
            raise
        text = words("build_expired", lang)
        if refused_form:
            text = refused_form(None, lang, text)
    press = builds.current.get()
    if press and press.receipt:
        text = press.receipt + "\n" + text
    elif press and press.saved:
        text = (receipt or render("action_saved", lang)) + "\n" + text
    elif draft:
        return await form_drafts.unavailable(it, text)
    elif text == words("build_expired", lang):
        text = render("old_screen", lang) + "\n" + text
    return await replies.private(it, text, allowed_mentions=discord.AllowedMentions.none())


async def recover_shared(it, custom, lang):
    """A stale public address can only offer the owner a fresh screen."""
    from engine.discord import recovery

    action = None
    if it.data.get("component_type") == 2:
        action = next((key for key in ("e0", "e1") if screen_tags.marked(custom, key)), None)
    # A private exit may outlive the card and its components. The stored run and
    # owner, rechecked under the write lock by stop(), identify the only target.
    if action and not recovery.only_you(it):
        return False
    with get_conn(it.client.db_path) as tx:
        if action:
            # A private exit may be issued in a different channel. Never infer a public
            # destination from this interaction or let the run alone authorize a write.
            try:
                run = str(int(custom.rsplit(":", 1)[1][2:18], 16))
            except ValueError:
                return False
            row = tx.execute("SELECT character_id FROM open_builds JOIN live_characters USING(character_id) "
                             "WHERE run=? AND owner=?", (run, str(it.user.id))).fetchone()
        else:
            source = getattr(it, "message", None)
            row = tx.execute("SELECT character_id FROM open_builds WHERE guild=? AND channel=? AND message=?",
                             (str(it.guild_id), str(it.channel_id), str(getattr(source, "id", None)))).fetchone()
        build = builds.read(tx, row[0]) if row else None
    if not build:
        return False
    if build.owner != str(it.user.id):
        await replies.private(it, render("old_screen", lang) + "\n" + words("build_other", lang))
    elif action == "e0":
        await stop(it, build, lang)
    elif action == "e1":
        await elsewhere(it, build, recovered=True)
    else:
        async def repost(interaction):
            if (str(interaction.user.id), str(interaction.guild_id), str(interaction.channel_id)) != (
                    build.owner, build.guild, build.channel):
                return await replies.refuse(interaction, "not_yours", audience="owner")
            from engine.discord import sheets

            def draw():
                text, page = sheets.draw(interaction, build.character)
                return text, None, page

            return await _resume(interaction, build, draw, interaction.client.db_path)

        view = escape(it, build, lang)
        button = discord.ui.Button(label=words("build_repost", lang), style=discord.ButtonStyle.success,
                                   custom_id=private_address(build, "e1"))
        button.callback = repost
        view.add_item(button)
        await replies.private(it, render("old_screen", lang) + "\n" + words("build_dead", lang, id=build.character), view)
    return True


async def retire(it, old, text):
    """Edit the last committed address once, after the run has lost its authority."""
    if not old.message:
        return False
    try:
        channel = it.client.get_channel(int(old.channel))
        if not hasattr(channel, "get_partial_message"):
            channel = it.client.get_partial_messageable(int(old.channel))
        post = channel.get_partial_message(int(old.message))
        source = getattr(it, "message", None)
        if str(getattr(source, "id", None)) != str(old.message):
            try:
                source = await post.fetch() if hasattr(post, "fetch") else None
            except (discord.HTTPException, OSError, LookupError):
                source = None  # still retire the controls if the bot lacks message history
        async with delivery.edit_lock(it.client.db_path, old.channel, old.message):
            await post.edit(content=text, embed=None, view=None, allowed_mentions=discord.AllowedMentions.none(),
                            **replies.quote_edit(source))
        return True
    except (discord.HTTPException, OSError, LookupError):
        return False


async def ended(it, pending):
    """A write outside the card ended its sharing: edit that card once, after the commit, and send
    nothing else. A failed edit stays failed, as for the private Stop."""
    for end in pending:
        try:
            with get_conn(it.client.db_path) as tx:
                if not builds.gone(tx, end):
                    continue  # rolled back
                lang = replies.language(tx, it)
                banner = words("build_ended", lang if lang != "both" else "en", actor=end.presser)
                text = banner + "\n" + words("build_stopped", lang, tx=tx, build=end.build, id=end.build.character)
        except sqlite3.OperationalError:
            continue
        await retire(it, end.build, text)


async def resume(it, character, draw, *, path=None, validate=None):
    """Resolve the owner's draft first. Construct a waiting question only after reserving this run."""
    if not GAME.commands.open_draft or builds.current.get():
        return False
    path = path or it.client.db_path
    with get_conn(path) as conn:
        old = builds.read(conn, character)
    if not old:
        return False
    return await _resume(it, old, draw, path, validate)


async def _resume(it, old, draw, path, validate=None):
    """Reserve only the exact run seen on the card or selected via /sheet."""
    character = old.character
    if (old.guild, old.channel, old.owner) != (str(it.guild_id), str(it.channel_id), str(it.user.id)):
        await elsewhere(it, old)
        return True
    await replies.defer_private(it)
    try:
        with get_conn(path) as conn, one_tx(conn) as tx:
            if builds.read(tx, character) != old:
                raise builds.Expired
            if validate:
                validate(tx)
            build = reserve(tx, it, character, reopen=True)
    except builds.Expired:
        await expired(it, build=old)
    except sqlite3.OperationalError as exc:
        if not busy(exc):
            raise
        await notice(it, "build_busy", id=character)
    else:
        await retire(it, old, words("build_retired", replies.language(path, it)))
        try:
            text, embed, view = draw()
            await publish(it, build, view, text=text, embed=embed, repost=True)
        except (builds.Expired, CharacterError, sqlite3.OperationalError):
            # The old card is gone. Give the owner the new run's private exit.
            await Card(build, replies.presser_language(None, it)).failed(it, None)
    return True


def offer(prompt, yes, no, enable, cancel, *, commit=True):
    """The host keeps its own admission checks, return destination and recovery tags."""
    for label, callback in ((yes, enable), (no, cancel)):
        style = discord.ButtonStyle.success if commit and callback is enable else discord.ButtonStyle.secondary
        button = discord.ui.Button(label=label, style=style)
        button.callback = callback
        prompt.add_item(button)
    return prompt


async def start_steps(it, result):
    """The owner must accept before a newly committed draft becomes a public card."""
    from engine.discord import sheets
    n = result.made.character
    lang = replies.presser_language(None, it)
    prompt = sheets.Controls(it)
    with get_conn(it.client.db_path) as tx:
        revision, = tx.execute("SELECT revision FROM characters WHERE character_id=?", (n,)).fetchone()

    async def enable(interaction):
        await replies.defer_private(interaction)
        if prompt.is_finished():
            return await notice(interaction, "build_closed")
        try:
            with get_conn(interaction.client.db_path) as conn, one_tx(conn) as tx:
                build = reserve(tx, interaction, n, revision=revision)
        except (builds.Expired, CharacterError):
            return await notice(interaction, "build_failed", id=n)
        except sqlite3.OperationalError as exc:
            if not busy(exc):
                raise
            return await notice(interaction, "build_busy", id=n)
        prompt.stop()
        text, view = sheets.draw(interaction, n)
        await publish(interaction, build, view, text=text)

    async def cancel(interaction):
        with get_conn(interaction.client.db_path) as tx:
            if prompt.is_finished() or builds.read(tx, n):
                return await notice(interaction, "build_failed", id=n)
        prompt.stop()
        await pointer(interaction, words("build_cancelled", lang))

    offer(prompt, words("build_start", lang), render("action_cancel", lang), enable, cancel)
    screen_tags.tag(prompt, "jbegin", detail=str(it.user.id), ctx=it)
    await pointer(it, words("build_warning", lang), prompt)


async def publish(it, build, view, *, text="", embed=None, repost=False):
    live = Card(build, replies.language(it.client.db_path, it))
    await live.draw(it, text, view, embed=embed, first=True, repost=repost)


async def pointer(it, text, view=None):
    if replies.on_private_screen(it) or delivery.record(it).reserved:
        return await replies.edit_private(it, text, view, clear_embed=True, fallback=True)
    return await replies.private(it, text, view)


@dataclass
class Card:
    build: builds.Build
    lang: str
    message: object = None
    body: str = ""
    issuer: object = None
    live: bool = True

    def bind(self, view, *, modal=False, retry=None):
        if retry is not None:
            view.private_retry, view.build_user = True, retry
        elif modal:
            view.timeout = min(view.timeout or 900, 900)
        else:
            self.issuer = view
        if switch := getattr(view, "build_open_button", None):
            switch.label = words("build_stop", self.lang)
        view.build_card = self
        previous = getattr(view, "build_ids", {})
        view.build_ids = {}
        for item in ([view] if modal else view.children):
            if not modal:
                view._watch(item, bind=True)
            old = controls.bare(item.custom_id)
            # Preserve only the box hint when replacing a form address with an opaque ID.
            marker = "f" if modal and getattr(view, "keep_draft", False) else ""
            key = screen_tags._tagged(PREFIX, uuid4().hex, marker)
            view.build_ids[key] = previous.get(old, old)
            item.custom_id = key

    def banner(self, it, *, closed=False):
        return words("build_ended" if closed else "build_banner", self.lang if self.lang != "both" else "en",
                     actor=it.user.id)

    async def failed(self, it, press, text=""):
        lang = replies.presser_language(None, it)
        if press and press.closed:
            return await replies.private(it, text or render("action_saved", lang))
        message = words("build_failed", lang, id=self.build.character)
        if press and press.receipt:
            message = press.receipt + "\n" + message
        elif not press or press.saved:
            receipt = text if press and text else ""
            message = "\n".join(filter(None, (render("action_saved", lang), receipt, message)))
        if not press:
            return await pointer(it, message, escape(it, self.build, lang))
        return await replies.private(it, message, allowed_mentions=discord.AllowedMentions.none())

    async def draw(self, it, text, view, *, first=False, repost=False, **fields):
        from engine.discord import sheet_receipts, interactions, post_views  # dispatch and delivery use this adapter
        path = it.client.db_path
        press = builds.current.get()
        build = press.build if press else self.build
        closed = press and press.closed
        if not first and not it.response.is_done():
            await it.response.defer()
        if closed:
            view, fields = None, {"embed": None}
            with get_conn(path) as tx:
                next_step = words("build_closed", self.lang, tx=tx, build=build)
            text = "\n".join(filter(None, (text, next_step)))
        if not closed and not first:
            # Retire the source before editing Discord. A missing message means neither
            # generation can be used, even if the final address transaction fails.
            try:
                with get_conn(path) as conn, one_tx(conn) as tx:
                    tx.execute("UPDATE open_builds SET screen=screen+1, message=NULL WHERE run=?", (build.run,))
            except builds.Expired:
                return await expired(it, build=build, receipt=text)
            except sqlite3.OperationalError as exc:
                if press.saved or press.receipt:
                    return await self.failed(it, press, text)
                if busy(exc):
                    return await notice(it, "build_busy", id=build.character)
                raise
            build = press.build
        target = Card(build, self.lang, live=False)
        if view:
            target.bind(view)
            if getattr(view, "card", None) is not None and fields.get("embed") is None:
                fields["embed"] = view.card
        banner = self.banner(it, closed=closed)
        parts = split_message(text or "", MESSAGE - len(banner) - 1) or [""]
        target.body = parts[-1]
        silent = discord.AllowedMentions.none()
        try:
            for n, part in enumerate(parts):
                with get_conn(path) as tx:
                    sheet_receipts.guard_link(tx, build.channel)
                    if not closed and builds.read(tx, build.character) != build:
                        raise builds.Expired
                part = banner + ("\n" + part if part else "")
                last = n == len(parts) - 1
                options = dict(fields) if last else {"embed": None}
                quote = options.pop("quote", None)
                options.update(allowed_mentions=silent, view=view if last else None)
                with builds.outside_press():
                    if first or n:
                        if quote:
                            options["file"] = replies.quote_file(quote)
                        sent = await interactions.send_public(it, part, from_private=True, channel_only=True, **options)
                    else:
                        source = getattr(it, "message", None) or self.message
                        if "attachments" not in options:
                            options.update(replies.quote_edit(source, replies.quote_file(quote) if quote else None))
                        sent = await self.message.edit(content=part, **options)
                        delivery.shown(it)
            msg = getattr(sent, "resource", sent)
            if not closed:
                target.message = replies.editable(msg)
                if target.message is None:
                    raise builds.Expired
                if getattr(msg, "attachments", None):
                    target.message = msg  # a sourceless modal also needs the last edit's attachments
                if view:
                    post_views.hold(view, msg)
                with get_conn(path) as conn, one_tx(conn) as tx:
                    if builds.read(tx, build.character) != build:
                        raise builds.Expired
                    tx.execute("UPDATE open_builds SET message=?, presser=? WHERE run=?",
                               (str(msg.id), str(it.user.id), build.run))
                    target.build = builds.read(tx, build.character)
                target.live = True
                if press:
                    delivery.record(it).build = target
            if first:
                stop = escape(it, build, self.lang) if GAME.uses("step_entry") else None
                note = (words("build_reposted", self.lang, id=build.character) if repost and stop
                        else words("build_posted", self.lang))
                await pointer(it, note, stop)
            return sent
        except builds.Expired:
            if press:
                return await expired(it, build=build, receipt=text)
            return await self.failed(it, press, text)
        except (discord.HTTPException, OSError, sqlite3.OperationalError):
            return await self.failed(it, press, text)

    async def opened(self, it):
        """Attribute even an abandoned form. Dispatch still holds the card lock."""
        try:
            with get_conn(it.client.db_path) as conn, one_tx(conn) as tx:
                if not self.live or builds.read(tx, self.build.character) != self.build:
                    raise builds.Expired
                tx.execute("UPDATE open_builds SET presser=? WHERE run=?", (str(it.user.id), self.build.run))
        except (builds.Expired, StaleScreen):
            menu_reset.skipped(it, "shared card is no longer current")
            raise
        except sqlite3.OperationalError:
            menu_reset.skipped(it, "could not record the shared card presser")
            raise
        content = self.banner(it) + ("\n" + self.body if self.body else "")
        with builds.outside_press(), menu_reset.reset(it, self.issuer) as fields:
            await self.message.edit(content=split_message(content)[-1], allowed_mentions=discord.AllowedMentions.none(),
                                    **fields)


async def dispatch(it, view, callback, args, kwargs):
    from engine.discord.sheet_receipts import guard_link  # announcer dispatches these controls
    card = view.build_card
    b = card.build
    custom = controls.bare((it.data or {}).get("custom_id", ""))
    modal = isinstance(view, discord.ui.Modal)
    source = getattr(it, "message", None)
    rec = delivery.record(it)
    private = getattr(view, "private_retry", False)
    if getattr(view, "build_user", it.user.id) != it.user.id:
        return await replies.refuse(it, "not_yours", foreign=True)
    if private and not modal:
        rec.draft = view.draft
    if ((str(it.guild_id), str(it.channel_id)) != (b.guild, b.channel)
            or custom not in view.build_ids
            or not (modal and source is None)
            and not (private and getattr(getattr(source, "flags", None), "ephemeral", False))
            and str(getattr(source, "id", None)) != b.message
            or not modal and not any(controls.bare(c.custom_id) == custom and not c.disabled for c in view.children)):
        return await expired(it, build=b)
    if modal and rec.draft and form_drafts.shared_saved(it):
        return await rec.draft.current(it, previous=True)
    if (not card.live or not b.message or view.is_finished()
            or (modal or private) and (not card.issuer or card.issuer.is_finished())):
        return await expired(it, build=b)
    rec.build_id = view.build_ids[custom]
    # A live form can return the presser's input privately even if the card moved before admission.
    refused_form = getattr(view, "refused_submission", None) if modal else None
    lock = delivery.edit_lock(it.client.db_path, b.channel, b.message)
    if lock.locked():
        if rec.draft:
            return await rec.draft.blocked(it, header=words("build_busy", replies.presser_language(None, it),
                                                           id=b.character))
        if refused_form and (text := refused_form(None, replies.presser_language(None, it))):
            return await replies.private(it, text, allowed_mentions=discord.AllowedMentions.none())
        # The card's own edit lock, not the database: the same words in a universal bot.
        return await replies.private(it, words("build_busy", replies.presser_language(None, it), id=b.character))
    async with lock:
        press = builds.Press(b, str(it.id), str(it.user.id), guard_link, acknowledged=it.response.is_done())
        token = builds.current.set(press)
        rec.build = card
        try:
            with get_conn(it.client.db_path) as tx:
                press.check(tx)
                check_draft(tx, b.character, b.owner)
            refused_form = None
            rec.sheet = delivery.SheetPress(press.actor, b.channel, b.character, b.revision, press)
            # A decision attached to the view may have ended without a revision change.
            if (check := getattr(view, "check_build", None)) and not await check(it):
                return
            return await callback(*args, **kwargs)
        except (builds.Expired, StaleScreen):
            return await expired(it, build=press.build, refused_form=refused_form)
        except sqlite3.OperationalError as exc:
            if not busy(exc):
                raise
            if press.saved or press.receipt:
                return await card.failed(it, press)
            if rec.draft:
                return await rec.draft.blocked(it, header=words("build_busy", replies.presser_language(None, it),
                                                               id=b.character))
            return await notice(it, "build_busy", id=b.character)
        except (discord.HTTPException, OSError):
            return await card.failed(it, press)
        finally:
            rec.sheet = None
            rec.build = None
            builds.current.reset(token)
