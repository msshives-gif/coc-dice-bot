"""Ask the Keeper to choose a talent effect before the player rolls."""
from __future__ import annotations

import asyncio
import logging
from time import monotonic, time
from typing import Optional, Sequence, Tuple
from dataclasses import asdict

import discord

from engine.discord import delivery, replies
from apps.discord_bot.posts.questions import QuestionView, fresh_recipients
from apps.discord_bot.play.rolls.check_post import roll_embed
from apps.discord_bot.play.rolls.roll_views import roll_view

from cocbot.rolls.check_run import CheckArgs, PickWithdrawn, RequestGone, run_check
from cocbot.campaigns.questions import get, revise
from cocbot.campaigns.service import CampaignService
from cocbot.characters.check_target import CheckTargetError
from engine.errors import CharacterError
from engine.storage.connection import busy, get_conn
from engine.text.i18n import label, render, utc_epoch
from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
from cocbot.ui.roll_text import difficulty_name
from cocbot.pulp.roll_talents import Choice
from engine.storage.one_tx import one_tx
from engine.storage import requests, questions
from engine.table import audience
from cocbot.ui.talent_text import part_name

log = logging.getLogger(__name__)


# --- a Keeper picks the effect of a declared part, then the roller rolls ---------------------------

class PickChanged(Exception):
    """Leave the request open and show the selection another copy saved."""


def _effect(effect: str) -> dict:
    return {c: render(f"pp_apply_{effect}", c) for c in ("en", "zh")}


async def post_request_roll(interaction, lang, content, view=None, *, gm_subject=None, **kw):
    """A recovered request is private, but its campaign roll belongs in the channel."""
    flags = getattr(getattr(interaction, "message", None), "flags", None)
    if not getattr(flags, "ephemeral", False):
        return await interaction.edit_original_response(content=content, view=view, **kw)
    sent = await replies.addressed(interaction, interaction.followup.send, (content,),
                                   dict(kw, view=view, ephemeral=False, wait=True, gm_subject=gm_subject), ())
    try:
        await interaction.edit_original_response(content=render("pp_posted", lang), view=None)
    except discord.HTTPException:
        log.warning("Could not clear the recovered talent controls")
    return sent


def request_line(data, lang):
    hero, player = data["hero"], data["display_name"]
    who = f"{hero} · {player}" if hero and hero != player else player
    choice = Choice(data["talent_key"], data["part_id"], "")
    diff = {c: difficulty_name(data["args"]["difficulty"], c) for c in ("en", "zh")}
    return render("tk_request", lang, who=who, talent=part_name(data["talent_key"], choice.part),
                  skill=data["skill"], difficulty=diff)


