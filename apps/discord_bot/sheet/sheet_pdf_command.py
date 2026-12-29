"""`/character pdf` and `/keeper pdf`: the investigator as the official form-fillable sheet, filled in
(cocbot.export.sheet_pdf), sent privately as a file with a few lines on what the sheet could not take."""
from __future__ import annotations

from engine import launch
import io
import logging
import re
from typing import Callable, List, Optional, Sequence, Tuple

import discord

from engine.discord import replies
from apps.discord_bot.posts.panels import service
from cocbot.characters.check_target import STAT_LABELS
from cocbot.characters.models import Investigator
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from cocbot.export import sheet_pdf as sp
from engine.text.i18n import render
from cocbot.db.repo_skill_defs import skill_names
from cocbot.specializations import names_for
from cocbot.rolls.improvement import ticked
from cocbot.campaigns.service import CampaignService
from apps.discord_bot.campaigns.campaign_context import campaign_context_for
from apps.discord_bot.campaigns.campaign_context import campaign_command_context, resolve_keeper_target

log = logging.getLogger(__name__)
NOTE_LIST_MAX = 12          # skills or weapons named in one line before "and N more"

Loader = Callable[[object], Tuple[Investigator, Sequence[str]]]    # conn -> (the values shown, ticked skills)


def _listing(items: List[str], lang: str) -> str:
    shown = " · ".join(items[:NOTE_LIST_MAX])
    if len(items) > NOTE_LIST_MAX:
        shown += " " + render("sp_and_more", lang, n=len(items) - NOTE_LIST_MAX)
    return shown


# In sheet_values order, including the flowing boxes that are fitted separately.
_BOX_KEYS = {
    "investigator_name": "con1d_name", "investigator_occupation": "lp2_blank_occupation",
    "investigator_age": "lp2_blank_age", "investigator_gender": "b1_pronouns",
    "investigator_birthplace": "lp2_blank_birthplace", "investigator_residence": "lp2_blank_residence",
    "investigator_archetype": "pc_btn_archetype", "investigator_talents": "rt_field",
    **{f"characteristic_{key.lower()}": key for key in ("STR", "CON", "DEX", "INT", "SIZ", "POW", "APP", "EDU")},
    "attribute_hit_point_max": "b16i_d_hp_max", "attribute_hit_point_current": "sw_k_kc_f_hp",
    "attribute_magic_points_max": "b16i_d_mp_max", "attribute_magic_points_current": "sw_k_kc_f_mp",
    "attribute_luck_current": "res_luck", "attribute_luck_starting": "con1d_luck_starting",
    "attribute_sanity_starting": "b16i_d_san_start", "attribute_sanity_current": "res_san",
    "attribute_sanity_max": "b16i_d_san_max", "attribute_sanity_insane": "sheet_insanity_threshold",
    "attribute_move": "b16i_d_move", "attribute_build": "b16i_d_build", "attribute_damage_bonus": "b16i_d_damage_bonus",
    "skill_language_own_name": "con1d_own_language", "skill": "table_skill",
    "weapon_name": "b1_w_name", "weapon": "con1d_weapon", "weapon_damage": "b1_w_damage_what",
    "weapon_number_of_attacks": "b1_w_attacks_what", "weapon_range": "b1_w_range_what",
    "weapon_ammo": "b1_w_ammo_what", "weapon_malfunction": "con1d_weapon_malfunction",
    **{field: f"b1_box_{key}" for key, field in sp.BACKSTORY_FIELDS.items()},
    **dict.fromkeys(sp.STORY_FIELDS, "b1_story"),
    **dict.fromkeys(sp.GEAR_FIELDS, "b1_gear"),
    "resources_spending_level": "u1_money_spending", "resources_cash": "b1_cash", "resources_assets": "b1_assets",
    "associates": "b1_fellows_title",
}
_BOX_ORDER = {box: i for i, box in enumerate(_BOX_KEYS)}


