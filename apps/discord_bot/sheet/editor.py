"""The investigator editor's pages and hand-offs to character creation and play."""
from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from typing import Optional, Tuple

import discord

from apps.discord_bot.creation.creation_views import Fixing, render_step
from apps.discord_bot.posts.panels import Ctx, OwnedModal, service
from apps.discord_bot.sheet import weapon_list_views  # register the picker and the section hand-off
from apps.discord_bot.sheet.editor_fields import fields
from apps.discord_bot.sheet.sheet_view import active_here, owner_sheet, story_page, CONTINUATION, PAGES, LABEL_MAX
from cocbot.campaigns.checks import roller_investigator
from cocbot.campaigns.creation import draft_notice, talents_in_force
from cocbot.campaigns.service import CampaignService
from cocbot.characters import experience, journal, sheet_values
from cocbot.characters.models import Investigator, STATUS_DRAFT
from cocbot.characters.service import InvestigatorService
from cocbot.occupations.creation_steps import draft_direction, editor_step
from cocbot.sheet import editor
from cocbot.sheet.sections import TOKEN, edit_notice
from engine.storage import builds
from engine.discord import sheet_receipts, delivery, open_build
from apps.discord_bot.posts.panels import OwnedView
from engine.discord import form_drafts, replies, screen_tags, sheet_editor
from engine.discord.channels import at_channel
from engine.discord.sheet_fields import add_field
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.table import audience, contracts as C
from engine.text import limits
from engine.text.i18n import Msg, label, localize, render
from engine.text.post_text import escape_markdown


def check_line(conn, ctx, *, kept=False):
    """Which investigator /check uses here: in a campaign's channel the one joined with, and why."""
    playing = CampaignService(conn).context(ctx.owner_id, ctx.channel_id)
    if playing:
        return render("sheet_check_campaign", ctx.lang, name=playing.investigator.name, campaign=playing.campaign.name)
    from cocbot.characters.acting import SeveralDrafts
    try:
        here = roller_investigator(conn, ctx.owner_id, ctx.guild_id, ctx.channel_id, ambiguity="ask")
    except SeveralDrafts:
        return render("draft_many", ctx.lang)
    if here is None:
        return render("sheet_check_base", ctx.lang)
    return render("sheet_check_kept" if kept else "sheet_check_here", ctx.lang, name=here.name)


def selection_notice(svc, ctx, everywhere=False):
    # A redelivered press can refer to a choice since replaced or cleared.
    choices = svc.selections(ctx.owner_id, ctx.guild_id)
    default = everywhere or ctx.guild_id is None
    selected = choices["default" if default else "server"]
    if selected is None:
        notice = render("sheet_no_default" if default else "sheet_no_server_choice", ctx.lang)
        return notice + " " + check_line(svc.conn, ctx)
    key = "sheet_selected_default" if default else "sheet_selected_server"
    notice = render(key, ctx.lang, name=selected.name)
    server = choices.get("server")
    if default and server and server.id != selected.id:
        notice += " " + render("sheet_server_override", ctx.lang, name=server.name)
    return notice + " " + check_line(svc.conn, ctx, kept=True)


@dataclass(frozen=True, kw_only=True)
class _FixingViewer(C.Viewing):
    """Carry the Fix through the editor to its own Review & finish link."""
    fixing: Fixing


def viewer(ctx, iid):
    args = str(ctx.owner_id), iid, ctx.lang, ctx.channel_id, ctx.guild_id, audience.EDIT
    return _FixingViewer(*args, fixing=ctx.fixing) if ctx.fixing is not None else C.Viewing(*args)


def render_panel(ctx, investigator_id, *, back=None):
    """The editor's main page. ``back``: a way back carried through the editor's pages (sheet_editor.panel)."""
    if ctx.fixing is not None and back is None:
        from apps.discord_bot.creation.review_views import ReviewReturn
        back = ReviewReturn(ctx, investigator_id, ctx.fixing.review())
    return sheet_editor.panel(ctx.db_path, viewer(ctx, investigator_id), back=back)


