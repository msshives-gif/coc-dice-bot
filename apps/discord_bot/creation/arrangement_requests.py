"""One exception to the rearrange rule, bound to the draft the player saw."""
import json
from dataclasses import replace

import discord

from apps.discord_bot.posts.panels import service
from cocbot.campaigns import questions
from cocbot.characters.models import STATUS_DRAFT
from cocbot.characters.service import InvestigatorService
from cocbot.mechanics import arrangement
from cocbot.mechanics.derived import CHARACTERISTICS
from engine.discord import sheet_receipts, decision_posts, decisions, decision_types, replies
from engine.errors import CharacterError, InvalidState
from engine.storage import builds, requests
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.storage.questions import finish, revise
from engine.table import audience, pings
from engine.table.console_text import mention
from engine.text.i18n import Msg, decode_msgs, render
from engine.text.post_text import escape_markdown

KIND = "creation.arrange"


def latest(tx, iid):
    row = tx.execute("SELECT question_id FROM question_records WHERE kind=? AND character_id=? "
                     "ORDER BY question_id DESC LIMIT 1", (KIND, iid)).fetchone()
    return decision_types.read_in(tx, row[0]) if row else None


def basis(inv):
    return dict(before=inv.characteristics, record=inv.char_rolls, core=inv.core_characteristic,
                campaign=inv.creation_campaign_id, owner=str(inv.owner_user_id), status=inv.status)


def matches(inv, data):
    rolls = arrangement.live_rolls(inv)
    values = data["values"]
    return (inv.status == STATUS_DRAFT and basis(inv) == data.get("basis") and rolls
            and inv.characteristics != values and arrangement.same_values(rolls, values)
            and arrangement.problems(rolls, values, inv.core_characteristic if inv.is_pulp else None))


def current(tx, ask):
    try:
        inv = InvestigatorService(tx).get(ask.user, ask.character, include_archived=False)
        data = ask.snapshot
        sheet_receipts.guard_link(tx, ask.channel, expected=tuple(data["link"]),
                             parent=data.get("thread", {}).get(ask.channel))
        if inv.creation_campaign_id == ask.campaign and matches(inv, data):
            return inv
    except (CharacterError, sheet_receipts.DestinationChanged):
        pass
    return None


def on_card(tx, inv):
    ask = latest(tx, inv.id)
    if not ask or ask.user != str(inv.owner_user_id):
        return None
    if ask.status == "open":
        return ask if current(tx, ask) else replace(ask, status="stale", answer="expired")
    if ask.answer == "approve":
        if (ask.campaign == inv.creation_campaign_id and ask.snapshot["values"] == inv.characteristics
                and any(getattr(m, "code", None) == "arr_keeper_note" for m in decode_msgs(inv.creation_notes))):
            return ask
        return None
    if ask.snapshot.get("closed_on", ask.snapshot.get("basis")) == basis(inv):
        return ask
    return None


def remember_change(tx, ask):
    try:
        inv = InvestigatorService(tx).get(ask.user, ask.character)
    except CharacterError:
        return
    revise(tx, ask.key, json.dumps(dict(ask.snapshot, closed_on=basis(inv))))


def result(ask, lang):
    if ask.status == "open":
        return render("arr_waiting", lang)
    code = {"approve": "arr_keeper_note", "refuse": "arr_refused_request", "withdraw": "arr_withdrawn",
            "undelivered": "arr_unposted"}.get(ask.answer, "arr_expired")
    return render(code, lang)


def _draw(ask, viewer, lang):
    return decision_types.Drawn(ask.snapshot["prompt"], (
        decision_types.Choice("approve", render("arr_approve", lang), style="success"),
        decision_types.Choice("refuse", render("arr_refuse", lang), style="danger")))


def _answer(call):
    ask = call.ask
    inv = current(call.tx, ask)
    if inv is None:
        remember_change(call.tx, ask)
        return decision_types.Outcome(render("arr_expired", call.lang), stored="expired")
    if str(call.presser) == ask.user:
        raise InvalidState(Msg("arr_other_keeper"))
    if call.choice == "approve":
        InvestigatorService(call.tx).approve_arrangement(
            ask.user, inv.id, ask.snapshot["values"], revision=inv.rev, record=inv.char_rolls,
            campaign=ask.campaign, approver=call.presser)
    return decision_types.Outcome(render("arr_keeper_note" if call.choice == "approve" else "arr_refused_request",
                                    call.lang))


async def _update(it, path, ask, lang):
    data = ask.snapshot
    text = data["prompt"] + "\n" + result(ask, data["lang"])
    try:
        await decision_posts.update_post(it, path, ask.key, data["lang"], text, tuple(data["link"]))
    except (discord.DiscordException, OSError, LookupError, AttributeError):
        await replies.private(it, render("arr_result_private", lang))


async def _present(it, path, ask, lang, done, host):
    closed = decisions.read(path, ask.key)
    try:
        await replies.private(it, done.lines)
    except (discord.DiscordException, OSError, RuntimeError):
        # Even a failed private reservation must not suppress the channel or player copy.
        pass
    await _update(it, path, closed, lang)
    # A DM is best effort. The stored answer also appears when the owner reopens Rearrange.
    try:
        player = it.client.get_user(int(ask.user)) or await it.client.fetch_user(int(ask.user))
        await player.send(f"**{escape_markdown(ask.snapshot['name'])}** · " + result(closed, ask.snapshot["lang"]),
                          allowed_mentions=discord.AllowedMentions.none())
    except (discord.DiscordException, OSError, AttributeError, ValueError):
        pass


