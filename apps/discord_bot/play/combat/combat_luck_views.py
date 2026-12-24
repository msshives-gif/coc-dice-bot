"""Luck on the rolls that are posted inside another post (docs/ROLLS.md "Luck in combat"): a side of an
opposed roll (on the starter's post before the answer, then on the comparison), a shot of several in a round and a
volley of automatic fire (on their one post). The spend is the ordinary one (luck_views.LuckConfirmView: one
transaction with what follows from it, cocbot/combat_luck.py); here are only the buttons and the redraw of the post
afterwards. Also the Pulp 10 Luck to ignore a weapon's fumble or a gun's jam (Pulp Cthulhu p. 61) on those posts, the
offer a single attack's own post already carries (fumbles.offer_fumble)."""
from __future__ import annotations

import logging
from functools import partial
from typing import Awaitable, Callable, List, Optional
from dataclasses import replace

from engine.discord.post_views import drop_buttons, hold
from apps.discord_bot.play.rolls.roll_actions import remove_spent
from apps.discord_bot.posts.panels import ctx_for
from engine.discord import announcer, delivery, replies
import discord

from apps.discord_bot.play.rolls.luck_views import LuckConfirmView
from apps.discord_bot.play.rolls.check_post import campaign_name
from cocbot import combat as C
from cocbot.campaigns.concealed import concealed_campaign
from cocbot.campaigns.standing import refusal, roll_campaign
from cocbot.rolls.outcome import outcome
from engine.errors import CharacterError, InvalidState, NotFound
from engine.storage.connection import get_conn
from cocbot.combat_luck import set_of, special_refusal
from engine.text.i18n import Msg, label, render
from engine.table import audience
from engine.text import refusals
from cocbot.rolls.service import RollService
from cocbot.ui.roll_text import luck_prompt
from cocbot.rolls.opposed import answered

log = logging.getLogger(__name__)

After = Callable[[discord.Interaction, object, dict], Awaitable[None]]


async def open_luck(interaction: discord.Interaction, db_path: str, roll_id: int, after: After, edit: bool = False):
    """The private Luck prompt for one roll, for its roller only; ``after`` redraws the post the roll is in."""
    lang = replies.language(db_path, interaction)
    try:
        with get_conn(db_path) as conn:
            status = RollService(conn).luck_status(interaction.user.id, roll_id)
            name = campaign_name(conn, status.roll)
    except NotFound:    # not the roller's: someone else's on a public post, nothing more on a private one
        await replies.refuse(interaction, "not_yours", db_path, audience=audience.ACTOR,
                             hidden=replies.on_private_control(interaction))
        return
    except CharacterError as e:
        await replies.reply_error(interaction, e, db_path)
        return
    if not status.eligible:
        from apps.discord_bot.play.rolls.luck_offers import settled_already
        settled = settled_already(db_path, roll_id, interaction.user.id, lang) \
            if status.reason == "luck_already_spent" else None
        await replies.private(interaction, settled or f"⚠️ {render(status.reason, lang)}")
        return
    view = LuckConfirmView(db_path, status, interaction.user.display_name, lang, after=after)
    embed = discord.Embed(description=luck_prompt(status, lang, name)[:4000], color=discord.Color.green())
    if edit:
        await interaction.response.edit_message(content=None, embed=embed, view=view)
    else:
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)


def _eligible(conn, roll) -> bool:
    return roll is not None and roll.investigator_id is not None and RollService(conn)._status(roll).eligible


