"""Roll sets of shots and automatic fire and store their damage."""
from __future__ import annotations

from typing import Optional

from cocbot import combat as C
from cocbot.characters.service import InvalidState
from cocbot.i18n import Msg, render
from cocbot.rolls.check_run import args_pick
from cocbot.rolls.outcome import outcome


def auto_fire_roll(conn, user_id: object, guild_id, channel_id, args, lang: str, request_id: object, *, keeper_picked=False):
    """The volleys of /check bullets as recorded rolls, the damage of every bullet that hit and the ammo taken off, in
    one transaction keyed to the request (a replay returns what it stored). Returns (Damage, plan, new)."""
    from cocbot.skill_names import specialization_title
    from cocbot.campaigns.checks import plan_check
    from cocbot.pulp.roll_talents import RollTalentService
    import dataclasses
    from cocbot.pulp import runs as RUNS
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
    pick = args_pick(conn, plan, args, lang)             # the weapon picked before the volleys
    weapon = pick.weapon() if pick is not None else None
    if (weapon is None and target.key not in C.AUTO_SKILLS) or \
            (weapon is not None and not C.automatic(weapon.skill_key, weapon.attacks)):
        from cocbot.i18n import skill_names                   # the skill named in each language
        zh = skill_names(conn, "zh").get(target.key) if target.key else None
        raise InvalidState(Msg("cb_auto_not_auto", skill={"en": target.label, "zh": zh or target.label}))
    from cocbot.combat_skill import AUTO, switched
    plan = switched(conn, plan, pick, AUTO, user_id, guild_id, channel_id, lang, args.hidden)
    target = plan.target
    run_open = _run_declared(conn, plan, args, "b16t_auto_no_declare", keeper_picked)
    bullets = int(args.bullets)
    mode = C.auto_fire_mode(bullets, target.value, weapon.attacks if weapon else None,
                            weapon.skill_key if weapon else target.key, picked=weapon is not None)
    if mode is None:                                     # a burst's size, a volley's 3 at least
        raise InvalidState(auto_refusal(conn, target, weapon, bullets))
    targets, yards, size = args.targets, args.yards, args.volley
    if yards < 0 or (yards and targets < 2):
        raise InvalidState(Msg("fx18a_options"))
    if mode == "burst" and (targets != 1 or size is not None):
        raise InvalidState(Msg("fx18a_burst"))
    if size is not None and not C.MIN_VOLLEY <= size <= C.volley_size(target.value):
        raise InvalidState(Msg("fx18a_size", size=C.volley_size(target.value)))
    bp, difficulty = C.band_dice(args.range, args.bonus_penalty, args.difficulty, pick=pick)
    try:
        plan_v = C.volleys(bullets, target.value, bp, difficulty, burst=mode == "burst", targets=targets, size=size)
    except ValueError:
        raise InvalidState(Msg("fx18a_split", bullets=bullets, targets=targets, size=size or C.volley_size(target.value)))
    from cocbot.combat_ammo import EmptyGun, counted, spend_ammo
    got = counted(conn, inv.id, pick, target.key)        # a count kept on the sheet
    live, ammo = got if got is not None else (None, None)
    if ammo is not None and ammo <= 0:                   # refused before anything is rolled, with Reload
        raise EmptyGun(inv.id, live.id, live.name, live.ammo_capacity, getattr(pick, "listed", False))
    if ammo is not None and bullets + yards > ammo:
        raise InvalidState(Msg("cb_ammo_short", weapon=weapon.name, ammo=ammo, bullets=bullets + yards))
    alts = C.parse_formula(weapon.damage) if weapon is not None else None
    terms = C.band_formula(alts, args.range or None)[0] if alts else None
    imp, imp_src, imp_row = C.impales_why(fam, pick.skill if weapon else target.key, weapon.name if weapon else "",
                                          weapon.impales if weapon else None, weapon.damage if weapon else None,
                                          ruleset=plan.rules.ruleset)
    svc = RollTalentService(conn)
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        volleys_out, hits, fired, stopped, extreme_any, hit_count = [], [], 0, 0, False, 0
        wasted = 0
        if targets > 1:
            per_gap, extra_yards = divmod(yards, targets - 1)
        first_roll, set_run = None, None
        talents_on = args.talents is not False          # talents:False holds for automatic fire too
        for v in plan_v:
            # (Keeper Rulebook p. 116): the bonus dice the roll will get (a talent's, a run's) cancel
            # this volley's penalty dice before what is left past two raises the difficulty
            opening = run_open if first_roll is None or run_open == "insane_appearance" else None
            extra = svc.extra_dice(plan, talents_on, opening, set_run)
            net, diff = C.volley_dice(v.number - 1, bp + extra, difficulty)
            v = dataclasses.replace(v, bonus_penalty=net, difficulty=diff)
            row = {"n": v.number, "bullets": v.bullets, "bp": v.bonus_penalty, "difficulty": v.difficulty}
            if targets > 1:
                row["target"] = v.target
                # Only the total gap is known. Share it evenly, extra yards first. A jam stops later crossings.
                crossed = (v.target - 1) * per_gap + min(v.target - 1, extra_yards)
                row["gap"] = crossed - wasted
                fired += row["gap"]
                wasted = crossed
            raw_net = bp + extra - (v.number - 1)
            if raw_net != net:
                row["limit"] = "fx18w_volley" if raw_net < 0 else "fx18w_cap"
            if v.difficulty is None:            # fired, but past Extreme it cannot hit
                row["not_rolled"] = True
                fired += v.bullets
                volleys_out.append(row)
                continue
            # a Critical volley is rolled as Extreme and hits only on a critical (p. 116)
            roll = svc.roll_auto(plan, user_id, guild_id=guild_id, channel_id=channel_id,
                                 bonus_penalty=v.bonus_penalty - extra, talents_on=talents_on,
                                 difficulty="extreme" if v.difficulty == "critical" else v.difficulty, pick=pick,
                                 rounds=False,        # the volleys' rounds come off below, together
                                 open_run=opening, set_run=set_run)
            set_run = set_run if set_run is not None else RUNS.set_run_of(conn, roll.id)
            if args.range:
                conn.execute("INSERT OR IGNORE INTO combat_ranges (roll_id, band) VALUES (?, ?)", (roll.id, args.range))
            first_roll = first_roll if first_roll is not None else roll.id
            result = outcome(roll, critical_required=v.difficulty == "critical")
            row.update(roll_id=roll.id, natural=roll.natural, level=result.rolled.name,
                       candidates=roll.dice.get("candidates") or [], bp=roll.bonus_penalty)
            if v.difficulty == "critical":      # a critical by the campaign's range (Keeper Rulebook p. 116)
                row["crit"] = int(roll.rules.critical_max)
            if result.malfunction:
                row["malfunction"] = True
                row["hits"], row["impales"] = 0, 0
                volleys_out.append(row)
                stopped = sum(x.bullets for x in plan_v if x.number >= v.number)     # the jammed volley's too
                break
            fired += v.bullets
            extreme = result.extreme
            if result.fumble:
                row["fumble"] = True
            RUNS.describe_set_roll(conn, roll, row, result)
            n_hit, n_imp = C.volley_hits(v.bullets, result.passed, extreme, v.difficulty, roll.natural)
            if not imp:
                n_imp = 0
            row["hits"], row["impales"] = n_hit, n_imp
            extreme_any = extreme_any or (n_hit and extreme)
            hit_count += n_hit
            if terms is not None:
                for i in range(n_hit):          # tagged by volley, so Luck re-settles one volley
                    hits.append(dict(C.roll_hit(terms, [], C.IMPALE if i < n_imp else C.NORMAL), volley=v.number))
            volleys_out.append(row)
        from cocbot.skill_names import skill_name
        detail = {"auto": True, "hero": inv.name, "bullets": bullets, "skill": target.label, "value": target.value,
                  "weapon_skill": pick.skill if pick else None,
                  "long_weapon": bool(pick and pick.long_weapon),
                  "skill_names": {code: skill_name(conn, target.key, code) for code in ("en", "zh")},
                  "base_range": (weapon.range or "") if weapon is not None else "",
                  "size": bullets if mode == "burst" else size or C.volley_size(target.value), "band": args.range or None,
                  **({"targets": targets, "yards": yards, "wasted": wasted} if targets > 1 else {}),
                  "volleys": volleys_out, "hits": hits, "hit_count": hit_count, "fired": fired,
                  "stopped": stopped, "formula": weapon.damage if weapon else "", "extreme_any": bool(extreme_any),
                  "used": C.formula_text(terms) if terms else "", "unreadable": weapon is not None and terms is None,
                  "impales": imp, "family": fam, "imp_src": imp_src,
                  **({"imp_name": [imp_row["match"], imp_row["match_zh"]]} if imp_row else {}),
                  **({"skill_from": pick.skill, "skill_from_names": {code: skill_name(conn, pick.skill, code)
                                                                     for code in ("en", "zh")}}
                     if pick is not None and pick.skill and pick.skill != target.key else {})}
        if weapon is None:
            detail["ammo"] = "hand"
        elif ammo is not None:
            if spend_ammo(conn, live, ammo, fired):
                detail["loaded_one"] = True
            detail["ammo"] = [ammo, ammo - fired]
        else:
            detail["ammo"] = "list" if pick.source == "list" else "hand"    # a list gun keeps no count
        if run_open == "insane_appearance":
            detail["appearance"] = "campaign" if plan.context else "personal"
        _with_run(conn, detail)                          # the run the volleys were part of
        dmg, new = C.store_damage(conn, key, first_roll, user_id, _plan_campaign(plan), inv.id,
                                  weapon.name if weapon else "", detail, commit=False)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return dmg, plan, new


