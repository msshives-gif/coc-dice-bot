"""Text for damage posts, including shots and automatic fire."""
from __future__ import annotations

from typing import List, Optional, Sequence

from cocbot import combat as C
from cocbot import weapon_list as WL
from cocbot.combat_apply import BLAST_RINGS
from cocbot.combat_damage import _name_of_conn
from engine.storage.connection import get_conn
from engine.text.i18n import render
from cocbot.rolls.outcome import outcome
from cocbot.rolls.service import RollService
from cocbot.campaigns.sanity_bouts import trigger_names
from cocbot.pulp.runs import set_text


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


def weapon_label(name: str, lang: str) -> str:
    return name or render("cb_unarmed", lang)


def fire_range(band: str, shot: bool, weapon: Optional[str], base_range: Optional[str],
                long_weapon: bool, lang: str) -> str:
    """The range decision saved at the roll, shared by single shots, volleys and multiple shots."""
    where = render("cb_base_range_one", lang, weapon=weapon, range=base_range) \
        if weapon and base_range else render("cb_base_range_none", lang)
    line = render("cb_range_line", lang, band=band_label(band, shot, lang), where=where)
    if band != "point_blank":
        return line
    code = "fx18k_point_long" if long_weapon else "fx18k_point_bonus" if weapon else "fx18k_point_unknown"
    return line + "\n" + render(code, lang)


def throw_range_line(band: str, strength, name: str, lang: str, weapon: bool = False) -> str:
    """(Keeper Rulebook p. 77): a Throw's range line: the band as the entry has it, and the distances
    for the thrower's STR (yards; feet for an object over STR/10 pounds). ``weapon``, a thrown
    weapon's attack: the firearm's bands from the base range STR/5 yards (p. 108), and the line says why."""
    got = C.throw_distances(strength)
    if weapon:
        where = render("fx16t_throw_wwhere", lang, name=name, str=strength, base=got[0], far=2 * got[0],
                       vfar=4 * got[0]) if got is not None else render("fx16t_throw_wwhere_none", lang)
        return render("cb_range_line", lang, band=render(f"fx16t_throw_wband_{band}", lang), where=where)
    where = render("b16d_throw_where", lang, name=name, str=strength, base=got[0], far=got[1], heavy=got[2]) \
        if got is not None else render("b16d_throw_where_none", lang)
    return render("cb_range_line", lang, band=render(f"b16d_throw_band_{band}", lang), where=where)


def band_label(band: str, shot: bool, lang: str) -> str:
    """The range band as a post names it; a shotgun's shot at long or very long range keeps its
    difficulty, and says so."""
    if shot and band in ("long", "very_long"):
        return render(f"b16c2_band_shot_{band}", lang)
    return render(f"cb_band_{band}", lang)


def _det_shot(det: dict) -> bool:
    return bool(det.get("spread"))                       # written with the damage


def jam_line(fam: Optional[str], name: str, lang: str) -> Optional[str]:
    """The line a malfunction's post adds, in our words: for a firearm what clearing it takes (Keeper
    Rulebook p. 118: a dud round on some guns, a jam on others), for a chainsaw its stall (p. 406); None for any other
    weapon. Nothing is tracked: the next attack fires as the player rolls it."""
    if fam == C.FIREARM:
        return render("b16c2_jam_clear", lang)
    if C.is_chainsaw(name):
        return render("b16c2_saw_stall", lang)
    return None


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
    if p["k"] == "hh":                                   # Heavy Hitter's die
        return f"{render('sw_d_hh_part', lang)} {body}"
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


