"""Read firing modes and shot limits, divide automatic fire into volleys and count hits."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import List, Optional, Tuple

from cocbot.mechanics.check_dice import MAX_BONUS_PENALTY_DICE
from cocbot.combat import BARREL_SKILL, parse_formula, weapon_default

AUTO_SKILLS = ("submachine_gun", "machine_gun")

# "Automatic" in a weapon's attacks text (docs/ROLLS.md "Automatic fire"): the word burst, or auto / automatic / full
# auto as a word of its own, never as part of semi-automatic, semi-auto or autoloading; 连发, 点射, 全自动, or 自动 not
# as part of 半自动 or 自动装填
_AUTO_EN = re.compile(r"\bbursts?\b|(?<![\w-])(?<!semi )(?:full(?:y)?[\s-]*)?auto(?:matic)?\b(?![-\s]?load)", re.IGNORECASE)
_AUTO_ZH = re.compile(r"连发|連發|点射|點射|全自[动動]|(?<!半)自[动動](?!装填|裝填)")
_DASHES = re.compile(r"[\u00ad\u2010-\u2015\u2212\u2043\ufe58\ufe63\uff0d\u2e3a\u2e3b]")


def _attacks_normal(text: str) -> str:
    """The attacks text as the patterns read it: full-width forms made plain (NFKC), every hyphen, dash and minus
    sign a hyphen, every run of spaces (non-breaking ones too) one space."""
    t = unicodedata.normalize("NFKC", text or "")
    t = _DASHES.sub("-", t)
    t = re.sub(r"\s+", " ", t)
    # Keep the size in both readers (the burst itself and the separate-shot limit).
    if "点射" in t or "點射" in t or "连发" in t or "連發" in t:
        t = t.translate(str.maketrans("二两兩三", "2223"))
        t = re.sub(r"([23])\s*[连連](?:[发發]|[点點]射)", r"\1点射", t)
    return re.sub(r"(?<=[^\W\d_]) ?- ?(?=[^\W\d_])", "-", t)    # "semi - auto" is semi-auto (between words)


MAX_BULLETS = 100


def automatic(skill_key: Optional[str], attacks: Optional[str]) -> bool:
    """A weapon that fires bursts or full auto: the Submachine Gun or Machine Gun skill, or attacks text naming it."""
    if skill_key in AUTO_SKILLS:
        return True
    text = _attacks_normal(attacks or "")
    return bool(_AUTO_EN.search(text) or _AUTO_ZH.search(re.sub(r"[\s-]+", "", text)))


# --- automatic fire -------------------------------------------------------------------------------------------

DIFFS = ("regular", "hard", "extreme", "critical")     # Critical (a natural 01) before impossible (p. 116)


@dataclass(frozen=True)
class Volley:
    number: int
    bullets: int
    bonus_penalty: int
    difficulty: Optional[str]          # None: past Extreme, the volley cannot hit (not rolled)
    target: int = 1


def volley_size(skill_value: int) -> int:
    """The tens digit of the skill, at least 3."""
    return max(3, int(skill_value) // 10)


MIN_VOLLEY = 3                  # Keeper Rulebook pp. 115, 410: the smallest full-automatic volley is 3 bullets
_BURST_EN = re.compile(r"\bbursts?\b", re.IGNORECASE)

# the burst's size wherever it stands beside the word: "burst 3", "burst of 3", "burst (3)",
# "burst fire (3 rounds)", "3-round burst", "3 burst", "(3) burst"; in Chinese "点射3", "点射(3发)", "3发点射", "3点射"
_BURST_UNIT = r"(?:rounds?|rds?|bullets?|shots?)"
_BURST_N = re.compile(r"\bbursts?\b(?:[\s-]*(?:fire|mode|of|only))*[\s-]*[(\[]?\s*(\d+)"
                      rf"(?:[\s-]*{_BURST_UNIT})?(?:\s*(?:only\s*)?[)\]])?"
                      rf"|[(\[]?(\d+)\s*[)\]]?[\s-]*(?:{_BURST_UNIT}[\s-]*)?(?:\)\s*)?bursts?\b", re.IGNORECASE)
_BURST_N_ZH = re.compile(r"[点點]射(?:模式)?(?:限定)?[(\[]?(\d+)[发發轮輪]?[)\]]?"
                         r"|[(\[]?(\d+)[)\]]?[发發轮輪]?[)\]]?的?[点點]射")
_FULL_EN = re.compile(r"(?<![\w-])(?<!semi )(?:full(?:y)?[\s-]*)?auto(?:matic)?\b(?![-\s]?load)", re.IGNORECASE)
_FULL_ZH = re.compile(r"连发|連發|全自[动動]|(?<!半)自[动動](?!装填|裝填)")
_BURST_ZH = re.compile(r"点射|點射")


def auto_modes(skill_key: Optional[str], attacks: Optional[str]) -> Tuple[Tuple[int, ...], bool]:
    """(Keeper Rulebook pp. 115, 410): (the burst sizes a weapon fires, whether it fires full auto) from
    its attacks text. A burst is the number the text gives ("burst 3"); "burst" with no number is 2 or 3 (the book's
    burst, its size unknown: ours). Full auto: the words full auto, auto or automatic (not semi-automatic), or the
    Submachine Gun or Machine Gun skill with neither word (ours). No weapon picked: both (2 or 3, or full auto)."""
    t = _attacks_normal(attacks or "")
    z = re.sub(r"[\s-]+", "", t)
    bursts: Tuple[int, ...] = ()
    if _BURST_EN.search(t) or _BURST_ZH.search(z):
        m = _BURST_N.search(t) or _BURST_N_ZH.search(z)
        bursts = (int(m.group(1) or m.group(2)),) if m else (2, 3)
    full = bool(_FULL_EN.search(t) or _FULL_ZH.search(z))
    if not bursts and not full and skill_key in AUTO_SKILLS:
        full = True
    return bursts, full


def full_auto_split(bullets: int, skill_value: int) -> Optional[List[int]]:
    """The full-auto volleys of the bullets: each up to volley_size and at least MIN_VOLLEY (Keeper
    Rulebook pp. 115, 410). Full volleys first; a last one short of 3 takes bullets from the volleys before it, each
    keeping 3 at least (ours: the book lets a volley be up to its size). None when no such split exists (1 or 2
    bullets; 4 or 5 at volleys of 3)."""
    return _split(int(bullets), volley_size(skill_value))


def _split(bullets: int, size: int) -> Optional[List[int]]:
    n = -(-bullets // size)
    if bullets < MIN_VOLLEY or MIN_VOLLEY * n > bullets:
        return None
    out = [size] * (bullets // size) + ([bullets % size] if bullets % size else [])
    i = len(out) - 2
    while out[-1] < MIN_VOLLEY:
        take = min(out[i] - MIN_VOLLEY, MIN_VOLLEY - out[-1])
        out[i] -= take
        out[-1] += take
        i -= 1
    return out


def _target_splits(bullets: int, size: int, targets: int) -> List[List[int]]:
    """Share aimed rounds as evenly as legal volleys allow. A legal remainder with at least three per
    target can always be divided further, by shrinking volleys down to three as needed."""
    if targets < 1 or size < MIN_VOLLEY or bullets < targets * MIN_VOLLEY:
        raise ValueError("Impossible volley allocation")
    groups = []
    for count in range(targets, 1, -1):
        # At size 4 a five-round share is impossible, for example. Prefer the nearer legal share,
        # giving earlier targets the extra round on a tie. The last gets the whole remainder.
        shares = range(MIN_VOLLEY, bullets - (count - 1) * MIN_VOLLEY + 1)
        for share in sorted(shares, key=lambda n: (abs(n * count - bullets), -n)):
            group = _split(share, size)
            if group and _split(bullets - share, size):
                groups.append(group)
                bullets -= share
                break
        else:
            raise ValueError("Impossible volley allocation")
    last = _split(bullets, size)
    if last is None:
        raise ValueError("Impossible volley allocation")
    return groups + [last]


def auto_fire_mode(bullets: int, skill_value: int, attacks: Optional[str], skill_key: Optional[str],
                   picked: bool = True) -> Optional[str]:
    """"burst" (one volley of a burst size), "full" (full-auto volleys) or None (refused: neither
    fits the bullets asked)."""
    bursts, full = auto_modes(skill_key, attacks) if picked else ((2, 3), True)
    if int(bullets) in bursts:
        return "burst"
    if full and full_auto_split(bullets, skill_value) is not None:
        return "full"
    return None


def nearest_full_auto(bullets: int, skill_value: int, most: int = 100) -> List[int]:
    """The bullet counts nearest below and above that full auto can fire (full_auto_split), for the refusal."""
    below = next((b for b in range(int(bullets) - 1, MIN_VOLLEY - 1, -1) if full_auto_split(b, skill_value)), None)
    above = next((b for b in range(int(bullets) + 1, most + 1) if full_auto_split(b, skill_value)), None)
    return [b for b in (below, above) if b is not None]


def volleys(bullets: int, skill_value: int, bonus_penalty: int = 0, difficulty: str = "regular",
            burst: bool = False, targets: int = 1, size: Optional[int] = None) -> List[Volley]:
    """The volleys of the bullets: a burst (``burst``) is one volley; full auto is full_auto_split
    (each volley 3 up to volley_size; ValueError when the bullets cannot be split so). The first at the dice and
    difficulty asked; each further one a penalty die more; where that would pass two penalty dice the roll keeps two
    and the difficulty goes up a step: Hard, Extreme, then Critical (only a critical hits); past Critical it cannot hit
    (Keeper Rulebook p. 116)."""
    bullets = int(bullets)
    if burst and (targets != 1 or size is not None):
        raise ValueError("A fixed burst is one volley")
    maximum = volley_size(skill_value)
    if size is not None and not MIN_VOLLEY <= size <= maximum:
        raise ValueError("Invalid volley size")
    groups = [[bullets]] if burst else _target_splits(bullets, size or maximum, targets)
    out: List[Volley] = []
    for target, group in enumerate(groups, 1):
        for b in group:
            n = len(out)
            out.append(Volley(n + 1, b, *volley_dice(n, bonus_penalty, difficulty), target))
    return out


def volley_dice(index: int, bonus_penalty: int, difficulty: str = "regular") -> Tuple[int, Optional[str]]:
    """One volley's (dice, difficulty), the first at index 0: the dice asked, with every bonus die already counted in
    (typed, a point-blank band, a talent's or a run's), less one for each volley before it; only what
    is left past two penalty dice raises the difficulty (Keeper Rulebook p. 116: a further roll adds a penalty die or
    takes away a bonus die). None: past Critical, it cannot hit."""
    net = min(MAX_BONUS_PENALTY_DICE, int(bonus_penalty) - int(index))
    steps = 0
    if net < -2:
        steps, net = -2 - net, -2
    d = DIFFS.index(difficulty) + steps
    return net, (DIFFS[d] if d < len(DIFFS) else None)


def volley_hits(bullets: int, met: bool, extreme: bool, difficulty: Optional[str], natural: int) -> Tuple[int, int]:
    """(bullets that hit, of them impaling). A success: half (rounded down, at least 1); an Extreme success: all, the
    first half impaling; with the difficulty already Extreme (or Critical) the best is the plain hit, half the volley
    and no impale, a natural 01 too (Keeper Rulebook p. 116). met: the volley's difficulty was reached (at
    Critical, only by a critical)."""
    if not met or difficulty is None:
        return 0, 0
    half = max(1, bullets // 2)
    if extreme and difficulty not in ("extreme", "critical"):
        return bullets, half
    return half, 0


MAX_SHOTS = 10


def _single_attacks(attacks: Optional[str]) -> str:
    """Leave the separate-shot limits intact, removing numbers that size a burst instead."""
    t = _attacks_normal(attacks or "").strip().casefold()
    t = _BURST_N.sub("burst ", t).strip()
    if _BURST_ZH.search(t):
        t = _BURST_N_ZH.sub("点射", re.sub(r"[\s-]+", "", t))
    return t.replace("或", " or ")


def _automatic_only(text: str) -> bool:
    """Match the whole entry so a mixed or semi-automatic mode still allows singles."""
    text = text.strip(" .。")
    en = re.sub(r"^only[ -]+|[ -]+\(?only\)?$", "", text)
    en = re.sub(r"[ -]+(?:fire|firing|mode)$", "", en)
    zh = re.sub(r"[\s-]+", "", text)
    zh = re.sub(r"^(?:[仅僅只](?:限|能|可|有|支持)?|限)(?:使用|用|支持)?", "", zh)
    zh = re.sub(r"(?:射[击擊]|[扫掃]射|(?<=[动動])[连連][发發])?(?:模式)?(?:限定|[仅僅]限)?$", "", zh)
    return (all(_FULL_EN.fullmatch(m) or _BURST_EN.fullmatch(m) for m in re.split(r"\s*(?:/|\bor\b)\s*", en))
            or all(_FULL_ZH.fullmatch(m) or _BURST_ZH.fullmatch(m) for m in re.split(r"/|or", zh)))


def max_shots(attacks: Optional[str], skill_key: Optional[str] = None) -> Tuple[int, bool]:
    """(Keeper Rulebook pp. 113-114, 405; Pulp Cthulhu p. 261; docs/ROLLS.md "Several shots in a round"):
    (the most shots a weapon fires in a round, whether each takes a penalty die when more than one is fired) from its
    attacks text. A bracketed maximum adds a penalty die to each shot. A plain rate adds none by itself
    (Shuriken, K401, P257). Handguns and automatic weapons firing single shots have their own penalty
    (K113-114). The shotgun target choice overrides either rate. Burst or full auto alone allows no singles.
    "1 or 2"
    is two barrels only on a Rifle/Shotgun weapon (skill_key: the book's double-barrelled guns, its shotguns and its
    elephant gun, are all of that skill); on any other weapon it is read as "1 (2)", each shot with a penalty die
    (ours: Keeper Rulebook p. 113's rule for several single shots)."""
    t = _single_attacks(attacks)
    if _automatic_only(t):
        return 0, False
    m = re.search(r"\(\s*(\d+)\s*\)", t)
    if m:
        return max(1, min(MAX_SHOTS, int(m.group(1)))), True
    m = re.search(r"(?<![\d/])(\d+)\s*or\s*(\d+)(?![\d/])", t)
    if m:
        return max(1, min(MAX_SHOTS, max(int(m.group(1)), int(m.group(2))))), skill_key != BARREL_SKILL
    m = re.fullmatch(r"\s*(\d+)\s*", t)
    if m:
        return max(1, min(MAX_SHOTS, int(m.group(1)))), skill_key == "handgun" or skill_key in AUTO_SKILLS
    return 1, False


def barrels(attacks: Optional[str], skill_key: Optional[str] = None) -> bool:
    """The attacks value is "1 or 2" (two barrels: Keeper Rulebook p. 405, Pulp Cthulhu p. 261); on a
    Rifle/Shotgun weapon only (max_shots)."""
    if skill_key != BARREL_SKILL:
        return False
    t = _single_attacks(attacks)
    return re.search(r"(?<![\d/])(\d+)\s*or\s*(\d+)(?![\d/])", t) is not None and "(" not in t


def shotgun(skill_key: Optional[str], attacks: Optional[str], damage: Optional[str], name: Optional[str] = None) -> bool:
    """(Keeper Rulebook p. 405, Pulp Cthulhu p. 261: a shotgun's two shots at one target take no
    penalty die, the second at another target takes one): a Rifle/Shotgun weapon whose damage changes with range (the
    shotguns' "4D6/2D6/1D6", the sawed-off's two bands) or that has two barrels ("1 or 2"; ours: the elephant gun's
    two barrels are read the same way, the books leaving them unsettled). Or one whose name says it is
    a shotgun or fires slugs (data/combat_weapons.json's "shotgun" and "slug" entries: a shotgun loaded with slugs is
    still a shotgun, whatever its damage)."""
    if skill_key != BARREL_SKILL:
        return False
    alts = parse_formula(damage or "")
    row = weapon_default(name) if name else None
    named = row is not None and row.get("match") in ("shotgun", "slug")
    return named or barrels(attacks, skill_key) or (alts is not None and len(alts) > 1)