def fumble_button(view: discord.ui.View, db_path: str, roll, text: str, then) -> None:
    """The Pulp 10 Luck on a fumble or a jam (Pulp Cthulhu p. 61) for this roll, its roller's only: the usual private
    confirmation of /pulp shrug_fumble, keyed to the roll (charged once); ``then(interaction, button, message)``
    redraws the post once paid."""
    b = discord.ui.Button(label=text[:80], emoji="🍀", style=discord.ButtonStyle.primary)
    roll_id = roll.id

    async def cb(interaction: discord.Interaction) -> None:
        from apps.discord_bot.play.rolls.roll_actions import hero_refusal
        from apps.discord_bot.play.combat.fumbles import fumble_chain_key
        from apps.discord_bot.play.luck.pulp_views import start_spend
        plang = replies.language(db_path, interaction)
        with get_conn(db_path) as conn:
            now = RollService(conn)._get(roll_id)
            key = fumble_chain_key(conn, roll_id)
            limit = special_refusal(conn, now) if now is not None else None
        why = hero_refusal(db_path, interaction, now)
        if why is None and limit is not None:           # the limits ordinary Luck has
            why = Msg(limit)
        if why is not None:
            await replies.reply_error(interaction, InvalidState(why), db_path)
            return
        message = getattr(interaction, "message", None)

        async def paid(_result) -> None:
            await then(interaction, b, message)

        def still(conn):                                # read again at Confirm, inside the spend's transaction
            r = RollService(conn)._get(roll_id)
            code = special_refusal(conn, r) if r is not None else "po_not_found"
            return Msg(code) if code is not None else None
        await start_spend(interaction, ctx_for(db_path, interaction, plang), "ignore_fumble", request_key=key, then=paid,
                          still=still)
    b.callback = cb  # type: ignore[assignment]
    view.add_item(b)


def _fumble_text(roll, lang: str, n: Optional[int] = None, auto: bool = False) -> str:
    from apps.discord_bot.play.combat.fumbles import fumble_cost
    jam = outcome(roll).malfunction is not None
    if n is None:
        return label("b15l_btn_jam" if jam else "nb_btn_fumble", lang, 80, cost=fumble_cost(roll))
    key = f"b15l_btn_{'jam' if jam else 'fumble'}_{'volley' if auto else 'shot'}"
    return label(key, lang, 80, cost=fumble_cost(roll), n=n)


# --- opposed rolls ---------------------------------------------------------------------------------------------------

def side_buttons(view: Optional[discord.ui.View], p, out) -> Optional[discord.ui.View]:
    """On the comparison post: Spend Luck for each side whose roll can take it now, and the Pulp fumble or jam offer for
    a side's fumbled or jammed weapon roll. Returns the view to send (a holder when ``view`` was None and something
    was added)."""
    from apps.discord_bot.play.combat.fumbles import offer_fumble
    luck, fumbles = [], []
    if out.by == "firearm":                 # a comparison the bot does not judge takes no Luck
        return view
    with get_conn(p.db_path) as conn:
        svc = RollService(conn)
        for side in (out.first, out.second):
            roll = svc._get(side.id)
            if _eligible(conn, roll):
                luck.append(roll)
            if roll is not None and offer_fumble(conn, roll) and special_refusal(conn, roll) is None:
                fumbles.append((roll, _fumble_text(roll, p.lang)))
    if not luck and not fumbles:
        return view
    if view is None:
        from apps.discord_bot.play.rolls.opposed_views import ComparisonView
        view = ComparisonView()
    first_id = out.first.id
    for roll in luck:
        b = discord.ui.Button(label=label("b15l_btn_side_luck", p.lang, 80, name=roll.investigator_name or "?"),
                              emoji="🍀", style=discord.ButtonStyle.secondary)
        b.custom_id = f"opposed_luck:{roll.id}:{b.custom_id}"

        async def cb(interaction: discord.Interaction, rid=roll.id) -> None:
            await open_luck(interaction, p.db_path, rid, side_after(p, first_id, getattr(interaction, "message", None)))
            await resync(p, interaction, first_id)      # a comparison never posted is posted now
        b.callback = cb  # type: ignore[assignment]
        view.add_item(b)
        view.__dict__.setdefault("side_luck_buttons", []).append(b)
    for roll, text in fumbles:
        fumble_button(view, p.db_path, roll, text, partial(remove_spent, view, p.db_path, roll.id))
    return view


