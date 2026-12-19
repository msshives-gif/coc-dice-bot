"""Lane CB: weapon damage, armour, range and automatic fire at the table (cocbot.combat; docs/ROLLS.md "Combat").

* A successful Fighting, Firearms or Throw check by an investigator with a sheet weapon for that skill carries
  "Roll damage: <weapon>" (one per weapon, up to five; more: one "Roll damage..." chooser) for the roller, as long as
  the roll's other buttons live. A Brawl success with no weapon offers unarmed damage (1D3 + damage bonus).
* The damage post: every die, the damage bonus where it applies, the total; in a campaign channel "Armour" (a Keeper
  types the armour points, the post is drawn again with what gets through) and "Apply to..." (a Keeper picks a
  participant: each hit, less the armour typed and the participant's own, goes through the campaign's hit-point writer
  as a hit of its own, with the wound states and their buttons).
* /check bullets: automatic fire (auto_fire): each volley a recorded roll, one summary with the damage of every
  bullet that hit, the Armour and Apply buttons acting on each bullet, and the weapon's ammo taken off.

Presentation and the Discord flow only: the rules are in cocbot.combat.
"""
from __future__ import annotations

import logging
from typing import List, Optional, Sequence, Tuple

import discord

from cocbot import combat as C
from cocbot.characters.service import CharacterError, InvalidState, NotFound
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label, localize, render
from cocbot.mechanics.checks import SuccessLevel

log = logging.getLogger(__name__)

BUTTONS_MAX = 5                 # weapons shown as buttons on a roll; more: one chooser
DAMAGE_WINDOW = 30 * 60         # the Armour and Apply buttons, as long as a roll's own buttons
UNARMED_KEY = "unarmed"
RANGES_SHOWN = 6                # base ranges named on a ranged check's post; more are counted
EXTREME_LEVELS = (SuccessLevel.EXTREME, SuccessLevel.CRITICAL)


def _lang(db_path: str, interaction) -> str:
    from cocbot.preferences import get_language
    with get_conn(db_path) as conn:
        return get_language(conn, interaction.user.id, getattr(interaction, "locale", None))


async def _say(interaction, text: str) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(text[:2000], ephemeral=True)
    else:
        await interaction.response.send_message(text[:2000], ephemeral=True)


def per_lang(lang: str, build) -> List[str]:
    """The lines build(l) makes, in one language, or for "both" each English line followed by its Chinese one when
    they differ (each fragment is rendered in one language, so no line carries both twice)."""
    if lang != "both":
        return build(lang)
    out: List[str] = []
    for en, zh in zip(build("en"), build("zh")):
        out.append(en)
        if zh != en:
            out.append(zh)
    return out


def _err(e: Exception, lang: str) -> str:
    payload = e.args[0] if e.args else str(e)
    return f"⚠️ {localize(payload, lang)}"


# --- what a roll offers -----------------------------------------------------------------------------------------

def _weapons_for(conn, roll) -> list:
    from cocbot.characters.sheet_rest import load_weapons
    return [w for w in load_weapons(conn, roll.investigator_id) if w.skill_key == roll.subject_key]


def _combat_roll(conn, roll, opposed: bool = False) -> Optional[str]:
    """The roll's combat family when it is an investigator's own combat check that damage can follow, else None.
    opposed (fix Z): the winning side of an opposed roll, whose comparison offers its damage."""
    if roll.subject_kind != "skill" or roll.investigator_id is None or roll.replaced_by is not None \
            or (roll.opposed_of is not None) != opposed:
        return None
    return C.family(conn, roll.subject_key)


def damage_choices(conn, roll, opposed: bool = False) -> List[Tuple[str, str]]:
    """(key, weapon name) for each weapon a successful combat check can roll damage for ([] when none):
    the sheet's weapons for the roll's skill; unarmed for a Brawl success with none."""
    if not roll.met or _combat_roll(conn, roll, opposed) is None:
        return []
    weapons = _weapons_for(conn, roll)
    if weapons:
        return [(f"w{w.id}", w.name) for w in weapons]
    if roll.subject_key == "brawl":
        return [(UNARMED_KEY, "")]
    return []


def _weapon_label(name: str, lang: str) -> str:
    return name or render("cb_unarmed", lang)


def range_line(conn, roll, lang: str) -> Optional[str]:
    lines = per_lang(lang, lambda l: [_range_line(conn, roll, l)])
    return "\n".join(x for x in lines if x) or None


def _range_line(conn, roll, lang: str) -> Optional[str]:
    """The range a ranged check was asked at, and the weapon's base range from the sheet (one weapon for the skill),
    or each weapon's (more than one)."""
    band = C.range_of(conn, roll.id) if roll.subject_kind == "skill" else None
    if band is None:
        return None
    weapons = [w for w in _weapons_for(conn, roll) if w.range] if roll.investigator_id else []
    if len(weapons) == 1:
        where = render("cb_base_range_one", lang, weapon=weapons[0].name, range=weapons[0].range)
    elif weapons:
        shown = " · ".join(f"{w.name} {w.range}" for w in weapons[:RANGES_SHOWN])
        if len(weapons) > RANGES_SHOWN:
            shown += " " + render("cb_more", lang, n=len(weapons) - RANGES_SHOWN)
        where = render("cb_base_range_many", lang, list=shown)
    else:
        where = render("cb_base_range_none", lang)
    return render("cb_range_line", lang, band=render(f"cb_band_{band}", lang), where=where)


def result_lines(conn, roll, lang: str) -> List[str]:
    """Lines on the roll's post: its range, and a success with no weapon to roll damage for."""
    out: List[str] = []
    line = range_line(conn, roll, lang)
    if line:
        out.append(line)
    choices = damage_choices(conn, roll)
    if roll.met and _combat_roll(conn, roll) is not None and not choices:
        out.append(render("cb_no_weapon", lang, name=roll.investigator_name or "?", skill=roll.subject_label))
    elif choices == [(UNARMED_KEY, "")]:
        out.append(render("cb_unarmed_offered", lang, name=roll.investigator_name or "?"))
    return out


