"""Build the check result and its reminders from a stored roll."""
from __future__ import annotations

import dataclasses
from typing import Optional, Sequence

import discord

from apps.discord_bot.play.rolls.check_embed import CheckEmbedInput, check_card, BAND_LABELS, CHECK_WORDS, GOLD, LIGHT_GREY
from engine.discord import cards
from engine.text import limits
from engine.table.records import Display, Section

from cocbot.rolls.outcome import outcome
from cocbot.campaigns.checks import rules_note
from cocbot.campaigns.sanity_loss import can_offer, standing_loss
from cocbot.campaigns.service import CampaignService
from cocbot.characters.check_target import named_roll_for
from cocbot.ui.sheet_changes import earlier_ammo
from engine.storage.connection import get_conn
from engine.text.i18n import label, render
from cocbot.rolls.rules import luck_kind_reason, NO_DICE_SUBJECTS
from cocbot.rolls.service import Roll, RollService
from cocbot.ui.roll_text import result_lines, actor_name
from cocbot.pulp.roll_talent_service import MAX_COMPONENTS, RollTalentService
from cocbot.ui.roll_talent_text import roll_talent_lines
from cocbot.rolls.combined import shown_numbers, dice_line, lines as combined_lines, title as combined_title
from cocbot.pulp.table_effects import bout_done
from cocbot.pulp.augment import lines as augment_lines
from cocbot.campaigns.concealed import concealed_campaign
from cocbot.pulp.psychoanalysis import as_psy
from cocbot.pulp.roll_actions import heal_roll
from cocbot.campaigns.sanity_bouts import trigger_line
from cocbot.rolls.luck_pow import available
from engine.table import audience


def campaign_name(conn, roll: Roll) -> Optional[str]:
    if roll.campaign_id is None:
        return None
    camp = CampaignService(conn)._campaign(roll.campaign_id)
    return camp.name if camp else None


def outsider_line(conn, roll: Roll, display_name: str, lang: str) -> Optional[str]:
    """Explain a nonparticipant's options in a campaign channel. A Keeper who
    passed a healing check needs the adjustment command instead of join advice."""
    if roll.campaign_id is None or roll.luck_scope != "none":
        return None
    svc = CampaignService(conn)
    camp = svc._campaign(roll.campaign_id)
    if camp is None:
        return None
    if audience.is_gm(svc.conn, camp.id, roll.user_id):
        skill = heal_roll(roll)
        if skill and outcome(skill).passed and not roll.replaced_by and not concealed_campaign(conn, roll.id):
            return render("check_keeper_heal", lang)
        return None
    member = svc._member(camp.id, roll.user_id)
    # the hint (how to join, or the waiting request) only while it is still true when drawn
    if svc._active_participant_of_user(camp.id, roll.user_id) is not None:
        code = "un_check_outsider_was"
    elif member is not None and member.status == "requested":
        code = "un_check_pending"
    else:
        code = "un_check_outsider"
    return render(code, lang, name=roll.investigator_name or display_name, campaign=camp.name)


def luck_and_talent_display(conn, roll: Roll, push: int = 0):
    """(Luck eligible now, the roll's TalentDisplay): the talent rows of its chain and the parts that get a
    button. roll_embed and roll_view both ask here, so the lines and the buttons agree. ``push``
    keeps places for the Push and next-step buttons (a count)."""
    svc = RollService(conn)
    eligible = svc.luck_status(roll.user_id, roll.id).eligible
    return eligible, RollTalentService(conn).display(roll, luck_eligible=eligible,
                                                     room=MAX_COMPONENTS - int(push))


