"""Lane B1: the rest of the paper sheet (migration 112): the ten backstory boxes, the player's story, gear and
possessions, weapons, a portrait (an image URL, never downloaded), and the money that follows from Credit Rating.

Every writer goes through InvestigatorService.writing (ownership, then the screen's revision). None of these is a
change to HP, MP, Sanity or Luck, so none is refused while the investigator plays in a campaign.
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from cocbot.campaigns.sheet_log import log_sheet_change
from cocbot.characters.models import Investigator
from cocbot.characters.service import InvestigatorService, ValidationError
from cocbot.i18n import Msg

# The ten backstory boxes, in the paper sheet's order, and the forms that edit them (two or three boxes each).
BACKSTORY_KEYS = ("description", "ideology", "people", "locations", "possessions", "traits", "injuries",
                  "phobias", "tomes", "encounters")
BACKSTORY_FORMS = (("description", "ideology", "people"), ("locations", "possessions", "traits"),
                   ("injuries", "phobias"), ("tomes", "encounters"))
BOX_MAX = 500          # each box; ten of them fit one embed with their headings
STORY_MAX = 1500
GEAR_MAX = 800
MONEY_MAX = 40
URL_MAX = 500
PRONOUNS_MAX = 40
WEAPONS_MAX = 20       # a select menu lists 25; the Story & gear page shows them all within Discord's limits
WEAPON_NAME_MAX = 40
WEAPON_TEXT_MAX = 20

CREDIT_RATING = "credit_rating"


@dataclass(frozen=True)
class Weapon:
    id: int
    name: str
    skill_key: str
    damage: Optional[str] = None
    attacks: Optional[str] = None
    range: Optional[str] = None
    ammo: Optional[str] = None
    malfunction: Optional[int] = None
    impales: Optional[int] = None          # lane CB: 1 / 0 as the player set it; None: from its skill and name
    db_share: Optional[str] = None         # sweep D: full / half / none from the weapons list; None: name and family
    ammo_capacity: Optional[int] = None    # batch 15, lane A: the magazine's size (None: not given yet)


@dataclass(frozen=True)
class SheetRest:
    backstory: Mapping[str, str] = field(default_factory=dict)
    my_story: Optional[str] = None
    gear: Optional[str] = None
    portrait_url: Optional[str] = None
    cash: Optional[str] = None           # None: from Credit Rating
    assets: Optional[str] = None         # None: from Credit Rating
    weapons: Tuple[Weapon, ...] = ()
    armour: Optional[int] = None         # lane CB: the investigator's own armour points (None: none given)
    key_connection: Optional[str] = None  # sweep P: the backstory box marked as the key connection (a filled one)

    @property
    def backstory_filled(self) -> int:
        return sum(1 for k in BACKSTORY_KEYS if self.backstory.get(k))


@dataclass(frozen=True)
class Money:
    spending: str
    cash: str
    assets: Optional[str]                # None: no assets


def _dollars(n: int) -> str:
    return f"${n:,}"


def money_for(credit_rating: int) -> Money:
    """Spending level, cash and assets for a Credit Rating (Keeper Rulebook p. 47, the 1920s column; Pulp Cthulhu p. 42
    gives the same figures for the 1930s; docs/PULP.md 1.21). The modern-day column is not here."""
    cr = int(credit_rating or 0)
    if cr <= 0:
        return Money("$0.50", "$0.50", None)
    if cr >= 99:
        return Money(_dollars(5000), _dollars(50000), _dollars(5_000_000) + "+")
    for top, spend, cash_x, assets_x in ((9, 2, 1, 10), (49, 10, 2, 50), (89, 50, 5, 500), (98, 250, 20, 2000)):
        if cr <= top:
            return Money(_dollars(spend), _dollars(cr * cash_x), _dollars(cr * assets_x))
    raise AssertionError(cr)          # pragma: no cover


def credit_rating(conn: sqlite3.Connection, inv: Investigator) -> int:
    """The investigator's Credit Rating: its value, else its base."""
    if CREDIT_RATING in inv.skills:
        return int(inv.skills[CREDIT_RATING])
    from cocbot.occupations.service import skill_bases
    return int(skill_bases(conn, inv).get(CREDIT_RATING) or 0)