def render_story(ctx, investigator_id, page="backstory", *, back=None):
    return sheet_editor.panel(ctx.db_path, viewer(ctx, investigator_id), PAGES.index(page), back=back)


async def open_story(interaction, ctx, investigator_id, page="backstory", *, back=None):
    embed, view = render_story(ctx, investigator_id, page, back=back)
    await replies.edit_private(interaction, "", view, embed=embed, fallback=True)


@at_channel(0, autocomplete=False)
async def show_stale(interaction, ctx, investigator_id, redraw=None):
    return await sheet_editor.stale(interaction, ctx.lang, redraw, partial(render_panel, ctx, investigator_id))


async def refresh_panel(interaction: discord.Interaction, ctx: Ctx, investigator_id: int,
                        content: Optional[str] = None, *, back=None) -> None:
    embed, view = render_panel(ctx, investigator_id, back=back)
    await replies.edit_private(interaction, content, view, embed=embed, fallback=True)


# --- modals -------------------------------------------------------------------

class CreateModal(OwnedModal):
    """Campaign and ruleset choices for a new investigator, with the same fields as Bio."""

    def __init__(self, ctx: Ctx, ruleset: Optional[str] = None, campaign_id: Optional[int] = None, campaign_choices: int = 0,
                 campaign_name: Optional[str] = None, ruleset_asked: Optional[str] = None, open_build=False):
        self.sharing = open_build
        spec = fields(None, None, "bio", ctx.lang)
        super().__init__(ctx, spec.title)
        self.ruleset = ruleset      # new investigators only; None = default_ruleset()
        # new investigators only: the campaign /character create decided, and how many it could choose from
        self.campaign_id, self.campaign_choices = campaign_id, campaign_choices
        self.campaign_name, self.campaign_gone = campaign_name, False      # closed before the form came back
        self.ruleset_asked = ruleset_asked      # the ruleset option the campaign's replaced (None: none)
        for field in spec.fields:
            setattr(self, field.key + "_input", add_field(self, field, ctx.lang))
        self.name_input.custom_id = f"again:create:{campaign_id or 0}:{ruleset or ''}"

    async def interaction_check(self, interaction):
        return await replies.admit(interaction, audience.ACTOR, audience.About(actor=self.ctx.owner_id,
                                   channel=self.ctx.channel_id, private=True), self.ctx.db_path, channel=True)

    async def on_submit(self, interaction):
        try:
            if self.sharing:
                if not await self.interaction_check(interaction):
                    return
                if not interaction.guild_id or (interaction.guild_id, interaction.channel_id) != (
                        self.ctx.guild_id, self.ctx.channel_id):
                    return await open_build.notice(interaction, "build_server")
                await replies.defer_private(interaction)
            with service(self.ctx, atomic=self.sharing) as svc:
                if self.sharing:
                    sheet_receipts.guard_link(svc.conn, interaction.channel_id)
                inv = self.create(svc)
                if self.sharing:
                    build = open_build.reserve(svc.conn, interaction, inv.id)
        except builds.Expired:
            return await open_build.expired(interaction)
        except CharacterError as exc:
            return await replies.reply_error(interaction, exc, self.ctx.db_path)
        embed, view = self.created_screen(inv)
        if self.sharing:
            return await open_build.publish(interaction, build, view, text=self.created_message(inv), embed=embed)
        await interaction.response.send_message(content=self.created_message(inv), embed=embed, view=view, ephemeral=True)

    def create(self, svc: InvestigatorService) -> Investigator:
        bio = dict(occupation=self.occupation_input.value, age=self.age_input.value,
                   residence=self.residence_input.value, birthplace=self.birthplace_input.value)
        inv = svc.create(self.ctx.owner_id, self.name_input.value, self.ruleset,
                         creation_campaign_id=self.campaign_id, **bio)
        # gone or archived since the command: the service made it for no campaign (its rule)
        self.campaign_gone = self.campaign_id is not None and inv.creation_campaign_id is None
        return inv

    def created_message(self, inv: Investigator) -> Optional[str]:
        from apps.discord_bot.creation.pulp_options import rules_name
        rules = render("pc_created_rules", self.ctx.lang, rules=rules_name(inv.ruleset, self.ctx.lang))
        from apps.discord_bot.creation.campaign_choice_views import created_campaign_line, created_override_line
        if self.campaign_gone:
            line = render("ha_created_gone", self.ctx.lang, campaign=self.campaign_name or "?")
        else:
            line = created_campaign_line(self.ctx, inv, self.campaign_choices)
        if line:
            rules += "\n" + line
        if self.ruleset_asked:
            rules += "\n" + created_override_line(self.ctx.lang, inv, self.ruleset_asked, self.campaign_name or "?",
                                                   self.campaign_gone)
        with get_conn(self.ctx.db_path) as conn:
            direction = draft_direction(conn, inv)
        if inv.is_pulp:
            from apps.discord_bot.creation.pulp_options import knacks_text
            with get_conn(self.ctx.db_path) as conn:      # the number of talents THIS draft takes
                knacks = knacks_text(talents_in_force(conn, inv), self.ctx.lang)
            return render("pc_created_pulp", self.ctx.lang, name=inv.name, knacks=knacks, id=inv.id,
                          control=direction) + "\n" + rules
        return render("b16p1_created_draft", self.ctx.lang, name=inv.name, id=inv.id,
                      control=direction) + "\n" + rules

    def created_screen(self, inv: Investigator) -> Tuple[discord.Embed, discord.ui.View]:
        """A new Pulp hero opens on the first creation step, the archetype (docs/PULP.md 1.1); a standard
        7e investigator's first step, the characteristics, is on the sheet editor."""
        if inv.is_pulp:
            return render_step(self.ctx, inv.id, "archetype")
        return render_panel(self.ctx, inv.id)


