"""Campaign History events, resource changes, sheet columns and limits."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from cocbot import event_kinds as ek
from cocbot.characters.models import Investigator
from cocbot.event_kinds import PULP_RECOVER_LUCK as RECOVERY_EVENT, SAN_OUTSIDE_DAY


RESOURCES = ("hp", "mp", "san", "luck")


# the most magic points a Keeper's change may set (Keeper Rulebook p. 176: points from outside may sit above
# a fifth of POW; three digits, as the adjust grammar reads them; the bot's own ceiling)
MP_CEILING = 999
LUCK_MAX = 99
QUIET_REF = 0       # ref_id of a `/keeper adjust quiet:` resource event (no real id is 0)
NON_INJURY_REF = -2  # HP spent or recalculated, not a new wound for treatment (TABLE_REF is -1)


@dataclass(frozen=True)
class Event:
    id: int
    campaign_id: int
    investigator_id: Optional[int]
    actor_user_id: str
    kind: str
    field: Optional[str]
    old_value: Optional[str]
    new_value: Optional[str]
    reason: Optional[str]
    ref_id: Optional[int]
    reverts_event_id: Optional[int]
    reverted_by_event_id: Optional[int]
    created_at: str
    # for a pulp_* event, the detail_json of the pulp_events row it refers to (ref_id), else None
    pulp_detail: Optional[str] = None
    # for a private roll's record, the talent parts declared or applied on that roll (roll_talents)
    roll_detail: Optional[str] = None
    # a condition line's condition, when the bot set it: (state_key, bot_key), so it is named in the reader's language
    cond_keys: Optional[Tuple[Optional[str], Optional[str]]] = None
    mp_before: Optional[int] = None
    belief_source: Optional[int] = None
    int_attempt: Optional[str] = None
    roll_references: Optional[dict[int, str]] = None

    @property
    def revertible(self) -> bool:
        conversion = self.kind == ek.BELIEF and self.belief_source is not None
        return ((conversion or self.kind in (ek.RESOURCE, ek.CONDITION_ADD, ek.CONDITION_REMOVE, ek.HP_HIT,
                                             RECOVERY_EVENT, SAN_OUTSIDE_DAY, ek.LUCK_POW_GAIN, ek.KEEPER_TALENT,
                                             ek.UNDERSTANDING_USED))
                and self.reverted_by_event_id is None and self.reverts_event_id is None)

    @property
    def quiet(self) -> bool:
        """A resource change made with `/keeper adjust quiet:` (marked by ref_id QUIET_REF; its revert posts nothing)."""
        return self.kind in (ek.RESOURCE, ek.HP_HIT) and self.ref_id == QUIET_REF


@dataclass(frozen=True)
class ResourceChange:
    field: str
    old: Optional[int]
    new: int
    maximum: Optional[int]

    @property
    def consequential(self) -> bool:
        """Decreases and reaching 0 need confirmation."""
        return self.new == 0 or (self.old is not None and self.new < self.old)


# the investigator's column for each resource
COLUMNS = {"hp": "hp_current", "mp": "mp_current", "san": "san_current", "luck": "luck"}


def resource_value(inv: Investigator, field: str) -> Optional[int]:
    return {"hp": inv.hp, "mp": inv.mp, "san": inv.san, "luck": inv.luck}[field]


def resource_max(inv: Investigator, field: str) -> Optional[int]:
    d = inv.derived()
    return {"hp": d.hp_max, "mp": d.mp_max, "san": d.san_max, "luck": LUCK_MAX}[field]
