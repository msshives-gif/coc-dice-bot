"""Batch 15 R: the Keeper's party readout (`/keeper party`, docs/CAMPAIGNS.md "The party readout").

What every active participant of a campaign would roll against for one skill or characteristic, Luck or Sanity, read the
way /check reads it for that participant (cocbot.characters.check_target.resolve_check_target with the participant's
campaign values and the campaign's ruleset: a skill not on the sheet is at its base), sorted high to low, with the marks
the Keeper needs beside each name. Nothing here writes: the roll prompt is the players' own /check
(apps.discord_bot.party_views), and "Roll it hidden" is the Keeper's concealed check (cocbot.campaigns.concealed).

Left out: a participant marked Unconscious, Dying or Dead (cocbot.pulp.states) is left out of "everyone" and of the group
Luck roll; the lowest Luck is read among the others (Keeper Rulebook p. 90; the bot does not know who is in the scene,
so it reads every active participant who is not left out, or (fix FX15P) the names the Keeper picked: the bot's own
reading).
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import List, Optional, Tuple

from cocbot.campaigns.service import CampaignService
from cocbot.characters.check_target import CheckTargetError, resolve_check_target
from cocbot.characters.service import ValidationError
from cocbot.i18n import Msg
from cocbot.pulp.states import DEAD, DYING, KEYS, UNCONSCIOUS_CON, UNCONSCIOUS_ZERO, condition_text, keys_of
from cocbot.rolls.rules import NO_DICE_SUBJECTS

DOWN = (DEAD, DYING, UNCONSCIOUS_ZERO, UNCONSCIOUS_CON)     # left out of "everyone" and of the group Luck roll
INSANITIES = ("permanent", "indefinite", "temporary")


@dataclass(frozen=True)
class Row:
    investigator_id: int
    name: str
    user_id: str
    value: Optional[int]                 # None: /check could not resolve the subject for this participant
    down: Tuple[str, ...]                # the Unconscious / Dying / Dead keys held, worst first
    marks: Tuple[tuple, ...]             # (state_key, bot_key, label) of the marks shown beside the name
    label: str = ""                      # fix FX15P: what /check names the subject for this participant

    def marks_text(self, lang: str) -> str:
        return ", ".join(dict.fromkeys(condition_text(s, b, l, lang) for s, b, l in self.marks))


@dataclass(frozen=True)
class Readout:
    campaign_id: int
    campaign_name: str
    what: str                            # as the Keeper typed it: what each prompted player's /check is given
    label: str
    kind: str                            # "skill" | "characteristic"
    key: str
    rows: Tuple[Row, ...]                # sorted: value high to low, then name

    @property
    def no_dice(self) -> bool:
        """Luck and Sanity are rolled at Regular without bonus or penalty dice (cocbot.rolls.rules)."""
        return self.kind == "characteristic" and str(self.key).upper() in NO_DICE_SUBJECTS

    @property
    def sanity(self) -> bool:
        return self.kind == "characteristic" and str(self.key).upper() == "SAN"

    @property
    def luck(self) -> bool:
        return self.kind == "characteristic" and str(self.key).upper() == "LUCK"

    @property
    def mixed(self) -> bool:
        """Fix FX15P: the subject is not the same skill for everyone (one's own language is another's learned one):
        each participant is then labelled with their own."""
        return len({r.label for r in self.rows if r.value is not None}) > 1

    def lowest(self, among=None) -> Optional[Row]:
        """The group Luck roller: the lowest Luck among the participants not left out (Keeper Rulebook p. 90); a tie
        goes to the first in the readout's order (the bot's reading). None when this is not Luck or nobody is left.
        among (fix FX15P): only those rows (the names the Keeper picked as present)."""
        if not self.luck:
            return None
        able = [r for r in (self.rows if among is None else among) if not r.down and r.value is not None]
        return min(able, key=lambda r: r.value) if able else None


def _marks(conditions) -> Tuple[tuple, ...]:
    out = []
    for c in conditions:
        if c.state_key in KEYS or c.bot_key in INSANITIES:
            out.append((c.state_key, c.bot_key, c.label))
    rank = {k: n for n, k in enumerate((DEAD, DYING, UNCONSCIOUS_ZERO, UNCONSCIOUS_CON))}
    return tuple(sorted(out, key=lambda m: rank.get(m[0], len(rank))))


def readout(conn: sqlite3.Connection, actor_id: object, campaign_id: int, what: str,
            guild_id: Optional[object] = None) -> Readout:
    """The readout for a Keeper or assistant of an active campaign (the service's refusals otherwise). A number, or a
    subject no participant can roll, is refused (CheckTargetError as /check words it, or ValidationError)."""
    svc = CampaignService(conn)
    camp = svc.require_keeper(actor_id, campaign_id)
    _, rules = svc.channel_rules(camp.id)
    raw = " ".join(str(what or "").split())
    if not raw or raw.isdigit():
        raise ValidationError(Msg("b15r_need_subject"))
    rows: List[Row] = []
    first = None
    error: Optional[CheckTargetError] = None
    for entry in svc.roster(actor_id, camp.id):
        inv = entry.investigator
        try:
            target = resolve_check_target(conn, actor_id, guild_id, raw, investigator=inv, ruleset=rules.ruleset)
        except CheckTargetError as e:
            error = error or e
            target = None
        if target is not None and target.investigator is None:          # a plain number names nobody's value
            raise ValidationError(Msg("b15r_need_subject"))
        if target is not None and first is None:
            first = target
        keys = keys_of(entry.conditions)
        rows.append(Row(inv.id, inv.name, str(entry.participant.user_id),
                        None if target is None else int(target.value), tuple(k for k in keys if k in DOWN),
                        _marks(entry.conditions), "" if target is None else str(target.label)))
    if first is None:
        if error is not None:
            raise error
        raise ValidationError(Msg("b15r_nobody"))
    if conn.in_transaction:          # resolving an untrained specialization may define it; nothing is kept
        conn.rollback()
    rows.sort(key=lambda r: (r.value is None, -(r.value or 0), r.name.casefold()))
    shown = first.label if len({r.label for r in rows if r.value is not None}) <= 1 else raw   # fix FX15P: as typed
    return Readout(camp.id, camp.name, raw, shown, first.kind, str(first.key or ""), tuple(rows))


__all__ = ["DOWN", "Readout", "Row", "readout"]
