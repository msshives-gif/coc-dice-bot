"""Talent choices, awards, removal and random draws for Pulp heroes."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from cocbot import event_kinds as ek, specializations as specs
from engine.storage.one_tx import one_tx
from cocbot.campaigns.service import CampaignService
from cocbot.characters.collection import touch
from cocbot.characters.models import Investigator, STATUS_DRAFT
from cocbot.characters.service import InvestigatorService
from cocbot.db import repo_investigators as repo
from engine.errors import InvalidState, NotFound, ValidationError
from engine.text.i18n import Msg, render
from cocbot.pulp import data, rules as R
from cocbot.pulp.hero_creation import HeroCreation
from cocbot.specializations import prepare


def text_choice_example(key: str, lang: str) -> str:
    """One literal answer for a Lore or free-text input."""
    code = {"lore": "section_choice_hint", "animal_companion": "animal_choice_example"}.get(key, "hc_text_ph")
    return render(code, "zh" if lang == "zh" else "en")


class ChoiceChanged(Exception):
    """An award changed after this copy showed its saved choice."""


def choice_kind(key: str) -> Optional[str]:
    """The kind of choice a talent asks for (data.CHOICE_KINDS), None when it asks for none."""
    t = data.talent(str(key))
    return t.choice.get("kind") if t is not None and t.choice else None


def needs_choice(key: str) -> bool:
    """A held talent (characters.models.HeldTalent) that asks for a choice not made yet."""
    return choice_kind(key) is not None and not getattr(key, "note", None)


TALENT_KINDS = ("pulp", "insane")


# Which sources each kind of talent may come from (investigator_talents CHECK lists the values).
_SOURCES = {"pulp": ("creation", "award"), "insane": ("insanity",)}
CHOICE_TEXT_MAX = 60           # a talent's free-text choice (Gadget, Animal Companion)


@dataclass(frozen=True)
class TalentChange:
    investigator: Investigator
    talent_key: str
    kind: str
    source: str
    added: bool
    skill_changes: Tuple[Tuple[str, int, int], ...]   # (skill, before, after) from a starting_skill effect
    campaigns: Tuple[int, ...] = ()           # campaigns whose history got an event for the change
    san_before: Optional[int] = None          # the sheet's current SAN before and after the change, as the
    san_after: Optional[int] = None           # sheet shows it (Investigator.san: capped, POW when never edited;
    san_max: Optional[int] = None             # adding Mythos Knowledge may lower it to the new maximum)
    hardened: bool = False


def random_talents(n: int, rng, exclude: Sequence[str] = ()) -> List[R.RolledTalent]:
    """docs/PULP.md 1.8 (see ``rules.random_talents``): talents in ``exclude`` are never rolled."""
    return R.random_talents(n, rng, exclude=exclude)


class HeroTalents(HeroCreation):
    """Share the draft writers and log later talent changes. No subclass methods are needed."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.investigators = InvestigatorService(conn)
        self.campaigns = CampaignService(conn)

    def _after_creation(self, actor_id: object, investigator_id: int) -> Investigator:
        """Talents change after creation only; a draft's talents belong to the Talents step."""
        inv = self._pulp(actor_id, investigator_id, draft=False)
        if inv.status == STATUS_DRAFT:
            raise InvalidState(Msg("pulp_talent_draft"))
        return inv

    def _log_talent_change(self, actor_id: object, inv: Investigator, name: str, added: bool,
                           award=None) -> Tuple[Tuple[int, ...], bool]:
        """One audited event per active campaign the hero plays in, inside the caller's transaction
        (the Keepers see it in the campaign history). Returns the campaign ids and whether the gain set a mark."""
        from cocbot.campaigns import hardened
        marked = False
        out = []
        for camp in self.campaigns.participations(inv.id):
            if camp is None or camp.status != "active":
                continue
            event = self.campaigns.log_event(camp.id, actor_id, ek.PULP_TALENT_ADD if added else ek.PULP_TALENT_REMOVE,
                                        inv.id, "talent", None if added else name, name if added else None)
            if award:
                from cocbot.campaigns.keeper_talents import record_effects
                row, changes = award
                record_effects(self.conn, event, row, changes)
                if {"cthulhu_mythos", "SAN"} & changes.keys():
                    marked |= hardened.check(self.campaigns, camp.id, inv.id, actor_id, event)
            out.append(camp.id)
        return tuple(out), marked

    def add_talent(self, actor_id: object, investigator_id: int, talent_key: str, kind: str,
                   source: str, channel_id: Optional[object] = None, *,
                   expect_rev: Optional[int] = None) -> TalentChange:
        """docs/PULP.md 2.19, 3.3: a talent awarded later (kind 'pulp', source 'award') or an insane
        talent (kind 'insane', source 'insanity'; keys from ``rules.insane_talents``). Finished, non-archived
        Pulp heroes only: a draft is refused (the Talents step owns creation talents). A
        starting_skill effect (Mythos Knowledge) raises that skill to its value if it is lower. Each
        active campaign the hero plays in gets an audited event. The change reports current SAN
        as the sheet shows it (``Investigator.san``), the one value in every channel (migration 108); a stored value
        above the new maximum is lowered to it (_finish)."""
        self.investigators.check_current(actor_id, investigator_id, expect_rev)    # first: out of date before anything
        inv = self._after_creation(actor_id, investigator_id)
        key = str(talent_key or "").strip().lower()
        if kind not in TALENT_KINDS or source not in _SOURCES[kind] or (
                source == "creation" and inv.status != STATUS_DRAFT):
            raise ValidationError(Msg("talent_source_invalid", kind=str(kind), source=str(source)))
        catalogue = data.talents() if kind == "pulp" else R.insane_talents()
        key = R.talent_key_for(key, catalogue) or key                # by key or by name
        if key not in catalogue:
            raise ValidationError(Msg("talent_unknown", key=key))
        if key in inv.talents:
            raise ValidationError(Msg("talent_already_held", key=catalogue[key].name))
        starts = self._start_gate(inv, [key])
        with one_tx(self.conn):
            touch(self.conn, inv.id, expect_rev)
            self._clear_base_values(inv, starts)
            repo.add_talent(self.conn, inv.id, key, kind, source)
            changes = self._apply_start(actor_id, inv, key)
            self._finish(actor_id, inv)
            fresh = self.investigators.get(actor_id, inv.id)
            # A player award isn't revertible, but its scores belong to the same
            # timeline as a Keeper award. Skill pairs carry [value, source].
            effects = {k: [[a, None], [b, None]] for k, a, b in changes}
            if fresh.san != inv.san:
                effects["SAN"] = [inv.san, fresh.san]
            award = ((key, kind, source, None), effects) if effects else None
            campaigns, marked = self._log_talent_change(actor_id, inv, catalogue[key].name, True, award)
        return TalentChange(fresh, key, kind, source, True, changes, campaigns, san_before=inv.san, san_after=fresh.san,
                            san_max=fresh.derived().san_max, hardened=marked)

    def remove_talent(self, actor_id: object, investigator_id: int, talent_key: str,
                      expect_rev: Optional[int] = None) -> TalentChange:
        """Remove a talent from a finished, non-archived Pulp hero (a draft is refused). The hero's
        skills are not changed (progression is manual). Each active campaign the hero plays in gets an
        audited event."""
        self.investigators.check_current(actor_id, investigator_id, expect_rev)    # first: out of date before anything
        inv = self._after_creation(actor_id, investigator_id)
        key = str(talent_key or "").strip().lower()
        held_rows = repo.load_talents(self.conn, inv.id)
        key = R.talent_key_for(key, [r[0] for r in held_rows]) or key   # by key or by name
        row = next((r for r in held_rows if r[0] == key), None)
        if row is None:
            raise NotFound(Msg("talent_not_held", key=key))
        before = dict(inv.skills)
        with one_tx(self.conn):
            touch(self.conn, inv.id, expect_rev)
            if key == R.PSYCHIC_TALENT:
                from cocbot.pulp.psychic_points import leaving_power
                why = leaving_power(self.investigators.get(actor_id, inv.id), None)
                if why:
                    raise InvalidState(why)
            repo.remove_talent(self.conn, inv.id, key)
            name = (data.talent(key).name if data.talent(key) else
                    R.insane_talents()[key].name if key in R.insane_talents() else key)
            campaigns, _ = self._log_talent_change(actor_id, inv, name, False)
            self._finish(actor_id, inv)
        fresh = self.investigators.get(actor_id, inv.id)
        changes = tuple((k, before.get(k, 0), fresh.skills.get(k, 0)) for k in sorted(set(before) | set(fresh.skills))
                        if before.get(k, 0) != fresh.skills.get(k, 0))
        return TalentChange(fresh, key, row[1], row[2], False, changes, campaigns)

    # --- the choice a talent is taken with (talents.json "choice") ---------------------------
    def choice_options(self, talent_key: str, investigator_id: Optional[int] = None) -> List[str]:
        """The skill keys a "skill" choice offers, in order ([] for any other talent). Where the list holds every
        fixed member of a family (Fast Load: all the Firearms), the investigator's own specializations of that
        family follow (cocbot.specializations; a new one is named where points or a value are given)."""
        t = data.talent(talent_key)
        if t is None or not t.choice or t.choice.get("kind") != "skill":
            return []
        keys = data.expand_skills(t.choice.get("from", ()), self.conn)
        families = specs.families_listed(keys, specs.slot_families(self.conn))
        if families and investigator_id is not None:
            keys += [k for k in specs.held(self.conn, investigator_id) if specs.family_of(k) in families]
        return [k for k in dict.fromkeys(keys) if not specs.is_family(k)]

    def choice_example(self, key: str, iid: int, lang: str = "en") -> str:
        """One answer the player can paste, even on a bilingual sheet."""
        from cocbot.db.repo_skill_defs import skill_names
        lang = "zh" if lang == "zh" else "en"
        options = self.choice_options(key, iid)
        if options:
            return skill_names(self.conn, lang)[options[0]]
        return text_choice_example(key, lang)

    def validate_choice(self, inv, t, value):
        """Validate a catalogue choice for either a player edit or a Keeper award."""
        kind, text = t.choice["kind"], " ".join(str(value or "").split())
        if kind == "skill":
            options = self.choice_options(t.key, inv.id)
            if text not in options:
                raise ValidationError(Msg("hc_choice_not_offered", talent=t.name,
                                          example=self.choice_example(t.key, inv.id)))
        elif kind == "lore":
            _, text, _ = prepare(self.conn, "lore", text)
        elif not text or len(text) > CHOICE_TEXT_MAX or "`" in text:
            raise ValidationError(Msg("hc_choice_text_bad", n=CHOICE_TEXT_MAX))
        return text

    def set_talent_choice(self, actor_id: object, investigator_id: int, talent_key: str, value: object,
                          expect_rev: Optional[int] = None, *, expect_note=...) -> Tuple[Investigator, str, Optional[str], str, bool]:
        """Make or change the choice of a held talent, a draft's or a finished hero's: (hero, talent key, the choice
        shown before or None, the choice shown now, whether saved). A "skill" choice is one of ``choice_options``; a "lore" choice
        a Lore specialization's name (checked as the naming screen checks it, nothing defined); a "text" choice up to
        CHOICE_TEXT_MAX characters on one line. A finished hero's change is logged in each active campaign it plays
        in, as talent changes are."""
        with one_tx(self.conn):
            return self._save_choice(actor_id, investigator_id, talent_key, value, expect_rev, expect_note)

    def _save_choice(self, actor_id, investigator_id, talent_key, value, expect_rev, expect_note):
        self.investigators.check_current(actor_id, investigator_id, expect_rev)
        inv = self._pulp(actor_id, investigator_id, draft=False)
        held = {str(k): k for k in inv.talents}
        key = R.talent_key_for(str(talent_key or ""), held) or str(talent_key or "").strip().lower()
        t = data.talent(key)
        if key not in held:
            raise NotFound(Msg("talent_not_held", key=t.name if t else key))
        if t is None or not t.choice:
            raise ValidationError(Msg("hc_no_choice", talent=t.name if t else key))
        text = self.validate_choice(inv, t, value)
        before = getattr(held[key], "shown", None)
        if inv.status != STATUS_DRAFT:
            saved = getattr(held[key], "note", None)
            if saved == text:
                return inv, key, before, before, False
            if expect_note is not ... and expect_note != saved:
                raise ChoiceChanged
        touch(self.conn, inv.id, expect_rev)
        if key == R.PSYCHIC_TALENT:
            from cocbot.pulp.psychic_points import leaving_power
            why = leaving_power(self.investigators.get(actor_id, inv.id), text)
            if why:
                raise InvalidState(why)
        repo.set_talent_note(self.conn, inv.id, key, text)
        fresh = self.investigators.get(actor_id, inv.id)
        now = next(k for k in fresh.talents if k == key)
        from cocbot.ui.talent_text import talent_display
        if inv.status != STATUS_DRAFT:
            for camp in self.campaigns.participations(inv.id):
                if camp is not None and camp.status == "active":
                    self.campaigns.log_event(camp.id, actor_id, ek.PULP_TALENT_CHOICE, inv.id, "talent",
                                        talent_display(held[key]) if before else t.name, talent_display(now))
        return fresh, key, before, now.shown or text, True

    def _apply_start(self, actor_id: object, inv: Investigator, key: str) -> Tuple[Tuple[str, int, int], ...]:
        t = data.talent(key)
        start = t.effects.get("starting_skill") if t else None
        if not start:
            return ()
        skill, value = start["skill"], int(start["value"])
        before = int(inv.skills.get(skill, 0))
        if inv.status == STATUS_DRAFT:
            return ((skill, before, max(before, value)),) if value > before else ()   # applied by the sync
        if value > before:
            repo.set_skill(self.conn, inv.id, skill, value)
            return ((skill, before, value),)
        return ()
