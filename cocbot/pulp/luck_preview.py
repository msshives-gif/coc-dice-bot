"""Acting heroes, Luck costs, refusals and the terms shared by previews and spending."""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from cocbot.campaigns.roster import CampaignContext
from cocbot.campaigns.rules import CampaignRules, standalone_profile
from cocbot.characters.collection import refuse_if_playing
from cocbot.characters.models import Investigator
from engine.errors import InvalidState, NotFound, ValidationError
from engine.text.i18n import Msg
from cocbot.pulp import data, rules as R
from cocbot.pulp.states import DEAD, DYING, held
from cocbot.pulp.talents import HeroTalents
from cocbot.rulesets import PULP


@dataclass(frozen=True)
class PulpExpectation:
    """The named subject, the price and the balance displayed in a preview."""
    investigator_id: int
    campaign_id: Optional[int]
    luck: int
    cost: int
    target_roll: Optional[int] = None         # Heavy Hitter: the attack the prompt named
    hardened_half: Optional[int] = None


@dataclass(frozen=True)
class ActingHero:
    """Which hero a table action acts on here (``PulpService.acting_hero``)."""
    inv: Investigator                         # campaign view inside a campaign
    ctx: Optional[CampaignContext]
    rules: CampaignRules


_Hero = ActingHero


@dataclass(frozen=True)
class PulpPreview:
    """What a Luck action would do, computed by the same terms the action uses, without rolling
    dice or writing anything (``PulpService.preview``). The action decides again when it runs."""
    kind: str
    investigator_id: int
    investigator_name: str
    campaign_id: Optional[int]
    campaign_name: Optional[str]
    luck: int
    cost: int                                 # Luck the action takes (avoid_death: all of it)
    luck_after: int
    hp: Optional[int] = None                  # scratch, avoid_death: hit points now and maximum
    hp_max: Optional[int] = None
    luck_min: Optional[int] = None            # avoid_death: Luck needed
    heal_bonus: Optional[int] = None          # avoid_death: the +1 on 1D6+1
    sanity_loss: Optional[int] = None         # halve_sanity: the loss as stated
    halve_cost: int = 0                       # halve_sanity: Luck for halving (0 when halving is off)
    sanity_half: Optional[int] = None         # halve_sanity: the loss after halving (before Resilient)
    sanity_loss_after: Optional[int] = None   # halve_sanity: the loss the Keeper applies
    halved: bool = False
    halve_allowed: bool = True                # halve_sanity: False when the campaign turns halving off
    resilient_points: int = 0
    round_number: Optional[int] = None        # stay_conscious
    round_costs: Tuple[int, ...] = ()         # stay_conscious: costs of rounds 1..max(round, 3)
    next_round_cost: Optional[int] = None
    talent_key: Optional[str] = None          # talent_spend
    talent_roll: Optional[int] = None         # Heavy Hitter: the attack it goes to, its skill and its roll
    talent_shown: Optional[str] = None
    talent_roll_subject: Optional[str] = None
    talent_roll_natural: Optional[int] = None
    san_before: Optional[int] = None          # halve_sanity: SAN now and after the remaining loss
    san_after: Optional[int] = None
    held_states: Optional[Tuple[str, ...]] = None   # avoid_death in a campaign: the bot's states held now
    warnings: Tuple[Msg, ...] = ()            # what the spend buys nothing for, as far as the bot knows
    hardened_half: Optional[int] = None

    def expected(self) -> PulpExpectation:
        """The expectation a confirmation of this preview carries to its action."""
        return PulpExpectation(self.investigator_id, self.campaign_id, self.luck, self.cost, self.talent_roll,
                               self.hardened_half)


