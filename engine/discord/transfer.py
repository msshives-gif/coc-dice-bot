"""Private sheet housekeeping and the two audiences of a public offer."""
from __future__ import annotations

import json
import logging
import time
from functools import partial

import discord

from engine.config import GAME, settings
from engine.discord import controls, interactions, decisions, notifications, post_views, replies, sheet_navigation, sheets, tasks
from engine.discord.decision_types import Choice, Drawn, Kind, read_in
from engine.storage.connection import get_conn
from engine.table import action_preview, authority, actions, audience, housekeeping, transfer
from engine.table.records import Action, Expect, Request
from engine.text import limits, preferences
from engine.text.i18n import LANGS, Msg, localize, render


log = logging.getLogger(__name__)


async def grey(it, path, key, lang):
    from engine.discord import decision_posts
    try:
        await decision_posts.grey_saved(it, path, key, lang)
    except Exception as exc:
        tasks.propagate(exc)
        log.warning("Offer post update failed (%s)", type(exc).__name__)
        return False
    return True


async def disabled(it):
    return await replies.private(it, render("give_disabled", replies.language(it.client.db_path, it)))


def list_picker(it):
    """Give is the only user select on a sheet list."""
    return it.data.get("component_type") == discord.ComponentType.user_select.value


def disabled_list_press(it, custom):
    """Old navigation IDs shared one route. Identify the pressed control on its source message."""
    if settings.DISCORD_GIVE:
        return False
    if list_picker(it):
        return True
    for row in getattr(getattr(it, "message", None), "components", ()):
        for item in getattr(row, "children", ()):
            if controls.bare(getattr(item, "custom_id", None) or "") != custom:
                continue
            label = getattr(item, "label", "") or ""
            for lang in LANGS:
                if label in (render("give_button", lang), render("give_previous", lang), render("give_next", lang)):
                    return True
                for key in ("give_inbox", "give_out", "give_last"):
                    prefix = render(key, lang, n=0, count=0).split("0", 1)[0]
                    if label.startswith(prefix):
                        return True
    return False


async def refresh(it):
    path = it.client.db_path
    settled = transfer.refresh(path, str(it.user.id))
    if not settings.DISCORD_GIVE:
        return
    for key in settled:
        await grey(it, path, key, replies.language(path, it))


async def retired(it, character, answer, *, path=None, posts=()):
    path = path or it.client.db_path
    with get_conn(path) as tx:
        row = tx.execute("SELECT question_id FROM question_records WHERE kind=? AND character_id=? "
                         "AND answer=? ORDER BY question_id DESC LIMIT 1",
                         (housekeeping.OFFER, character, answer)).fetchone()
    if row:
        await grey(it, path, row[0], replies.language(path, it))
    if posts:
        from engine.discord.campaign_screen import screen
        for post in posts:
            try:
                await screen().refresh_retired(it, post)
            except Exception as exc:
                tasks.propagate(exc)
                log.exception("Could not update retired post for request %s", it.id)


async def toggle(it, *, character, key, revision, confirm=None, asked=None):
    path = it.client.db_path
    lang = replies.language(path, it)
    if confirm and not await interactions.confirmation.prompt_answers(it, confirm):
        return
    action = Action("archive" if key == "archive" else "sheet.restore", character, data=dict(revision=revision))
    req = Request(str(it.id), str(it.user.id), str(it.channel_id), action)

    def review(call):
        outcome = housekeeping.toggle(call, reviewing=True, lang=lang)
        if outcome.status == "refused":
            raise authority.Cancel(outcome)
        return outcome

    def preview(context):
        return action_preview.preview_input(context, review, Expect())

    result = actions.run(path, req, partial(housekeeping.toggle, lang=lang), confirm=confirm, preview=preview)
    if result.status == "needs":
        terms = dict(do=key, character=character, revision=revision, listing=dict(category="live"))
        resume = partial(toggle, character=character, key=key, revision=revision)
        return await interactions.ask_confirmation(it, result, lang, resume, confirm=confirm,
                                                   ask=sheets._ask(it, terms, danger=True, asked=asked))
    if result.status in ("replayed", "cancelled"):
        return await interactions.confirmation.closed(it, result, lang)
    if result.status != "done":
        return await replies.private(it, localize(result.why, lang) if hasattr(result.why, "code")
                                     else render("give_changed", lang))
    if key == "archive":
        await retired(it, character, "archived", posts=result.retired_posts)
        await interactions.announcements(it, result)
    text, view = sheets.draw(it, key="list", listing=dict(category="archived" if key == "archive" else "live"))
    return await replies.screen(it, localize(result.detail, lang) + "\n" + text, view)


