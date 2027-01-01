from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional, Tuple

from cocbot.mechanics.derived import CHARACTERISTICS, DerivedStats, compute_derived
from cocbot.rulesets import COC7E, PULP
from cocbot.pulp import data as pulp_data

STATUS_DRAFT = "draft"
STATUS_READY = "ready"
STATUS_ARCHIVED = "archived"

# column name in `investigators` for each characteristic key
CHAR_COLUMNS: Dict[str, str] = {k: f"char_{k.lower()}" for k in CHARACTERISTICS}

BIO_FIELDS = ("name", "occupation", "age", "pronouns", "residence", "birthplace", "notes")


class HeldTalent(str):
    """A talent key as the hero holds it: equal to, and used as, the plain key everywhere, and carrying
    the choice made when it was taken (investigator_talents.note; None: none made) and how that choice is shown
    (``shown``: a skill's English name for a skill key, else the note itself)."""
    note: Optional[str]
    shown: Optional[str]

    def __new__(cls, key: str, note: Optional[str] = None, shown: Optional[str] = None) -> "HeldTalent":
        obj = super().__new__(cls, key)
        obj.note = note or None
        # A free-text answer may happen to be a catalogue skill key.
        talent = pulp_data.talent(key) if shown else None
        skill = talent and talent.choice and talent.choice.get("kind") == "skill"
        obj.shown = shown if skill else obj.note
        return obj


@dataclass(frozen=True)
class Investigator:
    id: int
    owner_user_id: str
    name: str
    status: str
    occupation: Optional[str] = None
    age: Optional[int] = None
    pronouns: Optional[str] = None
    residence: Optional[str] = None
    birthplace: Optional[str] = None
    characteristics: Mapping[str, Optional[int]] = field(default_factory=dict)
    luck: Optional[int] = None
    hp_current: Optional[int] = None
    mp_current: Optional[int] = None
    san_current: Optional[int] = None
    creation_step: Optional[str] = None
    notes: Optional[str] = None
    status_before_archive: Optional[str] = None
    occupation_id: Optional[int] = None          # set when created with the occupation rules
    creation_validated: bool = False             # finished with occupation/skill-point validation
    skill_point_stat: Optional[str] = None       # chosen alternative in the occupation formula
    created_at: str = ""
    updated_at: str = ""
    skills: Mapping[str, int] = field(default_factory=dict)  # trained values by skill key
    ruleset: str = COC7E                          # "coc7e" | "pulp" (cocbot.rulesets)
    archetype_key: Optional[str] = None           # Pulp archetype
    core_characteristic: Optional[str] = None     # Pulp core characteristic key (STR..EDU)
    low_pulp_hp: bool = False                     # Pulp optional (CON+SIZ)/10 hit points
    creation_talents: int = 2                     # Pulp talents taken at creation (0-4; docs/PULP.md 1.8, 1.20)
    core_pending: bool = False                    # Pulp: core value not yet rolled/entered/kept as the core (1.3)
    char_rolls: Optional[str] = None              # what the bot rolled (JSON; cocbot.mechanics.arrangement)
    creation_notes: Optional[str] = None          # Review notes kept at Finish (JSON; engine.text.i18n.encode_msgs)
    talents: Tuple[str, ...] = ()                 # pulp and insane talent keys, in insertion order
    rev: int = 0                                  # revision: +1 with every write (characters.collection.touch)
    creation_campaign_id: Optional[int] = None    # the campaign it is made for (cocbot.campaigns.creation)
    own_language: Optional[str] = None            # the own language's name, shown with Language (Own) (migration 113)
    experience_package: Optional[str] = None      # experienced-investigator package key (characters.experience)
    experience_san: int = 0                       # starting Sanity the package takes away
    luck_starting: Optional[int] = None           # Luck when creation finished (migration 119); None: unknown
    san_starting: Optional[int] = None            # starting Sanity kept at Finish (migration 127); None: unknown
    age_band: Optional[str] = None                # what the Age step did (JSON; cocbot.characters.age)
    imported_sheet: Optional[str] = None          # made by /character import (JSON; migration 133)
    quick_skills: Optional[bool] = None           # the skill step chosen (True quick-fire; None: not yet; 134)
    believer: bool = True                        # current belief, separate from the creation answer

    # --- derived ---------------------------------------------------------
    @property
    def missing_characteristics(self) -> List[str]:
        missing = [k for k in CHARACTERISTICS if self.characteristics.get(k) is None]
        if self.luck is None:
            missing.append("LUCK")
        return missing

    @property
    def is_complete(self) -> bool:
        return not self.missing_characteristics

    @property
    def is_archived(self) -> bool:
        return self.status == STATUS_ARCHIVED

    @property
    def is_pulp(self) -> bool:
        return self.ruleset == PULP

    def derived(self) -> DerivedStats:
        return compute_derived(
            self.characteristics, age=self.age, cthulhu_mythos=self.skills.get("cthulhu_mythos", 0),
            ruleset=self.ruleset, low_pulp_hp=self.low_pulp_hp,
        )

    @staticmethod
    def _current(stored: Optional[int], maximum: Optional[int]) -> Optional[int]:
        """Stored value capped at the maximum; NULL means "at maximum"; 0 stays 0."""
        if stored is None:
            return maximum
        return min(int(stored), maximum) if maximum is not None else int(stored)

    @property
    def hp(self) -> Optional[int]:
        return self._current(self.hp_current, self.derived().hp_max)

    @property
    def mp(self) -> Optional[int]:
        """Magic points as stored, even above the maximum (Keeper Rulebook p. 176: points gained from
        outside may sit above a fifth of POW until spent); NULL means "at maximum"."""
        if self.mp_current is not None:
            return int(self.mp_current)
        return self.derived().mp_max

    @property
    def san(self) -> Optional[int]:
        """Current SAN, never above Maximum SAN (99 - Cthulhu Mythos).

        The cap applies both to the implicit starting value (POW) and to an
        explicitly stored current SAN, e.g. one recorded before Cthulhu Mythos
        increased.
        """
        d = self.derived()
        value = self.san_current if self.san_current is not None else d.san_start
        if value is not None and self.san_current is None:
            value -= int(self.experience_san or 0)      # an experience package lowers starting Sanity
        if value is None:
            return None
        return max(0, min(int(value), d.san_max))

    @property
    def starting_luck(self) -> Optional[int]:
        """Starting Luck: the value kept at Finish (or corrected since); a draft's is its Luck now."""
        return self.luck if self.status == STATUS_DRAFT else self.luck_starting

    def stat(self, key: str) -> Optional[int]:
        key = key.upper()
        if key == "LUCK":
            return self.luck
        if key == "SAN":
            return self.san
        return self.characteristics.get(key)