def add_damage_buttons(view, db_path: str, roll, lang: str, choices: Sequence[Tuple[str, str]]) -> None:
    """The roll's damage buttons on its LuckButtonView (roll_views): one per weapon, or one chooser past five."""
    if not choices:
        return
    if len(choices) <= BUTTONS_MAX:
        for key, name in choices:
            b = discord.ui.Button(label=label("cb_btn_damage", lang, 80, weapon=_weapon_label(name, lang)[:60]),
                                  emoji="💥", style=discord.ButtonStyle.danger)
            b.callback = _press(view, key)  # type: ignore[assignment]
            view.add_item(b)
            view.damage_buttons.append(b)
        return
    b = discord.ui.Button(label=label("cb_btn_damage_pick", lang, 80), emoji="💥", style=discord.ButtonStyle.danger)

    async def pick(interaction: discord.Interaction) -> None:
        plang = _lang(db_path, interaction)
        with get_conn(db_path) as conn:
            from cocbot.rolls.service import RollService
            r = RollService(conn)._get(view.roll_id)
            current = damage_choices(conn, r, getattr(view, "opposed", False)) if r is not None else []
        if r is None or str(interaction.user.id) != str(r.user_id):
            await _say(interaction, f"⚠️ {render('cb_not_roller', plang)}")
            return
        await interaction.response.send_message(render("cb_pick_weapon", plang), ephemeral=True,
                                                view=WeaponPickView(view, current, plang))
    b.callback = pick  # type: ignore[assignment]
    view.add_item(b)
    view.damage_buttons.append(b)


def _press(parent, key: str):
    async def cb(interaction: discord.Interaction) -> None:
        await press_damage(parent, interaction, key)
    return cb


class WeaponPickView(discord.ui.View):
    """More weapons than buttons: the roller picks one (private)."""

    def __init__(self, parent, choices: Sequence[Tuple[str, str]], lang: str):
        super().__init__(timeout=DAMAGE_WINDOW)
        self.parent = parent
        opts = [discord.SelectOption(label=_weapon_label(name, lang)[:100], value=key) for key, name in choices[:25]]
        self.select = discord.ui.Select(placeholder=label("cb_pick_weapon", lang, 150), options=opts, row=0)
        self.select.callback = self._picked  # type: ignore[assignment]
        self.add_item(self.select)

    async def _picked(self, interaction: discord.Interaction) -> None:
        values = getattr(self.select, "values", None) or []
        if values:
            await press_damage(self.parent, interaction, values[0], from_chooser=True)


# --- rolling damage -----------------------------------------------------------------------------------------------

def _investigator(conn, investigator_id: int):
    from cocbot.db import repo_investigators
    return repo_investigators.get(conn, investigator_id)


def roll_damage(conn, user_id: object, roll_id: int, key: str, opposed: bool = False) -> Tuple[C.Damage, bool]:
    """The damage of a successful combat check with one weapon, rolled once per roll and weapon (key
    "dmg:<roll>:<weapon>"); (the row, whether it was rolled now). Only the roller; the weapon must still be on the
    sheet for that skill."""
    from cocbot.rolls.service import RollService
    roll = RollService(conn)._get(int(roll_id))
    if roll is None or str(roll.user_id) != str(user_id):
        raise NotFound(Msg("cb_not_roller"))
    rkey = f"dmg:{roll.id}:{key}"
    done = C.damage_by_key(conn, rkey)
    if done is not None:
        return done, False
    choices = dict(damage_choices(conn, roll, opposed))
    if key not in choices:
        raise InvalidState(Msg("cb_weapon_gone"))
    fam = C.family(conn, roll.subject_key)
    if key == UNARMED_KEY:
        name, formula, setting = "", C.UNARMED, 0
    else:
        w = next(w for w in _weapons_for(conn, roll) if f"w{w.id}" == key)
        name, formula, setting = w.name, w.damage or "", w.impales
    band = C.range_of(conn, roll.id)
    extreme = roll.met and roll.effective_level in EXTREME_LEVELS
    detail = {"formula": formula, "family": fam, "band": band, "extreme": extreme, "skill": roll.subject_label,
              "hero": roll.investigator_name or "", "notes": []}
    if extreme and band == "very_long" and roll.natural != 1:
        extreme = False
        detail["notes"].append("very_long")
    imp = C.impales(fam, roll.subject_key, name, setting)
    detail["impales"] = imp
    alts = C.parse_formula(formula)
    if alts is None:
        detail["unreadable"] = True
        detail["hits"] = []
    else:
        terms, idx = C.band_formula(alts, band)
        if len(alts) > 1:
            detail["notes"].append(f"alt:{idx}")
        inv = _investigator(conn, roll.investigator_id)
        bonus, share = C.bonus_for(fam, inv.derived().damage_bonus if inv is not None else None)
        detail["share"] = share
        if share == "none" and any(t.kind in ("db", "hdb") for t in terms):
            detail["notes"].append("firearm_db")
        kind = (C.IMPALE if imp else C.MAXIMUM) if extreme else C.NORMAL
        detail["used"] = C.formula_text(terms)
        detail["hits"] = [C.roll_hit(terms, bonus, kind)]
    return C.store_damage(conn, rkey, roll.id, user_id, roll.campaign_id, roll.investigator_id, name, detail)


# --- the text of a damage post ------------------------------------------------------------------------------------

def _part_text(p: dict, lang: str) -> str:
    if p["how"] == "num":
        body = str(abs(p["v"]))
    elif p["how"] == "max":
        body = render("cb_part_max", lang, expr=p["expr"], v=abs(p["v"]))
    elif p["how"] == "min":
        body = render("cb_part_least", lang, expr=p["expr"], v=abs(p["v"]))
    else:
        body = f"{p['expr']} [{', '.join(map(str, p['dice']))}]"
    return f"{render('cb_db', lang)} {body}" if p["k"] == "db" else body


def hit_text(hit: dict, lang: str) -> str:
    out = ""
    for i, p in enumerate(hit["parts"]):
        t = _part_text(p, lang)
        if i == 0:
            out = ("-" if p["neg"] else "") + t
        else:
            out += (" - " if p["neg"] else " + ") + t
    return render("cb_hit_sum", lang, parts=out, total=hit["total"])


def _armour_tail(total: int, armour: Optional[int], lang: str, own: bool = False) -> str:
    """What gets through the typed armour; own: said to be before the target's own armour (a campaign's post, whose
    Apply takes a participant's sheet armour off too)."""
    if armour is None:
        return ""
    return " " + render("cb_through_own" if own else "cb_through", lang, armour=armour, left=C.through(total, armour))