def decision_kinds():
    return (decision_types.Kind(KIND, audience.GM, _draw, lambda tx, ask, presser: None, _answer,
                           lambda ask, viewer, lang: None, complete=_present, public_post=True, ended=result,
                           close_invalid=_close_invalid),)


def earlier(ask, lang):
    if ask.answer == "approve":
        values = ", ".join(f"{k} {ask.snapshot['values'][k]}" for k in CHARACTERISTICS)
        return render("arr_previous_approval", lang, values=values)
    return render("arr_previous", lang, result=result(ask, lang))


async def close_changed(it, ctx, iid, key=None, *, recovered=False):
    """A card with a request can only close that request, never a later one."""
    with service(ctx) as svc:
        ask = latest(svc.conn, iid) if key is None else decision_types.read_in(svc.conn, key)
        if not ask or ask.kind != KIND or ask.character != iid or ask.user != str(ctx.owner_id):
            return render("action_gone", ctx.lang) if key is not None else None
        if ask.status != "open":
            return earlier(ask, ctx.lang) if key is not None else None
    closed = await _close_invalid(it, ctx.db_path, ask, ctx.lang)
    return render("arr_closed_changed", ctx.lang) if recovered and closed else closed


async def _close_invalid(it, path, ask, lang):
    with get_conn(path) as tx:
        if current(tx, ask):
            return None
    await replies.defer_private(it)
    with get_conn(path) as conn, one_tx(conn) as tx:
        ask = decision_types.read_in(tx, ask.key)
        if not ask or ask.status != "open" or current(tx, ask):
            return None
        remember_change(tx, ask)
        finish(tx, ask.key, "stale", str(it.user.id), "expired")
    closed = decisions.read(path, ask.key)
    await _update(it, path, closed, lang)
    return result(closed, lang)


async def request(it, preview, reason):
    ctx, inv = preview.ctx, preview.inv
    path, lang, campaign = ctx.db_path, ctx.lang, inv.creation_campaign_id
    values = preview.pending
    numbers = ", ".join(f"**{k} {values[k]}**" if values[k] != inv.characteristics[k] else f"{k} {values[k]}"
                        for k in CHARACTERISTICS)
    press = builds.current.get()
    if press and press.actor != press.build.owner:
        prompt = render("arr_helper_request", lang, who=mention(press.actor), owner=mention(ctx.owner_id),
                        name=escape_markdown(inv.name))
    else:
        prompt = render("arr_request", lang, who=mention(ctx.owner_id), name=escape_markdown(inv.name))
    data = dict(basis=basis(inv), values=values, name=inv.name, lang=lang,
                prompt=f"{prompt}\n{numbers}\n{reason}")
    if press:
        data["presser"] = press.actor
    with get_conn(path) as tx:
        old = latest(tx, inv.id)
        if old and old.status == "open":
            raise InvalidState(Msg("arr_already_asked"))
        targets = requests.destinations(tx, campaign, it.channel_id)
    channel, target, link = await sheet_receipts.campaign_target(it, path, targets)
    with get_conn(path) as conn, one_tx(conn) as tx:
        fresh = InvestigatorService(tx).get(ctx.owner_id, inv.id, include_archived=False)
        if not matches(fresh, data):
            raise InvalidState(Msg("arr_expired"))
        sheet_receipts.guard_link(tx, target, expected=link)
        old = latest(tx, inv.id)
        if old and old.status == "open":
            raise InvalidState(Msg("arr_already_asked"))
        # questions.ask captures the current thread parent. Keep the resolved parent for an inherited link too.
        if str(link[1]) != target:
            data["thread"] = {target: str(link[1])}
        key = questions.ask(tx, "creation.arrange", dict(data, link=link), "keeper", user=str(ctx.owner_id),
                            campaign=campaign, investigator=inv.id, channel=target)
        ask = decision_types.read_in(tx, key)
        notify = pings.recipients(it.user.id, tx=tx, request=campaign)
    try:
        await decision_posts.publish(it, path, ask, lang, channel, link, notify=notify)
    except (discord.DiscordException, OSError, AttributeError, LookupError):
        with get_conn(path) as conn, one_tx(conn) as tx:
            finish(tx, key, "stale", str(ctx.owner_id), "undelivered")


async def withdraw(it, ctx, iid, key):
    with service(ctx, atomic=True) as svc:
        ask = decision_types.read_in(svc.conn, key)
        if not ask or ask.kind != KIND or ask.character != iid or ask.user != str(ctx.owner_id):
            raise InvalidState(Msg("action_gone"))
        if ask.status != "open":
            return earlier(ask, ctx.lang)
        if latest(svc.conn, iid).key != key:
            raise InvalidState(Msg("action_gone"))
        if current(svc.conn, ask):
            finish(svc.conn, key, "withdrawn", ask.user, "withdraw")
        else:
            remember_change(svc.conn, ask)
            finish(svc.conn, key, "stale", ask.user, "expired")
    closed = decisions.read(ctx.db_path, key)
    await _update(it, ctx.db_path, closed, ctx.lang)
    return result(closed, ctx.lang)