def page(tx, who, index):
    svc = InvestigatorService(tx)
    inv = svc.get(who.user, who.character)
    lang = who.lang
    buttons = []

    def add(key, code, row, route="link", icon="", style="secondary", *, disabled=False, tab=0, text=""):
        buttons.append(C.EditorButton(key, text or label(code, lang, LABEL_MAX), row, route, icon,
                                      style, disabled, tab, "story" if route == "section" else "",
                                      refresh_terms=key in ("roll", "finish"), defer_update=key == "arrange"))

    if not 0 <= index <= len(PAGES):
        raise CharacterError(Msg("action_gone"))
    refresh = inv.status == STATUS_DRAFT and inv.creation_campaign_id is not None
    if index and not inv.is_archived:
        shown = story_page(tx, inv, (*PAGES, CONTINUATION)[index], lang)
        if index >= len(shown.tabs):  # the story was shortened since this tab was posted
            index = 1
        for i, t in enumerate(shown.tabs):
            add(t.key, "", 0, "page", t.emoji, disabled=i == index, tab=i, text=t.label)
        tabs_only = tuple(buttons)
        buttons.clear()
        if index in (1, len(PAGES)):
            rest = sheet_values.load(tx, inv.id)
            owed = experience.backstory_asks(experience.taken(tx, inv), rest) if inv.status == STATUS_DRAFT else ()
            for key in sheet_values.BACKSTORY_KEYS:
                add("backstory:" + key, "b1_box_" + key, 1, "form", "📖" if key in owed else "",
                    text=label("b1_box_" + key, lang, limits.OPTION_TEXT))
            add("story", "b1_btn_my_story", 1, "form", "📝")
            choices = [(k, label("b1_box_" + k, lang, limits.OPTION_TEXT), "⭐", k == rest.key_connection)
                       for k in sheet_values.BACKSTORY_KEYS if rest.backstory.get(k)]
            if choices:
                choices.append(("none", label("sw_p_key_none", lang, limits.OPTION_TEXT), "", rest.key_connection is None))
            return C.Editor(shown, inv.rev, TOKEN, tabs_only, "key", tuple(choices),
                            label("sw_p_key_ph", lang, limits.PLACEHOLDER), tuple(buttons),
                            label("edit_owed" if owed else "edit_field", lang, limits.PLACEHOLDER),
                            refresh_on_form=refresh)
        add("gear", "section_gear", 1, "section", "🎒")
        add(weapon_list_views.HOST, "b1_btn_weapons", 1, "section", "🔫")
        if inv.is_pulp:
            add("talents", "pc_btn_talents", 1, "section", "⭐")
        add("look", "b1_btn_look", 1, "form", "🖼️")
        add("money", "b1_btn_money", 1, "form", "💰")
        gear = C.EditorButton("gear", label("section_gear", lang, LABEL_MAX), 4, "form")
        return C.Editor(shown, inv.rev, TOKEN, tabs_only, actions=tuple(buttons), retry_forms=(gear,),
                        actions_title=label("edit_field", lang, limits.PLACEHOLDER), refresh_on_form=refresh)

    notice = localize(edit_notice(inv), lang)
    enabled = editor.controls(tx, inv, who)
    if enabled.get("creation") is False:
        notice = render("enter_chars_first", lang)
    if enabled.get("archive") is False and (reason := editor.unavailable(tx, inv)):
        caption = render("editor_archive_leave", lang, campaigns=escape_markdown(reason.params["campaigns"]))
        notice = "\n".join(filter(None, (notice, caption)))
    forward = ""
    if inv.status == STATUS_DRAFT:
        forward = editor_step(tx, inv)
        selected = svc.active(inv.owner_user_id, who.guild)
        if not selected or selected.id != inv.id:
            notice = "\n".join(filter(None, (notice, render("draft_inactive", lang))))
    shown = owner_sheet(tx, inv, who.guild, who.channel, lang, notice=notice)
    playing = CampaignService(tx).context(inv.owner_user_id, who.channel)
    here = playing is not None and playing.investigator.id == inv.id
    active = active_here(svc, inv.owner_user_id, who.guild, playing)
    review = bool(inv.occupation_id)
    for row, items in enumerate((
        (("archetype", "pc_btn_archetype", "link", "🦸", "secondary"),
         ("characteristics", "u1_step_characteristics", "link", "🎲", "secondary"),
         ("talents", "pc_btn_talents", "link", "✨", "secondary"),
         ("creation", "editor_creation", "link", "🧭", "secondary")),
        (("bio", "editor_bio", "form", "🪪", "secondary"),
         ("skill", "editor_skill", "form", "📚", "secondary"),
         ("resources", "un_btn_adjust_here" if here else "un_btn_resources", "form", "❤️", "secondary")),
        (("select", "editor_select", "link", "⭐", "success"),
         ("rules", "pc_btn_rules_short", "link", "⚙️", "secondary"),
         ("pulp_options", "pc_btn_options", "link", "⚙️", "secondary"),
         ("campaign", "ha_btn_campaign", "link", "🎯", "secondary"),
         ("archive", "sheets_archive", "write", "🗄️", "secondary"),
         ("finish", "editor_review" if review else "btn_finish_unchecked", "link" if review else "write", "✅", "success")),
        (("story", "tr3_story_route", "page", "📖", "secondary"),
         ("belief", "fx17c3_choose", "link", "", "secondary")))):
        for key, code, route, icon, style in items:
            if key not in enabled:
                continue
            if key == "select" and active and active.id == inv.id:
                style = "secondary"
            text = ""
            if key == "resources" and enabled[key]:
                text = "HP·MP·SAN"
            if key == "belief":
                text = label(code, lang, limits.BUTTON_LABEL)
            add(key, code, row, route, icon, style, text=text, tab=int(key == "story"), disabled=not enabled[key])
    if inv.status == STATUS_DRAFT:
        add("build_open", "build_open", 3, disabled=not who.guild)
    # Keep Characteristics as the route to the whole step. Name a retry by its particular fields.
    groups = tuple(C.EditorButton(key, ", ".join(render("res_luck", lang) if stat == "LUCK" else stat
                                                 for stat in editor.stats(tx, inv, key)), 4, "form")
                   for key in ("chars1", "chars2") if not inv.is_archived)
    return C.Editor(shown, inv.rev, TOKEN, tuple(buttons), forward=forward, refresh_on_form=refresh,
                    retry_forms=groups)