def damage_text(d: C.Damage, lang: str) -> str:
    """The damage post (one weapon's hit, or automatic fire's summary)."""
    return "\n".join(per_lang(lang, lambda l: (_auto_lines if d.detail.get("auto") else _damage_lines)(d, l)))


def _damage_lines(d: C.Damage, lang: str) -> List[str]:
    det = d.detail
    weapon = _weapon_label(d.weapon_name, lang)
    lines = [render("cb_damage_head", lang, hero=det.get("hero") or "?", weapon=weapon,
                    formula=det.get("formula") or "—")]
    if det.get("unreadable"):
        lines.append(render("cb_unreadable", lang, formula=det.get("formula") or "—"))
        return lines
    hit = d.hits[0]
    if hit["kind"] == C.IMPALE:
        lines.append(render("cb_extreme_impale", lang))
    elif hit["kind"] == C.MAXIMUM:
        lines.append(render("cb_extreme_blunt", lang))
    lines.append(hit_text(hit, lang) + _armour_tail(hit["total"], d.armour, lang, own=d.campaign_id is not None))
    lines += _notes(det, lang)
    if d.applied_to is not None:
        lines.append(render("cb_applied_mark", lang))
    return lines


def _notes(det: dict, lang: str) -> List[str]:
    out = []
    share = det.get("share")
    if share:
        out.append(render(f"cb_share_{share}", lang))
    if det.get("hits") and det["hits"][0].get("db_unknown"):
        out.append(render("cb_db_unknown", lang))
    for n in det.get("notes") or ():
        if n == "very_long":
            out.append(render("cb_note_very_long", lang))
        elif n == "firearm_db":
            out.append(render("cb_note_firearm_db", lang))
        elif n.startswith("alt:"):
            out.append(render("cb_note_alt", lang, formula=det.get("formula") or "", used=det.get("used") or "",
                              band=render(f"cb_band_{det.get('band') or 'normal'}", lang)))
    if det.get("hits") and det["hits"][0].get("kind") in (C.MAXIMUM, C.IMPALE):     # not on an ordinary hit
        out.append(render("cb_note_fight_back", lang))
    return out


# --- automatic fire ------------------------------------------------------------------------------------------------

def _volley_line(v: dict, lang: str) -> str:
    dice_ = render("cb_volley_penalty", lang, n=-v["bp"]) if v["bp"] < 0 else \
        render("cb_volley_bonus", lang, n=v["bp"]) if v["bp"] > 0 else ""
    head = render("cb_volley_head", lang, n=v["n"], bullets=v["bullets"], dice=dice_,
                  diff=render(f"diff_{v['difficulty']}", lang) if v.get("difficulty") else render("cb_diff_past", lang))
    if v.get("not_rolled"):
        return head + " " + render("cb_volley_cannot", lang)
    cands = v.get("candidates") or []
    shown = f"[{', '.join(f'{c:02d}' for c in cands)}] " if len(cands) > 1 else ""
    roll = render("cb_volley_roll", lang, id=v["roll_id"], shown=shown, natural=f"{v['natural']:02d}",
                  level=render(f"lvl_{v['level']}", lang))
    if v.get("malfunction"):
        return f"{head} {roll} {render('cb_volley_malf', lang)}"
    if not v["hits"]:
        return f"{head} {roll} {render('cb_volley_miss', lang)}"
    what = render("cb_volley_hits_imp", lang, hits=v["hits"], imp=v["impales"]) if v["impales"] else \
        render("cb_volley_hits", lang, hits=v["hits"])
    return f"{head} {roll} {what}"


def _auto_lines(d: C.Damage, lang: str) -> List[str]:
    det = d.detail
    skill = (det.get("skill_names") or {}).get(lang) or det.get("skill") or ""
    lines = [render("cb_auto_head", lang, hero=det.get("hero") or "?", weapon=_weapon_label(d.weapon_name, lang) if
                    d.weapon_name else render("cb_no_weapon_name", lang), bullets=det["bullets"],
                    skill=skill, value=det.get("value") or 0, size=det.get("size") or 0)]
    band = det.get("band")
    if band:                    # as an ordinary ranged check's post: the band and the weapon's base range
        where = render("cb_base_range_one", lang, weapon=d.weapon_name, range=det["base_range"]) \
            if d.weapon_name and det.get("base_range") else render("cb_base_range_none", lang)
        lines.append(render("cb_range_line", lang, band=render(f"cb_band_{band}", lang), where=where))
    lines += [_volley_line(v, lang) for v in det["volleys"]]
    if det.get("stopped"):
        lines.append(render("cb_auto_stopped", lang, left=det["stopped"]))
    hits = d.hits
    n_hit = det.get("hit_count", len(hits))
    if not n_hit:
        lines.append(render("cb_auto_no_hits", lang))
    elif det.get("unreadable") or not hits:
        lines.append(render("cb_auto_by_hand", lang, n=n_hit, formula=det.get("formula") or "—"))
    else:
        lines.append(render("cb_auto_damage_head", lang, n=len(hits), formula=det.get("used") or ""))
        for i, h in enumerate(hits, 1):
            tag = render("cb_bullet_impale", lang) if h["kind"] == C.IMPALE else ""
            lines.append(render("cb_bullet", lang, n=i, tag=tag, sum=hit_text(h, lang))
                         + _armour_tail(h["total"], d.armour, lang))
        total = sum(h["total"] for h in hits)
        if d.armour is None:
            lines.append(render("cb_auto_total", lang, total=total))
        else:
            lines.append(render("cb_auto_total_armour_own" if d.campaign_id is not None else "cb_auto_total_armour",
                                lang, total=total, armour=d.armour,
                                left=sum(C.through(h["total"], d.armour) for h in hits)))
    ammo = det.get("ammo")
    if ammo == "hand":
        lines.append(render("cb_ammo_hand", lang, used=det.get("fired", 0)))
    elif ammo is not None:
        lines.append(render("cb_ammo_left", lang, before=ammo[0], after=ammo[1]))
    lines.append(render("cb_auto_no_luck", lang))
    if d.applied_to is not None:
        lines.append(render("cb_applied_mark", lang))
    return lines


