"""Build and open the sheet editor's Pulp options and ruleset switch panels, and label characteristic inputs."""
from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

import discord

from apps.discord_bot.campaigns.campaign_context import campaign_context_for
from apps.discord_bot.creation.creation_display import _clip
from apps.discord_bot.posts import replies
from apps.discord_bot.posts.panels import Ctx, service
from apps.discord_bot.posts.screen_tags import tag

from cocbot.campaigns.creation import creation_rules, hp_in_force, low_hp_in_force
from cocbot.characters.models import Investigator, STATUS_DRAFT
from cocbot.characters.service import CharacterError, InvalidState
from cocbot.i18n import Msg, label, render
from cocbot.mechanics import generation
from cocbot.rulesets import COC7E, PULP
from cocbot.ui.sheet_text import hp_rule_text


def rules_name(ruleset: str, lang: str) -> str:
    return render("pc_rules_pulp" if ruleset == PULP else "pc_rules_coc7e", lang)


def knacks_text(n: int, lang: str) -> str:
    """The number of talents in the message after creating a Pulp hero (0-4: docs/PULP.md 1.20)."""
    return render(f"ha_knacks_{min(max(int(n), 0), 4)}", lang)


# --- editor panels: Pulp options and the ruleset switch -----------------------------------------

def render_options(ctx: Ctx, investigator_id: int, in_campaign: Optional[bool] = None
                   ) -> Tuple[discord.Embed, "PulpOptionsView"]:
    """in_campaign None (every screen's own call): whether the hero plays in this channel's campaign is read
    from storage now, never carried from the screen that opened or drew this one."""
    from apps.discord_bot.creation.pulp_creation_views import PulpOptionsView
    with service(ctx) as svc:
        inv = svc.get(ctx.owner_id, investigator_id, include_archived=False)
        if in_campaign is None:
            in_campaign = campaign_context_for(svc, inv, ctx.channel_id) is not None
        decided = creation_rules(svc.conn, inv)       # a campaign that decides the number of talents
        from apps.discord_bot.creation.campaign_choice_views import campaign_control_shown
        campaign_button = campaign_control_shown(svc.conn, inv, ctx.owner_id, ctx.guild_id)
    if not inv.is_pulp:
        raise InvalidState(Msg("pulp_only"))
    lang = ctx.lang
    e = discord.Embed(title=f"{inv.name} — {render('pc_btn_options', lang)}"[:256], color=discord.Color.dark_gold())
    body = render("pc_options_body", lang, hp=hp_rule_text(inv, lang))
    if inv.status == STATUS_DRAFT and decided.talents is not None:
        body += "\n\n" + render("ha_options_talents_campaign", lang, n=decided.talents, campaign=decided.campaign.name)
        body += "\n\n" + render("pc_options_switch_note", lang)
    elif inv.status == STATUS_DRAFT:
        body += "\n\n" + render("pc_options_talents", lang, n=inv.creation_talents)
        body += "\n\n" + render("pc_options_switch_note", lang)
    else:          # both settings are for drafts only
        body += "\n\n" + render("pc_options_finished", lang)
    if in_campaign:
        body += "\n\n" + render("pc_options_campaign", lang)
    with service(ctx) as svc:
        # The campaign decides low HP here, regardless of the draft switch.
        forced = low_hp_in_force(svc.conn, inv)
        # Use the same HP as Finish and the PDF.
        hp = hp_in_force(svc.conn, inv).derived().hp_max
    if forced is not None:
        body += "\n\n" + render("fx13p_low_hp_campaign_low" if forced else "fx13p_low_hp_campaign_full", lang,
                                campaign=decided.campaign.name, hp="—" if hp is None else hp)
    e.description = _clip(body, 4096)
    view = PulpOptionsView(ctx, inv, in_campaign, campaign_talents=decided.talents, campaign_button=campaign_button,
                           low_decided=forced is not None)
    return e, tag(view, "options", inv.id)


async def show_options(interaction: discord.Interaction, ctx: Ctx, investigator_id: int,
                       in_campaign: Optional[bool] = None) -> None:
    try:
        embed, view = render_options(ctx, investigator_id, in_campaign)
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    await interaction.response.edit_message(content=None, embed=embed, view=view)