def draw(ask, viewer, lang):
    if not settings.DISCORD_GIVE:
        return Drawn(render("give_disabled", lang), ())
    keys = ("accept", "decline", "withdraw")
    if viewer is not None:
        if str(viewer) == ask.snapshot["owner"]:
            keys = ("review_work", "withdraw") if ask.snapshot.get("review") else ("withdraw",)
        else:
            keys = ("accept", "decline")
    return Drawn(render("give_post", lang, n=ask.character, sheet=ask.snapshot["name"],
                        old=ask.snapshot["owner"], new=ask.user, until=ask.snapshot["until"]),
                 tuple(Choice(key, render("give_" + key, lang))
                       for key in keys))


def kinds():
    # Two different people can end the same question. The press handler checks each choice under lock.
    return (Kind(housekeeping.OFFER, audience.ACTOR, draw, None, None,
                 lambda ask, viewer, lang: draw(ask, viewer, lang).text, press=press),)


def waiting(tx, user, outgoing):
    party = "json_extract(snapshot,'$.owner')" if outgoing else "user_id"
    return [n for n, in tx.execute(
        f"SELECT question_id FROM question_records WHERE status='open' AND kind=? AND {party}=? "
        "AND json_extract(snapshot,'$.until')>? ORDER BY question_id DESC",
        (housekeeping.OFFER, str(user), int(time.time())))]


def inbox_button(tx, view, viewer):
    if not settings.DISCORD_GIVE:
        return
    for outgoing, label in ((False, "give_inbox"), (True, "give_out")):
        if keys := waiting(tx, viewer.user, outgoing):
            view.add(render(label, viewer.lang, count=len(keys)), partial(inbox, outgoing=outgoing))
    row = tx.execute("SELECT question_id FROM question_records WHERE kind=? AND status!='open' "
                     "AND json_extract(snapshot,'$.owner')=? ORDER BY ended_at DESC,question_id DESC LIMIT 1",
                     (housekeeping.OFFER, viewer.user)).fetchone()
    if row:
        ask = read_in(tx, row[0])
        view.add(render("give_last", viewer.lang, n=ask.character), partial(last, key=ask.key))


def settlement(ask, lang):
    return render("give_settlement", lang, n=ask.character, sheet=ask.snapshot["name"],
                  old=ask.snapshot["owner"], new=ask.user)


async def last(it, *, key):
    if not settings.DISCORD_GIVE:
        return await disabled(it)
    ask = decisions.read(it.client.db_path, key)
    lang = replies.language(it.client.db_path, it)
    if not ask or ask.snapshot["owner"] != str(it.user.id):
        return await replies.private(it, render("give_owner", lang))
    text = render(transfer.settled_text(ask.answer, True), lang)
    if ask.answer == "accepted" and ask.snapshot.get("receipt"):
        text += "\n" + ask.snapshot["receipt"]
    return await replies.private(it, settlement(ask, lang) + "\n" + text)


async def inbox(it, *, page=0, outgoing=False):
    if not settings.DISCORD_GIVE:
        return await disabled(it)
    path = it.client.db_path
    lang = replies.language(path, it)
    await refresh(it)
    with get_conn(path) as tx:
        keys = waiting(tx, it.user.id, outgoing)
        page = min(page, len(keys) - 1)
        ask = read_in(tx, keys[page]) if keys else None
    if not ask:
        return await replies.private(it, render("give_empty", lang))
    view = sheets.Controls(it)
    decisions.attach(view, path, ask, lang, viewer=it.user.id)
    for i, label in ((page - 1, "give_previous"), (page + 1, "give_next")):
        if 0 <= i < len(keys):
            view.add(render(label, lang), partial(inbox, page=i, outgoing=outgoing))
    sheet_navigation.tag(view, it, "list", None, 0)
    return await replies.private(it, draw(ask, it.user.id, lang).text, view)


async def picker(it, *, character):
    if not settings.DISCORD_GIVE:
        return await disabled(it)
    lang = replies.language(it.client.db_path, it)
    if not getattr(it, "guild_id", None):
        return await replies.private(it, render("give_server", lang))
    view = sheets.Controls(it)
    select = discord.ui.UserSelect(placeholder=render("give_pick", lang))

    async def choose(interaction):
        if not settings.DISCORD_GIVE:
            return await disabled(interaction)
        if len(select.values) != 1:
            return await replies.private(interaction, render("give_member", lang))
        return await offer(interaction, character, select.values[0])

    select.callback = choose
    view.add_item(select)
    sheet_navigation.tag(view, it, "list", None, 0)
    return await replies.private(it, render("give_explain", lang), view)


