"""Batch 15, lane T: Tough Guy (Pulp Cthulhu p. 24) on the post of the hit itself.

On a damage post (before or after the Keeper's Apply) and on the public post of a typed hit (/keeper adjust hp:-N,
/adjust hp:-N), for a participant who holds Tough Guy with talents in force in a Pulp campaign:
  * no payment open: "Tough Guy (10 Luck)": the usual confirmation, then, when the hit is already applied, the hit is
    taken again with the points off (cocbot.pulp.tough_guy.redo); before the Apply the points come off at the Apply;
  * a payment open with points left: "Apply Tough Guy (N left)" (the same, drawing on what is left; before the Apply it
    is held for this post) and "End of Tough Guy round" (what is left is given up; the hit stands).
The buttons are for the hero's own player; a Keeper may press them for an absent player once the hit is applied to one
hero (the Luck is the hero's). When the post cannot tell whose hit it is (before the Apply with several heroes holding
Tough Guy, or hits on several of them), it carries one "Tough Guy" button that answers the presser privately with
their own hero's buttons.

ToughGuyButtons puts the buttons on a host view (the damage post's DamageView, row 1; a typed hit's ToughGuyView) and
draws them again from the database after every press, so the labels follow what is open.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Awaitable, Callable, List, Optional

import discord

from cocbot.characters.service import CharacterError, InvalidState
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label, localize, render
from cocbot.pulp import tough_guy as TG

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class About:
    """What a post's buttons are about: a damage post (damage_id) or a typed hit (hit_of: its hit-point line, full: the
    loss typed, investigator_id)."""
    campaign_id: int
    damage_id: Optional[int] = None
    hit_of: Optional[int] = None
    full: int = 0
    investigator_id: Optional[int] = None

    @property
    def key(self) -> str:
        return f"d{self.damage_id}" if self.damage_id is not None else f"t{self.hit_of}"


def _lang(db_path: str, interaction) -> str:
    from cocbot.preferences import get_language
    with get_conn(db_path) as conn:
        return get_language(conn, interaction.user.id, getattr(interaction, "locale", None))


async def _say(interaction, text: str) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(text[:2000], ephemeral=True)
    else:
        await interaction.response.send_message(text[:2000], ephemeral=True)


def _applied_heroes(d) -> List[int]:
    if d.applied_to is not None:
        return [int(d.applied_to)]
    return sorted({int(v[0]) for v in (d.detail.get("applied_hits") or {}).values()})


def heroes(conn, about: About) -> List[int]:
    """The heroes the post's buttons may be for: the ones its hits went to, and while hits are left on a damage post
    every active participant but the attacker; only those with Tough Guy in force."""
    if about.damage_id is None:
        ids = [int(about.investigator_id)] if about.investigator_id is not None else []
    else:
        from cocbot import combat as C
        d = C.damage_by_id(conn, about.damage_id)
        if d is None or d.campaign_id is None or not d.hits:
            return []
        ids = _applied_heroes(d)
        applied = d.detail.get("applied_hits") or {}
        if d.applied_to is None and len(applied) < len(d.hits):
            from cocbot.campaigns.service import CampaignService
            ids += [p.investigator_id for p in CampaignService(conn).active_participants(d.campaign_id)
                    if p is not None and p.investigator_id != d.investigator_id and p.investigator_id not in ids]
    return [i for i in ids if TG.in_force(conn, about.campaign_id, i)[0] is not None]


def hits_of(conn, about: About, investigator_id: int) -> Optional[List[TG.Hit]]:
    """The hero's hits written from this post (None: none applied to the hero yet)."""
    if about.damage_id is None:
        return [TG.typed_hit(conn, about.hit_of, about.full)]
    from cocbot import combat as C
    d = C.damage_by_id(conn, about.damage_id)
    if d is None or int(investigator_id) not in _applied_heroes(d):
        return None
    return TG.post_hits(d.detail, investigator_id)


def _cost(key: str) -> int:
    from cocbot.pulp import data
    t = data.talent(key)
    return int(getattr(t, "luck_cost", 0) or 10) if t is not None else 10


