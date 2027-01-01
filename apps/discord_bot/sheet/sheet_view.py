"""The investigator's sheet as the shared sheet draws it (engine/discord/sheets.py): three pages named by tabs (Sheet,
Backstory, Gear and weapons), the sheet's colour by its status and the portrait beside it. Its owner reads the
investigator as they play it where they look (in a campaign channel, that campaign's values and note); a Keeper or
assistant of the campaign it plays in reads it with what the Keeper Console shows (today's Sanity, the conditions),
read-only. The sheet editor (editor) draws its pages from here too.

Nothing here touches Discord: the engine fits the fields to Discord's sizes and adds the More note when some had to
be left out.
"""
from __future__ import annotations

import dataclasses
from typing import Dict, List, Optional, Tuple

from cocbot.campaigns.carried import sheet_line
from cocbot.campaigns.creation import creation_rules, hp_in_force, join_warning, low_hp_in_force
from cocbot.campaigns.sanity_day import day_line
from cocbot.campaigns.sanity_used import tally_line
from cocbot.campaigns.service import CampaignService
from cocbot.characters import sheet_values
from cocbot.sheet import sections
from cocbot.characters.models import STATUS_DRAFT, Investigator
from cocbot.characters.service import InvestigatorService
from cocbot.db.repo_skill_defs import skill_display_names, skill_names
from cocbot.export.sheet_import import sheet_field
from cocbot.pulp.condition_text import mark_sheet
from cocbot.pulp.states import keys_of
from cocbot.rolls.improvement import ticked
from cocbot.skill_names import skill_name
from cocbot import combat_ammo, specializations as specs
from cocbot.specializations import OWN_LANGUAGE, names_for
from cocbot.ui import sheet_rest_text as txt
from cocbot.ui.creation_text import creation_notes_text, occupation_title
from cocbot.ui.experience_text import sheet_fields
from cocbot.ui.keeper_text import campaign_sheet_note, sheet_conditions, skill_cap_msg
from cocbot.ui.sheet_text import build_sheet_text, selection_summary, status_badge
from engine.table import contracts
from engine.text.i18n import Msg, decode_msgs, default_lang, label, localize, localized_names, render

# (page key, label key, emoji), in tab order. The keys are stored in posted controls: never rename them.
TABS = (("sheet", "b1_btn_sheet", "📄"), ("backstory", "b1_btn_backstory", "📖"), ("story", "b1_btn_story", "🎒"))
PAGES = tuple(key for key, _, _ in TABS)
LABEL_MAX = 20
EMPTY = "—"
Field = Tuple[str, str]


CONTINUATION = "backstory_more"


def _long(rest):
    # At most ten 500-character fields and a 1,500-character story. Leave space for
    # bilingual headings, the title, key connection, summary and footer on each card.
    return sum(len(rest.backstory.get(k) or "") for k in sheet_values.BACKSTORY_KEYS) + len(rest.my_story or "") > 4000


def tabs(lang: str, more=False) -> Tuple[contracts.Tab, ...]:
    entries = TABS + ((CONTINUATION, "story_continue", "📖"),) if more else TABS
    return tuple(contracts.Tab(key, label(code, lang, LABEL_MAX), emoji) for key, code, emoji in entries)


def _more(lang: str, key: str) -> Tuple[str, str]:
    return label("b1_more_title", lang, 256), render(key, lang)


# --- the parts of the first page ------------------------------------------------------------------------------

def with_own_language(inv: Investigator) -> Investigator:
    """The investigator as its sheet lists it: an own language named but given no value is shown at its EDU base."""
    edu = inv.characteristics.get("EDU")
    if not inv.own_language or OWN_LANGUAGE in inv.skills or edu is None:
        return inv
    return dataclasses.replace(inv, skills={**inv.skills, OWN_LANGUAGE: int(edu)})


def mark_ticks(conn, investigator_id: int, names: Dict[str, str], lang: str) -> Optional[Field]:
    """The investigator's ticked skills marked 📈 in ``names`` (the skills list), and the "Improvement ticks"
    field naming every ticked skill with its value now (a skill at its base is not in the list); None: no ticks. The
    player's sheet and the Keeper's draw it the same way."""
    ticks = ticked(conn, investigator_id)
    if not ticks:
        return None
    for key in ticks:
        if key in names:
            names[key] = f"{names[key]} 📈"
    listed = ", ".join(f"{skill_name(conn, k, lang)} {v}" for k, v in ticks.items())
    return label("b3_sheet_ticks_title", lang, 256), render("b3_sheet_ticks", lang, n=len(ticks), list=listed)


