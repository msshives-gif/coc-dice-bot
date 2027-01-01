"""Build and open the sheet editor's Pulp options and ruleset switch panels, and label characteristic inputs."""
from __future__ import annotations

from typing import Optional, Sequence, Tuple

import discord

from apps.discord_bot.campaigns.campaign_context import campaign_context_for
from engine.discord import replies
from engine.text import limits
from apps.discord_bot.posts.panels import Ctx, service
from apps.discord_bot.posts.questions import restoring
from engine.discord.screen_tags import tag

from cocbot.campaigns.creation import creation_rules, hp_in_force, join_warning, low_hp_in_force
from cocbot.campaigns.questions import refresh_switch
from cocbot.characters.models import Investigator, STATUS_DRAFT
from engine.errors import CharacterError, InvalidState
from engine.text.i18n import Msg, both, label, localize, render
from cocbot.mechanics import generation
from cocbot.rulesets import COC7E, PULP
from cocbot.sheet.editor import switch_terms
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
        from apps.discord_bot.creation.campaign_choice_views import campaign_control_shown, join_notice
        campaign_button = campaign_control_shown(svc.conn, inv, ctx.owner_id, ctx.guild_id)
    if not inv.is_pulp:
        raise InvalidState(Msg("pulp_only"))
    lang = ctx.lang
    e = discord.Embed(title=f"{inv.name} — {render('pc_btn_options', lang)}"[:256], color=discord.Color.dark_gold())
    body = render("pc_options_body", lang, hp=hp_rule_text(inv, lang))
    if notice := join_notice(inv, decided.campaign, lang):
        body = notice + "\n" + body
    if inv.status == STATUS_DRAFT:
        if decided.talents is None:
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
    e.description = limits.fit(body, limits.DESCRIPTION)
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
    await replies.update(interaction, content=None, embed=embed, view=view)


def cleared_text(codes: Sequence[str], lang: str) -> str:
    """The cleared codes as words, one list."""
    return render("pc_list_sep", lang).join(render(f"pc_cleared_{c}", lang) for c in codes)


def _consequences(inv, target, override, lang):
    if lang == "both":
        return both(*(_consequences(inv, target, override, loc) for loc in ("en", "zh")))
    text = render("pc_ruleset_to_pulp" if target == PULP else "pc_ruleset_to_coc7e", lang, name=inv.name,
                  luck_old=generation.formulas(inv.ruleset)["LUCK"], luck_new=generation.formulas(target)["LUCK"])
    if override is None:
        return text
    # The Pulp summary has four bullets in each language. Replace the defaults the campaign sets.
    campaign, low, n = override
    title, hp, dice, _, skills = text.rsplit("\n• ", 4)
    if low:
        hp = render("cs_k_created_low_hp", lang, campaign=campaign)
    choices = render("archetype_required", lang) + " " + render("pc_switch_talents", lang, campaign=campaign, n=n)
    return "\n• ".join((title, hp, dice, choices, skills))


def render_ruleset(ctx: Ctx, investigator_id: int, *, refresh=None) -> Tuple[discord.Embed, "RulesetSwitch"]:
    """The switch confirmation: what the rules change (docs/PULP.md 1.3-1.7) and exactly what the switch
    would clear for this hero (InvestigatorService.preview_switch_ruleset; its refusals,
    such as an age outside 15-90, come before any button)."""
    with service(ctx, atomic=not restoring("sheet.ruleset")) as svc:
        inv = svc.get(ctx.owner_id, investigator_id, include_archived=False)
        if inv.status != STATUS_DRAFT:
            raise InvalidState(Msg("ruleset_draft_only"))
        target = COC7E if inv.is_pulp else PULP
        data = dict(guild=ctx.guild_id, rev=inv.rev, target=target)
        existing = None
        if refresh:
            svc.check_current(ctx.owner_id, investigator_id, refresh.rev)
            existing = refresh_switch(svc.conn, refresh.question_id, inv.id, ctx.owner_id, ctx.channel_id, data)
        e, view, warning = _warning(ctx, inv, target, switch_terms(svc, inv, target))
        if notice := join_warning(inv, creation_rules(svc.conn, inv).campaign):
            prefix = localize(notice, ctx.lang) + "\n"
            e.description = prefix + limits.fit(e.description, limits.DESCRIPTION - len(prefix))
        view.declare(ctx.db_path, "sheet.ruleset", "opener", user=ctx.owner_id, investigator=inv.id,
                     channel=ctx.channel_id, data=data, prompt=warning, tx=svc.conn, existing=existing)
        return e, view.attach()


def _warning(ctx, inv, target, terms):
    from apps.discord_bot.creation.pulp_creation_views import RulesetSwitch
    will_clear, pools, override = terms
    lang = ctx.lang
    view = RulesetSwitch(ctx, inv, target, terms)
    e = discord.Embed(title=f"{inv.name} — {view.title}"[:256], color=discord.Color.dark_gold())

    def losses(loc):
        if not will_clear:
            return render("pc_ruleset_clears_nothing", loc)
        lines = ["⚠️ " + render("pc_ruleset_will_clear", loc, list=cleared_text(will_clear, loc))]
        if pools:
            lines.append(render("cs_p_switch_pools", loc, list=render("pc_list_sep", loc).join(
                render(f"cs_p_pool_{p}", loc, n=n) for p, n in pools)))
            if any(p == "package" for p, _ in pools):
                lines.append(render("cs_p_switch_package_kept", loc))
        return "\n".join(lines)

    warning = both(losses("en"), losses("zh")) if lang == "both" else losses(lang)
    e.description = warning + "\n\n" + _consequences(inv, target, override, lang)
    view.card = e
    return e, view, warning


async def show_ruleset(interaction: discord.Interaction, ctx: Ctx, investigator_id: int) -> None:
    try:
        embed, view = render_ruleset(ctx, investigator_id)
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    await replies.update(interaction, content=None, embed=embed, view=view)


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
