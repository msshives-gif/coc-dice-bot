"""`/campaign` (players and Keepers) and `/keeper` (Keeper Console) commands.

Command handlers resolve which campaign is meant and hand everything else to
``CampaignService`` with the invoking user's ID. All replies are ephemeral
except none: campaign administration is private to whoever runs it.
"""
from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

import discord
from discord import app_commands
from discord.ext import commands

from apps.discord_bot.adjust_commands import DESCRIBE as ADJUST_DESCRIBE, investigator_choices, keeper_command
from apps.discord_bot.keeper_views import announce, ask_confirmation, keeper_mention, render_roster
from apps.discord_bot.views import Ctx, reply_error
from cocbot.campaigns.service import KEEPER_ROLES, ROLE_KEEPER, Campaign, CampaignService
from cocbot.characters.service import CharacterError, InvestigatorService, NotFound
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, render
from cocbot.rulesets import PULP
from cocbot.ui.keeper_text import mention, role_name, rules_summary
from cocbot.ui.pulp_text import notes_text, ruleset_name

CAMPAIGN_DESC = "Campaign (defaults to this channel's campaign)"


def _ctx(db_path: str, interaction: discord.Interaction) -> Ctx:
    from cocbot.preferences import get_language
    with get_conn(db_path) as conn:
        lang = get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
    return Ctx(db_path=db_path, owner_id=interaction.user.id, guild_id=interaction.guild_id, lang=lang,
               channel_id=getattr(interaction, "channel_id", None))


def resolve_campaign(svc: CampaignService, user_id: object, channel_id: Optional[object], ref: Optional[str],
                     roles: Sequence[str]) -> Campaign:
    """Explicit campaign, else this channel's campaign, else the only one the user has that role in."""
    if ref:
        if not str(ref).strip().isdigit():
            raise NotFound(Msg("campaign_not_found"))
        camp, _ = svc.get(user_id, int(ref))           # NotFound for non-members
        return camp
    here = svc.campaign_for_channel(channel_id)
    if here is not None and svc.role_of(here.id, user_id) in roles:
        return here
    mine = svc.list_for(user_id, roles)
    if len(mine) == 1:
        return mine[0][0]
    if not mine:
        if here is not None:
            return here         # the service will answer with the right refusal
        raise NotFound(Msg("kp_no_campaigns"))
    raise NotFound(Msg("kp_choose_campaign"))


def join_action(conn, user_id: object, campaign_id: int, investigator_id: int, lang: str) -> Tuple[str, str]:
    """What `/campaign join` does with one investigator (also the Join button at Finish, lane Un-b): joins or
    sends the request, as the campaign is set up; returns the reply and the public line for the campaign's channel
    naming the Keeper (lane Un-c). The service's refusals are raised."""
    svc = CampaignService(conn)
    inv = InvestigatorService(conn).get(user_id, investigator_id)
    before = svc._member(campaign_id, user_id)          # closing sweep K, K-4: a request this one replaces
    status = svc.join(user_id, campaign_id, inv.id)
    replaced = None
    if (status == "requested" and before is not None and before.status == "requested"
            and before.pending_investigator_id and int(before.pending_investigator_id) != inv.id):
        from cocbot.db.repo_investigators import get as repo_get
        old = repo_get(conn, int(before.pending_investigator_id))
        replaced = old.name if old is not None else "?"
    camp = svc._campaign(campaign_id)
    notes = svc.join_warnings(campaign_id, inv)          # fix round FX3, FX9: never a block
    code = "camp_joined" if status == "active" else "camp_requested"
    text = render(code, lang, name=inv.name, campaign=camp.name)
    if replaced is not None:
        text += "\n" + render("cs_k_request_replaces", lang, old=replaced, name=inv.name)
    if notes:
        text += "\n" + notes_text(notes, lang)
    post = render("un_post_joined" if status == "active" else "un_post_requested", lang, name=inv.name,
                  user=mention(user_id), campaign=camp.name, keeper=keeper_mention(conn, campaign_id))
    if replaced is not None:
        post += " " + render("cs_k_post_request_replaces", lang, old=replaced)
    package = [n for n in notes if getattr(n, "code", None) in ("xp_join_note", "sw_p_join_san_zero", "fx18z_blaze",
                                                                "cs_k_join_low_hp", "b14m_join_note", "b16i_join_note")]   # b14m: marks   # lane X, sweep P, cs K: the table hears it too
    if package:
        post += "\n" + notes_text(package, lang)
    return text[:2000], post


def _leaving(svc: CampaignService, user_id: object, channel_id: Optional[object], ref: Optional[str]) -> Campaign:
    """Closing sweep K, K-5: the campaign `/campaign leave` would leave, refused in a player's words before any
    confirmation: the campaign named, else this channel's (when the user is a member of it), else the only one the
    user is in. The service's own refusals (an ended campaign, the primary Keeper) are asked first too."""
    from cocbot.campaigns.service import ROLE_ASSISTANT, ROLE_PLAYER
    roles = (ROLE_KEEPER, ROLE_ASSISTANT, ROLE_PLAYER)
    if ref:
        camp = resolve_campaign(svc, user_id, channel_id, ref, roles)
    else:
        here = svc.campaign_for_channel(channel_id)
        mine = svc.list_for(user_id, roles)
        if here is not None and svc.role_of(here.id, user_id) in roles:
            camp = here
        elif here is not None:
            raise NotFound(Msg("cs_k_leave_not_member", campaign=here.name))
        elif len(mine) == 1:
            camp = mine[0][0]
        elif not mine:
            raise NotFound(Msg("cs_k_leave_none"))
        else:
            raise NotFound(Msg("cs_k_leave_choose"))
    _, member = svc._require(camp.id, user_id, roles)
    if member.role == ROLE_KEEPER:
        from cocbot.characters.service import InvalidState
        raise InvalidState(Msg("primary_cannot_leave"))
    return camp


def join_text(conn, user_id: object, campaign_id: int, investigator_id: int, lang: str) -> str:
    """The reply of join_action alone."""
    return join_action(conn, user_id, campaign_id, investigator_id, lang)[0]


async def _send(interaction: discord.Interaction, text: str, **kw) -> None:
    await interaction.response.send_message(text, ephemeral=True, **kw)


class _Base(commands.GroupCog):
    def __init__(self, bot: commands.Bot, db_path: str) -> None:
        self.bot = bot
        self.db_path = db_path
        super().__init__()

    def ctx(self, interaction: discord.Interaction) -> Ctx:
        return _ctx(self.db_path, interaction)

    async def _campaign_choices(self, interaction: discord.Interaction, current: str, roles: Sequence[str]):
        with get_conn(self.db_path) as conn:
            mine = CampaignService(conn).list_for(interaction.user.id, roles)
        cur = current.lower().strip()
        return [app_commands.Choice(name=f"{c.name} (#{c.id})"[:100], value=str(c.id))
                for c, _ in mine if not cur or cur in c.name.lower() or cur == str(c.id)][:25]

    async def keeper_campaigns(self, interaction: discord.Interaction, current: str):
        return await self._campaign_choices(interaction, current, KEEPER_ROLES)

    async def primary_campaigns(self, interaction: discord.Interaction, current: str):
        return await self._campaign_choices(interaction, current, (ROLE_KEEPER,))

    async def any_campaigns(self, interaction: discord.Interaction, current: str):
        return await self._campaign_choices(interaction, current, (*KEEPER_ROLES, "player"))


