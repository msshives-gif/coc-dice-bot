"""Batch 15 R: `/keeper party`, the party readout and its roll prompts (docs/CAMPAIGNS.md "The party readout").

The readout (cocbot.campaigns.party) is private to the Keeper. From it the Keeper prompts one name, several or everyone
(or the lowest Luck for a group Luck roll, Keeper Rulebook p. 90): ONE public post in the campaign's channel names and
pings them, with a Roll button. A prompted player's press runs /check itself (the registered command's own callback,
with the prompt's subject, difficulty and dice), so the roll is the player's ordinary /check with all it carries.
Batch 15 J-4: a Keeper's press makes the roll of a prompted player who has not rolled (several: the Keeper picks
which, privately), in the open, as the investigator's own roll (pulp_next.keeper_con_roll, the route of a
Keeper-pressed CON roll: the post names the Keeper; Luck and Push stay the player's); it counts as that player's roll. A
Sanity loss set on the prompt is entered for each such roll by the Sanity loss form's own writer
(apps.discord_bot.sanity_loss_views.SanityLossModal.enter) with the prompting Keeper as its actor. "Roll it hidden" is the
Keeper's concealed check (apps.discord_bot.keeper_check.check_command). Nothing here keeps state beyond the views: a
prompt lives as long as its buttons (the roll's own 30 minutes; the bot's reading), and a restart ends it.
"""
from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Dict, List, Optional, Tuple

import discord

from apps.discord_bot.views import PANEL_TIMEOUT, Ctx, OwnedView, reply_error
from cocbot.campaigns.party import Readout, Row, readout
from cocbot.campaigns.service import KEEPER_ROLES, CampaignService
from cocbot.characters.check_target import CheckTargetError
from cocbot.characters.service import CharacterError, InvalidState
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label, localize, render
from cocbot.mechanics.dice import MAX_BONUS_PENALTY_DICE
from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
from cocbot.ui.keeper_text import mention

log = logging.getLogger(__name__)

SELECT_MAX = 25                 # Discord: options in one select menu
TEXT_MAX = 2000
DIFFICULTIES = ("regular", "hard", "extreme")


def _lang(db_path: str, interaction) -> str:
    from cocbot.preferences import get_language
    with get_conn(db_path) as conn:
        return get_language(conn, interaction.user.id, getattr(interaction, "locale", None))


async def _private(interaction, text: str) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(text[:TEXT_MAX], ephemeral=True)
    else:
        await interaction.response.send_message(text[:TEXT_MAX], ephemeral=True)


def _read(db_path: str, interaction, what: str) -> Readout:
    """The readout for this channel's campaign: a Keeper or assistant of it, in its channel (refusals raise)."""
    from apps.discord_bot.campaign_cog import resolve_campaign
    channel = getattr(interaction, "channel_id", None)
    with get_conn(db_path) as conn:
        svc = CampaignService(conn)
        camp = resolve_campaign(svc, interaction.user.id, channel, None, KEEPER_ROLES)
        here = svc.campaign_for_channel(channel)
        if here is None or here.id != camp.id:
            raise InvalidState(Msg("b15r_not_here", campaign=camp.name))
        return readout(conn, interaction.user.id, camp.id, what, getattr(interaction, "guild_id", None))


def _names(rows, lang: str, marks: bool = False) -> str:
    out = []
    for r in rows:
        shown = f"**{r.name}**"
        if marks and r.marks:
            shown += f" ({r.marks_text(lang)})"
        out.append(shown)
    return ", ".join(out)