def low_hp_line(conn, inv: Investigator, lang: str) -> Optional[str]:
    """For a Pulp draft made for a Pulp campaign, the hit points that campaign's rule gives it at
    Finish (said when the rule is low-pulp hit points, or when it overrides the draft's own low-pulp switch); None
    otherwise."""
    forced = low_hp_in_force(conn, inv)
    if forced is None or (not forced and not inv.low_pulp_hp):
        return None
    hp = hp_in_force(conn, inv).derived().hp_max
    return render("cs_k_made_for_low_hp" if forced else "cs_k_made_for_full_hp", lang, hp="—" if hp is None else hp)


def made_for_field(conn, inv: Investigator, lang: str) -> Optional[Field]:
    """The campaign the investigator was made for (a draft: with the cap in force); None: no campaign."""
    cr = creation_rules(conn, inv)
    if cr.campaign is None:
        return None
    if inv.status == STATUS_DRAFT:
        value = render("ha_sheet_value_draft", lang, campaign=cr.campaign.name, cap=skill_cap_msg(cr.cap or 0))
        hp = low_hp_line(conn, inv, lang)            # why the sheet shows these hit points
        if hp:
            value += " · " + hp
    else:
        value = render("ha_sheet_value", lang, campaign=cr.campaign.name)
    return label("ha_sheet_title", lang, 256), value


def creation_notes_field(conn, inv: Investigator, lang: str, *, full=False, campaign_id=None) -> Optional[Field]:
    """The "Keeper notes (from creation)" field in the viewer's language, or None when there are none."""
    notes = [Msg("tr3_pdf_belief", state=Msg("fx17c3_believer" if inv.believer else "fx17c3_nonbeliever"))
             if getattr(note, "code", None) == "fx17y_assumed" else note
             for note in decode_msgs(inv.creation_notes)
             if campaign_id is None or getattr(note, "code", None) != "arr_keeper_note"
             or note.params.get("campaign") == campaign_id]
    # Read specializations from the current sheet.
    live = [Msg("fx13p_own_dup", name=specs.display_names(conn, fam, label), own=inv.own_language)
            for key, fam, label, *_ in specs.carried(conn, specs.own_language_twins(conn, inv, list(inv.skills)))]
    if not notes and not live:
        return None
    title, text = creation_notes_text([*live, *notes], lang, localized_names(conn), full=full)
    return (label("fx13p_notes_title", lang, 256) if live else title), text


def skill_labels(conn, keys, lang: str) -> Dict[str, str]:
    """Every skill's name in ``lang``, with the families of these specializations."""
    names = skill_names(conn, lang)
    names.update(names_for(conn, list(keys), lang))
    return names


def weapon_texts(conn, inv: Investigator, rest: sheet_values.SheetRest, lang: str) -> List[str]:
    keys = [w.skill_key for w in rest.weapons]
    return txt.weapon_lines(rest, skill_labels(conn, keys, lang), sheet_values.skill_values(conn, inv, keys), lang)


def _first(inv: Investigator, names: Dict[str, str], active_here: bool, lang: str, occupation) -> Tuple[
        str, List[str], List[List[str]], str]:
    text = build_sheet_text(inv, names, active_here, lang, occupation)
    return text.title, [text.description], [[name, value or EMPTY] for name, value, _ in text.fields], text.footer


def _page(conn, inv: Investigator, title, lines, fields, footer, lang, *, tone, more) -> contracts.Page:
    if inv.status == STATUS_DRAFT and inv.creation_campaign_id:
        if warning := join_warning(inv, creation_rules(conn, inv).campaign):
            lines = [localize(warning, lang) + "\n" + lines[0], *lines[1:]]
    rest = sheet_values.load(conn, inv.id)
    headings = tabs(lang, _long(rest))
    return contracts.Page(title, tuple((name, value or EMPTY) for name, value in fields), tuple(lines), footer,
                          tuple(t.key for t in headings), tabs=headings, tone=tone, image=rest.portrait_url or "", more=_more(lang, more))


def _with_main_parts(conn, inv: Investigator, fields: List, lang: str) -> List:
    """The first page's last fields: the experience package and its note, money, the first weapons and the fellow
    investigators."""
    rest = sheet_values.load(conn, inv.id)
    return [*fields, *sheet_fields(conn, inv, lang),
            *txt.main_fields(inv, rest, sheet_values.credit_rating(conn, inv), weapon_texts(conn, inv, rest, lang),
                             sheet_values.fellows(conn, inv.id), lang)]


# --- the pages ------------------------------------------------------------------------------------------------

def active_here(svc, owner, guild, playing):
    return playing.investigator if playing else svc.active(owner, guild)


