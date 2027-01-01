"""Shooting set controls and the shared combat fumble or jam handoff."""
from __future__ import annotations

import logging
from functools import partial
from typing import Awaitable, Callable, List, Optional

from engine.discord.post_views import drop_buttons, hold
from apps.discord_bot.play.rolls.roll_actions import remove_spent
from apps.discord_bot.posts.panels import ctx_for
from engine.discord import announcer, sheet_receipts, delivery, replies
import discord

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
    from apps.discord_bot.play.rolls.luck_offers import LuckMenu
    from apps.discord_bot.play.rolls.offer_posts import choices
    from cocbot.rolls.offers import PRICES
    from engine.text import limits
    with get_conn(db_path) as conn:
        prices = [o for k, o in choices(conn, status.roll, detail=True).items() if k in PRICES]
    if not prices:
        return await replies.refuse(interaction, "gone", db_path)
    view = LuckMenu(db_path, status, interaction.user.display_name, lang, prices, ())
    view.after = after
    embed = discord.Embed(description=limits.fit(luck_prompt(status, lang, name), limits.DESCRIPTION), color=discord.Color.green())
    if edit and replies.on_private_control(interaction):
        async with delivery.card_edit(interaction, db_path, status.roll.channel_id) as update:
            await update(content=None, embed=embed, view=view)
    else:
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)


def _eligible(conn, roll) -> bool:
    return roll is not None and roll.investigator_id is not None and RollService(conn)._status(roll).eligible


def fumble_button(view: discord.ui.View, db_path: str, roll, text: str, lang: str, then, *, source=None) -> None:
    """The Pulp 10 Luck on a fumble or a jam (Pulp Cthulhu p. 61) for this roll, its roller's only: the usual private
    confirmation of /pulp shrug_fumble, keyed to the roll (charged once); ``then(interaction, button, message)``
    redraws the post once paid."""
    from apps.discord_bot.play.combat.fumbles import fumble_state
    with get_conn(db_path) as conn:
        state = fumble_state(conn, roll, text, lang)
    b = discord.ui.Button(**state, emoji="🍀", style=discord.ButtonStyle.primary)
    roll_id = roll.id
    b.custom_id = f"roll:{roll_id}:{b.custom_id}"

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
            if r and r.opposed_of:
                from apps.discord_bot.play.rolls.comparisons import current_control
                if not current_control(conn, RollService(conn)._get(r.opposed_of), source or message):
                    return Msg("opposed_closed")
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


# --- several shots and automatic fire --------------------------------------------------------------------------------

def set_buttons(db_path: str, d, lang: str, *, only_fumble=None):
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
        if luck and only_fumble is None:
            _add_set_luck(view, d.roll_id, lang)
        for roll, text in fumbles:
            if only_fumble is not None and roll.id != only_fumble:
                continue
            fumble_button(view, db_path, roll, text, lang,
                          lambda it, button, message: redraw_fresh(
                              view, view.public_message(it) if only_fumble is not None else message,
                              it.followup.send, it, recovered=(button, message) if only_fumble is not None else None))
    return add


def _add_set_luck(view, roll, lang):
    b = discord.ui.Button(label=label("b15l_btn_set_luck", lang, 80), emoji="🍀",
                          style=discord.ButtonStyle.secondary, custom_id=f"set.luck:{roll}")
    b.callback = partial(_press_set_luck, view)
    view.add_item(b)
    view.set_luck_button = b


def recover_set_luck(conn, db_path, user, channel, lang, roll_id, message=None, *, fumble=False):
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
    if not fumble and not any(_eligible(conn, svc._get(v["roll_id"])) for v in d.detail["volleys"] if v.get("roll_id")):
        return None
    view = DamageView(db_path, d.id, lang, keeper=False)
    view.drawn_version = int(d.detail.get("luck_version") or 0)
    view.original_id = damage_message_id(conn, d.id, channel)
    if message and not getattr(getattr(message, "flags", None), "ephemeral", False):
        if not view.original_id or str(message.id) == str(view.original_id):
            view.original_post = message
            view.original_id = message.id
    if fumble:
        if add := set_buttons(db_path, d, lang, only_fumble=roll_id):
            add(view)
        return view if view.children else None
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


async def redraw_fresh(view, message, send, interaction=None, *, recovered=None) -> None:
    if recovered:
        button, private = recovered
        await remove_spent(view, view.db_path, view.damage_id, interaction, button, private)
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
        changes = sheet_receipts.Receipt(fields={"luck", "tick"})
        sent = await replies.send_parts(send, send, changes.with_text(f"{render('fx15l_set_reposted', view.lang)}\n"
                                f"{damage_text(d, view.lang, db_path=view.db_path, luck=luck_on(fresh))}"),
                                fresh if fresh.children else None, allowed_mentions=discord.AllowedMentions.none())
    except discord.HTTPException:
        log.warning("Could not post damage post %s again; its old buttons stay", d.id)
        return
    changes.claim()
    fresh.message = sent
    view.drawn_version = version            # the old post's next press refuses in words; the new post has the buttons


__all__ = ["fumble_button", "open_luck", "redraw_fresh", "set_buttons", "recover_set_luck", "set_after"]