def roll_card(db_path: str, roll: Roll, display_name: str, lang: str,
              extra_lines: Sequence[str] = (), buttons: bool = True, show_conditions: bool = True) -> Display:
    """The check result, built only from the stored roll and its talent rows (so it looks the same before and
    after Luck). ``extra_lines`` are shown after the talent lines. ``buttons=False``: a message with no talent
    buttons (the Keeper's concealed check), so no line says to press one."""
    with get_conn(db_path) as conn:
        name = campaign_name(conn, roll)
        away = None
        if roll.investigator_id and roll.luck_scope != "campaign" and not concealed_campaign(conn, roll.id):
            away = CampaignService(conn).playing_elsewhere(roll.investigator_id, roll.campaign_id or 0)
        outside = (render("check_other_channel", lang, name=roll.investigator_name or display_name, campaign=away.name)
                   if away and roll.guild_id is not None else outsider_line(conn, roll, display_name, lang))
        _, display = luck_and_talent_display(conn, roll)
        # Resilient directs the Keeper to enter the loss. A preset can leave a
        # re-entry button after a positive loss, or no button at all after zero.
        if roll.luck_scope == "campaign" and any(h.talent == "resilient" for h in display.manual):
            if not buttons or not can_offer(conn, roll) or standing_loss(conn, roll.id) is not None:
                display = dataclasses.replace(display, manual=tuple(h for h in display.manual if h.talent != "resilient"))
        from apps.discord_bot.play.rolls.after_roll import result_lines as next_lines
        steps = next_lines(conn, roll, lang)                  # a next step taken on the roll
        from apps.discord_bot.play.rolls.after_roll import consequence_title
        heading = consequence_title(conn, roll, lang)
        one_lines = natural_one_lines(roll, lang, conn)
        bout = roll.campaign_id is not None and bout_done(conn, roll.id)
        from apps.discord_bot.play.rolls.improvement_views import tick_line
        ticked = tick_line(conn, roll, lang)                  # the skill is ticked for improvement
        if ticked:
            steps = steps + [ticked]
        from apps.discord_bot.play.combat.combat_result import result_lines as combat_lines
        ammo = earlier_ammo(conn, f"roll:{roll.id}") if not roll.private else ""
        combat = combat_lines(conn, roll, lang)
        result = outcome(roll)
        if not result.malfunction:
            steps += combat
        steps = steps + augment_lines(conn, roll, lang)       # an augmented use, compared twice
        from apps.discord_bot.play.rolls.improvement_views import missed_ticks
        if buttons or concealed_campaign(conn, roll.id) is None:
            steps += missed_ticks(conn, roll, lang)
        psy = as_psy(roll) if roll.rules.ruleset == "pulp" and not roll.replaced_by else None
        if psy and outcome(psy).passed:
            steps.append(render("fx18z_psy", lang))
        reminder = trigger_line(conn, lang, roll) if show_conditions else ""
        from apps.discord_bot.play.wounds.hit_resistance import result_line
        failure = result_line(conn, roll, lang) if display.rows else None
    if not buttons:
        display = dataclasses.replace(display, buttons=(), overflow=frozenset())
    if outside is not None:              # no campaign label, no Luck footer
        name = None
    talent_lines = roll_talent_lines(display, roll, lang, bout_done=bout, consequence_line=failure)
    actor = actor_name(roll, display_name)
    candidates = roll.dice.get("candidates") if roll.bonus_penalty else None
    inp = CheckEmbedInput(
        actor_name=actor,
        skill_name_display=roll.subject_label if roll.combined is None else combined_title(roll),
        combined_lines=[dice_line(roll, lang), *combined_lines(roll, lang)] if roll.combined else (),
        skill_value=roll.target,
        rolled=roll.natural,
        effective=shown_numbers(roll) if roll.luck_spent else None,
        bp_dice=abs(roll.bonus_penalty),
        bp_mode="bonus" if roll.bonus_penalty > 0 else "penalty" if roll.bonus_penalty < 0 else None,
        bp_candidates=candidates,
        base_value=roll.base_value,
        rules=roll.rules.to_check_rules(),
        # an opposed roll takes no Luck, so its note does not name Luck spending
        context_note=(rules_note(name, roll.rules_version, roll.rules,
                                 luck=luck_kind_reason(roll.facts()) is None and roll.opposed_of is None, lang=lang)
                      if name else None),
        # A fumble keeps its heading even when a required difficulty was missed.
        level_override=result.level,
        extra_lines=([outside] if outside else []) + result_lines(roll, lang, keeper=not away) + talent_lines + steps
        + one_lines + list(extra_lines),
        roll_id=roll.id,
        words=check_words(lang),
    )
    card = check_card(inp)
    title, colour, text = card.title, card.colour, "\n".join(card.lines)
    if heading:
        title, colour = heading.replace("{title}", title), GOLD
    if roll.subject_key == "SAN" and not result.passed:
        action = render("rs3_involuntary", lang)
        if action in text:
            text = action + "\n" + text.replace("\n" + action, "", 1)
    if result.waiting:
        title, colour = f"{roll.subject_label} — {render('fx17b2_pending', lang)}", GOLD
    sections = ()
    if reminder:
        if len(text) + len(reminder) < limits.DESCRIPTION:
            text += "\n" + reminder
        else:
            sections = (Section(lines=(reminder,)),)
    above = 0                           # the receipt's lines above the carried ammunition line
    if result.malfunction:              # a thrown or demolitions dud spends its item: its lines stay above that line
        text = "\n".join([*combat, text])
        above = len("\n".join(combat).split("\n")) if combat else 0
    if roll.opposed_by:
        title = label("po_answered_line", lang, limits.TITLE, id=roll.opposed_by, skill=roll.subject_label)
        colour = LIGHT_GREY
    # The ammunition the attack spent, kept when the post is drawn again (as announcer.Receipt put it the first time).
    return dataclasses.replace(card, title=title, colour=colour, lines=tuple(text.split("\n")), sections=sections,
                               receipt=ammo, receipt_at=above)