# sweep K: /campaign create's ruleset (the same two as /keeper rules ruleset:, defined below)
_CREATE_RULESETS = [app_commands.Choice(name="Standard Call of Cthulhu 7e", value="coc7e"),
                    app_commands.Choice(name="Pulp Cthulhu", value="pulp")]


class CampaignCog(_Base, group_name="campaign", group_description="Campaigns: create, join, leave"):
    @app_commands.command(name="create", description="Create a campaign; you become its Keeper")
    @app_commands.describe(name="Campaign name", link_channel="Link this channel to the campaign (default: yes)",
                           ruleset="Standard 7e or Pulp Cthulhu (default: the bot's default; /keeper rules changes it)")
    @app_commands.choices(ruleset=_CREATE_RULESETS)
    async def create(self, interaction: discord.Interaction, name: str, link_channel: bool = True,
                     ruleset: Optional[app_commands.Choice[str]] = None) -> None:
        ctx = self.ctx(interaction)
        try:
            with get_conn(self.db_path) as conn:
                svc = CampaignService(conn)
                from cocbot.campaigns.lifecycle import _name_taken
                clean = " ".join(str(name or "").split())
                if interaction.guild_id and clean and _name_taken(conn, 0, clean, interaction.guild_id):
                    # closing sweep K, K-6: the rule /keeper rename follows (another active campaign of this server)
                    from cocbot.characters.service import InvalidState
                    raise InvalidState(Msg("fx13k_name_taken", name=clean))
                camp = svc.create(
                    interaction.user.id, name,
                    channel_id=ctx.channel_id if link_channel and interaction.guild_id else None,
                    guild_id=interaction.guild_id)
                if ruleset is not None:             # sweep K: as /keeper rules ruleset: would set it (Pulp: Luck on)
                    svc.set_rules(interaction.user.id, camp.id, ruleset=ruleset.value)
                rules = svc.channel_rules(camp.id)[1]
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        linked = render("camp_created_channel", ctx.lang) if link_channel and interaction.guild_id else ""
        text = render("camp_created", ctx.lang, name=camp.name, id=camp.id, channel=linked)
        text += "\n" + render("sw_k_created_ruleset", ctx.lang,
                              ruleset={c: ruleset_name(rules.ruleset, c) for c in ("en", "zh")})
        await _send(interaction, text)

    @app_commands.command(name="info", description="Show this channel's campaign, its Keeper and its rules")
    async def info(self, interaction: discord.Interaction) -> None:
        ctx = self.ctx(interaction)
        with get_conn(self.db_path) as conn:
            svc = CampaignService(conn)
            camp = svc.campaign_for_channel(ctx.channel_id)
            if camp is None:
                await _send(interaction, render("camp_info_none", ctx.lang))
                return
            version, rules = svc.channel_rules(camp.id)
            keeper = conn.execute("SELECT user_id FROM campaign_members WHERE campaign_id=? AND role='keeper' "
                                  "AND status='active'", (camp.id,)).fetchone()
            role = svc.role_of(camp.id, interaction.user.id)
            cctx = svc.context(interaction.user.id, ctx.channel_id)
        body = render("camp_info_body", ctx.lang, keeper=mention(keeper[0]) if keeper else "—",
                      role={c: role_name(role, c) for c in ("en", "zh")} if role else "—", version=version,
                      rules={c: rules_summary(rules, c) for c in ("en", "zh")})   # lane Tk2, Z6: each language once
        ruleset = {c: ruleset_name(rules.ruleset, c) for c in ("en", "zh")}
        body += "\n" + render("pp_camp_ruleset", ctx.lang, ruleset=ruleset)
        if rules.allow_other_ruleset:          # fix round FX3
            body += "\n" + render("pp_camp_other_allowed", ctx.lang, ruleset=ruleset)
        if cctx is not None:
            body += "\n" + render("camp_info_playing", ctx.lang, name=cctx.investigator.name)
        embed = discord.Embed(title=render("camp_info_title", ctx.lang, name=camp.name)[:256], description=body,
                              color=discord.Color.dark_purple())
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="join", description="Join a campaign with one of your ready investigators")
    @app_commands.describe(investigator="Your investigator (name or #id)", campaign=CAMPAIGN_DESC)
    async def join(self, interaction: discord.Interaction, investigator: str, campaign: Optional[str] = None) -> None:
        ctx = self.ctx(interaction)
        try:
            with get_conn(self.db_path) as conn:
                svc = CampaignService(conn)
                if campaign:
                    if not campaign.strip().isdigit():
                        raise NotFound(Msg("campaign_not_found"))
                    cid = int(campaign)
                else:
                    here = svc.campaign_for_channel(ctx.channel_id)
                    if here is None:
                        raise NotFound(Msg("camp_info_none"))
                    cid = here.id
                inv = InvestigatorService(conn).find(interaction.user.id, investigator)
                text, post = join_action(conn, interaction.user.id, cid, inv.id, ctx.lang)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        await _send(interaction, text)
        await announce(interaction, self.db_path, cid, post, ctx.lang)          # lane Un-c: the Keeper is told

    @join.autocomplete("investigator")
    async def _join_investigator(self, interaction: discord.Interaction, current: str):
        with get_conn(self.db_path) as conn:
            invs = InvestigatorService(conn).list(interaction.user.id)
        cur = current.lower().strip()
        return [app_commands.Choice(name=f"{i.name} (#{i.id})"[:100], value=str(i.id))
                for i in invs if i.status == "ready" and (not cur or cur in i.name.lower())][:25]

    @app_commands.command(name="leave", description="Leave a campaign (your investigator keeps its values)")
    @app_commands.describe(campaign=CAMPAIGN_DESC)
    async def leave(self, interaction: discord.Interaction, campaign: Optional[str] = None) -> None:
        ctx = self.ctx(interaction)
        try:
            with get_conn(self.db_path) as conn:
                camp = _leaving(CampaignService(conn), interaction.user.id, ctx.channel_id, campaign)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return

        await confirm_leave(interaction, ctx, camp)

    leave.autocomplete("campaign")(_Base.any_campaigns)


async def _post_to(interaction: discord.Interaction, target: Optional[str], text: str, lang: str) -> None:
    """Sweep K: one public line in a channel found before the action (a campaign that has ended has no channel
    left to look up); the actor is told privately when it could not be posted, as announce tells them. Batch 16
    P1-4: a text past 2,000 characters goes in parts split at line ends (cocbot.ui.pulp_text.split_message)."""
    import logging
    from cocbot.ui.pulp_text import split_message
    try:
        if target is None:
            raise LookupError("no linked channel")
        here = getattr(interaction, "channel_id", None)
        if here is not None and str(here) == str(target):
            send = interaction.followup.send
        else:
            client = interaction.client
            channel = client.get_channel(int(target)) or await client.fetch_channel(int(target))
            send = channel.send
        for part in split_message(text) or [""]:
            await send(part, allowed_mentions=discord.AllowedMentions.none())
        return
    except Exception:                                   # noqa: BLE001 - the action stands; say so
        logging.getLogger(__name__).info("public line not posted", exc_info=True)
    try:
        await interaction.followup.send(render("un_not_notified", lang), ephemeral=True)
    except Exception:                                   # noqa: BLE001
        logging.getLogger(__name__).warning("could not tell the actor either")