def readout_text(ro: Readout, lang: str) -> str:
    """The private readout: one line per participant, high to low, with the marks beside the name."""
    lowest = ro.lowest()
    head = render("b15r_head", lang, what=ro.label, campaign=ro.campaign_name)
    lines = []
    for r in ro.rows:
        value = "—" if r.value is None else str(r.value)
        line = f"`{value:>3}` **{r.name}** <@{r.user_id}>"
        if r.marks:
            line += f" · {r.marks_text(lang)}"
        if r.value is None:
            line += f" · {render('b15r_tag_cannot', lang)}"
        elif r.down:
            line += f" · ⛔ {render('b15r_tag_left_out', lang)}"
        if lowest is not None and r.investigator_id == lowest.investigator_id:
            line += f" · 🍀 {render('b15r_tag_lowest', lang)}"
        lines.append(line)
    help_lines = [render("b15r_help", lang)]
    if ro.sanity:
        help_lines.append(render("b15r_help_san", lang))
    if ro.no_dice:
        help_lines.append(render("b15r_help_no_dice", lang))
    if len(ro.rows) > SELECT_MAX:
        help_lines.append(render("b15r_more", lang, shown=SELECT_MAX, n=len(ro.rows) - SELECT_MAX))
    tail = "\n".join(help_lines)
    body, kept = [head], 0
    for line in lines:                       # the list is cut, never the help: what was left out is said
        if len("\n".join(body + [line])) + len(tail) + 80 > TEXT_MAX:
            break
        body.append(line)
        kept += 1
    if kept < len(lines):
        body.append(render("b15r_cut", lang, n=len(lines) - kept))
    return "\n".join(body + [tail])[:TEXT_MAX]


def _dice_code(bp: int) -> str:
    code = "b15r_bp_none" if bp == 0 else "b15r_bonus" if bp > 0 else "b15r_penalty"
    return code + "1" if abs(bp) == 1 else code


def _how(lang: str, difficulty: str, bp: int) -> str:
    parts = []
    if difficulty != "regular":
        parts.append(render(f"diff_{difficulty}", lang))
    if bp:
        parts.append(render(_dice_code(bp), lang, n=abs(bp)))
    return f" ({', '.join(parts)})" if parts else ""


async def party_command(bot, db_path: str, interaction: discord.Interaction, what: str) -> None:
    """`/keeper party what:`: the readout, private to the Keeper, with its controls."""
    lang = _lang(db_path, interaction)
    ctx = Ctx(db_path, interaction.user.id, getattr(interaction, "guild_id", None), lang,
              getattr(interaction, "channel_id", None))
    try:
        ro = _read(db_path, interaction, what)
    except CheckTargetError as e:
        await _private(interaction, f"❌ {localize(e.args[0] if e.args else e, lang)}")
        return
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    view = ReadoutView(bot, ctx, ro)
    await interaction.response.send_message(readout_text(ro, lang), view=view, ephemeral=True,
                                            allowed_mentions=discord.AllowedMentions.none())


class _Typed:
    """The loss set on a prompt, read by the Sanity loss form's writer as its typed box."""

    def __init__(self, value):
        self.value = value


class LossModal(discord.ui.Modal):
    """The loss for a Sanity prompt, set once (the notation the Sanity loss form takes: `0/1D6`)."""

    def __init__(self, panel: "ReadoutView"):
        from cocbot.campaigns.sanity_loss import MAX_LOSS_TEXT
        super().__init__(title=label("b15r_loss_title", panel.ctx.lang, 45))
        self.panel = panel
        self.loss = discord.ui.TextInput(label=label("rs3_field", panel.ctx.lang, 45), placeholder="0/1D6",
                                         max_length=MAX_LOSS_TEXT, default=panel.loss or None)
        self.add_item(self.loss)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        from cocbot.campaigns.sanity_loss import parse_loss
        lang = self.panel.ctx.lang
        try:
            parse_loss(self.loss.value)
        except CharacterError as e:
            await reply_error(interaction, e, self.panel.ctx)
            return
        self.panel.loss = " ".join(str(self.loss.value).split())
        await _private(interaction, render("b15r_loss_set", lang, loss=self.panel.loss))


