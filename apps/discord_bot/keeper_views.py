"""Keeper Console: private roster, investigator detail, adjustments, conditions, history.

Views never decide permissions. Each button, select and modal calls
``CampaignService`` with the *clicking* user's ID, so a Keeper who loses
their role while a panel is open is refused on the next click. ``OwnedView``
additionally keeps other users from pressing someone else's panel.
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Awaitable, Callable, Dict, Iterator, List, Optional, Tuple

import discord

from apps.discord_bot.questions import Question, QuestionView, QuestionModal

from apps.discord_bot.views import PANEL_TIMEOUT, Ctx, OwnedView, reply_error
from cocbot.campaigns.quick_adjust import refuse_if_changed
from cocbot.campaigns.questions import absolute_values
from cocbot.campaigns.service import RESOURCES, CampaignService, RosterEntry, resource_max, resource_value
from cocbot.characters.service import CharacterError, InvalidState, NotFound
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label, localized_names, render
from cocbot.ui.keeper_text import (
    Screen,
    change_lines,
    detail_screen,
    event_line,
    history_text,
    mention,
    parse_adjust,
    resource_name,
    roster_screen,
)

ROSTER_COLOR = discord.Color.dark_purple()


@contextmanager
def campaigns(ctx: Ctx) -> Iterator[CampaignService]:
    with get_conn(ctx.db_path) as conn:
        yield CampaignService(conn)


def to_embed(screen: Screen, color: discord.Color = ROSTER_COLOR) -> discord.Embed:
    e = discord.Embed(title=screen.title, description=screen.description or None, color=color)
    for name, value in screen.fields:
        e.add_field(name=name[:256], value=(value or "—")[:1024], inline=False)
    if screen.footer:
        e.set_footer(text=screen.footer)
    return e


def t(ctx: Ctx, code: str, **kw) -> str:
    return render(code, ctx.lang, **kw)


def btn(ctx: Ctx, code: str, style=discord.ButtonStyle.secondary, emoji: Optional[str] = None,
        row: int = 0, disabled: bool = False) -> discord.ui.Button:
    return discord.ui.Button(label=label(code, ctx.lang, 80), style=style, emoji=emoji, row=row, disabled=disabled)


# --- screens -----------------------------------------------------------------------------

def render_roster(ctx: Ctx, campaign_id: int) -> Tuple[discord.Embed, "RosterView"]:
    with campaigns(ctx) as svc:
        camp, member = svc.get(ctx.owner_id, campaign_id)
        entries = svc.roster(ctx.owner_id, campaign_id)          # Keeper roles only
        pending = svc.pending(ctx.owner_id, campaign_id)
        version, rules = svc.rules(ctx.owner_id, campaign_id)
    screen = roster_screen(camp.name, entries, len(pending), version, rules, member.role, ctx.lang,
                           ended=camp.status != "active")       # closing sweep K, K-2
    return to_embed(screen), RosterView(ctx, campaign_id, entries, pending)


def render_detail(ctx: Ctx, campaign_id: int, investigator_id: int) -> Tuple[discord.Embed, "DetailView"]:
    from apps.discord_bot.views import creation_notes_field
    with campaigns(ctx) as svc:
        entry = svc.entry(ctx.owner_id, campaign_id, investigator_id)
        recent = svc.history(ctx.owner_id, campaign_id, investigator_id, limit=5)
        notes = creation_notes_field(svc.conn, entry.investigator, ctx.lang)   # the Keeper's language
        skills = localized_names(svc.conn)                  # a sheet line's skill in the Keeper's language
        from cocbot.campaigns.sanity_day import day_line   # lane S2: Sanity lost today
        day = day_line(svc.conn, campaign_id, investigator_id, ctx.lang)
        from cocbot.campaigns.sanity_used import tally_line   # lane IN: getting used to a horror
        used = tally_line(svc.conn, campaign_id, investigator_id, ctx.lang)
        day = f"{day}\n{used}" if used else day
    return to_embed(detail_screen(entry, recent, ctx.lang, notes, skills, day)), DetailView(ctx, campaign_id, entry)


HISTORY_PAGE = 15          # lines on one page of the History screen (fix FX2: Older / Newer reach every line)


def render_history(ctx: Ctx, campaign_id: int, investigator_id: Optional[int],
                   start: int = 0, prev: Tuple[int, ...] = ()) -> Tuple[discord.Embed, "HistoryView"]:
    """``start``: how many newer lines come before this page; ``prev``: the starts of the pages before it (Newer).
    A page holds as many lines as fit (up to HISTORY_PAGE), and Older starts after the last one shown (fix FX3)."""
    start, prev = max(0, int(start)), tuple(prev)
    with campaigns(ctx) as svc:
        camp, _ = svc.get(ctx.owner_id, campaign_id)
        events = svc.history(ctx.owner_id, campaign_id, investigator_id, limit=HISTORY_PAGE + 1, offset=start)
        if not events and start:                # the page emptied since (fewer lines): back to the first page
            start, prev = 0, ()
            events = svc.history(ctx.owner_id, campaign_id, investigator_id, limit=HISTORY_PAGE + 1)
        names: Dict[int, str] = {e.investigator.id: e.investigator.name for e in svc.roster(ctx.owner_id, campaign_id)}
        # fix run FX13X, X-3: a line about an investigator no longer on the roster (left, or the campaign ended)
        # names them from the line's own investigator id
        for iid in {e.investigator_id for e in events if e.investigator_id is not None} - set(names):
            r = svc.conn.execute("SELECT name FROM investigators WHERE investigator_id=?", (int(iid),)).fetchone()
            if r is not None:
                names[int(iid)] = r[0]
        skills = localized_names(svc.conn)                  # a sheet line's skill in the Keeper's language
    size, shown = 0, 0
    for e in events[:HISTORY_PAGE]:             # as many lines as fit; at least one
        size += len(event_line(e, ctx.lang, names, skills)) + 1
        if shown and size > 3900:
            break
        shown += 1
    older = len(events) > shown
    events = events[:shown]
    title_name = names.get(investigator_id, camp.name) if investigator_id else camp.name
    body = history_text(events, ctx.lang, names, skills=skills, limit=10 ** 6)[:3900]
    if start or older:
        body += "\n\n" + t(ctx, "fx2_history_page", page=len(prev) + 1, first=start + 1, last=start + len(events))
    screen = Screen(label("kp_history_title", ctx.lang, 256, name=title_name), body)
    return to_embed(screen), HistoryView(ctx, campaign_id, investigator_id, events, names, skills, start=start,
                                         prev=prev, older=older)


async def show(interaction: discord.Interaction, ctx: Ctx, builder: Callable[[], Tuple[discord.Embed, discord.ui.View]],
               content: Optional[str] = None) -> None:
    """Rebuild a screen and replace the panel message with it (errors go to an ephemeral reply)."""
    try:
        embed, view = builder()
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    await interaction.response.edit_message(content=content, embed=embed, view=view)


# --- public lines in the campaign's channel (lane Un-c) ----------------------------------------

def keeper_mention(conn, campaign_id: int) -> str:
    """The primary Keeper's mention ('' when the campaign has none)."""
    r = conn.execute("SELECT user_id FROM campaign_members WHERE campaign_id=? AND role='keeper' AND status='active'",
                     (int(campaign_id),)).fetchone()
    return mention(r[0]) if r else ""


