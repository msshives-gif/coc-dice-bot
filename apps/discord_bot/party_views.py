"""Batch 15 R: `/keeper party`, the party readout and its roll prompts (docs/CAMPAIGNS.md "The party readout").

The readout (cocbot.campaigns.party) is private to the Keeper. From it the Keeper prompts one name, several or everyone
(or the lowest Luck for a group Luck roll, Keeper Rulebook p. 90): ONE public post in the campaign's channel names and
pings them, with a Roll button. A prompted player's press runs /check itself (the registered command's own roll path,
main.plain_check, through the weapon question where there is one, with the prompt's subject, difficulty and dice), so
the roll is the player's ordinary /check with all it carries. Fix FX15P: the roll counts, and the prompt's Sanity loss
is written, when the roll is written and before anything is posted.
Batch 15 J-4: a Keeper's press makes the roll of a prompted player who has not rolled (several: the Keeper picks
which, privately), in the open, as the investigator's own roll (pulp_next.keeper_con_roll, the route of a
Keeper-pressed CON roll: the post names the Keeper; Luck and Push stay the player's); it counts as that player's roll. A
Sanity loss set on the prompt is entered for each such roll by the Sanity loss form's own writer
(apps.discord_bot.sanity_loss_views.SanityLossModal.enter) with the prompting Keeper as its actor. "Roll it hidden" is the
Keeper's concealed check (apps.discord_bot.keeper_check.check_command). Prompts with a loss or award keep one
question per prompted player so the same group can finish after a restart.
"""
from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Dict, List, Optional, Tuple

from apps.discord_bot import announcer
import discord

from apps.discord_bot.questions import Question, QuestionView, QuestionModal

from apps.discord_bot.views import PANEL_TIMEOUT, Ctx, OwnedView, reply_error
from cocbot.campaigns import questions as store
from cocbot.campaigns.party import Award, Readout, Row, readout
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


async def _still_here(db_path, interaction, ro, lang) -> bool:
    with get_conn(db_path) as conn:
        here = CampaignService(conn).campaign_for_channel(getattr(interaction, "channel_id", None))
    if here is not None and here.id == ro.campaign_id:
        return True
    await _private(interaction, render("fx17c_party_moved", lang, campaign=ro.campaign_name))
    return False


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
        if ro.mixed and r.value is not None:        # fix FX15P: this participant's own skill for the subject
            line += f" · {r.label}"
        if r.marks:
            line += f" · {r.marks_text(lang)}"
        if ro.sanity:
            line += " · " + render("fx17c3_believer" if r.believer else "fx17c3_nonbeliever", lang)
        if r.value is None:
            line += f" · {render('b15r_tag_cannot', lang)}"
        elif r.down:
            line += f" · ⛔ {render('b15r_tag_left_out', lang)}"
        if lowest is not None and r.investigator_id == lowest.investigator_id:
            line += f" · 🍀 {render('b15r_tag_lowest', lang)}"
        lines.append(line)
    help_lines = [render("b15r_help", lang)]
    if ro.luck:
        help_lines.append(render("fx15p_help_group", lang))
        help_lines.append(render("fx17c3_luck_help", lang))
    if ro.sanity:
        help_lines.append(render("b15r_help_san", lang))
        help_lines.append(render("b16n_help_award", lang))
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


class LossModal(announcer.Modal):
    """The loss for a Sanity prompt, set once (the notation the Sanity loss form takes: `0/1D6`)."""

    def __init__(self, panel: "ReadoutView"):
        from cocbot.campaigns.sanity_loss import MAX_LOSS_TEXT
        super().__init__(title=label("b15r_loss_title", panel.ctx.lang, 45))
        self.panel = panel
        self.loss = discord.ui.TextInput(label=label("rs3_field", panel.ctx.lang, 45), placeholder="0/1D6",
                                         max_length=MAX_LOSS_TEXT, default=panel.loss or None)
        self.add_item(self.loss)
        # batch 16 P1-1: the creature, optional, as the Sanity loss form's own box (getting used to a horror, Keeper
        # Rulebook p. 169): each prompted roll's loss then goes through the same allowance
        from cocbot.campaigns.sanity_used import MAX_CREATURE_TEXT, known_names
        with get_conn(panel.ctx.db_path) as conn:
            known = known_names(conn, panel.ro.campaign_id)
        lang = panel.ctx.lang
        hint = ", ".join(known) if known else label("in_field_creature_hint", lang, 100)
        self.creature = discord.ui.TextInput(label=label("in_field_creature", lang, 45), required=False,
                                             max_length=MAX_CREATURE_TEXT, default=panel.creature or None,
                                             placeholder=hint if len(hint) <= 100 else hint[:99] + "…")
        self.add_item(self.creature)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        from cocbot.campaigns.sanity_loss import parse_loss
        lang = self.panel.ctx.lang
        if not await self.panel._gate(interaction):
            return
        try:
            parse_loss(self.loss.value)
        except CharacterError as e:
            await reply_error(interaction, e, self.panel.ctx)
            return
        self.panel.loss = " ".join(str(self.loss.value).split())
        dropped = self.panel.award                      # batch 16 N-1: a loss and an award are two kinds of prompt
        self.panel.award = None
        from cocbot.campaigns.sanity_used import creature_shown, shown_as
        typed = creature_shown(getattr(self.creature, "value", None))
        with get_conn(self.panel.ctx.db_path) as conn:      # the campaign's own spelling when it names one used
            self.panel.creature = shown_as(conn, self.panel.ro.campaign_id, typed) if typed else None
        text = render("b15r_loss_set", lang, loss=self.panel.loss)
        if self.panel.creature:
            text += "\n" + render("b16p1_loss_creature", lang, creature=self.panel.creature)
        if dropped:
            text += "\n" + render("b16n_award_dropped", lang, award=dropped)
        await _private(interaction, text)