class ReadoutView(OwnedView):
    """The Keeper's controls under the readout: the names (the first 25), the difficulty and the dice (not for Luck
    or Sanity), and the buttons. Each button reads the readout again first: what it acts on is the present state."""

    def __init__(self, bot, ctx: Ctx, ro: Readout):
        super().__init__(ctx, timeout=PANEL_TIMEOUT)
        self.bot, self.ro = bot, ro
        self.picked: List[int] = []
        self.difficulty, self.bp, self.loss = "regular", 0, None
        lang = ctx.lang
        rows = ro.rows[:SELECT_MAX]
        self.pick = discord.ui.Select(placeholder=label("b15r_pick_ph", lang, 150), min_values=1,
                                      max_values=max(1, len(rows)), row=0, options=[
            discord.SelectOption(label=f"{r.name} {'—' if r.value is None else r.value}"[:100],
                                 value=str(r.investigator_id),
                                 description=(r.marks_text(lang)[:100] or None)) for r in rows])
        self.pick.callback = self._picked  # type: ignore[assignment]
        self.add_item(self.pick)
        if not ro.no_dice:
            self.diff_select = discord.ui.Select(placeholder=label("b15r_diff_ph", lang, 150), row=1, options=[
                discord.SelectOption(label=label(f"diff_{d}", lang, 100), value=d) for d in DIFFICULTIES])
            self.diff_select.callback = self._diff  # type: ignore[assignment]
            self.add_item(self.diff_select)
            span = range(-MAX_BONUS_PENALTY_DICE, MAX_BONUS_PENALTY_DICE + 1)
            self.bp_select = discord.ui.Select(placeholder=label("b15r_bp_ph", lang, 150), row=2, options=[
                discord.SelectOption(label=label(_dice_code(n), lang, 100, n=abs(n)), value=str(n)) for n in span])
            self.bp_select.callback = self._bp  # type: ignore[assignment]
            self.add_item(self.bp_select)
        self.picked_button = self._button("b15r_btn_picked", self._prompt_picked, discord.ButtonStyle.primary, "📣")
        self.all_button = self._button("b15r_btn_all", self._prompt_all, discord.ButtonStyle.primary, "📢")
        self.hidden_button = self._button("b15r_btn_hidden", self._hidden, discord.ButtonStyle.secondary, "🕵️")
        self.group_button = self.loss_button = None
        if ro.luck:
            self.group_button = self._button("b15r_btn_group", self._group, discord.ButtonStyle.success, "🍀")
        if ro.sanity:
            self.loss_button = self._button("b15r_btn_loss", self._set_loss, discord.ButtonStyle.secondary, "🧠")

    def _button(self, code: str, callback, style, emoji: str) -> discord.ui.Button:
        b = discord.ui.Button(label=label(code, self.ctx.lang, 80), style=style, emoji=emoji, row=3)
        b.callback = callback  # type: ignore[assignment]
        self.add_item(b)
        return b

    # --- the settings ---
    async def _picked(self, interaction: discord.Interaction) -> None:
        self.picked = [int(v) for v in self.pick.values]
        await interaction.response.defer()

    async def _diff(self, interaction: discord.Interaction) -> None:
        value = self.diff_select.values[0] if self.diff_select.values else "regular"
        self.difficulty = value if value in DIFFICULTIES else "regular"
        await interaction.response.defer()

    async def _bp(self, interaction: discord.Interaction) -> None:
        try:
            self.bp = max(-MAX_BONUS_PENALTY_DICE, min(MAX_BONUS_PENALTY_DICE, int(self.bp_select.values[0])))
        except (IndexError, ValueError):
            self.bp = 0
        await interaction.response.defer()

    async def _set_loss(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(LossModal(self))

    # --- the actions ---
    async def _fresh(self, interaction) -> Optional[Readout]:
        """The readout read again (marks, values, the Keeper's role as they are now); None: refused, said."""
        try:
            self.ro = _read(self.ctx.db_path, interaction, self.ro.what)
        except CheckTargetError as e:
            await _private(interaction, f"❌ {localize(e.args[0] if e.args else e, self.ctx.lang)}")
            return None
        except CharacterError as e:
            await reply_error(interaction, e, self.ctx)
            return None
        return self.ro

    def _chosen(self, ro: Readout) -> List[Row]:
        ids = set(self.picked)
        return [r for r in ro.rows if r.investigator_id in ids]

    async def _prompt_picked(self, interaction: discord.Interaction) -> None:
        lang = self.ctx.lang
        if not self.picked:
            await _private(interaction, f"⚠️ {render('b15r_pick_first', lang)}")
            return
        ro = await self._fresh(interaction)
        if ro is None:
            return
        rows = self._chosen(ro)
        cannot = [r for r in rows if r.value is None]
        rows = [r for r in rows if r.value is not None]
        if not rows:
            await _private(interaction, f"⚠️ {render('b15r_none_able', lang, people=_names(cannot, lang) or '—')}")
            return
        down = [r for r in rows if r.down]
        if not down:
            await self._post(interaction, ro, rows, [], cannot)
            return
        from apps.discord_bot.keeper_views import ConfirmView

        async def confirm(it: discord.Interaction) -> None:
            again = await self._fresh(it)
            if again is None:
                return
            chosen = [r for r in self._chosen(again) if r.investigator_id in {x.investigator_id for x in rows}
                      and r.value is not None]
            if not chosen:
                await _private(it, f"⚠️ {render('b15r_none_able', lang, people='—')}")
                return
            await self._post(it, again, chosen, [], cannot, confirmed=True)

        async def cancel(it: discord.Interaction) -> None:
            await it.response.edit_message(content=render("b15r_cancelled", lang), view=None)

        await interaction.response.send_message(
            render("b15r_confirm_down", lang, people=_names(down, lang, marks=True))[:TEXT_MAX],
            view=ConfirmView(self.ctx, confirm, cancel), ephemeral=True)

    async def _prompt_all(self, interaction: discord.Interaction) -> None:
        ro = await self._fresh(interaction)
        if ro is None:
            return
        able = [r for r in ro.rows if r.value is not None and not r.down]
        down = [r for r in ro.rows if r.value is not None and r.down]
        cannot = [r for r in ro.rows if r.value is None]
        if not able:
            await _private(interaction, f"⚠️ {render('b15r_none_able', self.ctx.lang, people=_names(down + cannot, self.ctx.lang, marks=True) or '—')}")
            return
        await self._post(interaction, ro, able, down, cannot)

    async def _group(self, interaction: discord.Interaction) -> None:
        ro = await self._fresh(interaction)
        if ro is None:
            return
        lowest = ro.lowest()
        if lowest is None:
            down = [r for r in ro.rows if r.down]
            await _private(interaction, f"⚠️ {render('b15r_none_able', self.ctx.lang, people=_names(down, self.ctx.lang, marks=True) or '—')}")
            return
        await self._post(interaction, ro, [lowest], [r for r in ro.rows if r.down], [], group=True)

    async def _hidden(self, interaction: discord.Interaction) -> None:
        """R-3: the concealed check (`/keeper check`) for one picked participant, with the prompt's options."""
        from apps.discord_bot.keeper_check import check_command
        if len(self.picked) != 1:
            await _private(interaction, f"⚠️ {render('b15r_hidden_one', self.ctx.lang)}")
            return
        bp = 0 if self.ro.no_dice else self.bp
        await check_command(self.ctx.db_path, interaction, str(self.picked[0]), self.ro.what,
                            "regular" if self.ro.no_dice else self.difficulty, max(bp, 0), max(-bp, 0),
                            str(self.ro.campaign_id))

    async def _post(self, interaction, ro: Readout, rows: List[Row], down: List[Row], cannot: List[Row],
                    group: bool = False, confirmed: bool = False) -> None:
        """The one public post in the campaign's channel, naming and pinging the prompted players. confirmed: the
        press is the private question's Confirm, which closes the question and posts as a follow-up."""
        difficulty = "regular" if ro.no_dice else self.difficulty
        bp = 0 if ro.no_dice else self.bp
        loss = self.loss if ro.sanity else None
        view = PromptView(self.bot, self.ctx.db_path, ro, interaction.user.id, rows, difficulty, bp, loss, group,
                          down, cannot, self.ctx.lang)
        from apps.discord_bot.pulp_next import hold
        users = [discord.Object(id=int(r.user_id)) for r in rows]
        mentions = discord.AllowedMentions(users=users, everyone=False, roles=False)
        if confirmed:
            await interaction.response.edit_message(content=render("b15r_posted", self.ctx.lang), view=None)
            sent = await interaction.followup.send(view.text(), view=view, allowed_mentions=mentions, wait=True)
        else:
            sent = await interaction.response.send_message(view.text(), view=view, allowed_mentions=mentions)
        hold(view, sent)


class PromptView(discord.ui.View):
    """The public roll prompt: Roll, once per prompted player, runs that player's own /check."""

    def __init__(self, bot, db_path: str, ro: Readout, keeper_id: object, rows: List[Row], difficulty: str, bp: int,
                 loss: Optional[str], group: bool, down: List[Row], cannot: List[Row], lang: str):
        super().__init__(timeout=LUCK_WINDOW_SECONDS)
        self.bot, self.db_path, self.ro, self.keeper_id = bot, db_path, ro, keeper_id
        self.difficulty, self.bp, self.loss, self.group, self.lang = difficulty, bp, loss, group, lang
        self.prompted: Dict[str, Row] = {r.user_id: r for r in rows}
        self.down, self.cannot = down, cannot
        self.rolled: Dict[str, Optional[int]] = {}      # user id -> the roll (None: being rolled now)
        self.message = None
        self._channel = None
        self.roll_button = discord.ui.Button(label=label("b15r_btn_roll", lang, 80), emoji="🎲",
                                             style=discord.ButtonStyle.primary)
        self.roll_button.callback = self._roll  # type: ignore[assignment]
        self.add_item(self.roll_button)

    async def on_timeout(self) -> None:
        from apps.discord_bot.pulp_next import drop_buttons
        await drop_buttons(self)

    def text(self) -> str:
        lang, ro = self.lang, self.ro
        who = ", ".join(f"<@{r.user_id}> (**{r.name}**)" for r in self.prompted.values())
        if self.group:
            lines = [render("b15r_prompt_group", lang, keeper=mention(self.keeper_id), who=who)]
        else:
            lines = [render("b15r_prompt", lang, keeper=mention(self.keeper_id), what=ro.label,
                            how=_how(lang, self.difficulty, self.bp), who=who)]
        if self.loss:
            lines.append(render("b15r_prompt_loss", lang, loss=self.loss))
        if self.down:
            lines.append(render("b15r_left_out", lang, people=_names(self.down, lang, marks=True)))
        if self.cannot:
            lines.append(render("b15r_not_prompted_cannot", lang, people=_names(self.cannot, lang)))
        done = [f"**{self.prompted[u].name}** (#{r})" for u, r in self.rolled.items() if r is not None]
        waiting = [f"**{row.name}**" for u, row in self.prompted.items() if self.rolled.get(u) is None]
        if done:
            lines.append(render("b15r_rolled", lang, list=", ".join(done)))
        if waiting and done:
            lines.append(render("b15r_waiting", lang, list=", ".join(waiting)))
        if not waiting:
            lines.append(render("b15r_all_rolled", lang))
        return "\n".join(lines)[:TEXT_MAX]

    def _refusal(self, uid: str) -> Optional[str]:
        """Why this press rolls nothing (in the presser's language), or None."""
        lang = self.lang
        with get_conn(self.db_path) as conn:
            from cocbot.preferences import get_language
            lang = get_language(conn, uid, None)
            svc = CampaignService(conn)
            if uid not in self.prompted:
                return render("b15r_not_prompted", lang, people=_names(self.prompted.values(), lang))
            if uid in self.rolled:
                r = self.rolled[uid]
                return render("b15r_rolling", lang) if r is None else render("b15r_already", lang, roll=r)
            row = self.prompted[uid]
            here = svc.campaign_for_channel(self._channel)
            ctx = svc.context(uid, self._channel) if here is not None and here.id == self.ro.campaign_id else None
            if ctx is None or ctx.participant.investigator_id != row.investigator_id:
                return render("b15r_not_playing", lang, name=row.name)
        return None

    def _is_keeper(self, uid: str) -> bool:
        with get_conn(self.db_path) as conn:
            return CampaignService(conn).role_of(self.ro.campaign_id, uid) in KEEPER_ROLES

    async def _roll(self, interaction: discord.Interaction) -> None:
        uid = str(interaction.user.id)
        self._channel = getattr(interaction, "channel_id", None)
        if uid not in self.prompted and self._is_keeper(uid):      # batch 15 J-4: the roll of a player not here
            await self._keeper_press(interaction)
            return
        why = self._refusal(uid)
        if why is not None:
            await _private(interaction, f"⚠️ {why}")
            return
        self.rolled[uid] = None                         # a second press while this one runs is refused
        row = self.prompted[uid]
        with get_conn(self.db_path) as conn:
            before = conn.execute("SELECT COALESCE(MAX(roll_id), 0) FROM rolls").fetchone()[0]
        from discord import app_commands
        check = self.bot.tree.get_command("check")
        difficulty = app_commands.Choice(name=self.difficulty.title(), value=self.difficulty)
        try:
            await check.callback(interaction, self.ro.what, self.bp, difficulty)
        finally:
            with get_conn(self.db_path) as conn:
                found = conn.execute(
                    "SELECT roll_id FROM rolls WHERE roll_id>? AND user_id=? AND campaign_id=? AND investigator_id=? "
                    "ORDER BY roll_id LIMIT 1", (int(before), uid, int(self.ro.campaign_id),
                                                 int(row.investigator_id))).fetchone()
            if found is None:
                del self.rolled[uid]                    # /check refused it and said why: the player may press again
            else:
                self.rolled[uid] = int(found[0])
        if found is None:
            return
        await self._redraw(interaction)
        if self.loss:
            await self._enter_loss(interaction, int(found[0]), row)

    # --- batch 15 J-4: a Keeper's press rolls for an absent player ---
    async def _keeper_press(self, interaction: discord.Interaction) -> None:
        """A Keeper's Roll: the roll of the one prompted player who has not rolled (several: a private question which
        one). It is the investigator's own roll, made at the Keeper's press as a Keeper-pressed CON roll is
        (pulp_next.keeper_con_roll: posted in the open naming the Keeper, Luck and Push the player's), and counts as
        that player's one roll for the prompt."""
        lang = _lang(self.db_path, interaction)
        waiting = [u for u in self.prompted if u not in self.rolled]
        if not waiting:
            await _private(interaction, f"⚠️ {render('b15j_k_none_left', lang)}")
            return
        prompt = SimpleNamespace(message=getattr(interaction, "message", None) or self.message)
        if len(waiting) == 1:
            await self._keeper_roll(interaction, waiting[0], prompt, lang)
            return
        await interaction.response.send_message(render("b15j_k_which", lang), ephemeral=True,
                                                view=KeeperWhichView(self, waiting, prompt, lang))

    async def _keeper_roll(self, interaction, uid: str, prompt, lang: str) -> None:
        """The roll for prompted player uid, at a Keeper's press (a weapon skill: the weapon question goes to that
        Keeper, weapon_pick_views.picking)."""
        from apps.discord_bot.pulp_next import keeper_con_roll
        from apps.discord_bot.roll_views import CheckArgs
        from apps.discord_bot.weapon_pick_views import picking
        from apps.discord_bot.wound_views import after_check, judge_check
        row = self.prompted[uid]
        with get_conn(self.db_path) as conn:            # the player's investigator still plays here, as for their press
            svc = CampaignService(conn)
            here = svc.campaign_for_channel(self._channel)
            ctx = svc.context(uid, self._channel) if here is not None and here.id == self.ro.campaign_id else None
        if ctx is None or ctx.participant.investigator_id != row.investigator_id:
            await _private(interaction, f"⚠️ {render('b15r_not_playing', lang, name=row.name)}")
            return
        args = CheckArgs(self.ro.what, self.bp, self.difficulty)
        keeper = interaction.user.id

        async def go(it, a) -> None:
            if uid in self.rolled:                  # rolled (or being rolled) since the Keeper pressed
                r = self.rolled[uid]
                await _private(it, f"⚠️ {render('b15r_rolling', lang) if r is None else render('b15j_k_already', lang, name=row.name, roll=r)}")
                return
            self.rolled[uid] = None
            box: dict = {}
            roll = None
            try:
                roll = await keeper_con_roll(it, self.db_path, int(self.ro.campaign_id), int(row.investigator_id), lang,
                                             judge=lambda rl: box.update(j=judge_check(self.db_path, rl, keeper, lang)),
                                             dying_roll=True, args=a)
            finally:
                if roll is None:
                    del self.rolled[uid]
                else:
                    self.rolled[uid] = int(roll.id)
            if roll is None:
                return
            await after_check(self.db_path, it, roll, lang, box.get("j"))
            await self._redraw(prompt)
            if self.loss:
                await self._enter_loss(it, int(roll.id), row)
        await picking(self.db_path, interaction, args, lang, go)

    async def _redraw(self, interaction) -> None:
        everyone = all(self.rolled.get(u) is not None for u in self.prompted)
        if everyone:
            self.stop()
        target = getattr(interaction, "message", None) or self.message
        if target is None:
            return
        try:
            kw = {"content": self.text(), "allowed_mentions": discord.AllowedMentions.none()}
            if everyone:
                kw["view"] = None
            await target.edit(**kw)
        except discord.HTTPException:
            log.warning("campaign %s: could not update the roll prompt", self.ro.campaign_id)

    async def _enter_loss(self, interaction, roll_id: int, row: Row) -> None:
        """The loss set on the prompt, entered for this roll by the Sanity loss form's writer, the Keeper as actor.
        A bout that may still be running, or a refusal, leaves it to the roll's own Sanity loss button (said)."""
        from apps.discord_bot.sanity_loss_views import SanityLossModal, bout_running
        from apps.discord_bot.views import error_text
        from cocbot.campaigns import sanity_loss as SL
        lang = self.lang
        try:
            found = bout_running(self.db_path, self.keeper_id, roll_id, self.loss)
        except SL.AlreadyApplied:
            return
        except CharacterError as e:
            ctx = Ctx(self.db_path, self.keeper_id, getattr(interaction, "guild_id", None), lang, self._channel)
            await interaction.followup.send(render("b15r_loss_refused", lang, name=row.name,
                                                   reason=error_text(e, ctx))[:TEXT_MAX])
            return
        if found is not None:
            await interaction.followup.send(render("b15r_loss_bout", lang, name=row.name)[:TEXT_MAX])
            return
        player_lang = _lang(self.db_path, interaction)
        roll_message = None
        try:
            roll_message = await interaction.original_response()
        except (AttributeError, discord.HTTPException):
            roll_message = None

        def refresh():
            from apps.discord_bot.roll_views import roll_view
            from cocbot.rolls.service import RollService
            with get_conn(self.db_path) as conn:
                roll = RollService(conn)._get(roll_id)
            return roll_view(self.db_path, roll, interaction.user.display_name, player_lang)

        modal = SanityLossModal(self.db_path, roll_id, row.name, lang, roll_message=roll_message, refresh=refresh)
        modal.loss, modal.creature = _Typed(self.loss), _Typed(None)
        await modal.enter(interaction, actor=self.keeper_id)


class KeeperWhichView(discord.ui.View):
    """Batch 15 J-4: which prompted player a Keeper's press rolls for (those not yet rolled); answered once."""

    def __init__(self, prompt_view: PromptView, waiting: List[str], prompt, lang: str):
        super().__init__(timeout=PANEL_TIMEOUT)
        self.prompt_view, self.prompt, self.lang, self.owner = prompt_view, prompt, lang, None
        rows = [prompt_view.prompted[u] for u in waiting][:SELECT_MAX]
        self.select = discord.ui.Select(placeholder=label("b15j_k_which_ph", lang, 150), options=[
            discord.SelectOption(label=r.name[:100], value=r.user_id) for r in rows])
        self.select.callback = self._picked  # type: ignore[assignment]
        self.add_item(self.select)
        self.used = False

    async def _picked(self, interaction: discord.Interaction) -> None:
        values = getattr(self.select, "values", None) or []
        if not values:
            return
        if self.used:
            await _private(interaction, f"⚠️ {render('nb_used', self.lang)}")
            return
        self.used = True
        self.stop()
        await self.prompt_view._keeper_roll(interaction, str(values[0]), self.prompt, self.lang)


__all__ = ["KeeperWhichView", "PromptView", "ReadoutView", "party_command", "readout_text"]
