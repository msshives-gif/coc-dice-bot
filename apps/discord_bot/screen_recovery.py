"""Navigation after a restart. A screen id is a hint, never a saved answer."""
from __future__ import annotations

import discord

from cocbot.characters.service import CharacterError
from cocbot.i18n import render


def tag(view, screen, iid=0, detail="", *, ctx=None):
    """Keep the random component suffix and leave stored decisions alone."""
    ctx = ctx or getattr(view, "ctx", None)
    channel = getattr(ctx, "channel_id", None) or 0
    prefix = f"screen:{screen}:{channel}:{iid or 0}:{detail}:"
    if len(prefix) > 84:
        prefix = f"screen:{screen}:{channel}:{iid or 0}::"
    view.recovery_prefix = prefix
    for item in ([view] if isinstance(view, discord.ui.Modal) else view.children):
        if item.custom_id and ":" not in item.custom_id:
            item.custom_id = (prefix + item.custom_id)[:100]
    return view


def tag_form(form, parent):
    prefix = getattr(parent, "recovery_prefix", None)
    if prefix:
        form.custom_id = (prefix + form.custom_id.split(":")[-1])[:100]


def legacy_hint(message, lang):
    """Old random ids cannot identify a sheet. Recognize the screen, never guess the owner."""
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


def tag_step(view, iid, step, state):
    # Carry navigation only. Never put free text, form fields or an answer in a custom id.
    detail = ""
    if step == "choices" and state.get("group") is not None:
        detail = f"{state['group']}.{state.get('category') or ''}"
    elif step == "occupation":
        detail = state.get("card") or ""
    elif step == "archetype":
        detail = state.get("preview") or ""
    elif step == "allocation":
        detail = state.get("screen") or ""
    return tag(view, step, iid, detail)


STEPS = ("age", "occupation", "choices", "allocation", "review", "archetype", "talents")


def _sheet(ctx, screen, iid, detail):
    from apps.discord_bot import sheet_rest_views as rest, views
    if screen == "list":
        return views.render_collection(ctx, show_archived=detail == "archived")
    if screen == "view":
        loader = rest.player_loader(ctx, iid)
        page = detail if detail in {p for p, _, _ in rest.PAGES} else "sheet"
        return loader(page), rest.SheetPagesView(ctx.owner_id, ctx.lang, loader, page)
    with views.service(ctx) as svc:
        inv = svc.get(ctx.owner_id, iid, include_archived=False)
    if screen in ("backstory", "story"):
        return rest.render_story(ctx, iid, screen)
    if screen == "weapons":
        return rest.render_weapons(ctx, iid, int(detail) if detail.isdecimal() else None)
    if screen == "catalogue":
        from apps.discord_bot.weapon_list_views import render_list
        return render_list(ctx, iid)
    if screen == "options":
        from apps.discord_bot.pulp_creation_views import render_options
        return render_options(ctx, iid)
    if inv.status == "draft":
        if screen == "campaign":
            from apps.discord_bot.campaign_choice_views import render_campaign_choice
            return render_campaign_choice(ctx, iid)
        if screen == "arrange":
            from apps.discord_bot.arrange_views import render_arrange
            from cocbot.mechanics.derived import CHARACTERISTICS
            rev, _, values = detail.partition(".")
            if rev == str(inv.rev) and len(values) == 2 * len(CHARACTERISTICS) and values.isdecimal():
                pending = {key: int(values[i:i+2]) for i, key in zip(range(0, len(values), 2), CHARACTERISTICS)}
                return render_arrange(ctx, iid, pending, inv.rev)
            return render_arrange(ctx, iid)
        if screen in STEPS:
            from apps.discord_bot.creation_views import render_step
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
    return views.render_panel(ctx, iid)


def recover(db, interaction, parts, lang):
    from apps.discord_bot import views
    user = interaction.user.id
    channel = getattr(interaction, "channel_id", None)
    ctx = views.Ctx(db, user, getattr(interaction, "guild_id", None), lang, channel)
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
            from apps.discord_bot import keeper_views as keeper, sheet_rest_views as rest
            cid = int(detail)
            if screen == "history":
                embed, view = keeper.render_history(ctx, cid, iid or None)
            elif screen == "keeper_sheet":
                loader = rest.keeper_loader(db, user, cid, iid, lang)
                embed, view = loader("sheet"), rest.SheetPagesView(user, lang, loader)
            elif iid:
                embed, view = keeper.render_detail(ctx, cid, iid)
            else:
                embed, view = keeper.render_roster(ctx, cid)
            code = "screen_keeper_sheet" if screen == "keeper_sheet" else "screen_console"
        else:
            embed, view = _sheet(ctx, screen, iid, detail)
            code = {"list": "screen_list", "view": "screen_view"}.get(screen, "screen_edit")
            if screen in STEPS and getattr(view, "drawn", None):
                code = "screen_creation" if screen not in ("archetype", "talents") else "screen_edit"
            if screen == "arrange" and hasattr(view, "pending"):
                code = "screen_arrange"
        return render(code, lang, id=iid), {"view": view, "embed": embed}
    except (CharacterError, KeyError, ValueError, OverflowError):
        # A stale step can be gone even while the sheet still exists.
        if screen in STEPS or screen in ("arrange", "campaign", "options"):
            try:
                embed, view = views.render_panel(ctx, iid)
                return render("screen_edit", lang, id=iid), {"view": view, "embed": embed}
            except CharacterError:
                pass
        return render("screen_gone", lang), {}