def _run_declared(conn, plan, args, refusal: str, keeper_picked=False) -> Optional[str]:
    """Declare Accuracy or augment the first shot or volley in a run."""
    if not (args.declare and str(args.declare).strip()):
        return None
    from cocbot.pulp import runs as RUNS
    from cocbot.pulp.roll_talents import RollTalentService
    held, _ = RollTalentService(conn).resolve_declare(plan, args.declare, keeper_picked=keeper_picked)
    if not RUNS.run_key(held.talent) and held.talent not in ("insane_skill_augmentation", "insane_appearance"):
        raise InvalidState(Msg(refusal))
    return held.talent


def _with_run(conn, detail: dict) -> None:
    """The set's run, as its post shows it (cocbot.pulp.runs.set_summary), in its detail."""
    from types import SimpleNamespace
    from cocbot.pulp.runs import set_summary
    run = set_summary(conn, SimpleNamespace(detail=detail))
    if run is not None:
        detail["run"] = run
        return
    from cocbot.pulp.runs import left_out           # talents:False on a set while a run stands
    from cocbot.rolls.service import RollService
    first = next((v["roll_id"] for v in detail.get("volleys") or () if v.get("roll_id") is not None), None)
    got = left_out(conn, RollService(conn)._get(int(first))) if first is not None else []
    if got:
        detail["run"] = {"talent": got[0][0].talent_key, "first": got[0][0].first, "left": True,
                         "hero": detail.get("hero") or "?", "dice": [], "end": None}
        if got[0][1] == "waiting":
            detail["run"]["waiting"] = got[0][0].end_roll