async def _confirm_command(interaction: discord.Interaction, ctx: Ctx, prompt: str, action, cid, kind, target, reason=None) -> None:
    """Slash-command confirmation: post a private prompt whose Confirm runs ``action`` (its reply, or (reply,
    (campaign, public line)) to post once it has answered, lane Un-c)."""
    from apps.discord_bot.keeper_views import ConfirmView

    async def confirm(it: discord.Interaction) -> None:
        try:
            with view.answering(it, kind):
                text = action()
        except CharacterError as e:
            await reply_error(it, e, ctx)
            return
        text, post = text if isinstance(text, tuple) else (text, None)
        await it.response.edit_message(content=text, embed=None, view=None)
        if post is not None:
            await announce(it, ctx.db_path, post[0], post[1], ctx.lang)

    async def cancel(it: discord.Interaction) -> None:
        await it.response.edit_message(content=render("kp_cancelled", ctx.lang), embed=None, view=None)

    view = ConfirmView(ctx, confirm, cancel)
    view.ask(ctx.db_path, "campaign." + kind, "opener" if kind == "leave" else "opener_keeper",
             campaign=cid, user=ctx.owner_id, channel=ctx.channel_id, prompt=prompt,
             data=dict(guild=ctx.guild_id, target=target, reason=reason))
    await interaction.response.send_message(prompt, view=view, ephemeral=True)


# closing sweep K, K-9: rules a standard 7e campaign refuses (they have an effect only under Pulp)
PULP_ONLY_RULES = ("pulp_talents", "pulp_avoid_death", "pulp_halve_san", "pulp_fumble_cost", "pulp_low_hp")

FUMBLE_CHOICES = [app_commands.Choice(name="RAW: 96-100 below 50, else 100", value="raw"),
                  app_commands.Choice(name="Only 100", value="only_100")]
# Pulp rule profile fields (docs/PULP.md 1.20, 2.20; values from cocbot.campaigns.rules).
RULESET_CHOICES = [app_commands.Choice(name="Standard Call of Cthulhu 7e", value="coc7e"),
                   app_commands.Choice(name="Pulp Cthulhu", value="pulp")]
LUCK_CAP_CHOICES = [app_commands.Choice(name="No limit", value=0),
                    app_commands.Choice(name="At most 10 Luck per roll", value=10),
                    app_commands.Choice(name="At most 25 Luck per roll", value=25)]
FUMBLE_COST_CHOICES = [app_commands.Choice(name="10 Luck (book default)", value=10),
                       app_commands.Choice(name="25 Luck", value=25),
                       app_commands.Choice(name="Not allowed", value=0)]
# lane Tk, K2: who picks the effect of a talent part with two effects (cocbot.campaigns.rules.TALENT_PICK_MODES)
CHECK_DIFFICULTIES = [app_commands.Choice(name="Regular", value="regular"),      # lane Ks: as /check's
                      app_commands.Choice(name="Hard", value="hard"),
                      app_commands.Choice(name="Extreme", value="extreme")]
IMPROVEMENT_CHOICES = [app_commands.Choice(name="Successful skill rolls (the book)", value="success"),
                       app_commands.Choice(name="Failed skill rolls (house rule)", value="failure")]
TALENT_PICK_CHOICES = [app_commands.Choice(name="The Keeper picks (asked before the roll)", value="keeper"),
                       app_commands.Choice(name="The player picks (in declare:)", value="player")]


def _rule_value(field: str, value: object, lang: str) -> str:
    """Sweep K: one rule's value as the change line names it."""
    from cocbot.i18n import CATALOG
    if field == "ruleset":
        return ruleset_name(str(value), lang)
    if field == "critical_max":
        return f"01-{int(value):02d}"
    code = f"sw_k_val_{field}_{str(value).lower()}"
    if code in CATALOG:
        return render(code, lang)
    if isinstance(value, bool):
        return render("sw_k_val_on" if value else "sw_k_val_off", lang)
    return str(value)


CHANGE_CHARS = ("STR", "CON", "SIZ", "DEX", "APP", "INT", "POW", "EDU")     # what /keeper change sets (not Luck, SAN)


def change_choices(db_path: str, interaction: discord.Interaction, current: str) -> List[app_commands.Choice[str]]:
    """Closing sweep K, K-8: the choices for /keeper change's what (the Keeper's language): the participant named in
    the investigator option first (its characteristics, then its skills by value), then any other skill of its
    ruleset that matches. Nothing for someone who is not a Keeper of the campaign."""
    from cocbot.campaigns.quick_adjust import find_investigator
    from cocbot.characters.check_target import STAT_LABELS
    from cocbot.db.repo_skill_defs import search_skills
    from cocbot.i18n import skill_names_by_lang
    from cocbot.occupations.service import all_skill_keys, skill_bases
    from cocbot.preferences import get_language
    from cocbot.specializations import held
    ns = getattr(interaction, "namespace", None)
    cur = (current or "").strip().lower()
    out: List[app_commands.Choice[str]] = []
    try:
        with get_conn(db_path) as conn:
            lang = get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
            svc = CampaignService(conn)
            camp = resolve_campaign(svc, interaction.user.id, getattr(interaction, "channel_id", None),
                                    getattr(ns, "campaign", None), KEEPER_ROLES)
            inv = None
            ref = getattr(ns, "investigator", None)
            if ref:
                try:
                    inv = svc.entry(interaction.user.id, camp.id, find_investigator(svc, interaction.user.id, camp.id,
                                                                                    ref)).investigator
                except CharacterError:
                    inv = None
            from cocbot.rulesets import default_ruleset
            offered = set(all_skill_keys(conn, inv.ruleset if inv is not None else default_ruleset()))
            if inv is not None:
                from cocbot.campaigns import modern      # batch 16, lane H: not the modern-only skills (switch off)
                offered -= modern.hidden(conn, inv)
                for stat in CHANGE_CHARS:
                    en, zh = STAT_LABELS[stat]
                    value = inv.characteristics.get(stat)
                    if not cur or cur in en.lower() or cur in zh:
                        shown = en if lang == "en" else zh if lang == "zh" else f"{en} / {zh}"
                        out.append(app_commands.Choice(name=f"{shown} {'—' if value is None else value}"[:100],
                                                       value=en))
                if not cur or cur in "believer" or cur in "信徒":
                    out.append(app_commands.Choice(name=render("fx17c3_change", lang), value="Believer"))
                if "psychic_power" in inv.talents and (not cur or cur in "psychic power" or cur in "超能力"):
                    out.append(app_commands.Choice(name=render("fx17w_psychic", lang), value="Psychic Power"))
                if inv.is_pulp and cur:
                    from cocbot.campaigns.keeper_talents import catalogue
                    for key, item in catalogue().items():
                        if cur in f"talent {item.name} {key} 天赋".casefold():
                            shown = render("fx18z_pick", lang, name=item.name)
                            out.append(app_commands.Choice(name=shown[:100], value=f"talent {key}"))
                by = skill_names_by_lang(conn)
                values = dict(inv.skills)
                spec_only = [k for k in held(conn, inv.id) if k not in values]
                if spec_only:
                    bases = skill_bases(conn, inv)
                    values.update({k: bases[k] for k in spec_only if bases.get(k) is not None})
                for key, value in sorted(values.items(), key=lambda kv: -kv[1]):
                    en = by["en"].get(key, key)
                    zh = by["zh"].get(key) or en
                    label = en if lang == "en" or zh == en else zh if lang == "zh" else f"{en} / {zh}"
                    if not cur or cur in en.lower() or cur in zh.lower() or cur in key:
                        out.append(app_commands.Choice(name=f"{label} {value}"[:100], value=key))
                offered.update(held(conn, inv.id))
            else:
                for stat in CHANGE_CHARS:
                    en, zh = STAT_LABELS[stat]
                    if not cur or cur in en.lower() or cur in zh:
                        out.append(app_commands.Choice(name=en if lang == "en" else zh if lang == "zh"
                                                       else f"{en} / {zh}", value=en))
            seen = {c.value for c in out}
            for key, label in search_skills(conn, current, 25 + len(seen), lang, only=offered):
                if key not in seen:
                    out.append(app_commands.Choice(name=label[:100], value=key))
    except CharacterError:
        return []
    return out[:25]