Changed = Callable[[object, Callable], Awaitable[None]]       # (the post's message, send): draw the post again


class ToughGuyButtons:
    """The Tough Guy buttons of one post, on a host view. fixed: the hero they are for (the private answer to the
    general button); changed: draws the post again (its message, a send for parts past it)."""

    def __init__(self, db_path: str, lang: str, about: About, changed: Changed, row: Optional[int] = None,
                 fixed: Optional[int] = None, post_message=None):
        self.db_path, self.lang, self.about, self.changed, self.row = db_path, lang, about, changed, row
        self.fixed, self.post_message = fixed, post_message
        self.items: list = []

    # --- drawing --------------------------------------------------------------------------------------------------
    def place(self, host) -> None:
        for item in self.items:
            if item in host.children:
                host.remove_item(item)
        self.items = []
        with get_conn(self.db_path) as conn:
            who = [self.fixed] if self.fixed is not None else heroes(conn, self.about)
            if not who:
                return
            if len(who) > 1:
                self._add(host, label("b15t_btn_general", self.lang, 80), discord.ButtonStyle.secondary, self._general)
                return
            iid = who[0]
            key = TG.in_force(conn, self.about.campaign_id, iid)[0]
            p = TG.open_payment(conn, self.about.campaign_id, iid)
        if p is None:
            self._add(host, label("b15t_btn_pay", self.lang, 80, cost=_cost(key or "tough_guy")),
                      discord.ButtonStyle.primary, lambda i: self._press(i, "pay"))
        else:
            self._add(host, label("b15t_btn_apply", self.lang, 80, left=p.left), discord.ButtonStyle.primary,
                      lambda i: self._press(i, "apply"))
            self._add(host, label("b15t_btn_end", self.lang, 80), discord.ButtonStyle.secondary,
                      lambda i: self._press(i, "end"))

    def _add(self, host, text: str, style, callback) -> None:
        b = discord.ui.Button(label=text, emoji="🛡️" if not self.items else None, style=style, row=self.row)

        async def run(interaction: discord.Interaction) -> None:
            await callback(interaction)
        b.callback = run  # type: ignore[assignment]
        host.add_item(b)
        self.items.append(b)

    async def _redraw(self, interaction) -> None:
        message = self.post_message or getattr(interaction, "message", None)
        try:
            await self.changed(message, interaction.followup.send)
        except discord.HTTPException:
            log.warning("Could not redraw a post's Tough Guy buttons")

    # --- who presses --------------------------------------------------------------------------------------------
    def _who(self, conn, interaction):
        """(hero, the hero's player, pressed by that player) or a refusal."""
        from cocbot.campaigns.service import KEEPER_ROLES, CampaignService
        svc = CampaignService(conn)
        cid = self.about.campaign_id
        user = interaction.user.id
        may = [self.fixed] if self.fixed is not None else heroes(conn, self.about)
        own = svc._active_participant_of_user(cid, user)
        if own is not None and own.investigator_id in may:
            return own.investigator_id, user, True
        if svc.role_of(cid, user) in KEEPER_ROLES:
            done = [h for h in may if hits_of(conn, self.about, h) is not None]
            if len(done) != 1:
                return Msg("b15t_keeper_which")
            r = conn.execute("SELECT user_id FROM campaign_investigators WHERE campaign_id=? AND investigator_id=?",
                             (int(cid), int(done[0]))).fetchone()
            return done[0], (r[0] if r else None), False
        return Msg("b15t_not_yours")

    async def _general(self, interaction: discord.Interaction) -> None:
        lang = _lang(self.db_path, interaction)
        with get_conn(self.db_path) as conn:
            who = self._who(conn, interaction)
        if isinstance(who, Msg):
            await _say(interaction, f"⚠️ {localize(who, lang)}")
            return
        view = discord.ui.View(timeout=15 * 60)
        mine = ToughGuyButtons(self.db_path, lang, self.about, self.changed, fixed=who[0],
                               post_message=getattr(interaction, "message", None))
        mine.place(view)
        await interaction.response.send_message(render("b15t_general_reply", lang), view=view, ephemeral=True)

    # --- the presses --------------------------------------------------------------------------------------------
    async def _press(self, interaction: discord.Interaction, action: str) -> None:
        lang = _lang(self.db_path, interaction)
        cid = self.about.campaign_id
        with get_conn(self.db_path) as conn:
            who = self._who(conn, interaction)
            if isinstance(who, Msg):
                await _say(interaction, f"⚠️ {localize(who, lang)}")
                return
            iid, player, by_player = who
            key, why = TG.in_force(conn, cid, iid)
            p = TG.open_payment(conn, cid, iid)
            hits = hits_of(conn, self.about, iid)
            name = TG._name(conn, iid)
            if key is not None and hits:
                why = TG.redo_refusal(conn, cid, iid, hits, name)
        if key is None:
            await _say(interaction, f"⚠️ {localize(why or Msg('b15t_no_talent', name=name), lang)}")
            return
        if action == "pay" and p is not None or action != "pay" and p is None:
            await _say(interaction, f"⚠️ {render('b15t_open_now' if p is not None else 'b15t_none_open', lang, name=name)}")
            await self._redraw(interaction)
            return
        if action == "end":
            await self._end(interaction, iid, name, lang)
            return
        if hits is not None and not any(h.full > h.off for h in hits):
            await _say(interaction, f"⚠️ {render('b15t_nothing', lang, name=name)}")
            return
        if why is not None:
            await _say(interaction, f"⚠️ {localize(why, lang)}")
            return
        if action == "pay":
            await self._pay(interaction, iid, player, by_player, key, hits, lang)
        elif hits is None:
            await self._hold(interaction, iid, name, lang)
        else:
            await self._redo(interaction, iid, by_player, hits, lang)

    async def _pay(self, interaction, iid: int, player, by_player: bool, key: str, hits, lang: str) -> None:
        from apps.discord_bot.pulp_views import start_spend
        from apps.discord_bot.views import Ctx
        with get_conn(self.db_path) as conn:
            last = TG.payment(conn, self.about.campaign_id, iid)
        request = f"b15t:{self.about.key}:{iid}:{last.event if last is not None else 0}"
        ctx = Ctx(db_path=self.db_path, owner_id=interaction.user.id, guild_id=interaction.guild_id, lang=lang,
                  channel_id=getattr(interaction, "channel_id", None))

        async def then(result) -> None:
            if hits:                                    # applied already: taken again with the points off
                await self._redo(interaction, iid, by_player, hits, lang)
            else:
                await self._redraw(interaction)
        await start_spend(interaction, ctx, "talent_spend", talent_key=key, request_key=request, then=then,
                          actor=None if by_player else player, receipt=False)

    async def _hold(self, interaction, iid: int, name: str, lang: str) -> None:
        try:
            with get_conn(self.db_path) as conn:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    p = TG.open_payment(conn, self.about.campaign_id, iid)
                    if p is None:
                        raise InvalidState(Msg("b15t_none_open", name=name))
                    if not TG.held_for(conn, p, iid, self.about.damage_id):
                        TG.record(conn, TG.HOLD, p, iid, interaction.user.id, damage_id=self.about.damage_id)
                except Exception:
                    conn.rollback()
                    raise
                conn.commit()
        except CharacterError as e:
            await _say(interaction, f"⚠️ {localize(e.args[0] if e.args else e, lang)}")
            return
        await _say(interaction, render("b15t_held", lang, name=name, left=p.left))
        await self._redraw(interaction)

    async def _end(self, interaction, iid: int, name: str, lang: str) -> None:
        try:
            with get_conn(self.db_path) as conn:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    p = TG.open_payment(conn, self.about.campaign_id, iid)
                    if p is None:
                        raise InvalidState(Msg("b15t_none_open", name=name))
                    TG.record(conn, TG.END, p, iid, interaction.user.id)
                except Exception:
                    conn.rollback()
                    raise
                conn.commit()
        except CharacterError as e:
            await _say(interaction, f"⚠️ {localize(e.args[0] if e.args else e, lang)}")
            return
        await _say(interaction, render("b15t_ended", lang, name=name, left=p.left))
        await self._redraw(interaction)

    async def _redo(self, interaction, iid: int, by_player: bool, hits, lang: str) -> None:
        """The hit taken again (cocbot.pulp.tough_guy.redo) and its result posted with its wound buttons; the post
        drawn again."""
        about = self.about
        try:
            with get_conn(self.db_path) as conn:
                p, out, taken = TG.redo(conn, interaction.user.id, about.campaign_id, iid, hits, player=by_player,
                                        damage_id=about.damage_id, hit_of=about.hit_of)
                name = TG._name(conn, iid)
        except CharacterError as e:
            await _say(interaction, f"⚠️ {localize(e.args[0] if e.args else e, lang)}")
            await self._redraw(interaction)
            return
        line = render("b15t_redone", lang, name=name, off=taken, left=p.left - taken)
        if about.damage_id is not None:
            await self._post_damage(interaction, iid, name, out, line, lang)
        else:
            from apps.discord_bot.adjust_commands import post_result
            res = next((r for _, r in out if r is not None), None)
            if res is None:
                await self._send(interaction, line, None)
            else:
                await post_result(self.db_path, interaction, res, lang, said=line)
        await self._redraw(interaction)

    async def _post_damage(self, interaction, iid: int, name: str, out, line: str, lang: str) -> None:
        from apps.discord_bot import combat_views as CV
        from cocbot import combat as C
        with get_conn(self.db_path) as conn:
            d = C.damage_by_id(conn, self.about.damage_id)
        rows = [(h.n, d.hits[h.n - 1]["total"], h.full, h.full - h.off, res) for h, res in out]
        a = CV.Applied(d, name, None, rows, self.about.campaign_id, iid)
        text, view = CV.applied_post(self.db_path, a, lang, f"b15t:{interaction.id}")
        await self._send(interaction, f"{line}\n{text}", view)

    async def _send(self, interaction, text: str, view) -> None:
        from apps.discord_bot.sanity_day_views import send_parts
        none = discord.AllowedMentions.none()
        first = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
        try:
            await send_parts(first, interaction.followup.send, text, view, allowed_mentions=none)
        except discord.HTTPException:
            log.warning("Could not post a hit taken again with Tough Guy")