def skill_values(conn: sqlite3.Connection, inv: Investigator, keys: Sequence[str]) -> Dict[str, int]:
    """The value of each skill: the investigator's own, else the skill's base for it."""
    from cocbot.occupations.service import skill_bases
    bases: Optional[Dict[str, Optional[int]]] = None
    out: Dict[str, int] = {}
    for k in keys:
        if k in inv.skills:
            out[k] = int(inv.skills[k])
            continue
        if bases is None:
            bases = skill_bases(conn, inv)
        out[k] = int(bases.get(k) or 0)
    return out


def load(conn: sqlite3.Connection, investigator_id: int) -> SheetRest:
    r = conn.execute("SELECT backstory, my_story, gear, portrait_url, cash, assets, armour, key_connection FROM "
                     "investigators WHERE investigator_id=?", (int(investigator_id),)).fetchone()
    if r is None:
        return SheetRest()
    try:
        boxes = json.loads(r[0]) if r[0] else {}
    except ValueError:
        boxes = {}
    boxes = {k: str(v) for k, v in boxes.items() if k in BACKSTORY_KEYS and v} if isinstance(boxes, dict) else {}
    key = r[7] if r[7] in boxes else None          # sweep P: a mark on a box emptied since is no mark
    return SheetRest(boxes, r[1], r[2], r[3], r[4], r[5], tuple(load_weapons(conn, investigator_id)), r[6], key)


def load_weapons(conn: sqlite3.Connection, investigator_id: int) -> List[Weapon]:
    rows = conn.execute("SELECT weapon_id, name, skill_key, damage, attacks, weapon_range, ammo, malfunction, impales, "
                        "db_share, ammo_capacity FROM investigator_weapons WHERE investigator_id=? ORDER BY weapon_id",
                        (int(investigator_id),)).fetchall()
    return [Weapon(int(r[0]), r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9], r[10]) for r in rows]


def fellows(conn: sqlite3.Connection, investigator_id: int) -> List[Tuple[str, List[str]]]:
    """For each active campaign the investigator plays in: (campaign name, the other active participants'
    investigator names, in join order)."""
    out: List[Tuple[str, List[str]]] = []
    camps = conn.execute(
        "SELECT c.campaign_id, c.name FROM campaign_investigators ci JOIN campaigns c ON c.campaign_id = ci.campaign_id "
        "WHERE ci.investigator_id=? AND ci.status='active' AND c.status='active' ORDER BY c.campaign_id",
        (int(investigator_id),)).fetchall()
    for cid, name in camps:
        others = [r[0] for r in conn.execute(
            "SELECT i.name FROM campaign_investigators ci JOIN investigators i ON i.investigator_id = ci.investigator_id "
            "WHERE ci.campaign_id=? AND ci.status='active' AND ci.investigator_id<>? ORDER BY ci.joined_at, "
            "ci.investigator_id", (int(cid), int(investigator_id)))]
        out.append((name, others))
    return out


# --- cleaning --------------------------------------------------------------------------------------------------

def _what(code: str) -> Dict[str, str]:
    from cocbot.i18n import CATALOG
    en, zh = CATALOG[code]
    return {"en": en, "zh": zh}


def clean_paragraph(value: Optional[object], what_code: str, max_len: int) -> Optional[str]:
    """Free text kept as typed (line breaks too), trimmed; blank is None."""
    if value is None:
        return None
    lines = [" ".join(line.split()) for line in str(value).strip().splitlines()]
    text = "\n".join(lines).strip()
    while "\n\n\n" in text:
        text = text.replace("\n\n\n", "\n\n")
    if not text:
        return None
    if len(text) > max_len:
        raise ValidationError(Msg("b1_too_long", what=_what(what_code), max=max_len))
    return text


def _short(value: Optional[object], what_code: str, max_len: int) -> Optional[str]:
    s = " ".join(str(value or "").split())
    if not s:
        return None
    if len(s) > max_len:
        raise ValidationError(Msg("b1_too_long", what=_what(what_code), max=max_len))
    return s


def clean_url(value: Optional[object]) -> Optional[str]:
    s = str(value or "").strip()
    if not s:
        return None
    if len(s) > URL_MAX or any(c.isspace() for c in s) or not s.lower().startswith(("https://", "http://")):
        raise ValidationError(Msg("b1_bad_url", max=URL_MAX))
    return s


KEEP = object()          # a set_look argument not given


def clean_luck(value: object) -> Optional[int]:
    """Starting Luck as typed (lane P2): a whole number 0-99; blank is None."""
    s = str(value if value is not None else "").strip()
    if not s:
        return None
    try:
        n = int(s)
    except ValueError:
        n = -1
    if not 0 <= n <= 99:
        raise ValidationError(Msg("lp2_luck_bad", text=s))
    return n


