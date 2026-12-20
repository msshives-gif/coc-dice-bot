"""Sweep K: a Keeper changes one skill or characteristic of a participant (`/keeper change`, the Console's Change sheet).

The change goes through the very writers the player's own sheet edit uses (InvestigatorService.set_characteristics and
set_skill), so everything that follows a value follows it the same way: hit points and magic points stay within a
lowered maximum, the derived values (damage bonus, Build, MOV, Dodge and Language (Own) bases) follow the
characteristics, and a higher Cthulhu Mythos lowers maximum Sanity (99 less Cthulhu Mythos) and current Sanity with it
when it is above the new maximum. The writer logs the change in the campaign's history; this module marks that line as
the Keeper's (its own kind, the reason kept). Talent changes are reversible. For skills and characteristics, running the command
again with the old value corrects it (said in the post).

`value`: `60` sets, `+5` / `-3` change. A result outside the allowed range is refused in words, nothing written:
characteristics 0 to 99 (POW and SIZ to 200: batch 16 N-3), skills 0 to 200, Cthulhu Mythos 0 to 99 (the sheet's own
limits).
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from cocbot.campaigns.service import KEEPER_ROLES, CampaignService
from cocbot.characters.models import CHAR_COLUMNS, Investigator
from cocbot.characters.service import InvalidState, InvestigatorService, NotFound, ValidationError
from cocbot.i18n import Msg

CHAR_EVENT, SKILL_EVENT = "sw_k_keeper_char", "sw_k_keeper_skill"
_VALUE = re.compile(r"^([+-]?)\s*(\d{1,4})$")
CHAR_RANGE = (0, 99)
MYTHOS_MAX = 99


class _AsOwner(InvestigatorService):
    """The player's writers, run for a Keeper: the ownership check finds the investigator's owner (the Keeper's
    authority is checked first, CampaignService.entry), and the history line names the Keeper."""

    def __init__(self, conn: sqlite3.Connection, owner: str):
        super().__init__(conn)
        self._owner = owner
        self.skill_warning: Optional[Msg] = None

    def _restricted_raise(self, why: Msg) -> None:
        self.skill_warning = why

    def get(self, actor_id: object, investigator_id: int, include_archived: bool = True) -> Investigator:
        return super().get(self._owner, investigator_id, include_archived)


@dataclass(frozen=True)
class KeeperChange:
    campaign_id: int
    campaign_name: str
    investigator_id: int
    name: str
    kind: str                       # "char" | "skill" | "belief" | "power" | "talent"
    key: str                        # STR..EDU, or a skill key
    old: Optional[int | str]
    new: int | str
    asked: Optional[int]            # the signed change typed (+5), None for a value set
    reason: Optional[str]
    follows: Tuple[Tuple[str, object, object], ...] = field(default_factory=tuple)   # (what, before, after)
    # fix run FX13K, K-6: the current HP, MP and SAN the change lowered, each written as its own history line
    # (field, history event id); K-2: the change left Sanity at 0 and Permanently insane was set now
    lines: Tuple[Tuple[str, int], ...] = field(default_factory=tuple)
    permanent: bool = False
    # closing sweep P, P-2: the change left CON at 0 (dead, Keeper Rulebook p. 37); the Dead mark was set now
    con_zero: bool = False
    dead_set: bool = False
    hardened: bool = False          # batch 16 N-4: the change made the hero Mythos Hardened (cocbot.campaigns.hardened)
    skill_warning: Optional[Msg] = None


@dataclass(frozen=True)
class SheetFollow:
    """Closing sweep P, P-1: what followed one sheet change of an investigator playing in a campaign, whoever made it
    (the player's own writers, or a Keeper's change): a trained Dodge or Language (Own) raised to its new base, each
    current HP, MP or SAN the change lowered (with its own history line), Permanently insane at Sanity 0, and Dead at
    CON 0."""
    campaign_id: int
    raised: Tuple[Tuple[str, int, int], ...] = ()       # (skill key, old, new)
    lowered: Tuple[Tuple[str, int, int, int], ...] = ()  # (hp | mp | san, before, after, history event id)
    permanent: bool = False
    con_zero: bool = False
    dead_set: bool = False
    hardened: bool = False          # batch 16 N-4: Mythos Hardened set now (Cthulhu Mythos above Sanity)

    @property
    def empty(self) -> bool:
        return not (self.raised or self.lowered or self.permanent or self.con_zero or self.hardened)


def parse_value(text: object) -> Tuple[bool, int]:
    """(relative, number) of `60`, `+5`, `-3`."""
    t = str(text or "").strip().replace(" ", "")
    m = _VALUE.match(t)
    if not m:
        raise ValidationError(Msg("sw_k_kc_value", text=t[:40]))
    n = int(m.group(2))
    return bool(m.group(1)), (-n if m.group(1) == "-" else n)


def _target(conn: sqlite3.Connection, text: object) -> Tuple[str, str]:
    """("char", STR..EDU) or ("skill", key) for what the Keeper typed; refused for anything else."""
    from cocbot.characters.check_target import stat_key_for
    from cocbot.db.repo_skill_defs import resolve_skill
    raw = " ".join(str(text or "").split())
    low = raw.lower()
    if low in ("hp", "mp", "hit points", "magic points", "生命值", "魔法值"):
        raise ValidationError(Msg("sw_k_kc_use_adjust", what=raw[:40]))
    stat = stat_key_for(raw)
    if stat in ("LUCK", "SAN"):
        raise ValidationError(Msg("sw_k_kc_use_adjust", what=raw[:40]))
    if stat in CHAR_COLUMNS:
        return "char", stat
    sd = resolve_skill(raw, conn=conn)
    if sd is not None:
        return "skill", sd.key
    from cocbot import specializations as specs
    parsed = specs.parse_name(conn, raw)
    if parsed is not None:
        return "skill", raw                 # a specialization not defined yet: the writer defines it
    raise NotFound(Msg("sw_k_kc_unknown", text=raw[:80]))


def _follows(conn: sqlite3.Connection, before: Investigator, after: Investigator) -> List[Tuple[str, object, object]]:
    """What moved with the change: maxima, current values, the derived values, Dodge and Language (Own) bases when the
    skill is not trained."""
    from cocbot.occupations.service import skill_bases
    a, b = before.derived(), after.derived()
    out: List[Tuple[str, object, object]] = []
    for what, x, y in (("hp_max", a.hp_max, b.hp_max), ("hp", before.hp, after.hp),
                       ("mp_max", a.mp_max, b.mp_max), ("mp", before.mp, after.mp),
                       ("san_max", a.san_max, b.san_max), ("san", before.san, after.san),
                       ("db", a.damage_bonus, b.damage_bonus), ("build", a.build, b.build), ("mov", a.mov, b.mov)):
        if x != y:
            out.append((what, x, y))
    old_b, new_b = skill_bases(conn, before), skill_bases(conn, after)
    for key in ("dodge", "language_own"):
        if key not in after.skills and old_b.get(key) != new_b.get(key):
            out.append((key, old_b.get(key), new_b.get(key)))
    return out


def change_snapshot(conn, inv):
    """The field is free text, so its identity isn't known until submission."""
    from cocbot.db import repo_investigators as repo
    from cocbot.occupations.service import skill_bases
    return dict(char=inv.characteristics, skill={**skill_bases(conn, inv), **inv.skills},
                believer=inv.believer, talents={k: [kind, source, note] for k, kind, source, note
                                               in repo.load_talents(conn, inv.id)})