def post_channel(db_path: str, campaign_id: int, here: Optional[object]) -> Optional[str]:
    """Where a campaign's public line goes. No channel is stored as the main one: the channel the action happened in
    when it is one of the campaign's, else the first linked; None when it has none."""
    with get_conn(db_path) as conn:
        linked = [r[0] for r in conn.execute("SELECT channel_id FROM campaign_channels WHERE campaign_id=? "
                                             "ORDER BY added_at, rowid", (int(campaign_id),))]
    if not linked:
        return None
    return str(here) if here is not None and str(here) in linked else linked[0]


async def announce(interaction: discord.Interaction, db_path: str, campaign_id: int, text: str, lang: str,
                   view: Optional[discord.ui.View] = None) -> bool:
    """Post one public line in the campaign's channel after the action has answered (lane Un-c, C2 and C3). The action
    stands whatever happens here: when the line cannot be posted (no channel, no permission, the channel gone), the
    person who acted is told privately that the other side was not notified. Returns whether it was posted."""
    import logging
    here = getattr(interaction, "channel_id", None)
    target = post_channel(db_path, campaign_id, here)
    try:
        if target is None:
            raise LookupError("no linked channel")
        # lanes S1, S2: a dying hero's or a Sanity loss's buttons, on the last message of a long post (send_parts)
        from apps.discord_bot.sanity_day_views import send_parts
        if here is not None and str(here) == target:
            await send_parts(interaction.followup.send, interaction.followup.send, text, view)
        else:
            client = interaction.client
            channel = client.get_channel(int(target)) or await client.fetch_channel(int(target))
            await send_parts(channel.send, channel.send, text, view)
        return True
    except Exception:                                   # noqa: BLE001 - any failure: the action stands; say so
        logging.getLogger(__name__).info("campaign %s: public line not posted", campaign_id, exc_info=True)
    try:
        await interaction.followup.send(render("un_not_notified", lang), ephemeral=True)
    except Exception:                                   # noqa: BLE001
        logging.getLogger(__name__).warning("campaign %s: could not tell the actor either", campaign_id)
    return False


# --- generic confirmation ----------------------------------------------------------------

class ConfirmView(Question, OwnedView):
    """Two-step confirmation: the action runs only on Confirm, and is re-authorized then."""

    def __init__(self, ctx: Ctx, on_confirm: Callable[[discord.Interaction], Awaitable[None]],
                 on_cancel: Callable[[discord.Interaction], Awaitable[None]]):
        super().__init__(ctx)
        self._on_confirm, self._on_cancel = on_confirm, on_cancel
        self.confirm_button = btn(ctx, "kp_btn_confirm", discord.ButtonStyle.danger, "✔️")
        self.cancel_button = btn(ctx, "kp_btn_cancel")
        self.confirm_button.callback = self._confirm  # type: ignore[assignment]
        self.cancel_button.callback = self._cancel    # type: ignore[assignment]
        self.add_item(self.confirm_button)
        self.add_item(self.cancel_button)

    async def _confirm(self, interaction: discord.Interaction) -> None:
        await self._on_confirm(interaction)

    async def _cancel(self, interaction: discord.Interaction) -> None:
        if hasattr(self, "question_id"):
            try:
                with self.answering(interaction, "cancel", withdrawn=True):
                    pass
            except CharacterError as exc:
                await reply_error(interaction, exc, self.ctx)
                return
        await self._on_cancel(interaction)


Post = Optional[Tuple[int, str]]        # lane Un-c: (campaign, public line) to post once the action has answered


async def ask_confirmation(interaction: discord.Interaction, ctx: Ctx, prompt: str,
                           action: Callable[[], object], back: Callable[[], Tuple[discord.Embed, discord.ui.View]],
                           *, campaign=None, investigator=None, data=None, resources=None,
                           ) -> None:
    """Replace the panel with a confirm/cancel prompt. ``action`` returns the success text, or (text, Post)."""

    async def confirm(it: discord.Interaction) -> None:
        try:
            with view.answering(it, "confirm"):
                done = action()
        except CharacterError as e:
            await reply_error(it, e, ctx)
            return
        done, post = done if isinstance(done, tuple) else (done, None)
        await show(it, ctx, back, content=done)
        if post is not None:
            await announce(it, ctx.db_path, post[0], post[1], ctx.lang, *post[2:])

    async def cancel(it: discord.Interaction) -> None:
        await show(it, ctx, back, content=t(ctx, "kp_cancelled"))

    embed = discord.Embed(description=prompt[:4000], color=discord.Color.orange())
    view = ConfirmView(ctx, confirm, cancel)
    view.ask(ctx.db_path, "console", "opener_keeper" if campaign else "opener", user=ctx.owner_id,
             campaign=campaign, investigator=investigator, channel=ctx.channel_id, data=data,
             prompt=prompt, typed=(data["raw"], resources) if resources else None,
             event=data.get("event") if data else None, condition=data.get("condition") if data else None)
    await interaction.response.edit_message(content=None, embed=embed, view=view)


# --- roster --------------------------------------------------------------------------------

class RosterView(OwnedView):
    def __init__(self, ctx: Ctx, campaign_id: int, entries: List[RosterEntry], pending):
        super().__init__(ctx)
        self.campaign_id = campaign_id
        if entries:
            self.pick = discord.ui.Select(placeholder=label("kp_pick_investigator", ctx.lang, 150), row=0, options=[
                discord.SelectOption(label=e.investigator.name[:100], value=str(e.investigator.id),
                                     description=_resources_short(e)[:100])
                for e in entries[:25]])
            self.pick.callback = self._pick  # type: ignore[assignment]
            self.add_item(self.pick)
        if pending:
            options = []
            for m, inv in pending[:25]:
                text = (render("kp_request_line", ctx.lang, user=m.user_id, name=inv.name) if inv
                        else render("kp_request_gone", ctx.lang, user=m.user_id)).replace("**", "")
                options.append(discord.SelectOption(label=(inv.name if inv else m.user_id)[:100], value=m.user_id,
                                                    description=text[:100]))
            self.requests = discord.ui.Select(placeholder=label("kp_pick_request", ctx.lang, 150), row=1,
                                              options=options)
            self.requests.callback = self._request  # type: ignore[assignment]
            self.add_item(self.requests)
        refresh = btn(ctx, "kp_btn_refresh", emoji="🔄", row=2)
        refresh.callback = self._refresh  # type: ignore[assignment]
        history = btn(ctx, "kp_btn_campaign_history", emoji="📜", row=2)
        history.callback = self._history  # type: ignore[assignment]
        self.add_item(refresh)
        self.add_item(history)

    async def _pick(self, interaction: discord.Interaction) -> None:
        inv_id = int(self.pick.values[0])
        await show(interaction, self.ctx, lambda: render_detail(self.ctx, self.campaign_id, inv_id))

    async def _request(self, interaction: discord.Interaction) -> None:
        user_id = self.requests.values[0]
        await show(interaction, self.ctx, lambda: render_request(self.ctx, self.campaign_id, user_id))

    async def _refresh(self, interaction: discord.Interaction) -> None:
        await show(interaction, self.ctx, lambda: render_roster(self.ctx, self.campaign_id))

    async def _history(self, interaction: discord.Interaction) -> None:
        await show(interaction, self.ctx, lambda: render_history(self.ctx, self.campaign_id, None))