def _closest_what(db_path: str, err: Exception, lang: str) -> Optional[str]:
    """Closing sweep K, K-8: for /keeper change's "no skill or characteristic" refusal, the closest name (a skill or
    characteristic whose name contains what was typed, else the nearest spelling); None for any other refusal."""
    import difflib
    from cocbot.characters.check_target import STAT_LABELS
    from cocbot.db.repo_skill_defs import search_skills
    from cocbot.i18n import skill_names_by_lang
    payload = err.args[0] if err.args else None
    if not isinstance(payload, Msg) or payload.code != "sw_k_kc_unknown":
        return None
    typed = str(payload.params.get("text") or "").strip()
    if not typed:
        return None
    names = {STAT_LABELS[s][i]: STAT_LABELS[s][i] for s in CHANGE_CHARS for i in (0, 1)}
    with get_conn(db_path) as conn:
        found = search_skills(conn, typed, 1, lang)
        if found:
            return render("cs_k_kc_closest", lang, name=found[0][1])
        by = skill_names_by_lang(conn)
        for code in ("en", "zh"):
            names.update({n: n for n in by[code].values() if n})
    lower = {n.lower(): n for n in names}
    near = difflib.get_close_matches(typed.lower(), list(lower), n=1, cutoff=0.6)
    return render("cs_k_kc_closest", lang, name=lower[near[0]]) if near else None


def rules_changes(before, after, lang: str) -> str:
    """Sweep K: 'ruleset Standard → Pulp; Luck spending off → on' for every rule that differs."""
    import dataclasses
    from cocbot.i18n import CATALOG
    old, new = dataclasses.asdict(before), dataclasses.asdict(after)
    parts = []
    for field in old:
        if old[field] == new[field]:
            continue
        code = f"sw_k_rule_{field}"
        name = render(code, lang) if code in CATALOG else field
        parts.append(f"{name} {_rule_value(field, old[field], lang)} → {_rule_value(field, new[field], lang)}")
    return "; ".join(parts)