def _box(name: str, kind: str) -> str:
    if kind == "pulp" and name in ("investigator_birthplace", "investigator_residence"):    # printed the other way round
        return "investigator_residence" if name == "investigator_birthplace" else "investigator_birthplace"
    if name.startswith("characteristic_"):
        return name.removesuffix("_half").removesuffix("_fifth")
    if name.startswith("skill_") and name not in _BOX_KEYS:
        return "skill"
    if name.startswith("weapon_"):
        column = re.sub(r"^weapon_\d+", "weapon", name)
        return column if column in _BOX_KEYS else "weapon"
    if name.startswith("associates_"):
        return "associates"
    return name


def _field_label(name: str, kind: str, lang: str) -> str:
    key = _BOX_KEYS.get(_box(name, kind), "b1_btn_sheet")
    if key in STAT_LABELS:
        return STAT_LABELS[key][1 if lang == "zh" else 0]
    return render(key, lang)


def not_ready(kind: str, lang: str, folder=None) -> Optional[str]:
    """Why the sheet cannot be made here (a library or the blank missing), for the person running the bot; None: ready."""
    missing = sp.libraries_missing()
    if missing:
        return render("sp_no_library", lang, packages=", ".join(missing))
    path = sp.blank_path(kind, folder)
    if not path.is_file():
        return render("sp_no_blank_" + kind, lang, file=sp.SHEET_FILES[kind], folder=str(path.parent))
    return None


def notes(conn, values: sp.SheetValues, result: Optional[sp.FillResult], lang: str, keeper: bool = False) -> List[str]:
    """What did not fit or could not be drawn: skills past the slots (with their values), weapons past the rows,
    the portrait, text cut short, text the sheet's font cannot draw; the identity boxes left blank for want
    of a value, with where each is set (for a Keeper: that the player sets them)."""
    out: List[str] = []
    if values.armour is not None:
        out.append(render("fx18r_armour", lang, points=values.armour))
    if values.overflow:
        keys = [k for k, _ in values.overflow]
        names = skill_names(conn, lang)
        names.update(names_for(conn, keys, lang))
        items = [f"{names.get(k, k)} {v}" + (" 📈" if k in values.overflow_ticked else "")
                 for k, v in values.overflow]
        for i in range(0, len(items), NOTE_LIST_MAX):
            out.append(render("sp_note_skills", lang, skills=" · ".join(items[i:i + NOTE_LIST_MAX])))
    if values.extra_weapons:
        out.append(render("sp_note_weapons", lang, n=sp.WEAPON_ROWS, weapons=_listing(values.extra_weapons, lang)))
    if values.portrait:
        out.append(render("sp_note_portrait", lang))

    def sheet_order(field: str):
        return _BOX_ORDER.get(_box(field, values.kind), len(_BOX_ORDER)), field

    def box_names(fields: Sequence[str]) -> dict:
        ordered = sorted(fields, key=sheet_order)
        return {c: _listing(list(dict.fromkeys(_field_label(f, values.kind, c) for f in ordered)), c)
                for c in ("en", "zh")}

    boxes = [f for f in result.cut if f not in result.shortened] if result is not None else []
    if boxes:           # boxes of several lines: their whole text stays in the field's value
        out.append(render("sp_note_cut", lang, fields=box_names(boxes)))
    if result is not None and result.shortened:     # one-line values: given here in full
        def full_values(one: str) -> str:
            grouped = {}
            for field in sorted(result.shortened, key=sheet_order):
                grouped.setdefault(_field_label(field, values.kind, one), []).append(result.shortened[field])
            return "; ".join(f"{heading}: {' · '.join(texts)}" for heading, texts in grouped.items())
        out.append(render("pdfx_note_shortened", lang, items={c: full_values(c) for c in ("en", "zh")}))
    if result is not None and result.unencodable:
        out.append(render("sp_note_font", lang, fields=box_names(result.unencodable),
                          file=sp.CJK_FONT_FILE))
    if values.blank:
        def items(one: str) -> str:         # in one language: each route once, with the boxes set there
            where: dict = {}                # route -> the boxes set there, in BLANK_IDENTITY order
            for k in values.blank:
                where.setdefault(sp.BLANK_WHERE[k], []).append(render(f"lp2_blank_{k}", one))
            sep = "、" if one == "zh" else ", "
            return " · ".join(render(f"lp2_where_{route}", one, boxes=sep.join(boxes)) for route, boxes in where.items())
        listed = {c: items(c) for c in ("en", "zh")} if lang == "both" else items(lang)
        out.append(render("lp2_left_blank_keeper" if keeper else "lp2_left_blank", lang, items=listed))
    return out


