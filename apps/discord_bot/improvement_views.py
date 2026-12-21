"""On Discord: the Tick button on a roll, the development phase (`/keeper development`, `/character
development`) and the text they post. The decisions are in cocbot/rolls/improvement.py. In memory only: when their time
is up the buttons are removed from a public message (pulp_next.hold / drop_buttons); after a restart they no longer
answer (a tick can then be set by hand with `/character tick`, and `/keeper development` posted again)."""
from __future__ import annotations

import logging
import re
from typing import Dict, Optional

import discord

from apps.discord_bot import announcer

from apps.discord_bot.questions import Decision, QuestionView

from cocbot.rolls.outcome import outcome
from cocbot.characters.service import CharacterError, NotFound
from cocbot.db.connection import get_conn
from cocbot.i18n import label, localize, localized_names, render
from cocbot.rolls import improvement as imp
from cocbot.rolls.service import Roll, RollService

log = logging.getLogger(__name__)
DEVELOPMENT_WINDOW_SECONDS = 12 * 60 * 60       # the phase's message answers for a session's evening


def pow_button(db_path, roll_id, lang, private):
    from cocbot.rolls.luck_pow import improve
    button = discord.ui.Button(label=label("fx18v_pow_btn", lang, 80), style=discord.ButtonStyle.primary)

    async def press(interaction):
        try:
            with get_conn(db_path) as conn:
                name, old, check, gain, new, before, after = improve(conn, interaction.user.id, roll_id, interaction.id)
        except CharacterError as e:
            await _private(interaction, localize(e.args[0], _lang(db_path, interaction)))
            return
        text = render("fx18v_pow_roll", lang, name=name, id=roll_id, check=check, old=old)
        text += " " + (render("fx18v_pow_gain", lang, gain=gain, old=old, new=new, before=before, after=after)
                       if gain else render("fx18v_pow_none", lang))
        if gain and new < old + gain:
            text += " " + render("fx18v_pow_cap", lang, cap=new)
        if private:
            await interaction.response.send_message(text, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
        else:
            await announcer.post(interaction, text)
        view = button.view
        if view is not None and getattr(interaction, "message", None) is not None:
            view.remove_item(button)
            try:
                await interaction.message.edit(view=view if view.children else None)
            except discord.HTTPException:
                log.warning("Could not remove the POW button for roll %s", roll_id)

    button.callback = press
    return button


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
        name = names.get(key, key)
        if code == "en":                # "Language(Own)" as the sheet's "Language (Own)"
            name = re.sub(r"(?<=\w)\(", " (", name)
        out.append(name)
    return " · ".join(dict.fromkeys(out))


def tick_button(db_path: str, roll: Roll, lang: str, *, cost_pending=False) -> discord.ui.Button:
    with get_conn(db_path) as conn:
        name = _names(conn, roll, lang)
    code = "tr2_tick_after" if cost_pending else "b3_btn_tick"
    button = discord.ui.Button(label=label(code, lang, 80, skill=name), emoji="📈",
                               style=discord.ButtonStyle.secondary if cost_pending else discord.ButtonStyle.success)

    Decision(button).ask(db_path, "tick", "opener", user=roll.user_id, roll=roll.id,
                         investigator=roll.investigator_id, campaign=roll.campaign_id,
                         data=dict(version=roll.state_version))
    return button


def withdrawn_line(db_path: str, skill_key: str, lang: str) -> str:
    """The line saying the tick this roll had set is taken back (imp.withdraw_unearned)."""
    with get_conn(db_path) as conn:
        # a combined roll's skills come "+"-joined (imp.withdraw_unearned)
        names = " + ".join(skill_name(conn, k, lang) for k in skill_key.split("+"))
        return render("b3_tick_withdrawn", lang, skill=names)


def _names(conn, roll: Roll, lang: str) -> str:
    """The skill (or, on a combined roll, every skill) the roll's Tick sets."""
    keys = imp.tick_keys(conn, roll) or [roll.subject_key or ""]
    return " + ".join(skill_name(conn, k, lang) for k in keys)


def missed_ticks(conn, roll, lang):
    """Explain each successful skill separately, including the plain side of a combined roll."""
    from cocbot.rolls.combined import subject_rolls
    from cocbot.ui.roll_text import improvement_line
    if roll.investigator_id is None or (roll.opposed_of == roll.id and roll.opposed_by is None):
        return []
    sides = subject_rolls(roll)
    lines = []
    for side in sides:
        if side.subject_kind != "skill" or not outcome(side).subjects[0].passed:
            continue
        opposed = imp.opposed_earns(conn, roll) if roll.opposed_of is not None else None
        if not side.improvement_eligible or opposed is False or outcome(side).malfunction:
            why = improvement_line(side, lang, opposed)
            lines.append(f"{side.subject_label} · {why}" if roll.combined else why)
        elif imp.before_phase(conn, roll):
            lines.append(render("b16p1_tick_before_phase", lang))
    if any(s.subject_kind == "skill" and outcome(s).subjects[0].passed and s.improvement_eligible for s in sides):
        lines.extend(render("fx16b_tick_unheld", lang, localized_names(conn), skill=skill_name(conn, k, lang), why=why)
                     for k, why in imp.unheld(conn, roll))
    return lines


def heal_tick_hint(db_path, roll_id, lang):
    with get_conn(db_path) as conn:
        roll = RollService(conn)._get(roll_id)
        if roll and imp.offer(conn, roll):
            return "\n" + render("tr1_heal_tick", lang, name=roll.investigator_name, id=roll_id)
    return ""


def tick_line(conn, roll: Roll, lang: str) -> Optional[str]:
    """The roll message's line once its skill is ticked (by this roll or before it), else None."""
    if not imp.shows_ticked(conn, roll):
        return None
    keys = [k for k in imp.tick_keys(conn, roll) if imp.is_ticked(conn, roll.investigator_id, k)]
    return render("b3_ticked_line", lang, skill=" + ".join(skill_name(conn, k, lang) for k in keys))


def _unheld_lines(db_path: str, roll_id: int, lang: str) -> list:
    """A line per subject whose own result earned a tick that could not be set, with the reason."""
    with get_conn(db_path) as conn:
        roll = RollService(conn)._get(int(roll_id))
        return [render("fx16b_tick_unheld", lang, localized_names(conn), skill=skill_name(conn, k, lang), why=why)
                for k, why in imp.unheld(conn, roll)]


async def _tick(db_path: str, interaction, roll_id: int, question):
    """The press itself: the roll when the tick was set now; None when the presser was answered privately."""
    lang = _lang(db_path, interaction)
    try:
        with question.answering(interaction, "tick") as conn:
            roll, new = imp.tick_from_roll(conn, interaction.user.id, roll_id)
    except NotFound:
        await _private(interaction, f"⚠️ {render('b3_tick_not_yours', lang)}")
        return None
    except CharacterError as e:
        lines = _unheld_lines(db_path, roll_id, lang)      # which skill, and why
        await _private(interaction, "\n".join(f"⚠️ {x}" for x in lines) if lines else
                       f"⚠️ {localize(e.args[0] if e.args else str(e), lang)}")
        return None
    if not new:
        with get_conn(db_path) as conn:
            name = _names(conn, roll, lang)
        await _private(interaction, render("b3_tick_already", lang, skill=name))
        return None
    return roll


async def press_tick(view, interaction) -> None:
    """The Tick button on a roll's message (LuckButtonView): the message is redrawn with its line and without it."""
    from apps.discord_bot.roll_views import roll_embed, roll_view
    roll = await _tick(view.db_path, interaction, view.roll_id, view.tick_button.question)
    if roll is None:
        return
    with get_conn(view.db_path) as conn:
        roll = RollService(conn)._get(roll.id)
    embed = roll_embed(view.db_path, roll, view.display_name, view.lang, view.extra_lines)
    new_view = roll_view(view.db_path, roll, view.display_name, view.lang)
    message = getattr(interaction, "message", None)
    content = getattr(message, "content", None) or None          # the text above the embed stays as it was
    changes = announcer.Receipt(message=message)
    if not roll.private:
        changes.attach(embed)
    await interaction.response.edit_message(content=content, embed=embed, view=new_view)
    if not roll.private:
        changes.claim()
    from apps.discord_bot.pulp_next import hold
    hold(new_view, message)
    view.stop()
    lines = _unheld_lines(view.db_path, roll.id, _lang(view.db_path, interaction))     # a skill the press could not tick
    if lines:
        await interaction.followup.send("\n".join(f"⚠️ {x}" for x in lines)[:2000], ephemeral=True)


class OpposedTickView(QuestionView):
    """The comparison message of an opposed roll carries the Tick for the side that earns it."""

    def __init__(self, db_path: str, rolls, text: str, lang: str):
        super().__init__(timeout=imp.TICK_WINDOW_SECONDS)
        self.db_path, self.text, self.lang = db_path, text, lang
        self.message = None                 # held by the sender (pulp_next.hold): the buttons go when time is up
        self.buttons: Dict[int, discord.ui.Button] = {}
        self.hints = {}
        for roll in rolls:
            self.hints[roll.id] = render("tr1_tick", lang, name=roll.investigator_name)
            b = tick_button(db_path, roll, lang)
            b.callback = self._press(roll.id)  # type: ignore[assignment]
            self.buttons[roll.id] = b
            self.add_item(b)

    def _press(self, roll_id: int):
        async def cb(interaction) -> None:
            roll = await _tick(self.db_path, interaction, roll_id, self.buttons[roll_id].question)
            if roll is None:
                return
            self.remove_item(self.buttons.pop(roll_id))
            self.text = self.text.replace(self.hints.pop(roll_id) + "\n", "", 1)
            changes = announcer.Receipt(message=getattr(interaction, "message", None))
            line = changes.text
            fits = len(self.text) + 1 + len(line) <= 2000
            if fits and line:
                self.text += "\n" + line
            # the comparison's other buttons (the attacker swap) stay
            await interaction.response.edit_message(content=self.text, view=self if self.children else None)
            if line and not fits:
                await interaction.followup.send(line, allowed_mentions=discord.AllowedMentions.none())
            changes.claim()
            if not self.children:
                self.stop()
        return cb

    async def on_timeout(self) -> None:
        from apps.discord_bot.pulp_next import drop_buttons
        await drop_buttons(self)


def opposed_tick_view(db_path: str, out, text: str, lang: str) -> Optional[OpposedTickView]:
    with get_conn(db_path) as conn:
        rolls = [r for r in (out.first, out.second) if imp.offer(conn, r)]
    return OpposedTickView(db_path, rolls, text, lang) if rolls else None


# --- the development phase ---------------------------------------------------------------------------------------
def development_text(conn, dev: imp.Development, lang: str) -> str:
    inv = dev.investigator
    if not dev.gains and not dev.skipped:
        return render("b3_dev_none", lang, name=inv.name)
    lines = [render("b3_dev_title", lang, name=inv.name)]
    for g in dev.gains:
        skill = skill_name(conn, g.skill, lang)
        line = (render("b3_dev_line_up", lang, skill=skill, roll=f"{g.roll:02d}", die=g.die, old=g.old, new=g.new)
                if g.die else render("b3_dev_line_no", lang, skill=skill, roll=f"{g.roll:02d}", old=g.old))
        if g.sanity:
            line += render("b3_dev_line_san", lang, san=g.sanity)
        lines.append(f"• {line}")
    for key, why in dev.skipped:
        lines.append("• " + render("fx17a2_skipped", lang, localized_names(conn), skill=key, why=why))
    if dev.san_rolled and getattr(dev, "san_held", False):        # Permanently insane holds
        lines.append(render("b14s_dev_san_held" if dev.campaign_id is not None else "fx14m_dev_san_held_carried", lang,
                            name=inv.name, rolled=dev.san_rolled, san=dev.san_before))     # carried
    elif dev.san_rolled and dev.san_before is not None:
        gained = (dev.san_after or 0) - dev.san_before
        if gained != dev.san_rolled:
            lines.append(render("b3_dev_san_max", lang, old=dev.san_before, new=dev.san_after, gained=gained,
                                rolled=dev.san_rolled, max=dev.san_max))
    lines.append(render("b3_dev_cleared", lang))
    return "\n".join(lines)


def run_development(db_path: str, actor_id: object, investigator_id: int, campaign_id: Optional[int], lang: str,
                    channel_id: object = None) -> str:
    from cocbot.mechanics.dice import current_rng
    with get_conn(db_path) as conn:
        dev = imp.develop(conn, actor_id, investigator_id, current_rng(), campaign_id=campaign_id,
                          channel_id=channel_id)
        return development_text(conn, dev, lang)


BUTTONS_PER_MESSAGE = 25                        # Discord's limit: a phase with more participants posts more messages


def participant_question(question, db, kind, cid, iid, data):
    from cocbot.campaigns.service import CampaignService
    with get_conn(db) as conn:
        svc = CampaignService(conn)
        person = svc._participant(cid, iid)
        inv = svc._view(person)
    question.ask(db, kind, "either", user=person.user_id, campaign=cid, investigator=iid,
                 data=data, amounts={"san": inv.san})


class DevelopmentView(QuestionView):
    """One of the phase's public messages: one button per participant (at most 25), for its player (or a Keeper of
    the campaign). Its buttons are removed when its time is up (pulp_next.hold, set by the sender)."""

    def __init__(self, db_path: str, campaign_id: int, participants, lang: str):
        super().__init__(timeout=DEVELOPMENT_WINDOW_SECONDS)
        self.db_path, self.campaign_id, self.lang = db_path, campaign_id, lang
        self.message = None
        self.buttons: Dict[int, discord.ui.Button] = {}
        for inv_id, name in participants[:BUTTONS_PER_MESSAGE]:
            b = discord.ui.Button(label=label("b3_dev_btn", lang, 80, name=name), emoji="📈",
                                  style=discord.ButtonStyle.primary)
            b.callback = self._press(inv_id)  # type: ignore[assignment]
            self.buttons[inv_id] = b
            participant_question(Decision(b), db_path, "develop", campaign_id, inv_id, dict(name=name))
            self.add_item(b)

    async def on_timeout(self) -> None:
        from apps.discord_bot.pulp_next import drop_buttons
        await drop_buttons(self)

    def _press(self, inv_id: int):
        async def cb(interaction) -> None:
            from apps.discord_bot.pulp_cog import send_parts
            lang = _lang(self.db_path, interaction)
            with get_conn(self.db_path) as conn:            # the campaign has ended since
                from cocbot.campaigns.service import CampaignService
                camp = CampaignService(conn)._campaign(self.campaign_id)
            if camp is not None and camp.status != "active":
                await _private(interaction, render("cs_k_dev_ended", lang, campaign=camp.name))
                return
            try:
                with self.buttons[inv_id].question.answering(interaction, "develop"):
                    text = run_development(self.db_path, interaction.user.id, inv_id, self.campaign_id, self.lang,
                                       channel_id=getattr(interaction, "channel_id", None))
            except CharacterError as e:
                await _private(interaction, f"⚠️ {localize(e.args[0] if e.args else str(e), lang)}")
                return
            helper = self_help_view(self.db_path, self.campaign_id, inv_id, self.lang)    # then self-help
            if helper:
                text += "\n" + helper.stakes()
            await send_parts(interaction, text, public=True, allowed_mentions=discord.AllowedMentions.none(),
                             view=helper)
            button = self.buttons.get(inv_id)
            message = getattr(interaction, "message", None)
            if button is not None and message is not None and not button.disabled:
                button.disabled = True
                try:
                    await message.edit(view=self)
                except discord.HTTPException:       # pragma: no cover - message gone
                    log.warning("Could not update the development phase message")
        return cb


# --- self-help, once per phase, after the skill rolls (cocbot.campaigns.self_help) -------------------------
def self_help_text(res, lang: str) -> str:
    """The public post of a self-help roll or its skip."""
    from cocbot.ui.keeper_text import resource_name
    if res.skipped:
        return render("sw_k_sh_skipped", lang, name=res.name)
    code = "fx18v_sh_roll" if len(res.candidates) == 3 else "sw_k_sh_rolled_bonus"
    rolled = (render(code, lang, roll=f"{res.roll:02d}", dice=", ".join(f"{c:02d}" for c in
                                                                                         res.candidates),
                     san=res.target)
              if res.key else render("sw_k_sh_rolled", lang, roll=f"{res.roll:02d}", san=res.target))
    box = getattr(res, "key_box", None)
    head = (render("fx13k_sh_head_key_named", lang, name=res.name, box=label(f"b1_box_{box}", lang, 200)) if box
            else render("sw_k_sh_head_key" if res.key else "sw_k_sh_head", lang, name=res.name))
    lines = [head, rolled]
    if res.success:
        lines.append(render("sw_k_sh_gain", lang, die=f"1D{res.die}", gained=res.gained))
    else:
        lines.append(render("sw_k_sh_loss", lang))
        lines.append(render("rs3_involuntary", lang))
        if getattr(res, "halved", False):       # (Keeper Rulebook p. 169)
            lines.append(render("b16n_hardened_halved", lang, name=res.name, rolled=1,
                                loss=res.san_before - res.san_after))
    if res.san_after != res.san_before:
        if res.san_after < res.san_before:      # downtime, not a game day's loss
            # at 0 it brings Permanently insane (said below), so not "brings no insanity"
            lines.append(render("fx13k_sh_downtime" if res.san_after > 0 else "fx13x_sh_downtime_zero", lang))
    elif res.success:
        lines.append(render("sw_k_sh_at_max", lang, max=res.maximum))
    if getattr(res, "permanent", False):
        lines.append(render("fx13k_sh_permanent_now", lang, name=res.name))
        if res.ruleset == "pulp":
            lines.append(render("fx18z_blaze", lang))
    if getattr(res, "hardened_set", False):
        lines.append(render("b16n_hardened_set", lang, name=res.name))
    if res.key and res.success:
        lines.append(render("sw_k_sh_insanity_ended" if res.insanity_ended else "sw_k_sh_no_insanity", lang,
                            name=res.name))
    elif res.key:
        lines.append(render("sw_k_sh_key_lost", lang, name=res.name))
        if getattr(res, "key_cleared", False):  # the mark leaves the sheet and the PDF
            lines.append(render("fx13k_sh_key_cleared", lang, box=label(f"b1_box_{box}", lang, 200)))
    elif not res.success:
        lines.append(render("sw_k_sh_revise", lang))
    if res.roll == 1:
        lines.append(render("sw_k_sh_critical", lang))
    return "\n".join(lines)


class SelfHelpView(QuestionView):
    """On a participant's development post, "Self-help", "Self-help with the key connection" and "Skip"; for
    the player or a Keeper, once (the writer refuses a second time in the same phase, after a restart too)."""

    def __init__(self, db_path: str, campaign_id: int, investigator_id: int, lang: str, key_box: Optional[str] = None,
                 key_text: Optional[str] = None, *, phase=None, extra_for=None):
        super().__init__(timeout=DEVELOPMENT_WINDOW_SECONDS)
        self.phase = phase
        self.db_path, self.campaign_id, self.investigator_id, self.lang = db_path, campaign_id, investigator_id, lang
        self.message = None
        self.key_box = key_box              # the connection the key button names (None: none)
        self.key_text = key_text            # and that box's text then
        for code, emoji, style, key, skip in (("sw_k_sh_btn", "🕯️", discord.ButtonStyle.primary, False, False),
                                              ("sw_k_sh_btn_key", "💞", discord.ButtonStyle.primary, True, False),
                                              ("sw_k_sh_btn_skip", None, discord.ButtonStyle.secondary, False, True)):
            if key and key_box:                 # the connection the sheet marks, by name
                text = label("fx13k_sh_btn_key_named", lang, 80, box=label(f"b1_box_{key_box}", lang, 60))
            else:
                text = label(code, lang, 80)
            b = discord.ui.Button(label=text, emoji=emoji, style=style)
            b.callback = self._press(key, skip)  # type: ignore[assignment]
            self.add_item(b)
        if extra_for is not None:
            b = discord.ui.Button(label=label("fx18v_sh_btn", lang, 80))
            b.callback = self._press(True, False, extra_for)
            self.add_item(b)

        participant_question(self, db_path, "self_help", campaign_id, investigator_id,
                             dict(key_box=key_box, key_text=key_text, phase=phase, extra_for=extra_for))

    def stakes(self):
        from cocbot.campaigns.hardened import halved_loss
        with get_conn(self.db_path) as conn:
            loss, _ = halved_loss(conn, self.campaign_id, self.investigator_id, 1)
        text = render("tr2_stakes", self.lang, loss=loss)
        if not self.key_box:
            text += "\n" + render("tr2_no_key", self.lang)
        return text

    async def on_timeout(self) -> None:
        from apps.discord_bot.pulp_next import drop_buttons
        await drop_buttons(self)

    def _press(self, key: bool, skip: bool, extra_for=None):
        async def cb(interaction) -> None:
            from cocbot.campaigns.self_help import self_help
            lang = _lang(self.db_path, interaction)
            try:
                with self.answering(interaction, (key, skip, extra_for)) as conn:
                    res = self_help(conn, interaction.user.id, self.campaign_id, self.investigator_id, key, skip,
                                    offered_box=self.key_box, offered_text=self.key_text, offered_phase=self.phase,
                                    extra_for=extra_for)
            except CharacterError as e:
                await _private(interaction, f"⚠️ {localize(e.args[0] if e.args else str(e), lang)}")
                return
            text = self_help_text(res, self.lang)
            view = None                         # downtime: no day's total, no insanity check
            self.stop()
            message = getattr(interaction, "message", None)
            if message is not None:
                try:
                    await message.edit(view=None)
                except discord.HTTPException:       # pragma: no cover - message gone
                    log.warning("Could not remove the self-help buttons")
            from apps.discord_bot.pulp_cog import send_parts
            await send_parts(interaction, text, public=True, view=view,
                             allowed_mentions=discord.AllowedMentions.none())
        return cb


def self_help_view(db_path: str, campaign_id: Optional[int], investigator_id: int, lang: str) -> Optional[SelfHelpView]:
    """The offer, when the participant has not had self-help in the campaign's latest phase."""
    if campaign_id is None:
        return None
    from cocbot.campaigns.self_help import extra_die_for, key_text, marked_key, phase_event, used
    with get_conn(db_path) as conn:
        phase = phase_event(conn, campaign_id)
        if phase is None or used(conn, campaign_id, investigator_id, phase):
            return None
        box, text = marked_key(conn, investigator_id), key_text(conn, investigator_id)
        extra_for = extra_die_for(conn, campaign_id, investigator_id)
    return SelfHelpView(db_path, campaign_id, investigator_id, lang, box, text, phase=phase, extra_for=extra_for)


def _with_used(text: str, used, lang: str) -> str:
    """The phase's post says which tallies of a horror fell by 1 (none to say: as before)."""
    if used is None:
        return text
    counted, rows = used
    if not counted:
        return f"{text}\n{render('in_dev_again', lang)}"
    if not rows:
        return text
    def fell(one: str) -> str:              # in the reader's language, one tally a line (split at lines)
        items = ["• " + render("fx_y_dev_item_over" if r.after > r.cap else "in_dev_item", one, name=r.name,
                               creature=r.creature, before=r.before, after=r.after, cap=r.cap)
                 for r in rows]             # never "14/8"
        return "\n".join([render("in_dev_fell", one, items="").rstrip(), *items])
    said = f"{fell('en')}\n{fell('zh')}" if lang == "both" else fell(lang)
    return f"{text}\n{said}"


async def keeper_development(interaction, ctx, camp) -> None:
    """`/keeper development`: Keeper roles only, in a channel linked to the campaign; public messages with a button per
    active participant (25 to a message)."""
    from apps.discord_bot.pulp_next import hold
    from apps.discord_bot.views import reply_error
    from cocbot.campaigns.service import CampaignService
    from cocbot.db import repo_investigators as repo
    try:
        with get_conn(ctx.db_path) as conn:
            svc = CampaignService(conn)
            svc.require_keeper(interaction.user.id, camp.id)
            here = svc.campaign_for_channel(getattr(interaction, "channel_id", None))
            people = []
            for p in svc.active_participants(camp.id):
                inv = repo.get(conn, p.investigator_id)
                if inv is not None:
                    people.append((inv.id, inv.name))
            used = None
            if here is not None and here.id == camp.id and people:     # every tally of a horror falls by 1
                from cocbot.campaigns.sanity_used import development_phase
                used = development_phase(conn, interaction.user.id, camp.id, [i for i, _ in people])
                from apps.discord_bot.sanity_day_views import post_recovery, recovery_offers
                from cocbot.campaigns.sanity_day import INDEFINITE
                offers = recovery_offers(conn, ctx, camp.id, INDEFINITE)
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    if here is None or here.id != camp.id:      # its buttons raise skills and Sanity: only at the campaign's table
        await interaction.response.send_message(render("b3_dev_wrong_channel", ctx.lang, campaign=camp.name),
                                                ephemeral=True)
        return
    if not people:
        await interaction.response.send_message(render("b3_dev_no_participants", ctx.lang, campaign=camp.name),
                                                ephemeral=True)
        return
    none = discord.AllowedMentions.none()
    for n in range(0, len(people), BUTTONS_PER_MESSAGE):
        view = DevelopmentView(ctx.db_path, camp.id, people[n:n + BUTTONS_PER_MESSAGE], ctx.lang)
        if n == 0:                          # a long list of tallies goes on in more messages, not cut
            from apps.discord_bot.sanity_day_views import send_parts
            sent = await send_parts(interaction.response.send_message, interaction.followup.send,
                                    _with_used(render("b3_dev_open", ctx.lang, campaign=camp.name) + "\n"
                                               + render("sw_k_dev_more", ctx.lang), used, ctx.lang),
                                    view, allowed_mentions=none)
        else:
            sent = await interaction.followup.send(render("b3_dev_more", ctx.lang, campaign=camp.name), view=view,
                                                   allowed_mentions=none)
        hold(view, sent)
    await post_recovery(interaction, offers)
    if used is not None and not used[0]:
        # the command run again in the same phase (its buttons live in memory only) offers
        # self-help again to each participant who has not taken or skipped it; the skill rolls are not offered twice
        # here (each participant's button above rolls only the ticks still standing)
        for inv_id, name in people:
            helper = self_help_view(ctx.db_path, camp.id, inv_id, ctx.lang)
            if helper is None:
                continue
            text = render("fx13k_sh_again", ctx.lang, name=name) + "\n" + helper.stakes()
            sent = await interaction.followup.send(text, view=helper,
                                                   allowed_mentions=none)
            hold(helper, sent)


__all__ = ["DevelopmentView", "OpposedTickView", "SelfHelpView", "self_help_text", "self_help_view", "development_text", "keeper_development", "opposed_tick_view",
           "press_tick", "run_development", "tick_button", "tick_line", "withdrawn_line"]