def _resources_short(entry: RosterEntry) -> str:
    inv = entry.investigator
    parts = []
    for f in RESOURCES:
        v, m = resource_value(inv, f), resource_max(inv, f)
        parts.append(f"{f.upper()} {'—' if v is None else v}" + (f"/{m}" if m is not None and f != "luck" else ""))
    return " · ".join(parts)


# --- join requests -------------------------------------------------------------------------

def render_request(ctx: Ctx, campaign_id: int, user_id: str) -> Tuple[discord.Embed, "RequestView"]:
    from cocbot.ui.pulp_text import notes_text
    with campaigns(ctx) as svc:
        pending = {m.user_id: inv for m, inv in svc.pending(ctx.owner_id, campaign_id)}
        inv = pending.get(user_id)
        notes = svc.join_warnings(campaign_id, inv) if inv is not None else ()
    if user_id not in pending:
        raise NotFound(Msg("no_request"))
    text = (t(ctx, "kp_request_line", user=mention(user_id), name=inv.name) if inv
            else t(ctx, "kp_request_gone", user=mention(user_id)))
    if notes:          # fix round FX3, FX9: shown before the Keeper approves; they never block
        text += "\n" + notes_text(notes, ctx.lang)
    return (discord.Embed(description=text, color=ROSTER_COLOR),
            RequestView(ctx, campaign_id, user_id, inv.id if inv is not None else None))


class RequestView(Question, OwnedView):
    def __init__(self, ctx: Ctx, campaign_id: int, user_id: str, investigator_id: Optional[int] = None):
        super().__init__(ctx)
        self.campaign_id, self.user_id = campaign_id, user_id
        self.investigator_id = investigator_id          # lane Un fix, F6: the investigator this screen showed
        for code, style, cb in (("kp_btn_approve", discord.ButtonStyle.success, self._approve),
                                ("kp_btn_deny", discord.ButtonStyle.danger, self._deny),
                                ("kp_btn_back", discord.ButtonStyle.secondary, self._back)):
            b = btn(ctx, code, style)
            b.callback = cb  # type: ignore[assignment]
            self.add_item(b)

        self.ask(ctx.db_path, "join", "opener_keeper", user=ctx.owner_id, campaign=campaign_id,
                 investigator=investigator_id, channel=ctx.channel_id, data=dict(guild=ctx.guild_id, user=user_id))

    def _roster(self):
        return render_roster(self.ctx, self.campaign_id)

    async def _approve(self, interaction: discord.Interaction) -> None:
        from cocbot.ui.pulp_text import notes_text
        try:
            with self.answering(interaction, "approve"), campaigns(self.ctx) as svc:
                inv = {m.user_id: i for m, i in svc.pending(interaction.user.id, self.campaign_id)}.get(self.user_id)
                if (inv.id if inv is not None else None) != self.investigator_id:    # lane Un fix, F6
                    raise InvalidState(Msg("un_request_changed"))
                svc.approve(interaction.user.id, self.campaign_id, self.user_id)
                notes = svc.join_warnings(self.campaign_id, inv) if inv is not None else ()
                camp = svc._campaign(self.campaign_id)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        content = t(self.ctx, "cs_k_approved", name=inv.name) if inv else t(self.ctx, "kp_approved")   # cs K, K-4
        if notes:
            content += "\n" + notes_text(notes, self.ctx.lang)
        await show(interaction, self.ctx, self._roster, content=content[:2000])
        post = t(self.ctx, "un_post_approved", user=mention(self.user_id), name=inv.name if inv else "?",
                 campaign=camp.name)
        low = [n for n in notes if getattr(n, "code", None) in ("cs_k_join_low_hp", "b14m_join_note")]   # cs K, K-1; b14m
        if low:
            post += "\n" + notes_text(low, self.ctx.lang)
        await announce(interaction, self.ctx.db_path, self.campaign_id, post, self.ctx.lang)   # lane Un-c

    async def _deny(self, interaction: discord.Interaction) -> None:
        def action():
            with campaigns(self.ctx) as svc:
                inv = {m.user_id: i for m, i in svc.pending(interaction.user.id, self.campaign_id)}.get(self.user_id)
                svc.deny(interaction.user.id, self.campaign_id, self.user_id)
                camp = svc._campaign(self.campaign_id)
            post = t(self.ctx, "un_post_denied", user=mention(self.user_id), name=inv.name if inv else "?",
                     campaign=camp.name)
            return t(self.ctx, "kp_denied"), (self.campaign_id, post)
        await ask_confirmation(interaction, self.ctx, t(self.ctx, "kp_btn_deny") + f" — {mention(self.user_id)}?",
                               action, self._roster, campaign=self.campaign_id, investigator=self.investigator_id,
                               data=dict(deny=self.user_id, guild=self.ctx.guild_id))

    async def _back(self, interaction: discord.Interaction) -> None:
        await show(interaction, self.ctx, self._roster)


# --- investigator detail -------------------------------------------------------------------