def roll_embed(db_path: str, roll: Roll, display_name: str, lang: str,
               extra_lines: Sequence[str] = (), buttons: bool = True, show_conditions: bool = True) -> discord.Embed:
    """The check result as the engine draws it (engine/discord/cards.py), from ``roll_card``."""
    return cards.draw(roll_card(db_path, roll, display_name, lang, extra_lines, buttons, show_conditions), lang)


def check_words(lang: str):
    """The roll embed's words in the viewer's language (apps.discord_bot.play.rolls.check_embed.CHECK_WORDS); None for
    English, which is upstream's own text."""
    if lang == "en":
        return None
    words = {k: render(f"b16p1_w_{k}", lang) for k in CHECK_WORDS}
    words.update({band: render(f"b16p1_band_{level.name}", lang) for level, band in BAND_LABELS.items()})
    return words


def natural_one_lines(roll, lang: str, conn=None) -> list:
    """A natural 01 on a Luck or Sanity roll carries one reminder of what the book gives for it
    (Keeper Rulebook pp. 179 and 419 for Luck, p. 169 for Sanity)."""
    if roll is None or roll.subject_kind != "characteristic" or int(roll.natural or 0) != 1:
        return []
    key = str(roll.subject_key).upper()
    if key == "LUCK" and conn is not None:
        if not available(conn, roll):
            return [render("fx18v_pow_used", lang)]
    return ([render("cs_s_luck_01", lang)] if key == "LUCK" else [render("cs_s_san_01", lang)] if key == "SAN" else [])


def difficulty_dropped_line(args, roll, lang: str) -> list:
    """The line a /check of SAN or Luck asked at Hard or Extreme carries (empty otherwise).
    A check typed as Idea carries the line saying what an Idea roll is (Keeper Rulebook pp. 90, 199-200)."""
    if roll is not None and named_roll_for(str(getattr(args, "target_or_skill", "") or "")) == "idea":
        return [render("b16p1_idea", lang)]           # INT: never a Luck or Sanity roll
    if getattr(args, "difficulty", "regular") == "regular" or roll is None or roll.subject_kind != "characteristic":
        return []
    if str(roll.subject_key).upper() not in NO_DICE_SUBJECTS:
        return []
    return [render("sw_s_regular_only", lang)]