async def membership(it, guild_id, user):
    if getattr(user, "bot", False):
        return "give_bot"
    if str(getattr(getattr(user, "guild", None), "id", "")) == str(guild_id):
        return None  # Discord resolved a member in this interaction.
    guild = it.client.get_guild(int(guild_id))
    if guild:
        try:
            member = await guild.fetch_member(int(user.id))
        except (discord.HTTPException, OSError):
            return "give_member"
        return "give_bot" if member.bot else None
    return "give_member"


async def linked_membership(it, path, character, owner, guild, receiver):
    with get_conn(path) as tx:
        servers = transfer.seat_servers(tx, character, owner)
    if str(guild) not in servers:
        for server in sorted(servers):
            if not await membership(it, server, receiver):
                return server
    return None


def recipient_language(path, user, fallback):
    with get_conn(path) as tx:
        return preferences.get_language(tx, user) if preferences.has_language(tx, user) else fallback


async def refusal(it, path, why, lang, *, character, sender, receiver=None, ask=None, warning=""):
    """Reply to every press. Attempt one private notice to the other player."""
    if getattr(why, "code", None) not in ("give_removed", "give_uninvited"):
        return await replies.private(it, localize(why, lang) + warning)

    def explain(user, language):
        role = Msg(GAME.roles.get(GAME.campaign_gm_role, "give_invite_gm"))
        action = Msg("give_invite_action")
        if str(user) == sender:
            return render("give_invite_giver", language, reason=why, role=role, action=action,
                          campaign=why.params["campaign"])
        retry = Msg("give_accept_again" if ask else "give_offer_again")
        return render("give_invite_receiver", language, reason=why, role=role, action=action, retry=retry)

    text = explain(it.user.id, lang)
    if transfer.claim_refusal(path, why, character, sender, ask.key if ask else None):
        party = receiver.id if not ask else sender if str(it.user.id) == ask.user else ask.user
        other = recipient_language(path, party, lang)
        try:
            if ask:
                await message_party(it, party, settlement(ask, other) + "\n" + explain(party, other))
            else:
                intro = render("give_blocked", other, old=sender, n=character)
                await receiver.send(intro + "\n" + explain(party, other), allowed_mentions=discord.AllowedMentions.none())
        except Exception as exc:
            tasks.propagate(exc)
            text += "\n" + render("give_party_dm_failed", lang)
    return await replies.private(it, text + warning)


async def offer(it, character, receiver):
    if not settings.DISCORD_GIVE:
        return await disabled(it)
    path = it.client.db_path
    lang = replies.language(path, it)
    if not getattr(it, "guild_id", None):
        return await replies.private(it, render("give_server", lang))
    guard = notifications.link_guard(it, path=path)
    await replies.defer_private(it)
    if why := await membership(it, it.guild_id, receiver):
        return await replies.private(it, render(why, lang))
    sender = str(it.user.id)
    verified = await linked_membership(it, path, character, sender, it.guild_id, receiver)
    replaced, notes = [], []
    result = transfer.issue(path, character, sender, str(receiver.id), it.guild_id, it.channel_id,
                            replaced=replaced, verified=verified, notes=notes)
    for key in replaced:
        await grey(it, path, key, lang)
    if result.status != "done":
        return await refusal(it, path, result.why, lang, character=character, sender=sender, receiver=receiver)
    ask = decisions.read(path, result.detail)
    from engine.discord import decision_posts
    notifications.pending(it, result.notify)
    extra = "".join("\n" + localize(note, lang) for note in notes)
    try:
        await decision_posts.publish(it, path, ask, lang, None, None, notify=result.notify, guard=guard)
        # A replacement can commit while Discord is delivering the first post.
        await grey(it, path, ask.key, lang)
    except Exception as exc:
        tasks.propagate(exc)
        return await replies.private(it, notifications.failure(it, lang, render("give_failed", lang)) + extra)
    sent = render("give_sent", lang, new=ask.user) + extra
    if ask.snapshot.get("review"):
        return await review_buttons(it, path, ask, lang, sent, [Choice("review_work", render("give_review_work", lang))])
    return await replies.private(it, sent)


async def review_buttons(it, path, ask, lang, text, buttons):
    view = sheets.Controls(it)
    for button in buttons:
        callback = partial(decisions._live, path=path, key=ask.key, choice=button.key, view=view)
        view.add_item(decisions.choice_button(button, decisions.custom_id(ask.key, button.key), lang,
                                              audience.ACTOR, callback))
    return await replies.private(it, text, view)