def keeper_change(conn: sqlite3.Connection, actor_id: object, campaign_id: int, investigator_id: int, what: object,
                  value: object, reason: Optional[str] = None, *, quiet=False, seen=None) -> KeeperChange:
    from cocbot.db.sheet_outbox import typed
    typed(reason, quiet)
    from cocbot.pulp.one_tx import one_tx
    with one_tx(conn) as tx:
        return _keeper_change(tx, actor_id, campaign_id, investigator_id, what, value, reason, seen)


def _keeper_change(conn, actor_id, campaign_id, investigator_id, what, value, reason, seen=None) -> KeeperChange:
    from cocbot.db import repo_investigators as repo
    from cocbot.occupations.service import skill_bases
    svc = CampaignService(conn)
    entry = svc.entry(actor_id, campaign_id, investigator_id)        # Keeper roles; an active participant
    camp = svc.require_keeper(actor_id, campaign_id)
    clean = svc._clean_reason(reason)
    inv = entry.investigator

    def changed(now):
        raise InvalidState(Msg("fxcc_changed", field=str(what)[:80], now=now))

    def guard_talent(key):
        if seen is not None:
            now = change_snapshot(conn, inv)["talents"].get(key)
            if now != seen["talents"].get(key):
                from cocbot.ui.pulp_text import talent_display
                changed(talent_display(next(t for t in inv.talents if t == key)) if now else "—")

    if str(what).strip().casefold() in ("believer", "belief", "信徒", "神话信徒"):
        from cocbot.campaigns.belief import correct
        if seen is not None and inv.believer != seen["believer"]:
            changed(Msg("fx17c3_believer" if inv.believer else "fx17c3_nonbeliever"))
        return correct(conn, actor_id, campaign_id, investigator_id, value, clean)
    if inv.is_pulp:
        from cocbot.campaigns import keeper_talents
        talent = keeper_talents.target(conn, what)
        if talent:
            guard_talent(talent)
            return keeper_talents.change(svc, actor_id, camp, inv, talent, value, clean)
    if str(what).strip().casefold() in ("psychic power", "psychic_power", "灵能", "超能力"):
        from cocbot.characters.service import touch
        from cocbot.pulp.psychic_points import TALENT, chosen, leaving_power
        from cocbot.pulp.service import PulpService
        from cocbot.ui.pulp_text import talent_display
        guard_talent(TALENT)
        _, power = _target(conn, value)
        if TALENT not in inv.talents:
            raise InvalidState(Msg("talent_not_held", key=Msg("fx17w_psychic")))
        if power not in PulpService(conn).choice_options(TALENT, inv.id):
            raise ValidationError(Msg("hc_choice_not_offered", talent=Msg("fx17w_psychic")))
        old = chosen(inv.talents)
        touch(conn, inv.id)
        repo.set_talent_note(conn, inv.id, TALENT, power)

        def shown(hero):
            return talent_display(next(t for t in hero.talents if t == TALENT))

        svc._log(campaign_id, actor_id, "pulp_talent_choice", inv.id, "talent",
                 shown(inv), shown(repo.get(conn, inv.id)), clean)
        warning = Msg("fx17w_funded", skill=old) if leaving_power(inv, power) else None
        return KeeperChange(campaign_id, camp.name, inv.id, inv.name, "power", TALENT, old, power, None,
                            clean, skill_warning=warning)
    kind, key = _target(conn, what)
    relative, n = parse_value(value)
    if kind == "char":
        old = inv.characteristics.get(key)
        if old is None:
            raise InvalidState(Msg("sw_k_kc_blank", what=key))
        lo, hi = CHAR_RANGE
        from cocbot.mechanics.generation import characteristic_max
        hi = characteristic_max(key, True)      # batch 16 N-3: POW and SIZ above 99 (Keeper Rulebook p. 37)
        shown = key
    else:
        from cocbot.characters.service import SKILL_MAX, SKILL_MIN
        bases = skill_bases(conn, inv)
        old = int(inv.skills[key]) if key in inv.skills else int(
            bases[key] if bases.get(key) is not None else _new_spec_base(conn, what, key))
        lo, hi = SKILL_MIN, (MYTHOS_MAX if key == "cthulhu_mythos" else SKILL_MAX)
        shown = key
    if seen is not None and not relative:
        previous = seen[kind].get(key)
        if previous is None and kind == "skill":
            previous = _new_spec_base(conn, what, key)
        if previous != old:
            changed(old)
    new = old + n if relative else n
    if not lo <= new <= hi:
        raise ValidationError(Msg("sw_k_kc_range", skill=shown, lo=lo, hi=hi, new=new, old=old))
    if new == old:
        raise InvalidState(Msg("sw_k_kc_same", skill=shown, value=old))
    before = repo.get(conn, inv.id)
    start = conn.execute("SELECT COALESCE(MAX(event_id), 0) FROM campaign_events").fetchone()[0]
    writer = _AsOwner(conn, before.owner_user_id)
    from cocbot.campaigns.sheet_log import as_keeper
    with as_keeper(clean):                  # the writer's history line is the Keeper's, with the reason
        if kind == "char":
            from cocbot.i18n import render
            writer.hp_reason = render("fx13k_kc_reason", "en", what=key, old=old, new=new)[:200]
            writer.set_characteristics(actor_id, inv.id, {key: new})
        else:
            writer.set_skill(actor_id, inv.id, key, new)
    if kind == "skill":                     # a specialization defined just now: its key, as the line has it
        r = conn.execute("SELECT field FROM campaign_events WHERE event_id>? AND campaign_id=? AND investigator_id=? "
                         "AND kind=? ORDER BY event_id DESC LIMIT 1",
                         (start, int(campaign_id), inv.id, SKILL_EVENT)).fetchone()
        key = r[0] if r is not None and r[0] else key
    from cocbot.i18n import render, skill_names
    what_en = key if kind == "char" else skill_names(conn, "en").get(key, key)
    with as_keeper(clean):                  # a base raised by the follow-up is the Keeper's line too
        fol = follow_change(conn, actor_id, campaign_id, writer, before,
                            render("fx13k_kc_reason", "en", what=what_en, old=old, new=new)[:200])
    after = repo.get(conn, inv.id)
    raised = [(f"fx13k_f_{s}", a, b) for s, a, b in fol.raised]
    if fol.con_zero:                        # closing sweep P, P-2: said in the post's follow lines
        raised.append(("cs_p_dead_set" if fol.dead_set else "cs_p_dead_held", "—", "💀"))
    return KeeperChange(campaign_id, camp.name, inv.id, inv.name, kind, key, old, new, n if relative else None,
                        clean, tuple(_follows(conn, before, after)) + tuple(raised),
                        tuple((f, ev) for f, _, _, ev in fol.lowered), fol.permanent, fol.con_zero, fol.dead_set,
                        fol.hardened, writer.skill_warning)