def owner_sheet(conn, inv: Investigator, guild_id, channel_id, lang: str, *, notice: Optional[str] = None
                ) -> contracts.Page:
    """The owner's first page; in a campaign channel the investigator plays in, its values and a note naming the
    campaign. ``notice``: a line above the sheet's own (the editor's)."""
    svc = InvestigatorService(conn)
    playing = CampaignService(conn).context(inv.owner_user_id, channel_id)
    cctx = playing if playing and playing.investigator.id == inv.id else None
    shown = with_own_language(cctx.investigator if cctx is not None else inv)
    shown = hp_in_force(conn, shown)                    # one reading with the PDF and Finish
    names = skill_display_names(conn, shown.skills.keys())
    # Show each specialization's family in the viewer's language.
    names.update(names_for(conn, list(shown.skills), lang, investigator=shown))
    ticks = mark_ticks(conn, inv.id, names, lang)       # ticked skills marked in the list
    active = active_here(svc, inv.owner_user_id, guild_id, playing)
    # Include the occupation used to check the rules.
    title, lines, fields, footer = _first(shown, names, bool(active and active.id == inv.id), lang,
                                          occupation_title(conn, shown, lang))
    if notice:
        lines = [notice + "\n" + lines[0]]
    fields += [list(f) for f in (ticks, creation_notes_field(conn, shown, lang, full=True),
                                 made_for_field(conn, inv, lang)) if f is not None]    # made for: in any channel
    if inv.imported_sheet:                                  # a draft made from an imported sheet
        imported = sheet_field(conn, inv, lang)
        if imported is not None:
            fields.append(list(imported))
    if cctx is not None:
        conditions = CampaignService(conn).conditions(cctx.campaign.id, inv.id)
        name, text = campaign_sheet_note(cctx.campaign.name, conditions, lang)
        # Show today's Sanity loss to the player too.
        fields.append([name, f"{text}\n{day_line(conn, cctx.campaign.id, inv.id, lang)}"])
        mark_sheet(fields, keys_of(conditions), lang)       # states beside HP
    else:                                                   # marks carried, read only
        carried = sheet_line(conn, inv.id, lang)
        if carried is not None:
            fields.append(list(carried))
    return _page(conn, shown, title, lines, _with_main_parts(conn, shown, fields, lang), footer, lang,
                 tone=shown.status, more="b1_more_pages")


def keeper_sheet(conn, actor_id: object, campaign_id: int, investigator_id: int, lang: str) -> contracts.Page:
    """The participant's first page for a Keeper or assistant of the campaign (an active participant only): what the
    player's own sheet shows (the campaign's values; the note that tells the player how to change them is left out),
    with today's Sanity and the conditions. Refusals raise as CampaignService.entry's do."""
    entry = CampaignService(conn).entry(actor_id, campaign_id, investigator_id)
    shown = with_own_language(entry.investigator)
    names = skill_display_names(conn, shown.skills.keys())
    names.update(names_for(conn, list(shown.skills), lang, investigator=shown))
    ticks = mark_ticks(conn, shown.id, names, lang)          # as the player's own sheet shows them
    # Show the same occupation title as on the player's sheet.
    title, lines, fields, footer = _first(shown, names, False, lang, occupation_title(conn, shown, lang))
    used = tally_line(conn, campaign_id, investigator_id, lang)  # progress towards getting used to each horror
    today = [label("s2_field_today", lang, 256),                 # Sanity lost today
             day_line(conn, campaign_id, investigator_id, lang) + (f"\n{used}" if used else "")]
    if entry.conditions:
        lines = [lines[0] + "\n" + sheet_conditions(entry.conditions, lang)]
    mark_sheet(fields, keys_of(entry.conditions), lang)         # states beside HP
    notes = creation_notes_field(conn, shown, lang, full=True, campaign_id=campaign_id)
    fields = [today, *fields, *(list(f) for f in (ticks, notes, made_for_field(conn, shown, lang)) if f)]
    return _page(conn, shown, title, lines, _with_main_parts(conn, shown, fields, lang), footer, lang,
                 tone=shown.status, more="b1_more_pages")


def story_page(conn, inv: Investigator, page: str, lang: str) -> contracts.Page:
    """A Backstory page or the Gear and weapons page."""
    rest = sheet_values.load(conn, inv.id)
    if page in ("backstory", CONTINUATION):
        title, desc, fields, footer = txt.backstory_page(inv, rest, lang)
        if _long(rest):
            if page == CONTINUATION:
                fields = fields[6:]
                title = label("story_continue_title", lang, 256, name=inv.name)
            else:
                fields = fields[:6] + [(label("b1_btn_my_story", lang, 100), render("story_read_more", lang))]
    else:
        title, desc, fields, footer = txt.story_page(inv, rest, weapon_texts(conn, inv, rest, lang), lang)
    # These two pages keep the colour of a finished sheet whatever its status.
    return _page(conn, inv, title, [desc], fields, footer, lang, tone="ready", more="b1_cut")