def auto_refusal(conn, target, weapon, bullets: int) -> Msg:
    """Why these bullets cannot be fired, naming what can: the weapon's burst, full-auto volleys of 3
    up to the skill's tens digit and the nearest counts they allow (Keeper Rulebook pp. 115, 410)."""
    from cocbot.i18n import skill_names
    bursts, full = C.auto_modes(weapon.skill_key, weapon.attacks) if weapon is not None else ((2, 3), True)
    size = C.volley_size(target.value)
    near = C.nearest_full_auto(bullets, target.value) if full else []

    def allowed(lang: str) -> str:
        parts = []
        if bursts:
            parts.append(render("b16c2_auto_burst", lang, sizes=render("b16c2_or", lang).join(str(b) for b in bursts)))
        if full:
            parts.append(render("b16c2_auto_full" if size > 3 else "b16c2_auto_full_3", lang, size=size, near=render("b16c2_or", lang).join(
                str(b) for b in near) or "—"))
        else:
            parts.append(render("b16c2_auto_no_full", lang))
        return " · ".join(parts)
    zh = skill_names(conn, "zh").get(target.key) if target.key else None
    return Msg("b16c2_auto_refused", bullets=bullets, weapon=weapon.name if weapon is not None else target.label,
               skill={"en": target.label, "zh": zh or target.label}, value=target.value,
               allowed={"en": allowed("en"), "zh": allowed("zh")})


