"""Tough Guy (Pulp Cthulhu p. 24) on the post of the hit itself.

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

a hit draws on one payment only (its post then offers only what that payment has left); each button
carries the payment it was drawn for and is refused in words when the post no longer offers it; a payment confirmed from
a post is held for that post, or its hit taken again, in the Luck's own transaction (cocbot.pulp.tough_guy.pay_in_tx).

ToughGuyButtons puts the buttons on a host view (the damage post's DamageView, row 1; a typed hit's ToughGuyView) and
draws them again from the database after every press, so the labels follow what is open.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Awaitable, Callable, List, Optional

from apps.discord_bot import announcer
import discord

from apps.discord_bot.questions import Question, QuestionView, QuestionModal

from cocbot import combat_apply as CA
from cocbot.characters.service import CharacterError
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


def heroes(conn, about: About) -> List[int]:
    """The heroes the post's buttons may be for: the ones its hits went to (each hit's own assignment),
    and while hits remain every active participant except the attacker. A blast can still catch the attacker too.
    Only heroes with Tough Guy in force."""
    if about.damage_id is None:
        ids = [int(about.investigator_id)] if about.investigator_id is not None else []
    else:
        from cocbot import combat as C
        d = C.damage_by_id(conn, about.damage_id)
        if d is None or d.campaign_id is None or not d.hits:
            return []
        ids = TG.applied_heroes(d)
        applied = d.detail.get("applied_hits") or {}
        blast = d.detail.get("blast_yards")
        if d.applied_to is None and (blast or len(applied) < len(d.hits)):
            from cocbot.campaigns.service import CampaignService
            ids += [p.investigator_id for p in CampaignService(conn).active_participants(d.campaign_id)
                    if p is not None and (blast or p.investigator_id != d.investigator_id) and p.investigator_id not in ids]
    return [i for i in ids if TG.in_force(conn, about.campaign_id, i)[0] is not None]


def hits_of(conn, about: About, investigator_id: int) -> Optional[List[TG.Hit]]:
    """The hero's hits written from this post (None: none applied to the hero yet)."""
    return TG.target_hits(conn, investigator_id, about.damage_id, about.hit_of, about.full)


def offer(conn, about: About, investigator_id: int):
    """What the post offers the hero now: ("pay", the newest payment's event or 0) when the hit has
    drawn on no payment and none is open; ("apply", the open payment's event, its points left) when one is open and the
    hit has drawn on no other; None when the hit drew on a payment that is no longer open (nothing more for it)."""
    p = TG.payment(conn, about.campaign_id, investigator_id)
    bound = TG.bound_payment(conn, investigator_id, about.damage_id, about.hit_of)
    if bound is None and (p is None or p.left <= 0):
        return "pay", (p.event if p is not None else 0), 0
    if p is not None and p.left > 0 and bound in (None, p.event):
        return "apply", p.event, p.left
    return None


def _cost(key: str) -> int:
    from cocbot.pulp import data
    t = data.talent(key)
    return int(getattr(t, "luck_cost", 0) or 10) if t is not None else 10


Changed = Callable[[object, Callable], Awaitable[None]]       # (the post's message, send): draw the post again


