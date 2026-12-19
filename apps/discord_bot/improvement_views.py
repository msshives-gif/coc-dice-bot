"""Lane B3 on Discord: the Tick button on a roll, the development phase (`/keeper development`, `/character
development`) and the text they post. The decisions are in cocbot/rolls/improvement.py. In memory only: after a restart
the buttons no longer answer (a tick can then be set by hand with `/character tick`)."""
from __future__ import annotations

import logging
from typing import Dict, Optional

import discord

from cocbot.characters.service import CharacterError, NotFound
from cocbot.db.connection import get_conn
from cocbot.i18n import label, localize, render
from cocbot.rolls import improvement as imp
from cocbot.rolls.service import Roll, RollService

log = logging.getLogger(__name__)
DEVELOPMENT_WINDOW_SECONDS = 12 * 60 * 60       # the phase's message answers for a session's evening


def _lang(db_path: str, interaction) -> str:
    from apps.discord_bot.roll_views import _lang as lang_of
    return lang_of(db_path, interaction.user.id, getattr(interaction, "locale", None))


async def _private(interaction, text: str) -> None:
    from apps.discord_bot.roll_views import _reply
    await _reply(interaction, text)


def skill_name(conn, key: str, lang: str) -> str:
    """The skill's name in the viewer's language (a specialization with its family), without the roll's "(base)"."""
    from cocbot.db.repo_skill_defs import skill_display_names
    from cocbot.specializations import names_for
    out = []
    for code in (("en", "zh") if lang == "both" else ("zh" if lang == "zh" else "en",)):
        names = skill_display_names(conn, [key], code)
        names.update(names_for(conn, [key], code))
        out.append(names.get(key, key))
    return " · ".join(dict.fromkeys(out))


def tick_button(db_path: str, roll: Roll, lang: str) -> discord.ui.Button:
    with get_conn(db_path) as conn:
        name = skill_name(conn, roll.subject_key or "", lang)
    return discord.ui.Button(label=label("b3_btn_tick", lang, 80, skill=name), emoji="📈",
                             style=discord.ButtonStyle.success)


def tick_line(conn, roll: Roll, lang: str) -> Optional[str]:
    """The roll message's line once its skill is ticked (by this roll or before it), else None."""
    if not imp.shows_ticked(conn, roll):
        return None
    return render("b3_ticked_line", lang, skill=skill_name(conn, roll.subject_key or "", lang))


async def _tick(db_path: str, interaction, roll_id: int):
    """The press itself: the roll when the tick was set now; None when the presser was answered privately."""
    lang = _lang(db_path, interaction)
    try:
        with get_conn(db_path) as conn:
            roll, new = imp.tick_from_roll(conn, interaction.user.id, roll_id)
    except NotFound:
        await _private(interaction, f"⚠️ {render('b3_tick_not_yours', lang)}")
        return None
    except CharacterError as e:
        await _private(interaction, f"⚠️ {localize(e.args[0] if e.args else str(e), lang)}")
        return None
    if not new:
        with get_conn(db_path) as conn:
            name = skill_name(conn, roll.subject_key or "", lang)
        await _private(interaction, render("b3_tick_already", lang, skill=name))
        return None
    return roll


async def press_tick(view, interaction) -> None:
    """The Tick button on a roll's message (LuckButtonView): the message is redrawn with its line and without it."""
    from apps.discord_bot.roll_views import roll_embed, roll_view
    roll = await _tick(view.db_path, interaction, view.roll_id)
    if roll is None:
        return
    with get_conn(view.db_path) as conn:
        roll = RollService(conn)._get(roll.id)
    embed = roll_embed(view.db_path, roll, view.display_name, view.lang, view.extra_lines)
    new_view = roll_view(view.db_path, roll, view.display_name, view.lang)
    message = getattr(interaction, "message", None)
    content = (getattr(message, "content", None) or None) if roll.attempt == "pushed" else None
    await interaction.response.edit_message(content=content, embed=embed, view=new_view)
    view.stop()


class OpposedTickView(discord.ui.View):
    """Lane B3: the comparison message of an opposed roll carries the Tick for the side that earns it."""

    def __init__(self, db_path: str, rolls, text: str, lang: str):
        super().__init__(timeout=imp.TICK_WINDOW_SECONDS)
        self.db_path, self.text, self.lang = db_path, text, lang
        self.buttons: Dict[int, discord.ui.Button] = {}
        for roll in rolls:
            b = tick_button(db_path, roll, lang)
            b.callback = self._press(roll.id)  # type: ignore[assignment]
            self.buttons[roll.id] = b
            self.add_item(b)

    def _press(self, roll_id: int):
        async def cb(interaction) -> None:
            roll = await _tick(self.db_path, interaction, roll_id)
            if roll is None:
                return
            self.remove_item(self.buttons.pop(roll_id))
            with get_conn(self.db_path) as conn:
                self.text += "\n" + render("b3_ticked_line", self.lang, skill=skill_name(conn, roll.subject_key or "",
                                                                                      self.lang))
            await interaction.response.edit_message(content=self.text[:2000], view=self if self.buttons else None)
            if not self.buttons:
                self.stop()
        return cb