async def press(it, path, ask, choice, lang):
    if not settings.DISCORD_GIVE:
        return await disabled(it)
    await replies.defer_private(it)
    actor = str(it.user.id)
    verified = member_error = None
    if choice.startswith(("ok_", "leave_")) and not controls.on_message(it, decisions.custom_id(ask.key, choice)):
        return await replies.private(it, render("give_review_again" if choice.startswith("leave_") else "give_again", lang))
    if choice not in ("accept", "decline", "withdraw", "review_work") and not choice.startswith(("ok_", "leave_")):
        return await replies.private(it, render("action_gone", lang))
    if ask.status == "open" and actor == ask.user and choice not in ("decline", "withdraw"):
        member_error = await membership(it, ask.snapshot["guild"], it.user)
        if not member_error:
            verified = await linked_membership(it, path, ask.character, ask.snapshot["owner"],
                                               ask.snapshot["guild"], it.user)
    result = transfer.answer(path, ask.key, actor, str(it.channel_id),
                             choice, str(it.id), lang, member_error, verified=verified)
    updated = await grey(it, path, ask.key, lang)
    warning = "" if updated else "\n" + render("give_grey_failed", lang)
    if result.status == "refused":
        return await refusal(it, path, result.why, lang, character=ask.character,
                             sender=ask.snapshot["owner"], ask=ask, warning=warning)
    if result.status == "needs":
        p = result.detail
        if actor == ask.snapshot["owner"]:
            if not p.unfinished:
                return await replies.private(it, render("give_clear", lang))
            buttons = [Choice(f"leave_{item.record}", localize(item.forfeit, lang), "danger")
                       for item in p.unfinished if item.forfeit]
            text = "\n".join(localize(item.refusal, lang) for item in p.unfinished)
            if not buttons:
                return await replies.private(it, text)
            # A Discord view holds 25 buttons. Every test gets its own choice.
            for start in range(0, len(buttons), 25):
                heading = text if not start else render("give_review_work", lang)
                await review_buttons(it, path, ask, lang, heading, buttons[start:start + 25])
            return
        text = p.receipt(lang, preview=True)
        if p.unfinished:
            return await replies.private(it, text)
        return await review_buttons(it, path, ask, lang, text, [Choice(p.code(), render("give_confirm", lang), "danger")])
    if result.status != "done":
        return await replies.private(it, render("give_accepted" if result.status == "replayed" else "give_changed", lang))
    await deliver(it, path, ask, result, lang, warning)


async def message_party(it, user, direct):
    recipient = it.client.get_user(int(user)) or await it.client.fetch_user(int(user))
    for part in replies.split_message(direct):
        await recipient.send(part, allowed_mentions=discord.AllowedMentions.none())


async def deliver(it, path, ask, result, lang, warning):
    """Each recipient gets an independent attempt after the transaction commits."""
    actor = str(it.user.id)
    p = result.detail
    moved = isinstance(p, transfer.Plan)
    text = p.receipt(lang) if moved else localize(p, lang)
    try:
        if actor == ask.user:
            direct = text if moved else settlement(ask, lang) + "\n" + text
            try:
                await message_party(it, ask.snapshot["owner"], direct)
            except Exception as exc:
                tasks.propagate(exc)
                text += "\n" + render("give_dm_failed", lang)
        await replies.private(it, text + warning)
    finally:
        # A failed receipt must not suppress a committed campaign's public notices.
        for post in result.announcements:
            for target in post.targets:
                try:
                    await post_views.publish(it, path, post.campaign, (target,), post.text, lang,
                                             post.prior_links, notify=post.notify, require_link=True)
                except Exception as exc:
                    tasks.propagate(exc)
                    log.warning("Campaign notice failed (%s)", type(exc).__name__)


def panel(ctx, cid, card):
    """Surface the latest changes even for a table with no current channel."""
    with get_conn(ctx.db_path) as tx:
        rows = tx.execute("SELECT character_id,lines,created_at,actor,reason FROM events WHERE kind=? AND campaign_id=? "
                          "ORDER BY event_id DESC LIMIT 5", (transfer.MOVED, cid)).fetchall()
    if rows:
        lines = []
        for n, raw, when, actor, reason in rows:
            item = json.loads(raw)[0]
            prefix = render("give_host", ctx.lang) + " · " if actor == "host" else ""
            lines.append(prefix + render("give_log", ctx.lang, n=n, old=item["old"], new=item["new"], when=when))
            if actor == "host" and reason.startswith("Host move - "):
                lines.append(reason.removeprefix("Host move - "))
        from engine.discord import waiting
        card.insert_field_at(0, name=render("give_log_title", ctx.lang),
                             value=limits.fit("\n".join(lines), limits.FIELD_VALUE), inline=False)
        waiting.trim(card)
    return card
