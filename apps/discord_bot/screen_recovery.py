"""Navigation after a restart. A screen id is a hint, never a saved answer."""
from __future__ import annotations

import re

import discord

from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import label, localize, render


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


def _old_control(interaction, custom):
    """Only the component with this random id on the original post can identify a pre-upgrade control."""
    message = interaction.message
    if not message or getattr(getattr(message, "flags", None), "ephemeral", False):
        return None
    form = interaction.type is discord.InteractionType.modal_submit
    for row in getattr(message, "components", ()):
        for item in getattr(row, "children", ()):
            if not form and getattr(item, "custom_id", None) != custom:
                continue
            text = getattr(item, "label", None)
            for key, action in (("rs3_btn_reduce", "san.resilient" if form else "san.reduce"),
                                ("b15l_btn_set_luck", "set.luck"), ("b16s_btn_talent", "san.talent")):
                if form and action != "san.resilient":
                    continue
                if text and any(text == label(key, loc, 80) for loc in ("en", "zh", "both")):
                    return action
            if not form and text and str(getattr(item, "emoji", "")) == "✨":
                return "san.add"
    return None


async def recover_table_control(db, interaction, parts, lang):
    """Recognise set Luck and Resilient, including their old random ids and companion Sanity decisions."""
    old = len(parts) == 1
    action = _old_control(interaction, parts[0]) if old else parts[0]
    if not action:
        return False
    user, channel, msg = interaction.user.id, interaction.channel_id, interaction.message
    view = line = None
    with get_conn(db) as conn:
        if action == "san.add":
            from apps.discord_bot.pulp_table_next import legacy_add
            try:
                view, line = legacy_add(conn, db, interaction, lang)
            except CharacterError as exc:
                line = localize(exc.args[0], lang)
        elif action == "san.talent":
            from apps.discord_bot.sanity_day_views import legacy_talent
            view, line = legacy_talent(conn, db, interaction, lang)
        elif action == "set.luck":
            from apps.discord_bot.combat_luck_views import recover_set_luck
            if old:
                row = conn.execute("SELECT roll_id FROM questions WHERE message_id=? AND channel_id=? "
                                   "AND kind IN ('damage.post','tick') LIMIT 1", (msg.id, str(channel))).fetchone()
                if row:
                    number = row[0]
                else:
                    # A set of misses may have neither Apply nor a Tick. The shot lines still name the rolls.
                    match = re.search(r"(?m)^• [^\n#]*#([0-9]{1,18})\b", msg.content or "")
                    if not match:
                        return False
                    number = int(match[1])
            elif len(parts) == 2 and parts[1].isdecimal() and len(parts[1]) <= 18:
                number = int(parts[1])
            else:
                return False
            view = recover_set_luck(conn, db, user, channel, lang, number, msg)
            if not view:
                line = render("shot_luck_closed", lang)
        else:
            from apps.discord_bot.sanity_loss_views import recover_reduction
            if old:
                # Match the translated roll marker, not another number in the hero or campaign name.
                markers = [render("rs3_head", loc, name="", campaign="", roll="{}", result="").split("· ")[-1]
                           .partition("{}")[0] for loc in ("en", "zh")]
                match = re.search("(?:" + "|".join(map(re.escape, markers)) + r")([0-9]{1,18})\b", msg.content or "")
                if not match:
                    return False
                number = int(match[1])
                row = conn.execute("SELECT event_id FROM questions WHERE message_id=? AND channel_id=? "
                                   "AND kind IN ('int','san.bout','belief.first')", (msg.id, str(channel))).fetchone()
                if row:
                    event = row[0]
                else:
                    from cocbot.campaigns.sanity_loss import stored
                    from cocbot.ui.sanity_loss_text import loss_text
                    loss = stored(conn, number)
                    if not loss or not any(loss_text(loss, loc).splitlines()[0] in msg.content
                                           for loc in ("en", "zh")):
                        return False
                    event = loss.event_id
            elif len(parts) == 4 and all(p.isdecimal() and len(p) <= 18 for p in parts[1:3]):
                number, event = map(int, parts[1:3])
            else:
                return False
            view, line = recover_reduction(conn, db, user, channel, lang, number, event)
            if view and action == "san.resilient":
                line = render("b16b_dead_form", lang) + "\n" + render("sanity_resilient_reopen", lang, id=number)
    if not view and not line:
        return False
    if (view and hasattr(view, "sanity_post_id") and msg
            and not getattr(getattr(msg, "flags", None), "ephemeral", False)):
        view.sanity_post = msg
    await interaction.response.send_message(line or render("con1c_recovered", lang), ephemeral=True,
                                            **({"view": view} if view else {}))
    return True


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