def follow_change(conn: sqlite3.Connection, actor_id: object, campaign_id: int, writer: InvestigatorService,
                  before: Investigator, reason: str) -> SheetFollow:
    """Closing sweep P, P-1: after a sheet writer changed `before` (a finished investigator playing in campaign_id),
    write what follows it. FX13K, K-7: a trained Dodge or Language (Own) below the base a higher DEX or EDU gives rises
    to it, so the sheet and a check use the same value (ours). K-6 and K-2: _write_follows. P-2: CON brought to 0 is
    death (Keeper Rulebook p. 37): the participant holds the Dead mark the wound rules use (set once; the Keeper
    removes it on the Console when the change was a mistake, ours)."""
    from cocbot.campaigns.sheet_log import followed
    from cocbot.db import repo_investigators as repo
    from cocbot.occupations.service import skill_bases
    after = repo.get(conn, before.id)
    hp = getattr(writer, "hp_receipt", None)
    raised: List[Tuple[str, int, int]] = []
    for char, skill in _BASE_OF.items():
        was, now = before.characteristics.get(char), after.characteristics.get(char)
        if was is None or now is None or int(now) <= int(was):
            continue
        stored, base_now = after.skills.get(skill), skill_bases(conn, after).get(skill)
        if stored is not None and base_now is not None and int(stored) < int(base_now):
            with followed():
                writer.set_skill(actor_id, before.id, skill, int(base_now))
            raised.append((skill, int(stored), int(base_now)))
            after = repo.get(conn, before.id)
    svc = CampaignService(conn)
    lines, permanent = _write_follows(svc, actor_id, campaign_id, before, after, reason)
    lowered = tuple((f, int(getattr(before, f"{f}_current")), int(getattr(after, f"{f}_current")), ev)
                    for f, ev in lines)
    if hp and hp.event:
        lowered = (("hp", hp.old, hp.new, hp.event), *lowered)
    con_zero = dead_set = False
    was, now = before.characteristics.get("CON"), after.characteristics.get("CON")
    if now is not None and int(now) <= 0 and (was is None or int(was) > 0):
        from cocbot.pulp import states as S
        con_zero = True
        with svc._tx():                     # fix run FXCLP, P-1: the killing hit's writer (Dead in place of Dying)
            dead_set = S.dead_added(S.con_zero_dead(svc, campaign_id, before.id, actor_id)) is not None
    from cocbot.campaigns import hardened as H      # batch 16 N-4: a Mythos gain, or Sanity lowered with the maximum
    hard = H.check_tx(conn, campaign_id, before.id, actor_id)
    return SheetFollow(int(campaign_id), tuple(raised), lowered, permanent, con_zero, dead_set, hard)


