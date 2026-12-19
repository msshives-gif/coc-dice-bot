"""Sweep K: a Keeper changes one skill or characteristic of a participant (`/keeper change`, the Console's Change sheet).

The change goes through the very writers the player's own sheet edit uses (InvestigatorService.set_characteristics and
set_skill), so everything that follows a value follows it the same way: hit points and magic points stay within a
lowered maximum, the derived values (damage bonus, Build, MOV, Dodge and Language (Own) bases) follow the
characteristics, and a higher Cthulhu Mythos lowers maximum Sanity (99 less Cthulhu Mythos) and current Sanity with it
when it is above the new maximum. The writer logs the change in the campaign's history; this module marks that line as
the Keeper's (its own kind, the reason kept). A Keeper's change is not reverted from History: running the command
again with the old value corrects it (said in the post).

`value`: `60` sets, `+5` / `-3` change. A result outside the allowed range is refused in words, nothing written:
characteristics 0 to 99, skills 0 to 200, Cthulhu Mythos 0 to 99 (the sheet's own limits).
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

    def get(self, actor_id: object, investigator_id: int, include_archived: bool = True) -> Investigator:
        return super().get(self._owner, investigator_id, include_archived)


@dataclass(frozen=True)
class KeeperChange:
    campaign_id: int
    campaign_name: str
    investigator_id: int
    name: str
    kind: str                       # "char" | "skill"
    key: str                        # STR..EDU, or a skill key
    old: int
    new: int
    asked: Optional[int]            # the signed change typed (+5), None for a value set
    reason: Optional[str]
    follows: Tuple[Tuple[str, object, object], ...] = field(default_factory=tuple)   # (what, before, after)
    # fix run FX13K, K-6: the current HP, MP and SAN the change lowered, each written as its own history line
    # (field, history event id); K-2: the change left Sanity at 0 and Permanently insane was set now
    lines: Tuple[Tuple[str, int], ...] = field(default_factory=tuple)
    permanent: bool = False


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


def keeper_change(conn: sqlite3.Connection, actor_id: object, campaign_id: int, investigator_id: int, what: object,
                  value: object, reason: Optional[str] = None) -> KeeperChange:
    from cocbot.db import repo_investigators as repo
    from cocbot.occupations.service import skill_bases
    svc = CampaignService(conn)
    entry = svc.entry(actor_id, campaign_id, investigator_id)        # Keeper roles; an active participant
    camp = svc.require_keeper(actor_id, campaign_id)
    clean = svc._clean_reason(reason)
    inv = entry.investigator
    kind, key = _target(conn, what)
    relative, n = parse_value(value)
    if kind == "char":
        old = inv.characteristics.get(key)
        if old is None:
            raise InvalidState(Msg("sw_k_kc_blank", what=key))
        lo, hi = CHAR_RANGE
        shown = key
    else:
        from cocbot.characters.service import SKILL_MAX, SKILL_MIN
        bases = skill_bases(conn, inv)
        old = int(inv.skills[key]) if key in inv.skills else int(
            bases[key] if bases.get(key) is not None else _new_spec_base(conn, what, key))
        lo, hi = SKILL_MIN, (MYTHOS_MAX if key == "cthulhu_mythos" else SKILL_MAX)
        shown = key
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
            writer.set_characteristics(actor_id, inv.id, {key: new})
        else:
            writer.set_skill(actor_id, inv.id, key, new)
    if kind == "skill":                     # a specialization defined just now: its key, as the line has it
        r = conn.execute("SELECT field FROM campaign_events WHERE event_id>? AND campaign_id=? AND investigator_id=? "
                         "AND kind=? ORDER BY event_id DESC LIMIT 1",
                         (start, int(campaign_id), inv.id, SKILL_EVENT)).fetchone()
        key = r[0] if r is not None and r[0] else key
    after = repo.get(conn, inv.id)
    raised = []
    if kind == "char" and key in _BASE_OF and new > old:
        # fix run FX13K, K-7: a trained Dodge or Language (Own) below the base the higher DEX or EDU gives rises to it,
        # so the sheet and a check use the same value (ours)
        skill = _BASE_OF[key]
        stored, base_now = after.skills.get(skill), skill_bases(conn, after).get(skill)
        if stored is not None and base_now is not None and int(stored) < int(base_now):
            with as_keeper(clean):
                writer.set_skill(actor_id, inv.id, skill, int(base_now))
            raised.append((f"fx13k_f_{skill}", int(stored), int(base_now)))
            after = repo.get(conn, inv.id)
    lines, permanent = _write_follows(svc, actor_id, campaign_id, before, after, kind, key, old, new)
    return KeeperChange(campaign_id, camp.name, inv.id, inv.name, kind, key, old, new, n if relative else None,
                        clean, tuple(_follows(conn, before, after)) + tuple(raised), lines, permanent)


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
                   after: Investigator, kind: str, key: str, old: int, new: int
                   ) -> Tuple[Tuple[Tuple[str, int], ...], bool]:
    """Fix run FX13K, K-6: each stored current HP, MP or SAN the change lowered (to a lower maximum) is an ordinary
    history line of the campaign with the Keeper's change as its reason, so History reverts it like any other (HP and
    MP: a resource line; SAN: service.SAN_OUTSIDE_DAY, not a loss of the game day: no horror lowered it, ours). K-2:
    Sanity left at 0 holds Permanently insane (Keeper Rulebook p. 156), set here once."""
    from cocbot.campaigns.service import SAN_OUTSIDE_DAY
    from cocbot.i18n import render, skill_names
    conn = svc.conn
    what = key if kind == "char" else skill_names(conn, "en").get(key, key)
    reason = render("fx13k_kc_reason", "en", what=what, old=old, new=new)[:200]
    out: List[Tuple[str, int]] = []
    permanent = False
    with svc._tx():
        for fld in ("hp", "mp", "san"):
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


__all__ = ["CHAR_EVENT", "KeeperChange", "SKILL_EVENT", "keeper_change", "parse_value"]