def auto_fire_roll(conn, user_id: object, guild_id, channel_id, args, lang: str, request_id: object):
    """The volleys of /check bullets as recorded rolls, the damage of every bullet that hit and the ammo taken off, in
    one transaction keyed to the request (a replay returns what it stored). Returns (Damage, plan, new)."""
    from apps.discord_bot.main import specialization_title
    from cocbot.campaigns.checks import plan_check
    from cocbot.characters.sheet_rest import load_weapons
    from cocbot.pulp.roll_talents import RollTalentService
    key = f"auto:{request_id}"
    done = C.damage_by_key(conn, key) if request_id is not None else None
    plan = plan_check(conn, user_id, guild_id, channel_id, args.target_or_skill, hidden=args.hidden)
    plan = specialization_title(conn, plan, lang)
    if done is not None:
        return done, plan, False
    target = plan.target
    inv = target.investigator
    fam = C.family(conn, target.key) if target.kind == "skill" else None
    if inv is None or fam != C.FIREARM:
        raise InvalidState(Msg("cb_auto_not_firearm"))
    if args.declare:
        raise InvalidState(Msg("cb_auto_no_declare"))
    weapons = [w for w in load_weapons(conn, inv.id) if w.skill_key == target.key and C.automatic(w.skill_key, w.attacks)]
    if not weapons and target.key not in C.AUTO_SKILLS:
        from cocbot.i18n import skill_names                   # fix Z: the skill named in each language
        zh = skill_names(conn, "zh").get(target.key) if target.key else None
        raise InvalidState(Msg("cb_auto_not_auto", skill={"en": target.label, "zh": zh or target.label}))
    weapon = weapons[0] if weapons else None
    bullets = int(args.bullets)
    ammo = C.plain_ammo(weapon.ammo) if weapon is not None else None
    if ammo is not None and bullets > ammo:
        raise InvalidState(Msg("cb_ammo_short", weapon=weapon.name, ammo=ammo, bullets=bullets))
    bp, difficulty = band_dice(args.range, args.bonus_penalty, args.difficulty)
    plan_v = C.volleys(bullets, target.value, bp, difficulty)
    alts = C.parse_formula(weapon.damage) if weapon is not None else None
    terms = C.band_formula(alts, args.range or None)[0] if alts else None
    imp = C.impales(fam, target.key, weapon.name if weapon else "", weapon.impales if weapon else None)
    svc = RollTalentService(conn)
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        volleys_out, hits, fired, stopped, extreme_any, hit_count = [], [], 0, 0, False, 0
        first_roll = None
        for v in plan_v:
            row = {"n": v.number, "bullets": v.bullets, "bp": v.bonus_penalty, "difficulty": v.difficulty}
            if v.difficulty is None:            # fired, but past Extreme it cannot hit
                row["not_rolled"] = True
                fired += v.bullets
                volleys_out.append(row)
                continue
            roll = svc.roll_auto(plan, user_id, guild_id=guild_id, channel_id=channel_id,
                                 bonus_penalty=v.bonus_penalty, difficulty=v.difficulty)
            if args.range:
                conn.execute("INSERT OR IGNORE INTO combat_ranges (roll_id, band) VALUES (?, ?)", (roll.id, args.range))
            first_roll = first_roll if first_roll is not None else roll.id
            row.update(roll_id=roll.id, natural=roll.natural, level=roll.effective_level.name,
                       candidates=roll.dice.get("candidates") or [], bp=roll.bonus_penalty)
            if C.malfunctioned(roll.natural, roll.natural_level == SuccessLevel.FUMBLE,
                               weapon.malfunction if weapon else None):
                row["malfunction"] = True
                row["hits"], row["impales"] = 0, 0
                volleys_out.append(row)
                stopped = sum(x.bullets for x in plan_v if x.number >= v.number)     # the jammed volley's too
                break
            fired += v.bullets
            extreme = roll.effective_level in EXTREME_LEVELS
            n_hit, n_imp = C.volley_hits(v.bullets, roll.met, extreme, v.difficulty, roll.natural)
            if not imp:
                n_imp = 0
            row["hits"], row["impales"] = n_hit, n_imp
            extreme_any = extreme_any or (n_hit and extreme)
            hit_count += n_hit
            if terms is not None:
                for i in range(n_hit):
                    hits.append(C.roll_hit(terms, [], C.IMPALE if i < n_imp else C.NORMAL))
            volleys_out.append(row)
        from apps.discord_bot.improvement_views import skill_name
        detail = {"auto": True, "hero": inv.name, "bullets": bullets, "skill": target.label, "value": target.value,
                  "skill_names": {code: skill_name(conn, target.key, code) for code in ("en", "zh")},
                  "base_range": (weapon.range or "") if weapon is not None else "",
                  "size": bullets if bullets <= 3 else C.volley_size(target.value), "band": args.range or None,
                  "volleys": volleys_out, "hits": hits, "hit_count": hit_count, "fired": fired,
                  "stopped": stopped, "formula": weapon.damage if weapon else "", "extreme_any": bool(extreme_any),
                  "used": C.formula_text(terms) if terms else "", "unreadable": weapon is not None and terms is None,
                  "impales": imp, "family": fam}
        if weapon is None:
            detail["ammo"] = "hand"
        elif ammo is not None:
            cur = conn.execute("UPDATE investigator_weapons SET ammo=? WHERE weapon_id=? AND ammo=?",
                               (str(ammo - fired), weapon.id, weapon.ammo))
            if cur.rowcount != 1:
                raise InvalidState(Msg("cb_ammo_changed"))
            detail["ammo"] = [ammo, ammo - fired]
        else:
            detail["ammo"] = "hand"
        dmg, new = C.store_damage(conn, key, first_roll, user_id, plan.campaign.id if plan.campaign else None, inv.id,
                                  weapon.name if weapon else "", detail, commit=False)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return dmg, plan, new


def band_dice(band: Optional[str], bonus_penalty: int, difficulty: str) -> Tuple[int, str]:
    """The dice and the required difficulty a range band gives a check (Keeper Rulebook p. 112): long range Hard, very
    long Extreme (never lower than asked), point-blank a bonus die."""
    from cocbot.mechanics.dice import MAX_BONUS_PENALTY_DICE
    order = ("regular", "hard", "extreme")
    bp = int(bonus_penalty)
    if band == "long":
        difficulty = order[max(order.index(difficulty), 1)]
    elif band == "very_long":
        difficulty = "extreme"
    elif band == "point_blank":
        bp = min(MAX_BONUS_PENALTY_DICE, bp + 1)
    return bp, difficulty


