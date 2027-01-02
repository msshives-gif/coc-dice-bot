"""Sheet pages posted before the sheet moved onto the shared sheet: their tabs answer through it after a restart.

Old ID shapes (docs/code/restart.md, "Older sheet pages"):
- ``screen:list:<channel>:0:<filter>:<random>`` and ``screen:delete:<channel>:<investigator>::<random>``
  (docs/code/restart.md, "Sheet lists").
- ``screen:view:<channel>:<investigator>:<page shown>:<random>``: the owner's sheet, private or posted in the channel;
  only the owner turned it.
- ``screen:keeper_sheet:0:<investigator>:<campaign>:<random>``: a Keeper's or assistant's read-only view.

Neither page ID says which tab was pressed: the button's own label on the message does, in either language, when it is one
tab's and no other button reads the same; failing that, the presser is told privately how to reopen the sheet and
the post is left as it is. The shared sheet then checks who may see the sheet, as for its own tabs: the owner's page
only for its owner (anyone else, and a sheet that is gone, get the same answer), a Keeper's only on a private
message and only for the campaign it names. Removed by the clean-up rule for old IDs (60 days, and no open post an
old ID could address).
"""
from __future__ import annotations

import discord

from engine.discord import form_drafts, replies, sheet_list, sheet_open, sheets
from engine.table import audience
from engine.discord.controls import stamped
from engine.storage.connection import get_conn
from engine.text.i18n import label, render
from apps.discord_bot.sheet.sheet_view import LABEL_MAX, TABS
from cocbot.campaigns.questions import review_finish

EDIT = ("edit", "backstory", "story")
OLD = ("view", "keeper_sheet", "list", "delete", "create", *EDIT)


async def old_question(client, it, question):
    """A pre-editor decision or typed form never authorizes a new write."""
    if question and review_finish(question):
        return False
    if not question or question["kind"] not in ("sheet.roll", "sheet.finish", "sheet.skill",
                                                  "sheet.resources", "sheet.characteristics"):
        return False
    about = audience.About(actor=question["user_id"], channel=question["channel_id"], private=True)
    if await replies.admit(it, audience.ACTOR, about, client.db_path, channel=bool(about.channel)):
        values = question["kind"] in ("sheet.roll", "sheet.characteristics")
        if question["status"] == "open":
            await _editor(it, question["investigator_id"], 0, values=values, fallback=question["kind"][6:])
        elif values:
            lang = replies.language(client.db_path, it)
            await replies.private(it, render("action_gone", lang) + "\n" + render("sheet_moved_characteristics", lang))
        else:
            await _say(it, client.db_path, "action_gone")
    return True


async def _editor(it, iid, index, *, values=False, fallback=""):
    text, view = sheets.draw(it, iid, "edit", index)
    if it.type is discord.InteractionType.modal_submit:
        lang = replies.language(it.client.db_path, it)
        key = form_drafts.retry_key(it) or fallback
        button = "characteristics" if values or key in ("point_buy", "quick_fire") else key
        item = getattr(view, button + "_button", None) if button in ("characteristics", "resources", "skill") else None
        return await form_drafts.give_back(it, form_drafts.incoming(it), header=form_drafts.direction(lang, item),
                                           view=view, screen=text, recovery=True, lang=lang, reopen=False)
    if view:
        key = "old_retry"
        lang = replies.language(it.client.db_path, it)
        text = render(key, lang)
        if values:
            text += "\n" + render("sheet_moved_characteristics", lang)
    await replies.private(it, text, view)


def _new_form(it, hint, lang):
    """No sheet exists yet. Recheck the original destination before offering private creation."""
    import re
    from apps.discord_bot.posts.panels import ctx_for, OwnedView
    from apps.discord_bot.sheet.editor import CreateModal
    from cocbot.campaigns.creation import plan_creation
    from engine.errors import NotFound
    from engine.discord.screen_tags import tag
    match = re.fullmatch(r"create:([0-9]{1,19}):(pulp|coc7e|)", hint)
    if not match:
        return None
    ctx = ctx_for(it.client.db_path, it, lang)

    destination = int(match[1])

    async def open_form(interaction):
        # The command accepts names too. A retry is bound to the ID, even if a name now matches.
        with get_conn(ctx.db_path) as tx:
            try:
                plan = plan_creation(tx, interaction.user.id, interaction.guild_id, interaction.channel_id,
                                     str(destination) if destination else "none", match[2] or None)
            except NotFound:
                plan = None
        if plan is None or (plan.campaign.id if plan.campaign else 0) != destination:
            return await replies.private(interaction, render("create_choose_again", lang))
        camp = plan.campaign
        await interaction.response.send_modal(CreateModal(
            ctx, plan.ruleset, camp.id if camp else None, plan.choices, camp.name if camp else None, plan.asked))

    view = OwnedView(ctx)
    button = discord.ui.Button(label=label("create_private_again", lang, 80))
    button.callback = open_form
    view.add_item(button)
    return tag(view, "create")