# --- the contract -----------------------------------------------------------------------------------------------

def sheet_view(tx, character, page, viewer, place) -> contracts.Page:
    """The page a viewer may see (engine/table/contracts.py::Viewing): the owner's, or a Keeper's read-only one."""
    lang = viewer.lang or default_lang()
    page = page if page in (*PAGES, CONTINUATION) else "sheet"
    if getattr(viewer, "access", contracts.EDIT) == contracts.VIEW:
        if page == "sheet":
            return keeper_sheet(tx, viewer.user, viewer.campaign, character, lang)
        inv = CampaignService(tx).entry(viewer.user, viewer.campaign, character).investigator
    else:
        inv = InvestigatorService(tx).get(viewer.user, character)
        if page == "sheet":
            return owner_sheet(tx, inv, getattr(viewer, "guild", None), getattr(viewer, "channel", None), lang)
    shown = story_page(tx, inv, page, lang)
    if page != "story" or place != "private" or inv.is_archived:
        return shown
    rest = sheet_values.load(tx, inv.id)
    names = skill_labels(tx, [w.skill_key for w in rest.weapons], lang)
    rows = tuple(contracts.Row(w.id, w.name, line, brief=names.get(w.skill_key, w.skill_key),
                               greyed=("reload",) if combat_ammo.reload_blocked(tx, w) else ())
                 for w, line in zip(rest.weapons, weapon_texts(tx, inv, rest, lang), strict=True))
    return dataclasses.replace(shown, sections=sections.sections(tx, inv, viewer, lang, rows))


def sheet_entries(tx, viewer):
    """This channel's active investigator, the other selections and this player's live and archived sheets."""
    owner, guild, lang = viewer.user, viewer.guild, viewer.lang
    svc = InvestigatorService(tx)
    playing = CampaignService(tx).context(owner, viewer.channel)
    active = active_here(svc, owner, guild, playing)
    sel = svc.selections(owner, guild)
    summary = selection_summary(sel.get("server"), sel.get("default"), in_guild=guild is not None,
                                lang=lang, campaign_lang=lang if playing else None)
    if playing:
        here = render("sheet_check_campaign", lang, name=active.name, campaign=playing.campaign.name)
        summary = "\n".join(filter(None, (here, summary)))
    entries = []
    investigators = svc.list(owner, include_archived=True)
    live_sheets = [i for i in investigators if not i.is_archived]
    if not playing and live_sheets and all(i.status == STATUS_DRAFT for i in live_sheets):
        summary = render("draft_many" if len(live_sheets) > 1 else "draft_only", lang)
    actions = (("view", render("sheets_view", lang)), ("edit", render("sheets_edit", lang)),
               ("delete", render("sheets_delete", lang)))
    from cocbot.sheet.editor import unavailable
    for inv in investigators:
        line = [render("list_number", lang, id=inv.id), status_badge(inv, lang)]
        if inv.occupation_id or inv.occupation:
            line.append(occupation_title(tx, inv, lang) if inv.occupation_id else inv.occupation)
        archived = inv.is_archived
        hint = render("screen_restore", lang, id=inv.id) if archived else render("delete_live", lang)
        reason = unavailable(tx, inv)
        if reason:
            hint = localize(reason, lang)
        card = contracts.Card((hint,), actions, greyed=("edit",) if archived else ("delete",),
                              danger=("delete",) if archived else ())
        entries.append(contracts.SheetEntry(str(inv.id), inv.name, " · ".join(line),
                                            "archived" if archived else "live",
                                            mark="⭐" if active and inv.id == active.id else "", card=card,
                                            toggle="restore" if archived else "archive",
                                            toggle_disabled=bool(reason), revision=inv.rev, token="editor_revision"))
    live = sum(e.category == "live" for e in entries)
    categories = (("live", render("list_live", lang, n=live)),
                  ("archived", render("list_archived", lang, n=len(entries) - live)))
    return contracts.Picks(tuple(entries), categories, render("sheets_list", lang),
                           summary + "\n" + render("list_note", lang))


def restore_screen(tx, key, hint, viewer, place):
    """A page's control after a restart opens the page it names; the sheet's other screens are the game's own."""
    if key == "list":
        return contracts.Screen(key, {})
    if key in ("page", "rows", "edit", "form") and hint.isdecimal() and int(hint) < len(PAGES) + 1:
        return contracts.Screen(key, {"index": int(hint)})
    return None