def refuse_heal_marks(conn, hero, kind: str) -> None:
    """(Pulp Cthulhu pp. 66-67): in a Pulp campaign, healing a hero marked Dead is refused (Avoiding
    Certain Death is the only way back), and so are Medicine and natural healing for a hero marked Dying: only a First
    Aid success stabilises them, and the rest follows it. It's Only a Scratch on a dying hero is the Keeper's call
    (p. 61): its confirmation says so (cocbot.pulp.spend_warnings), it is not refused."""
    if hero.ctx is None or hero.rules.ruleset != PULP:
        return
    h = held(conn, hero.ctx.campaign.id, hero.inv.id)
    if DEAD in h:
        raise InvalidState(Msg("sw_w_heal_dead", name=hero.inv.name))
    if DYING in h and kind in ("medicine", "natural"):
        raise InvalidState(Msg(f"sw_w_heal_dying_{kind}", name=hero.inv.name))
    if kind == "medicine":      # the treatment is once until the next hit (one count with Heal)
        from cocbot.pulp.judged import medicine_heals
        heals = medicine_heals(conn, hero.ctx.campaign.id, hero.inv.id)
        if heals:
            first = heals[0]
            raise InvalidState(Msg("fxcls_med_pulp_heal_treated", name=hero.inv.name, source=first.source))


