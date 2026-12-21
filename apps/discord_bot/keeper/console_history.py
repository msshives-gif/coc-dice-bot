"""Page through campaign or investigator History and confirm reverts."""
from __future__ import annotations

import re
from typing import Dict, Optional, Tuple

import discord

from apps.discord_bot.keeper.keeper_views import ask_confirmation, render_detail
from apps.discord_bot.posts.console_panels import campaigns, show, t, to_embed
from apps.discord_bot.posts.panels import Ctx, OwnedView, btn
from apps.discord_bot.posts.screen_tags import tag
from cocbot.campaigns.carried import names as mark_names
from cocbot.db.sheet_outbox import typed
from cocbot.i18n import label, localized_names
from cocbot.pulp.insane_failures import reopened_roll
from cocbot.pulp.states import dying_added
from cocbot.pulp.tough_guy import revert_note
from cocbot.ui.keeper_text import Screen, event_line, history_text

HISTORY_PAGE = 15          # lines on one page of the History screen (Older / Newer reach every line)


def render_history(ctx: Ctx, campaign_id: int, investigator_id: Optional[int],
                   start: int = 0, prev: Tuple[int, ...] = ()) -> Tuple[discord.Embed, "HistoryView"]:
    """``start``: how many newer lines come before this page; ``prev``: the starts of the pages before it (Newer).
    A page holds as many lines as fit (up to HISTORY_PAGE), and Older starts after the last one shown."""
    start, prev = max(0, int(start)), tuple(prev)
    with campaigns(ctx) as svc:
        camp, _ = svc.get(ctx.owner_id, campaign_id)
        events = svc.history(ctx.owner_id, campaign_id, investigator_id, limit=HISTORY_PAGE + 1, offset=start)
        if not events and start:                # the page emptied since (fewer lines): back to the first page
            start, prev = 0, ()
            events = svc.history(ctx.owner_id, campaign_id, investigator_id, limit=HISTORY_PAGE + 1)
        names: Dict[int, str] = {e.investigator.id: e.investigator.name for e in svc.roster(ctx.owner_id, campaign_id)}
        # a line about an investigator no longer on the roster (left, or the campaign ended)
        # names them from the line's own investigator id
        for iid in {e.investigator_id for e in events if e.investigator_id is not None} - set(names):
            r = svc.conn.execute("SELECT name FROM investigators WHERE investigator_id=?", (int(iid),)).fetchone()
            if r is not None:
                names[int(iid)] = r[0]
        skills = localized_names(svc.conn)                  # a sheet line's skill in the Keeper's language
    size, shown = 0, 0
    for e in events[:HISTORY_PAGE]:             # as many lines as fit; at least one
        size += len(event_line(e, ctx.lang, names, skills, time_style="R")) + 1
        if shown and size > 3900:
            break
        shown += 1
    older = len(events) > shown
    events = events[:shown]
    title_name = names.get(investigator_id, camp.name) if investigator_id else camp.name
    body = history_text(events, ctx.lang, names, skills=skills, limit=3900)
    if start or older:
        body += "\n\n" + t(ctx, "fx2_history_page", page=len(prev) + 1, first=start + 1, last=start + len(events))
    screen = Screen(label("kp_history_title", ctx.lang, 256, name=title_name), body)
    return to_embed(screen), HistoryView(ctx, campaign_id, investigator_id, events, names, skills, start=start,
                                         prev=prev, older=older)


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
                options=[discord.SelectOption(label=_plain(event_line(e, ctx.lang, names, skills, time_style=None))[:100],
                                              value=str(e.id))
                         for e in revertible])
            self.revert_select.callback = self._revert  # type: ignore[assignment]
            self.add_item(self.revert_select)
        for code, emoji, cb in (("kp_btn_refresh", "🔄", self._refresh), ("kp_btn_back", "⬅️", self._back)):
            b = btn(ctx, code, emoji=emoji, row=1)
            b.callback = cb  # type: ignore[assignment]
            self.add_item(b)
        if start or older:                      # every line can be reached, and so reverted
            self.newer_button = btn(ctx, "fx2_btn_newer", emoji="◀️", row=2, disabled=not start)
            self.older_button = btn(ctx, "fx2_btn_older", emoji="▶️", row=2, disabled=not older)
            back = (self.prev[-1], self.prev[:-1]) if self.prev else (0, ())
            self.newer_button.callback = self._goto(*back)  # type: ignore[assignment]
            self.older_button.callback = self._goto(start + len(events), self.prev + (start,))  # type: ignore[assignment]
            self.add_item(self.newer_button)
            self.add_item(self.older_button)
        tag(self, "history", investigator_id, campaign_id)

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

    async def _confirm_revert(self, interaction, event_id, *, prompt=None):

        def action():
            with campaigns(self.ctx) as svc:
                original = svc._event(self.campaign_id, event_id)
                quiet = bool(original and (original.quiet or svc.conn.execute(
                    "SELECT 1 FROM sheet_quiet_events WHERE event_id=?", (event_id,)).fetchone()))
                typed(t(self.ctx, "con1d_revert", event=event_id), quiet=quiet)
                ev = svc.revert(interaction.user.id, self.campaign_id, event_id)
                states = svc.last_states
                withdrawn = svc.last_withdrawn
                reopened = reopened_roll(svc.conn, ev.reverts_event_id)
                from apps.discord_bot.play.sanity.table_views import reopened_battered
                battered = reopened_battered(svc.conn, self.ctx.db_path, event_id, self.ctx.lang)
                # the revert left Sanity at 0 and set Permanently insane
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
                if svc.last_arrived_kept:       # the marks that arrived with a later join stay
                    permanent += "\n" + t(self.ctx, "fx14m_revert_arrived_kept",
                                          name=self.names.get(ev.investigator_id, "?"),
                                          marks=mark_names(svc.last_arrived_kept, self.ctx.lang))
                # Reverting the hit restores Tough Guy points.
                tough = revert_note(svc.conn, event_id)
                if tough is not None:
                    permanent += "\n" + t(self.ctx, "fx15t_revert_back", name=self.names.get(tough[0], "?"),
                                          off=tough[1], left=tough[2])
            dying = dying_added(states or ())
            post = ""
            if dying:
                hint = "s3_dying_hint" if getattr(dying, "std", False) else "s1_dying_hint"
                post = t(self.ctx, hint, name=dying.name)
            from apps.discord_bot.play.sanity.sanity_day_views import withdrawn_lines
            post += "".join("\n" + line for line in withdrawn_lines(withdrawn, self.ctx.lang)) + permanent
            # a mark put back carries its buttons (Roll CON (dying), Roll CON (hourly))
            from apps.discord_bot.play.wounds.wound_followups import dying_view
            view = dying_view(self.ctx.db_path, states, self.ctx.lang, f"rv:{event_id}")
            if battered:
                from apps.discord_bot.posts.post_views import join_views
                post += "\n" + t(self.ctx, "fx18p_battered")
                view = join_views(view, battered)
            if reopened is not None:
                from apps.discord_bot.play.rolls.roll_views import roll_view
                post += "\n" + t(self.ctx, "fx17x_reopened", id=reopened.id)
                from apps.discord_bot.posts.post_views import join_views
                view = join_views(view, roll_view(self.ctx.db_path, reopened, reopened.investigator_name, self.ctx.lang))
            if svc.last_belief_restored:
                from apps.discord_bot.posts.post_views import join_views
                from apps.discord_bot.play.sanity.sanity_day_views import reopened_belief
                view = join_views(view, reopened_belief(self.ctx.db_path, event_id, self.ctx.lang))
            if svc.last_fatal_roll:
                from apps.discord_bot.play.wounds.fatal_first_aid import reopened_choice
                from apps.discord_bot.posts.post_views import join_views
                choice = reopened_choice(self.ctx, svc.last_fatal_roll, ev.investigator_id)
                if choice:
                    post += "\n" + t(self.ctx, "fx17w_reopened", name=self.names[ev.investigator_id],
                                       id=svc.last_fatal_roll)
                    view = join_views(view, choice)
            from apps.discord_bot.play.sanity.sanity_day_views import revert_bouts
            # Restoring an insanity brings back its bout.
            bout_lines, bout_view = revert_bouts(self.ctx.db_path, withdrawn, self.ctx.lang)
            post += "".join("\n" + line for line in bout_lines)
            if bout_view is not None:
                from apps.discord_bot.posts.post_views import join_views
                view = join_views(view, bout_view)
            return t(self.ctx, "kp_reverted"), (self.campaign_id, post, view)
        if not prompt:
            prompt = t(self.ctx, "kp_confirm_revert", line=self.lines.get(str(event_id), f"#{event_id}"))
            with campaigns(self.ctx) as svc:        # a mark's removal reverted with its heal says the HP change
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
        from apps.discord_bot.keeper.roster_views import render_roster
        if self.investigator_id is None:
            await show(interaction, self.ctx, lambda: render_roster(self.ctx, self.campaign_id))
        else:
            await show(interaction, self.ctx, lambda: render_detail(self.ctx, self.campaign_id, self.investigator_id))


def _plain(text: str) -> str:
    """Select-option labels do not render markdown or mentions."""
    text = re.sub(r"<@!?(\d+)>", lambda m: "@" + m.group(1)[-4:], text)
    return text.replace("**", "").replace("_", "")