def _malfunction(value: object) -> Optional[int]:
    """A malfunction number, 1-100; blank is None; "00" is 100 (the tables' way of writing it; sweep P)."""
    s = str(value if value is not None else "").strip()
    if not s:
        return None
    if s == "00":
        return 100
    try:
        n = int(s)
    except ValueError:
        n = 0
    if not 1 <= n <= 100:
        raise ValidationError(Msg("b1_malf_range", text=s))
    return n


CAPACITY_MAX = 999


def one_use(value: object) -> bool:
    return str(value).strip().casefold() in ("one use", "one-use", "single use", "single-use", "1 use", "一次", "一次性")


def clean_capacity(value: object) -> Optional[int]:
    """Batch 15, lane A: a magazine's size, 1-999 rounds; blank is None."""
    s = str(value if value is not None else "").strip()
    if not s:
        return None
    if one_use(s):
        return 1
    n = int(s) if s.isdigit() else 0
    if not 1 <= n <= CAPACITY_MAX:
        raise ValidationError(Msg("b15a_capacity_bad", text=s[:20], max=CAPACITY_MAX))
    return n


_TAIL_SEP = re.compile(r"\s*[;；|]\s*")
_TAIL_SLASH = re.compile(r"\s+/\s*|\s*/\s+")


def _tail_parts(text: Optional[object], most: int) -> List[Optional[str]]:
    """sweep P: the weapon form's packed box. Parts are separated by ";" (also "；" and "|"), or else by a slash with
    a space on at least one side ("1 / 6 / 100", as before); a slash with no space beside it belongs to the value
    ("1/2" attacks, "20/30" a magazine), as the weapon tables write them. With neither separator, the box is one
    part, except that unspaced slashes making three or more pieces ("1/6/100") are refused as unclear."""
    s = str(text or "").replace("／", "/").strip()
    if not s:
        return [None] * most
    if _TAIL_SEP.search(s):
        parts = _TAIL_SEP.split(s)
    elif _TAIL_SLASH.search(s):
        parts = _TAIL_SLASH.split(s)
    else:
        if s.count("/") >= 2:
            raise ValidationError(Msg("sw_p_weapon_tail_unclear", text=s[:40]))
        parts = [s]
    parts = [p.strip() or None for p in parts]
    if len(parts) > most:
        raise ValidationError(Msg("sw_p_weapon_tail"))
    return parts + [None] * (most - len(parts))


def tail_text(*values: object) -> str:
    """sweep P: the packed box as the weapon form shows it again: " / " between the parts, or " ; " when a part holds
    a slash with a space beside it; trailing blank parts left out."""
    shown = ["" if v is None else str(v) for v in values]
    while shown and not shown[-1]:
        shown.pop()
    sep = " ; " if any(_TAIL_SLASH.search(v) for v in shown) else " / "
    return sep.join(shown)


def split_weapon_tail(text: Optional[object]) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """"attacks / ammo / malfunction" as typed in the weapon form (_tail_parts); missing parts are None."""
    a, b, c = _tail_parts(text, 3)
    return a, b, c


def split_weapon_tail4(text: Optional[object]) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
    """Lane CB: "attacks / ammo / malfunction / impales" (the weapon form's last box; _tail_parts); missing parts are
    None."""
    a, b, c, d = _tail_parts(text, 4)
    return a, b, c, d


def split_weapon_tail5(text: Optional[object]) -> Tuple[Optional[str], ...]:
    """Batch 15, lane A: "attacks / ammo / malfunction / impales / magazine" (the weapon form's last box)."""
    return tuple(_tail_parts(text, 5))


_YES = ("y", "yes", "1", "true", "是", "会", "能", "贯穿")
_NO = ("n", "no", "0", "false", "否", "不", "不会", "不能")


def clean_impales(value: object) -> Optional[int]:
    """Lane CB: a weapon's impale yes/no as typed (yes/no, y/n, 是/否); blank is None (decided from skill and name)."""
    s = str(value if value is not None else "").strip().casefold()
    if not s:
        return None
    if s in _YES:
        return 1
    if s in _NO:
        return 0
    raise ValidationError(Msg("cb_impales_bad", text=str(value).strip()[:20]))