async def end_request(path, key, message, lang):
    """Win the same decision as Cancel or Roll before replacing a public prompt."""
    with get_conn(path) as db, one_tx(db) as tx:
        request = get(tx, key)
        if not request or not questions.finish(tx, key, "stale", None, "expired"):
            return
    if message is not None:
        try:
            async with delivery.edit_lock(None, None, message.id):
                line = request_line(request["snapshot"]["data"], lang)
                end = render("tk_expired", lang, minutes=LUCK_WINDOW_SECONDS // 60)
                await message.edit(content=line[:1999-len(end)] + "\n" + end,
                                   view=None, allowed_mentions=discord.AllowedMentions.none())
        except (discord.HTTPException, OSError):
            log.warning("Could not retire talent request %s", key, exc_info=True)


class KeeperPickView(QuestionView):
    """The public request a /check posts when a Keeper picks a declared part's effect (nothing rolled
    yet). One button per possible effect for a Keeper or assistant of the campaign (checked on each press); for the
    roller "Roll without the talent" and "Cancel" always, and "Roll with it" once a Keeper has picked. The roll is made
    through run_check with the original command's interaction id. Recovered copies share the stored selection.
    The request is pinned to the campaign and investigator it was made for (a roll press whose fresh plan
    is for another closes it, rolling nothing; "Roll with it" also needs the picker still a Keeper or assistant there).
    Presses are handled one at a time, in arrival order (the request's line, its place taken before
    anything waits); "Roll with it" carries the pick drawn on its button, and a pick changed since rolls nothing. The request ends LUCK_WINDOW_SECONDS after it was posted,
    whatever is pressed in between.
    Every press is acknowledged before it waits its turn, and answers through the original response and
    follow-ups; a roll press that fails otherwise than by a stated refusal closes the request.
    It fails closed: a roll, a cancel and a "no longer applies" close the request before any edit; a pick
    is installed only once the edit showing it has returned; any failure while redrawing closes it."""

    def __init__(self, db_path: str, *, roller: object, display_name: str, hero: str, lang: str,
                 guild_id: Optional[object], channel_id: Optional[object], request_id: object, campaign_id: int,
                 investigator_id: int, args: CheckArgs, talent_key: str, part_id: str, effects: Sequence[str],
                 skill: str, typed: str = ""):
        super().__init__(timeout=LUCK_WINDOW_SECONDS + 2)
        self.db_path, self.roller, self.display_name, self.lang = db_path, str(roller), display_name, lang
        self.guild_id, self.channel_id, self.request_id, self.campaign_id = guild_id, channel_id, request_id, campaign_id
        self.investigator_id = investigator_id
        self.args, self.talent_key, self.part_id, self.effects = args, talent_key, part_id, tuple(effects)
        self.resume = None  # opposed sides and sets have their own roll and post
        self.skill, self.typed = skill, typed
        self.who = f"{hero} · {display_name}" if hero and hero != display_name else display_name
        self.hero_name = hero               # the hero the public request names: said to anyone else who presses
        self.pick: Optional[str] = None
        self.picked_by = ""
        self.picked_by_id: Optional[object] = None
        self.closed = False
        self.posted_at = monotonic()
        self._last: Optional["asyncio.Future[None]"] = None     # the line's last place
        self.request_data = dict(roller=self.roller, display_name=display_name, hero=hero, lang=lang,
                                 guild_id=guild_id, channel_id=channel_id, request_id=request_id,
                                 campaign_id=campaign_id, investigator_id=investigator_id, args=asdict(args),
                                 talent_key=talent_key, part_id=part_id, effects=effects, skill=skill, typed=typed)
        self._draw(None)
        with get_conn(db_path) as db, one_tx(db) as tx:
            self.ask(db_path, "talent", "either", user=roller, campaign=campaign_id, channel=channel_id,
                     investigator=investigator_id, data=self.request_data, tx=tx)
            questions.handoff(tx, self.question_id)

    # --- what the message shows ---
    def _draw(self, pick: Optional[str]) -> None:
        """The buttons for a message showing the pick given (drawn before the edit that shows them; the
        pick is installed only once that edit has landed)."""
        self.clear_items()
        self.pick_buttons = {}
        for effect in self.effects:
            b = discord.ui.Button(label=label("tk_btn_pick", self.lang, 80, effect=_effect(effect)),
                                  style=discord.ButtonStyle.success if effect == pick
                                  else discord.ButtonStyle.secondary)
            b.callback = self._pick(effect)  # type: ignore[assignment]
            self.pick_buttons[effect] = b
            self.add_item(b)
        self.roll_with_button: Optional[discord.ui.Button] = None
        if pick is not None:
            self.roll_with_button = discord.ui.Button(label=label("tk_btn_roll_with", self.lang, 80),
                                                      style=discord.ButtonStyle.primary, emoji="🎲")
            # the button carries the pick drawn with it, the one on the roller's screen
            self.roll_with_button.callback = self._roll(True, pick)  # type: ignore[assignment]
            self.add_item(self.roll_with_button)
        self.roll_without_button = discord.ui.Button(label=label("tk_btn_roll_without", self.lang, 80),
                                                     style=discord.ButtonStyle.secondary)
        self.roll_without_button.callback = self._roll(False)  # type: ignore[assignment]
        self.add_item(self.roll_without_button)
        self.cancel_button = discord.ui.Button(label=label("tk_btn_cancel", self.lang, 80),
                                               style=discord.ButtonStyle.danger)
        self.cancel_button.callback = self._cancel  # type: ignore[assignment]
        self.add_item(self.cancel_button)

    def _talent(self) -> str:
        c = Choice(self.talent_key, self.part_id, "")
        return part_name(self.talent_key, c.part)

    def content(self) -> str:
        return self._text(self.pick, self.picked_by)

    def _text(self, pick: Optional[str], picked_by: str) -> str:
        lines = [request_line(self.request_data, self.lang)]
        if self.talent_key == "insane_appearance":
            lines.append(render("fx18w_looks_ask", self.lang))
        if self.args.bonus_penalty:                 # the dice the roller asked for
            lines.append(render("tk_request_bonus" if self.args.bonus_penalty > 0 else "tk_request_penalty",
                                self.lang, n=abs(self.args.bonus_penalty)))
        if self.typed:
            lines.append(render("tk_request_typed", self.lang))
        if pick is None:
            lines.append(render("tk_request_waiting", self.lang, who=self.who))
        else:
            lines.append(render("tk_request_picked", self.lang, keeper=picked_by, effect=_effect(pick),
                                who=self.who))
        return "\n".join(lines)[:2000]

    # --- presses ---
    async def post(self, interaction, text):
        await replies.send_parts(None, None, text, self, ping_it=interaction, notify=fresh_recipients(self))
        self.sent()

    def on_held(self):
        if getattr(self, "_scheduled", False):
            return
        self._scheduled = True
        with get_conn(self.db_path) as conn:
            asked = utc_epoch(get(conn, self.question_id)["asked_at"])
        delay = max(0, asked + LUCK_WINDOW_SECONDS - time())
        asyncio.get_running_loop().call_later(delay, lambda: asyncio.create_task(self.expire_request()))

    async def expire_request(self):
        before, mine = self._join()
        try:
            await self._turn(before)
            await end_request(self.db_path, self.question_id, getattr(self, "message", None), self.lang)
            self.stop()
        finally:
            self._leave(before, mine)

    def sent(self) -> None:
        """The request's message has been sent; its window is counted from now."""
        self.posted_at = monotonic()

    # the request's line, a chain of futures. A press takes its place as the first statement of its
    # callback, before anything can wait (discord.py runs each press as its own task, in arrival order, and nothing
    # between the task's start and the callback waits). The press's body runs once every earlier press has finished,
    # answers included; its place is released on every exit, and a released place lets the next press go only once
    # every press before it has finished too, so a failing press never opens the line early nor blocks it.
    def _join(self) -> Tuple[Optional["asyncio.Future[None]"], "asyncio.Future[None]"]:
        before, mine = self._last, asyncio.get_running_loop().create_future()
        self._last = mine
        return before, mine

    @staticmethod
    async def _turn(before: Optional["asyncio.Future[None]"]) -> None:
        if before is not None and not before.done():
            await asyncio.wait((before,))                   # never cancels the press before it

    @staticmethod
    def _leave(before: Optional["asyncio.Future[None]"], mine: "asyncio.Future[None]") -> None:
        def done(_=None) -> None:
            if not mine.done():
                mine.set_result(None)
        if before is None or before.done():
            done()
        else:
            before.add_done_callback(done)

    def _ended_code(self) -> Optional[Tuple[str, dict]]:
        """Closed (rolled, cancelled or no longer applying), or past its window counted from the posting."""
        if self.closed:
            return "tk_closed", {}
        if monotonic() - self.posted_at >= LUCK_WINDOW_SECONDS:
            return "tk_expired", {"minutes": LUCK_WINDOW_SECONDS // 60}
        return None

    async def _refuse(self, interaction: discord.Interaction, code: str, **params) -> None:
        lang = replies.language(self.db_path, interaction)
        await replies.private(interaction, f"⚠️ {render(code, lang, **params)}")

    def _close(self) -> None:
        self.closed = True
        self.stop()

    async def _gone(self, interaction: discord.Interaction, code: str, lang: str) -> None:
        """The request no longer applies. It is closed first, then the message
        says so; an edit that fails leaves it closed all the same."""
        self._close()
        await interaction.edit_original_response(
            content=render("tk_gone", self.lang, who=self.who, talent=self._talent(), skill=self.skill),
            embed=None, view=None)
        await replies.private(interaction, f"⚠️ {render(code, lang)}")

    async def _redraw(self, interaction: discord.Interaction, pick: Optional[str], picked_by: str,
                      picked_by_id: Optional[object], lang: str, *, save=True) -> bool:
        """Every redraw of the request (a pick, a withdrawn pick). The pick is installed only
        once the edit showing it has returned; any failure from drawing the buttons to that edit, whatever was
        raised and whether or not Discord applied it, closes the request, rolling nothing, and the presser is told
        when that still works. Returns whether the redraw landed."""
        try:
            flags = getattr(getattr(interaction, "message", None), "flags", None)
            private = getattr(flags, "ephemeral", False)
            same = None
            if save:
                with get_conn(self.db_path) as db, one_tx(db) as conn:
                    saved = get(conn, self.question_id)
                    if private and pick and saved and saved["status"] == "open":
                        previous = saved["snapshot"]["data"].get("selection")
                        if previous and previous[0] == pick:
                            same = previous
                    if same is None:
                        revise(conn, self.question_id, selection=[pick, picked_by, picked_by_id])
            self._draw(pick)
            self.tag()
            if same is not None:
                # Another private copy already chose this: show it here as saved, post nothing again. This copy
                # failing to update leaves the request as it is (the press then gets replies.settle's note).
                try:
                    await interaction.edit_original_response(content=self._text(pick, same[1]), embed=None, view=self)
                except discord.HTTPException:
                    log.warning("Keeper request: could not show the saved pick on another copy", exc_info=True)
                self.pick, self.picked_by, self.picked_by_id = same
                return True
            if save and pick and private:
                line = render("tk_request_picked", self.lang, keeper=picked_by, effect=_effect(pick), who=self.who)
                await post_request_roll(interaction, lang, line, self, allowed_mentions=discord.AllowedMentions.none())
            else:
                await interaction.edit_original_response(content=self._text(pick, picked_by), embed=None, view=self)
        except BaseException as e:
            self._close()
            if not isinstance(e, Exception):
                raise                                                   # cancelled: nothing more can be said
            log.exception("Keeper request: the request could not be updated")
            await self._failed(interaction, lang, "tk_redraw_failed")
            return False
        self.pick, self.picked_by, self.picked_by_id = pick, picked_by, picked_by_id
        return True

    async def _failed(self, interaction: discord.Interaction, lang: str, code: str = "tk_failed") -> None:
        """A press that failed in a way not foreseen has closed the request; the presser is told (a roll
        press: that the roll may have been recorded; a redraw: that the request is closed and nothing
        was rolled), by the one way left once the press was acknowledged, when that still works."""
        try:
            await replies.private(interaction, f"⚠️ {render(code, lang)}")
        except Exception:
            log.exception("Keeper request: could not tell the presser that the press failed")

    def _pick(self, effect: str):
        async def cb(interaction: discord.Interaction) -> None:
            before, mine = self._join()                                 # its place, before anything waits
            try:
                # acknowledged at once (an update of the message, deferred), whatever is ahead in the
                # line; what it shows is then an edit of the message, or a follow-up only the presser sees. An
                # acknowledgement that failed ends the press here: nothing changed.
                await interaction.response.defer()
                await self._turn(before)
                ended = self._ended_code()
                if ended:
                    await self._refuse(interaction, ended[0], **ended[1])
                    return
                lang = replies.language(self.db_path, interaction)
                if audience.refusal(None, audience.ANYONE, audience.About(channel=self.channel_id), interaction.user.id,
                                    channel=interaction.channel_id):
                    await replies.refuse(interaction, audience.WRONG_CHANNEL, self.db_path)
                    return
                try:
                    with get_conn(self.db_path) as conn:
                        svc = CampaignService(conn)
                        svc.require_keeper(interaction.user.id, self.campaign_id)   # on each press
                        here = svc.campaign_for_channel(self.channel_id)
                except CharacterError:
                    await self._refuse(interaction, "tk_not_keeper")
                    return
                if here is None or here.id != self.campaign_id:         # closed as a roll press closes it
                    await self._gone(interaction, "tk_gone_campaign", lang)
                    return
                await self._redraw(interaction, effect, interaction.user.display_name, interaction.user.id, lang)
            finally:
                self._leave(before, mine)
        return cb

    def _roll(self, with_talent: bool, shown: Optional[str] = None):
        async def cb(interaction: discord.Interaction) -> None:
            before, mine = self._join()                                 # its place, before anything waits
            try:
                await interaction.response.defer()                      # as for a pick
                await self._turn(before)
                await self._roll_body(interaction, with_talent, shown)
            finally:
                self._leave(before, mine)
        return cb

    async def _roll_body(self, interaction: discord.Interaction, with_talent: bool, shown: Optional[str]) -> None:
        """One failure boundary from the first read to the last answer. A stated refusal
        leaves the request open with nothing written (a failure while giving it, too); any other failure closes the
        request, since a roll may be stored, and the roller is pointed to /rolls."""
        lang, stated = self.lang, False
        try:
            if why := audience.refusal(self.db_path, audience.ACTOR, audience.About(actor=self.roller), interaction.user.id):
                stated = True
                hidden = replies.on_private_control(interaction)
                await replies.refuse(interaction, why, self.db_path, audience=audience.ACTOR,
                                     name=None if hidden else self.hero_name, hidden=hidden)
                return
            ended = self._ended_code()
            if ended:
                stated = True
                await self._refuse(interaction, ended[0], **ended[1])
                return
            declare = f"{self.talent_key}:{self.part_id}:{shown}" if with_talent else ""
            lang = replies.language(self.db_path, interaction)
            try:
                with self.answering(interaction, declare or "without") as tx:
                    snapshot = get(tx, self.question_id)["snapshot"]
                    if req := requests.current.get():
                        req.option_parent = snapshot.get("parent")
                    if with_talent:
                        selection = snapshot["data"].get("selection", [None, "", None])
                        if selection != [shown, self.picked_by, self.picked_by_id] or shown != self.pick:
                            raise PickChanged()
                    if self.resume is not None:
                        post = self.resume(self, interaction, declare)
                    else:
                        _, out = run_check(self.db_path, interaction.user.id, self.guild_id, self.channel_id, self.args,
                                           self.lang, self.request_id, declare=declare, keeper_picked=with_talent,
                                           pin=(self.campaign_id, self.investigator_id),
                                           picker=selection[2] if with_talent else None, tx=tx)
                if self.resume is not None:
                    self._close()
                    await post
                    return
            except PickChanged:
                stated = True
                if await self._redraw(interaction, *selection, lang, save=False):
                    await self._refuse(interaction, "tk_pick_changed")
                return
            except RequestGone as e:                                    # closed, nothing rolled
                stated = True
                await self._gone(interaction, e.code, lang)
                return
            except PickWithdrawn:                                       # back to waiting for a Keeper
                stated = True
                if await self._redraw(interaction, None, "", None, lang):
                    await replies.private(interaction, f"⚠️ {render('tk_pick_withdrawn', lang)}")
                return
            except CheckTargetError as e:
                stated = True
                await replies.private(interaction, f"❌ {e}")
                return
            except CharacterError as e:
                stated = True
                await replies.reply_error(interaction, e, self.db_path)                # the request stays open
                return
            self._close()                                               # rolled: nothing else lands on it
            roll = out.roll
            if roll is None:                                            # cannot happen: the pick is in the value
                raise RuntimeError("the roll press stored no roll")
            async def publish():
                embed = roll_embed(self.db_path, roll, self.display_name, self.lang)
                view = roll_view(self.db_path, roll, self.display_name, self.lang)
                from apps.discord_bot.play.rolls.roll_actions import sent_roll
                sent = await post_request_roll(interaction, self.lang, None, embed=embed, view=view, gm_subject=roll)
                await sent_roll(interaction, self.db_path, roll, view, sent)
                from apps.discord_bot.play.rolls.after_roll import after_read
                # Follow up if the bot judged this roll.
                await after_read(self.db_path, interaction, roll, self.lang)
                try:                                                        # a list weapon
                    from apps.discord_bot.play.combat.weapon_pick_views import offer_add
                    await offer_add(self.db_path, interaction, roll.id - 1, lang)
                except Exception:                                           # noqa: BLE001 - the roll is posted
                    log.warning("Keeper request: the add-to-sheet question failed", exc_info=True)
            await replies.committed(interaction, publish(), number=roll.id, path=self.db_path)
        except Exception as exc:
            if busy(exc):
                raise
            if stated:
                raise                                                   # open as it stands, nothing written
            # not a stated refusal: a roll may already be stored, so the request closes and stays closed: no later
            # press on it rolls or cancels
            log.exception("Keeper request: the roll press failed")
            self._close()
            await self._failed(interaction, lang)

    async def _cancel(self, interaction: discord.Interaction) -> None:
        before, mine = self._join()                                     # its place, before anything waits
        try:
            await interaction.response.defer()                          # as for a pick
            await self._turn(before)
            if why := audience.refusal(self.db_path, audience.ACTOR, audience.About(actor=self.roller), interaction.user.id):
                hidden = replies.on_private_control(interaction)
                await replies.refuse(interaction, why, self.db_path, audience=audience.ACTOR,
                                     name=None if hidden else self.hero_name, hidden=hidden)
                return
            ended = self._ended_code()
            if ended:
                await self._refuse(interaction, ended[0], **ended[1])
                return
            try:
                with self.answering(interaction, "cancel", withdrawn=True):
                    pass
            except CharacterError as exc:
                await replies.reply_error(interaction, exc, self.db_path)
                return
            self._close()
            await interaction.edit_original_response(
                content=render("tk_cancelled", self.lang, who=self.who, talent=self._talent(), skill=self.skill),
                embed=None, view=None)
        finally:
            self._leave(before, mine)


def keeper_request(db_path: str, plan, ask, args: CheckArgs, *, roller: object, display_name: str, lang: str,
                   guild_id: Optional[object], channel_id: Optional[object], request_id: object
                   ) -> Tuple[str, KeeperPickView]:
    """The request message (its text and view) for a /check whose declared part's effect a Keeper
    picks. The caller posts it publicly. It is pinned to the plan's
    campaign and investigator."""
    inv = plan.target.investigator
    view = KeeperPickView(db_path, roller=roller, display_name=display_name, hero=inv.name, lang=lang,
                          guild_id=guild_id, channel_id=channel_id, request_id=request_id,
                          campaign_id=plan.campaign.id, investigator_id=inv.id, args=args, talent_key=ask.talent_key,
                          part_id=ask.part_id, effects=ask.effects, skill=ask.subject or plan.target.label, typed=ask.typed)
    return view.content(), view