def form(tx, who, key, preview=False):
    inv = InvestigatorService(tx).get(who.user, who.character)
    if inv.is_archived or not editor.controls(tx, inv, who).get(key, True):
        return None
    spec = fields(tx, inv, key, who.lang)
    return spec if preview else editor.opened(tx, who, spec)


def modal(ctx, inv, key, *, review=False, keys=None, pages=None):
    """Open an editor form on the creation path, keeping its return destination (Review: on its page)."""
    with service(ctx, atomic=True) as svc:
        spec = fields(svc.conn, inv, key, ctx.lang, keys=keys)
        spec = editor.opened(svc.conn, viewer(ctx, inv.id), spec)
    back = partial(render_step, ctx, inv.id, "review", **(pages or {})) if review else None
    if key in ("chars1", "chars2") and not review:
        back = partial(render_step, ctx, inv.id, "characteristics")
    index = 1 if key.startswith("backstory") or key == "story" else 2 if key in ("gear", "look", "money") else 0
    form = sheet_editor.EditorForm(ctx.db_path, viewer(ctx, inv.id), spec, index, back=back)
    if key == "backstory":
        form_drafts.mark_inputs(form.inputs.values(), "backstory:" + spec.fields[0].key)
    return form


def return_step(interaction, character, origin):
    from apps.discord_bot.creation.creation_views import render_step
    return render_step(weapon_list_views.context(interaction), character, origin["step"], **origin["state"])