def clean_armour(value: object) -> Optional[int]:
    """Lane CB: an investigator's armour points, 0-99; blank is None."""
    s = str(value if value is not None else "").strip()
    if not s:
        return None
    try:
        n = int(s)
    except ValueError:
        n = -1
    if not 0 <= n <= 99:
        raise ValidationError(Msg("cb_armour_bad", text=s[:20]))
    return n


# --- writers ---------------------------------------------------------------------------------------------------

def _story_excerpts(old, new):
    """Keep the edit visible even when it falls past the start of a long box."""
    old, new = (s.replace("\\", "\\\\").replace("\n", "\\n") if s else "" for s in (old, new))
    common = 0
    while common < min(len(old), len(new)) and old[common] == new[common]:
        common += 1
    start = max(0, common - 25) if max(len(old), len(new)) > 58 else 0

    def excerpt(value):
        if not value:
            return None
        return ("…" if start else "") + value[start:start + 58] + ("…" if len(value) > start + 58 else "")

    return excerpt(old), excerpt(new)


class SheetRestService:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.investigators = InvestigatorService(conn)
        self.key_emptied: Optional[str] = None     # closing sweep P, P-6: the marked box set_backstory emptied

    def _write_columns(self, actor_id: object, investigator_id: int, expect_rev: Optional[int],
                       changes: Mapping[str, object]) -> Investigator:
        svc = self.investigators
        with svc.writing(actor_id, investigator_id, expect_rev) as inv:
            return svc._write(inv, dict(changes))

    def set_backstory(self, actor_id: object, investigator_id: int, values: Mapping[str, object],
                      expect_rev: Optional[int] = None) -> Investigator:
        """Some of the ten boxes (keys of BACKSTORY_KEYS); a blank box is emptied, boxes not given are kept."""
        cleaned: Dict[str, Optional[str]] = {}
        for key, value in values.items():
            if key not in BACKSTORY_KEYS:
                raise ValidationError(f"Unknown backstory box {key!r}.")
            cleaned[key] = clean_paragraph(value, f"b1_box_{key}", BOX_MAX)
        svc = self.investigators
        self.key_emptied = None
        with svc.writing(actor_id, investigator_id, expect_rev) as inv:
            boxes = dict(load(self.conn, inv.id).backstory)
            marked = self.conn.execute("SELECT key_connection FROM investigators WHERE investigator_id=?",
                                       (inv.id,)).fetchone()[0]
            shown = marked if marked and boxes.get(marked) else None
            for key, text in cleaned.items():
                if boxes.get(key) != text:
                    old, new = _story_excerpts(boxes.get(key), text)
                    log_sheet_change(self.conn, inv.id, inv.status, actor_id, "fx18z_story", key, old, new)
                if text:
                    boxes[key] = text
                else:
                    boxes.pop(key, None)
            stored = json.dumps({k: boxes[k] for k in BACKSTORY_KEYS if k in boxes}, ensure_ascii=False) if boxes else None
            changes: Dict[str, object] = {"backstory": stored}
            if marked and (shown is None or not boxes.get(marked)):
                # closing sweep P, P-6: a mark on a box emptied (now, or before: then it was shown nowhere) is cleared,
                # so new text there is not the key connection until it is chosen again; said when it was shown
                changes["key_connection"] = None
                self.key_emptied = shown
                log_sheet_change(self.conn, inv.id, inv.status, actor_id, "fx18z_key", "key_connection", marked, None)
            return svc._write(inv, changes)

    def set_key_connection(self, actor_id: object, investigator_id: int, box: Optional[str],
                           expect_rev: Optional[int] = None) -> Investigator:
        """sweep P: mark one filled backstory box as the key connection (Keeper Rulebook p. 45); None: no mark."""
        if box is not None and box not in BACKSTORY_KEYS:
            raise ValidationError(f"Unknown backstory box {box!r}.")
        svc = self.investigators
        with svc.writing(actor_id, investigator_id, expect_rev) as inv:
            if box is not None and not load(self.conn, inv.id).backstory.get(box):
                raise ValidationError(Msg("sw_p_key_empty", box=Msg("b1_box_" + box)))
            log_sheet_change(self.conn, inv.id, inv.status, actor_id, "fx18z_key", "key_connection",
                             load(self.conn, inv.id).key_connection, box)
            return svc._write(inv, {"key_connection": box})

    def set_story(self, actor_id: object, investigator_id: int, text: object,
                  expect_rev: Optional[int] = None) -> Investigator:
        return self._write_columns(actor_id, investigator_id, expect_rev,
                                   {"my_story": clean_paragraph(text, "b1_story", STORY_MAX)})

    def set_gear(self, actor_id: object, investigator_id: int, text: object,
                 expect_rev: Optional[int] = None) -> Investigator:
        return self._write_columns(actor_id, investigator_id, expect_rev,
                                   {"gear": clean_paragraph(text, "b1_gear", GEAR_MAX)})

    def set_look(self, actor_id: object, investigator_id: int, portrait_url: object, pronouns: object,
                 expect_rev: Optional[int] = None, luck_starting: object = KEEP) -> Investigator:
        """The portrait (an http(s) image URL; the bot neither downloads nor keeps the image) and the pronouns;
        lane P2: starting Luck of a finished investigator (0-99; blank clears it; KEEP: not given)."""
        changes = {"portrait_url": clean_url(portrait_url), "pronouns": _short(pronouns, "b1_pronouns", PRONOUNS_MAX)}
        if luck_starting is not KEEP:
            changes["luck_starting"] = clean_luck(luck_starting)
        return self._write_columns(actor_id, investigator_id, expect_rev, changes)

    def set_armour(self, actor_id: object, investigator_id: int, armour: object,
                   expect_rev: Optional[int] = None) -> Investigator:
        """Lane CB: the investigator's own armour points (blank: none)."""
        return self._write_columns(actor_id, investigator_id, expect_rev, {"armour": clean_armour(armour)})

    def set_money(self, actor_id: object, investigator_id: int, cash: object, assets: object,
                  expect_rev: Optional[int] = None) -> Investigator:
        """Cash and assets as the player keeps them; blank goes back to the amount from Credit Rating."""
        return self._write_columns(actor_id, investigator_id, expect_rev, {
            "cash": _short(cash, "b1_cash", MONEY_MAX), "assets": _short(assets, "b1_assets", MONEY_MAX)})

    # --- weapons ---------------------------------------------------------------------------------------------
    def _weapon_fields(self, inv: Investigator, name: object, skill: object, damage: object, attacks: object,
                       weapon_range: object, ammo: object, malfunction: object,
                       impales: object = KEEP, ammo_capacity: object = KEEP) -> Dict[str, object]:
        from cocbot.db.repo_skill_defs import resolve_skill
        from cocbot.occupations.service import skill_offered
        clean_name = _short(name, "b1_w_name", WEAPON_NAME_MAX)
        if not clean_name:
            raise ValidationError(Msg("b1_weapon_name_needed"))
        typed = " ".join(str(skill or "").split())
        sd = resolve_skill(typed, conn=self.conn) if typed else None
        if sd is None or not skill_offered(self.conn, inv.ruleset, sd.key):
            raise ValidationError(Msg("b1_weapon_skill", text=typed or "—"))
        malf = _malfunction(malfunction)
        if one_use(ammo):
            ammo = "1"
            if ammo_capacity is KEEP or not ammo_capacity:
                ammo_capacity = 1
        return {"name": clean_name, "skill_key": sd.key,
                "damage": _short(damage, "b1_w_damage_what", WEAPON_TEXT_MAX),
                "attacks": _short(attacks, "b1_w_attacks_what", WEAPON_TEXT_MAX),
                "weapon_range": _short(weapon_range, "b1_w_range_what", WEAPON_TEXT_MAX),
                **({} if ammo is KEEP else {"ammo": _short(ammo, "b1_w_ammo_what", WEAPON_TEXT_MAX)}),
                "malfunction": malf,
                **({} if impales is KEEP else {"impales": clean_impales(impales)}),
                **({} if ammo_capacity is KEEP else {"ammo_capacity": clean_capacity(ammo_capacity)})}

    def add_weapon(self, actor_id: object, investigator_id: int, expect_rev: Optional[int] = None, *,
                   name: object, skill: object, damage: object = None, attacks: object = None,
                   weapon_range: object = None, ammo: object = None, malfunction: object = None,
                   impales: object = None, db_share: Optional[str] = None, ammo_capacity: object = None) -> Weapon:
        svc = self.investigators
        with svc.writing(actor_id, investigator_id, expect_rev) as inv:
            fields = self._weapon_fields(inv, name, skill, damage, attacks, weapon_range, ammo, malfunction, impales,
                                         ammo_capacity)
            if fields["ammo"] is None and fields["ammo_capacity"] is not None:
                fields["ammo"] = str(fields["ammo_capacity"])      # lane A (ours): a new gun with no count starts full
            if db_share in ("full", "half", "none"):      # sweep D: a weapon taken from the weapons list
                fields["db_share"] = db_share
            if len(load_weapons(self.conn, inv.id)) >= WEAPONS_MAX:
                raise ValidationError(Msg("b1_weapons_full", max=WEAPONS_MAX))
            cols = list(fields)
            cur = self.conn.execute(
                f"INSERT INTO investigator_weapons (investigator_id, {','.join(cols)}) "
                f"VALUES (?, {','.join('?' for _ in cols)})", (inv.id, *fields.values()))
            wid = int(cur.lastrowid)
            svc._write(inv, {})
        return next(w for w in load_weapons(self.conn, investigator_id) if w.id == wid)

    def update_weapon(self, actor_id: object, investigator_id: int, weapon_id: int,
                      expect_rev: Optional[int] = None, *, name: object, skill: object, damage: object = None,
                      attacks: object = None, weapon_range: object = None, ammo: object = None,
                      malfunction: object = None, impales: object = KEEP, ammo_capacity: object = KEEP) -> Weapon:
        svc = self.investigators
        with svc.writing(actor_id, investigator_id, expect_rev) as inv:
            fields = self._weapon_fields(inv, name, skill, damage, attacks, weapon_range, ammo, malfunction, impales,
                                         ammo_capacity)
            if ammo is not KEEP or ammo_capacity is not KEEP:
                fields["loaded_one"] = 0
            n = self.conn.execute(
                f"UPDATE investigator_weapons SET {', '.join(f'{c}=?' for c in fields)} "
                f"WHERE weapon_id=? AND investigator_id=?", (*fields.values(), int(weapon_id), inv.id)).rowcount
            if n != 1:
                raise ValidationError(Msg("b1_weapon_gone"))
            from cocbot.specializations import drop_unused
            drop_unused(self.conn)              # the specialization the weapon named before, if nothing else uses it
            svc._write(inv, {})
        return next(w for w in load_weapons(self.conn, investigator_id) if w.id == int(weapon_id))

    def reload_weapon(self, actor_id: object, investigator_id: int, weapon_id: int, capacity: object = None,
                      expect_rev: Optional[int] = None, *, add: Optional[int] = None) -> Weapon:
        """Fill, or add loose rounds to the current count. Store a newly supplied size with the reload."""
        from cocbot import combat as C, combat_ammo as A
        svc = self.investigators
        with svc.writing(actor_id, investigator_id, expect_rev) as inv:
            live = next((w for w in load_weapons(self.conn, inv.id) if w.id == int(weapon_id)), None)
            if live is None:
                raise ValidationError(Msg("b1_weapon_gone"))
            size = clean_capacity(capacity) or A.reload_size(live)
            if size is None:
                raise ValidationError(Msg("b15a_size_needed"))
            after = size
            if add is not None:
                before = C.plain_ammo(live.ammo)
                if add not in (1, 2) or before is None or before >= size or A.reload_mode(self.conn, live) != "loose":
                    raise ValidationError(Msg("fx17b3_changed"))
                after = min(size, before + add)
            self.conn.execute("UPDATE investigator_weapons SET ammo_capacity=?, ammo=?, loaded_one=? WHERE weapon_id=?",
                              (size if size <= CAPACITY_MAX else None, str(after), add == 1, live.id))
            svc._write(inv, {})
        return next(w for w in load_weapons(self.conn, investigator_id) if w.id == int(weapon_id))

    def remove_weapon(self, actor_id: object, investigator_id: int, weapon_id: int,
                      expect_rev: Optional[int] = None) -> Investigator:
        svc = self.investigators
        with svc.writing(actor_id, investigator_id, expect_rev) as inv:
            n = self.conn.execute("DELETE FROM investigator_weapons WHERE weapon_id=? AND investigator_id=?",
                                  (int(weapon_id), inv.id)).rowcount
            if n != 1:
                raise ValidationError(Msg("b1_weapon_gone"))
            from cocbot.specializations import drop_unused
            drop_unused(self.conn)              # a weapon is a use of the specialization it names
            return svc._write(inv, {})


__all__ = ["BACKSTORY_FORMS", "BACKSTORY_KEYS", "Money", "SheetRest", "SheetRestService", "Weapon", "credit_rating",
           "fellows", "load", "load_weapons", "money_for", "skill_values", "split_weapon_tail", "split_weapon_tail4", "split_weapon_tail5", "tail_text", "clean_capacity"]