class AwardModal(announcer.Modal):
    """A Sanity or Luck award. Everyone uses the same expression and rolls separately."""

    def __init__(self, panel: "ReadoutView"):
        from cocbot.campaigns.sanity_loss import MAX_LOSS_TEXT
        super().__init__(title=label("fx17c3_luck_title" if panel.ro.luck else "b16n_award_title", panel.ctx.lang, 45))
        self.panel = panel
        self.award = discord.ui.TextInput(label=label("b16n_award_field", panel.ctx.lang, 45), placeholder="1D6",
                                          max_length=MAX_LOSS_TEXT, default=panel.award or None)
        self.add_item(self.award)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        from cocbot.campaigns.party import parse_award
        lang = self.panel.ctx.lang
        if not await self.panel._gate(interaction):
            return
        try:
            side = parse_award(self.award.value)
        except CharacterError as e:
            await reply_error(interaction, e, self.panel.ctx)
            return
        dropped = self.panel.loss
        self.panel.award, self.panel.loss, self.panel.creature = side.text, None, None
        text = render("fx17c3_luck_set" if self.panel.ro.luck else "b16n_award_set", lang, award=side.text)
        if dropped:
            text += "\n" + render("b16n_loss_dropped", lang, loss=dropped)
        await _private(interaction, text)