def switch_pools(conn, investigator_id: int, drops_occupation: bool) -> List[Tuple[str, int]]:
    """The pools of points a ruleset switch clears, with the points spent in each now
    ((pool, points), spent ones only): every pool when the occupation goes (InvestigatorService.switch_ruleset deletes
    every points row then), else the archetype's alone. Points on skills the new ruleset lacks are in "ruleset_skills"."""
    r = conn.execute("SELECT COALESCE(SUM(occupation_points), 0), COALESCE(SUM(interest_points), 0), "
                     "COALESCE(SUM(package_points), 0), COALESCE(SUM(archetype_points), 0) "
                     "FROM investigator_skill_points WHERE investigator_id=?", (int(investigator_id),)).fetchone()
    spent = dict(zip(("occupation", "interest", "package", "archetype"), (int(x or 0) for x in r)))
    pools = ("occupation", "interest", "package", "archetype") if drops_occupation else ("archetype",)
    return [(p, spent[p]) for p in pools if spent[p]]


def cleared_text(codes: Sequence[str], lang: str) -> str:
    """The cleared codes as words, one list."""
    return render("pc_list_sep", lang).join(render(f"pc_cleared_{c}", lang) for c in codes)


def render_ruleset(ctx: Ctx, investigator_id: int) -> Tuple[discord.Embed, "RulesetView"]:
    """The switch confirmation: what the rules change (docs/PULP.md 1.3-1.7) and exactly what the switch
    would clear for this hero (InvestigatorService.preview_switch_ruleset; its refusals,
    such as an age outside 15-90, come before any button)."""
    from apps.discord_bot.creation.pulp_creation_views import RulesetView
    with service(ctx) as svc:
        inv = svc.get(ctx.owner_id, investigator_id, include_archived=False)
        if inv.status != STATUS_DRAFT:
            raise InvalidState(Msg("ruleset_draft_only"))
        target = COC7E if inv.is_pulp else PULP
        will_clear = svc.preview_switch_ruleset(ctx.owner_id, investigator_id, target)
        pools = switch_pools(svc.conn, investigator_id, "occupation" in will_clear)
    lang = ctx.lang
    e = discord.Embed(title=f"{inv.name} — {render('pc_btn_rules', lang, rules=rules_name(target, lang))}"[:256],
                      color=discord.Color.dark_gold())
    clears = (render("pc_ruleset_will_clear", lang, list=cleared_text(will_clear, lang)) if will_clear
              else render("pc_ruleset_clears_nothing", lang))
    if pools:                           # every pool of points it clears, with what is spent now
        clears += "\n" + render("cs_p_switch_pools", lang, list=render("pc_list_sep", lang).join(
            render(f"cs_p_pool_{p}", lang, n=n) for p, n in pools))
        if any(p == "package" for p, _ in pools):
            clears += "\n" + render("cs_p_switch_package_kept", lang)
    e.description = "\n\n".join([
        render("pc_ruleset_to_pulp" if target == PULP else "pc_ruleset_to_coc7e", lang, name=inv.name,
               luck_old=generation.formulas(inv.ruleset)["LUCK"], luck_new=generation.formulas(target)["LUCK"]),
        clears])[:4096]
    return e, RulesetView(ctx, inv, target)


async def show_ruleset(interaction: discord.Interaction, ctx: Ctx, investigator_id: int) -> None:
    try:
        embed, view = render_ruleset(ctx, investigator_id)
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    await interaction.response.edit_message(content=None, embed=embed, view=view)


# --- characteristic entry (docs/PULP.md 1.3, 1.5, 1.18) ------------------------------------------

def characteristic_input(inv: Investigator, key: str, lang: str) -> Tuple[str, str]:
    """(label, placeholder) of a Pulp hero's characteristic field: the Pulp dice and the quick-fire hint."""
    core = inv.core_characteristic
    formula = generation.formulas(inv.ruleset, core)[key]
    name = Msg("res_luck") if key == "LUCK" else key
    if key == core:
        text = label("pc_char_core_label", lang, 45, key=name, formula=formula)
        if generation.investigator_max(inv, key) > generation.CHARACTERISTIC_MAX:      # a finished
            return text, generation.characteristic_range(inv, key)                      # hero's core POW or SIZ
        return text, label("pc_quickfire_core", lang, 100, value=generation.QUICK_FIRE_CORE)
    text = label("pc_char_label", lang, 45, key=name, formula=formula)
    if key == "LUCK":
        return text, "0-99"
    if generation.investigator_max(inv, key) > generation.CHARACTERISTIC_MAX:      # a finished hero
        return text, generation.characteristic_range(inv, key)                      # (no quick-fire hint then)
    others = ", ".join(str(v) for v in generation.QUICK_FIRE_OTHERS)
    return text, label("pc_quickfire_other", lang, 100, values=others)