async def ask_before_roll(interaction, ctx, iid, rev, drawn):
    with service(ctx) as svc:
        svc.check_current(ctx.owner_id, iid, rev)
        inv = svc.get(ctx.owner_id, iid, include_archived=False)
    if not any(editor.roll_warning(inv)):
        return False
    await sheet_editor.write(interaction, character=iid, key="roll", revision=rev, token=TOKEN,
                             refresh_terms=True, origin=dict(step=drawn[0], state=drawn[1]))
    return True


async def link(it, key, who, revision, *, path, edits=(), back=None):
    """Leave the editor for another family, retaining the opening revision for a write."""
    fixing = who.fixing if key == "finish" and isinstance(who, _FixingViewer) else None
    ctx = Ctx(path, int(who.user), who.guild, who.lang, who.channel, fixing=fixing)
    iid = who.character
    if key == "build_open":
        return await sharing(it, ctx, iid, revision)
    if key == "age":
        from apps.discord_bot.creation.age_views import asks_first
        with service(ctx) as svc:
            svc.check_current(who.user, iid, revision)
        return await asks_first(it, ctx, iid, revision, {e.key: e.value for e in edits}, back)
    if key == "select":
        with service(ctx) as svc:
            if svc.get(who.user, iid).status == STATUS_DRAFT:
                return await refresh_panel(it, ctx, iid)
        result = journal.select(ctx.db_path, iid, ctx.guild_id, expect_rev=revision)
        if result and result.status == "done" and (press := builds.current.get()):
            press.saved = True
        with service(ctx) as svc:
            notice = selection_notice(svc, ctx)
        if result.status == "replayed":
            return await replies.update(it, content=notice)
        if delivery.record(it).continuation:
            embed, view = render_panel(ctx, iid)
            view.select_button.disabled = True
            return await replies.edit_private(it, notice, view, embed=embed, fallback=True)
        return await refresh_panel(it, ctx, iid, notice)
    if key == "belief":
        from apps.discord_bot.play.sanity.belief_views import choose
        return await choose(it, ctx, iid)
    if key == "campaign":
        from apps.discord_bot.creation.campaign_choice_views import show_campaign_choice
        return await show_campaign_choice(it, ctx, iid, "editor")
    if key in ("rules", "pulp_options"):
        from apps.discord_bot.creation.pulp_options import show_ruleset, show_options
        return await (show_ruleset if key == "rules" else show_options)(it, ctx, iid)
    from apps.discord_bot.creation.creation_views import open_creation
    if key == "creation":
        return await open_creation(it, ctx, iid, occupation_skills=True)
    return await open_creation(it, ctx, iid, "review" if key == "finish" else key)