def follow_lines(conn: sqlite3.Connection, fol: Optional[SheetFollow], name: str, lang: str) -> List[str]:
    """Closing sweep P, P-1: the lines a player's own sheet edit adds to its reply (nothing when nothing followed)."""
    from cocbot.i18n import render
    if fol is None or fol.empty:
        return []
    from cocbot.ui.keeper_text import resource_name
    out = [render("cs_p_follow_head", lang, name=name)]
    for skill, a, b in fol.raised:
        out.append("• " + render("sw_k_kc_follow", lang, what=render(f"fx13k_f_{skill}", lang), old=a, new=b))
    for f, a, b, ev in fol.lowered:
        out.append("• " + render("cs_p_follow_lowered", lang, what=resource_name(f, lang), old=a, new=b, ev=ev))
    if fol.permanent:
        out.append(render("fx13k_kc_permanent", lang, name=name))
        if CampaignService(conn).channel_rules(fol.campaign_id)[1].ruleset == "pulp":
            out.append(render("fx18z_blaze", lang))
    if fol.con_zero:
        out.append(render("cs_p_dead_said" if fol.dead_set else "cs_p_dead_held_said", lang, name=name))
    if fol.hardened:                        # batch 16 N-4
        out.append(render("b16n_hardened_set", lang, name=name))
    if fol.lowered:
        out.append(render("cs_p_follow_hint", lang))
    return out


