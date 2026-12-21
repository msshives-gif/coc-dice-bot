"""Navigation after a restart. A screen id is a hint, never a saved answer."""
from __future__ import annotations

from apps.discord_bot.keeper.console_history import render_history
from apps.discord_bot.keeper.roster_views import render_roster
from apps.discord_bot.posts.panels import Ctx, service
from apps.discord_bot.sheet import editor_views, sheet_pages
from apps.discord_bot.sheet.collection_views import render_collection
from cocbot.characters.service import CharacterError
from cocbot.i18n import render
from cocbot.mechanics.derived import CHARACTERISTICS


def legacy_hint(message, lang):
    """Old random ids cannot identify a sheet. Recognize the screen, never guess the owner."""
    text = getattr(message, "content", "") or ""
    for loc in ("en", "zh"):
        start, end = render("delete_confirm", loc, name="{}").split("{}")
        if start in text and end in text and getattr(getattr(message, "flags", None), "ephemeral", False):
            return render("screen_delete", lang)
    for embed in getattr(message, "embeds", ()):
        footer = embed.footer.text or ""
        title = embed.title or ""
        if "/character edit" in footer or any(
                title.endswith(render(key, loc, name="")) for loc in ("en", "zh")
                for key in ("arr_title", "b1_weapons_page_title")):
            return render("screen_legacy_edit", lang)
        if footer.startswith(("Investigator #", "Hero #", "英雄 #", "调查员 #")) or any(
                title.endswith(render(key, loc, name="")) for loc in ("en", "zh")
                for key in ("b1_page_title_backstory", "b1_page_title_story")):
            return render("screen_legacy_sheet", lang)
    return None


STEPS = ("age", "occupation", "choices", "allocation", "review", "archetype", "talents")


def _sheet(ctx, screen, iid, detail):
    if screen == "list":
        return render_collection(ctx, show_archived=detail == "archived")
    if screen == "view":
        loader = sheet_pages.player_loader(ctx, iid)
        page = detail if detail in {p for p, _, _ in sheet_pages.PAGES} else "sheet"
        return loader(page), sheet_pages.SheetPagesView(ctx.owner_id, ctx.lang, loader, page)
    with service(ctx) as svc:
        inv = svc.get(ctx.owner_id, iid)
    if inv.is_archived:
        return None, None
    if screen in ("backstory", "story"):
        return sheet_pages.render_story(ctx, iid, screen)
    if screen == "weapons":
        return sheet_pages.render_weapons(ctx, iid, int(detail) if detail.isdecimal() else None)
    if screen == "catalogue":
        from apps.discord_bot.sheet.weapon_list_views import render_list
        return render_list(ctx, iid)
    if screen == "options":
        from apps.discord_bot.creation.pulp_options import render_options
        return render_options(ctx, iid)
    if inv.status == "draft":
        if screen == "campaign":
            from apps.discord_bot.creation.campaign_choice_views import render_campaign_choice
            return render_campaign_choice(ctx, iid)
        if screen == "arrange":
            from apps.discord_bot.creation.arrange_views import render_arrange
            rev, _, values = detail.partition(".")
            if rev == str(inv.rev) and len(values) == 2 * len(CHARACTERISTICS) and values.isdecimal():
                pending = {key: int(values[i:i+2]) for i, key in zip(range(0, len(values), 2), CHARACTERISTICS)}
                return render_arrange(ctx, iid, pending, inv.rev)
            return render_arrange(ctx, iid)
        if screen in STEPS:
            from apps.discord_bot.creation.creation_views import render_step
            state = {}
            if screen == "choices" and detail:
                group, _, category = detail.partition(".")
                if group.isdecimal():
                    state.update(group=int(group), category=category or None)
            elif screen == "occupation" and detail.isdecimal():
                state["card"] = int(detail)
            elif screen == "archetype" and detail:
                state["preview"] = detail
            elif screen == "allocation" and detail in ("interest", "archetype", "package"):
                state["screen"] = detail
            return render_step(ctx, iid, screen, **state)
    return editor_views.render_panel(ctx, iid)


def recover(db, interaction, parts, lang):
    user = interaction.user.id
    channel = getattr(interaction, "channel_id", None)
    ctx = Ctx(db, user, getattr(interaction, "guild_id", None), lang, channel)
    if len(parts) != 6 or not parts[3].isdecimal() or len(parts[3]) > 18:
        return render("screen_gone", lang), {}
    _, screen, here, number, detail, _ = parts
    iid = int(number)
    if here != "0" and here != str(channel):
        return render("screen_channel", lang), {}
    if screen in ("create", "party", "prompt", "delete"):
        return render("screen_" + screen, lang), {}
    try:
        if screen in ("console", "history", "keeper_sheet"):
            from apps.discord_bot.keeper import keeper_views as keeper
            cid = int(detail)
            if screen == "history":
                embed, view = render_history(ctx, cid, iid or None)
            elif screen == "keeper_sheet":
                loader = sheet_pages.keeper_loader(db, user, cid, iid, lang)
                embed, view = loader("sheet"), sheet_pages.SheetPagesView(user, lang, loader)
            elif iid:
                embed, view = keeper.render_detail(ctx, cid, iid)
            else:
                embed, view = render_roster(ctx, cid)
            code = "screen_keeper_sheet" if screen == "keeper_sheet" else "screen_console"
        else:
            embed, view = _sheet(ctx, screen, iid, detail)
            if view is None:
                return render("screen_restore", lang, id=iid), {}
            code = {"list": "screen_list", "view": "screen_view"}.get(screen, "screen_edit")
            if screen in STEPS and getattr(view, "drawn", None):
                code = "screen_edit" if view.resume_in_editor else "screen_creation"
            if screen == "arrange" and hasattr(view, "pending"):
                code = "screen_arrange"
        return render(code, lang, id=iid), {"view": view, "embed": embed}
    except (CharacterError, KeyError, ValueError, OverflowError):
        # A stale step can be gone even while the sheet still exists.
        if screen in STEPS or screen in ("arrange", "campaign", "options"):
            try:
                embed, view = editor_views.render_panel(ctx, iid)
                return render("screen_edit", lang, id=iid), {"view": view, "embed": embed}
            except CharacterError:
                pass
        return render("screen_gone", lang), {}