def _tough_line(d, hits, name, lang):
    """Use each target's own hits and blast share. The receipt includes any sheet armour or resistance."""
    applied = d.detail.get("applied_hits") or {}
    total = armour = before = off = 0
    for key, receipt in hits:
        claim = applied.get(key)
        raw = (d.hits[0]["total"] // claim[3] if d.detail.get("blast_yards")
               else d.hits[int(key) - 1]["total"])
        total += raw
        armour += raw - C.through(raw, claim[2] if claim else d.armour)
        before += receipt[1]
        off += receipt[2]
    code = "sfb_armour" if total - before == armour else "sfb_defences"
    step = render(code, lang, n=total - before) if total != before else ""
    return render("tr1_settled", lang, name=name, total=total, armour=step, off=off, amount=before - off)


def damage_text(d: C.Damage, lang: str, luck: bool = True, *, db_path, reverted=None) -> str:
    """The damage post (one weapon's hit, or automatic fire's summary). luck: False when the post
    carries no Spend Luck button (luck_on), so no line sends anyone to one."""
    receipts = d.detail.get("tough") or {}
    names = {}
    with get_conn(db_path) as conn:
        refs = d.references(conn)
        if receipts or d.applied_to:
            if reverted is None:  # Receipts have no live view to read History for them.
                d, gone = C.standing_damage(conn, d)
                reverted = gone.values()
                receipts = d.detail.get("tough") or {}
            ids = {v[3] for v in receipts.values()}
            if d.applied_to:
                ids.add(d.applied_to)
            names = {iid: _name_of_conn(conn, iid) for iid in ids}

    def lines(l: str) -> List[str]:
        out = (_auto_lines if d.detail.get("auto") else _shots_lines if d.detail.get("shots") else _damage_lines)(d, l, refs)
        if d.detail.get("weapon_skill") and d.weapon_name:
            out[1:1] = WL.conditions(WL.matching(d.detail["weapon_skill"], d.weapon_name), l)
        if d.detail.get("unknown_blast") or WL.unknown_blast(d.detail.get("weapon_skill"), d.weapon_name or ""):
            out.insert(1, render("fx18f1_unknown_blast", l))
        if d.detail.get("loaded_one"):
            out.append(render("fx17b3_load_fire", l))
        if not luck:
            foot = (render("b15l_auto_foot", l), render("b15l_shots_foot", l))
            out = [x for x in out if x not in foot]
        if (d.investigator_id and d.hits and not d.detail.get("npc")
                and not d.applied_to and not d.detail.get("applied_hits")):
            out.append(render("tr1_foe", l))
        marks = [render("tr1_reverted", l, name=name) for name in reverted or ()]
        if d.applied_to and not d.detail.get("applied_hits"):
            marks.append(render("cb_applied_mark", l, name=names.get(d.applied_to, f"#{d.applied_to}")))
        if marks:
            out.append("_" + " · ".join(marks) + "_")
        for iid, name in names.items():
            hits = [(k, v) for k, v in receipts.items() if v[3] == iid]
            if any(v[2] for _, v in hits):
                out.insert(0, _tough_line(d, hits, name, l))
        return out
    out = per_lang(lang, lines)
    if d.detail.get("volleys"):
        from apps.discord_bot.play.rolls.improvement_views import missed_ticks
        from cocbot.ui.roll_text import tick_instructions
        from cocbot.rolls import improvement
        reasons = {}
        instructions = []
        with get_conn(db_path) as conn:
            svc = RollService(conn)
            for shot in d.detail["volleys"]:
                if shot.get("roll_id"):
                    roll = svc._get(shot["roll_id"])
                    if roll and not instructions and not outcome(roll).critical_miss and improvement.offer(conn, roll):
                        instructions = tick_instructions(conn, roll, lang)
                    if roll and not (outcome(roll).malfunction or outcome(roll).waiting):
                        for why in missed_ticks(conn, roll, lang):
                            reasons.setdefault(why, []).append(f"#{roll.shown}")
        out.extend(instructions)
        out.extend(f"{', '.join(ids)} · {why}" for why, ids in reasons.items())
    if d.triggers:
        dl = "en" if lang == "both" else lang
        out.append(render("fx17d2_trigger", dl, held=trigger_names(d.triggers, dl)))
    return "\n".join(out)