async def auto_fire(db_path: str, interaction: discord.Interaction, args, lang: str) -> None:
    """/check bullets: the volleys, then one summary post (split when long) with Armour and Apply."""
    from apps.discord_bot.sanity_day_views import send_post
    from cocbot.characters.check_target import CheckTargetError
    channel = getattr(interaction, "channel_id", None)
    try:
        with get_conn(db_path) as conn:
            dmg, plan, new = auto_fire_roll(conn, interaction.user.id, interaction.guild_id, channel, args, lang,
                                            getattr(interaction, "id", None))
    except CheckTargetError as e:
        await _say(interaction, f"❌ {localize(e.args[0] if e.args else e, lang)}")
        return
    except CharacterError as e:
        await _say(interaction, _err(e, lang))
        return
    text = damage_text(dmg, lang)
    if not new:
        await _say(interaction, f"{render('cb_replayed', lang)}\n{text}")
        return
    view = damage_view(db_path, dmg, lang, plan.private)
    await send_post(interaction, text, view, ephemeral=plan.private, allowed_mentions=discord.AllowedMentions.none())


# --- pressing Roll damage -----------------------------------------------------------------------------------------

async def press_damage(parent, interaction: discord.Interaction, key: str, from_chooser: bool = False) -> None:
    from apps.discord_bot.sanity_day_views import send_parts
    lang = _lang(parent.db_path, interaction)
    try:
        with get_conn(parent.db_path) as conn:
            dmg, new = roll_damage(conn, interaction.user.id, parent.roll_id, key, getattr(parent, "opposed", False))
            from cocbot.rolls.service import RollService
            private = RollService(conn)._get(parent.roll_id).private
    except NotFound:
        await _say(interaction, f"⚠️ {render('cb_not_roller', lang)}")
        return
    except CharacterError as e:
        await _say(interaction, _err(e, lang))
        return
    text = damage_text(dmg, lang)
    if not new:
        await _say(interaction, f"{render('cb_already', lang)}\n{text}")
        return
    view = damage_view(parent.db_path, dmg, lang, private)
    kw = {"allowed_mentions": discord.AllowedMentions.none()}
    if from_chooser:
        await interaction.response.edit_message(content=render("pp_posted", lang), view=None)
        await send_parts(interaction.followup.send, interaction.followup.send, text, view,
                         ephemeral=private, **kw)
        return
    await send_parts(interaction.response.send_message, interaction.followup.send, text, view, ephemeral=private, **kw)


# --- the damage post's buttons ------------------------------------------------------------------------------------

def damage_view(db_path: str, d: C.Damage, lang: str, private: bool = False) -> Optional["DamageView"]:
    """Armour and Apply to... for a campaign's Keepers (a roll in a campaign, with damage to act on); on automatic
    fire also the improvement tick of the first volley that earns one. None when there is nothing to press."""
    tick = None
    if d.detail.get("auto"):
        tick = _tick_roll(db_path, d)
    keeper = d.campaign_id is not None and bool(d.hits) and not private
    if not keeper and tick is None:
        return None
    return DamageView(db_path, d.id, lang, keeper=keeper, tick_roll=tick)


def _tick_roll(db_path: str, d: C.Damage) -> Optional[int]:
    from cocbot.rolls.improvement import offer
    from cocbot.rolls.service import RollService
    with get_conn(db_path) as conn:
        svc = RollService(conn)
        for v in d.detail.get("volleys") or ():
            if v.get("roll_id") is None:
                continue
            r = svc._get(v["roll_id"])
            if r is not None and offer(conn, r):
                return r.id
    return None


def _is_keeper(db_path: str, campaign_id: Optional[int], user_id: object) -> bool:
    from cocbot.campaigns.service import KEEPER_ROLES, CampaignService
    if campaign_id is None:
        return False
    with get_conn(db_path) as conn:
        return CampaignService(conn).role_of(campaign_id, user_id) in KEEPER_ROLES