class ReadoutView(OwnedView):
    """The Keeper's controls under the readout: the names (the first 25), the difficulty and the dice (not for Luck
    or Sanity), and the buttons. Each button reads the readout again first: what it acts on is the present state."""

    def __init__(self, bot, ctx: Ctx, ro: Readout):
        super().__init__(ctx, timeout=PANEL_TIMEOUT)
        self.bot, self.ro = bot, ro
        self.picked: List[int] = []
        self.difficulty, self.bp, self.loss = "regular", 0, None
        self.creature: Optional[str] = None             # batch 16 P1-1: the creature the loss is to (optional)
        self.award: Optional[str] = None                # an award instead of a check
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
        if ro.sanity or ro.luck:
            self.award_button = self._button("b16n_btn_award", self._set_award, discord.ButtonStyle.success, "🎁")

    def _button(self, code: str, callback, style, emoji: str) -> discord.ui.Button:
        b = discord.ui.Button(label=label(code, self.ctx.lang, 80), style=style, emoji=emoji, row=3)
        b.callback = callback  # type: ignore[assignment]
        self.add_item(b)
        return b

    async def _gate(self, interaction) -> bool:
        """Fix FX15P: every control of the readout acts only for a Keeper or assistant of the campaign as they are now
        (refused in words otherwise)."""
        if not await _still_here(self.ctx.db_path, interaction, self.ro, self.ctx.lang):
            return False
        with get_conn(self.ctx.db_path) as conn:
            ok = CampaignService(conn).role_of(self.ro.campaign_id, interaction.user.id) in KEEPER_ROLES
        if not ok:
            await _private(interaction, f"⚠️ {render('fx15p_not_keeper', self.ctx.lang, campaign=self.ro.campaign_name)}")
        return ok

    # --- the settings ---
    async def _picked(self, interaction: discord.Interaction) -> None:
        if not await self._gate(interaction):
            return
        self.picked = [int(v) for v in self.pick.values]
        if self.group_button is not None:           # fix FX15P: the group Luck roll is among those picked
            self.group_button.label = label("fx15p_btn_group_picked" if self.picked else "b15r_btn_group",
                                            self.ctx.lang, 80)
            await interaction.response.edit_message(view=self)
            return
        await interaction.response.defer()

    async def _diff(self, interaction: discord.Interaction) -> None:
        if not await self._gate(interaction):
            return
        value = self.diff_select.values[0] if self.diff_select.values else "regular"
        self.difficulty = value if value in DIFFICULTIES else "regular"
        await interaction.response.defer()

    async def _bp(self, interaction: discord.Interaction) -> None:
        if not await self._gate(interaction):
            return
        try:
            bp = int(self.bp_select.values[0])
            if abs(bp) > MAX_BONUS_PENALTY_DICE:
                return await _private(interaction, render("fx18w_dice", self.ctx.lang))
            self.bp = bp
        except (IndexError, ValueError):
            self.bp = 0
        await interaction.response.defer()

    async def _set_loss(self, interaction: discord.Interaction) -> None:
        if not await self._gate(interaction):
            return
        await interaction.response.send_modal(LossModal(self))

    async def _set_award(self, interaction: discord.Interaction) -> None:
        if not await self._gate(interaction):
            return
        await interaction.response.send_modal(AwardModal(self))

    # --- the actions ---
    async def _fresh(self, interaction) -> Optional[Readout]:
        """The readout read again (marks, values, the Keeper's role as they are now); None: refused, said."""
        if not await _still_here(self.ctx.db_path, interaction, self.ro, self.ctx.lang):
            return None
        try:
            with get_conn(self.ctx.db_path) as conn:
                self.ro = readout(conn, interaction.user.id, self.ro.campaign_id, self.ro.what,
                                  getattr(interaction, "guild_id", None))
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
        ro = await self._fresh(interaction)
        if ro is None:
            return
        if not self.picked:
            await _private(interaction, f"⚠️ {render('b15r_pick_first', lang)}")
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

        def terms():
            return (tuple(self.picked), self.award, self.loss, self.creature, self.difficulty, self.bp)

        asked = terms()

        async def confirm(it: discord.Interaction) -> None:
            again = await self._fresh(it)
            if again is None:
                return
            if terms() != asked:
                await it.response.edit_message(content=render("fx17w_prompt_changed", lang), view=None)
                return
            chosen = [r for r in self._chosen(again) if r.investigator_id in {x.investigator_id for x in rows}
                      and r.value is not None]
            if {(r.investigator_id, r.user_id) for r in chosen} != {(r.investigator_id, r.user_id) for r in rows}:
                await it.response.edit_message(content=render("fx17w_prompt_changed", lang), view=None)
                return
            await self._post(it, again, chosen, [], cannot, confirmed=True)

        async def cancel(it: discord.Interaction) -> None:
            await it.response.edit_message(content=render("b15r_cancelled", lang), view=None)

        # fix FX16N, N-4c: one name a line, sent in parts at whole lines with the buttons on the last (nothing cut)
        people = "\n".join(f"• {_names([r], lang, marks=True)}" for r in down)
        from apps.discord_bot.sanity_day_views import send_parts
        await send_parts(interaction.response.send_message, interaction.followup.send,
                         render("b15r_confirm_down", lang, people=people), ConfirmView(self.ctx, confirm, cancel),
                         ephemeral=True)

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
        """The group Luck roll (Keeper Rulebook p. 90: the lowest Luck among those in the scene). Fix FX15P: with names
        picked, those are the scene, and the lowest among them who are not left out rolls; with none picked, among
        everyone not left out (the bot's reading: it does not know who is in the scene)."""
        ro = await self._fresh(interaction)
        if ro is None:
            return
        among = self._chosen(ro) if self.picked else list(ro.rows)
        lowest = ro.lowest(among)
        down = [r for r in among if r.down]
        if lowest is None:
            await _private(interaction, f"⚠️ {render('b15r_none_able', self.ctx.lang, people=_names(down, self.ctx.lang, marks=True) or '—')}")
            return
        await self._post(interaction, ro, [lowest], down, [], group="picked" if self.picked else True,
                         among=[r.investigator_id for r in among] if self.picked else None)

    async def _hidden(self, interaction: discord.Interaction) -> None:
        """R-3: the concealed check (`/keeper check`) for one picked participant, with the prompt's options."""
        from apps.discord_bot.keeper_check import check_command
        if not await self._gate(interaction):
            return
        if len(self.picked) != 1:
            await _private(interaction, f"⚠️ {render('b15r_hidden_one', self.ctx.lang)}")
            return
        bp = self.bp
        await check_command(self.ctx.db_path, interaction, str(self.picked[0]), self.ro.what,
                            "regular" if self.ro.no_dice else self.difficulty, max(bp, 0), max(-bp, 0),
                            str(self.ro.campaign_id))

    async def _post(self, interaction, ro: Readout, rows: List[Row], down: List[Row], cannot: List[Row],
                    group: bool = False, confirmed: bool = False, among: Optional[List[int]] = None) -> None:
        """The one public post in the campaign's channel, naming and pinging the prompted players. confirmed: the
        press is the private question's Confirm, which closes the question and posts as a follow-up."""
        difficulty = "regular" if ro.no_dice else self.difficulty
        bp = self.bp
        if bp and (ro.no_dice or abs(bp) > MAX_BONUS_PENALTY_DICE):
            code = ("fx18w_luck_dice" if ro.luck else "fx17d_san_dice") if ro.no_dice else "fx18w_dice"
            return await _private(interaction, render(code, self.ctx.lang))
        loss = self.loss if ro.sanity else None
        if (ro.sanity or ro.luck) and self.award and not group:
            view = AwardPromptView(self.bot, self.ctx.db_path, ro, interaction.user.id, rows, self.award, down,
                                   cannot, self.ctx.lang, channel=interaction.channel_id)
        else:
            view = PromptView(self.bot, self.ctx.db_path, ro, interaction.user.id, rows, difficulty, bp, loss, group,
                              down, cannot, self.ctx.lang, creature=self.creature if loss else None, among=among,
                              channel=interaction.channel_id)
        from apps.discord_bot.sanity_day_views import send_parts
        users = [discord.Object(id=int(r.user_id)) for r in rows]
        mentions = discord.AllowedMentions(users=users, everyone=False, roles=False)

        async def later(part, **kw):
            return await interaction.followup.send(part, wait=True, **kw)
        # batch 16 P1-4: a long post goes in parts split at line ends (nobody's line cut), the Roll button on the last
        if confirmed:
            await interaction.response.edit_message(content=render("b15r_posted", self.ctx.lang), view=None)
            await send_parts(later, later, view.text(), view, allowed_mentions=mentions)
        else:
            await send_parts(interaction.response.send_message, later, view.text(), view, allowed_mentions=mentions)