class ToughGuyButtons:
    """The Tough Guy buttons of one post, on a host view. fixed: the hero they are for (the private answer to the
    general button); changed: draws the post again (its message, a send for parts past it). Each
    button carries the payment it was drawn for (pay: the newest payment then) and its press is refused in words when
    that is no longer what the post offers."""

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
        self.target_label = None
        with get_conn(self.db_path) as conn:
            who = [self.fixed] if self.fixed is not None else heroes(conn, self.about)
            if not who:
                return
            if len(who) > 1:
                self._add(host, label("b15t_btn_general", self.lang, 80), discord.ButtonStyle.secondary, self._general)
                return
            iid = who[0]
            key = TG.in_force(conn, self.about.campaign_id, iid)[0]
            now = offer(conn, self.about, iid)
        if now is None:
            return
        from apps.discord_bot.questions import Decision
        from dataclasses import asdict
        from cocbot.campaigns.service import CampaignService
        with get_conn(self.db_path) as conn:
            svc = CampaignService(conn)
            participant = svc._participant(self.about.campaign_id, iid)
            inv = svc._view(participant)
        action, drawn, left = now
        question = Decision()
        if action == "pay":
            cost = _cost(key or "tough_guy")
            named = label("sfb_tough_target", self.lang, 80, cost=cost, name=inv.name)
            self._add(host, label("b15t_btn_pay", self.lang, 80, cost=cost),
                      discord.ButtonStyle.primary, lambda i: self._press(i, "pay", drawn, question))
        else:
            named = label("sfb_tough_apply", self.lang, 80, left=left, name=inv.name)
            self._add(host, label("b15t_btn_apply", self.lang, 80, left=left), discord.ButtonStyle.primary,
                      lambda i: self._press(i, "apply", drawn, question))
            self._add(host, label("b15t_btn_end", self.lang, 80), discord.ButtonStyle.secondary,
                      lambda i: self._press(i, "end", drawn, question))

        self.target_label = iid, named, self.items[0].label
        question.children = tuple(self.items)
        question.ask(self.db_path, "tough", "either", campaign=self.about.campaign_id, investigator=iid,
                     user=participant.user_id, damage=self.about.damage_id,
                     data=dict(about=asdict(self.about), action=action, payment=drawn, left=left))

    def show_target(self, damage) -> None:
        """History can change the displayed target without replacing the live controls."""
        if self.target_label:
            iid, named, generic = self.target_label
            self.items[0].label = named if iid in TG.applied_heroes(damage) else generic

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
        view = announcer.View(timeout=15 * 60)
        mine = ToughGuyButtons(self.db_path, lang, self.about, self.changed, fixed=who[0],
                               post_message=getattr(interaction, "message", None))
        mine.place(view)
        await interaction.response.send_message(render("b15t_general_reply", lang), view=view, ephemeral=True)

    # --- the presses --------------------------------------------------------------------------------------------
    def _stale(self, conn, iid: int, name: str) -> Msg:
        """What stands now, said when a button no longer matches it (nothing is written)."""
        about = self.about
        bound = TG.bound_payment(conn, iid, about.damage_id, about.hit_of)
        if bound is not None:
            p = TG.payment(conn, about.campaign_id, iid)
            hits = hits_of(conn, about, iid) or []
            left = p.left if p is not None and p.event == bound else 0
            return Msg("fx15t_settled", name=name, off=sum(h.off for h in hits), left=left)
        return Msg("fx15t_changed", name=name)

    async def _press(self, interaction: discord.Interaction, action: str, drawn: int, question=None) -> None:
        lang = _lang(self.db_path, interaction)
        cid = self.about.campaign_id
        with get_conn(self.db_path) as conn:
            who = self._who(conn, interaction)
            if isinstance(who, Msg):
                await _say(interaction, f"⚠️ {localize(who, lang)}")
                return
            iid, player, by_player = who
            key, why = TG.in_force(conn, cid, iid)
            hits = hits_of(conn, self.about, iid)
            name = TG._name(conn, iid)
            now = offer(conn, self.about, iid)
            kind = "pay" if action == "pay" else "apply"           # End is drawn beside Apply
            stale = None if now is not None and (now[0], now[1]) == (kind, drawn) else self._stale(conn, iid, name)
            if key is not None and hits and stale is None and action != "end":
                why = TG.redo_refusal(conn, cid, iid, hits, name,
                                      TG.own_lines(conn, self.about.damage_id, iid, hits))
        if key is None:
            await _say(interaction, f"⚠️ {localize(why or Msg('b15t_no_talent', name=name), lang)}")
            return
        if stale is not None:                       # the button acts on what it was drawn for, or not at all
            await _say(interaction, f"⚠️ {localize(stale, lang)}")
            await self._redraw(interaction)
            return
        if action == "end":
            await self._end(interaction, iid, name, drawn, lang, question)
            return
        if hits is not None and not any(h.full > h.off for h in hits):
            await _say(interaction, f"⚠️ {render('b15t_nothing', lang, name=name)}")
            return
        if why is not None:
            await _say(interaction, f"⚠️ {localize(why, lang)}")
            return
        if action == "pay":
            await self._pay(interaction, iid, player, by_player, key, drawn, lang, question)
        else:
            await self._draw(interaction, iid, by_player, drawn, lang, question)

    def _where(self) -> dict:
        a = self.about
        return dict(damage_id=a.damage_id, hit_of=a.hit_of, full=a.full)

    async def _pay(self, interaction, iid: int, player, by_player: bool, key: str, last: int, lang: str, question, restore=None) -> None:
        """The Luck, the hold or the hit taken again, and the use are written in the spend's one transaction
        (TG.pay_in_tx, everything read again at Confirm); the result is posted after."""
        from apps.discord_bot.pulp_views import start_spend
        from apps.discord_bot.views import Ctx
        request = f"b15t:{self.about.key}:{iid}:{last}"
        ctx = Ctx(db_path=self.db_path, owner_id=interaction.user.id, guild_id=interaction.guild_id, lang=lang,
                  channel_id=getattr(interaction, "channel_id", None))
        box: dict = {}
        cid, presser = self.about.campaign_id, interaction.user.id

        def in_tx(conn, event_id: int) -> None:
            box["old"] = hits_of(conn, self.about, iid)
            box["done"] = TG.pay_in_tx(conn, presser, cid, iid, event_id, last, player=by_player, **self._where())

        def hit_receipt():
            done = box.get("done")
            if not done or done[1] is None or self.about.damage_id is None:
                return None
            p, out, taken = done
            with get_conn(self.db_path) as conn:
                name = TG._name(conn, iid)
            line = render("tr1_paid_hit", lang, name=name, off=taken,
                          amount=sum(h.full - h.off for h, _ in out), left=p.left - taken)
            return self._damage_receipt(interaction, iid, name, out, line, lang)

        async def then(result) -> None:
            done = box.get("done")
            if done is not None and done[1] is not None:
                from apps.discord_bot.pulp_next import cancel_replaced_con
                await cancel_replaced_con(self.db_path, box["old"])
                if self.about.damage_id is None:
                    await self._posted(interaction, iid, done, lang)
                    return
            await self._redraw(interaction)
        from dataclasses import asdict
        await start_spend(interaction, ctx, "talent_spend", talent_key=key, request_key=request, then=then,
                          restore=restore, source=dict(parent=question.question_id, about=asdict(self.about), last=last, player=player, by_player=by_player),
                          actor=None if by_player else player, receipt=False, in_tx=in_tx, hit_receipt=hit_receipt)

    async def _draw(self, interaction, iid: int, by_player: bool, drawn: int, lang: str, question) -> None:
        """Apply Tough Guy (N left) for the payment the button was drawn for: held for this post before its
        Apply, or the hit taken again after it; one transaction (TG.draw)."""
        try:
            with question.answering(interaction, "draw") as conn:
                old = hits_of(conn, self.about, iid)
                done = TG.draw(conn, interaction.user.id, self.about.campaign_id, iid, player=by_player,
                               payment_event=drawn, **self._where())
                name = TG._name(conn, iid)
        except CharacterError as e:
            await _say(interaction, f"⚠️ {localize(e.args[0] if e.args else e, lang)}")
            await self._redraw(interaction)
            return
        if done[1] is None:
            await _say(interaction, render("b15t_held", lang, name=name, left=done[0].left))
            await self._redraw(interaction)
            return
        from apps.discord_bot.pulp_next import cancel_replaced_con
        await cancel_replaced_con(self.db_path, old)
        await self._posted(interaction, iid, done, lang)

    async def _end(self, interaction, iid: int, name: str, drawn: int, lang: str, question) -> None:
        try:
            with question.answering(interaction, "end") as conn:
                p = TG.end(conn, interaction.user.id, self.about.campaign_id, iid, drawn)
        except CharacterError as e:
            await _say(interaction, f"⚠️ {localize(e.args[0] if e.args else e, lang)}")
            await self._redraw(interaction)
            return
        await _say(interaction, render("b15t_ended", lang, name=name, left=p.left))
        await self._redraw(interaction)

    async def _posted(self, interaction, iid: int, done, lang: str) -> None:
        """The hit taken again (written already) posted with its wound buttons; the post drawn again."""
        p, out, taken = done
        about = self.about
        with get_conn(self.db_path) as conn:
            name = TG._name(conn, iid)
        line = render("b15t_redone", lang, name=name, off=taken, left=p.left - taken)
        if about.damage_id is not None:
            await self._send(interaction, *self._damage_receipt(interaction, iid, name, out, line, lang))
        else:
            from apps.discord_bot.adjust_commands import post_result
            res = next((r for _, r in out if r is not None), None)
            if res is None:
                await self._send(interaction, line, None)
            else:
                await post_result(self.db_path, interaction, res, lang, said=line)
        await self._redraw(interaction)

    def _damage_receipt(self, interaction, iid: int, name: str, out, line: str, lang: str):
        from apps.discord_bot import combat_views as CV
        from cocbot import combat as C
        with get_conn(self.db_path) as conn:
            d = C.damage_by_id(conn, self.about.damage_id)
        if d.detail.get("blast_yards"):
            share = d.detail["applied_hits"][str(iid)]
            d.armour = share[2]
            rows = [(1, d.hits[0]["total"] // share[3], h.full, h.full - h.off, res) for h, res in out]
        else:
            rows = [(h.n, d.hits[h.n - 1]["total"], h.full, h.full - h.off, res) for h, res in out]
        a = CA.Applied(d, name, None, rows, self.about.campaign_id, iid)
        text, view = CV.applied_post(self.db_path, a, lang, f"b15t:{interaction.id}")
        if view is None and all(not res or not res.states for _, res in out):
            return line, None
        return f"{line}\n{text}", view

    async def _send(self, interaction, text: str, view) -> None:
        from apps.discord_bot.sanity_day_views import send_parts
        none = discord.AllowedMentions.none()
        first = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
        try:
            await announcer.post(interaction, text, view)
        except discord.HTTPException:
            log.warning("Could not post a hit taken again with Tough Guy")


class ToughGuyView(QuestionView):
    """A typed hit's Tough Guy buttons (joined with the post's other buttons by post_views.join_views)."""

    def __init__(self, db_path: str, lang: str, about: About):
        from apps.discord_bot.combat_views import DAMAGE_WINDOW
        super().__init__(timeout=DAMAGE_WINDOW)
        self.message = None
        self.tough = ToughGuyButtons(db_path, lang, about, self._changed, row=4)
        self.tough.place(self)

    async def on_timeout(self) -> None:
        from apps.discord_bot.post_views import drop_buttons
        await drop_buttons(self)

    async def _changed(self, message, send) -> None:
        from apps.discord_bot.post_views import shown_view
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