def opposed_tick_view(db_path: str, out, text: str, lang: str) -> Optional[OpposedTickView]:
    with get_conn(db_path) as conn:
        rolls = [r for r in (out.first, out.second) if imp.offer(conn, r)]
    return OpposedTickView(db_path, rolls, text, lang) if rolls else None


# --- the development phase ---------------------------------------------------------------------------------------
def development_text(conn, dev: imp.Development, lang: str) -> str:
    inv = dev.investigator
    if not dev.gains:
        return render("b3_dev_none", lang, name=inv.name)
    lines = [render("b3_dev_title", lang, name=inv.name)]
    for g in dev.gains:
        skill = skill_name(conn, g.skill, lang)
        line = (render("b3_dev_line_up", lang, skill=skill, roll=f"{g.roll:02d}", die=g.die, old=g.old, new=g.new)
                if g.die else render("b3_dev_line_no", lang, skill=skill, roll=f"{g.roll:02d}", old=g.old))
        if g.sanity:
            line += render("b3_dev_line_san", lang, san=g.sanity)
        lines.append(f"• {line}")
    if dev.san_after is not None and dev.san_after != dev.san_before:
        lines.append(render("b3_dev_san", lang, old=dev.san_before, new=dev.san_after))
    lines.append(render("b3_dev_cleared", lang))
    return "\n".join(lines)


def run_development(db_path: str, actor_id: object, investigator_id: int, campaign_id: Optional[int], lang: str
                    ) -> str:
    from cocbot.mechanics.dice import current_rng
    with get_conn(db_path) as conn:
        dev = imp.develop(conn, actor_id, investigator_id, current_rng(), campaign_id=campaign_id)
        return development_text(conn, dev, lang)


class DevelopmentView(discord.ui.View):
    """The phase's public message: one button per participant, for its player (or a Keeper of the campaign)."""

    def __init__(self, db_path: str, campaign_id: int, participants, lang: str):
        super().__init__(timeout=DEVELOPMENT_WINDOW_SECONDS)
        self.db_path, self.campaign_id, self.lang = db_path, campaign_id, lang
        self.buttons: Dict[int, discord.ui.Button] = {}
        for inv_id, name in participants[:25]:
            b = discord.ui.Button(label=label("b3_dev_btn", lang, 80, name=name), emoji="📈",
                                  style=discord.ButtonStyle.primary)
            b.callback = self._press(inv_id)  # type: ignore[assignment]
            self.buttons[inv_id] = b
            self.add_item(b)

    def _press(self, inv_id: int):
        async def cb(interaction) -> None:
            lang = _lang(self.db_path, interaction)
            try:
                text = run_development(self.db_path, interaction.user.id, inv_id, self.campaign_id, self.lang)
            except CharacterError as e:
                await _private(interaction, f"⚠️ {localize(e.args[0] if e.args else str(e), lang)}")
                return
            await interaction.response.send_message(text[:2000], allowed_mentions=discord.AllowedMentions.none())
            button = self.buttons.get(inv_id)
            message = getattr(interaction, "message", None)
            if button is not None and message is not None and not button.disabled:
                button.disabled = True
                try:
                    await message.edit(view=self)
                except discord.HTTPException:       # pragma: no cover - message gone
                    log.warning("Could not update the development phase message")
        return cb


async def keeper_development(interaction, ctx, camp) -> None:
    """`/keeper development`: Keeper roles only; one public message with a button per active participant."""
    from apps.discord_bot.views import reply_error
    from cocbot.campaigns.service import CampaignService
    from cocbot.db import repo_investigators as repo
    try:
        with get_conn(ctx.db_path) as conn:
            svc = CampaignService(conn)
            svc.require_keeper(interaction.user.id, camp.id)
            people = []
            for p in svc.active_participants(camp.id):
                inv = repo.get(conn, p.investigator_id)
                if inv is not None:
                    people.append((inv.id, inv.name))
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    if not people:
        await interaction.response.send_message(render("b3_dev_no_participants", ctx.lang, campaign=camp.name),
                                                ephemeral=True)
        return
    view = DevelopmentView(ctx.db_path, camp.id, people, ctx.lang)
    await interaction.response.send_message(render("b3_dev_open", ctx.lang, campaign=camp.name), view=view,
                                            allowed_mentions=discord.AllowedMentions.none())


__all__ = ["DevelopmentView", "OpposedTickView", "development_text", "keeper_development", "opposed_tick_view",
           "press_tick", "run_development", "tick_button", "tick_line"]