class PromptView(QuestionView):
    """The public roll prompt: Roll, once per prompted player, runs that player's own /check."""

    def __init__(self, bot, db_path: str, ro: Readout, keeper_id: object, rows: List[Row], difficulty: str, bp: int,
                 loss: Optional[str], group: bool, down: List[Row], cannot: List[Row], lang: str,
                 creature: Optional[str] = None, among: Optional[List[int]] = None, *, channel=None, saved=None):
        super().__init__(timeout=LUCK_WINDOW_SECONDS)
        # batch 16 P1-2: a group Luck roll's group (the investigators picked; None: everyone), read again at the press,
        # and the one the post first named when the lowest Luck has changed since (who rolls instead is said)
        self.among = None if among is None else set(int(i) for i in among)
        self.instead_of: Optional[Row] = None
        self.bot, self.db_path, self.ro, self.keeper_id = bot, db_path, ro, keeper_id
        self.creature = creature                        # batch 16 P1-1: the loss is to this creature (or None)
        self.difficulty, self.bp, self.loss, self.group, self.lang = difficulty, bp, loss, group, lang
        self.prompted: Dict[str, Row] = {r.user_id: r for r in rows}
        self.down, self.cannot = down, cannot
        self.rolled: Dict[str, Optional[int]] = {}      # user id -> the roll (None: being rolled now)
        self.asking: Dict[str, discord.ui.View] = {}    # fix FX15P: user id -> the weapon question open for their roll
        self.message = None
        self.earlier_messages: list = []                # batch 16 P1-4: the post's parts before the one with Roll
        self.later_messages: list = []                  # and the parts sent after it when the post grew
        self._channel = None
        self._regrouped = False
        self.roll_button = discord.ui.Button(label=label("b15r_btn_roll", lang, 80), emoji="🎲",
                                             style=discord.ButtonStyle.primary)
        self.roll_button.callback = self._roll  # type: ignore[assignment]
        self.add_item(self.roll_button)
        self.questions = {}
        if type(self) is PromptView and loss:
            self.prepare(channel, saved)

    def prepare(self, channel, saved, award=None):
        from dataclasses import asdict
        from apps.discord_bot.questions import Decision
        from cocbot.pulp.one_tx import one_tx
        group = None
        if saved:
            for uid, q in saved.items():
                offer = Decision()
                offer.question_db, offer.question_id = self.db_path, q["question_id"]
                self.questions[uid] = offer
            self._sync_answers(saved)
        else:
            field = "luck" if self.ro.luck else "san"
            readout = asdict(self.ro)
            with get_conn(self.db_path) as db, one_tx(db) as conn:
                svc = CampaignService(conn)
                for uid, row in self.prompted.items():
                    inv = svc._view(svc._participant(self.ro.campaign_id, row.investigator_id))
                    data = dict(readout=readout, keeper=self.keeper_id, award=award, loss=self.loss,
                                creature=self.creature, group=group, difficulty=self.difficulty, bp=self.bp)
                    offer = Decision().ask(self.db_path, "party", "either", campaign=self.ro.campaign_id,
                                user=uid, investigator=inv.id, amounts={field: getattr(inv, field)}, data=data,
                                channel=channel, tx=conn)
                    self.questions[uid] = offer
                    group = group or offer.question_id
        self.shared_questions = self.questions.values()
        first = next(iter(self.shared_questions))
        first.children = (self.roll_button,)
        first.tag()

    def _sync_answers(self, saved=None):
        """Another copy of the prompt may have recorded rolls since this one was shown."""
        if not self.questions:
            return
        if saved is None:
            with get_conn(self.db_path) as conn:
                saved = {uid: store.get(conn, offer.question_id) for uid, offer in self.questions.items()}
        for uid, q in saved.items():
            if q["status"] == "answered":
                data = q["snapshot"]["data"]
                self.rolled[uid] = data.get("result", 0)
                if data.get("given"):
                    by = None if uid == q["answered_by"] else mention(q["answered_by"])
                    self.results[uid] = award_line(Award(**data["given"]), self.lang, by)
            elif self.rolled.get(uid) is not None:
                del self.rolled[uid]

    async def on_timeout(self) -> None:
        from apps.discord_bot.pulp_next import drop_buttons
        await drop_buttons(self)

    def text(self) -> str:
        lang, ro = self.lang, self.ro
        who = ", ".join(f"<@{r.user_id}> (**{r.name}**{', ' + r.label if ro.mixed else ''})"
                        for r in self.prompted.values())
        if self.group:
            code = "fx15p_prompt_group_picked" if self.group == "picked" else "b15r_prompt_group"
            lines = [render(code, lang, keeper=mention(self.keeper_id), who=who)]
        else:
            lines = [render("b15r_prompt", lang, keeper=mention(self.keeper_id), what=ro.label,
                            how=_how(lang, self.difficulty, self.bp), who=who)]
        if self.loss:
            lines.append(render("b15r_prompt_loss", lang, loss=self.loss))
            if self.creature:
                lines.append(render("b16p1_prompt_creature", lang, creature=self.creature))
        if self.instead_of is not None:
            now = next(iter(self.prompted.values()))
            lines.append(render("b16p1_group_instead", lang, old=self.instead_of.name, new=now.name,
                                who=f"<@{now.user_id}>"))
        if self.down:
            lines.append(render("b15r_left_out", lang, people=_names(self.down, lang, marks=True)))
        if self.cannot:
            lines.append(render("b15r_not_prompted_cannot", lang, people=_names(self.cannot, lang)))
        done = [f"**{self.prompted[u].name}** (#{r})" for u, r in self.rolled.items() if r]
        waiting = [f"**{row.name}**" for u, row in self.prompted.items() if self.rolled.get(u) is None]
        if done:
            lines.append(render("b15r_rolled", lang, list=", ".join(done)))
        if waiting and done:
            lines.append(render("b15r_waiting", lang, list=", ".join(waiting)))
        if not waiting:
            lines.append(render("b15r_all_rolled", lang))
        return "\n".join(lines)          # batch 16 P1-4: never cut; posted and redrawn in parts (_redraw)

    def _refusal(self, uid: str, lang: Optional[str] = None) -> Optional[str]:
        """Why this press (or this weapon answer) rolls nothing for prompted player uid (in the presser's language), or
        None: already rolled or being rolled, the weapon question for that roll open, or that player's investigator no
        longer the one the prompt named (fix FX15P: read again when the weapon question is answered)."""
        with get_conn(self.db_path) as conn:
            from cocbot.preferences import get_language
            lang = lang or get_language(conn, uid, None)
            svc = CampaignService(conn)
            if uid not in self.prompted:
                return render("b15r_not_prompted", lang, people=_names(self.prompted.values(), lang))
            row = self.prompted[uid]
            if uid in self.rolled:
                r = self.rolled[uid]
                return render("b15r_rolling", lang) if r is None else render("b15r_already", lang, roll=r)
            if self._asking(uid):
                return render("fx15p_pick_open", lang, name=row.name)
            here = svc.campaign_for_channel(self._channel)
            ctx = svc.context(uid, self._channel) if here is not None and here.id == self.ro.campaign_id else None
            if ctx is None or ctx.participant.investigator_id != row.investigator_id:
                return render("b15r_not_playing", lang, name=row.name)
        return None

    def _asking(self, uid: str) -> bool:
        """Fix FX15P: a weapon question for uid's roll on this prompt is open (asked at their press or a Keeper's)."""
        q = self.asking.get(uid)
        return q is not None and not q.is_finished()

    def _is_keeper(self, uid: str) -> bool:
        with get_conn(self.db_path) as conn:
            return CampaignService(conn).role_of(self.ro.campaign_id, uid) in KEEPER_ROLES

    def _stored(self, uid: str, row: Row, roll, interaction, notes: list) -> None:
        """Fix FX15P: the prompt's roll is written: counted as uid's one roll, and the loss set on the prompt entered
        for it with what it brings, all before any Discord call (what to post is kept in notes)."""
        if roll is None or int(roll.investigator_id or 0) != int(row.investigator_id):
            return
        self.rolled[uid] = int(roll.id)
        if self.loss:
            with get_conn(self.db_path) as conn:
                store.revise(conn, self.questions[uid].question_id, result=int(roll.id))
            notes.append(self._write_loss(interaction, int(roll.id), row))
        if self._int_unread(roll):                  # fix FX16C, FC-1: said under the roll, never read
            notes.append((render("fx16c_prompt_int", self.lang, name=row.name), None))

    def _int_unread(self, roll) -> bool:
        """Fix FX16C, FC-1: a prompt's INT (or Idea) roll is never read as a Sanity loss's INT roll (the prompt cannot
        say the Keeper asked for that one). True when such a roll is due for the hero now (sanity_day.int_due), so the
        post says it was not read and how it is made."""
        if (roll is None or roll.campaign_id is None or roll.investigator_id is None
                or roll.subject_kind != "characteristic" or (roll.subject_key or "").upper() != "INT"):
            return False
        try:
            from cocbot.campaigns.sanity_day import int_due
            with get_conn(self.db_path) as conn:
                return int_due(conn, roll.campaign_id, roll.investigator_id) is not None
        except Exception:                                   # noqa: BLE001 - the roll stands; only the line is lost
            log.warning("campaign %s: could not read whether an INT roll is due", self.ro.campaign_id, exc_info=True)
            return False

    def _regroup(self, interaction, lang: str) -> Optional[str]:
        """Batch 16 P1-2: a group Luck roll not yet rolled: its group read again now (Keeper Rulebook p. 90: the lowest
        Luck rolls). When someone else now has the lowest, they are the one prompted, and the post says so. A refusal
        in words when the group cannot be read again (nothing is rolled), else None."""
        if not self.group or self.rolled:
            return None
        from cocbot.campaigns.party import readout
        try:
            with get_conn(self.db_path) as conn:
                ro = readout(conn, self.keeper_id, self.ro.campaign_id, self.ro.what,
                             getattr(interaction, "guild_id", None))
        except (CharacterError, CheckTargetError):
            return render("b16p1_group_unread", lang)
        among = [r for r in ro.rows if self.among is None or r.investigator_id in self.among]
        named = next(iter(self.prompted.values()))
        now = ro.lowest(among)
        if now is None:
            return render("b15r_none_able", lang, people=_names([r for r in among if r.down], lang, marks=True) or "—")
        same = next((r for r in among if r.investigator_id == named.investigator_id and not r.down
                     and r.value is not None and r.value <= now.value), None)    # a tie keeps the one named
        self.ro, self.down = ro, [r for r in among if r.down]
        if same is not None:
            self.prompted = {same.user_id: same}
            return None
        self.instead_of = self.instead_of or named
        self.prompted = {now.user_id: now}
        self._regrouped = True
        return None

    async def _roll(self, interaction: discord.Interaction) -> None:
        uid = str(interaction.user.id)
        self._channel = getattr(interaction, "channel_id", None)
        self._regrouped = False
        lang = _lang(self.db_path, interaction)
        if not await _still_here(self.db_path, interaction, self.ro, lang):
            return
        why = self._regroup(interaction, lang)
        if why is not None:
            await _private(interaction, f"⚠️ {why}")
            return
        if self._regrouped:                             # the post names who rolls now
            await self._redraw(SimpleNamespace(message=getattr(interaction, "message", None) or self.message))
            if uid not in self.prompted and not self._is_keeper(uid):
                now = next(iter(self.prompted.values()))
                await _private(interaction, "⚠️ " + render("b16p1_group_instead", lang, old=self.instead_of.name,
                                                            new=now.name, who=f"<@{now.user_id}>"))
                return
        if uid not in self.prompted and self._is_keeper(uid):      # batch 15 J-4: the roll of a player not here
            await self._keeper_press(interaction)
            return
        why = self._refusal(uid)
        if why is not None:
            await _private(interaction, f"⚠️ {why}")
            return
        from apps.discord_bot.roll_views import CheckArgs
        from apps.discord_bot.weapon_pick_views import picking
        row = self.prompted[uid]
        plain = (self.bot or interaction.client).tree.get_command("check").extras["plain_check"]
        lang = _lang(self.db_path, interaction)
        notes: list = []

        async def go(it, a) -> None:
            """The player's own /check (main.plain_check), at the press or at the weapon question's answer."""
            again = self._refusal(uid)
            if again is not None:
                await _private(it, f"⚠️ {again}")
                return
            self.rolled[uid] = None                     # a second press while this one runs is refused
            try:
                await plain(it, a, stored=lambda roll: self._stored(uid, row, roll, it, notes),
                            **({"question": self.questions[uid]} if uid in self.questions else {}))
            finally:
                if self.rolled.get(uid, 0) is None:     # /check refused it and said why: the player may press again
                    del self.rolled[uid]
            if self.rolled.get(uid) is None:
                return
            await self._redraw(SimpleNamespace(message=getattr(interaction, "message", None) or self.message),
                               it.followup.send)
            await self._say_loss(it, notes)
        asked = await picking(self.db_path, interaction, CheckArgs(self.ro.what, self.bp, self.difficulty, prompted=True), lang, go)
        if asked is not None:
            self.asking[uid] = asked

    # --- batch 15 J-4: a Keeper's press rolls for an absent player ---
    async def _keeper_press(self, interaction: discord.Interaction) -> None:
        """A Keeper's Roll: the roll of the one prompted player who has not rolled (several: a private question which
        one). It is the investigator's own roll, made at the Keeper's press as a Keeper-pressed CON roll is
        (pulp_next.keeper_con_roll: posted in the open naming the Keeper, Luck and Push the player's), and counts as
        that player's one roll for the prompt."""
        lang = _lang(self.db_path, interaction)
        self._sync_answers()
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

    def _keeper_refusal(self, keeper: object, uid: str, lang: str) -> Optional[str]:
        """Fix FX15P: why a Keeper's roll for uid is not made now: the presser no longer a Keeper of the campaign
        (read at each step: the press, the choice of whose roll, the weapon answer), or the player's own refusal."""
        if not self._is_keeper(str(keeper)):
            return render("fx15p_not_keeper", lang, campaign=self.ro.campaign_name)
        row = self.prompted[uid]
        if uid in self.rolled:                          # rolled (or being rolled) since the Keeper pressed
            r = self.rolled[uid]
            return render("b15r_rolling", lang) if r is None else render("b15j_k_already", lang, name=row.name, roll=r)
        if self._asking(uid):
            return render("fx15p_pick_open", lang, name=row.name)
        with get_conn(self.db_path) as conn:            # the player's investigator still plays here, as for their press
            svc = CampaignService(conn)
            here = svc.campaign_for_channel(self._channel)
            ctx = svc.context(uid, self._channel) if here is not None and here.id == self.ro.campaign_id else None
        if ctx is None or ctx.participant.investigator_id != row.investigator_id:
            return render("b15r_not_playing", lang, name=row.name)
        return None

    async def _keeper_roll(self, interaction, uid: str, prompt, lang: str) -> None:
        """The roll for prompted player uid, at a Keeper's press (a weapon skill: the weapon question goes to that
        Keeper, weapon_pick_views.picking)."""
        from apps.discord_bot.pulp_next import keeper_con_roll
        from apps.discord_bot.roll_views import CheckArgs
        from apps.discord_bot.weapon_pick_views import picking
        from apps.discord_bot.wound_views import after_check
        row = self.prompted[uid]
        why = self._keeper_refusal(interaction.user.id, uid, lang)
        if why is not None:
            await _private(interaction, f"⚠️ {why}")
            return
        args = CheckArgs(self.ro.what, self.bp, self.difficulty, prompted=True)
        keeper = interaction.user.id
        notes: list = []

        async def go(it, a) -> None:
            again = self._keeper_refusal(it.user.id, uid, lang)
            if again is not None:
                await _private(it, f"⚠️ {again}")
                return
            self.rolled[uid] = None
            box: dict = {}

            def judged(rl, wound) -> None:
                box.update(j=wound)
                self._stored(uid, row, rl, it, notes)
            roll = None
            try:
                roll = await keeper_con_roll(it, self.db_path, int(self.ro.campaign_id), int(row.investigator_id), lang,
                                             judge=judged, dying_roll=True, args=a, question=self.questions.get(uid))
            finally:
                if self.rolled.get(uid, 0) is None:
                    del self.rolled[uid]
            if roll is None:
                return
            await after_check(self.db_path, it, roll, lang, box.get("j"))
            from apps.discord_bot.pulp_next import after_read      # fix FX16C, FC-3: as the player's own press
            await after_read(self.db_path, it, roll, lang)
            await self._redraw(prompt, it.followup.send)
            await self._say_loss(it, notes)
        asked = await picking(self.db_path, interaction, args, lang, go)
        if asked is not None:
            self.asking[uid] = asked

    async def _redraw(self, interaction, send=None) -> None:
        """The post redrawn. Batch 16 P1-4: its text split at line ends over the post's messages in order (the parts
        before the Roll button's message, that message, the parts sent after it); a part more than the post has is sent
        with send (the pressing interaction's follow-up), so no line is dropped."""
        from apps.discord_bot.sanity_day_views import _editable
        from cocbot.ui.pulp_text import split_message
        self._sync_answers()
        everyone = all(self.rolled.get(u) is not None for u in self.prompted)
        if everyone:
            self.stop()
        target = getattr(interaction, "message", None) or self.message
        if target is None:
            return
        parts = split_message(self.text()) or [""]
        earlier = list(getattr(self, "earlier_messages", None) or [])
        slots = [*earlier, target, *self.later_messages]
        none = discord.AllowedMentions.none()
        for n, msg in enumerate(slots):
            if msg is None:                             # a part that cannot be edited stays as it was
                continue
            try:
                kw = {"content": parts[n] if n < len(parts) else "—", "allowed_mentions": none}
                if everyone and n == len(earlier):
                    kw["view"] = None
                await msg.edit(**kw)
            except discord.HTTPException:
                log.warning("campaign %s: could not update the roll prompt", self.ro.campaign_id)
        for part in parts[len(slots):]:
            if send is None:
                log.warning("campaign %s: a part of the roll prompt had nowhere to go", self.ro.campaign_id)
                break
            try:
                self.later_messages.append(_editable(await send(part, allowed_mentions=none, wait=True)))
            except discord.HTTPException:
                log.warning("campaign %s: could not post a part of the roll prompt", self.ro.campaign_id)

    def _write_loss(self, interaction, roll_id: int, row: Row):
        """The loss set on the prompt, entered for this roll by the Sanity loss form's writer (write_loss), the Keeper
        as actor, before the roll is posted (fix FX15P). A bout that may still be running, or a refusal, leaves it to
        the roll's own Sanity loss button. (text, view) to post, or None."""
        from apps.discord_bot.sanity_loss_views import bout_running, write_loss
        from apps.discord_bot.views import error_text
        from cocbot.campaigns import sanity_loss as SL
        lang = self.lang
        try:
            if bout_running(self.db_path, self.keeper_id, roll_id, self.loss) is not None:
                return render("b15r_loss_bout", lang, name=row.name), None
            return write_loss(self.db_path, self.keeper_id, roll_id, self.loss, self.creature, lang)
        except SL.AlreadyApplied:
            return None
        except CharacterError as e:
            ctx = Ctx(self.db_path, self.keeper_id, getattr(interaction, "guild_id", None), lang, self._channel)
            return render("b15r_loss_refused", lang, name=row.name, reason=error_text(e, ctx)), None

    async def _say_loss(self, interaction, notes: list) -> None:
        """The loss entered for the roll, posted under it (send_parts: the Sanity loss form's post). The loss is
        written already: a failed send loses only this message."""
        from apps.discord_bot.sanity_day_views import send_parts
        for note in notes:
            if note is None:
                continue
            text, view = note
            try:
                await announcer.post(interaction, text, view)
            except discord.HTTPException:
                log.warning("campaign %s: could not post a prompt's Sanity loss", self.ro.campaign_id)