def _plan_campaign(plan) -> Optional[int]:
    """The campaign of a roll planned here, as cocbot.campaigns.standing.roll_campaign reads a stored
    one: None when the roll took no campaign scope (an outsider's roll in a campaign channel is a personal roll)."""
    from cocbot.rolls.service import luck_scope
    return plan.campaign.id if plan.campaign is not None and luck_scope(plan) == "campaign" else None


def shots_roll(conn, user_id: object, guild_id, channel_id, args, lang: str, request_id: object, *, keeper_picked=False):
    """/check shots: several shots in one round with one weapon (Keeper Rulebook p. 113; the attacks value,
    pp. 405-406): each a recorded roll at the dice and difficulty asked (range first), with one penalty die each when
    the weapon's attacks give one (a number in brackets) and the hero has no Rapid Fire for a handgun; a malfunction
    stops the rest; each hit's damage rolled as a single shot's (its own level, impale, the very-long-range rule); the
    rounds fired off a numeric ammo count. One transaction keyed to the request. Returns (Damage, plan, new)."""
    from cocbot.skill_names import specialization_title
    from cocbot.campaigns.checks import plan_check
    from cocbot.combat_pick import live_weapon
    from cocbot.pulp.roll_talents import RollTalentService
    from cocbot.pulp import runs as RUNS
    key = f"shots:{request_id}"
    done = C.damage_by_key(conn, key) if request_id is not None else None
    plan = plan_check(conn, user_id, guild_id, channel_id, args.target_or_skill, hidden=args.hidden)
    plan = specialization_title(conn, plan, lang)
    if done is not None:
        return done, plan, False
    target = plan.target
    inv = target.investigator
    fam = C.family(conn, target.key) if target.kind == "skill" else None
    if inv is None or fam not in C.RANGED:
        raise InvalidState(Msg("sw_d_shots_not_ranged"))
    n = int(args.shots)
    pick = args_pick(conn, plan, args, lang)             # the weapon picked before the shots
    from cocbot.combat_skill import SINGLE, switched     # a machine gun's single shots: Rifle
    plan = switched(conn, plan, pick, SINGLE, user_id, guild_id, channel_id, lang, args.hidden)
    target = plan.target
    weapon = pick.weapon() if pick is not None else None
    if weapon is None:
        raise InvalidState(Msg("b15w_shots_weapon"))
    most, penalty = C.max_shots(weapon.attacks, weapon.skill_key)
    if most < n:
        raise InvalidState(Msg("sw_d_shots_too_many", weapon=weapon.name, attacks=weapon.attacks or "1",
                               most=most, n=n))
    from cocbot.combat_ammo import EmptyGun, ShortGun, counted, spend_ammo
    got = counted(conn, inv.id, pick, target.key)        # a count kept on the sheet
    live, ammo = got if got is not None else (None, None)
    if ammo is not None and ammo <= 0:                   # refused before anything is rolled, with Reload
        raise EmptyGun(inv.id, live.id, live.name, live.ammo_capacity, pick.listed,
                       uses=pick.skill in (C.THROW_SKILL, "demolitions"))
    if ammo is not None and n > ammo:                    # refused with Reload and what can be fired
        raise ShortGun(inv.id, live.id, live.name, live.ammo_capacity, ammo, n, pick.listed)
    penalty = penalty and n > 1                          # one shot alone takes none (K p. 405)
    two_barrels = C.barrels(weapon.attacks, weapon.skill_key) and n > 1
    # (Keeper Rulebook p. 405, Pulp Cthulhu p. 261): a shotgun's two shots, asked whether at
    # one target (no penalty die, both hits to one participant) or at two (the second shot with a penalty die)
    same_target = getattr(args, "same_target", None)
    two_shot = n == 2 and C.shotgun(weapon.skill_key, weapon.attacks, weapon.damage, weapon.name)   # by name
    if two_shot and same_target is None:
        raise TargetsNeeded()
    run_open = _run_declared(conn, plan, args, "b16t_shots_no_declare", keeper_picked)
    second_penalty = False
    if two_shot:
        penalty, two_barrels, second_penalty = False, bool(same_target), not same_target
    rapid, rapid_off = False, None
    if penalty and target.key == "handgun" and "rapid_fire" in tuple(inv.talents or ()):
        # the question every talent use asks (cocbot.combat.talent_off), and /check talents:False
        rapid_off = "switch" if args.talents is False else C.talent_off(conn, inv, plan.rules.ruleset, "rapid_fire")
        rapid = rapid_off is None
    dual = bool(getattr(args, "dual", False))
    if dual:                    # (Pulp Cthulhu p. 71): the option's one die (in args) on every shot
        penalty, second_penalty, rapid, rapid_off = False, False, False, None
    spread = C.spreading_shot(weapon.skill_key or target.key, weapon.damage)
    bp, difficulty = C.band_dice(args.range, args.bonus_penalty, args.difficulty, spread, pick=pick,
                               throw=target.key == C.THROW_SKILL,
                               thrown_weapon=C.thrown_weapon(pick))   # shots have a weapon
    if penalty and not rapid:                            # held to the limit at the roll (roll_auto)
        bp = bp - 1
    alts = C.parse_formula(weapon.damage)
    terms = C.band_formula(alts, args.range or None)[0] if alts else None
    imp, imp_src, imp_row = C.impales_why(fam, pick.skill, weapon.name, weapon.impales, weapon.damage,
                                          ruleset=plan.rules.ruleset)
    share, share_src = C.share_why(fam, terms or [], weapon.name, weapon.db_share, skill=pick.skill)
    bonus = C.db_terms(inv.derived().damage_bonus, share)
    svc = RollTalentService(conn)
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        rows, hits, fired, stopped, first_roll, set_run = [], [], 0, 0, None, None
        for i in range(1, n + 1):
            shot_bp = bp                                 # held to the limit after the talents' dice
            if second_penalty and i == 2:                # the second target's shot
                shot_bp = bp - 1
            roll = svc.roll_auto(plan, user_id, guild_id=guild_id, channel_id=channel_id, bonus_penalty=shot_bp,
                                 difficulty=difficulty, talents_on=args.talents is not False, pick=pick,
                                 rounds=False,        # the shots' rounds come off below, together
                                 open_run=run_open if i == 1 or run_open == "insane_appearance" else None, set_run=set_run)
            set_run = set_run if set_run is not None else RUNS.set_run_of(conn, roll.id)
            if args.range:
                conn.execute("INSERT OR IGNORE INTO combat_ranges (roll_id, band) VALUES (?, ?)", (roll.id, args.range))
            first_roll = first_roll if first_roll is not None else roll.id
            result = outcome(roll)
            row = {"n": i, "roll_id": roll.id, "natural": roll.natural, "level": result.rolled.name,
                   "candidates": roll.dice.get("candidates") or [], "bp": roll.bonus_penalty, "hits": 0}
            if roll.dice.get("capped"):
                row["capped"] = True
            if result.malfunction:
                row["malfunction"] = True
                rows.append(row)
                if fam == C.THROWN:
                    row["thrown"] = True
                    fired += 1
                    stopped = n - i
                else:
                    stopped = n - i + 1                 # the jammed shot does not fire, nor the rest
                break
            fired += 1
            if result.fumble:
                row["fumble"] = True
            RUNS.describe_set_roll(conn, roll, row, result)
            if result.passed:
                extreme = result.extreme
                if extreme and args.range == "very_long" and roll.natural != 1 and not spread:
                    extreme, row["vl"] = False, True
                kind = (C.IMPALE if imp else C.MAXIMUM) if extreme else C.NORMAL
                row["hits"], row["kind"] = 1, kind
                if terms is not None:
                    hit = C.roll_hit(terms, bonus, kind)
                    hit["shot"] = i
                    hits.append(hit)
            rows.append(row)
        from cocbot.skill_names import skill_name
        detail = {"shots": True, "hero": inv.name, "n": n, "skill": target.label, "value": target.value,
                  "weapon_skill": pick.skill,
                  "long_weapon": pick.long_weapon,
                  "skill_names": {code: skill_name(conn, target.key, code) for code in ("en", "zh")},
                  "base_range": weapon.range or "", "band": args.range or None, "penalty": penalty,
                  "rapid_fire": bool(rapid), "volleys": rows, "hits": hits,
                  "barrels": two_barrels, "rapid_off": rapid_off, "malfunction_at": weapon.malfunction,
                  "hit_count": sum(r["hits"] for r in rows), "fired": fired, "stopped": stopped,
                  "formula": weapon.damage or "", "used": C.formula_text(terms) if terms else "",
                  "unreadable": terms is None, "impales": imp, "family": fam, "imp_src": imp_src,
                  "share": share, "share_src": share_src,
                  **({"imp_name": [imp_row["match"], imp_row["match_zh"]]} if imp_row else {}),
                  **({"same_target": bool(same_target)} if two_shot else {}),
                  **({"spread": True} if spread else {}),
                  **({"skill_from": pick.skill, "skill_from_names": {code: skill_name(conn, pick.skill, code)
                                                                     for code in ("en", "zh")}}
                     if pick.skill and pick.skill != target.key else {}),
                  **({"throw": True, "throw_str": (inv.characteristics or {}).get("STR"),
                      "throw_weapon": C.thrown_weapon(pick)}
                     if target.key == C.THROW_SKILL else {}),
                  **({"dual": True, "dual_need": int(target.value) if difficulty == "regular" else
                      int(target.value) // (2 if difficulty == "hard" else 5)} if dual else {})}
        if ammo is not None:
            if spend_ammo(conn, live, ammo, fired):
                detail["loaded_one"] = True
            detail["ammo"] = [ammo, ammo - fired]
        elif pick.skill in (C.THROW_SKILL, "demolitions"):
            detail["ammo"] = "uncounted"
        elif fam in (C.FIREARM, C.BOW):
            lw = live_weapon(conn, inv.id, pick)
            if pick.source == "list":                    # a list gun keeps no count
                detail["ammo"] = "list"
            elif lw is None or lw.ammo_capacity != 1:    # a magazine of 1 keeps none
                detail["ammo"] = "hand"
        if run_open == "insane_appearance":
            detail["appearance"] = "campaign" if plan.context else "personal"
        _with_run(conn, detail)                          # the run the shots were part of
        dmg, new = C.store_damage(conn, key, first_roll, user_id, _plan_campaign(plan), inv.id,
                                  weapon.name, detail, commit=False)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return dmg, plan, new


class TargetsNeeded(Exception):
    """A shotgun's two shots, not yet said to go at one target or at two: nothing is rolled; the
    roller is asked (apps/discord_bot/ammo_views.TargetView) and the shots are made with CheckArgs.same_target set."""