def recovered_after(svc, db_path, roll, lang, message=None) -> After:
    """Restore the comparison callback even when all that survived was a private Luck menu."""
    from apps.discord_bot.play.rolls.opposed_views import OpposedView
    first = svc._get(roll.opposed_of)
    parent = OpposedView(db_path, first, f"<@{first.user_id}>", lang, recovery=True)
    return side_after(parent, first.id, message, recovering=True, comparison=bool(first.opposed_by))


def _comparison_message(conn, interaction, out, original):
    """Tick and Keeper rulings are posted on the comparison. Never edit a private recovery reply."""
    from engine.discord.roll_posts import original as public_post
    current = public_post(interaction, conn, out.second.id)
    if current:
        return current
    row = conn.execute(
        "SELECT message_id FROM questions WHERE roll_id IN (?,?) AND channel_id=? "
        "AND kind IN ('tick','defence','swap') AND message_id IS NOT NULL ORDER BY question_id DESC LIMIT 1",
        (out.first.id, out.second.id, out.first.channel_id)).fetchone()
    partial = getattr(getattr(interaction, "channel", None), "get_partial_message", None)
    if row and partial:
        return partial(int(row[0]))
    return original


def side_after(p, first_id: int, message, *, recovering=False, comparison=False) -> After:
    """After a side's Luck: before the answer, the starter's post drawn again (the answer reads the new result); after
    it, the comparison posted again, judged from the final results, with a line saying whose Luck changed what, and
    the old comparison's buttons gone."""
    async def after(interaction: discord.Interaction, roll, follow: dict) -> None:
        lead = render("b15l_opp_luck", p.lang, name=roll.investigator_name or "?", id=roll.id, cost=roll.luck_spent,
                      natural=f"{roll.natural:02d}", effective=f"{roll.effective:02d}",
                      level=render(f"lvl_{outcome(roll).rolled.name}", p.lang))
        with get_conn(p.db_path) as conn:
            out = answered(RollService(conn), first_id)
            if out and recovering:
                target = _comparison_message(conn, interaction, out, message if comparison else None)
        if out is None:                     # the starter, before anyone answered
            p.drop_luck()
            from apps.discord_bot.play.rolls.opposed_views import OpposedView
            p_new = OpposedView(p.db_path, roll, p.names[roll.id], p.lang)
            from engine.discord.roll_posts import original
            from apps.discord_bot.play.rolls.roll_actions import sent_roll
            try:
                target = message
                if recovering:
                    with get_conn(p.db_path) as conn:
                        target = original(interaction, conn, first_id) or message
                if target is not None:
                    async with delivery.edit_lock(p.db_path, roll.channel_id, getattr(target, "id", None)):
                        with get_conn(p.db_path) as conn:
                            first = RollService(conn)._get(first_id)
                        await target.edit(embed=p_new.embed(first, started=not first.opposed_by),
                                          view=None if first.opposed_by else p_new)
                        delivery.shown(interaction)
                        hold(None if first.opposed_by else p_new, target)
                    return
            except (discord.HTTPException, OSError, LookupError):
                await replies.delivery_problem(interaction, first_id, partial=True, path=p.db_path)
            if recovering:
                sent = await interaction.followup.send(embed=p_new.embed(roll, started=True), view=p_new, wait=True)
                await sent_roll(interaction, p.db_path, roll, p_new, sent)
            return
        opp = (follow or {}).get("opposed") or {}
        out = replace(out, ticks_back=tuple(opp.get("ticks_back") or ()), hh_back=tuple(opp.get("hh_back") or ()))
        if recovering:
            async def correct(**kw):
                if target is not None:
                    try:
                        sent = await target.edit(**{"view": None, **kw})  # clear the old controls too
                        delivery.shown(interaction)
                        return sent
                    except (discord.HTTPException, OSError):
                        await replies.delivery_problem(interaction, roll.id, partial=True, path=p.db_path)
                return await interaction.followup.send(wait=True, **kw)

            async with delivery.edit_lock(p.db_path, roll.channel_id, getattr(target, "id", None)):
                with get_conn(p.db_path) as conn:
                    fresh = answered(RollService(conn), first_id)
                fresh = replace(fresh, ticks_back=out.ticks_back, hh_back=out.hh_back)
                if not await repost(p, interaction, fresh, correct, lead=lead, editing=target):
                    await replies.delivery_problem(interaction, roll.id, path=p.db_path)
            return
        # the new comparison first; the old one's buttons go only once it is up
        if not await repost(p, interaction, out, partial(interaction.followup.send, wait=True), lead=lead):
            await replies.delivery_problem(interaction, roll.id, path=p.db_path)
            return
        if message is not None:
            async with delivery.edit_lock(p.db_path, roll.channel_id, getattr(message, "id", None)):
                try:
                    await message.edit(view=None)
                    delivery.shown(interaction)
                    hold(None, message)
                except Exception:
                    log.exception("Could not retire comparison %s", first_id)
                    await replies.delivery_problem(interaction, roll.id, partial=True, path=p.db_path)
    return after