class DamageView(discord.ui.View):
    """The damage post's buttons: anyone sees them; each press decides who may act."""

    def __init__(self, db_path: str, damage_id: int, lang: str, keeper: bool = True, tick_roll: Optional[int] = None):
        super().__init__(timeout=DAMAGE_WINDOW)
        self.db_path, self.damage_id, self.lang = db_path, damage_id, lang
        self.message = None
        self.earlier_messages: list = []
        self.armour_button = self.apply_button = self.tick_button = None
        if keeper:
            self.armour_button = discord.ui.Button(label=label("cb_btn_armour", lang, 80), emoji="🛡️",
                                                   style=discord.ButtonStyle.secondary, row=0)
            self.armour_button.callback = self._armour  # type: ignore[assignment]
            self.add_item(self.armour_button)
            self.apply_button = discord.ui.Button(label=label("cb_btn_apply", lang, 80), emoji="🩸",
                                                  style=discord.ButtonStyle.danger, row=0)
            self.apply_button.callback = self._apply  # type: ignore[assignment]
            self.add_item(self.apply_button)
        self.tick_roll = tick_roll
        if tick_roll is not None:
            from apps.discord_bot.improvement_views import tick_button
            from cocbot.rolls.service import RollService
            with get_conn(db_path) as conn:
                roll = RollService(conn)._get(tick_roll)
            self.tick_button = tick_button(db_path, roll, lang)
            self.tick_button.row = 0
            self.tick_button.callback = self._tick  # type: ignore[assignment]
            self.add_item(self.tick_button)

    async def on_timeout(self) -> None:
        from apps.discord_bot.pulp_next import drop_buttons
        await drop_buttons(self)

    def _damage(self) -> Optional[C.Damage]:
        with get_conn(self.db_path) as conn:
            return C.damage_by_id(conn, self.damage_id)

    async def _keeper_only(self, interaction) -> Optional[C.Damage]:
        d = self._damage()
        if d is None or not _is_keeper(self.db_path, d.campaign_id, interaction.user.id):
            await _say(interaction, f"⚠️ {render('cb_keeper_only', _lang(self.db_path, interaction))}")
            return None
        return d

    async def _armour(self, interaction: discord.Interaction) -> None:
        d = await self._keeper_only(interaction)
        if d is None:
            return
        await interaction.response.send_modal(ArmourModal(self, _lang(self.db_path, interaction), d.armour,
                                                          getattr(interaction, "message", None)))

    async def _apply(self, interaction: discord.Interaction) -> None:
        d = await self._keeper_only(interaction)
        if d is None:
            return
        plang = _lang(self.db_path, interaction)
        if d.applied_to is not None:
            await _say(interaction, f"⚠️ {render('cb_applied_already', plang, name=_name_of(self.db_path, d.applied_to))}")
            return
        from cocbot.campaigns.service import CampaignService
        try:
            with get_conn(self.db_path) as conn:
                roster = CampaignService(conn).roster(interaction.user.id, d.campaign_id)
                from cocbot.characters.sheet_rest import load
                people = [(e.investigator.id, e.investigator.name, load(conn, e.investigator.id).armour) for e in roster]
        except CharacterError as e:
            await _say(interaction, _err(e, plang))
            return
        if not people:
            await _say(interaction, f"⚠️ {render('cb_apply_nobody', plang)}")
            return
        await interaction.response.send_message(render("cb_apply_pick", plang), ephemeral=True,
                                                view=ApplyPickView(self, people, plang))

    async def _tick(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.improvement_views import _tick, skill_name
        roll = await _tick(self.db_path, interaction, self.tick_roll)
        if roll is None:
            return
        plang = _lang(self.db_path, interaction)
        with get_conn(self.db_path) as conn:
            name = skill_name(conn, roll.subject_key or "", plang)
        await interaction.response.send_message(render("b3_ticked_line", plang, skill=name), ephemeral=True)
        self.remove_item(self.tick_button)
        await self.redraw(getattr(interaction, "message", None), interaction.followup.send)

    async def redraw(self, message, send=None) -> None:
        """The post drawn again (armour typed, damage applied, a button gone) through redraw_post: every line kept,
        the parts past the messages it has sent as further messages with ``send`` (the buttons on the last)."""
        if message is None:
            return
        d = self._damage()
        if d is None:
            return
        try:
            self.message, self.earlier_messages = await redraw_post(
                message, self.earlier_messages, damage_text(d, self.lang), self if self.children else None, send,
                self.lang)
        except discord.HTTPException:
            log.warning("Could not redraw damage post %s", self.damage_id)


async def redraw_post(message, earlier: Sequence, text: str, view, send, lang: str):
    """The one redraw of a post that may be in several messages (``earlier``: the ones before ``message``, which holds
    the buttons; None: one that cannot be edited). The text is split at line ends (split_message: nothing cut) and
    laid over the messages in order; parts past them go out with ``send`` (text, **kw) as further messages, the
    buttons moving to the last; a shorter text leaves its spare first messages saying the post goes on below.
    Returns (the message holding the buttons now, the messages before it)."""
    from apps.discord_bot.pulp_next import hold
    from apps.discord_bot.sanity_day_views import _editable
    from cocbot.ui.pulp_text import split_message
    held = [*earlier, message]
    parts = split_message(text) or [""]
    if len(parts) < len(held):
        parts = [render("cb_part_moved", lang)] * (len(held) - len(parts)) + parts
    for m, part in zip(held[:-1], parts):
        if m is not None:
            await m.edit(content=part)
    rest = parts[len(held):]
    await message.edit(content=parts[len(held) - 1], view=None if rest else view)
    if not rest:
        return message, list(earlier)
    out_earlier = [*earlier, message]
    last = message
    none = discord.AllowedMentions.none()
    for n, part in enumerate(rest):
        if n < len(rest) - 1:
            out_earlier.append(_editable(await send(part, allowed_mentions=none)))
            continue
        sent = await send(part, allowed_mentions=none, **({"view": view} if view is not None else {}))
        hold(view, sent)
        last = _editable(sent)
    return last, out_earlier


def _name_of(db_path: str, investigator_id: int) -> str:
    inv = None
    with get_conn(db_path) as conn:
        inv = _investigator(conn, investigator_id)
    return inv.name if inv is not None else f"#{investigator_id}"


class ArmourModal(discord.ui.Modal):
    """The armour points a Keeper types for the damage post (0-99; blank: none)."""

    def __init__(self, parent: DamageView, lang: str, current: Optional[int], message=None):
        super().__init__(title=label("cb_armour_title", lang, 45))
        self.parent, self.lang, self.message = parent, lang, message
        self.points = discord.ui.TextInput(label=label("cb_armour_field", lang, 45), required=False, max_length=2,
                                           placeholder=label("cb_armour_ph", lang, 100),
                                           default=None if current is None else str(current))
        self.add_item(self.points)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        d = self.parent._damage()
        if d is None or not _is_keeper(self.parent.db_path, d.campaign_id, interaction.user.id):
            await _say(interaction, f"⚠️ {render('cb_keeper_only', self.lang)}")
            return
        if d.applied_to is not None:
            await _say(interaction, f"⚠️ {render('cb_armour_after_apply', self.lang)}")
            return
        try:
            n = C.clean_armour(self.points.value)
        except ValueError:
            await _say(interaction, f"⚠️ {render('cb_armour_bad', self.lang, text=str(self.points.value)[:20])}")
            return
        with get_conn(self.parent.db_path) as conn:
            C.set_armour(conn, d.id, n, interaction.user.id)
        await interaction.response.send_message(render("cb_armour_set", self.lang, armour="—" if n is None else n),
                                                ephemeral=True)
        await self.parent.redraw(self.message, interaction.followup.send)


def _armour_option(name: str, armour, lang: str, limit: int = 100) -> str:
    """Fix Z: the chooser's line for a participant with armour on the sheet, within an option's 100 characters: a long
    name is shortened, never the sentence (in both languages each keeps its own)."""
    short = name
    while True:
        text = render("cb_apply_option_armour", lang, name=short, armour=armour)
        if len(text) <= limit or len(short) <= 2:
            return text[:limit]
        short = short[:max(1, len(short) - max(1, (len(text) - limit + 1) // (2 if lang == "both" else 1)) - 1)] + "…"


class ApplyPickView(discord.ui.View):
    """A Keeper picks the participant the damage goes to (private)."""

    def __init__(self, parent: DamageView, people, lang: str):
        super().__init__(timeout=DAMAGE_WINDOW)
        self.parent, self.lang, self.used = parent, lang, False
        opts = [discord.SelectOption(label=_armour_option(name, a, lang) if a else name[:100], value=str(iid))
                for iid, name, a in people[:25]]
        self.select = discord.ui.Select(placeholder=label("cb_apply_pick", lang, 150), options=opts, row=0)
        self.select.callback = self._picked  # type: ignore[assignment]
        self.add_item(self.select)

    async def _picked(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.sanity_day_views import send_parts
        values = getattr(self.select, "values", None) or []
        if not values or self.used:
            if self.used:
                await _say(interaction, f"⚠️ {render('nb_used', self.lang)}")
            return
        self.used = True
        try:
            with get_conn(self.parent.db_path) as conn:
                outcome = apply_damage(conn, interaction.user.id, self.parent.damage_id, int(values[0]))
        except CharacterError as e:
            self.used = False
            await _say(interaction, _err(e, self.lang))
            return
        self.stop()
        text, view = applied_post(self.parent.db_path, outcome, self.lang, str(interaction.id))
        await interaction.response.edit_message(content=render("pp_posted", self.lang), view=None)
        try:
            await send_parts(interaction.followup.send, interaction.followup.send, text, view,
                             allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            log.warning("Could not post applied damage %s", self.parent.damage_id)
            await interaction.followup.send(f"{render('pp_post_failed', self.lang)}\n{text}"[:2000], ephemeral=True)
        if self.parent.apply_button is not None:
            self.parent.remove_item(self.parent.apply_button)
            self.parent.apply_button = None
        await self.parent.redraw(self.parent.message, interaction.followup.send)


# --- applying the damage --------------------------------------------------------------------------------------------

class Applied:
    def __init__(self, damage: C.Damage, name: str, own: Optional[int], rows, campaign_id: int, investigator_id: int):
        self.damage, self.name, self.own, self.rows = damage, name, own, rows
        self.campaign_id, self.investigator_id = campaign_id, investigator_id


def apply_damage(conn, actor_id: object, damage_id: int, investigator_id: int) -> Applied:
    """The damage of a post applied to one active participant by a Keeper of its campaign: each hit, less the armour
    typed on the post and the participant's own armour, one call of the campaign's hit-point writer (quick_adjust, as
    /keeper adjust), in order, so the wound rules judge each hit. Once per damage post. Rows: (hit number, total,
    after armour, after own armour, QuickResult or None for nothing that got through)."""
    from cocbot.campaigns.quick_adjust import quick_adjust
    from cocbot.campaigns.service import CampaignService
    from cocbot.characters.sheet_rest import load
    d = C.damage_by_id(conn, damage_id)
    if d is None or d.campaign_id is None:
        raise NotFound(Msg("cb_damage_gone"))
    svc = CampaignService(conn)
    svc.require_keeper(actor_id, d.campaign_id)
    entry = svc.entry(actor_id, d.campaign_id, investigator_id)      # an active participant
    own = load(conn, investigator_id).armour
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        if not C.claim_apply(conn, d.id, investigator_id, actor_id):
            raise InvalidState(Msg("cb_applied_already", name=_name_of_conn(conn, d.applied_to or investigator_id)))
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    rows = []
    hits = d.hits
    weapon = d.weapon_name or "unarmed"
    for n, h in enumerate(hits, 1):
        after = C.through(h["total"], d.armour)
        amount = C.through(after, own)
        if amount <= 0:
            rows.append((n, h["total"], after, amount, None))
            continue

        def resolve(s):
            e = s.entry(actor_id, d.campaign_id, investigator_id)
            return s.require_keeper(actor_id, d.campaign_id), e.investigator
        reason = (f"{weapon}: hit {n} of {len(hits)}" if len(hits) > 1 else f"{weapon}: damage")[:200]
        try:
            res = quick_adjust(conn, actor_id, resolve, {"hp": f"-{amount}"}, reason=reason)
        except CharacterError:
            if all(r[4] is None for r in rows):         # nothing written yet: the post can be applied again
                conn.execute("UPDATE combat_damage SET applied_to=NULL, applied_by=NULL, applied_at=NULL "
                             "WHERE damage_id=?", (d.id,))
                conn.commit()
            raise
        rows.append((n, h["total"], after, amount, res))
    return Applied(C.damage_by_id(conn, d.id), entry.investigator.name, own, rows, d.campaign_id, investigator_id)


def _name_of_conn(conn, investigator_id: int) -> str:
    inv = _investigator(conn, investigator_id)
    return inv.name if inv is not None else f"#{investigator_id}"


def applied_post(db_path: str, a: Applied, lang: str, key: str):
    """(text, view) of the applied damage: one block per hit with the writer's own result lines and the states it
    set, and the buttons of the states held after the last hit only (a Dying a later Dead replaced brings none; a
    big hit's Roll CON only while nobody has fallen and no later hit has come since). With several hits, a hit's own
    line pointing to a button below is left out and the buttons on the post are said once, at the end."""
    from apps.discord_bot.pulp_next import con_view, dying_view, join_views
    from cocbot.pulp.states import DEAD, DYING, UNCONSCIOUS_CON, UNCONSCIOUS_ZERO, held
    written = [r for r in a.rows if r[4] is not None]
    states = [c for r in written for c in r[4].states]
    with get_conn(db_path) as conn:
        final = held(conn, a.campaign_id, a.investigator_id)
    kept = tuple(c for c in states if c.added and c.key in final)       # set by a hit and still held at the end
    dying = dying_view(db_path, kept, lang, key) if kept else None
    if dying is not None and type(dying).__name__ == "MajorConView":
        from apps.discord_bot.wound_views import hit_gone
        if hit_gone(db_path, a.campaign_id, a.investigator_id, dying.hit_event, final) is not None:
            dying = None                                                 # a later hit came after the Major Wound
    con = None
    if not ({DYING, DEAD, UNCONSCIOUS_ZERO, UNCONSCIOUS_CON} & set(final)) and type(dying).__name__ != "MajorConView":
        for n, total, after, amount, res in reversed(written):
            if res.hp_event_id is not None:
                con = con_view(db_path, a.campaign_id, a.investigator_id, res.hp_event_id, lang, f"{key}:{n}")
                if con is not None:
                    break
    try:
        view = join_views(dying, con)
    except ValueError:
        view = dying or con
    tail = _button_kind(dying, con)
    return "\n".join(per_lang(lang, lambda l: _applied_lines(a, l, kept, tail))), view


def _button_kind(dying, con) -> Optional[str]:
    """Which wound button the applied post carries, for its closing line (None: none that a hit's line names)."""
    name = type(dying).__name__ if dying is not None else ""
    if name == "MajorConView":
        return "major"
    if name == "StabilisedView":
        return "stabilised"
    if name == "StdDyingView" or (name == "DyingView" and getattr(dying, "con_button", None) is not None):
        return "dying"
    return None


def _below_hints(changes, lang: str) -> dict:
    """The lines a hit's result says that point to a button below (a line: its stand-in, or None to leave it out)."""
    from cocbot.pulp.states import DYING, MAJOR_WOUND, STABILISED
    out: dict = {}
    for c in changes or ():
        if not (c.added or c.restored):
            continue
        std = getattr(c, "std", False)
        if c.key == DYING:
            out[render("s3_dying_hint" if std else "s1_dying_hint", lang, name=c.name)] = None
        elif c.key == STABILISED:
            out[render("s3_stabilised_hint", lang, name=c.name)] = None
        elif c.key == MAJOR_WOUND and std:
            half = getattr(c, "half", None)
            line = render("s3_major", lang, name=c.name, half=half)
            out[line] = render("cb_major_line", lang, name=c.name, half=half)
    return out


def _applied_lines(a: "Applied", lang: str, kept=(), tail: Optional[str] = None) -> List[str]:
    from cocbot.ui.quick_adjust_text import result_text
    d = a.damage
    many = len(a.rows) > 1
    head = render("cb_applied_head" if many else "cb_applied_head_one", lang,
                  weapon=_weapon_label(d.weapon_name, lang), name=a.name, hits=len(a.rows))
    lines = [head]
    if d.armour is not None:
        lines.append(render("cb_applied_typed", lang, armour=d.armour))
    if a.own:
        lines.append(render("cb_applied_own", lang, name=a.name, armour=a.own))
    for n, total, after, amount, res in a.rows:
        prefix = render("cb_applied_hit", lang, n=n, total=total, amount=amount) if many else \
            render("cb_applied_one", lang, total=total, amount=amount)
        if res is None:
            lines.append(prefix + " " + render("cb_applied_nothing", lang))
            continue
        lines.append(prefix)
        text = result_text(res, lang, insanity_line=False)       # with the states the hit set
        if many:                                                  # the buttons are said once, below
            hints = _below_hints(res.states, lang)
            text = "\n".join(hints[x] if x in hints else x for x in text.split("\n") if hints.get(x, x) is not None)
        lines.append(text)
    if many:
        lines.append(_tail_line(tail, kept, a.name, lang))
    return lines


def _tail_line(tail: Optional[str], kept, name: str, lang: str) -> str:
    """The applied post's closing line with several hits: the buttons it carries, for the states held after the last
    hit."""
    std = any(getattr(c, "std", False) for c in kept)
    if tail == "dying":
        return render("s3_dying_hint" if std else "s1_dying_hint", lang, name=name)
    if tail == "stabilised":
        return render("s3_stabilised_hint", lang, name=name)
    if tail == "major":
        return render("cb_major_con_below", lang, name=name)
    return render("cb_applied_end", lang)


# --- an opposed roll with a combat skill ---------------------------------------------------------------------------

def opposed_damage_line(conn, winner, lang: str) -> Optional[str]:
    """The line on an opposed roll's comparison when its winner rolled a combat skill of their own investigator: the
    bot offers no damage there, and the dice command rolls it (the weapons on the sheet for that skill, or unarmed for
    Brawl). None: no such winner."""
    if winner is None or winner.subject_kind != "skill" or winner.investigator_id is None or not winner.met \
            or C.family(conn, winner.subject_key) is None:
        return None
    weapons = [(w.name, w.damage) for w in _weapons_for(conn, winner) if w.damage]

    def one(l: str) -> str:
        shown = weapons or ([(render("cb_unarmed", l), C.UNARMED)] if winner.subject_key == "brawl" else [])
        how = " · ".join(f"`/roll {f}` ({n})" for n, f in shown[:3]) if shown else render("cb_opp_no_weapon", l)
        return render("cb_opp_damage", l, name=winner.investigator_name or "?", how=how)
    return "\n".join(per_lang(lang, lambda l: [one(l)]))


class OpposedDamageView(discord.ui.View):
    """Fix Z: the winner's Roll damage buttons on an opposed roll's comparison (or just below it), as an ordinary combat
    success has them: one per weapon on the sheet for the winning skill, unarmed for Brawl with none, a chooser past
    five. Only the winner's player can press them."""

    def __init__(self, db_path: str, roll, lang: str, choices: Sequence[Tuple[str, str]]):
        super().__init__(timeout=DAMAGE_WINDOW)
        self.db_path, self.roll_id, self.opposed, self.message = db_path, roll.id, True, None
        self.damage_buttons: list = []
        add_damage_buttons(self, db_path, roll, lang, choices)

    async def on_timeout(self) -> None:
        from apps.discord_bot.pulp_next import drop_buttons
        await drop_buttons(self)


def opposed_damage(conn, db_path: str, winner, lang: str) -> Tuple[Optional[str], Optional[OpposedDamageView]]:
    """Fix Z: what an opposed roll's comparison offers for its winner's damage: (a line, its buttons). The buttons when
    the winner rolled a combat skill of their own investigator and has something to roll it with; else the line of
    opposed_damage_line (None when there is no such winner)."""
    choices = damage_choices(conn, winner, opposed=True) if winner is not None and winner.met else []
    if not choices:
        return opposed_damage_line(conn, winner, lang), None
    line = "\n".join(per_lang(lang, lambda l: [render("fx_z_opp_damage", l, name=winner.investigator_name or "?")]))
    return line, OpposedDamageView(db_path, winner, lang, choices)


# --- the armour note on the Keeper's other ways of hitting ----------------------------------------------------------

def armour_note(conn, investigator_id: Optional[int], name: str, lang: str) -> Optional[str]:
    """"Ada wears armour 1: take it off the hit if it applies", for an investigator with armour on the sheet."""
    if investigator_id is None:
        return None
    from cocbot.characters.sheet_rest import load
    a = load(conn, int(investigator_id)).armour
    if not a:
        return None
    return render("cb_armour_note", lang, name=name, armour=a)


__all__ = ["DamageView", "OpposedDamageView", "add_damage_buttons", "apply_damage", "applied_post", "armour_note", "auto_fire",
           "auto_fire_roll", "band_dice", "damage_choices", "damage_text", "opposed_damage", "opposed_damage_line", "press_damage",
           "range_line", "redraw_post", "result_lines", "roll_damage"]