_BASE_OF = {"DEX": "dodge", "EDU": "language_own"}


def _new_spec_base(conn: sqlite3.Connection, what: object, key: str) -> int:
    """Fix run FX13K, K-9: the base a specialization not defined yet would get (its family's, or the fixed base of a
    custom skill), as the writer defines it (specializations.ensure); 0 when it has none."""
    from cocbot import specializations as specs
    parsed = specs.parse_name(conn, " ".join(str(what or "").split()))
    if parsed is None:
        return 0
    parent = parsed[0]
    if parent in specs.TYPED_BASE:
        return int(specs.TYPED_BASE[parent] or 0)
    r = conn.execute("SELECT base FROM skill_defs WHERE key=?", (parent,)).fetchone()
    try:
        return int(r[0]) if r is not None and r[0] is not None else 0
    except (TypeError, ValueError):
        return 0


def _write_follows(svc: CampaignService, actor_id: object, campaign_id: int, before: Investigator,
                   after: Investigator, reason: str) -> Tuple[Tuple[Tuple[str, int], ...], bool]:
    """Fix run FX13K, K-6: each stored current HP, MP or SAN the change lowered (to a lower maximum) is an ordinary
    history line of the campaign with the change as its reason (the Keeper's, or the player's own: closing sweep P), so History reverts it like any other (HP and
    MP: a resource line; SAN: service.SAN_OUTSIDE_DAY, not a loss of the game day: no horror lowered it, ours). K-2:
    Sanity left at 0 holds Permanently insane (Keeper Rulebook p. 156), set here once."""
    from cocbot.campaigns.service import SAN_OUTSIDE_DAY
    from cocbot.i18n import render
    out: List[Tuple[str, int]] = []
    permanent = False
    with svc._tx():
        for fld in ("mp", "san"):
            b, a = getattr(before, f"{fld}_current"), getattr(after, f"{fld}_current")
            if b is None or a is None or int(a) == int(b):
                continue
            ev = svc._log(campaign_id, actor_id, SAN_OUTSIDE_DAY if fld == "san" else "resource", after.id, fld,
                          int(b), int(a), reason)
            out.append((fld, ev))
        san_line = next((ev for f, ev in out if f == "san"), None)
        if san_line is not None and after.san is not None and int(after.san) <= 0:
            from cocbot.campaigns import sanity_day
            permanent = not sanity_day._set(svc, actor_id, campaign_id, after.id, sanity_day.PERMANENT,
                                            render("s2_cond_permanent", "en"), san_line, True).held
    return tuple(out), permanent


__all__ = ["CHAR_EVENT", "KeeperChange", "SKILL_EVENT", "SheetFollow", "follow_change", "follow_lines", "keeper_change",
           "parse_value"]