class ToughGuyView(discord.ui.View):
    """A typed hit's Tough Guy buttons (joined with the post's other buttons by pulp_next.join_views)."""

    def __init__(self, db_path: str, lang: str, about: About):
        from apps.discord_bot.combat_views import DAMAGE_WINDOW
        super().__init__(timeout=DAMAGE_WINDOW)
        self.message = None
        self.tough = ToughGuyButtons(db_path, lang, about, self._changed, row=4)
        self.tough.place(self)

    async def on_timeout(self) -> None:
        from apps.discord_bot.pulp_next import drop_buttons
        await drop_buttons(self)

    async def _changed(self, message, send) -> None:
        from apps.discord_bot.pulp_next import shown_view
        host = shown_view(self)
        self.tough.place(host)
        if message is not None:
            await message.edit(view=host if host.children else None)


def typed_view(db_path: str, res, lang: str) -> Optional[ToughGuyView]:
    """The Tough Guy buttons for a typed change's public post: a hit-point loss typed as a change (-N) that wrote a
    line, to a participant with Tough Guy in force. None otherwise."""
    c = next((c for c in res.changes if c.field == "hp" and c.asked is not None and c.loss > 0), None)
    if c is None or res.hp_event_id is None:
        return None
    about = About(res.campaign.id, hit_of=int(res.hp_event_id), full=int(c.loss), investigator_id=res.investigator.id)
    with get_conn(db_path) as conn:
        if not heroes(conn, about):
            return None
    view = ToughGuyView(db_path, lang, about)
    return view if view.children else None


__all__ = ["About", "ToughGuyButtons", "ToughGuyView", "heroes", "hits_of", "typed_view"]