class KeeperCog(_Base, group_name="keeper", group_description="Keeper Console for campaigns you run"):
    def _resolve(self, interaction: discord.Interaction, campaign: Optional[str], roles=KEEPER_ROLES) -> Campaign:
        with get_conn(self.db_path) as conn:
            return resolve_campaign(CampaignService(conn), interaction.user.id,
                                    getattr(interaction, "channel_id", None), campaign, roles)

    @app_commands.command(name="panel", description="Open the private Keeper Console")
    @app_commands.describe(campaign=CAMPAIGN_DESC)
    async def panel(self, interaction: discord.Interaction, campaign: Optional[str] = None) -> None:
        ctx = self.ctx(interaction)
        try:
            camp = self._resolve(interaction, campaign)
            embed, view = render_roster(ctx, camp.id)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    @app_commands.command(name="invite", description="Invite a player (or approve their pending request)")
    @app_commands.describe(user="Player to invite", campaign=CAMPAIGN_DESC)
    async def invite(self, interaction: discord.Interaction, user: discord.User,
                     campaign: Optional[str] = None) -> None:
        ctx = self.ctx(interaction)
        notes: Sequence[Msg] = ()
        try:
            camp = self._resolve(interaction, campaign)
            with get_conn(self.db_path) as conn:
                svc = CampaignService(conn)
                pending = {m.user_id: inv for m, inv in svc.pending(interaction.user.id, camp.id)}
                status = svc.invite(interaction.user.id, camp.id, user.id)
                inv = pending.get(str(user.id))
                if status == "active" and inv is not None:     # approved a request: its notes (FX3, FX9)
                    notes = svc.join_warnings(camp.id, inv)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        if status == "invited":
            text = render("kp_invited", ctx.lang, user=mention(user.id), campaign=camp.name)
        else:                                           # closing sweep K, K-4: the hero who joins is named
            text = render("cs_k_invite_approved", ctx.lang, user=mention(user.id), campaign=camp.name,
                          name=inv.name if inv else "?")
        if notes:
            text += "\n" + notes_text(notes, ctx.lang)
        await _send(interaction, text[:2000])
        if status == "invited":                         # lane Un-c: the player is told
            post = render("un_post_invited", ctx.lang, keeper=mention(interaction.user.id), user=mention(user.id),
                          campaign=camp.name)
        else:
            post = render("un_post_approved", ctx.lang, user=mention(user.id), name=inv.name if inv else "?",
                          campaign=camp.name)
            low = [n for n in notes if getattr(n, "code", None) in ("cs_k_join_low_hp", "b14m_join_note", "b16i_join_note")]   # cs K, K-1; b14m
            if low:
                post += "\n" + notes_text(low, ctx.lang)
        await announce(interaction, self.db_path, camp.id, post, ctx.lang)

    @app_commands.command(name="remove", description="Remove a player from a campaign")
    @app_commands.describe(user="Player to remove", reason="Reason (kept in the campaign history)",
                           campaign=CAMPAIGN_DESC)
    async def remove(self, interaction: discord.Interaction, user: discord.User, reason: Optional[str] = None,
                     campaign: Optional[str] = None) -> None:
        ctx = self.ctx(interaction)
        try:
            camp = self._resolve(interaction, campaign)
            with get_conn(self.db_path) as conn:
                CampaignService(conn).members(interaction.user.id, camp.id)   # Keeper roles, before asking
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return

        await confirm_remove(interaction, ctx, camp, user, reason)

    @app_commands.command(name="assistant", description="Grant or revoke assistant Keeper (primary Keeper only)")
    @app_commands.describe(user="User", enabled="True to grant, False to revoke", campaign=CAMPAIGN_DESC)
    async def assistant(self, interaction: discord.Interaction, user: discord.User, enabled: bool,
                        campaign: Optional[str] = None) -> None:
        ctx = self.ctx(interaction)
        try:
            camp = self._resolve(interaction, campaign, (ROLE_KEEPER,))
            with get_conn(self.db_path) as conn:
                CampaignService(conn).set_assistant(interaction.user.id, camp.id, user.id, enabled)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        code = "kp_assistant_added" if enabled else "kp_assistant_removed"
        await _send(interaction, render(code, ctx.lang, user=mention(user.id), campaign=camp.name))

    @app_commands.command(name="channel", description="Link or unlink this channel (primary Keeper only)")
    @app_commands.describe(link="True to link this channel, False to unlink it", campaign=CAMPAIGN_DESC)
    async def channel(self, interaction: discord.Interaction, link: bool, campaign: Optional[str] = None) -> None:
        ctx = self.ctx(interaction)
        try:
            camp = self._resolve(interaction, campaign, (ROLE_KEEPER,))
            with get_conn(self.db_path) as conn:
                svc = CampaignService(conn)
                if link:
                    svc.link_channel(interaction.user.id, camp.id, ctx.channel_id, guild_id=interaction.guild_id)
                else:
                    svc.unlink_channel(interaction.user.id, camp.id, ctx.channel_id)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        code = "kp_channel_linked" if link else "kp_channel_unlinked"
        await _send(interaction, render(code, ctx.lang, campaign=camp.name))

    @app_commands.command(name="rules", description="Show or change campaign rules (changes: primary Keeper only)")
    @app_commands.describe(critical_max="Rolls at or under this are criticals (1 = RAW, up to 5)",
                           fumble="Fumble rule",
                           luck_spending="Optional rule: players may spend Luck to lower a roll",
                           campaign=CAMPAIGN_DESC,
                           ruleset="Standard 7e or Pulp Cthulhu (roll rules and Pulp Luck spends)",
                           luck_cap="Pulp option: most Luck one roll may take",
                           talents="Pulp option: talents per hero at creation (book: 2)",
                           certain_death="Pulp option: allow Avoiding Certain Death",
                           halve_sanity="Pulp option: allow halving a Sanity loss with Luck",
                           fumble_cost="Pulp option: Luck to ignore a fumble or malfunction",
                           other_rulesets="Let investigators of another ruleset join (their sheet, this campaign's rolls)",
                           skill_cap="Highest starting skill value at creation (30-200; 0 = no cap; default 80)",
                           talent_pick="Pulp: who picks the effect of Scary, Shadow and Handy (default the Keeper)",
                           improvement="Which skill rolls offer an improvement tick (default: successes, the book's rule)",
                           packages="Investigators may take an experience package at creation (default yes)",
                           age="Standard 7e: the age table changes characteristics at creation (default yes)",
                           low_hp="Pulp option: low-pulp hit points, (CON+SIZ)/10, for drafts made for it (default no)",
                           mythos_hardened="Mythos Hardened: Cthulhu Mythos above Sanity halves every later loss (default no)",
                           modern="Modern-day game: offer Computer Use and Electronics (default no: 1920s and Pulp)")
    @app_commands.choices(fumble=FUMBLE_CHOICES, ruleset=RULESET_CHOICES,
                          luck_cap=LUCK_CAP_CHOICES, fumble_cost=FUMBLE_COST_CHOICES, talent_pick=TALENT_PICK_CHOICES,
                          improvement=IMPROVEMENT_CHOICES)
    async def rules(self, interaction: discord.Interaction,
                    critical_max: Optional[app_commands.Range[int, 1, 5]] = None,
                    fumble: Optional[app_commands.Choice[str]] = None,
                    campaign: Optional[str] = None,
                    luck_spending: Optional[bool] = None,
                    ruleset: Optional[app_commands.Choice[str]] = None,
                    luck_cap: Optional[app_commands.Choice[int]] = None,
                    talents: Optional[app_commands.Range[int, 0, 4]] = None,
                    certain_death: Optional[bool] = None,
                    halve_sanity: Optional[bool] = None,
                    fumble_cost: Optional[app_commands.Choice[int]] = None,
                    other_rulesets: Optional[bool] = None,
                    skill_cap: Optional[app_commands.Range[int, 0, 200]] = None,
                    talent_pick: Optional[app_commands.Choice[str]] = None,
                    improvement: Optional[app_commands.Choice[str]] = None,
                    packages: Optional[bool] = None,
                    age: Optional[bool] = None,
                    low_hp: Optional[bool] = None,
                    mythos_hardened: Optional[bool] = None,
                    modern: Optional[bool] = None) -> None:
        ctx = self.ctx(interaction)
        pulp = {"ruleset": ruleset.value if ruleset else None, "luck_cap": luck_cap.value if luck_cap else None,
                "pulp_talents": talents, "pulp_avoid_death": certain_death, "pulp_halve_san": halve_sanity,
                "pulp_fumble_cost": fumble_cost.value if fumble_cost else None,
                "allow_other_ruleset": other_rulesets, "skill_cap": skill_cap,     # skill_cap: lane Ha
                "talent_pick": talent_pick.value if talent_pick else None,         # lane Tk, K2
                "improvement_on": improvement.value if improvement else None,      # lane B3, K2
                "experience_packages": packages,                                   # lane X
                "age_modifiers": age,                                              # lane AG
                "pulp_low_hp": low_hp,                                             # sweep P
                "mythos_hardened": mythos_hardened,                                # batch 16 N-4
                "modern_game": modern}                                             # batch 16, lane H
        changing = (critical_max is not None or fumble is not None
                    or luck_spending is not None or any(v is not None for v in pulp.values()))
        try:
            camp = self._resolve(interaction, campaign, (ROLE_KEEPER,) if changing else KEEPER_ROLES)
            with get_conn(self.db_path) as conn:
                svc = CampaignService(conn)
                before, removed, unfit = None, (), []
                hardened_now: list = []
                if changing:
                    _, before = svc.rules(interaction.user.id, camp.id)
                    # fix run FXCLP, P-2: turning a Pulp-only setting off is never refused; turning one on is refused
                    # when the command leaves the campaign on standard 7e, in words true for where it stands now
                    pulp_only = [f for f in PULP_ONLY_RULES if pulp.get(f)]      # off: False, or 0 (ours)
                    if pulp_only and (ruleset.value if ruleset else before.ruleset) != PULP:
                        # closing sweep K, K-9: refused in words, nothing stored or announced
                        from cocbot.characters.service import ValidationError
                        what = {c: ", ".join(render(f"sw_k_rule_{f}", c) for f in pulp_only) for c in ("en", "zh")}
                        raise ValidationError(Msg("cs_k_rules_pulp_only" if before.ruleset != PULP
                                                  else "fxclp_rules_pulp_only_switch", what=what, campaign=camp.name))
                    version, current = svc.set_rules(
                        interaction.user.id, camp.id, critical_max=critical_max,
                        fumble=fumble.value if fumble else None,
                        luck_spending=luck_spending, **pulp)
                    removed = svc.last_marks_removed            # lane S3: marks the new ruleset has no rules for
                    unfit = svc.last_unfit                      # fix FX2: marks that no longer fit the sheet
                    hardened_now = list(svc.last_hardened)      # batch 16 N-4: marked as the option came on
                else:
                    version, current = svc.rules(interaction.user.id, camp.id)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        text = render("kp_rules_now", ctx.lang, campaign=camp.name, version=version,
                      rules={c: rules_summary(current, c) for c in ("en", "zh")})   # lane Tk2, Z6
        ended = camp.status != "active"
        if ended:                                       # closing sweep K, K-2: an ended campaign says so
            text += "\n" + render("cs_k_rules_ended", ctx.lang, campaign=camp.name, id=camp.id)
        elif current.ruleset == PULP or current.allow_other_ruleset:     # CX11: a plain 7e campaign reads as before
            text += "\n" + render("pp_kp_rules_other_on" if current.allow_other_ruleset else "pp_kp_rules_other_off",
                                  ctx.lang, ruleset={c: ruleset_name(current.ruleset, c) for c in ("en", "zh")})
        if before is not None and luck_spending is None and current.luck_spending and not before.luck_spending:
            # Luck spending came on without the Keeper setting it: only the move to Pulp does that (fix round
            # FX6, book p. 60), so say why
            text += "\n" + render("pp_kp_rules_luck_on", ctx.lang)
        if talents is not None and current.ruleset == PULP:      # sweep O: finished heroes above the new number
            from cocbot.campaigns.creation import heroes_over_talents
            with get_conn(self.db_path) as conn:
                over = heroes_over_talents(conn, camp.id, current.pulp_talents)
            if over:
                text += "\n" + render("sw_o_talents_heroes_over", ctx.lang, n=current.pulp_talents) + "".join(
                    f"\n• {name} ({have})" for name, have in over)
        if low_hp is not None and before is not None and current.pulp_low_hp != before.pulp_low_hp:
            # sweep P: finished heroes keep their own hit points until the Keeper applies the setting to each
            with get_conn(self.db_path) as conn:
                svc = CampaignService(conn)
                from cocbot.db.repo_investigators import get as repo_get
                differ = [inv.name for inv in (repo_get(conn, p.investigator_id) for p in svc.active_participants(camp.id))
                          if inv is not None and inv.is_pulp and bool(inv.low_pulp_hp) != current.pulp_low_hp]
            if differ:
                text += "\n" + render("sw_p_rules_low_hp_heroes", ctx.lang) + "".join(f"\n• {n}" for n in differ)
        if removed:             # fix run X: one name a line, so a long roster splits at a line, nothing cut
            both = {n for n, _, _ in unfit} & set(removed)     # fix FX3: then "Unconscious stays" is not said
            if current.ruleset != PULP:                        # sweep W, W10: marks 7e cannot have produced
                code = "sw_w_marks_unfit_7e"
            else:
                code = "fx3_marks_removed" if both else "fx_x_marks_removed"
            text += "\n" + render(code, ctx.lang) + "".join(f"\n• {n}" for n in removed)
        if unfit:
            from cocbot.pulp.states import unfit_line
            text += "".join("\n" + unfit_line(n, hp, keys, ctx.lang) for n, hp, keys in unfit)
        if hardened_now:        # batch 16 N-4: Cthulhu Mythos already above Sanity when the option came on
            text += "\n" + render("b16n_rules_hardened_now", ctx.lang) + "".join(f"\n• {n}" for n in hardened_now)
        from apps.discord_bot.sanity_day_views import send_parts
        await send_parts(interaction.response.send_message, interaction.followup.send, text, None, ephemeral=True)
        if before is not None and before != current:        # sweep K: the table hears what changed, in one line
            post = render("sw_k_rules_post", ctx.lang, keeper=mention(interaction.user.id), campaign=camp.name,
                          changes={c: rules_changes(before, current, c) for c in ("en", "zh")})
            await announce(interaction, self.db_path, camp.id, post, ctx.lang)

    @app_commands.command(name="luck_recovery", description="Roll Luck recovery for every investigator (Pulp: session start; 7e: after a session)")
    @app_commands.describe(campaign=CAMPAIGN_DESC)
    async def luck_recovery(self, interaction: discord.Interaction, campaign: Optional[str] = None) -> None:
        from apps.discord_bot.pulp_views import keeper_luck_recovery
        ctx = self.ctx(interaction)
        try:
            camp = self._resolve(interaction, campaign)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        await keeper_luck_recovery(interaction, ctx, camp)

    @app_commands.command(name="development", description="Open the development phase: each player rolls their ticked skills")
    @app_commands.describe(campaign=CAMPAIGN_DESC)
    async def development(self, interaction: discord.Interaction, campaign: Optional[str] = None) -> None:
        from apps.discord_bot.improvement_views import keeper_development     # lane B3, K4
        ctx = self.ctx(interaction)
        try:
            camp = self._resolve(interaction, campaign)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        await keeper_development(interaction, ctx, camp)

    @app_commands.command(name="day", description="Begin a new game day: Sanity lost today starts again (posted here)")
    async def day(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.sanity_day_views import day_command      # lane S2
        await day_command(self.db_path, interaction)

    @app_commands.command(name="rest", description="Give the latest game day's rest (natural healing), as the button on /keeper day's post")
    async def rest(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.wound_views import rest_command          # lane S3
        await rest_command(self.db_path, interaction)

    @app_commands.command(name="recovery", description="Standard 7e: post the week's recovery rolls for Major Wounds (posted here)")
    async def recovery(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.wound_views import recovery_command      # lane S3
        await recovery_command(self.db_path, interaction)

    # lane Rs1: the body is apps.discord_bot.adjust_commands (the one writer: cocbot.campaigns.quick_adjust)
    @app_commands.command(name="adjust", description="Change an investigator's HP, MP, SAN or Luck (posted in its channel)")
    @app_commands.describe(investigator="Investigator in the campaign", quiet="Show the change only to you",
                           campaign=CAMPAIGN_DESC, **ADJUST_DESCRIBE)
    async def adjust(self, interaction: discord.Interaction, investigator: str, hp: Optional[str] = None,
                     mp: Optional[str] = None, san: Optional[str] = None, luck: Optional[str] = None,
                     reason: Optional[str] = None, quiet: bool = False, campaign: Optional[str] = None) -> None:
        await keeper_command(self.db_path, interaction, investigator, hp, mp, san, luck, reason, quiet, campaign)

    @adjust.autocomplete("investigator")
    async def _adjust_investigators(self, interaction: discord.Interaction, current: str):
        return await investigator_choices(self.db_path, interaction, current)

    # lane Ks: the bodies are apps.discord_bot.keeper_check
    @app_commands.command(name="low_hp", description="Pulp: apply or remove low-pulp hit points for one finished hero (posted here)")
    @app_commands.describe(investigator="Investigator in the campaign",
                           on="Yes: (CON+SIZ)/10 hit points (Pulp Cthulhu p. 42); no: the usual (CON+SIZ)/5",
                           campaign=CAMPAIGN_DESC)
    async def low_hp(self, interaction: discord.Interaction, investigator: str, on: bool,
                     campaign: Optional[str] = None) -> None:
        from cocbot.campaigns.quick_adjust import find_investigator
        from cocbot.pulp.low_hp import keeper_set_low_hp          # sweep P
        ctx = self.ctx(interaction)
        channel = getattr(interaction, "channel_id", None)
        try:
            camp = self._resolve(interaction, campaign, KEEPER_ROLES)
            with get_conn(self.db_path) as conn:
                svc = CampaignService(conn)
                iid = find_investigator(svc, interaction.user.id, camp.id, investigator)
                res = keeper_set_low_hp(conn, interaction.user.id, camp.id, iid, on)
                here = svc.campaign_for_channel(channel)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        text = render("sw_p_low_hp_done_on" if res.on else "fx13p_low_hp_done_off", ctx.lang, name=res.name,
                      campaign=res.campaign_name, max_before=res.max_before, max_after=res.max_after,
                      hp_before=res.hp_before, hp_after=res.hp_after)
        if res.clamped is not None:                                 # fx13p: it stopped at 1
            text += "\n" + render("fx13p_low_hp_clamped", ctx.lang, kept=res.clamped, hp=res.hp_after)
        public = here is not None and here.id == camp.id
        if not public:                          # closing sweep K, K-10: as /keeper change says it there
            text += "\n" + render("sw_k_kc_not_here", ctx.lang)
        await interaction.response.send_message(text, ephemeral=not public)

    @app_commands.command(name="sheet", description="See a participant's whole sheet (only you see it)")
    @app_commands.describe(investigator="Investigator in the campaign", campaign=CAMPAIGN_DESC)
    async def sheet(self, interaction: discord.Interaction, investigator: str, campaign: Optional[str] = None) -> None:
        from apps.discord_bot.keeper_check import sheet_command
        await sheet_command(self.db_path, interaction, investigator, campaign)

    @app_commands.command(name="check", description="Roll a check for a participant that only you see")
    @app_commands.describe(investigator="Investigator in the campaign", subject="Skill or characteristic",
                           difficulty="Required difficulty (default Regular)", bonus="Bonus dice",
                           penalty="Penalty dice", campaign=CAMPAIGN_DESC)
    @app_commands.choices(difficulty=CHECK_DIFFICULTIES)
    async def check(self, interaction: discord.Interaction, investigator: str, subject: str,
                    difficulty: Optional[app_commands.Choice[str]] = None,
                    bonus: app_commands.Range[int, 0] = 0,
                    penalty: app_commands.Range[int, 0] = 0,
                    campaign: Optional[str] = None) -> None:
        from apps.discord_bot.keeper_check import check_command
        await check_command(self.db_path, interaction, investigator, subject,
                            difficulty.value if difficulty else "regular", bonus, penalty, campaign)

    # batch 15 R: the party readout and its roll prompts (apps.discord_bot.party_views)
    @app_commands.command(name="party", description="The party's numbers for one skill or characteristic, high to low (private), with roll prompts")
    @app_commands.describe(what="Skill or characteristic, Luck or SAN (as /check names them)")
    async def party(self, interaction: discord.Interaction, what: str) -> None:
        from apps.discord_bot.party_views import party_command
        await party_command(self.bot, self.db_path, interaction, what)

    async def _party_what(self, interaction: discord.Interaction, current: str):
        """Batch 15 R: /check's own list of subjects, with no investigator's values (the campaign's ruleset here)."""
        from apps.discord_bot.main import subject_choices
        from cocbot.preferences import get_language
        from cocbot.rulesets import default_ruleset
        with get_conn(self.db_path) as conn:
            lang = get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
            svc = CampaignService(conn)
            here = svc.campaign_for_channel(getattr(interaction, "channel_id", None))
            rules = svc.channel_rules(here.id)[1] if here is not None else None
            return subject_choices(conn, lang, current or "", None, rules.ruleset if rules else default_ruleset(),
                                   stat_names=True, modern_game=rules.modern_game if rules else False)

    @app_commands.command(name="pdf", description="Get a participant's sheet as a filled PDF (only you see it)")
    @app_commands.describe(investigator="Investigator in the campaign", campaign=CAMPAIGN_DESC)
    async def pdf(self, interaction: discord.Interaction, investigator: str, campaign: Optional[str] = None) -> None:
        from apps.discord_bot.sheet_pdf_command import keeper_pdf          # lane P
        await keeper_pdf(self.db_path, interaction, investigator, campaign)

    # sweep K: one skill or characteristic of a participant (cocbot.campaigns.keeper_sheet)
    @app_commands.command(name="change", description=render("fx18z_cmd", "en"))
    @app_commands.describe(investigator="Investigator in the campaign", what=render("fx18z_what", "en"),
                           value=render("fx18z_value", "en"), reason="Why (kept in the campaign history)",
                           quiet="Show the change only to you", campaign=CAMPAIGN_DESC)
    async def change(self, interaction: discord.Interaction, investigator: str, what: str, value: str,
                     reason: Optional[str] = None, quiet: bool = False, campaign: Optional[str] = None) -> None:
        from apps.discord_bot.keeper_views import keeper_change_text
        from cocbot.campaigns.keeper_sheet import keeper_change
        from cocbot.campaigns.quick_adjust import find_investigator
        ctx = self.ctx(interaction)
        try:
            with get_conn(self.db_path) as conn:
                svc = CampaignService(conn)
                camp = resolve_campaign(svc, interaction.user.id, ctx.channel_id, campaign, KEEPER_ROLES)
                iid = find_investigator(svc, interaction.user.id, camp.id, investigator)
                res = keeper_change(conn, interaction.user.id, camp.id, iid, what, value, reason)
                text = keeper_change_text(conn, res, interaction.user.id, ctx.lang)
                here = svc.campaign_for_channel(ctx.channel_id)
        except NotFound as e:
            closest = _closest_what(self.db_path, e, ctx.lang)       # closing sweep K, K-8
            if closest is None:
                await reply_error(interaction, e, ctx)
            else:
                from apps.discord_bot.views import error_text
                await _send(interaction, error_text(e, ctx) + "\n" + closest)
            return
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        public = here is not None and here.id == camp.id and not quiet      # as /keeper adjust posts
        if not public and not quiet:
            text += "\n" + render("sw_k_kc_not_here", ctx.lang)
        await interaction.response.send_message(text[:2000], ephemeral=not public,
                                                allowed_mentions=discord.AllowedMentions.none())

    async def _change_what(self, interaction: discord.Interaction, current: str):
        """Closing sweep K, K-8: `/keeper change`'s what: the participant's characteristics and skills (as /check
        offers them), then the other skills of its ruleset."""
        return change_choices(self.db_path, interaction, current)

    # sweep K: rename and end (archive) a campaign, primary Keeper only (cocbot.campaigns.lifecycle)
    @app_commands.command(name="rename", description="Rename a campaign (primary Keeper only; posted in its channel)")
    @app_commands.describe(name="The new name", campaign=CAMPAIGN_DESC)
    async def rename(self, interaction: discord.Interaction, name: str, campaign: Optional[str] = None) -> None:
        from cocbot.campaigns.lifecycle import rename as rename_campaign
        ctx = self.ctx(interaction)
        try:
            camp = self._resolve(interaction, campaign, (ROLE_KEEPER,))
            with get_conn(self.db_path) as conn:
                old, camp = rename_campaign(conn, interaction.user.id, camp.id, name,
                                            getattr(interaction, "guild_id", None))
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        await _send(interaction, render("sw_k_renamed", ctx.lang, old=old, new=camp.name))
        await announce(interaction, self.db_path, camp.id,
                       render("sw_k_renamed_post", ctx.lang, keeper=mention(interaction.user.id), old=old,
                              new=camp.name), ctx.lang)

    @app_commands.command(name="end", description="End (archive) a campaign: its investigators are released (asks first)")
    @app_commands.describe(campaign=CAMPAIGN_DESC)
    async def end(self, interaction: discord.Interaction, campaign: Optional[str] = None) -> None:
        from apps.discord_bot.keeper_views import post_channel
        from cocbot.campaigns.lifecycle import check_end, end as end_campaign
        ctx = self.ctx(interaction)
        try:
            camp = self._resolve(interaction, campaign, (ROLE_KEEPER,))
            with get_conn(self.db_path) as conn:
                camp, names = check_end(conn, interaction.user.id, camp.id)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        await confirm_end(interaction, ctx, camp, names)

    sheet.autocomplete("investigator")(_adjust_investigators)
    low_hp.autocomplete("investigator")(_adjust_investigators)
    check.autocomplete("investigator")(_adjust_investigators)
    pdf.autocomplete("investigator")(_adjust_investigators)
    change.autocomplete("investigator")(_adjust_investigators)
    change.autocomplete("what")(_change_what)
    party.autocomplete("what")(_party_what)

    for _cmd in (panel, invite, remove, luck_recovery, development, adjust, sheet, check, pdf, change, low_hp):
        _cmd.autocomplete("campaign")(_Base.keeper_campaigns)
    for _cmd in (assistant, channel, rename, end):
        _cmd.autocomplete("campaign")(_Base.primary_campaigns)
    rules.autocomplete("campaign")(_Base.keeper_campaigns)
    del _cmd


__all__: List[str] = ["CampaignCog", "KeeperCog", "resolve_campaign", "ask_confirmation"]


async def confirm_leave(interaction, ctx, camp):
    def action():
        with get_conn(ctx.db_path) as conn:
            svc = CampaignService(conn)
            p = svc._active_participant_of_user(camp.id, interaction.user.id)
            name = InvestigatorService(conn).get(interaction.user.id, p.investigator_id).name if p else None
            svc.leave(interaction.user.id, camp.id)
            keeper = keeper_mention(conn, camp.id)
            from cocbot.campaigns.carried import leave_line     # batch 14, lane M: the marks it carries
            carries = leave_line(conn, p.investigator_id, camp.id, ctx.lang) if p else None
        user = mention(interaction.user.id)
        post = (render("un_post_left", ctx.lang, name=name, user=user, campaign=camp.name, keeper=keeper) if name
                else render("un_post_left_none", ctx.lang, user=user, campaign=camp.name, keeper=keeper))
        reply = render("camp_left", ctx.lang, campaign=camp.name)
        if carries:
            post, reply = f"{post}\n{carries}", f"{reply}\n{carries}"
        return reply[:2000], (camp.id, post[:2000])
    await _confirm_command(interaction, ctx, render("camp_leave_confirm", ctx.lang, campaign=camp.name),
                           action, camp.id, "leave", interaction.user.id)


async def confirm_remove(interaction, ctx, camp, user, reason):
    def action():
        from cocbot.db import repo_investigators as repo
        with get_conn(ctx.db_path) as conn:
            svc = CampaignService(conn)
            p = svc._active_participant_of_user(camp.id, user.id)
            inv = repo.get(conn, p.investigator_id) if p else None
            svc.remove_player(interaction.user.id, camp.id, user.id, reason=reason)
            from cocbot.campaigns.carried import leave_line     # batch 14, lane M: the marks it carries
            carries = leave_line(conn, inv.id, camp.id, ctx.lang) if inv else None
        named = {c: render("un_post_removed_name", c, name=inv.name) if inv else "" for c in ("en", "zh")}
        post = render("un_post_removed", ctx.lang, user=mention(user.id), campaign=camp.name, name=named)
        if carries:
            post = f"{post}\n{carries}"[:2000]
        return render("kp_removed", ctx.lang, user=mention(user.id), campaign=camp.name), (camp.id, post)
    await _confirm_command(interaction, ctx, render("kp_confirm_remove_player", ctx.lang, user=mention(user.id),
                                                    campaign=camp.name), action, camp.id, "remove", user.id, reason)


async def confirm_end(interaction, ctx, camp, names):
    from apps.discord_bot.keeper_views import post_channel
    from cocbot.campaigns.lifecycle import end as end_campaign
    listed = ", ".join(f"**{n}**" for n in names) if names else "—"
    prompt = render("sw_k_end_confirm", ctx.lang, campaign=camp.name, n=len(names), who=listed, id=camp.id)
    with get_conn(ctx.db_path) as conn:            # closing sweep K, K-3: unrolled improvement ticks
        from cocbot.rolls.improvement import ticks as held_ticks
        ticking = [name for iid, name in conn.execute(
            "SELECT i.investigator_id, i.name FROM campaign_investigators ci JOIN investigators i ON "
            "i.investigator_id = ci.investigator_id WHERE ci.campaign_id=? AND ci.status='active' "
            "ORDER BY ci.joined_at", (camp.id,)).fetchall() if held_ticks(conn, iid)]
    if ticking:
        prompt += "\n" + render("cs_k_end_ticks", ctx.lang, who=", ".join(f"**{n}**" for n in ticking))

    async def confirm(it: discord.Interaction) -> None:
        target = post_channel(ctx.db_path, camp.id, getattr(it, "channel_id", None))   # before it is unlinked
        from cocbot.campaigns.lifecycle import closing
        try:
            with view.answering(it, "end") as conn:
                closed = closing(conn, camp.id)         # fix run FX13K, K-1: said in the end post
                done, freed, _ = end_campaign(conn, it.user.id, camp.id)
                from cocbot.campaigns.carried import end_lines      # batch 14, lane M: the marks each carries
                carries = end_lines(conn, camp.id, ctx.lang)
        except CharacterError as e:
            await reply_error(it, e, ctx)
            return
        await it.response.edit_message(content=render("sw_k_ended", ctx.lang, campaign=done.name, n=len(freed),
                                                      id=done.id)[:2000], embed=None, view=None)
        post = render("sw_k_ended_post", ctx.lang, keeper=mention(it.user.id), campaign=done.name, n=len(freed))
        post += "\n" + render("fx13k_ended_post_more", ctx.lang, closed=closed)
        if carries:                                 # batch 16 P1-4: sent in parts (_post_to), nothing cut
            post = "\n".join([post, *carries])
        await _post_to(it, target, post, ctx.lang)

    async def cancel(it: discord.Interaction) -> None:
        await it.response.edit_message(content=render("kp_cancelled", ctx.lang), embed=None, view=None)

    from apps.discord_bot.keeper_views import ConfirmView
    from cocbot.ui.pulp_text import split_message
    parts = split_message(prompt) or [""]       # fix FX16 D: in parts at line ends, nothing cut; the buttons last
    view = ConfirmView(ctx, confirm, cancel)
    view.ask(ctx.db_path, "campaign.end", "opener_keeper", campaign=camp.id, user=ctx.owner_id,
             channel=ctx.channel_id, prompt=prompt, data=dict(guild=ctx.guild_id))
    for n, part in enumerate(parts):
        last = {"view": view} if n == len(parts) - 1 else {}
        if n == 0:
            await interaction.response.send_message(part, ephemeral=True, **last)
        else:
            await interaction.followup.send(part, ephemeral=True, **last)