def damage_weapon(d, lang):
    return render("fx18x_attack", lang) if d.detail.get("typed_attack") else weapon_label(d.weapon_name, lang)


def blast_lines(d, lang):
    radius, total = d.detail["blast_yards"], d.hits[0]["total"]
    lines = [render("fx18x_rings", lang, near=radius, mid=2 * radius, far=3 * radius,
                    full=total, half=total // 2, quarter=total // 4)]
    receipts = d.detail.get("tough", {})
    for key, (_, name, _, divisor) in d.detail.get("applied_hits", {}).items():
        # Tough Guy may have replaced this hero's hit since Apply. No receipt means nothing got through.
        hit = receipts.get(key)
        code = {"ignore": "fx18f1_ignored", "kill": "fx18g_killed"}.get(d.zero_shares.get(key), "fx18x_taken")
        lines.append(render(code, lang, name=name, share=render(BLAST_RINGS[divisor], lang),
                            raw=total // divisor, amount=hit[1] - hit[2] if hit else 0))
    return lines


def _damage_lines(d: C.Damage, lang: str, refs) -> List[str]:
    det = d.detail
    weapon = damage_weapon(d, lang)
    hero = render("b15w_npc", lang) if det.get("npc") else (det.get("hero") or "?")
    lines = [render("cb_damage_head", lang, hero=hero, weapon=weapon, formula=det.get("formula") or "—")]
    if det.get("typed_attack"):
        lines[0] = render("tr1_npc_head", lang, formula=det["formula"])
    if det.get("npc") and not det.get("typed_attack"):   # the damage bonus the Keeper typed
        lines.append(render("b15w_npc_db", lang, db=det.get("npc_db") or "—"))
    if det.get("unreadable"):
        lines.append(render("cb_unreadable", lang, formula=det.get("formula") or "—"))
        lines += _ammo_lines(det, d.weapon_name, lang, refs)
        return lines
    hit = d.hits[0]
    if hit["kind"] == C.IMPALE:
        lines.append(render("cb_extreme_impale", lang))
    elif hit["kind"] == C.MAXIMUM:
        lines.append(render("cb_extreme_blunt", lang))
    if d.applied_to and any(v[2] for v in det.get("tough", {}).values()):
        lines.append(hit_text(hit, lang).replace("**", ""))
    else:
        lines.append(hit_text(hit, lang) + _armour_tail(hit["total"], d.armour, lang, own=d.campaign_id is not None))
    if det.get("blast_yards"):
        lines += blast_lines(d, lang)
    if "hh_event" in det:                                # Heavy Hitter's die, paid with Luck
        lines.append(render("sw_d_hh_line", lang, die=det["hh_die"]) if det.get("hh_die") else
                     render("sw_d_hh_no_die", lang))
    elif det.get("hh_unused") == "unpaid":               # said either way
        lines.append(render("fx13c_hh_unpaid", lang))
    elif det.get("hh_unused"):
        lines.append(render("fx13c_left_out", lang, talent=render("sw_d_hh_part", lang),
                            why=render(f"fx13c_off_{det['hh_unused']}", lang)))
    if det.get("brutal_off"):
        lines.append(render("fx13c_left_out", lang, talent=render("fx13c_brutal_name", lang),
                            why=render(f"fx13c_off_{det['brutal_off']}", lang)))
    if det.get("brutal"):                                # Insane brutality, the higher of two kept
        lines.append(render("sw_d_brutal_line", lang, kept=hit["total"], other=det["brutal"]["total"],
                            sum=hit_text(det["brutal"], lang)))
    lines += _notes(det, lang)
    lines += _ammo_lines(det, d.weapon_name, lang, refs)
    return lines


def _ammo_lines(det: dict, weapon: str, lang: str, refs) -> List[str]:
    """A single shot's round taken off the sheet's count, or the count already at 0."""
    ammo = det.get("ammo")
    if ammo == "taken":                                  # the round went with the roll this one replaced
        return [render("fx12b_ammo_taken", lang, id=refs[det["ammo_roll"]], weapon=det.get("ammo_weapon") or weapon)]
    if ammo == "empty":
        return [render("sw_c_ammo_empty", lang, weapon=weapon)]
    if isinstance(ammo, list):
        return [render("sw_c_ammo_shot", lang, before=ammo[0], after=ammo[1])]
    return []


def assumed_line(det: dict, lang: str) -> Optional[str]:
    """What the damage assumed, in a few words: "impales: no (shotgun shot) · damage bonus: none (a firearm)"
    (None for a row stored before this line existed)."""
    src = det.get("imp_src")
    if src is None:
        return None
    zh = lang == "zh"
    imp_name = (det.get("imp_name") or ["", ""])[1 if zh else 0]
    gap = "" if zh else " "
    imp = render("sw_c_imp_" + ("yes" if det.get("impales") else "no"), lang) + gap + \
        render("fx18f1_catalogue" if src == "catalogue" else f"sw_c_src_imp_{src}", lang, name=imp_name)
    parts = [imp]
    share = det.get("share")
    if share:
        sname = (det.get("share_name") or ["", ""])[1 if zh else 0]
        src_db = det.get('share_src') or 'family'
        origin = {"sheet": "sw_d_src_db_sheet", "catalogue": "fx18f1_catalogue"}.get(src_db, f"sw_c_src_db_{src_db}")
        parts.append(render(f"sw_c_db_{share}", lang) + gap +
                     render(origin, lang, name=sname,
                            family=render(f"sw_c_fam_{det.get('family') or 'melee'}", lang)))
    return render("sw_c_assumed", lang, parts=" · ".join(parts))


def _notes(det: dict, lang: str) -> List[str]:
    out = []
    share = det.get("share")
    assumed = assumed_line(det, lang)
    if assumed is not None:
        out.append(assumed)
    elif share:
        out.append(render(f"cb_share_{share}", lang))
    if det.get("hits") and det["hits"][0].get("db_unknown"):
        out.append(render("cb_db_unknown", lang))
    extras = C.formula_extras(det.get("formula"))
    if extras and det.get("hits"):                       # "+burn", "+stun": not dice, the Keeper's
        out.append(render("sw_d_note_extras", lang, words=" + ".join(extras)))
    for n in det.get("notes") or ():
        if n == "very_long":
            out.append(render("cb_note_very_long", lang))
        elif n == "fought_back":
            out.append(render("sw_c_note_fought_back", lang))
        elif n in ("stray", "htth"):
            out.append(render(f"b16t_note_{n}", lang))
        elif n == "firearm_db":
            out.append(render("cb_note_firearm_db", lang))
        elif n.startswith("alt:"):
            out.append(render("cb_note_alt", lang, formula=det.get("formula") or "", used=det.get("used") or "",
                              band=band_label(det.get('band') or 'normal', _det_shot(det), lang)))
    if det.get("hits") and det["hits"][0].get("kind") in (C.MAXIMUM, C.IMPALE) and not det.get("opposed_attack") \
            and det.get("family") not in (C.FIREARM, C.BOW):      # a shot is never fought back (K p. 113)
        out.append(render("cb_note_fight_back", lang))
    return out


# --- automatic fire ------------------------------------------------------------------------------------------------

def _crit_range(v: dict) -> str:
    """The critical range a volley that needs a critical was judged by: the campaign's (01, or 01-05)."""
    n = int(v.get("crit") or 1)
    return "01" if n <= 1 else f"01–{n:02d}"


def _luck_tail(v: dict, lang: str) -> str:
    """A shot's or a volley's Luck, after its roll."""
    luck = v.get("luck")
    return " " + render("b15l_row_luck", lang, cost=luck["cost"], effective=f"{luck['effective']:02d}") if luck else ""


def _volley_line(v: dict, lang: str, refs) -> str:
    dice_ = render("cb_volley_penalty", lang, n=-v["bp"]) if v["bp"] < 0 else \
        render("cb_volley_bonus", lang, n=v["bp"]) if v["bp"] > 0 else ""
    head = render("cb_volley_head", lang, n=v["n"], bullets=v["bullets"], dice=dice_,
                  diff=(render("fx12b_diff_critical", lang, range=_crit_range(v)) if v.get("difficulty") == "critical" else
                        render(f"diff_{v['difficulty']}", lang)) if v.get("difficulty") else render("cb_diff_past", lang))
    if v.get("limit"):
        head += " " + render(v["limit"], lang)
    if v.get("not_rolled"):
        return head + " " + render("cb_volley_cannot", lang)
    cands = v.get("candidates") or []
    shown = f"[{', '.join(f'{c:02d}' for c in cands)}] " if len(cands) > 1 else ""
    roll = render("cb_volley_roll", lang, id=refs[v["roll_id"]], shown=shown, natural=f"{v['natural']:02d}{_luck_tail(v, lang)}",
                  level=render(f"lvl_{v.get('combat_level', v['level'])}", lang) if not v.get("waiting") else "")
    if v.get("malfunction"):
        return f"{head} {roll} {render('cb_volley_malf', lang)}"
    if v.get("waiting"):
        return f"{head} {roll} {render('fx17b2_pending', lang)}"
    if not v["hits"]:
        if v.get("fumble"):
            return f"{head} {roll} {render('sw_c_volley_fumble', lang)}"
        return f"{head} {roll} {render('cb_volley_miss', lang)}"
    what = render("cb_volley_hits_imp", lang, hits=v["hits"], imp=v["impales"]) if v["impales"] else \
        render("cb_volley_hits", lang, hits=v["hits"])
    return f"{head} {roll} {what}"


def target_hits(d: C.Damage, numbers: Sequence[int]) -> dict:
    """Keep the declared target of each volley even if Luck changed its hits or their positions."""
    if d.detail.get("targets", 1) == 1:
        return {1: numbers}  # Older single-target posts may predate volley tags on hits.
    targets = {v["n"]: v["target"] for v in d.detail["volleys"]}
    hits, groups = d.hits, {}
    for n in numbers:
        groups.setdefault(targets[hits[n - 1]["volley"]], []).append(n)
    return groups


def _looks_lines(det, lang, refs):
    if not det.get("appearance"):
        return []
    lines = [render("fx18w_looks_set", lang)]
    if det["appearance"] == "personal":
        lines.append(render("fx18w_looks", lang))
    for row in det["volleys"]:
        if row.get("roll_id") and not row.get("hits"):
            lines.append(render("fx18w_looks_cost", lang, id=refs[row["roll_id"]]))
    return lines


def _auto_lines(d: C.Damage, lang: str, refs) -> List[str]:
    det = d.detail
    skill = (det.get("skill_names") or {}).get(lang) or det.get("skill") or ""
    multi = det.get("targets", 1) > 1
    lines = [render("fx18a_head" if multi else "cb_auto_head", lang,
                    hero=det.get("hero") or "?", weapon=weapon_label(d.weapon_name, lang) if
                    d.weapon_name else render("cb_no_weapon_name", lang), bullets=det["bullets"],
                    skill=skill, value=det.get("value") or 0, size=det.get("size") or 0)]
    if multi:
        lines.append(render("fx18a_gaps", lang, targets=det["targets"], yards=det["yards"], wasted=det["wasted"]))
    band = det.get("band")
    if band:                    # as an ordinary ranged check's post: the band and the weapon's base range
        lines.append(fire_range(band, False, d.weapon_name, det.get("base_range"), det.get("long_weapon", False), lang))
    if det.get("skill_from"):                            # assault rifle or machine pistol
        lines.append(render("b16d_skill_auto", lang, weapon=d.weapon_name, used=skill,
                            own=(det.get("skill_from_names") or {}).get(lang) or det["skill_from"]))
    for v in det["volleys"]:
        prefix = render("fx18a_target", lang, n=v["target"]) + " " if multi else ""
        lines.append(prefix + _volley_line(v, lang, refs))
    lines += _looks_lines(det, lang, refs)

    lines += set_text(det, lang, refs, armed=bool(d.weapon_name))
    lines += _ignored_lines(d, lang)
    if det.get("stopped"):
        lines.append(render("cb_auto_stopped_1" if det["stopped"] == 1 else "cb_auto_stopped", lang, left=det["stopped"]))
    lines += _jam_lines(d, lang)
    hits = d.hits
    n_hit = det.get("hit_count", len(hits))
    if not n_hit:
        if not any(v.get("waiting") for v in det["volleys"]):
            lines.append(render("cb_auto_no_hits", lang))
    elif det.get("unreadable") or not hits:
        lines.append(render("cb_auto_by_hand", lang, n=n_hit, formula=det.get("formula") or "—"))
    else:
        lines.append(render("cb_auto_damage_head", lang, n=len(hits), formula=det.get("used") or ""))
        armours = hit_armours(d)
        for target, numbers in target_hits(d, range(1, len(hits) + 1)).items():
            if multi:
                lines.append(render("fx18a_target", lang, n=target))
            for i in numbers:
                h = hits[i - 1]
                tag = render("cb_bullet_impale", lang) if h["kind"] == C.IMPALE else ""
                line = render("cb_bullet", lang, n=i, tag=tag, sum=hit_text(h, lang))
                line += _armour_tail(h["total"], armours[i - 1], lang)
                who = (det.get("applied_hits") or {}).get(str(i))
                if who:
                    line += " · " + render("fx18a_received", lang, name=who[1])
                lines.append(line)
            total = sum(hits[i - 1]["total"] for i in numbers)
            left = sum(C.through(hits[i - 1]["total"], armours[i - 1]) for i in numbers)
            armour = armours[numbers[0] - 1]
            if any(armours[i - 1] != armour for i in numbers):
                lines.append(render("cs_c_total_mixed", lang, total=total, left=left))
            elif armour is None:
                lines.append(render("cb_auto_total", lang, total=total))
            else:
                lines.append(render("cb_auto_total_armour_own" if d.campaign_id is not None else "cb_auto_total_armour",
                                    lang, total=total, armour=armour, left=left))
    imp_line = assumed_line(det, lang)
    if imp_line is not None and n_hit:
        lines.append(imp_line)
    ammo = det.get("ammo")
    if ammo == "hand":
        lines.append(render("cb_ammo_hand", lang, used=det.get("fired", 0)))
    elif ammo == "list":
        lines.append(render("b15a_list_no_count", lang, weapon=d.weapon_name))

    lines.append(render("b15l_auto_foot", lang))
    return lines


def _jam_lines(d: C.Damage, lang: str) -> List[str]:
    """A set of shots or volleys with a jam that stands (not ignored with Luck): what clearing it
    takes (jam_line)."""
    if not any(v.get("malfunction") and v.get("roll_id") not in d.ignored for v in d.detail.get("volleys") or ()):
        return []
    line = jam_line(d.detail.get("family") or C.FIREARM, d.weapon_name, lang)
    return [line] if line else []


# --- several shots in a round (Keeper Rulebook p. 113) ----------------------------------------------------

def _shot_line(v: dict, lang: str, refs) -> str:
    cands = v.get("candidates") or []
    shown = f"[{', '.join(f'{c:02d}' for c in cands)}] " if len(cands) > 1 else ""
    roll = render("cb_volley_roll", lang, id=refs[v["roll_id"]], shown=shown, natural=f"{v['natural']:02d}{_luck_tail(v, lang)}",
                  level=render(f"lvl_{v.get('combat_level', v['level'])}", lang) if not v.get("waiting") else "")
    if v.get("malfunction"):
        what = render("fx17z_throw_dud" if v.get("thrown") else "sw_d_shot_malf", lang)
    elif v.get("waiting"):
        what = render("fx17b2_pending", lang)
    elif not v.get("hits"):
        what = render("sw_d_shot_fumble" if v.get("fumble") else "sw_d_shot_miss", lang)
    elif v.get("kind") == C.IMPALE:
        what = render("sw_d_shot_impale", lang)
    elif v.get("kind") == C.MAXIMUM:
        what = render("sw_d_shot_max", lang)
    else:
        what = render("sw_d_shot_hit", lang)
    if v.get("vl"):
        what += " " + render("sw_d_shot_very_long", lang)
    if v.get("capped"):
        what += " " + render("fx18w_cap", lang)
    return render("sw_d_shot_line", lang, n=v["n"], roll=roll, what=what)


def _shots_lines(d: C.Damage, lang: str, refs) -> List[str]:
    det = d.detail
    skill = (det.get("skill_names") or {}).get(lang) or det.get("skill") or ""
    dice_ = render("b16d_shots_dual" if det.get("dual") else
                   "b15a_shots_same" if det.get("same_target") else
                   "b15a_shots_two" if det.get("same_target") is False else
                   "sw_d_shots_rapid" if det.get("rapid_fire") else
                   "sw_d_shots_penalty" if det.get("penalty") else
                   "fx13c_shots_barrels" if det.get("barrels") else
                   "fx18a_plain" if det["n"] > 1 else "fx13c_shots_no_penalty", lang)
    lines = [render("sw_d_shots_head", lang, hero=det.get("hero") or "?", weapon=d.weapon_name, n=det["n"],
                    skill=skill, value=det.get("value") or 0, dice=dice_)]
    band = det.get("band")
    if band and det.get("throw"):                        # a Throw by its own entry
        lines.append(throw_range_line(band, det.get("throw_str"), det.get("hero") or "?", lang,
                                      weapon=bool(det.get("throw_weapon"))))
        band = None
    if band:
        lines.append(fire_range(band, _det_shot(det), d.weapon_name, det.get("base_range"),
                                 det.get("long_weapon", False), lang))
    if det.get("skill_from"):                            # a machine gun's single shots
        lines.append(render("b16d_skill_single", lang, weapon=d.weapon_name, used=skill,
                            own=(det.get("skill_from_names") or {}).get(lang) or det["skill_from"]))
    if det.get("dual"):                                  # the option's die and fumble band
        lines.append(render("b16d_dual_shots_band", lang, need=det["dual_need"], low=C.dual_fumble_min(det["dual_need"])))
    if det.get("rapid_off"):                             # Rapid Fire held, left out, and why
        lines.append(render("fx13c_left_out", lang, talent=render("fx13c_rapid_name", lang),
                            why=render(f"fx13c_off_{det['rapid_off']}", lang)))
    lines += [_shot_line(v, lang, refs) for v in det["volleys"]]
    lines += _looks_lines(det, lang, refs)
    lines += set_text(det, lang, refs)                         # Insane accuracy's die and its end
    lines += _ignored_lines(d, lang)
    if det.get("stopped"):
        key = "sw_d_shots_stopped_1" if det["stopped"] == 1 else "sw_d_shots_stopped"
        lines.append(render("fx17z_not_thrown" if det.get("throw") else key, lang, left=det["stopped"]))
    lines += _jam_lines(d, lang)
    hits = d.hits
    n_hit = det.get("hit_count", len(hits))
    if not n_hit:
        if not any(v.get("waiting") for v in det["volleys"]):
            lines.append(render("sw_d_shots_no_hits", lang))
    elif det.get("unreadable") or not hits:
        lines.append(render("sw_d_shots_by_hand", lang, n=n_hit, formula=det.get("formula") or "—"))
    else:
        lines.append(render("sw_d_shots_damage_head", lang, n=len(hits), formula=det.get("used") or ""))
        armours = hit_armours(d)        # an applied hit keeps the armour it was applied with
        for h, a in zip(hits, armours):
            tag = render("cb_bullet_impale", lang) if h["kind"] == C.IMPALE else ""
            lines.append(render("sw_d_shot_damage", lang, n=h.get("shot", 0), tag=tag, sum=hit_text(h, lang))
                         + _armour_tail(h["total"], a, lang))
        total = sum(h["total"] for h in hits)
        if any(a != d.armour for a in armours):
            lines.append(render("cs_c_total_mixed", lang, total=total,
                                left=sum(C.through(h["total"], a) for h, a in zip(hits, armours))))
        elif len(hits) > 1 and d.armour is None:
            lines.append(render("cb_auto_total", lang, total=total))
        elif d.armour is not None:
            lines.append(render("cb_auto_total_armour_own" if d.campaign_id is not None else "cb_auto_total_armour",
                                lang, total=total, armour=d.armour,
                                left=sum(C.through(h["total"], d.armour) for h in hits)))
        if any(h["kind"] in (C.MAXIMUM, C.IMPALE) for h in hits) and det.get("family") != C.FIREARM:
            lines.append(render("cb_note_fight_back", lang))
    imp_line = assumed_line(det, lang)
    if imp_line is not None and n_hit:
        lines.append(imp_line)
    ammo = det.get("ammo")
    if ammo == "uncounted":
        lines.append(render("fx18p_uncounted", lang))
    elif ammo == "hand":
        lines.append(render("sw_d_shots_ammo_hand", lang, used=det.get("fired", 0)))
    elif ammo == "list":
        lines.append(render("b15a_list_no_count", lang, weapon=d.weapon_name))

    lines.append(render("b15l_shots_foot", lang))       # Luck on each shot, from the button
    lines += _applied_hit_lines(det, lang)
    return lines


def _ignored_lines(d: C.Damage, lang: str) -> List[str]:
    """(Pulp Cthulhu p. 61): a shot's or a volley's fumble or jam ignored with Luck: the roll still
    misses; a jam no longer stops the set, but what it stopped was not fired and took no rounds (ours: the bot fires
    nothing afterwards; the player fires them with a new /check while the round allows)."""
    out = []
    for v in d.detail.get("volleys") or ():
        if v.get("roll_id") not in d.ignored:
            continue
        auto, left = bool(d.detail.get("auto")), 0
        if v.get("malfunction") and d.detail.get("stopped"):
            left = int(d.detail["stopped"]) - (int(v.get("bullets") or 0) if auto else 1)
            key = ("b15l_ignored_jam_auto" if auto else "b15l_ignored_jam_shots") if left > 0 else "b15l_ignored_jam"
        else:
            key = "b15l_ignored_jam" if v.get("malfunction") else "b15l_ignored_fumble"
        if key == "b15l_ignored_jam_shots" and left == 1:
            key += "_1"
        what = render("b15l_what_volley" if auto else "b15l_what_shot", lang, n=v["n"])
        out.append(render(key, lang, n=v["n"], left=left, what=what))
    return out


def hit_armours(d: C.Damage) -> list:
    """The typed armour of each hit: the armour it was applied with (stored at its Apply), else
    the post's armour now."""
    applied = d.detail.get("applied_hits") or {}
    out = []
    for n in range(1, len(d.hits) + 1):
        v = applied.get(str(n))
        out.append(v[2] if isinstance(v, list) and len(v) > 2 else d.armour)
    return out


def _applied_hit_lines(det: dict, lang: str) -> List[str]:
    """On a several-shots post applied hit by hit, which shot went to whom so far."""
    applied = det.get("applied_hits") or {}
    if not applied:
        return []
    hits = det.get("hits") or []
    parts = [render("fx13c_applied_one", lang, shot=hits[int(n) - 1].get("shot", n) if int(n) <= len(hits) else n,
                    name=v[1]) for n, v in sorted(applied.items(), key=lambda kv: int(kv[0]))]
    return [render("fx13c_applied_hits", lang, list=" · ".join(parts))]