def shown_sig(out) -> tuple:
    """What a posted comparison showed (each side's result and Luck, the winner)."""
    return (out.first.luck_spent, out.first.effective, out.second.luck_spent, out.second.effective,
            out.winner.id if out.winner is not None else None, out.by)


async def repost(p, interaction: discord.Interaction, out, send, lead: str = "", *, editing=None) -> bool:
    """The comparison posted again (opposed_views.post_outcome); the old winner's damage buttons are
    taken away only once it is up. False: Discord refused the post; the old buttons stay and a later press on them
    (resync) posts it."""
    from apps.discord_bot.play.rolls.opposed_views import post_outcome
    views = p.__dict__.setdefault("damage_views", {})
    old = views.get(out.first.id)
    try:
        await post_outcome(p, interaction, out, send, lead=lead)
    except discord.HTTPException:
        log.warning("Could not post the comparison of opposed roll %s again", out.first.id)
        if old is not None:
            views[out.first.id] = old
        else:
            views.pop(out.first.id, None)
        return False
    if old is not None and views.get(out.first.id) is not old:
        old.stop()
        # A separate damage post still needs retiring. The comparison we
        # just replaced is already locked and now has its new controls.
        if editing is None or getattr(getattr(old, "message", None), "id", None) != getattr(editing, "id", None):
            await drop_buttons(old)
    return True


async def resync(p, interaction: discord.Interaction, first_id: int) -> None:
    """A press on a comparison's buttons when the result as settled differs from the last one
    posted (a Discord failure after a Luck spend): the settled comparison is posted now, with the buttons that follow
    from it."""
    with get_conn(p.db_path) as conn:
        out = answered(RollService(conn), first_id)
    shown = p.__dict__.get("shown", {}).get(first_id)
    if out is None or shown is None or shown == shown_sig(out):
        return
    await repost(p, interaction, out, partial(interaction.followup.send, wait=True),
                 lead=render("fx15l_opp_reposted", p.lang, id=first_id))


# --- several shots and automatic fire --------------------------------------------------------------------------------

def set_buttons(db_path: str, d, lang: str):
    """For a post of several shots or of automatic fire: a callable adding its buttons to the post's view (Spend Luck on
    a shot or a volley; the Pulp fumble or jam offer per roll), or None when there is nothing to add."""
    from apps.discord_bot.play.combat.fumbles import offer_fumble
    rows = [v for v in d.detail.get("volleys") or () if v.get("roll_id") is not None]
    with get_conn(db_path) as conn:
        svc = RollService(conn)
        rolls = [(v, svc._get(int(v["roll_id"]))) for v in rows]
        luck = any(_eligible(conn, r) for _, r in rolls)
        auto = bool(d.detail.get("auto"))
        fumbles = [(r, _fumble_text(r, lang, v["n"], auto)) for v, r in rolls
                   if r is not None and offer_fumble(conn, r) and special_refusal(conn, r) is None]
    if not luck and not fumbles:
        return None

    def add(view) -> None:
        if luck:
            _add_set_luck(view, d.roll_id, lang)
        for roll, text in fumbles:
            fumble_button(view, db_path, roll, text,
                          lambda it, _b, message: redraw_fresh(view, message, it.followup.send, it))
    return add


