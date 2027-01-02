"""The loss of a participant's Sanity roll, entered by the Keeper from the roll's "Sanity loss" button.

The Keeper types the loss for this result (`3`, `1d6`, `1d4+1`) or the scenario's notation `success/failure`
(`0/1D6`): the left side on a success, the right side on a failure. A fumbled roll takes the maximum of the dice
without rolling (Keeper Rulebook p. 154). The loss goes through /adjust's writer (cocbot.campaigns.quick_adjust) with
the Keeper as actor, so it is logged as a ``resource`` event the panel can revert; a loss of 0 changes no value.

Once: the outcome is stored by roll (``coc_sanity_losses.sanity_loss_json``) in the transaction that writes the
loss, and that transaction refuses a roll whose stored loss is already there (or whose chain of talent replacements
already carries one). The button works for 30 minutes after the roll, and only while the investigator still plays.
Once the Keeper reverts that loss's Sanity line, the roll takes a loss again (its record replaced), unless
the reverted loss was reduced with Luck.

In a Pulp campaign the player may then reduce the loss with Luck (``reduce``): PulpService.halve_sanity prices and
reduces it exactly as /pulp sanity does (halving, the Resilient talent), with ``already_lost`` so that it gives
back Sanity instead of taking it; its request id is fixed per roll, so it happens once.
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import List, Optional, Tuple

from cocbot import event_kinds as ek
from cocbot.db import history, roll_details
from cocbot.rolls.outcome import outcome
from cocbot.campaigns.quick_adjust import quick_adjust
from cocbot.campaigns.records import resource_max, resource_value
from cocbot.campaigns.service import CampaignService
from engine.table import shown_ids
from engine.errors import CharacterError, InvalidState, NotFound, ValidationError
from engine.text.i18n import Msg, age_seconds, stored_time
from engine.rolling import dice
from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
from engine.table import audience

WINDOW_SECONDS = LUCK_WINDOW_SECONDS          # 30 minutes, as the roll's other buttons
MAX_LOSS_TEXT = 40
LOSS_MAX_DICE, LOSS_MAX_SIDES = 10, 100       # per side of the notation: the post stays within Discord's limit

_SIDE = re.compile(r"^(?:(\d{1,3})|(\d{0,3})d(\d{1,4})(?:([+-])(\d{1,3}))?)$", re.IGNORECASE)


@dataclass(frozen=True)
class Side:
    """One side of a loss: a number (count 0) or NdM+K."""
    count: int
    sides: int
    mod: int
    text: str

    @property
    def maximum(self) -> int:
        return max(0, self.count * self.sides + self.mod)

    def roll(self, fumble: bool) -> Tuple[Tuple[int, ...], int]:
        """(the dice rolled, the loss). A fumble takes the maximum without rolling."""
        if not self.count:
            return (), max(0, self.mod)
        if fumble:
            return (), self.maximum
        rolled = tuple(dice.roll_dice(self.count, self.sides))
        return rolled, max(0, sum(rolled) + self.mod)


def _side(text: str) -> Side:
    m = _SIDE.match(text)
    if not m:
        raise ValidationError(Msg("rs3_invalid"))
    if m.group(1) is not None:
        return Side(0, 0, int(m.group(1)), m.group(1))
    count = int(m.group(2)) if m.group(2) else 1
    sides = int(m.group(3))
    if not 1 <= count <= LOSS_MAX_DICE or not 1 <= sides <= LOSS_MAX_SIDES:
        raise ValidationError(Msg("rs3_invalid"))
    mod = int(m.group(5)) * (-1 if m.group(4) == "-" else 1) if m.group(4) else 0
    shown = f"{count}D{sides}" + (f"{m.group(4)}{m.group(5)}" if m.group(4) else "")
    return Side(count, sides, mod, shown)


def parse_loss(text: object) -> Tuple[Side, Optional[Side]]:
    """(the loss, None) for a loss typed for this result; (success side, failure side) for the notation A/B."""
    t = str(text or "").strip().replace(" ", "")
    if not t or len(t) > MAX_LOSS_TEXT or not t.isascii():
        raise ValidationError(Msg("rs3_invalid"))
    parts = t.split("/")
    if len(parts) == 1:
        return _side(parts[0]), None
    if len(parts) == 2:
        return _side(parts[0]), _side(parts[1])
    raise ValidationError(Msg("rs3_invalid"))


@dataclass(frozen=True)
class SanityLoss:
    """A loss entered for one roll, as stored on it."""
    roll_id: int
    player_id: str
    investigator_id: int
    investigator_name: str
    campaign_id: int
    campaign_name: str
    keeper_id: str
    typed: str
    side: str                     # the side used (`1D6`, `3`)
    dice: Tuple[int, ...]
    fumble: bool
    failed: bool
    loss: int
    old: int
    new: int
    maximum: int
    at: str
    event_id: Optional[int] = None    # the campaign event that took the Sanity (None for a loss of 0)
    replayed: bool = False
    # (cocbot.campaigns.sanity_used): the creature the loss is to (None: none named), the most it costs in one
    # encounter, what was lost to it before this loss, and the loss rolled before it was cut to fit under that cap
    creature: Optional[str] = None
    cap: Optional[int] = None
    had: Optional[int] = None
    uncut: Optional[int] = None
    # (cocbot.campaigns.hardened): the loss as rolled when Mythos Hardened halved it (None: not halved), and
    # whether this loss set the mark
    halved_from: Optional[int] = None
    hardened_set: bool = False
    hardened_withdrawn: bool = False     # read from the correction, including on a replay

    shown: Optional[str] = None

    @property
    def lost(self) -> int:
        """The Sanity actually lost (a loss past 0 stops there)."""
        return self.old - self.new


class AlreadyApplied(Exception):
    """The roll's loss is stored already: nothing was written. ``loss`` is the stored one."""

    def __init__(self, loss: SanityLoss):
        super().__init__("already applied")
        self.loss = loss


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _stamp(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _roll(conn: sqlite3.Connection, roll_id: int):
    from cocbot.rolls.service import RollService
    return RollService(conn)._get(int(roll_id))


def is_sanity_roll(roll) -> bool:
    """A participant's public SAN check in a campaign: the rolls that get the button."""
    return (roll is not None and roll.subject_kind == "characteristic" and roll.subject_key == "SAN"
            and roll.luck_scope == "campaign" and roll.campaign_id is not None and roll.investigator_id is not None
            and roll.attempt == "original" and not roll.private)


def entry_expired(roll, now=None):
    return age_seconds(roll.created_at, now or _now()) > WINDOW_SECONDS


def stored(conn: sqlite3.Connection, roll_id: int) -> Optional[SanityLoss]:
    r = conn.execute("SELECT sanity_loss_json FROM coc_roll_details WHERE roll_id=?", (int(roll_id),)).fetchone()
    if r is None or not r[0]:
        return None
    d = json.loads(r[0])
    d["dice"] = tuple(d.get("dice") or ())
    if d.get("hardened_set"):
        from cocbot.campaigns.hardened import HARDENED
        latest = conn.execute(
            "SELECT removed_at FROM campaign_conditions WHERE campaign_id=? AND investigator_id=? AND bot_key=? "
            "AND state_source=? ORDER BY condition_id DESC LIMIT 1",
            (d["campaign_id"], d["investigator_id"], HARDENED, d["event_id"])).fetchone()
        d["hardened_withdrawn"] = bool(latest and latest[0])
    return SanityLoss(**d, shown=shown_ids.shown(conn, roll_id))


def _chain_ids(conn: sqlite3.Connection, roll_id: int) -> List[int]:
    from cocbot.pulp.roll_talents import chain, replaced_by
    ids = list(chain(conn, roll_id))
    later = replaced_by(conn, roll_id)
    while later is not None and later not in ids:
        ids.append(later)
        later = replaced_by(conn, later)
    return ids


def chain_loss(conn: sqlite3.Connection, roll_id: int) -> Optional[SanityLoss]:
    """The loss stored on this roll or on any roll of its chain of talent replacements."""
    ids = _chain_ids(conn, roll_id)
    found = [x for x in (stored(conn, rid) for rid in ids) if x is not None]
    return next((x for x in found if is_standing(conn, x)), found[0] if found else None)


def latest_reverted_loss_event(conn: sqlite3.Connection, roll_id: int) -> Optional[int]:
    """A renewal follows the newest reverted loss, regardless of roll order."""
    ids = _chain_ids(conn, roll_id)
    marks = ",".join("?" for _ in ids)
    return conn.execute(
        "SELECT max(e.event_id) FROM coc_roll_details r JOIN campaign_events e "
        "ON e.event_id=json_extract(r.sanity_loss_json, '$.event_id') "
        f"WHERE r.roll_id IN ({marks}) AND e.reverted_by_event_id IS NOT NULL", ids).fetchone()[0]


def is_standing(conn: sqlite3.Connection, rec: SanityLoss) -> bool:
    """Whether a stored loss still stands: a loss of 0 (no event: nothing to revert) always does; any other
    until the Keeper reverts its Sanity line."""
    if rec.event_id is None:
        return True
    r = conn.execute("SELECT reverted_by_event_id FROM campaign_events WHERE event_id=?", (int(rec.event_id),)).fetchone()
    return r is not None and r[0] is None


def roll_of_loss(conn: sqlite3.Connection, campaign_id: int, investigator_id: int, event_id: int) -> Optional[int]:
    """The roll whose Keeper's form took this Sanity loss (a SAN line of History), or the loss an insanity line
    names as its own (its typed reference), for this campaign and investigator only; None for a loss typed by hand
    or for anything else. No other reference is followed: a ref_id can name another table's row."""
    def line(event):
        return conn.execute("SELECT kind, field, ref_id FROM campaign_events WHERE event_id=? AND campaign_id=? "
                            "AND investigator_id=?", (int(event), int(campaign_id), int(investigator_id))).fetchone()
    row = line(event_id)
    if row and row[0] == ek.SANITY_INSANITY and row[2] is not None:
        event_id, row = int(row[2]), line(row[2])
    if not row or row[0] != ek.RESOURCE or row[1] != "san":
        return None
    found = conn.execute("SELECT roll_id FROM coc_roll_details WHERE campaign_id=? AND investigator_id=? "
                         "AND json_extract(sanity_loss_json, '$.event_id')=?",
                         (int(campaign_id), int(investigator_id), int(event_id))).fetchone()
    return int(found[0]) if found else None


def failed_reminder(conn: sqlite3.Connection, keeper_id: object, roll, *, held=False) -> Optional[Tuple[str, bool]]:
    """A failed roll's row on the Keeper's waiting list (cocbot.campaigns.waiting): (kind, whether /rolls can reopen
    it now). A failed push is the Keeper's consequence; a failed SAN roll asks for an involuntary action. Once the loss
    entered for it was reverted, the row says so (and that the roll still failed) while the loss can be entered again,
    now or once a pending bout decision for it is answered; it is gone (None) when it cannot."""
    if roll.attempt == "pushed":
        return "push_failed", False
    enter = can_enter(conn, keeper_id, roll.id, held=held)
    rec = chain_loss(conn, roll.id)
    if rec is not None and not is_standing(conn, rec):
        if enter:
            return "loss.reverted", True
        pending = pending_bout(conn, roll.id)
        later = pending is not None and can_enter(conn, keeper_id, roll.id, decision=pending, held=held)
        return ("loss.reverted", False) if later else None
    return "involuntary", enter


def standing_loss(conn: sqlite3.Connection, roll_id: int) -> Optional[SanityLoss]:
    """The loss the Keeper's form took for this roll (or its chain) that still stands, or None."""
    rec = chain_loss(conn, roll_id)
    return rec if rec is not None and is_standing(conn, rec) else None


def closed_unentered(conn, roll):
    """The Keeper can no longer record this loss, even through a saved bout answer."""
    return (is_sanity_roll(roll) and not roll.replaced_by and entry_expired(roll)
            and not standing_loss(conn, roll.id) and not pending_bout(conn, roll.id)
            and not continued_bout(conn, roll.id))


def expired_message(conn, roll):
    from cocbot.campaigns.standing import refusal
    cid, iid = roll.campaign_id, roll.investigator_id
    camp = CampaignService(conn).campaign(cid)
    active = camp and not refusal(conn, cid, iid)
    return Msg("rs3_expired" if active else "sanity_window_away", name=roll.investigator_name or "?",
               iid=iid, campaign=camp.name if camp else "?", cid=cid)


def continued_bout(conn, roll_id):
    """Only a ruling on a submitted loss settles that loss."""
    row = conn.execute(
        "SELECT answer FROM questions WHERE roll_id=? AND kind='bout' AND status='answered' "
        "AND json_type(snapshot,'$.data.loss') IS NOT NULL ORDER BY question_id DESC LIMIT 1",
        (roll_id,)).fetchone()
    return bool(row and row[0] == "still")


def can_offer(conn: sqlite3.Connection, roll) -> bool:
    """Whether the roll's message carries the "Sanity loss" button now: no loss yet, or one the Keeper can still
    revert and enter again (the button stays on the roll for that; pressed while the loss stands it says
    so). A loss of 0 cannot be reverted, so its button goes; so does that of a reverted loss already reduced with Luck."""
    if not is_sanity_roll(roll) or roll.replaced_by is not None:
        return False
    rec = chain_loss(conn, roll.id)
    if rec is None:
        return True
    if is_standing(conn, rec):      # a loss reduced with Luck is corrected with /keeper adjust only
        return rec.event_id is not None and reduction(conn, rec.roll_id) is None
    return reduction(conn, rec.roll_id) is None


def _gate(svc: CampaignService, keeper_id: object, roll, now: datetime, *, decision=None, held=False) -> None:
    """Every refusal of a press, in order; AlreadyApplied when the loss is stored."""
    if not is_sanity_roll(roll):
        raise NotFound(Msg("roll_not_found"))
    if not audience.is_gm(svc.conn, roll.campaign_id, keeper_id):
        raise InvalidState(Msg("rs3_keeper_only"))
    done = chain_loss(svc.conn, roll.id)
    if done is not None and is_standing(svc.conn, done):
        raise AlreadyApplied(done)
    if done is not None and reduction(svc.conn, done.roll_id) is not None:
        # the reverted loss was reduced with Luck: a second loss on this roll would meet that reduction's
        # request id; the Keeper enters the corrected loss by hand
        raise InvalidState(Msg("rs3_reopen_reduced"))
    if roll.replaced_by is not None:
        raise InvalidState(Msg("rs3_replaced", id=roll.related[roll.replaced_by]))
    here = svc.campaign_for_channel(roll.channel_id, parent_id=roll.thread_parent)
    if here is None or here.id != roll.campaign_id:          # the roll's channel was unlinked since
        raise InvalidState(Msg("rs3_unlinked"))
    if entry_expired(roll, now):
        # The loss was entered before the bout question was saved. The write
        # ends the bout itself before applying the loss, but the question is still open.
        key = decision or getattr(svc.conn, "answering_id", None)
        if not key or not svc.conn.execute(
                "SELECT 1 FROM questions WHERE question_id=? AND roll_id=? AND status='open' "
                "AND kind='bout' AND json_type(snapshot,'$.data.loss') IS NOT NULL", (key, roll.id)).fetchone():
            if pending_bout(svc.conn, roll.id):
                raise InvalidState(Msg("fx18w_keeper"))
            if continued_bout(svc.conn, roll.id):
                raise InvalidState(Msg("fx13z_bout_still_closed", name=roll.investigator_name or "?"))
            raise InvalidState(expired_message(svc.conn, roll))
    if held:
        return
    p = svc.participant(roll.campaign_id, roll.investigator_id)
    if p is None or p.status != "active":
        raise InvalidState(Msg("rs3_left", name=roll.investigator_name or "?"))


def pending_bout(conn, roll_id):
    """Only the current bout can still claim a loss. Older decisions may be stale."""
    row = conn.execute(
        "SELECT question_id, campaign_id, investigator_id, bout_id FROM questions "
        "WHERE roll_id=? AND kind='bout' AND status='open' AND json_type(snapshot,'$.data.loss') IS NOT NULL "
        "ORDER BY question_id DESC LIMIT 1", (roll_id,)).fetchone()
    if row:
        from cocbot.campaigns.sanity_bouts import open_bout
        current = open_bout(conn, row[1], row[2])
        if current and current[0] == row[3]:
            return row[0]
    return None


def check_press(conn: sqlite3.Connection, keeper_id: object, roll_id: int, now: Optional[datetime] = None,
                *, decision=None):
    """The button press, before the form opens: the roll, or the refusal the writer would give."""
    roll = _roll(conn, roll_id)
    from cocbot.campaigns.standing import require_roll      # an ended campaign, a hero gone
    require_roll(conn, roll)
    _gate(CampaignService(conn), keeper_id, roll, now or _now(), decision=decision)
    pending = pending_bout(conn, roll_id)
    if pending and pending != (decision or getattr(conn, "answering_id", None)):
        raise InvalidState(Msg("fx18w_keeper"))
    return roll


def can_enter(conn, keeper_id, roll_id: int, *, decision=None, held=False) -> bool:
    """Use the actual button's gate for both the Console and recovered controls."""
    try:
        if held:
            # Read the outstanding consequence without authorising a press while away.
            _gate(CampaignService(conn), keeper_id, _roll(conn, roll_id), _now(), decision=decision, held=True)
            pending = pending_bout(conn, roll_id)
            return not pending or pending == decision
        check_press(conn, keeper_id, roll_id, decision=decision)
    except (AlreadyApplied, CharacterError):
        return False
    return True


def apply_loss(conn: sqlite3.Connection, keeper_id: object, roll_id: int, typed: object,
               now: Optional[datetime] = None, creature: object = None) -> SanityLoss:
    """The form: decide the loss for the roll's result, roll its dice, write it once through /adjust's writer.
    creature (optional): the loss is to that creature and is cut to what is left under its cap (the maximum of
    the failure side, or of the one side typed), the dice still rolled and shown."""
    from cocbot.campaigns import sanity_used as SU
    now = now or _now()
    success, failure = parse_loss(typed)
    roll = check_press(conn, keeper_id, roll_id, now)          # refusals before any die is rolled
    result = outcome(roll)
    fumble = result.fumble
    failed = not result.passed
    side = failure if failure is not None and failed else success
    rolled, loss = side.roll(fumble)
    from cocbot.campaigns import hardened as H              # halved once, before the creature's cap
    rolled_loss = loss
    loss, was_halved = H.halved_loss(conn, roll.campaign_id, roll.investigator_id, loss)
    halved_from = rolled_loss if was_halved else None
    tag = SU.shown_as(conn, roll.campaign_id, creature) if SU.creature_key(creature) else None
    cap = had = uncut = None
    if tag is not None:
        cap = (failure if failure is not None else success).maximum
        found = SU.tally_of(conn, roll.campaign_id, roll.investigator_id, tag)
        had = found.lost if found is not None else 0
        uncut, loss = loss, max(0, min(loss, cap - had))
    out: List[SanityLoss] = []

    def resolve(svc: CampaignService):
        _gate(svc, keeper_id, _roll(svc.conn, roll_id), now)    # again, under the write lock
        camp = svc.campaign(roll.campaign_id)
        return camp, svc.entry(keeper_id, roll.campaign_id, roll.investigator_id).investigator

    def after(svc: CampaignService, camp, inv, changes) -> None:
        old, maximum = resource_value(inv, "san"), resource_max(inv, "san")
        if old is None or maximum is None:
            raise InvalidState(Msg("resource_unknown_max", field="SAN"))
        old = min(int(old), int(maximum))               # as the writer reads it
        new = changes[0].new if changes else old
        event_id = None
        if new != old:                                  # the resource event the writer just logged
            event_id = svc.conn.execute("SELECT MAX(event_id) FROM campaign_events WHERE campaign_id=? AND "
                                        f"investigator_id=? AND kind='{ek.RESOURCE}' AND field='san'",
                                        (camp.id, inv.id)).fetchone()[0]
        rec = SanityLoss(roll.id, str(roll.user_id), int(inv.id), inv.name, camp.id, camp.name, str(keeper_id),
                         str(typed).strip()[:MAX_LOSS_TEXT], side.text, rolled, fumble, failed, loss, old, new,
                         int(maximum), _stamp(now), event_id=event_id, creature=tag, cap=cap, had=had, uncut=uncut,
                         halved_from=halved_from, shown=roll.shown,
                         hardened_set=bool(new < old) and H.check(svc, camp.id, inv.id, keeper_id))
        d = dict(rec.__dict__)
        d.pop("shown")
        d.pop("replayed")
        d.pop("hardened_withdrawn")
        for k in ("creature", "cap", "had", "uncut", "halved_from"):   # a loss with no creature is stored
            if d[k] is None:                                           # as before (nor a halving)
                d.pop(k)
        if not d["hardened_set"]:
            d.pop("hardened_set")
        d["dice"] = list(rec.dice)
        # a loss entered again after the Keeper reverted the first one replaces that record (the reverted
        # Sanity line stays in the history); _gate decided under this lock that the stored one no longer stands
        prior = svc.conn.execute("SELECT sanity_loss_json FROM coc_roll_details WHERE roll_id=?", (roll.id,)).fetchone()[0]
        if prior is not None and is_standing(svc.conn, stored(svc.conn, roll.id)):
            raise InvalidState(Msg("rs3_already"))
        value = json.dumps(d, ensure_ascii=False, sort_keys=True)
        if not roll_details.save_loss(svc.conn, roll.id, value, prior):
            raise InvalidState(Msg("rs3_already"))
        out.append(rec)

    raw = {"san": f"-{min(loss, 999)}"} if loss else {}
    quick_adjust(conn, keeper_id, resolve, raw, after=after)
    return out[0]


# --- Pulp: the player reduces the loss with Luck -------------------------------------------------------------------

def reduce_key(roll_id: int) -> str:
    """The request id of the reduction of one roll's loss (one per roll: a second one replays the first)."""
    return f"rs3-sanity-{int(roll_id)}"


def reduction(conn: sqlite3.Connection, roll_id: int):
    """The reduction already made for this roll's loss (a PulpActionResult), or None."""
    from cocbot.pulp.service import _result_from_row
    r = conn.execute("SELECT * FROM pulp_events WHERE request_id=?", (reduce_key(roll_id),)).fetchone()
    return None if r is None else _result_from_row(r, replayed=True)


def check_reduce(conn: sqlite3.Connection, player_id: object, roll_id: int,
                 now: Optional[datetime] = None) -> SanityLoss:
    """The player's "Reduce with Luck" press: the stored loss, or the refusal."""
    rec = stored(conn, roll_id)
    if rec is None or rec.loss < 1:
        raise NotFound(Msg("roll_not_found"))
    if str(player_id) != rec.player_id:
        raise InvalidState(Msg("rs3_reduce_not_yours", name=rec.investigator_name))
    from cocbot.campaigns.standing import require       # an ended campaign, a hero gone
    require(conn, rec.campaign_id, rec.investigator_id)
    if age_seconds(rec.at, now or _now()) > WINDOW_SECONDS:
        raise InvalidState(Msg("rs3_reduce_expired"))
    if rec.event_id is not None:
        r = conn.execute("SELECT reverted_by_event_id FROM campaign_events WHERE event_id=?", (rec.event_id,)).fetchone()
        if r is None or r[0] is not None:               # the Keeper reverted the loss: nothing to reduce
            raise InvalidState(Msg("rs3_reduce_reverted"))
        # A conversion at zero cost has no later Sanity loss to block reducing its trigger.
        if conn.execute(f"SELECT 1 {history.BY_BELIEF} AND kind='{ek.BELIEF}'", (rec.event_id,)).fetchone():
            raise InvalidState(Msg("fx17c3_converted_already"))
        from cocbot.campaigns.sanity_day import int_rolled
        if int_rolled(conn, rec.campaign_id, rec.investigator_id, rec.event_id):     # the INT roll came first
            raise InvalidState(Msg("rs3_reduce_int_done", name=rec.investigator_name))
    if later_loss_stands(conn, rec):
        raise InvalidState(Msg("cs_s_reduce_later_loss", name=rec.investigator_name))
    return rec


def later_loss_stands(conn: sqlite3.Connection, rec: SanityLoss) -> bool:
    """(the bot's own rule, docs/PULP.md): a reduction gives back Sanity to SAN as it stands now,
    which is only right while no later loss of the investigator's stands: a later loss stopped at 0 (permanent
    insanity) would otherwise be partly undone. Later: a Sanity line logged after this loss's own that lowered SAN and
    is not reverted (a Keeper's revert is not a loss), or a loss entered later on another Sanity roll that still
    stands (one stopped at 0 logs no line). Every writer of a participant's current Sanity logs
    a campaign line with field 'san' and the old and new values (/adjust and /keeper adjust, a loss post, a Pulp table
    result and psychoanalysis's fumble: 'resource'; self-help and a sheet change followed by keeper_sheet.follow_change,
    a Keeper's /keeper change or the player's own edit: event_kinds.SAN_OUTSIDE_DAY; a Cthulhu Mythos gain capping Sanity:
    event_kinds.SANITY_MYTHOS_SAN). The score view includes caps inside talent awards too."""
    if rec.event_id is not None:
        for old, new in conn.execute(
                "SELECT old_value, new_value FROM campaign_score_history WHERE campaign_id=? AND investigator_id=? AND "
                "field='san' AND event_id>? AND reverted_by_event_id IS NULL AND "
                "reverts_event_id IS NULL", (rec.campaign_id, rec.investigator_id, rec.event_id)):
            try:
                if int(new) < int(old):
                    return True
            except (TypeError, ValueError):
                continue
    for (rid,) in conn.execute("SELECT roll_id FROM coc_roll_details WHERE investigator_id=? AND campaign_id=? AND roll_id<>? "
                               "AND sanity_loss_json IS NOT NULL", (rec.investigator_id, rec.campaign_id, rec.roll_id)):
        other = stored(conn, rid)
        if other is not None and other.loss >= 1 and is_standing(conn, other):
            then, at = stored_time(other.at), stored_time(rec.at)
            if then is None or at is None or then > at:
                return True
    return False


def _still_lost(rec: SanityLoss, san) -> int:
    """The loss as it was made (what it took off the Sanity). The reduction gives back the difference
    between that and the loss as reduced, added to SAN as it stands now, whatever changed it in between (never above
    the maximum: PulpService). The san argument is kept for the callers."""
    return rec.lost


def offers_reduce(conn: sqlite3.Connection, rec: SanityLoss) -> bool:
    """Whether the loss's post carries "Reduce with Luck": a loss that took Sanity, after a failed Sanity
    roll (Pulp Cthulhu p. 61), or after a success for a hero holding the Resilient talent, whose own reduction is not
    tied to a failure (p. 25)."""
    if rec.lost <= 0:
        return False
    if rec.failed and _halving_on(conn, rec):       # with the campaign's halving off, Resilient only
        return True
    from cocbot.db import repo_investigators as repo
    return "resilient" in repo._talent_keys(conn, int(rec.investigator_id))


def _halving_on(conn: sqlite3.Connection, rec: SanityLoss) -> bool:
    """Whether the loss's campaign allows halving a Sanity loss with Luck (its rule; on where it cannot be read)."""
    if getattr(rec, "halved_from", None) is not None:   # Mythos Hardened halved it; never twice (ours)
        return False
    try:
        return bool(CampaignService(conn).channel_rules(rec.campaign_id)[1].pulp_halve_san)
    except Exception:                               # noqa: BLE001 - the button is offered, the press decides
        return True


def _halving_refusal(rec: SanityLoss, halve: bool) -> None:
    """Halving is for a failed Sanity roll only (Pulp Cthulhu p. 61)."""
    if halve and not rec.failed:
        raise InvalidState(Msg("sw_s_halve_success", name=rec.investigator_name))
    if halve and getattr(rec, "halved_from", None) is not None:     # halved once already (ours)
        raise InvalidState(Msg("b16n_reduce_hardened", name=rec.investigator_name))


def reduce(conn: sqlite3.Connection, player_id: object, roll_id: int, guild_id: object, channel_id: object,
           resilient: int = 0, expect=None, now: Optional[datetime] = None, halve: bool = True):
    """Charge the Luck /pulp sanity would charge for this loss and give back what it removes (PulpService).
    halve False: Resilient points alone, as /pulp sanity halve:False (the campaign may turn halving off too)."""
    from cocbot.pulp.service import PulpService
    prior = reduction(conn, roll_id)
    if prior is not None:
        return prior
    rec = check_reduce(conn, player_id, roll_id, now)
    _halving_refusal(rec, halve)
    svc = PulpService(conn)
    san = svc.acting_hero(player_id, guild_id, channel_id, bound=rec.investigator_id).inv.san
    return svc.halve_sanity(player_id, rec.loss, resilient, halve=bool(halve), guild_id=guild_id,
                            channel_id=channel_id, request_id=reduce_key(roll_id), expect=expect,
                            already_lost=_still_lost(rec, san))


def preview_reduce(conn: sqlite3.Connection, player_id: object, roll_id: int, guild_id: object, channel_id: object,
                   resilient: int = 0, now: Optional[datetime] = None, halve: bool = True):
    """(the stored loss, the PulpPreview of the reduction) for the private confirmation."""
    from cocbot.pulp.service import PulpService
    rec = check_reduce(conn, player_id, roll_id, now)
    if reduction(conn, roll_id) is not None:
        raise InvalidState(Msg("rs3_reduce_done_already"))
    _halving_refusal(rec, halve)
    svc = PulpService(conn)
    hero = svc.acting_hero(player_id, guild_id, channel_id, bound=rec.investigator_id)
    if hero.inv.id != rec.investigator_id:
        raise InvalidState(Msg("rs3_left", name=rec.investigator_name))
    plan = svc.preview(player_id, "halve_sanity", guild_id, channel_id, loss=rec.loss, use_resilient=resilient,
                       bound=rec.investigator_id,
                       halve=bool(halve), already_lost=_still_lost(rec, hero.inv.san))
    return rec, plan, tuple(hero.inv.talents)


__all__ = ["AlreadyApplied", "SanityLoss", "Side", "WINDOW_SECONDS", "apply_loss", "can_offer", "chain_loss",
           "check_press", "check_reduce", "is_sanity_roll", "offers_reduce", "is_standing", "standing_loss", "parse_loss", "preview_reduce", "reduce", "reduce_key",
           "latest_reverted_loss_event", "reduction", "stored"]