class DetailView(OwnedView):
    def __init__(self, ctx: Ctx, campaign_id: int, entry: RosterEntry):
        super().__init__(ctx)
        self.campaign_id = campaign_id
        self.investigator_id = entry.investigator.id
        self.name = entry.investigator.name
        adjust = btn(ctx, "kp_btn_adjust", discord.ButtonStyle.primary, "❤️", row=0)
        adjust.callback = self._adjust  # type: ignore[assignment]
        add = btn(ctx, "kp_btn_add_condition", emoji="🏷️", row=0)
        add.callback = self._add_condition  # type: ignore[assignment]
        sheet = btn(ctx, "kp_btn_sheet", emoji="📄", row=0)          # lane Ks: the whole sheet, privately
        sheet.callback = self._sheet  # type: ignore[assignment]
        change = btn(ctx, "sw_k_btn_change", emoji="📝", row=0)     # sweep K: one skill or characteristic
        change.callback = self._change  # type: ignore[assignment]
        self.add_item(adjust)
        self.add_item(add)
        self.add_item(sheet)
        self.add_item(change)
        if entry.conditions:
            self.remove_select = discord.ui.Select(
                placeholder=label("kp_btn_remove_condition", ctx.lang, 150), row=1,
                options=[discord.SelectOption(label=c.shown(ctx.lang)[:100], value=str(c.id))
                         for c in entry.conditions[:25]])
            self.remove_select.callback = self._remove_condition  # type: ignore[assignment]
            self.add_item(self.remove_select)
        for code, emoji, cb in (("kp_btn_history", "📜", self._history), ("kp_btn_refresh", "🔄", self._refresh),
                                ("kp_btn_back", "⬅️", self._back)):
            b = btn(ctx, code, emoji=emoji, row=2)
            b.callback = cb  # type: ignore[assignment]
            self.add_item(b)

    def _detail(self):
        return render_detail(self.ctx, self.campaign_id, self.investigator_id)

    async def _adjust(self, interaction: discord.Interaction) -> None:
        try:
            with campaigns(self.ctx) as svc:
                entry = svc.entry(interaction.user.id, self.campaign_id, self.investigator_id)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        await interaction.response.send_modal(AdjustModal(self.ctx, self.campaign_id, entry))

    async def _sheet(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.keeper_check import keeper_sheet_embed
        try:
            with campaigns(self.ctx) as svc:
                embed = keeper_sheet_embed(svc.conn, interaction.user.id, self.campaign_id, self.investigator_id,
                                           self.ctx.lang)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        from apps.discord_bot.sheet_rest_views import SheetPagesView, keeper_loader     # lane B1: the sheet's pages
        view = SheetPagesView(interaction.user.id, self.ctx.lang, keeper_loader(
            self.ctx.db_path, interaction.user.id, self.campaign_id, self.investigator_id, self.ctx.lang))
        await interaction.response.send_message(t(self.ctx, "ks_sheet_private"), embed=embed, view=view,
                                                ephemeral=True)

    async def _change(self, interaction: discord.Interaction) -> None:
        try:
            with campaigns(self.ctx) as svc:
                svc.entry(interaction.user.id, self.campaign_id, self.investigator_id)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        await interaction.response.send_modal(ChangeModal(self.ctx, self.campaign_id, self.investigator_id, self.name))

    async def _add_condition(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(ConditionModal(self.ctx, self.campaign_id, self.investigator_id,
                                                             self.name))

    async def _remove_condition(self, interaction: discord.Interaction) -> None:
        await self._confirm_remove(interaction, int(self.remove_select.values[0]))

    async def _confirm_remove(self, interaction, condition_id):
        labels = {o.value: o.label for o in self.remove_select.options}

        def action():
            with campaigns(self.ctx) as svc:
                svc.remove_condition(interaction.user.id, self.campaign_id, condition_id)
                camp = svc._campaign(self.campaign_id)
            post = t(self.ctx, "un_post_condition_remove", keeper=mention(interaction.user.id), name=self.name,
                     campaign=camp.name, label=labels.get(str(condition_id), "?"))
            return t(self.ctx, "kp_applied"), (self.campaign_id, post)
        await ask_confirmation(interaction, self.ctx,
                               t(self.ctx, "kp_confirm_remove_condition", label=labels.get(str(condition_id), "?"),
                                 name=self.name), action, self._detail, campaign=self.campaign_id,
                               investigator=self.investigator_id, data=dict(condition=condition_id, guild=self.ctx.guild_id))

    async def _history(self, interaction: discord.Interaction) -> None:
        await show(interaction, self.ctx, lambda: render_history(self.ctx, self.campaign_id, self.investigator_id))

    async def _refresh(self, interaction: discord.Interaction) -> None:
        await show(interaction, self.ctx, self._detail)

    async def _back(self, interaction: discord.Interaction) -> None:
        await show(interaction, self.ctx, lambda: render_roster(self.ctx, self.campaign_id))


def restore_console(conn, ctx, q):
    from apps.discord_bot.questions import resume
    from apps.discord_bot.sanity_loss_views import TypedLoss, BoutQuestionView
    data = q["snapshot"]["data"]
    cid, iid, db = q["campaign_id"], q["investigator_id"], ctx.db_path
    if "event" in data:
        names = {int(k): v for k, v in data["names"].items()}
        history = HistoryView(ctx, cid, iid, [], names, start=data["start"], prev=data["prev"])
        return resume(db, q, ctx.lang, lambda it: history._confirm_revert(it, data["event"]))
    if "deny" in data:
        request = RequestView(ctx, cid, data["deny"], iid)
        return resume(db, q, ctx.lang, request._deny)
    entry = CampaignService(conn).entry(ctx.owner_id, cid, iid)
    if "condition" in data:
        detail = DetailView(ctx, cid, entry)
        return resume(db, q, ctx.lang, lambda it: detail._confirm_remove(it, data["condition"]))
    modal = AdjustModal(ctx, cid, entry)
    expected = data.get("seen") or {**q["snapshot"]["amounts"], **q["snapshot"]["sets"]}
    def write(tx, over=True):
        fields = {f: v for f, v in expected.items() if over or f != "san"}
        if fields:
            return modal._write(tx, {f: data["raw"][f] for f in fields}, data["reason"], fields)
    def ready(written):
        return modal._post(*written, data["request"])
    if q["kind"] == "bout":
        async def announce_loss(it, out, said):
            line, view = (said, None) if out is None else (said + "\n" + out[0], out[1])
            await announce(it, db, cid, line, ctx.lang, view)
        typed = TypedLoss(db, ctx.lang, data["name"], write, announce_loss, campaign_id=cid, investigator_id=iid,
                          player_id=data["player"], san=data["san"], ready=ready, expected_bout=q["bout_id"],
                          details=data)
        return BoutQuestionView(typed, cid, q["bout_id"], data["name"])

    async def ask(it):
        def action():
            with get_conn(db) as tx:
                post, view = ready(write(tx))
            return t(ctx, "kp_applied"), (cid, post, view)
        await ask_confirmation(it, ctx, q["snapshot"]["prompt"], action, lambda: render_detail(ctx, cid, iid),
                               campaign=cid, investigator=iid, resources=expected, data=data)
    return resume(db, q, ctx.lang, ask)


class KeeperModal(QuestionModal):
    def __init__(self, ctx: Ctx, title: str):
        super().__init__(title=title[:45], timeout=PANEL_TIMEOUT)
        self.ctx = ctx

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.ctx.owner_id

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:  # type: ignore[override]
        await reply_error(interaction, error, self.ctx)


class AdjustModal(KeeperModal):
    """Absolute (`7`) or relative (`+2`, `-3`) values; decreases and 0 go through a confirmation."""

    def __init__(self, ctx: Ctx, campaign_id: int, entry: RosterEntry):
        super().__init__(ctx, render("kp_adjust_title", ctx.lang, name=entry.investigator.name))
        self.campaign_id = campaign_id
        self.investigator_id = entry.investigator.id
        self.name = entry.investigator.name
        inv = entry.investigator
        self.seen = {f: resource_value(inv, f) for f in RESOURCES}
        self.maxima = {f: resource_max(inv, f) for f in RESOURCES}
        self.inputs: Dict[str, discord.ui.TextInput] = {}
        hint = label("kp_adjust_hint", ctx.lang, 100)
        for f in RESOURCES:
            v, m = self.seen[f], resource_max(inv, f)
            title = f"{resource_name(f, ctx.lang)} ({'—' if v is None else v}" + (f"/{m}" if m is not None else "") + ")"
            ti = discord.ui.TextInput(label=title[:45], required=False, max_length=4, placeholder=hint)
            self.inputs[f] = ti
            self.add_item(ti)
        self.reason = discord.ui.TextInput(label=label("kp_reason", ctx.lang, 45), required=False, max_length=200)
        self.add_item(self.reason)

        self.ask(ctx.db_path, "keeper.adjust", "opener_keeper", user=ctx.owner_id, campaign=campaign_id,
                 investigator=self.investigator_id, channel=ctx.channel_id, data=dict(name=self.name, guild=ctx.guild_id,
                 seen=getattr(self, "seen", None)))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        actor = interaction.user.id
        reason = self.reason.value or None
        detail = lambda: render_detail(self.ctx, self.campaign_id, self.investigator_id)  # noqa: E731
        try:
            raw = {f: ti.value for f, ti in self.inputs.items()}
            with campaigns(self.ctx) as svc:
                inv = svc.entry(actor, self.campaign_id, self.investigator_id).investigator
                current = {f: resource_value(inv, f) for f in RESOURCES}
                values = parse_adjust(raw, current)
                refuse_if_changed(svc, actor, self.campaign_id, self.investigator_id, absolute_values(raw, self.seen))
                expected = {f: current[f] for f in values}
                losses = self._relative(raw, values, current)
                changes = svc.preview_adjust(actor, self.campaign_id, self.investigator_id, values)
                if "mp" in losses:
                    from apps.discord_bot.magic_views import ask_magic
                    inv = svc.entry(actor, self.campaign_id, self.investigator_id).investigator
                    if await ask_magic(interaction, self.ctx, self.campaign_id, inv, raw, reason,
                                       keeper=True, console=True):
                        return
                zero = svc.zero_hit(actor, self.campaign_id, self.investigator_id, values, losses)
                if not changes and not zero:
                    await show(interaction, self.ctx, detail, content=t(self.ctx, "adjust_nothing"))
                    return
                from cocbot.campaigns.sanity_bouts import open_bout     # a loss during a bout asks
                bout = open_bout(svc.conn, self.campaign_id, self.investigator_id) if any(
                    c.field == "san" and c.old is not None and c.new < c.old for c in changes) else None
                if "hp" in values:
                    from apps.discord_bot.adjust_commands import _typed_hit
                    inv = svc.entry(actor, self.campaign_id, self.investigator_id).investigator
                    if await _typed_hit(self.ctx, interaction, self.campaign_id, inv, raw, reason,
                                        keeper=True, console=True, bout=bout):
                        return
                if bout is not None:
                    await self._ask_bout(interaction, bout, changes, zero, reason, expected)
                    return
                if not any(c.consequential for c in changes) and not zero:
                    from cocbot.pulp.one_tx import one_tx
                    with self.answering(interaction, "adjust") as tx:
                        done, news = self._write(tx, raw, reason, expected)
                    post, view = self._post(done, news, getattr(interaction, "id", ""))
                    await show(interaction, self.ctx, detail, content=t(self.ctx, "kp_applied"))
                    await announce(interaction, self.ctx.db_path, self.campaign_id, post, self.ctx.lang, view)
                    return
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return

        def action():
            from cocbot.pulp.one_tx import one_tx
            with get_conn(self.ctx.db_path) as db:
                with one_tx(db) as tx:
                    done, news = self._write(tx, raw, reason, expected)
                post, view = self._post(done, news, getattr(interaction, "id", ""))
            return t(self.ctx, "kp_applied"), (self.campaign_id, post, view)
        lines = [t(self.ctx, "kp_confirm_changes", name=self.name), *change_lines(changes, self.ctx.lang)]
        if zero:
            lines.append("• " + self._zero_line(zero, self.ctx.lang))
        if reason:
            lines.append(f"_{reason}_")
        if "hp" in losses or any(c.field == "hp" and c.new < c.old for c in changes):
            from cocbot.ui.quick_adjust_text import armour_note
            with get_conn(self.ctx.db_path) as conn:
                note = armour_note(conn, self.investigator_id, self.name, self.ctx.lang)
            if note:
                lines.append(note)
        await ask_confirmation(interaction, self.ctx, "\n".join(lines), action, detail,
                               campaign=self.campaign_id, investigator=self.investigator_id, resources=expected,
                               data=dict(raw=raw, reason=reason, guild=self.ctx.guild_id, request=getattr(interaction, "id", "")))


    async def _ask_bout(self, interaction: discord.Interaction, bout, changes, zero, reason, expected) -> None:
        """Ask about the bout before writing any part of the form."""
        from apps.discord_bot.sanity_loss_views import TypedLoss, ask_typed_bout
        actor = interaction.user.id
        typed = "; ".join([line[2:] for line in change_lines(changes, self.ctx.lang)]
                          + ([self._zero_line(zero, self.ctx.lang)] if zero else []))

        def write(conn, with_san: bool):
            fields = {f: v for f, v in expected.items() if with_san or f != "san"}
            if not fields:
                return None
            return self._write(conn, {f: self.inputs[f].value for f in fields}, reason, fields)

        def ready(written):
            return self._post(*written, getattr(interaction, "id", ""))

        async def post(it: discord.Interaction, out, said: str) -> None:
            text, view = (said, None) if out is None else (f"{said}\n{out[0]}", out[1])
            await announce(it, self.ctx.db_path, self.campaign_id, text, self.ctx.lang, view)
        with campaigns(self.ctx) as svc:
            player = svc.entry(actor, self.campaign_id, self.investigator_id).participant.user_id
        lines = list(zip(changes, change_lines(changes, self.ctx.lang)))
        san = next((line[2:] for c, line in lines if c.field == "san"), "")
        rest = "; ".join([line[2:] for c, line in lines if c.field != "san"]
                         + ([self._zero_line(zero, self.ctx.lang)] if zero else []))
        await ask_typed_bout(interaction, TypedLoss(self.ctx.db_path, self.ctx.lang, self.name, write, post,
                                                    campaign_id=self.campaign_id, investigator_id=self.investigator_id,
                                                    player_id=player, san=san, ready=ready, expected_bout=bout[0],
                                                    details=dict(console=True, actor=actor, request=interaction.id,
                                                        name=self.name, player=player, san=san, reason=reason,
                                                        raw={f:self.inputs[f].value for f in expected}, seen=expected,
                                                        guild=self.ctx.guild_id, channel=self.ctx.channel_id)),
                             self.campaign_id, bout, typed, rest=rest)

    def _relative(self, raw: Dict[str, str], values: Dict[str, int], current) -> Dict[str, int]:
        """A relative input (`-3`, `+2`) stops at 0 or the maximum, as `/keeper adjust`'s does (values is changed in
        place); returns the drop typed per field (for HP, the hit: all of it, where it stopped at 0)."""
        losses: Dict[str, int] = {}
        for f, text in raw.items():
            typed = (text or "").strip().replace(" ", "")
            if not typed or typed[0] not in "+-" or f not in values:
                continue
            if typed[0] == "-":
                from cocbot.campaigns.hits import loss
                losses[f] = loss(current[f], values[f])
            top = self.maxima.get(f)
            if f == "mp":                       # A Keeper can raise MP above the maximum.
                from cocbot.campaigns.service import MP_CEILING
                top = MP_CEILING
            values[f] = max(0, values[f] if top is None else min(top, values[f]))
        return losses

    def _zero_line(self, zero: int, lang: str) -> str:
        return render("un_at_zero", lang, field=resource_name("hp", lang), value=0, max=self.maxima.get("hp"),
                      asked=f"-{zero}")

    def _write(self, tx, raw, reason, expected):
        from apps.discord_bot.adjust_commands import _assess
        from cocbot.campaigns.quick_adjust import keeper_adjust
        actor = self.ctx.owner_id
        result = keeper_adjust(tx, actor, self.campaign_id, self.investigator_id, raw, reason,
                               expected=absolute_values(raw, expected))
        return _assess(tx, actor, result, self.ctx.lang)

    def _post(self, result, news, key):
        from apps.discord_bot.adjust_commands import post_content
        return post_content(self.ctx.db_path, result, self.ctx.lang, True, self.ctx.owner_id,
                            str(key), assessed=news)


def keeper_change_text(conn, res, keeper: object, lang: str) -> str:
    """Sweep K: the post of a Keeper's change to a participant's sheet (cocbot.campaigns.keeper_sheet), in lang."""
    from cocbot.ui.quick_adjust_text import escape_markdown

    def one(code: str) -> str:
        from cocbot.ui.keeper_text import resource_name
        if res.kind == "talent":
            from cocbot.i18n import localized_names
            from apps.discord_bot.improvement_views import skill_name
            text = render("fx18z_gave" if res.new else "fx18z_took", code, keeper=mention(keeper),
                          name=res.name, talent=escape_markdown(res.new or res.old))
            for key, old, new in res.follows:
                field = resource_name("san", code) if key == "SAN" else skill_name(conn, key, code)
                text += f" · {field} {old} → {new}"
            if res.hardened:
                text += "\n" + render("b16n_hardened_set", code, name=res.name)
            if res.skill_warning:
                text += "\n" + render("fx17a2_warning", code, localized_names(conn), why=res.skill_warning)
            return text + (f" — _{escape_markdown(res.reason)}_" if res.reason else "")
        if res.kind == "power":
            from cocbot.i18n import localized_names
            names = localized_names(conn)
            text = render("fx17w_override", code, names, keeper=mention(keeper), name=res.name, skill=res.new)
            if res.skill_warning:
                text += "\n" + render("fx17a2_warning", code, names, why=res.skill_warning)
            return text + (f" — _{escape_markdown(res.reason)}_" if res.reason else "")
        if res.kind == "belief":
            from cocbot.campaigns.belief import status
            return render("fx17c3_correct", code, keeper=mention(keeper), name=res.name,
                          state=status(res.new, code)) + (f" — _{escape_markdown(res.reason)}_" if res.reason else "")
        if res.kind == "char":
            from cocbot.characters.check_target import STAT_LABELS
            what = STAT_LABELS[res.key][1 if code == "zh" else 0]
        else:
            from apps.discord_bot.improvement_views import skill_name
            what = skill_name(conn, res.key, code)
        diff = res.new - res.old
        why = f" — _{escape_markdown(res.reason)}_" if res.reason else ""
        lines = [render("sw_k_kc_post", code, keeper=mention(keeper), name=res.name, what=what, old=res.old,
                        new=res.new, diff=f"{diff:+d}", reason=why)]
        if res.skill_warning:
            from cocbot.i18n import localized_names
            lines.append(render("fx17a2_warning", code, localized_names(conn), why=res.skill_warning))
        for f, a, b in res.follows:
            name = render(f if f.startswith("fx13k_") else f"sw_k_kc_f_{f}", code)     # FX13K, K-7: a skill raised
            lines.append("• " + render("sw_k_kc_follow", code, what=name,
                                       old="—" if a is None else a, new="—" if b is None else b))
        if any(f == "san" for f, _, _ in res.follows) and res.key == "cthulhu_mythos":
            lines.append(render("sw_k_kc_san_lowered", code, name=res.name))
        if getattr(res, "permanent", False):          # fix run FX13K, K-2: Sanity 0 holds Permanently insane
            lines.append(render("fx13k_kc_permanent", code, name=res.name))
            if CampaignService(conn).channel_rules(res.campaign_id)[1].ruleset == "pulp":
                lines.append(render("fx18z_blaze", code))
        if getattr(res, "hardened", False):           # batch 16 N-4: Cthulhu Mythos now above Sanity
            lines.append(render("b16n_hardened_set", code, name=res.name))
        lines.append(render("sw_k_kc_not_revertible", code, old=res.old))
        if getattr(res, "lines", ()):                  # fix run FX13K, K-6: what it lowered is reverted from History
            lines.append(render("fx13k_kc_follow_hint", code, what=", ".join(
                f"{resource_name(f, code)} #{ev}" for f, ev in res.lines)))
        return "\n".join(lines)
    if lang == "both":
        en, zh = one("en"), one("zh")
        return en if en == zh else f"{en}\n{zh}"
    return one(lang)


class ChangeModal(KeeperModal):
    """Sweep K: the Console's Change sheet: one skill or characteristic, a value or a change, and a reason; posted
    in the campaign's channel as /keeper change posts it."""

    def __init__(self, ctx: Ctx, campaign_id: int, investigator_id: int, name: str):
        super().__init__(ctx, render("sw_k_kc_modal", ctx.lang, name=name))
        self.campaign_id, self.investigator_id, self.name = campaign_id, investigator_id, name
        self.what = discord.ui.TextInput(label=label("fx18z_modal", ctx.lang, 45), max_length=80,
                                         placeholder=label("fx18z_example", ctx.lang, 100))
        self.value = discord.ui.TextInput(label=label("fx18z_field", ctx.lang, 45), max_length=150,
                                          placeholder=label("fx18z_value", ctx.lang, 100))
        self.reason = discord.ui.TextInput(label=label("kp_reason", ctx.lang, 45), required=False, max_length=200)
        for item in (self.what, self.value, self.reason):
            self.add_item(item)

        self.ask(ctx.db_path, "keeper.change", "opener_keeper", user=ctx.owner_id, campaign=campaign_id,
                 investigator=self.investigator_id, channel=ctx.channel_id, data=dict(name=self.name, guild=ctx.guild_id,
                 seen=getattr(self, "seen", None)))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        from cocbot.campaigns.keeper_sheet import keeper_change
        try:
            with self.answering(interaction, "change"), campaigns(self.ctx) as svc:
                res = keeper_change(svc.conn, interaction.user.id, self.campaign_id, self.investigator_id,
                                    self.what.value, self.value.value, self.reason.value or None)
                post = keeper_change_text(svc.conn, res, interaction.user.id, self.ctx.lang)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        await show(interaction, self.ctx, lambda: render_detail(self.ctx, self.campaign_id, self.investigator_id),
                   content=t(self.ctx, "kp_applied"))
        await announce(interaction, self.ctx.db_path, self.campaign_id, post, self.ctx.lang)


class ConditionModal(KeeperModal):
    def __init__(self, ctx: Ctx, campaign_id: int, investigator_id: int, name: str):
        super().__init__(ctx, render("kp_btn_add_condition", ctx.lang) + f" — {name}")
        self.campaign_id, self.investigator_id, self.name = campaign_id, investigator_id, name
        self.label_input = discord.ui.TextInput(label=label("kp_condition_label", ctx.lang, 45), max_length=40)
        self.reason = discord.ui.TextInput(label=label("kp_reason", ctx.lang, 45), required=False, max_length=200)
        self.add_item(self.label_input)
        self.add_item(self.reason)

        self.ask(ctx.db_path, "keeper.condition", "opener_keeper", user=ctx.owner_id, campaign=campaign_id,
                 investigator=self.investigator_id, channel=ctx.channel_id, data=dict(name=self.name, guild=ctx.guild_id,
                 seen=getattr(self, "seen", None)))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            with self.answering(interaction, "condition"), campaigns(self.ctx) as svc:
                cond = svc.add_condition(interaction.user.id, self.campaign_id, self.investigator_id,
                                         self.label_input.value, reason=self.reason.value or None)
                camp = svc._campaign(self.campaign_id)
                reason = svc._clean_reason(self.reason.value or None)
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return
        await show(interaction, self.ctx, lambda: render_detail(self.ctx, self.campaign_id, self.investigator_id),
                   content=t(self.ctx, "kp_applied"))
        from cocbot.ui.quick_adjust_text import escape_markdown
        why = f" — _{escape_markdown(reason)}_" if reason else "."
        await announce(interaction, self.ctx.db_path, self.campaign_id,          # lane Un-c, C3
                       t(self.ctx, "un_post_condition_add", keeper=mention(interaction.user.id), name=self.name,
                         campaign=camp.name, label=cond.shown(self.ctx.lang), reason=why), self.ctx.lang)


# --- history and reverts ---------------------------------------------------------------------

class HistoryView(OwnedView):
    def __init__(self, ctx: Ctx, campaign_id: int, investigator_id: Optional[int], events, names, skills=None,
                 start: int = 0, prev=(), older: bool = False):
        super().__init__(ctx)
        self.campaign_id, self.investigator_id, self.names = campaign_id, investigator_id, dict(names or {})
        self.start, self.prev = start, tuple(prev)
        self.lines = {str(e.id): event_line(e, ctx.lang, names, skills) for e in events}
        revertible = [e for e in events if e.revertible][:25]
        if revertible:
            self.revert_select = discord.ui.Select(
                placeholder=label("kp_pick_revert", ctx.lang, 150), row=0,
                options=[discord.SelectOption(label=_plain(event_line(e, ctx.lang, names, skills))[:100], value=str(e.id))
                         for e in revertible])
            self.revert_select.callback = self._revert  # type: ignore[assignment]
            self.add_item(self.revert_select)
        for code, emoji, cb in (("kp_btn_refresh", "🔄", self._refresh), ("kp_btn_back", "⬅️", self._back)):
            b = btn(ctx, code, emoji=emoji, row=1)
            b.callback = cb  # type: ignore[assignment]
            self.add_item(b)
        if start or older:                      # fix FX2: every line can be reached, and so reverted
            self.newer_button = btn(ctx, "fx2_btn_newer", emoji="◀️", row=2, disabled=not start)
            self.older_button = btn(ctx, "fx2_btn_older", emoji="▶️", row=2, disabled=not older)
            back = (self.prev[-1], self.prev[:-1]) if self.prev else (0, ())
            self.newer_button.callback = self._goto(*back)  # type: ignore[assignment]
            self.older_button.callback = self._goto(start + len(events), self.prev + (start,))  # type: ignore[assignment]
            self.add_item(self.newer_button)
            self.add_item(self.older_button)

    def _goto(self, start: int, prev):
        async def cb(interaction: discord.Interaction) -> None:
            await show(interaction, self.ctx, lambda: render_history(self.ctx, self.campaign_id, self.investigator_id,
                                                                     start, prev))
        return cb

    def _self(self):
        return render_history(self.ctx, self.campaign_id, self.investigator_id, getattr(self, "start", 0),
                              getattr(self, "prev", ()))

    async def _revert(self, interaction: discord.Interaction) -> None:
        await self._confirm_revert(interaction, int(self.revert_select.values[0]))

    async def _confirm_revert(self, interaction, event_id):

        def action():
            with campaigns(self.ctx) as svc:
                ev = svc.revert(interaction.user.id, self.campaign_id, event_id)
                states = svc.last_states                                      # lane S1
                withdrawn = svc.last_withdrawn                                # lane S2
                quiet = svc._event(self.campaign_id, event_id).quiet          # lane Un fix, F1
                from cocbot.pulp.insane_failures import reopened_roll
                reopened = reopened_roll(svc.conn, ev.reverts_event_id)
                from apps.discord_bot.pulp_table_next import reopened_battered
                battered = reopened_battered(svc.conn, self.ctx.db_path, event_id, self.ctx.lang)
                camp = svc._campaign(self.campaign_id)
                # fix run FX13X, X-2: the revert left Sanity at 0 and set Permanently insane
                permanent = ("\n" + t(self.ctx, "fx13x_permanent_set", name=self.names.get(ev.investigator_id, "?"))
                             if svc.last_permanent_set else "")
                if svc.last_permanent_set and svc.channel_rules(self.campaign_id)[1].ruleset == "pulp":
                    permanent += "\n" + t(self.ctx, "fx18z_blaze")
                if svc.last_hardened_withdrawn:
                    permanent += "\n" + t(self.ctx, "fx17c_hardened_back", name=self.names.get(ev.investigator_id, "?"))
                if svc.last_linked_belief:
                    code = "fx18q_linked" if svc.last_belief_restored else "fx18q_corrected"
                    permanent += "\n" + t(self.ctx, code, id=svc.last_linked_belief)
                elif svc.last_belief_restored and ev.field == "san":
                    permanent += "\n" + t(self.ctx, "fx17y_restored")
                if svc.last_arrived_kept:       # fix run FX14M: the marks that arrived with a later join stay
                    from cocbot.campaigns.carried import names as mark_names
                    permanent += "\n" + t(self.ctx, "fx14m_revert_arrived_kept",
                                          name=self.names.get(ev.investigator_id, "?"),
                                          marks=mark_names(svc.last_arrived_kept, self.ctx.lang))
                from cocbot.pulp.tough_guy import revert_note       # fix run FX15T, T-8: Tough Guy's points come back
                tough = revert_note(svc.conn, event_id)
                if tough is not None:
                    permanent += "\n" + t(self.ctx, "fx15t_revert_back", name=self.names.get(tough[0], "?"),
                                          off=tough[1], left=tough[2])
            if quiet:                   # a quiet change's revert stays private: the Keeper's confirmation only
                from apps.discord_bot.sanity_day_views import withdrawn_lines     # fix run Y, Y4: what to correct
                lines = _state_text(states, self.ctx.lang) + "".join(
                    "\n" + line for line in withdrawn_lines(withdrawn, self.ctx.lang))
                return t(self.ctx, "kp_reverted") + lines + permanent
            post = t(self.ctx, "un_post_revert", keeper=mention(interaction.user.id),
                     name=self.names.get(ev.investigator_id, "?"), campaign=camp.name,
                     what={c: _revert_what(ev, c) for c in ("en", "zh")}) + _state_text(states, self.ctx.lang)
            from apps.discord_bot.sanity_day_views import withdrawn_lines
            post += "".join("\n" + line for line in withdrawn_lines(withdrawn, self.ctx.lang)) + permanent
            # lane S3: a mark put back carries its buttons (Roll CON (dying), Roll CON (hourly))
            from apps.discord_bot.pulp_next import dying_view
            view = dying_view(self.ctx.db_path, states, self.ctx.lang, f"rv:{event_id}")
            if battered:
                from apps.discord_bot.pulp_next import join_views
                post += "\n" + t(self.ctx, "fx18p_battered")
                view = join_views(view, battered)
            if reopened is not None:
                from apps.discord_bot.roll_views import roll_view
                post += "\n" + t(self.ctx, "fx17x_reopened", id=reopened.id)
                from apps.discord_bot.pulp_next import join_views
                view = join_views(view, roll_view(self.ctx.db_path, reopened, reopened.investigator_name, self.ctx.lang))
            if svc.last_belief_restored:
                from apps.discord_bot.pulp_next import join_views
                from apps.discord_bot.sanity_day_views import reopened_belief
                view = join_views(view, reopened_belief(self.ctx.db_path, event_id, self.ctx.lang))
            if svc.last_fatal_roll:
                from apps.discord_bot.pulp_next import reopened_choice, join_views
                choice = reopened_choice(self.ctx, svc.last_fatal_roll, ev.investigator_id)
                if choice:
                    post += "\n" + t(self.ctx, "fx17w_reopened", name=self.names[ev.investigator_id],
                                       id=svc.last_fatal_roll)
                    view = join_views(view, choice)
            from apps.discord_bot.sanity_day_views import revert_bouts     # fix FX13S: an insanity back, its bout
            bout_lines, bout_view = revert_bouts(self.ctx.db_path, withdrawn, self.ctx.lang)
            post += "".join("\n" + line for line in bout_lines)
            if bout_view is not None:
                from apps.discord_bot.pulp_next import join_views
                view = join_views(view, bout_view)
            return t(self.ctx, "kp_reverted"), (self.campaign_id, post, view)
        prompt = t(self.ctx, "kp_confirm_revert", line=self.lines.get(str(event_id), f"#{event_id}"))
        with campaigns(self.ctx) as svc:        # fx12c, R5: a mark's removal reverted with its heal says the HP change
            ev = svc._event(self.campaign_id, event_id)
            cause = None if ev is None else svc._unfit_removal_cause(self.campaign_id, ev)
            heal = None if cause is None else svc._event(self.campaign_id, cause)
        if heal is not None:
            prompt += "\n" + t(self.ctx, "fx12c_revert_heal", new=heal.new_value, old=heal.old_value)
        await ask_confirmation(interaction, self.ctx, prompt, action, self._self, campaign=self.campaign_id,
                               investigator=self.investigator_id, data=dict(event=event_id, names=self.names,
                               guild=self.ctx.guild_id, start=self.start, prev=self.prev))

    async def _refresh(self, interaction: discord.Interaction) -> None:
        await show(interaction, self.ctx, self._self)

    async def _back(self, interaction: discord.Interaction) -> None:
        if self.investigator_id is None:
            await show(interaction, self.ctx, lambda: render_roster(self.ctx, self.campaign_id))
        else:
            await show(interaction, self.ctx, lambda: render_detail(self.ctx, self.campaign_id, self.investigator_id))


def _state_text(changes, lang: str) -> str:
    """Lane S1: the states a Keeper's change set or removed, as lines after its public post ("" when none)."""
    from cocbot.ui.pulp_text import state_lines
    return state_lines(changes, lang)


def _revert_what(ev, lang: str) -> str:
    """What a revert event set back, in words (lane Un-c, C3)."""
    if ev.field == "talent":
        return render("ev_pulp_talent_add" if ev.new_value else "ev_pulp_talent_remove", lang,
                      old=ev.old_value, new=ev.new_value)
    if ev.field == "insane_understanding":
        return render("fx18w_restored", lang)
    if ev.field == "pow":
        return render("ev_pulp_pow", lang, old=ev.old_value, new=ev.new_value)
    if ev.field == "believer":
        return render("fx17y_restored", lang)
    extra = (" · " + render("ev_resource", lang, field=resource_name("mp", lang), old=0, new=ev.mp_before)
             if ev.mp_before is not None else "")
    if ev.field in RESOURCES:
        return render("ev_resource", lang, field=resource_name(ev.field, lang), old=ev.old_value, new=ev.new_value) + extra
    if ev.field == "hit":                       # a hit on a hero at 0
        return render("con1b_absorbed" if ev.old_value == "0" else "ev_hp_hit", lang, new=ev.old_value) + extra
    if ev.cond_keys is not None or ev.field == "condition":
        from cocbot.pulp.states import condition_text
        state, bot = ev.cond_keys or (None, None)
        name = condition_text(state, bot, ev.new_value or ev.old_value or "", lang)
        return render("ev_condition_add" if ev.new_value else "ev_condition_remove", lang,
                      **({"new": f"`{name}`"} if ev.new_value else {"old": f"`{name}`"}))
    if ev.new_value:
        return render("ev_condition_add", lang, new=f"`{ev.new_value}`")
    return render("ev_condition_remove", lang, old=f"`{ev.old_value}`")


def _plain(text: str) -> str:
    """Select-option labels do not render markdown or mentions."""
    import re
    text = re.sub(r"<@!?(\d+)>", lambda m: "@" + m.group(1)[-4:], text)
    return text.replace("**", "").replace("_", "")


__all__ = ["AdjustModal", "ConditionModal", "ConfirmView", "DetailView", "HistoryView",
           "RequestView", "RosterView", "ask_confirmation", "render_detail", "render_history", "render_request",
           "render_roster", "show"]