def _pressed(interaction, raw: str):
    """The page the pressed tab named, read from its label on the message: only when the label is one tab's, in some
    language, and no other button on the message reads the same. None otherwise (a cut, renamed or repeated label, or
    a button no longer on the message)."""
    rows = getattr(getattr(interaction, "message", None), "components", ()) or ()
    items = [child for row in rows for child in getattr(row, "children", ())]
    expected = stamped(raw)
    pressed = [item for item in items if getattr(item, "custom_id", None) == expected]
    text = getattr(pressed[0], "label", None) if len(pressed) == 1 else None
    if not text or sum(getattr(item, "label", None) == text for item in items) != 1:
        return None
    keys = {key for key, code, _ in TABS for lang in ("en", "zh", "both") if text == label(code, lang, LABEL_MAX)}
    return keys.pop() if len(keys) == 1 else None


def _say(interaction, db_path, code, **params):
    """A private answer in the presser's language; the post stays as it is."""
    with get_conn(db_path) as conn:
        lang = replies.language(conn, interaction)
    return replies.private(interaction, render(code, lang, **params))


async def answer(client, interaction, custom) -> bool:
    """Answer an old sheet page's press through the shared sheet; False: not one of these IDs."""
    if len(custom) != 6 or custom[1] not in OLD or not custom[3].isdecimal() or len(custom[3]) > 18:
        return False
    _, screen, here, number, detail, _ = custom
    raw, iid = ":".join(custom), int(number)
    page = _pressed(interaction, raw)
    if screen == "keeper_sheet":
        if not detail.isdecimal() or len(detail) > 18:
            return False
        campaign = int(detail)
        private = getattr(getattr(getattr(interaction, "message", None), "flags", None), "ephemeral", None) is True
        if (private and page is None and audience.sheet_access(client.db_path, interaction.user.id, iid, campaign)
                == audience.Access(audience.VIEW, campaign)):
            await _say(interaction, client.db_path, "screen_keeper_sheet", id=iid)     # how to reopen it
        else:       # only ever a private page; who may no longer see it is told so (sheet_open.reopen)
            await sheet_open.reopen(interaction, iid, page or "sheet", campaign=campaign)
        return True
    if here != "0" and here != str(getattr(interaction, "channel_id", None)):
        await replies.refuse(interaction, "wrong_channel", client.db_path)
        return True
    if screen == "create":
        if interaction.type is discord.InteractionType.modal_submit:
            from apps.discord_bot.recovery.screen_recovery import return_entries
            lang = replies.presser_language(client.db_path, interaction)
            view = _new_form(interaction, form_drafts.retry_key(interaction), lang)
            await return_entries(interaction, render("screen_create", lang), {"view": view})
        else:
            lang = replies.presser_language(client.db_path, interaction)
            await replies.private(interaction, render("old_screen", lang) + "\n" + render("screen_create", lang))
        return True
    if screen in EDIT:
        await _editor(interaction, iid, EDIT.index(screen))
        return True
    if screen == "delete":
        # Cancel and Delete had the same address and neither carried a saved question.
        await _say(interaction, client.db_path, "screen_delete")
        return True
    if screen == "list":
        # These private menus had no owner or page in their ID. Never edit the source or trust its selected ID.
        message = getattr(interaction, "message", None)
        meta = getattr(message, "interaction_metadata", None) or getattr(message, "interaction", None)
        actor = getattr(getattr(meta, "user", None), "id", interaction.user.id)
        if await replies.admit(interaction, audience.ACTOR, audience.About(actor=actor, private=True)):
            if iid or detail not in ("", "archived"):
                await _say(interaction, client.db_path, "screen_list")
            else:
                state = {"category": "" if detail else "live"}
                await sheet_list.reopen(interaction, *sheets.draw(interaction, key="list", listing=state))
        return True
    with get_conn(client.db_path) as conn:
        row = conn.execute("SELECT owner FROM characters WHERE character_id=?", (iid,)).fetchone()
    if row is None or str(row[0]) != str(interaction.user.id):
        # Only its owner turned this page. Anyone else, and a sheet that is gone, get the same answer.
        await _say(interaction, client.db_path, "action_gone")
    elif page is None:
        await _say(interaction, client.db_path, "screen_view", id=iid)
    else:
        await sheet_open.reopen(interaction, iid, page)
    return True