def _add_set_luck(view, roll, lang):
    b = discord.ui.Button(label=label("b15l_btn_set_luck", lang, 80), emoji="🍀",
                          style=discord.ButtonStyle.secondary, custom_id=f"set.luck:{roll}")
    b.callback = partial(_press_set_luck, view)
    view.add_item(b)
    view.set_luck_button = b


def recover_set_luck(conn, db_path, user, channel, lang, roll_id, message=None):
    """Any numbered shot leads to the same set. Never rebuild Keeper controls in the shooter's reply."""
    from apps.discord_bot.play.combat.combat_views import DamageView, damage_message_id
    found = set_of(conn, roll_id)
    if not found:
        return None
    d, _ = found
    svc = RollService(conn)
    first = svc._get(d.roll_id)
    if (not first or first.private or str(d.user_id) != str(user) or str(first.channel_id) != str(channel)
            or refusal(conn, roll_campaign(first), first.investigator_id)
            or concealed_campaign(conn, first.id) is not None):
        return None
    if not any(_eligible(conn, svc._get(v["roll_id"])) for v in d.detail["volleys"] if v.get("roll_id")):
        return None
    view = DamageView(db_path, d.id, lang, keeper=False)
    view.drawn_version = int(d.detail.get("luck_version") or 0)
    view.original_id = damage_message_id(conn, d.id, channel)
    if message and not getattr(getattr(message, "flags", None), "ephemeral", False):
        if not view.original_id or str(message.id) == str(view.original_id):
            view.original_post = message
            view.original_id = message.id
    _add_set_luck(view, d.roll_id, lang)
    return view


def set_after(view, message=None):
    async def after(it, _roll, _follow):
        await redraw_fresh(view, message or view.public_message(it), it.followup.send, it)
    return after


def _row_label(v: dict, auto: bool, lang: str) -> str:
    return label("b15l_pick_volley" if auto else "b15l_pick_shot", lang, 100, n=v["n"], natural=f"{v['natural']:02d}",
                 level=render(f"lvl_{v['level']}", lang))


async def _press_set_luck(view, interaction: discord.Interaction) -> None:
    """The roller picks which shot or volley takes Luck (asked only when more than one can), then the ordinary
    prompt; afterwards the post is drawn again with what changed."""
    lang = replies.language(view.db_path, interaction)
    auto, spent, stale = False, [], False
    with get_conn(view.db_path) as conn:
        d = C.damage_by_id(conn, view.damage_id)
        if d is None or not audience.may(conn, audience.ACTOR, audience.About(actor=d.user_id), interaction.user.id):
            ok, why = [], refusals.key("not_yours", audience.ACTOR)
        else:
            auto = bool(d.detail.get("auto"))
            svc = RollService(conn)
            rows = [v for v in d.detail.get("volleys") or () if v.get("roll_id") is not None]
            stats = [(v, svc._status(svc._get(int(v["roll_id"])))) for v in rows]
            ok = [v for v, st in stats if st.eligible]
            why = next((st.reason for _, st in reversed(stats) if st.reason), "luck_not_latest")
            spent = [st.roll.id for _, st in stats if st.roll.luck_spent]
            stale = int(d.detail.get("luck_version") or 0) != int(getattr(view, "drawn_version", 0) or 0)
    message = (view.public_message(interaction) if hasattr(view, "original_id")
               else getattr(interaction, "message", None))
    if not ok or stale:
        from apps.discord_bot.play.rolls.luck_offers import settled_already
        # Luck already spent on this set: what was settled, and the post drawn again with the
        # buttons that follow from it when Discord did not show it
        settled = next((s for s in (settled_already(view.db_path, rid, interaction.user.id, lang) for rid in spent)
                        if s), None)
        if stale:
            from apps.discord_bot.play.combat.damage_text import damage_text
            # The post is behind the set. Show the current damage, then redraw the post with Apply.
            now = f"{render('fx15y_set_now', lang)}\n{damage_text(d, lang, db_path=view.db_path, luck=False)}"
            await replies.private(interaction, f"{settled}\n{now}" if settled else now)
            await redraw_fresh(view, message, interaction.followup.send, interaction)
            return
        await replies.private(interaction, settled or f"⚠️ {render(why, lang)}")
        return

    after = set_after(view, message)
    if len(ok) == 1:
        await open_luck(interaction, view.db_path, int(ok[0]["roll_id"]), after)
        return
    pick = _SetPick(view.db_path, ok, auto, lang, after)
    pick.select.custom_id = view.set_luck_button.custom_id
    await replies.private(interaction, render("b15l_pick_which", lang), view=pick)