async def sharing(it, ctx, iid, revision, *, review=False, recovered=False, cancelled=False):
    """Only the owner can change the audience. Warn before publishing an existing draft."""
    if str(it.user.id) != str(ctx.owner_id):
        return await replies.refuse(it, "not_yours", audience="owner")
    if not ctx.guild_id or ctx.guild_id != it.guild_id or ctx.channel_id != it.channel_id:
        return await open_build.notice(it, "build_server")
    if press := builds.current.get():
        if press.build.character != iid:
            raise builds.Expired
        await it.response.defer()
        with service(ctx, atomic=True) as svc:
            svc.conn.execute("DELETE FROM open_builds WHERE run=?", (press.build.run,))
        token = builds.current.set(None)
        delivery.record(it).build = None
        try:
            embed, view = render_panel(ctx, iid)
            text = render("build_stopped", ctx.lang, id=iid)
            await replies.private(it, text, view, embed=embed)
            await it.message.edit(content=text, embed=None, view=None, allowed_mentions=discord.AllowedMentions.none(),
                                  **replies.quote_edit(it.message))
        finally:
            builds.current.reset(token)
        return

    with get_conn(ctx.db_path) as tx:
        active = builds.read(tx, iid)
    if active:
        return await open_build.elsewhere(it, active)

    def draw():
        return render_step(ctx, iid, "review") if review else render_panel(ctx, iid)

    async def enable(interaction):
        if (interaction.user.id, interaction.guild_id, interaction.channel_id) != (
                ctx.owner_id, ctx.guild_id, ctx.channel_id):
            return await replies.refuse(interaction, "not_yours", audience="owner")
        await replies.defer_private(interaction)
        if prompt.is_finished():
            return await open_build.expired(interaction)
        try:
            with service(ctx, atomic=True) as svc:
                build = open_build.reserve(svc.conn, interaction, iid, revision=revision)
        except (builds.Expired, CharacterError):
            with get_conn(ctx.db_path) as tx:
                active = builds.read(tx, iid)
            if active:
                return await open_build.elsewhere(interaction, active)
            return await open_build.expired(interaction)
        prompt.stop()
        card, controls = draw()
        await open_build.publish(interaction, build, controls, embed=card)

    async def cancel(interaction):
        card, controls = draw()
        await replies.edit_private(interaction, render("share_cancelled", ctx.lang), controls, embed=card, fallback=True)

    if cancelled:
        return await cancel(it)

    prompt = OwnedView(ctx)
    open_build.offer(prompt, label("build_open", ctx.lang, 80), label("action_cancel", ctx.lang, 80),
                     enable, cancel, commit=False)
    page = "review" if review else "editor"
    detail = f"{page}.{ctx.owner_id}"
    screen_tags.tag_item(prompt.children[1], "share", iid, detail, ctx=ctx, marker="c")
    screen_tags.tag(prompt, "share", iid, detail)
    with service(ctx) as svc:
        notice = draft_notice(svc.conn, svc.get(ctx.owner_id, iid), ctx.lang)
    text = "\n".join(filter(None, (notice, render("build_warning", ctx.lang))))
    if recovered:
        return await replies.private(it, render("old_screen", ctx.lang) + "\n" + text, prompt)
    await replies.edit_private(it, text, prompt, clear_embed=True, fallback=True)