# the game system of the sheet filled, in the file's name. discord.py passes the name through as given
# (discord/file.py: only a leading "SPOILER_" is taken off); Discord keeps letters, digits, "_", "-" and "." and
# changes the rest (the library's File.uri note), so the parts are joined with those alone.
SYSTEM_IN_NAME = {"standard": "Call-of-Cthulhu-7e", "pulp": "Pulp-Cthulhu"}


def _filename(name: str, kind: str = "standard") -> str:
    """"Teetee_Pulp-Cthulhu.pdf": the name as written (letters of any script kept, case kept; any other run of
    characters becomes one "_"), then the system; no usable name: "investigator"."""
    safe = re.sub(r"[^\w.-]+", "_", name or "").strip("._")[:60]
    return f"{safe or 'investigator'}_{SYSTEM_IN_NAME[kind]}.pdf"


async def send_pdf(interaction: discord.Interaction, db_path: str, lang: str, load: Loader,
                   keeper: bool = False) -> None:
    """Load the values (refusals answer as the sheet commands do), check the blank and the libraries, fill the
    sheet off the event loop, and send it privately."""
    try:
        with get_conn(db_path) as conn:
            shown, ticks = load(conn)
            values = sp.sheet_values(conn, shown, ticks, lang)
    except CharacterError as e:
        await replies.reply_error(interaction, e, db_path)
        return
    problem = not_ready(values.kind, lang)
    if problem is not None:
        await replies.private(interaction, problem)
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    folder = sp.sheets_dir()
    try:
        result = await launch.blocking(sp.fill, sp.blank_path(values.kind, folder), values,
                                         folder / sp.CJK_FONT_FILE)
    except launch.WorkerBusy:
        raise
    except Exception:            # a damaged or different blank: say so, keep the bot running
        log.exception("filling the %s sheet failed", values.kind)
        await replies.private(interaction, render("sp_failed", lang, file=sp.SHEET_FILES[values.kind]))
        return
    with get_conn(db_path) as conn:
        lines = [render("sp_ready", lang, name=shown.name)] + [f"- {n}" for n in notes(conn, values, result, lang, keeper)]
    pdf = discord.File(io.BytesIO(result.data), filename=_filename(shown.name, values.kind))
    text = "\n".join(lines)
    if len(text) > 2000:
        details = discord.File(io.BytesIO(text.encode("utf-8")), filename="notes.txt")
        await interaction.followup.send(lines[0] + "\n" + render("fx18u_notes_file", lang),
                                        ephemeral=True, files=[pdf, details])
    else:
        await interaction.followup.send(text, ephemeral=True, file=pdf)


async def player_pdf(cog, interaction: discord.Interaction, investigator: Optional[str]) -> None:
    """`/character pdf`: the values the player's own `/character view` shows (a campaign's, in its channel)."""
    ctx = cog.ctx(interaction)
    try:
        inv = cog._resolve(interaction, investigator, include_archived=True)
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return

    def load(conn):
        with service(ctx) as svc:
            cctx = campaign_context_for(svc, svc.get(ctx.owner_id, inv.id), ctx.channel_id)
            shown = cctx.investigator if cctx is not None else svc.get(ctx.owner_id, inv.id)
            return shown, list(ticked(svc.conn, inv.id))
    await send_pdf(interaction, cog.db_path, ctx.lang, load)


async def keeper_pdf(db_path: str, interaction: discord.Interaction, investigator: str,
                     campaign: Optional[str]) -> None:
    """`/keeper pdf`: a participant's sheet, for whoever `/keeper sheet` lets see it (CampaignService.entry decides)."""
    ctx = campaign_command_context(db_path, interaction)

    def load(conn):
        camp, iid = resolve_keeper_target(conn, interaction, investigator, campaign)
        shown = CampaignService(conn).entry(interaction.user.id, camp.id, iid).investigator
        return shown, list(ticked(conn, iid))
    await send_pdf(interaction, db_path, ctx.lang, load, keeper=True)