class AwardPromptView(PromptView):
    """Batch 16 N-1: the public award prompt (Keeper Rulebook p. 167). No Sanity roll: each prompted player's press rolls
    their own award and adds it through /adjust's writer (cocbot.campaigns.party.award: the cap at that hero's maximum,
    the refusal while Permanently insane, the History line); a Keeper's press makes it for an absent player (the
    post names the Keeper). Once per player, as the roll prompt."""

    def __init__(self, bot, db_path: str, ro: Readout, keeper_id: object, rows: List[Row], award_text: str,
                 down: List[Row], cannot: List[Row], lang: str, *, channel=None, saved=None):
        super().__init__(bot, db_path, ro, keeper_id, rows, "regular", 0, None, False, down, cannot, lang)
        self.award = award_text
        self.results: Dict[str, str] = {}               # user id -> the hero's line on the post (in the post's language)
        self.prepare(channel, saved, award_text)
        self.roll_button.label = label("b16n_btn_roll_award", lang, 80)
        self.roll_button.emoji = "🎁"

    def text(self) -> str:
        lang = self.lang
        who = ", ".join(f"<@{r.user_id}> (**{r.name}**)" for r in self.prompted.values())
        lines = [render("fx17c3_luck_prompt" if self.ro.luck else "b16n_prompt", lang,
                        keeper=mention(self.keeper_id), award=self.award, who=who)]
        if self.down:
            lines.append(render("b15r_left_out", lang, people=_names(self.down, lang, marks=True)))
        if self.cannot:
            lines.append(render("b15r_not_prompted_cannot", lang, people=_names(self.cannot, lang)))
        lines += [self.results[u] for u in self.prompted if u in self.results]
        waiting = [f"**{row.name}**" for u, row in self.prompted.items() if self.rolled.get(u) is None]
        if waiting and self.results:
            lines.append(render("b15r_waiting", lang, list=", ".join(waiting)))
        if not waiting:
            lines.append(render("b16n_all_awarded", lang))
        return "\n".join(lines)

    def _done(self, uid: str, lang: str) -> Optional[str]:
        """The award of prompted player uid already rolled (said with what it gave), else None."""
        if self.rolled.get(uid) is None or uid not in self.results:
            return None
        return render("b16n_award_already", lang, name=self.prompted[uid].name)

    def _refusal(self, uid: str, lang: Optional[str] = None) -> Optional[str]:
        if uid in self.prompted:
            with get_conn(self.db_path) as conn:
                from cocbot.preferences import get_language
                done = self._done(uid, lang or get_language(conn, uid, None))
            if done is not None:
                return done
        return super()._refusal(uid, lang)

    def _keeper_refusal(self, keeper: object, uid: str, lang: str) -> Optional[str]:
        if self._is_keeper(str(keeper)) and self._done(uid, lang) is not None:
            return self._done(uid, lang)
        return super()._keeper_refusal(keeper, uid, lang)

    async def _roll(self, interaction: discord.Interaction) -> None:
        uid = str(interaction.user.id)
        self._channel = getattr(interaction, "channel_id", None)
        lang = _lang(self.db_path, interaction)
        if not await _still_here(self.db_path, interaction, self.ro, lang):
            return
        if uid not in self.prompted and self._is_keeper(uid):      # a Keeper's press: for a player not here
            await self._keeper_press(interaction)
            return
        why = self._refusal(uid)
        if why is not None:
            await _private(interaction, f"⚠️ {why}")
            return
        prompt = SimpleNamespace(message=getattr(interaction, "message", None) or self.message)
        await self._give(interaction, uid, interaction.user.id, prompt, lang)

    async def _keeper_roll(self, interaction, uid: str, prompt, lang: str) -> None:
        why = self._keeper_refusal(interaction.user.id, uid, lang)
        if why is not None:
            await _private(interaction, f"⚠️ {why}")
            return
        await self._give(interaction, uid, interaction.user.id, prompt, lang)

    async def _give(self, interaction, uid: str, actor: object, prompt, lang: str) -> None:
        """The award written (one transaction, before any Discord call), then said in the open and on the post."""
        from cocbot.campaigns.party import award
        row = self.prompted[uid]
        self.rolled[uid] = None                         # a second press while this one runs is refused
        try:
            from cocbot.pulp.one_tx import one_tx
            with self.questions[uid].answering(interaction, "award") as conn:
                got = award(conn, actor, int(self.ro.campaign_id), int(row.investigator_id), uid, self.award,
                            luck=self.ro.luck)
                from dataclasses import asdict
                store.revise(conn, self.questions[uid].question_id, result=got.event_id or 0, given=asdict(got))
        except CharacterError as e:
            del self.rolled[uid]
            reason = localize(e.args[0] if e.args else e, lang)
            await _private(interaction, f"⚠️ {render('b16n_award_refused', lang, name=row.name, reason=reason)}")
            return
        self.rolled[uid] = got.event_id or 0
        by = None if str(actor) == uid else mention(actor)
        self.results[uid] = award_line(got, self.lang, by)
        text = award_line(got, lang, by)
        try:
            await announcer.post(interaction, text)
        except discord.HTTPException:                   # written already: the post below still shows it
            log.warning("campaign %s: could not post a party award", self.ro.campaign_id)
        await self._redraw(prompt, interaction.followup.send)     # fix FX16N, N-4: a part past the post is sent too


def award_line(got, lang: str, by: Optional[str] = None) -> str:
    """Show the roll and how much Sanity or Luck the hero gained after the cap."""
    rolled = "+".join(str(d) for d in got.dice) if len(got.dice) > 1 else ""
    shown = f"{got.total}" + (f" ({rolled})" if rolled else "")
    line = render("fx17c3_luck_line" if got.luck else "b16n_award_line", lang,
                  name=got.name, award=got.typed, rolled=shown, old=got.old, new=got.new,
                  max=got.maximum, gained=got.gained)
    if got.total > 0 and got.cut:
        line += " " + render("fx17c3_luck_cut" if got.luck else "b16n_award_cut", lang, gained=got.gained, max=got.maximum)
    if by:
        line += " " + render("b16n_award_by", lang, keeper=by)
    return line


class KeeperWhichView(QuestionView):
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


__all__ = ["AwardModal", "AwardPromptView", "KeeperWhichView", "PromptView", "award_line", "ReadoutView", "party_command", "readout_text"]