class _SetPick(announcer.View):
    """Private: which shot or volley takes Luck."""

    def __init__(self, db_path: str, rows: List[dict], auto: bool, lang: str, after: After):
        super().__init__(timeout=600)
        self.db_path, self.after, self.lang = db_path, after, lang
        self.select = discord.ui.Select(options=[discord.SelectOption(label=_row_label(v, auto, lang)[:100],
                                                                      value=str(v["roll_id"])) for v in rows[:25]])
        self.select.callback = self._pick  # type: ignore[assignment]
        self.add_item(self.select)

    async def _pick(self, interaction: discord.Interaction) -> None:
        if self.select.values[0] not in {option.value for option in self.select.options}:
            await replies.reply_error(interaction, InvalidState(Msg("shot_luck_closed")), self.db_path)
            return
        await open_luck(interaction, self.db_path, int(self.select.values[0]), self.after, edit=True)


async def redraw_fresh(view, message, send, interaction=None) -> None:
    async with delivery.edit_lock(view.db_path, view.post_channel_id, getattr(message, "id", None)):
        await redraw_locked(view, message, send, interaction)


async def redraw_locked(view, message, send, interaction):

    """The set's post drawn again as it now stands, with the buttons it now earns (Apply may appear with a first hit;
    a Luck or jam button goes once nothing is left for it)."""
    from apps.discord_bot.play.combat.damage_views import damage_view
    with get_conn(view.db_path) as conn:
        d = C.damage_by_id(conn, view.damage_id)
    if d is None or (message is None and not hasattr(view, "original_id")):
        return
    fresh = damage_view(view.db_path, d, view.lang)
    version = int(d.detail.get("luck_version") or 0)
    if fresh is None:
        from apps.discord_bot.play.combat.combat_views import DamageView
        fresh = DamageView(view.db_path, d.id, view.lang, keeper=False)
    if d.applied_to is not None and fresh.apply_button is not None:     # nothing left to apply
        fresh.remove_item(fresh.apply_button)
        fresh.apply_button = None
    fresh.earlier_messages = list(getattr(view, "earlier_messages", []))
    fresh.reverted = dict(view.reverted)
    fresh.drawn_version = version
    # the old buttons go only once the new ones are up: on this post, else on a new one below it
    if await fresh._redraw(message, send, interaction=interaction):
        view.stop()
        hold(fresh, fresh.message)
        return
    from apps.discord_bot.play.combat.damage_text import damage_text
    try:
        fresh.earlier_messages = []
        from apps.discord_bot.play.combat.combat_views import luck_on
        changes = announcer.Receipt(fields={"luck", "tick"})
        sent = await replies.send_parts(send, send, changes.with_text(f"{render('fx15l_set_reposted', view.lang)}\n"
                                f"{damage_text(d, view.lang, db_path=view.db_path, luck=luck_on(fresh))}"),
                                fresh if fresh.children else None, allowed_mentions=discord.AllowedMentions.none())
    except discord.HTTPException:
        log.warning("Could not post damage post %s again; its old buttons stay", d.id)
        return
    changes.claim()
    fresh.message = sent
    view.drawn_version = version            # the old post's next press refuses in words; the new post has the buttons


__all__ = ["fumble_button", "open_luck", "redraw_fresh", "repost", "resync", "set_buttons", "shown_sig",
           "side_after", "side_buttons", "recover_set_luck", "recovered_after", "set_after"]