class LuckPreview(HeroTalents):
    """Resolve the hero and price the action without spending. No subclass methods are needed."""

    # =============================================================================================
    # actions at the table
    # =============================================================================================
    def acting_hero(self, actor_id: object, guild_id: Optional[object] = None,
                    channel_id: Optional[object] = None, *, bound=None) -> ActingHero:
        """Which hero a table action by ``actor_id`` acts on in this guild and channel, resolved exactly as
        the actions resolve it: a campaign participant's campaign view under the campaign's rule profile,
        otherwise the actor's active personal hero under its own ruleset. Raises the actions' refusals
        (``pulp_campaign_channel`` for a Keeper or non-member in a campaign channel, ``pulp_no_hero``)."""
        return self._resolve(actor_id, guild_id, channel_id, bound=bound)

    def _resolve(self, actor_id: object, guild_id: Optional[object], channel_id: Optional[object], *, bound=None) -> _Hero:
        ctx = self.campaigns.context(actor_id, channel_id)
        if ctx is not None:
            return _Hero(ctx.investigator, ctx, ctx.rules)
        if self.campaigns.campaign_for_channel(channel_id) is not None:
            # Keepers and non-members in a campaign channel: campaign tables never touch personal
            # sheets from there (as /check gives such a roll no Luck scope). Dispatcher decision.
            raise InvalidState(Msg("pulp_campaign_channel"))
        from cocbot.characters.acting import personal
        inv = personal(self.conn, actor_id, guild_id, bound=bound)
        if inv is None:
            raise NotFound(Msg("pulp_no_hero"))
        return _Hero(inv, None, standalone_profile(inv.ruleset))

    @staticmethod
    def _need(luck: int, cost: int) -> None:
        if luck < cost:
            raise InvalidState(Msg("pulp_luck_short", need=cost, have=luck))

    @staticmethod
    def hit_points(inv: Investigator) -> Tuple[int, int]:
        """(hit points, maximum) for Pulp hit-point arithmetic (scratch, avoid_death, heal, /pulp wound).
        Refused when either is unknown, or when the maximum is 0 (CON and SIZ so low that (CON+SIZ)/5,
        or /10 for low pulp, rounds to 0): no wound or healing can be worked out against it."""
        hp, hp_max = inv.hp, inv.derived().hp_max
        if hp is None or hp_max is None:
            raise InvalidState(Msg("pulp_hp_unknown"))
        if int(hp_max) < 1:
            raise InvalidState(Msg("pulp_hp_max_zero", name=inv.name))
        return int(hp), int(hp_max)

    @staticmethod
    def _positive(value: object, field: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValidationError(Msg("pulp_number_invalid", field=field))
        return value

    # --- the terms of each Luck action: refusals, cost and the numbers shown, no dice ------------------
    # Shared by the actions (inside their transaction) and by ``preview`` (read only), so a confirmation
    # can never show a cost or a refusal the action would not apply.
    def _scratch_terms(self, hero: _Hero, luck: int) -> Dict[str, object]:
        hp, hp_max = self.hit_points(hero.inv)
        refuse_heal_marks(self.conn, hero, "scratch")         # a hero marked Dead heals nothing
        if hp >= hp_max:
            raise InvalidState(Msg("pulp_scratch_full", hp=hp))
        self._need(luck, R.SCRATCH_COST)
        return {"cost": R.SCRATCH_COST, "luck_after": luck - R.SCRATCH_COST, "hp_before": hp, "hp_max": hp_max}

    def _avoid_death_terms(self, hero: _Hero, luck: int) -> Dict[str, object]:
        if not hero.rules.pulp_avoid_death:
            raise InvalidState(Msg("pulp_avoid_death_off"))
        if not R.avoid_death_eligible(luck):
            raise InvalidState(Msg("pulp_avoid_death_min", min=R.AVOID_DEATH_MIN, have=luck))
        if hero.ctx is not None:            # CON 0 is death; asked before the dice
            from cocbot.pulp.states import con_zero_refusal
            why = con_zero_refusal(self.campaigns, hero.ctx.campaign.id, hero.inv.id)
            if why is not None:
                raise InvalidState(why)
        hp, hp_max = self.hit_points(hero.inv)
        return {"cost": luck, "luck_after": 0, "hp_before": hp, "hp_max": hp_max}

    def _ignore_fumble_terms(self, hero: _Hero, luck: int) -> Dict[str, object]:
        cost = hero.rules.pulp_fumble_cost if hero.ctx is not None else R.FUMBLE_COST
        if not cost:
            raise InvalidState(Msg("pulp_fumble_off"))
        from cocbot.pulp.spend_warnings import fumble_refusal      # pp. 61-62: a weapon's fumble only
        why = fumble_refusal(self.conn, hero)
        if why is not None:
            raise InvalidState(why)
        self._need(luck, cost)
        return {"cost": cost, "luck_after": luck - cost}

    def _halve_sanity_terms(self, hero: _Hero, luck: int, loss: int, use_resilient: int,
                            halve: bool = True, already_lost: Optional[int] = None) -> Dict[str, object]:
        # ``halve`` False: the player uses the Resilient talent alone (its own text, book p. 25, asks for
        # no halving first); halving also stays off where the campaign turns it off.
        allowed = bool(hero.rules.pulp_halve_san)
        hardened_half = None
        if hero.ctx is not None and already_lost is None:    # a loss post already accounts for Mythos Hardened
            from cocbot.campaigns import hardened as H
            if H.applies(self.conn, hero.ctx.campaign.id, hero.inv.id):
                hardened_half = H.halve(loss)
                if not use_resilient:
                    raise InvalidState(Msg("b16n_pulp_hardened", name=hero.inv.name, loss=loss, half=hardened_half))
                halve = False                              # Luck never halves the loss twice
        halved = allowed and bool(halve)
        if not halved and not use_resilient:
            raise InvalidState(Msg("pulp_halve_off")) if not allowed else ValidationError(Msg("pulp_sanity_nothing"))
        if halved and already_lost is None:     # p. 61: halving answers a failed Sanity roll only
            from cocbot.pulp.spend_warnings import halving_refusal
            why = halving_refusal(self.conn, hero)
            if why is not None:
                raise InvalidState(why)
        halve_cost, half = R.halve_sanity_loss(loss) if halved else (0, loss)
        if hardened_half is not None:
            half = hardened_half
        cost, after = halve_cost, half
        if use_resilient:
            if "resilient" not in hero.inv.talents:
                raise InvalidState(Msg("pulp_no_resilient"))
            from cocbot.pulp.amnesia import refusal as suspended     # talents suspended by Amnesia
            why = suspended(self.conn, hero.inv.id, "resilient")
            if why is not None:
                raise InvalidState(why)
            if use_resilient > after:
                raise ValidationError(Msg("pulp_resilient_range", max=after))
            extra, after = R.resilient(after, use_resilient)
            cost += extra
        self._need(luck, cost)
        san = hero.inv.san
        if san is None:
            raise InvalidState(Msg("pulp_san_unknown"))
        san_after = max(0, int(san) - after)
        if already_lost is not None:
            # the loss was subtracted already (the Keeper's "Sanity loss" button); give back what the
            # reduction removes: SAN as if only the remaining loss had been taken, never lower than now nor above
            # the maximum
            back = max(0, int(san) + int(already_lost) - after)
            top = hero.inv.derived().san_max
            san_after = max(int(san), min(int(top), back) if top is not None else back)
        return {"cost": cost, "luck_after": luck - cost, "sanity_loss": loss, "sanity_loss_after": after,
                "san_before": int(san), "san_after": san_after,
                "halved": halved, "halve_allowed": allowed, "resilient_points": use_resilient,
                "halve_cost": halve_cost, "sanity_half": half, "hardened_half": hardened_half}

    def _stay_conscious_terms(self, hero: _Hero, luck: int, n: int) -> Dict[str, object]:
        cost = R.stay_conscious_cost(n)
        self._need(luck, cost)
        return {"cost": cost, "luck_after": luck - cost, "round_number": n,
                "next_round_cost": R.stay_conscious_cost(n + 1),
                "round_costs": tuple(R.stay_conscious_cost(i) for i in range(1, max(n, 3) + 1))}

    def _talent_spend_terms(self, hero: _Hero, luck: int, key: str) -> Dict[str, object]:
        key = R.talent_key_for(key, hero.inv.talents) or key      # by key or by name, before deciding
        t = data.talent(key)
        if key not in hero.inv.talents:
            raise InvalidState(Msg("talent_not_held", key=t.name if t else key))
        if t is None:                    # held, but not a pulp talent (an insane talent has no Luck cost)
            entry = R.insane_talents().get(key)
            raise InvalidState(Msg("pulp_talent_no_cost", key=entry.name if entry is not None else key))
        if isinstance(t.luck_cost, bool) or not isinstance(t.luck_cost, int):
            commands = R.auto_commands(key)     # where the bot does use it (Resilient: /pulp sanity)
            if commands:
                raise InvalidState(Msg("pulp_talent_no_cost_use", key=t.name,
                                       commands=", ".join(f"`{c}`" for c in commands)))
            raise InvalidState(Msg("pulp_talent_no_cost", key=t.name))
        from cocbot.pulp.amnesia import refusal as suspended         # talents suspended by Amnesia
        why = suspended(self.conn, hero.inv.id, key)
        if why is not None:
            raise InvalidState(why)
        self._need(luck, t.luck_cost)
        out: Dict[str, object] = {"cost": t.luck_cost, "luck_after": luck - t.luck_cost, "talent_key": key}
        from cocbot.combat import HH_KEY
        from cocbot.combat_attacks import heavy_hitter_target
        if key == HH_KEY:               # the payment belongs to one melee hit, or is refused before any Luck
            roll = heavy_hitter_target(self.conn, hero.inv, hero.ctx.campaign.id if hero.ctx is not None else None,
                                       hero.inv.owner_user_id)
            out.update(talent_roll=roll.id, talent_shown=roll.shown, talent_roll_subject=roll.subject_label,
                       talent_roll_natural=int(roll.natural))
        return out

    # --- previews (the confirmation before a Luck action) ---------------------------------------------
    PREVIEW_KINDS = ("scratch", "avoid_death", "ignore_fumble", "halve_sanity", "stay_conscious", "talent_spend")

    def preview(self, actor_id: object, kind: str, guild_id: Optional[object] = None,
                channel_id: Optional[object] = None, *, loss: int = 0, use_resilient: int = 0,
                round_number: int = 0, talent_key: str = "", halve: bool = True,
                already_lost: Optional[int] = None, warn: bool = True, bound=None) -> PulpPreview:
        """The plan ``kind`` would execute for this actor here: the cost, what it buys and the refusal if
        any (raised as the action would raise it), from the same terms the action uses. Changes nothing
        and rolls no dice; the action resolves the hero and decides again when it runs. ``warnings``, the
        lines saying the spend buys nothing the bot can see (cocbot.pulp.spend_warnings); never a refusal. ``warn``
        False, or a reduction of a loss already taken (``already_lost``): a button opened at its moment, none."""
        if kind not in self.PREVIEW_KINDS:
            raise ValueError(kind)
        if kind == "halve_sanity":
            loss = self._positive(loss, "Sanity loss")
            use_resilient = self._resilient_points(use_resilient)
        if kind == "stay_conscious":
            round_number = self._positive(round_number, "Round")
        key = str(talent_key or "").strip().lower()
        hero = self._resolve(actor_id, guild_id, channel_id, bound=bound)
        if hero.ctx is None:
            refuse_if_playing(self.conn, hero.inv)
        if kind == "stay_conscious":
            self._conscious_allowed(hero)           # standard 7e too, with Luck spending on
        elif hero.rules.ruleset != PULP:
            raise InvalidState(Msg("pulp_rules_off"))
        if hero.inv.luck is None:
            raise InvalidState(Msg("pulp_luck_unknown"))
        luck = int(hero.inv.luck)
        terms: Dict[str, object]
        extra: Dict[str, object] = {}
        if kind == "scratch":
            terms = self._scratch_terms(hero, luck)
        elif kind == "avoid_death":
            terms = self._avoid_death_terms(hero, luck)
            extra = {"luck_min": R.AVOID_DEATH_MIN, "heal_bonus": R.AVOID_DEATH_HEAL_BONUS}
            if hero.ctx is not None:            # the states the bot holds (none tracked outside a campaign)
                from cocbot.pulp.states import held_keys
                extra["held_states"] = held_keys(self.conn, hero.ctx.campaign.id, hero.inv.id)
        elif kind == "ignore_fumble":
            terms = self._ignore_fumble_terms(hero, luck)
        elif kind == "halve_sanity":
            terms = self._halve_sanity_terms(hero, luck, loss, use_resilient, halve, already_lost)
        elif kind == "stay_conscious":
            terms = self._stay_conscious_terms(hero, luck, round_number)
        else:
            terms = self._talent_spend_terms(hero, luck, key)
        if warn and already_lost is None:
            from cocbot.pulp.spend_warnings import for_preview
            extra["warnings"] = tuple(for_preview(self.conn, hero, kind, terms, round_number=round_number))
        names = {f.name for f in dataclasses.fields(PulpPreview)}
        fields = {k: v for k, v in terms.items() if k in names}
        if "hp_before" in terms:
            fields["hp"] = terms["hp_before"]
        return PulpPreview(kind=kind, investigator_id=hero.inv.id, investigator_name=hero.inv.name,
                           campaign_id=hero.ctx.campaign.id if hero.ctx else None,
                           campaign_name=hero.ctx.campaign.name if hero.ctx else None, luck=luck,
                           **fields, **extra)

    @staticmethod
    def _resilient_points(value: object) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValidationError(Msg("pulp_number_invalid", field="Resilient"))
        return value

    @staticmethod
    def _conscious_allowed(hero: _Hero) -> None:
        """Staying conscious with Luck is a Pulp rule (p. 61) and an optional standard 7e rule that comes with
        the optional rule for spending Luck (Keeper Rulebook p. 125), so in 7e it follows the Luck spending switch (a
        personal sheet's is always on)."""
        if hero.rules.ruleset != PULP and not hero.rules.luck_spending:
            raise InvalidState(Msg("b14l_conscious_off", campaign=hero.ctx.campaign.name if hero.ctx else ""))
